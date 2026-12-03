"""Operaciones de impresión en el dominio de vóxeles: unir piezas solapadas en un único sólido estanco, añadir base, cortar y dividir con espigas.
Todo en milímetros y con Z hacia arriba (como espera un laminador). Una malla se pasa a una rejilla de vóxeles, se opera con booleanos y se vuelve a mallar
con Surface Nets (la malla resultante es cerrada y sin autointersecciones)."""
import math

import numpy as np

from app.shape.geometry.mesh_ops import taubin_smooth
from app.shape.geometry.surface_nets import surface_nets

MAX_VOXELS = 14_000_000
OFFSET = np.array([0.2371, 0.3183, 0.4127])          # fracción de vóxel: evita que un plano caiga justo en el centro de una columna


def componentes(F, nv):
    """Etiqueta de componente conexa por cara (por vértices compartidos)."""
    lab = np.arange(nv)
    while True:
        m = lab[F].min(1)
        new = lab.copy()
        for k in range(3):
            np.minimum.at(new, F[:, k], m)
        new = new[new]
        if (new == lab).all():
            break
        lab = new
    return lab[F[:, 0]]


def celda_para(V, objetivo=140, minimo=0.25, maximo=1.0):
    ext = V.max(0) - V.min(0)
    c = float(np.clip(ext.max() / objetivo, minimo, maximo))
    while np.prod(np.ceil(ext / c + 6)) > MAX_VOXELS:
        c *= 1.1
    return c


def _rellenar(V, F, lo, cell, shape):
    """Vóxeles interiores de una malla cerrada: paridad de cruces con rayos paralelos a Z."""
    nx, ny, nz = shape
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    xmin = np.minimum(np.minimum(A[:, 0], B[:, 0]), C[:, 0])
    xmax = np.maximum(np.maximum(A[:, 0], B[:, 0]), C[:, 0])
    ymin = np.minimum(np.minimum(A[:, 1], B[:, 1]), C[:, 1])
    ymax = np.maximum(np.maximum(A[:, 1], B[:, 1]), C[:, 1])
    i0 = np.ceil((xmin - lo[0]) / cell - 0.5).astype(np.int64)
    i1 = np.floor((xmax - lo[0]) / cell - 0.5).astype(np.int64)
    j0 = np.ceil((ymin - lo[1]) / cell - 0.5).astype(np.int64)
    j1 = np.floor((ymax - lo[1]) / cell - 0.5).astype(np.int64)
    cnt = np.maximum(i1 - i0 + 1, 0) * np.maximum(j1 - j0 + 1, 0)
    ok = np.nonzero(cnt > 0)[0]
    cols, zs = [], []
    start = 0
    while start < len(ok):                                    # por tandas para no disparar la memoria
        acc, end = 0, start
        while end < len(ok) and acc + cnt[ok[end]] <= 4_000_000:
            acc += cnt[ok[end]]
            end += 1
        end = max(end, start + 1)
        t = ok[start:end]
        start = end
        c = cnt[t]
        tri = np.repeat(t, c)
        off = np.arange(c.sum()) - np.repeat(np.cumsum(c) - c, c)
        w = (i1[tri] - i0[tri] + 1)
        ii = i0[tri] + off % w
        jj = j0[tri] + off // w
        px = lo[0] + (ii + 0.5) * cell
        py = lo[1] + (jj + 0.5) * cell
        a, b, cc = A[tri], B[tri], C[tri]
        d = (b[:, 1] - cc[:, 1]) * (a[:, 0] - cc[:, 0]) + (cc[:, 0] - b[:, 0]) * (a[:, 1] - cc[:, 1])
        good = np.abs(d) > 1e-12
        d = np.where(good, d, 1.0)
        w0 = ((b[:, 1] - cc[:, 1]) * (px - cc[:, 0]) + (cc[:, 0] - b[:, 0]) * (py - cc[:, 1])) / d
        w1 = ((cc[:, 1] - a[:, 1]) * (px - cc[:, 0]) + (a[:, 0] - cc[:, 0]) * (py - cc[:, 1])) / d
        w2 = 1 - w0 - w1
        hit = good & (w0 >= 0) & (w1 >= 0) & (w2 >= 0) & (ii >= 0) & (ii < nx) & (jj >= 0) & (jj < ny)
        z = w0 * a[:, 2] + w1 * b[:, 2] + w2 * cc[:, 2]
        cols.append((ii * ny + jj)[hit])
        zs.append(z[hit])
    if not cols:
        return np.zeros(shape, bool)
    col = np.concatenate(cols)
    z = np.concatenate(zs)
    order = np.lexsort((z, col))
    col, z = col[order], z[order]
    first = np.r_[True, col[1:] != col[:-1]]
    start_idx = np.nonzero(first)[0]
    count = np.diff(np.r_[start_idx, len(col)])
    rank = np.arange(len(col)) - np.repeat(start_idx, count)
    keep = rank < np.repeat(count - (count % 2), count)       # una columna con número impar de cruces pierde el último
    col, z, rank = col[keep], z[keep], rank[keep]
    entra = rank % 2 == 0
    za, cc_ = z[entra], col[entra]
    zb = z[np.nonzero(entra)[0] + 1]
    k0 = np.clip(np.ceil((za - lo[2]) / cell - 0.5).astype(np.int64), 0, nz)
    k1 = np.clip(np.floor((zb - lo[2]) / cell - 0.5).astype(np.int64) + 1, 0, nz)
    good = k1 > k0
    diff = np.bincount(cc_[good] * (nz + 1) + k0[good], minlength=nx * ny * (nz + 1)) - np.bincount(cc_[good] * (nz + 1) + k1[good], minlength=nx * ny * (nz + 1))
    grid = np.cumsum(diff.reshape(nx * ny, nz + 1), axis=1)[:, :nz] > 0
    return grid.reshape(nx, ny, nz)


def voxelizar(V, F, cell, margen=3, extra_abajo=0):
    """(rejilla bool, origen mm de su esquina) con el interior de la malla; la unión de todos sus cascos cerrados."""
    lo = V.min(0) - (margen + OFFSET) * cell
    hi = V.max(0) + (margen + 1 - OFFSET) * cell
    lo = lo.copy()
    lo[2] -= extra_abajo * cell
    shape = tuple(int(x) for x in np.ceil((hi - lo) / cell))
    lab = componentes(F, len(V))
    grid = np.zeros(shape, bool)
    for l in np.unique(lab):
        grid |= _rellenar(V, F[lab == l], lo, cell, shape)
    return grid, lo


def _caja3(a):
    """Media móvil 3×3×3 (rellena el borde con ceros)."""
    p = np.pad(a, 1)
    out = np.zeros(a.shape, np.float32)
    for dx in (0, 1, 2):
        for dy in (0, 1, 2):
            for dz in (0, 1, 2):
                out += p[dx:dx + a.shape[0], dy:dy + a.shape[1], dz:dz + a.shape[2]]
    return out / 27.0


def variedad(grid, vueltas=30):
    """Rellena los vóxeles que dejan dos cuerpos tocándose solo por una arista (diagonales 2×2): Surface Nets generaría aristas de 4 caras."""
    g = np.pad(grid, 1)
    for _ in range(vueltas):
        cambio = False
        for ax in range(3):
            a = np.moveaxis(g, ax, 0)
            u, v = (1, 2)
            A = a[:, :-1, :-1]
            B = a[:, 1:, :-1]
            C = a[:, :-1, 1:]
            D = a[:, 1:, 1:]
            m1 = A & D & ~B & ~C
            m2 = B & C & ~A & ~D
            if m1.any():
                a[:, 1:, :-1] |= m1
                cambio = True
            if m2.any():
                a[:, :-1, :-1] |= m2
                cambio = True
        if not cambio:
            break
    return g[1:-1, 1:-1, 1:-1]


def a_malla(grid, lo, cell, suavizar=8):
    """(V mm, F) de la superficie de la rejilla. Los vértices se ajustan a medio vóxel con un campo suavizado."""
    if not grid.any():
        return np.zeros((0, 3)), np.zeros((0, 3), np.int32)
    grid = variedad(grid)
    g = np.pad(grid, 1)
    Vg, F = surface_nets(g.astype(np.float32), 0.5)            # sin suavizar el campo: un campo borroso puede crear aristas de 4 caras
    V = lo + (Vg - 1 + 0.5) * cell
    F = np.asarray(F, np.int32)
    from app.ai.fast.piezas import volumen
    if volumen(V, F) < 0:
        F = F[:, ::-1].copy()
    if suavizar:
        V = taubin_smooth(V, F, suavizar)
    return V, F


# ---------------------------------------------------------------- morfología ----------
def _bola(r):
    n = int(math.ceil(r))
    return [(x, y, z) for x in range(-n, n + 1) for y in range(-n, n + 1) for z in range(-n, n + 1) if x * x + y * y + z * z <= r * r + 1e-9]


def erosion(grid, r):
    out = grid.copy()
    p = np.pad(grid, int(math.ceil(r)))
    n = int(math.ceil(r))
    s = grid.shape
    for x, y, z in _bola(r):
        out &= p[n + x:n + x + s[0], n + y:n + y + s[1], n + z:n + z + s[2]]
    return out


def dilatacion(grid, r):
    out = grid.copy()
    n = int(math.ceil(r))
    p = np.pad(grid, n)
    s = grid.shape
    for x, y, z in _bola(r):
        out |= p[n + x:n + x + s[0], n + y:n + y + s[1], n + z:n + z + s[2]]
    return out


def delgado(grid, r):
    """Vóxeles que desaparecen al abrir (erosión + dilatación) con una bola de radio r vóxeles: partes más finas que 2r."""
    return grid & ~dilatacion(erosion(grid, r), r)


# ---------------------------------------------------------------- operaciones ----------
def unir(V, F, cell=None, suavizar=8, juntar=1.0):
    """Un único sólido estanco con todos los cascos de la malla fundidos (lo que piden los laminadores)."""
    cell = cell or celda_para(V)
    grid, lo = voxelizar(V, F, cell, margen=int(math.ceil(juntar / cell)) + 3)
    if juntar > 0:                                            # cierre morfológico: funde piezas separadas por menos de `juntar` mm
        r = juntar / cell
        grid = erosion(dilatacion(grid, r), r)
    return a_malla(grid, lo, cell, suavizar), cell


def con_base(V, F, grosor=2.0, margen=3.0, forma="rect", cell=None):
    """Añade una placa plana bajo el objeto (grosor y margen en mm) y devuelve (V, F)."""
    cell = cell or celda_para(V)
    nz = int(math.ceil(grosor / cell))
    grid, lo = voxelizar(V, F, cell, extra_abajo=nz + 1)
    ox = grid.any(axis=(1, 2))
    oy = grid.any(axis=(0, 2))
    xs, ys = np.nonzero(ox)[0], np.nonzero(oy)[0]
    m = int(round(margen / cell))
    x0, x1, y0, y1 = max(xs.min() - m, 1), min(xs.max() + m, grid.shape[0] - 2), max(ys.min() - m, 1), min(ys.max() + m, grid.shape[1] - 2)
    zmin = int(np.nonzero(grid.any(axis=(0, 1)))[0].min())
    z0 = max(zmin - nz, 1)
    plate = np.zeros(grid.shape, bool)
    if forma == "redonda":
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        X, Y = np.ogrid[:grid.shape[0], :grid.shape[1]]
        disc = ((X - cx) / max((x1 - x0) / 2, 1)) ** 2 + ((Y - cy) / max((y1 - y0) / 2, 1)) ** 2 <= 1
        plate[:, :, z0:zmin + 1] = disc[:, :, None]
    else:
        plate[x0:x1 + 1, y0:y1 + 1, z0:zmin + 1] = True
    grid |= plate
    return a_malla(grid, lo, cell)


def cortar_base(V, F, altura=2.0, cell=None):
    """Corta por debajo `altura` mm sobre el punto más bajo: deja una cara plana de apoyo (útil en esferas y objetos redondeados)."""
    cell = cell or celda_para(V)
    grid, lo = voxelizar(V, F, cell)
    zmin = int(np.nonzero(grid.any(axis=(0, 1)))[0].min())
    grid[:, :, :zmin + max(1, int(round(altura / cell)))] = False
    return a_malla(grid, lo, cell)


def _disco(shape, cx, cy, r):
    X, Y = np.ogrid[:shape[0], :shape[1]]
    return (X - cx) ** 2 + (Y - cy) ** 2 <= r * r


def dividir(V, F, fraccion=0.5, espigas=True, cell=None):
    """Parte el objeto con un plano horizontal a esa fracción de su alto. Devuelve [(V, F, nombre)]: la pieza de abajo (con espigas) y la de arriba
    (con los huecos; ya apoya sobre la cara del corte)."""
    cell = cell or celda_para(V)
    grid, lo = voxelizar(V, F, cell, margen=4)
    zs = np.nonzero(grid.any(axis=(0, 1)))[0]
    zc = int(zs.min() + round((zs.max() - zs.min() + 1) * fraccion))
    zc = int(np.clip(zc, zs.min() + 2, zs.max() - 1))
    low, up = grid.copy(), grid.copy()
    low[:, :, zc:] = False
    up[:, :, :zc] = False
    nota = ""
    if espigas:
        seccion = grid[:, :, zc - 1] & grid[:, :, zc]
        ancho = min(np.ptp(np.nonzero(seccion.any(1))[0]) if seccion.any() else 0, np.ptp(np.nonzero(seccion.any(0))[0]) if seccion.any() else 0) * cell
        rp = float(np.clip(ancho * 0.12, 1.5, 4.0)) / cell
        sitios = []
        if ancho >= 8.0:
            n = int(math.ceil(rp + 1.5))
            core = erosion(np.repeat(seccion[:, :, None], 2 * n + 1, axis=2), rp + 1.5)[:, :, n]
            pts = np.argwhere(core)
            if len(pts):
                d0 = pts[((pts - pts.mean(0)) ** 2).sum(1).argmax()]
                d1 = pts[((pts - d0) ** 2).sum(1).argmax()]
                sitios = [d0] if (d1 == d0).all() else [d0, d1]
        largo = int(round((2 * rp * cell + 2.0) / cell))
        for cx, cy in sitios:
            peg = _disco(grid.shape, cx, cy, rp)
            hole = _disco(grid.shape, cx, cy, rp + 0.25 / cell)
            if zc + largo >= low.shape[2]:
                continue
            low[:, :, zc:zc + largo] |= peg[:, :, None]
            up[:, :, zc:zc + largo + 1] &= ~hole[:, :, None]
        nota = "con espigas" if sitios else "sin espigas (la sección es pequeña)"
    if not up.any() or not low.any():
        raise ValueError("El corte no divide el objeto: elige otra altura.")
    out = []
    for g, nombre in ((low, "pieza_1_abajo"), (up, "pieza_2_arriba")):
        Vp, Fp = a_malla(g, lo, cell)
        out.append((Vp, Fp, nombre))
    return out, nota


def procesar(V, F, cell=None, juntar=1.0, pared=None, vaciar=None, drenaje=False, plano=None, base=None, margen=3.0):
    """Todo el repaso de una pieza en una sola pasada (una voxelización y un solo remallado, que es lo que mejor conserva la forma):
    funde cuerpos (cierre de `juntar` mm), engrosa lo más fino que `pared` mm, vacía dejando paredes de `vaciar` mm (con agujero de drenaje si
    `drenaje`), corta una cara plana (`plano` mm) o añade una placa de `base` mm. Devuelve (V, F, lista de lo que hizo)."""
    cell = cell or celda_para(V)
    hecho = []
    nz = int(math.ceil((base or 0) / cell)) + 1
    grid, lo = voxelizar(V, F, cell, margen=int(math.ceil(juntar / cell)) + 4, extra_abajo=nz + 1 if base else 0)
    if juntar and juntar > 0:
        r = juntar / cell
        grid = erosion(dilatacion(grid, r), r)
    if pared:
        r = max(1.0, pared / 2.0 / cell)
        fino = delgado(grid, r)
        if fino.sum() > 0.001 * max(grid.sum(), 1):
            grid |= dilatacion(fino, r)
            hecho.append(f"engrosadas las partes más finas de {pared:.1f} mm")
    if plano:
        zmin = int(np.nonzero(grid.any(axis=(0, 1)))[0].min())
        grid[:, :, :zmin + max(1, int(round(plano / cell)))] = False
        hecho.append("cara plana de apoyo")
    if base:
        ox, oy = grid.any(axis=(1, 2)), grid.any(axis=(0, 2))
        xs, ys = np.nonzero(ox)[0], np.nonzero(oy)[0]
        m = int(round(margen / cell))
        x0, x1, y0, y1 = max(xs.min() - m, 1), min(xs.max() + m, grid.shape[0] - 2), max(ys.min() - m, 1), min(ys.max() + m, grid.shape[1] - 2)
        zmin = int(np.nonzero(grid.any(axis=(0, 1)))[0].min())
        z0 = max(zmin - (nz - 1), 1)
        grid[x0:x1 + 1, y0:y1 + 1, z0:zmin + 1] = True
        hecho.append(f"base de {base:.1f} mm")
    if vaciar:
        w = max(1.0, vaciar / cell)
        inner = erosion(grid, w)
        if inner.sum() > 0:
            zs = np.nonzero(inner.any(axis=(0, 1)))[0]
            hueco = inner.copy()
            if drenaje:
                xy = np.argwhere(inner[:, :, zs.min() + 1])
                if len(xy):
                    cx, cy = xy.mean(0)
                    rr = max(1.0, 2.0 / cell)
                    X, Y = np.ogrid[:grid.shape[0], :grid.shape[1]]
                    disco = (X - cx) ** 2 + (Y - cy) ** 2 <= rr * rr
                    hueco[:, :, :zs.min()] |= disco[:, :, None] & grid[:, :, :zs.min()]
                    hecho.append("agujero de drenaje de 4 mm")
            grid &= ~hueco
            hecho.append(f"vaciada con paredes de {vaciar:.1f} mm")
    Vn, Fn = a_malla(grid, lo, cell)
    return Vn, Fn, hecho
