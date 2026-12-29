# -*- coding: utf-8 -*-
"""Minimal stdlib PNG writer/reader helpers for 8/16-bit local processing."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _chunk(tag, payload):
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def write_png(path, width, height, pixels, mode="RGB", bit_depth=8):
    """Write PNG. mode: RGB (3 bytes), RGBA (4 bytes), GRAY (1 byte or 16-bit big-endian)."""
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise ValueError("PNG dimensions must be positive")
    if bit_depth not in (8, 16):
        raise ValueError("Only 8 or 16 bit PNG output is supported")
    if mode == "RGB":
        ctype = 2
        bpp = 6 if bit_depth == 16 else 3
    elif mode == "RGBA":
        if bit_depth == 16:
            raise ValueError("16-bit RGBA output is not supported")
        ctype, bpp = 6, 4
    elif mode == "GRAY":
        ctype = 0
        bpp = 2 if bit_depth == 16 else 1
    else:
        raise ValueError("Unsupported PNG mode: " + str(mode))
    expected = width * height * bpp
    if len(pixels) != expected:
        raise ValueError("Pixel buffer size mismatch: expected %d, got %d" % (expected, len(pixels)))
    stride = width * bpp
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(pixels[y * stride:(y + 1) * stride])
    data = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, bit_depth, ctype, 0, 0, 0)) \
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")
    fp = Path(path)
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_bytes(data)
    return str(fp)


def rgba_to_gray8(rgba, width, height, background=0):
    # Composite over dark background by alpha, keeping visible luminance.
    out = bytearray(width * height)
    for i in range(width * height):
        r, g, b, a = rgba[i * 4:i * 4 + 4]
        lum = int(0.2126 * r + 0.7152 * g + 0.0722 * b)
        out[i] = int((lum * a + background * (255 - a)) / 255.0)
    return bytes(out)
