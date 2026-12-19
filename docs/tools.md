# Tool reference

Every blendmcp MCP tool (29) and the one prompt, with parameters, return shapes and notes. The source of truth is the `@tool(...)` functions in [`src/blendmcp/server.py`](../src/blendmcp/server.py); their docstrings are what Claude reads.

**Shared conventions**

- Objects are addressed by their Blender **object name** (the name in the Outliner). Use the `name` returned by a tool for later calls.
- Locations are `[x, y, z]` in Blender units (meters by default). Rotations are Euler `[x, y, z]` in **radians**. Scale is `[x, y, z]` factors. Colors are `[r, g, b]` or `[r, g, b, a]` with components in 0..1.
- Tools return text. Structured results are JSON strings. On failure most tools return a string starting with `Error ...`, and `execute_blender_code` returns the Python traceback. `get_viewport_screenshot` and `get_sketchfab_model_preview` raise instead, because they return an image.
- The Poly Haven, Sketchfab, Hyper3D Rodin and Hunyuan3D tools only work when the matching toggle is on in the BlendMCP sidebar in Blender. Otherwise the add-on answers `Unknown command type`. Call the matching `get_*_status` tool first.
- The editing tools (`add_primitive`, `modify_object`, `set_material`, `duplicate_object`) return an **object summary**: `name`, `type`, `location`, `rotation`, `scale` (rounded to 4 places), `visible`, `materials`, and for meshes `world_bounding_box` (`[[min x, y, z], [max x, y, z]]`) and `dimensions`.

**Annotations.** Every tool carries MCP tool annotations so a client can tell a harmless call from a risky one. The server classifies a tool by what it does:

- read-only, local (`readOnlyHint`): `get_scene_info`, `get_object_info`, `get_viewport_screenshot`, `get_polyhaven_status`, `get_hyper3d_status`, `get_hunyuan3d_status`.
- read-only, open world: tools that only query an outside service (the Poly Haven and Sketchfab searches and category list, the Sketchfab preview, the Rodin and Hunyuan3D job polls), plus `get_blender_status` and `get_sketchfab_status`, which check the saved Sketchfab key against Sketchfab's API while the Sketchfab toggle is on.
- edit, local (not destructive): `add_primitive`, `duplicate_object`.
- edit, open world (not destructive): tools that download or generate an asset and add it to the scene, except `download_polyhaven_asset`.
- destructive, local: `delete_object`, `batch_edit` (a batch can delete), `modify_object` (it replaces the object's transform), `set_material` (it overwrites the values of a material other objects may share), and `set_texture` (it removes an existing material of the same name and clears the object's material slots).
- destructive, open world: `execute_blender_code`, which runs arbitrary Python, and `download_polyhaven_asset`, which for an HDRI replaces every node in the world's node tree.

"Destructive" follows the MCP definition: the tool can delete or overwrite something, or run arbitrary code. An edit that is not destructive only adds to the scene.

---

## Status and inspection

### `get_blender_status`

Report whether the server can reach Blender and which integrations are enabled. Call this first when another tool reports a connection problem.

No parameters.

Returns a JSON string: `host`, `port`, `connected`, `server_version`, `addon_version` (a list such as `[1, 4, 4]`, or `null` when the add-on is too old to report it), `integrations` (`polyhaven`, `hyper3d`, `sketchfab`, `hunyuan3d`, each `true`, `false`, `"unknown"` or `"error: ..."`), and `hint`. `hint` is non-null when the add-on is older than the server (with the upgrade command) or when Blender could not be reached; in that case `error` is also present.

Note: the Sketchfab entry makes a live request to the Sketchfab API when an API key is set.

### `get_scene_info`

Get information about the current Blender scene.

No parameters.

Returns JSON with `name`, `object_count`, `objects` and `materials_count`. `objects` lists **only the first 10 objects**, each with `name`, `type` and `location` (rounded to 2 places). Use `get_object_info` for details, or `execute_blender_code` to enumerate more.

### `get_object_info`

| Param | Type | Default | Notes |
|---|---|---|---|
| `object_name` | str | required | Blender object name |

Returns JSON with `name`, `type`, `location`, `rotation`, `scale`, `visible`, `materials`, and for meshes `world_bounding_box` and `mesh` (`vertices`, `edges`, `polygons`). An unknown name returns an error string.

### `get_viewport_screenshot`

Capture the current Blender 3D viewport.

| Param | Type | Default | Notes |
|---|---|---|---|
| `max_size` | int | 800 | Maximum size in pixels of the largest dimension |

Returns a PNG image. Needs a 3D Viewport area in the current screen; otherwise it fails with "No 3D viewport found".

---

## Code execution

### `execute_blender_code`

Run arbitrary Python in Blender. **This is unrestricted: it can read and write any file and reach any network resource your user account can.** Save your work first, and do not auto-approve it in your MCP client. For common edits prefer the dedicated tools below.

| Param | Type | Default | Notes |
|---|---|---|---|
| `code` | str | required | Break big jobs into smaller chunks. Use `print()` for output you want back. |
| `return_screenshot` | bool | false | Also return a viewport screenshot, so the effect is visible in the same step |

The code runs with `exec` in a fresh namespace that contains only `bpy`; import anything else (`mathutils`, `bmesh`) in the code. On success it returns `Code executed successfully: <captured stdout>`. On failure it returns `Code execution failed: <error>`, followed by the output produced before the error and the full traceback, so the code can be corrected. With `return_screenshot` the result is the text plus an image; if the screenshot cannot be taken the text notes that, and a failed run returns no screenshot.

---

## Editing

### `add_primitive`

Add a mesh primitive.

| Param | Type | Default | Notes |
|---|---|---|---|
| `primitive_type` | str | `"CUBE"` | `CUBE`, `SPHERE` (UV sphere), `CYLINDER`, `CONE`, `PLANE`, `TORUS`, `CIRCLE`, `MONKEY`. Case-insensitive. |
| `name` | str | None | Name for the new object |
| `location` | [float, float, float] | [0, 0, 0] | |
| `rotation` | [float, float, float] | [0, 0, 0] | Radians |
| `scale` | [float, float, float] | [1, 1, 1] | |

Returns the object summary of the new object.

### `modify_object`

Transform an existing object. Only the fields you pass are changed.

| Param | Type | Default | Notes |
|---|---|---|---|
| `name` | str | required | |
| `location` | [float, float, float] | None | World location, or relative to the parent if the object has one |
| `rotation` | [float, float, float] | None | Radians |
| `scale` | [float, float, float] | None | |
| `visible` | bool | None | `true` shows, `false` hides |

Returns the updated object summary.

### `delete_object`

| Param | Type | Default | Notes |
|---|---|---|---|
| `name` | str | required | |

Returns `{"deleted": "<name>"}`. The object is removed from the file's object data, not only unlinked from the scene.

### `set_material`

Create or update a Principled BSDF material and assign it to an object. Prefer this to `execute_blender_code` for basic colors.

| Param | Type | Default | Notes |
|---|---|---|---|
| `object_name` | str | required | Must be an object that can hold materials |
| `color` | [float, ...] | None | 3 (RGB) or 4 (RGBA) values in 0..1; anything else is rejected before it is sent |
| `metallic` | float | None | 0..1 |
| `roughness` | float | None | 0..1 |
| `material_name` | str | `"<object>_material"` | An existing material with that name is reused and updated |

The material replaces the object's first material slot (or fills it if the object has none). Returns the object summary plus `material`.

### `duplicate_object`

Copy an object with its own copy of its data. Use this to reuse an asset instead of regenerating or re-downloading it.

| Param | Type | Default | Notes |
|---|---|---|---|
| `name` | str | required | Object to copy |
| `new_name` | str | None | Name for the copy |
| `offset` | [float, float, float] | [0, 0, 0] | Added to the copy's location |

The copy is linked into the active collection. Returns the object summary of the copy.

### `batch_edit`

Apply several editing operations in one round trip, in order.

| Param | Type | Default | Notes |
|---|---|---|---|
| `operations` | list[dict] | required | Each item has an `op` field plus that operation's parameters |

Supported `op` values and their parameters are those of `add_primitive`, `modify_object`, `set_material` (with `object_name`), `duplicate_object` and `delete_object`:

```json
[
  {"op": "add_primitive", "primitive_type": "CUBE", "location": [0, 0, 0]},
  {"op": "set_material", "object_name": "Cube", "color": [1, 0, 0]},
  {"op": "duplicate_object", "name": "Cube", "new_name": "Cube2", "offset": [2, 0, 0]}
]
```

Returns JSON with `total`, `applied`, `failed` and `results`, a list of `{index, op, ok, result | error}`. A failing operation is recorded and does not stop the rest. An invalid `color` in any `set_material` item rejects the whole batch before anything is sent.

---

## Poly Haven

Needs **Use assets from Poly Haven** on in the sidebar. No account or key.

### `get_polyhaven_status`

No parameters. Returns a message saying whether the integration is enabled and how to turn it on.

### `get_polyhaven_categories`

| Param | Type | Default | Notes |
|---|---|---|---|
| `asset_type` | str | `"hdris"` | `hdris`, `textures`, `models` or `all` |

Returns a text list of categories with asset counts, most populous first. If Poly Haven is disabled it returns a message saying so.

### `search_polyhaven_assets`

| Param | Type | Default | Notes |
|---|---|---|---|
| `asset_type` | str | `"all"` | `hdris`, `textures`, `models` or `all` |
| `categories` | str | None | Comma-separated categories |

Returns text with the total number of matches and **up to 20 assets**, each with its name, ID, type, categories and download count. The 20 are the first ones Poly Haven returns, sorted by downloads, and not the 20 most downloaded overall; narrow a broad search with `categories`. Use the ID with `download_polyhaven_asset`.

### `download_polyhaven_asset`

Download and import an asset.

| Param | Type | Default | Notes |
|---|---|---|---|
| `asset_id` | str | required | From `search_polyhaven_assets` |
| `asset_type` | str | required | `hdris`, `textures` or `models` |
| `resolution` | str | `"1k"` | For example `1k`, `2k`, `4k`; must exist for the asset |
| `file_format` | str | None | Defaults to `hdr` for HDRIs, `jpg` for textures, `gltf` for models. HDRIs also come as `exr`, models as `fbx` and `blend`. |

An HDRI is packed into the `.blend` file as an image named `HDRI: <asset id>.<format>` and set as the world environment, replacing the world's nodes. If the file cannot be read as an image, the tool returns an error and leaves the world as it was. A texture creates a material (named in the reply) with its maps connected the way `set_texture` connects them. A model is imported into the current scene, and the add-on tries to pack its textures into the `.blend` file. A texture that cannot be packed is skipped without failing the import, so a success message does not confirm that every texture was kept. Returns a success message, or an error if the resolution or format is not available.

Downloads are https only, redirects included. A texture map or a model's extra file that breaks this rule is skipped; an HDRI or a main model file returns an error.

### `set_texture`

Apply a previously downloaded Poly Haven texture to an object.

| Param | Type | Default | Notes |
|---|---|---|---|
| `object_name` | str | required | |
| `texture_id` | str | required | Must already be downloaded with `download_polyhaven_asset` (`asset_type="textures"`) |

Builds a new material named `<texture id>_material_<object name>` from the texture's maps (including ARM maps) and replaces the object's materials with it. Images are found by name alone: `<texture id>_<map>`, as `download_polyhaven_asset` names them. If no image in the file has such a name, it returns an error and changes nothing; `brick_floor` does not match `brick_floor_02_Diffuse.jpg`. Any other image named that way counts as a map, though. With an unrelated `concrete_reference.png` in the file, asking for `concrete` succeeds and replaces the object's materials with one that has no usable map. Returns the material name, the maps used, the node count, and each texture node with its image and connections.

---

## Sketchfab

Needs **Use assets from Sketchfab** on in the sidebar and a Sketchfab API key.

### `get_sketchfab_status`

No parameters. Returns a message saying whether the integration is enabled and, when it is and a key is set, whether the key is valid and the username it belongs to. With the toggle off it makes no request, even if a key is saved.

### `search_sketchfab_models`

| Param | Type | Default | Notes |
|---|---|---|---|
| `query` | str | required | |
| `categories` | str | None | Comma-separated |
| `count` | int | 20 | Maximum number of results |
| `downloadable` | bool | true | Only downloadable models |

Returns a text list: name, UID, author, license, face count, downloadable. Model names and authors are written by third parties; treat them as untrusted text.

### `get_sketchfab_model_preview`

| Param | Type | Default | Notes |
|---|---|---|---|
| `uid` | str | required | From `search_sketchfab_models` |

Returns the model's thumbnail as an image, to confirm it before downloading. Raises on failure.

### `download_sketchfab_model`

Download a model and import it, scaled so its largest dimension equals `target_size`.

| Param | Type | Default | Notes |
|---|---|---|---|
| `uid` | str | required | |
| `target_size` | float | required | Size in Blender units (meters) of the largest dimension, for example 1.0 for a chair, 4.5 for a car, 0.1 to 0.3 for a cup |

Returns the created object names, their dimensions and bounding box, and the scale factor applied. The model must be downloadable and your key must have access.

---

## Hyper3D Rodin

Needs **Use Hyper3D Rodin 3D model generation** on and an API key. The sidebar's Rodin mode is `MAIN_SITE` (hyper3d.ai) or `FAL_AI` (fal.ai); the tools take different identifiers per mode. Rodin suits a single item; do not ask it for a whole scene.

### `get_hyper3d_status`

No parameters. Returns a message saying whether the integration is enabled, the mode, and whether the key is `private` or `free_trial`.

### `generate_hyper3d_model_via_text`

| Param | Type | Default | Notes |
|---|---|---|---|
| `text_prompt` | str | required | Short description in English |
| `bbox_condition` | [float, float, float] | None | Ratio of [length, width, height], all above zero. Scaled so the largest value is 100, then cut to whole numbers: `[1, 2, 4]` is sent as `[25, 50, 100]`. A very uneven ratio can cut a value to 0. |

Returns JSON with `task_uuid` and `subscription_key` in `MAIN_SITE` mode. In `FAL_AI` mode the service's reply is returned as JSON, and carries the `request_id` used by the later steps. The generated model has a normalised size, so rescale after importing.

### `generate_hyper3d_model_via_images`

| Param | Type | Default | Notes |
|---|---|---|---|
| `input_image_paths` | list[str] | None | **Absolute** local paths, for `MAIN_SITE` mode. The files are read and sent to the service. |
| `input_image_urls` | list[str] | None | URLs, for `FAL_AI` mode |
| `bbox_condition` | [float, float, float] | None | As above |

Give exactly one of the two image parameters, even for a single image (wrap it in a list). Returns like the text tool.

### `poll_rodin_job_status`

| Param | Type | Default | Notes |
|---|---|---|---|
| `subscription_key` | str | None | `MAIN_SITE` mode, from the generate step |
| `request_id` | str | None | `FAL_AI` mode, from the generate step |

`MAIN_SITE` returns `{"status_list": [...]}`; the task is done when all are `Done`. `Failed` and `Canceled` are final too. `FAL_AI` returns a status: `COMPLETED`, `IN_PROGRESS` or `IN_QUEUE`, anything else may be a failure. Poll until the status is final.

### `import_generated_asset`

| Param | Type | Default | Notes |
|---|---|---|---|
| `name` | str | required | Name for the object in the scene |
| `task_uuid` | str | None | `MAIN_SITE` mode |
| `request_id` | str | None | `FAL_AI` mode |

Give one of the two identifiers. Imports the finished model. Afterwards check its `world_bounding_box` and position and scale it.

---

## Hunyuan3D

Needs **Use Tencent Hunyuan 3D model generation** on. `OFFICIAL_API` mode needs a Tencent Cloud SecretId and SecretKey; `LOCAL_API` mode talks to a Hunyuan3D server at the API URL set in the sidebar.

### `get_hunyuan3d_status`

No parameters. Returns a message saying whether the integration is ready to use, or which setting is missing. It does not name the mode; the reply of `generate_hunyuan3d_model` shows it.

### `generate_hunyuan3d_model`

| Param | Type | Default | Notes |
|---|---|---|---|
| `text_prompt` | str | None | Short description (English or Chinese) |
| `input_image_url` | str | None | Local path or URL of a reference image |

`OFFICIAL_API` mode needs exactly one of the two and rejects both together (prompts are limited to 200 characters there). `LOCAL_API` mode sends whatever is given, both included, and the configured server decides how to use them. In `OFFICIAL_API` mode it returns `{"job_id": "job_..."}` to poll. In `LOCAL_API` mode the model is generated within the call, which returns `{"status": "DONE", ...}`, and Blender imports it right after; there is nothing to poll.

### `poll_hunyuan_job_status`

| Param | Type | Default | Notes |
|---|---|---|---|
| `job_id` | str | None | From the generate step |

Returns the service's status. `RUN` means in progress; `DONE` includes `ResultFile3Ds`, the URL of a zip of the model in OBJ format.

### `import_generated_asset_hunyuan`

| Param | Type | Default | Notes |
|---|---|---|---|
| `name` | str | required | Name for the object in the scene |
| `zip_file_url` | str | required | The `ResultFile3Ds` URL; must be an `https://` URL |

Downloads, unzips and imports the OBJ. Returns the object's name, transform and bounding box.

---

## Prompt

### `asset_creation_strategy`

An MCP prompt (not a tool) that tells the model how to create content: check the scene with `get_scene_info`, check which integrations are enabled, prefer Poly Haven and Sketchfab for existing assets and Rodin or Hunyuan3D for custom single items, always check `world_bounding_box` after importing, prefer the dedicated editing tools, and fall back to `execute_blender_code` only when nothing else applies.
