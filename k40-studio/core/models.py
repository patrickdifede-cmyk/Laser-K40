"""Data models for shapes, layers, machine configuration, and projects."""

from __future__ import annotations

import base64
import copy
import math
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple

Point = Tuple[float, float]
Polyline = List[Point]


class LayerMode(str, Enum):
    LINE = "line"      # Vector cut / score
    FILL = "fill"      # Vector hatch fill (engraving)
    IMAGE = "image"    # Raster image engraving


class ShapeKind(str, Enum):
    RECT = "rect"
    ELLIPSE = "ellipse"
    LINE = "line"
    POLYGON = "polygon"
    PATH = "path"
    TEXT = "text"
    IMAGE = "image"


class DitherMode(str, Enum):
    FLOYD_STEINBERG = "floyd_steinberg"
    ATKINSON = "atkinson"
    ORDERED_BAYER = "ordered_bayer"
    THRESHOLD = "threshold"


class OriginCorner(str, Enum):
    TOP_LEFT = "top_left"        # Standard stock K40 home position (rear/top-left)
    BOTTOM_LEFT = "bottom_left"  # Optional flipped coordinate display


# LightBurn-inspired layer palette (20 distinct colors)
DEFAULT_PALETTE: List[Tuple[str, str]] = [
    ("#000000", "C00 Nero"),
    ("#0000FF", "C01 Blu"),
    ("#FF0000", "C02 Rosso"),
    ("#00A651", "C03 Verde"),
    ("#D97706", "C04 Arancione"),
    ("#00AEEF", "C05 Ciano"),
    ("#EC008C", "C06 Magenta"),
    ("#6B7280", "C07 Grigio"),
    ("#7C3AED", "C08 Viola"),
    ("#B45309", "C09 Marrone"),
    ("#10B981", "C10 Smeraldo"),
    ("#F43F5E", "C11 Corallo"),
    ("#3B82F6", "C12 Azzurro"),
    ("#84CC16", "C13 Lime"),
    ("#F59E0B", "C14 Ambra"),
    ("#14B8A6", "C15 Ottanio"),
]


@dataclass
class Layer:
    index: int
    name: str
    color: str
    mode: LayerMode = LayerMode.LINE
    speed_mm_s: float = 10.0
    power_pct: float = 65.0          # Reminder/display + raster contrast control (K40 stock uses physical dial)
    passes: int = 1
    output: bool = True
    visible: bool = True
    line_interval_mm: float = 0.1    # Used for Fill/Raster scanline spacing (0.1 mm ~ 254 DPI)
    bidirectional: bool = True
    overscan_mm: float = 2.0
    air_assist: bool = True
    pass_pause_s: float = 0.0
    z_step_mm: float = 0.0

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "color": self.color,
            "mode": self.mode.value,
            "speed_mm_s": self.speed_mm_s,
            "power_pct": self.power_pct,
            "passes": self.passes,
            "output": self.output,
            "visible": self.visible,
            "line_interval_mm": self.line_interval_mm,
            "bidirectional": self.bidirectional,
            "overscan_mm": self.overscan_mm,
            "air_assist": self.air_assist,
            "pass_pause_s": self.pass_pause_s,
            "z_step_mm": self.z_step_mm,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Layer":
        return cls(
            index=int(data["index"]),
            name=str(data.get("name", f"C{int(data['index']):02d}")),
            color=str(data.get("color", "#000000")),
            mode=LayerMode(data.get("mode", LayerMode.LINE.value)),
            speed_mm_s=float(data.get("speed_mm_s", 10.0)),
            power_pct=float(data.get("power_pct", 65.0)),
            passes=max(1, int(data.get("passes", 1))),
            output=bool(data.get("output", True)),
            visible=bool(data.get("visible", True)),
            line_interval_mm=max(0.0254, float(data.get("line_interval_mm", 0.1))),
            bidirectional=bool(data.get("bidirectional", True)),
            overscan_mm=max(0.0, float(data.get("overscan_mm", 2.0))),
            air_assist=bool(data.get("air_assist", True)),
            pass_pause_s=max(0.0, float(data.get("pass_pause_s", 0.0))),
            z_step_mm=float(data.get("z_step_mm", 0.0)),
        )


def create_default_layers() -> List[Layer]:
    """Create sensible LightBurn-like default K40 layers."""
    layers: List[Layer] = []
    for idx, (color, label) in enumerate(DEFAULT_PALETTE):
        if idx == 0:
            layers.append(Layer(idx, "Incisione", color, LayerMode.FILL, speed_mm_s=150.0, power_pct=20.0, line_interval_mm=0.1))
        elif idx == 1:
            layers.append(Layer(idx, "Linea / Marca", color, LayerMode.LINE, speed_mm_s=40.0, power_pct=15.0))
        elif idx == 2:
            layers.append(Layer(idx, "Taglio", color, LayerMode.LINE, speed_mm_s=8.0, power_pct=55.0, passes=1))
        else:
            layers.append(Layer(idx, label, color, LayerMode.LINE, speed_mm_s=15.0, power_pct=40.0))
    return layers


@dataclass
class MachineConfig:
    name: str = "K40 CO2 (M2 Nano)"
    bed_width_mm: float = 300.0
    bed_height_mm: float = 200.0
    board_profile: str = "M2"        # M2, M1, B2, A
    steps_per_mm: float = 39.37007874  # 1000 DPI (1 mil = 0.0254 mm)
    origin: OriginCorner = OriginCorner.TOP_LEFT
    rapid_speed_mm_s: float = 120.0
    frame_speed_mm_s: float = 60.0
    jog_speed_mm_s: float = 40.0
    pulse_duration_ms: int = 80
    invert_x: bool = False
    invert_y: bool = False
    swap_xy: bool = False
    home_on_finish: bool = True
    usb_vid: int = 0x1A86
    usb_pid: int = 0x5512
    usb_index: int = 0
    simulate_mode: bool = True       # Safe default until user clicks USB connect
    raster_dpi: int = 254            # 254 DPI = 0.1 mm/dot (10 dots/mm)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "bed_width_mm": self.bed_width_mm,
            "bed_height_mm": self.bed_height_mm,
            "board_profile": self.board_profile,
            "steps_per_mm": self.steps_per_mm,
            "origin": self.origin.value,
            "rapid_speed_mm_s": self.rapid_speed_mm_s,
            "frame_speed_mm_s": self.frame_speed_mm_s,
            "jog_speed_mm_s": self.jog_speed_mm_s,
            "pulse_duration_ms": self.pulse_duration_ms,
            "invert_x": self.invert_x,
            "invert_y": self.invert_y,
            "swap_xy": self.swap_xy,
            "home_on_finish": self.home_on_finish,
            "usb_vid": self.usb_vid,
            "usb_pid": self.usb_pid,
            "usb_index": self.usb_index,
            "simulate_mode": self.simulate_mode,
            "raster_dpi": self.raster_dpi,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MachineConfig":
        return cls(
            name=str(data.get("name", "K40 CO2 (M2 Nano)")),
            bed_width_mm=float(data.get("bed_width_mm", 300.0)),
            bed_height_mm=float(data.get("bed_height_mm", 200.0)),
            board_profile=str(data.get("board_profile", "M2")),
            steps_per_mm=float(data.get("steps_per_mm", 39.37007874)),
            origin=OriginCorner(data.get("origin", OriginCorner.TOP_LEFT.value)),
            rapid_speed_mm_s=float(data.get("rapid_speed_mm_s", 120.0)),
            frame_speed_mm_s=float(data.get("frame_speed_mm_s", 60.0)),
            jog_speed_mm_s=float(data.get("jog_speed_mm_s", 40.0)),
            pulse_duration_ms=int(data.get("pulse_duration_ms", 80)),
            invert_x=bool(data.get("invert_x", False)),
            invert_y=bool(data.get("invert_y", False)),
            swap_xy=bool(data.get("swap_xy", False)),
            home_on_finish=bool(data.get("home_on_finish", True)),
            usb_vid=int(data.get("usb_vid", 0x1A86)),
            usb_pid=int(data.get("usb_pid", 0x5512)),
            usb_index=int(data.get("usb_index", 0)),
            simulate_mode=bool(data.get("simulate_mode", True)),
            raster_dpi=int(data.get("raster_dpi", 254)),
        )


def _rotate_point(x: float, y: float, cx: float, cy: float, angle_deg: float) -> Point:
    if abs(angle_deg) < 1e-6:
        return (x, y)
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    dx, dy = x - cx, y - cy
    return (cx + dx * c - dy * s, cy + dx * s + dy * c)


@dataclass
class Shape:
    """Universal vector/text/raster shape stored in bed millimeters (top-left origin)."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    kind: ShapeKind = ShapeKind.RECT
    name: str = "Forma"
    layer_index: int = 2
    x: float = 10.0
    y: float = 10.0
    width: float = 40.0
    height: float = 30.0
    rotation_deg: float = 0.0
    corner_radius: float = 0.0
    sides: int = 6
    # For PATH / POLYGON / imported SVG & DXF (local coordinates normalized to 0..width, 0..height)
    paths: List[Polyline] = field(default_factory=list)
    closed: bool = True
    # For TEXT
    text: str = "K40"
    font_family: str = "Arial"
    font_size_mm: float = 14.0
    # For IMAGE (stored as grayscale 8-bit raw bytes row-major + dims)
    image_width_px: int = 0
    image_height_px: int = 0
    image_gray_bytes: bytes = b""
    image_dither_mode: DitherMode = DitherMode.FLOYD_STEINBERG
    image_threshold: int = 128
    image_invert: bool = False
    image_contrast: float = 1.0
    image_brightness: float = 0.0
    source_path: str = ""

    def clone(self) -> "Shape":
        return copy.deepcopy(self)

    def center(self) -> Point:
        return (self.x + self.width / 2.0, self.y + self.height / 2.0)

    def world_polylines(self, arc_segments: int = 64) -> List[Polyline]:
        """Generate world-space polylines (mm) including rotation."""
        cx, cy = self.center()
        raw_lines: List[Polyline] = []

        if self.kind == ShapeKind.RECT:
            w, h = self.width, self.height
            r = max(0.0, min(self.corner_radius, min(w, h) / 2.0))
            if r < 1e-4:
                pts = [
                    (self.x, self.y),
                    (self.x + w, self.y),
                    (self.x + w, self.y + h),
                    (self.x, self.y + h),
                    (self.x, self.y),
                ]
            else:
                pts = []
                corners = [
                    (self.x + w - r, self.y + r, -90, 0),
                    (self.x + w - r, self.y + h - r, 0, 90),
                    (self.x + r, self.y + h - r, 90, 180),
                    (self.x + r, self.y + r, 180, 270),
                ]
                seg = max(4, arc_segments // 8)
                for ccx, ccy, a0, a1 in corners:
                    for i in range(seg + 1):
                        a = math.radians(a0 + (a1 - a0) * i / seg)
                        pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
                pts.append(pts[0])
            raw_lines.append(pts)

        elif self.kind == ShapeKind.ELLIPSE:
            rx, ry = self.width / 2.0, self.height / 2.0
            pts = []
            for i in range(arc_segments + 1):
                a = 2.0 * math.pi * i / arc_segments
                pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
            raw_lines.append(pts)

        elif self.kind == ShapeKind.LINE:
            raw_lines.append([(self.x, self.y), (self.x + self.width, self.y + self.height)])

        elif self.kind == ShapeKind.POLYGON:
            n = max(3, self.sides)
            rx, ry = self.width / 2.0, self.height / 2.0
            pts = []
            for i in range(n + 1):
                a = -math.pi / 2.0 + 2.0 * math.pi * i / n
                pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
            raw_lines.append(pts)

        elif self.kind == ShapeKind.PATH:
            sx = self.width if self.width > 1e-9 else 1.0
            sy = self.height if self.height > 1e-9 else 1.0
            for poly in self.paths:
                if len(poly) < 2:
                    continue
                pts = [(self.x + px * sx, self.y + py * sy) for px, py in poly]
                raw_lines.append(pts)

        elif self.kind == ShapeKind.TEXT:
            if self.paths:
                sx = self.width if self.width > 1e-9 else 1.0
                sy = self.height if self.height > 1e-9 else 1.0
                for poly in self.paths:
                    if len(poly) >= 2:
                        raw_lines.append([(self.x + px * sx, self.y + py * sy) for px, py in poly])
            else:
                # Fallback stroke bounding box if text glyph outlines weren't generated yet
                raw_lines.append([
                    (self.x, self.y),
                    (self.x + self.width, self.y),
                    (self.x + self.width, self.y + self.height),
                    (self.x, self.y + self.height),
                    (self.x, self.y),
                ])

        elif self.kind == ShapeKind.IMAGE:
            raw_lines.append([
                (self.x, self.y),
                (self.x + self.width, self.y),
                (self.x + self.width, self.y + self.height),
                (self.x, self.y + self.height),
                (self.x, self.y),
            ])

        if abs(self.rotation_deg) < 1e-6:
            return raw_lines
        return [[_rotate_point(px, py, cx, cy, self.rotation_deg) for px, py in line] for line in raw_lines]

    def bounding_box(self) -> Tuple[float, float, float, float]:
        """Return (min_x, min_y, max_x, max_y) in world mm."""
        if abs(self.rotation_deg) < 1e-6 and self.kind in (
            ShapeKind.RECT, ShapeKind.ELLIPSE, ShapeKind.IMAGE, ShapeKind.POLYGON
        ):
            return (self.x, self.y, self.x + self.width, self.y + self.height)
        lines = self.world_polylines(arc_segments=32)
        xs: List[float] = []
        ys: List[float] = []
        for line in lines:
            for px, py in line:
                xs.append(px)
                ys.append(py)
        if not xs:
            return (self.x, self.y, self.x + self.width, self.y + self.height)
        return (min(xs), min(ys), max(xs), max(ys))

    def mirror_horizontal(self) -> None:
        if self.kind == ShapeKind.PATH and self.paths:
            self.paths = [[(1.0 - px, py) for px, py in line] for line in self.paths]
        elif self.kind == ShapeKind.LINE:
            self.x += self.width
            self.width = -self.width
        elif self.kind == ShapeKind.IMAGE and self.image_gray_bytes and self.image_width_px > 0:
            w, h = self.image_width_px, self.image_height_px
            out = bytearray(len(self.image_gray_bytes))
            for row in range(h):
                src = self.image_gray_bytes[row * w : (row + 1) * w]
                out[row * w : (row + 1) * w] = src[::-1]
            self.image_gray_bytes = bytes(out)

    def mirror_vertical(self) -> None:
        if self.kind == ShapeKind.PATH and self.paths:
            self.paths = [[(px, 1.0 - py) for px, py in line] for line in self.paths]
        elif self.kind == ShapeKind.LINE:
            self.y += self.height
            self.height = -self.height
        elif self.kind == ShapeKind.IMAGE and self.image_gray_bytes and self.image_width_px > 0:
            w, h = self.image_width_px, self.image_height_px
            out = bytearray(len(self.image_gray_bytes))
            for row in range(h):
                dst_row = h - 1 - row
                out[dst_row * w : (dst_row + 1) * w] = self.image_gray_bytes[row * w : (row + 1) * w]
            self.image_gray_bytes = bytes(out)

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "kind": self.kind.value,
            "name": self.name,
            "layer_index": self.layer_index,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "rotation_deg": self.rotation_deg,
            "corner_radius": self.corner_radius,
            "sides": self.sides,
            "paths": [[[round(px, 5), round(py, 5)] for px, py in line] for line in self.paths],
            "closed": self.closed,
            "text": self.text,
            "font_family": self.font_family,
            "font_size_mm": self.font_size_mm,
            "image_width_px": self.image_width_px,
            "image_height_px": self.image_height_px,
            "image_dither_mode": self.image_dither_mode.value,
            "image_threshold": self.image_threshold,
            "image_invert": self.image_invert,
            "image_contrast": self.image_contrast,
            "image_brightness": self.image_brightness,
            "source_path": self.source_path,
        }
        if self.image_gray_bytes:
            data["image_gray_b64"] = base64.b64encode(self.image_gray_bytes).decode("ascii")
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Shape":
        raw_b64 = data.get("image_gray_b64", "")
        raw_bytes = base64.b64decode(raw_b64) if raw_b64 else b""
        return cls(
            id=str(data.get("id", uuid.uuid4().hex[:12])),
            kind=ShapeKind(data.get("kind", ShapeKind.RECT.value)),
            name=str(data.get("name", "Forma")),
            layer_index=int(data.get("layer_index", 2)),
            x=float(data.get("x", 10.0)),
            y=float(data.get("y", 10.0)),
            width=float(data.get("width", 40.0)),
            height=float(data.get("height", 30.0)),
            rotation_deg=float(data.get("rotation_deg", 0.0)),
            corner_radius=float(data.get("corner_radius", 0.0)),
            sides=int(data.get("sides", 6)),
            paths=[[(float(p[0]), float(p[1])) for p in line] for line in data.get("paths", [])],
            closed=bool(data.get("closed", True)),
            text=str(data.get("text", "K40")),
            font_family=str(data.get("font_family", "Arial")),
            font_size_mm=float(data.get("font_size_mm", 14.0)),
            image_width_px=int(data.get("image_width_px", 0)),
            image_height_px=int(data.get("image_height_px", 0)),
            image_gray_bytes=raw_bytes,
            image_dither_mode=DitherMode(data.get("image_dither_mode", DitherMode.FLOYD_STEINBERG.value)),
            image_threshold=int(data.get("image_threshold", 128)),
            image_invert=bool(data.get("image_invert", False)),
            image_contrast=float(data.get("image_contrast", 1.0)),
            image_brightness=float(data.get("image_brightness", 0.0)),
            source_path=str(data.get("source_path", "")),
        )


def make_normalized_path_shape(
    polylines: List[Polyline],
    name: str = "Tracciato",
    layer_index: int = 2,
    closed: bool = False,
    source_path: str = "",
) -> Optional[Shape]:
    """Build a Shape whose `paths` are normalized into [0..1] x [0..1]."""
    valid = [p for p in polylines if len(p) >= 2]
    if not valid:
        return None
    xs = [pt[0] for line in valid for pt in line]
    ys = [pt[1] for line in valid for pt in line]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max(max_x - min_x, 1e-4)
    h = max(max_y - min_y, 1e-4)
    norm_paths = [[((px - min_x) / w, (py - min_y) / h) for px, py in line] for line in valid]
    return Shape(
        kind=ShapeKind.PATH,
        name=name,
        layer_index=layer_index,
        x=min_x,
        y=min_y,
        width=max(max_x - min_x, 0.1),
        height=max(max_y - min_y, 0.1),
        paths=norm_paths,
        closed=closed,
        source_path=source_path,
    )


@dataclass
class Project:
    name: str = "Nuovo Progetto"
    shapes: List[Shape] = field(default_factory=list)
    layers: List[Layer] = field(default_factory=create_default_layers)
    machine: MachineConfig = field(default_factory=MachineConfig)
    notes: str = ""

    def get_layer(self, index: int) -> Layer:
        for layer in self.layers:
            if layer.index == index:
                return layer
        return self.layers[0]

    def used_layer_indices(self) -> List[int]:
        return sorted({s.layer_index for s in self.shapes})

    def selection_bounds(self, shapes: Optional[List[Shape]] = None) -> Optional[Tuple[float, float, float, float]]:
        targets = self.shapes if shapes is None else shapes
        if not targets:
            return None
        boxes = [s.bounding_box() for s in targets]
        return (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )

    def to_dict(self) -> dict:
        return {
            "format": "k40-studio-project",
            "version": 1,
            "name": self.name,
            "notes": self.notes,
            "machine": self.machine.to_dict(),
            "layers": [l.to_dict() for l in self.layers],
            "shapes": [s.to_dict() for s in self.shapes],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Project":
        layers_data = data.get("layers", [])
        layers = [Layer.from_dict(ld) for ld in layers_data] if layers_data else create_default_layers()
        return cls(
            name=str(data.get("name", "Progetto")),
            notes=str(data.get("notes", "")),
            machine=MachineConfig.from_dict(data.get("machine", {})),
            layers=layers,
            shapes=[Shape.from_dict(sd) for sd in data.get("shapes", [])],
        )
