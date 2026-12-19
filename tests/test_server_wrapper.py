"""The tool wrapper in ``blendmcp.server``: annotations, one call at a time, failure text.

Tools are called through the server's own ``call_tool`` against a fake Blender
connection, so these run with no Blender and no network.
"""

import asyncio
import threading
import time
import traceback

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

EXPECTED = {
    # The three status checks that make no request of their own stay local reads.
    "_READ": [
        "get_scene_info", "get_object_info", "get_viewport_screenshot",
        "get_polyhaven_status", "get_hyper3d_status", "get_hunyuan3d_status",
    ],
    # get_blender_status and get_sketchfab_status call api.sketchfab.com/v3/me with the
    # user's key when one is set.
    "_WEB_READ": [
        "get_blender_status", "get_sketchfab_status",
        "get_polyhaven_categories", "search_polyhaven_assets", "search_sketchfab_models",
        "get_sketchfab_model_preview", "poll_rodin_job_status", "poll_hunyuan_job_status",
    ],
    # destructiveHint=False means additive only, so nothing that overwrites is here.
    "_EDIT": ["add_primitive", "duplicate_object"],
    "_WEB_EDIT": [
        "download_sketchfab_model", "generate_hyper3d_model_via_text",
        "generate_hyper3d_model_via_images", "generate_hunyuan3d_model",
        "import_generated_asset", "import_generated_asset_hunyuan",
    ],
    # set_texture removes a material of the same name and every slot of the object;
    # modify_object and set_material overwrite transforms and material values.
    "_DESTRUCTIVE": [
        "delete_object", "batch_edit", "set_texture", "modify_object", "set_material",
    ],
    # download_polyhaven_asset deletes every node of the world for an HDRI.
    "_WEB_DESTRUCTIVE": ["execute_blender_code", "download_polyhaven_asset"],
}


def test_all_tools_and_the_prompt_are_registered():
    tools = _tools()
    assert len(tools) == 29
    assert sorted(n for names in EXPECTED.values() for n in names) == sorted(tools)
    assert [p.name for p in asyncio.run(server.mcp.list_prompts())] == ["asset_creation_strategy"]


@pytest.mark.parametrize("preset", sorted(EXPECTED))
def test_every_tool_has_its_presets_hints(preset):
    wanted = getattr(server, preset)["annotations"].model_dump(by_alias=True, exclude_none=True)
    tools = _tools()
    for name in EXPECTED[preset]:
        assert _hints(tools[name]) == {**_hints(tools[name]), **wanted}, name
        assert tools[name].annotations.model_dump(by_alias=True, exclude_none=True) == wanted, name


def test_code_and_delete_tools_are_flagged():
    hints = _hints(_tools()["execute_blender_code"])
    assert hints["destructiveHint"] is True and hints["openWorldHint"] is True
    assert _hints(_tools()["delete_object"])["destructiveHint"] is True
    assert _hints(_tools()["search_sketchfab_models"])["openWorldHint"] is True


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


def test_the_status_tools_are_classified_by_the_requests_they_make():
    # Only get_blender_status (through the add-on's Sketchfab check) and
    # get_sketchfab_status reach out; the other three answer from the add-on's settings.
    tools = _tools()
    for name in ("get_blender_status", "get_sketchfab_status"):
        hints = _hints(tools[name])
        assert hints["readOnlyHint"] is True and hints["openWorldHint"] is True, name
    for name in ("get_polyhaven_status", "get_hyper3d_status", "get_hunyuan3d_status"):
        hints = _hints(tools[name])
        assert hints["readOnlyHint"] is True and hints["openWorldHint"] is False, name


def test_tools_that_delete_or_overwrite_are_destructive_and_additive_ones_are_not():
    tools = _tools()
    for name in ("set_texture", "download_polyhaven_asset", "set_material", "modify_object"):
        assert _hints(tools[name])["destructiveHint"] is True, name
    assert _hints(tools["download_polyhaven_asset"])["openWorldHint"] is True
    assert _hints(tools["set_texture"])["openWorldHint"] is False
    for name in ("add_primitive", "duplicate_object"):
        assert _hints(tools[name])["destructiveHint"] is False, name


# ------------------------------------------------------- crashes are logged ----


def test_a_crash_is_logged_with_its_traceback_before_the_tool_error(monkeypatch, caplog):
    def fail():
        raise RuntimeError("socket exploded")

    monkeypatch.setattr(server, "get_blender_connection", fail)
    with caplog.at_level("ERROR", logger="BlendMCPServer"):
        with pytest.raises(Exception, match="socket"):
            _call("get_viewport_screenshot")
    records = [r for r in caplog.records if "get_viewport_screenshot" in r.getMessage()]
    assert records and records[0].exc_info is not None
    assert "Screenshot failed: socket exploded" in records[0].getMessage()
    stack = "".join(traceback.format_exception(*records[0].exc_info))
    assert "Traceback" in stack and "RuntimeError: socket exploded" in stack


def test_a_tool_error_is_not_logged_again(monkeypatch, caplog):
    local = server._new_server()  # not the real one: the tool list stays as it is

    @server._one_at_a_time(local)()
    def refuses():
        raise server.ToolError("plain refusal")

    with caplog.at_level("ERROR", logger="BlendMCPServer"), pytest.raises(Exception, match="plain"):
        asyncio.run(local.call_tool("refuses", {}))
    assert not [r for r in caplog.records if "refuses" in r.getMessage()]


def test_crash_logging_never_writes_to_stdout(monkeypatch, capsys):
    def fail():
        raise RuntimeError("socket exploded")

    monkeypatch.setattr(server, "get_blender_connection", fail)
    with pytest.raises(Exception, match="socket"):
        _call("get_viewport_screenshot")
    assert capsys.readouterr().out == ""


# ------------------------------------------------- arguments as clients send them ----


@pytest.mark.parametrize("tool, args", [
    ("generate_hyper3d_model_via_text", {"text_prompt": "a vase"}),
    ("generate_hyper3d_model_via_images", {"input_image_urls": ["https://example.com/a.png"]}),
])
@pytest.mark.parametrize("sent, forwarded", [
    ([1, 2, 4], [25, 50, 100]),  # whole numbers arrive as floats, so they are scaled too
    ([1.5, 3, 6], [25, 50, 100]),
    ([1, 2, 200], [0, 1, 100]),
])
def test_a_bbox_sent_by_a_client_is_scaled_to_100(monkeypatch, tool, args, sent, forwarded):
    """The parameter is typed list[float]: the SDK converts whole numbers before the tool runs."""
    commands = []

    class Conn:
        def send_command(self, command_type, params=None):
            commands.append((command_type, params))
            return {}

    monkeypatch.setattr(server, "get_blender_connection", lambda: Conn())
    _call(tool, {**args, "bbox_condition": sent})
    (name, params), = commands
    assert name == "create_rodin_job"
    assert params["bbox_condition"] == forwarded
