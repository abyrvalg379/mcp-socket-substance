# -*- coding: utf-8 -*-
"""Offline test for MCP Socket for Substance 3D Painter — no Painter needed.

Runs the real bridge module (mcp_socket_substance/server.py) in this process
against a STUB substance_painter API, drives it over real TCP and over the
stdio server (substance_mcp.py as a subprocess). The Qt main-thread pump is
replaced by a plain pump thread — the queue path is the production one.

    python test_offline.py

Exit code 0 = every check passed.
"""

import enum
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

EXPECTED_TOOLS = [
    "ping_substance", "execute_substance_code", "get_scene_info",
    "get_hierarchy", "get_screenshot", "get_console_log", "clear_console_log",
    "list_instances", "replay_last_session", "get_session_log_path",
    "get_layer_info", "get_mesh_maps", "search_resources", "get_api_help", "diagnose_substance",
    "create_fill_layer", "add_generator", "set_layer_parameters", "apply_smart_material",
    "compare_before_after", "export_textures", "bake_mesh_maps",
    "set_blending_mode", "set_channel_opacity", "set_active_channels", "move_layer",
    "duplicate_layer", "create_group", "add_filter", "add_anchor_point",
    "bridge_capabilities",
    "query_layers",
    "inspect_effect",
    "audit_project",
    "anchor_dependencies",
    "get_view_state",
    "preview_resources",
    "list_recipes",
    "diff_checkpoint",
    "inspect_projection",
    "get_geometry",
    "edit_mask",
    "add_effect",
    "edit_effect",
    "move_effect",
    "link_anchor_point",
    "set_projection",
    "set_geometry_mask",
    "set_channel_source",
    "resource_io",
    "transfer_layer",
    "batch_edit",
    "checkpoint",
    "edit_session",
    "apply_recipe",
    "set_camera",
    "set_lighting",
    "set_view_mode",
    "capture_views",
    "compare_variants",
    "build_procedural_mask", "inspect_mask_stack", "copy_mask_stack", "combine_masks",
    "build_effect_chain", "validate_dependencies", "list_materials", "inspect_material_template",
    "build_material", "update_material", "create_material_variants", "switch_material_variant",
    "export_material_json", "import_material_json", "validate_material_json", "capture_turntable",
    "capture_channels", "capture_detail", "analyze_image", "compare_images", "generate_visual_report",
    "validate_pbr", "analyze_project_cost", "inspect_resource_usage", "list_export_profiles",
    "plan_texture_export", "export_texture_profile", "export_layer_mask", "validate_export",
    "operation_preflight",
    "inspect_geometry_regions", "resolve_region", "apply_region_mask", "manage_regions",
    "inspect_material_dependencies", "update_material_components", "compare_material_state",
    "create_decal", "inspect_decal", "update_decal", "generate_stencil",
    "generate_procedural_texture", "list_texture_generators", "process_height_normal",
    "generate_damage", "inspect_sbsar", "set_sbsar_parameters", "manage_sbsar_presets",
    "build_resource_catalog", "capture_view_series", "manage_camera_presets", "evaluate_viewpoints",
    "compare_reference", "analyze_texture_maps", "review_material_variants", "pack_texture_channels",
    "export_texture_sets", "export_isolated_layer", "validate_texture_package",
    "start_operation", "get_operation_status", "cancel_operation", "list_operations",
    "inspect_cache", "refresh_cache",
]

# ── stub of the substance_painter API (just what the bridge queries) ──────

STATE = {"project_open": False, "scoped": [], "hits": 0, "log": []}


class ChannelType(enum.Enum):
    BaseColor = 0
    Roughness = 1
    Normal = 2


class NodeType(enum.Enum):
    PaintLayer = "PaintLayer"
    GroupLayer = "GroupLayer"
    Generator = "Generator"


class BlendingMode(enum.Enum):
    Normal = 0
    Multiply = 1


class Resolution:
    def __init__(self, width, height):
        self.width, self.height = width, height


class Channel:
    def __init__(self, ctype, label=""):
        self._type, self._label = ctype, label

    def type(self):
        return self._type

    def label(self):
        return self._label


class Node:
    def __init__(self, name, ntype, children=(), effects=(), visible=True,
                 blending=BlendingMode.Normal, opacity=1.0, has_mask=False):
        self._name, self._type = name, ntype
        self._children, self._effects = list(children), list(effects)
        self._visible, self._blending, self._opacity = visible, blending, opacity
        self._has_mask = has_mask

    def uid(self):
        return 101

    def get_name(self):
        return self._name

    def get_type(self):
        return self._type

    def is_visible(self):
        return self._visible

    def has_blending(self):
        return True

    def get_blending_mode(self, channel=None):
        if channel is None:
            raise ValueError("Channel Type must be provided")
        return self._blending

    def get_opacity(self, channel=None):
        if channel is None:
            raise ValueError("Channel Type must be provided")
        return self._opacity

    def has_mask(self):
        return self._has_mask

    def is_mask_enabled(self):
        return self._has_mask

    def content_effects(self):
        return list(self._effects)

    def mask_effects(self):
        return []


class Group(Node):
    def sub_layers(self):
        return list(self._children)


class Stack:
    def __init__(self, name, channels, owner):
        self._name, self._channels, self._owner = name, channels, owner

    def name(self):
        return self._name

    def all_channels(self):
        return dict(self._channels)

    def material(self):
        return self._owner


class TextureSet:
    def __init__(self, name, stacks, resolution=(2048, 2048), meshes=("body",),
                 uv_tiles=0, layered=False):
        self._name, self._stacks = name, stacks
        self._resolution, self._meshes = resolution, meshes
        self._uv_tiles, self._layered = uv_tiles, layered

    def name(self):
        return self._name

    def all_stacks(self):
        return list(self._stacks)

    def get_resolution(self):
        return Resolution(*self._resolution)

    def all_mesh_names(self):
        return list(self._meshes)

    def all_uv_tiles(self):
        return [object()] * self._uv_tiles

    def is_layered_material(self):
        return self._layered


class _Scoped:
    def __init__(self, name):
        self._name = name

    def __enter__(self):
        STATE["scoped"].append(self._name)

    def __exit__(self, *exc):
        return False


def _install_stub():
    generator = Node("Dirt Generator", NodeType.Generator)
    group = Group("Group 1", NodeType.GroupLayer, children=[
        Node("Paint 2", NodeType.PaintLayer, blending=BlendingMode.Multiply,
             opacity=0.5)])
    root_nodes = [group, Node("Paint 1", NodeType.PaintLayer,
                              effects=[generator], has_mask=True)]
    texture_set = TextureSet("body", [])
    stack = Stack("Stack", {ChannelType.BaseColor: Channel(ChannelType.BaseColor),
                            ChannelType.Roughness: Channel(ChannelType.Roughness)},
                  texture_set)
    texture_set._stacks.append(stack)  # noqa: SLF001 — test wiring

    top = types.ModuleType("substance_painter")
    top.STATE = STATE
    sys.modules["substance_painter"] = top

    def sub(module_name, **attrs):
        module = types.ModuleType("substance_painter." + module_name)
        module.__dict__.update(attrs)
        sys.modules["substance_painter." + module_name] = module
        setattr(top, module_name, module)

    sub("application", version=lambda: "12.1.0-stub",
        version_info=lambda: (12, 1, 0))
    sub("project",
        is_open=lambda: STATE["project_open"],
        name=lambda: "stub_project" if STATE["project_open"] else None,
        file_path=lambda: r"C:\stub\stub_project.spp",
        needs_saving=lambda: False, is_busy=lambda: False,
        get_uuid=lambda: "uuid-123",
        last_imported_mesh_path=lambda: "C:\\stub\\body.fbx")
    sub("textureset",
        all_texture_sets=lambda: [texture_set] if STATE["project_open"] else [],
        get_active_stack=lambda: stack if STATE["project_open"] else None)
    sub("layerstack",
        get_root_layer_nodes=lambda stack_: list(root_nodes) if stack_ is stack else [],
        ScopedModification=_Scoped)
    sub("export", list_predefined_export_presets=lambda: [
        types.SimpleNamespace(name="PBR Metallic Roughness"),
        types.SimpleNamespace(name="Default")])
    sub("resource")
    sub("ui", get_main_window=lambda: None, add_menu=lambda menu: None,
        delete_ui_element=lambda element: None)
    sub("logging", info=lambda msg: STATE["log"].append(msg),
        error=lambda msg: STATE["log"].append(msg),
        warning=lambda msg: None, log=lambda *args: None)


# ── harness ───────────────────────────────────────────────────────────────

class _PumpSentinel:
    """Stands in for the QTimer a Qt-less process cannot create."""

    def isActive(self):
        return True


def _call(port, ctype, params=None, timeout=30):
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(json.dumps({"type": ctype, "params": params or {}}).encode("utf-8"))
        buf = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                raise RuntimeError("bridge closed before replying")
            buf += chunk
            try:
                return json.loads(buf.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue


def _wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _framer_cases():
    from mcp_socket_substance import server, substance_mcp
    two = b'{"a":1}{"b":{"c":[1,2]}}'
    quoted = b'  {"x":"a}\\"b","y":[{}]}'
    for framer_cls in (server._DocFramer, substance_mcp._DocFramer):
        assert framer_cls().scan(two) == 7            # first document only
        assert framer_cls().scan(quoted) == len(quoted)  # braces inside a string
        growing = framer_cls()
        assert growing.scan(b'{"a":') == -1          # incomplete
        assert growing.scan(b'{"a":1}') == 7        # resumes over the whole buffer
        assert framer_cls().scan(b'garbage') == -2
        assert framer_cls().scan(b'[]') == 2


def _tests(port, server):
    """Yield (name, callable) pairs; the runner counts passes/failures."""
    def t_ping():
        reply = _call(port, "ping")
        assert reply["status"] == "success", reply
        result = reply["result"]
        assert result["app"] == "substance3dpainter"
        assert result["bridge_version"] == server.VERSION
        assert result["painter_version"] == "12.1.0-stub"
        assert result["port"] == port and result["pid"] == os.getpid()
        assert result["scene"] == "(no project)" and result["texture_sets"] is None

    def t_scene_closed():
        result = _call(port, "get_scene_info")["result"]
        assert result["project_open"] is False and result["texture_sets"] == []
        assert result["export_presets"] == ["PBR Metallic Roughness", "Default"]

    def t_hierarchy_closed():
        result = _call(port, "get_hierarchy")["result"]
        assert result == {"project_open": False, "texture_sets": [], "total_nodes": 0,
                          "returned": 0, "truncated": False}

    def t_scene_open():
        STATE["project_open"] = True
        result = _call(port, "get_scene_info")["result"]
        assert result["project_open"] is True and result["scene"] == "stub_project"
        assert result["texture_set_count"] == 1
        texture_set = result["texture_sets"][0]
        assert texture_set["name"] == "body" and texture_set["resolution"] == [2048, 2048]
        assert texture_set["meshes"] == ["body"] and texture_set["uv_tiles"] == 0
        channels = texture_set["stacks"][0]["channels"]
        assert [c["type"] for c in channels] == ["BaseColor", "Roughness"]
        assert result["active_stack"] == {"texture_set": "body", "stack": "Stack"}
        ping = _call(port, "ping")["result"]
        assert ping["scene"] == "stub_project" and ping["texture_sets"] == 1
        STATE["project_open"] = False

    def t_hierarchy():
        STATE["project_open"] = True
        result = _call(port, "get_hierarchy")["result"]
        STATE["project_open"] = False
        assert result["project_open"] is True and result["truncated"] is False
        assert result["total_nodes"] == 3 and result["returned"] == 3
        nodes = result["texture_sets"][0]["stacks"][0]["nodes"]
        assert [n["name"] for n in nodes] == ["Group 1", "Paint 1"]
        child = nodes[0]["children"][0]
        assert child["blending_mode"] == "Multiply" and child["opacity"] == 0.5
        assert child["type"] == "PaintLayer" and child["visible"] is True
        paint = nodes[1]
        assert paint["effects"] == [{"uid": "101", "name": "Dirt Generator", "type": "Generator"}]
        assert paint["has_mask"] is True and paint["mask_enabled"] is True
        assert paint["blending_mode"] == "Normal" and paint["opacity"] == 1.0

    def t_hierarchy_cap():
        STATE["project_open"] = True
        capped = _call(port, "get_hierarchy", {"max_nodes": 2})["result"]
        STATE["project_open"] = False
        assert capped["truncated"] is True and capped["returned"] == 2
        assert capped["total_nodes"] == 3            # count ignores the cap
        roots = capped["texture_sets"][0]["stacks"][0]["nodes"]
        assert [n["name"] for n in roots] == ["Group 1"]           # Paint 1 cut off
        assert [c["name"] for c in roots[0]["children"]] == ["Paint 2"]

    def t_execute_thread_and_value():
        reply = _call(port, "execute_substance_code",
                      {"code": "import threading\nresult = threading.current_thread().name"})
        assert reply["status"] == "success", reply
        assert reply["result"]["returned"] == "stub-pump"   # main-thread pump, not the socket thread
        assert reply["result"]["error"] is False
        expr = _call(port, "execute_substance_code", {"code": "2 + 3"})["result"]
        assert expr["returned"] == 5 and expr["value"] == "5"

    def t_execute_prints_once():
        code = "print('HELLO_TAG')\nimport sys; sys.stderr.write('ERR_TAG\\n')\nresult = 'ok'"
        result = _call(port, "execute_substance_code", {"code": code})["result"]
        assert result["stdout"] == "HELLO_TAG\n" and result["stderr"] == "ERR_TAG\n"
        ring = _call(port, "get_console_log", {"filter": "HELLO_TAG"})["result"]
        assert ring["total"] == 1, ring                # captured once, tee bypassed
        only_err = _call(port, "get_console_log", {"stream": "stderr", "filter": "ERR_TAG"})["result"]
        assert only_err["total"] == 1 and only_err["entries"][0]["stream"] == "stderr"

    def t_execute_error():
        reply = _call(port, "execute_substance_code",
                      {"code": "import sys\nsys.stderr.write('boom\\n')\n1/0"})
        assert reply["status"] == "error"
        assert "division by zero" in reply["message"]   # family contract: str(exc)
        assert "ZeroDivisionError" in reply["traceback"]
        assert reply["stderr"] == "boom\n"

    def t_execute_undo_scope():
        STATE["scoped"].clear()
        _call(port, "execute_substance_code", {"code": "result = 1"})
        assert STATE["scoped"] == []                    # no project → no scope
        STATE["project_open"] = True
        _call(port, "execute_substance_code", {"code": "result = 1"})
        _call(port, "execute_substance_code", {"code": "result = 2", "undo_chunk": False})
        _call(port, "execute_substance_code", {"code": "1/0"})   # failing code still closes the scope
        STATE["project_open"] = False
        assert STATE["scoped"] == ["MCP Socket: execute_substance_code"] * 2

    def t_execute_long():
        started = time.monotonic()
        reply = _call(port, "execute_substance_code",
                      {"code": "import time\ntime.sleep(2)\nresult = 'done'"})
        assert reply["result"]["returned"] == "done"
        assert time.monotonic() - started >= 2.0        # idle timeout did not cut it

    def t_console_clear():
        _call(port, "clear_console_log")
        assert _call(port, "get_console_log")["result"]["total"] == 0

    def t_bad_requests():
        reply = _call(port, "no_such_command")
        assert reply["status"] == "error" and "Unknown command type" in reply["message"]
        with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
            sock.sendall(b"not json at all")
            assert json.loads(sock.recv(65536).decode("utf-8"))["status"] == "error"

    def t_instances():
        instances = _call(port, "list_instances")["result"]["instances"]
        assert [i["pid"] for i in instances] == [os.getpid()]
        assert instances[0]["port"] == port and instances[0]["version"] == server.VERSION

    def t_session_log_and_replay():
        STATE["hits"] = 0
        server._record_state.update({"file": None, "last_ts": 0.0})   # fresh session file
        code = "substance_painter.STATE['hits'] += 1\nresult = substance_painter.STATE['hits']"
        first = _call(port, "execute_substance_code", {"code": code})["result"]
        assert first["returned"] == 1
        path = _call(port, "get_session_log_path")["result"]["last_file"]
        assert path and path.endswith(".jsonl")
        assert _wait_for(lambda: os.path.exists(path) and
                         _count_lines(path, '"type": "execute_substance_code"') >= 1)
        _call(port, "ping")                              # never recorded
        _call(port, "get_scene_info")                    # recorded, read-only on replay
        assert _wait_for(lambda: _count_lines(path, '"type": "get_scene_info"') >= 1)
        summary = _call(port, "replay_last_session")["result"]
        assert summary["replayed"] == 1 and summary["failed"] == [], summary
        assert STATE["hits"] == 2                        # the code step ran again
        assert _wait_for(lambda: _count_lines(path, '"replay": true') >= 1)
        assert _count_lines(path, '"type": "ping"') == 0

    def t_screenshot_no_window():
        reply = _call(port, "get_screenshot")
        assert reply["status"] == "error"                # Qt-less process has no window
        assert "window" in reply["message"].lower() or "PySide" in reply["message"]

    yield from [
        ("ping", t_ping),
        ("scene_info: no project", t_scene_closed),
        ("hierarchy: no project", t_hierarchy_closed),
        ("scene_info: project open", t_scene_open),
        ("hierarchy: tree, effects, blending", t_hierarchy),
        ("hierarchy: node cap", t_hierarchy_cap),
        ("execute: main thread + values", t_execute_thread_and_value),
        ("execute: prints captured once", t_execute_prints_once),
        ("execute: error keeps traceback/stderr", t_execute_error),
        ("execute: one undo scope per call", t_execute_undo_scope),
        ("execute: 2 s command survives idle timeout", t_execute_long),
        ("console log clear", t_console_clear),
        ("bad requests answered with errors", t_bad_requests),
        ("instance registry", t_instances),
        ("session log + replay", t_session_log_and_replay),
        ("screenshot without a window", t_screenshot_no_window),
    ]


def _installer_cases(sandbox):
    import zipfile
    import install_substance_mcp as inst
    # source resolution: own folder, a zip with a top-level folder, a wrapper folder
    assert inst.resolve_source(None, sandbox) == HERE
    release = os.path.join(sandbox, "rel")
    os.makedirs(os.path.join(release, "mcp_socket_substance"))
    for rel in ("mcp_socket_substance/__init__.py", "mcp_socket_substance/substance_mcp.py"):
        open(os.path.join(release, rel), "w").close()
    zip_path = os.path.join(sandbox, "release test.zip")
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.write(os.path.join(release, "mcp_socket_substance", "__init__.py"),
                      "mcp_socket_substance_v9/mcp_socket_substance/__init__.py")
        archive.write(os.path.join(release, "mcp_socket_substance", "substance_mcp.py"),
                      "mcp_socket_substance_v9/mcp_socket_substance/substance_mcp.py")
    unpack = tempfile.mkdtemp()
    assert inst.resolve_source(zip_path, unpack) == os.path.join(unpack, "mcp_socket_substance_v9")
    wrapper = os.path.join(sandbox, "wrapper")
    os.makedirs(wrapper)
    os.rename(release, os.path.join(wrapper, "rel"))
    assert inst.resolve_source(wrapper, unpack) == os.path.join(wrapper, "rel")
    try:
        inst.resolve_source(os.path.join(sandbox, "missing.zip"), unpack)
        raise AssertionError("junk source accepted")
    except SystemExit as exc:
        assert "ERROR" in str(exc)

    # JSON harness config (ZCode shape): register, idempotent, replace, dry-run
    cfg = os.path.join(sandbox, "zcode.json")
    with open(cfg, "w", encoding="utf-8") as fh:
        fh.write('{\n    "provider": {"x": 1},\n    "mcp": {"servers": '
                 '{"nuke": {"type": "stdio", "command": "a"}}}\n}\n')
    python = r"C:\P\python.exe"
    script = r"C:\P\plugins\mcp_socket_substance\substance_mcp.py"
    entry = {"type": "stdio", "command": python, "args": [script]}
    assert inst.update_json_config(cfg, entry).startswith("registered")
    data = json.load(open(cfg, encoding="utf-8"))
    assert data["mcp"]["servers"]["substance"] == entry and data["mcp"]["servers"]["nuke"]
    text = open(cfg, encoding="utf-8").read()
    assert text.splitlines()[1] == '    "provider": {'      # indent width kept
    assert os.path.isfile(cfg + inst.BACKUP_SUFFIX)
    assert inst.update_json_config(cfg, entry) == "already registered"
    other = dict(entry, args=[script, "--port", "9891"])
    assert inst.update_json_config(cfg, other, dry_run=True).startswith("would")
    assert json.load(open(cfg, encoding="utf-8"))["mcp"]["servers"]["substance"] == entry
    assert inst.update_json_config(cfg, other).startswith("registered")
    assert json.load(open(cfg, encoding="utf-8"))["mcp"]["servers"]["substance"] == other

    # TOML harness config (Codex shape): append, idempotent, replace in place
    toml = os.path.join(sandbox, "codex.toml")
    with open(toml, "w", encoding="utf-8") as fh:
        fh.write('model = "x"\n\n[features]\nmemories = true\n')
    assert inst.update_toml_config(toml, python, script).startswith("registered")
    text = open(toml, encoding="utf-8").read()
    import tomllib
    parsed = tomllib.loads(text)
    assert parsed["mcp_servers"]["substance"] == {"command": python, "args": ["-X", "utf8", script]}
    assert parsed["features"] == {"memories": True} and text.startswith('model = "x"\n')
    assert inst.update_toml_config(toml, python, script) == "already registered"
    assert inst.update_toml_config(toml, python, r"D:\other.py").startswith("registered")
    assert tomllib.loads(open(toml, encoding="utf-8").read())["mcp_servers"]["substance"]["args"] == ["-X", "utf8", r"D:\other.py"]

    # harness selection: only / skip
    home = os.path.expanduser("~")
    calls = []
    real = inst.update_json_config
    inst.update_json_config = lambda path, entry, dry_run=False: calls.append(path) or ("ZCode", path, "registered")
    try:
        inst.register_harnesses(python, script, only=("zcode",))
        assert calls == ([os.path.join(home, ".zcode", "cli", "config.json")]
                         if os.path.isfile(os.path.join(home, ".zcode", "cli", "config.json")) else [])
        calls.clear()
        inst.register_harnesses(python, script, skip=("zcode", "codex"))
        assert calls == []
    finally:
        inst.update_json_config = real


def _count_lines(path, needle):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return sum(1 for line in fh if needle in line)
    except OSError:
        return 0


def _stdio(port, server):
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "mcp_socket_substance", "substance_mcp.py"),
         "--port", str(port)],
        env=dict(os.environ, PYTHONIOENCODING="cp1251", PYTHONUTF8="0"),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8")

    def rpc(message):
        proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())

    try:
        init = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init["result"]["serverInfo"] == {"name": "mcp-socket-substance",
                                                "version": server.VERSION}
        tools = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        assert [t["name"] for t in tools] == EXPECTED_TOOLS
        by_name = {t["name"]: t for t in tools}
        assert by_name["execute_substance_code"]["inputSchema"]["required"] == ["code"]
        assert by_name["get_screenshot"]["annotations"]["readOnlyHint"] is True
        assert by_name["replay_last_session"]["annotations"]["destructiveHint"] is True
        call = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "ping_substance", "arguments": {}}})
        payload = json.loads(call["result"]["content"][0]["text"])
        assert payload["bridge_version"] == server.VERSION and payload["port"] == port
        unknown = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                       "params": {"name": "no_such_tool", "arguments": {}}})
        assert unknown["result"]["isError"] is True
        failed = rpc({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                      "params": {"name": "execute_substance_code",
                                 "arguments": {"code": "import sys\nsys.stderr.write('boom\\n')\n1/0"}}})
        assert failed["result"]["isError"] is True
        text = failed["result"]["content"][0]["text"]
        assert "division by zero" in text and "ZeroDivisionError" in text
        assert "--- stderr ---\nboom" in text and "--- traceback ---" in text
        for method, expected in (("ping", {}), ("resources/templates/list", {"resourceTemplates": []})):
            assert rpc({"jsonrpc": "2.0", "id": method, "method": method})["result"] == expected
        label = "Грязь по AO — 翡翠"
        echo = rpc({"jsonrpc": "2.0", "id": "тест", "method": "tools/call",
                    "params": {"name": "execute_substance_code",
                               "arguments": {"code": "result = " + repr(label)}}})
        assert echo["id"] == "тест"
        assert json.loads(echo["result"]["content"][0]["text"])["returned"] == label
        resources = rpc({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
        assert resources["result"]["resources"] == []
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


def main() -> int:
    # Private sandbox: test sessions, registry and screenshots must never land
    # next to a live bridge's files in the real %TEMP% directories.
    sandbox = tempfile.mkdtemp(prefix="mcp_socket_substance_test_")
    tempfile.tempdir = sandbox
    _install_stub()
    server = importlib.import_module("mcp_socket_substance.server")
    server._MAIN_TIMER = _PumpSentinel()
    stop_pump = threading.Event()

    def pump():
        while not stop_pump.is_set():
            server._drain_main_queue()
            time.sleep(0.005)

    pump_thread = threading.Thread(target=pump, name="stub-pump", daemon=True)
    pump_thread.start()
    assert server.start(), "bridge did not start"
    port = server._server.port
    print("stub bridge on 127.0.0.1:%d (pid %d)" % (port, os.getpid()))

    results = []

    def run(name, fn):
        try:
            fn()
            results.append((name, True, ""))
        except Exception as exc:  # noqa: BLE001 — a check failure is data
            import traceback
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            results.append((name, False, "line %d: %s | %s: %s"
                            % (frame.lineno, frame.line,
                               type(exc).__name__, exc)))

    try:
        run("doc framer", _framer_cases)
        run("auto-installer", lambda: _installer_cases(sandbox))
        for name, fn in _tests(port, server):
            run(name, fn)
        server._lease["until"] = 0
        run("stdio server JSON-RPC", lambda: _stdio(port, server))
    finally:
        server.stop()
        stop_pump.set()
        pump_thread.join(timeout=3)
        tempfile.tempdir = None
        shutil.rmtree(sandbox, ignore_errors=True)

    failed = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ((" | " + detail) if detail and not ok else ""))
    print("\n=== OFFLINE SUMMARY: %d/%d PASS ===" % (len(results) - len(failed), len(results)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
