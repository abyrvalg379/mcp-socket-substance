# -*- coding: utf-8 -*-
"""Project cost/resource analysis over a snapshot. Heuristic only, never GPU/VRAM measurement."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List

from . import common as c

EXPENSIVE = ("blur_slope", "blur_directional", "kuwahara", "highpass", "warp", "bevel", "anisotropic", "hq", "blur")


def _walk(nodes, depth=0, path=None):
    path = path or []
    for n in nodes or []:
        p = path + [n.get("name", "?")]
        yield n, p, depth
        yield from _walk(n.get("children") or [], depth + 1, p)


def analyze_snapshot(snapshot: dict, p: dict = None) -> dict:
    p = p or {}
    detail = c.detail_level(p)
    ts_reports, totals = [], {"layers": 0, "groups": 0, "effects": 0, "masks": 0, "anchors": 0, "procedural": 0,
                              "max_depth": 0, "empty_groups": 0, "unused_channels": 0}
    all_resources = defaultdict(list)
    for ts in snapshot.get("texture_sets") or []:
        for stack in ts.get("stacks") or []:
            nodes = list(_walk(stack.get("nodes") or []))
            layer_count = len(nodes)
            groups = sum(1 for n, _, _ in nodes if "Group" in str(n.get("type", "")))
            effects = sum(len(n.get("effects") or []) + len(n.get("mask_effects") or []) for n, _, _ in nodes)
            masks = sum(1 for n, _, _ in nodes if n.get("has_mask") or n.get("mask_enabled"))
            anchors = sum(1 for n, _, _ in nodes for e in (n.get("effects") or []) + (n.get("mask_effects") or [])
                          if "Anchor" in str(e.get("type", "")))
            procedural = sum(len(n.get("procedural") or {}) for n, _, _ in nodes)
            max_depth = max([d for _, _, d in nodes] or [0])
            empty_groups = sum(1 for n, _, _ in nodes if "Group" in str(n.get("type", "")) and not (n.get("children") or []))
            expensive = []
            for n, path, _ in nodes:
                for e in (n.get("effects") or []) + (n.get("mask_effects") or []):
                    name = str(e.get("name", "")) + " " + str(e.get("type", ""))
                    if any(tok in name.casefold() for tok in EXPENSIVE):
                        expensive.append({"layer": n.get("name"), "layer_path": path, "effect": e.get("name"),
                                          "uid": str(e.get("uid", ""))})
                for key, rec in (n.get("procedural") or {}).items():
                    url = rec.get("resource") if isinstance(rec, dict) else str(rec)
                    if url:
                        all_resources[url].append({"layer": n.get("name"), "layer_path": path, "uid": str(n.get("uid", ""))})
                for ch, info in (n.get("channels") or {}).items():
                    src = info.get("source") if isinstance(info, dict) else None
                    if isinstance(src, dict) and src.get("resource"):
                        url = src["resource"] if isinstance(src["resource"], str) else src["resource"].get("url") or str(src["resource"])
                        all_resources[url].append({"layer": n.get("name"), "layer_path": path, "uid": str(n.get("uid", ""))})
            used_channels = set()
            for n, _, _ in nodes:
                for x in (n.get("active") or n.get("active_channels") or []):
                    used_channels.add(str(x))
            stack_channels = [ch.get("name") if isinstance(ch, dict) else ch for ch in stack.get("channels") or []]
            unused_channels = [ch for ch in stack_channels if ch and ch not in used_channels]
            recommendations = []
            if expensive:
                recommendations.append("Review expensive filter effects: %d." % len(expensive))
            if empty_groups:
                recommendations.append("Remove %d empty group(s)." % empty_groups)
            if unused_channels:
                recommendations.append("Disable or populate unused channels: " + ", ".join(unused_channels) + ".")
            if max_depth > 4:
                recommendations.append("Layer nesting depth is %d; flatten non-essential groups." % max_depth)
            if effects > 60:
                recommendations.append("High effect count (%d); consolidate procedural chains where possible." % effects)
            if masks > 40:
                recommendations.append("High mask count (%d); consider smart masks or anchors." % masks)
            report = {"texture_set": ts.get("name"), "stack": stack.get("name"), "layers": layer_count,
                      "groups": groups, "effects": effects, "masks": masks, "max_depth": max_depth,
                      "procedural_sources": procedural, "anchor_points": anchors, "empty_groups": empty_groups,
                      "expensive_filters": expensive[:c.page(expensive, p)["limit"]], "expensive_filter_count": len(expensive),
                      "unused_channels": unused_channels, "recommendations": recommendations,
                      "heuristic_cost_index": round(layer_count + 2 * effects + 3 * len(expensive) + 2 * masks, 2),
                      "cost_note": "Heuristic relative index; not measured GPU time or VRAM."}
            ts_reports.append(report)
            totals["layers"] += layer_count; totals["groups"] += groups; totals["effects"] += effects
            totals["masks"] += masks; totals["anchors"] += anchors; totals["procedural"] += procedural
            totals["max_depth"] = max(totals["max_depth"], max_depth)
            totals["empty_groups"] += empty_groups; totals["unused_channels"] += len(unused_channels)
        totals.setdefault("texture_sets", 0)
        totals["texture_sets"] += 1
    repeated = {url: refs for url, refs in all_resources.items() if len(refs) > 1}
    graph = []
    for url, refs in all_resources.items():
        for r in refs:
            graph.append({"resource": url, "layer": r["layer"], "uid": r["uid"]})
    result = {"status": "success", "totals": totals, "stacks": ts_reports,
              "repeated_resources": sorted([{"resource": u, "count": len(r), "uses": r[:10]} for u, r in repeated.items()],
                                           key=lambda x: -x["count"])[:50],
              "dependency_graph": graph[:200] if detail == "full" else {"edges": len(graph), "truncated": len(graph) > 200},
              "heuristic": True,
              "note": "Cost index is a heuristic structure estimate, not a GPU/VRAM measurement. No layers are modified."}
    if detail == "summary":
        result["stacks"] = [{k: s[k] for k in ("texture_set", "stack", "layers", "effects", "masks", "expensive_filter_count",
                                               "heuristic_cost_index")} for s in ts_reports]
    return result


def resource_usage(snapshot: dict, p: dict = None) -> dict:
    p = p or {}
    usage = defaultdict(list)
    missing = []
    for ts in snapshot.get("texture_sets") or []:
        for stack in ts.get("stacks") or []:
            for n, path, _ in _walk(stack.get("nodes") or []):
                for key, rec in (n.get("procedural") or {}).items():
                    url = rec.get("resource") if isinstance(rec, dict) else str(rec)
                    if url:
                        usage[url].append({"texture_set": ts.get("name"), "stack": stack.get("name"),
                                           "layer": n.get("name"), "layer_path": path, "uid": str(n.get("uid", ""))})
                for ch, info in (n.get("channels") or {}).items():
                    src = info.get("source") if isinstance(info, dict) else None
                    if isinstance(src, dict) and src.get("resource"):
                        res = src["resource"]
                        url = res if isinstance(res, str) else res.get("url") or res.get("name") or str(res)
                        usage[url].append({"texture_set": ts.get("name"), "stack": stack.get("name"),
                                           "layer": n.get("name"), "layer_path": path, "uid": str(n.get("uid", ""))})
            missing.extend(stack.get("unverified_resources") or [])
    rows = [{"resource": u, "count": len(refs), "uses": refs[:10], "repeated": len(refs) > 1} for u, refs in usage.items()]
    rows.sort(key=lambda r: (-r["count"], r["resource"]))
    page = c.page(rows, p, default_limit=50)
    detail = c.detail_level(p)
    if detail == "summary":
        page["items"] = [{"resource": r["resource"], "count": r["count"]} for r in page["items"]]
    return {"status": "success", "total_resources": len(rows), "items": page["items"], "offset": page["offset"],
            "limit": page["limit"], "has_more": page["has_more"], "total": page["total"],
            "repeated": [r for r in rows if r["repeated"]][:20], "unverified": sorted(set(missing))[:50],
            "note": "Resources observed in layer sources and procedural parameters of the snapshot."}


def handle(action: str, p: dict, server) -> dict:
    from . import pbr_validation as pv
    snapshot = p.get("snapshot")
    if snapshot is None:
        snapshot = pv.live_snapshot(server, p)
        if not snapshot.get("project_open"):
            raise ValueError("Open a Painter project first or pass a snapshot object")
    elif not isinstance(snapshot, dict):
        raise ValueError("snapshot must be an object")
    if action == "analyze_project_cost":
        return analyze_snapshot(snapshot, p)
    if action == "inspect_resource_usage":
        return resource_usage(snapshot, p)
    raise ValueError("Unknown optimization action: " + action)
