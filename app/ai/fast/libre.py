"""Objetos libres: la IA monta cualquier objeto con piezas básicas (recetas conocidas o formas sueltas: cubo, cilindro, cono, esfera…) a partir
del texto, sin imágenes de referencia, y lo cambia después («ponlo azul», «más grande», «añade un cono encima», «quita la asa»).
Lo que no conoce no se descarta: se levanta una forma genérica con las medidas y colores pedidos y se avisa, para ir afinándola.

El objeto se guarda como malla en el JSON, junto con su descripción en «libre» (qué objetos, tamaños y colores lo componen), que es lo que
permite editarlo después sin perder nada."""
import copy
import math
import re
import unicodedata

import numpy as np

from app.ai.fast import colores, piezas as P, recetas as R
from app.ai.fast.programa import BASE, color_hex
from app.shape.spec.schema import SpecError

MEASURE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(centimetros?|cms?|milimetros?|mms?|metros?|mts?|m)\b")
HEX = re.compile(r"#[0-9a-f]{6}\b|#[0-9a-f]{3}\b")
ARTICLES = {"un", "una", "unos", "unas", "el", "la", "los", "las", "lo", "le", "me", "te", "se", "de", "del", "a", "al", "en", "para", "por", "que", "mi", "tu", "su", "este", "esta", "ese", "esa",
            "favor", "porfa", "gracias", "quiero", "necesito", "objeto", "modelo", "3d", "d", "algo", "cosa", "tipo", "como", "color", "es", "sea", "tenga", "tiene", "cuya", "cuyo"}
CREATE = {"hazme", "haz", "hacer", "crea", "crear", "creame", "genera", "generame", "dibuja", "dibujame", "modela", "modelame", "disena", "disename", "construye", "construyeme", "monta",
          "fabrica", "quiero", "necesito", "dame", "imprime", "imprimir", "diseno", "nuevo", "nueva", "otro", "otra"}
ADD = {"anade", "anadele", "agrega", "agregale", "pon", "ponle", "pone", "ponme", "mete", "suma", "incluye", "coloca", "anadir", "agregar", "poner"}
REMOVE = {"quita", "quitale", "elimina", "borra", "saca", "retira", "quitar", "eliminar", "borrar"}
CHANGE = {"cambia", "cambiale", "pinta", "pintalo", "pintala", "ponlo", "ponla", "colorea", "hazlo", "hazla", "haz", "convierte", "transforma", "modifica", "cambiar", "pintar"}
SIZES = {"gigante": 3.0, "enorme": 2.2, "inmenso": 2.5, "grande": 1.5, "grandes": 1.5, "mediano": 1.0, "pequeno": 0.6, "pequena": 0.6, "chico": 0.6, "chica": 0.6, "diminuto": 0.35,
         "minusculo": 0.35, "mini": 0.5, "enano": 0.5, "pequenos": 0.6, "pequenas": 0.6}
STRETCH = {"alto": (0.85, 1.4, 0.85), "alta": (0.85, 1.4, 0.85), "esbelto": (0.8, 1.3, 0.8), "bajo": (1.1, 0.65, 1.1), "baja": (1.1, 0.65, 1.1), "ancho": (1.4, 1, 1.4), "ancha": (1.4, 1, 1.4),
           "estrecho": (0.7, 1, 0.7), "estrecha": (0.7, 1, 0.7), "largo": (1, 1, 1.5), "larga": (1, 1, 1.5), "corto": (1, 1, 0.7), "corta": (1, 1, 0.7), "gordo": (1.3, 1, 1.3), "gorda": (1.3, 1, 1.3),
           "delgado": (0.7, 1, 0.7), "delgada": (0.7, 1, 0.7), "fino": (0.7, 1, 0.7), "fina": (0.7, 1, 0.7), "plano": (1.2, 0.5, 1.2), "plana": (1.2, 0.5, 1.2)}
MATERIAL = {"madera": "#a9763f", "metal": "#b4b9c2", "metalico": "#b4b9c2", "metalica": "#b4b9c2", "acero": "#aeb3bb", "hierro": "#6b7078", "piedra": "#8a8a90", "roca": "#8a8a90",
            "cristal": "#bfe3f2", "vidrio": "#bfe3f2", "ladrillo": "#a8503a", "cobre": "#b87333", "bronce": "#a97142", "cesped": "#5a9e3a", "arena": "#e3c98d", "hielo": "#bfe6f5",
            "carton": "#c9a46a", "ceramica": "#e8e4dc", "barro": "#b5603a", "goma": "#2a2a2e", "tela": "#c25b5b", "plastico": "#d0d4dc", "oro": "#d9a928", "plata": "#c4c8d0"}
RELATIONS = {"encima": "encima", "arriba": "encima", "sobre": "debajo", "debajo": "debajo", "bajo": "encima", "abajo": "debajo", "lado": "lado", "junto": "lado",
             "delante": "delante", "frente": "delante", "detras": "detras"}
DIMWORDS = {"alto": "alto", "alta": "alto", "altura": "alto", "ancho": "ancho", "ancha": "ancho", "anchura": "ancho", "largo": "fondo", "larga": "fondo", "largura": "fondo", "longitud": "fondo",
            "fondo": "fondo", "profundidad": "fondo", "radio": "radio", "diametro": "diametro", "grosor": "grosor", "espesor": "grosor", "lado": "lado"}
NAMEDCOLOR = {w: b for b, ws in colores.COL.items() for w in ws} | {w: tok for w, tok in colores.SPECIAL.items()}


def plain(text: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", text.lower().replace("ñ", "n")) if unicodedata.category(c) != "Mn")
    return t


def _forms(w):
    yield w
    if w.endswith("es"):
        yield w[:-2]
    if w.endswith("s"):
        yield w[:-1]


def _lookup(table, w):
    for f in _forms(w):
        if f in table:
            return table[f]
    return None


_RECIPE_WORD = {s: k for k, r in R.RECETAS.items() for s in r["sinonimos"]}


def receta_de(w):
    return _lookup(_RECIPE_WORD, w)


def prim_de(w):
    return _lookup(R.PRIMITIVAS, w) and next(f for f in _forms(w) if f in R.PRIMITIVAS)


def _num(s):
    return float(s.replace(",", "."))


def _meters(v, unit):
    return v * (0.01 if unit.startswith("c") else 0.001 if unit.startswith("mi") or unit.startswith("mm") else 1.0)


def _color_of(words, i, hexes):
    """(hex, tokens que consume) del color que empieza en words[i], o None."""
    w = words[i]
    if re.fullmatch(r"<h\d+>", w):
        k = int(w[2:-1])
        return (hexes[k], 1) if k < len(hexes) else None
    base = NAMEDCOLOR.get(w) or _lookup(NAMEDCOLOR, w)
    if base is None and w in MATERIAL and w not in ("roca",):
        return MATERIAL[w], 1
    if base is None:
        return None
    shade = ""
    if i + 1 < len(words) and words[i + 1] in ("claro", "clara", "oscuro", "oscura"):
        shade, used = "_claro" if words[i + 1].startswith("clar") else "_oscuro", 2
    elif i > 0 and words[i - 1] in ("claro", "clara", "oscuro", "oscura") and False:
        shade, used = "", 1
    else:
        used = 1
    name = base if "_" in base else base + shade
    try:
        return color_hex(name, hexes), used
    except SpecError:
        return None


CONNECTORS = [("encima", "de"), ("arriba", "de"), ("debajo", "de"), ("al", "lado", "de"), ("al", "lado"), ("junto", "a"), ("detras", "de"), ("delante", "de"), ("sobre",), ("bajo",), ("con",), ("sin",), ("y",), ("e",), ("tambien",)]


def tokenizar(text):
    """(palabras normalizadas con <h0>/<n0> en lugar de los literales, colores hex, medidas en m con su palabra clave)."""
    t = text.lower()
    hexes = []

    def h(m):
        s = m.group(0)
        hexes.append("#" + "".join(c * 2 for c in s[1:]) if len(s) == 4 else s)
        return f" <h{len(hexes) - 1}> "

    t = HEX.sub(h, t)
    t = plain(t)
    t = t.replace("a lado", "al lado")
    return re.findall(r"<h\d+>|\d+(?:[.,]\d+)?\s*(?:centimetros?|cms?|milimetros?|mms?|metros?|mts?|m)\b|[a-z_]+|\d+(?:[.,]\d+)?|[,;]", t), hexes


def _clausulas(tokens):
    """Parte las palabras en cláusulas: [(conector, [palabras])]. El conector es lo que une la cláusula con la anterior."""
    out, cur, conn, i = [], [], "", 0
    while i < len(tokens):
        hit = next((c for c in CONNECTORS if tuple(tokens[i:i + len(c)]) == c), None)
        if tokens[i] in (",", ";"):
            hit = (",",)
        if hit and (cur or hit in (("sin",),)):
            if cur:
                out.append((conn, cur))
            cur, conn, i = [], " ".join(hit), i + len(hit)
        elif hit:
            conn, i = " ".join(hit), i + len(hit)
        else:
            cur.append(tokens[i])
            i += 1
    if cur:
        out.append((conn, cur))
    return out


def _medidas(words):
    """({alto, ancho, fondo, radio, diametro, grosor, lado: m}, palabras sin las medidas). Una medida suelta es el tamaño (su mayor dimensión)."""
    dims, keep, i, used = {}, [], 0, set()
    meas = [(k, MEASURE.fullmatch(w.replace(" ", ""))) for k, w in enumerate(words)]
    for k, m in meas:
        if not m:
            continue
        val = _meters(_num(m.group(1)), m.group(2))
        key = None
        for j in range(k + 1, min(k + 4, len(words))):            # «5 cm de alto»
            if words[j] in DIMWORDS:
                key = DIMWORDS[words[j]]
                used.add(j)
                break
            if MEASURE.fullmatch(words[j].replace(" ", "")):
                break
        if key is None:
            for j in range(k - 1, max(k - 3, -1), -1):              # «alto de 5 cm»
                if words[j] in DIMWORDS and j not in used:
                    key = DIMWORDS[words[j]]
                    used.add(j)
                    break
        dims[key or "tamano"] = val                               # sin palabra de medida («de 40 mm»): la mayor dimensión del objeto
        used.add(k)
    return dims, [w for k, w in enumerate(words) if k not in used]


def _objeto_de_clausula(conn, words, hexes, prev):
    """Describe una cláusula: un objeto (receta, forma suelta o desconocido), o un ajuste del objeto anterior (parte, color, tamaño)."""
    dims, words = _medidas(words)
    obj = {"clave": None, "nombre": "", "dims": dims, "color": None, "partes": {}, "con": [], "sin": [], "rel": None, "factor": 1.0, "estira": [1, 1, 1], "desconocido": "", "conn": conn}
    # --- nombre del objeto
    for w in words:
        r = receta_de(w)
        if r:
            obj["clave"], obj["nombre"] = r, w
            break
    else:
        for w in words:
            p = prim_de(w)
            if p:
                obj["clave"], obj["nombre"] = "prim:" + p, w
                break
    parts = set()
    if obj["clave"] and obj["clave"] in R.RECETAS:
        parts = {_sing(x) for x in R.RECETAS[obj["clave"]]["partes"]} | {_sing(p.rol) for p in R.RECETAS[obj["clave"]]["f"](R.Opc())}
    # --- relación indicada dentro de la cláusula («taza encima»)
    for w in words:
        if w in RELATIONS and not (obj["clave"] is None and prev is not None and _sing(w) in parts):
            obj["rel"] = RELATIONS[w]
    # --- tamaños y formas
    for w in words:
        if w in SIZES:
            obj["factor"] *= SIZES[w]
        if w in STRETCH:
            obj["estira"] = [a * b for a, b in zip(obj["estira"], STRETCH[w])]
    # --- colores (a una parte si pegan con su nombre; si no, al objeto)
    i = 0
    while i < len(words):
        c = _color_of(words, i, hexes)
        if c:
            hx, used = c
            near = [words[j] for j in (i - 1, i + used) if 0 <= j < len(words)]
            part = next((_sing(x) for x in near if _sing(x) in parts and _sing(x) != "cuerpo"), None)
            if prev is not None and obj["clave"] is None:
                prevparts = {_sing(x) for x in _partes_de(prev)}
                part = part or next((_sing(x) for x in near if _sing(x) in prevparts), None)
            if part:
                obj["partes"][part] = hx
            else:
                obj["color"] = hx
            i += used
        else:
            i += 1
    # --- partes: «con asa», «sin tapa» (solo si no hay otro objeto nombrado en la cláusula)
    if obj["clave"] is None:
        cand = [_sing(w) for w in words if w not in ARTICLES]
        target = prev["clave"] if prev else None
        tparts = {_sing(x) for x in _partes_de(prev)} if prev else set()
        hit = [c for c in cand if c in tparts]
        if hit:
            if conn == "sin":
                obj["sin"] = hit
            else:
                obj["con"] = hit
            obj["ajuste"] = True
        else:
            rest = [w for w in words if w not in ARTICLES and w not in SIZES and w not in STRETCH and w not in RELATIONS and w not in CREATE | ADD | REMOVE | CHANGE
                    and _color_of([w], 0, hexes) is None and not re.fullmatch(r"<h\d+>|\d+(?:[.,]\d+)?", w) and w not in ("claro", "clara", "oscuro", "oscura", "mas", "muy", "menos", "doble", "mitad", "veces", "tan")]
            if rest and conn != "sin":
                obj["desconocido"] = rest[0]
                obj["nombre"] = rest[0]
                obj["clave"] = "prim:desconocido"
            else:
                obj["ajuste"] = True
    elif conn == "sin":
        obj["sin_objeto"] = True
    return obj


def _sing(w):
    w = plain(w)
    for f in _forms(w):
        if f != w and len(f) > 2:
            return f
    return w


def _partes_de(o):
    if o and o.get("clave") in R.RECETAS:
        return set(R.RECETAS[o["clave"]]["partes"]) | {p.rol for p in R.RECETAS[o["clave"]]["f"](R.Opc())}
    return set()


# ---------------------------------------------------------------- montaje ----------
def _piezas_objeto(o, modo):
    """Piezas del objeto ya con color y tamaño propios, apoyadas en y = 0 y centradas."""
    clave = o["clave"]
    if clave in R.RECETAS:
        rec = R.RECETAS[clave]
        pcs = [p.copia() for p in rec["f"](R.Opc(con=o.get("con", ()), sin=o.get("sin", ())))]
        quitar = {_sing(s) for s in o.get("sin", ())}
        pcs = [p for p in pcs if _sing(p.rol) not in quitar]
        main = o["color"] or rec["color"]
        for p in pcs:
            part = o["partes"].get(_sing(p.rol))
            if part:
                p.color = part
            elif p.color is None or (o["color"] and p.rol == "cuerpo" and clave not in ("persona",)):
                p.color = main
            elif o["color"] and p.rol in ("cuerpo",):
                p.color = main
        alto0 = rec["alto"]
    else:
        nombre = clave.split(":", 1)[1]
        d = o["dims"]
        r = d.get("radio")
        w = d.get("ancho") or d.get("lado") or d.get("diametro") or (2 * r if r else None)
        h = d.get("alto") or d.get("grosor") if nombre in ("plano", "placa", "lamina", "losa", "suelo") else d.get("alto")
        dp = d.get("fondo") or d.get("lado") or d.get("diametro") or (2 * r if r else None)
        base = o.get("base") or 0.2
        tam = d.get("tamano")
        if tam and not any(d.get(k) for k in ("ancho", "alto", "fondo", "radio", "diametro", "lado")):
            w = h = dp = tam
        w, h, dp = (w or base), (h or base), (dp or w or base)
        if nombre == "desconocido":
            pcs = [P.esfera("forma", w / 2, h / 2, dp / 2, nu=20, nv=12)]
            pcs[0].V = pcs[0].V + np.array([0, h / 2, 0])
        else:
            pcs = R.PRIMITIVAS[nombre](w, h, dp)
            for p in pcs:
                p.V = p.V + np.array([0, h / 2, 0])
        for p in pcs:
            p.color = o["color"] or "#b9b9c4"
        alto0 = None
    est = np.array(o["estira"]) * o["factor"]
    for p in pcs:
        p.V = p.V * est
    P.apoyar(pcs)
    d = o["dims"]
    if clave in R.RECETAS:
        r = d.get("radio")
        ancho = d.get("ancho") or d.get("diametro") or d.get("lado") or (2 * r if r else None)
        if d.get("tamano") and not any((d.get("alto"), ancho, d.get("fondo"), d.get("lado"))):
            lo, hi = P.caja_limites(pcs)
            ext = hi - lo
            largo = float(ext[1]) if ext[1] >= 0.5 * max(float(ext[0]), float(ext[2])) else float(ext.max())   # un objeto de pie se mide por su alto; uno plano (engranaje, plato) por su mayor lado
            k = d["tamano"] / max(largo, 1e-9)
            for p in pcs:
                p.V = p.V * k
            P.apoyar(pcs)
        else:
            P.escalar_a(pcs, alto=d.get("alto"), ancho=ancho, fondo=d.get("fondo") or d.get("lado"))
    return pcs


def _colocar(grupo, pcs, rel, prev_box):
    """Mueve `pcs` según la relación con el objeto anterior (su caja `prev_box`=(lo, hi))."""
    lo, hi = P.caja_limites(pcs)
    plo, phi = prev_box
    c = (plo + phi) / 2
    gap = 0.0
    if rel == "encima":
        d = np.array([c[0] - (lo[0] + hi[0]) / 2, phi[1] - lo[1] - gap, c[2] - (lo[2] + hi[2]) / 2])
    elif rel == "debajo":
        d = np.array([c[0] - (lo[0] + hi[0]) / 2, plo[1] - hi[1], c[2] - (lo[2] + hi[2]) / 2])
    elif rel == "delante":
        d = np.array([c[0] - (lo[0] + hi[0]) / 2, plo[1] - lo[1], phi[2] - lo[2] + 0.05 * (phi[2] - plo[2])])
    elif rel == "detras":
        d = np.array([c[0] - (lo[0] + hi[0]) / 2, plo[1] - lo[1], plo[2] - hi[2] - 0.05 * (phi[2] - plo[2])])
    else:                                                          # lado
        d = np.array([phi[0] - lo[0] + 0.1 * max(phi[0] - plo[0], 0.01), plo[1] - lo[1], c[2] - (lo[2] + hi[2]) / 2])
    for p in pcs:
        p.V = p.V + d
    return pcs


def montar(desc, modo="juego"):
    """(piezas del objeto completo, avisos) a partir de la descripción."""
    objs = desc["objetos"]
    todas, avisos, prev_box, prev = [], [], None, None
    for o in objs:
        o = dict(o)
        if prev is not None and o["clave"] and o["clave"].startswith("prim:") and not any(o["dims"].get(k) for k in ("ancho", "alto", "fondo", "radio", "diametro", "lado", "tamano")):
            lo, hi = prev_box
            e = hi - lo
            o["dims"] = {"ancho": float(e[0]) if o.get("rel") != "lado" else float(max(e) * 0.8), "fondo": float(e[2]) if o.get("rel") != "lado" else float(max(e) * 0.8),
                         "alto": float(e[1]) * 0.6 if o.get("rel") != "lado" else float(e[1])}
            if o["clave"] in ("prim:cono", "prim:piramide"):
                o["dims"]["alto"] = float(e[1]) * 0.8
        pcs = _piezas_objeto(o, modo)
        if o["clave"] == "prim:desconocido":
            avisos.append(f"No conozco «{o['desconocido']}»: he hecho una forma genérica con las medidas y colores que dijiste. Dime con qué formas se compone "
                          f"(«un cilindro con una esfera encima») o adjunta imágenes del objeto y lo hago bien.")
        if prev_box is not None:
            _colocar(todas, pcs, o.get("rel") or "lado", prev_box)
        todas += pcs
        prev_box = P.caja_limites(pcs)
        prev = o
    return todas, avisos


def _escala_global(pcs, desc, modo):
    f = float(desc.get("escala", 1.0))
    for p in pcs:
        p.V = p.V * f
    alto_pedido = desc.get("alto")
    if alto_pedido:
        P.escalar_a(pcs, alto=alto_pedido)
    elif modo == "impresion" and not any(o["dims"] for o in desc["objetos"]):                                       # sin medida: una pieza de impresora cabe en la mano
        lo, hi = P.caja_limites(pcs)
        if (hi - lo).max() > 0.15:
            P.escalar_a(pcs, alto=0.08 if (hi - lo)[1] >= (hi - lo).max() else None, ancho=None if (hi - lo)[1] >= (hi - lo).max() else 0.08)
    return pcs


def descripcion(texto):
    """Descripción {objetos:[...], escala, alto?} del texto, o None si no hay nada que construir."""
    tokens, hexes = tokenizar(texto)
    claus = _clausulas(tokens)
    objs, prev = [], None
    for conn, words in claus:
        o = _objeto_de_clausula(conn, words, hexes, prev)
        if o.get("ajuste") and prev is not None:                       # «con asa azul», «sin tapa»: ajusta el objeto anterior
            for k in ("con", "sin"):
                prev[k] = sorted(set(prev[k]) | set(o[k]))
            for k, v in o["partes"].items():
                prev["partes"][k] = v
            if o["color"] and not o["con"] and not o["sin"]:
                prev["color"] = o["color"]
            prev["dims"] = {**prev["dims"], **o["dims"]}
            continue
        if o["clave"] is None:
            continue
        if objs:
            o["rel"] = o["rel"] or {"con": "encima", "sin": "encima", "y": "lado", ",": "lado", "e": "lado", "tambien": "lado", "sobre": "debajo", "debajo de": "encima", "bajo": "encima",
                                    "encima de": "debajo", "arriba de": "debajo", "al lado de": "lado", "al lado": "lado", "junto a": "lado", "detras de": "delante", "delante de": "detras"}.get(o["conn"], "lado")
            if o["conn"] in ("sobre", "encima de", "arriba de") and not o["rel"] == "encima":
                o["rel"] = "debajo"
        objs.append(o)
        prev = o
    if not objs:
        return None
    for o in objs:
        for k in ("conn", "ajuste", "sin_objeto"):
            o.pop(k, None)
    desc = {"objetos": objs, "escala": 1.0}
    return desc


# ---------------------------------------------------------------- entrada de la IA ----------
def analiza(texto) -> dict:
    """Qué reconoce el motor libre en el texto: recetas, formas sueltas y palabras desconocidas."""
    tokens, hexes = tokenizar(texto)
    rec, prm = [], []
    for w in tokens:
        r = receta_de(w)
        if r:
            rec.append(r)
        elif prim_de(w):
            prm.append(prim_de(w))
    return {"recetas": rec, "formas": prm, "crear": any(w in CREATE for w in tokens), "editar": any(w in ADD | REMOVE | CHANGE for w in tokens), "tokens": tokens}


def color_hex_de(palabra):
    """Hex del color que nombra la palabra (o None)."""
    c = _color_of([palabra], 0, [])
    return c[0] if c else None


def es_libre(spec) -> bool:
    if spec and isinstance(spec.get("construccion"), dict):
        return True
    return bool(spec) and isinstance(spec.get("libre"), dict) and bool(spec["libre"].get("objetos"))


def _spec(desc, modo, nombre=None):
    pcs, avisos = montar(desc, modo)
    pcs = _escala_global(pcs, desc, modo)
    nombre = nombre or next((o["nombre"] for o in desc["objetos"] if o.get("nombre")), "objeto")
    nombre = re.sub(r"[^\w\- ]", "", nombre) or "objeto"
    spec = P.a_spec(pcs, nombre, {"libre": desc | {"modo": modo}})
    return spec, avisos


def _factor_pedido(tokens):
    """Factor de tamaño de «más grande», «el doble», «a la mitad», «x2»…"""
    t = " ".join(tokens)
    m = re.search(r"\bx\s*(\d+(?:[.,]\d+)?)\b", t)
    if m:
        return _num(m.group(1))
    if "doble" in tokens:
        return 2.0
    if "triple" in tokens:
        return 3.0
    if "mitad" in tokens:
        return 0.5
    if "mas" in tokens or "muy" in tokens or "bastante" in tokens or "un poco" in t:
        if any(w in tokens for w in ("grande", "grandes", "alto", "alta", "largo", "ancho", "gordo", "gigante", "enorme")):
            return 1.4 if "poco" not in tokens else 1.15
        if any(w in tokens for w in ("pequeno", "pequena", "bajo", "baja", "chico", "chica", "corto", "estrecho", "delgado", "fino", "mini")):
            return 0.7 if "poco" not in tokens else 0.87
    if "menos" in tokens and any(w in tokens for w in ("grande", "alto", "largo", "ancho")):
        return 0.7
    return None


def pedir(texto, spec, modo="juego", hexes=()):
    """(spec nuevo, cambios) del texto. Objeto nuevo, o cambio de uno libre ya hecho (color, tamaño, partes, añadir, quitar)."""
    from app.ai.fast import construir
    if construir.entiende(texto, spec):
        out = construir.pedir(texto, spec, modo)
        if out:
            return out
    info = analiza(texto)
    tokens = info["tokens"]
    nuevo = info["crear"] and (info["recetas"] or info["formas"] or not es_libre(spec))
    if es_libre(spec) and not (info["crear"] and not info["editar"] and (info["recetas"] or info["formas"])):
        out = _editar(texto, spec, modo)
        if out:
            return out
    desc = descripcion(texto)
    if not desc:
        raise SpecError("No he entendido qué objeto quieres. Dime por ejemplo «una taza roja», «un cilindro azul con un cono encima» o adjunta imágenes.")
    dims = [d for o in desc["objetos"] for d in o["dims"].values()]
    spec2, avisos = _spec(desc, modo)
    cambios = ["objeto montado con piezas: " + ", ".join(o["nombre"] or o["clave"] for o in desc["objetos"])] + avisos
    return spec2, cambios


def _editar(texto, spec, modo):
    """Cambios sobre un objeto libre: devuelve (spec, cambios) o None si el texto no es un cambio que sepa hacer."""
    desc = copy.deepcopy(spec["libre"])
    tokens, hexes = tokenizar(texto)
    cambios = []
    verbs = set(tokens)
    claus = _clausulas(tokens)
    objs = desc["objetos"]
    # quitar un objeto o una parte
    if verbs & REMOVE or any(c == "sin" for c, _ in claus):
        for w in tokens:
            if w in ARTICLES or w in REMOVE or w in ("sin", "con"):
                continue
            part = _sing(w)
            hit = next((o for o in objs if o.get("nombre") and _sing(o["nombre"]) == part), None)
            if hit and len(objs) > 1:
                objs.remove(hit)
                cambios.append(f"quito {hit['nombre']}")
                continue
            for o in objs:
                if part in {_sing(x) for x in _partes_de(o)} and part != "cuerpo":
                    o["sin"] = sorted(set(o.get("sin", [])) | {part})
                    cambios.append(f"quito {w}")
        if cambios:
            spec2, avisos = _spec(desc, desc.get("modo", modo), spec.get("nombre"))
            return spec2, cambios + avisos
    # añadir otro objeto (o una parte opcional)
    if verbs & ADD:
        sub = descripcion(" ".join(t for t in tokens if t not in ADD))
        if sub:
            for o in sub["objetos"]:
                o["rel"] = o["rel"] or "encima"
                tgt = objs[-1]
                if o["clave"] in R.RECETAS or o["clave"].startswith("prim:"):
                    objs.append(o)
                    cambios.append(f"añado {o['nombre']}")
            if cambios:
                spec2, avisos = _spec(desc, desc.get("modo", modo), spec.get("nombre"))
                return spec2, cambios + avisos
    # colores y tamaños
    tmp = [_objeto_de_clausula(c, w, hexes, objs[-1]) for c, w in claus] if claus else []
    touched = False
    for t in tmp:
        sel = [o for o in objs if t.get("nombre") and _sing(o.get("nombre", "")) == _sing(t["nombre"])] or objs
        if t["partes"]:
            for o in objs:
                if set(t["partes"]) & {_sing(x) for x in _partes_de(o)} or o is objs[0]:
                    o["partes"] = {**o.get("partes", {}), **t["partes"]}
            cambios.append("color de " + ", ".join(t["partes"]))
            touched = True
        if t["color"]:
            for o in sel:
                o["color"] = t["color"]
                for k in list(o.get("partes", {})):
                    pass
            cambios.append(f"color {t['color']}")
            touched = True
        if t["dims"]:
            if t["clave"] and t["clave"].startswith("prim:desconocido") or not t["clave"] or t["clave"] == objs[0]["clave"]:
                desc["alto"] = t["dims"].get("alto") or desc.get("alto")
                if t["dims"].get("tamano"):
                    desc.pop("alto", None)
                    for k in ("alto", "ancho", "fondo", "radio", "diametro", "lado"):
                        objs[0]["dims"].pop(k, None)
                for k, v in t["dims"].items():
                    if k != "alto":
                        objs[0]["dims"][k] = v
                cambios.append("medidas nuevas")
                touched = True
    f = _factor_pedido(tokens)
    if f and not touched:
        desc["escala"] = float(desc.get("escala", 1.0)) * f
        desc.pop("alto", None)
        cambios.append(f"tamaño ×{f:g}")
        touched = True
    if "mas" in tokens or "menos" in tokens:
        for w in tokens:
            if w in STRETCH and objs:
                objs[0]["estira"] = [a * b for a, b in zip(objs[0]["estira"], STRETCH[w])]
                cambios.append("proporciones")
                touched = True
                break
    if not touched:
        return None
    spec2, avisos = _spec(desc, desc.get("modo", modo), spec.get("nombre"))
    return spec2, cambios + avisos
