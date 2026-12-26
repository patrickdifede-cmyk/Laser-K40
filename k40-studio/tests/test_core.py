"""Automated unit tests for K40 Studio core engine (no GUI/PySide6 required)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.dithering import dither_to_1bit
from core.egv_encoder import EGVEncoder, encode_distance, make_speed_code
from core.importers import import_dxf, import_svg
from core.models import (
    DitherMode,
    LayerMode,
    MachineConfig,
    Project,
    Shape,
    ShapeKind,
)
from core.nano_driver import (
    CMD_WRITE,
    PAD_BYTE,
    NanoLaserDriver,
    build_nano_packets,
    onewire_crc8,
)
from core.path_planner import build_job_plan
from core.project_io import load_project, save_project


class TestModelsAndIO(unittest.TestCase):
    def test_project_roundtrip(self) -> None:
        proj = Project(name="Test Badge")
        proj.shapes.append(Shape(kind=ShapeKind.RECT, name="Bordo", layer_index=2, x=10, y=10, width=50, height=30, corner_radius=3))
        proj.shapes.append(Shape(kind=ShapeKind.ELLIPSE, name="Foro", layer_index=1, x=15, y=15, width=6, height=6))
        with tempfile.TemporaryDirectory() as tmp:
            p = save_project(proj, Path(tmp) / "test_proj")
            self.assertEqual(p.suffix, ".k40proj")
            loaded = load_project(p)
        self.assertEqual(loaded.name, "Test Badge")
        self.assertEqual(len(loaded.shapes), 2)
        self.assertAlmostEqual(loaded.shapes[0].width, 50.0)
        self.assertEqual(loaded.shapes[0].layer_index, 2)

    def test_shape_rotation_and_mirror(self) -> None:
        s = Shape(kind=ShapeKind.RECT, x=0, y=0, width=40, height=10, rotation_deg=90.0)
        bb = s.bounding_box()
        self.assertAlmostEqual(bb[2] - bb[0], 10.0, places=2)
        self.assertAlmostEqual(bb[3] - bb[1], 40.0, places=2)

        line = Shape(kind=ShapeKind.LINE, x=10, y=10, width=20, height=5)
        line.mirror_horizontal()
        self.assertAlmostEqual(line.x, 30.0)
        self.assertAlmostEqual(line.width, -20.0)


class TestImporters(unittest.TestCase):
    def test_svg_import_color_layer_mapping(self) -> None:
        svg_text = """<?xml version="1.0" encoding="UTF-8"?>
        <svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="80mm" viewBox="0 0 100 80">
          <rect x="5" y="5" width="40" height="20" stroke="#ff0000" fill="none"/>
          <circle cx="70" cy="30" r="10" stroke="blue" fill="none"/>
          <path d="M 10 50 L 30 50 Q 40 60 50 50 Z" stroke="#000000" fill="none"/>
        </svg>"""
        proj = Project()
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "sample.svg"
            svg_path.write_text(svg_text, encoding="utf-8")
            shapes = import_svg(svg_path, proj.layers)
        self.assertEqual(len(shapes), 3)
        self.assertEqual(shapes[0].layer_index, 2)  # Red -> Cut
        self.assertEqual(shapes[1].layer_index, 1)  # Blue -> Line
        self.assertEqual(shapes[2].layer_index, 0)  # Black -> Engrave
        self.assertAlmostEqual(shapes[0].width, 40.0, places=1)
        self.assertAlmostEqual(shapes[0].height, 20.0, places=1)

    def test_dxf_fallback_import(self) -> None:
        dxf_text = "\n".join([
            "0", "SECTION", "2", "ENTITIES",
            "0", "LINE", "10", "0", "20", "0", "11", "50", "21", "0",
            "0", "CIRCLE", "10", "25", "20", "25", "40", "10",
            "0", "ENDSEC", "0", "EOF",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            dxf_path = Path(tmp) / "part.dxf"
            dxf_path.write_text(dxf_text, encoding="utf-8")
            shapes = import_dxf(dxf_path, default_layer=2)
        self.assertEqual(len(shapes), 1)
        self.assertGreaterEqual(len(shapes[0].paths), 2)


class TestDitheringAndPlanning(unittest.TestCase):
    def test_all_dither_modes(self) -> None:
        # 8x8 horizontal gradient from black (0) to white (255)
        w, h = 8, 8
        gray = bytes([int(x * 255 / (w - 1)) for _y in range(h) for x in range(w)])
        for mode in DitherMode:
            rows = dither_to_1bit(gray, w, h, mode=mode, threshold=128)
            self.assertEqual(len(rows), h)
            self.assertEqual(rows[0][0], 1)     # dark pixel -> burn
            self.assertEqual(rows[0][-1], 0)    # bright pixel -> off

    def test_plan_ordering_fill_raster_line(self) -> None:
        proj = Project()
        proj.get_layer(0).mode = LayerMode.IMAGE
        proj.get_layer(1).mode = LayerMode.FILL
        proj.get_layer(1).line_interval_mm = 1.0
        proj.get_layer(2).mode = LayerMode.LINE

        # Add image, fill rect, and outer cut rect
        img = Shape(
            kind=ShapeKind.IMAGE, name="Logo", layer_index=0, x=20, y=20, width=10, height=5,
            image_width_px=10, image_height_px=5, image_gray_bytes=bytes([0] * 50),
        )
        fill_rect = Shape(kind=ShapeKind.RECT, name="Incisione", layer_index=1, x=20, y=30, width=20, height=10)
        cut_rect = Shape(kind=ShapeKind.RECT, name="Taglio", layer_index=2, x=15, y=15, width=40, height=35)
        proj.shapes.extend([cut_rect, fill_rect, img])

        plan = build_job_plan(proj)
        self.assertFalse(plan.is_empty)
        self.assertGreater(len(plan.raster_runs), 0)
        # First vector moves should be fill hatches before cut outline
        self.assertTrue(plan.vector_moves[0].is_fill)
        self.assertFalse(plan.vector_moves[-1].is_fill)
        self.assertGreater(plan.cut_distance_mm, 0.0)
        self.assertGreater(plan.estimated_seconds, 0.0)


class TestEGVAndDriver(unittest.TestCase):
    def test_encode_distance(self) -> None:
        self.assertEqual(encode_distance(0), b"")
        self.assertEqual(encode_distance(1), b"a")
        self.assertEqual(encode_distance(25), b"y")
        self.assertEqual(encode_distance(26), b"|a")
        self.assertEqual(encode_distance(100), b"100")
        self.assertEqual(encode_distance(255), b"z")
        self.assertEqual(encode_distance(256), b"za")

    def test_speed_code_format(self) -> None:
        code = make_speed_code(15.0, "M2")
        self.assertTrue(code.startswith(b"CV"))
        self.assertTrue(code.endswith(b"1C"))
        self.assertEqual(len(code), 20)

    def test_crc8_and_packet_framing(self) -> None:
        # Known Dallas/Maxim CRC-8 check vector: "123456789" -> 0xA1
        self.assertEqual(onewire_crc8(b"123456789"), 0xA1)
        egv = b"ICV10005010000000501CNRBRaDBaUFNSE"
        pkts = build_nano_packets(egv)
        self.assertEqual(len(pkts), 2)
        for pkt in pkts:
            self.assertEqual(len(pkt), 34)
            self.assertEqual(pkt[0], CMD_WRITE)
            self.assertEqual(pkt[1], 0x00)
            self.assertEqual(pkt[32], 0x00)
            self.assertEqual(pkt[33], onewire_crc8(pkt[2:32]))
        # Second packet should be padded with 'F'
        self.assertTrue(pkts[1][2:32].endswith(bytes([PAD_BYTE])))

    def test_egv_encoder_and_simulation_driver(self) -> None:
        machine = MachineConfig(simulate_mode=True)
        proj = Project(machine=machine)
        proj.shapes.append(Shape(kind=ShapeKind.RECT, x=10, y=10, width=20, height=15, layer_index=2))
        plan = build_job_plan(proj)

        enc = EGVEncoder(machine)
        egv = enc.encode_job(plan)
        self.assertTrue(egv.startswith(b"I"))
        self.assertIn(b"D", egv)
        self.assertIn(b"U", egv)
        self.assertTrue(egv.endswith(b"FNSE"))
        self.assertEqual(enc.encode_home(), b"IPP")
        self.assertEqual(enc.encode_unlock_rail(), b"IS2P")

        drv = NanoLaserDriver(machine)
        ok, _msg = drv.connect(simulate=True)
        self.assertTrue(ok)
        drv.jog(10.0, 5.0)
        self.assertAlmostEqual(drv.head_x_mm, 10.0)
        self.assertAlmostEqual(drv.head_y_mm, 5.0)
        drv.home()
        self.assertAlmostEqual(drv.head_x_mm, 0.0)
        self.assertAlmostEqual(drv.head_y_mm, 0.0)

        seen = []
        sent = drv.run_job(plan, progress_cb=lambda c, t: seen.append((c, t)))
        self.assertGreater(len(sent), 0)
        self.assertGreater(len(seen), 0)
        self.assertEqual(seen[-1][0], seen[-1][1])
        drv.disconnect()


if __name__ == "__main__":
    unittest.main()
