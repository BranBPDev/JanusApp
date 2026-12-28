"""Editor de poses y animaciones del esqueleto.

Distribución (de arriba abajo):
  · barra de animación: elegir / crear / guardar
  · a la izquierda la jerarquía de huesos; a la derecha las transformaciones del hueso elegido (giro y posición)
  · barra de reproducción y línea de tiempo con las claves (rombos): clic o arrastre = mover el cursor, arrastrar un rombo = mover la clave
Cada cambio de pose crea o actualiza la clave del instante actual. Atajos: I insertar clave · X borrar · Espacio reproducir ·
, y . fotograma anterior / siguiente · Ctrl+Mayús+C / V copiar y pegar pose."""
import json
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QPainter, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QPushButton, QSlider,
    QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from app.gui.theme import COLORS
from app.shape.rig.editor import Take, mirror_map, mirror_pose
from app.shape.rig.skeleton import Skeleton
from app.shape.storage.export import write_clips

FPS = 30
ROT_MAX = 180.0       # grados
POS_MAX = 30.0        # centímetros
NEW_TEXT = "— sin animación —"


def snap(t):
    return round(t * FPS) / FPS


def _button(text, tip, slot, checkable=False):
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    (b.toggled if checkable else b.clicked).connect(slot)
    return b


class _Channel(QWidget):
    """Una fila: nombre del eje, deslizador y valor."""
    changed = Signal()

    def __init__(self, axis, limit, step, unit, color):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        tag = QLabel(axis)
        tag.setFixedWidth(16)
        tag.setAlignment(Qt.AlignCenter)
        tag.setStyleSheet(f"background:{color}; color:#fff; border-radius:3px; font-weight:600;")
        row.addWidget(tag)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(-limit * 10), int(limit * 10))
        self.slider.setFocusPolicy(Qt.NoFocus)
        row.addWidget(self.slider, 1)
        self.spin = QDoubleSpinBox()
        self.spin.setRange(-limit, limit)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(1)
        self.spin.setSuffix(unit)
        self.spin.setFixedWidth(92)
        self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
        row.addWidget(self.spin)
        self.slider.valueChanged.connect(lambda v: self._set(v / 10.0, True))
        self.spin.valueChanged.connect(lambda v: self._set(v, True))

    def _set(self, v, emit):
        with QSignalBlocker(self.slider), QSignalBlocker(self.spin):
            self.slider.setValue(int(round(v * 10)))
            self.spin.setValue(v)
        if emit:
            self.changed.emit()

    def set_value(self, v):
        self._set(float(v), False)

    def value(self):
        return self.spin.value()


class Timeline(QWidget):
    """Regla con el cursor (línea roja) y las claves (rombos)."""
    scrubbed = Signal(float)
    key_moved = Signal(float, float)

    PAD = 14

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(54)
        self.setMouseTracking(True)
        self.seconds, self.t, self.keys = 1.0, 0.0, []
        self._drag = None          # (tiempo original de la clave, tiempo actual) mientras se arrastra un rombo
        self._scrub = False

    def set_state(self, seconds, t, keys):
        self.seconds, self.t, self.keys = seconds, t, list(keys)
        self.update()

    def _x(self, t):
        return self.PAD + (self.width() - 2 * self.PAD) * t / self.seconds

    def _t(self, x):
        return snap(min(max((x - self.PAD) / max(1, self.width() - 2 * self.PAD) * self.seconds, 0.0), self.seconds))

    def _key_at(self, x):
        for k in self.keys:
            if abs(self._x(k) - x) <= 7:
                return k
        return None

    def mousePressEvent(self, e):
        k = self._key_at(e.position().x())
        if k is not None:
            self._drag = (k, k)
            self.scrubbed.emit(k)
        else:
            self._scrub = True
            self.scrubbed.emit(self._t(e.position().x()))

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self._drag = (self._drag[0], self._t(e.position().x()))
            self.update()
        elif self._scrub:
            self.scrubbed.emit(self._t(e.position().x()))

    def mouseReleaseEvent(self, _):
        if self._drag is not None and abs(self._drag[0] - self._drag[1]) > 1e-4:
            self.key_moved.emit(*self._drag)
        self._drag, self._scrub = None, False

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["elevated"]))
        mid = h - 18
        p.setPen(QPen(QColor(COLORS["border"]), 1))
        step = 0.1 if self.seconds <= 3 else 0.5 if self.seconds <= 12 else 1.0
        n = int(round(self.seconds / step))
        font = QFont(p.font())
        font.setPointSizeF(8)
        p.setFont(font)
        for i in range(n + 1):
            t = i * step
            x = self._x(t)
            major = abs(t - round(t * 2) / 2) < 1e-6 if step < 0.5 else True
            p.drawLine(QPointF(x, 6 if major else 12), QPointF(x, 20))
            if major:
                p.setPen(QColor(COLORS["muted"]))
                p.drawText(QRectF(x - 20, 20, 40, 14), Qt.AlignCenter, f"{t:g}s")
                p.setPen(QPen(QColor(COLORS["border"]), 1))
        p.drawLine(QPointF(self.PAD, mid - 10), QPointF(w - self.PAD, mid - 10))
        for k in self.keys:
            shown = self._drag[1] if self._drag and abs(self._drag[0] - k) < 1e-6 else k
            x, y, r = self._x(shown), mid - 10, 6.5
            poly = QPolygonF([QPointF(x, y - r), QPointF(x + r, y), QPointF(x, y + r), QPointF(x - r, y)])
            active = abs(k - self.t) < 1e-3
            p.setBrush(QBrush(QColor(255, 196, 0) if active else QColor(COLORS["accent"])))
            p.setPen(QPen(QColor(20, 20, 30), 1))
            p.drawPolygon(poly)
        x = self._x(self.t)
        p.setPen(QPen(QColor(235, 64, 52), 2))
        p.drawLine(QPointF(x, 2), QPointF(x, h - 2))
        p.setBrush(QColor(235, 64, 52))
        p.drawPolygon(QPolygonF([QPointF(x - 5, 2), QPointF(x + 5, 2), QPointF(x, 10)]))


class PoseEditor(QWidget):
    pose_changed = Signal(object, object)    # rot (n,3) grados, pos (n,3) m: lo que muestra el visor
    bone_selected = Signal(int)
    clip_saved = Signal(str)
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.sk, self.root, self.takes = None, None, {}
        self.take, self.name = None, None
        self.rot = self.pos = None
        self.t, self.bone, self.dirty = 0.0, 0, False
        self.mirror, self.copied = None, None
        self._play_last = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setObjectName("PoseEditor")
        self.setStyleSheet(f"#PoseEditor {{ background: {COLORS['surface']}; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(8)

        # ---- 1. animación
        head = QHBoxLayout()
        head.addWidget(QLabel("Animación"))
        self.clips = QComboBox()
        self.clips.setMinimumWidth(180)
        self.clips.activated.connect(self._pick_clip)
        head.addWidget(self.clips)
        head.addWidget(_button("Nueva", "Empieza una animación vacía", lambda: self._new(True)))
        self.save_btn = _button("Guardar", "Guarda la animación en la carpeta del proyecto", self._save)
        head.addWidget(self.save_btn)
        self.status = QLabel("", objectName="Muted")
        head.addWidget(self.status, 1)
        head.addWidget(_button("Cerrar editor", "Vuelve a la vista normal", lambda: self.close_editor()))
        lay.addLayout(head)

        # ---- 2. huesos | transformación
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)
        ll.addWidget(self._title("Huesos"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setMinimumHeight(150)
        self.tree.currentItemChanged.connect(self._tree_changed)
        ll.addWidget(self.tree, 1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        self.bone_title = self._title("Hueso")
        rl.addWidget(self.bone_title)
        grid = QGridLayout()
        grid.setVerticalSpacing(4)
        colors = ("#d9534f", "#5cb85c", "#4a90e2")
        self.rch = [_Channel(a, ROT_MAX, 1.0, "°", c) for a, c in zip("XYZ", colors)]
        self.pch = [_Channel(a, POS_MAX, 0.5, " cm", c) for a, c in zip("XYZ", colors)]
        grid.addWidget(QLabel("Giro"), 0, 0)
        grid.addWidget(QLabel("Posición"), 0, 1)
        for i in range(3):
            self.rch[i].changed.connect(self._edited)
            self.pch[i].changed.connect(self._edited)
            grid.addWidget(self.rch[i], i + 1, 0)
            grid.addWidget(self.pch[i], i + 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        rl.addLayout(grid)
        tools = QHBoxLayout()
        tools.addWidget(_button("Reiniciar hueso", "Deja este hueso en su posición de reposo", self._reset_bone))
        tools.addWidget(_button("Reiniciar pose", "Deja todos los huesos en reposo en este instante", self._reset_pose))
        tools.addWidget(_button("Copiar pose", "Ctrl+Mayús+C", self._copy))
        tools.addWidget(_button("Pegar pose", "Ctrl+Mayús+V: la pega en el instante actual", self._paste))
        tools.addWidget(_button("Pegar espejo", "Pega la pose copiada intercambiando izquierda y derecha", lambda: self._paste(True)))
        tools.addStretch()
        rl.addLayout(tools)
        hint = QLabel("Clic en una articulación del visor para elegir el hueso. Mayús + arrastrar la gira; con Ctrl, eje Z.", objectName="Muted")
        hint.setWordWrap(True)
        rl.addWidget(hint)
        rl.addStretch()
        split.addWidget(right)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        lay.addWidget(split, 1)

        # ---- 3. reproducción y línea de tiempo
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(_button("⏮", "Ir al inicio", lambda: self._goto(0.0)))
        bar.addWidget(_button("◀", "Clave anterior", lambda: self._jump(-1)))
        self.play_btn = _button("▶", "Reproducir / parar (Espacio)", self._play, checkable=True)
        bar.addWidget(self.play_btn)
        bar.addWidget(_button("▶|", "Clave siguiente", lambda: self._jump(1)))
        bar.addWidget(_button("⏭", "Ir al final", lambda: self._goto(self.take.seconds)))
        self.time_label = QLabel("0.00 s")
        self.time_label.setMinimumWidth(80)
        bar.addWidget(self.time_label)
        bar.addWidget(_button("◆ Clave", "Inserta o actualiza la clave en este instante (I)", self._insert))
        bar.addWidget(_button("Borrar clave", "Borra la clave de este instante (X)", self._delete))
        bar.addStretch()
        bar.addWidget(QLabel("Duración"))
        self.dur = QDoubleSpinBox()
        self.dur.setRange(0.1, 60.0)
        self.dur.setSingleStep(0.1)
        self.dur.setSuffix(" s")
        self.dur.valueChanged.connect(self._duration)
        bar.addWidget(self.dur)
        self.loop = QCheckBox("Bucle")
        self.loop.setToolTip("La animación vuelve a empezar sola y la última clave enlaza con la primera")
        self.loop.toggled.connect(self._loop)
        bar.addWidget(self.loop)
        self.mode = QComboBox()
        self.mode.addItems(["Curva suave", "Lineal"])
        self.mode.setToolTip("Cómo se pasa de una clave a la siguiente")
        self.mode.currentIndexChanged.connect(self._interp)
        bar.addWidget(self.mode)
        lay.addLayout(bar)
        self.timeline = Timeline()
        self.timeline.scrubbed.connect(self._goto)
        self.timeline.key_moved.connect(self._key_moved)
        lay.addWidget(self.timeline)

        for keys, slot in (("I", self._insert), ("X", self._delete), ("Space", lambda: self.play_btn.toggle()),
                           (",", lambda: self._goto(self.t - 1 / FPS)), (".", lambda: self._goto(self.t + 1 / FPS)),
                           ("Ctrl+Shift+C", self._copy), ("Ctrl+Shift+V", self._paste)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

    @staticmethod
    def _title(text):
        label = QLabel(text)
        label.setStyleSheet("font-weight:600;")
        return label

    # ---------------------------------------------------------------- objetivo
    def set_target(self, skeleton, root):
        """Esqueleto que se edita (None si el objeto no tiene) y carpeta del proyecto donde se guardan las animaciones."""
        self.play_btn.setChecked(False)
        self.sk, self.root, self.takes = skeleton, root, {}
        if skeleton is None:
            return
        n = len(skeleton)
        self.mirror = mirror_map(skeleton.rest)
        self._load_saved()
        self._build_tree()
        self._fill_clips()
        self._start(Take(n, 1.0, True), None)

    def _start(self, take, name):
        """Empieza a editar 'take' (nombre 'name' o None si aún no tiene)."""
        self.take, self.name, self.dirty = take, name, False
        if not take.keys:
            take.set_key(0.0, *Take.blank(len(self.sk)))
        with QSignalBlocker(self.dur), QSignalBlocker(self.loop), QSignalBlocker(self.mode):
            self.dur.setValue(take.seconds)
            self.loop.setChecked(take.loop)
            self.mode.setCurrentIndex(0 if take.smooth else 1)
        self.t, self.bone = 0.0, max(self.bone, 0)
        self.rot, self.pos = take.sample(0.0)
        self._select_in_tree(self.bone)
        self._sync_channels()
        self._refresh()

    def _build_tree(self):
        sk = self.sk
        span = max(float(np.ptp(sk.rest, axis=0).max()), 1e-9)
        centre = float(sk.rest[0, 0])
        self.items = []
        with QSignalBlocker(self.tree):
            self.tree.clear()
            for i, nm in enumerate(sk.names):
                x, y = sk.rest[i, 0] - centre, sk.rest[i, 1]
                side = "der" if x < -0.04 * span else "izq" if x > 0.04 * span else "centro"
                level = "alto" if y > sk.rest[:, 1].min() + 0.66 * np.ptp(sk.rest[:, 1]) else "bajo" if y < sk.rest[:, 1].min() + 0.33 * np.ptp(sk.rest[:, 1]) else "medio"
                item = QTreeWidgetItem([f"{nm}   ·   {side}, {level}"])
                item.setData(0, Qt.UserRole, i)
                parent = sk.parents[i]
                (self.tree.invisibleRootItem() if parent < 0 else self.items[parent]).addChild(item)
                self.items.append(item)
            self.tree.expandAll()

    def _select_in_tree(self, i):
        with QSignalBlocker(self.tree):
            self.tree.setCurrentItem(self.items[i])

    def _fill_clips(self):
        with QSignalBlocker(self.clips):
            self.clips.clear()
            self.clips.addItem(NEW_TEXT)
            self.clips.addItems(list(self.sk.clips))
            self.clips.setCurrentText(self.name if self.name in self.sk.clips else NEW_TEXT)

    @staticmethod
    def _take_to_dict(take):
        return {"formato": "janus.poses/1", "segundos": take.seconds, "bucle": take.loop, "suave": take.smooth,
                "claves": {f"{t:.4f}": {"rot": np.round(r, 4).tolist(), "pos": np.round(p, 5).tolist()} for t, (r, p) in take.keys.items()}}

    @staticmethod
    def _take_from_dict(d, n):
        take = Take(n, d["segundos"], d.get("bucle", True), d.get("suave", True))
        for t, k in d["claves"].items():
            rot, pos = np.array(k["rot"], np.float64), np.array(k["pos"], np.float64)
            if rot.shape == (n, 3) and pos.shape == (n, 3):
                take.set_key(float(t), rot, pos)
        return take

    def _load_saved(self):
        """Animaciones editadas y guardadas antes en la carpeta del proyecto (<nombre>.poses.json)."""
        folder = Path(self.root) / "shape" if self.root else None
        if folder is None or not folder.is_dir():
            return
        for f in sorted(folder.glob("*.poses.json")):
            try:
                take = self._take_from_dict(json.loads(f.read_text(encoding="utf-8")), len(self.sk))
            except (OSError, ValueError, KeyError):
                continue
            if take.keys:
                name = f.name[: -len(".poses.json")]
                self.takes[name] = take
                self.sk.clips[name] = take.to_clip()

    def open_editor(self):
        if self.sk is not None:
            self.show()
            self.pose_changed.emit(self.rot.copy(), self.pos.copy())
            self.bone_selected.emit(self.bone)
            self.setFocus()

    def close_editor(self):
        self.play_btn.setChecked(False)
        self.hide()
        self.closed.emit()

    # ---------------------------------------------------------------- animaciones
    def _pick_clip(self, _):
        name = self.clips.currentText()
        n = len(self.sk)
        if name == NEW_TEXT:
            self._new(ask=False)
        elif name in self.takes:
            self._start(self._take_from_dict(self._take_to_dict(self.takes[name]), n), name)
        else:
            self._start(Take.from_clip(self.sk.clips[name], n), name)

    def _new(self, ask=True):
        name = None
        if ask:
            name, ok = QInputDialog.getText(self, "Nueva animación", "Nombre de la animación:")
            name = "".join(c for c in name.strip() if c.isalnum() or c in "-_ ").strip().replace(" ", "_") if ok else ""
            if not name:
                return
        self.name = name
        self._start(Take(len(self.sk), 1.0, True), name)
        self.dirty = bool(name)
        if name:
            self.status.setText(f"Animación «{name}» nueva: coloca poses y pulsa Guardar.")
        self._fill_clips()

    def _save(self):
        if self.take is None:
            return
        name = self.name
        if not name:
            name, ok = QInputDialog.getText(self, "Guardar animación", "Nombre de la animación:")
            name = "".join(c for c in name.strip() if c.isalnum() or c in "-_ ").strip().replace(" ", "_") if ok else ""
            if not name:
                return
            self.name = name
        clip = self.take.to_clip()
        self.sk.clips[name] = clip
        self.takes[name] = self._take_from_dict(self._take_to_dict(self.take), len(self.sk))
        where = ""
        if self.root:
            try:
                folder = Path(self.root) / "shape"
                folder.mkdir(parents=True, exist_ok=True)
                one = Skeleton(self.sk.names, self.sk.parents, self.sk.rest, clips={name: clip})
                write_clips(folder, one, Path(self.root).name)          # formato del juego (janus.animacion/1)
                (folder / f"{name}.poses.json").write_text(json.dumps(self._take_to_dict(self.take), separators=(",", ":")), encoding="utf-8")
                where = f" en {folder}"
            except OSError as exc:
                where = f" (no se pudo escribir el archivo: {exc})"
        self.dirty = False
        self._fill_clips()
        self.status.setText(f"«{name}» guardada{where}.")
        self.clip_saved.emit(name)

    def _mark_dirty(self):
        self.dirty = True
        self.status.setText("● cambios sin guardar")

    # ---------------------------------------------------------------- huesos y pose
    def _tree_changed(self, item, _):
        if item is not None:
            self.select_bone(item.data(0, Qt.UserRole))

    def select_bone(self, i):
        self.bone = max(0, min(int(i), len(self.sk) - 1))
        self._select_in_tree(self.bone)
        self._sync_channels()
        self.bone_selected.emit(self.bone)

    def _sync_channels(self):
        for i in range(3):
            self.rch[i].set_value(self.rot[self.bone, i])
            self.pch[i].set_value(self.pos[self.bone, i] * 100.0)
        p = self.sk.parents[self.bone]
        self.bone_title.setText(f"{self.sk.names[self.bone]}" + (f"  (hijo de {self.sk.names[p]})" if p >= 0 else "  (raíz)"))

    def _commit(self):
        """La pose actual pasa a ser la clave del instante actual."""
        self.take.set_key(snap(self.t), self.rot, self.pos)
        self._mark_dirty()
        self._refresh()

    def _edited(self):
        b = self.bone
        self.rot[b] = [c.value() for c in self.rch]
        self.pos[b] = [c.value() / 100.0 for c in self.pch]
        self._commit()

    def drag_bone(self, dx, dy, ctrl):
        """Mayús + arrastrar en el visor: gira el hueso elegido."""
        if self.sk is None or not self.isVisible():
            return
        b = self.bone
        if ctrl:
            self.rot[b, 2] += dx * 0.5
        else:
            self.rot[b, 1] += dx * 0.5
            self.rot[b, 0] += dy * 0.5
        self.rot[b] = np.clip(self.rot[b], -ROT_MAX, ROT_MAX)
        self._sync_channels()
        self._commit()

    def _reset_bone(self):
        self.rot[self.bone] = 0
        self.pos[self.bone] = 0
        self._sync_channels()
        self._commit()

    def _reset_pose(self):
        self.rot[:] = 0
        self.pos[:] = 0
        self._sync_channels()
        self._commit()

    def _copy(self):
        self.copied = (self.rot.copy(), self.pos.copy())
        self.status.setText("Pose copiada.")

    def _paste(self, mirrored=False):
        if self.copied is None:
            self.status.setText("Primero copia una pose.")
            return
        rot, pos = mirror_pose(*self.copied, self.mirror) if mirrored is True else self.copied
        self.rot, self.pos = rot.copy(), pos.copy()
        self._sync_channels()
        self._commit()

    # ---------------------------------------------------------------- línea de tiempo
    def _refresh(self):
        self.time_label.setText(f"{self.t:.2f} s  ·  f{int(round(self.t * FPS))}")
        self.timeline.set_state(self.take.seconds, self.t, self.take.times())
        for i, item in enumerate(self.items):
            used = bool(np.any(np.abs(self.rot[i]) > 1e-6) or np.any(np.abs(self.pos[i]) > 1e-7))
            f = item.font(0)
            f.setBold(used)
            item.setFont(0, f)
        self.pose_changed.emit(self.rot.copy(), self.pos.copy())

    def _goto(self, t):
        if self.take is None:
            return
        self.t = min(max(float(t), 0.0), self.take.seconds)
        self.rot, self.pos = self.take.sample(self.t)
        self._sync_channels()
        self._refresh()

    def _jump(self, direction):
        k = self.take.step(self.t, direction)
        ts = self.take.times()
        if k is None and ts:
            k = ts[0 if direction > 0 else -1]
        if k is not None:
            self._goto(k)

    def _insert(self):
        self._commit()

    def _delete(self):
        if len(self.take.keys) > 1 and self.take.delete_key(self.t):
            self._mark_dirty()
            self._refresh()

    def _key_moved(self, old, new):
        if self.take.move_key(old, new) is not None:
            self._mark_dirty()
        self._goto(new)

    def _duration(self, v):
        self.take.set_seconds(v)
        self._mark_dirty()
        self._goto(min(self.t, v))

    def _loop(self, on):
        self.take.loop = on
        self._mark_dirty()
        self._goto(self.t)

    def _interp(self, i):
        self.take.smooth = i == 0
        self._mark_dirty()
        self._goto(self.t)

    def _play(self, on):
        if on and self.take is not None:
            self._play_last = time.perf_counter()
            self._timer.start()
            self.play_btn.setText("■")
        else:
            self._timer.stop()
            self.play_btn.setText("▶")

    def _tick(self):
        now = time.perf_counter()
        dt, self._play_last = min(0.1, now - self._play_last), now
        t = self.t + dt
        if t >= self.take.seconds:
            if self.take.loop:
                t -= self.take.seconds
            else:
                t = self.take.seconds
                self.play_btn.setChecked(False)
        self._goto(t)
