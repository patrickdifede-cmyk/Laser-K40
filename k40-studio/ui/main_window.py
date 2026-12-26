"""Main LightBurn-inspired application window for K40 Studio."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core import __app_name__, __version__
from core.egv_encoder import EGVEncoder, format_egv_preview
from core.importers import import_dxf, import_image, import_svg
from core.models import LayerMode, Project, Shape, ShapeKind
from core.nano_driver import DriverError, NanoLaserDriver, build_nano_packets
from core.path_planner import PlannedJob, build_job_plan
from core.project_io import load_project, save_project
from ui.canvas_view import CanvasTool, LaserCanvasWidget, text_to_normalized_paths
from ui.control_panel import LaserControlPanel
from ui.dialogs import (
    EGVPreviewDialog,
    HelpGuideDialog,
    ImageDitherDialog,
    LayerEditorDialog,
    MachineSettingsDialog,
    TextInputDialog,
)
from ui.icons import make_icon
from ui.layer_panel import LayerPanel
from ui.properties_bar import GeometryBar, PaletteBar


class JobWorker(QThread):
    """Streams EGV packets to the M2 Nano (or simulator) on a worker thread."""

    progress = Signal(int, int)
    finished_ok = Signal(int)
    failed = Signal(str)

    def __init__(self, driver: NanoLaserDriver, plan: PlannedJob, parent=None):
        super().__init__(parent)
        self.driver = driver
        self.plan = plan

    def run(self) -> None:
        try:
            egv = self.driver.run_job(self.plan, progress_cb=lambda i, t: self.progress.emit(i, t))
            self.finished_ok.emit(len(egv))
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.project = Project()
        self.project_path: Optional[Path] = None
        self.driver = NanoLaserDriver(self.project.machine)
        self._worker: Optional[JobWorker] = None

        # Undo/Redo snapshots of project.shapes
        self._undo_stack: List[List[Shape]] = []
        self._redo_stack: List[List[Shape]] = []

        self.setWindowTitle(f"{__app_name__} v{__version__} — K40 CO2 (M2 Nano)")
        self.resize(1360, 820)

        self._build_central_ui()
        self._build_toolbars()
        self._build_docks()
        self._build_menus()
        self._build_statusbar()
        self._connect_signals()

        # Connect simulator by default? Keep disconnected or let user click; show hint.
        self._refresh_estimates()
        self.canvas.fit_bed()

    def _build_central_ui(self) -> None:
        container = QWidget()
        vlay = QVBoxLayout(container)
        vlay.setContentsMargins(0, 0, 0, 0)
        vlay.setSpacing(0)

        self.geom_bar = GeometryBar()
        self.canvas = LaserCanvasWidget(self.project)
        self.palette_bar = PaletteBar(self.project.layers)

        vlay.addWidget(self.geom_bar)
        vlay.addWidget(self.canvas, 1)
        vlay.addWidget(self.palette_bar)
        self.setCentralWidget(container)

    def _build_toolbars(self) -> None:
        # Top standard toolbar
        top_tb = QToolBar("Principale")
        top_tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, top_tb)

        self.act_new = QAction(make_icon("new"), "Nuovo", self)
        self.act_new.setShortcut(QKeySequence.StandardKey.New)
        self.act_open = QAction(make_icon("open"), "Apri", self)
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_save = QAction(make_icon("save"), "Salva", self)
        self.act_save.setShortcut(QKeySequence.StandardKey.Save)
        self.act_import_vec = QAction(make_icon("import", "#38BDF8"), "Importa SVG/DXF", self)
        self.act_import_img = QAction(make_icon("image", "#A78BFA"), "Importa Immagine", self)
        self.act_undo = QAction(make_icon("undo"), "Annulla", self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo = QAction(make_icon("redo"), "Ripristina", self)
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.act_fit = QAction(make_icon("zoom_fit"), "Adatta Piano", self)
        self.act_fit.setShortcut("F")
        self.act_sim = QAction(make_icon("play", "#F59E0B"), "Simula", self)
        self.act_frame = QAction(make_icon("frame", "#38BDF8"), "Riquadro", self)
        self.act_egv = QAction(make_icon("egv", "#22C55E"), "Esporta EGV", self)
        self.act_settings = QAction(make_icon("settings"), "Macchina", self)

        for a in (self.act_new, self.act_open, self.act_save):
            top_tb.addAction(a)
        top_tb.addSeparator()
        for a in (self.act_import_vec, self.act_import_img):
            top_tb.addAction(a)
        top_tb.addSeparator()
        for a in (self.act_undo, self.act_redo):
            top_tb.addAction(a)
        top_tb.addSeparator()
        for a in (self.act_fit, self.act_sim, self.act_frame, self.act_egv, self.act_settings):
            top_tb.addAction(a)

        # Left LightBurn-style vertical drawing toolbar
        draw_tb = QToolBar("Strumenti")
        draw_tb.setMovable(False)
        draw_tb.setOrientation(Qt.Orientation.Vertical)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, draw_tb)

        self._tool_group = QActionGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_actions = {}
        tools = [
            (CanvasTool.SELECT, "select", "Selezione (V)", "V"),
            (CanvasTool.RECT, "rect", "Rettangolo (R)", "R"),
            (CanvasTool.ELLIPSE, "ellipse", "Ellisse (E)", "E"),
            (CanvasTool.LINE, "line", "Linea (L)", "L"),
            (CanvasTool.POLYGON, "polygon", "Poligono (P)", "P"),
            (CanvasTool.TEXT, "text", "Testo vettoriale (T)", "T"),
        ]
        for tool, icon_name, label, shortcut in tools:
            act = QAction(make_icon(icon_name), label, self)
            act.setCheckable(True)
            act.setShortcut(shortcut)
            act.triggered.connect(lambda _c=False, t=tool: self._select_tool(t))
            self._tool_group.addAction(act)
            draw_tb.addAction(act)
            self._tool_actions[tool] = act
        self._tool_actions[CanvasTool.SELECT].setChecked(True)

    def _build_docks(self) -> None:
        self.layer_panel = LayerPanel(self.project)
        self.dock_layers = QDockWidget("Tagli / Livelli", self)
        self.dock_layers.setWidget(self.layer_panel)
        self.dock_layers.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_layers)

        self.control_panel = LaserControlPanel()
        self.dock_control = QDockWidget("Controllo Laser K40", self)
        self.dock_control.setWidget(self.control_panel)
        self.dock_control.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_control)

    def _build_menus(self) -> None:
        mb = self.menuBar()

        m_file = mb.addMenu("&File")
        m_file.addAction(self.act_new)
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_save)
        act_save_as = m_file.addAction("Salva con nome...")
        act_save_as.triggered.connect(self._save_project_as)
        m_file.addSeparator()
        m_file.addAction(self.act_import_vec)
        m_file.addAction(self.act_import_img)
        m_file.addAction(self.act_egv)
        m_file.addSeparator()
        act_demo = m_file.addAction("Inserisci test calibrazione")
        act_demo.triggered.connect(self._insert_calibration_demo)
        m_file.addSeparator()
        act_exit = m_file.addAction("Esci")
        act_exit.triggered.connect(self.close)

        m_edit = mb.addMenu("&Modifica")
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        act_dup = m_edit.addAction("Duplica")
        act_dup.setShortcut("Ctrl+D")
        act_dup.triggered.connect(self._duplicate_selected)
        act_del = m_edit.addAction("Elimina")
        act_del.triggered.connect(self._delete_selected)
        act_sel_all = m_edit.addAction("Seleziona tutto")
        act_sel_all.setShortcut("Ctrl+A")
        act_sel_all.triggered.connect(self._select_all)
        act_center = m_edit.addAction("Centra nel piano")
        act_center.triggered.connect(self._center_selected)

        m_view = mb.addMenu("&Visualizza")
        m_view.addAction(self.act_fit)
        self.act_grid = m_view.addAction("Mostra griglia")
        self.act_grid.setCheckable(True)
        self.act_grid.setChecked(True)
        self.act_grid.toggled.connect(self._toggle_grid)
        self.act_dither = m_view.addAction("Anteprima dithering raster")
        self.act_dither.setCheckable(True)
        self.act_dither.setChecked(True)
        self.act_dither.toggled.connect(self._toggle_dither)

        m_laser = mb.addMenu("&Laser")
        m_laser.addAction(self.act_sim)
        m_laser.addAction(self.act_frame)
        m_laser.addSeparator()
        m_laser.addAction(self.act_settings)

        m_help = mb.addMenu("&Aiuto")
        act_guide = m_help.addAction("Guida driver Zadig && Sicurezza K40...")
        act_guide.triggered.connect(self._show_help)
        act_about = m_help.addAction("Informazioni su K40 Studio")
        act_about.triggered.connect(self._show_about)

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.lbl_cursor = QLabel("X: 0.0 mm  Y: 0.0 mm")
        self.lbl_info = QLabel("Pronto — K40 M2 Nano (1000 DPI)")
        sb.addWidget(self.lbl_info, 1)
        sb.addPermanentWidget(self.lbl_cursor)

    def _connect_signals(self) -> None:
        # Actions
        self.act_new.triggered.connect(self._new_project)
        self.act_open.triggered.connect(self._open_project)
        self.act_save.triggered.connect(self._save_project)
        self.act_import_vec.triggered.connect(self._import_vector)
        self.act_import_img.triggered.connect(self._import_raster)
        self.act_undo.triggered.connect(self._undo)
        self.act_redo.triggered.connect(self._redo)
        self.act_fit.triggered.connect(self.canvas.fit_bed)
        self.act_sim.triggered.connect(self._simulate_job)
        self.act_frame.triggered.connect(self._frame_job)
        self.act_egv.triggered.connect(self._show_egv_dialog)
        self.act_settings.triggered.connect(self._open_machine_settings)

        # Canvas
        self.canvas.selection_changed.connect(self._on_selection_changed)
        self.canvas.shape_created.connect(self._on_shape_created)
        self.canvas.shapes_modified.connect(self._on_shapes_modified)
        self.canvas.cursor_moved.connect(lambda x, y: self.lbl_cursor.setText(f"X: {x:.1f} mm  Y: {y:.1f} mm"))
        self.canvas.text_requested.connect(self._on_text_requested)
        self.canvas.simulation_finished.connect(lambda: self.lbl_info.setText("Simulazione completata."))
        self.canvas.delete_requested.connect(self._delete_selected)

        # Geometry bar
        self.geom_bar.transform_changed.connect(self._on_geom_changed)
        self.geom_bar.mirror_h_clicked.connect(self._mirror_h)
        self.geom_bar.mirror_v_clicked.connect(self._mirror_v)
        self.geom_bar.align_center_clicked.connect(self._center_selected)
        self.geom_bar.duplicate_clicked.connect(self._duplicate_selected)
        self.geom_bar.delete_clicked.connect(self._delete_selected)
        self.geom_bar.edit_image_clicked.connect(self._edit_selected_image)

        # Palette & Layers
        self.palette_bar.layer_picked.connect(self._assign_layer)
        self.layer_panel.layer_selected.connect(self._set_active_layer)
        self.layer_panel.layer_edit_requested.connect(self._edit_layer)
        self.layer_panel.layers_changed.connect(self._on_layers_changed)

        # Laser control panel
        cp = self.control_panel
        cp.connect_clicked.connect(self._connect_laser)
        cp.disconnect_clicked.connect(self._disconnect_laser)
        cp.jog_requested.connect(self._jog_laser)
        cp.home_clicked.connect(self._home_laser)
        cp.unlock_clicked.connect(self._unlock_laser)
        cp.pulse_clicked.connect(self._pulse_laser)
        cp.frame_clicked.connect(self._frame_job)
        cp.simulate_clicked.connect(self._simulate_job)
        cp.start_clicked.connect(self._start_job)
        cp.pause_clicked.connect(self._pause_resume_job)
        cp.stop_clicked.connect(self._stop_job)
        cp.export_egv_clicked.connect(self._show_egv_dialog)

    # Undo / Redo helpers
    def _push_undo(self) -> None:
        self._undo_stack.append(copy.deepcopy(self.project.shapes))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self.project.shapes))
        self.project.shapes = self._undo_stack.pop()
        self.canvas.selected_ids.clear()
        self.canvas.invalidate_image_cache()
        self._sync_after_change()
        self.lbl_info.setText("Annullato.")

    def _redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self.project.shapes))
        self.project.shapes = self._redo_stack.pop()
        self.canvas.selected_ids.clear()
        self.canvas.invalidate_image_cache()
        self._sync_after_change()
        self.lbl_info.setText("Ripristinato.")

    def _sync_after_change(self) -> None:
        self.layer_panel.refresh()
        self.canvas.update()
        sel = self._get_selected_shapes()
        self.geom_bar.set_shape(sel[0] if len(sel) == 1 else None)
        self._refresh_estimates()

    def _get_selected_shapes(self) -> List[Shape]:
        idset = set(self.canvas.selected_ids)
        return [s for s in self.project.shapes if s.id in idset]

    def _select_tool(self, tool: CanvasTool) -> None:
        self.canvas.set_tool(tool)
        if tool in self._tool_actions:
            self._tool_actions[tool].setChecked(True)

    # Shape / Canvas handlers
    def _on_selection_changed(self, ids: List[str]) -> None:
        sel = self._get_selected_shapes()
        self.geom_bar.set_shape(sel[0] if len(sel) == 1 else None)
        if sel:
            self.lbl_info.setText(f"Selezionati: {len(sel)} oggetti")

    def _on_shape_created(self, shape: Shape) -> None:
        self._push_undo()
        self.project.shapes.append(shape)
        self.canvas.selected_ids = [shape.id]
        self._select_tool(CanvasTool.SELECT)
        self._sync_after_change()
        self.lbl_info.setText(f"Aggiunto: {shape.name}")

    def _on_shapes_modified(self) -> None:
        self._sync_after_change()

    def _on_text_requested(self, x_mm: float, y_mm: float) -> None:
        dlg = TextInputDialog(self)
        if dlg.exec():
            text = dlg.ed_text.text().strip()
            if not text:
                return
            font_name = dlg.cmb_font.currentFont().family()
            height_mm = dlg.spin_height.value()
            paths, aspect = text_to_normalized_paths(text, font_name)
            shape = Shape(
                kind=ShapeKind.TEXT,
                name=f"Testo: {text[:16]}",
                layer_index=self.canvas.active_layer_index,
                x=x_mm,
                y=y_mm,
                width=max(2.0, height_mm * aspect),
                height=height_mm,
                text=text,
                font_family=font_name,
                font_size_mm=height_mm,
                paths=paths,
            )
            self._on_shape_created(shape)

    def _on_geom_changed(self, x: float, y: float, w: float, h: float, rot: float) -> None:
        sel = self._get_selected_shapes()
        if len(sel) != 1:
            return
        self._push_undo()
        s = sel[0]
        s.x, s.y, s.width, s.height, s.rotation_deg = x, y, w, h, rot
        self._sync_after_change()

    def _mirror_h(self) -> None:
        sel = self._get_selected_shapes()
        if not sel:
            return
        self._push_undo()
        for s in sel:
            s.mirror_horizontal()
        self.canvas.invalidate_image_cache()
        self._sync_after_change()

    def _mirror_v(self) -> None:
        sel = self._get_selected_shapes()
        if not sel:
            return
        self._push_undo()
        for s in sel:
            s.mirror_vertical()
        self.canvas.invalidate_image_cache()
        self._sync_after_change()

    def _center_selected(self) -> None:
        sel = self._get_selected_shapes()
        if not sel:
            return
        self._push_undo()
        bb = self.project.selection_bounds(sel)
        if bb is None:
            return
        cx = (bb[0] + bb[2]) / 2.0
        cy = (bb[1] + bb[3]) / 2.0
        dx = self.project.machine.bed_width_mm / 2.0 - cx
        dy = self.project.machine.bed_height_mm / 2.0 - cy
        for s in sel:
            s.x += dx
            s.y += dy
        self._sync_after_change()

    def _duplicate_selected(self) -> None:
        sel = self._get_selected_shapes()
        if not sel:
            return
        self._push_undo()
        new_ids: List[str] = []
        for s in sel:
            c = s.clone()
            import uuid
            c.id = uuid.uuid4().hex[:12]
            c.x += 5.0
            c.y += 5.0
            self.project.shapes.append(c)
            new_ids.append(c.id)
        self.canvas.selected_ids = new_ids
        self._sync_after_change()

    def _delete_selected(self) -> None:
        idset = set(self.canvas.selected_ids)
        if not idset:
            return
        self._push_undo()
        self.project.shapes = [s for s in self.project.shapes if s.id not in idset]
        self.canvas.selected_ids.clear()
        self._sync_after_change()

    def _select_all(self) -> None:
        self.canvas.selected_ids = [s.id for s in self.project.shapes]
        self._on_selection_changed(self.canvas.selected_ids)
        self.canvas.update()

    def _edit_selected_image(self) -> None:
        sel = self._get_selected_shapes()
        if len(sel) != 1 or sel[0].kind != ShapeKind.IMAGE:
            return
        dlg = ImageDitherDialog(sel[0], self)
        if dlg.exec():
            self._push_undo()
            dlg.apply()
            self.canvas.invalidate_image_cache(sel[0].id)
            self._sync_after_change()

    def _assign_layer(self, layer_index: int) -> None:
        self.canvas.active_layer_index = layer_index
        sel = self._get_selected_shapes()
        if sel:
            self._push_undo()
            for s in sel:
                s.layer_index = layer_index
            self._sync_after_change()
        layer = self.project.get_layer(layer_index)
        self.lbl_info.setText(f"Livello attivo: C{layer.index:02d} {layer.name}")

    def _set_active_layer(self, layer_index: int) -> None:
        self.canvas.active_layer_index = layer_index

    def _edit_layer(self, layer_index: int) -> None:
        layer = self.project.get_layer(layer_index)
        dlg = LayerEditorDialog(layer, self)
        if dlg.exec():
            dlg.apply()
            self._sync_after_change()

    def _on_layers_changed(self) -> None:
        self.canvas.update()
        self._refresh_estimates()

    def _toggle_grid(self, checked: bool) -> None:
        self.canvas.show_grid = checked
        self.canvas.update()

    def _toggle_dither(self, checked: bool) -> None:
        self.canvas.show_dither_preview = checked
        self.canvas.invalidate_image_cache()

    # File operations
    def _new_project(self) -> None:
        self.project = Project()
        self.project_path = None
        self.driver.update_machine(self.project.machine)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.canvas.set_project(self.project)
        self.layer_panel.set_project(self.project)
        self._refresh_estimates()
        self.lbl_info.setText("Nuovo progetto creato.")

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Apri progetto K40", "", "Progetti K40 (*.k40proj);;Tutti (*.*)")
        if not path:
            return
        try:
            proj = load_project(path)
            self.project = proj
            self.project_path = Path(path)
            self.driver.update_machine(self.project.machine)
            self._undo_stack.clear()
            self._redo_stack.clear()
            self.canvas.set_project(self.project)
            self.layer_panel.set_project(self.project)
            self._refresh_estimates()
            self.lbl_info.setText(f"Aperto: {self.project_path.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Errore apertura", str(exc))

    def _save_project(self) -> None:
        if self.project_path is None:
            self._save_project_as()
            return
        try:
            save_project(self.project, self.project_path)
            self.lbl_info.setText(f"Salvato: {self.project_path.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Errore salvataggio", str(exc))

    def _save_project_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Salva progetto K40", "progetto.k40proj", "Progetti K40 (*.k40proj)")
        if not path:
            return
        self.project_path = save_project(self.project, path)
        self.lbl_info.setText(f"Salvato: {self.project_path.name}")

    def _import_vector(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importa SVG o DXF", "", "Vettoriali (*.svg *.dxf);;SVG (*.svg);;DXF (*.dxf)"
        )
        if not path:
            return
        try:
            ext = Path(path).suffix.lower()
            shapes = import_svg(path, self.project.layers) if ext == ".svg" else import_dxf(path)
            if not shapes:
                QMessageBox.warning(self, "Importazione", "Nessuna geometria valida trovata nel file.")
                return
            self._push_undo()
            self.project.shapes.extend(shapes)
            self.canvas.selected_ids = [s.id for s in shapes]
            self._sync_after_change()
            self.lbl_info.setText(f"Importati {len(shapes)} tracciati da {Path(path).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Errore importazione vettoriale", str(exc))

    def _import_raster(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importa Immagine", "", "Immagini (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)"
        )
        if not path:
            return
        try:
            shape = import_image(path, layer_index=0, target_width_mm=80.0, dpi=self.project.machine.raster_dpi)
            self._push_undo()
            self.project.shapes.append(shape)
            self.canvas.selected_ids = [shape.id]
            self.project.get_layer(0).mode = LayerMode.IMAGE
            self._sync_after_change()
            self.lbl_info.setText(f"Importata immagine: {shape.name} ({shape.image_width_px}x{shape.image_height_px} px)")
        except Exception as exc:
            QMessageBox.critical(self, "Errore importazione immagine", str(exc))

    def _insert_calibration_demo(self) -> None:
        """Insert a safe test badge (engraved text + blue score + red cut border)."""
        self._push_undo()
        outer = Shape(kind=ShapeKind.RECT, name="Taglio esterno", layer_index=2, x=20.0, y=20.0, width=70.0, height=36.0, corner_radius=4.0)
        inner = Shape(kind=ShapeKind.RECT, name="Cornice marca", layer_index=1, x=24.0, y=24.0, width=62.0, height=28.0, corner_radius=2.0)
        paths, aspect = text_to_normalized_paths("K40 TEST", "Arial")
        th = 11.0
        tw = th * aspect
        txt = Shape(
            kind=ShapeKind.TEXT,
            name="Testo: K40 TEST",
            layer_index=0,
            x=55.0 - tw / 2.0,
            y=38.0 - th / 2.0,
            width=tw,
            height=th,
            text="K40 TEST",
            paths=paths,
        )
        self.project.shapes.extend([outer, inner, txt])
        self.canvas.selected_ids = [outer.id, inner.id, txt.id]
        self._sync_after_change()
        self.lbl_info.setText("Test di calibrazione inserito (Nero=Incisione, Blu=Linea, Rosso=Taglio).")

    # Planning / Estimation
    def _build_current_plan(self) -> PlannedJob:
        only = self._get_selected_shapes() if self.control_panel.chk_only_selected.isChecked() else None
        return build_job_plan(self.project, only_shapes=only, optimize=True)

    def _refresh_estimates(self) -> None:
        plan = self._build_current_plan()
        self.control_panel.set_estimate(plan.estimated_seconds, plan.cut_distance_mm, plan.rapid_distance_mm)

    # Laser hardware actions
    def _connect_laser(self, simulate: bool) -> None:
        ok, msg = self.driver.connect(simulate=simulate)
        self.control_panel.set_connected_state(ok, msg, simulated=simulate)
        self.lbl_info.setText(msg)
        if not ok:
            QMessageBox.warning(self, "Connessione K40", msg)

    def _disconnect_laser(self) -> None:
        self.driver.disconnect()
        self.control_panel.set_connected_state(False, "Disconnesso")
        self.lbl_info.setText("Laser disconnesso.")

    def _require_connected(self) -> bool:
        if not self.driver.is_connected:
            QMessageBox.information(
                self, "Non connesso", "Connetti prima la scheda K40 M2 Nano (o scegli 'Simulatore')."
            )
            return False
        return True

    def _jog_laser(self, dx: float, dy: float) -> None:
        if not self._require_connected():
            return
        try:
            self.driver.jog(dx, dy)
            self.canvas.set_head_position(self.driver.head_x_mm, self.driver.head_y_mm, False)
            self.control_panel.set_head_pos(self.driver.head_x_mm, self.driver.head_y_mm)
        except Exception as exc:
            QMessageBox.critical(self, "Errore Jog", str(exc))

    def _home_laser(self) -> None:
        if not self._require_connected():
            return
        try:
            self.driver.home()
            self.canvas.set_head_position(0.0, 0.0, False)
            self.control_panel.set_head_pos(0.0, 0.0)
            self.lbl_info.setText("Ritorno a Home (0, 0).")
        except Exception as exc:
            QMessageBox.critical(self, "Errore Home", str(exc))

    def _unlock_laser(self) -> None:
        if not self._require_connected():
            return
        try:
            self.driver.unlock_rail()
            self.lbl_info.setText("Assi sbloccati: puoi muovere la testa manualmente.")
        except Exception as exc:
            QMessageBox.critical(self, "Errore", str(exc))

    def _pulse_laser(self) -> None:
        if not self._require_connected():
            return
        if not self.driver.is_simulated:
            ans = QMessageBox.warning(
                self,
                "Conferma Impulso Laser",
                f"Stai per emettere un impulso laser reale ({self.project.machine.pulse_duration_ms} ms).\n"
                "Verifica occhiali protettivi CO2, coperchio chiuso e raffreddamento attivo.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        try:
            self.driver.pulse()
            self.lbl_info.setText("Impulso test eseguito.")
        except Exception as exc:
            QMessageBox.critical(self, "Errore Impulso", str(exc))

    def _frame_job(self) -> None:
        plan = self._build_current_plan()
        if plan.bounds_mm is None:
            QMessageBox.information(self, "Riquadro", "Nessun oggetto abilitato da inquadrare.")
            return
        if not self._require_connected():
            return
        try:
            self.driver.frame(plan.bounds_mm)
            self.lbl_info.setText("Riquadro (laser spento) completato.")
        except Exception as exc:
            QMessageBox.critical(self, "Errore Riquadro", str(exc))

    def _simulate_job(self) -> None:
        plan = self._build_current_plan()
        if plan.is_empty:
            QMessageBox.information(self, "Simulatore", "Nessuna operazione attiva da simulare.")
            return
        self.lbl_info.setText(f"Simulazione percorso in corso (stima {plan.estimated_seconds:.1f} s)...")
        self.canvas.start_simulation(plan, speed_factor=1.5)

    def _start_job(self) -> None:
        if not self._require_connected():
            return
        plan = self._build_current_plan()
        if plan.is_empty:
            QMessageBox.information(self, "Avvia", "Nessun oggetto attivo (controlla spunta Output nei livelli).")
            return
        if plan.warnings:
            QMessageBox.warning(self, "Attenzione area di lavoro", "\n".join(plan.warnings))

        if not self.driver.is_simulated:
            ans = QMessageBox.warning(
                self,
                "Conferma Avvio Laser Reale",
                "Controlla prima di avviare:\n"
                "• Occhiali protettivi CO2 indossati\n"
                "• Pompa acqua e aspirazione accese\n"
                "• Potenza (mA) impostata sul pannello fisico della K40\n"
                "• Nessun materiale clorato (PVC/vinile/ABS)\n\n"
                f"Tempo stimato: {plan.estimated_seconds:.1f} s. Avviare?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        self.control_panel.set_running(True, paused=False)
        self.control_panel.progress.setValue(0)
        self.lbl_info.setText("Invio lavoro al K40 in corso...")

        self._worker = JobWorker(self.driver, plan, self)
        self._worker.progress.connect(self._on_job_progress)
        self._worker.finished_ok.connect(self._on_job_finished)
        self._worker.failed.connect(self._on_job_failed)
        self._worker.start()

    def _on_job_progress(self, cur: int, total: int) -> None:
        pct = int(round(100.0 * cur / max(1, total)))
        self.control_panel.progress.setValue(pct)
        self.lbl_info.setText(f"Streaming EGV: pacchetto {cur}/{total} ({pct}%)")

    def _on_job_finished(self, total_bytes: int) -> None:
        self.control_panel.set_running(False, paused=False)
        self.control_panel.progress.setValue(100)
        self.canvas.set_head_position(self.driver.head_x_mm, self.driver.head_y_mm, False)
        self.control_panel.set_head_pos(self.driver.head_x_mm, self.driver.head_y_mm)
        self.lbl_info.setText(f"Lavoro completato ({total_bytes:,} byte EGV inviati).")

    def _on_job_failed(self, err: str) -> None:
        self.control_panel.set_running(False, paused=False)
        self.lbl_info.setText(f"Errore lavoro: {err}")
        QMessageBox.critical(self, "Errore invio K40", err)

    def _pause_resume_job(self) -> None:
        if self.driver.is_paused:
            self.driver.resume()
            self.control_panel.set_running(True, paused=False)
            self.lbl_info.setText("Lavoro ripreso.")
        else:
            self.driver.pause()
            self.control_panel.set_running(True, paused=True)
            self.lbl_info.setText("Lavoro in pausa.")

    def _stop_job(self) -> None:
        self.driver.stop()
        self.canvas.stop_simulation()
        self.control_panel.set_running(False, paused=False)
        self.lbl_info.setText("Lavoro interrotto dall'utente.")

    def _show_egv_dialog(self) -> None:
        plan = self._build_current_plan()
        if plan.is_empty:
            QMessageBox.information(self, "Esporta EGV", "Nessuna operazione attiva da esportare.")
            return
        egv_bytes = EGVEncoder(self.project.machine).encode_job(plan)
        pkts = build_nano_packets(egv_bytes)

        def save_egv() -> None:
            path, _ = QFileDialog.getSaveFileName(self, "Salva file EGV", "lavoro_k40.egv", "LHYMICRO-GL EGV (*.egv)")
            if path:
                Path(path).write_bytes(egv_bytes)
                self.lbl_info.setText(f"Esportato {Path(path).name} ({len(egv_bytes):,} byte).")

        dlg = EGVPreviewDialog(format_egv_preview(egv_bytes), len(egv_bytes), len(pkts), save_egv, self)
        dlg.exec()

    def _open_machine_settings(self) -> None:
        dlg = MachineSettingsDialog(self.project.machine, self)
        if dlg.exec():
            dlg.apply()
            self.driver.update_machine(self.project.machine)
            self.canvas.fit_bed()
            self._refresh_estimates()
            self.lbl_info.setText("Impostazioni macchina aggiornate.")

    def _show_help(self) -> None:
        HelpGuideDialog(self).exec()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            f"Informazioni su {__app_name__}",
            f"<b>{__app_name__} v{__version__}</b><br><br>"
            "Software desktop ispirato a LightBurn per laser CO2 K40 "
            "con scheda originale <b>M2 Nano / Lihuiyu (EGV / CH341 USB)</b>.<br><br>"
            "• Importazione SVG, DXF e immagini raster con dithering<br>"
            "• Livelli taglio/riempimento/raster con ottimizzazione percorso<br>"
            "• Controllo manuale Jog, Home, Riquadro, Simulatore live ed export .EGV",
        )

    def closeEvent(self, event) -> None:
        self.driver.disconnect()
        super().closeEvent(event)
