"""Recetas: cómo se compone con piezas básicas cada objeto que la IA sabe «dibujar» sin imágenes de referencia.
Añadir un objeto nuevo = añadir una función con @receta. El tamaño que devuelve cada una es el típico del objeto real (en metros);
luego se escala a lo que pida el usuario. Cada pieza lleva el nombre de su parte (`rol`), así se puede pintar «el asa azul» o «las patas negras»."""
import math

import numpy as np

from app.ai.fast import piezas as P

RECETAS = {}          # nombre -> dict(f, sinonimos, alto, partes, opc, imprimible)
PRIMITIVAS = {}       # palabra -> función(o) para las formas sueltas (cubo, cilindro...)


def receta(nombre, *sinonimos, alto=0.3, partes=(), opc=(), color="#b9b9c4", detalle=None):
    def deco(f):
        RECETAS[nombre] = dict(f=f, sinonimos=(nombre,) + sinonimos, alto=alto, partes=tuple(partes), opc=set(opc), color=color, detalle=detalle)
        return f
    return deco


class Opc:
    """Lo que se pidió: partes opcionales presentes (`con`) y partes quitadas (`sin`)."""
    def __init__(self, con=(), sin=()):
        self.con, self.sin = set(con), set(sin)

    def tiene(self, parte, defecto=True):
        if parte in self.sin:
            return False
        return defecto or parte in self.con


# ---------------------------------------------------------------- ayudas ----------
def B(nombre, w, h, d, x=0.0, y0=0.0, z=0.0, rol=None, color=None, **mov):
    p = P.mover(P.caja(nombre, w, h, d, rol or nombre), x, y0 + h / 2, z, **mov)
    p.color = color
    return p


def C(nombre, r, h, x=0.0, y0=0.0, z=0.0, rol=None, color=None, r2=None, n=20, **mov):
    p = P.mover(P.cilindro(nombre, r, h, n, r2, rol or nombre), x, y0 + h / 2, z, **mov)
    p.color = color
    return p


def S(nombre, r, x=0.0, yc=0.0, z=0.0, rol=None, color=None, ry=None, rz=None, **mov):
    p = P.mover(P.esfera(nombre, r, ry, rz, rol=rol or nombre), x, yc, z, **mov)
    p.color = color
    return p


def T(nombre, R, r, x=0.0, yc=0.0, z=0.0, rol=None, color=None, **mov):
    p = P.mover(P.toro(nombre, R, r, rol=rol or nombre), x, yc, z, **mov)
    p.color = color
    return p


def L(nombre, pts, grosor, x=0.0, y0=0.0, z=0.0, rol=None, color=None, **mov):
    """Lámina: el perfil (u, v) se dibuja en el plano XY (v hacia arriba) y se extruye `grosor` a lo largo de Z; el perfil conserva su posición (y0 se suma a v)."""
    p = P.mover(P.prisma(nombre, [(u, -v) for u, v in pts], grosor, rol or nombre), 0, 0, 0, rx=90)
    p = P.mover(p, x, y0, z, **mov)
    p.color = color
    return p


def R(nombre, perfil, rol=None, color=None, n=24, x=0.0, z=0.0, **mov):
    p = P.mover(P.revolucion(nombre, perfil, n, rol or nombre), x, 0.0, z, **mov)
    p.color = color
    return p


def PR(nombre, poligono, h, y0=0.0, x=0.0, z=0.0, rol=None, color=None, **mov):
    p = P.mover(P.prisma(nombre, poligono, h, rol or nombre), x, y0 + h / 2, z, **mov)
    p.color = color
    return p


def _tablero_y_patas(w, d, alto, grosor, pata, patas_color=None):
    out = [B("tablero", w, grosor, d, 0, alto - grosor, 0, "tablero")]
    for sx in (-1, 1):
        for sz in (-1, 1):
            out.append(B("pata", pata, alto - grosor, pata, sx * (w / 2 - pata / 2), 0, sz * (d / 2 - pata / 2), "patas", patas_color))
    return out


# ---------------------------------------------------------------- recipientes ----------
@receta("taza", "tazon", "jarra", "chocolatera", alto=0.095, partes=("cuerpo", "asa", "liquido"), opc=("liquido",), color="#e8e8ee")
def taza(o):
    out = [R("cuerpo", [(0.0, 0.0), (0.032, 0.0), (0.04, 0.095), (0.0, 0.095)], "cuerpo")]
    out[0] = R("cuerpo", [(0, 0), (0.032, 0), (0.038, 0.01), (0.042, 0.095), (0.037, 0.095), (0.033, 0.012), (0, 0.012)], "cuerpo")
    if o.tiene("asa"):
        out.append(T("asa", 0.022, 0.0045, 0.05, 0.05, 0, "asa", rx=90, escala=(1, 1, 1.0)))
    if "liquido" in o.con:
        out.append(C("liquido", 0.035, 0.002, 0, 0.075, 0, "liquido", "#6b3f1d"))
    return out


@receta("vaso", alto=0.12, partes=("cuerpo",), color="#bfe3f2")
def vaso(o):
    return [R("cuerpo", [(0, 0), (0.028, 0), (0.037, 0.12), (0.034, 0.12), (0.026, 0.008), (0, 0.008)], "cuerpo")]


@receta("botella", "frasco", alto=0.28, partes=("cuerpo", "tapon"), color="#3f8f5a")
def botella(o):
    out = [R("cuerpo", [(0, 0), (0.035, 0), (0.037, 0.02), (0.037, 0.15), (0.03, 0.19), (0.013, 0.215), (0.013, 0.27), (0.016, 0.27), (0.016, 0.28), (0, 0.28)], "cuerpo")]
    if o.tiene("tapon"):
        out.append(C("tapon", 0.017, 0.015, 0, 0.268, 0, "tapon", "#d9a441"))
    return out


@receta("jarron", "florero", "vasija", "urna", alto=0.3, partes=("cuerpo",), color="#c97b4a")
def jarron(o):
    return [R("cuerpo", [(0, 0), (0.06, 0), (0.09, 0.08), (0.1, 0.15), (0.08, 0.23), (0.045, 0.27), (0.05, 0.3), (0.04, 0.3), (0.035, 0.27), (0.0, 0.27)], "cuerpo")]


@receta("copa", alto=0.2, partes=("cuerpo", "pie"), color="#d8ecf4")
def copa(o):
    return [R("pie", [(0, 0), (0.05, 0), (0.05, 0.006), (0.008, 0.012), (0.008, 0.09)], "pie"),
            R("cuerpo", [(0, 0.085), (0.01, 0.09), (0.04, 0.12), (0.05, 0.19), (0.047, 0.2), (0.0, 0.1)], "cuerpo")]


@receta("plato", "bandeja", alto=0.025, partes=("cuerpo",), color="#f2f2f5")
def plato(o):
    return [R("cuerpo", [(0, 0), (0.07, 0), (0.1, 0.02), (0.11, 0.024), (0.1, 0.026), (0.07, 0.008), (0, 0.008)], "cuerpo", n=32)]


@receta("cuenco", "bol", alto=0.07, partes=("cuerpo",), color="#d9b38c")
def cuenco(o):
    pts = [(0.0, 0.0), (0.03, 0.0)] + [(0.03 + 0.06 * math.sin(a), 0.06 - 0.058 * math.cos(a)) for a in np.linspace(0.3, 1.45, 7)]
    inner = [(r - 0.004, y + 0.002) for r, y in reversed(pts[2:])]
    return [R("cuerpo", pts + inner + [(0.0, 0.0 + 0.008)], "cuerpo")]


@receta("maceta", alto=0.16, partes=("cuerpo", "tierra", "planta"), opc=("planta",), color="#b5603a")
def maceta(o):
    out = [R("cuerpo", [(0, 0), (0.05, 0), (0.076, 0.16), (0.07, 0.16), (0.045, 0.012), (0, 0.012)], "cuerpo"), C("tierra", 0.068, 0.004, 0, 0.13, 0, "tierra", "#4a3220")]
    if o.tiene("planta", False):
        out += [C("tallo", 0.004, 0.18, 0, 0.13, 0, "planta", "#3d8a3a"), S("hoja", 0.05, 0.04, 0.3, 0, "planta", "#3d8a3a", 0.012, 0.025, rz=25), S("hoja", 0.05, -0.04, 0.26, 0, "planta", "#3d8a3a", 0.012, 0.025, rz=-25)]
    return out


# ---------------------------------------------------------------- muebles ----------
@receta("mesa", "escritorio", alto=0.75, partes=("tablero", "patas"), color="#a9763f")
def mesa(o):
    return _tablero_y_patas(1.2, 0.7, 0.75, 0.05, 0.06)


@receta("mesita", "taburete", alto=0.45, partes=("tablero", "patas"), color="#a9763f")
def mesita(o):
    return _tablero_y_patas(0.4, 0.4, 0.45, 0.04, 0.04)


@receta("silla", alto=0.95, partes=("asiento", "patas", "respaldo"), color="#a9763f")
def silla(o):
    out = [B("asiento", 0.42, 0.04, 0.42, 0, 0.43, 0, "asiento")]
    for sx in (-1, 1):
        for sz in (-1, 1):
            out.append(B("pata", 0.04, 0.43, 0.04, sx * 0.19, 0, sz * 0.19, "patas"))
    for sx in (-1, 1):
        out.append(B("montante", 0.04, 0.45, 0.04, sx * 0.19, 0.47, -0.19, "respaldo"))
    out.append(B("travesano", 0.42, 0.14, 0.03, 0, 0.78, -0.19, "respaldo"))
    return out


@receta("banco", alto=0.5, partes=("asiento", "patas"), color="#a9763f")
def banco(o):
    return [B("asiento", 1.2, 0.05, 0.35, 0, 0.45, 0, "asiento")] + [B("pata", 0.05, 0.45, 0.3, sx * 0.5, 0, 0, "patas") for sx in (-1, 1)]


@receta("cama", alto=0.55, partes=("base", "colchon", "almohada", "cabecero"), color="#a9763f")
def cama(o):
    return [B("base", 1.0, 0.25, 2.0, 0, 0.1, 0, "base"), B("colchon", 0.95, 0.2, 1.95, 0, 0.35, 0, "colchon", "#e9ecf4"),
            B("almohada", 0.5, 0.1, 0.3, 0, 0.55, -0.7, "almohada", "#ffffff"), B("cabecero", 1.0, 0.55, 0.06, 0, 0.1, -0.99, "cabecero")] \
        + [B("pata", 0.06, 0.1, 0.06, sx * 0.47, 0, sz * 0.97, "base") for sx in (-1, 1) for sz in (-1, 1)]


@receta("sofa", "sillon", alto=0.85, partes=("asiento", "respaldo", "brazos"), color="#5c6f99")
def sofa(o):
    return [B("asiento", 1.8, 0.25, 0.8, 0, 0.15, 0.05, "asiento"), B("respaldo", 1.8, 0.5, 0.2, 0, 0.4, -0.3, "respaldo")] \
        + [B("brazo", 0.2, 0.35, 0.85, sx * 0.9, 0.15, 0, "brazos") for sx in (-1, 1)] + [B("pata", 0.06, 0.15, 0.06, sx * 0.82, 0, sz * 0.35, "patas", "#3d2b1a") for sx in (-1, 1) for sz in (-1, 1)]


@receta("estanteria", "libreria", "estante", alto=1.8, partes=("estructura", "baldas"), color="#a9763f")
def estanteria(o):
    out = [B("lado", 0.03, 1.8, 0.3, sx * 0.485, 0, 0, "estructura") for sx in (-1, 1)]
    out += [B("balda", 0.94, 0.03, 0.3, 0, y, 0, "baldas") for y in (0, 0.45, 0.9, 1.35, 1.77)]
    return out


@receta("lampara", "flexo", alto=0.5, partes=("base", "pie", "pantalla"), color="#f0d898")
def lampara(o):
    return [C("base", 0.08, 0.02, 0, 0, 0, "base", "#3a3a40"), C("pie", 0.008, 0.3, 0, 0.02, 0, "pie", "#3a3a40"),
            R("pantalla", [(0.05, 0.32), (0.11, 0.5), (0.105, 0.5), (0.045, 0.32)], "pantalla")]


@receta("farola", "poste", alto=4.0, partes=("poste", "lampara"), color="#2f3338")
def farola(o):
    return [C("base", 0.14, 0.12, 0, 0, 0, "poste"), C("poste", 0.05, 3.8, 0, 0.12, 0, "poste"), B("brazo", 0.5, 0.05, 0.05, 0.22, 3.8, 0, "poste"),
            S("lampara", 0.14, 0.45, 3.8, 0, "lampara", "#ffe9a0")]


@receta("escalera", alto=1.0, partes=("peldanos",), color="#a9763f")
def escalera(o):
    return [B("peldano", 1.0, 0.2 * (i + 1), 0.25, 0, 0, i * 0.25, "peldanos") for i in range(5)]


@receta("valla", "cerca", alto=1.0, partes=("postes", "listones"), color="#a9763f")
def valla(o):
    return [B("poste", 0.1, 1.0, 0.1, x * 0.5, 0, 0, "postes") for x in range(-3, 4)] + [B("liston", 3.1, 0.1, 0.04, 0, y, 0.07, "listones") for y in (0.25, 0.65)]


# ---------------------------------------------------------------- edificios ----------
@receta("casa", "cabana", "choza", "vivienda", alto=5.0, partes=("paredes", "tejado", "puerta", "ventanas", "chimenea"), color="#e6d2a8")
def casa(o):
    out = [B("paredes", 6.0, 3.0, 5.0, 0, 0, 0, "paredes"), L("tejado", [(-3.4, 0.0), (3.4, 0.0), (0.0, 2.2)], 5.8, 0, 3.0, 0, "tejado", "#a04b3a"),
           B("puerta", 1.0, 2.0, 0.1, 0, 0, 2.5, "puerta", "#6b4325")]
    for sx in (-1.8, 1.8):
        out.append(B("ventana", 1.0, 1.0, 0.1, sx, 1.1, 2.5, "ventanas", "#9fd3ea"))
    if o.tiene("chimenea"):
        out.append(B("chimenea", 0.6, 1.6, 0.6, 1.8, 3.2, -1.2, "chimenea", "#8a8a8a"))
    return out


@receta("torre", alto=12.0, partes=("fuste", "almenas", "techo"), color="#b9b4a8")
def torre(o):
    out = [C("fuste", 2.0, 9.0, 0, 0, 0, "fuste", n=24), C("base", 2.4, 1.0, 0, 0, 0, "fuste", n=24)]
    out.append(C("corona", 2.5, 0.8, 0, 9.0, 0, "almenas", n=24))
    for i in range(8):
        a = 2 * math.pi * i / 8
        out.append(B("almena", 0.7, 0.8, 0.7, 2.2 * math.cos(a), 9.8, 2.2 * math.sin(a), "almenas", ry=-math.degrees(a)))
    out.append(C("techo", 2.2, 3.0, 0, 9.8, 0, "techo", "#a04b3a", r2=0.0, n=24))
    return out


@receta("castillo", "fortaleza", alto=14.0, partes=("muros", "torres", "techos", "puerta"), color="#b9b4a8")
def castillo(o):
    out = [B("muro", 10, 4.0, 10, 0, 0, 0, "muros")]
    for sx in (-1, 1):
        for sz in (-1, 1):
            out += [C("torre", 1.8, 8.0, sx * 5, 0, sz * 5, "torres"), C("techo", 2.2, 3.0, sx * 5, 8.0, sz * 5, "techos", "#a04b3a", r2=0.0)]
    out.append(B("puerta", 2.0, 2.6, 0.2, 0, 0, 5.05, "puerta", "#5a3b20"))
    out.append(B("torreon", 3.5, 7.0, 3.5, 0, 4.0, 0, "torres"))
    out.append(C("techo", 2.7, 3.0, 0, 11.0, 0, "techos", "#a04b3a", r2=0.0))
    return out


@receta("puente", alto=2.0, partes=("tablero", "arcos"), color="#b9b4a8")
def puente(o):
    out = [B("tablero", 12, 0.4, 3, 0, 1.6, 0, "tablero")]
    for x in (-3.5, 0, 3.5):
        out.append(B("pilar", 1.0, 1.6, 2.6, x, 0, 0, "arcos"))
    out += [B("baranda", 12, 0.5, 0.15, 0, 2.0, sz * 1.4, "tablero") for sz in (-1, 1)]
    return out


# ---------------------------------------------------------------- vehículos ----------
@receta("cohete", "nave", "misil", alto=3.0, partes=("cuerpo", "punta", "aletas", "ventana"), color="#e8e8ee")
def cohete(o):
    out = [C("cuerpo", 0.4, 2.0, 0, 0.2, 0, "cuerpo", n=24), C("punta", 0.4, 0.8, 0, 2.2, 0, "punta", "#d33a2f", r2=0.0, n=24),
           S("ventana", 0.15, 0, 1.5, 0.37, "ventana", "#7fc4ea", rz=0.06), C("tobera", 0.3, 0.25, 0, 0.0, 0, "aletas", "#3a3a40", r2=0.2, n=16)]
    out += [L("aleta", [(0.35, 0.3), (0.9, 0.0), (0.9, 0.4), (0.35, 1.1)], 0.07, 0, 0.0, 0, "aletas", "#d33a2f", ry=a) for a in (0, 120, 240)]
    return out


@receta("coche", "auto", "automovil", "furgoneta", alto=1.4, partes=("carroceria", "ruedas", "cristales"), color="#c0392b")
def coche(o):
    out = [B("carroceria", 1.8, 0.5, 4.2, 0, 0.3, 0, "carroceria"), B("cabina", 1.6, 0.5, 2.1, 0, 0.8, -0.2, "carroceria"), B("cristal", 1.62, 0.36, 1.9, 0, 0.86, -0.2, "cristales", "#9fd3ea")]
    for sx in (-1, 1):
        for sz in (-1.35, 1.35):
            out.append(C("rueda", 0.34, 0.25, sx * 0.9, 0.0, sz, "ruedas", "#222226", rz=90, n=20))
            out[-1].V = out[-1].V + np.array([0, 0.34 - 0.125 * 0, 0])
    return out


@receta("barco", "bote", "velero", alto=3.5, partes=("casco", "mastil", "vela"), color="#8a5a33")
def barco(o):
    return [PR("casco", [(-0.9, -2.0), (0.9, -2.0), (0.9, 1.0), (0.0, 2.8), (-0.9, 1.0)], 0.9, 0, 0, 0, "casco"), C("mastil", 0.06, 3.2, 0, 0.9, 0, "mastil", "#5a3b20"),
            L("vela", [(-1.2, 0.0), (1.2, 0.0), (-1.2, 2.4)], 0.04, 0, 1.2, 0, "vela", "#f4f1e8", ry=90)]


@receta("avion", "aeroplano", alto=1.6, partes=("fuselaje", "alas", "cola"), color="#dfe3ea")
def avion(o):
    fus = R("fuselaje", [(0, 0), (0.4, 0.7), (0.5, 2.0), (0.4, 5.0), (0.15, 6.5), (0, 7.0)], "fuselaje", rx=90)
    fus.V = fus.V + np.array([0, 0.5, -3.5])
    return [fus, B("ala", 7.0, 0.1, 1.5, 0, 0.1, 0.2, "alas", "#c0c6d0"), B("cola", 2.6, 0.08, 0.9, 0, 0.55, -3.1, "cola", "#c0c6d0"), B("deriva", 0.08, 1.3, 1.0, 0, 0.5, -3.05, "cola", "#c0c6d0")]


# ---------------------------------------------------------------- armas y herramientas ----------
@receta("espada", alto=1.1, partes=("hoja", "guarda", "empunadura", "pomo"), color="#c9ced6")
def espada(o):
    return [L("hoja", [(-0.03, 0.0), (0.03, 0.0), (0.03, 0.7), (0.0, 0.78), (-0.03, 0.7)], 0.012, 0, 0.2, 0, "hoja"),
            B("guarda", 0.2, 0.025, 0.03, 0, 0.19, 0, "guarda", "#b8923a"), C("empunadura", 0.014, 0.16, 0, 0.03, 0, "empunadura", "#5a3b20"),
            S("pomo", 0.025, 0, 0.02, 0, "pomo", "#b8923a")]


@receta("hacha", alto=0.9, partes=("mango", "hoja"), color="#b0b5bd")
def hacha(o):
    return [C("mango", 0.02, 0.9, 0, 0, 0, "mango", "#7a5230"), L("hoja", [(0.0, 0.55), (0.22, 0.45), (0.22, 0.85), (0.0, 0.75)], 0.025, 0, 0, 0, "hoja")]


@receta("martillo", "maza", alto=0.4, partes=("mango", "cabeza"), color="#9aa0aa")
def martillo(o):
    return [C("mango", 0.018, 0.38, 0, 0, 0, "mango", "#7a5230"), B("cabeza", 0.16, 0.05, 0.05, 0, 0.33, 0, "cabeza")]


@receta("escudo", alto=0.8, partes=("cuerpo", "emblema"), color="#2d5fa8")
def escudo(o):
    return [L("escudo", [(-0.25, 0.8), (0.25, 0.8), (0.25, 0.35), (0.0, 0.0), (-0.25, 0.35)], 0.04, 0, 0, 0, "cuerpo"),
            S("emblema", 0.09, 0, 0.5, 0.02, "emblema", "#e8c547", ry=0.09, rz=0.025)]


@receta("llave", alto=0.12, partes=("cuerpo",), color="#c8a24a")
def llave(o):
    return [T("anillo", 0.025, 0.007, 0, 0.1, 0, "cuerpo", rx=90), C("vastago", 0.006, 0.09, 0, 0.0, 0, "cuerpo"), B("diente", 0.025, 0.012, 0.01, 0.015, 0.0, 0, "cuerpo"),
            B("diente", 0.02, 0.012, 0.01, 0.012, 0.02, 0, "cuerpo")]


@receta("pala", alto=1.2, partes=("mango", "hoja"), color="#9aa0aa")
def pala(o):
    return [C("mango", 0.015, 1.0, 0, 0.2, 0, "mango", "#7a5230"), B("hoja", 0.2, 0.3, 0.015, 0, 0.0, 0, "hoja")]


# ---------------------------------------------------------------- naturaleza ----------
@receta("seta", "hongo", alto=0.15, partes=("sombrero", "pie", "manchas"), color="#d33a2f")
def seta(o):
    out = [C("pie", 0.03, 0.09, 0, 0, 0, "pie", "#efe6d2", r2=0.04), R("sombrero", [(0, 0.07), (0.05, 0.075), (0.09, 0.1), (0.07, 0.14), (0.0, 0.155)], "sombrero")]
    for a, rr, y in ((10, 0.045, 0.13), (140, 0.055, 0.12), (250, 0.04, 0.125)):
        out.append(S("mancha", 0.012, rr * math.cos(math.radians(a)), y, rr * math.sin(math.radians(a)), "manchas", "#ffffff", ry=0.008))
    return out


@receta("flor", "margarita", "tulipan", alto=0.4, partes=("petalos", "tallo", "centro"), color="#e45a9b")
def flor(o):
    out = [C("tallo", 0.006, 0.3, 0, 0, 0, "tallo", "#3d8a3a"), S("centro", 0.025, 0, 0.31, 0, "centro", "#f2c230", ry=0.02),
           P.mover(S("hoja", 0.05, 0, 0, 0, "tallo", "#3d8a3a", ry=0.01, rz=0.025), 0.045, 0.1, 0, rz=20)]
    for i in range(8):
        a = 45 * i
        out.append(P.mover(S("petalo", 0.035, 0, 0, 0, "petalos", ry=0.008, rz=0.018), 0.05 * math.cos(math.radians(a)), 0.31, 0.05 * math.sin(math.radians(a)), ry=-a))
    return out


@receta("cactus", alto=0.5, partes=("cuerpo", "flor"), color="#3d8a4a")
def cactus(o):
    return [R("cuerpo", [(0, 0), (0.07, 0), (0.08, 0.1), (0.07, 0.32), (0.04, 0.37), (0, 0.38)], "cuerpo"), C("brazo", 0.028, 0.09, 0.095, 0.17, 0, "cuerpo", rz=90),
            C("brazo", 0.028, 0.12, 0.155, 0.17, 0, "cuerpo"), S("flor", 0.022, 0.0, 0.395, 0, "flor", "#e45a9b")]


@receta("roca", "piedra", "peña", "pena", "roca_grande", alto=0.5, partes=("cuerpo",), color="#8a8a90")
def roca(o):
    rng = np.random.RandomState(7)
    p = P.esfera("roca", 0.4, 0.28, 0.34, nu=12, nv=8)
    p.V = p.V * (1 + 0.18 * (rng.rand(len(p.V), 1) - 0.5))
    p.V = p.V + np.array([0, 0.25, 0])
    p.rol = "cuerpo"
    return [p]


@receta("nube", alto=0.4, partes=("cuerpo",), color="#f4f6fa")
def nube(o):
    return [S("n", 0.3, 0, 0.3, 0, "cuerpo", ry=0.22), S("n", 0.25, 0.28, 0.3, 0, "cuerpo", ry=0.2), S("n", 0.22, -0.3, 0.28, 0, "cuerpo", ry=0.18), S("n", 0.2, 0.1, 0.42, 0, "cuerpo", ry=0.17)]


@receta("estrella", alto=0.3, partes=("cuerpo",), color="#f2c230")
def estrella(o):
    return [L("estrella", [(x, -y) for x, y in P.estrella(5, 0.15, 0.06)], 0.04, 0, 0, 0, "cuerpo")]


@receta("corazon", alto=0.3, partes=("cuerpo",), color="#d9283c")
def corazon(o):
    pts = [(16 * math.sin(2 * math.pi * i / 40) ** 3 * 0.01, (13 * math.cos(2 * math.pi * i / 40) - 5 * math.cos(4 * math.pi * i / 40) - 2 * math.cos(6 * math.pi * i / 40) - math.cos(8 * math.pi * i / 40)) * 0.01) for i in range(40)]
    return [L("corazon", pts, 0.05, 0, 0.17, 0, "cuerpo")]


# ---------------------------------------------------------------- objetos varios ----------
@receta("cofre", "arcon", alto=0.5, partes=("cuerpo", "tapa", "cierre", "bandas"), color="#8a5a33")
def cofre(o):
    arco = [(0.225 * math.cos(math.pi * i / 12), 0.2 * math.sin(math.pi * i / 12)) for i in range(13)]
    out = [B("cuerpo", 0.7, 0.3, 0.45, 0, 0, 0, "cuerpo"), L("tapa", arco, 0.7, 0, 0.3, 0, "tapa", ry=90),
           B("cierre", 0.08, 0.09, 0.03, 0, 0.27, 0.23, "cierre", "#d9a441")]
    out += [B("banda", 0.05, 0.3, 0.47, x, 0, 0, "bandas", "#3a3a40") for x in (-0.28, 0.28)]
    return out


@receta("libro", "cuaderno", alto=0.04, partes=("tapas", "paginas"), color="#7a3b2e")
def libro(o):
    return [B("tapa_i", 0.16, 0.006, 0.23, 0, 0, 0, "tapas"), B("tapa_s", 0.16, 0.006, 0.23, 0, 0.034, 0, "tapas"), B("paginas", 0.15, 0.028, 0.22, 0.005, 0.006, 0, "paginas", "#f4efe0"),
            B("lomo", 0.012, 0.04, 0.23, -0.074, 0, 0, "tapas")]


@receta("vela", alto=0.2, partes=("cera", "llama"), color="#f4efe0")
def vela(o):
    return [C("cera", 0.025, 0.15, 0, 0, 0, "cera"), C("mecha", 0.002, 0.02, 0, 0.15, 0, "mecha", "#222"), S("llama", 0.012, 0, 0.18, 0, "llama", "#ffb938", ry=0.022)]


@receta("sombrero", alto=0.2, partes=("copa", "ala", "cinta"), color="#6b4a2b")
def sombrero(o):
    return [C("ala", 0.15, 0.01, 0, 0, 0, "ala", n=28), C("copa", 0.08, 0.12, 0, 0.01, 0, "copa", r2=0.07, n=24), C("cinta", 0.082, 0.025, 0, 0.012, 0, "cinta", "#a02828", r2=0.077, n=24)]


@receta("corona", alto=0.14, partes=("aro", "puntas", "gemas"), color="#e8c547")
def corona(o):
    out = [R("aro", [(0.063, 0), (0.07, 0), (0.07, 0.05), (0.063, 0.05)], "aro", n=24)]
    for i in range(6):
        a = 2 * math.pi * i / 6
        out.append(C("punta", 0.017, 0.07, 0.067 * math.cos(a), 0.05, 0.067 * math.sin(a), "puntas", r2=0.0, n=8))
        out.append(S("gema", 0.01, 0.067 * math.cos(a), 0.125, 0.067 * math.sin(a), "gemas", "#d9283c"))
    return out


@receta("anillo", "aro", alto=0.03, partes=("cuerpo", "gema"), opc=("gema",), color="#e8c547")
def anillo(o):
    out = [T("aro", 0.01, 0.0025, 0, 0.0125, 0, "cuerpo", rx=90)]
    if "gema" in o.con:
        out.append(S("gema", 0.005, 0, 0.0255, 0, "gema", "#3a8fd9"))
    return out


@receta("moneda", alto=0.003, partes=("cuerpo",), color="#e8c547")
def moneda(o):
    return [C("moneda", 0.012, 0.0025, 0, 0, 0, "cuerpo", n=32)]


@receta("dado", alto=0.02, partes=("cuerpo", "puntos"), color="#f4f4f4")
def dado(o):
    out = [B("dado", 0.02, 0.02, 0.02, 0, 0, 0, "cuerpo")]
    out += [S("punto", 0.0017, 0, 0.02, 0, "puntos", "#222")]
    out += [S("punto", 0.0017, dx, 0.01 + dy, 0.01, "puntos", "#222") for dx, dy in ((-0.005, -0.005), (0.005, 0.005), (0.0, 0.0))]
    out += [S("punto", 0.0017, 0.01, 0.01 + dy, dz, "puntos", "#222") for dy, dz in ((0.004, 0.004), (-0.004, -0.004))]
    return out


@receta("tuerca", alto=0.01, partes=("cuerpo",), color="#a7adb5")
def tuerca(o):
    return [P.mover(P.prisma("tuerca", P.poligono_regular(6, 0.012), 0.01, "cuerpo", agujeros=[P.poligono_regular(16, 0.0065)]), 0, 0.005, 0)]


@receta("tornillo", "perno", alto=0.04, partes=("cabeza", "rosca"), color="#a7adb5")
def tornillo(o):
    return [C("cabeza", 0.008, 0.005, 0, 0.035, 0, "cabeza", n=6), C("rosca", 0.004, 0.035, 0, 0, 0, "rosca", n=14)]


@receta("engranaje", "rueda_dentada", alto=0.01, partes=("cuerpo",), color="#a7adb5")
def engranaje(o):
    return [P.mover(P.engranaje("engranaje", 0.03, 14, 0.005, 0.01, 0.008, "cuerpo"), 0, 0.005, 0)]


@receta("llavero", alto=0.05, partes=("placa", "anilla"), color="#3a8fd9")
def llavero(o):
    return [P.mover(P.prisma("placa", [(-0.02, -0.015), (0.02, -0.015), (0.02, 0.015), (-0.02, 0.015)], 0.004, "placa"), 0, 0.002, 0),
            T("anilla", 0.007, 0.0015, 0.0, 0.002, 0.024, "anilla", "#a7adb5", rz=0)]


@receta("soporte", "soporte_movil", "peana", alto=0.1, partes=("base", "respaldo"), color="#3a3a40")
def soporte(o):
    return [P.mover(B("base", 0.08, 0.008, 0.08, 0, 0, 0, "base"), 0, 0, 0.0), P.mover(B("respaldo", 0.08, 0.1, 0.008, 0, 0.0, -0.036, "respaldo"), 0, 0, 0, rx=-20),
            B("tope", 0.08, 0.012, 0.01, 0, 0.0, 0.035, "base")]


@receta("gancho", alto=0.06, partes=("cuerpo",), color="#a7adb5")
def gancho(o):
    return [C("barra", 0.004, 0.04, 0, 0, 0, "cuerpo"), T("curva", 0.012, 0.004, 0.012, 0.04, 0, "cuerpo", rx=0, ry=0), C("placa", 0.015, 0.004, 0, 0, 0, "cuerpo")]


@receta("caja_tapa", "caja", "cajita", "estuche", alto=0.06, partes=("cuerpo", "tapa"), color="#c8a46a")
def caja_tapa(o):
    cuerpo = P.prisma("cuerpo", [(-0.05, -0.04), (0.05, -0.04), (0.05, 0.04), (-0.05, 0.04)], 0.04, "cuerpo", agujeros=[[(-0.046, -0.036), (-0.046, 0.036), (0.046, 0.036), (0.046, -0.036)]])
    return [P.mover(cuerpo, 0, 0.02, 0), B("tapa", 0.104, 0.012, 0.084, 0, 0.044, 0, "tapa", "#b08a4c")]


# ---------------------------------------------------------------- criaturas ----------
def _cuadrupedo(cuerpo, cabeza, patas, largo, ancho, orejas="punta"):
    """Cuadrúpedo básico (el frente mira a +Z): tronco elipsoidal, cabeza, cuatro patas, orejas y cola."""
    y0 = patas
    out = [S("cuerpo", ancho * 0.5, 0, y0 + cuerpo * 0.5, 0, "cuerpo", ry=cuerpo * 0.5, rz=largo * 0.5)]
    out.append(S("cabeza", cabeza, 0, y0 + cuerpo * 0.85, largo * 0.5 + cabeza * 0.4, "cabeza"))
    out.append(S("hocico", cabeza * 0.55, 0, y0 + cuerpo * 0.8, largo * 0.5 + cabeza * 1.2, "cabeza", ry=cabeza * 0.45, rz=cabeza * 0.6))
    out.append(S("nariz", cabeza * 0.15, 0, y0 + cuerpo * 0.82, largo * 0.5 + cabeza * 1.75, "nariz", "#222"))
    for sx in (-1, 1):
        for sz in (-1, 1):
            out.append(C("pata", ancho * 0.12, patas + cuerpo * 0.2, sx * ancho * 0.32, 0, sz * largo * 0.3, "patas", n=10))
        out.append(C("oreja", cabeza * 0.3, cabeza * 0.8, sx * cabeza * 0.55, y0 + cuerpo * 0.85 + cabeza * 0.8, largo * 0.5 + cabeza * 0.2, "orejas", r2=0.0 if orejas == "punta" else cabeza * 0.2, n=8))
        out.append(S("ojo", cabeza * 0.12, sx * cabeza * 0.45, y0 + cuerpo * 0.85 + cabeza * 0.25, largo * 0.5 + cabeza * 1.2, "ojos", "#111"))
    out.append(C("cola", ancho * 0.08, largo * 0.4, 0, y0 + cuerpo * 0.62, -largo * 0.57, "cola", rx=-45))
    return out


@receta("perro", "can", "cachorro", alto=0.5, partes=("cuerpo", "cabeza", "patas", "orejas", "cola"), color="#b88a54")
def perro(o):
    return _cuadrupedo(0.28, 0.12, 0.2, 0.55, 0.22, orejas="caida")


@receta("gato", "gatito", alto=0.3, partes=("cuerpo", "cabeza", "patas", "orejas", "cola"), color="#9a9aa4")
def gato(o):
    return _cuadrupedo(0.2, 0.08, 0.12, 0.4, 0.16, orejas="punta")


@receta("caballo", "vaca", "oveja", "cerdo", alto=1.5, partes=("cuerpo", "cabeza", "patas", "orejas", "cola"), color="#8a5a33")
def caballo(o):
    return _cuadrupedo(0.55, 0.2, 0.8, 1.6, 0.5, orejas="punta")


@receta("pez", "pescado", alto=0.2, partes=("cuerpo", "cola", "aleta", "ojo"), color="#f08a2c")
def pez(o):
    return [S("cuerpo", 0.12, 0, 0.1, 0, "cuerpo", ry=0.08, rz=0.05), L("cola", [(0.0, 0.1), (0.14, 0.2), (0.14, 0.0)], 0.012, 0, 0.0, -0.1, "cola", ry=90),
            L("aleta", [(-0.05, 0.0), (0.05, 0.0), (0.0, 0.06)], 0.01, 0, 0.17, 0.0, "aleta", ry=90),
            S("ojo", 0.012, 0.045, 0.12, 0.1, "ojo", "#111"), S("ojo", 0.012, -0.045, 0.12, 0.1, "ojo", "#111")]


@receta("pajaro", "ave", "pato", "gallina", alto=0.25, partes=("cuerpo", "cabeza", "pico", "alas", "cola"), color="#4a90d9")
def pajaro(o):
    out = [S("cuerpo", 0.1, 0, 0.14, 0, "cuerpo", ry=0.09, rz=0.13), S("cabeza", 0.055, 0, 0.23, 0.1, "cabeza"), C("pico", 0.016, 0.04, 0, 0.225, 0.16, "pico", "#f2a22c", r2=0.0, rx=90),
           S("ojo", 0.008, 0.03, 0.245, 0.13, "ojo", "#111"), S("ojo", 0.008, -0.03, 0.245, 0.13, "ojo", "#111"),
           P.mover(S("cola", 0.05, 0, 0, 0, "cola", ry=0.012, rz=0.07), 0, 0.15, -0.15, rx=20)]
    for sx in (-1, 1):
        out.append(P.mover(S("ala", 0.07, 0, 0, 0, "alas", "#3a74b0", ry=0.015, rz=0.1), sx * 0.09, 0.15, -0.01, rz=sx * 20))
    for sx in (-1, 1):
        out.append(C("pata", 0.005, 0.05, sx * 0.03, 0.0, 0.01, "patas", "#f2a22c", n=6))
    return out


def _persona(alto=1.75):
    k = alto / 1.75
    out = [S("cabeza", 0.11 * k, 0, 1.62 * k, 0, "cabeza", "#e9b98f"), C("torso", 0.17 * k, 0.6 * k, 0, 0.95 * k, 0, "ropa", r2=0.2 * k, n=14)]
    out[1].V = out[1].V * np.array([1.2, 1, 0.7])
    for sx in (-1, 1):
        out.append(C("pierna", 0.07 * k, 0.95 * k, sx * 0.1 * k, 0.0, 0, "pantalon", n=10))
        out.append(C("brazo", 0.05 * k, 0.6 * k, sx * 0.235 * k, 0.9 * k, 0, "brazos", n=10))
        out.append(B("pie", 0.1 * k, 0.05 * k, 0.2 * k, sx * 0.1 * k, 0.0, 0.05 * k, "zapatos", "#3a2b1a"))
    return out


@receta("persona", "humano", "hombre", "mujer", "muneco", "figura", "personaje", "nino", alto=1.75, partes=("cabeza", "ropa", "pantalon", "brazos", "zapatos"), color="#3a6ea5")
def persona(o):
    out = _persona()
    for p in out:
        if p.rol == "ropa":
            p.color = None
        if p.rol == "pantalon":
            p.color = "#2f3a4a"
        if p.rol == "brazos":
            p.color = "#e9b98f"
    return out


@receta("robot", "androide", "mecha", alto=1.0, partes=("cuerpo", "cabeza", "ojos", "brazos", "piernas", "antena"), color="#9aa6b8")
def robot(o):
    out = [B("torso", 0.4, 0.45, 0.25, 0, 0.45, 0, "cuerpo"), B("cabeza", 0.26, 0.22, 0.22, 0, 0.92, 0, "cabeza"), C("cuello", 0.04, 0.04, 0, 0.9, 0, "cuerpo"),
           C("antena", 0.012, 0.14, 0, 1.1, 0, "antena", "#d33a2f"), S("bola", 0.03, 0, 1.2, 0, "antena", "#d33a2f"), B("pecho", 0.2, 0.15, 0.02, 0, 0.62, 0.135, "detalle", "#3a8fd9")]
    for sx in (-1, 1):
        out += [B("ojo", 0.05, 0.05, 0.02, sx * 0.07, 0.98, 0.115, "ojos", "#ffe27a"), B("brazo", 0.09, 0.4, 0.09, sx * 0.24, 0.5, 0, "brazos"),
                B("mano", 0.1, 0.07, 0.1, sx * 0.24, 0.43, 0, "brazos", "#6b7585"), B("pierna", 0.12, 0.45, 0.12, sx * 0.1, 0.0, 0, "piernas"), B("pie", 0.14, 0.05, 0.22, sx * 0.1, 0.0, 0.04, "piernas", "#6b7585")]
        out[-1].V = out[-1].V * 1
    return out


@receta("arana", "insecto", "hormiga", alto=0.2, partes=("cuerpo", "patas"), color="#2a2a2e")
def arana(o):
    out = [S("abdomen", 0.08, 0, 0.1, -0.08, "cuerpo", ry=0.06, rz=0.1), S("cabeza", 0.05, 0, 0.1, 0.07, "cuerpo")]
    for i in range(4):
        for sx in (-1, 1):
            a = -40 + 27 * i
            leg = P.mover(C("pata", 0.005, 0.18, 0, 0.0, 0, "patas", n=6), 0, 0.07, 0.0, rz=sx * 70, ry=a)
            out.append(leg)
    return out


# ---------------------------------------------------------------- formas sueltas ----------
def prim(*nombres):
    def deco(f):
        for n in nombres:
            PRIMITIVAS[n] = f
        return f
    return deco


@prim("cubo", "caja", "bloque", "ladrillo", "prisma", "cuadrado")
def _cubo(w, h, d, **_):
    return [P.caja("cubo", w, h, d)]


@prim("esfera", "bola", "pelota", "globo", "circulo")
def _esfera(w, h, d, **_):
    return [P.esfera("esfera", w / 2, h / 2, d / 2, nu=24, nv=14)]


@prim("cilindro", "tubo", "columna", "barril", "lata", "rollo", "disco", "pilar", "poste")
def _cilindro(w, h, d, **_):
    p = P.cilindro("cilindro", 0.5, 1.0, 28)
    p.V = p.V * np.array([w, h, d])
    return [p]


@prim("cono", "embudo")
def _cono(w, h, d, **_):
    p = P.cilindro("cono", 0.5, 1.0, 28, 0.0)
    p.V = p.V * np.array([w, h, d])
    return [p]


@prim("piramide", "tienda")
def _piramide(w, h, d, **_):
    return [P.piramide("piramide", w, h, d)]


@prim("toro", "rosquilla", "donut", "dona", "neumatico")
def _toro(w, h, d, **_):
    p = P.toro("toro", 0.35, 0.15)
    p.V = p.V * np.array([w, h, d])
    return [p]


@prim("semiesfera", "cupula", "domo")
def _cupula(w, h, d, **_):
    p = P.revolucion("cupula", [(0.0 if i == 0 else math.cos(math.pi / 2 * i / 10), math.sin(math.pi / 2 * i / 10)) for i in range(11)][::-1][::-1], 24)
    p = P.revolucion("cupula", [(0.5, 0.0)] + [(0.5 * math.cos(math.pi / 2 * i / 10), math.sin(math.pi / 2 * i / 10)) for i in range(1, 11)], 24)
    p.V = p.V * np.array([w, h, d])
    return [p]


@prim("plano", "placa", "lamina", "tablero", "losa", "suelo")
def _placa(w, h, d, **_):
    return [P.caja("placa", w, max(h * 0.1, 0.001) if h >= w else h, d)]


@prim("hexagono", "tuercahex")
def _hexagono(w, h, d, **_):
    p = P.prisma("hexagono", P.poligono_regular(6, 0.5), 1.0)
    p.V = p.V * np.array([w, h, d])
    return [p]
