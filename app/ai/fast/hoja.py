"""Hojas con varias vistas: una sola imagen (en fila, en cuadrícula, con textos y rejilla de fondo) o un solo JSON que trae las vistas del objeto.
`separar` recorta cada vista de una imagen y averigua cuál es cuál por la coherencia de sus medidas (frente y detrás miden lo mismo, los laterales
comparten altura, el fondo de arriba es el ancho del lateral…); `desde_json` entiende los JSON con las vistas dentro."""
import base64
import binascii
import itertools
import json
import re
import tempfile
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image

from app.shape.spec.schema import FORMAT, SpecError
from app.utils.mask_util import border, dilate, erode, flood, label

VISTAS = ("frente", "izquierda", "arriba", "detras", "abajo", "derecha")     # de la más a la menos habitual en una hoja
MIN_AREA = 0.003                                                              # fracción mínima de la hoja para ser una vista (los textos y la rejilla no llegan)
MAX_SIDE = 700


def _fondo(a):
    """Máscara del fondo: color del borde, blanco/gris pálido (rejilla) o transparente."""
    ring = np.concatenate([a[:2].reshape(-1, 3), a[-2:].reshape(-1, 3), a[:, :2].reshape(-1, 3), a[:, -2:].reshape(-1, 3)])
    bgc = np.median(ring, axis=0)
    dist = np.sqrt(((a - bgc) ** 2).sum(-1))
    mx, mn = a.max(-1), a.min(-1)
    return (dist < 38) | ((mn > 205) & (mx - mn < 40))


def cajas(im: Image.Image):
    """[(x0, y0, x1, y1, máscara de la vista a resolución completa)] de cada objeto separado de la hoja, en orden de lectura (por filas)."""
    rgba = im.convert("RGBA")
    k = max(1, int(np.ceil(max(rgba.size) / MAX_SIDE)))
    small = rgba.resize((max(1, rgba.width // k), max(1, rgba.height // k)), Image.BILINEAR)
    arr = np.asarray(small).astype(np.float32)
    alpha = arr[..., 3]
    bg = (alpha < 128) if (alpha < 200).mean() > 0.02 else _fondo(arr[..., :3])
    fg = ~bg
    fg = erode(fg, 1) if min(fg.shape) > 60 else fg                   # quita líneas finas (rejilla, texto)
    fg = dilate(fg, 1)
    gap = max(1, int(0.006 * max(fg.shape)))
    lab0, n0 = label(fg, diagonal=True)                                   # los textos y las rayas sueltas no unen vistas: se quitan antes de agrupar
    sz0 = np.bincount(lab0.ravel(), minlength=n0 + 1)
    big = np.isin(lab0, [i for i in range(1, n0 + 1) if sz0[i] >= 0.002 * lab0.size])
    lab, n = label(dilate(big, gap), diagonal=True)
    if n == 0:
        return []
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    comps = []
    for i in range(1, n + 1):
        if sizes[i] < MIN_AREA * lab.size:
            continue
        m = (lab == i) & fg
        ys, xs = np.nonzero(m)
        if len(xs) < 40:
            continue
        comps.append((xs.min(), ys.min(), xs.max(), ys.max(), i))
    if not comps:
        return []
    med = np.median([c[3] - c[1] for c in comps])                        # orden de lectura: por filas (alturas parecidas = misma fila)
    comps.sort(key=lambda c: (round((c[1] + c[3]) / 2 / max(med, 1)), c[0]))
    out = []
    for x0, y0, x1, y1, i in comps:
        m = (lab == i) & fg
        filled = ~flood(border(m.shape), ~m)                              # rellena huecos cerrados (ojos, interior)
        full = np.asarray(Image.fromarray((filled * 255).astype(np.uint8)).resize(rgba.size, Image.NEAREST)) > 127
        fy, fx = np.nonzero(full)
        if len(fx) < 80:
            continue
        out.append((int(fx.min()), int(fy.min()), int(fx.max()) + 1, int(fy.max()) + 1, full))
    return out


def _coste(asig, dims):
    """Cuánto desentonan las medidas de las vistas asignadas ({vista: (ancho, alto)}); 0 = perfectamente coherentes."""
    c = 0.0
    rel = lambda a, b: abs(a - b) / max(a, b, 1e-9)
    pares = [("frente", "detras", 0, 0), ("frente", "detras", 1, 1), ("izquierda", "derecha", 0, 0), ("izquierda", "derecha", 1, 1),
             ("frente", "izquierda", 1, 1), ("frente", "derecha", 1, 1), ("detras", "izquierda", 1, 1), ("detras", "derecha", 1, 1),
             ("arriba", "frente", 0, 0), ("arriba", "detras", 0, 0), ("abajo", "frente", 0, 0), ("abajo", "detras", 0, 0),
             ("arriba", "izquierda", 1, 0), ("arriba", "derecha", 1, 0), ("abajo", "izquierda", 1, 0), ("abajo", "derecha", 1, 0), ("arriba", "abajo", 0, 0), ("arriba", "abajo", 1, 1)]
    for a, b, ia, ib in pares:
        if a in asig and b in asig:
            c += rel(dims[asig[a]][ia], dims[asig[b]][ib])
    return c


def nombrar(dims):
    """{vista: índice de objeto} que mejor casa con las medidas (ancho, alto) de los objetos, dados en orden de lectura."""
    n = len(dims)
    if n < 2 or n > len(VISTAS):
        return {}
    habitual = VISTAS[:n]
    best, best_cost = None, 1e9
    for vistas in itertools.combinations(VISTAS, n):
        extra = sum(1 for v in vistas if v not in habitual) * 0.15
        for perm in itertools.permutations(range(n)):
            asig = dict(zip(vistas, perm))
            orden = sum(1 for i in range(n) for j in range(i + 1, n) if VISTAS.index(vistas[i]) > VISTAS.index(vistas[j]) and perm[i] < perm[j]) * 0.0
            desorden = sum(1 for i in range(n) for j in range(i + 1, n) if perm[i] > perm[j]) * 0.03
            cost = _coste(asig, dims) + extra + desorden + orden
            if cost < best_cost - 1e-9:
                best, best_cost = asig, cost
    return best or {}


def separar(im: Image.Image):
    """[(vista, imagen RGBA recortada con transparencia, (ancho_px, alto_px) a la escala de la hoja)] de una hoja con varias vistas
    (en fila, columna o cuadrícula); [] si la imagen no parece una hoja."""
    objs = cajas(im)
    if len(objs) < 2 or len(objs) > len(VISTAS):
        return []
    dims = [(x1 - x0, y1 - y0) for x0, y0, x1, y1, _ in objs]
    asig = nombrar(dims)
    if not asig:
        return []
    rgb = np.asarray(im.convert("RGB"))
    out = []
    for vista in sorted(asig, key=lambda v: VISTAS.index(v)):
        x0, y0, x1, y1, full = objs[asig[vista]]
        sl = (slice(y0, y1), slice(x0, x1))
        rgba = np.dstack([rgb[sl], (full[sl] * 255).astype(np.uint8)])
        out.append((vista, Image.fromarray(rgba, "RGBA"), (rgba.shape[1], rgba.shape[0])))
    return out


# ---------------------------------------------------------------- JSON con las vistas ----------
ALIAS = {"frente": "frente", "front": "frente", "frontal": "frente", "delante": "frente", "detras": "detras", "atras": "detras", "back": "detras", "trasera": "detras", "posterior": "detras",
         "izquierda": "izquierda", "izq": "izquierda", "left": "izquierda", "derecha": "derecha", "der": "derecha", "right": "derecha", "lateral": "derecha", "side": "derecha", "perfil": "derecha",
         "arriba": "arriba", "top": "arriba", "superior": "arriba", "cenital": "arriba", "abajo": "abajo", "bottom": "abajo", "inferior": "abajo"}


def _vista(k):
    t = "".join(c for c in unicodedata.normalize("NFD", str(k).lower().replace("ñ", "n")) if c.isalpha())
    return ALIAS.get(t) or next((v for a, v in ALIAS.items() if len(a) >= 4 and a in t), None)


def _imagen_de(val, carpeta: Path, nombre):
    """Guarda una imagen que viene en el JSON (data URI o base64) y devuelve su ruta; si es una ruta existente, la devuelve tal cual."""
    if not isinstance(val, str):
        return None
    s = val.strip()
    if len(s) < 4096 and Path(s).suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".svg", ".gif", ".tif", ".tiff") and Path(s).exists():
        return str(s)
    m = re.match(r"data:image/(\w+);base64,(.*)", s, re.S)
    ext, b64 = (("." + m.group(1).replace("jpeg", "jpg")), m.group(2)) if m else (".png", s)
    try:
        raw = base64.b64decode(b64, validate=False)
    except (binascii.Error, ValueError):
        return None
    if len(raw) < 64 or not (raw[:4] in (b"\x89PNG", b"RIFF") or raw[:3] == b"\xff\xd8\xff" or raw[:2] == b"BM" or raw[:3] == b"GIF"):
        return None
    p = carpeta / f"{nombre}{ext}"
    p.write_bytes(raw)
    return str(p)


def _capas_de(val, medidas, textura):
    """Capas de una vista dada como lista de puntos [[x, y], …] (0‒1 del tamaño de la vista, o metros)."""
    if isinstance(val, dict) and "capas" in val:
        return val
    pts = val.get("puntos") if isinstance(val, dict) else val
    if not (isinstance(pts, list) and len(pts) >= 3 and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in pts)):
        return None
    arr = np.array(pts, float)
    w, h = medidas
    if arr.max() <= 1.0 + 1e-9:
        arr = arr * np.array([w, h])
    return {"capas": [{"textura": textura, "forma": "poligono", "puntos": [[round(float(x), 5), round(float(y), 5)] for x, y in arr], "silueta": True}]}


def desde_json(data, carpeta=None):
    """(spec o None, [rutas de imágenes], avisos) de un JSON con varias vistas. Formas admitidas:
    - un objeto de JanusApp (formato «janus.objeto/1») → se devuelve tal cual;
    - un JSON sin «formato» con «vistas»: {…} (capas o puntos por vista) y, si se quiere, «medidas_m», «texturas», «nombre»;
    - un JSON con las vistas sueltas en la raíz ({"frente": …, "lateral": …}) o con «imagenes»: {"frente": base64|ruta|data URI, …};
    - un JSON con una sola imagen («imagen» / «hoja»: base64, data URI o ruta) con todas las vistas: se separa como cualquier hoja."""
    avisos = []
    if not isinstance(data, dict):
        raise SpecError("El JSON debe ser un objeto con las vistas ({\"frente\": …, \"lateral\": …}).")
    if data.get("formato") == FORMAT:
        return data, [], avisos
    carpeta = Path(carpeta or tempfile.mkdtemp(prefix="janus_hoja_"))
    carpeta.mkdir(parents=True, exist_ok=True)
    cont = data.get("vistas") if isinstance(data.get("vistas"), dict) else data.get("imagenes") if isinstance(data.get("imagenes"), dict) else None
    sueltas = cont if cont is not None else {k: v for k, v in data.items() if _vista(k)}
    rutas = []
    for k in ("hoja", "imagen", "image", "sheet"):                      # una imagen con todas las vistas
        if isinstance(data.get(k), str):
            p = _imagen_de(data[k], carpeta, "hoja")
            if p:
                rutas.append(p)
                avisos.append("El JSON trae una imagen con varias vistas: la separo.")
    views = {}
    for k, v in sueltas.items():
        vista = _vista(k)
        if not vista:
            avisos.append(f"No sé qué vista es «{k}» (usa frente, detras, izquierda, derecha, arriba, abajo).")
            continue
        p = _imagen_de(v, carpeta, vista) if isinstance(v, str) else None
        if p:
            rutas.append(p)
        else:
            views[vista] = v
    if not views:
        if rutas:
            return None, rutas, avisos
        raise SpecError("No encuentro vistas en el JSON: pon «vistas» con «frente», «izquierda»… (capas o listas de puntos) o «imagenes» con las imágenes (base64 o ruta).")
    med = data.get("medidas_m") if isinstance(data.get("medidas_m"), dict) else {}
    ancho, alto, fondo = (float(med.get(k, d)) for k, d in (("ancho", 0.3), ("alto", 0.3), ("fondo", 0.2)))
    tex = dict(data["texturas"]) if isinstance(data.get("texturas"), dict) and data["texturas"] else {"base": {"color": "#b9b9c4"}}
    t0 = next(iter(tex))
    dims = {"frente": (ancho, alto), "detras": (ancho, alto), "izquierda": (fondo, alto), "derecha": (fondo, alto), "arriba": (ancho, fondo), "abajo": (ancho, fondo)}
    out = {}
    for vista, val in views.items():
        capas = _capas_de(val, dims[vista], t0)
        if capas is None:
            avisos.append(f"La vista «{vista}» no es una lista de puntos ni tiene «capas»: la ignoro.")
            continue
        out[vista] = capas
    if not out:
        raise SpecError("Ninguna vista del JSON se puede usar.")
    spec = {"formato": FORMAT, "nombre": str(data.get("nombre") or "objeto"), "medidas_m": {"ancho": ancho, "alto": alto, "fondo": fondo}, "texturas": tex, "vistas": out, "marcas": data.get("marcas") or {}}
    if "redondeo" in data:
        spec["redondeo"] = data["redondeo"]
    avisos.append("Vistas del JSON: " + ", ".join(out))
    return spec, rutas, avisos
