"""Editor de poses y animaciones del esqueleto (al estilo de un editor 3D): eliges un hueso (clic en su articulación o en la
lista), lo giras o lo desplazas, guardas la pose como clave en la línea de tiempo y se genera la animación."""
import json
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider,
    QVBoxLayout, QWidget,
)

from app.shape.rig.editor import Take
from app.shape.rig.skeleton import Skeleton
from app.shape.storage.export import write_clips

ROT_MAX = 180.0       # grados
POS_MAX = 30.0        # centímetros
AXES = "XYZ"
NEW = "(nueva)"


class _Channel(QWidget):
    """Deslizador + cuadro numérico sincronizados."""
    changed = Signal(float)

    def __init__(self, text, limit, step, unit):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(text))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(-limit * 10), int(limit * 10))
        self.spin = QDoubleSpinBox()
        self.spin.setRange(-limit, limit)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(1)
        self.spin.setSuffix(unit)
        row.addWidget(self.slider, 1)
        row.addWidget(self.spin)
        self.slider.valueChanged.connect(lambda v: self._set(v / 10.0, True))
        self.spin.valueChanged.connect(lambda v: self._set(v, True))

    def _set(self, v, emit):
        with QSignalBlocker(self.slider), QSignalBlocker(self.spin):
            self.slider.setValue(int(round(v * 10)))
            self.spin.setValue(v)
        if emit:
            self.changed.emit(v)

    def set_value(self, v):
        self._set(float(v), False)

    def value(self):
        return self.spin.value()


class PoseEditor(QWidget):
    pose_changed = Signal(object, object)    # rot (n,3) grados, pos (n,3) m: lo que debe mostrar el visor
    bone_selected = Signal(int)
    clip_saved = Signal(str)
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.sk, self.root = None, None
        self.take = None
        self.rot = self.pos = None
        self.t = 0.0
        self.bone = 0
        self._play_last = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(QLabel("Animación"))
        self.clips = QComboBox()
        top.addWidget(self.clips, 1)
        load = QPushButton("Cargar")
        load.clicked.connect(self._load)
        top.addWidget(load)
        imp = QPushButton("Importar…")
        imp.clicked.connect(self._import)
        top.addWidget(imp)
        close = QPushButton("Cerrar editor")
        close.clicked.connect(self.close_editor)
        top.addWidget(close)
        lay.addLayout(top)

        bone_row = QHBoxLayout()
        bone_row.addWidget(QLabel("Hueso"))
        self.bones = QComboBox()
        self.bones.currentIndexChanged.connect(self._bone_from_list)
        bone_row.addWidget(self.bones, 1)
        reset_b = QPushButton("Reiniciar hueso")
        reset_b.clicked.connect(self._reset_bone)
        bone_row.addWidget(reset_b)
        reset_p = QPushButton("Reiniciar pose")
        reset_p.clicked.connect(self._reset_pose)
        bone_row.addWidget(reset_p)
        lay.addLayout(bone_row)

        grid = QGridLayout()
        self.rch = [_Channel(f"Giro {a}", ROT_MAX, 1.0, "°") for a in AXES]
        self.pch = [_Channel(f"Mover {a}", POS_MAX, 0.5, " cm") for a in AXES]
        for i, c in enumerate(self.rch):
            c.changed.connect(self._edited)
            grid.addWidget(c, i, 0)
        for i, c in enumerate(self.pch):
            c.changed.connect(self._edited)
            grid.addWidget(c, i, 1)
        lay.addLayout(grid)
        hint = QLabel("Clic en una articulación para elegirla · Mayús + arrastrar la gira (Ctrl: eje Z)", objectName="Muted")
        lay.addWidget(hint)

        tl = QHBoxLayout()
        self.play_btn = QPushButton("▶ Reproducir")
        self.play_btn.setCheckable(True)
        self.play_btn.toggled.connect(self._play)
        tl.addWidget(self.play_btn)
        prev = QPushButton("◀ Clave")
        prev.clicked.connect(lambda: self._jump(-1))
        tl.addWidget(prev)
        nxt = QPushButton("Clave ▶")
        nxt.clicked.connect(lambda: self._jump(1))
        tl.addWidget(nxt)
        self.time = QSlider(Qt.Horizontal)
        self.time.setRange(0, 1000)
        self.time.valueChanged.connect(self._scrub)
        tl.addWidget(self.time, 1)
        self.time_label = QLabel("0.00 s")
        tl.addWidget(self.time_label)
        lay.addLayout(tl)

        opts = QHBoxLayout()
        opts.addWidget(QLabel("Duración"))
        self.dur = QDoubleSpinBox()
        self.dur.setRange(0.1, 60.0)
        self.dur.setSingleStep(0.1)
        self.dur.setSuffix(" s")
        self.dur.valueChanged.connect(self._duration)
        opts.addWidget(self.dur)
        self.loop = QCheckBox("Bucle")
        self.loop.toggled.connect(self._loop)
        opts.addWidget(self.loop)
        self.smooth = QCheckBox("Suave")
        self.smooth.toggled.connect(self._smooth)
        opts.addWidget(self.smooth)
        self.auto = QCheckBox("Clave automática")
        self.auto.setChecked(True)
        opts.addWidget(self.auto)
        add = QPushButton("Insertar clave")
        add.clicked.connect(self._insert)
        opts.addWidget(add)
        rem = QPushButton("Borrar clave")
        rem.clicked.connect(self._delete)
        opts.addWidget(rem)
        opts.addStretch()
        lay.addLayout(opts)

        self.keys_label = QLabel("", objectName="Muted")
        self.keys_label.setWordWrap(True)
        lay.addWidget(self.keys_label)

        save = QHBoxLayout()
        save.addWidget(QLabel("Nombre"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("p. ej. caminar")
        save.addWidget(self.name, 1)
        sbtn = QPushButton("Guardar animación")
        sbtn.clicked.connect(self._save)
        save.addWidget(sbtn)
        lay.addLayout(save)
        self.msg = QLabel("", objectName="Muted")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)

    # ---------------------------------------------------------------- objetivo
    def set_target(self, skeleton, root):
        """Esqueleto que se edita (None si el objeto no tiene) y carpeta del proyecto donde se guardan las animaciones."""
        self._play(False)
        self.play_btn.setChecked(False)
        self.sk, self.root, self.takes = skeleton, root, {}
        if skeleton is None:
            return
        self._load_saved()
        n = len(skeleton)
        self.take = Take(n, 1.0, True)
        self.rot, self.pos = Take.blank(n)
        self.take.set_key(0.0, self.rot, self.pos)
        self.t, self.bone = 0.0, 0
        with QSignalBlocker(self.bones):
            self.bones.clear()
            self.bones.addItems([f"{i}: {nm}" for i, nm in enumerate(skeleton.names)])
        self._fill_clips()
        self._sync_options()
        self._sync_channels()
        self._refresh()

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
        self.takes = {}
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

    def _fill_clips(self):
        self.clips.clear()
        self.clips.addItems([NEW] + list(self.sk.clips))

    def _sync_options(self):
        for w, v in ((self.dur, self.take.seconds), (self.loop, self.take.loop), (self.smooth, self.take.smooth)):
            with QSignalBlocker(w):
                w.setValue(v) if w is self.dur else w.setChecked(v)

    def open_editor(self):
        if self.sk is not None:
            self.show()
            self.pose_changed.emit(self.rot.copy(), self.pos.copy())
            self.bone_selected.emit(self.bone)

    def close_editor(self):
        self._play(False)
        self.play_btn.setChecked(False)
        self.hide()
        self.closed.emit()

    # ---------------------------------------------------------------- pose actual
    def _sync_channels(self):
        for i in range(3):
            self.rch[i].set_value(self.rot[self.bone, i])
            self.pch[i].set_value(self.pos[self.bone, i] * 100.0)

    def _refresh(self):
        at = self.take.nearest(self.t)
        ks = ", ".join(f"{k:.2f}" for k in self.take.times())
        self.keys_label.setText(f"Claves (s): {ks or 'ninguna'}" + ("   · aquí hay una clave" if at is not None else ""))
        self.time_label.setText(f"{self.t:.2f} s")
        with QSignalBlocker(self.time):
            self.time.setValue(int(round(1000 * self.t / self.take.seconds)))
        self.pose_changed.emit(self.rot.copy(), self.pos.copy())

    def select_bone(self, i):
        self.bone = max(0, min(int(i), len(self.sk) - 1))
        with QSignalBlocker(self.bones):
            self.bones.setCurrentIndex(self.bone)
        self._sync_channels()
        self.bone_selected.emit(self.bone)

    def _bone_from_list(self, i):
        if i >= 0 and self.sk is not None:
            self.select_bone(i)

    def _edited(self, _=None):
        b = self.bone
        self.rot[b] = [c.value() for c in self.rch]
        self.pos[b] = [c.value() / 100.0 for c in self.pch]
        if self.auto.isChecked():
            self.take.set_key(self.t, self.rot, self.pos)
        self._refresh()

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
        if self.auto.isChecked():
            self.take.set_key(self.t, self.rot, self.pos)
        self._refresh()

    def _reset_bone(self):
        self.rot[self.bone] = 0
        self.pos[self.bone] = 0
        self._sync_channels()
        self._edited()

    def _reset_pose(self):
        self.rot[:] = 0
        self.pos[:] = 0
        self._sync_channels()
        if self.auto.isChecked():
            self.take.set_key(self.t, self.rot, self.pos)
        self._refresh()

    # ---------------------------------------------------------------- línea de tiempo
    def _goto(self, t):
        self.t = min(max(t, 0.0), self.take.seconds)
        self.rot, self.pos = self.take.sample(self.t)
        self._sync_channels()
        self._refresh()

    def _scrub(self, v):
        if self.take is not None:
            self._goto(self.take.seconds * v / 1000.0)

    def _jump(self, direction):
        k = self.take.step(self.t, direction)
        if k is None and self.take.times():
            k = self.take.times()[0 if direction > 0 else -1]
        if k is not None:
            self._goto(k)

    def _insert(self):
        self.take.set_key(self.t, self.rot, self.pos)
        self._refresh()

    def _delete(self):
        self.take.delete_key(self.t)
        self._refresh()

    def _duration(self, v):
        self.take.set_seconds(v)
        self._goto(min(self.t, v))

    def _loop(self, on):
        self.take.loop = on
        self._goto(self.t)

    def _smooth(self, on):
        self.take.smooth = on
        self._goto(self.t)

    def _play(self, on):
        if on and self.take is not None:
            self._play_last = time.perf_counter()
            self._timer.start()
            self.play_btn.setText("■ Parar")
        else:
            self._timer.stop()
            self.play_btn.setText("▶ Reproducir")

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

    # ---------------------------------------------------------------- guardar / cargar
    def _load(self):
        name = self.clips.currentText()
        n = len(self.sk)
        if name in ("", NEW):
            self.take = Take(n, 1.0, True)
        elif name in self.takes:
            self.take = self._take_from_dict(self._take_to_dict(self.takes[name]), n)      # copia: no toca la guardada hasta que se guarde
        else:
            self.take = Take.from_clip(self.sk.clips[name], n)
        if name not in ("", NEW):
            self.name.setText(name)
        if not self.take.keys:
            self.take.set_key(0.0, *Take.blank(n))
        self._sync_options()
        self._goto(0.0)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importar animación", str(self.root or ""), "Poses (*.poses.json)")
        if not path:
            return
        try:
            take = self._take_from_dict(json.loads(Path(path).read_text(encoding="utf-8")), len(self.sk))
        except Exception as exc:
            self.msg.setText(f"No se pudo importar: {exc}")
            return
        key = Path(path).name.replace(".poses.json", "").replace(".json", "")
        self.takes[key] = take
        self.sk.clips[key] = take.to_clip()
        self._fill_clips()
        self.clips.setCurrentText(key)
        self._load()

    def _save(self):
        name = "".join(c for c in self.name.text().strip() if c.isalnum() or c in "-_ ").strip().replace(" ", "_")
        if not name:
            self.msg.setText("Escribe un nombre para la animación.")
            return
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
                (folder / f"{name}.poses.json").write_text(json.dumps(self._take_to_dict(self.take), separators=(",", ":")), encoding="utf-8")   # claves editables
                where = f" en {folder / (name + '.anim.json')}"
            except OSError as exc:
                where = f" (no se pudo escribir el archivo: {exc})"
        self._fill_clips()
        self.clips.setCurrentText(name)
        self.msg.setText(f"Animación «{name}» guardada{where}.")
        self.clip_saved.emit(name)
