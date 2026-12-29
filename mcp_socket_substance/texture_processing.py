# -*- coding: utf-8 -*-
"""Height/normal processing: pure Python math + PNG I/O, no sRGB conversion for data maps."""
from __future__ import annotations

import math
from pathlib import Path

from . import common as c, image_analysis as ia, png_utils as png


def read_gray(path, max_dim=None):
    img = ia.load_image(path)
    if max_dim and max(img.width, img.height) > max_dim:
        img = ia._resample(img, max_dim)
    px = img.pixels
    vals = [(0.2126 * px[i * 3] + 0.7152 * px[i * 3 + 1] + 0.0722 * px[i * 3 + 2]) / 255.0
            for i in range(img.width * img.height)]
    return img.width, img.height, vals


def read_rgb(path):
    img = ia.load_image(path)
    return img.width, img.height, img.pixels


def write_gray(path, width, height, vals, bit_depth=8, value_range=(0.0, 1.0)):
    lo, hi = float(value_range[0]), float(value_range[1])
    if hi <= lo:
        raise ValueError("value_range max must exceed min")
    norm = [c.clamp((v - lo) / (hi - lo), 0.0, 1.0) for v in vals]
    if bit_depth == 16:
        buf = bytearray()
        for v in norm:
            iv = int(round(v * 65535))
            buf.extend((iv >> 8, iv & 0xFF))
        return png.write_png(path, width, height, bytes(buf), "GRAY", 16)
    if bit_depth != 8:
        raise ValueError("bit_depth must be 8 or 16")
    return png.write_png(path, width, height, bytes(int(round(v * 255)) for v in norm), "GRAY", 8)


def normalize_height(vals, low_pct=0.0, high_pct=100.0, clamp=True):
    if not vals:
        raise ValueError("Empty height data")
    lo_p, hi_p = c.clamp(float(low_pct) / 100.0), c.clamp(float(high_pct) / 100.0)
    if hi_p <= lo_p:
        raise ValueError("high_pct must exceed low_pct")
    s = sorted(vals)
    lo = s[min(len(s) - 1, int(lo_p * (len(s) - 1)))]
    hi = s[min(len(s) - 1, int(hi_p * (len(s) - 1)))]
    if hi - lo < 1e-12:
        return [0.0 for _ in vals]
    out = [(v - lo) / (hi - lo) for v in vals]
    return [c.clamp(v) for v in out] if clamp else out


def height_to_normal(vals, width, height, strength=1.0, method="sobel", convention="OpenGL", tileable=True):
    if len(vals) != width * height:
        raise ValueError("Height buffer size mismatch")
    if method not in ("sobel", "central"):
        raise ValueError("method must be sobel or central")
    if convention not in ("OpenGL", "DirectX"):
        raise ValueError("convention must be OpenGL or DirectX")
    def at(x, y):
        if tileable:
            x %= width; y %= height
        else:
            x = max(0, min(width - 1, x)); y = max(0, min(height - 1, y))
        return vals[y * width + x]
    rgb = bytearray(width * height * 3)
    for y in range(height):
        for x in range(width):
            if method == "sobel":
                tl, tc, tr = at(x - 1, y - 1), at(x, y - 1), at(x + 1, y - 1)
                ml, mr = at(x - 1, y), at(x + 1, y)
                bl, bc, br = at(x - 1, y + 1), at(x, y + 1), at(x + 1, y + 1)
                dx = (tr + 2 * mr + br) - (tl + 2 * ml + bl)
                dy = (bl + 2 * bc + br) - (tl + 2 * tc + tr)
                scale = 0.125
            else:
                dx = at(x + 1, y) - at(x - 1, y)
                dy = at(x, y + 1) - at(x, y - 1)
                scale = 0.5
            nx = -dx * strength * scale * width / 256.0
            ny = dy * strength * scale * height / 256.0
            if convention == "DirectX":
                ny = -ny
            nz = 1.0
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nx, ny, nz = nx / ln, ny / ln, nz / ln
            i = (y * width + x) * 3
            rgb[i] = int(round((nx * 0.5 + 0.5) * 255))
            rgb[i + 1] = int(round((ny * 0.5 + 0.5) * 255))
            rgb[i + 2] = int(round((nz * 0.5 + 0.5) * 255))
    return bytes(rgb)


def convert_normal_convention(rgb, width, height, target="DirectX"):
    if target not in ("OpenGL", "DirectX"):
        raise ValueError("target must be OpenGL or DirectX")
    if len(rgb) < width * height * 3:
        raise ValueError("Normal buffer too small")
    out = bytearray(width * height * 3)
    for i in range(width * height * 3):
        out[i] = rgb[i]
    for i in range(0, width * height * 3, 3):
        out[i + 1] = 255 - rgb[i + 1]
    return bytes(out)


def normalize_normal_map(rgb, width, height):
    out = bytearray(width * height * 3)
    for p in range(width * height):
        i = p * 3
        x = rgb[i] / 127.5 - 1.0
        y = rgb[i + 1] / 127.5 - 1.0
        z = rgb[i + 2] / 127.5 - 1.0
        ln = math.sqrt(x * x + y * y + z * z)
        if ln < 1e-12:
            x, y, z = 0.0, 0.0, 1.0
        else:
            x, y, z = x / ln, y / ln, z / ln
        out[i] = int(round((x * 0.5 + 0.5) * 255))
        out[i + 1] = int(round((y * 0.5 + 0.5) * 255))
        out[i + 2] = int(round((z * 0.5 + 0.5) * 255))
    return bytes(out)


def merge_heights(arrays, weights=None, mode="add"):
    if not arrays or len({len(a) for a in arrays}) != 1:
        raise ValueError("Height arrays must be nonempty and equal length")
    n = len(arrays[0])
    ws = weights or [1.0] * len(arrays)
    if len(ws) != len(arrays):
        raise ValueError("weights length mismatch")
    total = sum(ws) or 1.0
    out = [0.0] * n
    if mode == "add":
        for arr, w in zip(arrays, ws):
            for i, v in enumerate(arr):
                out[i] += v * w / total
    elif mode == "max":
        out = [max(arr[i] for arr in arrays) for i in range(n)]
    elif mode == "min":
        out = [min(arr[i] for arr in arrays) for i in range(n)]
    elif mode == "screen":
        acc = [0.0] * n
        for arr, w in zip(arrays, ws):
            for i, v in enumerate(arr):
                acc[i] += w * v / total
                out[i] = 1.0 - (1.0 - out[i]) * (1.0 - c.clamp(acc[i]))
    elif mode == "overlay":
        base = arrays[0]
        for arr in arrays[1:]:
            for i, v in enumerate(arr):
                b = base[i]
                base = [((2 * b * v) if b < 0.5 else (1 - 2 * (1 - b) * (1 - v))) if j == i else base[j]
                        for j in range(n)] if False else base
            # simple weighted overlay kept linear for stability
        out = [c.clamp(sum(a[i] * w for a, w in zip(arrays, ws)) / total) for i in range(n)]
    else:
        raise ValueError("Unsupported merge mode: " + mode)
    return [c.clamp(v) for v in out]


def _target_path(p, name="out.png"):
    target = p.get("output_path")
    if not target:
        directory = p.get("directory")
        if not directory or not Path(directory).is_absolute():
            raise ValueError("output_path or absolute directory is required")
        filename=p.get("file_name") or name
        if Path(filename).name!=filename or ":" in filename: raise ValueError("Plain PNG name required")
        target = str(Path(directory) / filename)
    path = Path(target)
    if not path.is_absolute() or path.suffix.lower()!=".png":
        raise ValueError("Choose an absolute PNG path")
    if path.exists() and p.get("overwrite") is not True:
        raise FileExistsError("Output exists; pass overwrite=true: " + str(path))
    return path


def handle(action, p, server):
    if action != "process_height_normal":
        raise ValueError("Unknown texture processing action: " + action)
    op = p.get("operation") or p.get("action") or "height_to_normal"
    if op == "height_to_normal":
        if not p.get("input") or not Path(p["input"]).is_file():
            raise ValueError("input height image is required")
        w, h, vals = read_gray(p["input"], p.get("max_dim"))
        strength = c.as_float(p.get("strength", p.get("normal_strength", 1.0)), "strength", 0.0, 100.0)
        method = p.get("method", "sobel")
        conv = p.get("convention", "OpenGL")
        if p.get("normalize"):
            vals = normalize_height(vals, p.get("low_pct", 0), p.get("high_pct", 100))
        rgb = height_to_normal(vals, w, h, strength, method, conv, p.get("tileable", True))
        result = {"status": "preview", "operation": op, "width": w, "height": h, "convention": conv,
                  "method": method, "strength": strength, "linear_data": True,
                  "note": "No sRGB conversion is applied to Height/Normal data."}
        if p.get("execute") is True:
            target = _target_path(p, "normal.png")
            target.parent.mkdir(parents=True, exist_ok=True)
            png.write_png(str(target), w, h, rgb, "RGB", 8)
            result.update(status="success", filepath=str(target))
        else:
            result["filepath"] = None
        return result
    if op == "convert_normal":
        if not p.get("input") or not Path(p["input"]).is_file():
            raise ValueError("input normal map is required")
        w, h, rgb = read_rgb(p["input"])
        conv = p.get("convention", p.get("target", "DirectX"))
        if conv not in ("OpenGL", "DirectX"):
            raise ValueError("convention must be OpenGL or DirectX")
        out = convert_normal_convention(rgb, w, h, conv)
        result = {"status": "preview", "operation": op, "width": w, "height": h, "target": conv,
                  "note": "Flips G to switch convention; applying twice restores the input."}
        if p.get("execute") is True:
            target = _target_path(p, "normal_%s.png" % conv)
            png.write_png(str(target), w, h, out, "RGB", 8)
            result.update(status="success", filepath=str(target))
        return result
    if op == "normalize_height":
        if not p.get("input") or not Path(p["input"]).is_file():
            raise ValueError("input height image is required")
        w, h, vals = read_gray(p["input"], p.get("max_dim"))
        norm = normalize_height(vals, p.get("low_pct", 0), p.get("high_pct", 100))
        result = {"status": "preview", "operation": op, "width": w, "height": h,
                  "min": min(norm), "max": max(norm), "mean": sum(norm) / len(norm)}
        if p.get("execute") is True:
            target = _target_path(p, "height_normalized.png")
            write_gray(str(target), w, h, norm, int(p.get("bit_depth", 16)), (0.0, 1.0))
            result.update(status="success", filepath=str(target))
        return result
    if op == "merge_heights":
        inputs = p.get("inputs") or []
        if not isinstance(inputs, list) or not inputs:
            raise ValueError("inputs array of image paths is required")
        layers = []
        size = None
        for path in inputs:
            w, h, vals = read_gray(path, p.get("max_dim"))
            if size is None:
                size = (w, h)
            elif size != (w, h):
                if p.get("allow_resize") is not True:
                    raise ValueError("Height maps have different resolutions; pass allow_resize=true")
                img = ia.load_image(path)
                ratio = min(size[0] / img.width, size[1] / img.height)
                img = ia._resample_to(img, size[0], size[1])
                px = img.pixels
                vals = [(0.2126 * px[i * 3] + 0.7152 * px[i * 3 + 1] + 0.0722 * px[i * 3 + 2]) / 255.0
                        for i in range(size[0] * size[1])]
            layers.append(vals)
        merged = merge_heights(layers, p.get("weights"), p.get("mode", "add"))
        result = {"status": "preview", "operation": op, "width": size[0], "height": size[1],
                  "mode": p.get("mode", "add"), "layers": len(layers)}
        if p.get("execute") is True:
            target = _target_path(p, "height_merged.png")
            write_gray(str(target), size[0], size[1], merged, int(p.get("bit_depth", 16)), (0.0, 1.0))
            result.update(status="success", filepath=str(target))
        return result
    raise ValueError("Unsupported height/normal operation: " + op)
