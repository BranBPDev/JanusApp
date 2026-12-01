"""Exportación para laminadores: STL binario y 3MF (varios objetos, milímetros)."""
import struct
import zipfile

import numpy as np


def _normales(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-20)[:, None]


def stl_bytes(V, F, nombre="Janus"):
    V = np.asarray(V, np.float32)
    F = np.asarray(F, np.int64)
    n = _normales(V.astype(np.float64), F).astype(np.float32)
    rec = np.zeros(len(F), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n
    rec["v"] = V[F]
    cab = (nombre.encode("ascii", "replace")[:70]).ljust(80, b" ")
    return cab + struct.pack("<I", len(F)) + rec.tobytes()


def guardar_stl(ruta, V, F, nombre="Janus"):
    with open(ruta, "wb") as f:
        f.write(stl_bytes(V, F, nombre))


def _esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def tmf_bytes(objetos):
    """3MF con una o varias mallas. `objetos`: lista de (nombre, V mm, F)."""
    modelo = ['<?xml version="1.0" encoding="UTF-8"?>',
              '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
              '<metadata name="Application">JanusApp</metadata>', "<resources>"]
    for i, (nombre, V, F) in enumerate(objetos, 1):
        modelo.append(f'<object id="{i}" type="model" name="{_esc(nombre)}"><mesh><vertices>')
        modelo.extend(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in np.asarray(V, float))
        modelo.append("</vertices><triangles>")
        modelo.extend(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in np.asarray(F, np.int64))
        modelo.append("</triangles></mesh></object>")
    modelo.append("</resources><build>")
    modelo.extend(f'<item objectid="{i}"/>' for i in range(1, len(objetos) + 1))
    modelo.append("</build></model>")
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    tipos = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", tipos)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", "\n".join(modelo))
    return buf.getvalue()


def guardar_3mf(ruta, objetos):
    with open(ruta, "wb") as f:
        f.write(tmf_bytes(objetos))


def guardar(ruta, objetos):
    """Según la extensión: .stl (si hay varias piezas se escribe un archivo por pieza con sufijo) o .3mf (todas en un archivo)."""
    ruta = str(ruta)
    if ruta.lower().endswith(".3mf"):
        guardar_3mf(ruta, objetos)
        return [ruta]
    base = ruta[:-4] if ruta.lower().endswith(".stl") else ruta
    if len(objetos) == 1:
        guardar_stl(base + ".stl", objetos[0][1], objetos[0][2], objetos[0][0])
        return [base + ".stl"]
    out = []
    for nombre, V, F in objetos:
        r = f"{base}_{nombre}.stl"
        guardar_stl(r, V, F, nombre)
        out.append(r)
    return out
