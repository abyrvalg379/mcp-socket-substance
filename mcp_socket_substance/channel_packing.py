# -*- coding: utf-8 -*-
"""Real channel packing from exported/source maps (RGB/RGBA/GRAY, 8/16-bit PNG)."""
from __future__ import annotations

import json
from pathlib import Path

from . import common as c, image_analysis as ia, png_utils as png

RESAMPLE_MODES = ("nearest", "bilinear", "box")
PRESETS = {
    "ORM": {"R": {"source": "AO"}, "G": {"source": "Roughness"}, "B": {"source": "Metallic"}},
    "RMA": {"R": {"source": "Roughness"}, "G": {"source": "Metallic"}, "B": {"source": "AO"}},
    "MaskMap": {"R": {"source": "Metallic"}, "G": {"source": "AO"}, "B": {"constant": 1.0}, "A": {"source": "Roughness", "invert": True}},
}


def _read(path, max_dim=None):
    img = ia.load_image(path)
    if max_dim and max(img.width, img.height) > max_dim:
        img = ia._resample(img, max_dim)
    return img


def _resample(img, w, h, mode="bilinear"):
    if mode not in RESAMPLE_MODES:
        raise ValueError("resize mode must be nearest, bilinear or box")
    if (img.width, img.height) == (w, h):
        return img
    if img.width == w and img.height == h:
        return img
    if mode == "nearest":
        return ia._resample_to(img, w, h)
    # bilinear / box via separable sampling; box approximated by area-weighted grid for speed
    ratio_x, ratio_y = img.width / float(w), img.height / float(h)
    rgb = bytearray(w * h * 3)
    for y in range(h):
        fy = (y + 0.5) * ratio_y - 0.5
        y0 = int(max(0, min(img.height - 1, int(fy)))); y1 = min(img.height - 1, y0 + 1)
        ty = max(0.0, min(1.0, fy - int(fy)))
        for x in range(w):
            fx = (x + 0.5) * ratio_x - 0.5
            x0 = int(max(0, min(img.width - 1, int(fx)))); x1 = min(img.width - 1, x0 + 1)
            tx = max(0.0, min(1.0, fx - int(fx)))
            vals = []
            for k in range(3):
                a = img.pixels[(y0 * img.width + x0) * 3 + k] * (1 - tx) + img.pixels[(y0 * img.width + x1) * 3 + k] * tx
                b = img.pixels[(y1 * img.width + x0) * 3 + k] * (1 - tx) + img.pixels[(y1 * img.width + x1) * 3 + k] * tx
                vals.append(int(round(a * (1 - ty) + b * ty)))
            di = (y * w + x) * 3
            rgb[di:di + 3] = bytes(vals)
    return ia.ImageData(w, h, bytes(rgb), None, "resampled")


def _component_value(img, i, source_component):
    comp = (source_component or "luma").lower()
    r, g, b = img.pixels[i * 3], img.pixels[i * 3 + 1], img.pixels[i * 3 + 2]
    if comp == "r": return r / 255.0
    if comp == "g": return g / 255.0
    if comp == "b": return b / 255.0
    if comp == "a": return (img.alpha[i] / 255.0) if img.alpha is not None else 1.0
    if comp == "luma": return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    raise ValueError("Unknown source_component: " + source_component)


def pack_channels(profile_channels, maps, out_width=None, out_height=None, mode="RGB", bit_depth=8,
                  resize="bilinear", default=0.0, explicit_resize=False):
    if mode not in ("RGB", "RGBA", "GRAY"):
        raise ValueError("mode must be RGB, RGBA or GRAY")
    if bit_depth not in (8, 16):
        raise ValueError("bit_depth must be 8 or 16")
    if mode == "RGBA" and bit_depth == 16:
        raise ValueError("16-bit RGBA output is not supported by this local packer")
    if mode == "GRAY" and bit_depth != 8:
        pass
    if not isinstance(profile_channels, dict) or not profile_channels:
        raise ValueError("profile channels definition is required")
    letter_order = {"R": 0, "G": 1, "B": 2, "A": 3}
    loaded = {}
    sizes = []
    for key, spec in maps.items():
        if not isinstance(spec, (str, dict)):
            raise ValueError("maps entries must be path strings or {path, source_component}")
        path = spec if isinstance(spec, str) else spec.get("path")
        comp = "luma" if isinstance(spec, str) else spec.get("source_component", "luma")
        if path is not None:
            if not Path(path).is_file():
                raise ValueError("Map file not found: " + str(path))
            img = _read(path)
            loaded[key] = (img, comp)
            sizes.append((img.width, img.height))
    if sizes and (out_width is None or out_height is None):
        distinct = set(sizes)
        if len(distinct) != 1 and not explicit_resize:
            raise ValueError("Source maps have different resolutions; set explicit_resize=true and width/height")
        out_width, out_height = sizes[0]
    if not out_width or not out_height:
        raise ValueError("width and height are required when no maps are loaded")
    out_width, out_height = c.as_int(out_width, "width", 1, 8192), c.as_int(out_height, "height", 1, 8192)
    if not explicit_resize and any(size!=(out_width,out_height) for size in sizes): raise ValueError("Set explicit_resize to resample maps")
    channels = {}
    for letter in ("R", "G", "B", "A"):
        spec = profile_channels.get(letter)
        if spec is None:
            spec = {"constant": default}
        if not isinstance(spec, dict):
            raise ValueError("Channel spec for %s must be an object" % letter)
        channels[letter] = spec
        if "source" in spec:
            src = spec["source"]
            if src not in loaded and png_default_missing(loaded, src):
                if "default" in spec:
                    pass
                else:
                    raise ValueError("Missing source map for %s: %s" % (letter, src))
    counts = 4 if mode == "RGBA" else 3 if mode == "RGB" else 1
    out = bytearray()
    inv255 = 1.0 / 255.0
    for y in range(out_height):
        for x in range(out_width):
            vals = {}
            for letter in ("R", "G", "B", "A"):
                spec = channels[letter]
                if "constant" in spec:
                    v = c.unit(spec["constant"], "constant")
                elif "source" in spec:
                    src = spec["source"]
                    if src not in loaded:
                        v = c.unit(spec.get("default", default), "default")
                    else:
                        img, comp = loaded[src]
                        if (img.width, img.height) != (out_width, out_height):
                            img = _resample(img, out_width, out_height, resize)
                            loaded[src] = (img, comp)
                        if x == out_width - 1:
                            pass
                        idx = y * out_width + x
                        v = _component_value(img, idx, comp)
                    if spec.get("invert") is True:
                        v = 1.0 - v
                else:
                    v = c.unit(spec.get("default", default), "default")
                vals[letter] = c.clamp(v)
            if mode == "GRAY":
                v = vals["R"]
                out.extend(int(round(v*65535)).to_bytes(2,"big") if bit_depth==16 else bytes([round(v*255)]))
            elif bit_depth == 16:
                for letter in ("R", "G", "B"):
                    iv = int(round(vals[letter] * 65535))
                    out.extend((iv >> 8, iv & 0xFF))
            else:
                for letter in (("R", "G", "B", "A")[:counts]):
                    out.append(int(round(vals[letter] * 255)))
    return {"width": out_width, "height": out_height, "mode": mode, "bit_depth": bit_depth,
            "pixels": bytes(out), "resize": resize, "channels": list(channels)}


def png_default_missing(loaded, src):
    return src not in loaded


def write_packed(packed, path):
    fp = Path(path)
    fp.parent.mkdir(parents=True, exist_ok=True)
    return png.write_png(str(fp), packed["width"], packed["height"], packed["pixels"], packed["mode"], packed["bit_depth"])


def handle(action, p, server):
    if action != "pack_texture_channels":
        raise ValueError("Unknown channel packing action: " + action)
    profile_name = p.get("profile") or p.get("preset") or "ORM"
    if isinstance(p.get("channels"), dict):
        channels = p["channels"]
        profile_label = p.get("name") or "CustomPacked"
    else:
        if profile_name not in PRESETS:
            raise ValueError("Unknown packing preset: %s. Built-ins: %s" % (profile_name, ", ".join(PRESETS)))
        channels = PRESETS[profile_name]
        profile_label = profile_name
    c._check_depth(channels)
    maps = p.get("maps") or {}
    if "default" in p:
        channels={k:dict(v,default=v.get("default",p["default"])) for k,v in channels.items()}
    mode = p.get("mode") or ("RGBA" if "A" in channels else "RGB")
    bit_depth = int(p.get("bit_depth", 8))
    packed = pack_channels(channels, maps, p.get("width"), p.get("height"), mode, bit_depth,
                           p.get("resize", "bilinear"), float(p.get("default", 0.0)), bool(p.get("explicit_resize")))
    result = {"status": "preview", "profile": profile_label, "channels": channels,
              "width": packed["width"], "height": packed["height"], "mode": mode,
              "bit_depth": bit_depth, "resize": packed["resize"], "filepath": None,
              "note": "Local post-processing of exported maps. Missing channels use explicit default or constant; input decoding is limited to 8 bits per component."}
    if p.get("execute") is not True:
        return result
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be an absolute path")
    root = Path(directory)
    file_name = p.get("file_name") or ((p.get("name") or profile_label) + ".png")
    if "/" in file_name or "\\" in file_name or ".." in file_name or not file_name.lower().endswith(".png"):
        raise ValueError("file_name must be a plain .png name")
    target = root / file_name
    manifest_path = p.get("manifest_path")
    expected = [target]
    if manifest_path:
        mp = Path(manifest_path)
        if not mp.is_absolute():
            raise ValueError("manifest_path must be absolute")
        expected.append(mp)
    conflicts = [str(x) for x in expected if x.exists()]
    if conflicts and p.get("overwrite") is not True:
        raise FileExistsError("Output exists; pass overwrite=true: " + ", ".join(conflicts))
    root.mkdir(parents=True, exist_ok=True)
    write_packed(packed, target)
    manifest = {"format": "mcp-socket-substance/pack-manifest", "format_version": "1.0",
                "profile": profile_label, "channels": channels, "width": packed["width"],
                "height": packed["height"], "mode": mode, "bit_depth": bit_depth,
                "resize": packed["resize"], "source_maps": maps, "file": str(target)}
    manifest.update(files=[str(target)],directory=str(root))
    if manifest_path:
        Path(manifest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(manifest_path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    result.update(status="success", filepath=str(target), manifest=manifest,
                  manifest_path=str(manifest_path) if manifest_path else None)
    return result
