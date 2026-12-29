# -*- coding: utf-8 -*-
"""Material variants, portable JSON export/import and reconstruction."""
from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import common as c
from . import materials as mat
from . import presets as pre

FORMAT_FAMILY = "mcp-socket-substance/material"
FORMAT_VERSION = "1.0"
SUPPORTED_VERSIONS = {"1.0"}


def _variants_spec(p: dict, template: dict) -> List[dict]:
    name = p.get("name") or template["name"]
    variants = p.get("variants")
    out = []
    if variants is not None:
        if isinstance(variants, dict):
            for key, overrides in variants.items():
                if not isinstance(overrides, dict):
                    raise ValueError("Variant %s overrides must be an object" % key)
                out.append({"key": str(key), "name": "%s %s" % (name, key), "parameters": overrides})
        elif isinstance(variants, list):
            for i, row in enumerate(variants):
                if not isinstance(row, dict):
                    raise ValueError("Each variant must be an object")
                key = str(row.get("key") or chr(65 + i))
                out.append({"key": key, "name": row.get("name") or "%s %s" % (name, key),
                            "parameters": row.get("parameters") or {}})
        else:
            raise ValueError("variants must be an object or array")
    elif p.get("parameter"):
        parameter = p["parameter"]
        if parameter not in template["parameters"]:
            raise ValueError("Unknown template parameter: " + parameter)
        start = p.get("start", 0.0)
        end = p.get("end", 1.0)
        count = c.as_int(p.get("count", 3), "count", 2, 12)
        for i in range(count):
            value = round(start + (end - start) * i / (count - 1), 4)
            entry = {parameter: value}
            out.append({"key": "V%d" % (i + 1), "name": "%s %s=%s" % (name, parameter, value), "parameters": entry})
    else:
        base = copy.deepcopy(template.get("defaults", {}))
        for key in ("A", "B", "C"):
            factor={"A":0.2,"B":0.5,"C":0.85}[key]
            out.append({"key":key,"name":"%s %s" % (name,key),"parameters":{k:factor for k in ("wear","age","dirt","rust") if k in template["parameters"]}})
        if not out:
            out = [{"key": k, "name": "%s %s" % (name, k)} for k in ("A", "B", "C")]
    if not out or len(out) > 24:
        raise ValueError("Provide 1..24 variants")
    seen = set()
    for row in out:
        if row["name"] in seen:
            raise ValueError("Duplicate variant group name: " + row["name"])
        seen.add(row["name"])
    return out


def create_variants(server, p: dict) -> dict:
    tid = p.get("template") or p.get("material") or p.get("template_id")
    if not tid:
        raise ValueError("template is required")
    template = mat.get_template(tid)
    base_params = p.get("parameters") or {}
    if p.get("preset"):
        base_params = pre.apply_preset(tid, p["preset"], base_params)
    variants = _variants_spec(p, template)
    plans, errors = [], []
    for row in variants:
        merged = dict(base_params)
        merged.update(row.get("parameters") or {})
        try:
            plan = mat.material_plan(tid, row["name"], merged, p.get("components"), p.get("disable_components"))
            plans.append({"key": row["key"], "name": row["name"], "plan": plan})
        except Exception as exc:
            errors.append({"variant": row["name"], "error": str(exc)})
    result = {"status": "preview", "template_id": tid, "variants": plans, "errors": errors,
              "created": [], "modified": [], "skipped": [], "warnings": [], "rollback_available": False,
              "checkpoint": None, "independent": True}
    if p.get("execute") is not True:
        return result
    if errors and not p.get("continue_on_error"):
        return dict(result, status="failed")
    for item in plans:
        args = {"template": tid, "name": item["name"], "parameters": item["plan"]["parameters"],
                "components": p.get("components"), "disable_components": p.get("disable_components"),
                "execute": True}
        for key in ("texture_set", "stack", "parent_uid"):
            if key in p:
                args[key] = p[key]
        try:
            built = mat.build_material(server, args)
            if built.get("group_uid") and result["created"]:
                from . import authoring as a, effects as fx
                a._lookup(fx.layers(a._stack(args)),built["group_uid"]).set_visible(False)
            item["build"] = built
            result["created"].append({"variant": item["key"], "name": item["name"], "uid": built.get("group_uid"),
                                      "status": built.get("status")})
            if built.get("warnings"):
                result["warnings"].extend([dict(w, variant=item["name"]) for w in built["warnings"]])
            if built.get("errors"):
                result["errors"].extend([dict(e, variant=item["name"]) for e in built["errors"]])
        except Exception as exc:
            result["errors"].append({"variant": item["name"], "error": str(exc)})
            if not p.get("continue_on_error"):
                break
    if result["errors"]:
        result["status"] = "partial" if result["created"] else "failed"
    else:
        result["status"] = "success"
    return result


def switch_variant(server, p: dict) -> dict:
    from . import authoring as a
    from . import effects as fx
    stack = a._stack(p)
    nodes = fx.layers(stack)
    names = p.get("names") or p.get("variants") or []
    target = p.get("target") or p.get("variant")
    if not target and names:
        target = names[0]
    if not target:
        raise ValueError("target variant name or uid is required")
    matches = [n for n in nodes if str(n.uid()) == str(target) or n.get_name() == target]
    if len(matches) != 1:
        raise ValueError("Expected one target variant group by name or uid")
    target_node = matches[0]
    import substance_painter.layerstack as ls
    if not isinstance(target_node, ls.GroupLayerNode) or ("prefix" in p and not p["prefix"]):
        raise ValueError("Choose a variant group and nonempty prefix")
    group_nodes = [n for n in a._siblings(ls,target_node) if isinstance(n,ls.GroupLayerNode) and n.uid()!=target_node.uid() and (n.get_name() in names or n.get_name().startswith(p.get("prefix", "\u0000")))]
    changed, errors = [], []
    for n in [target_node] + group_nodes:
        try:
            if n is target_node:
                n.set_visible(True)
                changed.append({"uid": str(n.uid()), "name": n.get_name(), "visible": True})
            elif p.get("hide_others", True):
                n.set_visible(False)
                changed.append({"uid": str(n.uid()), "name": n.get_name(), "visible": False})
        except Exception as exc:
            errors.append({"uid": str(n.uid()), "error": str(exc)})
    return {"status": "partial" if errors else "success", "target": {"uid": str(target_node.uid()), "name": target_node.get_name()},
            "changed": changed, "errors": errors, "rollback_available": False, "checkpoint": None,
            "created": [], "modified": changed, "skipped": [], "warnings": []}


def _live_group_document(server, stack, group) -> dict:
    from . import effects as fx
    import substance_painter.layerstack as ls
    layers, unsupported = [], []
    for node in group.sub_layers():
        if not isinstance(node, ls.FillLayerNode):
            unsupported.append({"name": node.get_name(), "type": type(node).__name__,
                                "reason": "Only fill layers are reconstructed"})
            continue
        info = fx.describe(node)
        colors, procedural, controls = {}, {}, {ch.name: {"mode": node.get_blending_mode(ch).name} for ch in node.active_channels}
        for key, src in __import__(__package__ + ".inspection", fromlist=["sources"]).sources(node, stack):
            if hasattr(src, "get_color"):
                colors[key] = [round(float(x), 4) for x in src.get_color().value]
            elif src is not None and hasattr(src, "get_parameters"):
                procedural[key] = {"resource": fx.attempt(lambda: src.resource_id.url(), None),
                                   "parameters": {k: v for k, v in (fx.props(src.get_parameters()) or {}).items()
                                                  if isinstance(v, (int, float, bool, str))}}
        mask = {"mode": "none"}
        if node.has_mask():
            effects = list(node.mask_effects())
            if effects:
                first = effects[0]
                if isinstance(first, getattr(ls,"SmartMaskEffectNode",())):
                    mask = {"mode": "smart_mask", "resource": first.get_name()}
                else:
                    mask = {"mode": "reconstructable", "effects": len(effects)}
                    unsupported.append({"layer": node.get_name(), "reason": "Mask effect chain is not fully reconstructable"})
        layers.append({"name": node.get_name(), "component": "custom", "visible": node.is_visible(),
                       "colors": colors, "procedural": procedural, "mask": mask,
                       "blend": controls.get("BaseColor", {}).get("mode", "Normal") if isinstance(controls, dict) else "Normal",
                       "opacity": fx.attempt(lambda: node.get_opacity(next(iter(node.active_channels))), 1.0)})
    return {"format": FORMAT_FAMILY, "format_version": FORMAT_VERSION, "kind": "captured_group",
            "name": group.get_name(), "layers": layers, "unsupported": unsupported,
            "capture_note": "Supported layer structure only. Painted pixels, masks and unsupported effects are not included."}


def export_material_json(server, p: dict) -> dict:
    doc = None
    if p.get("uid") or p.get("group") or p.get("group_name"):
        from . import authoring as a
        from . import effects as fx
        import substance_painter.layerstack as ls
        stack = a._stack(p)
        nodes = fx.layers(stack)
        if p.get("uid"):
            group = a._lookup(nodes, p["uid"])
        else:
            name = p.get("group") or p.get("group_name")
            matches = [n for n in nodes if n.get_name() == name]
            if len(matches) != 1:
                raise ValueError("Expected one group by name")
            group = matches[0]
        if not isinstance(group, ls.GroupLayerNode):
            raise ValueError("Only a group can be exported")
        doc = _live_group_document(server, stack, group)
    else:
        tid = p.get("template") or p.get("template_id") or p.get("material")
        if not tid:
            raise ValueError("Supply template or material group uid/name")
        template = mat.get_template(tid)
        params = p.get("parameters") or {}
        if p.get("preset"):
            params = pre.apply_preset(tid, p["preset"], params)
        plan = mat.material_plan(tid, p.get("name"), params, p.get("components"), p.get("disable_components"))
        doc = {"format": FORMAT_FAMILY, "format_version": FORMAT_VERSION, "kind": "template_plan",
               "template_id": tid, "name": plan["name"], "parameters": plan["parameters"],
               "components": plan["components"], "layers": plan["layers"],
               "channels": plan["channels"], "mesh_maps": plan["mesh_maps"],
               "source_note": "Recreate from material template; no UID is required or stored."}
    doc["exported_by"] = "mcp-socket-substance"
    doc["uid_independent"] = True
    out = p.get("path") or p.get("filepath")
    if out:
        op = Path(out)
        if not op.is_absolute() or op.suffix.lower()!=".json":
            raise ValueError("Use an absolute output path")
        if op.exists() and p.get("overwrite") is not True:
            raise FileExistsError("File exists; pass overwrite=true to replace: " + str(op))
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        doc["filepath"] = str(op)
    if p.get("detail") == "summary":
        return {"format": doc["format"], "format_version": FORMAT_VERSION, "kind": doc["kind"],
                "name": doc.get("name"), "layers": len(doc.get("layers", [])), "filepath": doc.get("filepath")}
    return doc


def _extract_document(p: dict) -> dict:
    if "document" in p:
        doc = p["document"]
    elif "json" in p:
        doc = c.read_json_text(p["json"])
    elif p.get("path") or p.get("filepath"):
        path = Path(p.get("path") or p.get("filepath"))
        if not path.is_file():
            raise ValueError("Material JSON file not found")
        doc = c.read_json_text(path.read_text(encoding="utf-8"))
    else:
        raise ValueError("Supply document, json or path")
    if not isinstance(doc, dict):
        raise ValueError("Material document must be a JSON object")
    return doc


def validate_document(doc: dict) -> dict:
    warnings, errors = [], []
    try:
        c.reject_unsafe(doc)
    except ValueError as exc:
        errors.append(str(exc))
    fmt = doc.get("format")
    version = str(doc.get("format_version", ""))
    if fmt != FORMAT_FAMILY:
        errors.append("Unsupported format: %r" % fmt)
    if version not in SUPPORTED_VERSIONS:
        errors.append("Unsupported format_version: %r (supported: %s)" % (version, ", ".join(sorted(SUPPORTED_VERSIONS))))
    kind = doc.get("kind")
    if kind not in ("template_plan", "captured_group"):
        errors.append("Unsupported document kind: %r" % kind)
    layers = doc.get("layers")
    if not isinstance(layers, list) or not layers:
        errors.append("layers must be a nonempty array")
    elif len(layers) > 200:
        errors.append("Too many layers (maximum 200)")
    else:
        names = []
        for i, row in enumerate(layers):
            if not isinstance(row, dict):
                errors.append("Layer %d must be an object" % i); continue
            if not isinstance(row.get("name"), str) or not row["name"]:
                errors.append("Layer %d has no name" % i)
            else:
                names.append(row["name"])
            if kind == "template_plan":
                for key in ("color", "roughness", "metalness"):
                    if key not in row:
                        errors.append("Layer %s lacks %s" % (row.get("name", i), key))
            if kind == "captured_group" and not isinstance(row.get("colors"), dict):
                errors.append("Layer %s lacks colors" % row.get("name", i))
            elif kind=="captured_group":
                try:
                    c.unit(row.get("opacity",1.0),"opacity")
                    for value in row["colors"].values():
                        c.rgb(value,"color") if isinstance(value,list) else c.unit(value,"value")
                except ValueError as exc:
                    errors.append(str(exc))
        if len(names) != len(set(names)):
            warnings.append("Duplicate layer names; first occurrence will be used")
    if kind == "template_plan":
        tid = doc.get("template_id")
        try:
            template = mat.get_template(tid)
            params = doc.get("parameters") or {}
            mat.resolve_params(template, params)
        except Exception as exc:
            errors.append(str(exc))
    if kind == "captured_group":
        for row in layers if isinstance(layers, list) else []:
            if isinstance(row, dict) and isinstance(row.get("mask"), dict) and row["mask"].get("mode") == "reconstructable":
                warnings.append({"layer": row.get("name"), "reason": "Unsupported mask effects are omitted"})
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "format": fmt, "format_version": version, "kind": kind,
            "layers": len(layers) if isinstance(layers, list) else 0,
            "compatible": not errors and version in SUPPORTED_VERSIONS}


def _reconstruct_group(server, p: dict, doc: dict) -> dict:
    import substance_painter.layerstack as ls
    from . import authoring as a
    from . import effects as fx
    stack = a._stack(p)
    name = p.get("name") or doc.get("name") + " imported"
    nodes = fx.layers(stack)
    if any(n.get_name() == name for n in nodes):
        raise ValueError("Choose a unique name for imported group: " + name)
    position = ls.InsertPosition.from_textureset_stack(stack)
    if p.get("parent_uid"):
        parent = a._lookup(nodes, p["parent_uid"])
        if not isinstance(parent, ls.GroupLayerNode):
            raise ValueError("parent_uid must be a group")
        position = ls.InsertPosition.inside_node(parent, ls.NodeStack.Substack)
    report = {"status": "preview", "created": [], "modified": [], "skipped": [], "warnings": [],
              "errors": [], "rollback_available": False, "checkpoint": None,
              "reconstruction": True, "exact_copy": False,
              "note": "Portable reconstruction of supported structure; painted pixels and unsupported nodes are not transferred."}
    if p.get("execute") is not True:
        return report
    channels = {ch.name: ch for ch in stack.all_channels()}
    base_ch = channels.get("BaseColor")
    group = None
    try:
        with ls.ScopedModification("MCP import material: " + name):
            group = ls.insert_group(position)
            group.set_name(name)
            report["created"].append({"kind": "group", "uid": str(group.uid()), "name": name})
            for row in reversed(doc.get("layers", [])):
                if not isinstance(row, dict):
                    continue
                try:
                    if doc.get("kind") == "template_plan":
                        layer_spec = row
                        fill = mat._create_layer(ls, group, stack, layer_spec, report)
                    else:
                        fill = ls.insert_fill(ls.InsertPosition.inside_node(group, ls.NodeStack.Substack))
                        fill.set_name(row["name"])
                        colors = row.get("colors") or {}
                        values = {}
                        if "BaseColor" in colors:
                            values["BaseColor"] = colors["BaseColor"]
                        if "Roughness" in colors or "SpecularRoughness" in colors:
                            values["SpecularRoughness"] = (colors.get("Roughness") or colors.get("SpecularRoughness"))
                        if "BaseMetalness" in colors:
                            values["BaseMetalness"] = colors["BaseMetalness"]
                        if "BaseMetalness" not in values and "Metalness" in colors:
                            values["BaseMetalness"] = colors["Metalness"]
                        active = {channels[k] for k in values if k in channels}
                        fill.active_channels = active
                        for k, v in values.items():
                            if k in channels:
                                if isinstance(v, list):
                                    fill.set_source(channels[k], ls.Color(*[float(x) for x in v[:3]]))
                                else:
                                    fill.set_source(channels[k], ls.Color(*([float(v)]*3)))
                        fill.set_visible(row.get("visible",True))
                        if base_ch in active and row.get("blend") in ls.BlendingMode.__members__:
                            fill.set_blending_mode(ls.BlendingMode.__members__[row["blend"]],base_ch)
                        for ch in active:
                            fill.set_opacity(float(row.get("opacity", 1.0)), ch)
                        report["created"].append({"kind": "fill_layer", "layer": row["name"], "uid": str(fill.uid())})
                        mask = row.get("mask") or {}
                        if isinstance(mask, dict) and mask.get("mode") == "smart_mask" and mask.get("resource"):
                            try:
                                fill.add_mask(ls.MaskBackground.Black)
                                nodes_sm = ls.insert_smart_mask(ls.InsertPosition.inside_node(fill, ls.NodeStack.Mask),
                                                                fx.resource({"resource": mask["resource"]}, "SMART_MASK"))
                                report["created"].append({"kind": "smart_mask", "layer": row["name"],
                                                          "uid": str(nodes_sm[0].uid()) if isinstance(nodes_sm, (list, tuple)) and nodes_sm else None})
                            except Exception as exc:
                                report["warnings"].append({"layer": row["name"], "reason": "mask skipped: %s" % exc})
                        elif isinstance(mask, dict) and mask.get("mode") not in (None, "none"):
                            report["skipped"].append({"layer": row["name"], "reason": "unsupported mask omitted"})
                except Exception as exc:
                    report["errors"].append({"layer": row.get("name"), "error": str(exc)})
                    break
            report["group_uid"] = str(group.uid()) if group is not None else None
    except Exception as exc:
        report["errors"].append({"stage": "group", "error": str(exc)})
        if group is not None:
            report["group_uid"] = str(group.uid())
    if report["errors"]:
        report["status"] = "partial" if report["created"] else "failed"
    else:
        report["status"] = "success"
    return report


def import_material_json(server, p: dict) -> dict:
    doc = _extract_document(p)
    validation = validate_document(doc)
    if not validation["valid"]:
        raise ValueError("Material JSON validation failed: " + "; ".join(validation["errors"]))
    if doc.get("kind") == "template_plan":
        tid = doc["template_id"]
        params = doc.get("parameters") or {}
        args = {"template": tid, "name": p.get("name") or doc.get("name") or mat.get_template(tid)["name"],
                "parameters": params, "components": doc.get("components"), "execute": p.get("execute") is True}
        if p.get("disable_components"):
            args["disable_components"] = p["disable_components"]
        for key in ("texture_set", "stack", "parent_uid", "components"):
            if key in p:
                args[key] = p[key]
        result = mat.build_material(server, args)
        result["source_format"] = FORMAT_VERSION
        result["compatibility"] = validation
        result["reconstruction"] = True
        result["exact_copy"] = False
        return result
    report = _reconstruct_group(server, p, doc)
    report["compatibility"] = validation
    for w in validation.get("warnings", []):
        if isinstance(w, dict):
            report["warnings"].append(w)
        else:
            report["warnings"].append({"reason": w})
    return report


def handle(action: str, p: dict, server) -> dict:
    if action == "create_material_variants":
        return create_variants(server, p)
    if action == "switch_material_variant":
        return switch_variant(server, p)
    if action == "export_material_json":
        return export_material_json(server, p)
    if action == "import_material_json":
        return import_material_json(server, p)
    if action == "validate_material_json":
        doc = _extract_document(p)
        result = validate_document(doc)
        if p.get("material_id"):
            try:
                mat.get_template(p["material_id"])
            except Exception as exc:
                result["valid"] = False
                result["compatible"] = False
                result["errors"].append(str(exc))
        return result
    raise ValueError("Unknown variant action: " + action)
