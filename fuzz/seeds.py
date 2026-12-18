"""Seed inputs for every target, built in code.

Nothing here is a file of unknown origin: each seed is written out below, so the
corpus is reproducible and anyone can read what it holds. Add a seed whenever a
finding is fixed, next to the unit test that carries the same input.
"""

from __future__ import annotations

import io
import json
import struct
import warnings
import zipfile

from fuzz.targets import good_zip


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # two names that normalise to one
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, content in members.items():
                zf.writestr(zipfile.ZipInfo(name), content)
    return buffer.getvalue()


def _relabelled(blob: bytes, method: int | None = None, flags: int | None = None) -> bytes:
    """A zip with every member's compression method or flag bits overwritten, in
    the local headers and in the central directory."""
    data = bytearray(blob)
    for signature, method_at, flags_at in ((b"PK\x03\x04", 8, 6), (b"PK\x01\x02", 10, 8)):
        position = data.find(signature)
        while position != -1:
            if method is not None:
                data[position + method_at : position + method_at + 2] = struct.pack("<H", method)
            if flags is not None:
                data[position + flags_at : position + flags_at + 2] = struct.pack("<H", flags)
            position = data.find(signature, position + 4)
    return bytes(data)


def _cut(size: int, payload: bytes) -> bytes:
    """A stream seed: byte 0 is the piece size, the rest is the stream."""
    return bytes([size]) + payload


def _json(value) -> bytes:
    return json.dumps(value).encode()


# ---------------------------------------------------------------------- reply ----

_OK = _json({"status": "success", "result": {"name": "Cube", "dimensions": [2, 2, 2]}})
_ERR = _json({"status": "error", "message": "Object 'Cube' not found"})

REPLY = [
    _cut(0, _OK),
    _cut(1, _OK),
    _cut(7, _OK),
    _cut(0, _ERR),
    _cut(3, _ERR),
    _cut(0, _json({"status": "error"})),
    _cut(0, _json({"status": "success"})),
    _cut(0, _json({"result": [1, 2, 3]})),
    _cut(0, _json({"status": "success", "result": None})),
    _cut(0, b"[1, 2, 3]"),
    _cut(0, b"null"),
    _cut(0, b"12"),
    _cut(5, b"12 34"),
    _cut(0, b""),
    _cut(0, _OK[: len(_OK) // 2]),
    _cut(0, _OK + _OK),
    _cut(9, _OK + b" trailing"),
    _cut(0, b"\xff\xfe" + _OK),
    _cut(4, '{"status": "success", "result": {"name": "caf\u00e9"}}'.encode()),
    _cut(0, b"[" * 5000 + b"]" * 5000),
    _cut(0, b'{"status": "success", "result": NaN}'),
    _cut(0, _json({"status": "success", "result": {"deep": [[[[1]]]]}, "extra": "x" * 20000})),
]  # fmt: skip

# A character cut in two by a chunk boundary: the first piece ends inside it.
_ACCENTED = '{"status": "success", "result": {"name": "caf\u00e9"}}'.encode()
REPLY.append(_cut(_ACCENTED.index("\u00e9".encode()) + 1, _ACCENTED))

# -------------------------------------------------------------------- command ----


def _command(kind, params=None, **extra) -> bytes:
    body = {"type": kind, **extra}
    if params is not None:
        body["params"] = params
    return _json(body)


COMMAND = [
    # A bare number cut into pieces: each piece is a JSON value of its own.
    _cut(8, b"3" * 77),
    _cut(0, _command("get_scene_info")),
    _cut(1, _command("get_scene_info", {})),
    _cut(5, _command("add_primitive", {"primitive_type": "CUBE", "location": [0, 0, 0]})),
    _cut(0, _command("get_addon_version")),
    _cut(0, _command("get_polyhaven_status")),
    _cut(0, _command("set_material", {"object_name": "Cube", "color": [1, 0, 0, 1]})),
    _cut(0, _command("execute_code", {"code": "print(1)"})),
    _cut(8, _command("download_sketchfab_model", {"uid": "abc", "normalize_size": True})),
    _cut(0, _command("no_such_command", {})),
    _cut(0, _command("get_scene_info", {"unexpected": 1})),
    _cut(0, _command("add_primitive", [1, 2])),
    _cut(0, _json({"type": "add_primitive", "params": None})),
    _cut(0, _command(["list"], {})),
    _cut(0, _json({"params": {}})),
    _cut(0, b"[1, 2]"),
    _cut(0, b"null"),
    _cut(0, b"5"),
    _cut(0, b'"text"'),
    _cut(0, b""),
    _cut(0, b"{"),
    _cut(0, _command("get_scene_info")[:-3]),
    _cut(0, _command("get_scene_info") + _command("get_scene_info")),
    _cut(0, b"\xff" + _command("get_scene_info")),
    _cut(3, '{"type": "execute_code", "params": {"code": "x = \u00e9"}}'.encode()),
    _cut(2, _command("execute_code", {"code": "x = '\u00e9'"})),
]  # fmt: skip

# A whole reply that fills one 8192-byte read exactly, then junk in the next read.
REPLY.append(b"\x00" + b'{"result": "ok"}'.ljust(8192) + b"x")

# ------------------------------------------------------------------- provider ----

_OK_STATUS, _UNAUTHORISED, _MISSING, _FAILED = 0, 3, 4, 5
_ASSETS = {f"asset{i}": {"name": f"Asset {i}", "type": 2, "download_count": i} for i in range(25)}
_MODEL = {
    "name": "Chair",
    "user": {"username": "someone"},
    "thumbnails": {
        "images": [
            {"url": "https://cdn.example/small.png", "width": 200},
            {"url": "https://cdn.example/thumb.png", "width": 640},
        ]
    },
}


# URLs a vendor reply could name that must not be fetched.
_NOT_HTTPS = [
    "http://cdn.example/x.zip", "ftp://cdn.example/x.zip", "file:///etc/passwd",
    "//cdn.example/x.zip", "cdn.example/x.zip", "javascript:alert(1)", "https://", "", "htg",
]  # fmt: skip


def _call(kind: int, status: int, body: bytes) -> bytes:
    return bytes([kind, status]) + body


PROVIDER = [
    # A preview whose chosen thumbnail URL is not https: an error, and no request to it.
    _call(
        3,
        _OK_STATUS,
        _json(
            {
                "name": "Chair",
                "user": {"username": "someone"},
                "thumbnails": {
                    "images": [
                        {"url": "https://cdn.example/small.png", "width": 200},
                        {"url": "htg", "width": 640},
                    ]
                },
            }
        ),
    ),
    _call(0, _OK_STATUS, _json({"metal": 3, "wood": 9})),
    _call(0, _OK_STATUS, _json([])),
    _call(0, _MISSING, b"Not found"),
    _call(1, _OK_STATUS, _json(_ASSETS)),
    _call(1, _OK_STATUS, _json({})),
    _call(1, _OK_STATUS, _json([1, 2])),
    _call(1, _FAILED, b""),
    _call(2, _OK_STATUS, _json({"results": [{"name": "Chair", "uid": "u1", "faceCount": 12}]})),
    _call(2, _OK_STATUS, _json({"results": {"uid": "x"}})),
    _call(2, _OK_STATUS, _json({"results": [None, 3, "x", {"user": 5}]})),
    _call(2, _OK_STATUS, _json({})),
    _call(2, _OK_STATUS, b"null"),
    _call(2, _OK_STATUS, b"not json"),
    _call(2, _UNAUTHORISED, b"{}"),
    _call(3, _OK_STATUS, _json(_MODEL)),
    _call(3, _OK_STATUS, _json({"thumbnails": {"images": []}})),
    _call(3, _OK_STATUS, _json({"thumbnails": {"images": [{"width": 640}]}})),
    _call(3, _OK_STATUS, _json({"thumbnails": {"images": [3]}})),
    _call(3, _OK_STATUS, _json({"thumbnails": None})),
    _call(3, _MISSING, b""),
    _call(4, _OK_STATUS, _json({"Response": {"Status": "DONE", "ResultFile3Ds": []}})),
    _call(4, _OK_STATUS, b"[]"),
    _call(4, _FAILED, b"oops"),
    _call(2, _OK_STATUS, b"\xff\xfe\x00"),
    # Thumbnail and download URLs that a vendor reply names but are not https.
    *[
        _call(3, _OK_STATUS, _json({"thumbnails": {"images": [{"url": url, "width": 640}]}}))
        for url in _NOT_HTTPS
    ],
    *[_call(5, _OK_STATUS, _json({"gltf": {"url": url}})) for url in _NOT_HTTPS],
    _call(5, _OK_STATUS, _json({"gltf": {"url": "https://cdn.example/model.zip"}})),
    _call(5, _OK_STATUS, _json({"gltf": {"url": 3}})),
    _call(5, _OK_STATUS, _json({"gltf": {}})),
    _call(5, _OK_STATUS, _json({"gltf": {"url": "https://[::1"}})),
    _call(5, _UNAUTHORISED, b"{}"),
    _call(5, _OK_STATUS, b"null"),
    # The two Hyper3D imports: the download URL the reply names must be https.
    *[_call(6, _OK_STATUS, _json({"model_mesh": {"url": url}})) for url in _NOT_HTTPS],
    *[
        _call(7, _OK_STATUS, _json({"list": [{"name": "m.glb", "url": url}]}))
        for url in _NOT_HTTPS
    ],
    _call(6, _OK_STATUS, _json({"model_mesh": {"url": "https://cdn.example/m.glb"}})),
    _call(7, _OK_STATUS, _json({"list": [{"name": "m.glb", "url": "https://cdn.example/m.glb"}]})),
    _call(7, _OK_STATUS, _json({"list": [{"name": "m.obj", "url": "https://cdn.example/m.obj"}]})),
    _call(6, _OK_STATUS, _json({"model_mesh": None})),
    _call(7, _OK_STATUS, _json({"list": None})),
    _call(6, _MISSING, b"not json"),
    _call(7, _FAILED, b""),
]

# A download that redirects (kinds 8 and up, in the order of REDIRECT_SITES). Byte 1
# picks the redirect status; the rest is the Location header. Only an absolute https
# URL may be followed, at every hop.
_REDIRECT_LOCATIONS = [
    "http://cdn.example/x", "ftp://cdn.example/x", "file:///etc/passwd", "http://127.0.0.1:9876/",
    "http://169.254.169.254/latest/meta-data/", "javascript:alert(1)", "https://", "https://[::1",
    "https://cdn.example/final", "/final", "//other.example/final", "", "https://cdn.example/start",
]  # fmt: skip
PROVIDER += [
    bytes([8 + site, code]) + location.encode()
    for site in range(9)
    for code, location in enumerate(_REDIRECT_LOCATIONS)
]

# -------------------------------------------------------------------- archive ----

_GLTF = b'{"asset": {"version": "2.0"}}'


def _model(members: dict[str, bytes]) -> bytes:
    return b"\x00" + _zip(members)


def _listing(file_url: str, includes=None) -> bytes:
    info: dict = {"url": file_url}
    if includes is not None:
        info["include"] = includes
    return b"\x01" + _json({"gltf": {"1k": {"gltf": info}}})


ARCHIVE = [
    b"\x00" + good_zip(),
    _model({"scene.glb": b"glTF"}),
    _model({"model.obj": b"v 0 0 0"}),
    _model({"model.obj": b"v 0 0 0", "model.mtl": b"newmtl x", "tex/a.png": b"png"}),
    _model({"../escape.gltf": _GLTF}),
    _model({"..\\escape.gltf": _GLTF}),
    _model({"a/../../escape.glb": b"glTF"}),
    _model({"/abs/escape.gltf": _GLTF}),
    _model({"C:\\escape.gltf": _GLTF}),
    _model({"C:/escape.obj": b"v"}),
    _model({"a..b.gltf": _GLTF}),
    _model({"folder/": b"", "folder/scene.gltf": _GLTF}),
    _model({"scene.GLTF": _GLTF}),
    _model({"CON.gltf": _GLTF, "nul.obj": b"v"}),
    _model({"a:b.gltf": _GLTF}),
    _model({"readme.txt": b"no model here"}),
    _model({}),
    b"\x00" + _relabelled(good_zip(), method=99),
    b"\x00" + _relabelled(good_zip(), flags=0x1),
    b"\x00" + good_zip()[:60],
    b"\x00PK\x05\x06" + b"\x00" * 18,
    b"\x00not a zip at all",
    b"\x00",
    b"",
    _listing("https://dl.polyhaven.org/file/model.gltf"),
    _listing(
        "https://dl.polyhaven.org/file/model.gltf",
        {"textures/diff.png": {"url": "https://dl.polyhaven.org/file/diff.png"}},
    ),
    _listing("https://dl.polyhaven.org/file/", {}),
    _listing("https://dl.polyhaven.org/file/model.gltf", {"a.bin": 3}),
    _listing("https://dl.polyhaven.org/file/model.gltf", {"a b/c.bin": {"url": "https://x/y"}}),
    *[_listing(url) for url in _NOT_HTTPS],
    *[
        _listing("https://dl.polyhaven.org/file/model.gltf", {"textures/diff.png": {"url": url}})
        for url in _NOT_HTTPS
    ],
    # The main file's name comes from the URL path: no query, and a backslash separates.
    _listing("https://dl.polyhaven.org/file/model.gltf?token=1#frag"),
    _listing("https://dl.polyhaven.org/file/..\\..\\evil.gltf"),
    _listing("https://dl.polyhaven.org/file/../../evil.gltf"),
    _listing("https://dl.polyhaven.org/file/.."),
    _listing("https://dl.polyhaven.org/file/%2e%2e%5cevil.gltf"),
    _listing("https://dl.polyhaven.org"),
    b"\x01" + _json({"gltf": {}}),
    b"\x01" + _json([1, 2]),
    b"\x01" + b"{",
]

# ------------------------------------------------------------------------ ids ----

_KIND = {
    "preview": 0, "download": 1, "polyhaven": 2, "rodin": 3, "import_fal": 4, "import_main": 5,
}


def _id(kind: str, ident: str) -> bytes:
    return bytes([_KIND[kind]]) + ident.encode("utf-8")


IDS = [
    _id(kind, ident)
    for kind in _KIND
    for ident in (
        "abc123def456", "a/b", "../x", "x?y=z", "x#frag", "@evil.example", "evil.example/",
        "x\\y", "%2e%2e", "a b", "caf\u00e9", "\u202e", "x\r\nHost: evil", "", "a" * 300, "..",
        "3f2b8c1e-9d4a-4c1b-8f6e-1a2b3c4d5e6f", "brown_planks_03", "..\\..\\evil", "x.glb",
    )
]  # fmt: skip

# --------------------------------------------------------------------- bounds ----


def _floats(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


_CUBE = [c for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-1.0, 1.0) for c in (x, y, z)]
BOUNDS = [
    _floats(*_CUBE, 1.0),
    _floats(*_CUBE, 4.5),
    _floats(*_CUBE, 0.1),
    _floats(*_CUBE, 0.0),
    _floats(*_CUBE, -2.0),
    _floats(*_CUBE, float("nan")),
    _floats(*_CUBE, float("inf")),
    _floats(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0),
    _floats(3.0, 3.0, 3.0, 2.0),
    _floats(1e-200, 1e-200, 1e-200, 1e200, 1e200, 1e200, 1.0),
    # The largest float as the target: size times factor rounds up to infinity.
    _floats(0.0, 0.0, 0.0, 2.5745249310524458e266, 0.0, 0.0, 1.7976931348623157e308),
    _floats(float("nan"), 0.0, 0.0, 1.0, 1.0, 1.0, 1.0),
    _floats(float("inf"), 0.0, 0.0, float("-inf"), 1.0, 1.0, 1.0),
    _floats(2.0),
    b"",
    b"\x01\x02\x03",
]

# ----------------------------------------------------------------------- args ----

ARGS = [
    b"null",
    b"[1, 0, 0]",
    b"[0.2, 0.4, 0.6, 1]",
    b"[1, 0, 0, 0.5, 1]",
    b"[2, 0, 0]",
    b"[-0.1, 0, 0]",
    b'[null, 1, 1]',
    b'["0.5", 1, 1]',
    b'["x", 1, 1]',
    b"[[1], 1, 1]",
    b"[NaN, 0, 0]",
    b"[0, 0, Infinity]",
    b"[1e999, 0, 0]",
    b"[true, false, true]",
    b'"red"',
    b'{"r": 1}',
    b"[1, 2, 3]",
    b"[1.5, 2.5, 3.5]",
    b"[10, 20, 30]",
    b"[0, 1, 2]",
    b"[1e999, 1.0, 2.0]",
    b"[0.5, 1" + b"0" * 400 + b"]",  # an integer too large for a float
    b"[0.0, 1.0, 2.0]",
    b"[]",
    b'["1.4.4", [1, 4, 4]]',
    b'["1.4.4", [1, 4]]',
    b'["1.4.0", [1, 4]]',
    b'["1.4", [1, 4, 0]]',
    b'["1.4.4", [1, 3, 9]]',
    b'["1.4.4", [1, 5, 0]]',
    b'["1.4.4", null]',
    b'["1.4.4", "1.4.4"]',
    b'["1.4.4", 5]',
    b'["dev", [1, 4, 4]]',
    b'["1.4.4", [1.9, 4, 4]]',
    b'[null, [1]]',
    b"[1, 2, 3, 4]",
]  # fmt: skip

# ------------------------------------------------------------------- versions ----


def _install(legacy: bytes, *names: str) -> bytes:
    return b"\n".join([legacy, *(n.encode("utf-8") for n in names)])


_OURS = b'bl_info = {"name": "BlendMCP"}\n'
VERSIONS = [
    _install(b"", "3.6", "4.2", "4.10", "addons", "config"),
    _install(_OURS, "4.1", "4.2"),
    _install(b"# my own addon\n", "4.2"),
    _install(_OURS, "4.2", "4.2.1", "4.2.1.7", "5"),
    _install(b"", "4.", ".4", "4..2", "-1", "+4.1", " 4.1", "4.1 ", "1_0", "4.1\t"),
    _install(b"", "\u0664.\u0661", "\u00bd", "\u2461", "4.\uff11"),
    _install(b"", "4.01", "04.1", "0", "0.0"),
    _install(b"", "9" * 40 + ".1", "4.2"),
    _install(b"", "CON", "4.2", "nul"),
    # Around the oldest Blender the add-on loads in (3.1): both sides, then old ones only.
    _install(b"", "2.93", "3.0", "3.1", "4.2"),
    _install(_OURS, "2.79", "3", "3.0", "3.0.9"),
    _install(b"", "3.0", "3.1.0"),
    _install(b"\xff\xfe" + _OURS, "4.2"),
    _install(b'"n\x80ame": "BlendMCP"', "4.2"),
    _install(b""),
    b"",
]  # fmt: skip

SEEDS = {
    "reply": REPLY,
    "command": COMMAND,
    "provider": PROVIDER,
    "archive": ARCHIVE,
    "ids": IDS,
    "bounds": BOUNDS,
    "args": ARGS,
    "versions": VERSIONS,
}
