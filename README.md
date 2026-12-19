

# blendmcp

Control Blender from Claude and other LLMs through the Model Context Protocol (MCP). blendmcp lets an AI assistant inspect and edit your Blender scene: create and transform objects, apply materials, run Python, capture viewport screenshots, and pull in assets from PolyHaven, Sketchfab, Hyper3D, and Hunyuan3D.

[![PyPI](https://img.shields.io/pypi/v/blendmcp)](https://pypi.org/project/blendmcp/)
[![Python](https://img.shields.io/pypi/pyversions/blendmcp)](https://pypi.org/project/blendmcp/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![tests](https://github.com/owenpkent/blendmcp/actions/workflows/tests.yml/badge.svg)](https://github.com/owenpkent/blendmcp/actions/workflows/tests.yml)

> **Naming:** one name throughout. **`blendmcp`** is the PyPI package, the `uvx blendmcp` / `pip install blendmcp` command, the `import blendmcp` module, and the GitHub repo; the Blender add-on appears as **BlendMCP**.

This is a telemetry-free fork of [blender-mcp](https://github.com/ahujasid/blender-mcp) by [Siddharth Ahuja](https://x.com/sidahuj). [Original tutorial video](https://www.youtube.com/watch?v=lCyQ717DuzQ) (the setup differs slightly; follow the instructions below).

## Quick start

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Add the server to your MCP client (Claude Desktop, Claude Code, Cursor, or VS Code). Minimal config:
   ```json
   { "mcpServers": { "blendmcp": { "command": "uvx", "args": ["blendmcp"] } } }
   ```
3. Open Blender once so its configuration folder exists, then install the add-on:
   ```bash
   uv tool install blendmcp
   blendmcp install-addon
   ```
   Restart Blender, open **Edit > Preferences > Add-ons**, search for **BlendMCP**, and enable it. In the 3D View sidebar (press `N`), open the **BlendMCP** tab and click **Connect to MCP server**.

Full details and other clients are in [Installation](#installation) below.

## Release notes

The latest release is **[1.5.1](https://github.com/owenpkent/blendmcp/releases/tag/v1.5.1)**, available on [PyPI](https://pypi.org/project/blendmcp/1.5.1/).

- `set_texture` no longer takes one asset for another whose name starts the same, such as `brick_floor_02` for `brick_floor`.
- `set_texture` uses the right ambient-occlusion map on textures that also ship a combined `rough_ao` map.
- The lowest supported `mcp` version is 1.21.1. Older ones do not start with `pydantic` 2.14.

New in 1.5.0:

- The server runs on version 2 of the `mcp` SDK as well as version 1.
- Poly Haven materials use every map a texture ships, including the normal, displacement and ambient-occlusion maps.
- Poly Haven HDRIs, and the textures of FBX and `.blend` models, are stored in the `.blend` file, so a saved scene keeps them.
- Downloads are https only, and file names and ids from the asset services are checked before use.
- Tools carry read-only and destructive hints, so clients can tell a harmless call from a risky one.
- The minimum Blender version is 3.1. The add-on could not load in 3.0.

Update the add-on along with the server: most of these changes are in the add-on.

Full per-version history is in [CHANGELOG.md](CHANGELOG.md).

### What this fork adds

- Structured editing tools: `add_primitive`, `modify_object`, `set_material`, `duplicate_object`, and `delete_object`. These are more reliable than generating raw Python and they return the affected object's bounding box and dimensions so the result is confirmed in one step.
- `batch_edit` applies many editing operations in a single round trip, with per-operation results, for bulk changes.
- `get_blender_status` reports the connection state and which integrations are enabled. Call it first if a tool reports a connection problem.
- `execute_blender_code` accepts `return_screenshot=True` to return a viewport image alongside the result, and surfaces the full Python traceback when the code fails so it can be corrected.
- The connection reconnects and retries once after a dropped socket, so restarting Blender mid-session no longer breaks the next call.
- The addon ships inside the package, so `blendmcp install-addon` keeps it on the same version as the server (a version handshake warns when it drifts).
- Removed the telemetry/data-collection code entirely; this fork sends no usage data.
- See the [integration design notes](docs/claude-integration-improvements.md) for the rationale and the full list of changes.

### Inherited from the original blender-mcp

- View screenshots of the Blender viewport to better understand the scene
- Generate 3D models with Hunyuan3D and Hyper3D Rodin
- Search and download Sketchfab models
- Poly Haven asset support (models, textures, HDRIs)
- Run the MCP server on a remote host

### Installing a new version (existing users)

Update the server and copy its bundled add-on into Blender using the commands for your installation method.

**Installed with `uv tool install`:**

```bash
uv tool upgrade blendmcp
blendmcp install-addon
```

**Using `uvx` without a persistent tool installation:**

```bash
uvx blendmcp@latest install-addon
```

The `@latest` suffix refreshes uv's cached tool version. If you have also installed BlendMCP with `uv tool install`, use the tool-upgrade commands above: plain `uvx blendmcp` prefers that installed version. See [uv's tool-version behavior](https://docs.astral.sh/uv/concepts/tools/#tool-versions).

To pin the server to this release, set your MCP client's `uvx` arguments to `["blendmcp@1.5.1"]` and install the matching add-on with `uvx blendmcp@1.5.1 install-addon`.

**Installed with pip:** run these in the Python environment used by your MCP client:

```bash
python -m pip install --upgrade blendmcp
blendmcp install-addon
```

The installer targets the newest detected Blender configuration by default. Add `--all` to update every detected version, `--blender-version 5.2` to target one, or `--list` to list the available versions. For a manual installation, use the [released add-on file](https://raw.githubusercontent.com/owenpkent/blendmcp/v1.5.1/src/blendmcp/addon.py).

Restart Blender and your MCP client, reconnect from the BlendMCP sidebar, then ask the client to run `get_blender_status`. For this release, `server_version` and `addon_version` should both report `1.5.1`.


## Features

- **Two-way communication**: Connect Claude AI to Blender through a socket-based server
- **Structured editing tools**: Add primitives, transform objects, set materials, duplicate, and delete through dedicated tools that return the affected object's bounding box and dimensions for confirmation
- **Object manipulation**: Create, modify, and delete 3D objects in Blender
- **Material control**: Apply and modify materials and colors
- **Scene inspection**: Get detailed information about the current Blender scene
- **Visual feedback**: Capture viewport screenshots, including alongside `execute_blender_code` results
- **Code execution**: Run arbitrary Python code in Blender from Claude

## Components

The system consists of two main components:

1. **Blender Addon (`src/blendmcp/addon.py`)**: A Blender addon that creates a socket server within Blender to receive and execute commands
2. **MCP Server (`src/blendmcp/server.py`)**: A Python server that implements the Model Context Protocol and connects to the Blender addon

## Installation


### Prerequisites

- Blender 3.1 or newer (live verification on 5.1.2 for release 1.5.1, and on 4.5.9 LTS and 5.2.2 for 1.4.4; the 3.1–3.2 shader-node fallback is covered by unit tests)
- Python 3.10 or newer
- uv package manager: 

**If you're on Mac, please install uv as**
```bash
brew install uv
```
**On Windows**
```powershell
powershell -c "irm https://astral.sh/uv/install.ps1 | iex" 
```
and then add uv to the user path in Windows (you may need to restart Claude Desktop after):
```powershell
$localBin = "$env:USERPROFILE\.local\bin"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
[Environment]::SetEnvironmentVariable("Path", "$userPath;$localBin", "User")
```

Otherwise installation instructions are on their website: [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

**⚠️ Do not proceed before installing UV**

### Environment Variables

The following environment variables can be used to configure the Blender connection:

- `BLENDER_HOST`: Host address for Blender socket server (default: "localhost")
- `BLENDER_PORT`: Port number for Blender socket server (default: 9876)

Example:
```bash
export BLENDER_HOST='host.docker.internal'
export BLENDER_PORT=9876
```

### Claude for Desktop Integration

[Watch the setup instruction video](https://www.youtube.com/watch?v=neoK_WMq92g) (Assuming you have already installed uv)

Go to Claude > Settings > Developer > Edit Config > claude_desktop_config.json to include the following (also in [examples/claude_desktop_config.json](examples/claude_desktop_config.json)):

```json
{
    "mcpServers": {
        "blendmcp": {
            "command": "uvx",
            "args": [
                "blendmcp"
            ]
        }
    }
}
```

### Claude Code integration

```bash
claude mcp add blendmcp -- uvx blendmcp
```

This adds the server for the current project. Add `--scope user` before the name to use it in every project.

### Cursor integration

[![Install MCP Server](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/install-mcp?name=blendmcp&config=eyJjb21tYW5kIjoidXZ4IGJsZW5kbWNwIn0%3D)

For Mac users, go to Settings > MCP and paste the following 

- To use as a global server, use "add new global MCP server" button and paste
- To use as a project specific server, create `.cursor/mcp.json` in the root of the project and paste


```json
{
    "mcpServers": {
        "blendmcp": {
            "command": "uvx",
            "args": [
                "blendmcp"
            ]
        }
    }
}
```

For Windows users, go to Settings > MCP > Add Server, add a new server with the following settings:

```json
{
    "mcpServers": {
        "blendmcp": {
            "command": "cmd",
            "args": [
                "/c",
                "uvx",
                "blendmcp"
            ]
        }
    }
}
```

[Cursor setup video](https://www.youtube.com/watch?v=wgWsJshecac)

**⚠️ Use one MCP client at a time.** Several can connect, but they all edit the same Blender scene and can undo each other's work.

### Visual Studio Code Integration

_Prerequisites_: Make sure you have [Visual Studio Code](https://code.visualstudio.com/) installed before proceeding.

[![Install in VS Code](https://img.shields.io/badge/VS_Code-Install_blendmcp_server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=ffffff)](vscode:mcp/install?%7B%22name%22%3A%22blendmcp%22%2C%22type%22%3A%22stdio%22%2C%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22blendmcp%22%5D%7D)

### Installing the Blender Addon

The addon ships inside the `blendmcp` package, so you can install it with one
command instead of downloading a file. After installing the server as a uv tool:

```bash
uv tool install blendmcp   # if you have not already
blendmcp install-addon
```

This copies the addon into your Blender add-ons folder (use `--list` to see
detected Blender versions, `--all` for every version, or `--blender-version 5.2`
for a specific one). If no installation is detected, open Blender once to create
its configuration folder and retry. Restart Blender, go to Edit > Preferences > Add-ons, and
enable "Interface: BlendMCP". This keeps the addon on the same version as the
server, which matters because newer tools require the matching addon.

**Manual install (alternative):**

1. Save the [v1.5.1 add-on](https://raw.githubusercontent.com/owenpkent/blendmcp/v1.5.1/src/blendmcp/addon.py) as `addon.py` (use the release matching your server version)
2. Open Blender
3. Go to Edit > Preferences > Add-ons
4. Choose "Install from Disk..." from the Add-ons menu ("Install..." in older Blender versions) and select `addon.py`; see the [Blender add-on installation guide](https://docs.blender.org/manual/en/latest/editors/preferences/addons.html)
5. Enable the addon by checking the box next to "Interface: BlendMCP"


## Usage

### Starting the Connection

1. In Blender, go to the 3D View sidebar (press N if not visible)
2. Find the "BlendMCP" tab
3. Turn on the asset services you want: Poly Haven, Hyper3D Rodin, Sketchfab or Hunyuan3D (optional; all are off by default, and all but Poly Haven need an API key or your own server)
4. Click "Connect to MCP server"
5. Open your configured MCP client; it launches the server automatically

### Using with Claude

Once the server is configured in your client and the add-on is connected in Blender, the client lists the BlendMCP tools. Ask for a change in plain words, and it picks the tools.

#### Capabilities

- Get scene and object information 
- Add primitives and create, delete, duplicate and modify shapes through dedicated tools that confirm the result
- Apply or create materials for objects
- Execute any Python code in Blender (optionally returning a viewport screenshot)
- Download the right models, assets and HDRIs through [Poly Haven](https://polyhaven.com/)
- Search and import models from [Sketchfab](https://sketchfab.com/)
- AI generated 3D models through [Hyper3D Rodin](https://hyper3d.ai/) and Hunyuan3D


### Example Commands

Here are some examples of what you can ask Claude to do:

- "Create a low poly scene in a dungeon, with a dragon guarding a pot of gold" [Demo](https://www.youtube.com/watch?v=DqgKuLYUv00)
- "Create a beach vibe using HDRIs, textures, and models like rocks and vegetation from Poly Haven" [Demo](https://www.youtube.com/watch?v=I29rn92gkC4)
- Give a reference image, and create a Blender scene out of it [Demo](https://www.youtube.com/watch?v=FDRb03XPiRo)
- "Generate a 3D model of a garden gnome through Hyper3D"
- "Get information about the current scene, and make a threejs sketch from it" [Demo](https://www.youtube.com/watch?v=jxbNI5L7AH8)
- "Make this car red and metallic" 
- "Create a sphere and place it above the cube"
- "Make the lighting like a studio"
- "Point the camera at the scene, and make it isometric"

## Hyper3D integration

Hyper3D's free trial key allows you to generate a limited number of models per day. If the daily limit is reached, you can wait for the next day's reset or obtain your own key from hyper3d.ai and fal.ai.

## Troubleshooting

Start by asking Claude to run `get_blender_status`. It reports whether the server can reach Blender, which integrations are enabled, and whether the add-on is out of date (with a fix). The usual causes of a failed connection:

- The add-on is not enabled in Blender, or you have not clicked **Connect to MCP server** in the BlendMCP sidebar tab.
- The add-on is older than the server: run `blendmcp install-addon` and restart Blender.
- The sidebar port does not match `BLENDER_PORT`.

The full checklist, with fixes for Blender 5.x texture errors, `No module named 'mcp.server.fastmcp'`, timeouts, and each integration, is in [docs/troubleshooting.md](docs/troubleshooting.md).

## Documentation

| Doc | What it covers |
|---|---|
| [docs/tools.md](docs/tools.md) | Reference for every tool and the prompt: parameters, return shapes, notes |
| [docs/architecture.md](docs/architecture.md) | How the server, the socket protocol, and the add-on's main-thread scheduling fit together, and how to add a tool |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Connection problems, an out-of-date add-on, and per-integration errors |
| [docs/fuzzing.md](docs/fuzzing.md) | The fuzz harness: what it covers, how to run it, what it found |
| [docs/releasing.md](docs/releasing.md) | The maintainer release process |
| [docs/claude-integration-improvements.md](docs/claude-integration-improvements.md) | Design notes behind this fork's changes |
| [examples/claude_desktop_config.json](examples/claude_desktop_config.json) | Minimal MCP client config |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |
| [SECURITY.md](SECURITY.md) | Threat model and how to report a vulnerability |
| [CHANGELOG.md](CHANGELOG.md) | Per-version history |


## Technical Details

### Communication Protocol

The system uses a simple JSON-based protocol over TCP sockets:

- **Commands** are sent as JSON objects with a `type` and optional `params`
- **Responses** are JSON objects with a `status` and `result` or `message`

## Limitations & Security Considerations

- The `execute_blender_code` tool allows running arbitrary Python code in Blender, which can be powerful but potentially dangerous. Use with caution in production environments. ALWAYS save your work before using it.
- The asset services download files from the internet. Each one is off until you turn on its checkbox in Blender.
- Complex operations might need to be broken down into smaller steps
- To report a security vulnerability, see [SECURITY.md](SECURITY.md).


## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first; it covers setup, the checks to run, and the manual Blender smoke test expected for add-on changes. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

### Development

```bash
git clone https://github.com/owenpkent/blendmcp
cd blendmcp
uv sync --group dev
uv run ruff check .
uv run pytest -q
```

Tests live in `tests/` and run outside Blender. Because `addon.py` imports `bpy`
(only available inside Blender), `tests/conftest.py` installs lightweight
stand-ins for `bpy`, `mathutils`, and `requests` so addon code can be imported
and exercised without a Blender process.

The tests cover the server's tools, helpers and connection logic
(reconnect-once-and-retry, code-execution tracebacks, batch edits); the server as a
real program over stdio; the add-on's downloads, imports and path checks; the add-on
installer; the version numbers; and a replay of the [fuzz](docs/fuzzing.md) seeds.
`tests/test_node_compat.py` also exercises `set_texture` and the
material built by a texture download with strict
fake node/socket APIs for Blender 3.1–3.2, 4.x, 5.0, and 5.1+. It checks the resulting
material links for 14 texture combinations per API, including ARM channel
routing, dedicated roughness/metallic maps, separate AO, and ARM without color.
The MCP dependency test parses version constraints so an accidental `<20` bound
cannot pass as `<3`.

CI runs ruff and the tests on Ubuntu and Windows with Python 3.10 and 3.13, and
runs the suite once more against the oldest `mcp` version the package allows, with the
newest `pydantic`.
These fakes cover graph construction; Blender API compatibility and rendered
appearance still require checks in Blender.

### Releases

Maintainers can follow [the release guide](docs/releasing.md) to prepare a version,
publish its GitHub release, and verify the automatic PyPI upload.

## Credits and disclaimer

This is a third-party integration and not made by Blender. BlendMCP is a fork of
[blender-mcp](https://github.com/ahujasid/blender-mcp) by [Siddharth Ahuja](https://x.com/sidahuj),
maintained by [Owen Kent](https://github.com/owenpkent). It keeps the original MIT
license and copyright. Unlike upstream, this fork collects no telemetry.
