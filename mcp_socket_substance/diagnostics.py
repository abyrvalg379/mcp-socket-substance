# -*- coding: utf-8 -*-
"""Diagnostics and pure data models used by the extended UI."""
from __future__ import annotations

from . import cache, operations, materials


def diagnostic_snapshot(server=None):
    bridge = {"version": None, "painter": None, "port": None, "running": False, "readonly": None,
              "project": None, "tools": 0, "lock_owner": None}
    try:
        if server is not None:
            srv = server._server
            bridge.update(version=server.VERSION, painter=server._app_version(),
                          port=srv.port if srv and srv.running else None,
                          running=bool(srv and srv.running), readonly=server._readonly(),
                          project=server._script_name() if server._project_is_open() else None,
                          tools=len(server.COMMANDS))
            lease = getattr(server, "_lease", {}) or {}
            bridge["lock_owner"] = lease.get("owner")
    except Exception as exc:
        bridge["error"] = str(exc)
    return {"bridge": bridge, "cache": cache.stats("summary"),
            "operations": operations.QUEUE.list("summary", True, 0, 10)}


def material_rows(query="", category=""):
    rows = []
    q = (query or "").casefold()
    for tid, tpl in sorted(materials.library().items()):
        name = tpl.get("name", tid)
        desc = tpl.get("description", "")
        if q and q not in tid.casefold() and q not in name.casefold() and q not in desc.casefold():
            continue
        if category and category.casefold() not in (tpl.get("category", "") + " " + tid).casefold():
            continue
        rows.append({"id": tid, "name": name, "description": desc,
                     "layers": len(tpl.get("layers", [])),
                     "parameters": sorted((tpl.get("parameters") or {}).keys()),
                     "mesh_maps": tpl.get("mesh_maps", []),
                     "components": tpl.get("components", [])})
    return rows


def operation_rows(queue=None, include_finished=True):
    res = (queue or operations.QUEUE).list("summary", include_finished, 0, 50)
    return res["items"]
