# MCP Socket for Substance 3D Painter

Local MCP bridge for Substance 3D Painter — the Painter branch of the [mcp-socket](https://github.com/abyrvalg379/mcp-socket) family. A TCP listener runs inside Painter and speaks the same wire protocol as the Blender bridge (blender-mcp 1.6.x compatible), so any MCP client can drive Painter through typed tools.

**Author:** Maksim Kovalev · **Version:** 0.7.0 · **License:** GPL-3.0

*Документация на русском: [README.ru.md](README.ru.md)*

## What's new in 0.7.0

- **90 MCP tools**: all 60 tools from 0.6.0 are preserved with their names and arguments, plus 30 procedural texturing, material, visual-review, validation and export tools.
- **Procedural masks**: presets and JSON effect chains (generator, fill, levels, compare, blur, histogram scan, slope blur, filter, anchor point), dependency/cycle validation, mask inspection, reconstruction copy and blending (Multiply, Add, Subtract, Max, Min, Overlay, Screen, Normal).
- **Material builder**: 10 editable multi-layer PBR materials, global parameters (age, wear, dirt, dust, rust, humidity, oil, roughness, metalness, colours, scale, seed, intensity, quality), deterministic plans, component control, protected updates, variants and portable JSON.
- **Recipes and export profiles**: 51 JSON recipes across METALS, PAINT, WEAR, CORROSION, DIRT, ENVIRONMENT and MANUFACTURING; 7 export profiles (Blender Principled, Maya Arnold, Unreal, Unity URP/HDRP, Generic MR/SG).
- **Visual review and image analysis**: turntable (1–36 views), channel captures, macro shots, contact sheets, local PNG/QImage analysis, diff maps, PBR validation, heuristic cost/resource analysis, preflight and structured transaction reports.
- Tested with Painter 12.1 and one texture set. export_texture_profile runs a native preset for one selected or active set. Custom names, channel selection, UDIM and packing overrides are planning options only. Check actual files in the manifest.
- update_material adjusts existing fill values and opacity. Create a variant for changes to structure, seed or projection. Copy masks to unmasked targets only. Reconstruction omits paint strokes.


## How it works

```
MCP client → substance_mcp.py (stdio) → TCP 127.0.0.1:9890 → mcp_socket_substance/server.py (inside Painter)
```

Painter's Python API and Qt are main-thread-only, so every command is queued and run by a `QTimer` pump on the main thread; the reply is handed to the connection's own writer thread (180 s client cap). Wire protocol — one JSON document per request, no framing:

```
→ {"type": "ping", "params": {}, "token": "<local token>"}
← {"status": "success", "result": {...}}
```

The port auto-walks 9890→9900 for a second Painter; a `%TEMP%` instance registry with a 10 s heartbeat tracks live pids.

## Tools (90)

| Tool | Purpose |
|------|---------|
| `ping_substance` | Painter version, pid, port, project, texture-set count |
| `execute_substance_code` | Python inside Painter — the `substance_painter` API preinjected, stdout/stderr captured, optional `result` variable returned JSON-safely; a failed snippet returns its stderr and traceback; layer-stack edits of one call become one undo step |
| `get_scene_info` | project file/name/saving state, busy flag, last imported mesh, active stack, texture sets (stacks, channels, resolution, meshes, UV tiles), export presets |
| `get_hierarchy` | layer-stack tree per texture set: type, visibility, blending mode, opacity, mask state, content/mask effects, nested groups; capped at `max_nodes`, `texture_set` narrows the output |
| `get_screenshot` | **physical** screen capture via `QScreen.grabWindow` (honest on scaled monitors, unlike `QWidget.grab`); `mode="window"` crops the Painter window, `"screen"` keeps everything; `focus=true` raises Painter first |
| `get_console_log` | ring buffer of the whole Painter session's stdout/stderr — a global tee plus per-execution captures (`last_n` / `filter` / `stream`) |
| `clear_console_log` | clear the ring |
| `list_instances` | live Painter instances from a `%TEMP%` registry (pid, port, version, project) |
| `replay_last_session` | **DESTRUCTIVE** re-run of the modifying commands of the last recorded session (read-only steps skipped, replayed steps marked) |
| `get_session_log_path` | path of the newest JSONL session log |
| `get_layer_info` | Channels, opacity, sources and effects by exact layer name or uid |
| `get_mesh_maps` | Mesh maps by texture set. Null indicates no assigned resource |
| `search_resources` | Resource ID substring with optional shelf, resource_type and limit (1–100) |
| `get_api_help` | Signature and help from the installed Painter API |
| `diagnose_substance` | Versions, Python, encoding, port, project and write lock |

## Workflows in 0.7.0

Start with `bridge_capabilities` and `query_layers`. Check UIDs, resources and channels. Preview `apply_recipe` with `{"recipe":"edge_wear","seed":42,"intensity":0.45}`. Add `"execute":true` to create the group. The 51 recipes in recipes.json combine Smart Masks and Grunge. For resources without a random seed, seed controls a UV offset. Restrict localized effects such as weld discoloration manually.

Preview batch_edit, resource_io and transfer_layer before passing execute=true. Batches run up to 50 actions. Check completed steps after an error. In-memory checkpoints restore matching node settings only. Structure, sources and strokes are outside their scope. Hiding an MCP Edits group preserves its contents.

Labels require a visible Layers row. View modes and effect ordering depend on the English UI. Resource previews show the current Assets results. Avoid interacting during capture. Mesh masking was tested live. UDIM and cross-set transfer were tested with Python doubles.

### Additional tools

- `bridge_capabilities`, `query_layers`, `inspect_effect`, `audit_project`, `anchor_dependencies`
- `get_view_state`, `preview_resources`, `list_recipes`, `diff_checkpoint`, `inspect_projection`, `get_geometry`
- `edit_mask`, `add_effect`, `edit_effect`, `move_effect`, `link_anchor_point`
- `set_projection`, `set_geometry_mask`, `set_channel_source`, `resource_io`, `transfer_layer`
- `batch_edit`, `checkpoint`, `edit_session`, `apply_recipe`
- `set_camera`, `set_lighting`, `set_view_mode`, `capture_views`, `compare_variants`

## Layers and blending in 0.7.0

Use `get_scene_info` to discover `blending_modes` in the installed Painter version. Valid modes depend on node and channel. Use the string IDs in `get_hierarchy` and verify the resulting values with `get_layer_info`.

| Tool | Usage |
|---|---|
| `set_blending_mode` | Set the blend for one channel or effect. Example `{"uid":"123","channel":"BaseColor","mode":"Multiply"}`. |
| `set_channel_opacity` | Set one opacity from 0 to 1. For a mask effect supply the layer and effect IDs without a channel, e.g. `{"uid":"123","effect_uid":"127","opacity":0.65}`. |
| `set_active_channels` | Replace the enabled channels of a fill layer. Include every desired name in `channels`. Inspect sources first. |
| `create_group` | Create a top group with `name`, optionally inside `parent_uid`. To wrap contiguous siblings supply `layer_uids` instead of a parent. |
| `duplicate_layer` | Duplicate a layer by `uid` via the Layers panel. Optional `name` sets a unique new name. |
| `move_layer` | Reorder visible siblings by `uid`, `target_uid` and `side` (`above` or `below`). See restrictions below. |
| `add_filter` | Insert a FILTER resource such as `blur/blur`. Set `context` to `content` or `mask`. Check `usages` before insertion. |
| `add_anchor_point` | Insert a named anchor in content or in an existing mask. Returns `effect_uid`. |

To combine generators, use `add_generator` with `append=true` on an existing mask. Set the mode with the layer `uid` and generator `effect_uid`. Omit `channel` for mask effects and specify it for content effects. If the bottom layer should interact with layers outside its group, check the group’s `Passthrough` mode on that channel.

**UI operations.** On Painter 12.1, duplication and grouping use native actions on the visible Layers panel and change selection. Renaming may require a separate undo step. Moving requires explicit permission to control the physical mouse and `allow_mouse=true`. Tested on Windows at 100% scaling. Bring Painter to the foreground with both uniquely named rows fully visible in the active stack. Release buttons and modifiers. Keep the window active during the drag. After any error inspect the actual order with `get_hierarchy` before retrying. Read-only mode blocks all eight operations. Session replay skips them.

## Texturing

The default target is the active stack. Specify `texture_set` and optionally `stack` for another target. Use string `uid` values from `get_hierarchy` in the current project. Edit layers in painting mode.

| Tool | Purpose |
|---|---|
| `create_fill_layer` | Create a uniquely named top fill with `channels`, e.g. `{"BaseColor":[0.25,0.12,0.05],"SpecularRoughness":0.8}`. Values range from 0 to 1. RGB uses sRGB. |
| `add_generator` | Add a black mask and generator to an unmasked layer. Supply `uid` and `resource`, e.g. `mg_dirt/mg_dirt`. |
| `set_layer_parameters` | Set visibility, name, opacity across active channels or replace fill sources. Use `parameters` for a mask generator, specifying `generator_uid` when several exist. |
| `apply_smart_material` | Insert a top group using exact `resource` and `shelf` from `search_resources` with type `SMART_MATERIAL`. The default shelf is `starter_assets`. |
| `compare_before_after` | Call `action="before"`, edit and wait for redraw, then call `action="after"`. Keep the camera and window fixed. One baseline per instance. Returns temporary PNG paths. |
| `export_textures` | Use `preset` from `get_scene_info`, `directory` (new absolute path) and `size` (128–8192, power of two). Preview by default. `execute=true` writes 8-bit PNGs for one stack. Review `files` and `not_written`. |
| `bake_mesh_maps` | Use `action="preview"` with `texture_set` for enabled maps and log₂ resolution. `action="start"` with matching `confirm_maps` replaces those maps using current settings. Poll `action="status"` until `finished` and inspect `status`. |

Layer edits use Painter history groups. Obtain permission before export or baking. Session replay skips these seven commands. Read-only mode permits comparison, previews and status checks. Bakes started from painting mode return to it automatically. These commands do not save SPP files.

## Using v0.7.0

- `get_screenshot(mode="viewport")` captures the visible Viewer3D without side panels. Tested with an overlapping window on Windows and Painter 12.1. View overlays remain. Keep Painter unminimized.
- `get_layer_info(name="AO Dirt - Umber", parameters=["dirt_level"])` filters generator parameters. Use the string `uid` from `get_hierarchy` for duplicate names. Map and layer queries accept `texture_set`.
- `search_resources(query="mg_dirt", resource_type="SUBSTANCE")` searches resource IDs. `get_api_help(symbol="layerstack.FillLayerNode.set_source")` reads API documentation without executing user code.
- Run `diagnose.cmd` with Painter open to check paths, configurations, UTF-8, tool discovery and connectivity. Close Painter and clients before `uninstall.cmd --dry-run` and `uninstall.cmd`. Standard entries are removed. Check customized entries separately. The plugin is moved to a backup beside plugins. Remove other clients’ entries separately.


## Agent ergonomics

- **One call = one undo step** — by default `execute_substance_code` opens a `layerstack.ScopedModification("MCP Socket: execute_substance_code")`, so every layer-stack edit of the call is rolled back by a single Undo in Painter. `undo_chunk=false` runs ungrouped. Painter exposes no undo-stack API, so there is no `undo_agent_session` tool in this branch — the session log is the audit trail.
- **Session log + replay** — every recorded command appends a JSON line to `%TEMP%\mcp_socket_substance\sessions\`; a >10 s gap starts a new file, the 30 newest are kept. `replay_last_session` re-runs the modifying commands and marks replayed steps `replay: true`; without an undo-stack API a replay cannot be rolled back as a whole, so it is for throwaway projects.
- **Menu + window** — a **MCP Socket → Open Window** menu opens a status window: version header, start/stop, session log path, console log viewer.

## Install

**Windows, one step:** close Painter and your MCP clients, extract the release and double-click `install.cmd` — or drag the release zip onto it. The installer finds everything else itself: Painter's plugin folder, the Python shipped with Painter (you need no Python of your own), the autostart flag and the Codex / ZCode configurations present on the machine, where it registers the server (each config is backed up first; an identical entry is never rewritten). For any other MCP client it prints ready-to-paste JSON and TOML examples. Restart your MCP client.

Then start Painter — the listener auto-starts on `127.0.0.1:9890` (busy port → walks +1…+10 for a second Painter).

| Option | Effect |
|--------|--------|
| `install.cmd --dry-run` | show the plan, change nothing |
| `install.cmd --no-register` | install the plugin only, print the config entry |
| `install.cmd --skip codex` / `--only zcode` | leave a harness config alone / register in one only |

Any OS or by hand: `python install_substance_mcp.py` (Python 3.8+, Painter closed). If your setup keeps the "launch at start" flag elsewhere, tick `mcp_socket_substance` in the Painter **Python** menu once — Painter remembers it.

### Connect from any MCP client

Version 0.7.0 uses UTF-8 for stdio regardless of the Windows code page. The installer also adds `-X utf8` for Codex. Other stdio clients can use Painter’s Python and the script path alone. Adapt the following JSON to your client’s configuration format.

```json
{
  "mcpServers": {
    "substance": {
      "command": "C:\\Program Files\\Adobe\\Adobe Substance 3D Painter\\resources\\pythonsdk\\python.exe",
      "args": ["C:\\Users\\you\\Documents\\Adobe\\Adobe Substance 3D Painter\\python\\plugins\\mcp_socket_substance\\substance_mcp.py"]
    }
  }
}
```

TOML-configured clients:

```toml
[mcp_servers.substance]
command = 'C:\Program Files\Adobe\Adobe Substance 3D Painter\resources\pythonsdk\python.exe'
args = ["-X", "utf8", 'C:\Users\you\Documents\Adobe\Adobe Substance 3D Painter\python\plugins\mcp_socket_substance\substance_mcp.py']
```

`--port 9891` or the `SUBSTANCE_MCP_SOCKET_PORT` env var selects a second Painter instance.

## Smoke test

Repository tools (not part of the release zip):

```
python tests/socket_smoke.py substance   # live bridge, read-only
python test_offline.py                   # no Painter needed
```

`tests/socket_smoke.py` talks raw TCP to the live bridge and only sends read-only commands (`ping`, `get_scene_info`, `get_hierarchy`, `list_instances`, `get_session_log_path`) — safe to run mid-session. `test_offline.py` runs the real bridge module and the installer against a stub API over real TCP and the stdio server as a subprocess (19 checks). The same smoke script with no arguments also probes the Blender (`:9876`), Maya (`:7777`), Houdini (`:9877`) and Nuke (`:9897`) branches of the family. `python build_release.py` builds the release zip.

## Security

The localhost bridge uses `.bridge-token` next to the installed script. Processes with access to the user's files can read it. Never distribute the installed directory or expose the port. Update both components together and restart clients.

`execute_substance_code` runs arbitrary Python. Install with `install.cmd --read-only` to block Python, replay and log clearing. Project inspection and screenshots remain available. A normal reinstall enables writes. Each stdio process holds a 60-second lease after its last write, including any Python execution. Clients sharing one process share its lease.

## Related tools

- [mcp-socket](https://github.com/abyrvalg379/mcp-socket) — the Blender branch of the family (undo checkpoints, console log ring, pipeline FBX presets, offscreen render)
- [mcp-socket-maya](https://github.com/abyrvalg379/mcp-socket-maya) — the Maya branch
- [mcp-socket-houdini](https://github.com/abyrvalg379/mcp-socket-houdini) — the Houdini branch
- [mcp-socket-nuke](https://github.com/abyrvalg379/mcp-socket-nuke) — the Nuke branch
- [PROKLADKA](https://github.com/abyrvalg379/prokladka) — FBX bridge Blender ↔ Maya ↔ Houdini ↔ UE
