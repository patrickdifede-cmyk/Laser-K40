"""LHYMICRO-GL (EGV) encoder for stock K40 CO2 laser controllers (M2 Nano / M1 / B2 / A).

Native resolution: 1000 DPI = 1 mil = 0.0254 mm per step (39.37007874 steps/mm).
Note on power: Stock M2 Nano boards do NOT regulate tube current via USB;
laser power is set on the K40 physical potentiometer / digital panel.
The encoder switches the beam ON ('D') / OFF ('U') with calibrated speeds
and supports full raster dithering for shaded engraving.
"""

from __future__ import annotations

import math
from typing import List, Tuple

from core.models import MachineConfig, Polyline
from core.path_planner import PlannedJob, RasterRun, VectorMove, build_frame_points

# LHYMICRO-GL distance character codes
_DIST_ALPHA = [ord(ch) for ch in "abcdefghijklmnopqrstuvwxy"]  # 1..25


def encode_distance(steps: int) -> bytes:
    """Encode a non-negative integer step count into LHYMICRO-GL distance bytes.

    - 1..25  -> 'a'..'y'
    - 26..51 -> '|a'..'|\x79' (actually '|' + char for +26? Standard: 255 -> 'z',
      multiple of 25 -> 'z' = 255, remainder 1..25 -> 'a'..'y', 26..51 -> '|\x61'..'|\x7a'!)
    Standard LHYMICRO-GL encoding (used by K40 Whisperer & MeerK40t):
      - Repeated 'z' for each chunk of 255 steps
      - Remainder 52..254 -> 3-digit ASCII decimal (e.g. '120')
      - Remainder 26..51  -> '|' + chr(ord('a') + rem - 26)
      - Remainder 1..25   -> chr(ord('a') + rem - 1)
    """
    n = int(round(steps))
    if n <= 0:
        return b""
    out = bytearray()
    while n >= 255:
        out.append(ord("z"))
        n -= 255
    if n >= 52:
        out.extend(f"{n:03d}".encode("ascii"))
    elif n >= 26:
        out.append(ord("|"))
        out.append(_DIST_ALPHA[n - 26])
    elif n >= 1:
        out.append(_DIST_ALPHA[n - 1])
    return bytes(out)


# Board timing profile constants (period multiplier for 16-bit timer delay: V = 65536 - delay)
_BOARD_PROFILES = {
    "M2": {"b": 0.001, "m": 0.0012120, "clock": 21118400.0, "default_accel": 1},
    "M1": {"b": 0.001, "m": 0.0012120, "clock": 21118400.0, "default_accel": 1},
    "B2": {"b": 0.001, "m": 0.0012120, "clock": 21118400.0, "default_accel": 1},
    "A":  {"b": 0.001, "m": 0.0015000, "clock": 21118400.0, "default_accel": 1},
}


def make_speed_code(speed_mm_s: float, board_profile: str = "M2", raster: bool = False) -> bytes:
    """Compute a LHYMICRO-GL speed code string ('CV...1C') for M2/M1/B2/A controllers."""
    profile = _BOARD_PROFILES.get(board_profile.upper(), _BOARD_PROFILES["M2"])
    v_mm = max(0.5, min(600.0, float(speed_mm_s)))

    # 1000 DPI: steps_per_sec = v_mm / 0.0254
    steps_per_sec = v_mm / 0.0254
    # Period in timer ticks (empirical calibrated mapping matching K40 M2 Nano 16-bit timer)
    period_ms = 1000.0 / steps_per_sec
    delay = int(round(period_ms / max(1e-6, profile["m"]) * (1.0 if not raster else 0.96)))
    delay = max(1, min(65530, delay))

    value_16 = 65536 - delay
    hi = (value_16 >> 8) & 0xFF
    lo = value_16 & 0xFF

    # Diagonal correction factor (scaled integer 000..255)
    diag = int(round(max(0, min(255, hi // 2))))
    accel = profile["default_accel"]

    # Format: CV + 6-digit timer (hi, lo) + accel + '000000' + 3-digit diag + '1C'
    code = f"CV{hi:03d}{lo:03d}{accel}000000{diag:03d}1C"
    return code.encode("ascii")


class EGVEncoder:
    """Stateful encoder generating LHYMICRO-GL byte streams for the stock K40 M2 Nano."""

    def __init__(self, machine: MachineConfig):
        self.machine = machine
        self.cur_x = 0  # integer steps
        self.cur_y = 0
        self._buf = bytearray()
        self._laser_on = False
        self._cur_dir_x = ord("R")
        self._cur_dir_y = ord("B")

    def mm_to_steps(self, x_mm: float, y_mm: float) -> Tuple[int, int]:
        scale = self.machine.steps_per_mm
        sx = x_mm
        sy = y_mm
        if self.machine.swap_xy:
            sx, sy = sy, sx
        if self.machine.invert_x:
            sx = self.machine.bed_width_mm - sx
        if self.machine.invert_y:
            sy = self.machine.bed_height_mm - sy
        return (int(round(sx * scale)), int(round(sy * scale)))

    def clear(self) -> None:
        self._buf.clear()
        self._laser_on = False

    def get_bytes(self) -> bytes:
        return bytes(self._buf)

    def _emit_laser(self, on: bool) -> None:
        if on != self._laser_on:
            self._buf.append(ord("D") if on else ord("U"))
            self._laser_on = on

    def _emit_delta_steps(self, dx: int, dy: int, laser_on: bool) -> None:
        """Emit relative step move using cardinal (L/R/T/B) or diagonal (M) commands."""
        if dx == 0 and dy == 0:
            return
        self._emit_laser(laser_on)

        x_dir = ord("R") if dx >= 0 else ord("L")
        y_dir = ord("B") if dy >= 0 else ord("T")
        ax, ay = abs(dx), abs(dy)

        if ax > 0 and ay == 0:
            self._buf.append(x_dir)
            self._buf.extend(encode_distance(ax))
            self._cur_dir_x = x_dir
        elif ay > 0 and ax == 0:
            self._buf.append(y_dir)
            self._buf.extend(encode_distance(ay))
            self._cur_dir_y = y_dir
        else:
            # Diagonal + remaining cardinal using M (45-degree dual-axis step)
            self._buf.append(x_dir)
            self._buf.append(y_dir)
            self._cur_dir_x = x_dir
            self._cur_dir_y = y_dir
            diag = min(ax, ay)
            if diag > 0:
                self._buf.append(ord("M"))
                self._buf.extend(encode_distance(diag))
            rx = ax - diag
            ry = ay - diag
            if rx > 0:
                self._buf.append(x_dir)
                self._buf.extend(encode_distance(rx))
            if ry > 0:
                self._buf.append(y_dir)
                self._buf.extend(encode_distance(ry))

        self.cur_x += dx
        self.cur_y += dy

    def move_to_mm(self, x_mm: float, y_mm: float, laser_on: bool = False) -> None:
        tx, ty = self.mm_to_steps(x_mm, y_mm)
        self._emit_delta_steps(tx - self.cur_x, ty - self.cur_y, laser_on=laser_on)

    def encode_home(self) -> bytes:
        self.cur_x = 0
        self.cur_y = 0
        self._laser_on = False
        return b"IPP"

    def encode_unlock_rail(self) -> bytes:
        self._laser_on = False
        return b"IS2P"

    def encode_jog(self, dx_mm: float, dy_mm: float, speed_mm_s: float = 40.0) -> bytes:
        self.clear()
        self._buf.extend(b"I")
        self._buf.extend(make_speed_code(speed_mm_s, self.machine.board_profile))
        self._buf.extend(b"NRB")
        sx = int(round(dx_mm * self.machine.steps_per_mm))
        sy = int(round(dy_mm * self.machine.steps_per_mm))
        if self.machine.invert_x:
            sx = -sx
        if self.machine.invert_y:
            sy = -sy
        if self.machine.swap_xy:
            sx, sy = sy, sx
        self._emit_delta_steps(sx, sy, laser_on=False)
        self._buf.extend(b"S1P")
        return self.get_bytes()

    def encode_pulse(self, duration_ms: int = 80) -> bytes:
        """Short stationary laser test pulse (safety-clamped 5..500 ms)."""
        ms = max(5, min(500, int(duration_ms)))
        # Approximate hold duration via tiny dwell step repeat with beam ON then OFF
        # On real M2 Nano hardware, a small speed-timed zero-motion or 'D...U' pulse fires the laser.
        repeats = max(1, ms // 10)
        return b"I" + (b"D" * repeats) + b"US1P"

    def encode_polyline(self, points: Polyline, speed_mm_s: float) -> bytes:
        if len(points) < 2:
            return b""
        self.clear()
        self._buf.extend(b"I")
        self._buf.extend(make_speed_code(speed_mm_s, self.machine.board_profile))
        self._buf.extend(b"N")
        self.move_to_mm(points[0][0], points[0][1], laser_on=False)
        for pt in points[1:]:
            self.move_to_mm(pt[0], pt[1], laser_on=True)
        self._emit_laser(False)
        self._buf.extend(b"FNSE")
        return self.get_bytes()

    def encode_frame(self, bounds: Tuple[float, float, float, float], speed_mm_s: float = 60.0) -> bytes:
        """Trace the job bounding box with laser OFF (safe framing preview)."""
        rect = build_frame_points(bounds)
        self.clear()
        self.cur_x = 0
        self.cur_y = 0
        self._buf.extend(b"I")
        self._buf.extend(make_speed_code(speed_mm_s, self.machine.board_profile))
        self._buf.extend(b"N")
        for pt in rect:
            self.move_to_mm(pt[0], pt[1], laser_on=False)
        self.move_to_mm(0.0, 0.0, laser_on=False)
        self._buf.extend(b"FNSE")
        return self.get_bytes()

    def encode_job(self, plan: PlannedJob) -> bytes:
        """Encode a full PlannedJob (raster engraving + vector fills + vector cuts)."""
        self.clear()
        self.cur_x = 0
        self.cur_y = 0
        self._buf.extend(b"I")
        last_speed: float = -1.0

        # 1) Raster runs
        for run in plan.raster_runs:
            if abs(run.speed_mm_s - last_speed) > 0.1:
                self._buf.extend(make_speed_code(run.speed_mm_s, self.machine.board_profile, raster=True))
                last_speed = run.speed_mm_s
            self._buf.extend(b"N")
            x_enter = run.x_start_mm - run.overscan_mm if run.forward else run.x_end_mm + run.overscan_mm
            x_on = run.x_start_mm if run.forward else run.x_end_mm
            x_off = run.x_end_mm if run.forward else run.x_start_mm
            x_exit = run.x_end_mm + run.overscan_mm if run.forward else run.x_start_mm - run.overscan_mm
            x_enter = max(0.0, min(self.machine.bed_width_mm, x_enter))
            x_exit = max(0.0, min(self.machine.bed_width_mm, x_exit))

            self.move_to_mm(x_enter, run.y_mm, laser_on=False)
            self.move_to_mm(x_on, run.y_mm, laser_on=False)
            self.move_to_mm(x_off, run.y_mm, laser_on=True)
            self.move_to_mm(x_exit, run.y_mm, laser_on=False)

        # 2) Vector moves (fills then cuts)
        for mv in plan.vector_moves:
            if len(mv.points) < 2:
                continue
            if abs(mv.speed_mm_s - last_speed) > 0.1:
                self._buf.extend(make_speed_code(mv.speed_mm_s, self.machine.board_profile, raster=False))
                last_speed = mv.speed_mm_s
            self._buf.extend(b"N")
            self.move_to_mm(mv.points[0][0], mv.points[0][1], laser_on=False)
            for pt in mv.points[1:]:
                self.move_to_mm(pt[0], pt[1], laser_on=True)
            self._emit_laser(False)

        # Finish & optional return to origin
        if self.machine.home_on_finish:
            self.move_to_mm(0.0, 0.0, laser_on=False)
            self._buf.extend(b"FNSE")
        else:
            self._buf.extend(b"FNSE")
        return self.get_bytes()


def format_egv_preview(egv_bytes: bytes, max_chars: int = 1200) -> str:
    """Human-readable preview snippet of generated EGV stream."""
    txt = egv_bytes.decode("ascii", errors="replace")
    if len(txt) > max_chars:
        return txt[:max_chars] + f"\n... (+{len(txt) - max_chars} byte)"
    return txt
