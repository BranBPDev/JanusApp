"""Construcción por partes: la IA entiende una descripción («una esfera con la mitad de arriba azul y la de abajo blanca, una banda negra en el
centro y un botón blanco al frente») y la monta como lo haría una persona: un cuerpo principal y, sobre su superficie, bandas, botones, ojos, asas,
puntas, patas… colocados con anclajes (arriba, abajo, frente, lados, centro, alrededor) y no como piezas sueltas.

Primero se traduce el texto a una descripción intermedia (IR) y después se construye la malla. La IR se guarda en el JSON del objeto («construccion»),
así que se puede cambiar después («la banda roja», «quita el botón», «más alto») sin perder nada."""
import copy
import math
import re

import numpy as np

from app.ai.fast import libre as L, piezas as P
from app.shape.spec.schema import SpecError

# ------------------------------------------------------------------ léxico ----------
CUERPOS = {  # nombre -> forma del cuerpo principal
    "esfera": "esfera", "bola": "esfera", "balon": "esfera", "pelota": "esfera", "globo": "esfera", "canica": "esfera", "perla": "esfera", "orbe": "esfera",
    "elipsoide": "elipsoide", "huevo": "huevo", "ovalo": "elipsoide",
    "cubo": "caja", "caja": "caja", "bloque": "caja", "ladrillo": "caja", "cuadrado": "caja", "dado": "caja", "prisma": "prisma", "placa": "losa", "losa": "losa", "tableta": "losa",
    "cilindro": "cilindro", "tubo": "cilindro", "columna": "cilindro", "barril": "cilindro", "lata": "cilindro", "bote": "cilindro", "barra": "cilindro",
    "cono": "cono", "piramide": "piramide", "tetraedro": "piramide", "bipiramide": "bipiramide", "diamante": "bipiramide", "octaedro": "bipiramide", "cristal": "bipiramide", "gema": "bipiramide",
    "toro": "toro", "rosca": "toro", "donut": "toro", "dona": "toro",
    "capsula": "capsula", "pastilla": "capsula", "pildora": "capsula",
    "disco": "disco", "moneda": "disco", "plato": "disco", "semiesfera": "semiesfera", "cupula": "semiesfera", "domo": "semiesfera",
    "estrella": "estrella", "gota": "gota",
}
PROPORCION = {  # forma -> (ancho, alto, fondo) relativos
    "esfera": (1, 1, 1), "elipsoide": (1, 0.7, 0.8), "huevo": (0.78, 1, 0.78), "caja": (1, 1, 1), "prisma": (1, 1.2, 1), "losa": (1, 0.12, 1), "cilindro": (1, 1.4, 1), "cono": (1, 1.2, 1),
    "piramide": (1, 1.2, 1), "bipiramide": (0.64, 1, 0.64), "toro": (1, 0.3, 1), "capsula": (0.5, 1, 0.5), "disco": (1, 0.12, 1), "semiesfera": (1, 0.5, 1), "estrella": (1, 1, 0.25), "gota": (0.7, 1, 0.7),
}
# rol -> forma de la parte, tamaño relativo (largo, grosor) respecto al cuerpo, ancla por defecto, reparto cuando hay varias
ROLES = {
    "banda": ("banda", 0.07, 0, "centro", "alrededor"), "franja": ("banda", 0.08, 0, "centro", "alrededor"), "cinturon": ("banda", 0.08, 0, "centro", "alrededor"),
    "cinta": ("banda", 0.06, 0, "centro", "alrededor"), "raya": ("banda", 0.035, 0, "centro", "alrededor"), "linea": ("banda", 0.025, 0, "centro", "alrededor"),
    "ranura": ("banda", 0.02, 0, "centro", "alrededor"), "junta": ("banda", 0.02, 0, "centro", "alrededor"), "borde": ("banda", 0.04, 0, "arriba", "alrededor"), "anillo": ("banda", 0.06, 0, "centro", "alrededor"),
    "aro": ("aro", 0.16, 0.02, "frente", "alrededor"),
    "boton": ("disco", 0.14, 0.04, "frente", "lados"), "circulo": ("disco", 0.16, 0.025, "frente", "lados"), "pulsador": ("disco", 0.12, 0.05, "frente", "lados"),
    "lente": ("disco", 0.14, 0.03, "frente", "lados"), "pastilla": ("disco", 0.12, 0.03, "frente", "lados"), "sensor": ("disco", 0.08, 0.03, "frente", "lados"),
    "ojo": ("ojo", 0.07, 0, "frente", "ojos"), "punto": ("punto", 0.04, 0, "frente", "dispersos"), "lunar": ("punto", 0.05, 0, "frente", "dispersos"), "mancha": ("punto", 0.08, 0, "frente", "dispersos"),
    "asa": ("asa", 0.32, 0.045, "derecha", "lados"), "agarradera": ("asa", 0.32, 0.045, "derecha", "lados"), "oreja": ("oreja", 0.3, 0.05, "arriba", "lados"),
    "mango": ("varilla", 1.4, 0.07, "abajo", "uno"), "palo": ("varilla", 1.4, 0.05, "abajo", "uno"), "varilla": ("varilla", 1.0, 0.03, "arriba", "uno"), "mastil": ("varilla", 1.2, 0.04, "arriba", "uno"),
    "tallo": ("varilla", 0.25, 0.035, "arriba", "uno"), "rabito": ("varilla", 0.2, 0.03, "arriba", "uno"), "rabo": ("varilla", 0.2, 0.03, "arriba", "uno"), "pie": ("varilla", 0.25, 0.4, "abajo", "uno"),
    "antena": ("varilla", 0.5, 0.025, "arriba", "lados"), "cola": ("cono", 0.6, 0.18, "atras", "uno"), "cuerno": ("cono", 0.4, 0.1, "arriba", "uno"), "pico": ("cono", 0.3, 0.14, "frente", "uno"), "nariz": ("cono", 0.18, 0.1, "frente", "uno"),
    "punta": ("cono", 0.22, 0.09, "alrededor", "dispersos"), "pua": ("cono", 0.22, 0.09, "alrededor", "dispersos"), "espina": ("cono", 0.2, 0.06, "alrededor", "dispersos"), "pincho": ("cono", 0.22, 0.07, "alrededor", "dispersos"),
    "hoja": ("hoja", 0.5, 0.0, "arriba", "uno"), "ala": ("ala", 0.7, 0.0, "derecha", "lados"), "aleta": ("ala", 0.5, 0.0, "derecha", "lados"),
    "pata": ("varilla", 0.45, 0.1, "abajo", "esquinas"), "pierna": ("varilla", 0.45, 0.1, "abajo", "esquinas"), "patas": ("varilla", 0.45, 0.1, "abajo", "esquinas"), "brazo": ("varilla", 0.5, 0.1, "derecha", "lados"),
    "tapa": ("tapa", 0.18, 0.0, "arriba", "uno"), "tapon": ("tapa", 0.14, 0.0, "arriba", "uno"), "sombrero": ("tapa", 0.3, 0.0, "arriba", "uno"),
    "base": ("peana", 0.1, 0.0, "abajo", "uno"), "peana": ("peana", 0.1, 0.0, "abajo", "uno"), "pedestal": ("peana", 0.15, 0.0, "abajo", "uno"),
    "ventana": ("hundido", 0.18, 0.02, "frente", "lados"), "puerta": ("hundido", 0.35, 0.02, "frente", "uno"), "agujero": ("hundido", 0.12, 0.02, "frente", "lados"),
}
FORMAS_PARTE = {  # sustantivos de forma que, tras el cuerpo, son una parte más
    "esfera": "esfera", "bola": "esfera", "cubo": "caja", "caja": "caja", "cilindro": "cilindro", "cono": "cono", "piramide": "piramide", "toro": "toro", "disco": "disco", "estrella": "estrella",
    "semiesfera": "semiesfera", "cupula": "semiesfera", "gota": "gota", "huevo": "huevo", "capsula": "capsula",
    "prisma": "prisma", "boveda": "boveda", "semicilindro": "boveda", "arco": "boveda", "bipiramide": "bipiramide", "diamante": "bipiramide", "cristal": "bipiramide", "gema": "bipiramide",
}
ANCLAS = {
    "arriba": "arriba", "superior": "arriba", "encima": "arriba", "cima": "arriba", "techo": "arriba", "cumbre": "arriba", "punta": "arriba",
    "abajo": "abajo", "inferior": "abajo", "debajo": "abajo", "fondo": "abajo", "suelo": "abajo", "bajo": "abajo",
    "frente": "frente", "delante": "frente", "delantera": "frente", "frontal": "frente", "adelante": "frente",
    "atras": "atras", "detras": "atras", "trasera": "atras", "espalda": "atras", "posterior": "atras",
    "derecha": "derecha", "derecho": "derecha", "izquierda": "izquierda", "izquierdo": "izquierda",
    "centro": "centro", "medio": "centro", "mitad": "centro", "ecuador": "centro", "cintura": "centro",
    "alrededor": "alrededor", "contorno": "alrededor", "perimetro": "alrededor", "rodea": "alrededor", "rodeando": "alrededor",
    "lados": "lados", "laterales": "lados", "costados": "lados", "lateral": "lados", "esquinas": "esquinas", "extremos": "extremos", "puntas": "extremos", "ejes": "ejes", "eje": "ejes",
}
NUMEROS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "par": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "doce": 12, "varios": 5, "varias": 5, "muchos": 12, "muchas": 12}
RUIDO = {"un", "una", "unos", "unas", "el", "la", "los", "las", "lo", "de", "del", "al", "en", "a", "y", "e", "con", "que", "su", "sus", "cuyo", "cuya", "tipo", "forma", "como", "color", "colores", "tiene", "tenga", "hay",
         "otra", "otro", "tambien", "ademas", "sobre", "por", "para", "mas", "muy", "horizontal", "horizontales", "vertical", "central", "pequeno", "pequena", "grande", "grandes", "pequenos", "pequenas",
         "redondo", "redonda", "redondos", "redondas", "circular", "circulares", "negrita", "un", "este", "esta", "ese", "esa", "toda", "todo", "todos", "todas", "cada", "ambos", "ambas", "mismo", "misma",
         "hazme", "haz", "crea", "creame", "genera", "quiero", "dame", "modela", "disena", "monta", "objeto", "modelo", "3d", "d", "algo", "cosa", "pegadas", "pegados", "unidas", "unidos", "juntas", "juntos", "union",
         "base", "caras", "cara", "lados", "lado", "puntas", "punta", "picos", "brazos", "mitad", "mitades", "parte", "partes", "sin", "se", "es", "son", "esta", "estan", "ser", "puede", "pueden", "lleva", "llevar"}
LOCATIVOS = {"por", "sobre", "encima", "junto", "entre", "bajo", "debajo", "alrededor", "desde", "dentro", "en"}
MITAD = {"mitad", "mitades", "parte", "partes", "tapa", "semiesfera", "hemisferio", "lado"}
REMOVE = L.REMOVE
GROSOR = {"fino": 0.6, "fina": 0.6, "delgado": 0.6, "delgada": 0.6, "grueso": 1.6, "gruesa": 1.6, "ancho": 1.5, "ancha": 1.5, "estrecho": 0.6, "estrecha": 0.6}
TAM_REL = {"grande": 1.4, "grandes": 1.4, "gran": 1.4, "enorme": 1.9, "pequeno": 0.6, "pequena": 0.6, "pequenos": 0.6, "pequenas": 0.6, "diminuto": 0.4, "minusculo": 0.4, "mini": 0.5, "largo": 1.5, "larga": 1.5, "largos": 1.5, "largas": 1.5, "corto": 0.6, "corta": 0.6, "cortos": 0.6, "cortas": 0.6}
FORMA_ADJ = {"alargado": (1, 1.7, 1), "alargada": (1, 1.7, 1), "aplastado": (1, 0.55, 1), "aplastada": (1, 0.55, 1), "achatado": (1, 0.55, 1), "achatada": (1, 0.55, 1), "esbelto": (0.7, 1.4, 0.7), "alto": (1, 1.4, 1), "alta": (1, 1.4, 1), "bajo": (1, 0.6, 1), "baja": (1, 0.6, 1)}

NEGRO_DEF = "#1c1c22"
GRIS_DEF = "#c8c8d2"


def _sing(w):
    formas = (w, w[:-2] if w.endswith("es") else w, w[:-1] if w.endswith("s") else w)
    for f in formas:
        if f in CUERPOS or f in ROLES or f in FORMAS_PARTE:
            return f
    for f in formas:
        if f in ANCLAS:
            return f
    return w


# ------------------------------------------------------------------ texto → IR ----------
def _nuevo(tipo, nombre, i):
    return {"tipo": tipo, "nombre": nombre, "color": None, "ancla": None, "n": None, "dims": {}, "lados": None, "mitades": {}, "aro": None, "rel": 1.0, "adj": None, "orden": i, "verbo": None}


def _leer_medida(tokens, k):
    m = L.MEASURE.fullmatch(tokens[k].replace(" ", ""))
    return (L._meters(L._num(m.group(1)), m.group(2)), m) if m else (None, None)


def menciones(texto):
    """Lista de menciones (cuerpo, partes, mitades) en el orden del texto, con sus colores, anclajes, cantidades y medidas."""
    tokens, hexes = L.tokenizar(texto)
    out, cur, pend_n, pend_rel, pend_adj, verbo, i = [], None, None, None, None, None, 0
    pend_color, pend_ancla = None, None
    n_tok = len(tokens)
    desconocidos = []

    def cierra():
        nonlocal cur
        if cur is not None:
            out.append(cur)
        cur = None

    while i < n_tok:
        w = tokens[i]
        s = _sing(w)
        if w in (",", ";"):
            i += 1
            continue
        val, m = _leer_medida(tokens, i)
        if val is not None:                                          # medida: «de 25 cm», «5 cm de alto»
            key = None
            for j in range(i + 1, min(i + 4, n_tok)):
                if tokens[j] in L.DIMWORDS:
                    key = L.DIMWORDS[tokens[j]]
                    tokens[j] = "_"
                    break
            if key is None:
                for j in range(i - 1, max(i - 3, -1), -1):
                    if tokens[j] in L.DIMWORDS:
                        key = L.DIMWORDS[tokens[j]]
                        tokens[j] = "_"
                        break
            tgt = cur if cur is not None else (out[-1] if out else None)
            if tgt is not None:
                tgt["dims"][key or "tamano"] = val
            i += 1
            continue
        if w in REMOVE:
            verbo = "quita"
            i += 1
            continue
        if w in L.ADD:
            verbo = "anade"
            i += 1
            continue
        if w == "sin":
            verbo = "quita"
            i += 1
            continue
        if w in NUMEROS and w not in ("un", "una", "uno") or (w == "un" and False) or re.fullmatch(r"\d+", w):
            n = NUMEROS.get(w) or int(w)
            # «dos piramides pegadas…» o «cuatro patas»: cantidad de lo siguiente; «de seis caras»: lados de lo actual
            nxt = tokens[i + 1] if i + 1 < n_tok else ""
            if nxt in ("caras", "cara", "lados", "lado", "puntas", "punta", "picos", "brazos", "pétalos", "petalos", "aristas") and cur is not None:
                cur["lados"] = n
                i += 2
                continue
            pend_n = n
            i += 1
            continue
        if w in ("un", "una", "uno") and i + 1 < n_tok and tokens[i + 1] in ("lado",):
            i += 1
            continue
        if s in MITAD or w in ("mitad", "mitades"):                    # «mitad superior azul», «la tapa de arriba roja»
            if s in ("tapa",) and not (i + 1 < n_tok and tokens[i + 1] in ("de", "superior", "inferior", "arriba", "abajo")):
                pass
            else:
                d = None
                for j in range(i + 1, min(i + 4, n_tok)):
                    a = ANCLAS.get(tokens[j])
                    if a in ("arriba", "abajo", "frente", "atras", "derecha", "izquierda"):
                        d = a
                        break
                if d is not None or s in ("mitad", "mitades", "hemisferio"):
                    cierra()
                    cur = _nuevo("mitad", "mitad", i)
                    cur["ancla"] = d
                    i += 1
                    continue
        if s in CUERPOS and (not out and cur is None or s in CUERPOS and not any(o["tipo"] == "cuerpo" for o in out + ([cur] if cur else []))):
            cierra()
            cur = _nuevo("cuerpo", CUERPOS[s], i)
            cur["n"] = pend_n
            pend_n = None
            if cur["n"] == 2 and s in ("piramide",):
                cur["nombre"] = "bipiramide"
            i += 1
            continue
        if (s in ROLES or s in FORMAS_PARTE) and (tokens[max(i - 2, 0):i].count("por") or any(t in LOCATIVOS for t in tokens[max(i - 3, 0):i])) and (
                s in ("base", "banda", "franja", "aro", "borde", "tapa", "pie", "punta") and (cur is not None or out)):
            i += 1                                                    # «sobre la banda», «pegadas por la base»: referencia, no una parte nueva
            continue
        if s in ROLES or s in FORMAS_PARTE:
            if s in ROLES:
                forma, _l, _g, anc, rep = ROLES[s]
                cierra()
                cur = _nuevo("parte", s, i)
                cur["forma"] = forma
            else:
                cierra()
                cur = _nuevo("parte", s, i)
                cur["forma"] = FORMAS_PARTE[s]
            cur["n"] = pend_n
            pend_n = None
            cur["verbo"] = verbo
            verbo = None
            i += 1
            continue
        if s in ("alrededor", "contorno", "perimetro") and cur is not None:
            cur["ancla"] = "alrededor"
            i += 1
            continue
        if s in ANCLAS and ANCLAS[s]:
            if cur is not None:
                # «en el centro», «al frente», «a los lados», «por encima»: el ancla de la mención actual
                if s in ("punta", "puntas") and cur["tipo"] == "cuerpo":
                    cur["lados"] = cur["lados"]
                else:
                    cur["ancla"] = cur["ancla"] if (cur["ancla"] and s == "centro" and False) else ANCLAS[s]
            i += 1
            continue
        if w in ("con", "y", "e", "de", "en", "a", "al", "la", "el", "los", "las", "del", "por") and cur is not None and w in ("con",):
            # «con aro negro», «con borde negro»: color del aro del botón actual
            if i + 1 < n_tok and tokens[i + 1] in ("aro", "borde", "contorno", "anillo"):
                col = None
                for j in range(i + 2, min(i + 5, n_tok)):
                    c = L._color_of(tokens, j, hexes)
                    if c:
                        col = c[0]
                        break
                if col and cur["tipo"] == "parte":
                    cur["aro"] = col
                    i += 3
                    continue
        c = L._color_of(tokens, i, hexes)
        if c:
            col, used = c
            tgt = cur
            if tgt is None and out:
                tgt = out[-1]
            if tgt is not None:
                if tgt["color"] is None:
                    tgt["color"] = col
                elif tgt["tipo"] == "cuerpo" and tgt["color"] != col:
                    tgt["mitades"]["_extra"] = col
            i += used
            continue
        if w in GROSOR and cur is not None:
            cur["adj"] = GROSOR[w]
            i += 1
            continue
        if w in TAM_REL:
            tgt = cur if (cur is not None and i > cur["orden"]) else None
            if tgt is not None:
                tgt["rel"] = TAM_REL[w]
            else:
                pend_rel = TAM_REL[w]
            i += 1
            continue
        if w in FORMA_ADJ and cur is not None and cur["tipo"] == "cuerpo":
            cur["prop"] = FORMA_ADJ[w]
            i += 1
            continue
        if w not in RUIDO and len(w) > 3 and not re.fullmatch(r"<h\d+>|_", w) and w not in L.DIMWORDS and w not in L.CREATE and w not in L.CHANGE:
            desconocidos.append(w)
        i += 1
    cierra()
    for o in out:
        if o["tipo"] == "parte" and pend_rel and o["rel"] == 1.0 and False:
            o["rel"] = pend_rel
    return out, desconocidos


def ir_de(texto, convertir=True):
    """IR {cuerpo, partes, avisos} del texto, o None si no hay nada que construir."""
    ms, desc = menciones(texto)
    cuerpo = next((m for m in ms if m["tipo"] == "cuerpo"), None)
    partes = [m for m in ms if m["tipo"] in ("parte", "mitad")]
    if cuerpo is None and not partes:
        return None
    if cuerpo is None and convertir:                                # «un mango largo con una cabeza de piedra…»: lo primero que se nombra es el cuerpo
        MAPA = {"varilla": "cilindro", "disco": "disco", "ojo": "esfera", "punto": "esfera", "cono": "cono", "boveda": "semiesfera"}
        for m in partes:
            if m["tipo"] == "parte":
                cuerpo = dict(m, tipo="cuerpo", nombre=MAPA.get(m["forma"], m["forma"]), mitades={})
                partes = [x for x in partes if x is not m]
                if m["nombre"] in ("mango", "palo", "varilla", "mastil", "tallo") and not cuerpo["dims"].get("ancho") and not cuerpo["dims"].get("diametro"):
                    cuerpo["prop"] = (0.05, 1.0, 0.05)
                break
    ir = {"cuerpo": None, "partes": [], "desconocidos": desc}
    if cuerpo is not None:
        c = {"forma": cuerpo["nombre"], "color": cuerpo["color"], "dims": dict(cuerpo["dims"]), "lados": cuerpo["lados"], "prop": cuerpo.get("prop"), "rel": cuerpo["rel"], "n": cuerpo["n"] if cuerpo["nombre"] != "bipiramide" else None}
        if cuerpo["n"] == 2 and cuerpo["nombre"] == "piramide":
            c["forma"] = "bipiramide"
        if "_extra" in cuerpo["mitades"]:
            c["color2"] = cuerpo["mitades"]["_extra"]
        ir["cuerpo"] = c
    mit = [m for m in partes if m["tipo"] == "mitad"]
    if mit and ir["cuerpo"]:
        h = {}
        for m in mit:
            d = m["ancla"] or ("arriba" if "arriba" not in h else "abajo")
            if m["color"]:
                h[d] = m["color"]
        if "color2" in ir["cuerpo"] and len(h) == 0:
            h = {"arriba": ir["cuerpo"]["color"] or GRIS_DEF, "abajo": ir["cuerpo"].pop("color2")}
        if h:
            ir["cuerpo"]["mitades"] = h
    for m in partes:
        if m["tipo"] != "parte":
            continue
        ir["partes"].append({"nombre": m["nombre"], "forma": m["forma"], "color": m["color"], "ancla": m["ancla"], "n": m["n"], "dims": dict(m["dims"]), "aro": m["aro"], "rel": m["rel"], "adj": m["adj"],
                             "verbo": m["verbo"], "lados": m.get("lados")})
    return ir


# ------------------------------------------------------------------ geometría: cuerpos ----------
def _dims(cuerpo):
    forma = cuerpo["forma"]
    pw, ph, pd = cuerpo.get("prop") or PROPORCION.get(forma, (1, 1, 1))
    d = cuerpo.get("dims") or {}
    base = 0.2
    tam = d.get("tamano")
    r = d.get("radio")
    ancho = d.get("ancho") or d.get("diametro") or d.get("lado") or (2 * r if r else None)
    alto = d.get("alto")
    fondo = d.get("fondo") or d.get("lado")
    if tam and not (ancho or alto or fondo):
        k = tam / max(pw, ph, pd) if forma in ("esfera", "caja", "bipiramide", "elipsoide", "huevo", "capsula", "gota", "estrella", "toro", "disco", "losa", "semiesfera") else tam / max(ph, pw)
        w, h, dp = pw * k, ph * k, pd * k
    else:
        k = (ancho or alto or fondo or base) / (pw if ancho else ph if alto else pd)
        w = ancho or pw * k
        h = alto or ph * k * (w / (pw * k) if False else 1)
        dp = fondo or (w * pd / pw)
        if alto is None:
            h = ph * (w / pw)
        if ancho is None and alto is not None:
            w = pw * (h / ph)
            dp = fondo or w * pd / pw
    s = cuerpo.get("rel", 1.0) or 1.0
    return w * s, h * s, dp * s


def _perfil(forma, lados=None):
    """Perfil (radio, y) de un cuerpo de revolución con diámetro 1 y alto 1, centrado en el origen, de abajo arriba."""
    nv = 16
    if forma == "esfera" or forma == "elipsoide":
        return [(0.5 * math.sin(math.pi * k / nv), -0.5 * math.cos(math.pi * k / nv)) for k in range(nv + 1)]
    if forma == "huevo":
        out = []
        for k in range(nv + 1):
            t = k / nv
            y = -0.5 + t
            r = 0.5 * math.sin(math.pi * t) * (0.82 + 0.35 * (1 - t) ** 1.0 * 0 + 0.25 * (0.5 - t)) / 0.9
            out.append((max(r, 0.0), y))
        return out
    if forma == "gota":
        out = []
        for k in range(nv + 1):
            t = k / nv
            out.append((0.5 * math.sin(math.pi * min(t * 1.0, 1.0)) ** 0.9 * (1 - t) ** 0.7 * 1.25 if t > 0 else 0.0, -0.5 + t))
        return out
    if forma in ("cilindro", "disco", "losa") and not lados:
        return [(0.5, -0.5), (0.5, 0.5)]
    if forma == "cono":
        return [(0.5, -0.5), (0.0, 0.5)]
    if forma == "piramide":
        return [(0.5, -0.5), (0.0, 0.5)]
    if forma == "bipiramide":
        return [(0.0, -0.5), (0.5, 0.0), (0.0, 0.5)]
    if forma == "capsula":
        return [(0.5 * math.sin(math.pi / 2 * k / 8), -0.5 + 0.5 * (1 - math.cos(math.pi / 2 * k / 8)) * 0.5) for k in range(9)] + \
               [(0.5 * math.cos(math.pi / 2 * k / 8), 0.25 + 0.25 * math.sin(math.pi / 2 * k / 8)) for k in range(1, 9)]
    if forma == "semiesfera":
        return [(0.5, -0.5)] + [(0.5 * math.cos(math.pi / 2 * k / 8), -0.5 + math.sin(math.pi / 2 * k / 8)) for k in range(1, 9)]
    return [(0.5, -0.5), (0.5, 0.5)]


def _lados_de(c):
    f = c["forma"]
    if f in ("piramide", "bipiramide"):
        return c.get("lados") or 4
    if f in ("prisma",):
        return c.get("lados") or 6
    return None


def _recorta(perfil, y0, y1):
    """Parte del perfil entre y0 e y1 (interpolando en los cortes)."""
    pts = []
    for (ra, ya), (rb, yb) in zip(perfil[:-1], perfil[1:]):
        lo, hi = min(ya, yb), max(ya, yb)
        if hi <= y0 or lo >= y1:
            continue
        def at(y):
            t = 0 if yb == ya else (y - ya) / (yb - ya)
            return (ra + (rb - ra) * t, y)
        a = at(max(ya, y0)) if ya <= yb else at(min(ya, y1))
        b = at(min(yb, y1)) if ya <= yb else at(max(yb, y0))
        if not pts or abs(pts[-1][1] - a[1]) > 1e-9 or abs(pts[-1][0] - a[0]) > 1e-9:
            pts.append(a)
        pts.append(b)
    return pts


def _lathe(nombre, perfil, w, h, d, lados, rol, color):
    n = lados or 32
    p = P.revolucion(nombre, perfil, n, rol)
    V = p.V * np.array([w, h, d])
    if lados:
        V = P.rot_y(V, 180.0 / lados if lados % 2 == 0 else 180.0 / lados + 180.0)
        if lados == 4:
            pass
    p.V = V
    p.color = color
    return p


def _cuerpo(c):
    """(piezas del cuerpo, (w,h,d))."""
    f = c["forma"]
    w, h, d = _dims(c)
    col = c.get("color") or GRIS_DEF
    mit = c.get("mitades") or {}
    lados = _lados_de(c)
    if f in ("caja", "losa", "prisma") and not (f == "prisma" and lados):
        if mit:
            ax = [a for a in mit if a in ("arriba", "abajo")]
            ps = []
            for a in ("arriba", "abajo"):
                if a in mit:
                    p = P.caja("mitad_" + a, w, h / 2, d, "cuerpo")
                    p.V = p.V + np.array([0, h / 4 * (1 if a == "arriba" else -1), 0])
                    p.color = mit[a]
                    ps.append(p)
            return ps, (w, h, d)
        p = P.caja("cuerpo", w, h, d)
        p.color = col
        return [p], (w, h, d)
    if f == "prisma":
        p = P.prisma("cuerpo", P.poligono_regular(lados, 0.5), 1.0)
        p.V = p.V * np.array([w, h, d])
        p.color = col
        return [p], (w, h, d)
    if f == "toro":
        R = 0.5 * w * 0.78
        r = 0.5 * w * 0.22 * (h / (0.3 * w) if w else 1)
        p = P.toro("cuerpo", R, max(r, 0.002))
        p.color = col
        return [p], (w, 2 * max(r, 0.002), d)
    if f == "estrella":
        pt = c.get("lados") or 5
        p = P.prisma("cuerpo", P.estrella(pt, 0.5, 0.22 if pt > 4 else 0.3, giro=math.pi / 2), 1.0)
        p.V = P.rot_x(p.V, 90) * np.array([w, h, d])               # la estrella mira al frente y tiene grosor en Z
        p.color = col
        return [p], (w, h, d)
    perfil = _perfil(f, lados)
    if mit and f in ("esfera", "elipsoide", "huevo", "cilindro", "cono", "semiesfera", "capsula", "gota", "disco", "piramide", "bipiramide"):
        ps = []
        for a, (y0, y1) in (("arriba", (0.0, 0.5)), ("abajo", (-0.5, 0.0))):
            if a in mit:
                sub = _recorta(perfil, y0, y1)
                if len(sub) >= 2:
                    ps.append(_lathe("mitad_" + a, sub, w, h, d, lados, "cuerpo", mit[a]))
        if ps:
            return ps, (w, h, d)
    p = _lathe("cuerpo", perfil, w, h, d, lados, "cuerpo", col)
    return [p], (w, h, d)


# ------------------------------------------------------------------ geometría: superficie ----------
def _f_implicita(c, dims):
    """f(p) < 1 dentro, = 1 en la superficie, para cuerpos con forma de estrella respecto al origen."""
    w, h, d = dims
    f = c["forma"]
    lados = _lados_de(c)
    hx, hy, hz = w / 2, h / 2, d / 2

    def poly(rad_x, rad_z, n, p):                                           # distancia normalizada a un polígono regular de n lados
        ang = math.atan2(p[2] / max(hz, 1e-9), p[0] / max(hx, 1e-9))
        r = math.hypot(p[0] / max(hx, 1e-9), p[2] / max(hz, 1e-9))
        sec = 2 * math.pi / n
        giro = math.pi / n
        a = (ang + giro) % sec - sec / 2
        return r * math.cos(a) / (0.5 * 2 * math.cos(sec / 2)) if False else r * math.cos(a) / math.cos(sec / 2) if False else r * math.cos(a) / math.cos(math.pi / n)

    if f in ("esfera", "elipsoide", "huevo", "gota", "capsula", "semiesfera"):
        return lambda p: (p[0] / hx) ** 2 + (p[1] / hy) ** 2 + (p[2] / hz) ** 2
    if f in ("caja", "losa") or (f == "prisma" and not lados):
        return lambda p: max(abs(p[0]) / hx, abs(p[1]) / hy, abs(p[2]) / hz)
    if f in ("cilindro", "disco"):
        return lambda p: max(math.hypot(p[0] / hx, p[2] / hz), abs(p[1]) / hy)
    if f == "cono":
        return lambda p: max(math.hypot(p[0] / hx, p[2] / hz) / max((hy - p[1]) / (2 * hy), 1e-9), abs(p[1]) / hy)
    if f == "piramide":
        n = lados or 4
        return lambda p: max(poly(hx, hz, n, p) / max((hy - p[1]) / (2 * hy), 1e-9), abs(p[1]) / hy)
    if f == "bipiramide":
        n = lados or 4
        return lambda p: max(poly(hx, hz, n, p) / max(1 - abs(p[1]) / hy, 1e-9), abs(p[1]) / hy)
    if f == "prisma":
        n = lados
        return lambda p: max(poly(hx, hz, n, p), abs(p[1]) / hy)
    if f == "toro":
        return lambda p: (p[0] / hx) ** 2 + (p[1] / hy) ** 2 + (p[2] / hz) ** 2
    return lambda p: max(abs(p[0]) / hx, abs(p[1]) / hy, abs(p[2]) / hz)


def superficie(c, dims, dir_, y0=None):
    """(punto, normal) de la superficie del cuerpo en la dirección `dir_` desde el centro; con `y0` el rayo sale horizontal a esa altura."""
    f = _f_implicita(c, dims)
    d = np.array(dir_, float)
    d = d / max(np.linalg.norm(d), 1e-12)
    o = np.zeros(3) if y0 is None else np.array([0, y0, 0.0])
    big = max(dims) * 3
    lo, hi = 0.0, big
    if f(o + d * 1e-6) >= 1:
        return o, d
    for _ in range(40):
        mid = (lo + hi) / 2
        if f(o + d * mid) < 1:
            lo = mid
        else:
            hi = mid
    p = o + d * lo
    e = max(dims) * 1e-3
    g = np.array([f(p + np.eye(3)[k] * e) - f(p - np.eye(3)[k] * e) for k in range(3)])
    n = g / max(np.linalg.norm(g), 1e-12)
    if f(p + n * e) < f(p):
        n = -n
    return p, n


def _rot_a(n):
    """Matriz que lleva el eje +Y local a la dirección n."""
    n = np.asarray(n, float) / max(np.linalg.norm(n), 1e-12)
    y = np.array([0, 1.0, 0])
    v = np.cross(y, n)
    c = float(np.dot(y, n))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1 / (1 + c))


DIRS = {"arriba": (0, 1, 0), "abajo": (0, -1, 0), "frente": (0, 0, 1), "atras": (0, 0, -1), "derecha": (1, 0, 0), "izquierda": (-1, 0, 0)}


def _colocar(p, punto, normal, hundir=0.0, giro=0.0):
    """Pone la pieza (con su eje +Y local hacia fuera y la base en y=0) sobre `punto`, hacia `normal`."""
    R = _rot_a(normal)
    V = p.V
    if giro:
        V = P.rot_y(V, giro)
    V = V - np.array([0, hundir, 0])
    p.V = V @ R.T + punto
    return p


# ------------------------------------------------------------------ geometría: partes ----------
def _banda(nombre, c, dims, y0, alto, color, grosor=1.012, rol=None):
    f = c["forma"]
    w, h, d = dims
    lados = _lados_de(c)
    if f in ("caja", "losa") or (f == "prisma" and not lados):
        ww, dd = w, d
        p = P.caja(nombre, ww * (1 + 0.012), alto, dd * (1 + 0.012), rol or nombre)
        p.V = p.V + np.array([0, y0, 0])
        p.color = color
        return p
    ya, yb = y0 - alto / 2, y0 + alto / 2
    fl = _f_implicita(c, dims)
    pts = []
    for k in range(7):
        y = ya + (yb - ya) * k / 6
        yy = max(min(y, h / 2 - 1e-6), -h / 2 + 1e-6)
        _, nn = superficie(c, dims, (1, 0, 0), yy)
        pt, _ = superficie(c, dims, (1, 0, 0), yy)
        ptz, _ = superficie(c, dims, (0, 0, 1), yy)
        pts.append((y, abs(pt[0]), abs(ptz[2])))
    rxm = max(p_[1] for p_ in pts)
    rzm = max(p_[2] for p_ in pts)
    perfil = [(0.0, ya)] + [(p_[1] * grosor, p_[0]) for p_ in pts] + [(0.0, yb)]
    # perfil normalizado: radio en X; el escalado en Z se hace por separado
    pb = P.revolucion(nombre, [(max(r, 1e-6), y) for r, y in perfil[1:-1]], lados or 40, rol or nombre)
    # tapas planas sin radio cero: revolucion las cierra con disco
    pb.V = pb.V * np.array([1.0, 1.0, (rzm / rxm) if rxm else 1.0])
    if lados:
        pb.V = P.rot_y(pb.V, 180.0 / lados if lados % 2 == 0 else 180.0 / lados + 180.0)
    pb.color = color
    return pb


def _parte_local(forma, largo, grueso, color, nombre, rol, lados=None):
    """Pieza con su eje +Y hacia fuera y la base en y=0."""
    if forma == "disco":
        p = P.cilindro(nombre, largo / 2, grueso, 32, rol=rol)
        p.V = p.V + np.array([0, grueso / 2, 0])
    elif forma == "aro":
        p = P.cilindro(nombre, largo / 2, grueso, 32, rol=rol)
        p.V = p.V + np.array([0, grueso / 2, 0])
    elif forma in ("ojo", "punto"):
        p = P.esfera(nombre, largo, largo * (0.75 if forma == "punto" else 1), largo, 14, 8, rol)
        p.V = p.V * (np.array([1, 0.4, 1]) if forma == "punto" else 1) + np.array([0, largo * (0.15 if forma == "punto" else 0.3), 0])
    elif forma == "varilla":
        p = P.cilindro(nombre, grueso, largo, 14, rol=rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "cono":
        p = P.cilindro(nombre, grueso, largo, 16, 0.0, rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "hoja":
        p = P.esfera(nombre, largo * 0.32, largo * 0.5, largo * 0.07, 14, 8, rol)
        p.V = p.V + np.array([0, largo * 0.5, 0])
    elif forma == "ala":
        p = P.esfera(nombre, largo * 0.5, largo * 0.07, largo * 0.3, 14, 8, rol)
        p.V = p.V + np.array([largo * 0.5, 0, 0])
    elif forma == "oreja":
        p = P.esfera(nombre, largo * 0.25, largo * 0.5, largo * 0.09, 14, 8, rol)
        p.V = p.V + np.array([0, largo * 0.5, 0])
    elif forma == "tapa":
        p = P.esfera(nombre, largo * 1.5, largo * 0.8, largo * 1.5, 16, 8, rol)
        p.V = p.V + np.array([0, 0, 0])
    elif forma == "peana":
        p = P.cilindro(nombre, largo * 3, largo, 28, rol=rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "hundido":
        p = P.caja(nombre, largo, largo * 1.4, grueso, rol)
        p.V = p.V + np.array([0, 0, 0])
    elif forma == "esfera":
        p = P.esfera(nombre, largo / 2, largo / 2, largo / 2, 20, 12, rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "caja":
        p = P.caja(nombre, largo, largo, largo, rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "cilindro":
        p = P.cilindro(nombre, largo / 2, largo * 1.2, 24, rol=rol)
        p.V = p.V + np.array([0, largo * 0.6, 0])
    elif forma == "piramide":
        p = P.piramide(nombre, largo, largo, largo, 4, rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "toro":
        p = P.toro(nombre, largo / 2, largo / 6, rol=rol)
        p.V = p.V + np.array([0, largo / 6, 0])
    elif forma == "semiesfera":
        p = P.revolucion(nombre, [(largo / 2 * math.cos(math.pi / 2 * k / 8), largo / 2 * math.sin(math.pi / 2 * k / 8)) for k in range(9)], 24, rol)
    elif forma in ("gota", "huevo", "capsula"):
        p = _lathe(nombre, _perfil(forma), largo * 0.8, largo, largo * 0.8, None, rol, color)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "prisma":
        hh = grueso if grueso > 0.002 else largo
        p = P.prisma(nombre, P.poligono_regular(lados or 3, largo / 2), hh, rol)
        p.V = p.V + np.array([0, hh / 2, 0])
    elif forma == "bipiramide":
        p = _lathe(nombre, _perfil("bipiramide"), largo * 0.64, largo, largo * 0.64, lados or 6, rol, color)
        p.V = p.V + np.array([0, largo / 2, 0])
    elif forma == "estrella":
        th = grueso if grueso > 0.002 else largo * 0.12
        p = P.prisma(nombre, P.estrella(5, largo / 2, largo / 4.5, giro=math.pi / 2), th, rol)
        p.V = p.V + np.array([0, th / 2, 0])
    else:
        p = P.esfera(nombre, largo / 2, largo / 2, largo / 2, 14, 8, rol)
        p.V = p.V + np.array([0, largo / 2, 0])
    p.color = color
    return p


def _puntos_fibonacci(n):
    out = []
    ga = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        y = 1 - 2 * (i + 0.5) / n
        r = math.sqrt(max(0, 1 - y * y))
        out.append((r * math.cos(ga * i), y, r * math.sin(ga * i)))
    return out


def _direcciones(forma, ancla, n, rep):
    """Direcciones (desde el centro) donde van `n` copias de una parte."""
    n = n or 1
    base = DIRS.get(ancla)
    if ancla == "alrededor" and forma != "banda" and forma != "aro":
        if (rep == "dispersos") or n > 6:
            return _puntos_fibonacci(max(n, 12) if n == 1 else n)
        return [(math.cos(2 * math.pi * i / n), 0.0, math.sin(2 * math.pi * i / n)) for i in range(n)]
    if ancla == "lados" or (rep == "lados" and n == 2 and ancla in (None, "lados", "derecha", "izquierda")):
        return [(1, 0, 0), (-1, 0, 0)][:max(n, 1)] if n >= 2 or ancla == "lados" else [(1, 0, 0)]
    if ancla == "esquinas" or (rep == "esquinas" and n > 1 and ancla in (None, "abajo", "esquinas")):
        if n == 2:
            return [(0.7, -1, 0.0), (-0.7, -1, 0.0)]
        if n == 3:
            return [(0.0, -1, 0.9), (0.8, -1, -0.5), (-0.8, -1, -0.5)]
        return [(0.7, -1, 0.7), (-0.7, -1, 0.7), (0.7, -1, -0.7), (-0.7, -1, -0.7)][:n] if n <= 4 else [(math.cos(2 * math.pi * i / n), -1, math.sin(2 * math.pi * i / n)) for i in range(n)]
    if ancla == "ejes":
        return [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)][:max(n, 6)]
    if ancla == "extremos":
        return [(0, 1, 0), (0, -1, 0)][:max(n, 1)] if n < 3 else [(1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1)][:n]
    if rep == "ojos" and n >= 2:
        return [(0.35, 0.18, 1), (-0.35, 0.18, 1)] + [(0.0, 0.5, 1)] * (n - 2)
    if base is not None and n == 3 and ancla in ("frente", "atras", "arriba", "abajo", "derecha", "izquierda"):
        d = np.array(base, float)
        t = np.cross(d, (0, 1, 0)) if abs(d[1]) < 0.9 else np.cross(d, (1, 0, 0))
        t = t / np.linalg.norm(t)
        u = np.cross(t, d)
        return [tuple(d + t * 0.0 + u * 0.28), tuple(d - t * 0.24 - u * 0.12), tuple(d + t * 0.24 - u * 0.12)]
    if base is not None and n > 1:
        d = np.array(base, float)
        t = np.cross(d, (0, 1, 0)) if abs(d[1]) < 0.9 else np.cross(d, (1, 0, 0))
        t = t / np.linalg.norm(t)
        span = (np.arange(n) - (n - 1) / 2) * 0.45
        return [tuple(d + t * s) for s in span]
    if base is not None:
        return [base]
    return [(0, 0, 1)]


def _partes(ir, cuerpo_ir, dims):
    w, h, d = dims
    S = (w * h * d) ** (1 / 3)
    ps = []
    c = cuerpo_ir
    top = h / 2
    for idx, pt in enumerate(ir["partes"]):
        forma = pt["forma"]
        nombre = pt["nombre"]
        rol = f"{nombre}"
        info = ROLES.get(nombre) or ROLES.get(nombre.rstrip("s"))
        _f, lrel, grel, anc0, rep = info if info else (forma, 0.45, 0.0, "arriba", "uno")
        ancla = pt["ancla"] or anc0
        n = pt["n"] or 1
        if pt["n"] is None and rep in ("esquinas",) and nombre in ("patas", "pata", "pierna"):
            n = 4
        if pt["n"] is None and rep == "ojos":
            n = 2
        color = pt["color"] or (NEGRO_DEF if forma in ("banda", "hundido") else (c.get("color") or GRIS_DEF) if forma in ("tapa",) else "#f0f0f0" if forma in ("disco", "ojo", "aro") else (c.get("color") or GRIS_DEF))
        if forma == "ojo" and not pt["color"]:
            color = "#15151a"
        lr = pt["rel"] if pt["rel"] else 1.0
        dd = pt["dims"]
        if forma == "banda":
            alto = dd.get("alto") or dd.get("grosor") or lrel * S * lr * (pt["adj"] or 1.0)
            ys = {"arriba": top - alto * 0.5 - 0.0 * h, "abajo": -top + alto * 0.5, "centro": 0.0, "alrededor": 0.0, "frente": 0.0}.get(ancla, 0.0)
            if ancla in ("arriba", "abajo") and pt["nombre"] in ("borde",):
                ys = (top - alto / 2) if ancla == "arriba" else (-top + alto / 2)
            if n > 1:
                ys_l = [ (i - (n - 1) / 2) * alto * 2.2 + ys for i in range(n)]
            else:
                ys_l = [ys]
            for k, yy in enumerate(ys_l):
                ps.append(_banda(f"{nombre}{k}", c, dims, yy, alto, color, rol=rol))
            continue
        largo = (dd.get("diametro") or (dd.get("radio") or 0) * 2 or dd.get("alto") or dd.get("ancho") or dd.get("tamano") or (lrel * S if forma not in ("varilla", "cono", "oreja", "hoja", "ala", "asa", "tapa") else lrel * h if nombre in ("mango", "palo", "varilla", "mastil") else lrel * S)) * (lr if not dd else 1.0)
        grueso = (grel * S * (pt["adj"] or 1.0)) if grel else largo * 0.08
        if info is None and forma == "cono":
            grueso = largo * 0.45
        elif forma in ("varilla", "cono") and nombre not in ("mango", "palo", "mastil"):
            grueso = grel * S * (pt["adj"] or 1.0) * (lr if lr != 1 else 1)
        dirs = _direcciones(forma, ancla if ancla != "centro" else ("frente" if forma not in ("banda",) else "alrededor"), n, rep)
        if forma == "aro" and n == 1:
            pass
        for k, dv in enumerate(dirs):
            if ancla == "centro" and forma not in ("banda",):
                dv = DIRS["frente"] if len(dirs) == 1 else dv
            pto, nor = superficie(c, dims, dv)
            if ancla in ("arriba", "abajo") and n == 1 and forma not in ("tapa", "peana", "boveda", "asa", "hoja", "ala", "oreja", "hundido", "punto", "ojo", "disco", "aro", "estrella") and ps:
                sg = 1.0 if ancla == "arriba" else -1.0
                eje = [q.V for q in ps if len(q.V) and np.hypot(q.V[:, 0], q.V[:, 2]).min() < max(largo, grueso) * 0.6]
                if eje:
                    ytop = max(float((v[:, 1] * sg).max()) for v in eje) * sg
                    if (ytop - pto[1]) * sg > 0:
                        pto = np.array([0.0, ytop, 0.0])
                        nor = np.array([0.0, sg, 0.0])
            if forma == "tapa":
                p = P.revolucion(f"{nombre}{k}", [(0.0, -0.0), (largo * 1.0 * 1.6, 0.0), (largo * 1.6, largo * 0.0 + 0.0)], 12, rol)
                p = _tapa(nombre + str(k), c, dims, largo, color, rol)
                ps.append(p)
                break
            if forma == "peana":
                p = _parte_local("peana", largo * (1 / 3) * (w / S) * 1.0, grueso, color, f"{nombre}{k}", rol)
                p.V = p.V * np.array([1, 1, 1])
                p = _colocar(p, np.array([0, -h / 2, 0]), np.array([0, -1.0, 0]), hundir=0.0)
                # la base ancha apoya: queda debajo del cuerpo
                p.V[:, 1] = p.V[:, 1]
                ps.append(p)
                continue
            if forma == "boveda":
                Rb = d / 2
                poly = [(Rb * math.cos(math.pi * kk / 14), Rb * math.sin(math.pi * kk / 14)) for kk in range(15)]     # (z, y) del arco
                pb = P.prisma(f"{nombre}{k}", poly, w, rol)
                V = pb.V
                pb.V = np.stack([V[:, 1], V[:, 2] + top, V[:, 0]], 1)
                pb.color = color
                ps.append(pb)
                continue
            if forma == "asa":
                R = largo / 2
                p = P.toro(f"{nombre}{k}", R, max(grueso, 0.002) * 1.0, 24, 10, rol)
                p.V = P.rot_x(p.V, 90)
                sgn = 1 if nor[0] >= 0 else -1
                p.V = p.V + np.array([pto[0] + sgn * R * 0.8, pto[1], pto[2]])
                p.color = color
                ps.append(p)
                continue
            loc = _parte_local(forma, largo, grueso, color, f"{nombre}{k}", rol, pt.get("lados"))
            hund = {"disco": grueso * 0.55, "aro": grueso * 0.55, "ojo": largo * 0.3, "punto": largo * 0.1, "hundido": grueso * 0.9, "cono": largo * 0.1, "varilla": min(largo * 0.15, grueso * 1.5), "hoja": 0.0, "ala": 0.0, "oreja": largo * 0.08}.get(forma, largo * 0.12)
            if forma == "ala":
                nor2 = np.array([1.0 if nor[0] >= 0 else -1.0, 0.25, 0])
                loc.V = loc.V * np.array([1 if nor[0] >= 0 else -1, 1, 1])
                if nor[0] < 0:
                    loc.F = loc.F[:, ::-1].copy()
                loc.V = loc.V + pto - np.array([0, 0, 0])
                ps.append(loc)
                continue
            if forma in ("hoja", "oreja"):
                nor = nor + np.array([0.6 if k % 2 == 0 else -0.6, 0.0, 0.0]) if forma == "oreja" else nor + np.array([0.5, 0, 0.2])
                nor = nor / np.linalg.norm(nor)
            loc = _colocar(loc, pto, nor, hund)
            if forma == "aro":
                pass
            ps.append(loc)
            if pt.get("aro") and forma in ("disco", "ojo"):
                ar = _parte_local("disco", largo * 1.35, grueso * 0.7, pt["aro"], f"{nombre}_aro{k}", rol + "_aro")
                ar = _colocar(ar, pto, nor, grueso * 0.5)
                ps.insert(len(ps) - 1, ar)
    return ps


def _tapa(nombre, c, dims, largo, color, rol):
    """Casquete que cubre la parte de arriba del cuerpo (tapón, sombrero)."""
    w, h, d = dims
    p = _lathe(nombre, _recorta(_perfil(c["forma"], _lados_de(c)), 0.5 - largo / max(h, 1e-9) * 0.6, 0.5), w * 1.03, h * 1.02, d * 1.03, _lados_de(c), rol, color)
    return p


# ------------------------------------------------------------------ construir ----------
def montar(ir):
    cu = ir.get("cuerpo")
    if cu is None:
        cu = {"forma": "esfera", "color": None, "dims": {}, "lados": None}
    cu = copy.deepcopy(cu)
    # un solo medida de cuerpo con partes: sin medida el objeto es de 10 cm
    if not cu.get("dims"):
        cu["dims"] = {"tamano": 0.1}
    pcs, dims = _cuerpo(cu)
    pcs = list(pcs) + _partes(ir, cu, dims)
    n = cu.get("n") or 1
    if n > 1 and cu["forma"] not in ("bipiramide",):
        copias, sep = [], dims[0] * 1.05
        cols = int(math.ceil(math.sqrt(n))) if n > 3 else n
        for k in range(n):
            dx = (k % cols - (cols - 1) / 2) * sep
            dz = (k // cols - ((n - 1) // cols) / 2) * sep
            for q in pcs:
                r = q.copia()
                r.V = r.V + np.array([dx, 0, dz])
                r.nombre = f"{q.nombre}_{k}"
                copias.append(r)
        pcs = copias
    avisos = []
    if ir.get("desconocidos") and not ir.get("cuerpo"):
        avisos.append("No he reconocido: " + ", ".join(ir["desconocidos"][:4]))
    return pcs, avisos


def entiende(texto, spec=None):
    """¿Debe construirlo este motor? Sí si ya hay un objeto construido, o si el texto describe un cuerpo con partes o mitades de color."""
    if spec and isinstance(spec.get("construccion"), dict):
        return True
    ms, _ = menciones(texto)
    cuerpo = any(m["tipo"] == "cuerpo" for m in ms)
    resto = [m for m in ms if m["tipo"] in ("parte", "mitad")]
    return bool(cuerpo and resto)


def pedir(texto, spec, modo="juego"):
    """(spec, cambios) a partir del texto, o None si no encuentro cuerpo ni partes. Si ya hay un objeto construido, el texto lo modifica."""
    previo = spec.get("construccion") if spec else None
    ir = ir_de(texto, convertir=not previo)
    if previo:
        ir2, cambios = copy.deepcopy(previo), []
        if ir is not None:
            ir2, cambios = _modificar(ir2, ir, texto)
        cambios += _ajustes(ir2, texto, bool(cambios))
        if cambios:
            return _spec(ir2, spec.get("nombre"), modo), cambios
        return None
    if ir is None:
        return None
    return _spec(ir, None, modo), ["construido por partes: " + ", ".join(([ir["cuerpo"]["forma"]] if ir["cuerpo"] else []) + [p["nombre"] for p in ir["partes"]])]


def _ajustes(ir, texto, ya):
    """Cambios sueltos de color y tamaño («ponlo verde», «el botón rojo», «más grande»)."""
    tokens, hexes = L.tokenizar(texto)
    cambios = []
    if not ya:
        nombres = {_sing(t) for t in tokens}
        dest = [p for p in ir["partes"] if p["nombre"] in nombres or p["nombre"].rstrip("s") in nombres]
        for i in range(len(tokens)):
            c = L._color_of(tokens, i, hexes)
            if c:
                for p in (dest or [ir["cuerpo"]] if ir.get("cuerpo") else dest):
                    if p is not None:
                        p["color"] = c[0]
                        if p is ir.get("cuerpo"):
                            p["mitades"] = {}
                cambios.append(f"color {c[0]}")
                break
    f = None if ("mitad" in tokens and any(t in ANCLAS for t in tokens)) else L._factor_pedido(tokens)
    if f and ir.get("cuerpo"):
        d = ir["cuerpo"]["dims"] or {"tamano": 0.1}
        ir["cuerpo"]["dims"] = {k: v * f for k, v in d.items()}
        cambios.append(f"tamaño ×{f:g}")
    return cambios


def _modificar(ir, nuevo, texto):
    cambios = []
    if nuevo["cuerpo"]:
        nc = nuevo["cuerpo"]
        if ir["cuerpo"] is None or nc["forma"] == ir["cuerpo"]["forma"] or not nuevo["partes"]:
            if ir["cuerpo"] is None:
                ir["cuerpo"] = nc
            else:
                for k in ("color", "lados"):
                    if nc.get(k):
                        ir["cuerpo"][k] = nc[k]
                if nc.get("dims"):
                    ir["cuerpo"]["dims"] = nc["dims"]
                if nc.get("mitades"):
                    ir["cuerpo"]["mitades"] = nc["mitades"]
                if nc["forma"] != ir["cuerpo"]["forma"]:
                    ir["cuerpo"]["forma"] = nc["forma"]
            cambios.append("cuerpo cambiado")
    for p in nuevo["partes"]:
        hit = next((q for q in ir["partes"] if q["nombre"] == p["nombre"]), None)
        if p["verbo"] == "quita":
            if hit:
                ir["partes"].remove(hit)
                cambios.append(f"quito {p['nombre']}")
            continue
        if hit and not (p["verbo"] == "anade" and {"otra", "otro", "otras", "otros", "nueva", "nuevo", "mas"} & set(L.tokenizar(texto)[0])):
            for k in ("color", "ancla", "n", "aro", "adj"):
                if p.get(k):
                    hit[k] = p[k]
            if p["dims"]:
                hit["dims"] = p["dims"]
            if p["rel"] != 1.0:
                hit["rel"] = p["rel"]
            cambios.append(f"cambio {p['nombre']}")
        else:
            ir["partes"].append(p)
            cambios.append(f"añado {p['nombre']}")
    return ir, cambios


def _spec(ir, nombre, modo):
    pcs, avisos = montar(ir)
    if modo == "impresion" and ir.get("cuerpo") and not ir["cuerpo"].get("dims"):
        pass
    P.apoyar(pcs)
    nombre = nombre or (ir["cuerpo"]["forma"] if ir.get("cuerpo") else "objeto")
    return P.a_spec(pcs, nombre, {"construccion": ir})
