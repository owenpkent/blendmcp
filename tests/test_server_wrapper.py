"""The tool wrapper in ``blendmcp.server``: annotations, one call at a time, failure text.

Tools are called through the server's own ``call_tool`` against a fake Blender
connection, so these run with no Blender and no network.
"""

import asyncio
import threading
import time

import pytest

import blendmcp.server as server


def _call(name, args=None):
    return asyncio.run(server.mcp.call_tool(name, args or {}))


def _tools():
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


def _hints(tool):
    """A tool's hints under their protocol names (mcp 2.x spells the attributes otherwise)."""
    return tool.annotations.model_dump(by_alias=True)


class SlowConn:
    """Records how many commands were ever inside the connection at once."""

    def __init__(self):
        self.inside = 0
        self.peak = 0
        self.threads = set()
        self.commands = []
        self._guard = threading.Lock()

    def send_command(self, command_type, params=None):
        with self._guard:
            self.inside += 1
            self.peak = max(self.peak, self.inside)
            self.threads.add(threading.current_thread())
            self.commands.append(params)
        time.sleep(0.02)
        with self._guard:
            self.inside -= 1
        return {}


@pytest.fixture
def slow(monkeypatch):
    conn = SlowConn()
    monkeypatch.setattr(server, "get_blender_connection", lambda: conn)
    return conn


# ------------------------------------------------------------- annotations ----

needs_annotations = pytest.mark.skipif(
    not server._READ, reason="installed mcp SDK predates tool annotations"
)

EXPECTED = {
    "_READ": [
        "get_blender_status", "get_scene_info", "get_object_info", "get_viewport_screenshot",
        "get_polyhaven_status", "get_hyper3d_status", "get_sketchfab_status",
        "get_hunyuan3d_status",
    ],
    "_WEB_READ": [
        "get_polyhaven_categories", "search_polyhaven_assets", "search_sketchfab_models",
        "get_sketchfab_model_preview", "poll_rodin_job_status", "poll_hunyuan_job_status",
    ],
    "_EDIT": ["add_primitive", "modify_object", "set_material", "duplicate_object", "set_texture"],
    "_WEB_EDIT": [
        "download_polyhaven_asset", "download_sketchfab_model", "generate_hyper3d_model_via_text",
        "generate_hyper3d_model_via_images", "generate_hunyuan3d_model",
        "import_generated_asset", "import_generated_asset_hunyuan",
    ],
    "_DESTRUCTIVE": ["delete_object", "batch_edit"],
    "_WEB_DESTRUCTIVE": ["execute_blender_code"],
}


def test_all_tools_and_the_prompt_are_registered():
    tools = _tools()
    assert len(tools) == 29
    assert sorted(n for names in EXPECTED.values() for n in names) == sorted(tools)
    assert [p.name for p in asyncio.run(server.mcp.list_prompts())] == ["asset_creation_strategy"]


@needs_annotations
@pytest.mark.parametrize("preset", sorted(EXPECTED))
def test_every_tool_has_its_presets_hints(preset):
    wanted = getattr(server, preset)["annotations"].model_dump(by_alias=True, exclude_none=True)
    tools = _tools()
    for name in EXPECTED[preset]:
        assert _hints(tools[name]) == {**_hints(tools[name]), **wanted}, name
        assert tools[name].annotations.model_dump(by_alias=True, exclude_none=True) == wanted, name


@needs_annotations
def test_code_and_delete_tools_are_flagged():
    hints = _hints(_tools()["execute_blender_code"])
    assert hints["destructiveHint"] is True and hints["openWorldHint"] is True
    assert _hints(_tools()["delete_object"])["destructiveHint"] is True
    assert _hints(_tools()["search_sketchfab_models"])["openWorldHint"] is True


def test_hints_degrade_when_the_sdk_has_no_annotations(monkeypatch):
    class Old:
        def tool(self, name=None, description=None):
            """An mcp SDK that predates tool annotations."""

    monkeypatch.setattr(server, "MCPServer", Old)
    assert server._hints(readOnlyHint=True) == {}


def test_hints_degrade_when_the_types_are_missing(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "mcp.types", None)  # makes the import raise ImportError
    assert server._hints(readOnlyHint=True) == {}


# ---------------------------------------------- one at a time, with reasons ----


def test_the_module_level_tools_stay_plain_functions():
    assert not asyncio.iscoroutinefunction(server.get_scene_info)
    assert server.get_scene_info.__name__ == "get_scene_info"


def test_calls_sent_together_run_one_at_a_time_in_the_order_sent(slow):
    names = [f"Obj{n:02d}" for n in range(12)]

    async def burst():
        await asyncio.gather(
            *(server.mcp.call_tool("get_object_info", {"object_name": n}) for n in names)
        )

    asyncio.run(burst())
    assert slow.peak == 1
    assert [c["name"] for c in slow.commands] == names


def test_a_tool_runs_off_the_event_loop(slow):
    _call("get_object_info", {"object_name": "Cube"})
    assert slow.threads and threading.main_thread() not in slow.threads


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (RuntimeError("Screenshot file was not created"), "Screenshot file was not created"),
        (ValueError("bad value"), "bad value"),
        (KeyError(), "Screenshot failed: "),
    ],
)
def test_a_raising_image_tool_keeps_its_reason(monkeypatch, error, text):
    def fail():
        raise error

    monkeypatch.setattr(server, "get_blender_connection", fail)
    with pytest.raises(Exception) as caught:
        _call("get_viewport_screenshot")
    assert str(caught.value).startswith("Error executing tool get_viewport_screenshot: ")
    assert text in str(caught.value)


def test_the_screenshot_failure_text_reaches_the_caller(monkeypatch):
    def fail():
        raise RuntimeError("Blender is gone")

    monkeypatch.setattr(server, "get_blender_connection", fail)
    with pytest.raises(Exception) as caught:
        _call("get_viewport_screenshot")
    assert str(caught.value) == (
        "Error executing tool get_viewport_screenshot: Screenshot failed: Blender is gone"
    )


def test_a_failed_call_gives_up_its_turn(monkeypatch):
    calls = []

    class Conn:
        def send_command(self, command_type, params=None):
            calls.append(params)
            return {}

    def flaky():
        if not calls and not flaky.failed:
            flaky.failed = True
            raise RuntimeError("first call fails")
        return Conn()

    flaky.failed = False
    monkeypatch.setattr(server, "get_blender_connection", flaky)

    async def two_calls():
        return await asyncio.gather(
            server.mcp.call_tool("get_viewport_screenshot", {}),
            server.mcp.call_tool("get_object_info", {"object_name": "B"}),
            return_exceptions=True,
        )

    first, second = asyncio.run(two_calls())
    assert isinstance(first, Exception)
    assert not isinstance(second, Exception)
