"""Image preprocessing and dithering algorithms for CO2 laser raster engraving.

Pure Python implementation (zero hard external dependencies) so it works everywhere
and produces crisp 1-bit laser firing matrices for the stock K40 M2 Nano.
"""

from __future__ import annotations

from typing import List

from core.models import DitherMode

_BAYER_4X4 = [
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
]


def adjust_grayscale(
    gray_bytes: bytes,
    contrast: float = 1.0,
    brightness: float = 0.0,
    invert: bool = False,
) -> List[float]:
    """Apply brightness (-100..100), contrast (0.2..3.0), and invert to 8-bit grayscale."""
    out: List[float] = []
    b_shift = brightness * 2.55
    for val in gray_bytes:
        v = (val - 128.0) * contrast + 128.0 + b_shift
        if invert:
            v = 255.0 - v
        if v < 0.0:
            v = 0.0
        elif v > 255.0:
            v = 255.0
        out.append(v)
    return out


def dither_to_1bit(
    gray_bytes: bytes,
    width: int,
    height: int,
    mode: DitherMode = DitherMode.FLOYD_STEINBERG,
    threshold: int = 128,
    contrast: float = 1.0,
    brightness: float = 0.0,
    invert: bool = False,
) -> List[bytearray]:
    """Convert 8-bit grayscale image to 1-bit burn rows (1 = laser ON / dark pixel, 0 = OFF / white)."""
    if width <= 0 or height <= 0 or len(gray_bytes) < width * height:
        return []

    buf = adjust_grayscale(gray_bytes[: width * height], contrast, brightness, invert)
    rows = [bytearray(width) for _ in range(height)]

    if mode == DitherMode.THRESHOLD:
        t = float(threshold)
        for y in range(height):
            off = y * width
            row = rows[y]
            for x in range(width):
                row[x] = 1 if buf[off + x] < t else 0
        return rows

    if mode == DitherMode.ORDERED_BAYER:
        for y in range(height):
            off = y * width
            row = rows[y]
            b_row = _BAYER_4X4[y & 3]
            for x in range(width):
                t = (b_row[x & 3] + 0.5) * (255.0 / 16.0)
                row[x] = 1 if buf[off + x] < t else 0
        return rows

    if mode == DitherMode.ATKINSON:
        t = float(threshold)
        for y in range(height):
            off = y * width
            row = rows[y]
            for x in range(width):
                old = buf[off + x]
                if old < t:
                    new = 0.0
                    row[x] = 1
                else:
                    new = 255.0
                    row[x] = 0
                err = (old - new) / 8.0
                if x + 1 < width:
                    buf[off + x + 1] += err
                if x + 2 < width:
                    buf[off + x + 2] += err
                if y + 1 < height:
                    n_off = off + width
                    if x > 0:
                        buf[n_off + x - 1] += err
                    buf[n_off + x] += err
                    if x + 1 < width:
                        buf[n_off + x + 1] += err
                if y + 2 < height:
                    buf[off + 2 * width + x] += err
        return rows

    # Default: Floyd-Steinberg
    t = float(threshold)
    for y in range(height):
        off = y * width
        row = rows[y]
        for x in range(width):
            old = buf[off + x]
            if old < t:
                new = 0.0
                row[x] = 1
            else:
                new = 255.0
                row[x] = 0
            err = old - new
            if x + 1 < width:
                buf[off + x + 1] += err * (7.0 / 16.0)
            if y + 1 < height:
                n_off = off + width
                if x > 0:
                    buf[n_off + x - 1] += err * (3.0 / 16.0)
                buf[n_off + x] += err * (5.0 / 16.0)
                if x + 1 < width:
                    buf[n_off + x + 1] += err * (1.0 / 16.0)
    return rows


def resize_grayscale_nearest(gray_bytes: bytes, src_w: int, src_h: int, dst_w: int, dst_h: int) -> bytes:
    """Pure-Python bilinear-ish/nearest grayscale resize fallback when Pillow is absent."""
    if dst_w <= 0 or dst_h <= 0 or src_w <= 0 or src_h <= 0:
        return b""
    if src_w == dst_w and src_h == dst_h:
        return gray_bytes
    out = bytearray(dst_w * dst_h)
    for y in range(dst_h):
        sy = min(src_h - 1, int(y * src_h / dst_h))
        s_off = sy * src_w
        d_off = y * dst_w
        for x in range(dst_w):
            sx = min(src_w - 1, int(x * src_w / dst_w))
            out[d_off + x] = gray_bytes[s_off + sx]
    return bytes(out)
