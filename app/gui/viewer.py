import threading
import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from app.gui.theme import COLORS
from app.shape.render import Scene
from app.shape.rig.skeleton import pose_frames


def to_qimage(rgba):
    """QImage (RGBA premultiplicado) a partir de la matriz que devuelve Scene.render."""
    data = np.ascontiguousarray(rgba)
    return QImage(data.data, data.shape[1], data.shape[0], data.shape[1] * 4, QImage.Format_RGBA8888_Premultiplied).copy()


def draw_bones(p, scene, yaw, pitch, zoom, open_t, width, height, pose=None, selected=-1):
    """Huesos (líneas) y articulaciones (puntos) encima del modelo."""
    lines, points = scene.joint_lines(yaw, pitch, zoom, open_t, width, height, pose)
    p.setPen(QPen(QColor(255, 196, 0), 2.0))
    for a, b in lines:
        p.drawLine(QPointF(*a), QPointF(*b))
    p.setPen(QPen(QColor(20, 20, 30), 1.0))
    p.setBrush(QColor(255, 255, 255))
    for i, (x, y) in enumerate(points):
        if i == selected:
            p.setBrush(QColor(255, 60, 60))
            p.drawEllipse(QPointF(x, y), 7.0, 7.0)
            p.setBrush(QColor(255, 255, 255))
        else:
            p.drawEllipse(QPointF(x, y), 3.5, 3.5)


def draw_wire(p, scene, visible, yaw, pitch, zoom, open_t, width, height, pose=None):
    """Aristas de los triángulos visibles (sin las ocultas)."""
    P, _, _ = scene.screen(yaw, pitch, zoom, open_t, width, height, pose, 1)
    p.setPen(QPen(QColor(10, 12, 20, 200), 0.8))
    for a, b, c in P[visible]:
        p.drawPolygon(QPolygonF([QPointF(*a), QPointF(*b), QPointF(*c)]))


def render_thumbnail(model, max_side: int = 64, yaw: float = 0.5, pitch: float = 0.25, size: int = 192):
    """Miniatura del modelo con fondo transparente, recortada a lo que ocupa el objeto y reducida a 'max_side' px."""
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    img, _ = Scene(model).render(yaw, pitch, 1.0, 0.0, size, size, None, 2)
    p.drawImage(0, 0, to_qimage(img))
    p.end()
    alpha = np.frombuffer(image.constBits(), np.uint8).reshape(size, image.bytesPerLine() // 4, 4)[:, :size, 3]
    ys, xs = np.where(alpha > 8)
    if len(xs):
        image = image.copy(QRect(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)))
    return QPixmap.fromImage(image).scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class _Latest:
    """Hilo que solo ejecuta la última tarea pedida: las que no han empezado cuando llega otra se descartan."""

    def __init__(self, fn):
        self.fn = fn
        self._lock = threading.Lock()
        self._task = None
        self._busy = False

    def submit(self, *args):
        with self._lock:
            self._task = args
            if self._busy:
                return
            self._busy = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self._lock:
                task, self._task = self._task, None
                if task is None:
                    self._busy = False
                    return
            self.fn(*task)


class MeshViewer(QWidget):
    """Visor por software con z-buffer: texturas, apertura de piezas, rotación con ratón y zoom con rueda.
    Dos hilos independientes dibujan siempre la última vista pedida: uno rápido para seguir al ratón (su resolución se ajusta sola
    a lo que tarde el equipo, hasta la completa) y otro que, al parar, la repite con suavizado de bordes y se cancela si te mueves."""

    _done = Signal(object, object)
    bone_picked = Signal(int)                 # modo edición: clic sobre un hueso
    gizmo_grabbed = Signal(str, int)          # aro de giro ('rot') o flecha de desplazamiento ('move') y su eje 0-2 (X, Y, Z)
    gizmo_moved = Signal(float)               # grados (aro) o metros (flecha) desde que se agarró
    gizmo_released = Signal()
    key_pressed = Signal(int, int)            # tecla y modificadores (atajos del editor de poses)
    FRAME = 0.35               # segundos que debe tardar como mucho un fotograma mientras se mueve

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 320)
        self.wireframe = False
        self.open_t = 0.0
        self.animate = False       # movimiento del esqueleto
        self.clip = None           # animación propia del objeto que se reproduce (None = movimiento de prueba genérico)
        self.bones = False         # dibuja los huesos encima
        self._phase = 0.0
        self._t_last = 0.0
        self.edit = None           # pose en edición (rot (n,3) grados, pos (n,3) m) o None
        self._edit_ver = 0
        self.selected = -1
        self._mode = None
        self._press = None
        self._grab = None
        self.setFocusPolicy(Qt.ClickFocus)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(120)
        self._settle.timeout.connect(self._refine)
        self._done.connect(self._ready)
        self._scene = None
        self._last = None
        self._shown = None         # (clave, supermuestreo, imagen) de lo último calculado
        self._fast = _Latest(self._render)
        self._fine = _Latest(self._render)
        self._asked = {}           # hilo -> clave de la última petición
        self._cost = 0.0           # segundos por fotograma a resolución completa (media)
        self._reset_view()

    def _reset_view(self):
        self.yaw, self.pitch, self.zoom = 0.5, 0.25, 1.0

    def _key(self):
        return (self.yaw, self.pitch, self.zoom, self.open_t, self.width(), self.height(), round(self._phase, 4) if self.animate else None, self._edit_ver, id(self._scene))

    def _changed(self):
        self.update()

    def set_model(self, model):
        self._scene = Scene(model) if model is not None else None
        self._shown, self._asked = None, {}
        self._changed()

    def set_open(self, t: float):
        self.open_t = t
        self._changed()

    def set_animate(self, on: bool):
        self.animate = on
        if on:
            self._timer.start()
        else:
            self._timer.stop(); self._t_last = 0.0
        self._changed()

    def set_clip(self, name):
        self.clip, self._phase = name, 0.0
        self._changed()

    def set_bones(self, on: bool):
        self.bones = on
        self.update()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.1, now - self._t_last) if self._t_last else 0.033     # tiempo real: la animación no se ralentiza si el equipo va lento
        self._t_last = now
        self._phase += dt if self.clip else dt * 3.6      # segundos de la animación / fase del movimiento genérico
        self._changed()

    def set_edit_pose(self, rot, pos):
        """Muestra esta pose (editor de poses); None vuelve al modo normal."""
        self.edit = None if rot is None else (rot, pos)
        self._edit_ver += 1
        self._changed()

    def set_selected(self, bone):
        self.selected = bone
        self._edit_ver += 1
        self._changed()

    def _edit_frames(self):
        from app.shape.rig.skeleton import euler_matrix
        sk = self._scene.model.skeleton
        rot, pos = self.edit
        return pose_frames(sk, np.array([euler_matrix(*r) for r in rot]), pos)

    def _pose(self):
        if self.edit is not None and self._scene is not None and self._scene.model.skeleton is not None:
            return self._edit_frames()
        return self._scene.pose(self._phase, self.clip) if self.animate and self._scene is not None else None

    def set_wireframe(self, on: bool):
        self.wireframe = on
        self._changed()

    def _submit(self, worker, ss):
        """Pide dibujar la vista actual con supermuestreo ss (si no se había pedido ya)."""
        key = self._key()
        if self._asked.get(worker) == (key, ss):
            return
        self._asked[worker] = (key, ss)
        cancel = (lambda: self._key() != key) if ss > 1 else None
        worker.submit(key, self._scene, (self.yaw, self.pitch, self.zoom, self.open_t, self.width(), self.height()), self._pose(), ss, cancel)

    def _render(self, key, scene, view, pose, ss, cancel):
        start = time.perf_counter()
        img, _ = scene.render(*view, pose, ss, cancel)
        if img is not None:
            if ss <= 1:
                self._cost = (time.perf_counter() - start) / ss ** 2 if not self._cost else 0.6 * self._cost + 0.4 * (time.perf_counter() - start) / ss ** 2
            self._done.emit((key, ss), to_qimage(img))

    def _ready(self, tag, image):
        key, ss = tag
        if self._scene is None or key[-1] != id(self._scene) or (ss > 1 and key != self._key()):
            return
        self._shown = (key, ss, image)
        self.update()

    def _refine(self):
        """Al parar: la misma vista con suavizado de bordes."""
        if self._scene is not None and not self.animate and self._shown is not None and self._shown[0] == self._key():
            self._submit(self._fine, 1 if self._shown[1] < 1 else 2)

    def _draft_scale(self):
        """Resolución del fotograma rápido: la completa si el equipo la dibuja en FRAME segundos; si no, la que quepa."""
        return 1.0 if self._cost <= self.FRAME else max(0.8, (self.FRAME / self._cost) ** 0.5)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(COLORS["surface"]))
        if self._scene is None:
            p.setPen(QColor(COLORS["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "El modelo aparecerá aquí")
            return
        key, pose = self._key(), self._pose()
        w, h = self.width(), self.height()
        if self.wireframe:
            img, visible = self._scene.render(self.yaw, self.pitch, self.zoom, self.open_t, w, h, pose, 1)
            p.drawImage(0, 0, to_qimage(img))
            draw_wire(p, self._scene, visible, self.yaw, self.pitch, self.zoom, self.open_t, w, h, pose)
        else:
            if self._shown is None or self._shown[0] != key:
                self._submit(self._fast, self._draft_scale())
            if self._shown is not None:
                p.drawImage(self.rect(), self._shown[2])
                if self._shown[0] == key and self._shown[1] < 2 and not self.animate:
                    self._settle.start()
        if self.edit is not None and self._scene.model.skeleton is not None:
            self._draw_edit(p, pose)
        elif self.bones:
            draw_bones(p, self._scene, self.yaw, self.pitch, self.zoom, self.open_t, w, h, pose)
        p.setPen(QColor(COLORS["muted"]))
        p.drawText(12, self.height() - 12, "Clic en un hueso para elegirlo · arrastra un aro de color para girarlo · fondo: rotar la vista · rueda: zoom"
                   if self.edit is not None else "Arrastra para rotar · rueda para zoom · doble clic para restablecer")

    def _cam(self):
        cy, sy, cp, sp = math.cos(self.yaw), math.sin(self.yaw), math.cos(self.pitch), math.sin(self.pitch)
        rot = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        return rot, min(self.width(), self.height()) * 0.42 / self._scene.radius * self.zoom

    def _project(self, pts):
        rot, scale = self._cam()
        vr = (pts - self._scene.center) @ rot.T
        return np.stack([self.width() / 2 + vr[:, 0] * scale, self.height() / 2 - vr[:, 1] * scale], axis=1)

    RING_PX = 70.0

    def _frames(self):
        sk = self._scene.model.skeleton
        return self._pose()[1], sk

    def _gizmo(self):
        """Aros de giro (uno por eje global) del hueso elegido: lista de (eje, puntos 3D, puntos en pantalla) y el radio en metros."""
        pg, _ = self._frames()
        c = pg[self.selected]
        _, scale = self._cam()
        R = self.RING_PX / scale
        th = np.linspace(0, 2 * np.pi, 73)
        rings = []
        for a in range(3):
            u, v = np.eye(3)[(a + 1) % 3], np.eye(3)[(a + 2) % 3]          # u x v = eje: al crecer el ángulo el giro es positivo
            P = c + R * (np.cos(th)[:, None] * u + np.sin(th)[:, None] * v)
            rings.append((a, P, self._project(P)))
        return c, R, rings

    def _pick(self, pos):
        """Hueso cuya articulación está más cerca del clic (a menos de 12 px) o -1."""
        pg, _ = self._frames()
        scr = self._project(pg)
        d = np.hypot(scr[:, 0] - pos.x(), scr[:, 1] - pos.y())
        i = int(np.argmin(d))
        return i if d[i] < 12 else -1

    def _hit_gizmo(self, pos):
        """(tipo, eje, tangente en pantalla, píxeles por unidad) del aro o flecha bajo el ratón, o None."""
        if self.selected < 0:
            return None
        m = np.array([pos.x(), pos.y()])
        c, R, rings = self._gizmo()
        _, scale = self._cam()
        best = None
        for a, P, scr in rings:
            d = np.hypot(scr[:, 0] - m[0], scr[:, 1] - m[1])
            i = int(np.argmin(d))
            if d[i] < 9 and (best is None or d[i] < best[0]):
                t = scr[(i + 1) % 72] - scr[(i - 1) % 72]
                best = (d[i], "rot", a, t / max(np.linalg.norm(t), 1e-9), self.RING_PX)
        if self.selected == 0:                                              # la raíz también se desplaza: flechas en los ejes
            c2 = self._project(c[None])[0]
            for a in range(3):
                tip = self._project((c + np.eye(3)[a] * R * 1.5)[None])[0]
                seg = tip - c2
                L2 = max(float(seg @ seg), 1e-9)
                u = min(max(float((m - c2) @ seg) / L2, 0.0), 1.0)
                d = float(np.linalg.norm(m - (c2 + u * seg)))
                if d < 9 and (best is None or d < best[0]):
                    best = (d, "move", a, seg / max(np.sqrt(L2), 1e-9), scale)
        return None if best is None else best[1:]

    def _draw_edit(self, p, pose):
        """Esqueleto en edición: huesos y articulaciones (clicables) y, en el hueso elegido, sus aros de giro."""
        pg, sk = self._frames()
        scr = self._project(pg)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 196, 0, 190), 2.0))
        for i, par in enumerate(sk.parents):
            if par >= 0:
                p.drawLine(QPointF(*scr[par]), QPointF(*scr[i]))
        for i, (x, y) in enumerate(scr):
            sel = i == self.selected
            p.setPen(QPen(QColor(20, 20, 30), 1.5))
            p.setBrush(QColor(255, 255, 255) if not sel else QColor(255, 196, 0))
            p.drawEllipse(QPointF(x, y), 7.0 if sel else 4.5, 7.0 if sel else 4.5)
        if self.selected >= 0:
            c, R, rings = self._gizmo()
            colors = (QColor(235, 64, 52), QColor(70, 200, 70), QColor(66, 135, 245))
            p.setBrush(Qt.NoBrush)
            for a, P, s2 in rings:
                p.setPen(QPen(colors[a], 3.0 if self._grab and self._grab[1] == a and self._grab[0] == "rot" else 2.0))
                p.drawPolyline(QPolygonF([QPointF(*q) for q in s2]))
            if self.selected == 0:
                c2 = self._project(c[None])[0]
                for a in range(3):
                    tip = self._project((c + np.eye(3)[a] * R * 1.5)[None])[0]
                    p.setPen(QPen(colors[a], 3.0))
                    p.drawLine(QPointF(*c2), QPointF(*tip))
                    p.setBrush(colors[a])
                    p.drawRect(QRectF(tip[0] - 4, tip[1] - 4, 8, 8))

    def mousePressEvent(self, e):
        self._last = e.position()
        self._press = e.position()
        self._mode = "orbit"
        self.setFocus()
        if self.edit is not None and self._scene is not None and self._scene.model.skeleton is not None:
            hit = self._hit_gizmo(e.position())
            if hit is not None:
                self._mode = "gizmo"
                self._grab = hit
                self.gizmo_grabbed.emit(hit[0], hit[1])
                self._changed()
                return
            bone = self._pick(e.position())
            if bone >= 0:
                self._mode = "pick"
                self.selected = bone
                self._edit_ver += 1
                self.bone_picked.emit(bone)
                self._changed()

    def mouseMoveEvent(self, e):
        if self._last is None:
            return
        delta = e.position() - self._last
        self._last = e.position()
        if self._mode == "gizmo":
            _, _, tangent, per_unit = self._grab
            along = float((e.position().x() - self._press.x()) * tangent[0] + (e.position().y() - self._press.y()) * tangent[1])
            self.gizmo_moved.emit(math.degrees(along / per_unit) if self._grab[0] == "rot" else along / per_unit)
            return
        if self._mode == "pick":
            return
        self.yaw += delta.x() * 0.01
        self.pitch = max(-1.5, min(1.5, self.pitch + delta.y() * 0.01))
        self._changed()

    def keyPressEvent(self, e):
        if self.edit is not None:
            self.key_pressed.emit(e.key(), int(e.modifiers().value))
        else:
            super().keyPressEvent(e)

    def mouseReleaseEvent(self, _):
        if self._mode == "gizmo":
            self.gizmo_released.emit()
        self._last, self._mode, self._grab = None, None, None
        if self.edit is not None:
            self._edit_ver += 1
            self._changed()

    def mouseDoubleClickEvent(self, _):
        self._reset_view()
        self._changed()

    def wheelEvent(self, e):
        self.zoom = max(0.3, min(6.0, self.zoom * 1.1 ** (e.angleDelta().y() / 120)))
        self._changed()
