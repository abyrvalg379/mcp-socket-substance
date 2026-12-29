# -*- coding: utf-8 -*-
"""SBSAR resource intelligence and presets. Painter imports are lazy inside handlers."""
from __future__ import annotations

import json
from pathlib import Path

from . import cache, common as c

_PRESETS = {}
_SCHEMA = "mcp-socket-substance/sbsar-preset/1.0"


def _catalog_resources(server, query="", resource_type=None, shelf=None, offset=0, limit=50):
    import substance_painter.resource as r
    rows = []
    shelves = r.Shelves.all()
    for sh in shelves:
        if shelf and sh.name() != shelf:
            continue
        try:
            items = sh.resources(query or "")
        except Exception:
            continue
        for item in items:
            try:
                rid = item.identifier()
                typ = item.type().name
                if resource_type and typ != resource_type:
                    continue
                u = item.usages() if hasattr(item, "usages") else []
                rows.append({"name": rid.name, "url": rid.url(), "shelf": sh.name(), "type": typ,
                             "usages": [x.name if hasattr(x, "name") else str(x) for x in u],
                             "available": True})
            except Exception:
                continue
    rows.sort(key=lambda x: (x["shelf"], x["name"]))
    total = len(rows)
    return rows[offset:offset + limit], total


def inspect(p, server):
    res_name = p.get("resource")
    shelf_name = p.get("shelf", "starter_assets")
    result = {"status": "success", "resource": res_name, "shelf": shelf_name,
              "metadata_source": "live Painter resource API when a project/session is available",
              "exact_metadata": False, "requires_live_test": True, "parameters": {},
              "warnings": []}
    if res_name:
        try:
            import substance_painter.resource as r
            items = [i for s in r.Shelves.all() if s.name() == shelf_name for i in s.resources("")
                     if i.identifier().name == res_name]
            if len(items) != 1:
                raise ValueError("Expected one resource ID in shelf %s; found %d" % (shelf_name, len(items)))
            item = items[0]
            rid = item.identifier()
            result.update({"exists": True, "resource_id": rid.url(), "name": rid.name,
                           "resource_type": item.type().name,
                           "usages": [x.name for x in item.usages()] if hasattr(item, "usages") else [],
                           "resource_location": str(rid.location()) if hasattr(rid, "location") else None})
        except Exception as exc:
            result.update({"exists": False, "error": str(exc), "warnings": ["Resource not found or API unavailable"]})
    # Inspect live source parameters if a layer/effect is supplied.
    if p.get("uid"):
        try:
            from . import authoring as a
            from . import effects as fx
            stack = a._stack(p)
            node = fx.find(stack, p)
            src = fx.source(node, stack, p)
            if src is not None and hasattr(src, "get_parameters"):
                params = fx.props(src.get_parameters()) or {}
                result["parameters"] = {k: {"value": v, "type": type(v).__name__} for k, v in params.items()}
                result["metadata_source"] = "live source.get_parameters()"
                result["exact_metadata"] = True
                result["parameter_metadata_note"] = "Current values and types are confirmed; ranges/enums are reported only if exposed by the API and are not invented."
            else:
                result["warnings"].append("Selected node/source has no get_parameters()")
        except Exception as exc:
            result["warnings"].append("Live source inspection failed: " + str(exc))
    if not res_name and not p.get("uid"):
        raise ValueError("Supply resource or uid (+ effect_uid for an effect)")
    if p.get("detail") == "summary" and result.get("parameters"):
        result["parameters"] = {k: v["value"] for k, v in list(result["parameters"].items())[:12]}
    return result


def set_parameters(p, server):
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as ls
    stack = a._stack(p)
    node = fx.find(stack, p)
    src = fx.source(node, stack, p)
    params = p.get("parameters")
    if not isinstance(params, dict) or not params:
        raise ValueError("parameters object is required")
    current = src.get_parameters() if hasattr(src, "get_parameters") else None
    if not isinstance(current, dict):
        raise ValueError("Selected source has no editable parameters")
    unknown = sorted(set(params) - set(current))
    if unknown:
        raise ValueError("Unknown SBSAR parameters: " + ", ".join(unknown))
    bad = []
    for key, val in params.items():
        expected = current[key]
        if isinstance(expected, bool):
            if type(val) is not bool: bad.append(key)
        elif isinstance(expected, int):
            if type(val) is not int or type(val) is bool: bad.append(key)
        elif isinstance(expected, float):
            if type(val) not in (int, float) or type(val) is bool: bad.append(key)
        elif isinstance(expected, str):
            if not isinstance(val, str): bad.append(key)
        else:
            if type(val) is not type(expected): bad.append(key)
    if bad:
        raise ValueError("Invalid value types for: " + ", ".join(bad))
    previous = {k: current[k] for k in params}
    report = {"status": "preview", "operation_id": None, "created": [], "modified": [], "skipped": [],
              "warnings": [], "errors": [], "checkpoint": None, "rollback_available": False,
              "restore_errors": [], "elapsed_ms": 0, "previous": previous, "proposed": dict(params),
              "source": "live get_parameters()", "exact_metadata": True}
    if p.get("execute") is not True:
        return report
    with ls.ScopedModification("MCP SBSAR parameters"):
        try:
            src.set_parameters({k: (float(v) if isinstance(current[k], float) and isinstance(v, int) else v)
                                for k, v in params.items()})
        except Exception as exc:
            report["errors"].append({"error": str(exc)})
            report.update(status="failed", rollback_available=False)
            try:
                src.set_parameters(previous)
                report["warnings"].append("Previous values were restored after a failed set_parameters call.")
                report["restore_errors"] = []
            except Exception as restore_exc:
                report["restore_errors"].append(str(restore_exc))
            return report
    after = src.get_parameters()
    applied = {k: after[k] for k in params if k in after}
    report.update(status="success", applied=applied)
    report["modified"].append({"uid": str(node.uid()), "field": "parameters", "parameters": sorted(applied)})
    return report


def manage_presets(p, server=None):
    op = p.get("action", "list")
    if op == "list":
        return {"status": "success", "presets": sorted(_PRESETS), "total": len(_PRESETS)}
    if op == "save":
        name = p.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name is required")
        if not isinstance(p.get("parameters"), dict):
            raise ValueError("parameters object is required")
        _PRESETS[name] = {"name": name, "resource": p.get("resource"), "shelf": p.get("shelf", "starter_assets"),
                          "parameters": dict(p["parameters"])}
        return {"status": "success", "saved": name, "total": len(_PRESETS)}
    if op == "delete":
        name = p.get("name")
        return {"status": "success", "deleted": _PRESETS.pop(name, None) is not None, "name": name}
    if op == "compare":
        a, b = p.get("a"), p.get("b")
        if a not in _PRESETS or b not in _PRESETS:
            raise ValueError("Both preset names must exist")
        pa, pb = _PRESETS[a]["parameters"], _PRESETS[b]["parameters"]
        diffs = {k: {"a": pa.get(k), "b": pb.get(k)} for k in sorted(set(pa) | set(pb)) if pa.get(k) != pb.get(k)}
        return {"status": "success", "a": a, "b": b, "differences": diffs, "identical": not diffs}
    if op == "export":
        path = p.get("path")
        if not path or not Path(path).is_absolute():
            raise ValueError("Use an absolute path")
        fp = Path(path)
        if fp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Preset file exists; pass overwrite=true")
        fp.parent.mkdir(parents=True, exist_ok=True)
        names = [p["name"]] if p.get("name") else sorted(_PRESETS)
        doc = {"format": _SCHEMA, "format_version": "1.0",
               "presets": [dict(_PRESETS[n], name=n) for n in names if n in _PRESETS]}
        fp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"status": "success", "filepath": str(fp), "count": len(doc["presets"])}
    if op == "import":
        path = p.get("path")
        if not path or not Path(path).is_file():
            raise ValueError("Preset import path is required")
        doc = c.read_json_text(Path(path).read_text(encoding="utf-8"))
        if doc.get("format") != _SCHEMA:
            raise ValueError("Unsupported SBSAR preset format")
        count = 0
        for row in doc.get("presets", []):
            if isinstance(row, dict) and isinstance(row.get("name"), str) and isinstance(row.get("parameters"), dict):
                _PRESETS[row["name"]] = row; count += 1
        return {"status": "success", "imported": count, "total": len(_PRESETS)}
    raise ValueError("Unknown SBSAR preset action: " + op)


def handle(action, p, server):
    if action == "inspect_sbsar":
        return inspect(p, server)
    if action == "set_sbsar_parameters":
        return set_parameters(p, server)
    if action == "manage_sbsar_presets":
        return manage_presets(p, server)
    raise ValueError("Unknown SBSAR action: " + action)
