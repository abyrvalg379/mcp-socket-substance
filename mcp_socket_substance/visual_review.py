# -*- coding: utf-8 -*-
"""Visual review: turntable, channels, macro shots, contact sheets with state restore."""
from __future__ import annotations

import math
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import common as c
from . import image_analysis as ia

CHANNEL_ALIASES = {
    "Base Color": ["Base Color", "BaseColor", "Base color"], "Roughness": ["Roughness", "Specular Roughness"],
    "Metallic": ["Metallic", "Metalness", "Base Metalness"], "Normal": ["Normal", "Normal Map"],
    "Height": ["Height", "Displacement"], "AO": ["Ambient Occlusion", "AO"], "Opacity": ["Opacity"],
    "Emissive": ["Emissive", "Emission"], "Mask": ["Mask"],
}


def turntable_plan(count: int, start_deg: float = 0.0, step: Optional[float] = None,
                   elevation_deg: float = 0.0, pivot: Optional[List[float]] = None,
                   zoom: float = 1.0, include_top: bool = False, include_back: bool = True,
                   labels_prefix: str = "") -> dict:
    count = c.as_int(count, "count", 1, 36)
    start_deg = c.as_float(start_deg, "start_deg", -360.0, 360.0)
    elevation_deg = c.as_float(elevation_deg, "elevation_deg", -85.0, 85.0)
    zoom = c.as_float(zoom, "zoom", 0.05, 20.0)
    pivot = [c.as_float(x,"pivot",-1e9,1e9) for x in pivot] if pivot is not None else [0.0, 0.0, 0.0]
    if len(pivot) != 3:
        raise ValueError("pivot must be a 3D point")
    if step is None:
        step = 360.0 / count
    else:
        step = c.as_float(step, "step", -360.0, 360.0)
    views = []
    for i in range(count):
        angle = round(start_deg + i * step, 3)
        label = "%s%s%03d deg" % (labels_prefix, "" if not labels_prefix else " ", int(round(angle)) % 360)
        views.append({"index": i, "orbit": round(angle, 3), "elevation": elevation_deg,
                      "pivot": pivot, "zoom": zoom, "label": label})
    if include_top and elevation_deg == 0:
        views.append({"index": len(views), "orbit": round(start_deg, 3), "elevation": 85.0,
                      "pivot": pivot, "zoom": zoom, "label": "%sTop" % labels_prefix})
    return {"count": len(views), "views": views, "step_deg": step, "start_deg": start_deg,
            "pivot": pivot, "zoom": zoom, "full_circle": abs(count * step) >= 359.9}


def channels_plan(requested: Optional[List[str]] = None, available_modes: Optional[Dict[str, str]] = None) -> dict:
    if requested is None:
        requested = ["Base Color", "Roughness", "Metallic", "Normal", "Height", "AO", "Opacity", "Emissive"]
    if not isinstance(requested, list) or not requested:
        raise ValueError("channels must be a nonempty array")
    modes = available_modes or {}
    normalized = {str(v).strip().casefold(): str(k) for k, v in modes.items()}
    planned, missing = [], []
    for name in requested:
        aliases = CHANNEL_ALIASES.get(name, [name])
        found = None
        if modes:
            for alias in aliases:
                if alias.strip().casefold() in normalized:
                    found = normalized[alias.strip().casefold()]
                    break
        entry = {"channel": name, "mode_label": aliases[0], "index": found}
        if modes and found is None:
            missing.append(name)
        else:
            planned.append(entry)
    return {"planned": planned, "missing": missing, "total": len(planned), "requested": list(requested)}


def _wait(ms: int):
    from PySide6 import QtCore as c_, QtWidgets as w
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        w.QApplication.processEvents(c_.QEventLoop.ExcludeUserInputEvents, 15)
        time.sleep(0.01)


def _capture(server, max_size: int = 1200) -> str:
    return server._h_get_screenshot({"mode": "viewport", "max_size": max_size})["filepath"]


def _sheet_qt(frames: List[tuple], width: int = 720) -> str:
    from PySide6 import QtGui as g, QtCore as c_
    if not isinstance(g.QGuiApplication.instance(),g.QGuiApplication):
        raise RuntimeError("Qt GUI unavailable")
    if not frames:
        raise ValueError("No frames")
    loaded = []
    for label, path in frames:
        img = g.QImage(path)
        if img.isNull():
            raise RuntimeError("No rendered frame: " + path)
        loaded.append((label, img))
    cols = min(len(loaded), 4 if width < 500 else 2 if width < 900 else 3)
    fw, fh = loaded[0][1].width(), loaded[0][1].height()
    th = max(80, round(width * fh / max(1, fw)))
    if cols*(width+4)*math.ceil(len(loaded)/cols)*(th+42)>50000000: raise ValueError("Reduce sheet dimensions")
    canvas = g.QImage(cols * (width + 4), math.ceil(len(loaded) / cols) * (th + 42), g.QImage.Format_RGB32)
    canvas.fill(g.QColor("#202124"))
    pen = g.QPainter(canvas)
    try:
        pen.setPen(g.QColor("#f0f0f0"))
        pen.setFont(g.QFont("Segoe UI", 11))
        for i, (label, img) in enumerate(loaded):
            x, y = (i % cols) * (width + 4), (i // cols) * (th + 42)
            scaled = img.scaled(width, th, c_.Qt.KeepAspectRatio, c_.Qt.SmoothTransformation)
            pen.drawText(x + 8, y + 24, str(label)[:60])
            pen.drawImage(x + (width - scaled.width()) // 2, y + 36, scaled)
    finally:
        pen.end()
    out = c.temp_capture_dir() / ("review_" + uuid.uuid4().hex + ".png")
    if not canvas.save(str(out)):
        raise RuntimeError("Failed to write contact sheet")
    return str(out)


def make_sheet(frames: List[tuple], width: int = 720) -> dict:
    if not 1<=len(frames)<=36 or not 32<=width<=2048: raise ValueError("Invalid frame count or width")
    try:
        path = _sheet_qt(frames, width)
        return {"filepath": path, "labels": [str(l) for l, _ in frames], "renderer": "QImage"}
    except ValueError:
        raise
    except Exception as exc:
        # Pure stdlib fallback: montage without drawn text, labels returned in JSON.
        images = []
        for label, path in frames:
            img = ia.load_image(path)
            images.append((str(label), img))
        if not images:
            raise ValueError("No frames")
        max_w = width
        scaled = []
        for label, img in images:
            ratio = min(1.0, max_w / float(img.width))
            nw, nh = max(1, int(img.width * ratio)), max(1, int(img.height * ratio))
            scaled.append((label, ia._resample_to(img, nw, nh)))
        cols = min(len(scaled), 4 if width < 500 else 2)
        cell_w, cell_h = max(i.width for _, i in scaled), max(i.height for _, i in scaled)
        rows = math.ceil(len(scaled) / cols)
        sw, sh = cols * (cell_w + 4), rows * (cell_h + 4)
        rgb = bytearray([0x20, 0x21, 0x24] * (sw * sh))
        for idx, (_, img) in enumerate(scaled):
            ox, oy = (idx % cols) * (cell_w + 4), (idx // cols) * (cell_h + 4)
            for y in range(img.height):
                di = ((oy + y) * sw + ox) * 3
                si = y * img.width * 3
                rgb[di:di + img.width * 3] = img.pixels[si:si + img.width * 3]
        out = c.temp_capture_dir() / ("review_" + uuid.uuid4().hex + ".png")
        ia.write_png(str(out), sw, sh, bytes(rgb))
        return {"filepath": str(out), "labels": [l for l, _ in frames], "renderer": "stdlib-no-text",
                "note": "QImage unavailable; labels are provided in report only (%s)" % exc}


def _restore(server, before: dict, selected, part, touched: dict) -> List[str]:
    from . import viewport as view
    errors = []
    def attempt(name, fn):
        try:
            fn()
        except Exception as exc:
            errors.append({"property": name, "error": str(exc)})
    if touched.get("camera"):
        import substance_painter.display as d
        cam=d.Camera.get_default_camera()
        for attr,key in (("position","position"),("rotation","rotation"),("field_of_view","fov")):
            attempt(attr,lambda: setattr(cam,attr,before[key]))
        if before["projection"]=="Orthographic":
            attempt("orthographic_height",lambda: setattr(cam,"orthographic_height",before["orthographic_height"]))
    if touched.get("lighting"):
        import substance_painter.display as d
        import substance_painter.resource as r
        if before.get("environment"):
            attempt("environment",lambda: d.set_environment_resource(r.ResourceID.from_url(before["environment"])))
        for key,arg in (("angle","rotation"),("exposure","exposure")):
            if before.get(key) is not None:
                attempt(key,lambda: view.lighting({arg:before[key]}))
    if touched.get("view"):
        import substance_painter.layerstack as l
        attempt("selection",lambda:l.set_selected_nodes(selected))
        if part is not None and selected:
            attempt("selection_type",lambda:l.set_selection_type(selected[0],part))
        if before.get("index") is not None:
            attempt("mode",lambda:view._switch(view._controls()[0],before["index"]))
    if touched.get("visibility") and touched.get("visibility_items"):
        for n, flag in touched["visibility_items"]:
            attempt("visibility:" + str(getattr(n, "uid", lambda: "?")()), lambda n=n, flag=flag: n.set_visible(flag))
    return errors


def capture_turntable(server, p: dict) -> dict:
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as l
    import substance_painter.display as d
    from . import viewport as view
    plan = turntable_plan(p.get("count", 8), p.get("start_deg", 0.0), p.get("step_deg"),
                          p.get("elevation_deg", 0.0), p.get("pivot", [0, 0, 0]),
                          p.get("zoom", 1.0), bool(p.get("include_top", False)),
                          labels_prefix=p.get("labels_prefix", ""))
    stack = a._stack(p)
    before = view.state()
    selected = l.get_selected_nodes(stack)
    part = l.get_selection_type(selected[0]) if len(selected) == 1 and isinstance(selected[0], l.LayerNode) else None
    wait_ms = c.as_int(p.get("wait_ms", 500), "wait_ms", 100, 5000)
    frames, paths, errors = [], [], []
    pivot = plan["pivot"]
    try:
        for row in plan["views"]:
            view.camera({k: before[k] for k in ("position", "rotation", "fov")})
            payload = {"position": before["position"], "rotation": before["rotation"],
                       "pivot": pivot, "orbit": row["orbit"], "zoom": row["zoom"]}
            if row["elevation"]:
                dx,dy,dz=[v-o for v,o in zip(before["position"],pivot)]
                radius=math.sqrt(dx*dx+dy*dy+dz*dz)
                az=math.atan2(dx,dz)+math.radians(row["orbit"])
                el=math.radians(row["elevation"])
                x,y,z=math.sin(az)*math.cos(el),math.sin(el),math.cos(az)*math.cos(el)
                payload.pop("orbit")
                payload["position"]=[o+radius*v for o,v in zip(pivot,(x,y,z))]
                payload["rotation"]=list(map(math.degrees,(math.atan2(-y,z),math.asin(x),math.atan2(x*y,z))))
            view.camera(payload)
            _wait(wait_ms)
            path = _capture(server, int(p.get("max_size", 1100)))
            paths.append(path)
            frames.append((row["label"], path))
    finally:
        errors = _restore(server, before, selected, part, {"camera": True, "view": True})
    sheet = make_sheet(frames, int(p.get("sheet_width", 720))) if frames else None
    return {"status": "success" if frames else "failed", "plan": plan, "filepath": sheet["filepath"],
            "labels": sheet["labels"], "frames": paths, "restore_errors": errors,
            "restored": not errors}


def capture_channels(server, p: dict) -> dict:
    from . import authoring as a
    import substance_painter.layerstack as l
    from . import viewport as view
    stack = a._stack(p)
    before = view.state()
    selected = l.get_selected_nodes(stack)
    part = l.get_selection_type(selected[0]) if len(selected) == 1 and isinstance(selected[0], l.LayerNode) else None
    plan = channels_plan(p.get("channels"), before.get("modes"))
    if p.get("uid") and "Mask" in (p.get("channels") or []):
        node = a._lookup(__import__(__package__ + ".effects", fromlist=["layers"]).layers(stack), p["uid"])
        if not node.has_mask(): raise ValueError("Mask required")
    wait_ms = c.as_int(p.get("wait_ms", 400), "wait_ms", 50, 5000)
    frames, paths, skipped, errors = [], [], list(plan["missing"]), []
    try:
        if p.get("uid") and "Mask" in (p.get("channels") or []):
            l.set_selected_nodes([node])
            l.set_selection_type(node,l.SelectionType.Mask)
            _wait(120)
            plan=channels_plan(p["channels"],view.state()["modes"])
            skipped=list(plan["missing"])
        for row in plan["planned"]:
            try:
                if row["index"] is not None:
                    view.display({"index": int(row["index"]), "uid": p.get("uid")})
                else:
                    view.display({"mode": row["mode_label"], "uid": p.get("uid")})
                _wait(wait_ms)
                path = _capture(server, int(p.get("max_size", 1100)))
                paths.append(path); frames.append((row["channel"], path))
            except Exception as exc:
                skipped.append({"channel": row["channel"], "error": str(exc)})
    finally:
        errors = _restore(server, before, selected, part, {"view": True})
    sheet = make_sheet(frames, int(p.get("sheet_width", 720))) if frames else None
    return {"status": "success" if frames and not skipped else ("partial" if frames else "failed"),
            "planned": plan, "frames": paths, "skipped": skipped,
            "filepath": sheet["filepath"] if sheet else None, "labels": sheet["labels"] if sheet else [],
            "restore_errors": errors, "restored": not errors,
            "note": "Captured from the lit viewport display modes; not raw linear PBR channel data."}


def capture_detail(server, p: dict) -> dict:
    from . import authoring as a
    import substance_painter.layerstack as l
    from . import viewport as view
    stack = a._stack(p)
    before = view.state()
    selected = l.get_selected_nodes(stack)
    part = l.get_selection_type(selected[0]) if len(selected) == 1 and isinstance(selected[0], l.LayerNode) else None
    pivot = p.get("pivot")
    if pivot is not None:
        pivot = [c.as_float(x,"pivot",-1e9,1e9) for x in pivot]
        if len(pivot) != 3:
            raise ValueError("pivot must have 3 components")
    zoom = c.as_float(p.get("zoom", 2.0), "zoom", 0.05, 20.0)
    fov = p.get("fov")
    errors = []
    try:
        payload = {k: before[k] for k in ("position", "rotation")}
        if pivot is not None:
            payload["pivot"] = pivot
            payload["zoom"] = zoom
        elif fov is not None:
            payload["fov"] = c.as_float(fov, "fov", 1.0, 175.0)
        else:
            payload["zoom"] = zoom
        view.camera(payload)
        _wait(c.as_int(p.get("wait_ms", 500), "wait_ms", 50, 5000))
        raw_path = _capture(server, int(p.get("max_size", 1600)))
        out_path = raw_path
        if p.get("crop"):
            img = ia.load_image(raw_path)
            img2, used = ia._crop(img, p["crop"])
            out_path = str(c.temp_capture_dir() / ("detail_" + uuid.uuid4().hex + ".png"))
            ia.write_png(out_path, img2.width, img2.height, img2.pixels)
    finally:
        errors = _restore(server, before, selected, part, {"camera": True, "view": True})
    return {"status": "success", "raw": raw_path, "filepath": out_path,
            "crop": p.get("crop"), "restore_errors": errors, "restored": not errors,
            "note": "Macro capture is a real viewport image; crop is pixel-based."}


def visual_report(p: dict) -> dict:
    rows = p.get("images")
    if not isinstance(rows, list) or not rows:
        raise ValueError("images must be a nonempty array of paths or {path,label}")
    frames, analyses = [], []
    for i, row in enumerate(rows):
        if isinstance(row, str):
            path, label = row, "Image %d" % (i + 1)
        elif isinstance(row, dict) and row.get("path"):
            path, label = row["path"], row.get("label", "Image %d" % (i + 1))
        else:
            raise ValueError("Each image must be a path or {path,label}")
        frames.append((label, path))
        try:
            analyses.append(ia.analyze_image(path, {"max_dim": 512}))
        except Exception as exc:
            analyses.append({"file": path, "error": str(exc)})
    sheet = make_sheet(frames, int(p.get("sheet_width", 720)))
    report = {"status": "success", "filepath": sheet["filepath"], "labels": sheet["labels"],
              "images": analyses, "note": analyses[0].get("note") if analyses else None}
    out = p.get("report_path")
    if out:
        op = Path(out)
        if op.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Report exists; use overwrite=true")
        import json
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        report["report_path"] = str(op)
    return report
