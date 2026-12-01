"""Malla de impresión: del modelo del juego (metros, Y arriba) a una malla en milímetros con Z arriba, y comprobaciones de imprimibilidad."""
import math

import numpy as np

from app.shape.geometry.mesh_ops import is_watertight
from app.shape.impresion import voxel

CAMA_DEFECTO = (220.0, 220.0, 250.0)       # mm: ancho, fondo, alto de la cama
PARED_MIN = 1.2                            # mm: por debajo se considera pared demasiado fina (2 perímetros de boquilla 0,4–0,6)
ANGULO_VOLADIZO = 45.0                     # grados desde la vertical


def volumen(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def desde_modelo(model):
    """(V mm, F): todas las piezas del modelo unidas en una sola malla, con Z arriba, centrada en XY y apoyada en Z=0."""
    Vs, Fs, base = [], [], 0
    for p in model.parts:
        Vs.append(np.asarray(p.vertices, np.float64))
        Fs.append(np.asarray(p.faces, np.int64) + base)
        base += len(p.vertices)
    V = np.concatenate(Vs)
    F = np.concatenate(Fs)
    W = np.empty_like(V)
    W[:, 0] = V[:, 0] * 1000.0
    W[:, 1] = -V[:, 2] * 1000.0                 # giro de +90° sobre X: Y arriba pasa a Z arriba, sin espejo
    W[:, 2] = V[:, 1] * 1000.0
    return asentar(W, F)


def asentar(V, F):
    V = V.copy()
    V[:, 0] -= (V[:, 0].min() + V[:, 0].max()) / 2
    V[:, 1] -= (V[:, 1].min() + V[:, 1].max()) / 2
    V[:, 2] -= V[:, 2].min()
    return V, F


def soldar(V, F, tol=1e-4):
    """Une vértices coincidentes (las piezas del juego duplican vértices por normales/UV) y quita caras degeneradas."""
    q = np.round(V / tol).astype(np.int64)
    _, idx, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    F2 = inv[F]
    ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2])
    F2 = F2[ok]
    V2 = V[idx]
    used = np.unique(F2)
    remap = np.full(len(V2), -1, np.int64)
    remap[used] = np.arange(len(used))
    return V2[used], remap[F2].astype(np.int32)


def escalar_alto(V, alto_mm):
    f = alto_mm / max(float(V[:, 2].max() - V[:, 2].min()), 1e-9)
    return V * f


def escalar_maximo(V, lado_mm):
    ext = V.max(0) - V.min(0)
    return V * (lado_mm / max(float(ext.max()), 1e-9))


def _aristas_abiertas(F):
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    k = np.sort(e, axis=1)
    key = k[:, 0].astype(np.int64) * (int(F.max()) + 1) + k[:, 1]
    _, cnt = np.unique(key, return_counts=True)
    return int((cnt == 1).sum()), int((cnt > 2).sum())


def _cascos(V, F):
    lab = voxel.componentes(F, len(V))
    return len(np.unique(lab))


def _envoltura_2d(P):
    P = sorted(set(map(tuple, np.round(P, 4))))
    if len(P) < 3:
        return np.array(P)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in P:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(P):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return np.array(lo[:-1] + up[:-1])


def _dentro(poly, p):
    if len(poly) < 3:
        return False
    s = None
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        c = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if abs(c) < 1e-9:
            continue
        if s is None:
            s = c > 0
        elif (c > 0) != s:
            return False
    return True


def estadisticas(V, F):
    """Número de triángulos, tamaño, volumen (cm³), área apoyada y voladizos."""
    ext = V.max(0) - V.min(0)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    nz = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    zmin = V[:, 2].min()
    zc = (a[:, 2] + b[:, 2] + c[:, 2]) / 3
    plano = (np.abs(nz + 1) < 1e-3) & (zc < zmin + 0.05)
    cot = math.cos(math.radians(ANGULO_VOLADIZO))
    vol_ = (nz < -cot) & ~plano
    return {
        "triangulos": int(len(F)),
        "tamano_mm": tuple(float(x) for x in ext),
        "volumen_cm3": volumen(V, F) / 1000.0,
        "area_apoyo_mm2": float(area[plano].sum()),
        "area_voladizo_mm2": float(area[vol_].sum()),
        "area_total_mm2": float(area.sum()),
        "apoyo": plano,
    }


def analizar(V, F, cama=CAMA_DEFECTO, pared_min=PARED_MIN, detalle=True):
    """Informe: lista de (nivel, texto) con nivel «ok», «aviso» o «error», más cifras. No modifica la malla."""
    V = np.asarray(V, np.float64)
    F = np.asarray(F, np.int32)
    inf, cifras = [], {}
    if len(F) == 0:
        return {"items": [("error", "La malla está vacía.")], "cifras": {}, "imprimible": False}
    Vs, Fs = soldar(V, F)
    abiertas, multiples = _aristas_abiertas(Fs)
    cerrada = abiertas == 0 and multiples == 0 and is_watertight(Fs)
    st = estadisticas(Vs, Fs)
    cifras.update({k: v for k, v in st.items() if k != "apoyo"})
    cifras["cascos"] = _cascos(Vs, Fs)
    if cerrada:
        inf.append(("ok", "Malla cerrada (sin agujeros)."))
    else:
        inf.append(("error", f"Malla no estanca: {abiertas} aristas abiertas y {multiples} compartidas por más de dos caras. Usa «Reparar y unir»."))
    vol = st["volumen_cm3"]
    if vol < 0:
        inf.append(("error", "Normales invertidas (volumen negativo). «Reparar y unir» lo corrige."))
    if cifras["cascos"] > 1:
        inf.append(("aviso", f"{cifras['cascos']} cuerpos sueltos o solapados. Con «Reparar y unir» se funden en uno solo."))
    else:
        inf.append(("ok", "Un solo cuerpo."))
    w, d, h = st["tamano_mm"]
    if w <= cama[0] + 1e-6 and d <= cama[1] + 1e-6 and h <= cama[2] + 1e-6:
        inf.append(("ok", f"Cabe en la cama ({w:.0f} × {d:.0f} × {h:.0f} mm)."))
    else:
        inf.append(("error", f"No cabe en la cama de {cama[0]:.0f} × {cama[1]:.0f} × {cama[2]:.0f} mm (mide {w:.0f} × {d:.0f} × {h:.0f}). Reduce el tamaño o divide en piezas."))
    if min(w, d, h) < 5:
        inf.append(("aviso", "Alguna dimensión mide menos de 5 mm: puede ser demasiado pequeña para imprimirla."))
    ap = st["area_apoyo_mm2"]
    if ap < 1:
        inf.append(("aviso", "No hay cara plana de apoyo: necesitará soportes o una base."))
    elif ap < 40:
        inf.append(("aviso", f"Apoyo muy pequeño ({ap:.0f} mm²): puede despegarse de la cama. Añade una base."))
    else:
        inf.append(("ok", f"Cara plana de apoyo de {ap:.0f} mm²."))
        base = Vs[Fs[st["apoyo"]]].reshape(-1, 3)[:, :2]
        hull = _envoltura_2d(base)
        a, b, c = Vs[Fs[:, 0]], Vs[Fs[:, 1]], Vs[Fs[:, 2]]
        cen = ((a + b + c) / 3.0)
        vt = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
        com = (cen * vt[:, None]).sum(0) / vt.sum() if abs(vt.sum()) > 1e-9 else cen.mean(0)
        cifras["centro_masa_mm"] = tuple(float(x) for x in com)
        if _dentro(hull, com[:2]):
            inf.append(("ok", "Estable: el centro de masa cae sobre la base."))
        else:
            inf.append(("aviso", "Inestable: el centro de masa queda fuera de la superficie de apoyo."))
    frac = st["area_voladizo_mm2"] / max(st["area_total_mm2"], 1e-9)
    cifras["voladizo_pct"] = frac * 100
    if frac > 0.12:
        inf.append(("aviso", f"Voladizos de más de {ANGULO_VOLADIZO:.0f}°: {frac * 100:.0f} % de la superficie. Prueba «Orientar» o imprime con soportes."))
    else:
        inf.append(("ok", "Pocos voladizos."))
    if detalle and cerrada and cifras["cascos"] == 1 and max(w, d, h) <= 400:
        try:
            cell = float(np.clip(pared_min / 3.0, 0.3, 1.0))
            while np.prod(np.ceil((np.array([w, d, h]) / cell) + 6)) > 9_000_000:
                cell *= 1.15
            grid, lo = voxel.voxelizar(Vs, Fs, cell)
            fino = voxel.delgado(grid, max(1.0, pared_min / 2.0 / cell))
            frac_f = float(fino.sum()) / max(float(grid.sum()), 1.0)
            cifras["fino_pct"] = frac_f * 100
            if frac_f > 0.04:
                inf.append(("aviso", f"Partes más finas de {pared_min:.1f} mm ({frac_f * 100:.0f} % del volumen): pueden no imprimirse. Engrosa el objeto o aumenta su tamaño."))
            else:
                inf.append(("ok", f"Paredes de al menos {pared_min:.1f} mm."))
        except MemoryError:
            inf.append(("aviso", "No se pudo comprobar el grosor de paredes (objeto demasiado grande)."))
    imprimible = not any(n == "error" for n, _ in inf)
    return {"items": inf, "cifras": cifras, "imprimible": imprimible}


def texto_informe(rep):
    marca = {"ok": "✔", "aviso": "⚠", "error": "✖"}
    lineas = [f"{marca[n]} {t}" for n, t in rep["items"]]
    c = rep["cifras"]
    if c:
        w, d, h = c["tamano_mm"]
        lineas.append(f"\n{w:.1f} × {d:.1f} × {h:.1f} mm · {abs(c['volumen_cm3']):.1f} cm³ · {c['triangulos']} triángulos")
    return "\n".join(lineas)


# ---------------------------------------------------------------- orientación ----------
def _rotacion_a_z(n):
    """Rotación que lleva el vector unitario n a -Z (esa cara pasa a ser la de apoyo)."""
    n = np.asarray(n, float)
    n = n / np.linalg.norm(n)
    t = np.array([0.0, 0.0, -1.0])
    v = np.cross(n, t)
    c = float(np.dot(n, t))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1 / (1 + c))


def orientar(V, F, candidatos=24):
    """Gira la malla para que apoye sobre la cara que menos soportes necesita (más apoyo, menos voladizo). Devuelve (V, F, texto)."""
    V = np.asarray(V, float)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    un = n / np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-12)
    dirs = [np.array(d, float) for d in ((0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
    cuant = {}
    for u, ar in zip(np.round(un, 2), area):                    # normales de caras grandes y planas
        k = tuple(u)
        cuant[k] = cuant.get(k, 0.0) + ar
    for k, ar in sorted(cuant.items(), key=lambda t: -t[1])[:candidatos]:
        dirs.append(np.array(k, float))
    mejor, mejor_pts = None, None
    cot = math.cos(math.radians(ANGULO_VOLADIZO))
    total = float(area.sum())
    for d in dirs:
        if np.linalg.norm(d) < 1e-6:
            continue
        R = _rotacion_a_z(d)
        W = V @ R.T
        nz = (un @ R.T)[:, 2]
        zmin = W[:, 2].min()
        zc = (W[F[:, 0], 2] + W[F[:, 1], 2] + W[F[:, 2], 2]) / 3
        plano = (nz < -0.999) & (zc < zmin + 0.1)
        vol_ = (nz < -cot) & ~plano
        alto = W[:, 2].max() - zmin
        pts = vol_ @ area / total * 100 - 40 * (area[plano].sum() / total) + alto * 0.02
        if area[plano].sum() < 1.0:
            pts += 25
        if mejor_pts is None or pts < mejor_pts:
            mejor_pts, mejor = pts, R
    W = V @ mejor.T
    W, F2 = asentar(W, F)
    return W, F2, "Orientado sobre la cara con más apoyo y menos voladizos."


# ---------------------------------------------------------------- visor y encaje en la cama ----------
def encajar(piezas, cama, minimo_mm=10.0):
    """Reduce (si no caben en la cama) o amplía (si miden menos de `minimo_mm`) todas las piezas por el mismo factor. Devuelve (piezas, texto o '')."""
    f = 1.0
    for _, V, _F in piezas:
        ext = V.max(0) - V.min(0)
        f = min(f, float(min(cama[i] / max(ext[i], 1e-9) for i in range(3))))
    if f < 1.0:
        f *= 0.98
        return [(n, V * f, F) for n, V, F in piezas], f"Reducido al {f * 100:.0f} % para que quepa en la cama."
    mayor = max(float((V.max(0) - V.min(0)).max()) for _, V, _F in piezas)
    if mayor < minimo_mm:
        f = min(50.0 / max(mayor, 1e-9), 1000.0)
        return [(n, V * f, F) for n, V, F in piezas], f"Ampliado ×{f:.0f}: medía menos de {minimo_mm:.0f} mm."
    return piezas, ""


def a_modelo(piezas, hueco=12.0):
    """Model para el visor (metros, Y arriba) con las piezas (nombre, V mm Z-up, F) puestas en fila, separadas `hueco` mm. Solo para mirarlas."""
    from app.shape.model import Model, Part
    partes = []
    total = sum(float((V[:, 0].max() - V[:, 0].min())) for _, V, _F in piezas) + hueco * (len(piezas) - 1)
    x = -total / 2
    for nombre, V, F in piezas:
        W = np.empty_like(V, dtype=np.float64)
        w = float(V[:, 0].max() - V[:, 0].min())
        W[:, 0] = (V[:, 0] - (V[:, 0].min() + V[:, 0].max()) / 2 + x + w / 2) / 1000.0
        W[:, 1] = V[:, 2] / 1000.0
        W[:, 2] = -(V[:, 1] - (V[:, 1].min() + V[:, 1].max()) / 2) / 1000.0
        x += w + hueco
        a, b, c = W[F[:, 0]], W[F[:, 1]], W[F[:, 2]]
        fn = np.cross(b - a, c - a)
        N = np.zeros_like(W)
        for k in range(3):
            np.add.at(N, F[:, k], fn)
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-20)[:, None]
        partes.append(Part(nombre, W.astype(np.float32), np.asarray(F, np.int32), N.astype(np.float32)))
    return Model(partes)
