"""Criaturas con esqueleto: a partir de los datos de una referencia (altura, forma del cuerpo, color, tipos; vienen de internet) se monta el cuerpo
con plantillas (cuadrúpedo, bípedo, ave, pez, serpiente, insecto, tentáculos, bola) y se coloca el esqueleto donde le corresponde (cadera, columna,
cuello, cabeza, cola, patas…) para poder animarlo. Los rasgos del tipo (bulbo de planta, llama, aletas…) se añaden encima."""
import math

import numpy as np

from app.ai.fast import piezas as P
from app.ai.fast.construir import _rot_a

COLORES = {"black": "#2b2b33", "blue": "#3d78c8", "brown": "#8a5b3a", "gray": "#9c9ca8", "green": "#52a35a", "pink": "#f2a3c2", "purple": "#8c5fc4", "red": "#d63c3c", "white": "#ececf0", "yellow": "#f2c92a"}
TIPOS = {  # tipo -> (color de acento, rasgo)
    "grass": ("#4aa84a", "bulbo"), "planta": ("#4aa84a", "bulbo"), "fire": ("#ee7a2a", "llama"), "fuego": ("#ee7a2a", "llama"), "water": ("#3d8fd8", "aletas"), "agua": ("#3d8fd8", "aletas"),
    "electric": ("#f4d330", "rayo"), "electrico": ("#f4d330", "rayo"), "ice": ("#9ad9ec", "pinchos"), "hielo": ("#9ad9ec", "pinchos"), "rock": ("#8b7d62", "pinchos"), "roca": ("#8b7d62", "pinchos"),
    "flying": ("#a9b9ee", "alas"), "volador": ("#a9b9ee", "alas"), "ghost": ("#6a4f8f", None), "fantasma": ("#6a4f8f", None), "dragon": ("#5a62c8", "alas"), "bug": ("#a4bd2a", None), "bicho": ("#a4bd2a", None),
    "poison": ("#a45fc4", None), "veneno": ("#a45fc4", None), "steel": ("#b4b8c8", "pinchos"), "acero": ("#b4b8c8", "pinchos"),
}
EQUIV = {"ball": "bola", "blob": "bola", "heads": "bola", "squiggle": "serpiente", "fish": "pez", "arms": "bipedo", "upright": "bipedo", "humanoid": "bipedo", "legs": "bipedo",
         "quadruped": "cuadrupedo", "armor": "cuadrupedo", "wings": "ave", "tentacles": "tentaculos", "bug-wings": "insecto"}


def _oscuro(h, k=0.6):
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(r * k), round(g * k), round(b * k))


def _claro(h, k=0.5):
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(c + (255 - c) * k) for c in (r, g, b))


class _B:
    """Acumula piezas y huesos."""

    def __init__(self):
        self.piezas, self.huesos = [], []

    def hueso(self, pos, padre=None, rigido=None):
        h = {"id": len(self.huesos), "padre": padre, "pos": [round(float(x), 5) for x in pos]}
        if rigido:
            h["rigido"] = rigido
        self.huesos.append(h)
        return h["id"]

    def elip(self, nombre, c, r, color, rol=None):
        p = P.esfera(nombre, r[0], r[1], r[2], 20, 12, rol or nombre)
        p.V = p.V + np.array(c, float)
        p.color = color
        self.piezas.append(p)
        return p

    def tubo(self, nombre, a, b, r, r2, color, rol=None, n=14):
        a, b = np.array(a, float), np.array(b, float)
        d = b - a
        L = float(np.linalg.norm(d))
        p = P.cilindro(nombre, r, L, n, r2, rol or nombre)
        p.V = p.V + np.array([0, L / 2, 0])
        p.V = p.V @ _rot_a(d).T + a
        p.color = color
        self.piezas.append(p)
        return p

    def cono(self, nombre, base, punta, r, color, rol=None):
        return self.tubo(nombre, base, punta, r, 0.0, color, rol, 16)


def _cuadrupedo(b, H, m, s, a, ojos):
    L = 1.0 * H
    root = b.hueso((0, .45 * H, -.25 * H))
    esp = b.hueso((0, .5 * H, 0.0), root)
    cue = b.hueso((0, .55 * H, .3 * H), esp)
    cab = b.hueso((0, .56 * H, .5 * H), cue)
    col = b.hueso((0, .5 * H, -.48 * H), root)
    b.elip("cuerpo", (0, .5 * H, -.05 * H), (.27 * H, .27 * H, .45 * H), m)
    b.elip("cabeza", (0, .56 * H, .5 * H), (.24 * H, .2 * H, .21 * H), m, "cabeza")
    b.elip("hocico", (0, .5 * H, .66 * H), (.13 * H, .09 * H, .1 * H), _claro(m, .25), "cabeza")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .1 * H, .63 * H, .64 * H), (.035 * H, .045 * H, .02 * H), ojos, "ojos")
        b.cono("oreja", (sx * .12 * H, .72 * H, .5 * H), (sx * .17 * H, .86 * H, .48 * H), .06 * H, s, "orejas")
    for i, (sx, sz) in enumerate(((-1, 1), (1, 1), (-1, -1), (1, -1))):
        x, z = sx * .17 * H, sz * .27 * H - .05 * H
        hid = b.hueso((x, .33 * H, z), esp if sz > 0 else root)
        b.hueso((x, .05 * H, z), hid)
        b.tubo("pata", (x, .36 * H, z), (x, .05 * H, z), .085 * H, .07 * H, s, "patas")
        b.elip("pie", (x, .03 * H, z + .025 * H), (.085 * H, .035 * H, .11 * H), s, "patas")
    b.tubo("cola", (0, .52 * H, -.46 * H), (0, .6 * H, -.66 * H), .05 * H, .02 * H, s, "cola")
    return {"lomo": (0, .74 * H, -.12 * H), "cola": (0, .6 * H, -.66 * H), "cabeza": (0, .56 * H, .5 * H), "hueso_lomo": esp, "hueso_cola": col, "ancho": .27 * H}


def _bipedo(b, H, m, s, a, ojos):
    root = b.hueso((0, .38 * H, 0))
    esp = b.hueso((0, .52 * H, 0), root)
    cue = b.hueso((0, .7 * H, .02 * H), esp)
    cab = b.hueso((0, .8 * H, .03 * H), cue)
    col = b.hueso((0, .3 * H, -.2 * H), root)
    b.elip("cuerpo", (0, .45 * H, 0), (.24 * H, .28 * H, .2 * H), m)
    b.elip("vientre", (0, .43 * H, .12 * H), (.15 * H, .2 * H, .1 * H), _claro(m, .5), "vientre")
    b.elip("cabeza", (0, .8 * H, .03 * H), (.24 * H, .2 * H, .21 * H), m, "cabeza")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .1 * H, .83 * H, .2 * H), (.035 * H, .05 * H, .02 * H), ojos, "ojos")
        b.cono("oreja", (sx * .12 * H, .94 * H, .0), (sx * .2 * H, 1.08 * H * .98, -.02 * H), .06 * H, s, "orejas")
        h1 = b.hueso((sx * .14 * H, .24 * H, 0), root)
        b.hueso((sx * .14 * H, .05 * H, .02 * H), h1)
        b.tubo("pierna", (sx * .14 * H, .26 * H, 0), (sx * .14 * H, .06 * H, 0), .09 * H, .075 * H, s, "patas")
        b.elip("pie", (sx * .14 * H, .03 * H, .05 * H), (.09 * H, .035 * H, .12 * H), s, "patas")
        a1 = b.hueso((sx * .24 * H, .55 * H, .0), esp)
        b.hueso((sx * .3 * H, .4 * H, .08 * H), a1)
        b.tubo("brazo", (sx * .22 * H, .55 * H, 0), (sx * .3 * H, .4 * H, .08 * H), .055 * H, .045 * H, s, "brazos")
    b.tubo("cola", (0, .32 * H, -.15 * H), (0, .42 * H, -.45 * H), .06 * H, .02 * H, s, "cola")
    return {"lomo": (0, .62 * H, -.12 * H), "cola": (0, .42 * H, -.45 * H), "cabeza": (0, .8 * H, .03 * H), "hueso_lomo": esp, "hueso_cola": col, "ancho": .24 * H}


def _bola(b, H, m, s, a, ojos):
    root = b.hueso((0, .45 * H, 0))
    cab = b.hueso((0, .5 * H, .1 * H), root)
    b.elip("cuerpo", (0, .5 * H, 0), (.5 * H, .5 * H, .5 * H), m)
    for sx in (-1, 1):
        b.elip("ojo", (sx * .16 * H, .58 * H, .43 * H), (.06 * H, .08 * H, .03 * H), ojos, "ojos")
        b.elip("pie", (sx * .22 * H, .06 * H, .12 * H), (.1 * H, .06 * H, .15 * H), s, "patas")
    return {"lomo": (0, 1.0 * H, 0), "cola": (0, .5 * H, -.5 * H), "cabeza": (0, .5 * H, .1 * H), "hueso_lomo": root, "hueso_cola": root, "ancho": .5 * H}


def _pez(b, H, m, s, a, ojos):
    L = 1.6 * H
    root = b.hueso((0, .5 * H, 0))
    h1 = b.hueso((0, .5 * H, .3 * L), root)
    c1 = b.hueso((0, .5 * H, -.3 * L), root)
    c2 = b.hueso((0, .5 * H, -.55 * L), c1)
    b.elip("cuerpo", (0, .5 * H, 0), (.28 * H, .4 * H, .45 * L), m)
    b.elip("vientre", (0, .38 * H, .05 * L), (.2 * H, .22 * H, .38 * L), _claro(m, .5), "vientre")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .2 * H, .6 * H, .32 * L), (.05 * H, .06 * H, .04 * H), ojos, "ojos")
        b.elip("aleta", (sx * .3 * H, .4 * H, .0), (.2 * H, .03 * H, .12 * L), s, "aletas")
    b.elip("aleta_dorsal", (0, .92 * H, -.05 * L), (.02 * H, .2 * H, .18 * L), s, "aletas")
    b.elip("cola", (0, .5 * H, -.58 * L), (.02 * H, .3 * H, .1 * L), s, "cola")
    return {"lomo": (0, .9 * H, 0), "cola": (0, .5 * H, -.6 * L), "cabeza": (0, .5 * H, .4 * L), "hueso_lomo": root, "hueso_cola": c2, "ancho": .28 * H}


def _ave(b, H, m, s, a, ojos):
    root = b.hueso((0, .45 * H, 0))
    esp = b.hueso((0, .55 * H, .0), root)
    cab = b.hueso((0, .8 * H, .1 * H), esp)
    col = b.hueso((0, .4 * H, -.28 * H), root)
    b.elip("cuerpo", (0, .5 * H, -.02 * H), (.24 * H, .27 * H, .3 * H), m)
    b.elip("cabeza", (0, .8 * H, .1 * H), (.17 * H, .16 * H, .16 * H), m, "cabeza")
    b.cono("pico", (0, .78 * H, .22 * H), (0, .76 * H, .38 * H), .06 * H, "#f0a830", "pico")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .1 * H, .84 * H, .2 * H), (.03 * H, .04 * H, .02 * H), ojos, "ojos")
        a1 = b.hueso((sx * .22 * H, .55 * H, 0), esp)
        b.hueso((sx * .45 * H, .5 * H, -.05 * H), a1)
        b.elip("ala", (sx * .42 * H, .5 * H, -.04 * H), (.22 * H, .04 * H, .17 * H), s, "alas")
        h1 = b.hueso((sx * .1 * H, .22 * H, 0), root)
        b.tubo("pata", (sx * .1 * H, .26 * H, 0), (sx * .1 * H, .02 * H, 0), .025 * H, .02 * H, "#f0a830", "patas")
    b.elip("cola", (0, .42 * H, -.34 * H), (.1 * H, .03 * H, .16 * H), s, "cola")
    return {"lomo": (0, .75 * H, -.1 * H), "cola": (0, .42 * H, -.5 * H), "cabeza": (0, .8 * H, .1 * H), "hueso_lomo": esp, "hueso_cola": col, "ancho": .24 * H}


def _serpiente(b, H, m, s, a, ojos):
    L = 2.4 * H
    n = 9
    prev = None
    for i in range(n):
        t = i / (n - 1)
        x = math.sin(t * 5) * .12 * H
        z = -t * L * .8 + .2 * L
        r = (0.17 - 0.12 * t) * H if i else .2 * H
        y = r
        prev = b.hueso((x, y, z), prev)
        b.elip(f"seg{i}", (x, y, z), (r, r, (L / n) * .75), m if i % 2 == 0 else _claro(m, .15), "cuerpo")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .11 * H, .26 * H, .24 * L), (.03 * H, .04 * H, .02 * H), ojos, "ojos")
    return {"lomo": (0, .3 * H, 0), "cola": (0, .05 * H, -.6 * L), "cabeza": (0, .2 * H, .2 * L), "hueso_lomo": 0, "hueso_cola": prev, "ancho": .17 * H}


def _insecto(b, H, m, s, a, ojos):
    root = b.hueso((0, .45 * H, 0))
    cab = b.hueso((0, .5 * H, .3 * H), root)
    b.elip("cuerpo", (0, .45 * H, -.1 * H), (.2 * H, .2 * H, .35 * H), m)
    b.elip("cabeza", (0, .5 * H, .3 * H), (.17 * H, .16 * H, .15 * H), m, "cabeza")
    for sx in (-1, 1):
        b.elip("ojo", (sx * .1 * H, .56 * H, .38 * H), (.05 * H, .06 * H, .04 * H), ojos, "ojos")
        b.cono("antena", (sx * .06 * H, .62 * H, .32 * H), (sx * .14 * H, .85 * H, .36 * H), .02 * H, s, "antenas")
        a1 = b.hueso((sx * .15 * H, .6 * H, -.1 * H), root)
        b.elip("ala", (sx * .3 * H, .62 * H, -.12 * H), (.2 * H, .02 * H, .12 * H), _claro(s, .5), "alas")
        for k in range(3):
            z = .1 * H - k * .16 * H
            h1 = b.hueso((sx * .15 * H, .3 * H, z), root)
            b.tubo("pata", (sx * .14 * H, .35 * H, z), (sx * .3 * H, .02 * H, z), .02 * H, .015 * H, s, "patas")
    return {"lomo": (0, .62 * H, -.1 * H), "cola": (0, .4 * H, -.45 * H), "cabeza": (0, .5 * H, .3 * H), "hueso_lomo": root, "hueso_cola": root, "ancho": .2 * H}


def _tentaculos(b, H, m, s, a, ojos):
    root = b.hueso((0, .6 * H, 0))
    b.elip("cuerpo", (0, .65 * H, 0), (.32 * H, .3 * H, .3 * H), m)
    for sx in (-1, 1):
        b.elip("ojo", (sx * .13 * H, .7 * H, .27 * H), (.05 * H, .07 * H, .03 * H), ojos, "ojos")
    for k in range(6):
        ang = 2 * math.pi * k / 6
        x, z = math.cos(ang) * .2 * H, math.sin(ang) * .2 * H
        h1 = b.hueso((x, .4 * H, z), root)
        b.hueso((x * 1.4, .12 * H, z * 1.4), h1)
        b.tubo("tentaculo", (x, .45 * H, z), (x * 1.5, .05 * H, z * 1.5), .06 * H, .02 * H, s, "tentaculos")
    return {"lomo": (0, .95 * H, 0), "cola": (0, .5 * H, -.3 * H), "cabeza": (0, .65 * H, 0), "hueso_lomo": root, "hueso_cola": root, "ancho": .3 * H}


PLANTILLAS = {"cuadrupedo": _cuadrupedo, "bipedo": _bipedo, "bola": _bola, "pez": _pez, "ave": _ave, "serpiente": _serpiente, "insecto": _insecto, "tentaculos": _tentaculos}


def _rasgos(b, ancla, rasgo, acento, H, m):
    lomo, cola, cab, esp, hcol, w = ancla["lomo"], ancla["cola"], ancla["cabeza"], ancla["hueso_lomo"], ancla["hueso_cola"], ancla["ancho"]
    if rasgo == "bulbo":                                          # bulbo de planta sobre el lomo, con su brote
        c = np.array(lomo) + np.array([0, .08 * H, 0])
        b.elip("bulbo", c, (.26 * H, .22 * H, .26 * H), acento, "bulbo")
        b.cono("brote", c + np.array([0, .16 * H, 0]), c + np.array([0, .38 * H, .02 * H]), .1 * H, _claro(acento, .15), "bulbo")
        for k in range(5):
            ang = 2 * math.pi * k / 5
            b.elip("mancha", c + np.array([math.cos(ang) * .2 * H, .03 * H, math.sin(ang) * .2 * H]), (.05 * H, .04 * H, .05 * H), _oscuro(acento, .75), "bulbo")
    elif rasgo == "llama":
        b.cono("llama", cola, np.array(cola) + np.array([0, .25 * H, -.05 * H]), .09 * H, acento, "llama")
        b.cono("llama_i", cola, np.array(cola) + np.array([0, .14 * H, -.03 * H]), .05 * H, "#fbe08a", "llama")
    elif rasgo == "rayo":
        a_ = np.array(cola)
        pts = [a_, a_ + np.array([0, .12 * H, -.06 * H]), a_ + np.array([0, .08 * H, -.02 * H]), a_ + np.array([0, .26 * H, -.1 * H])]
        for i in range(3):
            b.tubo("rayo", pts[i], pts[i + 1], .035 * H, .03 * H, acento, "rayo")
    elif rasgo == "pinchos":
        for k in range(5):
            x = (k - 2) * .09 * H
            b.cono("pincho", np.array(lomo) + np.array([x, 0, -.1 * H + abs(x) * .6]), np.array(lomo) + np.array([x, .2 * H, -.12 * H]), .045 * H, acento, "pinchos")
    elif rasgo == "aletas":
        b.elip("aleta", np.array(cola) + np.array([0, .03 * H, -.02 * H]), (.02 * H, .15 * H, .1 * H), acento, "aletas")
    elif rasgo == "alas":
        for sx in (-1, 1):
            b.elip("ala", np.array(lomo) + np.array([sx * .3 * H, .08 * H, 0]), (.28 * H, .03 * H, .16 * H), acento, "alas")


def crear(ref):
    """Spec janus.objeto/1 (malla con esqueleto) de una referencia: {nombre, altura_m, forma, color, tipos}."""
    H = float(ref.get("altura_m") or 0.8)
    forma = ref.get("forma") or "cuadrupedo"
    plant = PLANTILLAS[EQUIV.get(forma, forma)] if EQUIV.get(forma, forma) in PLANTILLAS else _cuadrupedo
    m = COLORES.get(ref.get("color") or "", None) or (ref["color"] if str(ref.get("color", "")).startswith("#") else "#8a8a94")
    tipos = [t.lower() for t in (ref.get("tipos") or [])]
    acento, rasgo = None, None
    for t in tipos:
        if t in TIPOS:
            acento, rasgo = TIPOS[t]
            break
    s = _oscuro(m, .72)
    b = _B()
    ancla = plant(b, H, m, s, acento or s, "#c8282c")
    if rasgo:
        _rasgos(b, ancla, rasgo, acento, H, m)
    pcs = b.piezas
    lo, hi = P.caja_limites(pcs)
    d = np.array([-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2])
    for p in pcs:
        p.V = p.V + d
    for h in b.huesos:
        h["pos"] = [round(float(x), 5) for x in (np.array(h["pos"]) + d)]
    lo, hi = P.caja_limites(pcs)
    largo = EQUIV.get(forma, forma) in ("serpiente", "pez")                # de una serpiente o un pez la referencia da la longitud, no la altura
    k = H / max(float(hi[2] - lo[2]) if largo else float(hi[1] - lo[1]), 1e-9)
    for p in pcs:
        p.V = p.V * k
    for h in b.huesos:
        h["pos"] = [round(float(x) * k, 5) for x in h["pos"]]
    spec = P.a_spec(pcs, ref.get("nombre") or "criatura", {"referencia": {k_: v for k_, v in ref.items() if k_ in ("nombre", "altura_m", "peso_kg", "forma", "color", "tipos", "fuentes")}})
    spec["malla"]["esqueleto"] = {"huesos": b.huesos}
    return spec
