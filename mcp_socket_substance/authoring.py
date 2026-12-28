# Typed authoring commands. Painter and Qt imports stay inside handlers.
import math
import uuid
from pathlib import Path


def _stack(p):
    import substance_painter.project as project
    import substance_painter.textureset as ts
    if not project.is_open() or project.is_busy():
        raise RuntimeError("Open a project and wait for Painter to become idle")
    if _job.get("state") in ("running", "restoring"):
        raise RuntimeError("A bake is running. Check bake_mesh_maps action=status")
    if "texture_set" not in p and "stack" not in p:
        stack = ts.get_active_stack()
        if stack is None:
            raise ValueError("No active stack")
        return stack
    stacks = [s for t in ts.all_texture_sets() if t.name() == p.get("texture_set")
              for s in t.all_stacks() if "stack" not in p or s.name() == p["stack"]]
    if len(stacks) != 1:
        raise ValueError("Specify one existing texture_set and stack")
    return stacks[0]


def _resource(p, kind, usage="GENERATOR"):
    import substance_painter.resource as r
    rows = [item.identifier() for shelf in r.Shelves.all()
            if shelf.name() == p.get("shelf", "starter_assets")
            for item in shelf.resources("") if item.type().name == kind
            and item.identifier().name == p["resource"]
            and (kind != "SUBSTANCE" or any(u.name == usage for u in item.usages()))]
    if len(rows) != 1:
        raise ValueError("Expected one exact resource ID. Check search_resources and shelf")
    return rows[0]


def _number(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError("Channel values and opacity must be in [0,1]")
    return float(value)


def _values(stack, values):
    import substance_painter.layerstack as ls
    names = {c.name: c for c in stack.all_channels()}
    if not isinstance(values, dict) or not values:
        raise ValueError("Supply channel values, e.g. BaseColor or SpecularRoughness")
    result = {}
    for key, value in values.items():
        if key not in names:
            raise ValueError("Available channels: " + ", ".join(names))
        rgb = value if isinstance(value, list) else [value] * 3
        if len(rgb) != 3:
            raise ValueError("Expected scalar or RGB triple")
        result[names[key]] = ls.Color(*map(_number, rgb))
    return result


def _parameters(source, values):
    if not isinstance(values, dict) or not values:
        raise ValueError("Supply generator parameters")
    current = source.get_parameters()
    for k, v in values.items():
        if k not in current:
            raise ValueError("Unknown parameter: " + k)
        if isinstance(current[k], float) and type(v) in (float, int) and math.isfinite(v):
            continue
        if type(v) != type(current[k]) or type(v) not in (bool, int, str):
            raise ValueError("Unsupported parameter type: " + k)
    source.set_parameters(values)
    actual = source.get_parameters()
    return {k: actual[k] for k in values}


def edit(action, p, walk):
    import substance_painter.layerstack as ls
    stack = _stack(p)
    roots = ls.get_root_layer_nodes(stack)
    nodes = list(walk(roots))
    options = {}
    new = action in ("create_fill_layer", "apply_smart_material")
    if new:
        name = p.get("name", p.get("resource", "")).strip()
        if not name or any(n.get_name() == name for n in nodes):
            raise ValueError("Choose a nonempty unique layer name")
        pos = (ls.InsertPosition.above_node(roots[0]) if roots else
               ls.InsertPosition.from_textureset_stack(stack))
        if "parent_uid" in p:
            parent = _lookup(nodes, p["parent_uid"])
            if not isinstance(parent, ls.GroupLayerNode):
                raise ValueError("Parent must be a group")
            pos = ls.InsertPosition.inside_node(parent, ls.NodeStack.Substack)
    else:
        matches = [n for n in nodes if str(n.uid()) == p["uid"]]
        if len(matches) != 1:
            raise ValueError("Layer uid not found in target stack")
        node = matches[0]
    if action == "apply_smart_material":
        rid = _resource(p, "SMART_MATERIAL")
    if action == "add_generator":
        rid = _resource(p, "SUBSTANCE")
        if node.has_mask() and p.get("append") is not True:
            raise ValueError("Existing mask preserved. Choose a layer without a mask")
    if action == "create_fill_layer" or "channels" in p:
        colors = _values(stack, p["channels"])
        if not new and (not isinstance(node, ls.FillLayerNode) or
                        not set(colors).issubset(node.active_channels)):
            raise ValueError("Only active fill channels can be edited")
    if "opacity" in p:
        opacity = _number(p["opacity"])
    if action == "set_layer_parameters":
        if not {"channels", "visible", "opacity", "parameters", "name"}.intersection(p):
            raise ValueError("No changes requested")
        if "visible" in p and type(p["visible"]) is not bool:
            raise ValueError("visible must be boolean")
        if "name" in p and (not p["name"].strip() or any(
                n.uid() != node.uid() and n.get_name() == p["name"] for n in nodes)):
            raise ValueError("Choose a unique name")
        if "parameters" in p:
            fx = [f for f in node.mask_effects() if isinstance(f, ls.GeneratorEffectNode)
                  and ("generator_uid" not in p or str(f.uid()) == p["generator_uid"])]
            if len(fx) != 1:
                raise ValueError("Select exactly one mask generator by generator_uid")
    with ls.ScopedModification("MCP Socket: " + action):
        if action == "create_fill_layer":
            node = ls.insert_fill(pos)
            node.set_name(name)
            node.active_channels = set(colors)
        elif action == "apply_smart_material":
            node = ls.insert_smart_material(position=pos, smart_material=rid)
            node.set_name(name)
        elif action == "add_generator":
            created_mask = not node.has_mask()
            if created_mask:
                node.add_mask(ls.MaskBackground.Black)
            try:
                gen = ls.insert_generator_effect(ls.InsertPosition.inside_node(node, ls.NodeStack.Mask), rid)
                options["generator_uid"] = str(gen.uid())
                if "parameters" in p:
                    options["parameters"] = _parameters(gen.get_source(), p["parameters"])
            except Exception:
                if created_mask:
                    node.remove_mask()
                elif "generator_uid" in options:
                    raise RuntimeError("Generator inserted. Check parameters or undo once.")

                raise
        elif action == "set_layer_parameters":
            if "parameters" in p:
                options["parameters"] = _parameters(fx[0].get_source(), p["parameters"])
            if "name" in p:
                node.set_name(p["name"])
            if "visible" in p:
                node.set_visible(p["visible"])
        if "channels" in p:
            for channel, color in colors.items():
                node.set_source(channel, color)
        if "opacity" in p:
            channels = node.active_channels if isinstance(node, ls.FillLayerNode) else stack.all_channels()
            for channel in channels:
                node.set_opacity(opacity, channel)
    return dict(uid=str(node.uid()), name=node.get_name(), visible=node.is_visible(),
                texture_set=stack.material().name(), stack=stack.name(), **options)


_shots = {}


def compare(p, screenshot, qt):
    import substance_painter.project as project
    stack = _stack({})
    key = (str(project.get_uuid()), project.file_path(), stack.material().name(), stack.name())
    mode = p["action"]
    if mode not in ("before", "after"):
        raise ValueError("Expected before or after")
    if mode == "after" and key not in _shots:
        raise ValueError("Capture before in this project and stack first")
    _, gui, _ = qt()
    shot = screenshot({"mode": "viewport", "max_size": 1400})
    path = shot["filepath"]
    image = gui.QImage(path)
    if image.isNull():
        raise RuntimeError("Empty viewport")
    if mode == "before":
        _shots.clear()
        _shots[key] = (path, image)
        return {"before": path}
    first, left = _shots[key]
    if left.size() != image.size():
        raise ValueError("Viewport resized. Capture before again")
    w, h = image.width(), image.height()
    canvas = gui.QImage(w * 2 + 4, h + 40, gui.QImage.Format_RGB32)
    canvas.fill(gui.QColor("#202124"))
    pen = gui.QPainter(canvas)
    try:
        pen.setPen(gui.QColor("#ffffff"))
        pen.setFont(gui.QFont("Segoe UI", 13))
        for x, label, frame in ((0, "BEFORE", left), (w + 4, "AFTER", image)):
            pen.drawText(x + 14, 27, label)
            pen.drawImage(x, 40, frame)
    finally:
        pen.end()
    out = str(Path(path).with_name("compare_" + uuid.uuid4().hex + ".png"))
    if not canvas.save(out):
        raise RuntimeError("Could not save comparison")
    return {"before": first, "after": path, "comparison": out}


def export_textures(p):
    import substance_painter.export as exp
    stack = _stack(p)
    root = Path(p["directory"])
    if not root.is_absolute():
        raise ValueError("Use an absolute, new output directory")
    if root.exists():
        raise FileExistsError("Select a new directory to avoid overwriting textures")
    presets = [x.resource_id.url() for x in exp.list_resource_export_presets()
               if x.resource_id.name == p["preset"]]
    presets += [x.url for x in exp.list_predefined_export_presets() if x.name == p["preset"]]
    if len(presets) != 1:
        raise ValueError("Expected one exact export preset name")
    size = p.get("size", 2048)
    if size not in (128, 256, 512, 1024, 2048, 4096, 8192):
        raise ValueError("Size must be a power of two from 128 to 8192")
    name = stack.material().name()
    if stack.name():
        name += "/" + stack.name()
    cfg = dict(exportShaderParams=False, exportPath=root.as_posix(),
               defaultExportPreset=presets[0], exportList=[{"rootPath": name}],
               exportParameters=[{"parameters": dict(sizeLog2=int(math.log2(size)),
                                 fileFormat="png", paddingAlgorithm="infinite", bitDepth="8")}])
    files = [Path(f) for group in exp.list_project_textures(cfg).values() for f in group]
    if not files or len(set(files)) != len(files) or any(root.resolve() not in f.resolve().parents for f in files):
        raise ValueError("Empty, duplicate or unsafe destination paths")
    if p.get("execute") is not True:
        return {"status": "preview", "files": list(map(str, files)), "size": size}
    root.mkdir(parents=True, exist_ok=False)
    outcome = exp.export_project_textures(cfg)
    return {"status": outcome.status.name, "files": [str(f) for f in files if f.is_file()],
            "not_written": [str(f) for f in files if not f.is_file()],
            "size": size, "message": outcome.message}


_job = {"state": "idle"}
_stop = None


def bake(p):
    global _stop
    import substance_painter.baking as b
    import substance_painter.event as ev
    action = p.get("action", "preview")
    if action == "status":
        return dict(_job)
    if action not in ("preview", "start") or not p.get("texture_set"):
        raise ValueError("Specify texture_set for preview or start")
    ts = _stack(p).material()
    cfg = b.BakingParameters.from_texture_set(ts)
    maps = sorted(i.name for i in cfg.get_enabled_bakers())
    report = dict(texture_set=ts.name(), maps=maps, enabled=cfg.is_textureset_enabled(),
                  size_log2=list(cfg.common()["OutputSize"].value()))
    if action == "preview":
        return dict(report, state="preview")
    if not maps or not report["enabled"] or sorted(p.get("confirm_maps", [])) != maps:
        raise ValueError("Check preview and pass the exact enabled confirm_maps to replace")
    import substance_painter.ui as ui
    import substance_painter.project as project
    from PySide6.QtCore import QTimer
    original = ui.get_current_mode()
    project_id = project.get_uuid()
    job_id = uuid.uuid4().hex

    def restore():
        if _job.get("job_id") != job_id:
            return
        try:
            if (project.is_open() and project.get_uuid() == project_id
                    and ui.get_current_mode() == ui.UIMode.Baking):
                ui.switch_to_mode(ui.UIMode.Edition)
            _job["mode"] = ui.get_current_mode().name
        except Exception as exc:
            _job["mode_error"] = str(exc)
        finally:
            _job["state"] = "finished"

    def ended(event):
        global _stop
        _job.update(state="finished", status=event.status.name)
        _stop = None
        ev.DISPATCHER.disconnect(ev.BakingProcessEnded, ended)
        if original == ui.UIMode.Edition:
            _job["state"] = "restoring"
            QTimer.singleShot(250, restore)

    ev.DISPATCHER.connect_strong(ev.BakingProcessEnded, ended)
    _job.clear()
    _job.update(report, state="running", job_id=job_id)
    try:
        _stop = b.bake_async(ts)
    except Exception:
        ev.DISPATCHER.disconnect(ev.BakingProcessEnded, ended)
        _job.update(state="failed")
        raise
    return dict(_job)


def _panel():
    from PySide6 import QtWidgets
    panels = [w for w in QtWidgets.QApplication.allWidgets()
              if w.metaObject().className() == "Alg::LayersStackView" and w.isVisible()]
    if len(panels) != 1:
        raise RuntimeError("Show exactly one Layers panel")
    return panels[0]


def _drag_rows(panel, source, target, side):
    """Move between two visible rows in the foreground Windows Layers panel."""
    import ctypes as ct
    import threading
    import time
    from ctypes import wintypes as wt
    from PySide6 import QtWidgets, QtCore
    if not panel.isActiveWindow() or panel.window().isMinimized():
        raise RuntimeError("Bring Painter to the foreground before moving layers")
    ratio=panel.window().devicePixelRatioF()
    if not 1<=ratio<=4:
        raise RuntimeError("Unsupported DPI scale")
    def row(name):
        found = [w for w in panel.findChildren(QtWidgets.QWidget)
                 if w.metaObject().className() == "Alg::LayerView" and w.isVisible()
                 and any(x.text() == name for x in w.findChildren(QtWidgets.QLabel)
                         if x.isVisible())]
        if len(found) != 1:
            raise ValueError("Both rows must be visible and have unique names")
        return found[0]
    def point(widget, offset):
        pt = widget.mapToGlobal(QtCore.QPoint(68, offset))
        hit = QtWidgets.QApplication.widgetAt(pt)
        if not hit or not (widget == hit or widget.isAncestorOf(hit)):
            raise ValueError("Expose both layer rows in the Layers panel")
        local=panel.window().mapFromGlobal(pt)
        return round(local.x()*ratio),round(local.y()*ratio)
    src, dst = row(source), row(target)
    x, y = point(src, 21)
    dx, dy = point(dst, 2 if side == "above" else 41)
    u = ct.WinDLL("user32")
    u.GetForegroundWindow.restype = wt.HWND
    u.WindowFromPoint.argtypes = [wt.POINT]
    u.WindowFromPoint.restype = wt.HWND
    u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    u.GetAncestor.restype = wt.HWND
    hwnd = int(panel.window().winId())
    def screen_point(x,y):
        point=wt.POINT(x,y)
        u.ClientToScreen.argtypes=[wt.HWND,ct.POINTER(wt.POINT)]
        if not u.ClientToScreen(hwnd,ct.byref(point)):
            raise RuntimeError("ClientToScreen failed")
        return point.x,point.y
    x,y=screen_point(x,y)
    dx,dy=screen_point(dx,dy)
    old = wt.POINT()
    if not u.GetCursorPos(ct.byref(old)):
        raise RuntimeError("Cursor unavailable")
    errors = []

    def focus_ok(px, py):
        return (u.GetForegroundWindow() == hwnd and
                u.GetAncestor(u.WindowFromPoint(wt.POINT(px, py)), 2) == hwnd)

    def perform():
        pressed = False
        try:
            if not focus_ok(x, y) or not focus_ok(dx, dy):
                raise RuntimeError("Painter must be foreground and unobstructed")
            if any(u.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18)):
                raise RuntimeError("Release buttons and modifiers first")
            if not u.SetCursorPos(x, y):
                raise RuntimeError("Cursor move failed")
            time.sleep(.09)
            actual = wt.POINT()
            if (not focus_ok(x, y) or not u.GetCursorPos(ct.byref(actual))
                    or (actual.x, actual.y) != (x, y)):
                raise RuntimeError("Cursor moved during preflight")
            u.mouse_event(2, 0, 0, 0, 0)
            pressed = True
            time.sleep(.09)
            for i in range(1, 15):
                px, py = x + (dx-x)*i//14, y + (dy-y)*i//14
                if not focus_ok(px, py) or not u.SetCursorPos(px, py):
                    raise RuntimeError("Drag interrupted. Verify order before retrying")
                time.sleep(.028)
            time.sleep(.15)
        except Exception as exc:
            errors.append(exc)
        finally:
            if pressed:
                u.mouse_event(4, 0, 0, 0, 0)
            u.SetCursorPos(old.x, old.y)

    thread = threading.Thread(target=perform, daemon=True)
    thread.start()
    while thread.is_alive():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 15)
        thread.join(.005)
    QtWidgets.QApplication.processEvents()
    if errors:
        raise errors[0]


def _siblings(ls, node):
    parent = node.get_parent()
    return parent.sub_layers() if parent else ls.get_root_layer_nodes(node.get_stack())


def _ids(nodes):
    return [str(n.uid()) for n in nodes]


def _layer_action(ls, stack, selected, title, shortcut):
    from PySide6.QtGui import QKeySequence
    panel = _panel()
    actions = [a for a in panel.actions() if a.text() == title]
    if not actions:
        actions = [a for a in panel.actions() if a.shortcut() == QKeySequence(shortcut)]
    if len(actions) != 1:
        raise RuntimeError("Painter action unavailable: " + title)
    ls.set_selected_nodes(selected)
    if len(selected) == 1:
        ls.set_selection_type(selected[0], ls.SelectionType.Content)
    if set(_ids(ls.get_selected_nodes(stack))) != set(_ids(selected)) or not actions[0].isEnabled():
        raise RuntimeError("Check layer selection and active stack")
    actions[0].trigger()


def _move(ls, node, target, p, all_nodes):
    import os
    if os.name != "nt" or p.get("allow_mouse") is not True:
        raise PermissionError("Requires Windows and explicit permission to control the mouse")
    if p["side"] not in ("above", "below") or target.uid() == node.uid():
        raise ValueError("Choose a different sibling and side above or below")
    for item in (node, target):
        if sum(n.get_name() == item.get_name() for n in all_nodes) != 1:
            raise ValueError("Use unique layer names for dragging")
    order = _ids(_siblings(ls, node))
    expected = order.copy()
    expected.remove(p["uid"])
    if p["target_uid"] not in expected:
        raise ValueError("Only siblings can be moved")
    expected.insert(expected.index(p["target_uid"]) + int(p["side"] == "below"), p["uid"])
    if order != expected:
        _drag_rows(_panel(), node.get_name(), target.get_name(), p["side"])
        if _ids(_siblings(ls, target)) != expected:
            raise RuntimeError("Unexpected order. Inspect hierarchy before retrying")
    return {"uid": p["uid"], "index": expected.index(p["uid"]), "changed": order != expected}


def _lookup(nodes, uid):
    matches = [n for n in nodes if str(n.uid()) == uid]
    if len(matches) != 1:
        raise ValueError("Expected one matching uid in the target stack")
    return matches[0]


def _native(action, ls, stack, nodes, p):
    import substance_painter.textureset as ts
    if ts.get_active_stack() != stack:
        raise ValueError("Select the target stack in Painter first")
    if action == "move_layer":
        return _move(ls, _lookup(nodes, p["uid"]), _lookup(nodes, p["target_uid"]), p, nodes)
    group = action == "create_group"
    ids = p["layer_uids"] if group else [p["uid"]]
    if not ids or len(ids) != len(set(ids)) or "parent_uid" in p:
        raise ValueError("Use distinct sibling uids without parent_uid")
    selected = [_lookup(nodes, uid) for uid in ids]
    siblings = _ids(_siblings(ls, selected[0]))
    indices = sorted(siblings.index(uid) for uid in ids)
    if indices[-1] - indices[0] + 1 != len(indices):
        raise ValueError("Group only contiguous siblings")
    if group:
        _layer_action(ls, stack, selected, "Group layer(s)", "Ctrl+G")
    else:
        _layer_action(ls, stack, selected, "Duplicate layer(s)", "Ctrl+D")
    chosen = ls.get_selected_nodes(stack)
    if len(chosen) != 1 or str(chosen[0].uid()) in _ids(nodes):
        raise RuntimeError("Action result unclear. Inspect hierarchy before retrying")
    result = chosen[0]
    if group and (not isinstance(result, ls.GroupLayerNode) or set(_ids(result.sub_layers())) != set(ids)):
        raise RuntimeError("Check new group membership")
    if not group and result.get_type() != selected[0].get_type():
        raise RuntimeError("Unexpected duplicate type")
    if "name" in p:
        result.set_name(p["name"])
    return {"uid": str(result.uid()), "name": result.get_name(), "visible": result.is_visible()}


def _blend(ls, node, stack, action, p):
    target = node
    if "effect_uid" in p:
        effects = list(node.content_effects()) + list(node.mask_effects())
        target = _lookup(effects, p["effect_uid"])
    if not target.has_blending():
        raise ValueError("This node has no blending controls")
    channel = None
    if target.is_in_mask_stack():
        if "channel" in p:
            raise ValueError("Omit channel for mask effects")
    else:
        choices = {c.name: c for c in stack.all_channels()}
        if p.get("channel") not in choices:
            raise ValueError("Choose channel from " + ", ".join(choices))
        channel = choices[p["channel"]]
        if isinstance(target, ls.FillLayerNode) and channel not in target.active_channels:
            raise ValueError("Enable this fill channel before editing it")
    before = dict(mode=target.get_blending_mode(channel).name, opacity=target.get_opacity(channel))
    if action == "set_blending_mode":
        mode = ls.BlendingMode.__members__.get(p["mode"])
        if mode is None:
            raise ValueError("Check get_scene_info.blending_modes")
        target.set_blending_mode(mode, channel)
    else:
        target.set_opacity(_number(p["opacity"]), channel)
    return dict(uid=str(target.uid()), channel=channel.name if channel is not None else None,
                previous=before, mode=target.get_blending_mode(channel).name,
                opacity=target.get_opacity(channel))


def layer_edit(action, p, walk):
    import substance_painter.layerstack as ls
    stack = _stack(p)
    roots = ls.get_root_layer_nodes(stack)
    nodes = list(walk(roots))
    if "name" in p and not p["name"].strip():
        raise ValueError("Empty name")
    if action in ("create_group", "duplicate_layer") and "name" in p:
        if any(n.get_name() == p["name"] for n in nodes):
            raise ValueError("Choose a unique name")
    if action in ("move_layer", "duplicate_layer") or "layer_uids" in p:
        return _native(action, ls, stack, nodes, p)
    with ls.ScopedModification("MCP Socket: " + action):
        if action == "create_group":
            if "parent_uid" in p:
                parent = _lookup(nodes, p["parent_uid"])
                if not isinstance(parent, ls.GroupLayerNode):
                    raise ValueError("Parent must be a group")
                pos = ls.InsertPosition.inside_node(parent, ls.NodeStack.Substack)
            else:
                pos = (ls.InsertPosition.above_node(roots[0]) if roots else
                       ls.InsertPosition.from_textureset_stack(stack))
            group = ls.insert_group(pos)
            group.set_name(p["name"])
            return dict(uid=str(group.uid()), name=group.get_name())
        node = _lookup(nodes, p["uid"])
        if action in ("set_channel_opacity", "set_blending_mode"):
            return _blend(ls, node, stack, action, p)
        if action == "set_active_channels":
            names = p["channels"]
            if not isinstance(node, ls.FillLayerNode) or not isinstance(names, list) or not names:
                raise ValueError("Supply a fill layer and nonempty channel list")
            available = {c.name: c for c in stack.all_channels()}
            if set(names) - available.keys() or len(set(names)) != len(names):
                raise ValueError("Invalid or duplicate channel names")
            prior = sorted(c.name for c in node.active_channels)
            node.active_channels = {available[k] for k in names}
            return dict(uid=p["uid"], previous=prior, channels=sorted(c.name for c in node.active_channels))
        if p["context"] not in ("mask", "content"):
            raise ValueError("Expected mask or content")
        mask = p["context"] == "mask"
        if mask and not node.has_mask():
            raise ValueError("Create a mask before inserting an effect")
        position = ls.InsertPosition.inside_node(node, ls.NodeStack.Mask if mask else ls.NodeStack.Content)
        if action == "add_filter":
            effect = ls.insert_filter_effect(position, _resource(p, "SUBSTANCE", "FILTER"))
        else:
            effect = ls.insert_anchor_point_effect(position, p["name"])
        out = dict(uid=p["uid"], effect_uid=str(effect.uid()), name=effect.get_name(), context=p["context"])
        if "parameters" in p:
            try:
                out["parameters"] = _parameters(effect.get_source(), p["parameters"])
            except Exception as exc:
                raise ValueError("Filter inserted (uid %s), parameters failed: %s. Undo once if needed."
                                 % (out["effect_uid"], exc)) from exc
        return out
