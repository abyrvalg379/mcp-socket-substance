# -*- coding: utf-8 -*-
"""Geometry/region selection model. Pure matching + lazy live adapter."""
from __future__ import annotations

import fnmatch
import json
from pathlib import Path

from . import common as c

_REGIONS = {}
_SCHEMA = "mcp-socket-substance/regions/1.0"


def _patterns(value, name):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        raise ValueError("%s must be an array of nonempty strings" % name)
    return list(value)


def _match_any(patterns, names):
    matched, unmatched = [], []
    for pat in patterns:
        hits = sorted(n for n in names if fnmatch.fnmatchcase(n, pat))
        if hits:
            matched.extend(hits)
        else:
            unmatched.append(pat)
    return sorted(set(matched)), unmatched


def resolve(spec: dict, available: dict) -> dict:
    """Resolve a declarative region against available meshes/UDIMs.

    ``selection_mode`` union/intersection controls how include_meshes and udims
    constrain each other. ``operation`` supports UNION / INTERSECTION / SUBTRACT
    when ``regions`` lists named sub-regions.
    """
    if not isinstance(spec, dict):
        raise ValueError("Region spec must be an object")
    if not isinstance(available, dict):
        raise ValueError("available must be an object with meshes and udims")
    meshes = sorted(set(available.get("meshes") or []))
    udims = sorted(set(int(x) for x in (available.get("udims") or [])))
    mode = str(spec.get("selection_mode", "intersection")).lower()
    if mode not in ("intersection", "union"):
        raise ValueError("selection_mode must be intersection or union")
    include = _patterns(spec.get("include_meshes"), "include_meshes")
    exclude = _patterns(spec.get("exclude_meshes"), "exclude_meshes")
    req_udims = spec.get("udims")
    if req_udims is not None:
        if not isinstance(req_udims, list) or not all(type(x) is int for x in req_udims):
            raise ValueError("udims must be an array of integers")
        req_udims = sorted(set(req_udims))
    warnings, unmatched_meshes, unmatched_udims = [], [], []
    if include:
        inc_meshes, unmatched_meshes = _match_any(include, meshes)
    else:
        inc_meshes = list(meshes)
    if exclude:
        exc_meshes, unmatched_exc = _match_any(exclude, meshes)
        if unmatched_exc:
            warnings.append({"unmatched_exclude_meshes": unmatched_exc})
        inc_meshes = [m for m in inc_meshes if m not in set(exc_meshes)]
    matched_udims = []
    if udims:
        if req_udims is not None:
            missing = sorted(set(req_udims) - set(udims))
            if missing:
                unmatched_udims = missing
                warnings.append({"missing_udims": missing})
            matched_udims = sorted(set(req_udims) & set(udims))
    elif req_udims:
        unmatched_udims = req_udims
        warnings.append({"no_udims_available": req_udims})
    # In union mode meshes and udims are independent selections; intersection
    # keeps both constraints. The live Geometry Mask itself cannot express both
    # at once, which the apply adapter reports explicitly.
    if req_udims is not None and not include and not exclude:
        inc_meshes = []
    matched_udims = [u for u in matched_udims if (u in udims)]
    if spec.get("invert") is True:
        if include or exclude:
            inc_meshes = sorted(set(meshes) - set(inc_meshes))
        if req_udims is not None:
            matched_udims = sorted(set(udims) - set(matched_udims))
        if not include and not exclude and req_udims is None:
            inc_meshes = []
    op = str(spec.get("operation", "UNION")).upper()
    if op not in ("UNION", "INTERSECTION", "SUBTRACT", "INVERT", "REPLACE"):
        raise ValueError("Unsupported region operation: " + op)
    if "regions" in spec:
        sub = spec["regions"]
        if not isinstance(sub, list) or not sub:
            raise ValueError("regions must be a nonempty array of region specs")
        resolved = [resolve(x, available) for x in sub]
        base_m = set(resolved[0]["matched_meshes"])
        base_u = set(resolved[0]["matched_udims"])
        for item in resolved[1:]:
            if op == "REPLACE":
                base_m=set(item["matched_meshes"]); base_u=set(item["matched_udims"])
            elif op == "UNION":
                base_m |= set(item["matched_meshes"]); base_u |= set(item["matched_udims"])
            elif op == "INTERSECTION":
                base_m &= set(item["matched_meshes"]); base_u &= set(item["matched_udims"])
            elif op == "SUBTRACT":
                base_m -= set(item["matched_meshes"]); base_u -= set(item["matched_udims"])
        if op == "INVERT":
            base_m = set(meshes) - base_m; base_u = set(udims) - base_u
        inc_meshes, matched_udims = sorted(base_m), sorted(base_u)
    return {
        "name": spec.get("name") or "unnamed",
        "texture_set": spec.get("texture_set"),
        "available_meshes": meshes, "available_udims": udims,
        "matched_meshes": sorted(set(inc_meshes)),
        "matched_udims": sorted(set(matched_udims)),
        "unmatched_include_meshes": unmatched_meshes,
        "unmatched_udims": unmatched_udims,
        "excluded_patterns": exclude,
        "selection_mode": mode, "operation": op,
        "empty": not inc_meshes and not matched_udims,
        "warnings": warnings,
        "combined_constraints": bool(inc_meshes and matched_udims),
    }


def check_target(spec,name):
    c._check_depth(spec)
    if not isinstance(spec,dict) or spec.get("texture_set",name)!=name:
        raise ValueError("Region must match the target texture set")
    allowed={"name","description","texture_set","include_meshes","exclude_meshes","udims","selection_mode","invert","operation","regions"}
    if set(spec)-allowed or not any(spec.get(k) for k in ("include_meshes","exclude_meshes","udims","regions")):
        raise ValueError("Supply supported mesh or tile selectors")
    if "udims" in spec and (spec.get("include_meshes") or spec.get("exclude_meshes") or not spec["udims"]):
        raise ValueError("Choose either meshes or nonempty UDIMs")
    for child in spec.get("regions",[]):
        check_target(child,name)


def _live_available(server, p):
    from . import authoring as a
    stack = a._stack(p)
    ts = stack.material()
    meshes = sorted(list(ts.all_mesh_names()))
    udims = sorted(1001 + int(t.u) + 10 * int(t.v) for t in ts.all_uv_tiles())
    return stack, ts, {"meshes": meshes, "udims": udims}


def _region_spec(p):
    spec = p.get("region")
    if isinstance(spec, str):
        if spec not in _REGIONS:
            raise ValueError("Unknown saved region: " + spec)
        return _REGIONS[spec]
    if isinstance(spec, dict):
        return spec
    if any(k in p for k in ("include_meshes", "exclude_meshes", "udims", "regions")):
        return {k: p[k] for k in ("name", "texture_set", "include_meshes", "exclude_meshes", "udims",
                                  "selection_mode", "invert", "operation", "regions") if k in p}
    raise ValueError("Supply region spec object or saved region name")


def handle(action, p, server):
    if action == "inspect_geometry_regions":
        available_spec = p.get("available")
        if isinstance(available_spec, dict):
            meshes = sorted(available_spec.get("meshes") or [])
            udims = sorted(available_spec.get("udims") or [])
            scope = "supplied"
        else:
            _, ts, avail = _live_available(server, p)
            meshes, udims = avail["meshes"], avail["udims"]
            scope = ts.name()
        presets = []
        rp = c.PACKAGE_DIR / "region_presets.json"
        if rp.is_file():
            data = json.loads(rp.read_text(encoding="utf-8"))
            for row in data.get("regions", []):
                presets.append({"name": row.get("name"), "description": row.get("description"),
                                "spec": row})
        return {"status": "success", "scope": scope, "texture_set": scope,
                "meshes": meshes, "mesh_count": len(meshes),
                "udims": udims, "udim_count": len(udims),
                "saved_regions": sorted(_REGIONS),
                "presets": presets[:c.page(presets, p)["limit"]]}
    if action == "resolve_region":
        spec = _region_spec(p)
        available = p.get("available")
        if not isinstance(available, dict):
            _, _, available = _live_available(server, p)
        res = resolve(spec, available)
        res["status"] = "success"
        return res
    if action == "manage_regions":
        op = p.get("action", "list")
        if op == "list":
            rows = [{"name": k, "spec": v} for k, v in sorted(_REGIONS.items())]
            if p.get("query"):
                q = p["query"].casefold()
                rows = [r for r in rows if q in r["name"].casefold()]
            page = c.page(rows, p, default_limit=50)
            return {"status": "success", "items": page["items"], "total": page["total"],
                    "offset": page["offset"], "limit": page["limit"], "has_more": page["has_more"]}
        if op == "save":
            spec = _region_spec(p)
            name = p.get("region_name") or spec.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("region_name is required")
            spec = dict(spec, name=name)
            _REGIONS[name] = spec
            return {"status": "success", "saved": name, "total": len(_REGIONS), "spec": spec}
        if op == "delete":
            name = p.get("region_name") or p.get("name")
            existed = _REGIONS.pop(name, None) is not None
            return {"status": "success", "deleted": bool(existed), "name": name}
        if op == "export":
            path = p.get("path")
            if not path or not Path(path).is_absolute():
                raise ValueError("Use an absolute path for region export")
            fp = Path(path)
            if fp.exists() and p.get("overwrite") is not True:
                raise FileExistsError("Region file exists; use overwrite=true")
            names = [p["region_name"]] if p.get("region_name") else sorted(_REGIONS)
            doc = {"format": _SCHEMA, "format_version": "1.0",
                   "regions": [dict(_REGIONS[n], name=n) for n in names if n in _REGIONS]}
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"status": "success", "filepath": str(fp), "count": len(doc["regions"])}
        if op == "import":
            path = p.get("path")
            if not path or not Path(path).is_file():
                raise ValueError("Region import path is required")
            doc = c.read_json_text(Path(path).read_text(encoding="utf-8"))
            if doc.get("format") != _SCHEMA:
                raise ValueError("Unsupported region format")
            count = 0
            for row in doc.get("regions", []):
                if isinstance(row, dict) and isinstance(row.get("name"), str):
                    _REGIONS[row["name"]] = row
                    count += 1
            return {"status": "success", "imported": count, "total": len(_REGIONS)}
        raise ValueError("Unknown regions action: " + op)
    if action == "apply_region_mask":
        stack, ts, available = _live_available(server, p)
        spec = _region_spec(p)
        check_target(spec,ts.name())
        res = resolve(spec, available)
        if res["empty"]:
            raise ValueError("Region resolved to an empty selection; project was not modified")
        if p.get("execute") is not True:
            return {"status": "preview", "region": res, "target_uid": p.get("uid"),
                    "note": "Use execute=true to assign the geometry mask to an existing layer."}
        from . import authoring as a
        from . import effects as fx
        import substance_painter.layerstack as ls
        node = a._lookup(fx.layers(stack), p["uid"])
        meshes, udims = res["matched_meshes"], res["matched_udims"]
        if meshes and udims:
            raise ValueError("Painter Geometry Mask accepts meshes or UV tiles, not both; apply separate masks or split the region")
        with ls.ScopedModification("MCP region mask: " + str(res["name"])):
            if meshes:
                node.set_geometry_mask(ls.GeometryMaskMeshParams(True, meshes))
                mode = "Mesh"
            elif udims:
                tiles = {1001 + int(t.u) + 10 * int(t.v): t for t in ts.all_uv_tiles()}
                node.set_geometry_mask(ls.GeometryMaskUVTilesParams(True, [tiles[u] for u in udims if u in tiles]))
                mode = "UVTiles"
            else:
                raise ValueError("Region resolved to empty geometry selection")
        return {"status": "success", "uid": str(node.uid()), "mode": mode, "region": res,
                "created": [], "modified": [{"uid": str(node.uid()), "field": "geometry_mask"}],
                "skipped": [], "warnings": res["warnings"], "errors": [], "checkpoint": None,
                "rollback_available": False}
    raise ValueError("Unknown region action: " + action)
