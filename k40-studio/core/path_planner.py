"""Job path planner: turns Project shapes and layers into ordered laser operations."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from core.dithering import dither_to_1bit, resize_grayscale_nearest
from core.models import Layer, LayerMode, Point, Polyline, Project, Shape, ShapeKind


@dataclass
class VectorMove:
    points: Polyline
    speed_mm_s: float
    power_pct: float
    layer_index: int
    color: str
    is_fill: bool = False


@dataclass
class RasterRun:
    y_mm: float
    x_start_mm: float
    x_end_mm: float
    forward: bool
    speed_mm_s: float
    power_pct: float
    overscan_mm: float
    step_mm: float
    layer_index: int
    color: str


@dataclass
class PlannedJob:
    vector_moves: List[VectorMove] = field(default_factory=list)
    raster_runs: List[RasterRun] = field(default_factory=list)
    bounds_mm: Optional[Tuple[float, float, float, float]] = None
    cut_distance_mm: float = 0.0
    rapid_distance_mm: float = 0.0
    estimated_seconds: float = 0.0
    warnings: List[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.vector_moves and not self.raster_runs


def _poly_length(pts: Polyline) -> float:
    total = 0.0
    for i in range(len(pts) - 1):
        total += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
    return total


def _hatch_polylines(polylines: List[Polyline], interval_mm: float) -> List[Polyline]:
    """Generate horizontal even-odd scanline hatch segments inside closed polylines."""
    if not polylines or interval_mm <= 0:
        return []
    edges: List[Tuple[float, float, float, float]] = []
    min_y = float("inf")
    max_y = float("-inf")

    for poly in polylines:
        if len(poly) < 3:
            continue
        pts = list(poly)
        if math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-4:
            pts.append(pts[0])
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            if abs(y2 - y1) < 1e-9:
                continue
            edges.append((x1, y1, x2, y2))
            min_y = min(min_y, y1, y2)
            max_y = max(max_y, y1, y2)

    if not edges or min_y >= max_y:
        return []

    segments: List[Polyline] = []
    y = min_y + interval_mm * 0.5
    row_idx = 0
    while y < max_y:
        xs: List[float] = []
        for x1, y1, x2, y2 in edges:
            if (y1 <= y < y2) or (y2 <= y < y1):
                t = (y - y1) / (y2 - y1)
                xs.append(x1 + t * (x2 - x1))
        xs.sort()
        row_segs: List[Polyline] = []
        for i in range(0, len(xs) - 1, 2):
            x_a, x_b = xs[i], xs[i + 1]
            if x_b - x_a > 0.02:
                row_segs.append([(x_a, y), (x_b, y)])
        if row_idx % 2 == 1:
            row_segs.reverse()
            row_segs = [[seg[1], seg[0]] for seg in row_segs]
        segments.extend(row_segs)
        y += interval_mm
        row_idx += 1

    return segments


def _optimize_vector_order(moves: List[VectorMove], start_pos: Point = (0.0, 0.0)) -> List[VectorMove]:
    """Greedy nearest-neighbor optimization with segment reversal for minimal travel."""
    if len(moves) <= 2:
        return moves
    remaining = list(moves)
    ordered: List[VectorMove] = []
    cur = start_pos
    while remaining:
        best_idx = 0
        best_dist = float("inf")
        best_rev = False
        for i, mv in enumerate(remaining):
            d_start = math.hypot(mv.points[0][0] - cur[0], mv.points[0][1] - cur[1])
            d_end = math.hypot(mv.points[-1][0] - cur[0], mv.points[-1][1] - cur[1])
            if d_start < best_dist:
                best_dist = d_start
                best_idx = i
                best_rev = False
            if d_end < best_dist:
                best_dist = d_end
                best_idx = i
                best_rev = True
        chosen = remaining.pop(best_idx)
        if best_rev:
            chosen = VectorMove(
                points=list(reversed(chosen.points)),
                speed_mm_s=chosen.speed_mm_s,
                power_pct=chosen.power_pct,
                layer_index=chosen.layer_index,
                color=chosen.color,
                is_fill=chosen.is_fill,
            )
        ordered.append(chosen)
        cur = chosen.points[-1]
    return ordered


def _raster_runs_for_image(shape: Shape, layer: Layer, bed_dpi: int) -> List[RasterRun]:
    """Convert an Image shape into contiguous horizontal burning runs."""
    if not shape.image_gray_bytes or shape.image_width_px <= 0 or shape.image_height_px <= 0:
        return []
    step_mm = max(0.05, layer.line_interval_mm)
    dst_w = max(1, min(1600, int(round(shape.width / step_mm))))
    dst_h = max(1, min(1600, int(round(shape.height / step_mm))))

    gray = shape.image_gray_bytes
    src_w, src_h = shape.image_width_px, shape.image_height_px
    if src_w != dst_w or src_h != dst_h:
        try:
            from PIL import Image  # type: ignore

            img = Image.frombytes("L", (src_w, src_h), gray)
            img = img.resize((dst_w, dst_h), Image.LANCZOS)
            gray = img.tobytes()
        except ImportError:
            gray = resize_grayscale_nearest(gray, src_w, src_h, dst_w, dst_h)

    matrix = dither_to_1bit(
        gray,
        dst_w,
        dst_h,
        mode=shape.image_dither_mode,
        threshold=shape.image_threshold,
        contrast=shape.image_contrast,
        brightness=shape.image_brightness,
        invert=shape.image_invert,
    )

    runs: List[RasterRun] = []
    for row_idx, row in enumerate(matrix):
        y_mm = shape.y + (row_idx + 0.5) * (shape.height / dst_h)
        forward = True if not layer.bidirectional else (row_idx % 2 == 0)
        x = 0
        row_runs: List[RasterRun] = []
        while x < dst_w:
            if row[x] == 1:
                start_x = x
                while x < dst_w and row[x] == 1:
                    x += 1
                end_x = x
                x0 = shape.x + start_x * (shape.width / dst_w)
                x1 = shape.x + end_x * (shape.width / dst_w)
                row_runs.append(
                    RasterRun(
                        y_mm=y_mm,
                        x_start_mm=x0,
                        x_end_mm=x1,
                        forward=forward,
                        speed_mm_s=layer.speed_mm_s,
                        power_pct=layer.power_pct,
                        overscan_mm=layer.overscan_mm,
                        step_mm=shape.height / dst_h,
                        layer_index=layer.index,
                        color=layer.color,
                    )
                )
            else:
                x += 1
        if not forward:
            row_runs.reverse()
        runs.extend(row_runs)
    return runs


def build_job_plan(
    project: Project,
    only_shapes: Optional[List[Shape]] = None,
    optimize: bool = True,
) -> PlannedJob:
    """Build an ordered cutting/engraving plan (rasters & fills first, then cuts)."""
    plan = PlannedJob()
    source_shapes = project.shapes if only_shapes is None else only_shapes
    machine = project.machine
    active_shapes = [s for s in source_shapes if project.get_layer(s.layer_index).output]
    if not active_shapes:
        return plan

    # Group layers: IMAGE first, then FILL, then LINE (so parts aren't cut loose before engraving)
    mode_order = {LayerMode.IMAGE: 0, LayerMode.FILL: 1, LayerMode.LINE: 2}
    ordered_layers = sorted(project.layers, key=lambda l: (mode_order.get(l.mode, 2), l.index))

    min_x, min_y = float("inf"), float("inf")
    max_x, max_y = float("-inf"), float("-inf")
    cur_pos: Point = (0.0, 0.0)
    cut_dist = 0.0
    rapid_dist = 0.0
    est_s = 0.0

    for layer in ordered_layers:
        if not layer.output:
            continue
        layer_shapes = [s for s in active_shapes if s.layer_index == layer.index]
        if not layer_shapes:
            continue

        for p in range(max(1, layer.passes)):
            # 1) Image raster shapes
            for s in layer_shapes:
                bb = s.bounding_box()
                min_x, min_y = min(min_x, bb[0]), min(min_y, bb[1])
                max_x, max_y = max(max_x, bb[2]), max(max_y, bb[3])
                if bb[0] < -0.1 or bb[1] < -0.1 or bb[2] > machine.bed_width_mm + 0.1 or bb[3] > machine.bed_height_mm + 0.1:
                    msg = f"'{s.name}' esce dall'area utile ({machine.bed_width_mm:.0f}x{machine.bed_height_mm:.0f} mm)."
                    if msg not in plan.warnings:
                        plan.warnings.append(msg)

                if s.kind == ShapeKind.IMAGE:
                    runs = _raster_runs_for_image(s, layer, machine.raster_dpi)
                    plan.raster_runs.extend(runs)
                    for r in runs:
                        rx0 = r.x_start_mm if r.forward else r.x_end_mm
                        rx1 = r.x_end_mm if r.forward else r.x_start_mm
                        rapid_dist += math.hypot(rx0 - cur_pos[0], r.y_mm - cur_pos[1])
                        seg_len = abs(rx1 - rx0)
                        cut_dist += seg_len
                        est_s += seg_len / max(1.0, layer.speed_mm_s)
                        cur_pos = (rx1, r.y_mm)

            # 2) Vector shapes (FILL or LINE)
            layer_moves: List[VectorMove] = []
            for s in layer_shapes:
                if s.kind == ShapeKind.IMAGE:
                    continue
                polys = s.world_polylines()
                if layer.mode == LayerMode.FILL:
                    hatches = _hatch_polylines(polys, max(0.05, layer.line_interval_mm))
                    for seg in hatches:
                        layer_moves.append(
                            VectorMove(
                                points=seg,
                                speed_mm_s=layer.speed_mm_s,
                                power_pct=layer.power_pct,
                                layer_index=layer.index,
                                color=layer.color,
                                is_fill=True,
                            )
                        )
                else:
                    for poly in polys:
                        if len(poly) >= 2:
                            layer_moves.append(
                                VectorMove(
                                    points=poly,
                                    speed_mm_s=layer.speed_mm_s,
                                    power_pct=layer.power_pct,
                                    layer_index=layer.index,
                                    color=layer.color,
                                    is_fill=False,
                                )
                            )

            if optimize and layer.mode == LayerMode.LINE:
                layer_moves = _optimize_vector_order(layer_moves, cur_pos)

            for mv in layer_moves:
                rapid_dist += math.hypot(mv.points[0][0] - cur_pos[0], mv.points[0][1] - cur_pos[1])
                seg_len = _poly_length(mv.points)
                cut_dist += seg_len
                est_s += seg_len / max(0.5, mv.speed_mm_s)
                cur_pos = mv.points[-1]
                plan.vector_moves.append(mv)

    if min_x < max_x and min_y < max_y:
        plan.bounds_mm = (min_x, min_y, max_x, max_y)
    elif min_x < float("inf"):
        plan.bounds_mm = (min_x, min_y, max_x, max_y)

    if machine.home_on_finish and cur_pos != (0.0, 0.0):
        rapid_dist += math.hypot(cur_pos[0], cur_pos[1])

    est_s += rapid_dist / max(10.0, machine.rapid_speed_mm_s)
    plan.cut_distance_mm = round(cut_dist, 2)
    plan.rapid_distance_mm = round(rapid_dist, 2)
    plan.estimated_seconds = round(est_s, 1)
    return plan


def build_frame_points(bounds: Tuple[float, float, float, float], pad_mm: float = 0.0) -> Polyline:
    """Return closed rectangular framing polyline around bounds."""
    x0, y0, x1, y1 = bounds
    x0 = max(0.0, x0 - pad_mm)
    y0 = max(0.0, y0 - pad_mm)
    x1 = x1 + pad_mm
    y1 = y1 + pad_mm
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
