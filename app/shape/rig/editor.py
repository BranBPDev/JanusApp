"""Edición de animaciones por claves (sin Qt): cada clave guarda la pose completa del esqueleto (rotación en grados y
desplazamiento en metros de cada hueso, relativos al reposo) y entre claves se interpola con una curva suave."""
import numpy as np

from app.shape.rig.skeleton import Clip

BAKE_FPS = 30


class Take:
    def __init__(self, n, seconds=1.0, loop=True, smooth=True):
        self.n, self.seconds, self.loop, self.smooth = int(n), float(seconds), bool(loop), bool(smooth)
        self.keys = {}                       # tiempo (s) -> (rot (n,3) grados, pos (n,3) metros)

    # ---- claves
    @staticmethod
    def blank(n):
        return np.zeros((n, 3)), np.zeros((n, 3))

    def times(self):
        return sorted(self.keys)

    def nearest(self, t, tol=1e-3):
        """Tiempo de la clave que coincide con t (o None)."""
        for k in self.keys:
            if abs(k - t) <= tol:
                return k
        return None

    def set_key(self, t, rot, pos):
        t = min(max(float(t), 0.0), self.seconds)
        old = self.nearest(t)
        if old is not None:
            del self.keys[old]
        self.keys[round(t, 4)] = (np.array(rot, np.float64).copy(), np.array(pos, np.float64).copy())

    def delete_key(self, t):
        k = self.nearest(t)
        if k is not None:
            del self.keys[k]
        return k is not None

    def step(self, t, direction):
        """Tiempo de la clave siguiente (+1) o anterior (-1) a t; None si no hay."""
        ts = [k for k in self.times() if (k > t + 1e-3 if direction > 0 else k < t - 1e-3)]
        return (ts[0] if direction > 0 else ts[-1]) if ts else None

    def move_key(self, old, new):
        """Mueve la clave de 'old' a 'new' (si ya había otra en 'new', se sustituye)."""
        k = self.nearest(old)
        if k is None:
            return None
        v = self.keys.pop(k)
        new = round(min(max(float(new), 0.0), self.seconds), 4)
        j = self.nearest(new)
        if j is not None:
            del self.keys[j]
        self.keys[new] = v
        return new

    def set_seconds(self, seconds):
        seconds = max(0.1, float(seconds))
        self.keys = {round(min(k * seconds / self.seconds, seconds), 4): v for k, v in self.keys.items()}   # las claves conservan su posición relativa
        self.seconds = seconds

    # ---- muestreo
    def sample(self, t):
        """(rot (n,3), pos (n,3)) en el instante t."""
        ts = self.times()
        if not ts:
            return self.blank(self.n)
        if len(ts) == 1:
            return self.keys[ts[0]][0].copy(), self.keys[ts[0]][1].copy()
        T = self.seconds
        if self.loop:
            t = t % T
            if ts[-1] >= T - 1e-6:                                # una clave en el instante final duplicaría la primera
                ts = ts[:-1]
            ts2 = ts + [ts[0] + T, (ts[1] if len(ts) > 1 else ts[0]) + T]                 # ciclo siguiente
            keyed = [ts[-1]] + ts + [ts[0], ts[1] if len(ts) > 1 else ts[0]]
            tt = [ts[-1] - T] + ts2
        else:
            t = min(max(t, 0.0), T)
            tt, keyed = [ts[0] - 1.0] + ts + [ts[-1] + 1.0], [ts[0]] + ts + [ts[-1]]
        P = np.stack([np.concatenate(self.keys[k]).reshape(-1) for k in keyed])    # (m, 6n)
        i = int(np.searchsorted(tt, t, side="right")) - 1
        i = min(max(i, 1), len(tt) - 3)
        t0, t1 = tt[i], tt[i + 1]
        u = 0.0 if t1 - t0 < 1e-9 else min(max((t - t0) / (t1 - t0), 0.0), 1.0)
        p0, p1 = P[i], P[i + 1]
        if self.smooth:
            m0 = (P[i + 1] - P[i - 1]) / max(tt[i + 1] - tt[i - 1], 1e-9)
            m1 = (P[i + 2] - P[i]) / max(tt[i + 2] - tt[i], 1e-9)
            if not self.loop:
                if i == 1:
                    m0 = m0 * 0
                if i + 2 == len(tt) - 1:
                    m1 = m1 * 0
            h = t1 - t0
            u2, u3 = u * u, u ** 3
            v = (2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * h * m0 + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * h * m1
        else:
            v = p0 + (p1 - p0) * u
        v = v.reshape(2, self.n, 3)
        return v[0], v[1]

    # ---- conversión
    def to_clip(self, fps=BAKE_FPS):
        count = max(2, int(round(self.seconds * fps)))
        times = [self.seconds * i / count for i in range(count + 1)]
        frames = [self.sample(t if not (self.loop and i == count) else 0.0) for i, t in enumerate(times)]
        rot = np.stack([f[0] for f in frames])                    # (frames, n, 3)
        pos = np.stack([f[1] for f in frames])
        tracks = {}
        for b in range(self.n):
            tr = {}
            if np.abs(rot[:, b]).max() > 1e-6:
                tr["rot"] = np.column_stack([times, rot[:, b]])
            if np.abs(pos[:, b]).max() > 1e-7:
                tr["pos"] = np.column_stack([times, pos[:, b]])
            if tr:
                tracks[b] = tr
        return Clip(self.seconds, self.loop, tracks)

    @staticmethod
    def from_clip(clip, n, max_keys=24):
        take = Take(n, clip.seconds, clip.loop)
        times = sorted({round(float(r), 4) for tr in clip.tracks.values() for rows in tr.values() for r in rows[:, 0]})
        if clip.loop and len(times) > 1 and times[-1] >= clip.seconds - 1e-6:
            times = times[:-1]                                     # el último instante repite el primero
        if len(times) > max_keys:
            times = [clip.seconds * i / max_keys for i in range(max_keys)]
        for t in times:
            rot, pos = take.blank(n)
            for b, tr in clip.tracks.items():
                if b < n:
                    if "rot" in tr:
                        rot[b] = Clip._lerp(tr["rot"], t)
                    if "pos" in tr:
                        pos[b] = Clip._lerp(tr["pos"], t)
            take.set_key(t, rot, pos)
        return take


def mirror_map(rest, tol=0.06):
    """Para cada hueso, el hueso simétrico (misma altura y fondo, x opuesta) o él mismo si está en el centro; None si no tiene pareja."""
    rest = np.asarray(rest, np.float64)
    span = max(float(np.ptp(rest, axis=0).max()), 1e-9)
    centre = float(rest[0, 0])
    out = []
    for i, p in enumerate(rest):
        target = np.array([2 * centre - p[0], p[1], p[2]])
        d = np.linalg.norm(rest - target, axis=1)
        j = int(np.argmin(d))
        out.append(j if d[j] < tol * span else None)
    return out


def mirror_pose(rot, pos, mapping):
    """Pose espejada izquierda<->derecha (giros Y y Z y desplazamiento X cambian de signo)."""
    r, p = np.zeros_like(rot), np.zeros_like(pos)
    for i, j in enumerate(mapping):
        src = j if j is not None else i
        r[i] = rot[src] * [1, -1, -1]
        p[i] = pos[src] * [-1, 1, 1]
    return r, p
