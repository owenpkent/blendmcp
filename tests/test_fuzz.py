"""The fuzz harness, run as tests.

Three layers, cheapest first. Every committed seed is replayed through its
target, so a target that stops loading or a regression on a known input fails
the pull request that caused it. Each target then takes random and mutated
bytes. Last, the oracles are driven with structured values that random bytes
would take a long time to reach. See docs/fuzzing.md.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from blendmcp import addon
from fuzz import fakes, targets
from fuzz.seeds import SEEDS, _zip

NAMES = sorted(targets.TARGETS)

# ----------------------------------------------------------------- seeds ----


def test_every_target_has_seeds():
    assert set(SEEDS) == set(targets.TARGETS)
    assert all(SEEDS[name] for name in NAMES)


@pytest.mark.parametrize(
    ("name", "index"),
    [(name, index) for name in NAMES for index in range(len(SEEDS[name]))],
    ids=lambda value: str(value),
)
def test_seed_replays(name, index):
    targets.TARGETS[name](SEEDS[name][index])


@pytest.mark.parametrize("name", NAMES)
def test_a_target_does_not_pile_up_mock_calls(name):
    # A mock keeps every call made on it: over a long run that is memory per input.
    fakes.reset_fake_bpy()
    for seed in SEEDS[name]:
        targets.TARGETS[name](seed)
    assert [len(m.mock_calls) for m in fakes.fake_mocks()] == [0] * len(fakes.fake_mocks())
    # A real mapping, not a mock: a dict from the fake, or the real library's own type
    # when `requests` was loaded first.
    assert isinstance(addon.REQ_HEADERS, Mapping)


def test_command_table_matches_the_addon():
    """A command type added to addon.py must be added to the target's table."""
    source = Path(addon.__file__).read_text(encoding="utf-8")
    pairs = re.findall(r'"(\w+)":\s+self\.(\w+)', source)
    dispatched = {kind: method for kind, method in pairs if kind != "result"}
    assert dispatched, "no dispatch table found in addon.py"
    assert dispatched == targets.COMMAND_TYPES


# ----------------------------------------------------------------- bytes ----

_TOKENS = [
    b'"', b"'", b"\\", b"\n", b"\x00", b"\x1f", b"{", b"}", b"[", b"]", b"?", b"#", b"@",
    b"://", b"https://", b"http://", b"..", b"/", b"\\\\", b"//", b"null", b"NaN", b"1e999",
    b'"status"', b'"type"', b'"params"', b"PK\x03\x04", b"PK\x01\x02", b"PK\x05\x06", b"\xff",
    b"\xed\xa0\x80",
]  # fmt: skip


@st.composite
def _mutated(draw, name):
    """A seed with a few bytes inserted, removed or swapped for a token."""
    data = bytearray(draw(st.sampled_from(SEEDS[name])))
    for _ in range(draw(st.integers(0, 4))):
        position = draw(st.integers(0, len(data)))
        kind = draw(st.integers(0, 2))
        if kind == 0:
            data[position:position] = draw(st.binary(max_size=8))
        elif kind == 1:
            del data[position : position + draw(st.integers(1, 8))]
        else:
            data[position:position] = draw(st.sampled_from(_TOKENS))
    return bytes(data)


@pytest.mark.parametrize("name", NAMES)
def test_target_takes_any_bytes(name):
    @given(st.one_of(st.binary(max_size=512), _mutated(name)))
    def run(data):
        targets.TARGETS[name](data)

    run()


# ------------------------------------------------------------- structured ----

# Any text at all, lone surrogates included.
_any_text = st.text(st.characters(exclude_categories=()), max_size=40)
_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(max_size=20),
    lambda children: st.lists(children, max_size=4)
    | st.dictionaries(st.text(max_size=8), children, max_size=4),
    max_leaves=12,
)  # fmt: skip


def _cut(stream: bytes, cuts: list[int]) -> list[bytes]:
    chunks, position = [], 0
    for size in cuts:
        chunks.append(stream[position : position + size])
        position += size
    chunks.append(stream[position:])
    return chunks


_cuts = st.lists(st.integers(1, 64), max_size=30)


@given(
    status=st.sampled_from(["success", "error", "ok", None]),
    payload=_json,
    message=st.text(max_size=20),
    cuts=_cuts,
)
def test_a_reply_reads_the_same_however_it_arrives(status, payload, message, cuts):
    body = {"result": payload}
    if status is not None:
        body["status"] = status
    if status == "error":
        body["message"] = message
    targets.check_reply(_cut(json.dumps(body).encode(), cuts))


@given(stream=st.binary(max_size=200), cuts=_cuts)
def test_a_garbled_reply_is_a_plain_error(stream, cuts):
    targets.check_reply(_cut(stream, cuts))


_params = st.one_of(
    st.dictionaries(
        st.sampled_from(["name", "code", "uid", "object_name", "location", "primitive_type", "x"]),
        _json,
        max_size=4,
    ),
    _json,
)


@given(
    kind=st.one_of(st.sampled_from(sorted(targets.COMMAND_TYPES)), st.text(max_size=12)),
    params=_params,
    drop_params=st.booleans(),
    cuts=_cuts,
)
def test_a_command_gets_one_answer_however_it_arrives(kind, params, drop_params, cuts):
    body = {"type": kind}
    if not drop_params:
        body["params"] = params
    targets.check_command(_cut(json.dumps(body).encode(), cuts))


@given(kind=st.sampled_from(sorted(targets.COMMAND_TYPES)), cuts=_cuts)
def test_every_known_command_with_no_params_is_served_or_refused(kind, cuts):
    targets.check_command(_cut(json.dumps({"type": kind, "params": {}}).encode(), cuts))


_VENDOR_KEYS = [
    "results", "uid", "name", "user", "username", "license", "label", "faceCount",
    "isDownloadable", "thumbnails", "images", "url", "width", "height", "type",
    "download_count", "categories", "Response", "Status", "JobId", "model_mesh", "list",
]  # fmt: skip
_vendor_value = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12)
    | st.sampled_from(["https://cdn.example/thumb.png", "abc123", "../x"]),
    lambda children: st.lists(children, max_size=3)
    | st.dictionaries(st.sampled_from(_VENDOR_KEYS), children, max_size=5),
    max_leaves=10,
)  # fmt: skip


@given(
    kind=st.integers(0, 7),
    status=st.sampled_from([200, 200, 200, 401, 404, 500]),
    payload=st.dictionaries(st.sampled_from(_VENDOR_KEYS), _vendor_value, max_size=6)
    | st.dictionaries(st.text(max_size=6), _vendor_value, max_size=25),
)
def test_a_vendor_reply_gives_the_documented_shape_or_an_error(kind, status, payload):
    targets.check_provider(kind, status, json.dumps(payload).encode())


_member = st.one_of(
    st.text(st.characters(exclude_categories=("Cs",)), min_size=1, max_size=30),
    st.sampled_from(["../x.gltf", "..\\x.gltf", "/abs/x.gltf", "C:\\x.gltf", "a/../../x.obj",
                     "model.glb", "CON.gltf", "dir/", "a:b.fbx", "x.GLTF", " .obj",
                     "scene.gltf", "model.obj", "a..b.glb", "\\\\host\\share\\x.gltf"]),
)  # fmt: skip


@given(names=st.lists(_member, max_size=5, unique=True))
def test_an_archive_never_writes_outside_its_folder(names):
    try:
        blob = _zip({name: b"data" for name in names})
    except (UnicodeEncodeError, ValueError):
        assume(False)
    targets.check_archive(blob)


_segment = st.sampled_from(["a", "b c", "tex", "x.png", "scene.bin", "con2", "é", "A1"])


@given(
    includes=st.dictionaries(
        st.lists(_segment, min_size=1, max_size=3).map("/".join),
        st.just({"url": "https://dl.polyhaven.org/f"}),
        max_size=4,
    ),
    leaf=st.sampled_from(["model.gltf", "m.gltf", "a b.gltf", ""]),
)
def test_a_polyhaven_listing_of_plain_names_stays_in_its_folder(includes, leaf):
    targets.check_polyhaven_files(
        targets.polyhaven_files("https://dl.polyhaven.org/file/" + leaf, includes)
    )


@given(
    ident=st.one_of(
        _any_text.map(lambda text: text.replace("\x00", "")),
        st.sampled_from(["a/b", "../x", "x?y", "x#z", "@evil.example", "x\\y", "%2e%2e", ".."]),
    ),
    kind=st.sampled_from(targets._ID_KINDS),
)
def test_an_id_never_changes_the_host_or_sends_a_token_elsewhere(ident, kind):
    targets.check_ids(kind, ident)


_corner = st.tuples(*[st.floats(-1e6, 1e6)] * 3)


@given(
    corners=st.lists(_corner, max_size=16),
    target=st.one_of(
        st.floats(1e-6, 1e6), st.sampled_from([0.0, -1.0, float("nan"), float("inf")])
    ),
)
@example(corners=[(0.0, 0.0, 0.0)], target=2.0)
def test_size_normalisation_makes_the_largest_side_the_target(corners, target):
    targets.check_bounds(corners, target)


@given(
    corners=st.lists(
        st.tuples(*[st.floats(allow_nan=True, allow_infinity=True)] * 3), min_size=1, max_size=8
    ),
    target=st.floats(allow_nan=True, allow_infinity=True),
)
def test_size_helpers_do_not_raise_on_any_float(corners, target):
    targets.check_bounds(corners, target)


@pytest.mark.parametrize("off", [0.5, 1.001, 2.0])
def test_the_size_oracle_still_notices_a_wrong_factor(monkeypatch, off):
    right = addon._normalization_scale
    monkeypatch.setattr(addon, "_normalization_scale", lambda *sizes: right(*sizes) * off)
    for target in (2.0, 1.7976931348623157e308):
        with pytest.raises(targets.OracleFailure):
            targets.check_bounds([(0.0, 0.0, 0.0), (4.0, 1.0, 1.0)], target)


_color_item = st.one_of(
    st.floats(allow_nan=True, allow_infinity=True),
    st.integers(-5, 5),
    st.integers(),
    st.none(),
    st.booleans(),
    st.text(max_size=5),
    st.lists(st.integers(), max_size=2),
)


@given(value=st.none() | _color_item | st.lists(_color_item, max_size=5) | _json)
def test_a_colour_is_four_components_in_range_or_a_value_error(value):
    targets.check_rgba(value)


_number = st.one_of(
    st.integers(-5, 300), st.integers(), st.floats(allow_nan=True, allow_infinity=True)
)


@given(value=st.none() | st.lists(_number, max_size=5))
def test_a_bbox_is_a_list_of_ints_or_a_value_error(value):
    targets.check_bbox(value)


_version_part = st.integers(0, 12)
_version_text = st.lists(_version_part, min_size=1, max_size=4).map(
    lambda parts: ".".join(map(str, parts))
)


@given(
    server_version=_version_text | st.text(max_size=8),
    addon_version=st.none()
    | st.lists(_version_part | st.floats(allow_nan=True, allow_infinity=True), max_size=4)
    | st.text(max_size=6)
    | st.integers(),
)
def test_an_addon_is_only_flagged_when_it_is_older(server_version, addon_version):
    targets.check_staleness(server_version, addon_version)


@given(
    server_parts=st.lists(_version_part, min_size=1, max_size=4),
    addon_parts=st.lists(_version_part, min_size=1, max_size=4),
)
def test_a_missing_trailing_zero_is_the_same_version(server_parts, addon_parts):
    targets.check_staleness(".".join(map(str, server_parts)), addon_parts)


_name_chars = st.sampled_from(list("0123456789.-+_ \t\u0664\u00bd\uff11abc"))


@given(name=st.text(_name_chars, max_size=8) | _any_text)
def test_only_dotted_digits_are_a_blender_version(name):
    targets.check_version_key(name)


@given(
    names=st.lists(
        st.lists(st.sampled_from(list("0123456789.-_a ")), min_size=1, max_size=6).map("".join),
        max_size=6,
    ),
    legacy=st.sampled_from([b"", b'x = {"name": "BlendMCP"}', b"# mine", b"\xff\xfe"]),
)
def test_installing_touches_only_the_version_folders_and_our_files(names, legacy):
    targets.check_install(names, legacy)


# ------------------------------------------- uids and vendor-supplied file names ----

_HOSTILE_UIDS = [
    "../../../../evil", "..\\..\\..\\..\\evil", "a/b", "x?y=1", "x#frag", "/abs/evil", "x y",
]  # fmt: skip


@given(uid=st.sampled_from(_HOSTILE_UIDS))
def test_a_model_uid_that_is_not_a_token_makes_no_request(uid):
    targets.check_uid_strict(uid)


@given(uid=st.sampled_from(["../../../evil", "..\\..\\..\\evil"]))
def test_a_model_uid_cannot_write_outside_the_unpack_folder(uid):
    targets.check_uid_writes(uid)


@given(
    path=st.sampled_from(["../../evil.bin", "..\\..\\evil.bin", "/abs/evil.bin", "C:\\evil.bin"])
)
def test_a_polyhaven_include_path_cannot_leave_the_download_folder(path):
    targets.check_polyhaven_include_strict(path)


_HOSTILE_URLS = [
    "http://cdn.example/x.zip", "ftp://cdn.example/x.zip", "file:///etc/passwd",
    "cdn.example/x.zip", "//cdn.example/x.zip", "javascript:alert(1)", "", "https://",
    "https://[::1", "HTTP://cdn.example/x",
]  # fmt: skip


@given(url=st.sampled_from(_HOSTILE_URLS))
def test_a_vendor_url_that_is_not_https_is_refused_and_never_requested(url):
    targets.check_vendor_url_refused(url)


_REDIRECT_TARGETS = _HOSTILE_URLS + [
    "http://127.0.0.1:9876/", "http://169.254.169.254/latest/meta-data/", "http:/x", "https:x",
    "https://cdn.example/final", "/final", "//other.example/final", "?q=1", "  http://x", "\thttp://x",
]  # fmt: skip


@given(
    site=st.sampled_from(targets.REDIRECT_SITES),
    location=st.sampled_from(_REDIRECT_TARGETS) | _any_text,
    code=st.sampled_from([301, 302, 303, 307, 308]),
)
def test_a_download_follows_a_redirect_only_to_https(site, location, code):
    targets.check_redirect(site, location, code)


@given(ident=st.sampled_from(["../x", "a/b", "x?y", "", "x y", "a" * 200, "..\\..\\x"]))
def test_an_id_that_is_not_a_token_is_refused_before_any_request(ident):
    for kind in targets._ID_KINDS:
        assert targets.run_ids(kind, ident).calls == [], kind
