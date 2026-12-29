# -*- coding: utf-8 -*-
"""Preflight, structured transaction reports and safe batch execution."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List

from . import common as c


def report(status="preview", created=None, modified=None, skipped=None, warnings=None, errors=None,
           rollback_available=False, checkpoint=None, **extra):
    out = {"status": status, "created": created or [], "modified": modified or [],
           "skipped": skipped or [], "warnings": warnings or [], "errors": errors or [],
           "rollback_available": bool(rollback_available), "checkpoint": checkpoint}
    out.update(extra)
    return out


_ALLOWED_BATCH = None


def _batch_tools():
    global _ALLOWED_BATCH
    if _ALLOWED_BATCH is None:
        from .commands import TOOLS
        _ALLOWED_BATCH = set(__import__(__package__ + ".studio", fromlist=["BATCH"]).BATCH)
    return _ALLOWED_BATCH


def validate_args(tool: str, args: Any, tools: dict = None) -> List[str]:
    from .commands import TOOLS
    tools = tools or TOOLS
    if tool not in tools:
        return ["Unknown tool: " + str(tool)]
    if not isinstance(args, dict):
        return ["Arguments for %s must be an object" % tool]
    _, fields, required = tools[tool]
    errs = []
    missing = sorted(set(required) - set(args))
    if missing:
        errs.append("%s missing required fields: %s" % (tool, ", ".join(missing)))
    unknown = sorted(set(args) - set(fields))
    if unknown:
        errs.append("%s has unknown fields: %s" % (tool, ", ".join(unknown)))
    return errs


def preflight(server, p: dict) -> dict:
    from .commands import TOOLS
    max_bytes = 256 * 1024
    raw_size = len(json.dumps(p, ensure_ascii=False).encode("utf-8"))
    if raw_size > max_bytes:
        raise ValueError("Preflight payload exceeds %d bytes" % max_bytes)
    try:
        c._check_depth(p)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    steps = p.get("steps")
    if steps is not None:
        if not isinstance(steps, list) or not steps or len(steps) > 50:
            raise ValueError("steps must contain 1..50 operations")
        rows = []
        for i, row in enumerate(steps):
            if not isinstance(row, dict):
                raise ValueError("Step %d must be an object" % i)
            tool = row.get("tool")
            args = row.get("arguments") or {}
            rows.append({"index": i, "tool": tool, "arguments": args, "errors": validate_args(tool, args, TOOLS)})
    else:
        tool = p.get("tool")
        args = p.get("arguments") or {}
        if not tool:
            raise ValueError("tool or steps is required")
        rows = [{"index": 0, "tool": tool, "arguments": args, "errors": validate_args(tool, args, TOOLS)}]
    checks, warnings = [], []
    live = bool(server is not None and server._project_is_open())
    for row in rows:
        tool, args = row["tool"], row["arguments"]
        if not isinstance(args,dict): raise ValueError("Expected arguments object")
        is_write = _is_write(server, tool, args)
        row["write"] = is_write
        if is_write and server is not None and server._readonly():
            row["errors"].append("Bridge is read-only; writing tool is blocked")
        for key in ("directory", "path", "filepath", "manifest_path"):
            val = args.get(key)
            if isinstance(val, str) and key == "directory" and tool in ("export_textures", "export_texture_profile", "export_layer_mask"):
                if not Path(val).is_absolute():
                    row["errors"].append("%s must be absolute" % key)
                elif Path(val).exists() and args.get("overwrite") is not True and tool != "export_textures":
                    row["errors"].append("Destination exists and overwrite is not true: " + val)
                elif Path(val).exists() and tool == "export_textures" and args.get("overwrite") is not True:
                    row["errors"].append("Destination exists and overwrite is not true: " + val)
        if live:
            try:
                from . import effects as fx
                from . import authoring as a
                if tool=="build_material":
                    from . import materials
                    plan=materials.build_material(server,dict(args,execute=False))
                    check=materials.preflight_live(server,a._stack(args),plan)
                    row["errors"].extend(check["errors"])
                    warnings.extend(check["warnings"])
                for key in ("uid","parent_uid","source_uid","target_uid"):
                    if key not in args: continue
                    from . import authoring as a
                    stack = a._stack(args)
                    nodes = fx.layers(stack)
                    if not any(str(n.uid()) == str(args[key]) for n in nodes):
                        row["errors"].append("uid not found in active stack: %s" % args[key])
                if "resource" in args and tool in ("add_generator", "add_filter", "apply_smart_material"):
                    kind = {"add_generator": "SUBSTANCE", "add_filter": "SUBSTANCE", "apply_smart_material": "SMART_MATERIAL"}[tool]
                    try:
                        fx.resource({"resource": args["resource"], "shelf": args.get("shelf", "starter_assets")}, kind)
                    except Exception as exc:
                        row["errors"].append("Resource unavailable: %s" % exc)
            except Exception as exc:
                row["errors"].append("Live preflight failed: %s" % exc)
        checks.append({"index": row["index"], "tool": tool, "write": is_write, "ok": not row["errors"],
                       "errors": row["errors"]})
    overall = [e for row in rows for e in row["errors"]]
    return report("preview", skipped=[], warnings=warnings, errors=overall,
                  valid=not overall, steps=len(rows), checks=checks,
                  live_checks=live, requires_live_test=not live,
                  note="Preflight validates structure, read-only mode, paths and (when Painter is open) UIDs and resources. It does not execute.")


def _is_write(server, tool: str, args: dict) -> bool:
    if server is not None:
        return bool(server._writing(dict(type=tool, params=args)))
    if tool in ("export_textures", "export_texture_profile", "export_layer_mask", "batch_edit", "apply_recipe",
                "transfer_layer", "resource_io", "checkpoint"):
        return args.get("execute") is True or args.get("action") == "start"
    from .commands import SAFE
    return tool not in SAFE and tool not in ("ping_substance", "get_scene_info", "get_hierarchy", "get_screenshot",
                                             "get_console_log", "list_instances", "get_session_log_path",
                                             "get_layer_info", "get_mesh_maps", "search_resources", "get_api_help",
                                             "diagnose_substance")


def run_batch(p: dict, server, author_fn) -> dict:
    from . import studio
    max_bytes = 256 * 1024
    if len(json.dumps(p, ensure_ascii=False).encode("utf-8")) > max_bytes:
        raise ValueError("Batch payload exceeds %d bytes" % max_bytes)
    c._check_depth(p)
    try:
        c.reject_unsafe(p)
    except ValueError:
        # batch steps legitimately contain keys like 'parameters'; only block top-level code fields
        for key in ("code", "eval", "exec", "python", "script"):
            if key in p:
                raise ValueError("Executable field is not allowed in batch: " + key)
    steps = studio.plan_batch(p)
    validate = p.get("validate", True)
    if validate:
        from .commands import TOOLS
        for i, step in enumerate(steps):
            errs = validate_args(step["tool"], step["arguments"], TOOLS)
            if errs:
                raise ValueError("Batch step %d invalid: %s" % (i, "; ".join(errs)))
    if validate and server is not None and server._project_is_open():
        checks=preflight(server,{"steps":steps})
        if not checks["valid"]:
            raise ValueError("; ".join(checks["errors"]))
    if p.get("execute") is not True:
        return report("preview", steps=steps, total=len(steps), requires_live_test=True)
    checkpoint_name = None
    warnings = []
    if p.get("checkpoint"):
        checkpoint_name = p["checkpoint"] if isinstance(p["checkpoint"], str) else "pre-batch-" + uuid.uuid4().hex[:8]
        try:
            from . import inspection as insp
            stack = __import__(__package__ + ".authoring", fromlist=["_stack"])._stack(p)
            cp = insp.checkpoint(stack, {"action": "create", "name": checkpoint_name})
            warnings.append({"checkpoint": cp, "note": "Checkpoint restores supported settings only; no structural rollback."})
        except Exception as exc:
            warnings.append({"checkpoint_failed": str(exc)})
            checkpoint_name = None
    created, modified, skipped, errors = [], [], [], []
    completed = []
    failed_index = None
    continue_on_error = p.get("continue_on_error") is True
    for i, step in enumerate(steps):
        try:
            res = author_fn(step["tool"], step["arguments"])
            completed.append(res)
            if isinstance(res, dict):
                if res.get("status") in ("partial", "failed"):
                    errors.append({"index": i, "tool": step["tool"], "error": res.get("errors") or res.get("error", "partial failure")})
                created.append({"index": i, "tool": step["tool"], "uid": res.get("uid") or res.get("group_uid"),
                                "result": res})
            else:
                created.append({"index": i, "tool": step["tool"], "result": res})
        except Exception as exc:
            errors.append({"index": i, "tool": step["tool"], "error": str(exc)})
            failed_index = i
            if not continue_on_error:
                break
    status = "success" if not errors else ("partial" if completed else "failed")
    out = report(status, created=created, modified=modified, skipped=skipped, warnings=warnings,
                 errors=errors, rollback_available=False, checkpoint=checkpoint_name,
                 completed=completed, total=len(steps), completed_count=len(completed))
    if failed_index is not None:
        out.update(failed_index=failed_index, error=str(errors[-1].get("error")),
                   unattempted=len(steps) - failed_index - 1)
    return out


def operation_preflight(server, p: dict) -> dict:
    return preflight(server, p)
