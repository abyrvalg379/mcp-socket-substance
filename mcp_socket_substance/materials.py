# -*- coding: utf-8 -*-
"""Declarative multi-layer PBR material builder. No Painter imports at module level."""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Optional

from . import common as c

_LIB = None
_BUILT = {}


def material_key(stack, group):
    from .inspection import identity
    return identity(stack),str(group.uid())


def link_damage(ls, layer, node, sources, report):
    component=layer["component"]
    parent=layer.get("mask_parent")
    if parent:
        if parent not in sources:
            node.set_visible(False)
            report["warnings"].append({"layer":layer["name"],"reason":"Required mask disabled; dependent layer hidden"})
            return
        origin=sources[parent]
        anchor=ls.insert_anchor_point_effect(ls.InsertPosition.inside_node(origin,ls.NodeStack.Mask),
                                            "MCP "+parent+" "+str(origin.uid()))
        ref=ls.insert_fill(ls.InsertPosition.inside_node(node,ls.NodeStack.Mask))
        ref.set_name("Limit to "+parent)
        ref.set_source(None,anchor)
        ref.set_blending_mode(ls.BlendingMode.Multiply,None)
        report["created"].extend([dict(kind="mask_anchor",uid=str(anchor.uid())),dict(kind="mask_reference",uid=str(ref.uid()))])
    if node.has_mask():
        sources[component]=node



def _library() -> dict:
    global _LIB
    if _LIB is None:
        data = c.load_json_file("material_library.json")
        _LIB = data.get("materials", data)
    return _LIB


def library() -> dict:
    return _library()


def template_ids() -> List[str]:
    return sorted(library())


def get_template(template_id: str) -> dict:
    lib = library()
    if template_id in lib:
        return lib[template_id]
    for key, value in lib.items():
        if value.get("name", "").casefold() == str(template_id).casefold():
            return value
    raise ValueError("Unknown material template: %s. Available: %s" % (template_id, ", ".join(template_ids())))


def _validate_value(key: str, value: Any, spec: dict) -> Any:
    typ = spec.get("type")
    if typ == "number":
        return c.as_float(value, key, spec.get("min"), spec.get("max"))
    if typ == "integer":
        return c.as_int(value, key, spec.get("min"), spec.get("max"))
    if typ == "array":
        vals = c.rgb(value, key)
        lo, hi = spec.get("min", 0.0), spec.get("max", 1.0)
        if any(v < lo or v > hi for v in vals):
            raise ValueError("%s channel out of range" % key)
        return vals
    if typ == "string":
        if not isinstance(value, str) or value not in spec.get("enum", [value]):
            raise ValueError("Invalid value for %s" % key)
        return value
    if typ == "boolean":
        return c.as_bool(value, key)
    raise ValueError("Unsupported parameter type for " + key)


def resolve_params(template: dict, params: Optional[dict], require_all: bool = False) -> dict:
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("parameters must be an object")
    specs = template.get("parameters", {})
    unknown = sorted(set(params) - set(specs))
    if unknown:
        raise ValueError("Unknown material parameters: " + ", ".join(unknown))
    merged = copy.deepcopy(template.get("defaults", {}))
    for key, value in params.items():
        merged[key] = _validate_value(key, value, specs[key])
    if require_all:
        missing = sorted(set(specs) - set(merged))
        if missing:
            raise ValueError("Missing material parameters: " + ", ".join(missing))
    return merged


def _layer_color(layer: dict, comp: str, p: dict) -> List[float]:
    base = list(layer["color"])
    if comp == "substrate":
        return list(p["metal_color"])
    if comp == "primer":
        return list(p["primer_color"])
    if comp == "paint":
        return list(p["paint_color"])
    age, wear, dirt, dust, rust, humidity, oil = (p[k] for k in ("age", "wear", "dirt", "dust", "rust", "humidity", "oil"))
    if comp in ("paint_variation", "weathering", "brushing", "finish", "casting", "oxide", "tarnish", "abrasion", "fade"):
        tone = 0.25 + 0.5 * age + 0.15 * wear
        base = c.mix(base, c.scale_color(p["paint_color"], 1.15), min(0.65, tone * 0.5))
    elif comp in ("chips", "oxidized_chips", "rust", "oxidation"):
        base = c.mix(base, c.scale_color(p["metal_color"], 0.95), 0.25 * wear)
        if comp in ("rust", "oxidized_chips", "oxidation"):
            base = c.mix(base, list(p.get("rust_color") or [0.50, 0.23, 0.10]), 0.35 * rust)
    elif comp in ("dirt", "soot"):
        base = c.scale_color(base, 1.0 - 0.15 * dirt)
    elif comp == "dust":
        base = c.mix(base, [0.72, 0.68, 0.60], 0.35 * dust)
    elif comp in ("humidity", "oil"):
        base = c.scale_color(base, 1.0 - 0.12 * (humidity if comp == "humidity" else oil))
    else:
        base = c.scale_color(base, 0.9 + 0.2 * age)
    return [round(c.clamp(x, 0.0, 1.0), 4) for x in base]


def _layer_roughness(layer: dict, comp: str, p: dict) -> float:
    val = float(layer.get("roughness", 0.5))
    age, wear, dust, rust, humidity, oil = (p[k] for k in ("age", "wear", "dust", "rust", "humidity", "oil"))
    if comp in ("substrate", "paint", "primer"):
        val = p["roughness"] + 0.08 * (age - 0.5) if comp!="primer" else val
    elif comp == "dust":
        val = 0.82 + 0.12 * dust
    elif comp in ("oil",):
        val = max(0.08, 0.30 - 0.20 * oil)
    elif comp == "humidity":
        val = max(0.10, 0.45 - 0.25 * humidity)
    else:
        val += 0.10 * (age - 0.5) + 0.08 * (wear - 0.5) + 0.05 * (rust - 0.5)
    return round(c.clamp(val, 0.02, 0.98), 4)


def _layer_metalness(layer: dict, comp: str, p: dict) -> float:
    val = float(layer.get("metalness", 0.0))
    if comp in ("substrate", "finish", "brushing", "polish", "oxide", "tarnish"):
        return round(c.clamp(p["metalness"] * (0.7 + 0.3 * val if comp != "polish" else val), 0.0, 1.0), 4)
    if comp in ("paint", "primer", "paint_variation", "chips", "scratches", "cracks", "weathering", "abrasion", "bloom"):
        return round(c.clamp(val * (0.35 + 0.65 * p["metalness"]), 0.0, 1.0), 4)
    if comp in ("rust", "oxidation", "dirt", "dust", "humidity", "oil", "soot", "casting"):
        return round(c.clamp(val * (1.0 - 0.6 * p["rust"] if comp in ("rust", "oxidation") else 1.0), 0.0, 1.0), 4)
    return round(c.clamp(val, 0.0, 1.0), 4)


def material_plan(template_id: str, name: Optional[str], params: Optional[dict] = None,
                  components: Optional[List[str]] = None, disable_components: Optional[List[str]] = None,
                  parent_uid: Optional[str] = None) -> dict:
    template = get_template(template_id)
    p = resolve_params(template, params)
    comps = template.get("components", [])
    chosen = set(components) if components is not None else set(comps)
    bad = (chosen | set(disable_components or [])) - set(comps)
    if bad:
        raise ValueError("Unknown material components: " + ", ".join(sorted(bad)))
    chosen -= set(disable_components or [])
    layers_out, skipped = [], []
    intensity = p["intensity"]
    for layer in template["layers"]:
        comp = layer["component"]
        if comp not in chosen:
            skipped.append({"layer": layer["name"], "reason": "component disabled"})
            continue
        if p["quality"] + 1e-9 < float(layer.get("min_quality", 0.0)):
            skipped.append({"layer": layer["name"], "reason": "quality below layer threshold"})
            continue
        key = layer.get("intensity_key")
        factor = 1.0
        if key:
            factor = float(p[key]) if key in p else 1.0
        opacity = c.clamp(float(layer.get("opacity", 1.0)) * (1.0 if comp=="substrate" else intensity) * factor, 0.0, 1.0)
        if key and factor <= 0.0:
            skipped.append({"layer": layer["name"], "reason": "parameter %s is 0" % key})
            continue
        if layer.get("mask", "none") != "none" and opacity <= 0.0001:
            skipped.append({"layer": layer["name"], "reason": "zero opacity"})
            continue
        mask = copy.deepcopy(layer.get("mask", {"mode": "none"}))
        if isinstance(mask, dict):
            if p["seed"] and mask.get("mode") != "none":
                mask["seed_offset"] = c.det_offset(p["seed"], layer["name"], 1.0)
            if bool(p["age"] >= 0.5) != bool(mask.get("invert", False)) and mask.get("invert") is not None:
                mask["invert"] = bool(mask.get("invert", False))
        grunge = layer.get("grunge")
        offset = c.det_offset(p["seed"], layer["name"], 1.0)
        row = {
            "name": layer["name"], "component": comp, "seed": p["seed"],
            "color": _layer_color(layer, comp, p),
            "roughness": _layer_roughness(layer, comp, p),
            "metalness": _layer_metalness(layer, comp, p),
            "height": round(c.clamp(float(layer.get("height", 0.0)) * (0.5 + 0.5 * p["age"]) * float(p.get("height_strength", 1.0)) * (0.5 + 0.5 * float(p.get("normal_strength", 1.0))), -1.0, 1.0), 4),
            "blend": layer.get("blend", "Normal"), "opacity": round(opacity, 4),
            "mask": mask, "grunge": grunge,
            "detail_opacity": round(c.clamp(float(layer.get("detail_opacity", 0.55)) * intensity, 0.0, 1.0), 4),
            "projection": {"mode": "UV", "scale": [round(p["scale"] * layer.get("scale_factor", 1.0) * float(p.get("detail_scale", 1.0)), 4)] * 2,
                           "offset": offset},
            "height_scale": layer.get("height_scale", 1.0),
        }
        if layer.get("mask_parent"):
            row["mask_parent"]=layer["mask_parent"]
        if comp=="rust" and "rust_color" in p:
            row["color"]=c.mix(row["color"],p["rust_color"],p.get("rust_age",0.5))
        layers_out.append(row)
    return {
        "status": "preview", "template_id": template["id"], "name": name or template["name"],
        "parameters": p, "components": sorted(chosen), "parent_uid": parent_uid,
        "channels": template.get("channels", []), "mesh_maps": template.get("mesh_maps", []),
        "layers": layers_out, "skipped": skipped, "seed": p["seed"],
        "deterministic": True, "source": "material_library.json",
    }


def _shelf_resources(server=None):
    from . import effects as fx
    return fx.resource


def _check_resource(server, resource_name: str, kind: Optional[str] = None) -> bool:
    try:
        from . import effects as fx
        fx.resource({"resource": resource_name}, kind)
        return True
    except Exception:
        try:
            import substance_painter.resource as r
            for shelf in r.Shelves.all():
                if shelf.name() != "starter_assets":
                    continue
                for item in shelf.resources(""):
                    if item.identifier().name == resource_name and (not kind or item.type().name == kind):
                        return True
        except Exception:
            pass
        return False


def preflight_live(server, stack, plan: dict) -> dict:
    warnings, errors, missing_resources, missing_channels, missing_maps = [], [], [], [], []
    ts = stack.material()
    available_channels = {c.name for c in stack.all_channels()}
    if "SpecularRoughness" in available_channels:
        available_channels.add("Roughness")
    for ch in plan.get("channels", []):
        if ch not in available_channels:
            missing_channels.append(ch)
    for ch in ("BaseColor", "Roughness", "BaseMetalness"):
        if ch not in available_channels:
            missing_channels.append(ch)
    maps = server._maps({"texture_set": ts.name()}) if server is not None else {}
    map_info = maps.get(ts.name(), {})
    for mp in plan.get("mesh_maps", []):
        if map_info and map_info.get("AO" if mp=="AmbientOcclusion" else mp) is None:
            missing_maps.append(mp)
    # resource check: smart masks by SMART_MASK, generators/filters/textures by SUBSTANCE
    for layer in plan["layers"]:
        mask = layer.get("mask") or {}
        if isinstance(mask, dict):
            if mask.get("mode") != "none" and mask.get("resource"):
                if not _check_resource(server, mask["resource"], "SMART_MASK"):
                    missing_resources.append({"resource": mask["resource"], "type": "SMART_MASK", "layer": layer["name"]})
            if mask.get("generator") and not _check_resource(server, mask["generator"], "SUBSTANCE"):
                warnings.append({"layer": layer["name"], "resource": mask["generator"], "reason": "generator resource unavailable"})
            flt = mask.get("filter") or {}
            if isinstance(flt, dict) and flt.get("resource") and not _check_resource(server, flt["resource"], "SUBSTANCE"):
                warnings.append({"layer": layer["name"], "resource": flt["resource"], "reason": "filter resource unavailable"})
        if layer.get("grunge") and not _check_resource(server, layer["grunge"], "SUBSTANCE"):
            missing_resources.append({"resource": layer["grunge"], "type": "SUBSTANCE", "layer": layer["name"]})
    if missing_channels:
        errors.append("Missing channels: " + ", ".join(sorted(set(missing_channels))))
    if missing_maps:
        warnings.append({"reason": "Mesh maps not baked; masks depending on them may be empty", "maps": missing_maps})
    if missing_resources:
        errors.append("Missing required resources: " + ", ".join(r["resource"] for r in missing_resources))
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "missing_channels": sorted(set(missing_channels)), "missing_mesh_maps": missing_maps,
            "missing_resources": missing_resources}


def _apply_known_parameters(src, desired: dict) -> dict:
    if not desired or src is None or not hasattr(src, "get_parameters"):
        return {}
    try:
        current = src.get_parameters()
    except Exception:
        return {}
    allowed = {k: v for k, v in desired.items() if k in current}
    if allowed:
        try:
            src.set_parameters(allowed)
            return allowed
        except Exception:
            return {}
    return {}


def _apply_mask(ls, node, layer, layer_name: str, stack, report: dict) -> None:
    from . import effects as fx
    from . import authoring as a
    mask = layer.get("mask") or {"mode": "none"}
    if not isinstance(mask, dict) or mask.get("mode", "none") == "none":
        return
    background = ls.MaskBackground.White if mask.get("background") == "white" else ls.MaskBackground.Black
    node.add_mask(background)
    def pos():
        return ls.InsertPosition.inside_node(node, ls.NodeStack.Mask)
    if mask.get("mode") in ("smart_mask", "smart_mask+generator") and mask.get("resource"):
        rid = fx.resource({"resource": mask["resource"]}, "SMART_MASK")
        nodes = ls.insert_smart_mask(pos(), rid)
        for n in (nodes if isinstance(nodes, (list, tuple)) else [nodes]):
            if n is not None:
                report["created"].append({"kind": "smart_mask", "layer": layer_name, "uid": str(n.uid())})
    if mask.get("generator"):
        rid = fx.resource({"resource": mask["generator"]}, "SUBSTANCE")
        gen = ls.insert_generator_effect(pos(), rid)
        report["created"].append({"kind": "generator", "layer": layer_name, "uid": str(gen.uid())})
        _apply_known_parameters(fx.attempt(gen.get_source), {})
    flt = mask.get("filter") or {}
    if isinstance(flt, dict) and flt.get("resource"):
        try:
            rid = fx.resource({"resource": flt["resource"]}, "SUBSTANCE")
            effect = ls.insert_filter_effect(pos(), rid)
            report["created"].append({"kind": "filter", "layer": layer_name, "uid": str(effect.uid())})
            _apply_known_parameters(fx.attempt(effect.get_source), flt.get("parameters") or {})
        except Exception as exc:
            report["warnings"].append({"layer": layer_name, "reason": "optional filter skipped: %s" % exc})
    if mask.get("invert"):
        try:
            lv = ls.insert_levels_effect(pos())
            fx.patch_settings(lv.get_parameters(), {"output_min": 1.0, "output_max": 0.0})
            lv.set_parameters(fx.patch_settings(lv.get_parameters(), {"output_min": 1.0, "output_max": 0.0}))
            report["created"].append({"kind": "levels", "layer": layer_name, "uid": str(lv.uid())})
        except Exception as exc:
            report["warnings"].append({"layer": layer_name, "reason": "invert levels skipped: %s" % exc})
    detail = layer.get("grunge")
    if detail:
        try:
            rid = fx.resource({"resource": detail}, "SUBSTANCE")
            fill = ls.insert_fill(pos())
            fill.set_name(layer_name + " detail")
            src = fill.set_source(None, rid)
            offset = (layer.get("projection") or {}).get("offset", [0, 0])
            scale = (layer.get("projection") or {}).get("scale", [3, 3])[0]
            params = fx.attempt(lambda: src.get_parameters(), {}) or {}
            if "$randomseed" in params:
                params = {"$randomseed": int(layer.get("seed", 0) or 0)}
                _apply_known_parameters(src, params)
            fx.projection(fill, {"mode": "UV", "scale": [scale, scale], "offset": offset}, True)
            fill.set_blending_mode(ls.BlendingMode.Multiply, None)
            fill.set_opacity(layer.get("detail_opacity", 0.55), None)
            report["created"].append({"kind": "detail_fill", "layer": layer_name, "uid": str(fill.uid())})
        except Exception as exc:
            report["warnings"].append({"layer": layer_name, "reason": "detail layer skipped: %s" % exc})


def _layer_signature(node, stack) -> dict:
    from . import effects as fx
    sig = {"uid": str(node.uid()), "name": node.get_name(), "visible": fx.attempt(node.is_visible, None)}
    channels = {}
    for ch in getattr(node, "active_channels", []) or []:
        src = fx.attempt(lambda: node.get_source(ch))
        val = None
        if src is not None and hasattr(src, "get_color"):
            val = [round(float(x), 4) for x in src.get_color().value]
        elif src is not None and hasattr(src, "get_parameters"):
            val = {"resource": fx.attempt(lambda: src.resource_id.url(), None)}
        channels[ch.name] = {"value": val, "opacity": fx.attempt(lambda: node.get_opacity(ch), None),
                             "blend": fx.attempt(lambda: node.get_blending_mode(ch).name, None)}
    sig["channels"] = channels
    if node.has_mask():
        sig["detail"] = [dict(uid=str(it.uid()),visible=it.is_visible(),
                            projection=fx.attempt(lambda:fx.projection(it,{},False)),
                            settings=fx.attempt(lambda:fx.settings(it,stack,{})))
                         for it in node.mask_effects() if it.get_name()==node.get_name()+" detail"]
    return sig


def _create_layer(ls, group, stack, layer, report: dict):
    from . import effects as fx
    fill = ls.insert_fill(ls.InsertPosition.inside_node(group, ls.NodeStack.Substack))
    fill.set_name(layer["name"])
    channels = {ch.name: ch for ch in stack.all_channels()}
    values = {"BaseColor": layer["color"], "SpecularRoughness": layer["roughness"],
              "BaseMetalness": layer["metalness"]}
    if abs(layer.get("height", 0.0)) > 1e-9 and "Height" in channels:
        values["Height"] = layer["height"]
    active = {channels[k] for k in values if k in channels}
    fill.active_channels = active
    for name, value in values.items():
        if name in channels:
            if isinstance(value, list):
                fill.set_source(channels[name], ls.Color(*value))
            else:
                fill.set_source(channels[name], ls.Color(value, value, value))
    mode = ls.BlendingMode.__members__.get(layer.get("blend", "Normal"))
    base_ch = channels.get("BaseColor")
    if mode is None:
        report["warnings"].append({"layer": layer["name"], "reason": "unknown blending mode, skipped"})
    else:
        try:
            fill.set_blending_mode(mode, base_ch)
        except Exception as exc:
            report["warnings"].append({"layer": layer["name"], "reason": "blending failed: %s" % exc})
    for ch in active:
        fill.set_opacity(layer.get("opacity", 1.0), ch)
    report["created"].append({"kind": "fill_layer", "layer": layer["name"], "uid": str(fill.uid())})
    _apply_mask(ls, fill, layer, layer["name"], stack, report)
    return fill


def build_material(server, p: dict) -> dict:
    template_id = p.get("template") or p.get("material") or p.get("template_id")
    if not template_id:
        raise ValueError("Supply template (material template id)")
    plan = material_plan(template_id, p.get("name"), p.get("parameters"), p.get("components"),
                         p.get("disable_components"), p.get("parent_uid"))
    if p.get("execute") is not True:
        return plan
    import substance_painter.layerstack as ls
    from . import authoring as a
    stack = a._stack(p)
    pre = preflight_live(server, stack, plan)
    plan["preflight"] = pre
    if not pre["ok"]:
        raise ValueError("Material preflight failed: " + "; ".join(pre["errors"]))
    roots = ls.get_root_layer_nodes(stack)
    existing = list(__import__(__package__ + ".effects", fromlist=["layers"]).layers(stack))
    name = plan["name"]
    if any(n.get_name() == name for n in existing):
        raise ValueError("Choose a unique material group name; group already exists: " + name)
    if p.get("parent_uid"):
        parent = a._lookup(existing, p["parent_uid"])
        if not isinstance(parent, ls.GroupLayerNode):
            raise ValueError("parent_uid must be an existing group")
        position = ls.InsertPosition.inside_node(parent, ls.NodeStack.Substack)
    else:
        position = ls.InsertPosition.from_textureset_stack(stack)
    report = {"status": "success", "template_id": plan["template_id"], "name": name,
              "created": [], "modified": [], "skipped": list(plan["skipped"]),
              "warnings": list(pre["warnings"]), "errors": [], "rollback_available": False,
              "checkpoint": None, "preflight": pre, "layers_plan": plan["layers"],
              "parameters": plan["parameters"]}
    group = None
    try:
        with ls.ScopedModification("MCP material: " + name):
            group = ls.insert_group(position)
            group.set_name(name)
            report["created"].append({"kind": "group", "uid": str(group.uid()), "name": name})
            base_ch = next((ch for ch in stack.all_channels() if ch.name == "BaseColor"), None)
            if base_ch is not None and hasattr(group, "set_blending_mode"):
                try:
                    group.set_blending_mode(ls.BlendingMode.Passthrough, base_ch)
                except Exception:
                    pass
            expected = {}
            sources = {}
            for layer in plan["layers"]:
                try:
                    node = _create_layer(ls, group, stack, layer, report)
                    link_damage(ls,layer,node,sources,report)
                    expected[layer["name"]] = _layer_signature(node, stack)
                except Exception as exc:
                    report["errors"].append({"layer": layer["name"], "error": str(exc)})
                    break
            _BUILT[material_key(stack,group)] = {"template_id": plan["template_id"], "params": plan["parameters"],
                                        "expected": expected, "stack": stack.name(), "layers": plan["layers"]}
            report["group_uid"] = str(group.uid())
            report["layer_uids"] = {x["layer"]: x["uid"] for x in report["created"] if x.get("kind") == "fill_layer"}
    except Exception as exc:
        report["errors"].append({"stage": "group", "error": str(exc)})
        if group is not None:
            report["group_uid"] = str(group.uid())
    if report["errors"]:
        report["status"] = "partial" if report["created"] else "failed"
    return report


def update_material(server, p: dict) -> dict:
    import substance_painter.layerstack as ls
    from . import authoring as a
    from . import effects as fx
    stack = a._stack(p)
    nodes = fx.layers(stack)
    if "uid" in p:
        group = a._lookup(nodes, p["uid"])
    elif "name" in p:
        matches = [n for n in nodes if n.get_name() == p["name"]]
        if len(matches) != 1:
            raise ValueError("Expected one material group by name")
        group = matches[0]
    else:
        raise ValueError("Supply uid or name of material group")
    if not isinstance(group, ls.GroupLayerNode):
        raise ValueError("Target is not a group")
    built = _BUILT.get(material_key(stack,group), {})
    template_id = p.get("template") or built.get("template_id")
    if not template_id:
        raise ValueError("template is required when the group was not built in this session")
    base_params = dict(built.get("params", {}))
    base_params.update(p.get("parameters") or {})
    plan = material_plan(template_id, group.get_name(), base_params,
                         p.get("components"), p.get("disable_components"))
    report = {"status": "preview", "group_uid": str(group.uid()), "name": group.get_name(),
              "created": [], "modified": [], "skipped": [], "warnings": [],
              "errors": [], "rollback_available": False, "checkpoint": None,
              "parameters": plan["parameters"], "layers_plan": plan["layers"],
              "user_edits_protected": True}
    if p.get("execute") is not True:
        return report
    if any(k in p.get("parameters",{}) for k in ("seed","scale","quality")):
        report["warnings"].append("Update edits existing fill values and opacity only. Build a new variant for masks, projection, seed or quality.")
    children = {n.get_name(): n for n in group.sub_layers()}
    old_expected = built.get("expected", {})
    overwrite = p.get("overwrite_user_edits") is True
    if len(children)!=len(group.sub_layers()):
        raise ValueError("Duplicate child names; cannot safely match material layers")
    with ls.ScopedModification("MCP material update: " + group.get_name()):
        for layer in plan["layers"]:
            node = children.get(layer["name"])
            if node is None:
                report["skipped"].append({"layer": layer["name"], "reason": "not present in existing group; rebuild to add"})
                continue
            if not isinstance(node,ls.FillLayerNode):
                report["skipped"].append({"layer":layer["name"],"reason":"Not a fill layer"})
                continue
            current = _layer_signature(node, stack)
            if not overwrite and current != old_expected.get(layer["name"]):
                report["skipped"].append({"layer": layer["name"], "reason": "user-modified layer protected"})
                continue
            try:
                channels = {ch.name: ch for ch in stack.all_channels()}
                values = {"BaseColor": layer["color"], "SpecularRoughness": layer["roughness"],
                          "BaseMetalness": layer["metalness"]}
                if abs(layer.get("height", 0.0)) > 1e-9 and "Height" in channels and "Height" in {c.name for c in node.active_channels}:
                    values["Height"] = layer["height"]
                for name, value in values.items():
                    if name in channels and channels[name] in node.active_channels:
                        if isinstance(value, list):
                            node.set_source(channels[name], ls.Color(*value))
                        else:
                            node.set_source(channels[name], ls.Color(value,value,value))
                for ch in node.active_channels:
                    node.set_opacity(layer.get("opacity", 1.0), ch)
                if "visible" in p:
                    node.set_visible(bool(p["visible"]))
                old_expected[layer["name"]] = _layer_signature(node, stack)
                report["modified"].append({"layer": layer["name"], "uid": str(node.uid())})
            except Exception as exc:
                report["errors"].append({"layer": layer["name"], "error": str(exc)})
        _BUILT[material_key(stack,group)] = {"template_id": plan["template_id"], "params": plan["parameters"],
                                    "expected": old_expected,
                                    "stack": stack.name(), "layers": plan["layers"]}
    report["status"] = "partial" if report["errors"] else "success"
    if report["errors"] and not report["modified"]:
        report["status"] = "failed"
    return report


def handle(action: str, p: dict, server) -> dict:
    if action == "list_materials":
        lib = library()
        rows = [{"id": k, "name": v["name"], "description": v["description"],
                 "layers": len(v["layers"]), "components": v.get("components", []),
                 "mesh_maps": v.get("mesh_maps", []), "defaults": v.get("defaults", {})}
                for k, v in lib.items()]
        if p.get("category"):
            rows = [r for r in rows if p["category"].lower() in r["id"] or p["category"].lower() in r["name"].lower()]
        if p.get("query"):
            q = p["query"].casefold()
            rows = [r for r in rows if q in r["id"].casefold() or q in r["name"].casefold() or q in r["description"].casefold()]
        detail = c.detail_level(p)
        if detail == "summary":
            rows = [{"id": r["id"], "name": r["name"], "layers": r["layers"]} for r in rows]
        page = c.page(rows, p, default_limit=20)
        if detail == "full":
            page["items"] = [dict(r, template=lib[r["id"]]) for r in page["items"]]
        return page
    if action == "inspect_material_template":
        tid = p.get("template") or p.get("id")
        template = get_template(tid)
        detail = c.detail_level(p)
        if detail == "summary":
            return {"id": template["id"], "name": template["name"], "layers": [l["name"] for l in template["layers"]],
                    "parameters": sorted(template["parameters"]), "channels": template["channels"],
                    "mesh_maps": template["mesh_maps"], "components": template.get("components", [])}
        result = copy.deepcopy(template)
        if detail == "normal":
            result["layers"] = [{k: l.get(k) for k in ("name", "component", "color", "roughness", "metalness", "mask", "grunge")} for l in template["layers"]]
        return result
    if action == "build_material":
        return build_material(server, p)
    if action == "update_material":
        return update_material(server, p)
    raise ValueError("Unknown material action: " + action)
