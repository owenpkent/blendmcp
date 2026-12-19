# Troubleshooting

Start with `get_blender_status`. Ask Claude to run it. It reports whether the server can reach Blender, the server and add-on versions, which integrations are enabled, and a `hint` with a fix when something is wrong.

## "Could not connect to Blender"

Checklist, in order of likelihood:

1. **Is Blender running with the add-on enabled?** In **Edit > Preferences > Add-ons**, search for **BlendMCP** and tick it. If it is missing, run `blendmcp install-addon` and restart Blender (see [Add-on not found](#add-on-not-found)).
2. **Did you start the connection?** In the 3D View sidebar (press `N`), open the **BlendMCP** tab and click the connect button (the operator is named "Connect to Claude"). The panel then shows "Running on port ...".
3. **Do the ports match?** The sidebar **Port** field (default 9876) must equal `BLENDER_PORT` for the server (default 9876). If you changed one, change the other. `BLENDER_HOST` defaults to `localhost`.
4. **Is the port free?** If another program already uses the port, the add-on cannot bind it. It prints `Failed to start server: ...` to Blender's console, but the panel may still show the server as running. Open the console (Windows: **Window > Toggle System Console**; macOS and Linux: start Blender from a terminal), pick another port in the sidebar, and set `BLENDER_PORT` to match.
5. **Is another client already connected?** The add-on accepts one waiting connection. Run one MCP server at a time: either Claude Desktop or Cursor, not both.
6. **Are you running the server yourself?** Do not run `uvx blendmcp` in a terminal. Your MCP client launches it. Restart the client after changing its config.
7. **Is `uv` on the PATH?** If your client reports that it cannot launch `uvx`, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and, on Windows, add `%USERPROFILE%\.local\bin` to your user PATH, then restart the client.

The server connects when it first needs Blender, not at startup. If Blender is restarted while the client is open, the next call reconnects and retries once, so you rarely need to restart the client. Sometimes the first command after a start fails and the next works.

The add-on listens on `localhost` only. A server on another machine, or in a container, cannot reach it directly; forward the port (for example with an SSH tunnel) and point `BLENDER_HOST` and `BLENDER_PORT` at the forwarded address.

## Add-on not found

`blendmcp install-addon` copies the add-on into the newest Blender configuration folder it finds. If it reports no installation, open Blender once so it creates its configuration folder, then retry. Useful flags:

```sh
blendmcp install-addon --list                  # show detected Blender versions
blendmcp install-addon --all                   # install into every detected version
blendmcp install-addon --blender-version 5.2   # install into one version
blendmcp install-addon --uninstall             # remove it
```

Restart Blender after installing. If you installed manually, use **Install from Disk...** (**Install...** in older Blender) on `addon.py`, then tick **Interface: BlendMCP**.

## The add-on is out of date

After upgrading the server, run `blendmcp install-addon` and restart Blender. Newer tools need the matching add-on, and `get_blender_status` shows the mismatch:

```text
The Blender addon is v1.4.4 but the server is v1.5.0. Update it with: uv tool upgrade blendmcp && blendmcp install-addon
```

If `addon_version` is `null`, the add-on is too old to report its version. An `Unknown command type: ...` error from a tool usually means the same thing.

If you use `uvx` without a persistent install, use `uvx blendmcp@latest install-addon`. If you also have `uv tool install blendmcp`, plain `uvx blendmcp` prefers that installed version; use `uv tool upgrade blendmcp`. See the upgrade steps in the [README](../README.md#installing-a-new-version-existing-users).

## `No module named 'mcp.server.fastmcp'`

Releases before 1.5.0 only understand the `mcp` 1.x API, and `mcp` 2.x renamed `FastMCP`. Version 1.4.4 asks for 1.x; earlier ones could be installed with 2.x and then fail to start. Upgrade blendmcp to the latest release, which runs on both `mcp` 1.x and 2.x, and restart your MCP client. An older cached installation may have resolved an incompatible `mcp`; `uvx blendmcp@latest` refreshes it.

## Tool-specific errors

### "Unknown command type: ..." for an integration tool

The integration's toggle is off in the sidebar. Call the matching status tool (`get_polyhaven_status`, `get_sketchfab_status`, `get_hyper3d_status`, `get_hunyuan3d_status`); its message names the toggle to turn on. In the current add-on the toggles are read on every command, so retrying after ticking the box is normally enough. The add-on's own messages suggest restarting the connection if it does not take effect.

### Poly Haven

- `PolyHaven integration is disabled` from `get_polyhaven_categories`: tick **Use assets from Poly Haven** in the sidebar.
- "Requested resolution or format not available": the asset does not offer that combination. Try another `resolution` (for example `1k`) or leave `file_format` unset.
- `set_texture` says "No texture images found": download the texture first with `download_polyhaven_asset` and `asset_type="textures"`.
- `Node type ShaderNodeSeparateRGB undefined`, or a missing `Fac` socket, on Blender 5.x: the add-on is older than 1.4.4. Reinstall it with `blendmcp install-addon` and restart Blender.
- Downloads run on Blender's main thread, so Blender may stop responding while a large asset downloads. Use `1k` resolution first.

### Sketchfab

- "Sketchfab API key is not configured": tick **Use assets from Sketchfab** and enter your key.
- "Authentication failed (401)": the key is wrong. `get_sketchfab_status` tests it and reports the username when valid.
- "No download URL available": the model is not downloadable, or your account lacks access to it.
- "Security issue: Zip contains files with path traversal attempt": the download was refused on purpose. Do not work around it.

### Hyper3D Rodin and Hunyuan3D

- Rodin: with the free trial key, the daily generation limit is small. If the service reports insufficient balance, wait for the next day or use your own key from hyper3d.ai or fal.ai.
- Rodin needs the mode to match the identifiers: `MAIN_SITE` uses `subscription_key` and `task_uuid`, `FAL_AI` uses `request_id`.
- `generate_hyper3d_model_via_images`: image paths must be absolute and exist, and give either paths or URLs, not both.
- Hunyuan3D `OFFICIAL_API` needs both a SecretId and a SecretKey. `LOCAL_API` needs your Hunyuan3D server running at the API URL in the sidebar.
- Poll until the status is final (`Done` or `COMPLETED` for Rodin, `DONE` for Hunyuan3D) before importing.

### Screenshots

- "No 3D viewport found": the current workspace has no 3D Viewport area. Switch to a workspace that has one (for example Layout).
- `execute_blender_code` with `return_screenshot=True` returns the text result even if the screenshot fails; the reply says `(screenshot unavailable: ...)`.

### Code execution

- A failed run returns `Code execution failed: ...` with the output so far and the traceback. Fix the code and resend. The code runs with only `bpy` imported; add `import mathutils` or `import bmesh` yourself.
- Prefer `add_primitive`, `modify_object`, `set_material`, `duplicate_object`, `delete_object` and `batch_edit` for basic edits; they are more reliable and return the new bounding box.

## Timeouts

The server waits up to 180 seconds for Blender to answer, then reports "Timeout waiting for Blender response - try simplifying your request". A timed-out command is not retried, because Blender may still be running it. Break the request into smaller steps, and check the Blender window for a blocking dialog.

## Still stuck

Restart both your MCP client and the BlendMCP connection in Blender (disconnect, then connect). When you open an issue, include the output of `get_blender_status`, your Blender version, your OS, and the tool error text. For a Blender-side error, the Blender console often has more detail. Use the [bug report template](https://github.com/owenpkent/blendmcp/issues/new?template=bug_report.yml).
