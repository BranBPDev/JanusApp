import json
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from app.gui.ai_chat import ChatPanel
from app.gui.shape_page import VIEW_TITLES, array_pixmap
from app.gui.viewer import MeshViewer
from app.managers.shape_manager import PreviewWorker, ShapeWorker, TaskWorker
from app.shape.impresion import experto, formatos, malla
from app.shape.storage.project import load_project_source
from app.utils.logger_util import get_logger

log = get_logger("PRINT_PAGE")
SUFIJO = " (impresión 3D)"
STL_FILTER = "STL (*.stl)"
MF_FILTER = "3MF (*.3mf)"


class PrintPage(QWidget):
    """Piezas para impresora 3D. No hay menús: se le dice a la IA lo que se quiere («una taza», «flexible», «hueca», «mi impresora es una Ender 3») y la
    pieza sale preparada (un solo sólido, engrosada, con base o cara plana, orientada, partida si no cabe) con un informe de lo que se hizo y los ajustes
    del laminador. Solo se exporta a STL o 3MF."""
    saved = Signal()

    def __init__(self):
        super().__init__()
        self.worker = self.preview_worker = self.task = None
        self.spec_text = None
        self.preview = None
        self.project_name = None
        self.project_root = None
        self.piezas = []            # [(nombre, V mm Z arriba, F)] lo que se imprimiría
        self._orphans = []

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)
        self.chat = ChatPanel(self._current_dict, modo="impresion")
        self.chat.setFixedWidth(430)
        self.chat.spec_changed.connect(self._on_ai_spec)
        self.chat.generate_requested.connect(self._generate)
        self.chat.new_requested.connect(self.new_project)
        root.addWidget(self.chat)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.viewer = MeshViewer()
        right.addWidget(self.viewer, 1)
        self.informe = QPlainTextEdit()
        self.informe.setReadOnly(True)
        self.informe.setFixedHeight(200)
        self.informe.setPlaceholderText("Aquí aparece qué se ha hecho para que la pieza se imprima bien y los ajustes recomendados.")
        right.addWidget(self.informe)
        pie = QHBoxLayout()
        wire = QCheckBox("Ver malla")
        wire.toggled.connect(self.viewer.set_wireframe)
        pie.addWidget(wire)
        self.info = QLabel("", objectName="Muted")
        pie.addWidget(self.info, 1)
        self.open_btn = QPushButton("Abrir carpeta")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.project_root)))
        pie.addWidget(self.open_btn)
        self.export_stl = QPushButton("Exportar STL", objectName="Primary")
        self.export_stl.clicked.connect(lambda: self._exportar("stl"))
        self.export_3mf = QPushButton("Exportar 3MF", objectName="Primary")
        self.export_3mf.clicked.connect(lambda: self._exportar("3mf"))
        for b in (self.export_stl, self.export_3mf):
            b.setEnabled(False)
            pie.addWidget(b)
        right.addLayout(pie)
        root.addLayout(right, 1)

    # ---------- hilos ----------
    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(200, self.chat.ensure_model)

    def _orphan(self):
        for w in (self.worker, self.preview_worker, self.task):
            if w is not None and w.isRunning():
                w.blockSignals(True)
                self._orphans.append(w)
        self.worker = self.preview_worker = self.task = None
        self._orphans = [w for w in self._orphans if w.isRunning()]

    def shutdown(self):
        for w in [*self._orphans, self.worker, self.preview_worker, self.task]:
            if w is not None and w.isRunning():
                w.blockSignals(True)
                w.terminate()
                w.wait(1500)

    # ---------- JSON y vista previa ----------
    def _current_dict(self) -> dict:
        try:
            return json.loads(self.spec_text) if self.spec_text else {}
        except Exception:
            return {}

    def _on_ai_spec(self, text):
        self._orphan()
        self._reset_result()
        self._set_spec(text)

    def _set_spec(self, text):
        self.spec_text, self.preview = text, None
        self.chat.set_status("Dibujando la vista previa…")
        self.preview_worker = PreviewWorker(text)
        self.preview_worker.done.connect(self._on_preview)
        self.preview_worker.failed.connect(self._on_preview_failed)
        self.preview_worker.start()

    def _on_preview(self, data):
        self.preview = data
        w, h, d = data["size"]
        self.chat.set_status("")
        self.chat.add_preview(self._preview_pixmap(data), f"{data['name']}: {w * 1000:.0f} × {h * 1000:.0f} × {d * 1000:.0f} mm", "<br>".join(data["notes"]))

    def _on_preview_failed(self, message):
        self.chat.set_status("")
        self.chat.say_error(f"El JSON no se puede usar: {message}")

    def _preview_pixmap(self, data):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPainter, QPixmap
        cell, gap = 128, 6
        pix = QPixmap(3 * cell + 2 * gap, 2 * cell + gap)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        for i, (key, _) in enumerate(VIEW_TITLES):
            if key in data["views"]:
                p.drawPixmap((i % 3) * (cell + gap), (i // 3) * (cell + gap), array_pixmap([data["views"][key]], cell))
        p.end()
        return pix

    # ---------- proyectos ----------
    def load_project(self, name: str):
        self._orphan()
        self.chat.reset()
        text = load_project_source(name)
        self._reset_result()
        self.project_name = name
        self.chat.set_editing(name)
        if text is None:
            self.spec_text = None
            self.chat.say_error("Este proyecto no tiene JSON. Pídele a la IA que lo cree de nuevo.")
            return
        self.chat.say_ai(f"Proyecto <b>{name}</b> cargado. Dime qué quieres cambiar.")
        self._set_spec(text)

    def new_project(self):
        self._orphan()
        self.spec_text, self.preview, self.project_name = None, None, None
        self._reset_result()
        self.chat.set_editing(None)
        self.chat.reset()

    def _reset_result(self):
        self.piezas, self.project_root = [], None
        self.viewer.set_model(None)
        self.informe.clear()
        self.info.clear()
        self.open_btn.setEnabled(False)
        self.export_stl.setEnabled(False)
        self.export_3mf.setEnabled(False)
        self.chat.set_progress(None)

    # ---------- generación ----------
    def _generate(self):
        if not self.spec_text or (self.worker is not None and self.worker.isRunning()) or (self.task is not None and self.task.isRunning()):
            return
        self.chat.set_generate_enabled(False)
        self.chat.set_progress(0)
        base = self.project_name or (self.preview or {}).get("name") or "pieza"
        name = base if base.endswith(SUFIJO) else base + SUFIJO
        self.worker = ShapeWorker(name, self.spec_text, (self.preview or {}).get("blueprint"), tipo="impresion")
        self.worker.progress.connect(lambda f, m: (self.chat.set_progress(f * 0.7), self.chat.set_status(m)))
        self.worker.finished_ok.connect(self._on_generated)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_failed(self, message):
        self.chat.set_generate_enabled(True)
        self.chat.set_progress(None)
        self.chat.set_status("")
        self.chat.say_error(f"Error al generar: {message}")

    def _on_generated(self, result, root):
        self.project_root = root
        self.project_name = self.worker.name
        self.chat.set_editing(self.project_name)
        self.open_btn.setEnabled(True)
        self.chat.set_progress(0.75)
        self.chat.set_status("Preparando la pieza para imprimir…")
        model = result.lods[0]
        it = self._current_dict().get("impresion") or {}

        def preparar():
            V, F = malla.soldar(*malla.desde_modelo(model))
            piezas, pasos, notas = experto.preparar([("pieza", V, F)], it, bool(it.get("medida")))
            informes = [malla.texto_informe(malla.analizar(n_V, n_F, experto.parametros(it)["cama"], experto.parametros(it)["pared"], detalle=len(piezas) == 1)) for _n, n_V, n_F in piezas]
            return piezas, pasos, notas, informes

        if self.task is not None and self.task.isRunning():
            self._orphans.append(self.task)
        self.task = TaskWorker(preparar)
        self.task.done.connect(self._on_prepared)
        self.task.failed.connect(self._on_failed)
        self.task.start()

    def _on_prepared(self, out):
        piezas, pasos, notas, informes = out
        self.piezas = piezas
        self.chat.set_generate_enabled(True)
        self.chat.set_progress(None)
        self.chat.set_status("")
        self.viewer.set_model(malla.a_modelo(self.piezas))
        texto = "QUÉ HE HECHO\n" + "\n".join(f"• {p[0].upper() + p[1:]}" for p in pasos)
        texto += "\n\nCOMPROBACIÓN\n" + "\n\n".join(((f"— {n} —\n" if len(piezas) > 1 else "") + inf) for (n, _v, _f), inf in zip(piezas, informes))
        texto += "\n\nAJUSTES PARA EL LAMINADOR\n" + "\n".join(f"• {n}" for n in notas)
        self.informe.setPlainText(texto)
        w, d, h = (max(float(V.max(0)[i] - V.min(0)[i]) for _, V, _F in self.piezas) for i in range(3))
        self.info.setText(f"{len(self.piezas)} pieza(s) · {w:.0f} × {d:.0f} × {h:.0f} mm")
        self.export_stl.setEnabled(True)
        self.export_3mf.setEnabled(True)
        self.chat.say_ai("Pieza lista para imprimir: mira a la derecha qué he hecho y los ajustes del laminador. Si quieres otra cosa (flexible, hueca, para exterior, otra impresora…) dímelo y vuelve a pulsar «Crear modelo para imprimir».")
        self.saved.emit()

    # ---------- exportación ----------
    def _exportar(self, formato):
        if not self.piezas:
            return
        nombre = (self.project_name or "pieza").replace(SUFIJO, "")
        filtro = MF_FILTER if formato == "3mf" else STL_FILTER
        ruta, _ = QFileDialog.getSaveFileName(self, "Exportar para imprimir", f"{nombre}.{formato}", filtro)
        if not ruta:
            return
        if not ruta.lower().endswith("." + formato):
            ruta += "." + formato
        try:
            escritos = formatos.guardar(ruta, [(n, *malla.asentar(V, F)) for n, V, F in self.piezas])
        except Exception as e:
            log.error(f"No se pudo exportar: {e}", exc_info=True)
            self.chat.say_error(f"No se pudo exportar: {e}")
            return
        self.chat.say_ai("Exportado: " + ", ".join(Path(r).name for r in escritos))
