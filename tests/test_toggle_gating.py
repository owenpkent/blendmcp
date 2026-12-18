"""The sidebar toggles gate which commands the add-on accepts.

``fuzz/targets.py`` runs the add-on with every handler stubbed, but the scene
properties are mocks and so always truthy: every integration is on. Here each toggle
is set on purpose, and a stub records whether a command reached a handler.
"""

import inspect
from unittest import mock

import pytest

from blendmcp import addon
from fuzz import targets

TOGGLES = {
    "blendermcp_use_polyhaven": [
        "get_polyhaven_categories", "search_polyhaven_assets", "download_polyhaven_asset",
        "set_texture",
    ],
    "blendermcp_use_hyper3d": [
        "create_rodin_job", "poll_rodin_job_status", "import_generated_asset",
    ],
    "blendermcp_use_sketchfab": [
        "search_sketchfab_models", "get_sketchfab_model_preview", "download_sketchfab_model",
    ],
    "blendermcp_use_hunyuan3d": [
        "create_hunyuan_job", "poll_hunyuan_job_status", "import_generated_asset_hunyuan",
    ],
}  # fmt: skip
# Always registered, whatever the toggles say (the status checks report the toggle themselves).
ALWAYS = [
    "get_scene_info", "get_object_info", "get_viewport_screenshot", "get_addon_version",
    "execute_code", "add_primitive", "modify_object", "delete_object", "set_material",
    "duplicate_object", "batch_edit", "get_polyhaven_status", "get_hyper3d_status",
    "get_sketchfab_status", "get_hunyuan3d_status",
]  # fmt: skip


def _run(command_type, **toggles):
    """Dispatch one command with the given toggles; return (response, handler calls)."""
    instance, calls = targets._stubbed_server()
    real = getattr(addon.BlendMCPServer, targets.COMMAND_TYPES[command_type])
    needed = {  # the stub binds to the real signature, so give it what it requires
        name: None
        for name, parameter in list(inspect.signature(real).parameters.items())[1:]
        if parameter.default is inspect.Parameter.empty
        and parameter.kind is parameter.POSITIONAL_OR_KEYWORD
    }
    scene = addon.bpy.context.scene
    with mock.patch.multiple(scene, create=True, **{k: toggles.get(k, False) for k in TOGGLES}):
        response = instance._execute_command_internal({"type": command_type, "params": needed})
    return response, calls


def test_the_groups_and_the_always_on_list_cover_every_command():
    grouped = [name for names in TOGGLES.values() for name in names]
    assert sorted(grouped + ALWAYS) == sorted(targets.COMMAND_TYPES)


@pytest.mark.parametrize(
    ("toggle", "command"), [(t, c) for t, names in TOGGLES.items() for c in names]
)
def test_a_command_of_an_integration_that_is_off_is_unknown_and_runs_nothing(toggle, command):
    response, calls = _run(command)  # every toggle off
    assert response == {"status": "error", "message": f"Unknown command type: {command}"}
    assert calls == []


@pytest.mark.parametrize(
    ("toggle", "command"), [(t, c) for t, names in TOGGLES.items() for c in names]
)
def test_the_same_command_dispatches_when_its_toggle_is_on(toggle, command):
    response, calls = _run(command, **{toggle: True})
    assert response == {"status": "success", "result": {"stub": targets.COMMAND_TYPES[command]}}
    assert [name for name, _ in calls] == [targets.COMMAND_TYPES[command]]


@pytest.mark.parametrize(
    ("toggle", "command"), [(t, c) for t, names in TOGGLES.items() for c in names]
)
def test_one_toggle_does_not_open_another_integrations_commands(toggle, command):
    others = {other: True for other in TOGGLES if other != toggle}
    response, calls = _run(command, **others)
    assert response["status"] == "error" and "Unknown command type" in response["message"]
    assert calls == []


@pytest.mark.parametrize("command", ALWAYS)
def test_the_base_commands_dispatch_with_every_toggle_off(command):
    response, calls = _run(command)
    assert response["status"] == "success", response
    assert [name for name, _ in calls] == [targets.COMMAND_TYPES[command]]


def test_the_polyhaven_status_is_answered_before_dispatch_so_the_toggle_cannot_hide_it():
    # It is special-cased ahead of the handler table, and called with no parameters.
    for state in (False, True):
        response, calls = _run("get_polyhaven_status", blendermcp_use_polyhaven=state)
        assert response == {"status": "success", "result": {"stub": "get_polyhaven_status"}}
        assert calls == [("get_polyhaven_status", {})]
