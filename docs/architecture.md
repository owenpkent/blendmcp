# Architecture

## The big picture

```
Claude (MCP client)
   |  stdio (MCP protocol)
   v
blendmcp server                           src/blendmcp/server.py
   |  MCP tools, one persistent TCP connection
   |  JSON commands, JSON responses
   v
BlendMCP add-on, inside Blender           src/blendmcp/addon.py
   |  socket thread -> bpy.app.timers -> main thread
   v
bpy (scene, materials, viewport) and, if switched on in the sidebar,
Poly Haven, Sketchfab, Hyper3D Rodin and Hunyuan3D over HTTPS
```

There are two processes. The MCP client launches the server (normally `uvx blendmcp`) and talks to it over stdio. The server connects to the add-on's socket and forwards each tool call as one command. Blender must be running with the add-on enabled and connected for any tool except `get_blender_status` to work.

The add-on ships inside the package, so `blendmcp install-addon` (`src/blendmcp/install_addon.py`) copies the same file the server was released with into Blender's add-ons folder as `blendmcp_addon.py`. That keeps the two on one version.

## The server (`server.py`)

- `mcp = _new_server()` builds the server (`MCPServer` on `mcp` 2.x, `FastMCP` on 1.x, imported with a fallback). Tools are registered with `@tool(**_PRESET)`, which wraps each function so that calls run one at a time on a worker thread (the socket to Blender cannot interleave commands, and 2.x would otherwise run sync tools concurrently) and so that a raised error keeps its message under 2.x. The module-level names stay the plain functions. One prompt is registered with `@mcp.prompt()`. `main()` runs the server over stdio, or runs the installer when the first argument is `install-addon`.
- The server does not connect at startup. It connects lazily on the first tool call, because some MCP clients time out a server that blocks while starting.
- `BlendMCPConfig.from_env()` reads `BLENDER_HOST` (default `localhost`) and `BLENDER_PORT` (default `9876`). An invalid port logs a warning and falls back to the default.
- `get_blender_connection()` returns one global `BlenderConnection`. Each time it is called with an existing connection it sends `get_polyhaven_status` as a liveness check, which also refreshes the cached Poly Haven flag that `get_polyhaven_categories` consults. If the check fails, the connection is dropped and rebuilt. If the rebuild fails it raises "Could not connect to Blender. Make sure the Blender addon is running."
- `BlenderConnection.send_command(type, params)` sends the command and waits up to 180 seconds for the reply. On a connection-level error (reset, broken pipe) it reconnects and retries the command once. A timeout is not retried, because Blender may still be executing the original command.
- Tools catch exceptions and return a readable string. The tools that return an `Image` (`get_viewport_screenshot`, `get_sketchfab_model_preview`) raise instead.

## The wire protocol

A plain TCP socket with JSON messages. There is no length prefix and no delimiter: each side keeps reading until the buffer parses as one complete JSON object.

Command, server to add-on:

```json
{"type": "add_primitive", "params": {"primitive_type": "CUBE", "location": [0, 0, 1]}}
```

Response, add-on to server:

```json
{"status": "success", "result": {"name": "Cube", "...": "..."}}
{"status": "error", "message": "Object not found: Cube"}
```

On `status: "error"` the server raises with the message. Some handlers report failure inside a successful response instead, with `result` holding `{"error": ...}` or `{"succeed": false, ...}`; the tool wrappers turn those into text.

Because there is no framing, the protocol handles one command at a time per connection, and the add-on accepts one waiting connection (`listen(1)`). Only one MCP server instance should be connected to a Blender at a time.

### Commands

The server sends these command types. The first group is always available; the others exist only when the matching sidebar toggle is on, otherwise the add-on replies `Unknown command type`.

| Group | Commands |
|---|---|
| Always | `get_scene_info`, `get_object_info`, `get_viewport_screenshot`, `get_addon_version`, `execute_code`, `add_primitive`, `modify_object`, `delete_object`, `set_material`, `duplicate_object`, `batch_edit`, `get_polyhaven_status`, `get_hyper3d_status`, `get_sketchfab_status`, `get_hunyuan3d_status` |
| Poly Haven | `get_polyhaven_categories`, `search_polyhaven_assets`, `download_polyhaven_asset`, `set_texture` |
| Hyper3D Rodin | `create_rodin_job`, `poll_rodin_job_status`, `import_generated_asset` |
| Sketchfab | `search_sketchfab_models`, `get_sketchfab_model_preview`, `download_sketchfab_model` |
| Hunyuan3D | `create_hunyuan_job`, `poll_hunyuan_job_status`, `import_generated_asset_hunyuan` |

The MCP tool names and the command names differ in a few places (`execute_blender_code` sends `execute_code`, `generate_hyper3d_model_via_text` and `..._via_images` send `create_rodin_job`, `generate_hunyuan3d_model` sends `create_hunyuan_job`). [tools.md](tools.md) lists each tool's parameters.

## The add-on (`addon.py`)

`BlendMCPServer` owns the socket:

- `start()` binds `localhost` on the port from the sidebar (default 9876, allowed range 1024 to 65535) and starts `_server_loop` on a daemon thread. The loop accepts a client with a 1 second timeout so `stop()` can end it, and starts a `_handle_client` thread for each connection.
- `_handle_client` reads 8192-byte chunks into a buffer and tries to parse it as JSON after each chunk. Once it parses, the buffer is cleared and the command is scheduled.

### Main-thread scheduling

Blender's data API is not thread-safe, so the socket threads never touch `bpy`. For each parsed command, `_handle_client` registers a callback with `bpy.app.timers.register(execute_wrapper, first_interval=0.0)`. Blender runs it on the main thread at its next timer tick. The callback calls `execute_command`, serialises the response with `json.dumps`, and writes it back on the client socket. It returns `None`, so the timer fires once.

Consequences:

- A command that does network I/O, such as a Poly Haven download or a Sketchfab import, runs on the main thread and blocks Blender's UI until it finishes. Every outbound call has a timeout (`REQ_TIMEOUT` of 60 seconds for API calls, `DOWNLOAD_TIMEOUT` of 300 seconds for downloads; the Sketchfab calls use literal 30 and 60 second timeouts) so a stalled service cannot freeze Blender forever.
- The generation tools are split at the tool level: one tool submits a job, a `poll_*` tool checks it, and an `import_*` tool brings the result in. Each is a separate command, so Claude can poll between them. The import step downloads the result on the main thread, and the Hunyuan3D `LOCAL_API` mode posts its generation request (up to `DOWNLOAD_TIMEOUT`) from the main thread too, so those calls can block Blender while they run.

### Dispatch

`_execute_command_internal` builds a `handlers` dict from the command name to a method. The base handlers are always present; the integration handlers are added only when `scene.blendermcp_use_polyhaven`, `..._use_hyper3d`, `..._use_sketchfab` or `..._use_hunyuan3d` is true. A handler is called as `handler(**params)`, so the parameter names in `server.py` must match the handler's argument names. A raised exception becomes `{"status": "error", "message": ...}`.

### Execution and results

- `execute_code` runs the code with `exec` in a namespace that contains only `bpy`, captures stdout, and returns `{"executed": true, "result": <stdout>}`. A failure returns `{"executed": false, "result": <stdout so far>, "error": ..., "traceback": ...}` as a normal response, which the server formats so Claude can fix the code.
- The editing handlers (`add_primitive`, `modify_object`, `set_material`, `duplicate_object`) return `_object_summary`: name, type, location, rotation, scale, visibility, materials, and for meshes the `world_bounding_box` and `dimensions`.
- `batch_edit` runs a list of those operations in order and records a per-item `{index, op, ok, result|error}`; a failing item does not stop the rest.
- `get_viewport_screenshot` finds a `VIEW_3D` area in the current screen, saves it with `bpy.ops.screen.screenshot_area`, resizes it if it exceeds `max_size`, and writes the file path the server asked for. The server waits for the file to stop growing, reads it, deletes it, and returns it as an MCP `Image`.

### UI and settings

The sidebar panel (`BLENDERMCP_PT_Panel`, tab **BlendMCP**) holds the port, the four integration toggles, and the API keys. The settings are Blender scene properties registered in `register()`. The Start and Stop operators create or destroy the `BlendMCPServer` instance, stored on `bpy.types.blendermcp_server`.

## Version handshake

`get_blender_status` sends `get_addon_version`, which returns `bl_info["version"]` as a list, and compares it with the server's package version. An add-on that does not know the command, or reports an older version, produces a hint telling the user to run `uv tool upgrade blendmcp && blendmcp install-addon`. The version is written in `pyproject.toml` and in `bl_info` in `addon.py`; `__version__` follows `pyproject.toml` through the package metadata. A test keeps them in agreement (see [releasing.md](releasing.md)).

## Integrations

| Integration | Toggle in the sidebar | Credentials | Notes |
|---|---|---|---|
| Poly Haven | Use assets from Poly Haven | none | Public API at `api.polyhaven.com`. HDRIs set the world environment, textures become materials, models are imported. |
| Sketchfab | Use assets from Sketchfab | API key | Search and preview, then download a glTF and scale it to `target_size`. The zip is checked for path traversal before extraction. |
| Hyper3D Rodin | Use Hyper3D Rodin 3D model generation | API key, mode `MAIN_SITE` (hyper3d.ai) or `FAL_AI` (fal.ai) | A "free trial" key can be set from the panel. |
| Hunyuan3D | Use Tencent Hunyuan 3D model generation | `OFFICIAL_API`: SecretId and SecretKey. `LOCAL_API`: an API URL (default `http://localhost:8081`) | The official API returns a zip of an OBJ model; both modes use `generate_hunyuan3d_model`. |

## Testing

All tests run without Blender. `tests/conftest.py` installs a fake `bpy`, `mathutils` and `requests` into `sys.modules` before `addon.py` is imported, so the add-on's helpers and handlers can be exercised. `tests/test_node_compat.py` drives `set_texture` with strict fake node and socket APIs that mimic Blender 3.0 to 3.2, 4.x and 5.x. These tests check graph construction. They cannot check that the real Blender API accepts a call or how the result looks, which is why add-on changes need a manual smoke test.

## Adding a tool end to end

1. Add the handler method on `BlendMCPServer` and register it in the `handlers` map in `_execute_command_internal` (inside the matching integration block if it belongs to one).
2. Add the tool function in `server.py`, registered with `@tool(**_PRESET)` and never `@mcp.tool()` (see Annotations in [tools.md](tools.md) for the presets). It calls `get_blender_connection()`, then `blender.send_command("<command>", {...})`, formats the result, and catches exceptions into a readable string. Write the docstring for the model.
3. Add tests under `tests/`, and a case in `tests/test_node_compat.py` if it builds shader nodes.
4. Document it in [tools.md](tools.md) and add a `CHANGELOG.md` line under `[Unreleased]`.
5. Smoke-test in Blender and name the version in the pull request.
