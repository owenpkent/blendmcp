"""The add-on's downloads: file names, ids and redirects, in the fuzz sandbox.

Each test drives a real add-on method against the harness sandbox (a fake Blender,
a scripted `requests`, confined files; see ``fuzz/targets.py``) and fails if the call
site it names stops making the check. The sandbox's fake `requests` follows a
redirect unless the caller passes ``allow_redirects=False`` and records every hop, so
a download that bypasses ``_https_get`` shows up as a request to the hostile URL.
"""

import json
import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

from blendmcp import addon
from fuzz import targets
from fuzz.targets import FakeResponse, Sandbox

INSTANCE_ARGS = ("task-0123-abcd", "thing")


def _json(value) -> FakeResponse:
    return FakeResponse(200, json.dumps(value).encode())


# ------------------------------------------------------------ _is_plain_token ----


@pytest.mark.parametrize(
    "value",
    [
        "3f2b8c1e-9d4a-4c1b-8f6e-1a2b3c4d5e6f",  # a Hyper3D task uuid or a fal.ai request id
        "brown_planks_03",  # a Poly Haven slug
        "kloofendal_43d_clear_puresky",
        "0123456789abcdef0123456789abcdef",  # a Sketchfab uid
        "a" * 128,
    ],
)
def test_real_ids_are_plain_tokens(value):
    assert addon._is_plain_token(value)


@pytest.mark.parametrize(
    "value",
    ["", "a/b", "..", "../x", "x?y", "x#z", "x y", "abc\n", "a" * 129, "caf\u00e9", None, 5, ["a"]],
)
def test_other_values_are_not_plain_tokens(value):
    assert not addon._is_plain_token(value)


def test_the_sketchfab_check_is_the_same_check():
    for value in ("abc123", "a/b", "", None, "a" * 129):
        assert addon._is_sketchfab_uid(value) == addon._is_plain_token(value)


# ----------------------------------------------------------------- _https_get ----


class _Hops:
    """A scripted `requests.get` for `_https_get` alone."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls = []
        self.kwargs = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        self.kwargs.append(kwargs)
        return self.responses.pop(0)


def _redirect(location, code=302):
    return FakeResponse(code, b"", {"Location": location})


def test_https_get_keeps_the_callers_options_and_never_lets_requests_follow(monkeypatch):
    hops = _Hops(FakeResponse(200, b"ok"))
    monkeypatch.setattr(addon, "requests", hops)
    response = addon._https_get("https://a.example/x", stream=True, timeout=7, headers={"h": "1"})
    assert response.content == b"ok"
    assert hops.kwargs == [
        {"allow_redirects": False, "stream": True, "timeout": 7, "headers": {"h": "1"}}
    ]


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_https_get_follows_a_redirect_and_closes_the_hop(monkeypatch, code):
    first = _redirect("/next?x=1", code)
    hops = _Hops(first, FakeResponse(200, b"done"))
    monkeypatch.setattr(addon, "requests", hops)
    assert addon._https_get("https://a.example/start").content == b"done"
    assert hops.urls == ["https://a.example/start", "https://a.example/next?x=1"]
    assert first.closed


@pytest.mark.parametrize(
    "location",
    ["http://a.example/x", "ftp://a.example/x", "file:///etc/passwd", "http://127.0.0.1:9876/"],
)
def test_https_get_refuses_a_hop_that_is_not_https_without_echoing_it(monkeypatch, location):
    hops = _Hops(_redirect(location), FakeResponse(200, b"must not be reached"))
    monkeypatch.setattr(addon, "requests", hops)
    with pytest.raises(ValueError) as caught:
        addon._https_get("https://a.example/start")
    assert hops.urls == ["https://a.example/start"]
    assert location not in str(caught.value) and "a.example" not in str(caught.value)


def test_https_get_refuses_a_first_url_that_is_not_https(monkeypatch):
    hops = _Hops()
    monkeypatch.setattr(addon, "requests", hops)
    with pytest.raises(ValueError):
        addon._https_get("http://a.example/x")
    assert hops.urls == []


def test_https_get_gives_up_after_too_many_redirects(monkeypatch):
    hops = _Hops(*[_redirect("/again") for _ in range(10)])
    monkeypatch.setattr(addon, "requests", hops)
    with pytest.raises(ValueError, match="Too many redirects") as caught:
        addon._https_get("https://a.example/start", max_redirects=3)
    assert len(hops.urls) == 4
    assert "a.example" not in str(caught.value)


def test_a_redirect_with_no_location_is_returned_as_it_is(monkeypatch):
    bare = FakeResponse(302, b"")
    monkeypatch.setattr(addon, "requests", _Hops(bare))
    assert addon._https_get("https://a.example/x") is bare


# --------------------------------------------- every download site, redirected ----

HOSTILE = ["http://cdn.example/x", "ftp://cdn.example/x", "http://127.0.0.1:9876/", "file:///x"]


@pytest.mark.parametrize("site", targets.REDIRECT_SITES)
@pytest.mark.parametrize("location", HOSTILE)
def test_a_download_does_not_follow_a_redirect_that_is_not_https(site, location):
    targets.check_redirect(site, location)
    box, result = targets.run_redirect(site, location)
    assert all(call.url != location for call in box.calls)
    if site != "polyhaven_include":  # an included file is skipped, the model still imports
        assert "error" in result


@pytest.mark.parametrize("site", targets.REDIRECT_SITES)
def test_a_download_follows_a_redirect_to_https(site):
    box, _ = targets.run_redirect(site, "https://cdn.example/final")
    assert [c.url for c in box.calls if "cdn.example" in c.url] == [
        targets.HOP, "https://cdn.example/final"
    ]
    assert all(c.kwargs.get("allow_redirects") is False for c in box.calls[-2:])


@pytest.mark.parametrize("site", targets.REDIRECT_SITES)
def test_a_download_that_redirects_forever_gives_up(site):
    box, result = targets.run_redirect(site, targets.HOP)
    assert len([c for c in box.calls if c.url == targets.HOP]) == 6
    if site != "polyhaven_include":
        assert "error" in result


@pytest.mark.parametrize("site", targets.REDIRECT_SITES)
def test_a_download_keeps_its_headers_and_timeout(site):
    box, _ = targets.run_redirect(site, "https://cdn.example/final")
    hop = next(c for c in box.calls if c.url == targets.HOP)
    assert hop.kwargs["timeout"] in (30, 60, addon.DOWNLOAD_TIMEOUT)
    if site.startswith("polyhaven"):
        assert hop.kwargs["headers"] is addon.REQ_HEADERS
    if site in ("rodin_fal", "rodin_main", "hunyuan_zip"):
        assert hop.kwargs["stream"] is True


# ---------------------------------------------------------- A1: the file name ----


def _listing(url, includes=None):
    return targets.polyhaven_files(url, includes)


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://dl.polyhaven.org/file/model.gltf", "model.gltf"),
        ("https://dl.polyhaven.org/file/model.gltf?token=abc&x=1", "model.gltf"),
        ("https://dl.polyhaven.org/file/model.gltf#frag", "model.gltf"),
        ("https://dl.polyhaven.org/file/..\\..\\evil.gltf", "evil.gltf"),
        ("https://dl.polyhaven.org/file/a\\b\\evil.gltf", "evil.gltf"),
        ("https://dl.polyhaven.org/file/../../evil.gltf", "evil.gltf"),
    ],
)
def test_the_model_file_is_named_from_the_url_path_only(url, name):
    box, result = targets.run_polyhaven_model(_listing(url))
    targets.check_confined(box)
    assert result.get("success") is True, result
    assert [Path(i.path).name for i in box.imports] == [name]
    assert Path(box.imports[0].path).parent in box.unpacks


@pytest.mark.parametrize(
    "url",
    [
        "https://dl.polyhaven.org/file/",
        "https://dl.polyhaven.org",
        "https://dl.polyhaven.org/file/..",
        "https://dl.polyhaven.org/file/.",
        "https://dl.polyhaven.org/file/?x=model.gltf",
    ],
)
def test_a_model_url_with_no_usable_file_name_is_an_error_before_any_download(url):
    box, result = targets.run_polyhaven_model(_listing(url))
    assert "no usable file name" in result["error"]
    assert [c.url for c in box.calls] == ["https://api.polyhaven.com/files/chair"]
    assert not box.imports


# ------------------------------------------------- A3: the Hunyuan3D zip URL ----


def _hunyuan(url, archive=None):
    instance = addon.BlendMCPServer()

    def route(call):
        return FakeResponse(200, archive or targets.good_zip())

    with Sandbox(route) as box:
        result = instance.import_generated_asset_hunyuan_ai("thing", url)
    return box, result


@pytest.mark.parametrize(
    "url", ["http://cdn.example/m.zip", "ftp://cdn.example/m.zip", "cdn.example/m.zip", "https://"]
)
def test_the_hunyuan_zip_url_must_be_https(url):
    box, result = _hunyuan(url)
    assert "https" in result["error"]
    assert box.calls == []


def test_the_hunyuan_zip_url_is_fetched_over_https():
    box, _ = _hunyuan("https://cdn.example/m.zip")
    assert [c.url for c in box.calls] == ["https://cdn.example/m.zip"]
    assert box.calls[0].kwargs["allow_redirects"] is False


def test_a_hunyuan_archive_member_outside_the_folder_is_refused():
    from fuzz.seeds import _zip

    names = ["../x.obj", "a/../../x.obj", "/abs/x.obj"]
    if os.name == "nt":  # elsewhere a backslash is an ordinary character in a name
        names.append("..\\x.obj")
    for name in names:
        box, result = _hunyuan("https://cdn.example/m.zip", _zip({name: b"v 0 0 0"}))
        assert result["succeed"] is False and "Security issue" in result["error"], name
        assert box.imports == [], name
        targets.check_confined(box)


def test_a_hunyuan_archive_with_a_plain_member_imports():
    from fuzz.seeds import _zip

    box, result = _hunyuan("https://cdn.example/m.zip", _zip({"dir/": b"", "model.obj": b"v"}))
    assert box.imports and box.imports[0].path.endswith("model.obj"), result


@pytest.mark.parametrize("root", ["./", "././", ".//"])
def test_a_hunyuan_archive_with_an_entry_for_its_own_root_imports(root):
    from fuzz.seeds import _zip

    archive = _zip({root: b"", "./model.obj": b"v"})
    box, result = _hunyuan("https://cdn.example/m.zip", archive)
    assert box.imports and box.imports[0].path.endswith("model.obj"), result
    targets.check_confined(box)


@pytest.mark.parametrize("name", ["../", "./../", "/", ".", "..", "a/..", "", "/./"])
def test_only_the_archive_root_itself_counts_as_a_root_entry(name):
    assert addon._is_zip_root_entry(name) is False


# ------------------------------------------- A4: ids in URLs and file names ----


def _ids(kind, ident):
    return targets.run_ids(kind, ident)


@pytest.mark.parametrize(
    "kind",
    ["polyhaven", "rodin_status", "rodin_import_fal", "rodin_import_main", "sketchfab_preview"],
)
@pytest.mark.parametrize("ident", ["../x", "a/b", "x?y=1", "", "..\\..\\evil", "a" * 129, "x y"])
def test_an_id_that_is_not_a_plain_token_makes_no_request(kind, ident):
    assert _ids(kind, ident).calls == []


@pytest.mark.parametrize(
    ("kind", "ident", "host"),
    [
        ("polyhaven", "brown_planks_03", "api.polyhaven.com"),
        ("polyhaven", "kloofendal_43d_clear_puresky", "api.polyhaven.com"),
        ("rodin_status", "3f2b8c1e-9d4a-4c1b-8f6e-1a2b3c4d5e6f", "queue.fal.run"),
        ("rodin_import_fal", "3f2b8c1e-9d4a-4c1b-8f6e-1a2b3c4d5e6f", "queue.fal.run"),
        ("rodin_import_main", "3f2b8c1e-9d4a-4c1b-8f6e-1a2b3c4d5e6f", "hyperhuman.deemos.com"),
    ],
)
def test_a_real_looking_id_is_still_requested(kind, ident, host):
    calls = _ids(kind, ident).calls
    assert calls and calls[0].url.startswith(f"https://{host}/")
    assert ident in calls[0].url or kind == "rodin_import_main"


def test_the_refusals_use_each_functions_own_error_style():
    instance = addon.BlendMCPServer()
    with Sandbox(lambda call: None):
        assert instance.download_polyhaven_asset("../x", "hdris") == {
            "error": "Invalid Poly Haven asset id"
        }
        assert instance.import_generated_asset_main_site("../x", "n")["succeed"] is False
        assert instance.import_generated_asset_fal_ai("../x", "n")["succeed"] is False
        assert "error" in instance.poll_rodin_job_status_fal_ai("../x")
        assert instance.get_sketchfab_model_preview("../x") == {
            "error": "Invalid Sketchfab model uid"
        }


def test_a_prefix_cannot_carry_a_temp_file_out_of_the_folder_because_ids_are_checked():
    # NamedTemporaryFile does not sanitise its prefix: the id check is what stops it.
    box = _ids("rodin_import_fal", "../escape")
    assert box.calls == [] and box.escaped == []


def test_the_texture_and_hdri_format_is_a_key_of_the_vendors_reply():
    # The suffix of the temp file is file_format, which only gets there after
    # `file_format in files_data[...][resolution]`, so a format the reply does not
    # name (a path, say) is "not available" and no temp file is made.
    instance = addon.BlendMCPServer()
    files = {"hdri": {"1k": {"hdr": {"url": "https://dl.polyhaven.org/x.hdr"}}}}
    with Sandbox(lambda call: _json(files)) as box:
        result = instance.download_polyhaven_asset("chair", "hdris", "1k", "../../x")
        made = list(box.tmpfiles.iterdir())
    assert "not available" in result["error"] and made == []


# ----------------------------------------------- A5: a texture map is skipped ----


def test_a_texture_map_with_a_url_that_is_not_https_is_skipped_not_fatal():
    files = {
        "diff": {"1k": {"jpg": {"url": "https://dl.polyhaven.org/diff.jpg"}}},
        "rough": {"1k": {"jpg": {"url": "http://dl.polyhaven.org/rough.jpg"}}},
        "nor_gl": {"1k": {"jpg": {"url": "https://dl.polyhaven.org/nor.jpg"}}},
        "blend": {"1k": {"jpg": {"url": "https://dl.polyhaven.org/b.jpg"}}},
    }
    box, result = targets.run_polyhaven_model(files, "textures", "jpg")
    assert result["success"] is True, result
    assert result["maps"] == ["diff", "nor_gl"]
    assert all(c.url.startswith("https://") for c in box.calls)
    assert len(box.calls) == 3  # the listing and two maps


def test_a_texture_map_that_redirects_to_http_is_skipped_too():
    def route(call):
        if call.url == "https://api.polyhaven.com/files/chair":
            return _json(
                {
                    "diff": {"1k": {"jpg": {"url": "https://dl.polyhaven.org/diff.jpg"}}},
                    "rough": {"1k": {"jpg": {"url": "https://dl.polyhaven.org/rough.jpg"}}},
                }
            )
        if call.url.endswith("rough.jpg"):
            return FakeResponse(302, b"", {"Location": "http://dl.polyhaven.org/rough.jpg"})
        return FakeResponse(200, b"img")

    instance = addon.BlendMCPServer()
    with Sandbox(route) as box:
        result = instance.download_polyhaven_asset("chair", "textures", "1k", "jpg")
    assert result["maps"] == ["diff"]
    assert all(c.url.startswith("https://") for c in box.calls)


# ----------------------------------------- Hyper3D: https checks at the call site ----


@pytest.mark.parametrize("kind", [6, 7])
@pytest.mark.parametrize("url", ["http://cdn.example/m.glb", "ftp://x/m.glb", "file:///m.glb", ""])
def test_a_hyper3d_import_refuses_a_download_url_that_is_not_https(kind, url):
    body = (
        {"model_mesh": {"url": url}} if kind == 6 else {"list": [{"name": "m.glb", "url": url}]}
    )
    _, box, result = targets.run_provider(kind, 200, json.dumps(body).encode())
    assert "not https" in result["error"]
    assert result.get("succeed") is False
    assert len(box.calls) == 1  # the API call, nothing after it


@pytest.mark.parametrize("kind", [6, 7])
def test_a_hyper3d_import_downloads_an_https_url(kind):
    url = "https://cdn.example/m.glb"
    body = (
        {"model_mesh": {"url": url}} if kind == 6 else {"list": [{"name": "m.glb", "url": url}]}
    )
    _, box, _ = targets.run_provider(kind, 200, json.dumps(body).encode())
    assert [c.url for c in box.calls][-1] == url
    assert box.imports  # the file was written and handed to the importer


# ------------------------------------------ Sketchfab preview: the uid check ----


def test_the_preview_refuses_a_uid_that_is_not_a_token_before_any_request():
    instance = addon.BlendMCPServer()
    with Sandbox(lambda call: None) as box:
        result = instance.get_sketchfab_model_preview("../../x?y=1")
    assert result == {"error": "Invalid Sketchfab model uid"}
    assert box.calls == []


# --------------------------------------------------------- T2: the sandbox itself ----


def test_a_write_one_level_above_the_unpack_folder_is_flagged():
    with Sandbox(lambda call: None) as box:
        folder = Path(tempfile.mkdtemp())
        (folder / "inside.txt").write_text("fine")
        (folder.parent / "x").write_text("one level up")
    assert box.escaped == [os.path.join("a", "b", "work", "x")]


def test_a_write_next_to_the_work_folder_is_flagged():
    with Sandbox(lambda call: None) as box:
        (box.work.parent / "y").write_text("beside the work folder")
        (box.root / "z").write_text("in the case folder")
    assert sorted(box.escaped) == sorted([os.path.join("a", "b", "y"), "z"])


def test_a_temp_file_whose_prefix_climbs_out_is_flagged_and_a_plain_one_is_not():
    with Sandbox(lambda call: None) as box:
        with tempfile.NamedTemporaryFile(prefix="plain", delete=False):
            pass
        with tempfile.NamedTemporaryFile(prefix="../climb", delete=False):
            pass
    assert len(box.escaped) == 1
    assert box.escaped[0].startswith(os.path.join("a", "b", "work", "climb"))


def test_temp_files_land_in_the_sandbox_and_not_in_the_system_temp_folder():
    instance = addon.BlendMCPServer()
    files = {"hdri": {"1k": {"hdr": {"url": "https://dl.polyhaven.org/x.hdr"}}}}

    def route(call):
        return _json(files) if "api.polyhaven" in call.url else FakeResponse(200, b"hdr")

    system = set(os.listdir(tempfile.gettempdir()))
    with Sandbox(route) as box, mock.patch.object(addon.bpy.data.images, "load") as load:
        result = instance.download_polyhaven_asset("chair", "hdris", "1k", "hdr")
        assert tempfile.gettempdir() == str(box.tmpfiles)
        assert list(box.tmpfiles.iterdir()) == []  # deleted once the image is packed
        loaded = [Path(call.args[0]) for call in load.call_args_list]
    assert result.get("success") is True, result
    assert [p.parent for p in loaded] == [box.tmpfiles] and loaded[0].suffix == ".hdr"
    assert box.escaped == []
    assert not [n for n in set(os.listdir(tempfile.gettempdir())) - system if n.endswith(".hdr")]
    assert not box.root.exists()


# ------------------------------------------------- the Sketchfab status check ----


@pytest.mark.parametrize("toggle", [False, True])
def test_the_sketchfab_status_makes_a_request_only_with_the_toggle_on(toggle):
    scene = addon.bpy.context.scene
    with (
        Sandbox(lambda call: _json({"username": "someone"})) as box,
        mock.patch.object(scene, "blendermcp_use_sketchfab", toggle, create=True),
    ):
        response = addon.BlendMCPServer()._execute_command_internal(
            {"type": "get_sketchfab_status", "params": {}}
        )
    assert response["result"]["enabled"] is toggle
    assert [c.url for c in box.calls] == (["https://api.sketchfab.com/v3/me"] if toggle else [])


# ------------------------------------------------------- the Hunyuan3D job poll ----


def test_the_hunyuan_poll_reaches_the_service_and_returns_its_reply():
    body = {"Response": {"Status": "DONE"}}
    _, box, result = targets.run_provider(4, 200, json.dumps(body).encode())
    assert [c.method for c in box.calls] == ["POST"]
    assert box.calls[0].url.startswith("https://hunyuan.tencentcloudapi.com")
    assert result == body


@pytest.mark.parametrize("body", [b"[]", b"null", b"3", b'"DONE"'])
def test_a_hunyuan_job_status_that_is_not_an_object_is_an_error(body):
    _, box, result = targets.run_provider(4, 200, body)
    assert len(box.calls) == 1
    assert "not a JSON object" in result["error"]
