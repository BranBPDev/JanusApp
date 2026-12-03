"""Referencias de internet: la IA busca datos de lo que no conoce (medidas, color, forma del cuerpo, tipos) en fuentes abiertas y gratuitas,
sin clave: PokeAPI (criaturas de Pokémon) y Wikipedia (el resto). Todo es opcional: sin conexión o sin resultado devuelve None y la IA sigue con lo que sabe.
Las respuestas se guardan en una caché local para no repetir consultas."""
import json
import re
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(tempfile.gettempdir()) / "janusapp_web_cache.json"
UA = {"User-Agent": "JanusApp/1.0 (modelado 3D; uso personal)"}
TIMEOUT = 6
fetcher = None                      # para pruebas: función url -> dict/None que sustituye a la red

_RUIDO = {"un", "una", "el", "la", "los", "las", "de", "del", "modelo", "modelado", "figura", "3d", "d", "hazme", "haz", "crea", "creame", "genera", "quiero", "dame", "modela", "disena", "dibuja",
          "monta", "construye", "para", "imprimir", "imprime", "impresion", "juego", "videojuego", "con", "su", "sus", "esqueleto", "huesos", "medidas", "real", "realista", "y", "en", "a", "por", "favor", "algo", "objeto",
          "me", "puedes", "podrias", "buscando", "busca", "internet", "web", "segun", "como", "es", "tamano", "tamanos", "referencias"}


def _plain(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower().replace("ñ", "n")) if unicodedata.category(c) != "Mn")


def _cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _guarda(c):
    try:
        CACHE.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def get(url, timeout=TIMEOUT):
    """JSON de la url (con caché) o None."""
    if fetcher is not None:
        return fetcher(url)
    c = _cache()
    if url in c and time.time() - c[url][0] < 30 * 86400:
        return c[url][1]
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    c[url] = [time.time(), data]
    _guarda(c)
    return data


def candidatos(texto):
    """Posibles nombres del sujeto del texto, del más completo al más corto."""
    ws = [w for w in re.findall(r"[a-z0-9\-]+", _plain(texto)) if w not in _RUIDO and len(w) > 2]
    out = []
    if ws:
        out.append(" ".join(ws))
        out += [w for w in ws if w not in out]
        if len(ws) > 2:
            out += [" ".join(ws[i:i + 2]) for i in range(len(ws) - 1)]
    return out[:5]


# ------------------------------------------------------------------ PokeAPI ----------
def pokemon(nombre):
    nombre = _plain(nombre).strip().replace(" ", "-")
    p = get(f"https://pokeapi.co/api/v2/pokemon/{urllib.parse.quote(nombre)}")
    if not isinstance(p, dict) or "height" not in p:
        return None
    sp = get(p.get("species", {}).get("url") or f"https://pokeapi.co/api/v2/pokemon-species/{urllib.parse.quote(nombre)}") or {}
    es = next((n["name"] for n in sp.get("names", []) if n.get("language", {}).get("name") == "es"), nombre)
    texto = next((f["flavor_text"].replace("\n", " ").replace("\f", " ") for f in sp.get("flavor_text_entries", []) if f.get("language", {}).get("name") == "es"), "")
    return {"nombre": es, "fuente": "pokeapi", "tipo": "criatura", "altura_m": p["height"] / 10.0, "peso_kg": p.get("weight", 0) / 10.0,
            "forma": (sp.get("shape") or {}).get("name") or "quadruped", "color": (sp.get("color") or {}).get("name"), "habitat": (sp.get("habitat") or {}).get("name"),
            "tipos": [t["type"]["name"] for t in p.get("types", [])], "texto": texto, "fuentes": [f"https://pokeapi.co/api/v2/pokemon/{nombre}"]}


# ------------------------------------------------------------------ Wikipedia ----------
CLASES = (("serpiente", ("serpiente", "culebra", "vibora")), ("pez", ("pez ", "peces", "tiburon", "ballena", "delfin")), ("ave", ("ave ", "aves", "pajaro", "gallina", "pato", "aguila")),
          ("insecto", ("insecto", "mariposa", "abeja", "escarabajo", "hormiga")), ("tentaculos", ("molusco", "pulpo", "calamar", "medusa")),
          ("cuadrupedo", ("mamifero", "cuadrupedo", "perro", "gato", "caballo", "vaca", "oso", "lobo", "zorro", "felino", "roedor")), ("bipedo", ("primate", "humano", "persona")))
MEDIDA = re.compile(r"(\d+(?:[.,]\d+)?)\s*(centimetros?|cm|metros?|m|milimetros?|mm)\b")
COLOR_PAL = {"negro": "black", "azul": "blue", "marron": "brown", "pardo": "brown", "gris": "gray", "verde": "green", "rosa": "pink", "morado": "purple", "violeta": "purple", "rojo": "red", "blanco": "white", "amarillo": "yellow", "dorado": "yellow"}


def wikipedia(nombre):
    q = urllib.parse.quote(nombre)
    busq = get(f"https://es.wikipedia.org/w/api.php?action=opensearch&search={q}&limit=1&format=json")
    titulo = busq[1][0] if isinstance(busq, list) and len(busq) > 1 and busq[1] else None
    if not titulo:
        return None
    r = get("https://es.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(titulo.replace(" ", "_")))
    if not isinstance(r, dict) or not r.get("extract"):
        return None
    txt = r["extract"]
    t = _plain(txt)
    clase = next((c for c, ws in CLASES if any(w in t for w in ws)), None)
    medidas = []
    for m in MEDIDA.finditer(t):
        v = float(m.group(1).replace(",", "."))
        medidas.append(v * (0.01 if m.group(2).startswith(("c",)) else 0.001 if m.group(2).startswith("mi") or m.group(2) == "mm" else 1.0))
    medidas = [x for x in medidas if 0.005 <= x <= 200]
    color = next((en for es, en in COLOR_PAL.items() if re.search(r"\b" + es + r"\b", t)), None)
    return {"nombre": titulo, "fuente": "wikipedia", "tipo": "criatura" if clase else "objeto", "forma": clase, "altura_m": medidas[0] if medidas else None, "medidas_m": medidas[:4], "color": color,
            "texto": txt, "fuentes": [f"https://es.wikipedia.org/wiki/{urllib.parse.quote(titulo.replace(' ', '_'))}"]}


def referencia(texto):
    """Datos de lo que nombra el texto buscándolo en internet, o None."""
    for c in candidatos(texto):
        r = pokemon(c)
        if r:
            return r
    for c in candidatos(texto)[:2]:
        r = wikipedia(c)
        if r:
            return r
    return None
