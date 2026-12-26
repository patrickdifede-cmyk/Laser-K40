"""LightBurn-style Cuts / Layers panel ('Tagli / Livelli')."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.models import Layer, LayerMode, Project

MODE_LABELS = {
    LayerMode.LINE: "Linea",
    LayerMode.FILL: "Riempi",
    LayerMode.IMAGE: "Raster",
}


class LayerPanel(QWidget):
    """Displays used/active layers with quick toggles and double-click editor."""

    layer_selected = Signal(int)
    layer_edit_requested = Signal(int)
    layers_changed = Signal()

    def __init__(self, project: Project, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.project = project
        self._show_all = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.addWidget(QLabel("<b>Tagli / Livelli</b>"))
        header.addStretch(1)
        self.chk_show_all = QCheckBox("Mostra tutti")
        self.chk_show_all.toggled.connect(self._on_toggle_all)
        header.addWidget(self.chk_show_all)
        layout.addLayout(header)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Livello", "Modo", "Vel.", "Pot.*", "Pass.", "Out"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)

        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        self.table.cellClicked.connect(self._on_cell_clicked)
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        layout.addWidget(self.table, 1)

        note = QLabel(
            "* Su K40 M2 Nano originale la potenza si regola dal potenziometro/display fisico; "
            "il valore % qui serve come promemoria e per l'anteprima."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #94A3B8; font-size: 10px;")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_edit = QPushButton("Modifica livello...")
        btn_edit.clicked.connect(self._edit_current)
        btn_row.addWidget(btn_edit)
        layout.addLayout(btn_row)

        self._row_layer_indices: list[int] = []
        self.refresh()

    def set_project(self, project: Project) -> None:
        self.project = project
        self.refresh()

    def _on_toggle_all(self, checked: bool) -> None:
        self._show_all = checked
        self.refresh()

    def refresh(self) -> None:
        used = set(self.project.used_layer_indices())
        if self._show_all or not used:
            visible_layers = list(self.project.layers[:6]) if (not self._show_all and not used) else list(self.project.layers)
        else:
            visible_layers = [l for l in self.project.layers if l.index in used]

        self._row_layer_indices = [l.index for l in visible_layers]
        self.table.setRowCount(len(visible_layers))

        for row, layer in enumerate(visible_layers):
            name_item = QTableWidgetItem(f" C{layer.index:02d} {layer.name}")
            name_item.setBackground(QColor(layer.color))
            fg = "#FFFFFF" if layer.index in (0, 1, 2, 3, 7, 8, 9) else "#111827"
            name_item.setForeground(QColor(fg))
            self.table.setItem(row, 0, name_item)

            mode_item = QTableWidgetItem(MODE_LABELS.get(layer.mode, layer.mode.value))
            mode_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, mode_item)

            spd_item = QTableWidgetItem(f"{layer.speed_mm_s:.0f}")
            spd_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            spd_item.setToolTip(f"{layer.speed_mm_s:.1f} mm/s")
            self.table.setItem(row, 2, spd_item)

            pwr_item = QTableWidgetItem(f"{layer.power_pct:.0f}%")
            pwr_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 3, pwr_item)

            pass_item = QTableWidgetItem(f"{layer.passes}x")
            pass_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 4, pass_item)

            out_chk = QCheckBox()
            out_chk.setChecked(layer.output)
            out_chk.stateChanged.connect(lambda state, li=layer.index: self._toggle_output(li, state == Qt.CheckState.Checked.value))
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(out_chk)
            self.table.setCellWidget(row, 5, holder)

            self.table.setRowHeight(row, 26)

    def _toggle_output(self, layer_index: int, enabled: bool) -> None:
        layer = self.project.get_layer(layer_index)
        layer.output = enabled
        self.layers_changed.emit()

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._row_layer_indices):
            self.layer_selected.emit(self._row_layer_indices[row])

    def _on_cell_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._row_layer_indices):
            self.layer_edit_requested.emit(self._row_layer_indices[row])

    def _edit_current(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._row_layer_indices):
            self.layer_edit_requested.emit(self._row_layer_indices[row])
