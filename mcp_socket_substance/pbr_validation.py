# -*- coding: utf-8 -*-
"""PBR validation over a project snapshot. Pure checks + lazy live collector."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import common as c
from . import masks as mask_mod

STANDARD_MAPS = ("AmbientOcclusion", "Curvature", "Position", "WorldSpaceNormal", "Thickness")
MASK_RESOURCE_HINTS = ("Dirt", "Edges", "Edge", "Paint", "Rust", "Dust", "Moss", "Water", "Stains", "Subtle", "Soft", "Gun", "Oxydation", "Surface", "Cavity", "Moisture", "Sand", "Ml")

def finding(code, severity, message, uid=None, layer_path=None, channel=None, evidence=None,
            recommendation=None, certainty="confirmed"):
    return {"code": code, "severity": severity, "message": message, "uid": uid,
            "layer_path": layer_path or [], "channel": channel, "evidence": evidence or {},
            "recommendation": recommendation, "certainty": certainty}

def _iter_nodes(stack_snapshot):
    nodes = stack_snapshot.get("nodes", [])
    if nodes and isinstance(nodes[0], dict) and "children" in nodes[0]:
        def walk(items, path, depth=0):
            for n in items:
                p = path + [n.get("name", "?")]
                yield n, p, depth
                yield from walk(n.get("children", []), p, depth + 1)
        return list(walk(nodes, []))
    # flat snapshot from inspection.snapshot
    rows = []
    by_uid = {str(n.get("uid")): n for n in nodes}
    cache = {}
    def path_of(uid, seen=None):
        seen = seen or set()
        if uid in cache:
            return cache[uid]
        if uid in seen or uid not in by_uid:
            return []
        seen.add(uid)
        n = by_uid[uid]
        parent = n.get("container") or n.get("parent_uid") or n.get("parent")
        p = path_of(str(parent), seen) if parent else []
        res = p + [n.get("name", "?")]
        cache[uid] = res
        return res
    for n in nodes:
        rows.append((n, path_of(str(n.get("uid"))), 0))
    return rows

def validate_snapshot(snapshot: dict, p: Optional[dict] = None) -> dict:
    p = p or {}
    findings: List[dict] = []
    texture_sets = snapshot.get("texture_sets") or []
    if not texture_sets:
        findings.append(finding("NO_PROJECT_DATA", "INFO", "No texture sets in snapshot; nothing to validate.",
                                recommendation="Open a Painter project before validating."))
    for ts in texture_sets:
        ts_name = ts.get("name", "")
        maps = ts.get("mesh_maps") or {}
        for stack in ts.get("stacks", []):
            sname = stack.get("name", "")
            channels = stack.get("channels") or []
            channel_names = [ch.get("name") if isinstance(ch, dict) else ch for ch in channels]
            nodes = _iter_nodes(stack)
            used_channels = set()
            for node, path, depth in nodes:
                uid = str(node.get("uid", "")) if node.get("uid") is not None else None
                ntype = node.get("type") or node.get("node_type") or ""
                name = node.get("name", "?")
                visible = node.get("visible", True)
                if "Group" in str(ntype):
                    children = node.get("children")
                    if children is not None and not children:
                        findings.append(finding("EMPTY_GROUP", "WARNING", "Group layer is empty: " + name, uid, path,
                                                recommendation="Remove or populate the empty group."))
                active = node.get("active_channels") or node.get("active") or []
                if isinstance(active, list) and active:
                    used_channels.update(str(x) for x in active)
                elif node.get("channels") and isinstance(node.get("channels"), dict):
                    used_channels.update(node["channels"])
                # opacity / visibility
                controls = node.get("controls") or {}
                if isinstance(controls, dict):
                    for ch, vals in controls.items():
                        if isinstance(vals, (list, tuple)) and len(vals) >= 2 and vals[1] == 0:
                            findings.append(finding("ZERO_OPACITY", "WARNING", "Layer/channel opacity is zero.",
                                                    uid, path, ch, {"opacity": 0},
                                                    "Set opacity > 0 or hide/remove the layer."))
                if visible is False and "Layer" in str(ntype):
                    findings.append(finding("HIDDEN_LAYER", "INFO", "Layer is hidden: " + name, uid, path,
                                            recommendation="Hide only when intentional; hidden layers still cost project size."))
                for fx_key in ("effects", "mask_effects"):
                    for fx in node.get(fx_key) or []:
                        if fx.get("visible") is False:
                            findings.append(finding("DISABLED_EFFECT", "INFO", "Effect is disabled: %s" % fx.get("name"),
                                                    str(fx.get("uid")), path, evidence={"effect": fx.get("name")},
                                                    recommendation="Remove unused disabled effects."))
                        blending = fx.get("blending") or {}
                        if isinstance(blending, dict):
                            for ch, info in blending.items():
                                if isinstance(info, dict) and info.get("opacity") == 0:
                                    findings.append(finding("DISABLED_EFFECT", "WARNING", "Effect opacity is zero: %s" % fx.get("name"),
                                                            str(fx.get("uid")), path, ch, {"opacity": 0},
                                                            "Enable effect or remove it."))
                # colors and parameters
                def check_colors(colors):
                    for ch, rgb in (colors or {}).items():
                        if isinstance(rgb, (list, tuple)):
                            bad = [x for x in rgb if not isinstance(x, (int, float)) or x < 0 or x > 1]
                            if bad:
                                findings.append(finding("CHANNEL_VALUE_RANGE", "ERROR", "Channel value outside [0,1].",
                                                        uid, path, ch, {"value": rgb},
                                                        "Clamp values to 0..1."))
                check_colors(node.get("colors"))
                for src in (node.get("channels") or {}).values() if isinstance(node.get("channels"), dict) else []:
                    if isinstance(src, dict):
                        check_colors(src.get("colors"))
                proc = node.get("procedural") or {}
                for key in (node.get("parameters") or {}):
                    pass
                # find metallic/roughness/height from node fields/colors/procedural
                def channel_value(ch_name):
                    colors = node.get("colors") or {}
                    if ch_name in colors:
                        v = colors[ch_name]
                        if isinstance(v, list):
                            return [float(x) for x in v if isinstance(x, (int, float))]
                        if isinstance(v, (int, float)):
                            return [float(v)]
                    chans = node.get("channels") or {}
                    if ch_name in chans and isinstance(chans[ch_name], dict):
                        v = chans[ch_name].get("value")
                        if isinstance(v, (int, float)):
                            return [float(v)]
                    val = node.get(ch_name)
                    if isinstance(val, (int, float)):
                        return [float(val)]
                    return []
                rough = channel_value("SpecularRoughness") or channel_value("Roughness")
                metal = channel_value("BaseMetalness") or channel_value("Metalness")
                for r in rough:
                    if r < 0.02 or r > 0.98:
                        findings.append(finding("EXTREME_ROUGHNESS", "WARNING", "Extreme roughness value (%.3f)." % r,
                                                uid, path, "Roughness", {"roughness": r},
                                                "Check whether the extreme belongs to a targeted material region.", "heuristic"))
                for m in metal:
                    if m > 0.95 and rough and min(rough) > 0.85:
                        findings.append(finding("SUSPICIOUS_METALLIC", "WARNING",
                                                "High metalness combined with very high roughness.",
                                                uid, path, "Metallic", {"metallic": m, "roughness": rough},
                                                "Confirm this is intentional oxidized metal rather than a channel mistake.", "heuristic"))
                for hkey in ("Height", "height"):
                    val = node.get(hkey)
                    if isinstance(val, (int, float)) and abs(val) > 1.0:
                        findings.append(finding("EXCESSIVE_HEIGHT", "WARNING", "Height/intensity value exceeds typical range.",
                                                uid, path, "Height", {"value": val},
                                                "Reduce height intensity or verify the value is not in raw units.", "heuristic"))
                # effects requiring mesh maps
                fx_names = " ".join(str(x.get("name", "")).lower() for k in ("effects", "mask_effects") for x in node.get(k) or [])
                if fx_names:
                    for required in ("AmbientOcclusion", "Curvature", "Thickness", "WorldSpaceNormal", "Position"):
                        if maps and required in maps and maps[required] is None:
                            token = required.lower().replace("ambientocclusion", "ao").replace("curvature", "curvature")
                            need = ("dirt" in fx_names or "ao" in fx_names or "occlusion" in fx_names) if required == "AmbientOcclusion" else \
                                   ("edge" in fx_names or "curvature" in fx_names) if required == "Curvature" else \
                                   ("thickness" in fx_names or "dirt" in fx_names) if required == "Thickness" else \
                                   ("normal" in fx_names or "streak" in fx_names or "drip" in fx_names or "dust" in fx_names) if required == "WorldSpaceNormal" else \
                                   ("position" in fx_names or "gradient" in fx_names or "top" in fx_names)
                            if need:
                                findings.append(finding("MISSING_MESH_MAP", "WARNING",
                                                        "Baked mesh map %s is missing for a mask that likely uses it." % required,
                                                        uid, path, required, {"map": required, "effects": fx_names},
                                                        "Bake mesh maps before building dependent masks.", "heuristic"))
            # stack-level checks
            for ch in channel_names:
                if ch and ch not in used_channels and channel_names:
                    findings.append(finding("UNUSED_CHANNEL", "INFO", "Channel is not used by any fill layer: %s" % ch,
                                            None, [ts_name, sname], ch, {"used": sorted(used_channels)},
                                            "Disable unused channels or add the intended source."))
            for r in stack.get("references", {}).get("unresolved", []) if isinstance(stack.get("references"), dict) else []:
                findings.append(finding("UNRESOLVED_ANCHOR", "ERROR", "Unresolved anchor point reference.",
                                        str(r), [ts_name, sname], recommendation="Inspect anchor_dependencies and relink or remove link."))
            refs = stack.get("references") or {}
            anchors = refs.get("anchors") or []
            names = [a.get("name") for a in anchors if isinstance(a, dict) and a.get("name")]
            for dup in sorted({n for n in names if names.count(n) > 1}):
                findings.append(finding("DUPLICATE_ANCHOR_NAME", "WARNING", "Duplicate anchor point name: " + dup,
                                        None, [ts_name, sname], None, {"name": dup},
                                        "Rename anchors to keep references unambiguous.", "heuristic"))
            for url in (stack.get("unverified_resources") or []):
                findings.append(finding("UNVERIFIED_RESOURCE", "WARNING", "Resource reference could not be verified on shelf.",
                                        None, [ts_name, sname], None, {"resource": url},
                                        "Check that the resource version is installed.", "heuristic"))
            for dup_list in (stack.get("duplicate_sources") or []):
                if len(dup_list) > 1:
                    findings.append(finding("DUPLICATE_SOURCE", "INFO", "Several nodes use the same source.",
                                            None, [ts_name, sname], None, {"uids": dup_list},
                                            "Check whether the duplication is intentional."))
        res = ts.get("resolution")
        if isinstance(res, (list, tuple)) and len(res) == 2:
            for v in res:
                if v and (v & (v - 1)) != 0:
                    findings.append(finding("NON_POWER_OF_TWO_RESOLUTION", "WARNING", "Texture set resolution is not a power of two.",
                                            None, [ts_name], None, {"resolution": res},
                                            "Use a power-of-two resolution for predictable baking/export.", "heuristic"))
            if res[0] and res[0] < 512:
                findings.append(finding("LOW_RESOLUTION", "INFO", "Texture set resolution is below 512px.",
                                        None, [ts_name], None, {"resolution": res},
                                        "Increase resolution when detail matters."))
        missing_maps = [k for k, v in (maps or {}).items() if v is None]
        if missing_maps:
            findings.append(finding("MISSING_MESH_MAPS", "INFO", "Some mesh maps are not baked: " + ", ".join(missing_maps),
                                    None, [ts_name], None, {"missing": missing_maps},
                                    "Bake only the maps needed by your masks."))
    export_cfg = snapshot.get("export") or {}
    if export_cfg.get("incompatible"):
        findings.append(finding("EXPORT_SETTINGS", "WARNING", "Export settings look inconsistent with project channels.",
                                recommendation="Review export preset and enabled channels.", evidence=export_cfg, certainty="heuristic"))
    counts = {k: sum(1 for f in findings if f["severity"] == k) for k in ("ERROR", "WARNING", "INFO")}
    detail = c.detail_level(p)
    ordered = sorted(findings, key=lambda f: {"ERROR": 0, "WARNING": 1, "INFO": 2}[f["severity"]])
    page = c.page(ordered, p, default_limit=50)
    result = {"status": "success", "counts": counts, "valid": counts["ERROR"] == 0,
              "total": page["total"], "offset": page["offset"], "limit": page["limit"],
              "has_more": page["has_more"], "findings": page["items"],
              "note": "Confirmed findings are deterministic checks; heuristic findings are warnings, not automatic artistic verdicts. No fixes are applied."}
    if detail == "summary":
        result["findings"] = [{"code": f["code"], "severity": f["severity"], "message": f["message"]} for f in page["items"][:20]]
        result["has_more"] = page["total"] > 20
    return result

def live_snapshot(server, p: Optional[dict] = None) -> dict:
    from . import authoring as a
    from . import effects as fx
    from . import inspection as insp
    p = p or {}
    if not server._project_is_open():
        return {"project_open": False, "texture_sets": []}
    out = {"project_open": True, "texture_sets": [], "export": {}}
    try:
        presets = server._sp().export.list_predefined_export_presets()
        out["export"]["preset_count"] = len(presets)
    except Exception:
        pass
    for ts in server._sets(p):
        maps = server._maps({"texture_set": ts.name()}).get(ts.name(), {})
        res = ts.get_resolution()
        ts_row = {"name": ts.name(), "resolution": [res.width, res.height], "mesh_maps": maps, "stacks": []}
        for stack in ts.all_stacks():
            snap = insp.snapshot(stack)
            nodes = []
            for uid, info in snap.items():
                row = dict(info)
                row["uid"] = uid
                row["type"] = info.get("type")
                row["name"] = info.get("name")
                row["visible"] = info.get("visible")
                row["effects"] = []
                row["mask_effects"] = []
                # hierarchy from live nodes
                row["children"] = []
                nodes.append(row)
            live_nodes = {str(n.uid()): n for n in fx.layers(stack)}
            for uid, row in [(r["uid"], r) for r in nodes]:
                node = live_nodes.get(uid)
                if node is None:
                    continue
                row["effects"] = [{"uid": str(e.uid()), "name": e.get_name(), "type": type(e).__name__,
                                   "visible": e.is_visible()} for e in node.content_effects()]
                row["mask_effects"] = [{"uid": str(e.uid()), "name": e.get_name(), "type": type(e).__name__,
                                        "visible": e.is_visible()} for e in (node.mask_effects() if node.has_mask() else [])]
                colors = {}
                for ch in list(getattr(node, "active_channels", []) or []):
                    src = fx.attempt(lambda ch=ch: node.get_source(ch))
                    if src is not None and hasattr(src, "get_color"):
                        colors[ch.name] = list(src.get_color().value)
                row["colors"] = colors
                if not row.get("active"):
                    row["active"] = sorted(ch.name for ch in getattr(node, "active_channels", []) or [])
            by_id = {r["uid"]:r for r in nodes}
            def expand(n):
                row = by_id[str(n.uid())]
                if hasattr(n, "sub_layers"):
                    row["children"] = [expand(x) for x in n.sub_layers()]
                for effect in row["effects"] + row["mask_effects"]:
                    data = by_id[effect["uid"]]
                    effect.update(data)
                    for key, value in data.get("procedural", {}).items():
                        row.setdefault("procedural", {})[effect["uid"] + "/" + key] = value
                return row
            import substance_painter.layerstack as ls
            nodes = [expand(n) for n in ls.get_root_layer_nodes(stack)]
            refs, resources = insp.references(stack)
            stack_row = {"name": stack.name(), "channels": [{"name": ch.name} for ch in stack.all_channels()],
                         "nodes": nodes, "references": refs,
                         "unverified_resources": [], "duplicate_sources": []}
            # duplicate resource usage
            by_url = {}
            for url, uids in resources.items():
                if len(uids) > 1:
                    stack_row["duplicate_sources"].append(uids)
                try:
                    import substance_painter.resource as r
                    if not r.Resource.retrieve(r.ResourceID.from_url(url)):
                        stack_row["unverified_resources"].append(url)
                except Exception:
                    stack_row["unverified_resources"].append(url)
            ts_row["stacks"].append(stack_row)
        out["texture_sets"].append(ts_row)
    return out

def handle(action: str, p: dict, server) -> dict:
    if action == "validate_pbr":
        snapshot = p.get("snapshot")
        if snapshot is None:
            snapshot = live_snapshot(server, p)
            if not snapshot.get("project_open"):
                raise ValueError("Open a Painter project first or provide a snapshot object")
        elif not isinstance(snapshot, dict):
            raise ValueError("snapshot must be an object")
        return validate_snapshot(snapshot, p)
    raise ValueError("Unknown validation action: " + action)
