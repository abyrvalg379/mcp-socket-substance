# -*- coding: utf-8 -*-
"""Procedural texture generation, preview, export and cache. Pure stdlib core."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import cache, common as c, noise, png_utils

SIZES = (128, 256, 512, 1024, 2048, 4096)
_PRESETS = None


def presets():
    global _PRESETS
    if _PRESETS is None:
        path = c.PACKAGE_DIR / "generator_presets.json"
        if path.is_file():
            _PRESETS = json.loads(path.read_text(encoding="utf-8"))
        else:
            _PRESETS = {"generators": {}}
    return _PRESETS.get("generators", {})


def generator_info(name):
    info = dict(presets().get(name, {}))
    if name not in noise.GENERATORS:
        raise ValueError("Unknown generator: %s. Available: %s" % (name, ", ".join(sorted(noise.GENERATORS))))
    info.setdefault("name", name)
    info.setdefault("description", noise.GENERATORS[name])
    info.setdefault("algorithm", "stdlib")
    info.setdefault("requires_live_test", False)
    return info


def _params_key(name, width, height, p):
    stable = json.dumps({"name": name, "w": width, "h": height, "p": p}, sort_keys=True, ensure_ascii=False)
    return "proc:" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32]


def values_to_bytes(values, color=None, bit_depth=8):
    if bit_depth == 16:
        out = bytearray()
        for v in values:
            iv = max(0, min(65535, int(round(v * 65535))))
            out.extend((iv >> 8, iv & 0xFF))
        return bytes(out), "GRAY"
    if color:
        lo, hi = color if isinstance(color[0], list) else ([0, 0, 0], [color[0], color[1], color[2]])
        out = bytearray()
        for v in values:
            for k in range(3):
                out.append(max(0, min(255, int(round((lo[k] + (hi[k] - lo[k]) * v) * 255)))))
        return bytes(out), "RGB"
    return bytes(max(0, min(255, int(round(v * 255)))) for v in values), "GRAY"


def stats(values, bins=16):
    n = len(values)
    hist = [0] * bins
    total = 0.0
    mn, mx = 1.0, 0.0
    for v in values:
        hist[min(bins - 1, int(v * bins))] += 1
        total += v
        mn = min(mn, v); mx = max(mx, v)
    mean = total / n if n else 0.0
    var = sum((v - mean) ** 2 for v in values) / n if n else 0.0
    return {"min": round(mn, 5), "max": round(mx, 5), "mean": round(mean, 5),
            "std": round(var ** 0.5, 5), "histogram_16": [round(x / n, 4) for x in hist],
            "finite": all(v == v and abs(v) != float("inf") for v in values)}


def generate(name, p, progress=None, cancel=None, use_cache=True):
    width = int(p.get("resolution", p.get("width", 256)))
    height = int(p.get("height", width))
    if width not in SIZES or height not in SIZES and height != width:
        if width not in SIZES or height not in SIZES:
            raise ValueError("resolution/width/height must be one of %s" % ", ".join(map(str, SIZES)))
    if width * height > 4096 * 4096:
        raise ValueError("Texture too large (max 4096x4096)")
    params = {k: p[k] for k in ("frequency", "octaves", "lacunarity", "gain", "contrast", "balance",
                                "direction", "distortion", "density", "threshold", "invert", "seed")
              if k in p}
    params.setdefault("seed", 0)
    key = _params_key(name, width, height, params)
    cached = cache.get(key) if use_cache else None
    if cached is not None:
        return dict(cached, cached=True)
    t0 = time.perf_counter()
    vals = noise.generate_values(name, width, height, params, progress=progress, cancel=cancel)
    elapsed = (time.perf_counter() - t0) * 1000.0
    out = {"name": name, "width": width, "height": height, "values": vals,
           "stats": stats(vals), "elapsed_ms": round(elapsed, 2), "parameters": params,
           "cached": False, "memory_bytes": len(vals) * 8}
    if use_cache:
        cache.put(key, out, ttl_seconds=600.0, size_bytes=len(vals) * 8)
    return out


def handle(action, p, server):
    if action == "list_texture_generators":
        rows = []
        for name in sorted(noise.GENERATORS):
            try:
                rows.append(generator_info(name))
            except Exception:
                rows.append({"name": name, "description": noise.GENERATORS[name]})
        if p.get("query"):
            q = p["query"].casefold()
            rows = [r for r in rows if q in r["name"].casefold() or q in str(r.get("description", "")).casefold()]
        page = c.page(rows, p, default_limit=50)
        if c.detail_level(p) == "summary":
            page["items"] = [{"name": r["name"], "description": r.get("description")} for r in page["items"]]
        return {"status": "success", "total": page["total"], "offset": page["offset"], "limit": page["limit"],
                "has_more": page["has_more"], "items": page["items"],
                "note": "20 built-in deterministic generators; stdlib implementation, NumPy optional acceleration is not required."}
    if action != "generate_procedural_texture":
        raise ValueError("Unknown procedural action: " + action)
    name = p.get("generator") or p.get("name")
    if not name:
        raise ValueError("generator is required")
    if p.get("execute") is not True:
        preview_res = min(int(p.get("resolution", 128)), 256)
        preview_p = dict(p, resolution=preview_res, width=preview_res, height=preview_res, use_dummy=False)
        out = generate(name, preview_p, use_cache=True)
        out.pop("values", None)
        return {"status": "preview", "generator": name, "width": preview_res, "height": preview_res,
                "stats": out["stats"], "elapsed_ms": out["elapsed_ms"], "cached": out["cached"],
                "parameters": out["parameters"], "requirements": generator_info(name),
                "note": "Preview generates a low-resolution texture in memory; use execute=true with directory to write PNG."}
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be an absolute path")
    root = Path(directory)
    file_name = p.get("file_name") or (name + ".png")
    if "/" in file_name or "\\" in file_name or ".." in file_name or not file_name.lower().endswith(".png"):
        raise ValueError("file_name must be a plain .png name")
    target = root / file_name
    if p.get("report_path") and Path(p["report_path"]).exists() and p.get("overwrite") is not True:
        raise FileExistsError("Report exists")
    if target.exists() and p.get("overwrite") is not True:
        raise FileExistsError("Output file exists; pass overwrite=true: " + str(target))
    width = int(p.get("resolution", p.get("width", 256)))
    height = int(p.get("height", width))
    bit_depth = int(p.get("bit_depth", 8))
    if bit_depth not in (8, 16):
        raise ValueError("bit_depth must be 8 or 16")
    color = p.get("color")
    if color is not None and bit_depth == 16:
        raise ValueError("16-bit output supports grayscale only")
    if server is not None and width*height>512**2: raise ValueError("Use start_operation with type procedural_texture for large outputs")
    out = generate(name, dict(p, resolution=width, width=width, height=height))
    buf, mode = values_to_bytes(out["values"], color, bit_depth)
    root.mkdir(parents=True, exist_ok=True)
    png_utils.write_png(str(target), width, height, buf, mode, bit_depth)
    result = {"status": "success", "generator": name, "filepath": str(target), "width": width,
              "height": height, "bit_depth": bit_depth, "format": "PNG", "stats": out["stats"],
              "elapsed_ms": out["elapsed_ms"], "cached": out["cached"], "parameters": out["parameters"]}
    if p.get("report_path"):
        rp = Path(p["report_path"])
        if not rp.is_absolute():
            raise ValueError("report_path must be absolute")
        if rp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Report exists; pass overwrite=true")
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps({k: v for k, v in result.items() if k != "stats"} | {"stats": out["stats"]},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
        result["report_path"] = str(rp)
    return result
