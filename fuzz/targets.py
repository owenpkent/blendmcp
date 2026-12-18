"""Fuzz targets: one function per kind of input blendmcp did not write.

A target takes raw bytes and returns None when the code handled them as
documented. It raises when it did not: `OracleFailure` for a broken guarantee,
and anything else is an exception class the code under test does not promise.

The same functions are driven three ways: by Atheris (coverage-guided, nightly),
by Hypothesis (random bytes and structured values, in the test suite), and by a
replay of the committed seeds (every pull request). The `check_*` helpers hold
the oracles, so the structured tests can reuse them without going through bytes.

The add-on is imported through a fake `bpy` (`fuzz/fakes.py`) and talks to a
scripted fake `requests`, so nothing here needs Blender or the network. Anything
the add-on writes is confined to a scratch folder: its `open` and `os.makedirs`
are swapped for guards that refuse, and record, any path outside that folder. What
bypasses those two (`zipfile.extractall`, `tempfile.NamedTemporaryFile`) is checked
afterwards by listing the case folder: the system temp folder is redirected into it,
and any file that is not inside an unpack folder (a `mkdtemp` result or the folder of
temporary files) counts as having escaped.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import inspect
import io
import json
import logging
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import zipfile
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urljoin, urlsplit

from fuzz.fakes import install_fake_bpy, reset_fake_bpy

install_fake_bpy()

from blendmcp import addon, install_addon, server  # noqa: E402


class OracleFailure(AssertionError):
    """The code returned, but what it returned breaks a guarantee."""


def _expect(condition, message: str) -> None:
    if not condition:
        raise OracleFailure(message)


def _text(raw: bytes) -> str:
    """Bytes as text, keeping every byte: invalid UTF-8 becomes lone surrogates."""
    return raw.decode("utf-8", "surrogateescape")


@contextlib.contextmanager
def quiet():
    """Silence the print and logging calls of the code under test."""
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        logging.disable(previous)


_scratch_root: str | None = None
_cases = 0


def scratch() -> Path:
    """A private folder for the targets that touch the file system."""
    global _scratch_root
    if _scratch_root is None:
        _scratch_root = tempfile.mkdtemp(prefix="blendmcp-fuzz-")
        atexit.register(shutil.rmtree, _scratch_root, True)
    return Path(_scratch_root)


# ------------------------------------------------------------ fake socket ----


class FakeSocket:
    """Hands a prepared byte stream to code that reads a socket, in chosen pieces."""

    def __init__(self, chunks):
        self._chunks = [chunk for chunk in chunks if chunk]
        self.sent: list[bytes] = []
        self.reads: list[int] = []  # the size of each piece really handed out

    def settimeout(self, _seconds) -> None:
        pass

    def sendall(self, payload: bytes) -> None:
        self.sent.append(bytes(payload))

    def recv(self, size: int, flags: int = 0) -> bytes:
        if not self._chunks:
            return b""  # the peer closed the connection
        chunk = self._chunks.pop(0)
        if len(chunk) > size:
            self._chunks.insert(0, chunk[size:])
        self.reads.append(min(len(chunk), size))
        return chunk[:size]

    def close(self) -> None:
        pass


def split_stream(data: bytes) -> list[bytes]:
    """Byte 0 is the piece size (0 means all at once); the rest is the stream."""
    size, stream = (data[0], data[1:]) if data else (0, b"")
    if size == 0:
        return [stream]
    return [stream[i : i + size] for i in range(0, len(stream), size)]


def _json_or_none(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):  # includes JSONDecodeError and UnicodeDecodeError
        return None


def _same(left, right) -> bool:
    """Equality of two JSON values, with NaN equal to itself."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _is_json(raw: bytes) -> bool:
    try:
        json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return False
    return True


# ------------------------------------------------- the add-on's reply (server) ----


def run_reply(chunks):
    """Send one command through the server's connection to a fake add-on that
    answers with `chunks`. Returns ("ok", value) or ("error", exception), and the
    size of each read the server made."""
    sock = FakeSocket(chunks)
    connection = server.BlenderConnection("localhost", 0, sock=sock)
    connection.connect = lambda timeout=5.0: False  # never reach for a real socket
    with quiet():
        try:
            value = connection.send_command("get_scene_info", {"probe": 1})
        except Exception as exc:
            _expect(
                type(exc) is Exception,
                f"send_command raised {type(exc).__name__}, not the plain Exception it documents",
            )
            _expect(str(exc) != "", "an error with no message")
            _expect(connection.sock is None, "a failed exchange left the socket in place")
            return "error", exc, sock.reads
    _expect(len(sock.sent) == 1, "the command was not sent exactly once")
    sent = json.loads(sock.sent[0].decode("utf-8"))
    _expect(
        sent == {"type": "get_scene_info", "params": {"probe": 1}}, "the command was altered"
    )
    return "ok", value, sock.reads


def check_reply(chunks) -> None:
    """The add-on's reply, arriving in pieces.

    A reply that is one JSON object with status other than "error" gives its
    "result" however it was cut. A reply with status "error" gives an error. Any
    other outcome must still be the plain Exception or a result that the stream
    really carried up to the end of some read.
    """
    chunks = [c for c in chunks if c]
    stream = b"".join(chunks)
    outcome, value, reads = run_reply(chunks)
    whole = _json_or_none(stream)
    if isinstance(whole, dict):
        if whole.get("status") == "error":
            _expect(outcome == "error", "an error reply was returned as a result")
            _expect(
                str(whole.get("message", "Unknown error from Blender")) in str(value),
                "the add-on's error message was lost",
            )
        else:
            _expect(outcome == "ok", f"a complete reply was refused: {value}")
            _expect(_same(value, whole.get("result", {})), "the result differs from the reply")
        return
    if outcome == "ok":
        # Only a prefix that is itself a whole reply can be answered, and only where a
        # read ended: a chunk larger than the read size arrives in several reads.
        position, carried = 0, False
        for size in reads:
            position += size
            prefix = _json_or_none(stream[:position])
            if isinstance(prefix, dict) and prefix.get("status") != "error":
                carried = carried or _same(value, prefix.get("result", {}))
        _expect(carried, "a result that no prefix of the reply carried")


def reply(data: bytes) -> None:
    """The add-on's reply on the socket, arriving in pieces (byte 0 is the piece size)."""
    check_reply(split_stream(data))


# ------------------------------------------------- the server's incoming command ----

# Command type -> the add-on method that serves it. A test compares this table with
# the dispatch table in addon.py, so a new command cannot slip past the target.
COMMAND_TYPES = {
    "get_scene_info": "get_scene_info",
    "get_object_info": "get_object_info",
    "get_viewport_screenshot": "get_viewport_screenshot",
    "get_addon_version": "get_addon_version",
    "execute_code": "execute_code",
    "add_primitive": "add_primitive",
    "modify_object": "modify_object",
    "delete_object": "delete_object",
    "set_material": "set_object_material",
    "duplicate_object": "duplicate_object",
    "batch_edit": "batch_edit",
    "get_polyhaven_status": "get_polyhaven_status",
    "get_hyper3d_status": "get_hyper3d_status",
    "get_sketchfab_status": "get_sketchfab_status",
    "get_hunyuan3d_status": "get_hunyuan3d_status",
    "get_polyhaven_categories": "get_polyhaven_categories",
    "search_polyhaven_assets": "search_polyhaven_assets",
    "download_polyhaven_asset": "download_polyhaven_asset",
    "set_texture": "set_texture",
    "create_rodin_job": "create_rodin_job",
    "poll_rodin_job_status": "poll_rodin_job_status",
    "import_generated_asset": "import_generated_asset",
    "search_sketchfab_models": "search_sketchfab_models",
    "get_sketchfab_model_preview": "get_sketchfab_model_preview",
    "download_sketchfab_model": "download_sketchfab_model",
    "create_hunyuan_job": "create_hunyuan_job",
    "poll_hunyuan_job_status": "poll_hunyuan_job_status",
    "import_generated_asset_hunyuan": "import_generated_asset_hunyuan",
}
_NOT_HANDLERS = {
    "start", "stop", "execute_command", "get_tencent_cloud_sign_headers",
}  # fmt: skip


def _stubbed_server():
    """An add-on server whose handlers record the call instead of touching Blender.

    Each stub binds the arguments to the real method's signature first, so a call
    with the wrong parameters fails the way it would in Blender: with TypeError.
    """
    instance = addon.BlendMCPServer()
    instance.running = True
    calls: list[tuple[str, dict]] = []
    for name, _member in inspect.getmembers(addon.BlendMCPServer, inspect.isfunction):
        if name.startswith("_") or name in _NOT_HANDLERS:
            continue
        signature = inspect.signature(getattr(instance, name))

        def stub(*args, _name=name, _signature=signature, **kwargs):
            _signature.bind(*args, **kwargs)
            calls.append((_name, kwargs))
            return {"stub": _name}

        setattr(instance, name, stub)
    return instance, calls


def run_command_stream(chunks):
    """Feed `chunks` to the add-on's client handler. Returns the responses it sent
    (each parsed from JSON) and the handler calls it made."""
    instance, calls = _stubbed_server()
    client = FakeSocket(chunks)
    with quiet(), mock.patch.object(
        addon.bpy.app.timers, "register", lambda fn, first_interval=0.0: fn()
    ):
        instance._handle_client(client)
    reset_fake_bpy()
    responses = []
    for payload in client.sent:
        try:
            responses.append(json.loads(payload.decode("utf-8")))
        except ValueError as exc:
            raise OracleFailure(f"a response that is not JSON: {payload[:80]!r}") from exc
    return responses, calls


def check_command_response(response, command) -> None:
    _expect(isinstance(response, dict), "a response that is not an object")
    status = response.get("status")
    _expect(status in ("success", "error"), f"status {status!r}")
    if status == "error":
        _expect(isinstance(response.get("message"), str), "an error with no message text")
        return
    _expect("result" in response, "a success with no result")
    # A success means a handler ran: the command was a known type with usable params.
    _expect(isinstance(command, dict), "a command that is not an object was served")
    kind = command.get("type")
    _expect(kind in COMMAND_TYPES, f"an unknown command type {kind!r} succeeded")
    _expect(
        response["result"] == {"stub": COMMAND_TYPES[kind]},
        f"{kind!r} was served by {response['result']!r}",
    )


def check_command(chunks) -> None:
    """A command arriving in pieces.

    Every response is a well-formed JSON object. When the stream is one complete
    ASCII JSON value (what the server's `json.dumps` produces), exactly one
    response comes back whatever the cut, and it is a success only for a known
    command type whose parameters fit the handler.
    """
    chunks = [c for c in chunks if c]
    stream = b"".join(chunks)
    responses, calls = run_command_stream(chunks)
    for response in responses:
        _expect(isinstance(response, dict), "a response that is not an object")
        _expect(response.get("status") in ("success", "error"), "a response with no status")
    if not (stream.isascii() and _is_json(stream)):
        return
    sent = json.loads(stream.decode("ascii"))
    if isinstance(sent, (int, float)) and not isinstance(sent, bool):
        # A bare number is the one JSON value whose prefix is also a value ("33"
        # is "3" and then "3"), so how many answers it gets depends on the cut.
        # The server only ever sends objects, which have no such prefix.
        return
    _expect(len(responses) == 1, f"{len(responses)} responses to one command")
    check_command_response(responses[0], sent)
    if responses[0]["status"] == "success":
        _expect(len(calls) == 1, "a success without exactly one handler call")
        wanted = {} if sent["type"] == "get_polyhaven_status" else sent.get("params", {})
        _expect(calls[0][1] == wanted, "the handler got other parameters than the command carried")
    else:
        _expect(not calls, "an error response after a handler already ran")


def command(data: bytes) -> None:
    """A command from the server on the add-on's socket (byte 0 is the piece size)."""
    check_command(split_stream(data))


# --------------------------------------------------------- the sandboxed add-on ----


class FakeResponse:
    """What `requests.get` and `requests.post` return, scripted."""

    def __init__(self, status: int = 200, content: bytes = b"", headers=None):
        self.status_code = status
        self.content = content
        self.headers = headers or {}
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def json(self):
        try:
            return json.loads(self.content.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise json.JSONDecodeError(str(exc), "", 0) from exc

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise FakeHTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 1):
        for start in range(0, len(self.content), max(chunk_size, 1)):
            yield self.content[start : start + chunk_size]

    def __repr__(self) -> str:
        return f"<Response [{self.status_code}]>"


class FakeHTTPError(Exception):
    pass


class FakeTimeout(Exception):
    pass


_REDIRECTS = (301, 302, 303, 307, 308)


class Sandbox:
    """One scripted run of the add-on: fake network, fake Blender, confined files."""

    def __init__(self, route):
        global _cases
        _cases += 1
        self.route = route
        self.calls: list[SimpleNamespace] = []
        self.imports: list[SimpleNamespace] = []
        self.violations: list[str] = []
        self.root = scratch() / f"case-{_cases}"
        self.work = self.root / "a" / "b" / "work"
        # Temporary files (NamedTemporaryFile) and unpack folders (mkdtemp) are made
        # in the work folder; everything else in it, and everything above it, is an escape.
        self.tmpfiles = self.work / "tmpfiles"
        self.tmpfiles.mkdir(parents=True)
        self.unpacks: list[Path] = [self.tmpfiles]
        self._real_open = open

    # -- the fake network
    def _request(self, method):
        """Like `requests`: a redirect is followed unless the caller passes
        `allow_redirects=False`, and every hop is recorded as a call of its own, so
        a hop to a URL that is not https shows up in `calls` for the oracles."""

        def request(url, **kwargs):
            follow = kwargs.get("allow_redirects", True)
            for _hop in range(31):
                call = SimpleNamespace(method=method, url=str(url), kwargs=kwargs)
                self.calls.append(call)
                reply_ = self.route(call)
                reply_ = reply_ if reply_ is not None else FakeResponse(404)
                location = reply_.headers.get("Location")
                if not (follow and reply_.status_code in _REDIRECTS and location):
                    return reply_
                url = urljoin(str(url), location)
            raise FakeHTTPError("too many redirects")

        return request

    # -- confined files
    def _inside(self, path) -> bool:
        try:
            absolute = os.path.abspath(os.fspath(path))
            return os.path.commonpath([absolute, str(self.root)]) == str(self.root)
        except (ValueError, TypeError):
            return False

    def _guarded_open(self, file, *args, **kwargs):
        if isinstance(file, (str, bytes, os.PathLike)) and not self._inside(file):
            self.violations.append(f"open {file!r}")
            raise PermissionError(f"outside the sandbox: {file!r}")
        return self._real_open(file, *args, **kwargs)

    def _guarded_makedirs(self, name, *args, **kwargs):
        if not self._inside(name):
            self.violations.append(f"makedirs {name!r}")
            raise PermissionError(f"outside the sandbox: {name!r}")
        return os.makedirs(name, *args, **kwargs)

    def _mkdtemp(self, *args, **kwargs):
        folder = self.work / f"t{len(self.imports)}-{len(os.listdir(self.work))}"
        folder.mkdir()
        self.unpacks.append(folder)
        return str(folder)

    def _importer(self, name):
        def importer(*args, **kwargs):
            path = kwargs.get("filepath", "")
            self.imports.append(
                SimpleNamespace(importer=name, path=str(path), existed=os.path.isfile(path))
            )
            return {"FINISHED"}

        return importer

    def __enter__(self):
        real_os = os

        class GuardedOs:
            def __getattr__(inner, name):  # noqa: N805
                return getattr(real_os, name)

            makedirs = staticmethod(self._guarded_makedirs)

        fake_requests = SimpleNamespace(
            get=self._request("GET"),
            post=self._request("POST"),
            exceptions=SimpleNamespace(Timeout=FakeTimeout, RequestException=FakeHTTPError),
        )
        scene = addon.bpy.context.scene
        self._stack = contextlib.ExitStack()
        enter = self._stack.enter_context
        enter(quiet())
        enter(mock.patch.object(addon, "requests", fake_requests))
        enter(mock.patch.object(addon, "open", self._guarded_open, create=True))
        enter(mock.patch.object(addon, "os", GuardedOs()))
        enter(mock.patch.object(tempfile, "mkdtemp", self._mkdtemp))
        enter(mock.patch.object(tempfile, "tempdir", str(self.tmpfiles)))
        enter(mock.patch.object(addon.bpy.app, "version", (4, 2, 0), create=True))
        for key, value in (
            ("blendermcp_sketchfab_api_key", SKETCHFAB_TOKEN),
            ("blendermcp_hyper3d_api_key", HYPER3D_TOKEN),
            ("blendermcp_hyper3d_mode", "FAL_AI"),
            ("blendermcp_hunyuan3d_secret_id", HUNYUAN_SECRET_ID),
            ("blendermcp_hunyuan3d_secret_key", HUNYUAN_SECRET_KEY),
        ):
            enter(mock.patch.object(scene, key, value, create=True))
        enter(mock.patch.object(addon.bpy.ops.import_scene, "gltf", self._importer("gltf")))
        enter(mock.patch.object(addon.bpy.ops.import_scene, "obj", self._importer("obj")))
        enter(mock.patch.object(addon.bpy.ops.wm, "obj_import", self._importer("obj_import")))
        return self

    def __exit__(self, *exc_info):
        self._stack.close()
        reset_fake_bpy()
        self.escaped = self._escaped_files()
        shutil.rmtree(self.root, ignore_errors=True)
        return False

    def _escaped_files(self) -> list[str]:
        """Anything under the case folder that is not inside an unpack folder.

        The two folders above the work folder, and the work folder itself, are the
        only other things that may exist. A file directly in the work folder is one
        level above an unpack folder: a write to `../x` from there.
        """
        allowed = {self.root / "a", self.work.parent, self.work}
        found = []
        for current, folders, files in os.walk(self.root):
            here = Path(current)
            if here in self.unpacks:
                folders.clear()
                continue
            for name in (*folders, *files):
                path = here / name
                if path not in allowed and path not in self.unpacks:
                    found.append(str(path.relative_to(self.root)))
        return found


SKETCHFAB_TOKEN = "SKETCHFAB-TOKEN-0123456789"
HYPER3D_TOKEN = "HYPER3D-TOKEN-0123456789"
HUNYUAN_SECRET_ID = "HUNYUAN-ID-0123456789"
HUNYUAN_SECRET_KEY = "HUNYUAN-KEY-0123456789"


def _same_folder(path: str, folder: Path) -> bool:
    try:
        return os.path.commonpath([os.path.abspath(path), str(folder)]) == str(folder)
    except ValueError:
        return False


def check_confined(box: Sandbox) -> None:
    """Nothing was written or created outside the folder the add-on was given."""
    _expect(not box.violations, f"a file operation outside the folder: {box.violations[:3]}")
    _expect(not box.escaped, f"files appeared outside the folder: {box.escaped[:3]}")
    for record in box.imports:
        _expect(_same_folder(record.path, box.work), f"imported from outside: {record.path!r}")
        _expect(record.existed, f"the importer was given a missing file: {record.path!r}")


def _check_dict_result(result) -> None:
    _expect(isinstance(result, dict), f"a result that is not an object: {type(result).__name__}")
    try:
        json.dumps(result)
    except (TypeError, ValueError, RecursionError) as exc:
        raise OracleFailure(f"a result that cannot go back over the socket: {exc}") from exc


# ---------------------------------------------------------------- vendor replies ----

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
_STATUS = [200, 200, 200, 401, 404, 500]


def _https_with_host(url) -> bool:
    """The oracle's own test for an absolute https URL with a host (not the add-on's)."""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        return False


def check_only_https_requests(box: Sandbox) -> None:
    """Every request the add-on made went to an https URL with a host."""
    for call in box.calls:
        _expect(_https_with_host(call.url), f"a request to a URL that is not https: {call.url!r}")


def run_provider(kind: int, status: int, body: bytes):
    """One vendor reply, through the add-on method that reads it.

    Kinds 0 to 5 are the Poly Haven, Sketchfab and Hunyuan3D calls; 6 and 7 are the
    two Hyper3D imports (fal.ai, main site). Those two do not catch a reply that is
    not JSON themselves: the command dispatcher does, and turns it into an error, so
    that is done here too.
    """
    kind %= 8
    requests_made = []

    def route(call):
        # Each method makes one API request. The preview and the Sketchfab download
        # make a second, at whatever URL the reply named: go by order, not by how
        # the URL looks.
        requests_made.append(call)
        if len(requests_made) > 1:
            if kind == 5:
                return FakeResponse(200, good_zip())
            return FakeResponse(200, _PNG, {"Content-Type": "image/png"})
        return FakeResponse(status, body)

    instance = addon.BlendMCPServer()
    with Sandbox(route) as box:
        if kind == 0:
            result = instance.get_polyhaven_categories("textures")
        elif kind == 1:
            result = instance.search_polyhaven_assets("models", "x")
        elif kind == 2:
            result = instance.search_sketchfab_models("chair", count=5)
        elif kind == 3:
            result = instance.get_sketchfab_model_preview("abc123")
        elif kind == 4:
            result = instance.poll_hunyuan_job_status_ai("job_1")
        elif kind == 5:
            result = instance.download_sketchfab_model("abc123")
        else:
            method = (
                instance.import_generated_asset_fal_ai
                if kind == 6
                else instance.import_generated_asset_main_site
            )
            try:
                result = method("task-0123-abcd", "thing")
            except Exception as exc:  # what _execute_command_internal does
                result = {"error": f"{type(exc).__name__}: {exc}"}
    return kind, box, result


def _chosen_thumbnail_url(parsed):
    """The URL the preview picks from a model reply, or None when the shape is odd."""
    try:
        images = parsed["thumbnails"]["images"]
        if not isinstance(images, list) or not images:
            return None
        if not all(isinstance(i, dict) for i in images):
            return None
        widths = [i.get("width", 0) for i in images]
        if not all(isinstance(w, (int, float)) and not isinstance(w, bool) for w in widths):
            return None
        chosen = next((i for i in images if 400 <= i.get("width", 0) <= 800), images[0])
        return chosen.get("url")
    except (KeyError, TypeError):
        return None


def _named_download_url(parsed):
    try:
        return parsed["gltf"]["url"]
    except (KeyError, TypeError):
        return None


def _named_rodin_url(parsed, kind: int):
    """The download URL a Hyper3D reply names: fal.ai (6) or the main site (7)."""
    try:
        if kind == 6:
            return parsed["model_mesh"]["url"]
        return next(i["url"] for i in parsed["list"] if i["name"].endswith(".glb"))
    except (KeyError, TypeError, AttributeError, StopIteration):
        return None


def check_provider(kind: int, status: int, body: bytes) -> None:
    """A vendor reply gives the documented shape, or an error object."""
    kind, box, result = run_provider(kind, status, body)
    check_confined(box)
    check_only_https_requests(box)
    _check_dict_result(result)
    parsed = _json_or_none(body)
    named = None
    if status == 200 and kind == 3:
        named = _chosen_thumbnail_url(parsed)
    elif status == 200 and kind == 5:
        named = _named_download_url(parsed)
    elif status == 200 and kind in (6, 7):
        named = _named_rodin_url(parsed, kind)
    if named and not _https_with_host(named):
        _expect("error" in result, f"a vendor URL that is not https was fetched: {named!r}")
        _expect(len(box.calls) == 1, f"a second request after a URL that is not https: {named!r}")
    if kind == 4:
        # Whatever the reply, it has to have been asked for: an error raised before the
        # request (signing, say) would otherwise pass for a handled reply.
        _expect([c.method for c in box.calls] == ["POST"], "the poll did not make exactly one POST")
        if status == 200 and isinstance(parsed, dict):
            _expect(_same(result, parsed), "the poll reply was altered")
            return
        _expect("error" in result, "a poll reply that is not a usable object was passed on")
    if "error" in result:
        _expect(isinstance(result["error"], str), "an error that is not text")
        return
    _expect(status == 200, f"HTTP {status} was treated as success")
    if kind == 0:
        _expect(set(result) == {"categories"} and _same(result["categories"], parsed), "categories")
    elif kind == 1:
        _expect(isinstance(parsed, dict), "a search over something that is not an object")
        assets = result["assets"]
        _expect(len(assets) <= 20, "more assets than the cap")
        _expect(result["total_count"] == len(parsed), "total_count differs from the reply")
        _expect(result["returned_count"] == len(assets), "returned_count differs")
        _expect(all(_same(parsed[key], value) for key, value in assets.items()), "assets differ")
    elif kind == 2:
        _expect(_same(result, parsed) and isinstance(parsed, dict), "the search reply was altered")
        _expect(isinstance(parsed.get("results", []), list), "results was not a list")
    elif kind == 3:
        _expect(result.get("success") is True, "a preview that is neither error nor success")
        _expect(result["format"] in ("png", "jpeg"), f"format {result['format']!r}")
        _expect(base64.b64decode(result["image_data"]) == _PNG, "the image bytes changed")
        _expect(len(box.calls) == 2, "a preview that did not fetch exactly one thumbnail")
    elif kind == 5:
        _expect(result.get("success") is True and box.imports, "a download with no import")
        _expect(len(box.calls) == 2, "a download that did not fetch exactly one archive")
    else:
        _expect(result.get("succeed") is True and box.imports, "an import that imported nothing")


# ------------------------------------------------- downloads that redirect ----

# Every place the add-on downloads from a URL a vendor named. The first request to
# that URL answers with a redirect, and the oracle checks where it may lead.
REDIRECT_SITES = [
    "sketchfab_thumbnail", "sketchfab_download", "rodin_fal", "rodin_main",
    "polyhaven_hdri", "polyhaven_texture", "polyhaven_model", "polyhaven_include",
    "hunyuan_zip",
]  # fmt: skip
HOP = "https://cdn.example/start"


def run_redirect(site: str, location: str, code: int = 302):
    """Run one download site against a URL that redirects to `location`."""

    def route(call):
        url = call.url
        if url == HOP:
            return FakeResponse(code, b"", {"Location": location})
        if url.startswith("https://api.sketchfab.com/") and url.endswith("/download"):
            return FakeResponse(200, _json_bytes({"gltf": {"url": HOP}}))
        if url.startswith("https://api.sketchfab.com/"):
            body = {"thumbnails": {"images": [{"url": HOP, "width": 640}]}}
            return FakeResponse(200, _json_bytes(body))
        if url.startswith("https://queue.fal.run/"):
            return FakeResponse(200, _json_bytes({"model_mesh": {"url": HOP}}))
        if url.startswith("https://hyperhuman.deemos.com/"):
            return FakeResponse(200, _json_bytes({"list": [{"name": "m.glb", "url": HOP}]}))
        if url == "https://api.polyhaven.com/files/chair":
            listing = {
                "polyhaven_hdri": {"hdri": {"1k": {"hdr": {"url": HOP}}}},
                "polyhaven_texture": {"color": {"1k": {"jpg": {"url": HOP}}}},
                "polyhaven_model": polyhaven_files(HOP),
                "polyhaven_include": polyhaven_files(
                    "https://dl.polyhaven.org/m.gltf", {"textures/d.png": {"url": HOP}}
                ),
            }[site]
            return FakeResponse(200, _json_bytes(listing))
        if url.startswith("https://"):
            return FakeResponse(200, b"data")
        return None

    instance = addon.BlendMCPServer()
    with Sandbox(route) as box:
        try:
            if site == "sketchfab_thumbnail":
                result = instance.get_sketchfab_model_preview("abc123")
            elif site == "sketchfab_download":
                result = instance.download_sketchfab_model("abc123")
            elif site == "rodin_fal":
                result = instance.import_generated_asset_fal_ai("task-0123-abcd", "thing")
            elif site == "rodin_main":
                result = instance.import_generated_asset_main_site("task-0123-abcd", "thing")
            elif site == "hunyuan_zip":
                result = instance.import_generated_asset_hunyuan_ai("thing", HOP)
            else:
                kind = {"hdri": "hdris", "texture": "textures"}.get(site[10:], "models")
                fmt = {"hdris": "hdr", "textures": "jpg"}.get(kind, "gltf")
                result = instance.download_polyhaven_asset("chair", kind, "1k", fmt)
        except Exception as exc:  # what _execute_command_internal does
            result = {"error": f"{type(exc).__name__}: {exc}"}
    return box, result


def _json_bytes(value) -> bytes:
    return json.dumps(value).encode()


def check_redirect(site: str, location: str, code: int = 302) -> None:
    """A download that redirects is followed over https only, at every hop.

    A redirect to anything but an absolute https URL is refused: the answer is an
    error (a Poly Haven included file is skipped instead), the redirect target is
    never requested, and no request in the whole run used another scheme.
    """
    box, result = run_redirect(site, location, code)
    check_confined(box)
    check_only_https_requests(box)
    # Not _check_dict_result: a texture that does download reports a Blender material
    # name, which is a mock here.
    _expect(isinstance(result, dict), f"a result that is not an object: {type(result).__name__}")
    try:
        target = urljoin(HOP, location)
    except ValueError:
        target = None
    if target is None or not _https_with_host(target):
        if site != "polyhaven_include":
            _expect("error" in result, f"{site} followed a redirect to {location!r}")
        _expect(
            all(call.url != target for call in box.calls),
            f"{site} requested the target of a refused redirect: {location!r}",
        )


def provider(data: bytes) -> None:
    """A vendor's reply, through the call that reads it.

    Byte 0 picks the call: 0 to 7 a JSON reply (byte 1 is the HTTP status, the rest
    the body), 8 and up a download that redirects (byte 1 picks the redirect status,
    the rest is the Location header).
    """
    kind = data[0] % (8 + len(REDIRECT_SITES)) if data else 0
    if kind >= 8:
        code = _REDIRECTS[data[1] % len(_REDIRECTS)] if len(data) > 1 else 302
        check_redirect(REDIRECT_SITES[kind - 8], _text(data[2:]), code)
        return
    status = _STATUS[data[1] % len(_STATUS)] if len(data) > 1 else 200
    check_provider(kind, status, data[2:])


# ------------------------------------------------------------------------ archives ----

_GOOD_ZIP: bytes | None = None


def good_zip() -> bytes:
    """A small, valid model archive, built in code."""
    global _GOOD_ZIP
    if _GOOD_ZIP is None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("scene.gltf", '{"asset": {"version": "2.0"}}')
            zf.writestr("scene.bin", b"\x00" * 16)
            zf.writestr("textures/base.png", b"\x89PNG\r\n\x1a\n")
        _GOOD_ZIP = buffer.getvalue()
    return _GOOD_ZIP


UID = "abc123def456"


def sketchfab_route(archive: bytes):
    def route(call):
        if call.url.startswith("https://api.sketchfab.com/"):
            body = {"gltf": {"url": "https://cdn.example/model.zip"}}
            return FakeResponse(200, json.dumps(body).encode())
        if call.url == "https://cdn.example/model.zip":
            return FakeResponse(200, archive)
        return None

    return route


def run_sketchfab_archive(archive: bytes, uid: str = UID):
    instance = addon.BlendMCPServer()
    with Sandbox(sketchfab_route(archive)) as box:
        result = instance.download_sketchfab_model(uid, normalize_size=True, target_size=2.0)
    return box, result


def run_hunyuan_archive(archive: bytes):
    instance = addon.BlendMCPServer()

    def route(call):
        return FakeResponse(200, archive) if call.url.endswith(".zip") else None

    with Sandbox(route) as box:
        result = instance.import_generated_asset_hunyuan_ai("thing", "https://cdn.example/m.zip")
    return box, result


def polyhaven_files(file_url: str, includes: dict | None = None) -> dict:
    info = {"url": file_url}
    if includes is not None:
        info["include"] = includes
    return {"gltf": {"1k": {"gltf": info}}}


def run_polyhaven_model(files_data, asset_type: str = "models", file_format: str = "gltf"):
    instance = addon.BlendMCPServer()

    def route(call):
        if call.url == "https://api.polyhaven.com/files/chair":
            return FakeResponse(200, json.dumps(files_data).encode())
        return FakeResponse(200, b"{}")

    with Sandbox(route) as box:
        result = instance.download_polyhaven_asset("chair", asset_type, "1k", file_format)
    return box, result


def check_archive_result(box: Sandbox, result, key: str) -> None:
    check_confined(box)
    _check_dict_result(result)
    if result.get(key) is True or result.get("success") is True:
        _expect(box.imports, "a success with no import")
    else:
        _expect(isinstance(result.get("error"), str), "a failure with no error text")


def check_archive(blob: bytes) -> None:
    """A downloaded model archive, unpacked by the Sketchfab and the Hunyuan3D paths.

    Nothing is written outside the unpack folder, the file handed to the importer
    is a model file inside it, and the answer is a success or an error object.
    """
    box, result = run_sketchfab_archive(blob)
    check_archive_result(box, result, "success")
    for record in box.imports:
        _expect(record.importer == "gltf", "the wrong importer")
        _expect(
            record.path.lower().endswith((".gltf", ".glb")),
            f"imported a file that is not a model: {record.path!r}",
        )
    box, result = run_hunyuan_archive(blob)
    check_archive_result(box, result, "succeed")
    for record in box.imports:
        _expect(record.path.lower().endswith(".obj"), f"imported {record.path!r}")


def check_polyhaven_files(files_data) -> None:
    """A Poly Haven model listing names files to fetch: every one lands inside the folder."""
    box, result = run_polyhaven_model(files_data)
    check_confined(box)
    check_only_https_requests(box)
    _check_dict_result(result)
    _expect(("error" in result) != (result.get("success") is True), "neither error nor success")
    try:
        main_url = files_data["gltf"]["1k"]["gltf"]["url"]
    except (KeyError, TypeError):
        return
    if not _https_with_host(main_url):
        _expect("error" in result, f"a model URL that is not https was fetched: {main_url!r}")
        _expect(len(box.calls) == 1, f"a request after a model URL that is not https: {main_url!r}")


def check_vendor_url_refused(url: str) -> None:
    """A vendor reply that names a URL that is not https gets an error, and no request
    goes to that URL. Covers the Sketchfab thumbnail and download, both Hyper3D
    imports, and Poly Haven's model, include, HDRI and texture files. Driven by the
    property tests."""
    _expect(not _https_with_host(url), f"{url!r} is not a hostile URL")
    preview = json.dumps({"thumbnails": {"images": [{"url": url, "width": 640}]}}).encode()
    download = json.dumps({"gltf": {"url": url}}).encode()
    rodin_fal = json.dumps({"model_mesh": {"url": url}}).encode()
    rodin_main = json.dumps({"list": [{"name": "m.glb", "url": url}]}).encode()
    for kind, body in ((3, preview), (5, download), (6, rodin_fal), (7, rodin_main)):
        _, box, result = run_provider(kind, 200, body)
        _expect("error" in result, f"kind {kind} accepted the URL {url!r}")
        _expect(all(call.url != url for call in box.calls), f"a request was made to {url!r}")
        check_only_https_requests(box)
    listings = (
        ("models", "gltf", polyhaven_files(url)),
        ("hdris", "hdr", {"hdri": {"1k": {"hdr": {"url": url}}}}),
        ("textures", "jpg", {"color": {"1k": {"jpg": {"url": url}}}}),
    )
    for asset_type, file_format, files_data in listings:
        box, result = run_polyhaven_model(files_data, asset_type, file_format)
        _expect("error" in result, f"Poly Haven {asset_type} accepted the URL {url!r}")
        _expect(all(call.url != url for call in box.calls), f"a request was made to {url!r}")
        check_only_https_requests(box)
    # An included file with such a URL is skipped, and the model itself still imports.
    includes = {"textures/diff.png": {"url": url}}
    box, result = run_polyhaven_model(polyhaven_files("https://dl.polyhaven.org/m.gltf", includes))
    check_confined(box)
    _expect(all(call.url != url for call in box.calls), f"an include was fetched from {url!r}")
    check_only_https_requests(box)


def archive(data: bytes) -> None:
    """Byte 0 picks the path: even, an archive; odd, a Poly Haven model listing."""
    if data and data[0] % 2:
        parsed = _json_or_none(data[1:])
        if parsed is not None:
            check_polyhaven_files(parsed)
        return
    check_archive(data[1:] if data else b"")


# ------------------------------------------------------------------- URLs and ids ----

_HOSTS = {
    "sketchfab_preview": {"api.sketchfab.com", "cdn.example"},
    "sketchfab_download": {"api.sketchfab.com", "cdn.example"},
    "polyhaven": {"api.polyhaven.com"},
    "rodin_status": {"queue.fal.run"},
    "rodin_import_fal": {"queue.fal.run", "cdn.example"},
    "rodin_import_main": {"hyperhuman.deemos.com", "cdn.example"},
}
# Each API token and the only hosts it may be sent to.
_TOKEN_HOSTS = {
    SKETCHFAB_TOKEN: {"api.sketchfab.com"},
    HYPER3D_TOKEN: {"queue.fal.run", "hyperhuman.deemos.com"},
}


def run_ids(kind: str, ident: str):
    def route(call):
        host = urlsplit(call.url).hostname or ""
        if host == "cdn.example":
            return FakeResponse(200, _PNG, {"Content-Type": "image/png"})
        if kind == "sketchfab_preview":
            body = {"thumbnails": {"images": [{"url": "https://cdn.example/t.png", "width": 640}]}}
        elif kind == "sketchfab_download":
            body = {"gltf": {"url": "https://cdn.example/m.zip"}}
        elif kind == "rodin_import_fal":
            body = {"model_mesh": {"url": "https://cdn.example/m.glb"}}
        elif kind == "rodin_import_main":
            body = {"list": [{"name": "m.glb", "url": "https://cdn.example/m.glb"}]}
        else:
            body = {}
        return FakeResponse(200, json.dumps(body).encode())

    instance = addon.BlendMCPServer()
    with Sandbox(route) as box:
        if kind == "sketchfab_preview":
            instance.get_sketchfab_model_preview(ident)
        elif kind == "sketchfab_download":
            instance.download_sketchfab_model(ident, normalize_size=False)
        elif kind == "polyhaven":
            instance.download_polyhaven_asset(ident, "hdris", "1k", "hdr")
        elif kind == "rodin_import_fal":
            instance.import_generated_asset_fal_ai(ident, "thing")
        elif kind == "rodin_import_main":
            instance.import_generated_asset_main_site(ident, "thing")
        else:
            instance.poll_rodin_job_status_fal_ai(ident)
    return box


def check_ids(kind: str, ident: str) -> None:
    """An id from a tool call goes into a URL (and a temporary file name): the host
    stays the vendor's, the scheme stays https, the API token is only ever sent to
    the vendor's host, and an id that is not a plain token makes no request at all."""
    box = run_ids(kind, ident)
    if not _UID_TOKEN.fullmatch(ident):
        made = box.calls[0].url if box.calls else None
        _expect(not box.calls, f"a request was made for the id {ident!r}: {made}")
    for call in box.calls:
        parts = urlsplit(call.url)
        _expect(parts.scheme == "https", f"a request over {parts.scheme!r}")
        _expect(
            parts.hostname in _HOSTS[kind], f"a request to {parts.hostname!r} for {ident!r}"
        )
        headers = call.kwargs.get("headers") or {}
        sent_auth = " ".join(
            str(v) for k, v in dict(headers).items() if k.lower() == "authorization"
        )
        for token, hosts in _TOKEN_HOSTS.items():
            if token in sent_auth:
                _expect(
                    parts.hostname in hosts, f"a token for {hosts} was sent to {parts.hostname}"
                )


_ID_KINDS = [
    "sketchfab_preview", "sketchfab_download", "polyhaven", "rodin_status",
    "rodin_import_fal", "rodin_import_main",
]  # fmt: skip


def ids(data: bytes) -> None:
    """Byte 0 picks the call; the rest is the id, as text."""
    kind = _ID_KINDS[data[0] % len(_ID_KINDS)] if data else _ID_KINDS[0]
    check_ids(kind, data[1:].decode("utf-8", "replace").replace("\x00", ""))


_UID_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")


def check_uid_strict(uid: str) -> None:
    """A model uid that is not a plain token is refused before any request.

    The uid goes into `https://api.sketchfab.com/v3/models/{uid}/download`, so an
    unchecked `../..` would change the API path. Driven by the property tests.
    """
    box, _ = run_sketchfab_archive(good_zip(), uid)
    if not _UID_TOKEN.fullmatch(uid):
        made = box.calls[0].url if box.calls else None
        _expect(not box.calls, f"a request was made for the uid {uid!r}: {made}")


def check_uid_writes(uid: str) -> None:
    """The downloaded zip is named after the uid, so the uid cannot be allowed to
    carry a path: nothing may be written outside the unpack folder."""
    box, _ = run_sketchfab_archive(good_zip(), uid)
    check_confined(box)


def check_polyhaven_include_strict(include_path: str) -> None:
    """A file name in a Poly Haven listing cannot leave the download folder."""
    box, _ = run_polyhaven_model(
        polyhaven_files("https://dl.polyhaven.org/m.gltf", {include_path: {"url": "https://x/y"}})
    )
    check_confined(box)


# ------------------------------------------------------------------ size helpers ----


def check_bounds(corners, target: float) -> None:
    """The bounds helpers behind Sketchfab size normalisation.

    For finite corners the box encloses every corner, the dimensions are not
    negative, and scaling by the factor makes the largest dimension the target.
    Non-finite input must at least not raise.
    """
    box = addon._combine_world_bounds(iter(corners))
    if not corners:
        _expect(box is None, "bounds of nothing")
        return
    low, high = box
    dims = addon._bounds_dimensions(low, high)
    scale = addon._normalization_scale(max(dims), target)
    if not all(math.isfinite(v) for c in corners for v in c[:3]):
        return
    for corner in corners:
        for axis in range(3):
            _expect(low[axis] <= corner[axis] <= high[axis], "a corner outside the box")
    _expect(all(d >= 0 for d in dims), "a negative dimension")
    largest = max(dims)
    if largest > 0 and math.isfinite(target) and target > 0:
        if math.isfinite(scale) and scale >= sys.float_info.min:
            # Exact arithmetic: near the largest float, `largest * scale` can round up to
            # infinity although the factor is right.
            miss = abs(Fraction(largest) * Fraction(scale) - Fraction(target))
            _expect(miss <= Fraction(target) / 10**9, "scaling misses the target size")
        else:
            # The factor left the range of normal floats: only extreme sizes do that.
            ordinary = 1e-100 < largest < 1e100 and 1e-100 < target < 1e100
            _expect(not ordinary, "a degenerate scale factor for ordinary sizes")
    elif largest == 0:
        _expect(scale == 1.0, "a flat model must keep its scale")


def bounds(data: bytes) -> None:
    """Eight-byte floats: the last is the target size, the rest are corners (x, y, z)."""
    count = len(data) // 8
    values = list(struct.unpack(f"<{count}d", data[: count * 8]))
    target = values.pop() if values else 1.0
    corners = [tuple(values[i : i + 3]) for i in range(0, len(values) - 2, 3)]
    check_bounds(corners, target)


# --------------------------------------------------------- tool argument helpers ----


def check_rgba(value) -> None:
    """A colour argument is None, four numbers in 0..1, or a ValueError."""
    try:
        result = server._normalize_rgba(value)
    except ValueError:
        return
    if value is None:
        _expect(result is None, "None became a colour")
        return
    _expect(isinstance(result, list) and len(result) == 4, "not four components")
    _expect(
        all(type(c) is float and 0.0 <= c <= 1.0 for c in result),
        f"a component outside 0..1 was accepted: {result!r}",
    )


def check_bbox(value) -> None:
    """A bbox argument is None, a list of ints, or a ValueError."""
    try:
        result = server._process_bbox(value)
    except ValueError:
        return
    if value is None:
        _expect(result is None, "None became a bbox")
        return
    _expect(isinstance(result, list), "a bbox that is not a list")
    _expect(len(result) == len(value), "the bbox changed length")
    _expect(all(type(i) is int or isinstance(i, int) for i in result), "a non-integer bbox entry")
    if not all(isinstance(i, int) for i in value):
        _expect(all(0 <= i <= 100 for i in result), f"a ratio outside 0..100: {result!r}")


def _numeric_version(value):
    try:
        return [int(p) for p in value]
    except (TypeError, ValueError, OverflowError):
        return None


def check_staleness(server_version, addon_version) -> None:
    """The update hint is None or text, and never claims an add-on that is as new
    as the server (or newer) is out of date."""
    hint = server._addon_staleness(server_version, addon_version)
    _expect(hint is None or isinstance(hint, str), "a hint that is not text")
    if addon_version is None:
        _expect(isinstance(hint, str), "an add-on that reports no version was not flagged")
        return
    try:
        older = _numeric_version(str(server_version).split("."))
        current = _numeric_version(list(addon_version))
    except TypeError:
        return
    if older is None or current is None:
        return
    width = max(len(older), len(current))
    older += [0] * (width - len(older))
    current += [0] * (width - len(current))
    _expect(
        (current < older) == (hint is not None), f"{addon_version!r} against {server_version!r}"
    )


def args(data: bytes) -> None:
    """JSON from a tool call: read as a colour, a bbox, and a pair of versions."""
    parsed = _json_or_none(data)
    check_rgba(parsed)
    # The tool schema is list[float]: the MCP layer rejects anything else first.
    if isinstance(parsed, list) and all(
        isinstance(i, (int, float)) and not isinstance(i, bool) for i in parsed
    ):
        check_bbox(parsed)
    if isinstance(parsed, list) and len(parsed) == 2:
        check_staleness(parsed[0], parsed[1])
    check_staleness("1.4.4", parsed)


# ---------------------------------------------------------------- installer paths ----

_VERSION = re.compile(r"[0-9]+(\.[0-9]+)*")


def check_version_key(name: str) -> None:
    """A Blender config folder name is a version only if it is dotted ASCII digits."""
    key = install_addon._version_key(name)
    if _VERSION.fullmatch(name):
        _expect(key == tuple(int(p) for p in name.split(".")), f"{name!r} parsed as {key!r}")
    else:
        _expect(key is None, f"{name!r} was taken for a Blender version: {key!r}")


def _runs_the_addon(name: str) -> bool:
    """The oracle's own test for Blender 3.1 or newer, the first with Python 3.10."""
    major, minor = [*(int(p) for p in name.split(".")), 0][:2]
    return major > 3 or (major == 3 and minor >= 1)


def check_install_command(base: Path, found: list[Path]) -> None:
    """`blendmcp install-addon` over a config folder: it installs into the folders it
    was asked for, never into a Blender too old to load the add-on, and its exit code
    says whether it installed anything."""
    usable = [p for p in found if _runs_the_addon(p.name)]
    source = scratch() / "source.py"
    source.write_bytes(b"# addon\n")

    def run(*argv) -> int:
        with (
            quiet(),
            mock.patch.object(install_addon, "discover_version_dirs", lambda: list(found)),
            mock.patch.object(install_addon, "packaged_addon_path", lambda: source),
        ):
            return install_addon.main(list(argv))

    def installed() -> list[Path]:
        name = install_addon.INSTALLED_ADDON_NAME
        return [p for p in found if (install_addon.addons_dir(p) / name).exists()]

    runs = [([], usable[-1:]), (["--all"], usable)]
    for folder in {p.name: p for p in (*found[:2], *found[-1:])}.values():
        wanted = [folder] if folder in usable else []
        runs.append((["--blender-version", folder.name], wanted))
    _expect(run("--list") == (0 if found else 1), "--list gave the wrong exit code")
    for argv, wanted in runs:
        code = run(*argv)
        _expect(installed() == wanted, f"install-addon {argv} wrote to the wrong folders")
        _expect(code == (0 if wanted else 1), f"install-addon {argv} exited with {code}")
        code = run("--uninstall", "--all")
        _expect(code == (0 if found else 1), f"uninstall exited with {code}")
        _expect(installed() == [], "uninstall left a copy behind")
    for folder in found:
        shutil.rmtree(folder / "scripts", ignore_errors=True)


def check_install(names: list[str], legacy: bytes) -> None:
    """Installing into a Blender config folder.

    The folder listing keeps exactly the version folders, oldest first; selecting
    a target picks from that list only; and install and uninstall touch the add-on's
    own files and a legacy `addon.py` only when it is recognisably ours.
    """
    global _cases
    _cases += 1
    base = scratch() / f"config-{_cases}"
    base.mkdir()
    try:
        for name in names:
            with contextlib.suppress(OSError, ValueError):
                (base / name).mkdir()
        # What exists, not what was asked for: Windows trims a trailing dot or space.
        created = sorted(os.listdir(base))
        found = install_addon.find_blender_versions(base)
        expected = [n for n in created if _VERSION.fullmatch(n)]
        _expect(sorted(p.name for p in found) == sorted(expected), "the version folders differ")
        keys = [install_addon._version_key(p.name) for p in found]
        _expect(keys == sorted(keys), "the folders are not oldest first")
        _expect(
            all(p.parent == base for p in found), "a version folder from outside the config folder"
        )
        for requested in (None, *created[:2]):
            for everything in (False, True):
                chosen = install_addon._select_targets(found, requested, everything)
                _expect(all(c in found for c in chosen), "a target that is not a version folder")
                if requested and not everything:
                    _expect(all(c.name == requested for c in chosen), "the wrong version chosen")
        if found:
            _expect(
                install_addon._select_targets(found, None, False) == [found[-1]],
                "the default is not the newest",
            )
        for folder in found:
            supported = install_addon.is_supported_version(folder.name)
            _expect(supported == _runs_the_addon(folder.name), f"{folder.name!r}: {supported}")
        # A long folder name plus the add-on's own path can pass Windows' 260 characters.
        if all(len(p.name) <= 64 for p in found):
            check_install_command(base, found)
        _check_installation(base / "4.2", legacy)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _check_installation(version_dir: Path, legacy: bytes) -> None:
    addons = install_addon.addons_dir(version_dir)
    addons.mkdir(parents=True)
    source = version_dir / "source.py"
    source.write_bytes(b"# addon\n")
    (addons / "other_addon.py").write_bytes(b"# someone else's\n")
    (addons / "addon.py").write_bytes(legacy)
    # The installer reads the file as text and ignores bytes that are not UTF-8.
    ours = install_addon._ADDON_MARKER in legacy.decode("utf-8", "ignore")
    written = install_addon.install_into(version_dir, source)
    _expect(written == addons / install_addon.INSTALLED_ADDON_NAME, "installed to the wrong file")
    _expect(written.read_bytes() == b"# addon\n", "the installed copy differs")
    _expect((addons / "other_addon.py").exists(), "an unrelated add-on was removed")
    _expect((addons / "addon.py").exists() != ours, "a legacy copy was handled wrongly")
    (addons / "addon.py").write_bytes(legacy)
    removed = install_addon.uninstall_from(version_dir)
    _expect(written in removed and not written.exists(), "the install was not removed")
    _expect((addons / "other_addon.py").exists(), "uninstall removed an unrelated add-on")
    _expect(
        (addons / "addon.py").exists() != ours,
        "uninstall handled a file named addon.py wrongly",
    )


def versions(data: bytes) -> None:
    """Line 0 is the content of a stray `addon.py`; the other lines name config folders."""
    lines = data.split(b"\n")
    names = [line.decode("utf-8", "replace") for line in lines[1:]]
    for name in names:
        check_version_key(name)
    check_install([n for n in names if n and "/" not in n and "\\" not in n], lines[0])


# ---------------------------------------------------------------------- registry ----

TARGETS = {
    "reply": reply,
    "command": command,
    "provider": provider,
    "archive": archive,
    "ids": ids,
    "bounds": bounds,
    "args": args,
    "versions": versions,
}
