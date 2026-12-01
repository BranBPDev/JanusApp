import json
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from app.gui.ai_chat import ChatPanel
from app.gui.shape_page import VIEW_TITLES, array_pixmap
from app.gui.viewer import MeshViewer
from app.managers.shape_manager import PreviewWorker, ShapeWorker, TaskWorker
from app.shape.impresion import formatos, malla, voxel
from app.shape.storage.project import load_project_source
from app.utils.logger_util import get_logger

log = get_logger("PRINT_PAGE")
SUFIJO = " (impresión 3D)"
STL_FILTER = "STL (*.stl)"
MF_FILTER = "3MF (*.3mf)"


def _spin(valor, minimo, maximo, sufijo=" mm", paso=1.0, decimales=1):
    s = QDoubleSpinBox()
    s.setRange(minimo, maximo)
    s.setDecimals(decimales)
    s.setSingleStep(paso)
    s.setSuffix(sufijo)
    s.setValue(valor)
    return s


class PrintPage(QWidget):
    """Diseño de piezas para impresora 3D: la misma IA y chat que Videojuegos 3D pero en modo impresión (sólido, milímetros, tamaño de cama),
    con comprobaciones de imprimibilidad, reparación, base, orientación, división en piezas y exportación a STL/3MF."""
    saved = Signal()

    def __init__(self):
        super().__init__()
        self.worker = self.preview_worker = self.task = None
        self.spec_text = None
        self.preview = None
        self.project_name = None
        self.project_root = None
        self.piezas = []            # [(nombre, V mm Z arriba, F)] lo que se imprimiría
        self.historial = []         # estados anteriores de `piezas` para deshacer
        self._orphans = []
        self._ocupado = False       # una tarea (unir, dividir, comprobar…) está en marcha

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

        # ---------- impresora y tamaño ----------
        card = QFrame(objectName="Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("Cama (ancho × fondo × alto)"), 0, 0)
        self.cama = [_spin(v, 20, 1000, decimales=0) for v in malla.CAMA_DEFECTO]
        camas = QHBoxLayout()
        for s in self.cama:
            s.valueChanged.connect(self._cama_cambiada)
            camas.addWidget(s)
        grid.addLayout(camas, 0, 1, 1, 3)
        grid.addWidget(QLabel("Alto de la pieza"), 1, 0)
        self.alto = _spin(80, 1, 1000)
        self.alto.setEnabled(False)
        grid.addWidget(self.alto, 1, 1)
        self.alto_btn = QPushButton("Aplicar tamaño")
        self.alto_btn.setToolTip("Escala toda la pieza (en proporción) hasta ese alto.")
        self.alto_btn.setEnabled(False)
        self.alto_btn.clicked.connect(self._aplicar_alto)
        grid.addWidget(self.alto_btn, 1, 2)
        grid.addWidget(QLabel("Pared mínima"), 1, 3)
        self.pared = _spin(malla.PARED_MIN, 0.4, 5.0, decimales=1, paso=0.2)
        grid.addWidget(self.pared, 1, 4)

        grid.addWidget(QLabel("Base"), 2, 0)
        base = QHBoxLayout()
        self.base_grosor = _spin(2.0, 0.4, 20.0, paso=0.5)
        self.base_margen = _spin(3.0, 0.0, 50.0, paso=1.0)
        self.base_forma = QComboBox()
        self.base_forma.addItems(["Rectangular", "Redonda"])
        base.addWidget(QLabel("grosor"))
        base.addWidget(self.base_grosor)
        base.addWidget(QLabel("margen"))
        base.addWidget(self.base_margen)
        base.addWidget(self.base_forma)
        grid.addLayout(base, 2, 1, 1, 4)
        grid.addWidget(QLabel("Dividir"), 3, 0)
        div = QHBoxLayout()
        self.div_pos = _spin(50, 10, 90, sufijo=" % del alto", paso=5, decimales=0)
        self.div_espigas = QCheckBox("Con espigas")
        self.div_espigas.setChecked(True)
        div.addWidget(self.div_pos)
        div.addWidget(self.div_espigas)
        div.addStretch()
        grid.addLayout(div, 3, 1, 1, 4)
        right.addWidget(card)

        # ---------- acciones ----------
        acciones = QHBoxLayout()
        self.botones = {}
        for clave, texto, tip, fn in (
                ("comprobar", "Comprobar", "Revisa si la pieza es imprimible: malla cerrada, cuerpos, cama, apoyo, estabilidad, voladizos y paredes finas.", self._comprobar),
                ("unir", "Reparar y unir", "Funde todas las piezas solapadas en un solo sólido cerrado, listo para el laminador.", self._unir),
                ("base", "Añadir base", "Pega una placa plana bajo la pieza para que se agarre a la cama.", self._base),
                ("plano", "Cortar plano", "Corta un poco por abajo para dejar una cara plana de apoyo (útil en esferas y formas redondeadas).", self._plano),
                ("orientar", "Orientar", "Gira la pieza para que apoye en la cara que menos soportes necesita.", self._orientar),
                ("dividir", "Dividir", "Parte la pieza en dos con un plano horizontal (con espigas y huecos para pegarlas).", self._dividir)):
            b = QPushButton(texto)
            b.setToolTip(tip)
            b.setEnabled(False)
            b.clicked.connect(fn)
            self.botones[clave] = b
            acciones.addWidget(b)
        right.addLayout(acciones)

        pie = QHBoxLayout()
        self.undo_btn = QPushButton("Deshacer")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._deshacer)
        pie.addWidget(self.undo_btn)
        wire = QCheckBox("Ver malla")
        wire.toggled.connect(self.viewer.set_wireframe)
        pie.addWidget(wire)
        pie.addStretch()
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

        self.informe = QPlainTextEdit()
        self.informe.setReadOnly(True)
        self.informe.setFixedHeight(150)
        self.informe.setPlaceholderText("Aquí aparece el informe de imprimibilidad.")
        right.addWidget(self.informe)
        self.info = QLabel("", objectName="Muted")
        self.info.setWordWrap(True)
        right.addWidget(self.info)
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
        self._ocupado = False
        self._orphans = [w for w in self._orphans if w.isRunning()]

    def shutdown(self):
        for w in [*self._orphans, self.worker, self.preview_worker, self.task]:
            if w is not None and w.isRunning():
                w.blockSignals(True)
                w.terminate()
                w.wait(1500)

    def _busy(self):
        return self._ocupado or any(w is not None and w.isRunning() for w in (self.worker, self.preview_worker))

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
        keys = [k for k, _ in VIEW_TITLES]
        pix = QPixmap(3 * cell + 2 * gap, 2 * cell + gap)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        for i, key in enumerate(keys):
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
        self.piezas, self.historial, self.project_root = [], [], None
        self.viewer.set_model(None)
        self.informe.clear()
        self.info.clear()
        self.open_btn.setEnabled(False)
        self.chat.set_progress(None)
        self._botones()

    # ---------- generación ----------
    def _generate(self):
        if not self.spec_text or self._busy():
            return
        self.chat.set_generate_enabled(False)
        self.chat.set_progress(0)
        base = self.project_name or (self.preview or {}).get("name") or "pieza"
        name = base if base.endswith(SUFIJO.strip()) or base.endswith(SUFIJO) else base + SUFIJO
        self.worker = ShapeWorker(name, self.spec_text, (self.preview or {}).get("blueprint"), tipo="impresion")
        self.worker.progress.connect(lambda f, m: (self.chat.set_progress(f * 0.8), self.chat.set_status(m)))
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
        self.chat.set_status("Preparando la malla de impresión…")
        model = result.lods[0]
        cama = self._cama()

        def preparar():
            V, F = malla.soldar(*malla.desde_modelo(model))
            piezas, aviso = malla.encajar([("pieza", V, F)], cama)
            return piezas, aviso, malla.analizar(piezas[0][1], piezas[0][2], cama, self.pared.value())

        self._lanzar(preparar, self._on_prepared, "Preparando…")

    def _on_prepared(self, out):
        piezas, aviso, rep = out
        self.piezas, self.historial = piezas, []
        self.chat.set_generate_enabled(True)
        self.chat.set_progress(None)
        self.chat.set_status("")
        self.chat.say_ai("Pieza lista para revisar a la derecha." + (f" {aviso}" if aviso else "") + " Usa «Comprobar», «Reparar y unir» o «Dividir» y exporta en STL o 3MF.")
        self._mostrar(rep)
        self.saved.emit()

    # ---------- ayudas ----------
    def _cama(self):
        return tuple(s.value() for s in self.cama)

    def _cama_cambiada(self):
        if self.piezas and not self._ocupado:
            self._mostrar(None)

    def _botones(self):
        hay = bool(self.piezas) and not self._ocupado
        una = hay and len(self.piezas) == 1
        for k in ("comprobar",):
            self.botones[k].setEnabled(hay)
        for k in ("unir", "base", "plano", "orientar", "dividir"):
            self.botones[k].setEnabled(una)
        self.alto.setEnabled(hay)
        self.alto_btn.setEnabled(hay)
        self.export_stl.setEnabled(hay)
        self.export_3mf.setEnabled(hay)
        self.undo_btn.setEnabled(hay and bool(self.historial))

    def _lanzar(self, fn, on_done, mensaje):
        if self._ocupado:
            return
        self.chat.set_status(mensaje)
        for b in (*self.botones.values(), self.alto_btn, self.export_stl, self.export_3mf, self.undo_btn):
            b.setEnabled(False)
        if self.task is not None and self.task.isRunning():
            self._orphans.append(self.task)
        self._ocupado = True
        self.task = TaskWorker(fn)
        self.task.done.connect(lambda out: (setattr(self, "_ocupado", False), on_done(out)))
        self.task.failed.connect(self._tarea_fallida)
        self.task.start()

    def _tarea_fallida(self, mensaje):
        self._ocupado = False
        self.chat.set_status("")
        self.chat.say_error(mensaje)
        self._botones()

    def _informe(self, piezas, cama, pared):
        textos = []
        for nombre, V, F in piezas:
            r = malla.analizar(V, F, cama, pared, detalle=len(piezas) == 1)
            textos.append((f"— {nombre} —\n" if len(piezas) > 1 else "") + malla.texto_informe(r))
        return "\n\n".join(textos)

    def _mostrar(self, rep):
        """Pone las piezas en el visor y escribe el informe (si no se pasa uno ya calculado, se calcula en un hilo)."""
        self.viewer.set_model(malla.a_modelo(self.piezas))
        if rep is not None and len(self.piezas) == 1:
            self.informe.setPlainText(malla.texto_informe(rep))
        else:
            piezas, cama, pared = list(self.piezas), self._cama(), self.pared.value()
            self.informe.setPlainText("Comprobando…")
            self._lanzar(lambda: self._informe(piezas, cama, pared), self._informe_listo, "Comprobando…")
        w, d, h = (max(float(V.max(0)[i] - V.min(0)[i]) for _, V, _F in self.piezas) for i in range(3))
        self.info.setText(f"{len(self.piezas)} pieza(s) · mayor medida {w:.1f} × {d:.1f} × {h:.1f} mm")
        self.alto.blockSignals(True)
        self.alto.setValue(max(float(V[:, 2].max() - V[:, 2].min()) for _, V, _F in self.piezas))
        self.alto.blockSignals(False)
        self._botones()

    def _informe_listo(self, texto):
        self.chat.set_status("")
        self.informe.setPlainText(texto)
        self._botones()

    def _cambiar(self, fn, mensaje, nota):
        """Aplica fn(piezas) -> piezas nuevas en un hilo y guarda el estado anterior para poder deshacer."""
        antes = list(self.piezas)

        def hacer():
            return fn(antes)

        def listo(nuevas):
            self.historial.append(antes)
            del self.historial[:-10]
            self.piezas = nuevas
            self.chat.set_status("")
            self.chat.say_ai(nota)
            self._mostrar(None)

        self._lanzar(hacer, listo, mensaje)

    # ---------- acciones ----------
    def _comprobar(self):
        self._mostrar(None)

    def _unir(self):
        def fn(p):
            _, V, F = p[0]
            (V2, F2), _c = voxel.unir(V, F)
            return [(p[0][0], *malla.asentar(V2, F2))]
        self._cambiar(fn, "Uniendo y reparando…", "Pieza reparada: todos los cuerpos fundidos en un sólido cerrado.")

    def _base(self):
        g, m, forma = self.base_grosor.value(), self.base_margen.value(), "redonda" if self.base_forma.currentIndex() else "rect"

        def fn(p):
            _, V, F = p[0]
            V2, F2 = voxel.con_base(V, F, g, m, forma)
            return [(p[0][0], *malla.asentar(V2, F2))]
        self._cambiar(fn, "Añadiendo la base…", f"Base de {g:g} mm añadida.")

    def _plano(self):
        def fn(p):
            _, V, F = p[0]
            V2, F2 = voxel.cortar_base(V, F, 2.0)
            return [(p[0][0], *malla.asentar(V2, F2))]
        self._cambiar(fn, "Cortando la cara de apoyo…", "Cara plana de apoyo creada.")

    def _orientar(self):
        def fn(p):
            _, V, F = p[0]
            V2, F2, _t = malla.orientar(V, F)
            return [(p[0][0], V2, F2)]
        self._cambiar(fn, "Buscando la mejor orientación…", "Pieza orientada sobre la cara con más apoyo y menos voladizos.")

    def _dividir(self):
        frac, esp = self.div_pos.value() / 100.0, self.div_espigas.isChecked()

        def fn(p):
            _, V, F = p[0]
            piezas, _nota = voxel.dividir(V, F, frac, esp)
            return [(n, *malla.asentar(Vp, Fp)) for Vp, Fp, n in piezas]
        self._cambiar(fn, "Dividiendo en piezas…", "Pieza dividida en dos. Se exportan por separado (STL) o juntas (3MF).")

    def _aplicar_alto(self):
        if not self.piezas:
            return
        actual = max(float(V[:, 2].max() - V[:, 2].min()) for _, V, _F in self.piezas)
        f = self.alto.value() / max(actual, 1e-9)
        antes = list(self.piezas)
        self.historial.append(antes)
        del self.historial[:-10]
        self.piezas = [(n, V * f, F) for n, V, F in antes]
        self._mostrar(None)

    def _deshacer(self):
        if self.historial and not self._ocupado:
            self.piezas = self.historial.pop()
            self._mostrar(None)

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
            objetos = [(n, *malla.asentar(V, F)) for n, V, F in self.piezas]
            escritos = formatos.guardar(ruta, objetos)
        except Exception as e:
            log.error(f"No se pudo exportar: {e}", exc_info=True)
            self.chat.say_error(f"No se pudo exportar: {e}")
            return
        self.chat.say_ai("Exportado: " + ", ".join(Path(r).name for r in escritos))
        self.chat.set_status(f"Guardado en {Path(escritos[0]).parent}")
