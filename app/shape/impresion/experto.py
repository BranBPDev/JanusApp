"""Experto en impresión 3D: de lo que se pide («una taza», «flexible», «hueca», «para exterior», «mi impresora es una Ender 3») decide solo cómo
dejar la pieza para que salga bien (sólida, hueca, engrosada, con base, orientada, dividida si no cabe) y qué ajustes usar en el laminador.
No hay menús: el usuario habla y la pieza sale preparada; el informe cuenta qué se hizo y por qué."""
import math
import re

import numpy as np

from app.ai.fast import libre
from app.shape.impresion import malla, voxel

IMPRESORAS = {  # nombre -> cama (ancho, fondo, alto) mm
    "ender 3": (220, 220, 250), "ender3": (220, 220, 250), "ender 5": (220, 220, 300), "ender 3 v2": (220, 220, 250), "ender 3 s1": (220, 220, 270), "cr-10": (300, 300, 400), "cr10": (300, 300, 400),
    "prusa mk3": (250, 210, 210), "prusa mk4": (250, 210, 220), "prusa mini": (180, 180, 180), "bambu": (256, 256, 256), "p1p": (256, 256, 256), "p1s": (256, 256, 256), "x1": (256, 256, 256), "a1 mini": (180, 180, 180),
    "anycubic kobra": (220, 220, 250), "elegoo neptune": (220, 220, 250), "creality k1": (220, 220, 250), "voron": (300, 300, 300),
}
CLAVES = {  # palabra normalizada -> rasgo de la impresión
    "flexible": "flexible", "flexibles": "flexible", "elastico": "flexible", "elastica": "flexible", "goma": "flexible", "gomoso": "flexible", "blando": "flexible", "blanda": "flexible", "tpu": "flexible", "tpe": "flexible",
    "solido": "solido", "solida": "solido", "macizo": "solido", "maciza": "solido", "resistente": "funcional", "duro": "funcional", "dura": "funcional", "funcional": "funcional", "mecanico": "funcional", "mecanica": "funcional",
    "hueco": "hueco", "hueca": "hueco", "vacio": "hueco", "vacia": "hueco", "ligero": "hueco", "ligera": "hueco", "aligerado": "hueco", "aligerada": "hueco",
    "resina": "resina", "sla": "resina", "dlp": "resina", "articulado": "articulado", "articulada": "articulado", "movil": "articulado", "bisagra": "articulado",
    "exterior": "exterior", "intemperie": "exterior", "sol": "exterior", "uv": "exterior", "agua": "exterior", "detalle": "detalle", "detallado": "detalle", "miniatura": "detalle", "figura": "detalle", "figurita": "detalle",
    "soportes": "soportes", "soporte": "soportes", "pla": "pla", "petg": "petg", "abs": "abs", "asa": "asa", "nylon": "nylon",
}
SOLO_AJUSTE = set(CLAVES) | {"hazla", "hazlo", "ponla", "ponlo", "quiero", "que", "sea", "sean", "para", "imprimir", "imprime", "impresion", "impresora", "mi", "es", "una", "un", "de", "la", "el", "muy", "bastante", "y", "con", "sin",
                              "cama", "tamano", "mm", "cm", "x", "por", "tiene", "tengo", "usar", "uso", "usa", "material", "filamento", "mas", "menos", "algo", "pieza", "objeto", "modelo", "lo", "en", "a", "se", "me", "te", "su", "no", "si"}


def intencion(texto, previa=None):
    """Intención de impresión acumulada: {rasgos:[…], material, cama:[x,y,z]}; cada mensaje añade o cambia lo anterior."""
    t = libre.plain(texto)
    it = {"rasgos": list((previa or {}).get("rasgos", [])), "material": (previa or {}).get("material"), "cama": (previa or {}).get("cama")}
    it["medida"] = bool((previa or {}).get("medida")) or bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:mm|cm|m|metros?)\b", t) and not re.search(r"cama|impresora", t))
    for w in re.findall(r"[a-z0-9]+", t):
        r = CLAVES.get(w)
        if not r:
            continue
        if r in ("pla", "petg", "abs", "asa", "nylon"):
            it["material"] = r
        elif r not in it["rasgos"]:
            it["rasgos"].append(r)
    if re.search(r"\b(no|sin)\s+(hueco|hueca|vaci)", t) or re.search(r"\b(solido|solida|macizo|maciza)\b", t):
        it["rasgos"] = [r for r in it["rasgos"] if r != "hueco"]
    if re.search(r"\b(no|sin)\s+soportes?\b", t):
        it["rasgos"] = [r for r in it["rasgos"] if r != "soportes"] + ["sin_soportes"]
    for nombre, cama in sorted(IMPRESORAS.items(), key=lambda kv: -len(kv[0])):
        if re.search(r"\b" + re.escape(nombre) + r"\b", t):
            it["cama"] = list(cama)
            break
    m = re.search(r"(\d{2,4})\s*(?:x|por)\s*(\d{2,4})(?:\s*(?:x|por)\s*(\d{2,4}))?\s*(?:mm)?", t)
    if m and ("cama" in t or "impresora" in t or "volumen" in t):
        a, b, c = int(m.group(1)), int(m.group(2)), int(m.group(3) or m.group(1))
        it["cama"] = [a, b, c]
    elif re.search(r"cama\s+(?:de\s+)?(\d{2,4})\b", t):
        a = int(re.search(r"cama\s+(?:de\s+)?(\d{2,4})\b", t).group(1))
        it["cama"] = [a, a, a]
    return it


def es_solo_ajuste(texto):
    """¿El mensaje solo cambia cómo se imprime («hazla flexible», «mi impresora es una Ender 3») y no el objeto?"""
    t = libre.plain(texto)
    ws = [w for w in re.findall(r"[a-z]+", t)]
    resto = [w for w in ws if w not in SOLO_AJUSTE and len(w) > 2]
    for nombre in IMPRESORAS:
        if nombre in t:
            resto = [w for w in resto if w not in nombre.split()]
    return not resto and any(CLAVES.get(w) for w in ws) or (not resto and bool(re.search(r"impresora|cama", t)))


# ------------------------------------------------------------------ decisiones ----------
def parametros(it):
    r = set(it.get("rasgos", []))
    mat = it.get("material")
    flex = "flexible" in r
    p = {"material": mat or ("tpu" if flex else "petg" if ({"exterior", "funcional"} & r) else "pla"), "pared": 1.2, "vaciar": None, "drenaje": False, "capa": 0.2, "relleno": 15, "perimetros": 3,
         "soportes": "soportes" in r, "adhesion": "falda", "cama": tuple(it.get("cama") or malla.CAMA_DEFECTO)}
    if "funcional" in r:
        p.update(pared=1.6, relleno=40, perimetros=4)
    if "exterior" in r and not mat:
        p["material"] = "asa" if "detalle" not in r else "petg"
    if flex:
        p.update(pared=1.6, relleno=15, perimetros=3, capa=0.2, adhesion="falda")
    if "detalle" in r:
        p.update(pared=0.8, capa=0.12, relleno=15)
    if "resina" in r:
        p.update(pared=0.8, capa=0.05, relleno=100, material="resina", vaciar=2.0, drenaje=True)
    if "hueco" in r and not flex:
        p["vaciar"] = 2.0 if "resina" not in r else 2.0
        p["drenaje"] = True
    return p


def preparar(piezas, it, explicito=False):
    """(piezas nuevas, pasos hechos, notas). `piezas`: [(nombre, V mm Z arriba, F)] (una sola al empezar). Decide y aplica todo el repaso."""
    p = parametros(it)
    cama = p["cama"]
    pasos, notas = [], []
    nombre, V, F = piezas[0]
    rep = malla.analizar(V, F, cama, p["pared"], detalle=False)
    c = rep["cifras"]
    # 1) tamaño: si no cabe, se reduce (o se divide si el tamaño lo pidió el usuario)
    ext = V.max(0) - V.min(0)
    cabe = all(ext[i] <= cama[i] for i in range(3))
    partir_z = (not cabe) and explicito and ext[0] <= cama[0] and ext[1] <= cama[1]
    if not cabe:
        if partir_z:
            pasos.append(f"mide {ext[0]:.0f}×{ext[1]:.0f}×{ext[2]:.0f} mm y no cabe en tu cama ({cama[0]:.0f}×{cama[1]:.0f}×{cama[2]:.0f}): se divide en piezas")
        else:
            (nombre, V, F), = malla.encajar([(nombre, V, F)], cama)[0]
            pasos.append("reducida para que quepa en tu cama")
    # 2) orientación: la que menos soportes necesite
    if not partir_z:
        V, F, _t = malla.orientar(V, F)
    c = malla.estadisticas(V, F)
    # 3) apoyo: cara plana si es redondeada, base si no
    plano = base = None
    if c["area_apoyo_mm2"] < 40:
        alto = float(V[:, 2].max() - V[:, 2].min())
        if "detalle" not in it.get("rasgos", []) and alto > 10:
            ancho = float(max(V[:, 0].max() - V[:, 0].min(), V[:, 1].max() - V[:, 1].min()))
            if ancho > 0 and alto / ancho < 1.6 and (c["tamano_mm"][2] > 5):
                plano = max(1.0, min(0.04 * alto, 3.0))
            else:
                base = 1.6 if p["material"] != "tpu" else 1.2
        else:
            base = 1.2
    # 4) hueco: lo pide el usuario, o es muy grande y no es funcional ni flexible
    vaciar = p["vaciar"]
    vol = abs(c["volumen_cm3"])
    if vaciar is None and not partir_z and vol > 300 and not ({"funcional", "flexible", "solido", "detalle"} & set(it.get("rasgos", []))):
        vaciar, p["drenaje"] = 2.0, False
        notas.append(f"pieza grande ({vol:.0f} cm³): la dejo hueca; con relleno del laminador también valdría")
    if vaciar and (min(ext) < vaciar * 4 or partir_z):
        vaciar = None
    V2, F2, hecho = voxel.procesar(V, F, pared=p["pared"], vaciar=vaciar, drenaje=p["drenaje"], plano=plano, base=base)
    V2, F2 = malla.asentar(V2, F2)
    pasos += ["fundidos todos los cuerpos en un solo sólido cerrado"] + hecho
    if not partir_z:
        pasos.insert(1 if not cabe else len(pasos) - len(hecho) - 1, "girada sobre la cara que menos soportes necesita")
    out = [(nombre, V2, F2)]
    # 5) si sigue sin caber en altura se parte en horizontal con espigas
    e2 = V2.max(0) - V2.min(0)
    if e2[2] > cama[2] and e2[0] <= cama[0] and e2[1] <= cama[1]:
        out = partir(V2, F2, cama[2])
        pasos.append(f"partida en {len(out)} piezas con espigas y huecos para pegarlas")
    elif e2[0] > cama[0] or e2[1] > cama[1] or e2[2] > cama[2]:
        out, _aviso = malla.encajar(out, cama)
        notas.append("no cabía ni partiéndola: la he reducido")
    final = malla.analizar(out[0][1], out[0][2], cama, p["pared"], detalle=False)
    notas += consejos(p, final["cifras"], plano, base, vaciar, it)
    return out, pasos, notas


def partir(V, F, alto_max, n=1):
    """Corta en horizontal tantas veces como haga falta para que cada trozo quepa en `alto_max` mm."""
    h = float(V[:, 2].max() - V[:, 2].min())
    if h <= alto_max * 0.97 or n > 6:
        return [(f"pieza_{n}", V, F)]
    (v1, f1, _a), (v2, f2, _b) = voxel.dividir(V, F, min(0.9 * alto_max / h, 0.85), True)[0]
    v2, f2 = malla.asentar(v2, f2)
    v1, f1 = malla.asentar(v1, f1)
    return [(f"pieza_{n}", v1, f1)] + partir(v2, f2, alto_max, n + 1)


def consejos(p, c, plano, base, vaciar, it):
    """Ajustes recomendados para el laminador, deducidos de la pieza y de lo pedido."""
    r = set(it.get("rasgos", []))
    out = [f"Material: {p['material'].upper()} · altura de capa {p['capa']:.2f} mm · {p['perimetros']} perímetros · relleno {p['relleno']} %"]
    if p["material"] == "tpu":
        out.append("Flexible: imprime despacio (20–30 mm/s), sin retracción o muy corta, extrusor directo si puedes, y sécalo antes; mejor sin soportes")
    if p["material"] in ("petg", "asa", "abs"):
        out.append("Para exterior/uso real: cama a 70–85 °C, sin ventilador en las primeras capas" + (" y cámara cerrada (ABS/ASA)" if p["material"] in ("abs", "asa") else ""))
    if p["material"] == "pla" and "exterior" in r:
        out.append("El PLA se deforma con el sol (≈55 °C): para exterior es mejor PETG o ASA")
    voladizo = c.get("voladizo_pct", 0)
    if p["soportes"] or voladizo > 12:
        out.append(f"Voladizos de {voladizo:.0f} %: activa soportes de árbol/normales solo bajo lo que supere 45°")
    elif "sin_soportes" in r or voladizo <= 12:
        out.append("No necesita soportes")
    if base:
        out.append(f"He añadido una base de {base:.1f} mm; en el laminador usa borde (brim) de 3–5 mm si la pieza es alta y estrecha")
    elif plano:
        out.append("La pieza apoya sobre una cara plana creada a propósito: imprime con falda y buena adhesión de la primera capa")
    if vaciar:
        out.append(f"Hueca con paredes de {vaciar:.1f} mm" + (": tiene un agujero de 4 mm en la base para drenar" if p["drenaje"] else "") + "; en el laminador pon relleno 0–10 %")
    if "articulado" in r:
        out.append("Partes móviles: deja 0,3–0,4 mm de holgura entre piezas y píntalas por separado; imprímelas en la orientación que no las pegue")
    if "detalle" in r:
        out.append("Detalle fino: boquilla de 0,25–0,4 mm, capa de 0,12 mm y velocidad baja; si es una figura, resina da mejor acabado")
    if p["material"] == "resina":
        out.append("Resina: inclínala unos 30–45° y añade soportes finos; el agujero de drenaje evita que se quede vacío con vacío")
    return out
