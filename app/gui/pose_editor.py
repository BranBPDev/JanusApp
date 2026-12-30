"""Editor de poses y animaciones del esqueleto, al estilo de un editor 3D.

Se posa en el visor: clic en un hueso para elegirlo y arrastrar uno de sus tres aros de colores (X rojo, Y verde, Z azul) para girarlo; la raíz
tiene además flechas para mover todo el modelo. Debajo hay una barra de tiempo con las claves:
cada cambio de pose crea o actualiza la clave del instante actual. Atajos (con el visor enfocado): I clave · X borrar clave · Espacio reproducir ·
, y . fotograma · R reiniciar hueso · Ctrl+C / Ctrl+V copiar y pegar pose · Ctrl+Mayús+V pegar espejada."""
import json
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QPushButton, QVBoxLayout, QWidget

from app.gui.theme import COLORS
from app.shape.rig import posing
from app.shape.rig.editor import Take, mirror_map, mirror_pose
from app.shape.rig.skeleton import Skeleton
from app.shape.storage.export import write_clips

FPS = 30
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
        self.mirror, self.copied, self.grabbed = None, None, None
        self._play_last = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.clips = QComboBox()
        self.clips.setMinimumWidth(170)
        self.clips.setToolTip("Animación que se edita")
        self.clips.activated.connect(self._pick_clip)
        top.addWidget(self.clips)
        top.addWidget(_button("Nueva", "Empieza una animación vacía", lambda: self._new(True)))
        top.addWidget(_button("Guardar", "Guarda la animación en la carpeta del proyecto", self._save))
        top.addWidget(_button("Reiniciar hueso", "Deja el hueso elegido en reposo (R)", self._reset_bone))
        top.addWidget(_button("Reiniciar todo", "Deja todos los huesos en reposo en este instante", self._reset_pose))
        self.status = QLabel("", objectName="Muted")
        top.addWidget(self.status, 1)
        top.addWidget(_button("Cerrar", "Vuelve a la vista normal", lambda: self.close_editor()))
        lay.addLayout(top)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(_button("⏮", "Ir al inicio", lambda: self._goto(0.0)))
        bar.addWidget(_button("◀", "Clave anterior", lambda: self._jump(-1)))
        self.play_btn = _button("▶", "Reproducir / parar (Espacio)", self._play, checkable=True)
        bar.addWidget(self.play_btn)
        bar.addWidget(_button("▶|", "Clave siguiente", lambda: self._jump(1)))
        bar.addWidget(_button("⏭", "Ir al final", lambda: self._goto(self.take.seconds)))
        self.time_label = QLabel("0.00 s")
        self.time_label.setMinimumWidth(110)
        bar.addWidget(self.time_label)
        bar.addWidget(_button("◆ Clave", "Inserta o actualiza la clave de este instante (I)", self._commit))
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
        lay.addLayout(bar)

        self.timeline = Timeline()
        self.timeline.scrubbed.connect(self._goto)
        self.timeline.key_moved.connect(self._key_moved)
        lay.addWidget(self.timeline)

    # ---------------------------------------------------------------- objetivo
    def set_target(self, skeleton, root):
        """Esqueleto que se edita (None si el objeto no tiene) y carpeta del proyecto donde se guardan las animaciones."""
        self.play_btn.setChecked(False)
        self.sk, self.root, self.takes = skeleton, root, {}
        if skeleton is None:
            return
        self.mirror = mirror_map(skeleton.rest)
        self._load_saved()
        self._fill_clips()
        self._start(Take(len(skeleton), 1.0, True), None)

    def _start(self, take, name):
        """Empieza a editar 'take' (nombre 'name' o None si aún no tiene)."""
        self.take, self.name, self.dirty = take, name, False
        if not take.keys:
            take.set_key(0.0, *Take.blank(len(self.sk)))
        with QSignalBlocker(self.dur), QSignalBlocker(self.loop):
            self.dur.setValue(take.seconds)
            self.loop.setChecked(take.loop)
        self.t, self.bone = 0.0, 0
        self.rot, self.pos = take.sample(0.0)
        self._refresh()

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

    def close_editor(self):
        self.play_btn.setChecked(False)
        self.hide()
        self.closed.emit()

    # ---------------------------------------------------------------- animaciones
    def _pick_clip(self, _):
        name = self.clips.currentText()
        if name == NEW_TEXT:
            self._new(False)
        elif name in self.takes:
            self._start(self._take_from_dict(self._take_to_dict(self.takes[name]), len(self.sk)), name)
        else:
            self._start(Take.from_clip(self.sk.clips[name], len(self.sk)), name)

    @staticmethod
    def _clean(name):
        return "".join(c for c in name.strip() if c.isalnum() or c in "-_ ").strip().replace(" ", "_")

    def _ask_name(self, title):
        name, ok = QInputDialog.getText(self, title, "Nombre de la animación:")
        return self._clean(name) if ok else ""

    def _new(self, ask=True):
        name = self._ask_name("Nueva animación") if ask else ""
        if ask and not name:
            return
        self._start(Take(len(self.sk), 1.0, True), name or None)
        self.dirty = bool(name)
        self._fill_clips()
        self.status.setText(f"«{name}»: coloca poses y pulsa Guardar." if name else "")

    def _save(self):
        if self.take is None:
            return
        name = self.name or self._ask_name("Guardar animación")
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

    # ---------------------------------------------------------------- posar con el ratón
    def select_bone(self, i):
        self.bone = int(i)
        self.status.setText(self.sk.names[self.bone])
        self.bone_selected.emit(self.bone)

    def grab(self, kind, axis):
        """El visor agarra un aro de giro ('rot') o una flecha de desplazamiento ('move') del hueso elegido."""
        if self.sk is not None:
            self.grabbed = (kind, axis, self.rot.copy(), self.pos.copy())

    def moved(self, amount):
        """Grados (aro) o metros (flecha) arrastrados desde que se agarró."""
        if self.grabbed is None:
            return
        kind, axis, rot0, pos0 = self.grabbed
        vec = np.eye(3)[axis]
        if kind == "rot":
            self.rot = posing.rotate_world(self.sk, rot0, pos0, self.bone, vec, amount)
            self.pos = pos0.copy()
        else:
            self.rot, self.pos = rot0.copy(), pos0.copy()
            self.pos[0] = pos0[0] + vec * amount
        self._commit()

    def released(self):
        self.grabbed = None

    def on_key(self, key, mods):
        ctrl, shift = bool(mods & Qt.ControlModifier.value), bool(mods & Qt.ShiftModifier.value)
        if key == Qt.Key_I.value:
            self._commit()
        elif key == Qt.Key_X.value:
            self._delete()
        elif key == Qt.Key_Space.value:
            self.play_btn.toggle()
        elif key in (Qt.Key_Comma.value, Qt.Key_Left.value):
            self._goto(self.t - 1 / FPS)
        elif key in (Qt.Key_Period.value, Qt.Key_Right.value):
            self._goto(self.t + 1 / FPS)
        elif key == Qt.Key_R.value:
            self._reset_bone()
        elif key == Qt.Key_C.value and ctrl:
            self.copied = (self.rot.copy(), self.pos.copy())
            self.status.setText("Pose copiada.")
        elif key == Qt.Key_V.value and ctrl and self.copied is not None:
            rot, pos = mirror_pose(*self.copied, self.mirror) if shift else self.copied
            self.rot, self.pos = rot.copy(), pos.copy()
            self._commit()

    def _reset_bone(self):
        self.rot[self.bone] = 0
        self.pos[self.bone] = 0
        self._commit()

    def _reset_pose(self):
        self.rot[:] = 0
        self.pos[:] = 0
        self._commit()

    # ---------------------------------------------------------------- claves y tiempo
    def _commit(self):
        """La pose actual pasa a ser la clave del instante actual."""
        self.take.set_key(snap(self.t), self.rot, self.pos)
        if not self.dirty:
            self.dirty = True
            self.status.setText("● cambios sin guardar")
        self._refresh()

    def _refresh(self):
        self.time_label.setText(f"{self.t:.2f} s  ·  f{int(round(self.t * FPS))}")
        self.timeline.set_state(self.take.seconds, self.t, self.take.times())
        self.pose_changed.emit(self.rot.copy(), self.pos.copy())

    def _goto(self, t):
        if self.take is None:
            return
        self.t = min(max(float(t), 0.0), self.take.seconds)
        self.rot, self.pos = self.take.sample(self.t)
        self._refresh()

    def _jump(self, direction):
        k = self.take.step(self.t, direction)
        ts = self.take.times()
        if k is None and ts:
            k = ts[0 if direction > 0 else -1]
        if k is not None:
            self._goto(k)

    def _delete(self):
        if len(self.take.keys) > 1 and self.take.delete_key(self.t):
            self.dirty = True
            self._refresh()

    def _key_moved(self, old, new):
        self.take.move_key(old, new)
        self.dirty = True
        self._goto(new)

    def _duration(self, v):
        self.take.set_seconds(v)
        self.dirty = True
        self._goto(min(self.t, v))

    def _loop(self, on):
        self.take.loop = on
        self.dirty = True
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
