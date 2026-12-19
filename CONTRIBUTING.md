# Contributing to blendmcp

Thanks for helping out. blendmcp is a telemetry-free fork of [blender-mcp](https://github.com/ahujasid/blender-mcp). A good contribution keeps the server and the Blender add-on working together, works on the Blender versions the add-on claims to support (3.1 and newer), and adds no usage reporting.

## Getting set up

```sh
git clone https://github.com/owenpkent/blendmcp
cd blendmcp
uv sync --group dev
uv run ruff check .
uv run pytest -q     # no Blender needed
```

The tests run without Blender: `tests/conftest.py` installs a fake `bpy`, `mathutils` and `requests` so `addon.py` can be imported.

To try a change in a real Blender, install the add-on from your checkout and start the server from it:

```sh
uv run blendmcp install-addon          # copies src/blendmcp/addon.py into Blender
```

Restart Blender, enable **BlendMCP** under **Edit > Preferences > Add-ons**, open the **BlendMCP** tab in the 3D View sidebar (press `N`) and click **Connect to MCP server**. Then point your MCP client at the checkout, for example `uv run --directory /path/to/blendmcp blendmcp` as the command, and ask Claude to run `get_blender_status`. If you changed the add-on, re-run `install-addon` and restart Blender each time.

Read [docs/architecture.md](docs/architecture.md) before touching code. It is short and explains the server, the socket protocol, and how the add-on runs commands on Blender's main thread.

## Ways to contribute, easiest first

1. **Docs fixes.** Anything in `docs/` or the README that confused you probably confuses others.
2. **Blender version reports.** Tested blendmcp on a Blender version not mentioned in the README or changelog? An issue saying "all good on 4.x.y" (or what broke) is genuinely useful.
3. **Bug reports.** Use the issue template and paste the output of `get_blender_status`.
4. **New tools.** If you keep asking Claude to run the same `execute_blender_code` snippet, that is a tool waiting to be born. A working `bpy` snippet pasted into a feature request is most of the work.
5. **Integrations.** Poly Haven, Sketchfab, Hyper3D Rodin and Hunyuan3D live in the add-on behind sidebar toggles. Comment on an issue before starting a new integration, since each one adds a service users must trust.

## Adding a tool

1. Add a handler method to `BlendMCPServer` in `src/blendmcp/addon.py` and register it in the `handlers` map in `_execute_command_internal` (inside the matching integration block if it needs one).
2. Add the tool function in `src/blendmcp/server.py`, registered with `@tool(**_PRESET)` (never `@mcp.tool()`, which skips the one-at-a-time wrapper, the error text and the annotations). Pick the preset that states what the tool can do: `_READ`, `_EDIT`, `_DESTRUCTIVE`, or their `_WEB_` forms for a tool that reaches an outside service. The docstring is what Claude reads; write it for the model and state units (radians, 0..1 colors, Blender units).
3. Add tests in `tests/` (see `tests/test_tools.py` for tools and `tests/test_node_compat.py` for node-graph work).
4. Document it in [docs/tools.md](docs/tools.md) and add a line under `[Unreleased]` in `CHANGELOG.md`.
5. Smoke-test in a real Blender and name the version in your PR.

Rules enforced in review:

- Never touch `bpy` outside a command handler. Handlers run on Blender's main thread; the socket threads must not.
- Every outbound HTTP call in the add-on has a timeout (`REQ_TIMEOUT` or `DOWNLOAD_TIMEOUT`).
- Return actionable errors ("Object not found: Cube") rather than letting `None` flow into a confusing `AttributeError`.
- Editing tools return the object's `world_bounding_box` and `dimensions`, so Claude can confirm the result in one step.
- Be Blender-version tolerant: node and socket names changed between 3.x, 4.x and 5.x. Address sockets by index where names differ, and add a case to `tests/test_node_compat.py`.
- No telemetry, no usage reporting, and no new listening addresses.

## Checks to run

```sh
uv run ruff check .
uv run pytest -q
```

Ruff uses line length 100 and rules `E,F,W,I,UP,B` for Python 3.10; `ruff format` is not enforced. Run targeted test files while iterating and the whole suite once before you push.

The suite includes the fuzz harness: `tests/test_fuzz.py` replays the seeds in `fuzz/seeds.py` and runs the Hypothesis property tests. If your change reads input blendmcp did not write (a reply from the add-on or a vendor, a downloaded archive, an id or a path), add or extend a target. [docs/fuzzing.md](docs/fuzzing.md) explains how.

### Manual smoke test for add-on changes

The unit tests use a fake `bpy`, so they cannot catch Blender API problems or a wrong rendered result. If your change touches `src/blendmcp/addon.py` or anything that runs inside Blender, test it in a real Blender before asking for review, and say which version(s) and what you ran in the PR's smoke-test section. Prefer one old and one new version (for example 4.5 LTS and 5.x). At minimum:

1. `uv run blendmcp install-addon`, restart Blender, enable the add-on, click **Connect to MCP server**.
2. Ask Claude to run `get_blender_status`: the server and add-on versions should match.
3. Exercise the code you changed, and for editing or material changes also a viewport screenshot.

## Pull requests

- Keep PRs focused; one tool or one fix per PR reviews fastest.
- Every change lands through a pull request, and CI must be green. CI (`.github/workflows/tests.yml`) runs ruff and pytest on Ubuntu and Windows with Python 3.10 and 3.13, plus one job that runs the suite against the oldest `mcp` the package allows, with the newest `pydantic`. A change to the code or the fuzz harness also runs the fuzz targets briefly (see [docs/fuzzing.md](docs/fuzzing.md)).
- If you touch a workflow, pin each action to a full commit SHA with the version in a comment.
- Add an entry under `[Unreleased]` in `CHANGELOG.md`.
- Fill in the PR template, including the smoke-test note.
- No em dashes in docs or comments (house style).

## Reporting bugs

Use the issue template. The most useful things to include are the tool error text and the output of `get_blender_status`. For a failed `execute_blender_code` call, the response already includes the Python traceback.

For security reports, see [SECURITY.md](SECURITY.md). Please do not open public issues for vulnerabilities.

## Release process (maintainers)

The full steps are in [docs/releasing.md](docs/releasing.md). In short:

1. In a pull request, bump the version in `pyproject.toml` and `bl_info["version"]` in `src/blendmcp/addon.py` (`__version__` follows `pyproject.toml` through the package metadata). A test fails if they disagree. Run `uv lock` and commit `uv.lock`. Move the `[Unreleased]` notes in `CHANGELOG.md` under the new version with today's date, and update the release links and upgrade examples in the README.
2. Run the checks above, build with `uv build`, and smoke-test the add-on in the Blender versions it affects.
3. Merge once CI is green and wait for the `tests` workflow on that `main` commit to pass.
4. Publish a GitHub release tagged `vX.Y.Z` at that commit. The `publish` workflow stops if the tag does not equal `v` plus the `pyproject.toml` version, builds with `uv build`, and uploads to PyPI by Trusted Publishing through the `pypi` environment. No API token is stored anywhere.
5. Confirm the new version, with both a wheel and a source distribution, on PyPI.

## Code of conduct

Be kind. The long version: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
