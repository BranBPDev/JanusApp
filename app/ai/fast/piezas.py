"""Piezas básicas para construir cualquier objeto: caja, cilindro/cono, esfera, toro, prisma de polígono, revolución de un perfil...
Cada pieza es una malla cerrada con las caras hacia fuera (Y arriba), centrada en el origen salvo que se diga otra cosa.
Un objeto se monta como lista de `Pieza` (malla + color + nombre) y se convierte en el JSON «janus.objeto/1» con `a_spec`."""
import math
from dataclasses import dataclass, field

import numpy as np

from app.shape.spec.schema import FORMAT


@dataclass
class Pieza:
    nombre: str
    V: np.ndarray                  # (n, 3) float
    F: np.ndarray                  # (m, 3) int
    rol: str = "cuerpo"            # a qué color obedece: «cuerpo», «detalle», o el nombre de una parte
    color: str = None              # #rrggbb ya resuelto (si no, el de su rol)
    meta: dict = field(default_factory=dict)

    def copia(self):
        return Pieza(self.nombre, self.V.copy(), self.F.copy(), self.rol, self.color, dict(self.meta))


def volumen(V, F) -> float:
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def orientada(V, F):
    """Malla con las caras hacia fuera (si el volumen sale negativo se invierte)."""
    return (V, F) if volumen(V, F) >= 0 else (V, F[:, ::-1].copy())


def _pieza(nombre, V, F, rol="cuerpo", color=None):
    V = np.asarray(V, float)
    F = np.asarray(F, np.int32)
    V, F = orientada(V, F)
    return Pieza(nombre, V, F, rol, color)


# ---------------------------------------------------------------- primitivas ----------
def caja(nombre, w, h, d, rol="cuerpo"):
    x, y, z = w / 2, h / 2, d / 2
    V = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
    F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (3, 7, 6), (3, 6, 2), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5)]
    return _pieza(nombre, V, F, rol)


def revolucion(nombre, perfil, n=24, rol="cuerpo"):
    """Sólido de revolución sobre el eje Y. `perfil` = [(radio, y), ...] de abajo arriba; un radio 0 en los extremos cierra la punta,
    si no se tapa con un disco."""
    perfil = [(max(float(r), 0.0), float(y)) for r, y in perfil]
    V, F = [], []
    ring = []
    for r, y in perfil:
        if r < 1e-9:
            V.append((0.0, y, 0.0))
            ring.append([len(V) - 1] * n)
        else:
            ring.append([])
            for i in range(n):
                a = 2 * math.pi * i / n
                V.append((r * math.cos(a), y, r * math.sin(a)))
                ring[-1].append(len(V) - 1)
    for k in range(len(perfil) - 1):
        for i in range(n):
            j = (i + 1) % n
            a, b, c, d = ring[k][i], ring[k][j], ring[k + 1][j], ring[k + 1][i]
            F += [(a, b, c), (a, c, d)]
    F = [f for f in F if len(set(f)) == 3]
    for end, k in ((0, 0), (1, len(perfil) - 1)):       # tapas
        if perfil[k][0] >= 1e-9:
            V.append((0.0, perfil[k][1], 0.0))
            c = len(V) - 1
            for i in range(n):
                j = (i + 1) % n
                F.append((c, ring[k][j], ring[k][i]) if end == 0 else (c, ring[k][i], ring[k][j]))
    return _pieza(nombre, V, F, rol)


def cilindro(nombre, r, h, n=24, r2=None, rol="cuerpo"):
    """Cilindro (o tronco de cono si `r2` es distinto de `r`; `r2=0` es un cono) de alto `h`, centrado."""
    r2 = r if r2 is None else r2
    return revolucion(nombre, [(r, -h / 2), (r2, h / 2)], n, rol)


def esfera(nombre, rx, ry=None, rz=None, nu=20, nv=12, rol="cuerpo"):
    ry = rx if ry is None else ry
    rz = rx if rz is None else rz
    perfil = [(math.sin(math.pi * k / nv), -math.cos(math.pi * k / nv)) for k in range(nv + 1)]
    p = revolucion(nombre, [(max(r, 0.0), y) for r, y in perfil], nu, rol)
    p.V = p.V * np.array([rx, ry, rz])
    return p


def toro(nombre, R, r, nu=28, nv=12, rol="cuerpo"):
    V, F = [], []
    for i in range(nu):
        a = 2 * math.pi * i / nu
        for j in range(nv):
            b = 2 * math.pi * j / nv
            V.append(((R + r * math.cos(b)) * math.cos(a), r * math.sin(b), (R + r * math.cos(b)) * math.sin(a)))
    for i in range(nu):
        for j in range(nv):
            a, b = i * nv + j, ((i + 1) % nu) * nv + j
            c, d = ((i + 1) % nu) * nv + (j + 1) % nv, i * nv + (j + 1) % nv
            F += [(a, b, c), (a, c, d)]
    return _pieza(nombre, V, F, rol)


def _oreja(poly):
    """Triangulación por recorte de orejas de un polígono simple (lista de (x, z))."""
    P = [tuple(p) for p in poly]
    area = sum(P[i][0] * P[(i + 1) % len(P)][1] - P[(i + 1) % len(P)][0] * P[i][1] for i in range(len(P)))
    idx = list(range(len(P)))
    if area < 0:
        idx.reverse()
    tris = []

    def cross(a, b, c):
        return (P[b][0] - P[a][0]) * (P[c][1] - P[a][1]) - (P[b][1] - P[a][1]) * (P[c][0] - P[a][0])

    def dentro(q, a, b, c):
        if P[q] in (P[a], P[b], P[c]):                       # vértices duplicados por un puente: no cuentan
            return False
        return cross(a, b, q) > 1e-12 and cross(b, c, q) > 1e-12 and cross(c, a, q) > 1e-12

    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            if cross(a, b, c) <= 1e-12:
                continue
            if any(dentro(q, a, b, c) for q in idx if q not in (a, b, c)):
                continue
            tris.append((a, b, c))
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def prisma(nombre, poligono, h, rol="cuerpo", agujeros=()):
    """Extrusión vertical (de -h/2 a h/2) de un polígono simple dado en el plano XZ. `agujeros`: lista de polígonos interiores (se unen por un
    puente al contorno para triangular)."""
    poly = [tuple(map(float, p)) for p in poligono]
    if sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly))) < 0:
        poly.reverse()                                                # siempre en sentido antihorario: las tapas y los lados concuerdan
    for hole in agujeros:                                          # puente: se corta el contorno en su punto más cercano al agujero
        hp = [tuple(map(float, p)) for p in hole]
        area = sum(hp[i][0] * hp[(i + 1) % len(hp)][1] - hp[(i + 1) % len(hp)][0] * hp[i][1] for i in range(len(hp)))
        if area > 0:
            hp.reverse()                                          # el agujero gira al revés que el contorno
        carea = sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))
        if carea < 0:
            poly.reverse()
        bi = max(range(len(hp)), key=lambda i: hp[i][0])
        best = min(range(len(poly)), key=lambda j: (poly[j][0] - hp[bi][0]) ** 2 + (poly[j][1] - hp[bi][1]) ** 2)
        poly = poly[:best + 1] + hp[bi:] + hp[:bi + 1] + poly[best:]
    n = len(poly)
    tris = _oreja(poly)
    V = [(x, -h / 2, z) for x, z in poly] + [(x, h / 2, z) for x, z in poly]
    F = [(a, c, b) for a, b, c in tris] + [(a + n, b + n, c + n) for a, b, c in tris]
    for i in range(n):
        j = (i + 1) % n
        F += [(i, j, j + n), (i, j + n, i + n)]
    return _pieza(nombre, V, F, rol)


def piramide(nombre, w, h, d, n=4, rol="cuerpo"):
    p = revolucion(nombre, [(0.5, -h / 2), (0.0, h / 2)], n, rol)
    p.V = np.array([[v[0] * w * (2 ** 0.5 if n == 4 else 2), v[1], v[2] * d * (2 ** 0.5 if n == 4 else 2)] for v in p.V])
    if n == 4:
        p.V = rot_y(p.V, 45)
        p.V = p.V * np.array([1, 1, 1])
    return p


def poligono_regular(n, r, giro=0.0):
    return [(r * math.cos(2 * math.pi * i / n + giro), r * math.sin(2 * math.pi * i / n + giro)) for i in range(n)]


def estrella(puntas, r_ext, r_int, giro=-math.pi / 2):
    return [((r_ext if i % 2 == 0 else r_int) * math.cos(math.pi * i / puntas + giro), (r_ext if i % 2 == 0 else r_int) * math.sin(math.pi * i / puntas + giro))
            for i in range(2 * puntas)]


def engranaje(nombre, r, dientes, prof, h, agujero=0.0, rol="cuerpo"):
    pts = []
    for i in range(dientes):
        a0 = 2 * math.pi * i / dientes
        w = 2 * math.pi / dientes
        for f, rr in ((0.0, r - prof), (0.2, r - prof), (0.3, r), (0.7, r), (0.8, r - prof)):
            a = a0 + f * w
            pts.append((rr * math.cos(a), rr * math.sin(a)))
    holes = [poligono_regular(20, agujero)] if agujero > 0 else []
    return prisma(nombre, pts, h, rol, holes)


# ---------------------------------------------------------------- transformaciones ----------
def rot_x(V, g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return V @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]])


def rot_y(V, g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return V @ np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def rot_z(V, g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return V @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


def mover(p, x=0.0, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0, escala=None):
    """Copia de la pieza girada (grados, X luego Z luego Y), escalada y movida."""
    q = p.copia()
    V = q.V
    if escala is not None:
        V = V * np.asarray(escala, float)
    if rx:
        V = rot_x(V, rx)
    if rz:
        V = rot_z(V, rz)
    if ry:
        V = rot_y(V, ry)
    q.V = V + np.array([x, y, z])
    if escala is not None and np.prod(np.sign(np.asarray(escala, float) * np.ones(3))) < 0:
        q.F = q.F[:, ::-1].copy()
    return q


def espejo_x(piezas):
    """Añade la copia simétrica (x → -x) de cada pieza (con las caras invertidas para que sigan hacia fuera)."""
    out = list(piezas)
    for p in piezas:
        q = p.copia()
        q.V = q.V * np.array([-1, 1, 1])
        q.F = q.F[:, ::-1].copy()
        q.nombre = p.nombre + "_i"
        out.append(q)
    return out


def caja_limites(piezas):
    V = np.concatenate([p.V for p in piezas])
    return V.min(0), V.max(0)


def apoyar(piezas):
    """Mueve el conjunto para que quede centrado en X/Z y con la base en y = 0."""
    lo, hi = caja_limites(piezas)
    d = np.array([-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2])
    for p in piezas:
        p.V = p.V + d
    return piezas


def escalar_a(piezas, alto=None, ancho=None, fondo=None):
    """Escala todo el conjunto: si se dan varias medidas cada eje se ajusta a la suya; si solo una, se mantiene la proporción."""
    lo, hi = caja_limites(piezas)
    ext = np.maximum(hi - lo, 1e-9)
    want = [ancho, alto, fondo]
    given = [w is not None for w in want]
    if not any(given):
        return piezas
    if sum(given) == 1:
        k = next(w / e for w, e in zip(want, ext) if w is not None)
        s = np.array([k, k, k])
    else:
        ks = [(w / e) if w is not None else None for w, e in zip(want, ext)]
        mean = np.mean([k for k in ks if k is not None])
        s = np.array([k if k is not None else mean for k in ks])
    for p in piezas:
        p.V = p.V * s
    return apoyar(piezas)


# ---------------------------------------------------------------- JSON del objeto ----------
def _hex_ok(c):
    return isinstance(c, str) and len(c) == 7 and c[0] == "#"


def a_spec(piezas, nombre, extra=None):
    """JSON «janus.objeto/1» con la malla de todas las piezas (un color liso por pieza distinta)."""
    piezas = [p for p in piezas if len(p.F)]
    V, F, Z, cols, nzone = [], [], [], [], {}
    for p in piezas:
        col = p.color or "#c8c8d2"
        if col not in nzone:
            nzone[col] = len(cols)
            cols.append(col)
        base = sum(len(v) for v in V)
        V.append(p.V)
        F.append(p.F + base)
        Z += [nzone[col]] * len(p.F)
    V = np.concatenate(V)
    F = np.concatenate(F)
    V = V - np.array([(V[:, 0].min() + V[:, 0].max()) / 2, V[:, 1].min(), (V[:, 2].min() + V[:, 2].max()) / 2])
    ext = V.max(0) - V.min(0)
    spec = {"formato": FORMAT, "nombre": nombre,
            "medidas_m": {"ancho": round(float(ext[0]), 5), "alto": round(float(ext[1]), 5), "fondo": round(float(ext[2]), 5)},
            "texturas": {f"z{i}": {"color": c} for i, c in enumerate(cols)},
            "malla": {"vertices": [[round(float(a), 5) for a in v] for v in V], "caras": F.tolist(), "zonas": Z, "colores": [f"z{i}" for i in range(len(cols))]}}
    if extra:
        spec.update(extra)
    return spec
