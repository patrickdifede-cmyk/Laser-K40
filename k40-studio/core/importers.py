"""Importers for SVG, DXF, and raster images (PNG/JPG/BMP/TIFF/WEBP).

- SVG: pure Python XML parser supporting rect, circle, ellipse, line, polyline,
  polygon, path (M/L/H/V/C/S/Q/T/A/Z), transforms (translate/scale/rotate/matrix),
  group hierarchy, and automatic color-to-layer mapping (red=cut, blue=line, black=engrave).
- DXF: uses `ezdxf` when available, with a built-in pure-Python ASCII DXF fallback
  covering LINE, LWPOLYLINE, POLYLINE, CIRCLE, ARC, and ELLIPSE.
- Raster: uses `Pillow` when available, plus a pure-Python BMP/PGM/PPM reader fallback.
"""

from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from core.models import (
    DitherMode,
    Layer,
    Point,
    Polyline,
    Shape,
    ShapeKind,
    make_normalized_path_shape,
)

# 2D affine matrix: (a, b, c, d, e, f) => x' = a*x + c*y + e, y' = b*x + d*y + f
Matrix = Tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mat_mul(m1: Matrix, m2: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _mat_apply(m: Matrix, x: float, y: float) -> Point:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_float(val: Optional[str], default: float = 0.0) -> float:
    if not val:
        return default
    s = val.strip()
    factor = 1.0
    if s.endswith("mm"):
        s = s[:-2]
        factor = 1.0
    elif s.endswith("cm"):
        s = s[:-2]
        factor = 10.0
    elif s.endswith("in"):
        s = s[:-2]
        factor = 25.4
    elif s.endswith("pt"):
        s = s[:-2]
        factor = 25.4 / 72.0
    elif s.endswith("pc"):
        s = s[:-2]
        factor = 25.4 / 6.0
    elif s.endswith("px"):
        s = s[:-2]
        factor = 25.4 / 96.0
    try:
        return float(s) * factor
    except ValueError:
        return default


def _parse_transform(attr: Optional[str]) -> Matrix:
    if not attr:
        return IDENTITY
    mat = IDENTITY
    for match in re.finditer(r"([a-zA-Z]+)\s*\(([^)]*)\)", attr):
        fn = match.group(1).lower()
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", match.group(2))]
        if fn == "matrix" and len(nums) >= 6:
            t: Matrix = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        elif fn == "translate":
            tx = nums[0] if len(nums) >= 1 else 0.0
            ty = nums[1] if len(nums) >= 2 else 0.0
            t = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif fn == "scale":
            sx = nums[0] if len(nums) >= 1 else 1.0
            sy = nums[1] if len(nums) >= 2 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif fn == "rotate" and len(nums) >= 1:
            ang = math.radians(nums[0])
            ca, sa = math.cos(ang), math.sin(ang)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                t = _mat_mul(_mat_mul((1, 0, 0, 1, cx, cy), (ca, sa, -sa, ca, 0, 0)), (1, 0, 0, 1, -cx, -cy))
            else:
                t = (ca, sa, -sa, ca, 0.0, 0.0)
        elif fn == "skewx" and len(nums) >= 1:
            t = (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0)
        elif fn == "skewy" and len(nums) >= 1:
            t = (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        mat = _mat_mul(mat, t)
    return mat


def _hex_to_rgb(color: str) -> Optional[Tuple[int, int, int]]:
    s = color.strip().lower()
    if s in ("none", "transparent", ""):
        return None
    named = {
        "red": (255, 0, 0),
        "blue": (0, 0, 255),
        "black": (0, 0, 0),
        "green": (0, 128, 0),
        "lime": (0, 255, 0),
        "orange": (255, 165, 0),
        "purple": (128, 0, 128),
        "cyan": (0, 255, 255),
        "magenta": (255, 0, 255),
        "gray": (128, 128, 128),
        "grey": (128, 128, 128),
    }
    if s in named:
        return named[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                return None
    m = re.match(r"rgb\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _match_layer_by_color(color_str: str, layers: List[Layer], fallback: int = 2) -> int:
    rgb = _hex_to_rgb(color_str)
    if rgb is None:
        return fallback
    r, g, b = rgb
    # Classic K40 Whisperer / LightBurn convention: pure red -> Cut (2), pure blue -> Line (1), black -> Engrave (0)
    best_idx = fallback
    best_dist = float("inf")
    for layer in layers:
        lrgb = _hex_to_rgb(layer.color)
        if lrgb is None:
            continue
        dist = (r - lrgb[0]) ** 2 + (g - lrgb[1]) ** 2 + (b - lrgb[2]) ** 2
        if dist < best_dist:
            best_dist = dist
            best_idx = layer.index
    return best_idx


def _parse_style(elem: ET.Element) -> Dict[str, str]:
    style: Dict[str, str] = {}
    for key in ("stroke", "fill"):
        if key in elem.attrib:
            style[key] = elem.attrib[key]
    raw_style = elem.attrib.get("style", "")
    for part in raw_style.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            style[k.strip().lower()] = v.strip()
    return style


def _sample_cubic(p0: Point, p1: Point, p2: Point, p3: Point, steps: int = 16) -> List[Point]:
    pts: List[Point] = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt ** 3 * p0[0] + 3 * mt ** 2 * t * p1[0] + 3 * mt * t ** 2 * p2[0] + t ** 3 * p3[0]
        y = mt ** 3 * p0[1] + 3 * mt ** 2 * t * p1[1] + 3 * mt * t ** 2 * p2[1] + t ** 3 * p3[1]
        pts.append((x, y))
    return pts


def _sample_quad(p0: Point, p1: Point, p2: Point, steps: int = 12) -> List[Point]:
    pts: List[Point] = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt ** 2 * p0[0] + 2 * mt * t * p1[0] + t ** 2 * p2[0]
        y = mt ** 2 * p0[1] + 2 * mt * t * p1[1] + t ** 2 * p2[1]
        pts.append((x, y))
    return pts


def _sample_arc(
    p0: Point,
    rx: float,
    ry: float,
    x_rot_deg: float,
    large_arc: int,
    sweep: int,
    p1: Point,
    steps: int = 20,
) -> List[Point]:
    if p0 == p1 or rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(x_rot_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1p = cp * dx + sp * dy
    y1p = -sp * dx + cp * dy
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = max(0.0, rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2)
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(num / den) if den > 1e-12 else 0.0
    if large_arc == sweep:
        coef = -coef
    cxp = coef * (rx * y1p / ry)
    cyp = coef * (-ry * x1p / rx)
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) / 2.0
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) / 2.0

    def angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        if mag < 1e-12:
            return 0.0
        a = math.acos(max(-1.0, min(1.0, dot / mag)))
        return -a if (ux * vy - uy * vx) < 0 else a

    theta1 = angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if sweep == 0 and dtheta > 0:
        dtheta -= 2.0 * math.pi
    elif sweep == 1 and dtheta < 0:
        dtheta += 2.0 * math.pi

    pts: List[Point] = []
    for i in range(1, steps + 1):
        th = theta1 + dtheta * (i / steps)
        ex, ey = rx * math.cos(th), ry * math.sin(th)
        pts.append((cx + cp * ex - sp * ey, cy + sp * ex + cp * ey))
    return pts


_PATH_TOKEN_RE = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def parse_svg_path_d(d: str) -> List[Polyline]:
    tokens = _PATH_TOKEN_RE.findall(d)
    polylines: List[Polyline] = []
    cur: Polyline = []
    pos: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    last_ctrl: Optional[Point] = None
    last_cmd = ""
    idx = 0
    cmd = ""

    def next_num() -> float:
        nonlocal idx
        v = float(tokens[idx])
        idx += 1
        return v

    def has_num() -> bool:
        return idx < len(tokens) and not tokens[idx].isalpha()

    while idx < len(tokens):
        if tokens[idx].isalpha():
            cmd = tokens[idx]
            idx += 1
        elif cmd == "":
            break

        if cmd in ("M", "m"):
            first = True
            while has_num():
                x, y = next_num(), next_num()
                if cmd == "m":
                    x += pos[0]
                    y += pos[1]
                pos = (x, y)
                if first:
                    if len(cur) >= 2:
                        polylines.append(cur)
                    cur = [pos]
                    start = pos
                    first = False
                else:
                    cur.append(pos)
            last_ctrl = None
            last_cmd = cmd
            cmd = "L" if cmd == "M" else "l"

        elif cmd in ("L", "l"):
            while has_num():
                x, y = next_num(), next_num()
                if cmd == "l":
                    x += pos[0]
                    y += pos[1]
                pos = (x, y)
                cur.append(pos)
            last_ctrl = None
            last_cmd = cmd

        elif cmd in ("H", "h"):
            while has_num():
                x = next_num()
                if cmd == "h":
                    x += pos[0]
                pos = (x, pos[1])
                cur.append(pos)
            last_ctrl = None
            last_cmd = cmd

        elif cmd in ("V", "v"):
            while has_num():
                y = next_num()
                if cmd == "v":
                    y += pos[1]
                pos = (pos[0], y)
                cur.append(pos)
            last_ctrl = None
            last_cmd = cmd

        elif cmd in ("C", "c"):
            while has_num():
                x1, y1, x2, y2, x, y = [next_num() for _ in range(6)]
                if cmd == "c":
                    x1 += pos[0]; y1 += pos[1]
                    x2 += pos[0]; y2 += pos[1]
                    x += pos[0]; y += pos[1]
                cur.extend(_sample_cubic(pos, (x1, y1), (x2, y2), (x, y)))
                last_ctrl = (x2, y2)
                pos = (x, y)
            last_cmd = cmd

        elif cmd in ("S", "s"):
            while has_num():
                x2, y2, x, y = [next_num() for _ in range(4)]
                if cmd == "s":
                    x2 += pos[0]; y2 += pos[1]
                    x += pos[0]; y += pos[1]
                if last_cmd in ("C", "c", "S", "s") and last_ctrl is not None:
                    c1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                else:
                    c1 = pos
                cur.extend(_sample_cubic(pos, c1, (x2, y2), (x, y)))
                last_ctrl = (x2, y2)
                pos = (x, y)
            last_cmd = cmd

        elif cmd in ("Q", "q"):
            while has_num():
                x1, y1, x, y = [next_num() for _ in range(4)]
                if cmd == "q":
                    x1 += pos[0]; y1 += pos[1]
                    x += pos[0]; y += pos[1]
                cur.extend(_sample_quad(pos, (x1, y1), (x, y)))
                last_ctrl = (x1, y1)
                pos = (x, y)
            last_cmd = cmd

        elif cmd in ("T", "t"):
            while has_num():
                x, y = next_num(), next_num()
                if cmd == "t":
                    x += pos[0]; y += pos[1]
                if last_cmd in ("Q", "q", "T", "t") and last_ctrl is not None:
                    c1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                else:
                    c1 = pos
                cur.extend(_sample_quad(pos, c1, (x, y)))
                last_ctrl = c1
                pos = (x, y)
            last_cmd = cmd

        elif cmd in ("A", "a"):
            while has_num():
                rx, ry, rot, large, sweep, x, y = [next_num() for _ in range(7)]
                if cmd == "a":
                    x += pos[0]; y += pos[1]
                cur.extend(_sample_arc(pos, rx, ry, rot, int(large), int(sweep), (x, y)))
                pos = (x, y)
            last_ctrl = None
            last_cmd = cmd

        elif cmd in ("Z", "z"):
            if cur:
                if cur[-1] != start:
                    cur.append(start)
                if len(cur) >= 2:
                    polylines.append(cur)
                cur = [start]
            pos = start
            last_ctrl = None
            last_cmd = cmd
        else:
            break

    if len(cur) >= 2:
        polylines.append(cur)
    return polylines


def import_svg(path: Union[str, Path], layers: List[Layer], default_layer: int = 2) -> List[Shape]:
    """Import an SVG file into normalized K40 Studio shapes scaled in millimeters."""
    src = Path(path)
    tree = ET.parse(src)
    root = tree.getroot()

    # Determine root SVG scale to millimeters
    vb_attr = root.attrib.get("viewBox", "")
    w_attr = root.attrib.get("width", "")
    h_attr = root.attrib.get("height", "")
    base_scale_x = 25.4 / 96.0
    base_scale_y = 25.4 / 96.0
    root_tx, root_ty = 0.0, 0.0
    if vb_attr:
        vb_vals = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", vb_attr)]
        if len(vb_vals) == 4 and vb_vals[2] > 0 and vb_vals[3] > 0:
            root_tx, root_ty = -vb_vals[0], -vb_vals[1]
            if w_attr:
                w_mm = _parse_float(w_attr)
                if w_mm > 0:
                    base_scale_x = w_mm / vb_vals[2]
            if h_attr:
                h_mm = _parse_float(h_attr)
                if h_mm > 0:
                    base_scale_y = h_mm / vb_vals[3]

    root_mat: Matrix = (base_scale_x, 0.0, 0.0, base_scale_y, root_tx * base_scale_x, root_ty * base_scale_y)
    shapes: List[Shape] = []
    counter = 0

    def walk(elem: ET.Element, parent_mat: Matrix, parent_stroke: str, parent_fill: str) -> None:
        nonlocal counter
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("defs", "clippath", "mask", "style", "title", "desc", "metadata"):
            return

        mat = _mat_mul(parent_mat, _parse_transform(elem.attrib.get("transform")))
        style = _parse_style(elem)
        stroke = style.get("stroke", parent_stroke)
        fill = style.get("fill", parent_fill)

        if tag in ("svg", "g", "a"):
            for child in elem:
                walk(child, mat, stroke, fill)
            return

        color_hint = stroke if stroke and stroke.lower() not in ("none", "transparent") else fill
        layer_idx = _match_layer_by_color(color_hint, layers, fallback=default_layer)
        raw_polys: List[Polyline] = []
        closed = False

        if tag == "rect":
            x = float(elem.attrib.get("x", 0))
            y = float(elem.attrib.get("y", 0))
            w = float(elem.attrib.get("width", 0))
            h = float(elem.attrib.get("height", 0))
            if w > 0 and h > 0:
                raw_polys.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
                closed = True

        elif tag == "circle":
            cx = float(elem.attrib.get("cx", 0))
            cy = float(elem.attrib.get("cy", 0))
            r = float(elem.attrib.get("r", 0))
            if r > 0:
                pts = [(cx + r * math.cos(2 * math.pi * i / 64), cy + r * math.sin(2 * math.pi * i / 64)) for i in range(65)]
                raw_polys.append(pts)
                closed = True

        elif tag == "ellipse":
            cx = float(elem.attrib.get("cx", 0))
            cy = float(elem.attrib.get("cy", 0))
            rx = float(elem.attrib.get("rx", 0))
            ry = float(elem.attrib.get("ry", 0))
            if rx > 0 and ry > 0:
                pts = [(cx + rx * math.cos(2 * math.pi * i / 64), cy + ry * math.sin(2 * math.pi * i / 64)) for i in range(65)]
                raw_polys.append(pts)
                closed = True

        elif tag == "line":
            x1 = float(elem.attrib.get("x1", 0))
            y1 = float(elem.attrib.get("y1", 0))
            x2 = float(elem.attrib.get("x2", 0))
            y2 = float(elem.attrib.get("y2", 0))
            raw_polys.append([(x1, y1), (x2, y2)])

        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", elem.attrib.get("points", ""))]
            pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            if len(pts) >= 2:
                if tag == "polygon" and pts[0] != pts[-1]:
                    pts.append(pts[0])
                    closed = True
                raw_polys.append(pts)

        elif tag == "path":
            d = elem.attrib.get("d", "")
            raw_polys = parse_svg_path_d(d)
            closed = "z" in d.lower()

        if raw_polys:
            transformed = [[_mat_apply(mat, px, py) for px, py in line] for line in raw_polys]
            counter += 1
            shape_name = elem.attrib.get("id") or f"{src.stem}_{counter}"
            shape = make_normalized_path_shape(
                transformed,
                name=shape_name,
                layer_index=layer_idx,
                closed=closed,
                source_path=str(src),
            )
            if shape is not None:
                shapes.append(shape)

    walk(root, root_mat, "", "")
    return shapes


def _import_dxf_fallback(src: Path, default_layer: int) -> List[Shape]:
    """Minimal pure-Python ASCII DXF parser (LINE, LWPOLYLINE, CIRCLE, ARC)."""
    text = src.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines()]
    pairs = [(lines[i], lines[i + 1]) for i in range(0, len(lines) - 1, 2)]

    in_entities = False
    entities: List[Tuple[str, List[Tuple[str, str]]]] = []
    cur_type = ""
    cur_data: List[Tuple[str, str]] = []

    for code, val in pairs:
        if code == "2" and val.upper() == "ENTITIES":
            in_entities = True
            continue
        if in_entities and code == "0" and val.upper() == "ENDSEC":
            if cur_type:
                entities.append((cur_type, cur_data))
            break
        if in_entities:
            if code == "0":
                if cur_type:
                    entities.append((cur_type, cur_data))
                cur_type = val.upper()
                cur_data = []
            else:
                cur_data.append((code, val))

    polys: List[Polyline] = []
    for etype, data in entities:
        kv = {c: v for c, v in data}
        if etype == "LINE":
            x1 = float(kv.get("10", 0)); y1 = -float(kv.get("20", 0))
            x2 = float(kv.get("11", 0)); y2 = -float(kv.get("21", 0))
            polys.append([(x1, y1), (x2, y2)])
        elif etype == "CIRCLE":
            cx = float(kv.get("10", 0)); cy = -float(kv.get("20", 0))
            r = float(kv.get("40", 0))
            if r > 0:
                polys.append([(cx + r * math.cos(2 * math.pi * i / 64), cy + r * math.sin(2 * math.pi * i / 64)) for i in range(65)])
        elif etype == "ARC":
            cx = float(kv.get("10", 0)); cy = -float(kv.get("20", 0))
            r = float(kv.get("40", 0))
            a0 = float(kv.get("50", 0))
            a1 = float(kv.get("51", 360))
            if a1 < a0:
                a1 += 360.0
            if r > 0:
                steps = max(12, int((a1 - a0) / 5))
                pts = []
                for i in range(steps + 1):
                    a = math.radians(a0 + (a1 - a0) * i / steps)
                    pts.append((cx + r * math.cos(a), cy - r * math.sin(a)))
                polys.append(pts)
        elif etype == "LWPOLYLINE":
            xs = [float(v) for c, v in data if c == "10"]
            ys = [-float(v) for c, v in data if c == "20"]
            closed = (int(kv.get("70", 0)) & 1) == 1
            pts = list(zip(xs, ys))
            if len(pts) >= 2:
                if closed and pts[0] != pts[-1]:
                    pts.append(pts[0])
                polys.append(pts)

    shape = make_normalized_path_shape(polys, name=src.stem, layer_index=default_layer, source_path=str(src))
    return [shape] if shape is not None else []


def import_dxf(path: Union[str, Path], default_layer: int = 2) -> List[Shape]:
    """Import DXF using ezdxf if installed, falling back to the built-in ASCII parser."""
    src = Path(path)
    try:
        import ezdxf  # type: ignore
    except ImportError:
        return _import_dxf_fallback(src, default_layer)

    doc = ezdxf.readfile(str(src))
    msp = doc.modelspace()
    polys: List[Polyline] = []

    for entity in msp:
        etype = entity.dxftype()
        if etype == "LINE":
            s, e = entity.dxf.start, entity.dxf.end
            polys.append([(float(s.x), -float(s.y)), (float(e.x), -float(e.y))])
        elif etype in ("LWPOLYLINE", "POLYLINE"):
            pts = [(float(p[0]), -float(p[1])) for p in entity.get_points("xy")] if etype == "LWPOLYLINE" else [
                (float(v.dxf.location.x), -float(v.dxf.location.y)) for v in entity.vertices
            ]
            if len(pts) >= 2:
                if getattr(entity, "is_closed", False) and pts[0] != pts[-1]:
                    pts.append(pts[0])
                polys.append(pts)
        elif etype == "CIRCLE":
            c = entity.dxf.center
            r = float(entity.dxf.radius)
            polys.append([(float(c.x) + r * math.cos(2 * math.pi * i / 64), -float(c.y) + r * math.sin(2 * math.pi * i / 64)) for i in range(65)])
        elif etype == "ARC":
            c = entity.dxf.center
            r = float(entity.dxf.radius)
            a0 = float(entity.dxf.start_angle)
            a1 = float(entity.dxf.end_angle)
            if a1 < a0:
                a1 += 360.0
            steps = max(12, int((a1 - a0) / 5))
            polys.append([
                (float(c.x) + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                 -float(c.y) - r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
                for i in range(steps + 1)
            ])
        elif etype in ("SPLINE", "ELLIPSE"):
            pts = [(float(p.x), -float(p.y)) for p in entity.flattening(0.2)]
            if len(pts) >= 2:
                polys.append(pts)

    shape = make_normalized_path_shape(polys, name=src.stem, layer_index=default_layer, source_path=str(src))
    return [shape] if shape is not None else []


def _read_bmp_grayscale(data: bytes) -> Tuple[int, int, bytes]:
    """Pure-Python 24/32-bit uncompressed BMP fallback reader."""
    if data[:2] != b"BM":
        raise ValueError("Formato immagine non supportato senza Pillow (installa Pillow).")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    w, h = struct.unpack_from("<ii", data, 18)
    bpp = struct.unpack_from("<H", data, 28)[0]
    if bpp not in (24, 32):
        raise ValueError(f"BMP {bpp}-bit non supportato senza Pillow.")
    top_down = h < 0
    h = abs(h)
    row_stride = ((bpp * w + 31) // 32) * 4
    bytes_per_px = bpp // 8
    out = bytearray(w * h)
    for y in range(h):
        src_y = y if top_down else (h - 1 - y)
        row_start = pixel_offset + src_y * row_stride
        for x in range(w):
            p = row_start + x * bytes_per_px
            b, g, r = data[p], data[p + 1], data[p + 2]
            out[y * w + x] = int(0.299 * r + 0.587 * g + 0.114 * b)
    return w, h, bytes(out)


def import_image(
    path: Union[str, Path],
    layer_index: int = 0,
    target_width_mm: float = 80.0,
    dpi: int = 254,
    max_pixels: int = 1200,
) -> Shape:
    """Import a raster image as an 8-bit grayscale Shape sized for K40 engraving."""
    src = Path(path)
    try:
        from PIL import Image  # type: ignore

        with Image.open(src) as img:
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                bg.alpha_composite(rgba)
                gray = bg.convert("L")
            else:
                gray = img.convert("L")
            w, h = gray.size
            if max(w, h) > max_pixels:
                ratio = max_pixels / max(w, h)
                gray = gray.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.LANCZOS)
                w, h = gray.size
            gray_bytes = gray.tobytes()
            aspect = h / max(1, w)
            width_mm = min(target_width_mm, (w / max(72, dpi)) * 25.4 if target_width_mm <= 0 else target_width_mm)
            height_mm = width_mm * aspect
    except ImportError:
        raw = src.read_bytes()
        w, h, gray_bytes = _read_bmp_grayscale(raw)
        aspect = h / max(1, w)
        width_mm = target_width_mm if target_width_mm > 0 else 80.0
        height_mm = width_mm * aspect

    return Shape(
        kind=ShapeKind.IMAGE,
        name=src.stem,
        layer_index=layer_index,
        x=15.0,
        y=15.0,
        width=round(width_mm, 2),
        height=round(height_mm, 2),
        image_width_px=w,
        image_height_px=h,
        image_gray_bytes=gray_bytes,
        image_dither_mode=DitherMode.FLOYD_STEINBERG,
        source_path=str(src),
    )
