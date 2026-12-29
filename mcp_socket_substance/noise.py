# -*- coding: utf-8 -*-
"""Deterministic procedural noise / texture algorithms (stdlib only, no global random)."""
from __future__ import annotations

import math

GENERATORS = {
    "value_noise": "Tiling value noise", "gradient_noise": "Perlin-style gradient noise",
    "fbm": "Fractal Brownian motion", "worley": "Worley / cellular noise",
    "ridged": "Ridged multifractal noise", "domain_warp": "Domain-warped fbm",
    "directional_scratches": "Directional micro scratches", "paint_chips": "Paint chip field",
    "rust_pitting": "Rust pitting field", "rain_streaks": "Vertical rain streaks",
    "oil_streaks": "Directional oil streaks", "dust_speckles": "Sparse dust speckles",
    "brushed_metal": "Brushed metal grain", "machining_lines": "Machining / lathe lines",
    "casting_noise": "Casting skin noise", "rolled_steel": "Anisotropic rolled steel grain",
    "concrete_pores": "Concrete pores", "cracked_paint": "Cracked paint network",
    "mud_deposits": "Mud deposit field", "surface_grain": "High-frequency surface grain",
}


def _h2(ix, iy, seed):
    n = (ix * 374761393 + iy * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    n = (n ^ (n >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFFFF) / 16777215.0


def _fade(t):
    return t * t * t * (t * (t * 6 - 15) + 10)


def _lerp(a, b, t):
    return a + (b - a) * t


def tile_value(x, y, period, seed):
    period = max(1, int(round(period)))
    x0, y0 = math.floor(x), math.floor(y)
    fx, fy = x - x0, y - y0
    ix0, iy0 = int(x0) % period, int(y0) % period
    ix1, iy1 = (ix0 + 1) % period, (iy0 + 1) % period
    u, v = _fade(fx), _fade(fy)
    a = _h2(ix0, iy0, seed); b = _h2(ix1, iy0, seed)
    c = _h2(ix0, iy1, seed); d = _h2(ix1, iy1, seed)
    return _lerp(_lerp(a, b, u), _lerp(c, d, u), v)


def tile_gradient(x, y, period, seed):
    period = max(1, int(round(period)))
    x0, y0 = math.floor(x), math.floor(y)
    fx, fy = x - x0, y - y0
    ix0, iy0 = int(x0) % period, int(y0) % period
    ix1, iy1 = (ix0 + 1) % period, (iy0 + 1) % period
    def grad(ix, iy, dx, dy):
        ang = _h2(ix, iy, seed) * math.tau
        return math.cos(ang) * dx + math.sin(ang) * dy
    n00 = grad(ix0, iy0, fx, fy); n10 = grad(ix1, iy0, fx - 1, fy)
    n01 = grad(ix0, iy1, fx, fy - 1); n11 = grad(ix1, iy1, fx - 1, fy - 1)
    u, v = _fade(fx), _fade(fy)
    return _lerp(_lerp(n00, n10, u), _lerp(n01, n11, u), v) * 0.7071 + 0.5


def tile_worley(x, y, period, seed):
    period = max(1, int(round(period)))
    x0, y0 = math.floor(x), math.floor(y)
    best = 9.0
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            ix = (int(x0) + ox) % period
            iy = (int(y0) + oy) % period
            px = x0 + ox + _h2(ix, iy, seed)
            py = y0 + oy + _h2(ix, iy, seed + 101)
            d = (px - x) ** 2 + (py - y) ** 2
            if d < best:
                best = d
    return min(1.0, math.sqrt(best) / 1.1)


def _clamp01(v):
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else v


def _post(v, contrast=0.5, balance=0.5, invert=False):
    v = _clamp01(v)
    if contrast != 0.5:
        v = _clamp01((v - 0.5) * (0.5 + contrast * 2.0) + 0.5)
    v = _clamp01(v + (balance - 0.5) * 0.5)
    return 1.0 - v if invert else v


def _fbm(nx, ny, freq, seed, octaves, lacunarity, gain, ridged=False):
    amp, total, norm = 1.0, 0.0, 0.0
    f = max(1, int(round(freq)))
    for o in range(octaves):
        val = tile_gradient(nx * f, ny * f, f, seed + o * 31) if (o % 2 == 0) else tile_value(nx * f, ny * f, f, seed + o * 31)
        if ridged:
            val = 1.0 - abs(val * 2.0 - 1.0)
        total += val * amp
        norm += amp
        amp *= gain
        f = max(1, int(round(f * lacunarity)))
    return total / norm if norm else 0.0


def _algo_value(name, nx, ny, p, seed):
    freq = p["frequency"]; octaves = p["octaves"]; lac = p["lacunarity"]; gain = p["gain"]
    direction = p["direction"]; density = p["density"]; threshold = p["threshold"]; distortion = p["distortion"]
    if name == "value_noise":
        return tile_value(nx * freq, ny * freq, freq, seed)
    if name == "gradient_noise":
        return tile_gradient(nx * freq, ny * freq, freq, seed)
    if name == "fbm":
        return _fbm(nx, ny, freq, seed, octaves, lac, gain)
    if name == "ridged":
        return _fbm(nx, ny, freq, seed, octaves, lac, gain, ridged=True)
    if name == "worley":
        return 1.0 - tile_worley(nx * freq, ny * freq, freq, seed)
    if name == "domain_warp":
        wx = _fbm(nx, ny, freq, seed + 7, 3, lac, gain) - 0.5
        wy = _fbm(nx, ny, freq, seed + 19, 3, lac, gain) - 0.5
        return _fbm(nx + wx * distortion * 0.35, ny + wy * distortion * 0.35, freq, seed + 3, octaves, lac, gain)
    if name == "surface_grain":
        return tile_value(nx * freq * 4, ny * freq * 4, max(1, freq * 4), seed)
    if name == "brushed_metal":
        return 0.7 * tile_value(ny * freq * 18, nx * freq * 0.35, freq, seed) + 0.3 * tile_value(nx * freq, ny * freq, freq, seed + 5)
    if name == "rolled_steel":
        return _fbm(nx * 0.35, ny * 1.2, freq, seed, octaves, lac, gain)
    if name == "casting_noise":
        return 0.55 * _fbm(nx, ny, freq, seed, octaves, lac, gain) + 0.45 * (1.0 - tile_worley(nx * freq * 1.5, ny * freq * 1.5, max(1, int(freq * 1.5)), seed + 11))
    if name == "machining_lines":
        return 0.5 + 0.5 * math.sin((nx * math.cos(direction * math.tau) + ny * math.sin(direction * math.tau)) * freq * math.tau * 2 + _h2(int(ny * freq), 0, seed) * 2.0)
    if name == "directional_scratches":
        # thin lines running along direction, sparse across perpendicular axis
        ang = direction * math.tau
        along = nx * math.cos(ang) + ny * math.sin(ang)
        across = -nx * math.sin(ang) + ny * math.cos(ang)
        cell = math.floor(across * freq * 6)
        jitter = _h2(cell, 1, seed)
        line = abs((across * freq * 6) - (cell + 0.5 + (jitter - 0.5) * 0.6))
        width = max(0.01, 0.5 - threshold * 0.45)
        base = 1.0 - _clamp01(line / width)
        break_up = tile_value(along * freq * 2, across * freq * 2, max(1, int(freq * 2)), seed + 3)
        return base * _clamp01(break_up * (0.5 + density))
    if name == "paint_chips":
        f = _fbm(nx + 0.08 * math.sin(ny * 18), ny + 0.08 * math.sin(nx * 18), freq, seed, octaves, lac, gain)
        return _clamp01((f - (1.0 - threshold)) * 8.0)
    if name == "rust_pitting":
        w = tile_worley(nx * freq * 1.7, ny * freq * 1.7, max(1, int(freq * 1.7)), seed)
        f = _fbm(nx, ny, freq, seed + 3, octaves, lac, gain)
        return _clamp01((f * 0.55 + (1.0 - w) * 0.65 - (0.75 - threshold * 0.5)) * 4.0)
    if name == "rain_streaks":
        streak = tile_value(nx * freq * 7, ny * freq * 0.35, max(1, int(freq * 7)), seed)
        gate = tile_value(nx * freq * 3, ny * freq * 0.25, max(1, int(freq * 3)), seed + 17)
        return _clamp01((streak * 0.7 + gate * 0.5 - (1.05 - density * 0.7)) * 3.0)
    if name == "oil_streaks":
        return _clamp01((_fbm(nx, ny * 0.4, freq, seed, octaves, lac, gain) * 0.65 + tile_value(nx * freq * 2, ny * freq * 0.5, max(1, int(freq * 2)), seed + 5) * 0.55 - (0.85 - density * 0.5)) * 2.5)
    if name == "dust_speckles":
        w = tile_worley(nx * freq * 2.5, ny * freq * 2.5, max(1, int(freq * 2.5)), seed)
        return 1.0 if w < max(0.02, density * 0.35) else 0.0
    if name == "concrete_pores":
        w = tile_worley(nx * freq * 1.9, ny * freq * 1.9, max(1, int(freq * 1.9)), seed)
        f = _fbm(nx, ny, freq * 2, seed + 1, 3, lac, gain)
        return _clamp01((1.0 - w) * 0.8 + f * 0.35 - (1.1 - threshold * 0.5))
    if name == "cracked_paint":
        w1 = tile_worley(nx * freq, ny * freq, freq, seed)
        w2 = tile_worley(nx * freq * 2 + 0.3, ny * freq * 2 + 0.7, max(1, int(freq * 2)), seed + 9)
        return _clamp01((1.0 - min(w1, w2) * 2.2) * (0.6 + density))
    if name == "mud_deposits":
        f = _fbm(nx, ny, freq, seed, octaves, lac, gain)
        w = tile_worley(nx * freq * 2, ny * freq * 2, max(1, int(freq * 2)), seed + 2)
        return _clamp01((f * 0.65 + (1.0 - w) * 0.35 - (0.95 - density * 0.55)) * 3.0)
    raise ValueError("Unknown generator: " + name)


def generate_values(name, width, height, params=None, progress=None, cancel=None):
    """Return list[float] in 0..1, deterministic, row-major. Supports progress/cancel."""
    if name not in GENERATORS:
        raise ValueError("Unknown generator: %s. Available: %s" % (name, ", ".join(sorted(GENERATORS))))
    width, height = int(width), int(height)
    if width <= 0 or height <= 0 or width * height > 16_777_216:
        raise ValueError("Invalid dimensions or memory limit exceeded (max 4096x4096)")
    p = {"frequency": 4.0, "octaves": 4, "lacunarity": 2.0, "gain": 0.5, "contrast": 0.5,
         "balance": 0.5, "direction": 0.0, "distortion": 0.5, "density": 0.5, "threshold": 0.5,
         "invert": False}
    if params:
        for k, v in params.items():
            if k == "seed":
                continue
            if k not in p:
                raise ValueError("Unknown procedural parameter: " + k)
            if k in ("invert",):
                p[k] = bool(v)
            elif k in ("octaves",):
                p[k] = max(1, min(8, int(v)))
            elif k in ("frequency", "lacunarity", "gain", "distortion"):
                p[k] = float(v)
            else:
                p[k] = min(1.0, max(0.0, float(v)))
    if p["frequency"] <= 0 or p["lacunarity"] <= 0 or p["gain"] <= 0:
        raise ValueError("frequency, lacunarity and gain must be positive")
    seed = int(params.get("seed", 0)) if params else 0
    values = [0.0] * (width * height)
    for y in range(height):
        if cancel and cancel():
            raise InterruptedError("Procedural generation cancelled")
        if progress and (y % 16 == 0 or y == height - 1):
            progress(int(100 * (y + 1) / height), "row %d/%d" % (y + 1, height))
        ny = y / float(height)
        base = y * width
        for x in range(width):
            val = _algo_value(name, x / float(width), ny, p, seed)
            values[base + x] = _post(val, p["contrast"], p["balance"], p["invert"])
    return values
