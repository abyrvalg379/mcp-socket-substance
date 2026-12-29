# -*- coding: utf-8 -*-
"""Procedural mask system and effect chains. Painter imports are deferred."""
from __future__ import annotations

import copy
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from . import common as c

PARAM_SPECS = {
    "intensity": (0.0, 1.0, 0.7), "contrast": (0.0, 1.0, 0.5), "balance": (-1.0, 1.0, 0.0),
    "scale": (0.01, 1000.0, 3.0), "seed": (0, 2147483647, 0), "invert": ("bool", None, False),
    "blur": (0.0, 1.0, 0.1), "direction": (0.0, 1.0, 0.5), "height_range": (0.0, 1.0, 0.5),
    "edge_width": (0.0, 1.0, 0.3), "edge_softness": (0.0, 1.0, 0.3),
    "grunge_amount": (0.0, 1.0, 0.4), "noise_scale": (0.01, 100.0, 1.0), "opacity": (0.0, 1.0, 1.0),
}
BLEND_MODES = ("Multiply", "Add", "Subtract", "Max", "Min", "Overlay", "Screen", "Normal")
PRESET_ALIASES = {
    "ao_dirt": "ao_dirt", "ao_based_dirt": "ao_dirt",
    "edge_wear": "curvature_edge_wear", "curvature_edge_wear": "curvature_edge_wear",
    "position_gradient": "position_gradient", "world_space_normal": "normal_directional",
    "normal_directional": "normal_directional", "thickness_mask": "thickness_mask",
    "top_accumulation": "top_accumulation", "bottom_accumulation": "bottom_accumulation",
    "horizontal_dust": "horizontal_dust", "surface_dust": "horizontal_dust",
    "directional_streaks": "directional_streaks", "rain_streaks": "directional_streaks",
    "exposed_edge_wear": "exposed_edge_wear", "cavity_dirt": "cavity_dirt",
    "fresh_damage": "fresh_damage", "old_damage": "old_damage",
}
FILTER_RESOURCES = {
    "blur": "blur/blur", "histogram_scan": "histogram_scan/histogram_scan",
    "slope_blur": "blur_slope/blur_slope", "filter": None,
}
GENERATOR_RESOURCES = {
    "ao": "mg_ambient_occlusion/mg_ambient_occlusion",
    "curvature": "mg_curvature/mg_curvature",
    "position": "mg_position/mg_position",
    "normals": "mg_world_space_normals/mg_world_space_normals",
    "dirt": "mg_dirt/mg_dirt",
    "edge_wear": "mg_metal_edge_wear/mg_metal_edge_wear",
    "streaks": "mg_dripping_rust/mg_dripping_rust",
}


def validate_params(params: Any) -> dict:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ValueError("parameters must be an object")
    out = {}
    for key, value in params.items():
        if key not in PARAM_SPECS:
            raise ValueError("Unknown mask parameter: %s. Allowed: %s" % (key, ", ".join(sorted(PARAM_SPECS))))
        spec = PARAM_SPECS[key]
        if spec[0] == "bool":
            out[key] = c.as_bool(value, key)
        elif key == "seed":
            out[key] = c.as_int(value, key, int(spec[0]), int(spec[1]))
        else:
            out[key] = c.as_float(value, key, float(spec[0]), float(spec[1]))
    return out


def default_params(overrides: Optional[dict] = None) -> dict:
    out = {k: spec[2] for k, spec in PARAM_SPECS.items()}
    out.update(validate_params(overrides or {}))
    return out


def _step(step_id: str, kind: str, **kwargs) -> dict:
    row = {"id": step_id, "type": kind}
    row.update(kwargs)
    return row


def _subst(value, p):
    if isinstance(value, str) and value.startswith("$"):
        return p.get(value[1:], 0.5)
    if isinstance(value, list):
        return [_subst(v, p) for v in value]
    if isinstance(value, dict):
        return {k: _subst(v, p) for k, v in value.items()}
    return value


def list_presets():
    names = set(PRESET_ALIASES)
    try:
        data = c.load_json_file("mask_presets.json")
        names.update((data.get("presets") or {}).keys())
    except Exception:
        pass
    return sorted(names)


def preset_chain(preset: str, params: Optional[dict] = None) -> List[dict]:
    raw = str(preset).lower()
    key = PRESET_ALIASES.get(raw)
    if key is None:
        try:
            ext = c.load_json_file("mask_presets.json").get("presets") or {}
        except Exception:
            ext = {}
        if raw in ext:
            p = default_params(params)
            steps = _subst(ext[raw].get("steps") or [], p)
            for step in steps:
                params=step.get("parameters",{})
                if step["type"]=="generator" and "intensity" in params:
                    step["opacity"]=step.get("opacity",1)*params.pop("intensity")
                if step.get("resource","").startswith("grunge_"):
                    step.update(type="fill",scale=params.pop("scale",p["scale"]),seed=p["seed"])
                    if "intensity" in params: step["opacity"]=step.get("opacity",1)*params.pop("intensity")
            return validate_chain(steps)
        raise ValueError("Unknown mask preset: %s. Allowed: %s" % (preset, ", ".join(list_presets())))
    p = default_params(params)
    invert = bool(p["invert"])
    levels = {"output_min": 1.0 if invert else 0.0, "output_max": 0.0 if invert else 1.0,
              "gamma": 2.0 ** p["balance"], "input_min": 0.5 - 0.45 * p["contrast"],
              "input_max": 0.5 + 0.45 * p["contrast"]}
    levels = {k: v if k=="gamma" else c.clamp(v, 0.0, 1.0) for k, v in levels.items()}
    _counter = [0]
    def filt(kind, res=None, **kw):
        _counter[0] += 1
        blend=kw.pop("blend","Normal")
        if res and res.startswith("grunge_"):
            return _step("detail_"+str(_counter[0]),"fill",resource=res,blend=blend,
                         scale=kw.get("scale",1)*p["scale"],seed=p["seed"],opacity=p["opacity"]*p["grunge_amount"])
        step_type = "filter" if kind == "blur_directional" else kind
        return _step("s_%s_%d" % (kind, _counter[0]), step_type,
                     resource=res or FILTER_RESOURCES.get(kind),
                     parameters=kw, opacity=p["opacity"], blend=blend)
    def gen(gid,res,**kw):
        opacity=kw.pop("intensity",1)*p["opacity"]
        if gid=="ao":
            kw["ao_invert"]=1
        return _step("g_"+gid,"generator",resource=res,parameters=kw,opacity=opacity,blend="Normal")
    if key == "ao_dirt":
        return [gen("ao", GENERATOR_RESOURCES["ao"], intensity=p["intensity"], contrast=p["contrast"], scale=p["scale"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("blur", intensity=p["blur"]),
                filt("filter", "grunge_dirt/grunge_dirt", blend="Multiply", intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key == "curvature_edge_wear":
        return [gen("curv", GENERATOR_RESOURCES["curvature"], intensity=p["intensity"], contrast=p["contrast"],
                    width=p["edge_width"], softness=p["edge_softness"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("blur", intensity=p["blur"]),
                filt("filter", "grunge_dirt_scratched/grunge_dirt_scratched", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key == "position_gradient":
        return [gen("pos", GENERATOR_RESOURCES["position"], intensity=p["intensity"], balance=p["balance"],
                    height_range=p["height_range"], scale=p["scale"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("blur", intensity=p["blur"])]
    if key == "normal_directional":
        return [gen("norm", GENERATOR_RESOURCES["normals"], intensity=p["intensity"], contrast=p["contrast"],
                    direction=p["direction"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("blur_directional", "blur_directional/blur_directional", intensity=p["blur"],
                     direction=p["direction"])]
    if key == "thickness_mask":
        return [_step("thick","fill",mesh_map="Thickness",opacity=p["intensity"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("blur", intensity=p["blur"])]
    if key in ("top_accumulation", "bottom_accumulation"):
        bal = p["balance"]
        return [gen("pos", GENERATOR_RESOURCES["position"], intensity=p["intensity"], balance=bal, position_invert=int(key=="bottom_accumulation"),
                    height_range=p["height_range"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", "grunge_dirt_large/grunge_dirt_large", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key == "horizontal_dust":
        return [gen("norm", GENERATOR_RESOURCES["normals"], intensity=p["intensity"], contrast=p["contrast"],
                    ws_direction_topbottom_opacity=1.0,ws_direction_rightleft_opacity=0.0),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", "grunge_dirt_large/grunge_dirt_large", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"]),
                filt("blur", intensity=p["blur"])]
    if key == "directional_streaks":
        return [gen("norm", GENERATOR_RESOURCES["normals"], intensity=p["intensity"], direction=p["direction"]),
                filt("blur_directional", "blur_directional/blur_directional", intensity=0.5 + 0.5 * p["blur"],
                     direction=p["direction"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", "grunge_leaks/grunge_leaks", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key == "exposed_edge_wear":
        return [gen("curv", GENERATOR_RESOURCES["edge_wear"], intensity=p["intensity"], contrast=p["contrast"],
                    edge_width=p["edge_width"], edge_softness=p["edge_softness"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", "grunge_dirt_scratched/grunge_dirt_scratched", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key == "cavity_dirt":
        return [gen("ao", GENERATOR_RESOURCES["ao"], intensity=p["intensity"], contrast=p["contrast"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", "grunge_dirt/grunge_dirt", blend="Multiply",
                     intensity=p["grunge_amount"], scale=p["noise_scale"])]
    if key in ("fresh_damage", "old_damage"):
        mask = "Paint Damaged" if key == "fresh_damage" else "Paint Old Dirty"
        grunge = "grunge_dirt_heavy/grunge_dirt_heavy" if key == "fresh_damage" else "grunge_rust_fine/grunge_rust_fine"
        return [_step("smart", "smart_mask", resource=mask, opacity=p["opacity"]),
                _step("levels", "levels", parameters=levels, opacity=p["opacity"]),
                filt("filter", grunge, blend="Multiply", intensity=p["grunge_amount"], scale=p["noise_scale"]),
                filt("blur", intensity=p["blur"])]
    raise ValueError("Unknown mask preset: " + preset)


def validate_step(step: Any, idx: int = 0) -> dict:
    if not isinstance(step, dict):
        raise ValueError("Step %d must be an object" % idx)
    kind = step.get("type")
    allowed = ("generator", "fill", "levels", "compare", "blur", "histogram_scan", "slope_blur",
               "filter", "anchor_point", "smart_mask")
    if kind not in allowed:
        raise ValueError("Step %d has unsupported type: %r" % (idx, kind))
    out = copy.deepcopy(step)
    out.setdefault("id", "step_%d" % (idx + 1))
    if not isinstance(out["id"], str) or not out["id"].strip():
        raise ValueError("Step %d id must be a nonempty string" % idx)
    if "blend" in out and out["blend"] not in BLEND_MODES:
        raise ValueError("Step %s blend must be one of %s" % (out["id"], ", ".join(BLEND_MODES)))
    if "opacity" in out:
        out["opacity"] = c.unit(out["opacity"], "opacity")
    if "parameters" in out and not isinstance(out["parameters"], dict):
        raise ValueError("Step %s parameters must be an object" % out["id"])
    if kind == "generator" and not out.get("resource"):
        raise ValueError("Generator step %s requires resource" % out["id"])
    if kind in ("filter", "blur", "histogram_scan", "slope_blur") and not (out.get("resource") or FILTER_RESOURCES.get(kind)):
        raise ValueError("Filter step %s requires resource" % out["id"])
    if kind == "anchor_point" and not out.get("name"):
        raise ValueError("Anchor point step %s requires name" % out["id"])
    if kind == "smart_mask" and not out.get("resource"):
        raise ValueError("Smart mask step %s requires resource" % out["id"])
    inputs = out.get("inputs", [])
    if not isinstance(inputs, list) or not all(isinstance(x, str) for x in inputs):
        raise ValueError("Step %s inputs must be a list of step ids" % out["id"])
    return out


def validate_chain(steps: Any, external_ids: Optional[List[str]] = None) -> List[dict]:
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps must be a nonempty array")
    normalized = [validate_step(s, i) for i, s in enumerate(steps)]
    ids = [s["id"] for s in normalized]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate step ids are not allowed")
    known = set(ids) | set(external_ids or [])
    graph = {s["id"]: [x for x in s.get("inputs", []) if x in known] for s in normalized}
    # detect cycles (including self-reference)
    state, stack = {}, []
    def visit(node):
        mark = state.get(node, 0)
        if mark == 1:
            cycle = stack[stack.index(node):] + [node] if node in stack else [node]
            raise ValueError("Cyclic dependency: " + " -> ".join(cycle))
        if mark == 2:
            return
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            visit(nxt)
        stack.pop()
        state[node] = 2
    for node in ids:
        visit(node)
    return normalized


def dependency_report(steps: List[dict], external_ids: Optional[List[str]] = None) -> dict:
    try:
        normalized = validate_chain(steps, external_ids)
        errors = []
    except ValueError as exc:
        return {"valid": False, "errors": [str(exc)], "steps": len(steps) if isinstance(steps, list) else 0}
    ids = {s["id"] for s in normalized} | set(external_ids or [])
    anchors = [s["id"] for s in normalized if s["type"] == "anchor_point"]
    unresolved = sorted({x for s in normalized for x in s.get("inputs", []) if x not in ids})
    edges = [{"from": s["id"], "to": x, "via": "inputs"} for s in normalized for x in s.get("inputs", [])]
    return {"valid": not unresolved, "errors": ["Unresolved dependency: " + x for x in unresolved],
            "steps": len(normalized), "anchors": anchors, "edges": edges, "cycles": []}


def _resource_id(p: dict):
    from . import effects as fx
    kind = p.get("resource_type")
    return fx.resource(p, kind)


def _apply_resource_parameters(src, desired: dict) -> Tuple[dict, List[str]]:
    applied, skipped = {}, []
    if not desired:
        return applied, skipped
    try:
        current = src.get_parameters()
    except Exception:
        return applied, sorted(desired)
    allowed = {}
    aliases={"contrast":["Wear_Contrast","global_contrast","Contrast"],"scale":["texture_scale","grunge_scale"],
             "direction":["ws_balance","angle"],"height_range":["position_contrast"],
             "balance":["position_balance","global_balance"],"edge_width":["Wear_Level"],
             "edge_softness":["Edges_Smoothness"],"width":["curvature_fine"],"softness":["curvature_soft"]}
    for key,value in desired.items():
        dest=next((k for k in [key]+aliases.get(key,[]) if k in current),None)
        if dest is None:
            skipped.append(key)
        else:
            allowed[dest]=(value+1)/2 if key=="balance" and dest!=key else value
    if not allowed:
        return applied, skipped
    try:
        src.set_parameters(allowed)
        after = src.get_parameters()
        applied = {k: after[k] for k in allowed}
    except Exception:
        skipped.extend(sorted(allowed))
    return applied, skipped


def apply_step(ls, position, step: dict, report: dict) -> Any:
    from . import authoring as a
    kind = step["type"]
    opacity = step.get("opacity", 1.0)
    blend = step.get("blend", "Normal")
    node = None
    if kind == "generator":
        rid = _resource_id(dict(step, resource_type="SUBSTANCE"))
        node = ls.insert_generator_effect(position, rid)
    elif kind == "fill":
        node = ls.insert_fill(position)
        if step.get("mesh_map"):
            import substance_painter.textureset as ts
            rid=node.get_stack().material().get_mesh_map_resource(ts.MeshMapUsage.__members__[step["mesh_map"]])
            if not rid:
                raise ValueError("Missing baked map "+step["mesh_map"])
            node.set_source(None,rid)
        elif "value" in step:
            rgb = step["value"] if isinstance(step["value"], list) else [step["value"]] * 3
            node.set_source(None, ls.Color(*[c.unit(x, "value") for x in rgb]))
        elif step.get("resource"):
            rid = _resource_id(dict(step, resource_type=step.get("resource_type", "SUBSTANCE")))
            node.set_source(None, rid)
            if "scale" in step:
                from . import effects as fx
                fx.projection(node,dict(mode="UV",scale=[step["scale"]]*2,offset=c.det_offset(step.get("seed",0),step["id"],1.0)),True)
    elif kind == "levels":
        node = ls.insert_levels_effect(position)
    elif kind == "compare":
        node = ls.insert_compare_mask_effect(position)
    elif kind in ("filter", "blur", "histogram_scan", "slope_blur"):
        rid = _resource_id(dict(step, resource=step.get("resource") or FILTER_RESOURCES[kind],
                                resource_type="SUBSTANCE"))
        node = ls.insert_filter_effect(position, rid)
    elif kind == "smart_mask":
        rid = _resource_id(dict(step, resource_type="SMART_MASK"))
        nodes = ls.insert_smart_mask(position, rid)
        node = nodes[0] if isinstance(nodes, (list, tuple)) and nodes else nodes
    elif kind == "anchor_point":
        node = ls.insert_anchor_point_effect(position, step["name"])
    else:
        raise ValueError("Unsupported step type: " + kind)
    if node is None:
        report["skipped"].append({"step": step["id"], "reason": "insert returned no node"})
        return None
    report["created"].append({"step": step["id"], "type": kind, "uid": str(node.uid()),
                              "name": node.get_name() if hasattr(node, "get_name") else None})
    desired = dict(step.get("parameters") or {})
    if kind in ("generator", "filter", "blur", "histogram_scan", "slope_blur", "fill"):
        src = None
        try:
            src = node.get_source() if not hasattr(node, "get_projection_mode") else node.get_source(None)
        except Exception:
            src = None
        if src is not None and hasattr(src, "get_parameters"):
            applied, missed = _apply_resource_parameters(src, desired)
            if applied:
                report["applied_parameters"][step["id"]] = applied
            if missed:
                report["warnings"].append({"step": step["id"],
                                           "reason": "SBSAR parameter names not present; skipped",
                                           "parameters": missed})
    elif desired and hasattr(node, "get_parameters"):
        try:
            from . import effects as fx
            actual = fx.patch_settings(node.get_parameters(), desired)
            node.set_parameters(actual)
            report["applied_parameters"][step["id"]] = desired
        except Exception as exc:
            report["warnings"].append({"step": step["id"], "reason": "Native effect parameters not applied: %s" % exc})
    if hasattr(node, "has_blending") and node.has_blending():
        try:
            mode = ls.BlendingMode.__members__.get({"Add":"LinearDodge","Max":"Lighten","Min":"Darken"}.get(blend,blend))
            if mode is None:
                report["warnings"].append({"step": step["id"], "reason": "Blending mode unavailable: " + blend})
            else:
                node.set_blending_mode(mode, None)
            node.set_opacity(opacity, None)
        except Exception as exc:
            report["warnings"].append({"step": step["id"], "reason": "Blending not applied: %s" % exc})
    return node


def empty_report() -> dict:
    return {"created": [], "modified": [], "skipped": [], "warnings": [], "errors": [],
            "applied_parameters": {}, "rollback_available": False, "checkpoint": None}


def apply_chain_to_node(node, steps: List[dict], context: str = "mask",
                        blend_override: Optional[str] = None) -> dict:
    import substance_painter.layerstack as ls
    report = empty_report()
    normalized = validate_chain(steps)
    if blend_override:
        for s in normalized:
            s["blend"] = blend_override
    stack = node.get_stack()
    import substance_painter.textureset as ts
    for step in normalized:
        if step.get("mesh_map") and not stack.material().get_mesh_map_resource(ts.MeshMapUsage.__members__[step["mesh_map"]]):
            raise ValueError("Missing baked map "+step["mesh_map"])
        if step.get("resource"):
            _resource_id(dict(step,resource_type="SMART_MASK" if step["type"]=="smart_mask" else "SUBSTANCE"))
    if context == "mask":
        if not node.has_mask():
            node.add_mask(ls.MaskBackground.Black)
        position = ls.InsertPosition.inside_node(node, ls.NodeStack.Mask)
    else:
        position = ls.InsertPosition.inside_node(node, ls.NodeStack.Content)
    with ls.ScopedModification("MCP Socket: effect chain"):
        for step in normalized:
            try:
                position=ls.InsertPosition.inside_node(node,ls.NodeStack.Mask if context=="mask" else ls.NodeStack.Content)
                apply_step(ls, position, step, report)
            except Exception as exc:
                report["errors"].append({"step": step["id"], "error": str(exc)})
                break
    report["status"] = "failed" if report["errors"] and not report["created"] else (
        "partial" if report["errors"] else "success")
    return report


def plan_build(p: dict) -> dict:
    params = validate_params(p.get("parameters") or {})
    if p.get("steps") is not None:
        steps = validate_chain(p["steps"])
        source = "custom"
    else:
        preset = p.get("preset")
        if not preset:
            raise ValueError("Supply preset or steps")
        steps = validate_chain(preset_chain(preset, params))
        source = preset
    report = dependency_report(steps)
    return {"status": "preview", "source": source, "parameters": default_params(params),
            "steps": steps, "dependencies": report, "requires_live_test": True,
            "note": "SBSAR parameter names are applied only when present in the live source; skipped names are reported."}


def handle(action: str, p: dict, server) -> dict:
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as ls
    if action == "build_procedural_mask":
        plan = plan_build(p)
        if p.get("execute") is not True:
            return plan
        stack = a._stack(p)
        uid = p.get("uid") or p.get("target_uid")
        if not uid:
            raise ValueError("uid of target layer is required for execute")
        node = a._lookup(fx.layers(stack), uid)
        return apply_chain_to_node(node, plan["steps"], "mask")
    if action == "build_effect_chain":
        if not isinstance(p.get("steps"), list):
            raise ValueError("steps array is required")
        steps = validate_chain(p["steps"])
        if p.get("execute") is not True:
            return {"status": "preview", "context": p.get("context", "mask"), "steps": steps,
                    "dependencies": dependency_report(steps), "requires_live_test": True}
        stack = a._stack(p)
        node = a._lookup(fx.layers(stack), p["uid"])
        return apply_chain_to_node(node, steps, p.get("context", "mask"))
    if action == "inspect_mask_stack":
        stack = a._stack(p)
        node = a._lookup(fx.layers(stack), p["uid"])
        rows = []
        items = list(node.mask_effects()) if node.has_mask() else []
        for fx_node in items:
            row = fx.describe(fx_node)
            row["parameters"] = fx.attempt(lambda: fx.settings(fx_node, stack, p), {})
            row["source"] = fx.attempt(lambda: fx.source(fx_node, stack, p).resource_id.url(), None)
            rows.append(row)
        detail = c.detail_level(p)
        if detail == "summary":
            rows = [{"uid": r["uid"], "name": r["name"], "type": r["type"]} for r in rows]
        return {"uid": str(node.uid()), "has_mask": node.has_mask(),
                "mask_enabled": fx.attempt(node.is_mask_enabled, None), "total": len(rows),
                **c.page(rows,p)}
    if action == "copy_mask_stack":
        stack = a._stack(p)
        src = a._lookup(fx.layers(stack), p["source_uid"])
        dst = a._lookup(fx.layers(stack), p["uid"])
        if src.uid()==dst.uid(): raise ValueError("Choose distinct layers")
        if not src.has_mask():
            raise ValueError("Source layer has no mask")
        chain = extract_chain(src, stack)
        plan = {"status": "preview", "source_uid": p["source_uid"], "target_uid": p["uid"],
                "steps": chain, "exact_copy": False,
                "note": "Supported mask effects are reconstructed; pixel-painted mask data and unsupported nodes are not copied."}
        if p.get("execute") is not True:
            return plan
        validate_chain(chain)
        if dst.has_mask():
            if p.get("replace") is not True:
                raise ValueError("Target already has a mask. Use replace=true or a layer without a mask")
            raise ValueError("Choose an unmasked target to preserve the original mask")
        report = apply_chain_to_node(dst, chain, "mask")
        report.update(exact_copy=False, skipped_source=plan.get("unsupported", []),
                      note="Reconstructed supported mask structure, not a pixel-exact copy")
        return report
    if action == "combine_masks":
        mode = p.get("mode")
        if mode is None:
            mode = "Multiply"
        if mode not in BLEND_MODES:
            raise ValueError("mode must be one of " + ", ".join(BLEND_MODES))
        stack = a._stack(p)
        base = a._lookup(fx.layers(stack), p["uid"])
        other = a._lookup(fx.layers(stack), p["source_uid"])
        if not other.has_mask():
            raise ValueError("Source layer has no mask")
        chain = extract_chain(other, stack)
        if p.get("execute") is not True:
            return {"status": "preview", "target_uid": p["uid"], "source_uid": p["source_uid"],
                    "mode": mode, "steps": chain, "exact_copy": False,
                    "note": "Source effects are appended to target mask using the selected blend mode. Not a pixel-exact copy."}
        result = apply_chain_to_node(base, chain, "mask", blend_override=mode)
        result.update(mode=mode, exact_copy=False)
        return result
    if action == "validate_dependencies":
        if "steps" in p:
            return dependency_report(p["steps"], p.get("external_ids") or [])
        if "texture_set" in p or server._project_is_open():
            stack = a._stack(p)
            refs, _ = __import__(__package__ + ".inspection", fromlist=["references"]).references(stack)
            names = [x["name"] for x in refs["anchors"] if x.get("name")]
            dup = sorted({n for n in names if names.count(n) > 1})
            return {"valid": not refs["unresolved"] and not dup,
                    "errors": ["Unresolved anchor reference"] * len(refs["unresolved"]) + ["Duplicate anchor name: " + n for n in dup],
                    "anchors": refs["anchors"], "links": refs["links"], "unresolved": refs["unresolved"]}
        raise ValueError("Supply steps or open a project")
    raise ValueError("Unknown mask action: " + action)


def extract_chain(node, stack) -> List[dict]:
    import substance_painter.layerstack as ls
    from . import effects as fx
    steps, unsupported = [], []
    for i, item in enumerate(reversed(list(node.mask_effects()))):
        row = {"id": "copy_%d" % (i + 1), "opacity": fx.attempt(lambda: item.get_opacity(None), 1.0),
               "blend": fx.attempt(lambda: item.get_blending_mode(None).name, "Normal") or "Normal"}
        name = item.get_name()
        source = fx.attempt(lambda: fx.source(item,stack,{}))
        url = fx.attempt(lambda: source.resource_id.url(), None) if source is not None else None
        params = fx.attempt(lambda: fx.props(source.get_parameters()), {}) if source is not None and hasattr(source, "get_parameters") else {}
        params = {k: v for k, v in (params or {}).items() if isinstance(v, (int, float, bool, str))}
        if isinstance(item, ls.GeneratorEffectNode):
            row.update(type="generator", resource=source.resource_id.name, resource_url=url, parameters=params)
        elif isinstance(item, ls.FilterEffectNode):
            row.update(type="filter", resource=source.resource_id.name, parameters=params)
        elif isinstance(item, ls.LevelsEffectNode):
            row.update(type="levels", parameters=fx.settings(item,stack,{}))
        elif isinstance(item, ls.FillEffectNode):
            if hasattr(source,"resource_id"):
                row.update(type="fill",resource=source.resource_id.name,parameters=params)
            elif hasattr(source,"get_color"):
                row.update(type="fill",value=list(source.get_color().value))
            else:
                continue
        elif isinstance(item, ls.AnchorPointEffectNode):
            row.update(type="anchor_point", name=name)
        elif isinstance(item, ls.CompareMaskEffectNode):
            row.update(type="compare", parameters=params)
        else:
            unsupported.append({"name": name, "type": type(item).__name__, "reason": "unsupported effect node"})
            continue
        steps.append(row)
    return steps
