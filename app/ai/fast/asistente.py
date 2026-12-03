"""IA rápida: petición (+ imágenes/JSON adjuntos) → programa de piezas (lo escribe el modelo) → JSON del objeto."""
import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.ai.assistant import vision
from app.shape.impresion import experto
from app.ai.fast import catalogo, construir, criaturas, hoja, imagen3d, libre, programa, registro, web
from app.ai.fast.colores import bases_in
from app.ai.fast.modelo import FastModel
from app.ai.fast.texto import UNK, prepare
from app.shape.spec.schema import FORMAT, SpecError
from app.utils.mask_util import border, flood

IMAGE_EXT = imagen3d.IMAGE_EXT | imagen3d.VECTOR_EXT | imagen3d.malla3d.MODEL_EXT


@dataclass
class Resultado:
    spec: dict
    cambios: list
    informe: str = ""
    avisos: list = field(default_factory=list)
    intentos: int = 1
    revisado: str = ""
    salida: str = ""
    segundos: float = 0.0
    id: str = ""


def _background(rgb, alpha):
    """Máscara del fondo: transparente, o píxeles claros conectados con el borde de la imagen."""
    return flood(border(alpha.shape), (rgb.min(-1) > 235) | (alpha < 40))


def palette(path, k=6) -> list:
    """Colores de una imagen en el orden de las piezas de una esfera con banda: [tapa, fondo, banda, botón].
    tapa = el color más vivo; fondo = el más claro; banda = el más oscuro; botón = el segundo más claro (o el fondo)."""
    im = imagen3d.open_image(path).convert("RGBA")
    im.thumbnail((84, 84))
    arr = np.asarray(im, np.float32)
    bg = _background(arr[..., :3], arr[..., 3])
    px = arr[..., :3][~bg & (arr[..., 3] > 200)]
    if len(px) < 40:
        return []
    cent, lab = vision._kmeans(px, k)
    share = np.bincount(lab, minlength=k) / len(px)
    keep = [i for i in range(k) if share[i] > 0.02]
    chroma = cent.max(1) - cent.min(1)
    light = cent.mean(1)
    tapa = max(keep, key=lambda i: chroma[i] * (0.5 + share[i]))
    rest = [i for i in keep if i != tapa]
    dark = min(rest, key=lambda i: light[i]) if rest else tapa
    rest2 = [i for i in rest if i != dark]
    fondo = max(rest2, key=lambda i: light[i] - 0.3 * chroma[i]) if rest2 else tapa
    rest3 = [i for i in rest2 if i != fondo]
    boton = max(rest3, key=lambda i: light[i] - 0.3 * chroma[i]) if rest3 else fondo
    return [vision._hex(cent[i]) for i in (tapa, fondo, dark, boton)]


def _wide(path) -> bool:
    try:
        w, h = imagen3d.open_image(path).size
        return w / h >= imagen3d.SHEET_MIN_ASPECT
    except Exception:
        return False


class Asistente:
    def __init__(self, model_path):
        self.model = FastModel(model_path)

    @staticmethod
    def _reference(words):
        """Nombre de la referencia registrada que se nombra en el texto (o None)."""
        try:
            refs = catalogo.referencias()
        except Exception:
            return None
        text = " " + " ".join(words) + " "
        found = [(len(n), name, n) for name, (aliases, *_rest) in refs.items() for n in [name] + aliases if f" {n} " in text]
        if not found:
            return None
        best = max(found)                              # el nombre más largo: «super pocion» antes que «pocion»
        Asistente._named = set(best[2].split())
        return best[1]

    NEURONAL = {"banda", "boton", "cuerda", "cadena", "triskel", "pinchos", "pocion", "revivir", "adorno", "starter", "pokeball"}   # lo que el modelo ya sabe hacer con sus piezas

    @staticmethod
    def _libre(text, base, modo, ctx, known, images):
        """¿Lo hace el motor de objetos libres? Sí si el objeto actual ya es libre, o si el texto nombra algo que el modelo no conoce y hay con qué montarlo."""
        if images or known:
            return False
        if construir.entiende(text, base):                      # descripción por partes («esfera con banda y botón»): la construye por anclajes
            return True
        info = libre.analiza(text)
        if libre.es_libre(base):
            return bool(info["recetas"] or info["formas"] or info["editar"] or any(w in info["tokens"] for w in ("mas", "menos", "doble", "mitad", "triple", "quita", "sin")) or
                        any(libre.color_hex_de(w) for w in info["tokens"]))
        if "vacio" not in ctx or any(w in Asistente.NEURONAL for w in info["tokens"]):
            return False
        solo_esfera = not info["recetas"] and set(info["formas"]) <= {"esfera"}
        return bool(info["recetas"] or (info["formas"] and not solo_esfera))

    def _resultado_web(self, text, modo, ctx, avisos, adjuntos, t0):
        """Lo que el modelo no conoce se busca en internet (PokeAPI, Wikipedia): medidas, color, forma del cuerpo… y se monta con esqueleto. None si no hay datos."""
        ref = web.referencia(text)
        if not ref:
            return None
        cambios = [f"referencia encontrada: {ref['nombre']} ({'PokeAPI' if ref['fuente'] == 'pokeapi' else 'Wikipedia'})"]
        if ref.get("altura_m"):
            cambios.append(f"medida de referencia: {ref['altura_m']:.2f} m" + (f", {ref['peso_kg']:.1f} kg" if ref.get("peso_kg") else ""))
        if ref["tipo"] != "criatura" or not ref.get("altura_m") and not ref.get("forma"):
            avisos = list(avisos) + [f"He encontrado «{ref['nombre']}» pero no sé de qué forma es su cuerpo; dime sus partes o adjunta imágenes."]
            return None
        spec = criaturas.crear(ref)
        cambios.append(f"cuerpo tipo «{ref.get('forma')}» con esqueleto de {len(spec['malla']['esqueleto']['huesos'])} huesos (columna, cuello, cabeza, cola y patas)")
        if ref.get("tipos"):
            cambios.append("rasgos del tipo: " + ", ".join(ref["tipos"]))
        dt = time.perf_counter() - t0
        names = [Path(a).name for a in adjuntos]
        id_ = registro.peticion(text, ctx, ["web"], True, "", 1.0, cambios, avisos, names, dt * 1000, {"hex": [], "medidas_m": []})
        return Resultado(spec, cambios, avisos=list(avisos) + ["Fuentes: " + ", ".join(ref.get("fuentes", []))], salida="web", segundos=dt, id=id_)

    def _resultado_libre(self, text, base, modo, ctx, avisos, adjuntos, t0, hexes=()):
        new, log = libre.pedir(text, base, modo, hexes)
        dt = time.perf_counter() - t0
        names = [Path(a).name for a in adjuntos]
        id_ = registro.peticion(text, ctx, ["libre"], True, "", 1.0, log, avisos, names, dt * 1000, {"hex": list(hexes), "medidas_m": []})
        return Resultado(new, log, avisos=avisos, salida="libre", segundos=dt, id=id_)

    def pedir(self, text, spec, adjuntos=(), modo="juego", **_) -> Resultado:
        """Igual que `_pedir`; en modo impresión además recuerda cómo se quiere imprimir (flexible, hueca, exterior, impresora…) en «impresion» del JSON,
        y un mensaje que solo cambia eso («hazla flexible») no toca la forma."""
        if modo != "impresion":
            return self._pedir(text, spec, adjuntos, modo)
        previa = (spec or {}).get("impresion")
        it = experto.intencion(text, previa)
        if spec and not adjuntos and experto.es_solo_ajuste(text):
            t0 = time.perf_counter()
            nuevo = dict(spec)
            nuevo["impresion"] = it
            cam = [f"preparación para imprimir: {', '.join(it['rasgos']) or 'normal'}" + (f", material {it['material'].upper()}" if it["material"] else "") + (f", cama {it['cama'][0]}×{it['cama'][1]}×{it['cama'][2]} mm" if it["cama"] else "")]
            return Resultado(nuevo, cam, salida="impresion", segundos=time.perf_counter() - t0, id=registro.peticion(text, programa.state(spec), ["impresion"], True, "", 1.0, cam, [], [], 0.0, {"hex": [], "medidas_m": []}))
        r = self._pedir(text, spec, adjuntos, modo)
        r.spec["impresion"] = it
        return r

    def _pedir(self, text, spec, adjuntos=(), modo="juego") -> Resultado:
        t0 = time.perf_counter()
        avisos, colors, base, images = [], [], spec, []
        for path in adjuntos:
            ext = Path(path).suffix.lower()
            if ext in IMAGE_EXT:
                images.append(path)
            elif ext == ".json":
                try:
                    data = json.loads(Path(path).read_text(encoding="utf-8"))
                except Exception:
                    avisos.append(f"{Path(path).name} no es un JSON válido.")
                    continue
                try:                                      # objeto de JanusApp, o un JSON con las vistas (capas, puntos o imágenes) / una hoja con todas
                    obj, rutas, notas = hoja.desde_json(data, Path(tempfile.mkdtemp(prefix="janus_json_")))
                except SpecError as e:
                    avisos.append(f"{Path(path).name}: {e}")
                    continue
                avisos += [f"{Path(path).name}: {n}" for n in notas]
                if obj is not None:
                    base = obj
                    avisos.append(f"Tomo {Path(path).name} como objeto de partida.")
                images += rutas
            else:
                avisos.append(f"No sé leer {Path(path).name}: adjunta imágenes (PNG, JPG, SVG…) o un JSON de objeto.")
        models = [p for p in images if Path(p).suffix.lower() in imagen3d.malla3d.MODEL_EXT]
        pics = [p for p in images if p not in models]
        views = {imagen3d.view_of(p) for p in pics}
        if pics:                                     # colores de la imagen de frente (o de la primera)
            ref = next((p for p in pics if imagen3d.view_of(p) == "frente"), pics[0])
            try:
                colors = palette(ref)
            except Exception:
                colors = []
            if not colors:
                avisos.append(f"No he sacado colores de {Path(ref).name}.")
        words, hexes, nums = prepare(text, colors)
        ctx = programa.state(base)
        if images:
            ctx += ["img"] + (["img_frente"] if "frente" in views else []) + (["img_lateral"] if views & {"lateral", "izquierda", "derecha"} else [])
            if any(not imagen3d.view_of(p) and _wide(p) for p in pics):
                ctx.append("img_hoja")                  # una sola imagen apaisada sin nombre de vista: suele ser una hoja con varias vistas
            if models:
                ctx.append("img_modelo")
        Asistente._named = set()
        known = self._reference(words)
        if known:                                       # las palabras del nombre registrado no se confunden con colores («roca» ≠ «rosa»)
            words = [w if (w not in Asistente._named or (w in self.model.vocab.stoi and not bases_in([w]))) else UNK for w in words]   # un color que forma parte del nombre («bolsa marron») tampoco cuenta como color
        if known:
            ctx.append("ref")                           # el texto nombra un objeto registrado en el catálogo (tabla referencias)
        if self._libre(text, base, modo, ctx, known, images):       # lo que el modelo no conoce: se monta con piezas básicas
            try:
                return self._resultado_libre(text, base, modo, ctx, avisos, adjuntos, t0, hexes)
            except SpecError:
                if libre.es_libre(base):
                    raise
        prog = self.model.generate(ctx, words)
        if "pedir_imagenes" in prog and not images and not known:   # nombre desconocido y sin imágenes: primero se busca en internet, luego forma genérica
            try:
                out = self._resultado_web(text, modo, ctx, avisos, adjuntos, t0)
            except Exception:
                out = None
            if out is not None:
                return out
            try:
                return self._resultado_libre(text, base, modo, ctx, avisos, adjuntos, t0, hexes)
            except SpecError:
                pass
        vocab = self.model.vocab
        said = bases_in(w if w.startswith("<") else vocab.itos[vocab.word(w)] for w in words)
        names = [Path(a).name for a in adjuntos]
        lit = {"hex": hexes, "medidas_m": [round(n, 4) for n in nums]}
        try:
            new, log = programa.run(base, prog, hexes, nums, {"imagenes": images, "referencia": known}, said)
        except Exception as e:     # SpecError o cualquier fallo al montar las piezas: se registra para poder corregir a la IA
            registro.peticion(text, ctx, prog, False, f"{type(e).__name__}: {e}", self.model.confidence, adjuntos=names,
                              ms=(time.perf_counter() - t0) * 1000, literales=lit)
            raise SpecError(f"{e if isinstance(e, SpecError) else 'No he podido aplicarlo a este objeto.'} (programa de la IA: {' '.join(prog)})")
        if self.model.confidence < 0.55:
            avisos.append("No estoy del todo seguro de haberte entendido; revisa el resultado o dímelo con otras palabras.")
        new.setdefault("formato", FORMAT)
        dt = time.perf_counter() - t0
        id_ = registro.peticion(text, ctx, prog, True, "", self.model.confidence, log, avisos, names, dt * 1000, lit)
        return Resultado(new, log, avisos=avisos, salida=" ".join(prog), segundos=dt, id=id_)
