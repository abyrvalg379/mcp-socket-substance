#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP Socket for Substance 3D Painter — stdio MCP server (mcp-socket family).

Chain: MCP client → this process → TCP 127.0.0.1:9890 → the TCP listener
inside Substance 3D Painter (mcp_socket_substance/server.py, autostarted by the
Painter plugin). Wire protocol is the shared mcp-socket / blender-mcp 1.6.x one.

Run (registered in ZCode config → mcp.servers.substance):
    python.exe substance_mcp.py [--port 9890]

Hand-rolled MCP JSON-RPC (newline-delimited over stdio), stdlib only —
same proven pattern as the nuke_mcp.py / maya_mcp.py / houdini_mcp.py branches.
"""

from __future__ import annotations

import json
import os
import socket
import uuid

_CLIENT_ID = uuid.uuid4().hex
import sys

_DEFAULT_PORT = 9890
_CALL_TIMEOUT = 180.0  # seconds; generous for heavy project queries


def _bridge_port() -> int:
    for i, part in enumerate(sys.argv):
        if part == "--port" and i + 1 < len(sys.argv):
            return int(sys.argv[i + 1])
    env = os.environ.get("SUBSTANCE_MCP_SOCKET_PORT")
    if env:
        return int(env)
    return _DEFAULT_PORT


_MAX_RESPONSE_BYTES = 32 * 1024 * 1024  # runaway guard, replies are small


class _DocFramer:
    """Incremental JSON document boundary scanner (same wire as the bridge).

    No length prefix on the wire, so the reply boundary is found by tracking
    bracket depth over the bytes seen so far — linear, unlike re-parsing the
    whole buffer on every 8 KB chunk.
    """

    __slots__ = ("i", "depth", "in_string", "escaped", "started")

    def __init__(self) -> None:
        self.i = 0
        self.depth = 0
        self.in_string = False
        self.escaped = False
        self.started = False

    def scan(self, buf: bytes) -> int:
        i = self.i
        n = len(buf)
        while i < n:
            c = buf[i]
            if not self.started:
                if c in (0x20, 0x09, 0x0D, 0x0A):
                    i += 1
                    continue
                if c not in (0x7B, 0x5B):
                    self.i = n
                    return -2
                self.started = True
                self.depth = 0
            if self.in_string:
                if self.escaped:
                    self.escaped = False
                elif c == 0x5C:
                    self.escaped = True
                elif c == 0x22:
                    self.in_string = False
            elif c == 0x22:
                self.in_string = True
            elif c in (0x7B, 0x5B):
                self.depth += 1
            elif c in (0x7D, 0x5D):
                self.depth -= 1
                if self.depth == 0:
                    self.i = i + 1
                    return i + 1
            i += 1
        self.i = n
        return -1


def _bridge_call(cmd_type: str, params: dict, port: int) -> dict:
    """One bridge command: fresh socket, JSON in, JSON out.

    The bridge has no length prefix, so the reply boundary comes from the
    incremental bracket scanner — the buffer is never re-parsed per chunk.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=_CALL_TIMEOUT) as sock:
        sock.settimeout(_CALL_TIMEOUT)
        request = {"type": cmd_type, "params": params, "client_id": _CLIENT_ID}
        path = os.path.join(os.path.dirname(__file__), ".bridge-token")
        if os.path.isfile(path):
            with open(path, encoding="ascii") as fh:
                request["token"] = fh.read().strip()
        sock.sendall(json.dumps(request).encode("utf-8"))
        buf = b""
        framer = _DocFramer()
        while True:
            chunk = sock.recv(8192)
            if not chunk:
                break
            buf += chunk
            if len(buf) > _MAX_RESPONSE_BYTES:
                raise RuntimeError(
                    "Bridge reply exceeds %d bytes" % _MAX_RESPONSE_BYTES)
            end = framer.scan(buf)
            if end > 0:
                return json.loads(buf[:end].decode("utf-8"))
    raise RuntimeError("Bridge closed the connection before replying")


TOOLS = [
    {"name": "ping_substance", "bridge": "ping", "params": [],
     "description": ("Check whether the Substance 3D Painter MCP bridge is "
                     "running and reachable. Returns Painter version, pid, "
                     "port, project name, texture-set count.")},
    {"name": "execute_substance_code", "bridge": "execute_substance_code",
     "params": ["code", "undo_chunk"],
     "description": ("Execute Python code inside the running Substance 3D "
                     "Painter. The substance_painter API is preinjected with "
                     "its submodules (substance_painter.project.is_open(), "
                     "substance_painter.layerstack..., plus os/json). Returns "
                     "stdout/stderr and the value of the trailing expression "
                     "or of an optional `result` variable. Layer-stack edits "
                     "of one call become a single undo step "
                     "(undo_chunk=false runs ungrouped). Blocks the Painter "
                     "UI while the code runs.")},
    {"name": "get_scene_info", "bridge": "get_scene_info", "params": [],
     "description": ("Project overview: file path/name/saving state, busy "
                     "flag, last imported mesh, active stack, texture sets "
                     "(stacks, channels, resolution, meshes, UV tiles) and "
                     "predefined export presets. project_open=false when "
                     "nothing is open.")},
    {"name": "get_hierarchy", "bridge": "get_hierarchy",
     "params": ["max_nodes", "texture_set"],
     "description": ("Layer-stack tree per texture set: name, type, visible, "
                     "blending mode, opacity, mask state, content/mask "
                     "effects and nested group layers. Capped at max_nodes "
                     "(default 800); truncated flag tells when it fired. "
                     "texture_set=<name> narrows the output to one set.")},
    {"name": "get_screenshot", "bridge": "get_screenshot",
     "params": ["filepath", "mode", "max_size", "focus"],
     "description": ("PHYSICAL screen capture (QScreen.grabWindow — the "
                     "CopyFromScreen class, correct on scaled monitors; do "
                     "not confuse with QWidget.grab which lies about DPI). "
                     "mode 'viewport' = native 3D view, 'window' = cropped Painter window, 'screen' = "
                     "full screen. focus=true raises Painter first (steals "
                     "focus — use only when acceptable). Returns the "
                     "filepath.")},
    {"name": "get_console_log", "bridge": "get_console_log",
     "params": ["last_n", "filter", "stream"],
     "description": ("Ring buffer of stdout/stderr of the whole Painter "
                     "session (global tee + per-execution captures; last_n "
                     "default 50; filter substring; stream "
                     "'stdout'/'stderr'/both).")},
    {"name": "clear_console_log", "bridge": "clear_console_log", "params": [],
     "description": "Clear the console ring buffer."},
    {"name": "list_instances", "bridge": "list_instances", "params": [],
     "description": ("Live Substance 3D Painter instances from the %TEMP% "
                     "registry (pid, port, version, project). Multi-Painter "
                     "aware: the bridge auto-offsets the port for a second "
                     "instance.")},
    {"name": "replay_last_session", "bridge": "replay_last_session",
     "params": [],
     "description": ("Re-run the modifying commands of the last recorded "
                     "agent session from the JSONL log (read-only steps are "
                     "skipped, a failed step does not stop the rest). "
                     "Painter has no undo-stack API, so a replay cannot be "
                     "rolled back as a whole — use on throwaway projects "
                     "only. Replayed steps are marked replay:true.")},
    {"name": "get_session_log_path", "bridge": "get_session_log_path",
     "params": [],
     "description": ("Path of the newest JSONL agent-session log "
                     "(%TEMP%/mcp_socket_substance/sessions).")},
]


_EXTRA = {
    "get_layer_info": (["name", "uid", "texture_set", "parameters"],
                       "Layer by exact name or hierarchy uid. Optional parameters lists generator keys to return."),
    "get_mesh_maps": (["texture_set"], "Baked map resources per texture set. Null means missing."),
    "search_resources": (["query", "resource_type", "shelf", "limit"],
                         "Search shelf names by substring. Types include SMART_MATERIAL, SUBSTANCE and IMAGE. Limit 1-100."),
    "get_api_help": (["symbol"], "Installed API signature and docs, e.g. layerstack.FillLayerNode.set_source."),
    "diagnose_substance": ([], "Bridge, Python, port, authentication, write lock and project diagnostics.")
}
for _name, (_params, _description) in _EXTRA.items():
    TOOLS.append(dict(name=_name, bridge=_name, params=_params, description=_description))


import runpy
_schema = runpy.run_path(os.path.join(os.path.dirname(__file__), "commands.py"))
_AUTHORING = _schema["TOOLS"]
_SAFE = _schema["SAFE"]
for _name, (_description, _props, _required) in _AUTHORING.items():
    TOOLS.append(dict(name=_name, bridge=_name, params=list(_props), description=_description))


def _tool_schema(tool: dict) -> dict:
    if tool["name"] in _AUTHORING:
        _, fields, required = _AUTHORING[tool["name"]]
        return dict(type="object", properties=fields, required=required, additionalProperties=False)
    props: dict = {}
    required = []
    for param in tool["params"]:
        if param in ("query", "symbol"):
            props[param] = {"type": "string", "minLength": 1}
            required.append(param)
        elif param == "parameters":
            props[param] = {"type": "array", "items": {"type": "string"}}
        elif param == "limit":
            props[param] = {"type": "integer", "minimum": 1, "maximum": 100}
        elif param == "code":
            props[param] = {"type": "string",
                            "description": "Python code to execute in "
                                           "Substance 3D Painter"}
            required.append(param)
        elif param == "undo_chunk":
            props[param] = {"type": "boolean",
                            "description": "group layer-stack edits of the "
                                           "call into one undo step "
                                           "(default true)"}
        elif param == "mode":
            props[param] = {"type": "string", "enum": ["window", "screen", "viewport"],
                            "description": "capture target (default window)"}
        elif param == "stream":
            props[param] = {"type": "string",
                            "description": '"stdout" | "stderr" | "" for both'}
        elif param in ("last_n", "max_nodes", "max_size"):
            props[param] = {"type": "integer"}
        elif param == "texture_set":
            props[param] = {"type": "string",
                            "description": "only this texture set (default all)"}
        elif param == "focus":
            props[param] = {"type": "boolean",
                            "description": "raise Painter before the grab"}
        else:  # filepath
            props[param] = {"type": "string"}
    return {"type": "object", "properties": props, "required": required}


_READ_ONLY_TOOLS = {
    *_EXTRA, *_SAFE,
    "ping_substance", "get_scene_info", "get_hierarchy", "get_screenshot",
    "get_console_log", "list_instances", "get_session_log_path",
}
_DESTRUCTIVE_TOOLS = {
    "execute_substance_code", "replay_last_session",
}


_DESTRUCTIVE_TOOLS.update(set(_AUTHORING) - _SAFE)


def _tool_annotations(name: str) -> dict:
    if name in _READ_ONLY_TOOLS:
        return {"readOnlyHint": True, "openWorldHint": False}
    if name in _DESTRUCTIVE_TOOLS:
        return {"readOnlyHint": False, "destructiveHint": True,
                "openWorldHint": False}
    return {"readOnlyHint": False, "openWorldHint": False}


def _tool_definitions() -> list:
    return [{"name": t["name"], "description": t["description"],
             "inputSchema": _tool_schema(t),
             "annotations": _tool_annotations(t["name"])} for t in TOOLS]


def _call_tool(name: str, arguments: dict, port: int) -> tuple:
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if tool is None:
        raise ValueError(f"Unknown tool: {name}")
    params = {k: v for k, v in (arguments or {}).items() if v is not None}
    try:
        reply = _bridge_call(tool["bridge"], params, port)
    except OSError as exc:
        if name != "diagnose_substance":
            raise
        reply = {"status": "success", "result": {"connected": False, "port": port,
                 "error": str(exc), "hint": "Start Painter and enable the Python plugin."}}
    if name == "diagnose_substance" and reply.get("status") == "success":
        reply["result"].update(stdio_python=sys.executable, encoding=sys.stdout.encoding,
                               tools=len(TOOLS), client_version="0.8.0")
    if reply.get("status") == "success":
        result = reply.get("result", "")
        text = result if isinstance(result, str) else json.dumps(
            result, indent=2, ensure_ascii=False)
        return {"content": [{"type": "text", "text": text or "(no output)"}]}, False
    # A failed snippet keeps what the bridge captured: the stderr it printed
    # and the traceback tail travel with the message, so the caller sees why.
    text = "Bridge error: %s" % reply.get("message", "unknown")
    if reply.get("stderr"):
        text += "\n--- stderr ---\n" + reply["stderr"]
    if reply.get("traceback"):
        text += "\n--- traceback ---\n" + reply["traceback"]
    return {"content": [{"type": "text", "text": text}],
            "isError": True}, True


# ── MCP JSON-RPC loop (newline-delimited over stdio) ──────────────────────

def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id, data: dict) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": data})


def _error(req_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": req_id,
           "error": {"code": code, "message": message}})


def _handle(msg: dict, port: int) -> None:
    method = msg.get("method", "")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        _result(req_id, {
            "protocolVersion": params.get("protocolVersion", "2025-11-25"),
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"listChanged": False, "subscribe": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": "mcp-socket-substance", "version": "0.8.0"},
        })
    elif method == "notifications/initialized":
        pass
    elif method == "ping":
        _result(req_id, {})
    elif method == "resources/templates/list":
        _result(req_id, {"resourceTemplates": []})
    elif method == "tools/list":
        _result(req_id, {"tools": _tool_definitions()})
    elif method == "resources/list":
        _result(req_id, {"resources": []})
    elif method == "resources/read":
        _error(req_id, -32602, "Unknown resource URI: %s"
               % params.get("uri", ""))
    elif method == "prompts/list":
        _result(req_id, {"prompts": []})
    elif method == "prompts/get":
        _error(req_id, -32602, "Unknown prompt: %s" % params.get("name", ""))
    elif method == "tools/call":
        try:
            name = params.get("name", "")
            content, is_error = _call_tool(name,
                                           params.get("arguments", {}),
                                           port)
            result = dict(content)
            if is_error:
                result["isError"] = True
            _result(req_id, result)
        except Exception as exc:  # noqa: BLE001 — report as tool error
            _result(req_id, {"content": [{"type": "text",
                                          "text": f"MCP Socket Substance error: {exc}"}],
                             "isError": True})
    elif req_id is not None:
        _error(req_id, -32601, f"Method not found: {method}")


def main() -> None:
    # MCP pipes carry UTF-8 even when Windows or the parent selects a legacy codec.
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    port = _bridge_port()
    print(f"[MCP_Socket_Substance_server] started, bridge port {port}",
          file=sys.stderr, flush=True)
    for raw_line in sys.stdin:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            msg = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            print(f"[MCP_Socket_Substance_server] JSON parse error: {exc}",
                  file=sys.stderr, flush=True)
            continue
        try:
            _handle(msg, port)
        except Exception:  # noqa: BLE001 — keep the server alive no matter what
            import traceback
            print(f"[MCP_Socket_Substance_server] handler error:\n"
                  f"{traceback.format_exc()}", file=sys.stderr, flush=True)
            if msg.get("id") is not None:
                _error(msg["id"], -32603, "internal error")


if __name__ == "__main__":
    main()
