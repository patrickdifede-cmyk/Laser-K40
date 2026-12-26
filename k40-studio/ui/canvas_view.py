"""Interactive 2D K40 laser workspace canvas with drawing tools and live simulator."""

from __future__ import annotations

import math
from enum import Enum
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from core.dithering import dither_to_1bit
from core.models import LayerMode, Point, Project, Shape, ShapeKind
from core.path_planner import PlannedJob


class CanvasTool(str, Enum):
    SELECT = "select"
    RECT = "rect"
    ELLIPSE = "ellipse"
    LINE = "line"
    POLYGON = "polygon"
    TEXT = "text"


def text_to_normalized_paths(text: str, font_family: str = "Arial") -> Tuple[List[List[Point]], float]:
    """Convert text string into normalized vector glyph outlines + aspect ratio (w/h)."""
    path = QPainterPath()
    font = QFont(font_family)
    font.setPointSizeF(72.0)
    path.addText(0.0, 0.0, font, text or "K40")
    polys = path.toSubpathPolygons()
    if not polys:
        return [], 2.0
    xs: List[float] = []
    ys: List[float] = []
    raw_lines: List[List[Point]] = []
    for qpoly in polys:
        if qpoly.count() < 2:
            continue
        pts = [(float(qpoly.at(i).x()), float(qpoly.at(i).y())) for i in range(qpoly.count())]
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        raw_lines.append(pts)
        for px, py in pts:
            xs.append(px)
            ys.append(py)
    if not xs:
        return [], 2.0
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max(max_x - min_x, 1e-4)
    h = max(max_y - min_y, 1e-4)
    norm = [[((px - min_x) / w, (py - min_y) / h) for px, py in line] for line in raw_lines]
    return norm, w / h


class LaserCanvasWidget(QWidget):
    """High-DPI 2D bed canvas (1 world unit = 1 mm, origin top-left like stock K40)."""

    selection_changed = Signal(list)       # list of shape IDs
    shape_created = Signal(object)         # Shape
    shapes_modified = Signal()
    cursor_moved = Signal(float, float)    # x_mm, y_mm
    text_requested = Signal(float, float)  # x_mm, y_mm
    simulation_finished = Signal()
    delete_requested = Signal()

    def __init__(self, project: Project, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(480, 340)

        self.tool: CanvasTool = CanvasTool.SELECT
        self.active_layer_index: int = 2
        self.selected_ids: List[str] = []
        self.snap_mm: float = 1.0
        self.show_grid: bool = True
        self.show_dither_preview: bool = True

        # View transform (screen = origin + mm * zoom)
        self._zoom: float = 2.6
        self._pan_x: float = 48.0
        self._pan_y: float = 42.0

        # Interaction state
        self._panning = False
        self._last_pan = QPointF()
        self._drag_mode: str = ""  # "", "move", "resize", "draw"
        self._drag_start_mm: Point = (0.0, 0.0)
        self._drag_cur_mm: Point = (0.0, 0.0)
        self._drag_orig_shapes: Dict[str, Tuple[float, float, float, float]] = {}

        # Raster pixmap cache
        self._image_cache: Dict[str, Tuple[int, QPixmap]] = {}

        # Job simulation / live laser head state
        self._head_pos: Point = (0.0, 0.0)
        self._head_laser_on: bool = False
        self._sim_plan: Optional[PlannedJob] = None
        self._sim_segments: List[Tuple[Point, Point, bool, str]] = []  # (p0, p1, laser_on, color)
        self._sim_index: int = 0
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(16)
        self._sim_timer.timeout.connect(self._tick_simulation)
        self._sim_speed_factor: float = 1.0

    def set_project(self, project: Project) -> None:
        self.project = project
        self.selected_ids.clear()
        self._image_cache.clear()
        self.stop_simulation()
        self.fit_bed()

    def set_tool(self, tool: CanvasTool) -> None:
        self.tool = tool
        if tool == CanvasTool.SELECT:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)

    def invalidate_image_cache(self, shape_id: Optional[str] = None) -> None:
        if shape_id is None:
            self._image_cache.clear()
        else:
            self._image_cache.pop(shape_id, None)
        self.update()

    def set_head_position(self, x_mm: float, y_mm: float, laser_on: bool = False) -> None:
        self._head_pos = (x_mm, y_mm)
        self._head_laser_on = laser_on
        self.update()

    def fit_bed(self) -> None:
        bw = max(50.0, self.project.machine.bed_width_mm)
        bh = max(50.0, self.project.machine.bed_height_mm)
        avail_w = max(100.0, self.width() - 80.0)
        avail_h = max(100.0, self.height() - 80.0)
        self._zoom = max(0.4, min(avail_w / bw, avail_h / bh))
        self._pan_x = (self.width() - bw * self._zoom) / 2.0 + 10.0
        self._pan_y = (self.height() - bh * self._zoom) / 2.0 + 10.0
        self.update()

    # Coordinate conversion
    def mm_to_screen(self, x_mm: float, y_mm: float) -> QPointF:
        return QPointF(self._pan_x + x_mm * self._zoom, self._pan_y + y_mm * self._zoom)

    def screen_to_mm(self, sx: float, sy: float) -> Point:
        return ((sx - self._pan_x) / self._zoom, (sy - self._pan_y) / self._zoom)

    def _snap(self, val: float) -> float:
        if self.snap_mm <= 0:
            return val
        return round(val / self.snap_mm) * self.snap_mm

    def _find_shape_at(self, x_mm: float, y_mm: float) -> Optional[Shape]:
        tol = max(2.0, 6.0 / max(0.5, self._zoom))
        for shape in reversed(self.project.shapes):
            layer = self.project.get_layer(shape.layer_index)
            if not layer.visible:
                continue
            bx0, by0, bx1, by1 = shape.bounding_box()
            if (bx0 - tol) <= x_mm <= (bx1 + tol) and (by0 - tol) <= y_mm <= (by1 + tol):
                return shape
        return None

    def _is_on_resize_handle(self, sx: float, sy: float) -> bool:
        if len(self.selected_ids) != 1:
            return False
        s = self._get_shape_by_id(self.selected_ids[0])
        if s is None or abs(s.rotation_deg) > 1e-3:
            return False
        bx0, by0, bx1, by1 = s.bounding_box()
        hp = self.mm_to_screen(bx1, by1)
        return abs(sx - hp.x()) <= 8.0 and abs(sy - hp.y()) <= 8.0

    def _get_shape_by_id(self, sid: str) -> Optional[Shape]:
        for s in self.project.shapes:
            if s.id == sid:
                return s
        return None

    # Simulation API
    def start_simulation(self, plan: PlannedJob, speed_factor: float = 1.0) -> None:
        self.stop_simulation()
        segs: List[Tuple[Point, Point, bool, str]] = []
        cur: Point = (0.0, 0.0)
        for run in plan.raster_runs:
            p0 = (run.x_start_mm if run.forward else run.x_end_mm, run.y_mm)
            p1 = (run.x_end_mm if run.forward else run.x_start_mm, run.y_mm)
            if math.hypot(p0[0] - cur[0], p0[1] - cur[1]) > 0.05:
                segs.append((cur, p0, False, "#64748B"))
            segs.append((p0, p1, True, run.color))
            cur = p1
        for mv in plan.vector_moves:
            if len(mv.points) < 2:
                continue
            p_start = mv.points[0]
            if math.hypot(p_start[0] - cur[0], p_start[1] - cur[1]) > 0.05:
                segs.append((cur, p_start, False, "#64748B"))
            for i in range(len(mv.points) - 1):
                segs.append((mv.points[i], mv.points[i + 1], True, mv.color))
            cur = mv.points[-1]
        if self.project.machine.home_on_finish and math.hypot(cur[0], cur[1]) > 0.05:
            segs.append((cur, (0.0, 0.0), False, "#64748B"))
        self._sim_plan = plan
        self._sim_segments = segs
        self._sim_index = 0
        self._sim_speed_factor = max(0.5, speed_factor)
        if segs:
            self._sim_timer.start()
        else:
            self.simulation_finished.emit()
        self.update()

    def stop_simulation(self) -> None:
        self._sim_timer.stop()
        self._sim_segments = []
        self._sim_index = 0
        self._sim_plan = None
        self._head_laser_on = False
        self.update()

    def _tick_simulation(self) -> None:
        if not self._sim_segments:
            self.stop_simulation()
            return
        step = max(1, int(max(1, len(self._sim_segments) // 180) * self._sim_speed_factor))
        self._sim_index = min(len(self._sim_segments), self._sim_index + step)
        last = self._sim_segments[self._sim_index - 1]
        self._head_pos = last[1]
        self._head_laser_on = last[2]
        self.update()
        if self._sim_index >= len(self._sim_segments):
            self._sim_timer.stop()
            self._head_laser_on = False
            self.simulation_finished.emit()

    # Events
    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        pos = event.position()
        before_mm = self.screen_to_mm(pos.x(), pos.y())
        self._zoom = max(0.3, min(30.0, self._zoom * factor))
        self._pan_x = pos.x() - before_mm[0] * self._zoom
        self._pan_y = pos.y() - before_mm[1] * self._zoom
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        pos = event.position()
        mx, my = self.screen_to_mm(pos.x(), pos.y())

        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.AltModifier)
        ):
            self._panning = True
            self._last_pan = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self.tool == CanvasTool.TEXT:
            self.text_requested.emit(self._snap(mx), self._snap(my))
            return

        if self.tool == CanvasTool.SELECT:
            if self._is_on_resize_handle(pos.x(), pos.y()):
                s = self._get_shape_by_id(self.selected_ids[0])
                if s is not None:
                    self._drag_mode = "resize"
                    self._drag_start_mm = (mx, my)
                    self._drag_orig_shapes = {s.id: (s.x, s.y, s.width, s.height)}
                    return

            hit = self._find_shape_at(mx, my)
            if hit is not None:
                shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if shift:
                    if hit.id in self.selected_ids:
                        self.selected_ids.remove(hit.id)
                    else:
                        self.selected_ids.append(hit.id)
                elif hit.id not in self.selected_ids:
                    self.selected_ids = [hit.id]
                self._drag_mode = "move"
                self._drag_start_mm = (mx, my)
                self._drag_orig_shapes = {
                    s.id: (s.x, s.y, s.width, s.height)
                    for s in self.project.shapes
                    if s.id in self.selected_ids
                }
                self.selection_changed.emit(list(self.selected_ids))
            else:
                self.selected_ids = []
                self.selection_changed.emit([])
            self.update()
            return

        # Drawing tool
        self._drag_mode = "draw"
        sx, sy = self._snap(mx), self._snap(my)
        self._drag_start_mm = (sx, sy)
        self._drag_cur_mm = (sx, sy)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        mx, my = self.screen_to_mm(pos.x(), pos.y())
        self.cursor_moved.emit(mx, my)

        if self._panning:
            delta = pos - self._last_pan
            self._pan_x += delta.x()
            self._pan_y += delta.y()
            self._last_pan = pos
            self.update()
            return

        if self._drag_mode == "move":
            dx = self._snap(mx - self._drag_start_mm[0])
            dy = self._snap(my - self._drag_start_mm[1])
            for sid, (ox, oy, _ow, _oh) in self._drag_orig_shapes.items():
                s = self._get_shape_by_id(sid)
                if s is not None:
                    s.x = ox + dx
                    s.y = oy + dy
            self.update()
            return

        if self._drag_mode == "resize":
            for sid, (ox, oy, ow, oh) in self._drag_orig_shapes.items():
                s = self._get_shape_by_id(sid)
                if s is not None:
                    nw = max(1.0, self._snap(mx - ox))
                    nh = max(1.0, self._snap(my - oy))
                    if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and oh > 0.01:
                        ratio = ow / oh
                        nh = max(1.0, nw / ratio)
                    s.width = nw
                    s.height = nh
            self.update()
            return

        if self._drag_mode == "draw":
            self._drag_cur_mm = (self._snap(mx), self._snap(my))
            self.update()
            return

        if self.tool == CanvasTool.SELECT:
            if self._is_on_resize_handle(pos.x(), pos.y()):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.set_tool(self.tool)
            return

        if self._drag_mode in ("move", "resize"):
            self._drag_mode = ""
            self.shapes_modified.emit()
            self.selection_changed.emit(list(self.selected_ids))
            self.update()
            return

        if self._drag_mode == "draw":
            self._drag_mode = ""
            x0, y0 = self._drag_start_mm
            x1, y1 = self._drag_cur_mm
            if self.tool == CanvasTool.LINE:
                if math.hypot(x1 - x0, y1 - y0) >= 1.0:
                    shape = Shape(
                        kind=ShapeKind.LINE,
                        name="Linea",
                        layer_index=self.active_layer_index,
                        x=x0,
                        y=y0,
                        width=x1 - x0,
                        height=y1 - y0,
                    )
                    self.shape_created.emit(shape)
            else:
                rx, ry = min(x0, x1), min(y0, y1)
                rw, rh = abs(x1 - x0), abs(y1 - y0)
                if rw >= 1.0 and rh >= 1.0:
                    if self.tool == CanvasTool.RECT:
                        shape = Shape(kind=ShapeKind.RECT, name="Rettangolo", layer_index=self.active_layer_index, x=rx, y=ry, width=rw, height=rh)
                    elif self.tool == CanvasTool.ELLIPSE:
                        shape = Shape(kind=ShapeKind.ELLIPSE, name="Ellisse", layer_index=self.active_layer_index, x=rx, y=ry, width=rw, height=rh)
                    elif self.tool == CanvasTool.POLYGON:
                        shape = Shape(kind=ShapeKind.POLYGON, name="Poligono", layer_index=self.active_layer_index, x=rx, y=ry, width=rw, height=rh, sides=6)
                    else:
                        shape = None
                    if shape is not None:
                        self.shape_created.emit(shape)
            self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selected_ids:
            self.delete_requested.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.set_tool(CanvasTool.SELECT)
            return
        step = 5.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1.0
        dx, dy = 0.0, 0.0
        if event.key() == Qt.Key.Key_Left:
            dx = -step
        elif event.key() == Qt.Key.Key_Right:
            dx = step
        elif event.key() == Qt.Key.Key_Up:
            dy = -step
        elif event.key() == Qt.Key.Key_Down:
            dy = step
        if (dx or dy) and self.selected_ids:
            for sid in self.selected_ids:
                s = self._get_shape_by_id(sid)
                if s is not None:
                    s.x += dx
                    s.y += dy
            self.shapes_modified.emit()
            self.selection_changed.emit(list(self.selected_ids))
            self.update()
            return
        super().keyPressEvent(event)

    # Rendering
    def _get_image_pixmap(self, shape: Shape) -> Optional[QPixmap]:
        if not shape.image_gray_bytes or shape.image_width_px <= 0 or shape.image_height_px <= 0:
            return None
        key_hash = hash((
            shape.image_width_px,
            shape.image_height_px,
            shape.image_dither_mode.value,
            shape.image_threshold,
            shape.image_contrast,
            shape.image_brightness,
            shape.image_invert,
            self.show_dither_preview,
            len(shape.image_gray_bytes),
        ))
        cached = self._image_cache.get(shape.id)
        if cached and cached[0] == key_hash:
            return cached[1]

        w, h = shape.image_width_px, shape.image_height_px
        if self.show_dither_preview and w * h <= 400_000:
            rows = dither_to_1bit(
                shape.image_gray_bytes,
                w,
                h,
                mode=shape.image_dither_mode,
                threshold=shape.image_threshold,
                contrast=shape.image_contrast,
                brightness=shape.image_brightness,
                invert=shape.image_invert,
            )
            buf = bytearray(w * h)
            for y, row in enumerate(rows):
                off = y * w
                for x in range(w):
                    buf[off + x] = 20 if row[x] == 1 else 245
            qimg = QImage(bytes(buf), w, h, w, QImage.Format.Format_Grayscale8).copy()
        else:
            qimg = QImage(shape.image_gray_bytes, w, h, w, QImage.Format.Format_Grayscale8).copy()

        pm = QPixmap.fromImage(qimg)
        self._image_cache[shape.id] = (key_hash, pm)
        return pm

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Workspace background
        painter.fillRect(self.rect(), QColor("#16181C"))

        bw = self.project.machine.bed_width_mm
        bh = self.project.machine.bed_height_mm
        bed_tl = self.mm_to_screen(0.0, 0.0)
        bed_br = self.mm_to_screen(bw, bh)
        bed_rect = QRectF(bed_tl, bed_br)

        # Bed surface (crisp bright cutting bed like LightBurn)
        painter.fillRect(bed_rect, QColor("#F8FAFC"))

        # Grid lines
        if self.show_grid:
            step = 10.0 if self._zoom >= 1.5 else 25.0
            minor_pen = QPen(QColor("#E2E8F0"), 1)
            major_pen = QPen(QColor("#CBD5E1"), 1)
            x = 0.0
            while x <= bw + 0.01:
                p0 = self.mm_to_screen(x, 0.0)
                p1 = self.mm_to_screen(x, bh)
                painter.setPen(major_pen if (int(round(x)) % 50 == 0) else minor_pen)
                painter.drawLine(p0, p1)
                x += step
            y = 0.0
            while y <= bh + 0.01:
                p0 = self.mm_to_screen(0.0, y)
                p1 = self.mm_to_screen(bw, y)
                painter.setPen(major_pen if (int(round(y)) % 50 == 0) else minor_pen)
                painter.drawLine(p0, p1)
                y += step

        # Bed border & rulers
        painter.setPen(QPen(QColor("#475569"), 1.6))
        painter.drawRect(bed_rect)

        # Millimeter ticks around top & left edges
        ruler_font = QFont("Segoe UI", 8)
        painter.setFont(ruler_font)
        painter.setPen(QColor("#94A3B8"))
        tick_step = 50 if self._zoom < 2.0 else 25
        for x in range(0, int(bw) + 1, tick_step):
            sp = self.mm_to_screen(float(x), 0.0)
            painter.drawText(int(sp.x()) - 10, int(bed_tl.y()) - 7, f"{x}")
        for y in range(0, int(bh) + 1, tick_step):
            sp = self.mm_to_screen(0.0, float(y))
            painter.drawText(max(2, int(bed_tl.x()) - 28), int(sp.y()) + 4, f"{y}")

        # Origin crosshair (stock K40 home = top-left)
        painter.setPen(QPen(QColor("#EF4444"), 2))
        painter.drawLine(QPointF(bed_tl.x() - 7, bed_tl.y()), QPointF(bed_tl.x() + 14, bed_tl.y()))
        painter.drawLine(QPointF(bed_tl.x(), bed_tl.y() - 7), QPointF(bed_tl.x(), bed_tl.y() + 14))
        painter.setBrush(QColor("#EF4444"))
        painter.drawEllipse(bed_tl, 3.5, 3.5)

        # Render shapes
        for shape in self.project.shapes:
            layer = self.project.get_layer(shape.layer_index)
            if not layer.visible:
                continue
            color = QColor(layer.color)
            selected = shape.id in self.selected_ids

            if shape.kind == ShapeKind.IMAGE:
                pm = self._get_image_pixmap(shape)
                p0 = self.mm_to_screen(shape.x, shape.y)
                p1 = self.mm_to_screen(shape.x + shape.width, shape.y + shape.height)
                target = QRectF(p0, p1)
                if pm is not None:
                    painter.save()
                    if abs(shape.rotation_deg) > 1e-4:
                        c = target.center()
                        painter.translate(c)
                        painter.rotate(shape.rotation_deg)
                        painter.translate(-c)
                    painter.drawPixmap(target.toRect(), pm)
                    painter.restore()
                if selected:
                    painter.setPen(QPen(QColor("#0EA5E9"), 2, Qt.PenStyle.DashLine))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(target)
                continue

            polys = shape.world_polylines(arc_segments=64)
            pen = QPen(color, 2.2 if selected else 1.5)
            if not layer.output:
                pen.setStyle(Qt.PenStyle.DotLine)
            painter.setPen(pen)

            fill_brush = QBrush(QColor(color.red(), color.green(), color.blue(), 42)) if layer.mode == LayerMode.FILL else Qt.BrushStyle.NoBrush
            painter.setBrush(fill_brush)

            for poly in polys:
                if len(poly) < 2:
                    continue
                qpath = QPainterPath()
                sp0 = self.mm_to_screen(poly[0][0], poly[0][1])
                qpath.moveTo(sp0)
                for pt in poly[1:]:
                    sp = self.mm_to_screen(pt[0], pt[1])
                    qpath.lineTo(sp)
                painter.drawPath(qpath)

            if selected:
                bx0, by0, bx1, by1 = shape.bounding_box()
                srect = QRectF(self.mm_to_screen(bx0, by0), self.mm_to_screen(bx1, by1))
                painter.setPen(QPen(QColor("#0EA5E9"), 1.6, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(srect)
                if len(self.selected_ids) == 1 and abs(shape.rotation_deg) < 1e-3:
                    painter.setBrush(QColor("#0EA5E9"))
                    painter.setPen(QPen(QColor("#FFFFFF"), 1))
                    painter.drawRect(QRectF(srect.right() - 5, srect.bottom() - 5, 10, 10))

        # Active drawing preview
        if self._drag_mode == "draw":
            x0, y0 = self._drag_start_mm
            x1, y1 = self._drag_cur_mm
            p0 = self.mm_to_screen(x0, y0)
            p1 = self.mm_to_screen(x1, y1)
            layer = self.project.get_layer(self.active_layer_index)
            painter.setPen(QPen(QColor(layer.color), 1.8, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self.tool == CanvasTool.LINE:
                painter.drawLine(p0, p1)
            elif self.tool == CanvasTool.ELLIPSE:
                painter.drawEllipse(QRectF(p0, p1).normalized())
            else:
                painter.drawRect(QRectF(p0, p1).normalized())

        # Simulation trail overlay
        if self._sim_segments:
            limit = min(self._sim_index, len(self._sim_segments))
            for i in range(limit):
                p0, p1, laser_on, col = self._sim_segments[i]
                sp0 = self.mm_to_screen(p0[0], p0[1])
                sp1 = self.mm_to_screen(p1[0], p1[1])
                if laser_on:
                    painter.setPen(QPen(QColor("#F97316"), 2.0))
                else:
                    painter.setPen(QPen(QColor(100, 116, 139, 130), 1.0, Qt.PenStyle.DashLine))
                painter.drawLine(sp0, sp1)

        # Live laser head marker
        hp = self.mm_to_screen(self._head_pos[0], self._head_pos[1])
        head_color = QColor("#EF4444") if self._head_laser_on else QColor("#0284C7")
        painter.setPen(QPen(head_color, 1.8))
        painter.setBrush(QBrush(QColor(head_color.red(), head_color.green(), head_color.blue(), 80)))
        painter.drawEllipse(hp, 7, 7)
        painter.drawLine(QPointF(hp.x() - 10, hp.y()), QPointF(hp.x() + 10, hp.y()))
        painter.drawLine(QPointF(hp.x(), hp.y() - 10), QPointF(hp.x(), hp.y() + 10))
        painter.end()
