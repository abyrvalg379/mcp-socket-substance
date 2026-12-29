# -*- coding: utf-8 -*-
"""MCP Socket for Substance 3D Painter — TCP bridge inside Painter (mcp-socket family).

Same two-process design as the Blender/Maya/Houdini/Nuke branches; wire protocol
is the shared mcp-socket / blender-mcp 1.6.x one, so the stdio server
(substance_mcp.py) talks to it like any other family member:

  client sends   {"type": "<command>", "params": {...}}
  server replies {"status": "success", "result": ...}
                 {"status": "error",   "message": "..."}

No framing byte — both sides accumulate bytes and scan for the first complete
JSON document.

Commands
    ping                    Painter version, pid, port, project, texture-set count
    get_scene_info          project file/name/saving state, texture sets (stacks,
                            channels, resolution, meshes, UV tiles), export presets
    get_hierarchy           layer-stack tree per texture set (name, type, visible,
                            blending, opacity, mask, effects; capped)
    get_screenshot          PHYSICAL screen capture (QScreen.grabWindow) — mode
                            "window" crops the Painter window, "screen" keeps the
                            full screen
    get_console_log         ring buffer of stdout/stderr (global tee + per-exec)
    clear_console_log
    execute_substance_code  eval→exec in a fresh namespace with the
                            substance_painter API preinjected; captures
                            stdout+stderr, returns the optional ``result``
                            variable; layer-stack edits of one call are grouped
                            into one undo step (ScopedModification)
    list_instances          live Painter instances from the %TEMP% registry
    replay_last_session     re-run the modifying commands of the last recorded
                            session; read-only steps are skipped, a failed step
                            does not stop the rest
    get_session_log_path    path of the newest JSONL session log

Painter rules baked into this module:
  * NO module-level import of substance_painter / PySide2 / PySide6 — a plugin
    doing that dies silently before start_plugin() runs. Everything is lazy.
  * There is no undo-stack API in Painter, so there is no undo_agent_session
    command here; one call = one undo step is the best the API offers.

Threading: the socket lives on a daemon thread; Painter's Python API and Qt
are main-thread-only in a GUI session. Every command is queued and run by a
QTimer pump on the main thread; the reply is handed to the connection's writer
thread, so a slow client never blocks the UI.

Plugin entry points live in mcp_socket_substance/__init__.py:
start_plugin() -> start(), close_plugin() -> stop().
"""

from __future__ import annotations

import ast
import glob
import inspect
import io
import json
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import traceback
import types
from collections import deque
from typing import Any, Dict, Optional

_TAG = "[MCP_Socket_Substance]"
VERSION = "0.8.0"

_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 9890          # Blender 9876, Maya 7777, Houdini/Nuke 9897
_PORT_OFFSETS = 10            # busy port → try 9891, 9892, ... (second Painter)
_ACCEPT_TIMEOUT = 1.0
_RECV_CHUNK = 8192
# Idle read timeout applies only between commands: while one runs the loop
# just re-arms it, so a long export keeps its socket.
_CLIENT_IDLE_TIMEOUT = 60.0
_HANDLER_WARN_SECONDS = 30.0

# Replies leave through the connection's own writer thread; keep one send
# attempt short so a stalled client cannot pin a thread.
_SEND_TIMEOUT = 5.0
# Hard cap on one request document (5 MB is far above any real snippet).
_MAX_REQUEST_BYTES = 5 * 1024 * 1024
# How long to wait for in-flight replies after the client half-closed.
_DRAIN_WAIT_SECONDS = 300.0

_SESSION_GAP = 10.0           # session-file border, seconds (family-wide)
_SESSIONS_KEEP = 30           # newest JSONL files kept
_HEARTBEAT_SECONDS = 10.0     # instance-registry heartbeat (daemon thread)
_STALE_SECONDS = 25.0         # registry entry older than this = dead instance
_UNDO_PREFIX = "MCP Socket"   # ScopedModification name shown in Painter history

# Main-thread pump: a QTimer on Painter's main thread drains the job queue.
_MAIN_POLL_MS = 20
_MAIN_JOBS_PER_TICK = 50
_SCENE_CACHE_EVERY_TICKS = 250    # ≈ 5 s at 20 ms: project name for the registry

_MAX_TEXTURE_SETS = 100
_MAX_LIST = 64

# Submodules exposed through _sp(); missing ones come back as None.
_SP_MODULES = ("application", "project", "textureset", "layerstack", "export",
               "resource", "ui", "logging")


def _keep(name: str, factory):
    """Module global that survives importlib.reload (hot reload through the
    Python menu must not orphan the running server, console ring or timer)."""
    value = globals().get(name)
    if value is None:
        value = factory()
    globals()[name] = value
    return value


# ── stateful globals ──────────────────────────────────────────────────────

_server = None                      # MCPSocketServer
_thread: Optional[threading.Thread] = None
_window = None                      # bridge window (owned by ui.py)
_menu = None                        # "MCP Socket" menu in the main window
_heartbeat_thread: Optional[threading.Thread] = None
_MAIN_TIMER = globals().get("_MAIN_TIMER")   # QtCore.QTimer on the main thread

_tees: Dict[str, Any] = _keep("_tees", dict)
_stop_event = _keep("_stop_event", threading.Event)
_record_lock = _keep("_record_lock", threading.Lock)
_record_state = _keep("_record_state", lambda: {"file": None, "last_ts": 0.0})

# console ring: entries {"ts", "stream", "text"}
_LOG_LOCK = _keep("_LOG_LOCK", threading.Lock)
_LOG_RING: deque = _keep("_LOG_RING", lambda: deque(maxlen=500))

# main-thread pump state
_MAIN_QUEUE: "queue.Queue" = _keep("_MAIN_QUEUE", lambda: queue.Queue())
_pump_ticks = _keep("_pump_ticks", lambda: {"n": 0})
_scene_cache = _keep("_scene_cache", lambda: {"open": False, "name": ""})
_SP: Dict[str, Any] = _keep("_SP", dict)


# ── console ring (global tee + per-execution captures) ───────────────────

def _log_append(stream: str, text: str) -> None:
    if not text:
        return
    with _LOG_LOCK:
        _LOG_RING.append({"ts": time.strftime("%H:%M:%S"),
                          "stream": stream, "text": text[:4000]})


class _Tee:
    """Write-through stream wrapper feeding the console ring.

    Snippet executions bypass it (redirect_stdout inside the handler), so a
    snippet's prints land in the ring exactly once; system messages and
    prints from other tools flow through the tee.
    """

    def __init__(self, original, stream: str):
        self._original = original
        self._stream = stream
        self._partial = ""

    def write(self, text):
        try:
            self._original.write(text)
        except Exception:  # noqa: BLE001 — never break the real stream
            pass
        self._partial += text
        while "\n" in self._partial:
            line, self._partial = self._partial.split("\n", 1)
            _log_append(self._stream, line)
        return len(text)

    def flush(self):
        try:
            self._original.flush()
        except Exception:  # noqa: BLE001
            pass

    def __getattr__(self, name):
        return getattr(self._original, name)


def _install_log_tee() -> None:
    """Idempotent; called on startup and re-checked by the heartbeat
    (self-heal — a reinstall may leave sys.stdout on a stale wrapper)."""
    for name in ("stdout", "stderr"):
        current = getattr(sys, name, None)
        if isinstance(current, _Tee) and current._stream == name:
            continue
        _tees[name] = _Tee(current, name)
        setattr(sys, name, _tees[name])


def _restore_streams() -> None:
    for name, tee in _tees.items():
        try:
            if getattr(sys, name, None) is tee:
                setattr(sys, name, tee._original)
        except Exception:  # noqa: BLE001
            pass
    _tees.clear()


# ── helpers ───────────────────────────────────────────────────────────────

def _jsonify(value: Any) -> Any:
    """Best-effort JSON-safe conversion of an execution result."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


def _sp():
    """Lazy handle on the Painter API: one attribute per submodule (None when
    this Painter build lacks it). Never imported at module level."""
    if not _SP:
        import importlib
        for name in _SP_MODULES:
            try:
                _SP[name] = importlib.import_module("substance_painter." + name)
            except Exception:  # noqa: BLE001 — optional per Painter build
                _SP[name] = None
    return types.SimpleNamespace(**_SP)


def _qt():
    """PySide6 first (Painter 11+), PySide2 fallback (Qt5 builds)."""
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
        return QtCore, QtGui, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore
        return QtCore, QtGui, QtWidgets


def _say(text: str) -> None:
    """Lifecycle message: console ring via print, plus the Painter log."""
    print("%s %s" % (_TAG, text))
    try:
        logging_api = _sp().logging
        if logging_api is not None:
            logging_api.info("%s %s" % (_TAG, text))
    except Exception:  # noqa: BLE001 — logging is best-effort
        pass


def _call(fn, default=None, *args):
    """Call an API getter; any failure yields ``default`` (introspection
    queries must never raise over a missing method)."""
    if not callable(fn):
        return default
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001
        return default


def _method(obj, name: str):
    fn = getattr(obj, name, None)
    return fn if callable(fn) else None


def _channel_query(fn, channel):
    """get_blending_mode / get_opacity take a ChannelType for layer nodes and
    None inside mask stacks — try the documented form, then the bare one."""
    if not callable(fn):
        return None
    attempts = [(channel,)] if channel is not None else []
    attempts.append(())
    for args in attempts:
        try:
            return fn(*args)
        except TypeError:
            continue
        except Exception:  # noqa: BLE001
            return None
    return None


def _enum_name(value) -> Optional[str]:
    """Enum member → its member name; plain values pass through as text."""
    if value is None:
        return None
    name = getattr(value, "name", None)
    if isinstance(name, str) and name:
        return name
    return str(value)


def _res_pair(res) -> Optional[list]:
    try:
        return [int(res.width), int(res.height)]
    except Exception:  # noqa: BLE001
        try:
            return [int(res[0]), int(res[1])]
        except Exception:  # noqa: BLE001
            return None


def _app_version() -> str:
    try:
        application = _sp().application
        return application.version() if application is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def _project_is_open() -> bool:
    try:
        project = _sp().project
        return bool(project.is_open()) if project is not None else False
    except Exception:  # noqa: BLE001
        return False


def _refresh_scene_cache() -> None:
    """Main thread only: project name for the registry heartbeat, which must
    never touch the API from its own thread."""
    try:
        project = _sp().project
        is_open = bool(project.is_open()) if project is not None else False
        _scene_cache["open"] = is_open
        _scene_cache["name"] = (project.name() or "") if is_open else ""
    except Exception:  # noqa: BLE001
        pass


def _script_name() -> str:
    return _scene_cache.get("name", "") if _scene_cache.get("open") else ""


def _main_window(QtWidgets):
    """Painter main window via the official getter; the largest visible
    top-level widget is the fallback."""
    try:
        ui_api = _sp().ui
        if ui_api is not None:
            win = ui_api.get_main_window()
            if win is not None:
                return win
    except Exception:  # noqa: BLE001
        pass
    app = QtWidgets.QApplication.instance()
    if app is None:
        return None
    candidates = [w for w in app.topLevelWidgets()
                  if w.isVisible() and w.isWindow()]
    if not candidates:
        return None
    return max(candidates, key=lambda w: w.width() * w.height())


# ── session log (JSONL, family architecture) ─────────────────────────────

_RECORD_SKIP = {"ping", "get_console_log", "clear_console_log",
                "list_instances", "get_session_log_path",
                "replay_last_session"}
_REPLAY_READONLY = {"ping", "get_scene_info", "get_hierarchy", "get_screenshot",
                    "get_console_log", "clear_console_log", "list_instances",
                    "get_session_log_path", "replay_last_session"}


def _sessions_dir() -> str:
    return os.path.join(tempfile.gettempdir(), "mcp_socket_substance", "sessions")


def _prune_sessions(keep: int) -> None:
    files = glob.glob(os.path.join(_sessions_dir(), "session_*.jsonl"))
    if len(files) <= keep:
        return
    files.sort(key=os.path.getmtime)
    for path in files[:-keep]:
        try:
            os.remove(path)
        except OSError:
            pass


def _record(command: dict, response: dict, replay: bool = False,
            reply_delivered: bool = True) -> None:
    ctype = command.get("type")
    if not isinstance(ctype, str) or ctype in _RECORD_SKIP:
        return
    now = time.time()
    with _record_lock:
        st = _record_state
        if st["file"] is None or (now - st["last_ts"]) > _SESSION_GAP:
            os.makedirs(_sessions_dir(), exist_ok=True)
            _prune_sessions(_SESSIONS_KEEP)
            base = os.path.join(_sessions_dir(),
                                "session_%s.jsonl" % time.strftime("%Y%m%d_%H%M%S"))
            path, n = base, 1
            while os.path.exists(path):     # same-second collision guard
                n += 1
                path = base.replace(".jsonl", "_%d.jsonl" % n)
            st["file"] = path
        st["last_ts"] = now
        entry = {"ts": time.strftime("%H:%M:%S"), "type": ctype,
                 "params": command.get("params") or {},
                 "status": response.get("status")}
        if response.get("status") != "success":
            entry["error"] = response.get("message", "")
        if replay:
            entry["replay"] = True
        if not reply_delivered:
            entry["reply_delivered"] = False
        try:
            with open(st["file"], "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            print("%s session log write failed: %s" % (_TAG, exc))


def _last_session_file() -> Optional[str]:
    files = glob.glob(os.path.join(_sessions_dir(), "session_*.jsonl"))
    if not files:
        return None
    return max(files, key=os.path.getmtime)


# ── project queries ───────────────────────────────────────────────────────

def _stack_channels(stack) -> list:
    channels = _call(_method(stack, "all_channels"), {})
    items = channels.items() if isinstance(channels, dict) else \
        [(None, c) for c in channels]
    out = []
    for ctype, channel in list(items)[:_MAX_LIST]:
        out.append({"type": _enum_name(ctype if ctype is not None
                                       else _call(_method(channel, "type"))),
                    "label": _call(_method(channel, "label"), "")})
    return out


def _stack_info(stack) -> dict:
    return {"name": _call(_method(stack, "name")),
            "channels": _stack_channels(stack)}


def _texture_set_info(ts) -> dict:
    return {
        "name": _call(_method(ts, "name"), ""),
        "stacks": [_stack_info(s) for s in _call(_method(ts, "all_stacks"), [])],
        "resolution": _res_pair(_call(_method(ts, "get_resolution"))),
        "meshes": list(_call(_method(ts, "all_mesh_names"), []))[:_MAX_LIST],
        "uv_tiles": len(_call(_method(ts, "all_uv_tiles"), [])),
        "layered_material": _call(_method(ts, "is_layered_material")),
    }


def _h_ping(params: dict) -> dict:
    server = _server
    texture_sets = None
    if _project_is_open():
        texture_sets = len(_call(_sp().textureset.all_texture_sets, []))
    return {
        "app": "substance3dpainter",
        "bridge_version": VERSION,
        "painter_version": _app_version() or None,
        "pid": os.getpid(),
        "port": server.port if server else None,
        "scene": _script_name() or "(no project)",
        "texture_sets": texture_sets,
        "sessions_dir": _sessions_dir(),
    }


def _h_get_scene_info(params: dict) -> dict:
    sp = _sp()
    out = {"scene": "(no project)", "project_open": False,
           "painter_version": _app_version() or None,
           "active_stack": None, "texture_set_count": 0, "texture_sets": [],
           "export_presets": []}
    if _project_is_open():
        project = sp.project
        out["project_open"] = True
        out["scene"] = _call(project.name) or "(untitled)"
        for key, fn in (("file_path", project.file_path),
                        ("needs_saving", project.needs_saving),
                        ("busy", project.is_busy),
                        ("uuid", project.get_uuid),
                        ("last_imported_mesh_path", project.last_imported_mesh_path)):
            value = _call(fn)
            out[key] = str(value) if key == "uuid" and value is not None else value
        sets = _call(sp.textureset.all_texture_sets, [])
        out["texture_set_count"] = len(sets)
        out["texture_sets"] = [_texture_set_info(ts) for ts in sets[:_MAX_TEXTURE_SETS]]
        active = _call(sp.textureset.get_active_stack)
        if active is not None:
            out["active_stack"] = {
                "texture_set": _call(_method(_call(_method(active, "material")), "name")),
                "stack": _call(_method(active, "name"))}
    out["export_presets"] = [_enum_name(p) or str(p) for p in
                             _call(sp.export.list_predefined_export_presets, [])[:100]]
    out["blending_modes"] = list(getattr(getattr(sp.layerstack, "BlendingMode", None), "__members__", {}))
    if hasattr(sp.export, "list_resource_export_presets"):
        out["resource_export_presets"] = [p.resource_id.name for p in
                                          _call(sp.export.list_resource_export_presets, [])[:200]]
    return out


def _sub_nodes(node) -> list:
    """Children of a group node (GroupLayerNode.sub_layers; sub_nodes on
    other builds)."""
    for name in ("sub_layers", "sub_nodes"):
        value = _call(_method(node, name))
        if isinstance(value, (list, tuple)):
            return list(value)
    return []


def _count_layers(node) -> int:
    return 1 + sum(_count_layers(child) for child in _sub_nodes(node))


def _effect_list(nodes) -> list:
    out = []
    for node in nodes or []:
        out.append({"uid": str(_call(_method(node, "uid"), "")),
                    "name": _call(_method(node, "get_name")),
                    "type": _enum_name(_call(_method(node, "get_type")))})
    return out


def _base_channel(stack):
    """Channel used for blending/opacity queries: BaseColor when present."""
    channels = _call(_method(stack, "all_channels"), {})
    keys = list(channels.keys()) if isinstance(channels, dict) else list(channels)
    for key in keys:
        normalized = (_enum_name(key) or "").replace("_", "").lower()
        if normalized in ("basecolor", "diffuse", "color"):
            return key
    return keys[0] if keys else None


def _node_tree(node, channel, budget: dict) -> Optional[dict]:
    """One layer-stack node with its children; None when the node cap fired."""
    if budget["left"] <= 0:
        budget["truncated"] = True
        return None
    budget["left"] -= 1
    entry = {
        "uid": str(_call(_method(node, "uid"), "")),
        "name": _call(_method(node, "get_name")),
        "type": _enum_name(_call(_method(node, "get_type"))),
        "visible": _call(_method(node, "is_visible")),
        "blending_mode": None,
        "opacity": None,
        "has_mask": _call(_method(node, "has_mask")),
        "mask_enabled": _call(_method(node, "is_mask_enabled")),
        "effects": _effect_list(_call(_method(node, "content_effects"))),
        "mask_effects": _effect_list(_call(_method(node, "mask_effects"))),
        "children": [],
    }
    if _call(_method(node, "has_blending")):
        entry["blending_mode"] = _enum_name(
            _channel_query(_method(node, "get_blending_mode"), channel))
        entry["opacity"] = _channel_query(_method(node, "get_opacity"), channel)
    for child in _sub_nodes(node):
        tree = _node_tree(child, channel, budget)
        if tree is None:
            break
        entry["children"].append(tree)
    return entry


def _h_get_hierarchy(params: dict) -> dict:
    sp = _sp()
    empty = {"project_open": False, "texture_sets": [], "total_nodes": 0,
             "returned": 0, "truncated": False}
    if not _project_is_open():
        return empty
    max_nodes = int(params.get("max_nodes", 800))
    wanted = params.get("texture_set") or None
    budget = {"left": max(1, max_nodes), "truncated": False}
    sets, total = [], 0
    for ts in _call(sp.textureset.all_texture_sets, []):
        name = _call(_method(ts, "name"), "")
        if wanted is not None and name != wanted:
            continue
        stacks = []
        for stack in _call(_method(ts, "all_stacks"), []):
            roots = _call(sp.layerstack.get_root_layer_nodes, [], stack)
            nodes = []
            for node in roots:
                total += _count_layers(node)
                tree = _node_tree(node, _base_channel(stack), budget)
                if tree is None:
                    break
                nodes.append(tree)
            stacks.append({"name": _call(_method(stack, "name")),
                           "channels": _stack_channels(stack),
                           "nodes": nodes})
        sets.append({"name": name, "stacks": stacks})
    return {"project_open": True, "texture_sets": sets, "total_nodes": total,
            "returned": max(1, max_nodes) - budget["left"],
            "truncated": budget["truncated"]}


def _h_get_screenshot(params: dict) -> dict:
    """Physical capture of the screen/window — the family canon.

    grabWindow(0) grabs the QScreen's own buffer (physical pixels), unlike
    QWidget.grab() which re-renders offscreen in logical pixels and hides
    DPI artifacts. Mode "window" crops the Painter window out of that grab.
    """
    _QtCore, QtGui, QtWidgets = _qt()

    mode = params.get("mode", "window")
    if mode not in ("window", "screen", "viewport"):
        raise ValueError("mode must be window, viewport or screen")
    filepath = params.get("filepath") or os.path.join(
        tempfile.gettempdir(), "mcp_socket_substance",
        "shot_%d.png" % int(time.time() * 1000))
    if _readonly() and (params.get("filepath") or params.get("focus")):
        raise PermissionError("Read-only capture requires default path and no focus")
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)

    main = _main_window(QtWidgets)
    if main is None:
        raise RuntimeError("no visible Painter main window")

    if params.get("focus"):
        # Raise Painter before grabbing — otherwise the window rect shows
        # whatever is actually on top. Qt's activateWindow() alone loses to
        # Windows foreground-lock; the ALT-key trick unlocks
        # SetForegroundWindow for our thread (Maya-proven).
        if main.isMinimized():
            main.showMaximized() if main.isMaximized() else main.showNormal()
        main.raise_()
        main.activateWindow()
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.keybd_event(0x12, 0, 0, 0)       # ALT down
            user32.keybd_event(0x12, 0, 2, 0)       # ALT up
            user32.SetForegroundWindow(int(main.winId()))
        except Exception:  # noqa: BLE001 — non-Windows or hardening: Qt-only
            pass
        QtWidgets.QApplication.processEvents()
        main.update()
        time.sleep(1.2)
        QtWidgets.QApplication.processEvents()

    screen = main.screen() or QtWidgets.QApplication.primaryScreen()
    if mode == "viewport":
        viewer = next((v for v in QtWidgets.QApplication.allWidgets()
                       if v.objectName() == "Viewer3D" and v.isVisible()), None)
        if viewer is None or main.isMinimized():
            raise RuntimeError("Show the 3D viewport in Painter first")
        full = viewer.screen().grabWindow(int(viewer.winId()))
        if full.isNull():
            raise RuntimeError("Native viewport capture unavailable")
    else:
        full = screen.grabWindow(0)
    dpr = full.devicePixelRatio() or 1.0

    if mode == "window":
        geo = main.frameGeometry()
        origin = screen.geometry().topLeft()
        x = int((geo.x() - origin.x()) * dpr)
        y = int((geo.y() - origin.y()) * dpr)
        w = int(geo.width() * dpr)
        h = int(geo.height() * dpr)
        x, y = max(0, x), max(0, y)
        w = min(w, full.width() - x)
        h = min(h, full.height() - y)
        pix = full.copy(x, y, w, h)
    else:
        pix = full

    max_size = params.get("max_size")
    if max_size and max(pix.width(), pix.height()) > int(max_size):
        pix = pix.scaledToHeight(
            int(pix.height() * int(max_size) / max(pix.width(), pix.height())),
            QtGui.Qt.SmoothTransformation)

    ok = pix.save(filepath, "PNG")
    if not ok:
        raise RuntimeError("failed to save %s" % filepath)
    return {"filepath": filepath, "mode": mode,
            "width": pix.width(), "height": pix.height(), "dpr": dpr}


def _h_get_console_log(params: dict) -> dict:
    last_n = int(params.get("last_n", 50))
    text_filter = str(params.get("filter", "") or "")
    stream = str(params.get("stream", "") or "")
    with _LOG_LOCK:
        entries = list(_LOG_RING)
    if stream:
        entries = [e for e in entries if e["stream"] == stream]
    if text_filter:
        entries = [e for e in entries if text_filter.lower() in e["text"].lower()]
    return {"total": len(entries), "entries": entries[-last_n:]}


def _h_clear_console_log(params: dict) -> str:
    with _LOG_LOCK:
        _LOG_RING.clear()
    return "console log cleared"


# ── code execution ────────────────────────────────────────────────────────

class CodeExecutionError(RuntimeError):
    """User-code failure that keeps its captured output for the client."""

    def __init__(self, message: str, stdout: str = "", stderr: str = "",
                 traceback_text: str = "") -> None:
        super().__init__(message)
        self.mcp_stdout = stdout
        self.mcp_stderr = stderr
        self.mcp_traceback = traceback_text


def _exec_namespace() -> dict:
    """Fresh namespace per call. The API is preinjected the way the Adobe docs
    spell it: substance_painter.project.is_open(), ..."""
    _sp()
    namespace = {"__builtins__": __builtins__, "os": os, "json": json}
    try:
        import substance_painter
        namespace["substance_painter"] = substance_painter
    except Exception:  # noqa: BLE001
        pass
    return namespace


class _UndoScope:
    """One undo step per call: layerstack.ScopedModification while a project
    is open. Read-only calls are unaffected; when the scope cannot be opened
    the snippet still runs (without the grouping)."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self._cm = None

    def __enter__(self):
        if self.enabled:
            try:
                sp = _sp()
                if sp.layerstack is not None and _project_is_open():
                    self._cm = sp.layerstack.ScopedModification(
                        "%s: execute_substance_code" % _UNDO_PREFIX)
                    self._cm.__enter__()
            except Exception as exc:  # noqa: BLE001 — run ungrouped
                print("%s undo step unavailable: %s" % (_TAG, exc))
                self._cm = None
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        cm, self._cm = self._cm, None
        if cm is None:
            return False
        try:
            cm.__exit__(exc_type, exc, tb)
        except Exception as error:  # noqa: BLE001 — closing must not mask
            print("%s undo step close failed: %s" % (_TAG, error))
        return False


def _h_execute_substance_code(params: dict) -> dict:
    """Run Python inside Painter with the substance_painter API preinjected.

    Behaves like a REPL: the trailing expression's value comes back as
    ``value`` (repr) and ``returned`` (JSON-safe); stdout and stderr are
    captured. A failure raises CodeExecutionError with the traceback, so the
    client sees what broke instead of a bare ``error: true`` flag.

    Undo: by default the snippet runs inside one ScopedModification group
    ("MCP Socket: execute_substance_code") — every layer-stack edit of the
    call becomes a single undo step. ``undo_chunk=False`` runs ungrouped.
    """
    code = params.get("code")
    if not code:
        raise ValueError("code is required")
    undo_chunk = params.get("undo_chunk", True)

    out_buf, err_buf = io.StringIO(), io.StringIO()
    namespace = _exec_namespace()
    ret = None
    has_value = False

    def _run_full():
        nonlocal ret, has_value
        tree = ast.parse(code, "<mcp_socket>", "exec")
        last_expr = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last_expr = ast.Expression(tree.body.pop().value)
            ast.fix_missing_locations(last_expr)
        exec(compile(tree, "<mcp_socket>", "exec"), namespace)
        if last_expr is not None:
            ret = eval(compile(last_expr, "<mcp_socket>", "eval"), namespace)
            has_value = True
        else:
            ret = namespace.get("result")
            has_value = ret is not None

    failure = None
    try:
        import contextlib
        with contextlib.redirect_stdout(out_buf), \
             contextlib.redirect_stderr(err_buf), _UndoScope(undo_chunk):
            _run_full()
    except Exception as exc:  # noqa: BLE001 — reported to the client
        failure = exc
    finally:
        _log_append("stdout", out_buf.getvalue())
        _log_append("stderr", err_buf.getvalue())

    if failure is not None:
        raise CodeExecutionError(
            str(failure) or type(failure).__name__,
            stdout=out_buf.getvalue(), stderr=err_buf.getvalue(),
            traceback_text="".join(traceback.format_exception(
                type(failure), failure, failure.__traceback__)),
        ) from failure

    try:
        value_repr = repr(ret) if has_value else None
    except Exception:  # noqa: BLE001 — exotic objects may fail repr
        value_repr = None
    return {
        "returned": _jsonify(ret),
        "stdout": out_buf.getvalue(),
        "stderr": err_buf.getvalue(),
        "error": False,
        "value": value_repr,
    }


# ── instance registry (multi-Painter, family architecture) ────────────────

def _registry_dir() -> str:
    return os.path.join(tempfile.gettempdir(), "mcp_socket_substance_instances")


def _write_registry() -> None:
    try:
        os.makedirs(_registry_dir(), exist_ok=True)
        data = {"pid": os.getpid(),
                "port": _server.port if _server else None,
                "version": VERSION,
                "scene": _script_name(),
                "ts": time.time()}
        path = os.path.join(_registry_dir(), "pid_%d.json" % os.getpid())
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except OSError as exc:
        print("%s registry write failed: %s" % (_TAG, exc))


def _remove_registry() -> None:
    try:
        os.remove(os.path.join(_registry_dir(), "pid_%d.json" % os.getpid()))
    except OSError:
        pass


def _h_list_instances(params: dict) -> dict:
    fresh, stale = [], 0
    for path in glob.glob(os.path.join(_registry_dir(), "pid_*.json")):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        entry = {"pid": data.get("pid"), "port": data.get("port"),
                 "version": data.get("version"), "scene": data.get("scene"),
                 "age_seconds": round(time.time() - data.get("ts", 0), 1)}
        if entry["age_seconds"] <= _STALE_SECONDS:
            fresh.append(entry)
        else:
            stale += 1
    fresh.sort(key=lambda e: (e["port"] or 0))
    return {"instances": fresh, "stale_seen": stale}


# ── session replay ────────────────────────────────────────────────────────

def _h_replay_last_session(params: dict) -> dict:
    path = _last_session_file()
    if not path:
        return {"replayed": 0, "message": "no session log found"}
    steps = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    steps.append(json.loads(line))
    except (OSError, ValueError) as exc:
        raise RuntimeError("cannot read session log: %s" % exc)

    summary = {"file": path, "total": len(steps), "replayed": 0,
               "skipped_readonly": 0, "skipped_replayed": 0, "failed": []}
    for entry in steps:
        ctype = entry.get("type")
        if ctype in _REPLAY_READONLY or entry.get("status") != "success":
            summary["skipped_readonly"] += 1
            continue
        if entry.get("replay"):
            summary["skipped_replayed"] += 1
            continue
        # No outer undo group here: every step keeps its own ScopedModification
        # (nested groups are not a documented Painter pattern).
        command = {"type": ctype, "params": dict(entry.get("params") or {})}
        response = _execute_command(command, replay=True)
        if response.get("status") == "success":
            summary["replayed"] += 1
        else:
            summary["failed"].append({"type": ctype,
                                      "error": response.get("message", "")})
    return summary


def _h_get_session_log_path(params: dict) -> dict:
    return {"dir": _sessions_dir(), "last_file": _last_session_file()}


def _sets(params):
    if not _project_is_open():
        raise ValueError("Open a Painter project first")
    items = _sp().textureset.all_texture_sets()
    if params.get("texture_set"):
        items = [ts for ts in items if ts.name() == params["texture_set"]]
    if not items:
        raise ValueError("Texture set not found")
    return items


def _resource_id(item):
    rid = getattr(item, "resource_id", item)
    if rid is None:
        return None
    if hasattr(rid, "name"):
        return {"context": str(rid.context), "name": str(rid.name)}
    return str(rid)[:180]


def _maps(params):
    usages = _sp().textureset.MeshMapUsage.__members__
    return {ts.name(): {k: _resource_id(ts.get_mesh_map_resource(v))
                        for k, v in usages.items()} for ts in _sets(params)}


def _search(params):
    query = params.get("query", "").strip().casefold()
    if not query:
        raise ValueError("Supply a resource name")
    limit = min(100, max(1, int(params.get("limit", 20))))
    kind = params.get("resource_type", "").upper()
    rows = []
    for shelf in _sp().resource.Shelves.all():
        if params.get("shelf") and shelf.name() != params["shelf"]:
            continue
        for item in shelf.resources(""):
            rid = item.identifier()
            if query not in rid.name.casefold() or (kind and item.type().name != kind):
                continue
            if len(rows) == limit:
                return {"items": rows, "truncated": True}
            rows.append(dict(_resource_id(rid), type=item.type().name,
                             usages=_call(lambda: [u.name for u in item.usages()], []),
                             shelf=shelf.name(), version=str(rid.version)))
    return {"items": rows, "truncated": False}


def _help(params):
    path = params.get("symbol", "").split(".")
    if path[0] == "substance_painter":
        path.pop(0)
    if not path or path[0] not in _SP_MODULES + ("display", "source", "colormanagement", "levels", "baking", "event"):
        raise ValueError("Use a public Painter symbol, e.g. layerstack.insert_fill")
    import importlib
    obj = importlib.import_module("substance_painter." + path[0])
    for key in path[1:]:
        if not key.isidentifier() or key.startswith("_"):
            raise ValueError("Only public API names are allowed")
        obj = inspect.getattr_static(obj, key)
        if isinstance(obj, (classmethod, staticmethod)):
            obj = obj.__func__
    try:
        signature = str(inspect.signature(obj))
    except (TypeError, ValueError):
        signature = None
    out = {"symbol": ".".join(path), "signature": signature,
           "doc": (inspect.getdoc(obj) or "")[:1600]}
    if inspect.isclass(obj) or inspect.ismodule(obj):
        out["members"] = sorted(k for k in vars(obj) if not k.startswith("_"))[:100]
    return out


def _walk(nodes):
    for node in nodes:
        yield node
        yield from _walk(_sub_nodes(node))


def _source_info(src, keys):
    if src is None:
        return None
    out = {"type": type(src).__name__}
    if hasattr(src, "resource_id"):
        out["resource"] = _resource_id(src)
    if hasattr(src, "get_parameters"):
        values = src.get_parameters()
        out["parameters"] = {k: _jsonify(v) for k, v in list(values.items())[:100]
                             if not keys or k in keys}
    if hasattr(src, "image_inputs"):
        out["inputs"] = {k: _resource_id(_call(src.get_source, None, k))
                         for k in list(src.image_inputs)[:32]}
    if hasattr(src, "get_color"):
        out["color"] = _call(lambda: list(src.get_color().value))
    return out


def _layer(params):
    matches = []
    for ts in _sets(params):
        for stack in ts.all_stacks():
            roots = _sp().layerstack.get_root_layer_nodes(stack)
            for n in _walk(roots):
                match = (str(n.uid()) == str(params["uid"]) if "uid" in params
                         else n.get_name() == params.get("name"))
                if match:
                    matches.append((ts, stack, n))
    if len(matches) != 1:
        raise ValueError("Expected one layer. Use uid from get_hierarchy. Matches: %s"
                         % [str(n.uid()) for _, _, n in matches[:10]])
    ts, stack, node = matches[0]
    keys = params.get("parameters", [])
    out = _node_tree(node, _base_channel(stack), {"left": 1})
    out.pop("children", None)
    out.update(texture_set=ts.name(), stack=stack.name(), channels={})
    for ch in _call(lambda: node.active_channels, stack.all_channels()) or []:
        out["channels"][ch.name] = {
            "opacity": _call(node.get_opacity, None, ch),
            "blend": _enum_name(_call(node.get_blending_mode, None, ch)),
            "source": _source_info(_call(_method(node, "get_source"), None, ch), keys)}
    for dest, method in (("effects", "content_effects"), ("mask_effects", "mask_effects")):
        out[dest] = []
        for fx in (_call(_method(node, method)) or [])[:32]:
            src = _call(_method(fx, "get_source"))
            if src is None and dest == "mask_effects":
                src = _call(_method(fx, "get_source"), None, None)
            blending = {}
            if _call(_method(fx, "has_blending"), False):
                for ch in ([None] if dest == "mask_effects" else stack.all_channels()):
                    blending[ch.name if ch is not None else "mask"] = {
                        "mode": _enum_name(_call(fx.get_blending_mode, None, ch)),
                        "opacity": _call(fx.get_opacity, None, ch)}
            out[dest].append({"blending": blending, "name": fx.get_name(), "uid": str(fx.uid()), "visible": fx.is_visible(),
                              "type": _enum_name(fx.get_type()), "source": _source_info(src, keys)})
    return out


def _diagnose(params):
    import sys
    return dict(_h_ping(params), python=sys.version.split()[0],
                main_thread=threading.current_thread() is threading.main_thread(),
                project_open=_project_is_open(), transport="UTF-8",
                token_required=bool(_token()), read_only=_readonly(),
                write_lock_seconds=max(0, round(_lease["until"] - time.monotonic())))


_installed_token = None


def require_token():
    """Initialize authentication before the Painter plugin binds its port."""
    global _installed_token
    import secrets
    from pathlib import Path
    path = Path(__file__).with_name(".bridge-token")
    if not path.exists():
        with path.open("x", encoding="ascii") as fh:
            fh.write(secrets.token_hex(32))
    _installed_token = _token()
    if not _installed_token:
        raise RuntimeError("Missing .bridge-token")


def _token():
    if _installed_token:
        return _installed_token
    path = os.path.join(os.path.dirname(__file__), ".bridge-token")
    if not os.path.exists(path):
        return ""
    with open(path, encoding="ascii") as fh:
        value = fh.read().strip()
    if not value:
        raise RuntimeError("Empty .bridge-token")
    return value


def _readonly():
    return os.environ.get("SUBSTANCE_MCP_READ_ONLY") == "1" or os.path.isfile(
        os.path.join(os.path.dirname(__file__), ".read-only"))


from . import authoring
from .commands import TOOLS as _AUTHORING, EXTENDED, SAFE
from . import studio


def _author(action, params):
    _, fields, required = _AUTHORING[action]
    if action in ("start_operation","cancel_operation"):
        fields=dict(fields,client_id={})
    if set(params) - fields.keys() or not set(required).issubset(params):
        raise ValueError("Check input fields for " + action)
    if action=="set_layer_parameters" and "color_label" in params:
        if set(params)-{"uid","color_label","stack","texture_set"}:
            raise ValueError("Set color separately")
        stack=authoring._stack(params)
        studio._busy=True
        try:
            return studio.fx.color_label(studio.fx.find(stack,params), stack, params["color_label"])
        finally:
            studio._busy=False
    if action in EXTENDED:
        return studio.dispatch(action, params, sys.modules[__name__])
    if action == "compare_before_after":
        return authoring.compare(params, _h_get_screenshot, _qt)
    if action == "export_textures":
        return authoring.export_textures(params)
    if action == "bake_mesh_maps":
        return authoring.bake(params)
    if action in ("create_fill_layer", "apply_smart_material", "add_generator", "set_layer_parameters"):
        return authoring.edit(action, params, _walk)
    return authoring.layer_edit(action, params, _walk)


_PREVIEW_EXECUTE = {
    "build_procedural_mask", "copy_mask_stack", "combine_masks", "build_effect_chain",
    "build_material", "update_material", "create_material_variants", "import_material_json",
    "export_texture_profile", "export_layer_mask",
    "apply_region_mask", "update_material_components", "create_decal", "update_decal",
    "generate_stencil", "generate_procedural_texture", "process_height_normal", "generate_damage",
    "set_sbsar_parameters", "capture_view_series", "evaluate_viewpoints", "review_material_variants",
    "pack_texture_channels", "export_texture_sets", "export_isolated_layer",
}
_READONLY_ALLOWED = set()


def _writing(command):
    action = command.get("type")
    params = command.get("params") or {}
    if action in ("analyze_image","compare_images","generate_visual_report") and (params.get("report_path") or params.get("diff_path")):
        return True
    if action=="list_operations" and params.get("cleanup_completed"):
        return True
    if action in _PREVIEW_EXECUTE:
        return params.get("execute") is True
    if action in _READONLY_ALLOWED:
        return False
    if action in ("apply_recipe","batch_edit","transfer_layer","resource_io"):
        return params.get("execute") is True
    if action == "bake_mesh_maps":
        return params.get("action") == "start"
    if action == "export_textures":
        return params.get("execute") is True
    return action in _WRITES


_lease = {"owner": None, "until": 0.0}
_WRITES = {"execute_substance_code", "replay_last_session", "clear_console_log"}


_WRITES.update(set(_AUTHORING) - SAFE)


def _guard(command):
    import secrets
    token = _token()
    if token and not secrets.compare_digest(token, str(command.get("token", ""))):
        raise PermissionError("Bridge token mismatch. Check the installed stdio script and port.")
    action = command.get("type")
    if token and _writing(command) and not command.get("client_id"):
        raise PermissionError("Writing requires an MCP client ID")
    if not _writing(command):
        return
    if authoring._job.get("state") in ("running", "restoring"):
        raise RuntimeError("Wait for the current bake to finish")
    if _readonly():
        raise PermissionError("Painter bridge is read-only")
    owner = command.get("client_id") or "legacy"
    if _lease["until"] > time.monotonic() and owner != _lease["owner"]:
        raise PermissionError("Another MCP client holds the write lock. Retry after 60s of inactivity.")
    _lease.update(owner=owner, until=time.monotonic() + 60)


_EXTRA = {"get_layer_info": _layer, "search_resources": _search,
          "get_mesh_maps": _maps, "get_api_help": _help, "diagnose_substance": _diagnose}
_REPLAY_READONLY.update(_EXTRA)
# Replaying IDs against another stack or repeating disk I/O is unsafe.
_REPLAY_READONLY.update(_AUTHORING)
_RECORD_SKIP.update(SAFE)
_RECORD_SKIP.update(_EXTRA)


from .advanced import NEW_ACTIONS as _ADVANCED_ACTIONS
_REPLAY_READONLY.update(_ADVANCED_ACTIONS)
_RECORD_SKIP.update(set(_ADVANCED_ACTIONS) & SAFE)

from functools import partial
COMMANDS = {
    **{key: partial(_author, key) for key in _AUTHORING},
    **_EXTRA,
    "ping": _h_ping,
    "get_scene_info": _h_get_scene_info,
    "get_hierarchy": _h_get_hierarchy,
    "get_screenshot": _h_get_screenshot,
    "get_console_log": _h_get_console_log,
    "clear_console_log": _h_clear_console_log,
    "execute_substance_code": _h_execute_substance_code,
    "list_instances": _h_list_instances,
    "replay_last_session": _h_replay_last_session,
    "get_session_log_path": _h_get_session_log_path,
}


# ── TCP server ────────────────────────────────────────────────────────────

_TRACEBACK_TAIL_LINES = 30


def _error_response(exc: BaseException) -> dict:
    """Protocol error payload: message, short traceback and captured stderr."""
    tb = getattr(exc, "mcp_traceback", None) or "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__))
    response = {
        "status": "error",
        "message": str(exc) or type(exc).__name__,
        "traceback": "\n".join(tb.splitlines()[-_TRACEBACK_TAIL_LINES:]),
    }
    stderr = getattr(exc, "mcp_stderr", "")
    if stderr:
        response["stderr"] = stderr
    return response


class _DocFramer:
    """Incremental JSON document boundary scanner (no length prefix on wire).

    Linear over the bytes received once, unlike a parser that re-runs
    json.loads on every prefix.
    """

    __slots__ = ("i", "depth", "in_string", "escaped", "started")

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.i = 0
        self.depth = 0
        self.in_string = False
        self.escaped = False
        self.started = False

    def scan(self, buf: bytes) -> int:
        """Index just past the first complete document, -1 if incomplete,
        -2 if the buffer does not start with a JSON object/array."""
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


def _execute_command(command: dict, replay: bool = False,
                     record: bool = True) -> dict:
    cmd_type = command.get("type")
    params = command.get("params") or {}
    if not isinstance(cmd_type, str):
        return {"status": "error", "message": "Missing 'type' in command"}
    handler = COMMANDS.get(cmd_type)
    if handler is None:
        return {"status": "error",
                "message": "Unknown command type: %r. Known: %s"
                           % (cmd_type, sorted(COMMANDS))}
    # Bind before calling: a TypeError raised *inside* a handler is an
    # execution error, not a bad request.
    if isinstance(params, dict):
        try:
            inspect.signature(handler).bind(params)
        except TypeError as exc:
            return {"status": "error",
                    "message": "Bad params for %r: %s" % (cmd_type, exc)}
        except (ValueError, AttributeError):
            pass
    _refresh_scene_cache()
    started = time.monotonic()
    try:
        if cmd_type in ("start_operation","cancel_operation"):
            params=dict(params,client_id=command.get("client_id") or "legacy")
            params.pop("admin",None)
        result = handler(params) if isinstance(params, dict) else handler()
    except Exception as exc:  # noqa: BLE001 — protocol error, not a crash
        response = _error_response(exc)
        if record:
            _record(command, response, replay)
        return response
    elapsed = time.monotonic() - started
    if elapsed > _HANDLER_WARN_SECONDS:
        print("%s slow command %r: %.1fs" % (_TAG, cmd_type, elapsed))
    if record:
        _record(command, {"status": "success"}, replay)
    return {"status": "success", "result": result}


class _ClientConnection:
    """One accepted socket: reader thread (recv) + writer thread (sendall).

    Replies are produced on Painter's main thread and queued here, so a slow
    or dead client can never block the UI; the session log is written only
    after the reply was actually sent.
    """

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.replies: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        self._pending = 0
        self._drained = threading.Event()
        self._drained.set()
        self.writer = threading.Thread(target=self._write_loop, daemon=True)

    def start(self) -> None:
        self.writer.start()

    @property
    def pending(self) -> int:
        with self._lock:
            return self._pending

    def expect_reply(self) -> None:
        with self._lock:
            self._pending += 1
            self._drained.clear()

    def deliver(self, response: dict, meta: dict) -> None:
        self.replies.put((response, meta))

    def wait_drained(self, timeout: float) -> bool:
        return self._drained.wait(timeout)

    def close(self) -> None:
        self.replies.put(None)
        try:
            self.sock.close()
        except OSError:
            pass

    def _write_loop(self) -> None:
        while True:
            item = self.replies.get()
            if item is None:
                return
            response, meta = item
            delivered = False
            try:
                self.sock.settimeout(_SEND_TIMEOUT)
                try:
                    data=json.dumps(response,allow_nan=False).encode("utf-8")
                except (TypeError,ValueError) as exc:
                    data=json.dumps({"status":"error","message":"Result cannot be serialized: "+str(exc)}).encode("utf-8")
                self.sock.sendall(data)
                delivered = True
            except OSError as exc:
                print("%s reply not delivered: %s" % (_TAG, exc))
            finally:
                with self._lock:
                    self._pending = max(0, self._pending - 1)
                    if self._pending == 0:
                        self._drained.set()
                if meta.get("command"):
                    _record(meta["command"], meta["response"],
                            reply_delivered=delivered)


class MCPSocketServer:
    """Single-port TCP server marshalling commands to Painter's main thread."""

    def __init__(self, host: str = _DEFAULT_HOST, port: int = _DEFAULT_PORT):
        self.host = host
        self.port = port
        self.preferred_port = port
        self.running = False
        self.socket: Optional[socket.socket] = None
        self._active_clients = 0
        self._total_commands = 0
        self._lock = threading.Lock()
        # Live connections: stop() closes their sockets so reader/writer
        # threads cannot outlive a reload holding an old socket.
        self._connections: set = set()
        self._connections_lock = threading.Lock()

    def start(self) -> bool:
        last_error: Optional[OSError] = None
        for offset in range(_PORT_OFFSETS + 1):
            candidate = self.preferred_port + offset
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == 'nt':
                # Windows: SO_REUSEADDR lets a SECOND Painter bind the same
                # port successfully (both listen, all connections go to the
                # first binder) so the port fallback would never trigger.
                # An exclusive bind makes "port busy" honest and the offset
                # actually work.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((self.host, candidate))
            except OSError as exc:
                sock.close()
                last_error = exc
                continue
            self.port = candidate
            break
        else:
            print("%s failed to bind %s:%d-%d: %s"
                  % (_TAG, self.host, self.preferred_port,
                     self.preferred_port + _PORT_OFFSETS, last_error))
            return False
        sock.listen(1)
        sock.settimeout(_ACCEPT_TIMEOUT)
        self.socket = sock
        self.running = True
        print("%s server started on %s:%d (v%s)"
              % (_TAG, self.host, self.port, VERSION))
        return True

    def stop(self) -> None:
        self.running = False
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass
            self.socket = None
        # Close live connections too: their reader/writer threads must not
        # survive a reload holding an old socket.
        with self._connections_lock:
            connections = list(self._connections)
        for conn in connections:
            conn.close()
        print("%s server stopped" % _TAG)

    def accept_loop(self) -> None:
        sock = self.socket
        if sock is None:
            return
        while self.running:
            try:
                client, address = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if not self.running:
                    break
                time.sleep(0.25)
                continue
            with self._lock:
                self._active_clients += 1
            threading.Thread(target=self._client_loop, args=(client,),
                             daemon=True).start()

    def _client_loop(self, client: socket.socket) -> None:
        # The idle timeout only applies between commands: while one runs the
        # loop re-arms it, so a long export keeps its socket.
        client.settimeout(_CLIENT_IDLE_TIMEOUT)
        conn = _ClientConnection(client)
        conn.start()
        with self._connections_lock:
            self._connections.add(conn)
        buffer = b""
        framer = _DocFramer()
        try:
            while self.running:
                try:
                    data = client.recv(_RECV_CHUNK)
                except socket.timeout:
                    if conn.pending:
                        continue  # command still running — not a zombie
                    print("%s client idle, closing" % _TAG)
                    break
                if not data:
                    if conn.pending:
                        conn.wait_drained(_DRAIN_WAIT_SECONDS)
                    break
                buffer += data
                if len(buffer) > _MAX_REQUEST_BYTES:
                    self._reject(conn, "Request too large: over %d bytes. "
                                       "Split it into several commands."
                                 % _MAX_REQUEST_BYTES)
                    break
                while buffer:
                    end = framer.scan(buffer)
                    if end == -1:
                        break
                    if end < 0:
                        self._reject(conn, "Expected a JSON object or array")
                        return
                    raw, buffer = buffer[:end], buffer[end:]
                    framer.reset()
                    try:
                        command = json.loads(raw.decode("utf-8"))
                    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                        self._reject(conn, "Malformed JSON: %s" % exc)
                        return
                    if not isinstance(command, dict):
                        self._reject(conn, "Command must be a JSON object")
                        return
                    with self._lock:
                        self._total_commands += 1
                    conn.expect_reply()
                    self._dispatch(conn, command)
        except (ConnectionError, OSError) as exc:
            print("%s connection error: %s" % (_TAG, exc))
        except Exception as exc:  # noqa: BLE001 — never die silently
            print("%s client thread crashed: %s" % (_TAG, exc))
            traceback.print_exc()
        finally:
            with self._connections_lock:
                self._connections.discard(conn)
            with self._lock:
                self._active_clients = max(0, self._active_clients - 1)
            conn.close()
            if conn.writer.is_alive() and conn.writer is not threading.current_thread():
                conn.writer.join(timeout=2.0)

    def _reject(self, conn: _ClientConnection, message: str) -> None:
        """Answer an unusable request with one clear error, then drop it."""
        conn.expect_reply()
        conn.deliver({"status": "error", "message": message},
                     {"command": None, "response": {"status": "error"}})
        conn.wait_drained(_SEND_TIMEOUT + 1.0)

    def _dispatch(self, conn: _ClientConnection, command: dict) -> None:
        """Queue the command for Painter's main thread; the connection's
        writer thread sends the reply once the job is done."""
        def runner():
            if not self.running:
                response = {"status": "error",
                            "message": "bridge stopped before the command ran"}
            else:
                try:
                    _guard(command)
                    try:
                        response = _execute_command(command, record=False)
                    finally:
                        if _writing(command):
                            _lease["until"] = time.monotonic() + 60
                except Exception as exc:  # noqa: BLE001 — main-thread marshalling
                    response = {"status": "error",
                                "message": "main thread: %s" % exc}
            conn.deliver(response, {"command": command if response.get("status") == "success"
                                    or "traceback" in response else None, "response": response})

        if _MAIN_TIMER is None:
            response = {"status": "error",
                        "message": "main-thread pump is not running (start "
                                   "the plugin on Painter's main thread)"}
            conn.deliver(response, {"command": None, "response": response})
            return
        _MAIN_QUEUE.put(runner)


# ── UI (thin shell over ui.py; lazy import keeps the plugin import clean) ─

def show_window(*_args) -> None:
    global _window
    try:
        from mcp_socket_substance import ui
    except Exception as exc:  # noqa: BLE001
        print("%s cannot open window: %s" % (_TAG, exc))
        return
    _window = ui.show_window(server_module=sys.modules[__name__],
                             current=_window)


def _close_window() -> None:
    global _window
    if _window is None:
        return
    try:
        _window.close()
        _window.deleteLater()
    except RuntimeError:
        pass  # underlying C++ object already gone
    _window = None


def _install_menu() -> None:
    """Add the "MCP Socket" menu to the main window (non-fatal)."""
    global _menu
    if _menu is not None:
        return
    try:
        ui_api = _sp().ui
        if ui_api is None:
            return
        _QtCore, _QtGui, QtWidgets = _qt()
        if QtWidgets.QApplication.instance() is None:
            print("%s no QApplication yet, menu skipped" % _TAG)
            return
        menu = QtWidgets.QMenu("MCP Socket")
        action = menu.addAction("Open Window")
        action.triggered.connect(show_window)
        ui_api.add_menu(menu)
        _menu = menu
        print("%s menu added" % _TAG)
    except Exception as exc:  # noqa: BLE001 — the bridge works without the menu
        _say("menu not added: %s" % exc)


def _remove_menu() -> None:
    global _menu
    if _menu is None:
        return
    try:
        _call(_method(_sp().ui, "delete_ui_element"), None, _menu)
    except Exception:  # noqa: BLE001
        pass
    _menu = None


# ── heartbeat (daemon thread — instance registry; never touches the API) ──

def _heartbeat_loop() -> None:
    while not _stop_event.wait(timeout=_HEARTBEAT_SECONDS):
        _install_log_tee()      # self-heal: reinstall may leave stale wrappers
        if _server is not None and _server.running:
            _write_registry()


def _start_heartbeat() -> None:
    global _heartbeat_thread
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        return
    _stop_event.clear()
    _write_registry()
    _heartbeat_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
    _heartbeat_thread.start()


def _stop_heartbeat() -> None:
    _stop_event.set()


# ── main-thread pump ──────────────────────────────────────────────────────

def _drain_main_queue() -> None:
    """Run queued command jobs (main thread only)."""
    if studio._busy:
        return
    for _ in range(_MAIN_JOBS_PER_TICK):
        try:
            job = _MAIN_QUEUE.get_nowait()
        except queue.Empty:
            return
        try:
            job()
        except Exception:  # noqa: BLE001 — a broken job must not kill the pump
            print("%s main-thread job crashed" % _TAG)
            traceback.print_exc()


def _pump() -> None:
    """QTimer slot. The timer is connected once and survives reloads, so this
    looks everything up in module globals at call time."""
    _drain_main_queue()
    if _server is None or not _server.running:
        return
    _pump_ticks["n"] += 1
    if _pump_ticks["n"] % _SCENE_CACHE_EVERY_TICKS == 0:
        _refresh_scene_cache()


def _ensure_main_pump() -> bool:
    """Create (or revive) the QTimer that runs commands on Painter's main
    thread. Creating a QTimer is only legal on that thread."""
    global _MAIN_TIMER
    if _MAIN_TIMER is not None:
        try:
            if not _MAIN_TIMER.isActive():
                _MAIN_TIMER.start(_MAIN_POLL_MS)
            return True
        except RuntimeError:    # underlying C++ object gone (app reset)
            _MAIN_TIMER = None
    if threading.get_ident() != threading.main_thread().ident:
        _say("start() must be called on Painter's main thread")
        return False
    try:
        QtCore, _QtGui, _QtWidgets = _qt()
    except Exception as exc:  # noqa: BLE001
        _say("Qt import failed (%s) — main-thread pump not available" % exc)
        return False
    timer = QtCore.QTimer()
    timer.timeout.connect(_pump)
    timer.start(_MAIN_POLL_MS)
    _MAIN_TIMER = timer
    return True


# ── start/stop (called from the plugin entry points, main thread) ─────────

def start(port: int = _DEFAULT_PORT) -> bool:
    global _server, _thread
    if _server is not None and _server.running:
        print("%s already running on %s:%d" % (_TAG, _server.host, _server.port))
        return True
    if not _ensure_main_pump():
        return False
    _server = MCPSocketServer(port=port)
    if not _server.start():
        _server = None
        return False
    _thread = threading.Thread(target=_server.accept_loop, daemon=True)
    _thread.start()
    _install_log_tee()
    _start_heartbeat()
    _install_menu()
    _say("listening on %s:%d (Painter %s)"
         % (_server.host, _server.port, _app_version() or "?"))
    return True


def stop() -> None:
    global _server, _thread
    from .operations import QUEUE
    QUEUE.stop_all()
    if _server:
        _server.stop()
        _server = None
    _thread = None
    _stop_heartbeat()
    _remove_registry()
    _restore_streams()
    _remove_menu()
    _close_window()
    print("%s stopped" % _TAG)
