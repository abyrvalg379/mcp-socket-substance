# -*- coding: utf-8 -*-
"""Pure UI data models (no Qt imports) for the Painter panel."""
from __future__ import annotations

from . import cache, diagnostics, materials, operations


class BridgeModel:
    def __init__(self, server_module=None):
        self.server_module = server_module

    def snapshot(self):
        return diagnostics.diagnostic_snapshot(self.server_module)

    def lines(self):
        snap = self.snapshot()
        b = snap["bridge"]
        return ["MCP Socket v%s" % (b.get("version") or "?"),
                "Status: " + ("Connected" if b.get("running") else "Stopped"),
                "Painter: %s" % (b.get("painter") or "?"),
                "Port: %s" % (b.get("port") or "-"),
                "MCP Tools: %s" % b.get("tools"),
                "Project: %s" % (b.get("project") or "(none)"),
                "Mode: %s" % ("Read-only" if b.get("readonly") else "Read / Write"),
                "Cache entries: %s" % snap["cache"].get("entries")]


class MaterialsModel:
    def __init__(self):
        self.query = ""
        self.category = ""
        self.items = []

    def refresh(self):
        self.items = diagnostics.material_rows(self.query, self.category)
        return self.items

    def selected_description(self, index):
        if 0 <= index < len(self.items):
            r = self.items[index]
            return "%s\n\n%s\nLayers: %d\nParameters: %s" % (
                r["name"], r["description"], r["layers"], ", ".join(r["parameters"]))
        return ""


class OperationsModel:
    def rows(self, include_finished=True):
        return diagnostics.operation_rows(operations.QUEUE, include_finished)

    def lines(self):
        rows = self.rows(True)
        if not rows:
            return ["No operations yet"]
        return ["%s %s %.0f%% %s" % (r["operation_id"][:8], r["status"], r.get("progress", 0), r.get("current_step", "")) for r in rows[:20]]


class ReviewModel:
    def __init__(self):
        self.last_sheet = None
        self.last_report = None

    def summary_lines(self):
        return ["Last sheet: %s" % (self.last_sheet or "-"), "Last report: %s" % (self.last_report or "-")]


class CheckpointModel:
    def __init__(self, server_module=None):
        self.server_module = server_module

    def list_names(self):
        try:
            from . import inspection, authoring
            return sorted(inspection.checkpoint(authoring._stack({}),dict(action="list"))["names"])
        except Exception:
            return []
