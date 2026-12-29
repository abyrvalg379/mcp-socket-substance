# -*- coding: utf-8 -*-
"""Visual review 2.0: view series, camera presets, viewpoint scoring, variant/reference comparison."""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import cache, common as c, image_analysis as ia, image_metrics as im, visual_review as vr

_CAMERA_PRESETS = {}
_SCHEMA = "mcp-socket-substance/camera-presets/1.0"
STANDARD_VIEWS = {"front": (0.0, 0.0), "right": (90.0, 0.0), "back": (180.0, 0.0),
                  "left": (270.0, 0.0), "top": (0.0, 85.0), "bottom": (0.0, -85.0),
                  "front_right": (45.0, 15.0), "back_right": (135.0, 15.0),
                  "back_left": (225.0, 15.0), "front_left": (315.0, 15.0)}


def view_series_plan(p):
    views = p.get("views")
    if isinstance(views, list) and views:
        rows = []
        for i, v in enumerate(views):
            if not isinstance(v, dict):
                raise ValueError("views entries must be objects")
            rows.append({"index": i, "orbit": float(v.get("azimuth", v.get("orbit", 0.0))),
                         "elevation": float(v.get("elevation", 0.0)),
                         "zoom": float(v.get("zoom", p.get("zoom", 1.0))),
                         "pivot": v.get("pivot", p.get("pivot", [0, 0, 0])),
                         "label": v.get("label") or ("View %d" % (i + 1))})
        return {"views": rows, "count": len(rows), "mode": "custom"}
    standard = p.get("standard_views")
    if isinstance(standard, list) and standard:
        rows = []
        for i, key in enumerate(standard):
            if key not in STANDARD_VIEWS:
                raise ValueError("Unknown standard view: " + str(key))
            az, el = STANDARD_VIEWS[key]
            rows.append({"index": i, "orbit": az, "elevation": el, "zoom": float(p.get("zoom", 1.0)),
                         "pivot": p.get("pivot", [0, 0, 0]), "label": key})
        return {"views": rows, "count": len(rows), "mode": "standard"}
    count = c.as_int(p.get("count", 8), "count", 1, 36)
    plan = vr.turntable_plan(count, p.get("start_deg", 0.0), p.get("step_deg"), p.get("elevation_deg", 0.0),
                             p.get("pivot", [0, 0, 0]), p.get("zoom", 1.0), bool(p.get("include_top", False)))
    return {"views": plan["views"], "count": plan["count"], "mode": "turntable", "plan": plan}


def evaluate_images(records, p=None):
    p = p or {}
    scores = []
    for i, row in enumerate(records):
        path = row.get("path") or row.get("file")
        label = row.get("label", "View %d" % (i + 1))
        try:
            img = ia.load_image(path)
            if p.get("max_dim"):
                img = ia._resample(img, int(p["max_dim"]))
            a = ia.analyze_image(path, {"max_dim": p.get("max_dim"), "exclude_background": p.get("exclude_background", False)})
            lm = im.local_metrics(img)
            clipping = (a.get("overexposed_percent", 0.0) + a.get("crushed_shadows_percent", 0.0)) / 100.0
            contrast = min(1.0, lm["contrast_std"] / 80.0)
            sharpness = min(1.0, math.log1p(lm["sharpness_laplacian"]) / 8.0)
            fill = None; fill_note = "Object mask unavailable; frame fill is not measured and background is included."
            if row.get("mask_path") or p.get("mask_path"):
                mp = row.get("mask_path") or p.get("mask_path")
                try:
                    m = ia.load_image(mp)
                    m = ia._resample_to(m, img.width, img.height)
                    fg = sum(1 for k in range(img.width * img.height) if im._luma(m, k) > 16)
                    fill = round(fg / (img.width * img.height), 4)
                    fill_note = "Foreground fraction from supplied mask."
                except Exception as exc:
                    fill_note = "Mask could not be read: " + str(exc)
            score = 0.35 * contrast + 0.35 * sharpness + 0.30 * (1.0 - min(1.0, clipping))
            if fill is not None:
                score = 0.6 * score + 0.4 * fill
            scores.append({"index": i, "label": label, "path": path, "score": round(score, 4),
                           "metrics": {"contrast": round(lm["contrast_std"], 3),
                                       "sharpness": round(lm["sharpness_laplacian"], 3),
                                       "clipping_ratio": round(clipping, 4), "fill": fill},
                           "notes": [fill_note, "Viewpoint score is heuristic image readability, not artistic quality."]})
        except Exception as exc:
            scores.append({"index": i, "label": label, "path": path, "error": str(exc), "score": None})
    valid = [s for s in scores if s.get("score") is not None]
    best = max(valid, key=lambda x: x["score"]) if valid else None
    return {"status": "success", "scores": scores, "best": best, "criteria": ["contrast", "sharpness", "low_clipping", "optional_fill_mask"],
            "diversity_note": "Diversity requires at least two successfully scored views.",
            "note": "Without a dependable object mask the background contributes to scores; no semantic match is claimed."}


def manage_camera_presets(p, server=None):
    op = p.get("action", "list")
    if op == "list":
        return {"status": "success", "presets": sorted(_CAMERA_PRESETS), "total": len(_CAMERA_PRESETS)}
    if op == "save":
        name = p.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name is required")
        spec = p.get("preset") if isinstance(p.get("preset"), dict) else {k: p[k] for k in ("position", "rotation", "fov", "zoom", "pivot", "environment", "exposure", "rotation_env") if k in p}
        if not spec:
            raise ValueError("Preset pose data is required")
        _CAMERA_PRESETS[name] = spec
        return {"status": "success", "saved": name, "total": len(_CAMERA_PRESETS)}
    if op == "delete":
        name = p.get("name")
        return {"status": "success", "deleted": _CAMERA_PRESETS.pop(name, None) is not None}
    if op == "apply":
        name = p.get("name")
        if name not in _CAMERA_PRESETS:
            raise ValueError("Unknown camera preset: " + str(name))
        spec = _CAMERA_PRESETS[name]
        from . import viewport as view
        if p.get("execute") is not True:
            return {"status": "preview", "preset": name, "spec": spec, "note": "Use execute=true to apply camera/lighting."}
        out = {}
        if any(k in spec for k in ("position", "rotation", "fov", "zoom", "pivot")):
            out["camera"] = view.camera({k: spec[k] for k in ("position", "rotation", "fov", "zoom", "pivot") if k in spec})
        if any(k in spec for k in ("environment", "exposure", "angle","rotation_env")):
            out["lighting"] = view.lighting({v:spec[k] for k,v in (("environment","resource"),("exposure","exposure"),("angle","rotation"),("rotation_env","rotation")) if k in spec})
        return {"status": "success", "preset": name, **out}
    if op == "export":
        path = p.get("path")
        if not path or not Path(path).is_absolute():
            raise ValueError("Use an absolute path")
        fp = Path(path)
        if fp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Camera preset file exists; pass overwrite=true")
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(json.dumps({"format": _SCHEMA, "format_version": "1.0", "presets": _CAMERA_PRESETS}, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"status": "success", "filepath": str(fp), "count": len(_CAMERA_PRESETS)}
    if op == "import":
        path = p.get("path")
        if not path or not Path(path).is_file():
            raise ValueError("Import path required")
        doc = c.read_json_text(Path(path).read_text(encoding="utf-8"))
        if doc.get("format") != _SCHEMA:
            raise ValueError("Unsupported camera preset format")
        for k, v in (doc.get("presets") or {}).items():
            if isinstance(v, dict):
                _CAMERA_PRESETS[k] = v
        return {"status": "success", "total": len(_CAMERA_PRESETS)}
    raise ValueError("Unknown camera preset action: " + op)


def handle(action, p, server):
    if action == "capture_view_series":
        plan = view_series_plan(p)
        base = {"plan": plan, "count": plan["count"]}
        if p.get("execute") is not True:
            return {"status": "preview", **base, "note": "Use execute=true to capture real viewport frames and restore view state."}
        if plan["mode"] == "custom":
            # capture each custom view via existing visual_review turntable wrapper one by one is not safe;
            # use count/step for full circle or fall back to explicit error for arbitrary poses
            if plan["count"] > 36:
                raise ValueError("Maximum 36 views")
            rows = plan["views"]
            frames = []
            from . import authoring as a
            import substance_painter.layerstack as l
            from . import viewport as view
            stack = a._stack(p)
            before = view.state()
            selected = l.get_selected_nodes(stack)
            part = l.get_selection_type(selected[0]) if len(selected) == 1 and isinstance(selected[0], l.LayerNode) else None
            paths, labels = [], []
            errors = []
            try:
                for row in rows:
                    view.camera({k: before[k] for k in ("position", "rotation", "fov")})
                    pivot=row["pivot"]
                    if len(pivot)!=3: raise ValueError("Expected 3D pivot")
                    dx,dy,dz=[v-o for v,o in zip(before["position"],pivot)]
                    radius=math.sqrt(dx*dx+dy*dy+dz*dz)
                    az=math.atan2(dx,dz)+math.radians(row["orbit"])
                    el=math.radians(row["elevation"])
                    x,y,z=math.sin(az)*math.cos(el),math.sin(el),math.cos(az)*math.cos(el)
                    pos=[o+radius*v for o,v in zip(pivot,(x,y,z))]
                    rot=list(map(math.degrees,(math.atan2(-y,z),math.asin(x),math.atan2(x*y,z))))
                    view.camera(dict(position=pos,rotation=rot,pivot=pivot,zoom=row["zoom"]))
                    vr._wait(c.as_int(p.get("wait_ms", 350), "wait_ms", 50, 3000))
                    shot = vr._capture(server, int(p.get("max_size", 1100)))
                    paths.append(shot); labels.append(row["label"]); frames.append((row["label"], shot))
            finally:
                errors = vr._restore(server, before, selected, part, {"camera": True, "view": True})
            sheet = vr.make_sheet(frames, int(p.get("sheet_width", 720))) if frames else None
            return {"status": "success" if frames else "failed", **base, "frames": paths, "labels": labels,
                    "filepath": sheet["filepath"] if sheet else None, "restore_errors": errors, "restored": not errors}
        if plan["mode"] == "standard":
            # Standard views captured through custom path by adapting azimuth/elevation
            p2 = dict(p, views=plan["views"])
            return handle("capture_view_series", p2, server)
        tt = dict(p, count=p.get("count",8), start_deg=plan.get("plan", {}).get("start_deg", p.get("start_deg", 0.0)),
                  elevation_deg=plan.get("plan", {}).get("elevation_deg", p.get("elevation_deg", 0.0)),
                  step_deg=p.get("step_deg"),
                  pivot=p.get("pivot", [0, 0, 0]), zoom=p.get("zoom", 1.0), include_top=p.get("include_top", False))
        res = vr.capture_turntable(server, tt)
        return {"status": res.get("status"), **base, "filepath": res.get("filepath"), "labels": res.get("labels"),
                "frames": res.get("frames"), "restore_errors": res.get("restore_errors"), "restored": res.get("restored")}
    if action == "manage_camera_presets":
        return manage_camera_presets(p, server)
    if action == "evaluate_viewpoints":
        images = p.get("images")
        if not images:
            if p.get("capture") is True and p.get("execute") is True:
                cap = handle("capture_view_series", dict(p, execute=True, standard_views=p.get("standard_views") or ["front", "back", "left", "right", "top"]), server)
                images = [{"path": path, "label": label} for path, label in zip(cap.get("frames") or [], cap.get("labels") or [])]
            else:
                raise ValueError("Supply images array of {path,label} or use capture=true, execute=true")
        if not isinstance(images, list):
            raise ValueError("images must be an array")
        return evaluate_images(images, p)
    if action == "review_material_variants":
        images = p.get("images")
        if images:
            ev = evaluate_images(images, p)
            if p.get("reference"):
                for row in ev["scores"]:
                    if row.get("path"):
                        ref = im.compare_paths(p["reference"], row["path"], {"max_dim": p.get("max_dim", 512), "allow_resize": True, "force_pixel_compare": bool(p.get("force_pixel_compare"))})
                        row["reference_metrics"] = {k: ref.get(k) for k in ("mae", "mse", "psnr", "ssim", "palette_similarity", "spatial_comparison_valid")}
            ev["variants"] = [r.get("label") for r in ev["scores"]]
            if p.get("select"):
                best = ev.get("best")
                ev["selection"] = {"selected": best.get("label") if best else None,
                                   "note": "Selection is reported; visibility changes require switch_material_variant with explicit target."}
            return ev
        uids = p.get("uids")
        if not uids:
            raise ValueError("Supply images array or variant group uids")
        if p.get("execute") is not True:
            return {"status": "preview", "uids": uids, "note": "Use execute=true to capture mutually exclusive variant frames and compare them."}
        from . import viewport as view
        res = view.capture("compare_variants", {"uids": uids, "wait_ms": p.get("wait_ms", 500)}, server)
        frames = res.get("frames") or []
        labels = [str(u) for u in uids]
        ev = evaluate_images([{"path": path, "label": label} for path, label in zip(frames, labels)], p)
        ev["sheet"] = res.get("filepath")
        return ev
    raise ValueError("Unknown review action: " + action)
