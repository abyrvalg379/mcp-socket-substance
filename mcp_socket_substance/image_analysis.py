# -*- coding: utf-8 -*-
"""Local image analysis: stdlib PNG decoder/encoder, optional lazy QImage fallback."""
from __future__ import annotations

import hashlib
import math
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import common as c


class ImageData:
    __slots__ = ("width", "height", "pixels", "alpha", "source_format")

    def __init__(self, width: int, height: int, pixels: bytes, alpha: Optional[bytes] = None,
                 source_format: str = "PNG-RGB"):
        self.width, self.height = int(width), int(height)
        self.pixels = pixels  # RGB bytes
        self.alpha = alpha    # optional alpha bytes (0..255)
        self.source_format = source_format


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_stdlib(path: Path) -> ImageData:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG file")
    pos, idat, palette = 8, [], None
    width = height = depth = color_type = interlace = None
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, depth, color_type, _comp, _flt, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"IDAT":
            idat.append(chunk)
        elif ctype == b"IEND":
            break
    if None in (width, height, depth, color_type) or interlace != 0:
        raise ValueError("Unsupported PNG header (interlaced PNG requires Qt)")
    if depth not in (8, 16):
        raise ValueError("Unsupported PNG bit depth: %s" % depth)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ValueError("Unsupported PNG color type")
    bpp = channels * (depth // 8)
    if not 0<width*height<=67108864:
        raise ValueError("Image too large")
    expected = (width*bpp+1)*height
    decoder = zlib.decompressobj()
    raw = decoder.decompress(b"".join(idat),expected+1)
    if not decoder.eof or len(raw)!=expected:
        raise ValueError("Invalid PNG size")
    stride = width * bpp
    rows, prev = [], bytearray(stride)
    off = 0
    for _ in range(height):
        if off >= len(raw):
            raise ValueError("Truncated PNG data")
        ftype = raw[off]
        off += 1
        row = bytearray(raw[off:off + stride])
        off += stride
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                upleft = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(left, prev[i], upleft)) & 0xFF
        elif ftype != 0:
            raise ValueError("Unsupported PNG filter")
        rows.append(row)
        prev = row
    step = depth // 8
    rgb = bytearray(width * height * 3)
    alpha = bytearray(width * height) if color_type in (4, 6, 3) else None
    o = 0
    for y, row in enumerate(rows):
        for x in range(width):
            base = x * bpp
            if color_type == 0:
                v = row[base]
                r = g = b = v
                a = 255
            elif color_type == 4:
                v = row[base]
                r = g = b = v
                a = row[base + step]
            elif color_type == 2:
                r, g, b = row[base], row[base + step], row[base + 2 * step]
                a = 255
            elif color_type == 6:
                r, g, b, a = row[base], row[base + step], row[base + 2 * step], row[base + 3 * step]
            else:
                idx = row[base]
                r, g, b = (palette[idx * 3:idx * 3 + 3] if palette and idx * 3 + 3 <= len(palette) else (0, 0, 0))
                a = 255
            rgb[o] = r; rgb[o + 1] = g; rgb[o + 2] = b
            if alpha is not None:
                alpha[x + y * width] = a
            o += 3
    return ImageData(width, height, bytes(rgb), bytes(alpha) if alpha is not None else None,
                     "PNG-%d" % color_type)


def _decode_with_qimage(path: Path) -> ImageData:
    try:
        from PySide6 import QtGui  # lazy, optional
    except Exception:
        try:
            from PySide2 import QtGui  # type: ignore
        except Exception as exc:
            raise ValueError("Image format requires PySide6/Qt, which is unavailable: %s" % path.suffix) from exc
    img = QtGui.QImage(str(path))
    if img.isNull():
        raise ValueError("Cannot decode image: %s" % path)
    img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    raw = bytes(ptr)
    rgb = bytearray(w * h * 3)
    alpha = bytearray(w * h)
    for i in range(w * h):
        rgb[i * 3:i * 3 + 3] = raw[i * 4:i * 4 + 3]
        alpha[i] = raw[i * 4 + 3]
    return ImageData(w, h, bytes(rgb), bytes(alpha), "QImage")


def load_image(path: str) -> ImageData:
    p = Path(path)
    if not p.is_file():
        raise ValueError("Image file not found: %s" % path)
    if p.suffix.lower() == ".png":
        try:
            return _decode_png_stdlib(p)
        except ValueError as exc:
            if "requires Qt" not in str(exc) and "interlaced" not in str(exc).lower() and "bit depth" not in str(exc).lower():
                raise
    return _decode_with_qimage(p)


def write_png(path: str, width: int, height: int, rgb: bytes) -> str:
    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * width * 3:(y + 1) * width * 3])
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)
    return str(path)


def _resample(img: ImageData, max_dim: Optional[int]) -> ImageData:
    if not max_dim or max(img.width, img.height) <= max_dim:
        return img
    ratio = max(img.width, img.height) / float(max_dim)
    nw, nh = max(1, int(img.width / ratio)), max(1, int(img.height / ratio))
    rgb = bytearray(nw * nh * 3)
    alpha = bytearray(nw * nh) if img.alpha is not None else None
    for y in range(nh):
        sy = min(img.height - 1, int(y * ratio))
        for x in range(nw):
            sx = min(img.width - 1, int(x * ratio))
            si = (sy * img.width + sx) * 3
            di = (y * nw + x) * 3
            rgb[di:di + 3] = img.pixels[si:si + 3]
            if alpha is not None:
                alpha[y * nw + x] = img.alpha[sy * img.width + sx]
    return ImageData(nw, nh, bytes(rgb), bytes(alpha) if alpha is not None else None, img.source_format + "-downsampled")


def _crop(img: ImageData, region: Optional[dict]) -> Tuple[ImageData, dict]:
    if not region:
        return img, {"x": 0, "y": 0, "width": img.width, "height": img.height}
    if not isinstance(region, dict):
        raise ValueError("region must be an object {x,y,width,height} in normalized 0..1 or use_pixels")
    use_pixels = region.get("pixels") is True
    if use_pixels:
        x, y, w, h = (int(region.get(k, 0)) for k in ("x", "y", "width", "height"))
    else:
        x = int(c.unit(region.get("x", 0.0), "x") * img.width)
        y = int(c.unit(region.get("y", 0.0), "y") * img.height)
        w = int(c.unit(region.get("width", 1.0), "width") * img.width)
        h = int(c.unit(region.get("height", 1.0), "height") * img.height)
    x, y = max(0, min(img.width - 1, x)), max(0, min(img.height - 1, y))
    w, h = max(1, min(img.width - x, w)), max(1, min(img.height - y, h))
    rgb = bytearray(w * h * 3)
    alpha = bytearray(w * h) if img.alpha is not None else None
    for row in range(h):
        si = ((y + row) * img.width + x) * 3
        di = row * w * 3
        rgb[di:di + w * 3] = img.pixels[si:si + w * 3]
        if alpha is not None:
            alpha[row * w:(row + 1) * w] = img.alpha[(y + row) * img.width + x:(y + row) * img.width + x + w]
    return ImageData(w, h, bytes(rgb), bytes(alpha) if alpha is not None else None, img.source_format), \
        {"x": x, "y": y, "width": w, "height": h, "pixels": use_pixels}


def analyze_image(path: str, p: Optional[dict] = None) -> dict:
    p = p or {}
    img = load_image(path)
    original_size=[img.width,img.height]
    region = p.get("region")
    img, used_region = _crop(img, region)
    img = _resample(img, p.get("max_dim"))
    w, h, pix, alpha = img.width, img.height, img.pixels, img.alpha
    exclude_bg = p.get("exclude_background") is True and alpha is not None and p.get("background_mask") != "ignore"
    n = w * h
    hist = [0] * 256
    r_hist, g_hist, b_hist = [0] * 256, [0] * 256, [0] * 256
    sum_r = sum_g = sum_b = sum_luma = sum_sat = sum_sq = 0.0
    mn, mx = 255.0, 0.0
    over = crushed = count = 0
    values = []
    for i in range(n):
        a = alpha[i] if alpha is not None else 255
        if exclude_bg and a == 0:
            continue
        r, g, b = pix[i * 3], pix[i * 3 + 1], pix[i * 3 + 2]
        luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
        mx_ch, mn_ch = max(r, g, b), min(r, g, b)
        sat = 0.0 if mx_ch == 0 else (mx_ch - mn_ch) / mx_ch
        r_hist[r] += 1; g_hist[g] += 1; b_hist[b] += 1; hist[int(luma)] += 1
        sum_r += r; sum_g += g; sum_b += b; sum_luma += luma; sum_sat += sat; sum_sq += luma * luma
        mn = min(mn, luma); mx = max(mx, luma)
        if luma >= 250: over += 1
        if luma <= 5: crushed += 1
        count += 1
        if p.get("values") is True and len(values) < 4096:
            values.append(round(luma / 255.0, 4))
    if count == 0:
        raise ValueError("No foreground pixels to analyze")
    mean_luma = sum_luma / count
    variance = max(0.0, sum_sq / count - mean_luma * mean_luma)
    # detail: mean absolute luma difference to right/bottom neighbours (exclude bg pairs)
    detail_sum, detail_n = 0.0, 0
    for y in range(h):
        for x in range(w):
            i = y * w + x
            if exclude_bg and alpha[i] == 0:
                continue
            base = 0.2126 * pix[i * 3] + 0.7152 * pix[i * 3 + 1] + 0.0722 * pix[i * 3 + 2]
            if x + 1 < w and (not exclude_bg or alpha[i + 1] != 0):
                j = i + 1
                v = 0.2126 * pix[j * 3] + 0.7152 * pix[j * 3 + 1] + 0.0722 * pix[j * 3 + 2]
                detail_sum += abs(v - base); detail_n += 1
            if y + 1 < h and (not exclude_bg or alpha[i + w] != 0):
                j = i + w
                v = 0.2126 * pix[j * 3] + 0.7152 * pix[j * 3 + 1] + 0.0722 * pix[j * 3 + 2]
                detail_sum += abs(v - base); detail_n += 1
    dist = [round(sum(hist[k:k + 16]) / count, 4) for k in range(0, 256, 16)]
    return {
        "file": str(Path(path).resolve()), "dimensions": original_size,
        "analyzed_dimensions": [w, h], "region": used_region, "pixels_analyzed": count,
        "source": "viewport_or_file_screenshot", "linear_pbr_values": False,
        "mean_luma": round(mean_luma, 3), "min_luma": round(mn, 3), "max_luma": round(mx, 3),
        "contrast_std": round(math.sqrt(variance), 3),
        "overexposed_percent": round(100.0 * over / count, 3),
        "crushed_shadows_percent": round(100.0 * crushed / count, 3),
        "mean_rgb": [round(sum_r / count, 3), round(sum_g / count, 3), round(sum_b / count, 3)],
        "mean_saturation": round(sum_sat / count, 4),
        "detail_score": round(detail_sum / detail_n, 3) if detail_n else 0.0,
        "histogram_16": dist, "histogram": hist if p.get("full_histogram") is True else None,
        "channel_histograms": {"r": r_hist, "g": g_hist, "b": b_hist} if p.get("full_histogram") is True else None,
        "values_sample": values if p.get("values") is True else None,
        "note": "Screenshot/viewport analysis is display-referred; do not treat lit viewport colors as linear PBR channel data.",
    }


def compare_images(path_a: str, path_b: str, p: Optional[dict] = None) -> dict:
    p = p or {}
    a, b = load_image(path_a), load_image(path_b)
    if (a.width, a.height) != (b.width, b.height):
        max_dim = min(1024, max(a.width, a.height, b.width, b.height))
        a, b = _resample(a, max_dim), _resample(b, max_dim)
        if (a.width, a.height) != (b.width, b.height):
            # nearest resize b to a's size
            b = _resample_to(b, a.width, a.height)
    threshold = int(p.get("threshold", 8))
    if not 0 <= threshold <= 255:
        raise ValueError("threshold must be 0..255")
    w, h = a.width, a.height
    n = w * h
    changed = 0
    abs_sum = 0
    max_diff = 0
    diff_rgb = bytearray(n * 3)
    for i in range(n):
        dr = abs(a.pixels[i * 3] - b.pixels[i * 3])
        dg = abs(a.pixels[i * 3 + 1] - b.pixels[i * 3 + 1])
        db = abs(a.pixels[i * 3 + 2] - b.pixels[i * 3 + 2])
        d = max(dr, dg, db)
        abs_sum += dr + dg + db
        max_diff = max(max_diff, d)
        if d > threshold:
            changed += 1
            diff_rgb[i * 3:i * 3 + 3] = bytes((min(255, 80 + d), min(255, d * 2), 60))
        else:
            v = int(0.2126 * a.pixels[i * 3] + 0.7152 * a.pixels[i * 3 + 1] + 0.0722 * a.pixels[i * 3 + 2]) // 4
            diff_rgb[i * 3:i * 3 + 3] = bytes((v, v, v))
    result = {
        "a": str(Path(path_a).resolve()), "b": str(Path(path_b).resolve()),
        "dimensions": [w, h], "threshold": threshold,
        "changed_pixels": changed, "changed_percent": round(100.0 * changed / n, 3),
        "mean_abs_diff_rgb": round(abs_sum / (3.0 * n), 3), "max_channel_diff": max_diff,
        "identical": changed == 0 and max_diff == 0,
        "source": "screenshot_or_file", "linear_pbr_values": False,
    }
    out = p.get("diff_path")
    if out:
        out_path = Path(out)
        if out_path.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Diff map exists; use overwrite=true: " + str(out_path))
        result["diff_map"] = write_png(str(out_path), w, h, bytes(diff_rgb))
    else:
        result["diff_map"] = None
    return result


def _resample_to(img: ImageData, nw: int, nh: int) -> ImageData:
    rgb = bytearray(nw * nh * 3)
    alpha = bytearray(nw * nh) if img.alpha is not None else None
    for y in range(nh):
        sy = min(img.height - 1, int(y * img.height / nh))
        for x in range(nw):
            sx = min(img.width - 1, int(x * img.width / nw))
            si, di = (sy * img.width + sx) * 3, (y * nw + x) * 3
            rgb[di:di + 3] = img.pixels[si:si + 3]
            if alpha is not None:
                alpha[y * nw + x] = img.alpha[sy * img.width + sx]
    return ImageData(nw, nh, bytes(rgb), bytes(alpha) if alpha is not None else None, img.source_format)


def make_test_png(path: str, width: int, height: int, pattern: str = "gradient") -> str:
    rgb = bytearray(width * height * 3)
    for y in range(height):
        for x in range(width):
            i = (y * width + x) * 3
            if pattern == "gradient":
                r, g, b = int(255 * x / max(1, width - 1)), int(255 * y / max(1, height - 1)), 128
            elif pattern == "black":
                r = g = b = 0
            elif pattern == "white":
                r = g = b = 255
            elif pattern == "checker":
                r = g = b = 255 if (x // 8 + y // 8) % 2 else 20
            else:
                r, g, b = (x * 37) % 256, (y * 53) % 256, ((x + y) * 17) % 256
            rgb[i], rgb[i + 1], rgb[i + 2] = r, g, b
    return write_png(path, width, height, bytes(rgb))


def handle(action: str, p: dict) -> dict:
    if action == "analyze_image":
        path = p.get("path") or p.get("filepath")
        if not path:
            raise ValueError("path is required")
        result = analyze_image(path, p)
        out = p.get("report_path")
        if out:
            op = Path(out)
            if op.exists() and p.get("overwrite") is not True:
                raise FileExistsError("Report exists; use overwrite=true")
            import json
            op.parent.mkdir(parents=True, exist_ok=True)
            op.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            result["report_path"] = str(op)
        if p.get("detail") == "summary":
            return {k: result[k] for k in ("file", "dimensions", "mean_luma", "contrast_std", "overexposed_percent",
                                           "crushed_shadows_percent", "mean_rgb", "mean_saturation", "detail_score")}
        return result
    if action == "compare_images":
        a, b = p.get("a") or p.get("before"), p.get("b") or p.get("after")
        if not a or not b:
            raise ValueError("a and b image paths are required")
        return compare_images(a, b, p)
    raise ValueError("Unknown image analysis action: " + action)
