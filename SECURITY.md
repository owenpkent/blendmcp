# Security Policy

## Threat model

BlendMCP lets an MCP client run commands inside your Blender process. That is its purpose, not a vulnerability. The things worth understanding:

- **`execute_blender_code` runs unrestricted Python in Blender, with your full access to the machine.** The add-on passes the code to `exec`. It can read and write any file and reach any network resource your user account can, not only the open scene. BlendMCP does not sandbox or filter it; permissioning belongs in the MCP client. Do not auto-approve this tool, and save your work before using it.
- **The add-on's socket has no authentication.** While you are connected (the sidebar button is on), the add-on listens on `localhost` at the sidebar port (default 9876) and accepts JSON commands from any local process, whether or not it is the MCP server. Any such process can call `execute_code`. Do not connect on a shared machine, and disconnect when you are not using it. The add-on binds the loopback interface only; do not change that or forward the port to a network you do not control. If you point `BLENDER_HOST` at a remote machine, the traffic is unauthenticated and unencrypted.
- **Text nobody vetted reaches the model.** Sketchfab model names and authors, object and material names in scenes you open, and Blender's error output all end up in tool results, and any of it can be written to look like an instruction. Treat these as untrusted input, and keep human approval on tools that change the scene or run code.
- **Tool arguments can name local files.** `generate_hyper3d_model_via_images` reads the image files at the paths it is given and sends their contents to Hyper3D, and `generate_hunyuan3d_model` can read a local image path and send it to the configured Hunyuan3D API. Together with `execute_blender_code`, a model can read any file you can.
- **Third-party assets are downloaded and opened.** With the integrations switched on, the add-on downloads files from Poly Haven, Sketchfab, Hyper3D, and Tencent Cloud (or the Hunyuan3D URL you configure) and imports them into Blender (glTF, FBX, OBJ and `.blend` files, and archives). The Sketchfab and Hunyuan3D imports reject zip entries that try to escape the extraction folder. Every download URL (the ones Poly Haven, Sketchfab and Hyper3D name in their replies, and the Hunyuan3D zip URL the caller passes in) must be https, and so must every redirect on the way to the file, or the add-on refuses it. Ids that go into an API URL or a temporary file name (a Sketchfab uid, a Poly Haven asset id, a Hyper3D task or request id) must be plain tokens. Import assets only from services you trust, and expect imported files to be handled by Blender's own importers.
- **API keys live in the Blender scene.** The Hyper3D, Sketchfab and Hunyuan3D keys are scene properties that the sidebar shows as password fields. No option excluding them from saving is set, so Blender writes them into the `.blend` file. Do not share a `.blend` file with keys filled in. The Hyper3D "free trial" key is a fixed public value in the add-on's source, shared by everyone who uses it.
- **Outbound network traffic.** Only to the services whose toggles you turn on: Poly Haven (`api.polyhaven.com`), Sketchfab (`api.sketchfab.com`), Hyper3D Rodin (`hyperhuman.deemos.com` or `queue.fal.run`, by mode), Tencent Cloud (`hunyuan.tencentcloudapi.com`) or your own Hunyuan3D server. A saved Sketchfab key is checked against Sketchfab by `get_sketchfab_status` and `get_blender_status` only while the Sketchfab toggle is on. BlendMCP collects no telemetry. Every outbound request has a timeout.
- **What BlendMCP does to narrow this.** The add-on is off until you click connect, binds `localhost` only, and registers integration commands only when their toggle is on. The server does not connect until a tool needs Blender. The editing tools (`add_primitive`, `modify_object`, `set_material`, `duplicate_object`, `delete_object`, `batch_edit`) take structured arguments, validate them, and do not execute code, so a client can approve them separately from `execute_blender_code`. What BlendMCP cannot do is tell a real MCP server from another local process posing as one.

## Supported versions

BlendMCP is distributed as a single package with no long-term support branches.
Only the latest released version on PyPI receives security fixes.

| Version | Supported |
| ------- | --------- |
| latest  | yes       |
| older   | no        |

## Reporting a vulnerability

Please report suspected vulnerabilities privately so a fix can be prepared
before public disclosure. Do not open a public issue for security reports.

Two ways to report:

1. GitHub private vulnerability reporting: open the repository's "Security" tab
   and choose "Report a vulnerability".
2. Email: Owenpkent@gmail.com

Please include enough detail to reproduce the issue: affected version, the
component (the MCP server, the Blender add-on, or a dependency), and a proof of
concept if you have one.

## What to expect

- An acknowledgement of your report, typically within a few days.
- An assessment of severity and the affected components.
- A fix released to PyPI once validated, with credit to the reporter if desired.

## Scope notes

- The MCP server runs over stdio by default and connects to a local Blender
  add-on listening on `localhost:9876` by default. It is intended to run on a trusted
  local machine, not exposed to untrusted networks.
- The `execute_blender_code` tool runs arbitrary Python inside Blender by
  design. Treat any client connected to the server as fully trusted.
