"""LightBurn-style Laser Control dock: USB/Sim connection, Jog, Home, Frame, Start/Pause/Stop."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LaserControlPanel(QWidget):
    """Right-side dock panel controlling the K40 M2 Nano laser."""

    connect_clicked = Signal(bool)       # simulate flag
    disconnect_clicked = Signal()
    jog_requested = Signal(float, float) # dx_mm, dy_mm
    home_clicked = Signal()
    unlock_clicked = Signal()
    pulse_clicked = Signal()
    frame_clicked = Signal()
    simulate_clicked = Signal()
    start_clicked = Signal()
    pause_clicked = Signal()
    stop_clicked = Signal()
    export_egv_clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        # 1) Connection Group
        conn_grp = QGroupBox("Connessione K40 (M2 Nano)")
        conn_lay = QVBoxLayout(conn_grp)
        conn_lay.setSpacing(6)

        self.lbl_status = QLabel("● Disconnesso")
        self.lbl_status.setStyleSheet("color: #EF4444; font-weight: 600;")
        conn_lay.addWidget(self.lbl_status)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Simulatore (sicuro, no USB)", True)
        self.cmb_mode.addItem("USB M2 Nano (1A86:5512)", False)
        conn_lay.addWidget(self.cmb_mode)

        cbtn_row = QHBoxLayout()
        self.btn_connect = QPushButton("Connetti")
        self.btn_disconnect = QPushButton("Disconnetti")
        self.btn_disconnect.setEnabled(False)
        self.btn_connect.clicked.connect(lambda: self.connect_clicked.emit(bool(self.cmb_mode.currentData())))
        self.btn_disconnect.clicked.connect(self.disconnect_clicked.emit)
        cbtn_row.addWidget(self.btn_connect)
        cbtn_row.addWidget(self.btn_disconnect)
        conn_lay.addLayout(cbtn_row)
        layout.addWidget(conn_grp)

        # 2) Manual Jog & Motion Group
        jog_grp = QGroupBox("Movimento Manuale (Jog)")
        jog_lay = QVBoxLayout(jog_grp)

        step_row = QHBoxLayout()
        step_row.addWidget(QLabel("Passo:"))
        self.spin_step = QDoubleSpinBox()
        self.spin_step.setRange(0.1, 100.0)
        self.spin_step.setValue(10.0)
        self.spin_step.setSuffix(" mm")
        step_row.addWidget(self.spin_step, 1)
        jog_lay.addLayout(step_row)

        grid = QGridLayout()
        grid.setSpacing(4)
        self.btn_ul = QPushButton("↖")
        self.btn_up = QPushButton("▲")
        self.btn_ur = QPushButton("↗")
        self.btn_left = QPushButton("◄")
        self.btn_home = QPushButton("HOME")
        self.btn_right = QPushButton("►")
        self.btn_dl = QPushButton("↙")
        self.btn_down = QPushButton("▼")
        self.btn_dr = QPushButton("↘")

        for b in (self.btn_ul, self.btn_up, self.btn_ur, self.btn_left, self.btn_right, self.btn_dl, self.btn_down, self.btn_dr):
            b.setMinimumHeight(30)
        self.btn_home.setMinimumHeight(30)
        self.btn_home.setStyleSheet("font-weight: 700; color: #38BDF8;")

        grid.addWidget(self.btn_ul, 0, 0)
        grid.addWidget(self.btn_up, 0, 1)
        grid.addWidget(self.btn_ur, 0, 2)
        grid.addWidget(self.btn_left, 1, 0)
        grid.addWidget(self.btn_home, 1, 1)
        grid.addWidget(self.btn_right, 1, 2)
        grid.addWidget(self.btn_dl, 2, 0)
        grid.addWidget(self.btn_down, 2, 1)
        grid.addWidget(self.btn_dr, 2, 2)
        jog_lay.addLayout(grid)

        self.btn_ul.clicked.connect(lambda: self._emit_jog(-1, -1))
        self.btn_up.clicked.connect(lambda: self._emit_jog(0, -1))
        self.btn_ur.clicked.connect(lambda: self._emit_jog(1, -1))
        self.btn_left.clicked.connect(lambda: self._emit_jog(-1, 0))
        self.btn_right.clicked.connect(lambda: self._emit_jog(1, 0))
        self.btn_dl.clicked.connect(lambda: self._emit_jog(-1, 1))
        self.btn_down.clicked.connect(lambda: self._emit_jog(0, 1))
        self.btn_dr.clicked.connect(lambda: self._emit_jog(1, 1))
        self.btn_home.clicked.connect(self.home_clicked.emit)

        util_row = QHBoxLayout()
        self.btn_unlock = QPushButton("Sblocca Assi")
        self.btn_pulse = QPushButton("Impulso Test")
        self.btn_pulse.setObjectName("btnPulse")
        self.btn_unlock.clicked.connect(self.unlock_clicked.emit)
        self.btn_pulse.clicked.connect(self.pulse_clicked.emit)
        util_row.addWidget(self.btn_unlock)
        util_row.addWidget(self.btn_pulse)
        jog_lay.addLayout(util_row)

        self.lbl_pos = QLabel("Posizione testa: X 0.0 mm | Y 0.0 mm")
        self.lbl_pos.setStyleSheet("color: #94A3B8; font-size: 11px;")
        jog_lay.addWidget(self.lbl_pos)
        layout.addWidget(jog_grp)

        # 3) Job Execution Group
        job_grp = QGroupBox("Esecuzione Lavoro")
        job_lay = QVBoxLayout(job_grp)
        job_lay.setSpacing(6)

        self.chk_only_selected = QCheckBox("Solo selezione corrente")
        job_lay.addWidget(self.chk_only_selected)

        prev_row = QHBoxLayout()
        self.btn_frame = QPushButton("Riquadro")
        self.btn_frame.setObjectName("btnFrame")
        self.btn_sim = QPushButton("Simula")
        self.btn_frame.clicked.connect(self.frame_clicked.emit)
        self.btn_sim.clicked.connect(self.simulate_clicked.emit)
        prev_row.addWidget(self.btn_frame)
        prev_row.addWidget(self.btn_sim)
        job_lay.addLayout(prev_row)

        run_row = QHBoxLayout()
        self.btn_start = QPushButton("▶ AVVIA")
        self.btn_start.setObjectName("btnStart")
        self.btn_pause = QPushButton("❚❚ Pausa")
        self.btn_stop = QPushButton("■ STOP")
        self.btn_stop.setObjectName("btnStop")
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)

        self.btn_start.clicked.connect(self.start_clicked.emit)
        self.btn_pause.clicked.connect(self.pause_clicked.emit)
        self.btn_stop.clicked.connect(self.stop_clicked.emit)

        run_row.addWidget(self.btn_start, 2)
        run_row.addWidget(self.btn_pause, 1)
        run_row.addWidget(self.btn_stop, 2)
        job_lay.addLayout(run_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        job_lay.addWidget(self.progress)

        self.lbl_estimate = QLabel("Tempo stimato: --  |  Distanza: --")
        self.lbl_estimate.setStyleSheet("color: #94A3B8; font-size: 11px;")
        job_lay.addWidget(self.lbl_estimate)

        btn_egv = QPushButton("Esporta / Anteprima .EGV...")
        btn_egv.clicked.connect(self.export_egv_clicked.emit)
        job_lay.addWidget(btn_egv)

        layout.addWidget(job_grp)
        layout.addStretch(1)

    def _emit_jog(self, dx_dir: int, dy_dir: int) -> None:
        step = self.spin_step.value()
        self.jog_requested.emit(dx_dir * step, dy_dir * step)

    def set_connected_state(self, connected: bool, text: str, simulated: bool = False) -> None:
        self.btn_connect.setEnabled(not connected)
        self.btn_disconnect.setEnabled(connected)
        self.cmb_mode.setEnabled(not connected)
        if connected:
            if simulated:
                self.lbl_status.setText(f"● {text}")
                self.lbl_status.setStyleSheet("color: #38BDF8; font-weight: 600;")
            else:
                self.lbl_status.setText(f"● {text}")
                self.lbl_status.setStyleSheet("color: #22C55E; font-weight: 600;")
        else:
            self.lbl_status.setText(f"● {text}")
            self.lbl_status.setStyleSheet("color: #EF4444; font-weight: 600;")

    def set_running(self, running: bool, paused: bool = False) -> None:
        self.btn_start.setEnabled(not running)
        self.btn_pause.setEnabled(running)
        self.btn_stop.setEnabled(running)
        self.btn_pause.setText("▶ Riprendi" if paused else "❚❚ Pausa")

    def set_head_pos(self, x_mm: float, y_mm: float) -> None:
        self.lbl_pos.setText(f"Posizione testa: X {x_mm:.1f} mm | Y {y_mm:.1f} mm")

    def set_estimate(self, seconds: float, cut_mm: float, rapid_mm: float) -> None:
        mins, secs = divmod(int(round(seconds)), 60)
        self.lbl_estimate.setText(f"Stima: {mins:02d}:{secs:02d} | Taglio: {cut_mm:.1f} mm | Rapidi: {rapid_mm:.1f} mm")
