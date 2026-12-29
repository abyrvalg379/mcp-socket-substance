# -*- coding: utf-8 -*-
"""Image metrics 2.0: MAE, MSE, PSNR, SSIM, palettes, heatmap and seam analysis (pure Python)."""
from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

from . import common as c, image_analysis as ia, png_utils as png


def _load(path, max_dim=None):
    img = ia.load_image(path)
    if max_dim and max(img.width, img.height) > max_dim:
        img = ia._resample(img, max_dim)
    return img


def _same_size(a, b):
    return a.width == b.width and a.height == b.height


def _resample_to(img, w, h):
    return ia._resample_to(img, w, h)


def mae_mse_psnr(a, b, mask=None):
    n = a.width * a.height
    mae = 0.0; mse = 0.0; mx = 0; count = 0
    for i in range(n):
        if mask is not None and not mask[i]:
            continue
        for k in range(3):
            d = abs(a.pixels[i * 3 + k] - b.pixels[i * 3 + k])
            mae += d
            mse += d * d
            if d > mx:
                mx = d
        count += 3
    mae = mae / count if count else 0.0
    mse = mse / count if count else 0.0
    psnr = 20.0 * math.log10(255.0 / math.sqrt(mse)) if mse > 0 else float("inf")
    return {"mae": round(mae, 5), "mse": round(mse, 5), "psnr": (None if math.isinf(psnr) else round(psnr, 4)),
            "max_abs_diff": mx, "pixels": count // 3}


def _luma(img, i):
    p = img.pixels
    return 0.2126 * p[i * 3] + 0.7152 * p[i * 3 + 1] + 0.0722 * p[i * 3 + 2]


def ssim(a, b, win=8):
    """Global SSIM over luma computed as mean of overlapping 8x8 block SSIM values."""
    if not _same_size(a, b):
        raise ValueError("SSIM requires equal dimensions")
    w, h = a.width, a.height
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    scores = []
    for oy in range(0, h, win):
        for ox in range(0, w, win):
            xs = range(ox, min(w, ox + win)); ys = range(oy, min(h, oy + win))
            n = len(xs) * len(ys)
            if n < 4:
                continue
            sa = sb = saa = sbb = sab = 0.0
            for y in ys:
                for x in xs:
                    va, vb = _luma(a, y * w + x), _luma(b, y * w + x)
                    sa += va; sb += vb; saa += va * va; sbb += vb * vb; sab += va * vb
            ma, mb = sa / n, sb / n
            va = saa / n - ma * ma; vb = sbb / n - mb * mb; cov = sab / n - ma * mb
            s = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
            scores.append(s)
    return round(sum(scores) / len(scores), 6) if scores else 0.0


def histogram(img, bins=16):
    out = {"r": [0] * bins, "g": [0] * bins, "b": [0] * bins, "luma": [0] * bins}
    n = img.width * img.height
    for i in range(n):
        r, g, b = img.pixels[i * 3:i * 3 + 3]
        out["r"][min(bins - 1, r * bins // 256)] += 1
        out["g"][min(bins - 1, g * bins // 256)] += 1
        out["b"][min(bins - 1, b * bins // 256)] += 1
        l = int(0.2126 * r + 0.7152 * g + 0.0722 * b)
        out["luma"][min(bins - 1, l * bins // 256)] += 1
    return {k: [round(v / n, 4) for v in vals] for k, vals in out.items()}


def dominant_colors(img, count=5):
    q = Counter()
    for i in range(img.width * img.height):
        r, g, b = img.pixels[i * 3:i * 3 + 3]
        q[(r >> 4, g >> 4, b >> 4)] += 1
    n = img.width * img.height
    rows = []
    for (r, g, b), cnt in q.most_common(count):
        rows.append({"rgb": [r * 16 + 8, g * 16 + 8, b * 16 + 8], "fraction": round(cnt / n, 4)})
    return rows


def palette_similarity(c1, c2):
    if not c1 or not c2:
        return 0.0
    if c1 == c2:
        return 1.0
    def dist(a, b):
        return math.sqrt(sum((float(a[k]) - float(b[k])) ** 2 for k in range(3))) / 441.67
    def weighted(src, dst):
        total = 0.0
        weight = 0.0
        for x in src[:5]:
            best = min(1.0 - dist(x["rgb"], y["rgb"]) for y in dst[:5])
            total += best * float(x["fraction"])
            weight += float(x["fraction"])
        return total / weight if weight else 0.0
    return round((weighted(c1, c2) + weighted(c2, c1)) / 2.0, 4)


def local_metrics(img):
    w, h = img.width, img.height
    lum = [_luma(img, i) for i in range(w * h)]
    mean = sum(lum) / len(lum)
    std = (sum((v - mean) ** 2 for v in lum) / len(lum)) ** 0.5
    sharp = 0.0; cnt = 0
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            i = y * w + x
            lap = 4 * lum[i] - lum[i - 1] - lum[i + 1] - lum[i - w] - lum[i + w]
            sharp += lap * lap; cnt += 1
    # seam continuity: mean edge jump vs mean interior neighbour jump
    if w < 2 or h < 2:
        seam = 0.0
    else:
        edge = 0.0
        for y in range(h):
            edge += abs(lum[y * w] - lum[y * w + w - 1])
        for x in range(w):
            edge += abs(lum[x] - lum[(h - 1) * w + x])
        edge /= (w + h)
        inner = 0.0; ic = 0
        for y in range(h):
            for x in range(w - 1):
                inner += abs(lum[y * w + x] - lum[y * w + x + 1]); ic += 1
        inner = inner / ic if ic else 0.0
        seam = round(abs(edge - inner) / 255.0, 5)
    return {"mean_luma": round(mean, 3), "contrast_std": round(std, 3),
            "sharpness_laplacian": round(sharp / max(1, cnt), 3),
            "uniformity": round(1.0 - min(1.0, std / 64.0), 4),
            "seam_discontinuity": seam}


def _mask_array(mask_path, w, h):
    m = _load(mask_path)
    if not _same_size(m, type("S", (), {"width": w, "height": h})()):
        m = _resample_to(m, w, h)
    out = []
    for i in range(w * h):
        lum = _luma(m, i)
        out.append(lum > 16)
    return out


def compare_paths(a_path, b_path, p=None):
    p = p or {}
    a, b = _load(a_path, p.get("max_dim")), _load(b_path, p.get("max_dim"))
    resized = False
    if not _same_size(a, b):
        if p.get("allow_resize", True) is False:
            raise ValueError("Image dimensions differ; pass allow_resize=true or compare statistics")
        w, h = min(a.width, b.width), min(a.height, b.height)
        a_all, b_all = _load(a_path, p.get("max_dim")), _load(b_path, p.get("max_dim"))
        a, b = _resample_to(a_all, w, h), _resample_to(b_all, w, h)
        resized = True
    mask = None
    if p.get("mask_path"):
        if not Path(p["mask_path"]).is_file():
            raise ValueError("mask_path not found")
        mask = _mask_array(p["mask_path"], a.width, a.height)
    m = mae_mse_psnr(a, b, mask)
    if resized and p.get("allow_resize", True) is not False and not p.get("force_pixel_compare"):
        # different aspect/resolution: report stats separately and warn spatial comparison is approximate
        p["_unmatched"] = True
    out = {"status": "success", "dimensions": [a.width, a.height],
           "spatial_comparison_valid": not resized or bool(p.get("force_pixel_compare")),
           "mae": m["mae"], "mse": m["mse"], "psnr": m["psnr"], "max_abs_diff": m["max_abs_diff"],
           "ssim": ssim(a, b), "threshold": int(p.get("threshold", 8)),
           "palette_a": dominant_colors(a), "palette_b": dominant_colors(b),
           "palette_similarity": palette_similarity(dominant_colors(a), dominant_colors(b)),
           "local_a": local_metrics(a), "local_b": local_metrics(b),
           "source": "file_or_screenshot", "linear_pbr_values": False,
           "note": "Pixel metrics compare spatially aligned images. For different views/resolutions use palette/local statistics; statistical similarity is not semantic material equivalence."}
    if resized and not p.get("force_pixel_compare"):
        out["warning"] = "Dimensions differed; images were resized for comparison. Spatial metrics are approximate."
    # diff/heatmap
    diff_path = p.get("diff_path") or p.get("heatmap_path")
    if diff_path:
        if not Path(diff_path).is_absolute():
            raise ValueError("diff_path/heatmap_path must be absolute")
        if Path(diff_path).exists() and p.get("overwrite") is not True:
            raise FileExistsError("Diff/heatmap exists; pass overwrite=true")
        rgb = bytearray(a.width * a.height * 3)
        for i in range(a.width * a.height):
            d = max(abs(a.pixels[i * 3 + k] - b.pixels[i * 3 + k]) for k in range(3))
            rgb[i * 3:i * 3 + 3] = bytes((min(255, d * 3), max(0, 80 - d // 2), 255 - min(255, d * 1)))
        png.write_png(diff_path, a.width, a.height, bytes(rgb), "RGB", 8)
        out["diff_path" if p.get("diff_path") else "heatmap_path"] = diff_path
    if p.get("report_path"):
        rp = Path(p["report_path"])
        if not rp.is_absolute():
            raise ValueError("report_path must be absolute")
        if rp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Report exists; pass overwrite=true")
        import json
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        out["report_path"] = str(rp)
    return out


def analyze_texture_maps(p):
    path = p.get("path") or p.get("input")
    if not path or not Path(path).is_file():
        raise ValueError("path to texture image is required")
    img = _load(path, p.get("max_dim"))
    local = local_metrics(img)
    result = {"status": "success", "file": str(Path(path).resolve()), "dimensions": [img.width, img.height],
              "histogram_16": histogram(img, 16), "dominant_colors": dominant_colors(img),
              "local": local, "seam_discontinuity": local["seam_discontinuity"],
              "uniformity": local["uniformity"], "linear_data": True,
              "note": "Texture-map statistics are computed from the decoded pixel data. Roughness/Metallic channel comparison assumes a channel-packed or grayscale map and is statistical, not a project audit."}
    if p.get("detail") == "summary":
        result = {k: result[k] for k in ("status", "file", "dimensions", "histogram_16", "dominant_colors", "uniformity", "seam_discontinuity")}
    return result


def handle(action, p, server):
    if action == "analyze_texture_maps":
        return analyze_texture_maps(p)
    if action == "compare_reference":
        a, b = p.get("reference") or p.get("a"), p.get("image") or p.get("b")
        if not a or not b:
            raise ValueError("reference and image paths are required")
        return compare_paths(a, b, p)
    raise ValueError("Unknown image metrics action: " + action)
