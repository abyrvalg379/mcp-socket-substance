# -*- coding: utf-8 -*-
"""Compatibility module re-exporting the operation queue, plus MCP handlers."""
from .operations import OperationQueue, Operation, QUEUE, RUNNERS, STATES


def _identity(server):
    try:
        if server is not None and server._project_is_open():
            return {"project": server._script_name(), "uuid": str(server._sp().project.get_uuid())}
    except Exception:
        pass
    return None


def handle(action, p, server):
    if action == "start_operation":
        op_type = p.get("type")
        if not op_type:
            raise ValueError("type is required")
        client_id = p.get("client_id") or "anonymous"
        params = p.get("parameters") or {}
        if not isinstance(params, dict):
            raise ValueError("parameters must be an object")
        # reject writes to arbitrary files unless explicit overwrite semantics are in params
        op = QUEUE.start(op_type, params, client_id, _identity(server))
        return {"status": "success", "operation_id": op.operation_id, "operation": op.to_dict("normal"),
                "message": "Operation queued in a background worker; poll get_operation_status."}
    if action == "get_operation_status":
        op_id = p.get("operation_id")
        if not op_id:
            raise ValueError("operation_id is required")
        op = QUEUE.get(op_id)
        if op is None:
            raise ValueError("Unknown operation_id")
        return {"status": "success", "operation": op.to_dict(p.get("detail", "summary"))}
    if action == "cancel_operation":
        op_id = p.get("operation_id")
        if not op_id:
            raise ValueError("operation_id is required")
        op, requested = QUEUE.cancel(op_id, p.get("client_id") or "anonymous", False)
        return {"status": "success", "operation_id": op_id, "cancel_requested": op.cancel_requested,
                "cancel_accepted": requested, "operation_status": op.status,
                "note": "Cancellation is cooperative; an in-progress native/non-interruptible step cannot be interrupted immediately."}
    if action == "list_operations":
        res = QUEUE.list(p.get("detail", "summary"), bool(p.get("include_finished", True)),
                         max(0, int(p.get("offset", 0))), min(100, max(1, int(p.get("limit", 50)))))
        if p.get("cleanup_completed") is True:
            res["cleaned"] = QUEUE.cleanup(int(p.get("keep", 20)))
        return {"status": "success", **res,
                "available_types": sorted(RUNNERS), "states": list(STATES)}
    raise ValueError("Unknown operation action: " + action)
