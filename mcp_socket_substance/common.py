# -*- coding: utf-8 -*-
"""Shared pure-Python helpers for the v0.7 toolkit. No Painter/Qt imports."""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

PACKAGE_DIR = Path(__file__).resolve().parent
MAX_JSON_BYTES = 256 * 1024
MAX_JSON_DEPTH = 16


def load_json_file(name: str, default=None):
    path = PACKAGE_DIR / name
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def read_json_text(text: str) -> Any:
    if not isinstance(text, str):
        raise ValueError("JSON text must be a string")
    if len(text.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError("JSON exceeds %d bytes" % MAX_JSON_BYTES)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Malformed JSON: %s" % exc) from exc
    _check_depth(data)
    return data


def _check_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise ValueError("JSON nesting exceeds %d" % MAX_JSON_DEPTH)
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            _check_depth(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_depth(item, depth + 1)


def reject_unsafe(obj: Any, path: str = "$") -> None:
    """Reject executable payload markers in user-supplied JSON structures."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            low = str(key).lower()
            if low in ("__import__", "eval", "exec", "python", "code", "script"):
                raise ValueError("Executable field is not allowed at %s.%s" % (path, key))
            reject_unsafe(value, path + "." + str(key))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            reject_unsafe(value, "%s[%d]" % (path, i))


def as_bool(value: Any, name: str = "value") -> bool:
    if type(value) is not bool:
        raise ValueError("%s must be boolean" % name)
    return value


def as_int(value: Any, name: str, lo: Optional[int] = None, hi: Optional[int] = None) -> int:
    if type(value) is bool or not isinstance(value, int):
        raise ValueError("%s must be an integer" % name)
    if lo is not None and value < lo:
        raise ValueError("%s must be >= %d" % (name, lo))
    if hi is not None and value > hi:
        raise ValueError("%s must be <= %d" % (name, hi))
    return value


def as_float(value: Any, name: str, lo: Optional[float] = None,
             hi: Optional[float] = None, allow_int: bool = True) -> float:
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("%s must be a finite number" % name)
    val = float(value)
    if lo is not None and val < lo:
        raise ValueError("%s must be >= %s" % (name, lo))
    if hi is not None and val > hi:
        raise ValueError("%s must be <= %s" % (name, hi))
    return val


def unit(value: Any, name: str) -> float:
    return as_float(value, name, 0.0, 1.0)


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def rgb(value: Any, name: str = "color") -> List[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("%s must be an RGB triple" % name)
    return [unit(x, name) for x in value]


def scale_color(color: Iterable[float], factor: float) -> List[float]:
    return [round(clamp(float(c) * factor, 0.0, 1.0), 4) for c in color]


def mix(a: Iterable[float], b: Iterable[float], t: float) -> List[float]:
    return [round(clamp(float(x) + (float(y) - float(x)) * t, 0.0, 1.0), 4)
            for x, y in zip(a, b)]


def seed_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, str):
        return int(hashlib.sha256(value.encode("utf-8")).hexdigest()[:8], 16) & 0x7FFFFFFF
    return as_int(value, "seed", 0, 2147483647)


def deterministic_rng(seed: Any, salt: str = "") -> random.Random:
    return random.Random("%s:%s" % (seed_int(seed), salt))


def det_offset(seed: Any, salt: str = "", scale: float = 1.0) -> List[float]:
    rng = deterministic_rng(seed, salt)
    return [round(rng.random() * scale, 4), round(rng.random() * scale, 4)]


def detail_level(p: dict) -> str:
    value = p.get("detail", "normal")
    if value not in ("summary", "normal", "full"):
        raise ValueError("detail must be summary, normal or full")
    return value


def page(items: List[Any], p: dict, default_limit: int = 50, max_limit: int = 200) -> dict:
    total = len(items)
    offset = max(0, int(p.get("offset", 0)))
    limit = min(max_limit, max(1, int(p.get("limit", default_limit))))
    chunk = items[offset:offset + limit]
    return {"items": chunk, "total": total, "offset": offset, "limit": limit,
            "count": len(chunk), "has_more": offset + len(chunk) < total}


def temp_capture_dir() -> Path:
    path = Path(tempfile.gettempdir()) / "mcp_socket_substance"
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_relative(path: str) -> str:
    return str(Path(path)).replace("\\", "/")
