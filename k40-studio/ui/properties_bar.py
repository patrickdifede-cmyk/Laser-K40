"""Top numeric geometry toolbar & bottom LightBurn-style layer color palette bar."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)

from core.models import Layer, Shape
from ui.icons import make_icon


class GeometryBar(QWidget):
    """Numeric X, Y, W, H, rotation, lock-ratio, mirror, align, duplicate, delete bar."""

    transform_changed = Signal(float, float, float, float, float)  # x, y, w, h, rot
    mirror_h_clicked = Signal()
    mirror_v_clicked = Signal()
    align_center_clicked = Signal()
    duplicate_clicked = Signal()
    delete_clicked = Signal()
    edit_image_clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._updating = False
        self._aspect_ratio = 1.0

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)

        self.spin_x = self._make_spin(-500.0, 500.0, " mm")
        self.spin_y = self._make_spin(-500.0, 500.0, " mm")
        self.spin_w = self._make_spin(0.1, 600.0, " mm")
        self.spin_h = self._make_spin(0.1, 600.0, " mm")
        self.spin_rot = self._make_spin(-360.0, 360.0, "°")

        self.chk_lock = QCheckBox("Proporzioni")
        self.chk_lock.setChecked(True)
        self.chk_lock.setToolTip("Mantieni proporzioni Larghezza/Altezza")

        layout.addWidget(QLabel("X:"))
        layout.addWidget(self.spin_x)
        layout.addWidget(QLabel("Y:"))
        layout.addWidget(self.spin_y)
        layout.addWidget(QLabel("L:"))
        layout.addWidget(self.spin_w)
        layout.addWidget(QLabel("A:"))
        layout.addWidget(self.spin_h)
        layout.addWidget(self.chk_lock)
        layout.addWidget(QLabel("Rot:"))
        layout.addWidget(self.spin_rot)

        self.btn_mirror_h = self._make_icon_btn("mirror_h", "Specchia Orizzontale")
        self.btn_mirror_v = self._make_icon_btn("mirror_v", "Specchia Verticale")
        self.btn_center = self._make_icon_btn("center", "Centra nel piano")
        self.btn_dup = self._make_icon_btn("copy", "Duplica (Ctrl+D)")
        self.btn_del = self._make_icon_btn("trash", "Elimina (Canc)")
        self.btn_img = QPushButton("Dithering Immagine")
        self.btn_img.setIcon(make_icon("image", "#38BDF8", 16))
        self.btn_img.setVisible(False)

        self.btn_mirror_h.clicked.connect(self.mirror_h_clicked.emit)
        self.btn_mirror_v.clicked.connect(self.mirror_v_clicked.emit)
        self.btn_center.clicked.connect(self.align_center_clicked.emit)
        self.btn_dup.clicked.connect(self.duplicate_clicked.emit)
        self.btn_del.clicked.connect(self.delete_clicked.emit)
        self.btn_img.clicked.connect(self.edit_image_clicked.emit)

        layout.addSpacing(8)
        layout.addWidget(self.btn_mirror_h)
        layout.addWidget(self.btn_mirror_v)
        layout.addWidget(self.btn_center)
        layout.addWidget(self.btn_dup)
        layout.addWidget(self.btn_del)
        layout.addWidget(self.btn_img)
        layout.addStretch(1)

        self.spin_x.valueChanged.connect(self._emit_transform)
        self.spin_y.valueChanged.connect(self._emit_transform)
        self.spin_w.valueChanged.connect(self._on_w_changed)
        self.spin_h.valueChanged.connect(self._on_h_changed)
        self.spin_rot.valueChanged.connect(self._emit_transform)

        self.set_shape(None)

    def _make_spin(self, lo: float, hi: float, suffix: str) -> QDoubleSpinBox:
        sb = QDoubleSpinBox()
        sb.setRange(lo, hi)
        sb.setDecimals(2)
        sb.setSingleStep(1.0)
        sb.setSuffix(suffix)
        sb.setMinimumWidth(84)
        sb.setKeyboardTracking(False)
        return sb

    def _make_icon_btn(self, icon_name: str, tip: str) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(make_icon(icon_name, "#E5E7EB", 18))
        btn.setToolTip(tip)
        btn.setAutoRaise(True)
        return btn

    def set_shape(self, shape: Optional[Shape]) -> None:
        self._updating = True
        enabled = shape is not None
        for w in (self.spin_x, self.spin_y, self.spin_w, self.spin_h, self.spin_rot,
                  self.btn_mirror_h, self.btn_mirror_v, self.btn_center, self.btn_dup, self.btn_del):
            w.setEnabled(enabled)
        if shape is not None:
            self.spin_x.setValue(shape.x)
            self.spin_y.setValue(shape.y)
            self.spin_w.setValue(max(0.1, abs(shape.width)))
            self.spin_h.setValue(max(0.1, abs(shape.height)))
            self.spin_rot.setValue(shape.rotation_deg)
            self._aspect_ratio = max(0.01, abs(shape.width) / max(0.01, abs(shape.height)))
            self.btn_img.setVisible(shape.kind.value == "image")
        else:
            self.btn_img.setVisible(False)
        self._updating = False

    def _on_w_changed(self, value: float) -> None:
        if self._updating:
            return
        if self.chk_lock.isChecked() and self._aspect_ratio > 0:
            self._updating = True
            self.spin_h.setValue(max(0.1, value / self._aspect_ratio))
            self._updating = False
        self._emit_transform()

    def _on_h_changed(self, value: float) -> None:
        if self._updating:
            return
        if self.chk_lock.isChecked() and self._aspect_ratio > 0:
            self._updating = True
            self.spin_w.setValue(max(0.1, value * self._aspect_ratio))
            self._updating = False
        self._emit_transform()

    def _emit_transform(self) -> None:
        if self._updating:
            return
        self.transform_changed.emit(
            self.spin_x.value(),
            self.spin_y.value(),
            self.spin_w.value(),
            self.spin_h.value(),
            self.spin_rot.value(),
        )


class PaletteBar(QWidget):
    """LightBurn-style bottom color palette strip to assign layers with 1 click."""

    layer_picked = Signal(int)

    def __init__(self, layers: List[Layer], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._buttons: List[QPushButton] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(3)

        lbl = QLabel("Livelli:")
        lbl.setStyleSheet("color: #9CA3AF; font-size: 11px; margin-right: 4px;")
        layout.addWidget(lbl)

        for layer in layers:
            btn = QPushButton(f"{layer.index:02d}")
            btn.setFixedSize(28, 22)
            btn.setToolTip(f"C{layer.index:02d} — {layer.name}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            fg = "#FFFFFF" if layer.index in (0, 1, 2, 3, 7, 8, 9) else "#111827"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {layer.color}; color: {fg}; "
                f"border: 1px solid #4B5563; border-radius: 3px; font-size: 10px; font-weight: 700; padding: 0; }}"
                f"QPushButton:hover {{ border: 2px solid #FFFFFF; }}"
            )
            idx = layer.index
            btn.clicked.connect(lambda _checked=False, i=idx: self.layer_picked.emit(i))
            layout.addWidget(btn)
            self._buttons.append(btn)

        layout.addStretch(1)
