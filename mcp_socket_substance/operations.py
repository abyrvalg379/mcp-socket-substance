# -*- coding: utf-8 -*-
"""Managed operation queue for long CPU-bound tasks (threaded, cancellable, pure Python).
Painter API calls remain in direct tools/main thread; queued operations here never touch Painter API."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from . import common as c

STATES = ("QUEUED", "PREPARING", "RUNNING", "CANCELLING", "CANCELLED", "COMPLETED", "PARTIAL", "FAILED")
MAX_HISTORY = 100


class Operation:
    def __init__(self, op_type, params, client_id="anonymous", project_identity=None):
        self.operation_id = uuid.uuid4().hex
        self.client_id = client_id or "anonymous"
        self.project_identity = project_identity
        self.type = op_type
        self.status = "QUEUED"
        self.created_at = time.time()
        self.started_at = None
        self.finished_at = None
        self.progress = 0.0
        self.current_step = ""
        self.total_steps = 100
        self.warnings = []
        self.errors = []
        self.result = None
        self.cancel_requested = False
        self.params = params or {}
        self._event = threading.Event()
        self._lock = threading.RLock()

    def cancel(self):
        self.cancel_requested = True
        if self.status in ("QUEUED", "RUNNING", "PREPARING"):
            self.status = "CANCELLING"
        self._event.set()

    def cancelled(self):
        return self._event.is_set()

    def update(self, progress=None, step=None):
        with self._lock:
            if progress is not None:
                self.progress = round(max(0.0, min(100.0, float(progress))), 2)
            if step is not None:
                self.current_step = str(step)

    def to_dict(self, detail="summary"):
        with self._lock:
            out = {"operation_id": self.operation_id, "client_id": self.client_id,
                   "project_identity": self.project_identity, "type": self.type, "status": self.status,
                   "created_at": self.created_at, "started_at": self.started_at,
                   "finished_at": self.finished_at, "progress": self.progress,
                   "current_step": self.current_step, "total_steps": self.total_steps,
                   "warnings": list(self.warnings), "errors": list(self.errors),
                   "cancel_requested": self.cancel_requested}
            if detail == "full":
                out["result"] = self.result
                out["params"] = self.params
            elif detail == "normal":
                out["result_summary"] = _summary(self.result)
            return out


def _summary(result):
    if not isinstance(result, dict):
        return result if isinstance(result, (str, int, float, bool, type(None))) else type(result).__name__
    keys = ("status", "filepath", "width", "height", "generator", "name", "count", "elapsed_ms", "complete")
    return {k: result[k] for k in keys if k in result}


class OperationQueue:
    def __init__(self):
        self._ops = {}
        self._order = []
        self._lock = threading.RLock()
        self._threads = {}
        self._pending=[]
        self._worker=None

    def _prune(self):
        while len(self._order) > MAX_HISTORY:
            old = self._order.pop(0)
            op = self._ops.get(old)
            if op and op.status in ("COMPLETED", "FAILED", "CANCELLED", "PARTIAL"):
                self._ops.pop(old, None)

    def start(self, op_type, params, client_id="anonymous", project_identity=None):
        if op_type not in RUNNERS:
            raise ValueError("Unsupported operation type: %s. Available: %s" % (op_type, ", ".join(sorted(RUNNERS))))
        op = Operation(op_type, params, client_id, project_identity)
        with self._lock:
            if len(self._pending)>=16:
                raise RuntimeError("Operation queue full")
            self._ops[op.operation_id] = op
            self._order.append(op.operation_id)
            self._pending.append(op)
            self._prune()
            if self._worker is None:
                self._worker=threading.Thread(target=self._drain,name="mcp-op-worker",daemon=True)
                self._worker.start()
        return op

    def _drain(self):
        while True:
            with self._lock:
                if not self._pending:
                    self._worker=None
                    return
                op=self._pending.pop(0)
            self._run(op)

    def _run(self, op):
        op.started_at = time.time()
        op.update(1.0, "preparing")
        op.status = "PREPARING"
        if op.cancelled():
            op.status = "CANCELLED"; op.finished_at = time.time(); return
        op.status = "RUNNING"
        try:
            result = RUNNERS[op.type](op)
            if op.cancelled():
                op.status = "CANCELLED"
                op.result = result
            elif isinstance(result, dict) and result.get("status") == "partial":
                op.status = "PARTIAL"; op.result = result
            else:
                op.status = "COMPLETED"; op.result = result
                op.progress = 100.0
        except InterruptedError as exc:
            op.status = "CANCELLED"; op.errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            op.status = "FAILED"; op.errors.append(str(exc))
        finally:
            op.finished_at = time.time()
            with self._lock:
                self._threads.pop(op.operation_id, None)

    def get(self, op_id):
        with self._lock:
            return self._ops.get(op_id)

    def cancel(self, op_id, client_id=None, admin=False):
        op = self.get(op_id)
        if op is None:
            raise ValueError("Unknown operation_id")
        if not admin and client_id is not None and op.client_id != client_id:
            raise PermissionError("Only the owning client may cancel this operation")
        if op.status in ("COMPLETED", "FAILED", "CANCELLED", "PARTIAL"):
            return op, False
        op.cancel()
        return op, True

    def list(self, detail="summary", include_finished=True, offset=0, limit=50):
        with self._lock:
            ops = [self._ops[i] for i in self._order if i in self._ops]
        if not include_finished:
            ops = [o for o in ops if o.status not in ("COMPLETED", "FAILED", "CANCELLED", "PARTIAL")]
        total = len(ops)
        chunk = ops[offset:offset + limit]
        return {"items": [o.to_dict(detail) for o in chunk], "total": total, "offset": offset,
                "limit": limit, "has_more": offset + len(chunk) < total}

    def cleanup(self, keep=20):
        with self._lock:
            done = [i for i in self._order if i in self._ops and self._ops[i].status in ("COMPLETED", "FAILED", "CANCELLED", "PARTIAL")]
            remove = done[:-keep] if keep > 0 else done
            for i in remove:
                self._ops.pop(i, None); self._order.remove(i)
            return len(remove)

    def stop_all(self):
        with self._lock:
            ops = list(self._ops.values())
        for op in ops:
            if op.status in ("QUEUED", "PREPARING", "RUNNING"):
                op.cancel()
        worker=self._worker
        if worker: worker.join(timeout=2.0)


def _run_procedural(op):
    from . import procedural, png_utils
    name = op.params.get("generator") or op.params.get("name")
    if not name:
        raise ValueError("generator is required")
    width = int(op.params.get("width",op.params.get("resolution", 256))); height = int(op.params.get("height", width))
    def progress(pct, step):
        op.update(pct, step)
    out = procedural.generate(name, dict(op.params, resolution=width, width=width, height=height),
                              progress=progress, cancel=op.cancelled)
    directory = op.params.get("directory")
    if directory:
        root = Path(directory)
        if not root.is_absolute():
            raise ValueError("directory must be absolute")
        file_name = op.params.get("file_name") or (name + ".png")
        if op.cancelled(): raise InterruptedError("Cancelled")
        if Path(file_name).name!=file_name or ":" in file_name or not file_name.lower().endswith(".png"): raise ValueError("Plain PNG name required")
        target = root / file_name
        if target.exists() and op.params.get("overwrite") is not True:
            raise FileExistsError("Output exists; pass overwrite=true")
        bit_depth = int(op.params.get("bit_depth", 8))
        buf, mode = procedural.values_to_bytes(out["values"], op.params.get("color"), bit_depth)
        root.mkdir(parents=True, exist_ok=True)
        png_utils.write_png(str(target), width, height, buf, mode, bit_depth)
        out["filepath"] = str(target)
    out.pop("values", None)
    out["status"] = "success"
    return out


def _run_stencil(op):
    from . import stencil
    rendered = stencil.render(op.params)
    op.update(80, "rendered")
    result = {"status": "success", "width": rendered["width"], "height": rendered["height"],
              "glyphs": rendered["glyphs"], "params": rendered["params"]}
    if op.cancelled(): raise InterruptedError("Cancelled")
    if op.params.get("output_dir"):
        files = stencil.write_outputs(rendered, op.params["output_dir"], op.params.get("name") or "stencil",
                                      op.params.get("overwrite") is True)
        result.update(filepath=files["filepath"], mask_path=files["mask_path"], json_path=files["json_path"])
    return result


def _run_analyze(op):
    from . import image_analysis
    op.update(30, "analyzing")
    return image_analysis.analyze_image(op.params.get("path"), op.params)


def _run_pack(op):
    from . import channel_packing as cp
    out = cp.handle("pack_texture_channels", dict(op.params, execute=bool(op.params.get("directory"))), None)
    return out


def _run_validate_package(op):
    from . import export_batch
    return export_batch.validate_package(op.params)


def _run_export_plan(op):
    from . import export_pipeline as ep
    return ep.plan_export(op.params)


RUNNERS = {"procedural_texture": _run_procedural, "stencil": _run_stencil, "analyze_image": _run_analyze,
           "pack_channels": _run_pack, "validate_package": _run_validate_package, "export_plan": _run_export_plan}

QUEUE = OperationQueue()
