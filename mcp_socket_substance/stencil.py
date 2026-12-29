# -*- coding: utf-8 -*-
"""Local stencil / technical marking generator (pure Python bitmap font + shapes)."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

from . import common as c
from . import png_utils as png

# 5x7 glyph rows packed as 7 hex nibbles (bit 4 = left pixel). Uppercase maps to itself.
_G = {
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0E11101010110E", "D": "1C12111111121C",
    "E": "1F10101E10101F", "F": "1F10101E101010", "G": "0E11101711110E", "H": "1111111F111111",
    "I": "0E04040404040E", "J": "0702020202120C", "K": "11121418141211", "L": "1010101010101F",
    "M": "111B1515111111", "N": "11191915131311", "O": "0E11111111110E", "P": "1E11111E101010",
    "Q": "0E11111115120D", "R": "1E11111E141211", "S": "0F10100E01011E", "T": "1F040404040404",
    "U": "1111111111110E", "V": "11111111110A04", "W": "1111111515150A", "X": "11110A040A1111",
    "Y": "11110A04040404", "Z": "1F01020408101F",
    "0": "0E11131519110E", "1": "040C040404040E", "2": "0E11010204081F", "3": "1E01010E01011E",
    "4": "02060A121F0202", "5": "1F101E0101110E", "6": "0608101E11110E", "7": "1F010204080808",
    "8": "0E11110E11110E", "9": "0E11110F01020C",
    "А": "0E11111F111111", "Б": "1F10101E11110E", "В": "1E11111E11111E", "Г": "1F101010101010",
    "Д": "060A0A0A0A1F11", "Е": "1F10101E10101F", "Ж": "1515150E151515", "З": "1E01010E01011E",
    "И": "11111315191111", "Й": "0A111113151911", "К": "11121418141211", "Л": "07090909091111",
    "М": "111B1515111111", "Н": "1111111F111111", "О": "0E11111111110E", "П": "1F111111111111",
    "Р": "1E11111E101010", "С": "0E11101010110E", "Т": "1F040404040404", "У": "11110A04081010",
    "Ф": "040E1515150E04", "Х": "11110A040A1111", "Ц": "11111111111F01", "Ч": "1111110F010101",
    "Ш": "1515151515151F", "Щ": "15151515151F01", "Ъ": "1818181E19190E", "Ы": "1111111D15150E",
    "Ь": "10101E11111E00", "Э": "0E01010701010E", "Ю": "1215151D151512", "Я": "0F11110F050911",
    "-": "0000001F000000", ".": "00000000000C0C", "/": "00010204081000", ":": "000C0C000C0C00",
    "_": "0000000000001F", "+": "0004041F040400", "=": "00001F001F0000", "*": "0004150E150400",
    "(": "02040808080402", ")": "08040202020408", "[": "0E08080808080E", "]": "0E02020202020E",
    "%": "11020404081011", "!": "04040404040004", "?": "0E110102040004", "#": "0A1F0A0A1F0A00",
}


def _glyph(ch):
    up = ch.upper()
    if up in _G:
        return _G[up]
    ch2 = ch.upper() if ch.upper() in _G else None
    return _G.get(up) or _G.get(ch.upper()) or _G.get("?")


def _set(px, w, h, x, y, rgba):
    if 0 <= x < w and 0 <= y < h:
        i = (y * w + x) * 4
        r, g, b, a = rgba
        da = px[i + 3] / 255.0
        sa = a / 255.0
        out_a = sa + da * (1 - sa)
        if out_a <= 0:
            return
        for k, v in enumerate((r, g, b)):
            px[i + k] = int((v * sa + px[i + k] * da * (1 - sa)) / out_a)
        px[i + 3] = int(out_a * 255)


def _line(px, w, h, x0, y0, x1, y1, rgba, thickness=1):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx, sy = 1 if x0 < x1 else -1, 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        for tx in range(max(1, thickness)):
            for ty in range(max(1, thickness)):
                _set(px, w, h, x0 + tx, y0 + ty, rgba)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy; x0 += sx
        if e2 < dx:
            err += dx; y0 += sy


def _rect(px, w, h, x0, y0, x1, y1, rgba, thickness=1, fill=False):
    if fill:
        for y in range(min(y0, y1), max(y0, y1) + 1):
            for x in range(min(x0, x1), max(x0, x1) + 1):
                _set(px, w, h, x, y, rgba)
        return
    for t in range(max(1, thickness)):
        _line(px, w, h, x0, y0 + t, x1, y0 + t, rgba)
        _line(px, w, h, x0, y1 - t, x1, y1 - t, rgba)
        _line(px, w, h, x0 + t, y0, x0 + t, y1, rgba)
        _line(px, w, h, x1 - t, y0, x1 - t, y1, rgba)


def render(spec: dict) -> dict:
    text = str(spec.get("text", ""))
    lines = text.split("\n") if text else [""]
    scale = c.as_int(spec.get("font_size", 8), "font_size", 1, 128)
    spacing = c.as_int(spec.get("letter_spacing", 1), "letter_spacing", 0, 32)
    line_gap = c.as_int(spec.get("line_spacing", 2), "line_spacing", 0, 64)
    align = spec.get("align", "left")
    if align not in ("left", "center", "right"):
        raise ValueError("align must be left, center or right")
    color = spec.get("color", [1.0, 1.0, 1.0, 1.0])
    if not isinstance(color, list) or len(color) not in (3, 4):
        raise ValueError("color must be RGB or RGBA [0..1]")
    rgba = [int(c.unit(x, "color") * 255) for x in color] + ([255] if len(color) == 3 else [])
    rgba = tuple(rgba[:4])
    outline = c.as_int(spec.get("outline", 0), "outline", 0, 16)
    outline_color = tuple(int(c.unit(x, "outline_color") * 255) for x in (spec.get("outline_color") or [0, 0, 0, 1]))
    if len(outline_color)==3: outline_color+=(255,)
    if len(outline_color)!=4: raise ValueError("Invalid outline color")
    margin_x = c.as_int(spec.get("margin_x", 8), "margin_x", 0, 256)
    margin_y = c.as_int(spec.get("margin_y", 8), "margin_y", 0, 256)
    max_line_chars = max((len(l) for l in lines), default=0)
    text_w = max_line_chars * 6 * scale + max(0, max_line_chars - 1) * spacing * scale
    text_h = len(lines) * 7 * scale + max(0, len(lines) - 1) * line_gap * scale
    shapes = spec.get("shapes") or []
    if not isinstance(shapes, list):
        raise ValueError("shapes must be an array")
    width = spec.get("width") or (text_w + 2 * margin_x + 4 * outline)
    height = spec.get("height") or (text_h + 2 * margin_y + 4 * outline)
    width, height = c.as_int(width, "width", 8, 4096), c.as_int(height, "height", 8, 4096)
    if text:
        scale=min(scale,(width-2*margin_x-4*outline)//max(1,text_w//scale),
                  (height-2*margin_y-4*outline)//max(1,text_h//scale))
        if scale<1: raise ValueError("Text cannot fit. Increase canvas dimensions.")
        if len(text)*35*scale*scale*(2*outline+1)**2>12000000:
            raise ValueError("Reduce font size or outline")
    if len(shapes)>128: raise ValueError("Too many shapes")
    px = bytearray(width * height * 4)
    if spec.get("background") not in (None, "transparent"):
        bg = spec["background"]
        if not (isinstance(bg, list) and len(bg) in (3, 4)):
            raise ValueError("background must be transparent or RGBA array")
        bga = tuple(int(c.unit(x, "background") * 255) for x in bg) + ((255,) if len(bg) == 3 else ())
        for y in range(height):
            for x in range(width):
                i = (y * width + x) * 4
                px[i:i + 4] = bytes(bga[:4])
    # shapes drawn before text
    for sh in shapes:
        if not isinstance(sh, dict):
            continue
        if any(abs(float(v))>8192 for k,v in sh.items() if isinstance(v,(float,int))):
            raise ValueError("Shape outside supported range")
        kind = sh.get("type")
        col = tuple(int(c.unit(x, "shape_color") * 255) for x in (sh.get("color") or [1, 1, 1, 1]))
        t = int(sh.get("thickness", max(1, scale)))
        if not 1<=t<=128: raise ValueError("Thickness out of range")
        if len(col)==3: col=col+(255,)
        if len(col)!=4: raise ValueError("Invalid shape color")
        if kind == "rect":
            _rect(px, width, height, int(sh["x"]), int(sh["y"]), int(sh["x"] + sh["width"]), int(sh["y"] + sh["height"]),
                  col, t, bool(sh.get("fill")))
        elif kind == "frame":
            _rect(px, width, height, int(sh.get("x", 2)), int(sh.get("y", 2)),
                  int(sh.get("x", 2) + sh.get("width", width - 4)), int(sh.get("y", 2) + sh.get("height", height - 4)), col, t)
        elif kind == "line":
            _line(px, width, height, int(sh["x0"]), int(sh["y0"]), int(sh["x1"]), int(sh["y1"]), col, t)
        elif kind == "stripe":
            x0, y0, x1, y1 = (int(sh.get(k, 0)) for k in ("x0", "y0", "x1", "y1"))
            step = max(1, int(sh.get("gap", 8)))
            for y in range(y0, y1, step):
                _line(px, width, height, x0, y, x1, y, col, t)
        elif kind == "arrow":
            x0, y0, x1, y1 = (int(sh.get(k, 0)) for k in ("x0", "y0", "x1", "y1"))
            _line(px, width, height, x0, y0, x1, y1, col, t)
            ang = math.atan2(y1 - y0, x1 - x0)
            size = int(sh.get("head", 10 * scale))
            for da in (2.5, -2.5):
                _line(px, width, height, x1, y1, int(x1 + size * math.cos(ang + da)),
                      int(y1 + size * math.sin(ang + da)), col, t)
        elif kind == "circle":
            cx, cy, r = int(sh.get("cx", width // 2)), int(sh.get("cy", height // 2)), int(sh.get("r", min(width, height) // 3))
            steps = max(24, 2 * r)
            prev = None
            for i in range(steps + 1):
                a = 2 * math.pi * i / steps
                pt = (int(cx + r * math.cos(a)), int(cy + r * math.sin(a)))
                if prev:
                    _line(px, width, height, prev[0], prev[1], pt[0], pt[1], col, t)
                prev = pt
    # glyphs (with outline pass)
    def draw_glyph_mask(cells):
        glyph_px = {}
        for ch, gx, gy in cells:
            hexs = _glyph(ch)
            for row in range(7):
                if len(hexs) >= 14:
                    bits = int(hexs[row * 2:row * 2 + 2], 16)
                else:
                    bits = int(hexs[row], 16) if row < len(hexs) else 0
                for col in range(5):
                    if bits & (1 << (4 - col)):
                        for sy in range(scale):
                            for sx in range(scale):
                                glyph_px[(gx + col * scale + sx, gy + row * scale + sy)] = True
        return glyph_px
    y = (height - (7*len(lines)+line_gap*(len(lines)-1))*scale)//2
    cells = []
    for line in lines:
        lw = len(line) * 6 * scale + max(0, len(line) - 1) * spacing * scale
        if align == "center":
            x = (width - lw) // 2
        elif align == "right":
            x = width - margin_x - 2 * outline - lw
        else:
            x = margin_x + 2 * outline
        for ch in line:
            if ch != " ":
                cells.append((ch, x, y))
            x += (5 + spacing + 1) * scale
        y += 7 * scale + line_gap * scale
    glyph_px = draw_glyph_mask(cells)
    for (gx, gy) in glyph_px:
        for oy in range(-outline, outline + 1):
            for ox in range(-outline, outline + 1):
                if outline and (ox or oy) and (ox * ox + oy * oy) <= outline * outline:
                    _set(px, width, height, gx + ox, gy + oy, outline_color)
    for (gx, gy) in glyph_px:
        _set(px, width, height, gx, gy, rgba)
    # stencil bridges: cut transparent stripes through the text mask
    bridges = [{"y": height // 3, "height": max(1, scale // 2)},
               {"y": 2 * height // 3, "height": max(1, scale // 2)}] if spec.get("stencil_bridges") is True else []
    for b in bridges:
        y0, y1 = int(b["y"]), min(height, int(b["y"] + b["height"]))
        for (gx, gy) in list(glyph_px):
            if y0 <= gy < y1:
                i = (gy * width + gx) * 4
                px[i + 3] = 0
    # deterministic wear/fade/erosion
    seed = c.seed_int(spec.get("seed", 0))
    rng = random.Random(seed)
    wear = float(c.unit(spec.get("damage", 0.0), "damage")) if spec.get("damage") is not None else 0.0
    fade = float(c.unit(spec.get("fade", 0.0), "fade")) if spec.get("fade") is not None else 0.0
    erosion = float(c.unit(spec.get("erosion", 0.0), "erosion")) if spec.get("erosion") is not None else 0.0
    if wear > 0 or erosion > 0:
        for y2 in range(height):
            for x2 in range(width):
                i = (y2 * width + x2) * 4
                if px[i + 3] == 0:
                    continue
                if rng.random() < wear * 0.05 or rng.random() < erosion * 0.03:
                    px[i + 3] = int(px[i + 3] * (1.0 - min(1.0, wear + erosion * 0.5)))
    if fade > 0:
        for i in range(0, len(px), 4):
            if px[i + 3]:
                px[i + 3] = int(px[i + 3] * (1.0 - 0.7 * fade))
    mask = px[3::4]
    return {"width": width, "height": height, "rgba": bytes(px), "mask": bytes(mask),
            "lines": lines, "glyphs": len(cells), "seed": seed,
            "params": {"font_size": scale, "letter_spacing": spacing, "line_spacing": line_gap,
                       "align": align, "outline": outline, "damage": wear, "fade": fade,
                       "erosion": erosion, "stencil_bridges": bool(spec.get("stencil_bridges"))}}


def write_outputs(rendered: dict, output_dir: str, name: str, overwrite=False) -> dict:
    root = Path(output_dir)
    if not root.is_absolute():
        raise ValueError("output_dir must be an absolute path")
    if Path(name).name!=name or ":" in name or not root.is_absolute(): raise ValueError("Plain name and absolute directory required")
    png_path = root / (name + ".png")
    mask_path = root / (name + "_mask.png")
    json_path = root / (name + ".json")
    for p in (png_path, mask_path, json_path):
        if p.exists() and overwrite is not True:
            raise FileExistsError("Stencil output exists; pass overwrite=true: " + str(p))
    root.mkdir(parents=True, exist_ok=True)
    png.write_png(str(png_path), rendered["width"], rendered["height"], rendered["rgba"], "RGBA", 8)
    png.write_png(str(mask_path), rendered["width"], rendered["height"], rendered["mask"], "GRAY", 8)
    meta = {"format": "mcp-socket-substance/stencil", "format_version": "1.0", "name": name,
            "width": rendered["width"], "height": rendered["height"], "params": rendered["params"],
            "files": {"rgba": str(png_path), "mask": str(mask_path)}}
    json_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"filepath": str(png_path), "mask_path": str(mask_path), "json_path": str(json_path), "meta": meta}


def handle(action, p, server):
    if action != "generate_stencil":
        raise ValueError("Unknown stencil action: " + action)
    name = p.get("name") or "stencil"
    if not isinstance(name, str) or "/" in name or "\\" in name or ".." in name:
        raise ValueError("Use a plain stencil name")
    rendered = render(p)
    result = {"status": "preview" if p.get("execute") is not True else "success",
              "width": rendered["width"], "height": rendered["height"], "glyphs": rendered["glyphs"],
              "params": rendered["params"], "name": name, "filepath": None, "mask_path": None, "json_path": None,
              "note": "RGBA PNG and grayscale mask generated locally; no Painter API required."}
    if p.get("execute") is True:
        out = p.get("output_dir") or p.get("directory")
        if not out:
            raise ValueError("output_dir is required when execute=true")
        files = write_outputs(rendered, out, name, p.get("overwrite") is True)
        result.update(filepath=files["filepath"], mask_path=files["mask_path"], json_path=files["json_path"])
    return result
