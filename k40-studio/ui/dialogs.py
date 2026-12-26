"""Dialogs for Layer Editor, Machine Settings, Raster Dither Preview, Text, EGV & Help."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

from core.dithering import dither_to_1bit, resize_grayscale_nearest
from core.models import DitherMode, Layer, LayerMode, MachineConfig, Shape


class LayerEditorDialog(QDialog):
    """Detailed Cut/Layer settings editor similar to LightBurn."""

    def __init__(self, layer: Layer, parent=None):
        super().__init__(parent)
        self.layer = layer
        self.setWindowTitle(f"Editor Livello — C{layer.index:02d} {layer.name}")
        self.setMinimumWidth(380)

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_name = QLineEdit(layer.name)
        form.addRow("Nome livello:", self.ed_name)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Linea (Taglio / Marcatura)", LayerMode.LINE)
        self.cmb_mode.addItem("Riempimento (Incisione vettoriale)", LayerMode.FILL)
        self.cmb_mode.addItem("Immagine (Incisione raster)", LayerMode.IMAGE)
        idx = self.cmb_mode.findData(layer.mode)
        if idx >= 0:
            self.cmb_mode.setCurrentIndex(idx)
        form.addRow("Modalità:", self.cmb_mode)

        self.spin_speed = QDoubleSpinBox()
        self.spin_speed.setRange(0.5, 500.0)
        self.spin_speed.setValue(layer.speed_mm_s)
        self.spin_speed.setSuffix(" mm/s")
        form.addRow("Velocità:", self.spin_speed)

        self.spin_power = QDoubleSpinBox()
        self.spin_power.setRange(1.0, 100.0)
        self.spin_power.setValue(layer.power_pct)
        self.spin_power.setSuffix(" %")
        form.addRow("Potenza (promemoria pannello K40):", self.spin_power)

        self.spin_passes = QSpinBox()
        self.spin_passes.setRange(1, 20)
        self.spin_passes.setValue(layer.passes)
        form.addRow("Passate:", self.spin_passes)

        self.spin_interval = QDoubleSpinBox()
        self.spin_interval.setRange(0.05, 2.0)
        self.spin_interval.setSingleStep(0.05)
        self.spin_interval.setDecimals(3)
        self.spin_interval.setValue(layer.line_interval_mm)
        self.spin_interval.setSuffix(" mm")
        form.addRow("Intervallo linee (Fill/Raster):", self.spin_interval)

        self.spin_overscan = QDoubleSpinBox()
        self.spin_overscan.setRange(0.0, 15.0)
        self.spin_overscan.setValue(layer.overscan_mm)
        self.spin_overscan.setSuffix(" mm")
        form.addRow("Overscan raster:", self.spin_overscan)

        self.chk_bidi = QCheckBox("Scansione bidirezionale (più veloce)")
        self.chk_bidi.setChecked(layer.bidirectional)
        form.addRow("", self.chk_bidi)

        self.chk_output = QCheckBox("Includi questo livello nel lavoro (Output)")
        self.chk_output.setChecked(layer.output)
        form.addRow("", self.chk_output)

        self.chk_vis = QCheckBox("Visibile nel piano di lavoro")
        self.chk_vis.setChecked(layer.visible)
        form.addRow("", self.chk_vis)

        lay.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def apply(self) -> None:
        self.layer.name = self.ed_name.text().strip() or self.layer.name
        self.layer.mode = self.cmb_mode.currentData()
        self.layer.speed_mm_s = self.spin_speed.value()
        self.layer.power_pct = self.spin_power.value()
        self.layer.passes = self.spin_passes.value()
        self.layer.line_interval_mm = self.spin_interval.value()
        self.layer.overscan_mm = self.spin_overscan.value()
        self.layer.bidirectional = self.chk_bidi.isChecked()
        self.layer.output = self.chk_output.isChecked()
        self.layer.visible = self.chk_vis.isChecked()


class MachineSettingsDialog(QDialog):
    """K40 M2 Nano machine geometry, speed limits, and USB parameters."""

    def __init__(self, machine: MachineConfig, parent=None):
        super().__init__(parent)
        self.machine = machine
        self.setWindowTitle("Impostazioni Macchina — K40 CO2 (M2 Nano)")
        self.setMinimumWidth(420)

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_name = QLineEdit(machine.name)
        form.addRow("Nome profilo:", self.ed_name)

        self.cmb_board = QComboBox()
        for code in ("M2", "M1", "B2", "A"):
            self.cmb_board.addItem(f"Lihuiyu {code} Nano", code)
        self.cmb_board.setCurrentIndex(max(0, self.cmb_board.findData(machine.board_profile)))
        form.addRow("Scheda controller:", self.cmb_board)

        self.spin_bw = QDoubleSpinBox()
        self.spin_bw.setRange(50.0, 1000.0)
        self.spin_bw.setValue(machine.bed_width_mm)
        self.spin_bw.setSuffix(" mm")
        form.addRow("Larghezza area (X):", self.spin_bw)

        self.spin_bh = QDoubleSpinBox()
        self.spin_bh.setRange(50.0, 1000.0)
        self.spin_bh.setValue(machine.bed_height_mm)
        self.spin_bh.setSuffix(" mm")
        form.addRow("Altezza area (Y):", self.spin_bh)

        self.spin_steps = QDoubleSpinBox()
        self.spin_steps.setRange(10.0, 100.0)
        self.spin_steps.setDecimals(6)
        self.spin_steps.setValue(machine.steps_per_mm)
        form.addRow("Passi/mm (1000 DPI = 39.370079):", self.spin_steps)

        self.spin_rapid = QDoubleSpinBox()
        self.spin_rapid.setRange(10.0, 400.0)
        self.spin_rapid.setValue(machine.rapid_speed_mm_s)
        self.spin_rapid.setSuffix(" mm/s")
        form.addRow("Velocità rapidi:", self.spin_rapid)

        self.spin_frame = QDoubleSpinBox()
        self.spin_frame.setRange(10.0, 300.0)
        self.spin_frame.setValue(machine.frame_speed_mm_s)
        self.spin_frame.setSuffix(" mm/s")
        form.addRow("Velocità riquadro (Frame):", self.spin_frame)

        self.spin_pulse = QSpinBox()
        self.spin_pulse.setRange(5, 500)
        self.spin_pulse.setValue(machine.pulse_duration_ms)
        self.spin_pulse.setSuffix(" ms")
        form.addRow("Durata impulso test:", self.spin_pulse)

        self.chk_home = QCheckBox("Torna a Home (0,0) a fine lavoro")
        self.chk_home.setChecked(machine.home_on_finish)
        form.addRow("", self.chk_home)

        self.chk_inv_x = QCheckBox("Inverti asse X")
        self.chk_inv_x.setChecked(machine.invert_x)
        self.chk_inv_y = QCheckBox("Inverti asse Y")
        self.chk_inv_y.setChecked(machine.invert_y)
        self.chk_swap = QCheckBox("Scambia assi X/Y")
        self.chk_swap.setChecked(machine.swap_xy)
        form.addRow("", self.chk_inv_x)
        form.addRow("", self.chk_inv_y)
        form.addRow("", self.chk_swap)

        self.ed_vid = QLineEdit(f"0x{machine.usb_vid:04X}")
        self.ed_pid = QLineEdit(f"0x{machine.usb_pid:04X}")
        form.addRow("USB VID (CH341):", self.ed_vid)
        form.addRow("USB PID (CH341):", self.ed_pid)

        lay.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def apply(self) -> None:
        m = self.machine
        m.name = self.ed_name.text().strip() or m.name
        m.board_profile = self.cmb_board.currentData()
        m.bed_width_mm = self.spin_bw.value()
        m.bed_height_mm = self.spin_bh.value()
        m.steps_per_mm = self.spin_steps.value()
        m.rapid_speed_mm_s = self.spin_rapid.value()
        m.frame_speed_mm_s = self.spin_frame.value()
        m.pulse_duration_ms = self.spin_pulse.value()
        m.home_on_finish = self.chk_home.isChecked()
        m.invert_x = self.chk_inv_x.isChecked()
        m.invert_y = self.chk_inv_y.isChecked()
        m.swap_xy = self.chk_swap.isChecked()
        try:
            m.usb_vid = int(self.ed_vid.text().strip(), 16)
            m.usb_pid = int(self.ed_pid.text().strip(), 16)
        except ValueError:
            pass


class ImageDitherDialog(QDialog):
    """Live raster dithering preview & contrast/brightness/threshold editor."""

    def __init__(self, shape: Shape, parent=None):
        super().__init__(parent)
        self.shape = shape
        self.setWindowTitle(f"Immagine & Dithering — {shape.name}")
        self.setMinimumSize(620, 400)

        root = QHBoxLayout(self)

        # Preview area
        self.lbl_preview = QLabel("Anteprima")
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumSize(320, 320)
        self.lbl_preview.setStyleSheet("background: #FFFFFF; border: 1px solid #3A3F4B; border-radius: 6px;")
        root.addWidget(self.lbl_preview, 1)

        # Controls
        ctrl = QVBoxLayout()
        form = QFormLayout()

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Floyd-Steinberg (foto)", DitherMode.FLOYD_STEINBERG)
        self.cmb_mode.addItem("Atkinson (nitido/legno)", DitherMode.ATKINSON)
        self.cmb_mode.addItem("Ordered Bayer 4x4 (retino)", DitherMode.ORDERED_BAYER)
        self.cmb_mode.addItem("Soglia (logo B/N)", DitherMode.THRESHOLD)
        self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(shape.image_dither_mode)))
        self.cmb_mode.currentIndexChanged.connect(self._update_preview)
        form.addRow("Algoritmo:", self.cmb_mode)

        self.sld_thresh = QSlider(Qt.Orientation.Horizontal)
        self.sld_thresh.setRange(10, 245)
        self.sld_thresh.setValue(shape.image_threshold)
        self.sld_thresh.valueChanged.connect(self._update_preview)
        form.addRow("Soglia:", self.sld_thresh)

        self.sld_contrast = QSlider(Qt.Orientation.Horizontal)
        self.sld_contrast.setRange(20, 300)
        self.sld_contrast.setValue(int(round(shape.image_contrast * 100)))
        self.sld_contrast.valueChanged.connect(self._update_preview)
        form.addRow("Contrasto:", self.sld_contrast)

        self.sld_bright = QSlider(Qt.Orientation.Horizontal)
        self.sld_bright.setRange(-80, 80)
        self.sld_bright.setValue(int(round(shape.image_brightness)))
        self.sld_bright.valueChanged.connect(self._update_preview)
        form.addRow("Luminosità:", self.sld_bright)

        self.chk_invert = QCheckBox("Inverti chiaro/scuro")
        self.chk_invert.setChecked(shape.image_invert)
        self.chk_invert.toggled.connect(self._update_preview)
        form.addRow("", self.chk_invert)

        ctrl.addLayout(form)
        ctrl.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        ctrl.addWidget(buttons)
        root.addLayout(ctrl)

        self._update_preview()

    def _update_preview(self) -> None:
        s = self.shape
        if not s.image_gray_bytes or s.image_width_px <= 0 or s.image_height_px <= 0:
            return
        max_dim = 280
        scale = min(1.0, max_dim / max(s.image_width_px, s.image_height_px))
        pw = max(1, int(s.image_width_px * scale))
        ph = max(1, int(s.image_height_px * scale))
        gray = resize_grayscale_nearest(s.image_gray_bytes, s.image_width_px, s.image_height_px, pw, ph)
        rows = dither_to_1bit(
            gray,
            pw,
            ph,
            mode=self.cmb_mode.currentData(),
            threshold=self.sld_thresh.value(),
            contrast=self.sld_contrast.value() / 100.0,
            brightness=float(self.sld_bright.value()),
            invert=self.chk_invert.isChecked(),
        )
        buf = bytearray(pw * ph)
        for y, row in enumerate(rows):
            off = y * pw
            for x in range(pw):
                buf[off + x] = 15 if row[x] == 1 else 250
        img = QImage(bytes(buf), pw, ph, pw, QImage.Format.Format_Grayscale8).copy()
        self.lbl_preview.setPixmap(
            QPixmap.fromImage(img).scaled(
                320, 320, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation
            )
        )

    def apply(self) -> None:
        self.shape.image_dither_mode = self.cmb_mode.currentData()
        self.shape.image_threshold = self.sld_thresh.value()
        self.shape.image_contrast = self.sld_contrast.value() / 100.0
        self.shape.image_brightness = float(self.sld_bright.value())
        self.shape.image_invert = self.chk_invert.isChecked()


class TextInputDialog(QDialog):
    """Dialog to insert vector text converted to outlines."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Inserisci Testo Vettoriale")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_text = QLineEdit("K40 STUDIO")
        self.cmb_font = QFontComboBox()
        self.cmb_font.setCurrentFont(QFont("Arial"))
        self.spin_height = QDoubleSpinBox()
        self.spin_height.setRange(2.0, 150.0)
        self.spin_height.setValue(18.0)
        self.spin_height.setSuffix(" mm")

        form.addRow("Testo:", self.ed_text)
        form.addRow("Carattere:", self.cmb_font)
        form.addRow("Altezza:", self.spin_height)
        lay.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)


class EGVPreviewDialog(QDialog):
    """Inspect generated LHYMICRO-GL / EGV stream and export to .egv file."""

    def __init__(self, egv_text: str, total_bytes: int, packet_count: int, on_save_cb, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Anteprima & Esportazione EGV (M2 Nano)")
        self.setMinimumSize(620, 420)
        lay = QVBoxLayout(self)

        info = QLabel(
            f"Dimensione stream EGV: <b>{total_bytes:,} byte</b>  |  "
            f"Pacchetti CH341 (34B con CRC-8): <b>{packet_count:,}</b>"
        )
        lay.addWidget(info)

        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText(egv_text)
        txt.setStyleSheet("font-family: Consolas, monospace; font-size: 11px;")
        lay.addWidget(txt, 1)

        row = QHBoxLayout()
        btn_save = QPushButton("Salva file .egv...")
        btn_save.clicked.connect(on_save_cb)
        btn_close = QPushButton("Chiudi")
        btn_close.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(btn_save)
        row.addWidget(btn_close)
        lay.addLayout(row)


class HelpGuideDialog(QDialog):
    """Italian guide covering Zadig USB driver on Windows & CO2 safety."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Guida K40 M2 Nano — Driver Zadig & Sicurezza")
        self.setMinimumSize(580, 440)
        lay = QVBoxLayout(self)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setPlainText(
            "=== 1. CONFIGURAZIONE USB SU WINDOWS (SCHEDA M2 NANO) ===\n"
            "La scheda originale K40 M2 Nano (Lihuiyu) usa il chip CH341 in modalità parallela\n"
            "(VID: 0x1A86, PID: 0x5512) e NON appare come porta COM.\n\n"
            "1) Collega e accendi la K40 via USB.\n"
            "2) Scarica e apri Zadig (https://zadig.akeo.ie).\n"
            "3) Menu Options -> spunta 'List All Devices'.\n"
            "4) Seleziona 'USB-EPP/I2C... CH341A' (controlla che l'ID sia 1A86 5512).\n"
            "5) Scegli driver 'libusb-win32' o 'WinUSB' e clicca 'Install/Replace Driver'.\n"
            "6) Riavvia K40 Studio e seleziona 'USB M2 Nano' nel pannello Connessione.\n\n"
            "=== 2. POTENZA LASER ===\n"
            "Sulle K40 originali M2 Nano, il software controlla accensione/spegnimento, velocità e dithering,\n"
            "mentre la potenza effettiva (mA) si imposta sul potenziometro o pannello digitale della macchina.\n"
            "Consiglio: non superare mai 15-16 mA sull'amperometro per preservare il tubo CO2 da 40W.\n\n"
            "=== 3. SICUREZZA OBBLIGATORIA ===\n"
            "- Indossa SEMPRE occhiali protettivi certificati per CO2 (10600 nm).\n"
            "- Verifica pompa acqua di raffreddamento e temperatura < 24 °C.\n"
            "- Accendi l'aspirazione fumi e non lasciare MAI il laser incustodito.\n"
            "- NON tagliare MAI PVC, vinile, ABS o materiali clorurati (rilasciano gas tossici/corrosivi).\n"
        )
        lay.addWidget(txt, 1)
        btn = QPushButton("Ho capito")
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)
