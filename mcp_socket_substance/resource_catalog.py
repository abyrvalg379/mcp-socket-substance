# -*- coding: utf-8 -*-
"""Resource catalog (live shelf search + cache) and static fallback for offline tests."""
from __future__ import annotations

from . import cache, common as c


def build_catalog(p, server=None):
    query = p.get("query", "") or ""
    rtype = p.get("resource_type")
    shelf = p.get("shelf")
    offset = max(0, int(p.get("offset", 0)))
    limit = min(200, max(1, int(p.get("limit", 50))))
    key = "catalog:"+repr((query,rtype,shelf,server._script_name() if server and server._project_is_open() else None))
    rows = cache.get(key) if p.get("resources") is None else None
    if rows is None and server is not None and p.get("resources") is None:
        try:
            from . import sbsar
            rows, total = sbsar._catalog_resources(server, query, rtype, shelf, 0, 1000000)
            cache.put(key, rows, ttl_seconds=120.0, size_bytes=len(rows) * 256)
        except Exception as exc:
            if p.get("resources") is None:
                return {"status": "success", "items": [], "total": 0, "offset": offset, "limit": limit,
                        "has_more": False, "available": False, "error": str(exc),
                        "note": "Painter resource API is unavailable; no live catalog was read."}
    if rows is None:
        supplied = p.get("resources")
        if supplied is None:
            return {"status": "success", "items": [], "total": 0, "offset": offset, "limit": limit,
                    "has_more": False, "available": False,
                    "note": "Supply resources array for offline catalog filtering or open Painter for live shelves."}
        rows = []
        q = query.casefold()
        for item in supplied:
            if not isinstance(item, dict):
                continue
            if q and q not in str(item.get("name", "")).casefold() and q not in str(item.get("url", "")).casefold():
                continue
            if rtype and item.get("type") != rtype:
                continue
            if shelf and item.get("shelf") != shelf:
                continue
            rows.append({"name": item.get("name"), "url": item.get("url"), "shelf": item.get("shelf"),
                         "type": item.get("type"), "usages": item.get("usages", []), "available": bool(item.get("available", True))})
    page = c.page(rows, p, default_limit=limit)
    page["items"] = page["items"][:limit]
    page["has_more"] = offset + len(page["items"]) < page["total"]
    return {"status": "success", "available": True, **page,
            "note": "Catalog is built from resource shelves/API metadata. It is not a screenshot of the Assets panel."}


def handle(action, p, server):
    if action == "build_resource_catalog":
        return build_catalog(p, server)
    raise ValueError("Unknown resource catalog action: " + action)
