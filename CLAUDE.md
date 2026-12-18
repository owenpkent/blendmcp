# blendmcp

Open source MCP server that lets Claude and other LLMs drive a live Blender session. It is a telemetry-free fork of [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp). Two pieces talk over a local TCP socket with JSON commands: an MCP server (`src/blendmcp/server.py`) that MCP clients launch over stdio, and a Blender add-on (`src/blendmcp/addon.py`) that listens on `localhost:9876` and runs each command on Blender's main thread.

## Key rules
- **The server and the add-on are one protocol, keep them in sync.** A command name in `server.py` (`blender.send_command("name", {...})`) must have a handler in the `handlers` map in `BlendMCPServer._execute_command_internal` in `addon.py`, and the parameter names must match. Handlers for Poly Haven, Hyper3D, Sketchfab and Hunyuan3D are only registered when the matching sidebar toggle is on.
- **Never touch `bpy` from the socket thread.** The add-on reads sockets on background threads and hands each command to `bpy.app.timers.register(...)` so it executes on the main thread. Any new code that reads or changes Blender data must run inside a command handler.
- **Do not add telemetry or any usage reporting.** Removing it is the reason this fork exists. Outbound calls are limited to the asset and generation services the user switches on in the sidebar.
- **Every outbound HTTP call in the add-on needs a timeout.** Use `REQ_TIMEOUT` (60 s) for API calls and `DOWNLOAD_TIMEOUT` (300 s) for downloads. A stalled request otherwise freezes Blender.
- **Do not widen network exposure.** The add-on listens on `localhost` only and has no authentication. Do not bind other interfaces, add a remote default, or add an auth-free surface without explicit sign-off. `BLENDER_HOST` and `BLENDER_PORT` (read in `BlendMCPConfig.from_env`) are the supported way to point the server at a different host.
- **A tool docstring is the model-facing spec.** Claude reads it to decide whether and how to call the tool. State what each parameter means and which units apply (see Conventions).
- **Return actionable errors.** Server tools catch exceptions and return a readable string (`"Error adding primitive: ..."`); the screenshot and preview tools raise instead, because they return an `Image`. Add-on handlers raise `ValueError` or return `{"error": ...}` with a message that names the missing object or bad value.
- **Support Blender 3.1 and newer, including 5.x.** The add-on uses `match`, so it needs Python 3.10 (Blender 3.1 is the first to ship it); `bl_info["blender"]` says so and a test checks it. Shader node and socket names changed across versions. Use helpers such as `new_rgb_split_node` and address sockets by index where names differ. Behaviour you add for one Blender version needs a fallback or a test for the others (`tests/test_node_compat.py` shows the pattern).
- **Keep `server.py` working on `mcp` 1.x and 2.x.** It imports the 2.x names (`MCPServer` from `mcp.server.mcpserver`) and falls back to the 1.x ones (`FastMCP` from `mcp.server.fastmcp`). Register tools with `@tool(**_PRESET)` (never `@mcp.tool()`), which serializes calls and keeps error text. Pick the preset by what the tool does: `_READ`, `_EDIT`, `_DESTRUCTIVE`, `_WEB_READ`, `_WEB_EDIT`, `_WEB_DESTRUCTIVE` (see `docs/tools.md`). Check any new `mcp` API against both a 2.x and the lowest 1.x. The allowed range is in `pyproject.toml`; CI also runs the suite against the lowest allowed `mcp`.
- **The server speaks MCP over stdio.** Never `print()` to stdout from `server.py`; use `logger`.
- **Adding a tool touches several places, keep them in sync:** the `@tool(...)` function in `src/blendmcp/server.py`, the handler and its entry in the `handlers` map in `src/blendmcp/addon.py`, tests in `tests/`, the reference entry in `docs/tools.md`, a `CHANGELOG.md` line under `[Unreleased]`, and a real-Blender smoke test naming the Blender version in the PR.
- **The unit tests cannot prove an add-on change works.** They run against a fake `bpy`. Any change to `addon.py` needs a manual smoke test in Blender before merge.

## Stack and layout
- Python 3.10+, `mcp` 1.x or 2.x (`FastMCP` / `MCPServer`). Built with `uv`; the build backend is setuptools.
- `src/blendmcp/server.py`: the MCP tools and the `asset_creation_strategy` prompt, `BlenderConnection` (socket client with reconnect-once-and-retry), and `main()` (runs the server, or the `install-addon` subcommand).
- `src/blendmcp/addon.py`: the Blender add-on. `BlendMCPServer` (socket server and command dispatch), the handler methods, the sidebar panel and operators, and `register()` / `unregister()` with the scene properties. `bl_info["version"]` lives here.
- `src/blendmcp/install_addon.py`: copies the bundled add-on into Blender's add-ons folder (`blendmcp install-addon`). Stdlib only.
- `src/blendmcp/__init__.py`: `__version__`, read from the installed package metadata (not a literal to edit).
- `tests/`: all run without Blender. `tests/conftest.py` installs the fake `bpy`, `mathutils` and `requests` from `fuzz/fakes.py` so `addon.py` can be imported.
- `fuzz/`: the fuzz harness (targets with oracles, seeds written in code, the fake `bpy` in `fuzz/fakes.py` that the tests share). `tests/test_fuzz.py` replays the seeds and runs the Hypothesis property tests. See `docs/fuzzing.md`.
- `docs/`: `architecture.md`, `tools.md`, `troubleshooting.md`, `fuzzing.md`, `releasing.md`, `claude-integration-improvements.md` (historical design notes).
- `examples/claude_desktop_config.json`: the MCP client config.

## Build, run, test
- Setup: `uv sync --group dev`
- Lint: `uv run ruff check .`
- Test: `uv run pytest -q`. The whole suite runs without Blender.
- Fuzz: `uv run python -m fuzz list`, `uv run python -m fuzz replay`. A new parser of untrusted input (a socket reply, a vendor reply, an archive, an id or path) gets a target and seeds; a finding becomes a fix, a unit test, and a seed.
- Run the server: `uv run blendmcp` (clients normally launch it with `uvx blendmcp`). Entry point is `blendmcp.server:main`.
- Install the add-on from a checkout into your Blender: `uv run blendmcp install-addon` (`--list`, `--all`, `--blender-version X.Y`, `--uninstall`).
- Ask Claude to run `get_blender_status` for a live check of the connection, the integrations and the server/add-on version handshake.

## Conventions
- Lint with ruff: line length 100, rules `E,F,W,I,UP,B`, target py310. `ruff format` is not enforced.
- Tool argument conventions (state these in docstrings): locations are `[x, y, z]` in Blender units (meters by default), rotations are Euler `[x, y, z]` in **radians**, scale is `[x, y, z]` factors, colors are `[r, g, b]` or `[r, g, b, a]` in 0..1. Objects are addressed by their Blender object name.
- The editing tools return the object's `world_bounding_box` and `dimensions` so the result is confirmed without a second call. Keep that for new editing tools.
- No em dashes in docs, comments or commit messages (house style).
- Version is edited in two places that a test keeps in agreement: `pyproject.toml` and `bl_info["version"]` in `src/blendmcp/addon.py`. `__version__` in `src/blendmcp/__init__.py` follows `pyproject.toml` through the package metadata. The top released `CHANGELOG.md` entry must match too. `uv.lock` is committed and must be re-locked (`uv lock`) on a bump.
- CI (`.github/workflows/tests.yml`): job `test` runs ruff then pytest on Ubuntu and Windows with Python 3.10 and 3.13; job `oldest-mcp` runs the suite against the lowest allowed `mcp`. Every change lands through a pull request with CI green. Actions in workflows are pinned by full commit SHA.
- Release: bump the version in both places, re-lock, move `[Unreleased]` notes in `CHANGELOG.md` under the new version, merge, then publish a GitHub release tagged `vX.Y.Z`. `.github/workflows/publish.yml` checks the tag equals `v` plus the `pyproject.toml` version, builds with `uv build`, and publishes to PyPI by Trusted Publishing through the `pypi` environment. Full steps: `docs/releasing.md`.

## When to ask
- Adding, renaming or removing a tool, or changing its parameters or return shape (the public MCP surface Claude relies on).
- Changing the socket protocol or the server/add-on handshake, since an older add-on may be installed against a newer server.
- Touching the security boundary: `execute_blender_code`, the add-on's listening address, how API keys are stored, or the zip extraction in the Sketchfab and Hunyuan3D imports. Do not widen network exposure without explicit sign-off.
- Adding a runtime dependency, or code that only works on some Blender versions.
- Ambiguous spec, or changes to the release or publish workflow.
