# Changelog

All notable changes to blendmcp are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/). blendmcp is a telemetry-free fork of [blender-mcp](https://github.com/ahujasid/blender-mcp); the entries below cover the fork's own releases. Versions are published on [PyPI](https://pypi.org/project/blendmcp/).

## [Unreleased]

### Changed

- Documentation checked against the code and corrected. Among the fixes: the name of the connect button, the steps after starting a Hyper3D or Hunyuan3D job, the model formats Poly Haven offers, and the claim that a second MCP client cannot connect. The README covers Claude Code, and two outdated screenshots are gone.

### Fixed

- The descriptions Claude reads for `generate_hyper3d_model_via_text`, `generate_hyper3d_model_via_images` and `generate_hunyuan3d_model` no longer say that the call also imports the model. Only Hunyuan3D in `LOCAL_API` mode does.
- `get_polyhaven_categories` no longer answers that Poly Haven is disabled when it is the first call after connecting to Blender. A second call worked.
- The hint `get_blender_status` gives when it cannot reach Blender names the button as the sidebar does, "Connect to MCP server".

## [1.5.1] - 2026-12-18

[GitHub release](https://github.com/owenpkent/blendmcp/releases/tag/v1.5.1) ·
[PyPI](https://pypi.org/project/blendmcp/1.5.1/)

Two `set_texture` fixes, and a higher minimum `mcp` version. Update the add-on along with the
server: the fixes are in the add-on.

### Changed

- The lowest supported `mcp` version is 1.21.1 (it was 1.3.0). Older ones do not start with `pydantic` 2.14: they fail with `cannot import name 'eval_type_backport'`. A fresh install gets `mcp` 2.x and is not affected.

### Fixed

- `set_texture` no longer takes one asset for another whose name starts the same. With only `brick_floor_02` downloaded, asking for `brick_floor` replaced the object's materials with the wrong texture and reported success. It now says the texture is not downloaded.
- `set_texture` uses the AO map of a texture that also ships a `rough_ao` map. It multiplied the base color by `rough_ao`, which packs two maps in one image, and tinted it.

## [1.5.0] - 2026-12-18

[GitHub release](https://github.com/owenpkent/blendmcp/releases/tag/v1.5.0) ·
[PyPI](https://pypi.org/project/blendmcp/1.5.0/)

Support for version 2 of the `mcp` SDK, complete Poly Haven materials, and safer downloads.
Update the add-on along with the server: most of the fixes are in the add-on.

### Added

- MCP tool annotations on all 29 tools (read-only, destructive and open-world hints), so clients can tell a harmless call from a risky one. They are left off on an `mcp` SDK that predates them.
- An end-to-end stdio test (`tests/test_stdio.py`) that starts the real server as a program and talks to it with hand-written protocol messages, and unit tests for the tool wrapper.
- Ruff linting (`uv run ruff check .`: line length 100, rules `E,F,W,I,UP,B`, target Python 3.10), run in CI before the tests. `ruff format` is not enforced.
- CI runs on Windows as well as Ubuntu, and on Python 3.13. The matrix is now Ubuntu and Windows with Python 3.10 and 3.13 (it was Ubuntu only, with 3.10, 3.11 and 3.12).
- An `oldest-mcp` CI job that runs the test suite against the lowest `mcp` version the package allows.
- A release tag check: the publish workflow stops if the release tag does not equal `v` plus the version in `pyproject.toml`.
- Contributor documentation and templates: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CLAUDE.md`, a pull request template, and bug report and feature request issue templates.
- Reference documentation in `docs/`: `architecture.md`, `tools.md` (every tool and the prompt), and `troubleshooting.md` (moved and expanded from the README).
- `examples/claude_desktop_config.json`, a ready-to-paste MCP client config.
- A threat model section in `SECURITY.md`.
- A fuzz harness in `fuzz/` for the input blendmcp reads but did not write (the add-on's replies, incoming commands, vendor API replies, downloaded archives, ids and paths), with seeds replayed and Hypothesis property tests run on every pull request, and a nightly `fuzz` workflow that runs each target under Atheris. See `docs/fuzzing.md`.

### Changed

- blendmcp now runs on version 2 of the `mcp` SDK as well as version 1 (`mcp[cli]>=1.3.0,<3`). A fresh install picks up 2.x; an environment that already holds 1.x keeps working. The tools, their arguments and their replies are the same under both, and CI tests both ends of the range.
- Tools run one at a time, in the order the calls were sent, under either SDK. They share one socket to Blender, and `mcp` 2.x would otherwise run calls that arrive together side by side.
- A tool now runs on a worker thread, so the server keeps answering (a ping, a cancellation) while a long download or generation is under way.
- `docs/releasing.md` covers the lint step, the two places the version is edited (`pyproject.toml` and `bl_info["version"]` in `src/blendmcp/addon.py`), the committed `uv.lock`, and the tag check. A test keeps those, `__version__` and the top released changelog entry in agreement.
- The README links the new documentation and its Development section shows the lint and test commands.
- The changelog now follows the Keep a Changelog format.
- The add-on's minimum Blender version is 3.1, not 3.0. `addon.py` uses `match` statements, which need Python 3.10, and Blender 3.0 ships Python 3.9, so the file could not load there. `bl_info["blender"]` and the docs now say 3.1, and a test keeps the declared minimum high enough while the source uses `match`.

### Fixed

- A failing tool still says why under `mcp` 2.x. Left alone, 2.x reports only "Error executing tool" for anything but its own error type, which hid the reason when `get_viewport_screenshot` or `get_sketchfab_model_preview` failed.
- A colour with a `NaN` component was accepted, and a `null`, a nested list or an oversized integer raised the wrong exception type instead of the documented `ValueError`.
- An add-on reporting a shorter version (`[1, 4]`) was told it was out of date against server `1.4.0`.
- A multi-byte character split across two socket reads failed the whole exchange with the add-on.
- A Hyper3D bbox mixing a float with an oversized integer raised `OverflowError` instead of the documented `ValueError`.
- `blendmcp install-addon` treated folder names such as `-1`, `1_0` and ` 4.1` as Blender version folders.
- `blendmcp install-addon` skips Blender folders older than 3.1, where the add-on cannot load, and refuses an explicit `--blender-version` below it. `--uninstall` still works there.
- A reply from the add-on that is not UTF-8 fails at once with a readable error, where it used to wait for the full timeout.
- Under `mcp` 2.x the traceback of a failing tool is written to the server log again.
- Tool annotations corrected: `set_texture`, `download_polyhaven_asset`, `modify_object` and `set_material` are marked destructive (they delete or overwrite), and `get_blender_status` and `get_sketchfab_status` are marked open-world.
- `poll_hunyuan_job_status` reports an error when the service's reply is not a JSON object, where it used to pass the reply on.
- `get_sketchfab_status` reports the integration as disabled when its toggle is off. With a key saved it said enabled.
- `set_texture` uses every map a Poly Haven texture ships. Poly Haven capitalizes several map names (`Diffuse`, `AO`, `Rough`, `Displacement`) and the wiring compared them against lower-case ones, so on a texture with an ARM map the ambient occlusion never reached the base color, and a dedicated roughness or metallic map lost to the ARM channel.
- `download_polyhaven_asset` now assigns sRGB to capitalized base-color maps as soon as they load. It set `Non-Color` first and corrected it while building the material, so the finished material was already right.
- A dedicated AO map takes precedence over the ARM red channel in `set_texture`, as dedicated roughness and metallic maps already did.
- The material `download_polyhaven_asset` builds for a texture uses every map, wired as `set_texture` does. It left out the normal and displacement maps (Poly Haven names them `nor_gl`, `nor_dx` and `Displacement`) and ignored the AO and ARM maps.
- A texture with only a DirectX normal map (`nor_dx`, for instance when `nor_gl` fails to download) is lit correctly. Its green channel was read upside down.
- A Poly Haven HDRI is packed into the `.blend` file. The scene pointed at a file in the temporary folder, so a saved scene lost its sky once that folder was cleared. The image is also named after the asset (`HDRI: sky.hdr`, it was `tmpab12cd.hdr`), and the temporary file is deleted.
- A Poly Haven HDRI that Blender cannot read (an error page, a cut-off download) returns an error and leaves the world as it was. It used to replace the sky with an empty image and report success.
- A Poly Haven model downloaded as `fbx` or `blend` keeps its textures. They were deleted with the download folder right after the import.
- Downloading a Poly Haven texture no longer leaves its image files in the temporary folder. On Windows every map stayed behind, and on any system a map that failed to download left an empty file.
- `set_texture` wires each map once. It used to leave a duplicate Normal Map node and a duplicate Displacement node behind.

### Security

- With the Sketchfab toggle off, a saved key no longer makes `get_blender_status` and `get_sketchfab_status` contact Sketchfab.
- The Sketchfab preview and download commands refuse a model uid that is not a plain token. A uid such as `../..` could change the API endpoint called with the user's token, and could write the downloaded archive outside the temporary folder.
- The Poly Haven model download skips an included file whose name, taken from the API reply, would land outside the download folder.
- The add-on only fetches a file when the URL a Poly Haven, Hyper3D Rodin or Sketchfab reply names is an absolute https URL with a host. Before, it requested whatever the reply said (an `http://`, `file:` or other URL). A refused URL returns an error, or for a Poly Haven included file or texture map skips that file. Redirects are followed one hop at a time and each hop must be https too.
- The Hunyuan3D zip URL must be https (it accepted `http://`), and its archive members are checked against the extraction folder as the Sketchfab import's are.
- The main Poly Haven model file is named from the URL path alone and must stay inside the download folder. On Windows a URL ending in `..\..\name` could write outside it.
- A Hyper3D task or request id and a Poly Haven asset id must be plain tokens before they go into an API URL or a temporary file name.
- A manual run of the publish workflow must start from a version tag that matches `pyproject.toml`; a run from a branch no longer builds or publishes.

## [1.4.4] - 2026-09-15

[GitHub release](https://github.com/owenpkent/blendmcp/releases/tag/v1.4.4) ·
[PyPI](https://pypi.org/project/blendmcp/1.4.4/)

Blender 5 support, and a fix for fresh installs.

### Added

- Verified against Blender 4.5.9 LTS and 5.2.2: add-on registration, the scene
  and object tools, primitives, materials, batch edits, viewport screenshots,
  and the Poly Haven HDRI, texture, and model pipelines.
- Added behavioral material-graph tests across simulated Blender 3.x–5.x node
  APIs for ARM channels, dedicated roughness/metallic map precedence, AO mixing,
  and ARM without a base-color map. The dependency test now parses the MCP
  requirement and checks allowed and excluded versions. All 99 tests pass;
  CI passes on Python 3.10, 3.11, and 3.12.

### Fixed

- Fixed `set_texture` on Blender 5.x. The add-on built its ARM (ambient
  occlusion / roughness / metallic) channel split with `ShaderNodeSeparateRGB`,
  which Blender removed in 5.0, so applying any Poly Haven texture that ships an
  ARM map failed with "Node type ShaderNodeSeparateRGB undefined". It now uses
  `ShaderNodeSeparateColor` and falls back to the old node on Blender 3.0–3.2.
- Fixed the ambient-occlusion mix on Blender 5.x: the `MixRGB` factor socket was
  renamed from `Fac` to `Factor`, so it is now addressed by index.
- Constrained the `mcp` dependency to `<2`. mcp 2.0 renamed `FastMCP` to
  `MCPServer`; the server targets the v1 API, so a fresh `uvx blendmcp` resolved
  mcp 2.x and crashed on import with `No module named 'mcp.server.fastmcp'`.

## [1.4.3] - 2026-06-15

Security and dependency maintenance. No changes to tool behavior.

### Added

- Added a security policy (`SECURITY.md`) and Dependabot configuration for
  weekly dependency and action updates.

### Security

- Updated dependencies to current releases, picking up upstream security fixes
  (`mcp`, `starlette`, `h11`, `idna`, `pygments`, `python-dotenv`). The server
  uses the stdio transport, so the HTTP-transport advisories did not apply, but
  the versions are refreshed regardless.
- Added request timeouts to every outbound HTTP call in the add-on (Poly Haven,
  Sketchfab, Hyper3D, Hunyuan3D) so a stalled download no longer hangs Blender.
- Hardened the GitHub Actions workflows: pinned actions to commit SHAs, dropped
  persisted credentials on checkout, and scoped `GITHUB_TOKEN` to least
  privilege.

## [1.4.2] - 2026-06-15

No changes to tool behavior.

### Changed

- Renamed the Python import module to `blendmcp` (`import blendmcp`). The project
  is now uniformly `blendmcp` / BlendMCP across the PyPI package, the CLI command,
  the GitHub repo, the import module, and the Blender add-on.

### Fixed

- `blendmcp install-addon` now removes the older `mcpblender_addon.py` (shipped in
  1.4.1) when it installs, so upgrading does not leave two add-ons enabled.

## [1.4.1] - 2026-06-15

No changes to tool behavior.

### Changed

- Renamed the user-facing Blender add-on and MCP server to **BlendMCP** to match
  the `blendmcp` package and command.
- Documentation refresh: PyPI/Python/license/CI badges, a quick start, and
  troubleshooting that points at `get_blender_status` first.

## [1.4.0] - 2026-06-15

First release of the fork on PyPI.

### Added

- Structured editing tools: `add_primitive`, `modify_object`, `set_material`,
  `duplicate_object`, and `delete_object`. Each returns the affected object's
  world bounding box and dimensions so the result is confirmed in one step.
- `batch_edit` applies many editing operations in a single round trip, returning
  per-operation results.
- `get_blender_status` reports connection state, enabled integrations, and a
  server/add-on version handshake that warns when the add-on is out of date.
- The connection reconnects and retries once after a dropped socket.
- `execute_blender_code` can return a viewport screenshot (`return_screenshot`)
  and surfaces the full Python traceback when the code fails.
- The add-on ships inside the package and installs with `blendmcp install-addon`,
  keeping it on the same version as the server.

### Security

- Removed all telemetry/data-collection code; the fork sends no usage data.

Inherited from the original blender-mcp: viewport screenshots, 3D model
generation with Hunyuan3D and Hyper3D Rodin, Sketchfab search and download, Poly
Haven assets (models, textures, HDRIs), and running the MCP server on a remote
host.

[Unreleased]: https://github.com/owenpkent/blendmcp/compare/v1.5.1...HEAD
[1.5.1]: https://github.com/owenpkent/blendmcp/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/owenpkent/blendmcp/compare/v1.4.4...v1.5.0
[1.4.4]: https://github.com/owenpkent/blendmcp/compare/v1.4.3...v1.4.4
[1.4.3]: https://github.com/owenpkent/blendmcp/compare/v1.4.2...v1.4.3
[1.4.2]: https://github.com/owenpkent/blendmcp/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/owenpkent/blendmcp/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/owenpkent/blendmcp/releases/tag/v1.4.0
