# MCP Socket for Substance 3D Painter

Local MCP bridge for Substance 3D Painter — the Painter branch of the [mcp-socket](https://github.com/abyrvalg379/mcp-socket) family. A TCP listener runs inside Painter and speaks the same wire protocol as the Blender bridge (blender-mcp 1.6.x compatible), so any MCP client can drive Painter through typed tools.

**Author:** Maksim Kovalev · **Version:** 0.2.1 · **License:** GPL-3.0

*Документация на русском: [README.ru.md](README.ru.md)* · Architecture notes and Painter 12.1 gotchas: [PAINTER.md](PAINTER.md)

## How it works

```
MCP client → substance_mcp.py (stdio) → TCP 127.0.0.1:9890 → mcp_socket_substance/server.py (inside Painter)
```

Painter's Python API and Qt are main-thread-only, so every command is queued and run by a `QTimer` pump on the main thread; the reply is handed to the connection's own writer thread (180 s client cap). Wire protocol — one JSON document per request, no framing:

```
→ {"type": "ping", "params": {}}
← {"status": "success", "result": {...}}
```

The port auto-walks 9890→9900 for a second Painter; a `%TEMP%` instance registry with a 10 s heartbeat tracks live pids.

## Tools (10)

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

Version 0.2.1 uses UTF-8 for stdio regardless of the Windows code page. The installer also adds `-X utf8` for Codex. Other stdio clients can use Painter’s Python and the script path alone. Adapt the following JSON to your client’s configuration format.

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

localhost-only, no authentication, and `execute_substance_code` runs arbitrary Python in your Painter — this is a single-workstation tool for artist+agent workflows, not a service. Do not expose the port.

## Related tools

- [mcp-socket](https://github.com/abyrvalg379/mcp-socket) — the Blender branch of the family (undo checkpoints, console log ring, pipeline FBX presets, offscreen render)
- [mcp-socket-maya](https://github.com/abyrvalg379/mcp-socket-maya) — the Maya branch
- [mcp-socket-houdini](https://github.com/abyrvalg379/mcp-socket-houdini) — the Houdini branch
- [mcp-socket-nuke](https://github.com/abyrvalg379/mcp-socket-nuke) — the Nuke branch
- [PROKLADKA](https://github.com/abyrvalg379/prokladka) — FBX bridge Blender ↔ Maya ↔ Houdini ↔ UE
