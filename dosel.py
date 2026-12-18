"""Mapa 3D de la altura del dosel (canopy height) de una provincia de República Dominicana, al estilo de «3d-canopy-height-maps» (Milos Popovic).

    import dosel
    dosel.generar("Peravia")                                  # Meta + WRI 1 m (agregado a 10 m)
    dosel.generar("La Vega", fuente="eth")                    # ETH Zürich 10 m

Flujo: límite de la provincia (IGN) -> altura del dosel en una rejilla UTM de `res` m -> relieve = altura (exagerada), color = altura (verde/amarillo)
-> malla en Blender (Cycles), cámara inclinada y sombra sobre fondo -> título, leyenda y créditos. Capas opcionales: pueblos, picos, montañas, ríos.
"""
import argparse, json, math, os, re, shutil, subprocess, sys, tarfile, unicodedata
import numpy as np
from PIL import Image, ImageDraw, ImageFont
Image.MAX_IMAGE_PIXELS = None
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import datos_dosel as dd, capas_geo

BLENDER_URL = "https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz"
CALIDAD = {"borrador (1400 px, 12 muestras)": (1400, 12), "media (2400 px, 32 muestras)": (2400, 32), "alta (3600 px, 64 muestras)": (3600, 64)}
RESOLUCIONES = {"10 m (detalle máximo)": 10, "15 m": 15, "20 m": 20, "30 m (más rápido)": 30}
PALETAS = {   # (fracción de la altura máxima, RGB)
    "bosque": [(0.0, (241, 234, 228)), (0.12, (236, 222, 186)), (0.28, (230, 202, 112)), (0.48, (190, 206, 86)), (0.66, (128, 180, 70)), (0.84, (52, 138, 56)), (1.0, (8, 76, 44))],
    "viridis": [(0.0, (253, 231, 37)), (0.25, (94, 201, 98)), (0.5, (33, 145, 140)), (0.75, (59, 82, 139)), (1.0, (68, 1, 84))],
    "esmeralda": [(0.0, (245, 247, 240)), (0.3, (196, 226, 176)), (0.6, (96, 176, 110)), (1.0, (6, 64, 48))],
}
CLASES = [(0, 5), (5, 10), (10, 20), (20, 30), (30, None)]   # leyenda por clases (m)
MODOS = {"3D (Blender, relieve y sombra)": "3d", "2D plano (rápido, sin Blender)": "2d"}
LEYENDAS = {"Degradé continuo": "continua", "Por clases (0–5, 5–10, 10–20, 20–30, >30 m)": "clases"}
FONDOS = {"blanco": (255, 255, 255), "crema": (245, 240, 228), "gris claro": (231, 231, 228), "arena": (236, 226, 205), "oscuro": (24, 26, 30)}
NOMBRES_FUENTE = {"meta": "Meta + WRI, High Resolution Canopy Height Map 1 m (CC BY 4.0)", "eth": "ETH Zürich, Global Canopy Height 10 m 2020 v1 (Lang et al.; CC BY 4.0)"}
CREDITOS_BASE = {"elaboracion": "@elisaurysuárez", "inspirado": "", "altura": "", "limite": "IGN, División Político-Administrativa 2023", "render": "Blender", "nota": ""}
ESPECIALES = {"SAN PEDRO DE MACORIS": "San Pedro de Macorís", "SANTIAGO RODRIGUEZ": "Santiago Rodríguez", "SAN JOSE DE OCOA": "San José de Ocoa"}


def _norm(t): return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(t).lower()).encode("ascii", "ignore").decode()).strip()
def _slug(s): return _norm(s).replace(" ", "_")


def _bonito(n): return ESPECIALES.get(n) or " ".join(w.lower() if w in ("DE", "DEL", "LA") and i else w.capitalize() for i, w in enumerate(n.split()))


def _leer_provincias():
    from pyogrio import raw
    meta, _, geoms, campos = raw.read(os.path.join(AQUI, "provincias.gpkg"), force_2d=True)
    return meta, geoms, list(campos[list(meta["fields"]).index("TOPONIMIA")])


def provincias():
    """Lista de provincias (nombre para mostrar) del archivo del IGN."""
    return sorted({_bonito(str(n)) for n in _leer_provincias()[2]}, key=_norm)


def limite(provincia):
    """Geometría (shapely, EPSG:32619) de la provincia; acepta varias unidas con «+»."""
    import shapely
    from shapely.ops import unary_union
    meta, geoms, nombres = _leer_provincias(); buscadas = [_norm(x) for x in provincia.split("+")]; sel = []
    for g, n in zip(geoms, nombres):
        if g is not None and _norm(n) in buscadas: sel.append(shapely.from_wkb(bytes(g)))
    if not sel: raise SystemExit(f"«{provincia}» no está en provincias.gpkg. Provincias: {', '.join(provincias())}")
    return shapely.make_valid(unary_union(sel))


def _nombre_oficial(provincia):
    if "+" in provincia: return provincia
    return next((_bonito(str(n)) for n in _leer_provincias()[2] if _norm(n) == _norm(provincia)), provincia)


# ------------------------------------------------------------------ Blender
def instalar_blender(destino="blender_portable"):
    """Descarga Blender 4.2 LTS portable (Linux) y devuelve la ruta al ejecutable. Útil en Google Colab."""
    exe = os.path.join(destino, "blender-4.2.3-linux-x64", "blender")
    if os.path.exists(exe): return exe
    os.makedirs(destino, exist_ok=True); tar = os.path.join(destino, "b.tar.xz")
    subprocess.run(["curl", "-sL", "-o", tar, BLENDER_URL], check=True)
    with tarfile.open(tar) as t: t.extractall(destino)
    os.remove(tar); return exe


def _comando_blender(params, blender):
    script = os.path.join(AQUI, "render_bl.py"); blender = blender or os.environ.get("BLENDER") or shutil.which("blender")
    if blender: return [blender, "-b", "--python", script, "--", params]
    try:
        import bpy  # noqa: F401
        return [sys.executable, script, params]
    except ImportError:
        raise SystemExit("No encuentro Blender. En Colab:  blender = dosel.instalar_blender()  y  generar(..., blender=blender).")


# ------------------------------------------------------------------ capas (pueblos, picos, montañas, ríos)
def _fuente(tam, negrita=False):
    for c in (os.path.join(AQUI, "fuentes", "FiraSans-Bold.ttf" if negrita else "FiraSans-Regular.ttf"), "DejaVuSans-Bold.ttf" if negrita else "DejaVuSans.ttf"):
        try: return ImageFont.truetype(c, int(tam))
        except Exception: pass
    return ImageFont.load_default()


def _rotulo(d, xy, txt, tam, color, halo=(255, 255, 255), negrita=False):
    d.text(xy, txt, font=_fuente(tam, negrita), fill=color, anchor="mm", stroke_width=max(2, int(tam / 6)), stroke_fill=halo)


def reunir_capas(geom, datos, etiqueta, pueblos=0, picos=0, montanas=0, rios=False):
    """Busca los pueblos, picos, montañas y ríos (coordenadas UTM). Se dibujan después sobre el render, no sobre la textura (el relieve exagerado los deformaría)."""
    cap = dict(pueblos=[], picos=[], montanas=[], rios=[]); usadas = []
    if rios:
        cap["rios"] = capas_geo.rios(geom, datos, etiqueta.replace(" ", ""))
        if cap["rios"]: usadas.append("OpenStreetMap")
    if montanas: cap["montanas"] = capas_geo.montanas(geom, datos, int(montanas))
    if pueblos: cap["pueblos"] = capas_geo.pueblos(geom, datos, int(pueblos))
    if picos: cap["picos"] = capas_geo.cimas(geom, datos, int(picos))
    if cap["montanas"] or cap["pueblos"] or cap["picos"]: usadas.append("GeoNames")
    return cap, sorted(set(usadas))


def dibujar_capas(img, cap, proy, tam=None):
    """Dibuja sobre el render (PIL RGBA) las capas, proyectando cada punto (x, y, altura) con la cámara inclinada de Blender."""
    tam = dict(pueblos=1.0, picos=1.0, montanas=1.0) | (tam or {}); d = ImageDraw.Draw(img); base = 0.011 * img.width
    def pt(x, y):
        xm, ym = x - proy["x0"], y - proy["y0"]; col, fil = xm / proy["cs"], proy["h"] - 1 - ym / proy["cs"]
        zz = proy["z"][int(np.clip(round(fil), 0, proy["h"] - 1)), int(np.clip(round(col), 0, proy["w"] - 1))] * proy["ex"]
        u = xm - proy["Wm"] / 2; v = (ym - proy["Hm"] / 2) * proy["cosT"] + zz * proy["sinT"] - proy["uc"]
        return img.width / 2 + u * proy["s"], img.height / 2 - v * proy["s"]
    for ln in cap["rios"]:
        pts = [pt(x, y) for x, y in ln[::max(1, len(ln) // 400)]]
        if len(pts) > 1: d.line(pts, fill=(30, 110, 215, 255), width=max(2, int(base / 7)))
    for nom, x, y in cap["montanas"]: _rotulo(d, pt(x, y), nom.upper(), base * 1.5 * tam["montanas"], (70, 45, 20), negrita=True)
    for nom, _, x, y in cap["pueblos"]:
        p = pt(x, y); r = base * .22; d.rectangle([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=(190, 30, 30), outline=(255, 255, 255))
        _rotulo(d, (p[0], p[1] - base * 1.05 * tam["pueblos"]), nom, base * 1.15 * tam["pueblos"], (130, 20, 20), negrita=True)
    for nom, alt, x, y in cap["picos"]:
        p = pt(x, y); r = base * .32; d.polygon([(p[0], p[1] - r), (p[0] - r, p[1] + r * .7), (p[0] + r, p[1] + r * .7)], fill=(60, 40, 20), outline=(255, 255, 255))
        _rotulo(d, (p[0], p[1] + base * .95 * tam["picos"]), f"{nom}" + (f" {alt} m" if alt else ""), base * 1.0 * tam["picos"], (50, 35, 15))
    return img


# ------------------------------------------------------------------ preparación
def etiqueta_clase(c): return f"> {c[0]}" if c[1] is None else f"{c[0]}–{c[1]}"


def colorear_clases(z, paleta="bosque", vref=40.0):
    """Cada clase de CLASES toma el color de la paleta en su punto medio (la última, en 35 m)."""
    out = np.zeros(z.shape + (3,), np.uint8)
    for a, b in CLASES:
        m = (z >= a) & ((z < b) if b is not None else True)
        out[m] = colorear(np.array([[(a + b) / 2 if b is not None else a + 5]], np.float32), vref, paleta)[0, 0]
    return out


def colorear(z, vmax, paleta="bosque"):
    st = PALETAS[paleta]; f = np.clip(z / vmax, 0, 1)
    return np.dstack([np.interp(f, [s[0] for s in st], [s[1][c] for s in st]) for c in range(3)]).astype(np.uint8)


def preparar(provincia, trabajo="trabajo_dosel", datos="datos_dosel", fuente="meta", estadistico="max", res=10, paleta="bosque", pueblos=0, picos=0, montanas=0,
             rios=False, progreso=None, leyenda="continua"):
    P = progreso or (lambda f, t="": None); geom = limite(provincia); slug = _slug(provincia)
    carp = os.path.abspath(os.path.join(trabajo, slug)); os.makedirs(carp, exist_ok=True); os.makedirs(datos, exist_ok=True)
    x0, y0, x1, y1 = geom.bounds; X0 = int(x0 // 100 * 100) - 200; Y1 = int(y1 // 100 * 100) + 300
    W = int(math.ceil((int(x1 // 100 * 100) + 300 - X0) / res)); H = int(math.ceil((Y1 - (int(y0 // 100 * 100) - 200)) / res))
    print(f"{provincia}: {W * res / 1000:.0f}×{H * res / 1000:.0f} km, rejilla {W}×{H} a {res} m")
    z = dd.altura_dosel(fuente, X0, Y1, W, H, res, datos, estadistico, lambda f, t="": P(0.03 + 0.5 * f, t))
    P(0.55, "Preparando textura y malla…")
    # máscara de la provincia (con antialias)
    SS = 2; mk = Image.new("L", (W * SS, H * SS), 0); d = ImageDraw.Draw(mk)
    px = lambda ring: [((x - X0) / res * SS, (Y1 - y) / res * SS) for x, y in ring]
    for pl in (geom.geoms if geom.geom_type == "MultiPolygon" else [geom]):
        if pl.geom_type != "Polygon": continue
        d.polygon(px(pl.exterior.coords), fill=255)
        for h in pl.interiors: d.polygon(px(h.coords), fill=0)
    alfa = np.asarray(mk.resize((W, H), Image.LANCZOS)); dentro = alfa > 127
    vals = z[dentro]
    vmax = float(np.clip(math.ceil(np.percentile(vals, 99.8) / 5) * 5, 15, 60)) if vals.size else 40.0
    rgb = colorear_clases(z, paleta) if leyenda == "clases" else colorear(z, vmax, paleta)
    cap, usadas = dict(pueblos=[], picos=[], montanas=[], rios=[]), []
    if pueblos or picos or montanas or rios:
        P(0.58, "Buscando capas…"); cap, usadas = reunir_capas(geom, datos, slug, pueblos, picos, montanas, rios)
    import cv2
    cv2.imwrite(os.path.join(carp, "color.png"), cv2.cvtColor(np.dstack([rgb, alfa]), cv2.COLOR_RGBA2BGRA))
    paso = max(1, math.ceil(math.sqrt(W * H / 3.5e6)))                                   # malla <= ~3,5 M de vértices
    w2, h2 = W // paso + 1, H // paso + 1
    zz = cv2.resize(np.where(dentro, z, 0).astype(np.float32), (w2, h2), interpolation=cv2.INTER_AREA)
    zz = cv2.GaussianBlur(zz, (0, 0), 0.8)
    np.save(os.path.join(carp, "height.npy"), zz); json.dump({"w": w2, "h": h2, "cs": float(res * paso)}, open(os.path.join(carp, "meta.json"), "w"))
    p99 = float(np.percentile(vals, 99)) if vals.size else 20.0
    return dict(carpeta=carp, w=w2, h=h2, cs=float(res * paso), paso=paso, vmax=vmax, p99=p99, W=W, H=H, res=res, media=float(vals.mean()) if vals.size else 0,
                cobertura=float((vals > 5).mean() * 100) if vals.size else 0, fuentes_capas=usadas, paleta=paleta, leyenda=leyenda, capas=cap, z=zz,
                x0=X0, y0=Y1 - (h2 - 1) * res * paso)


# ------------------------------------------------------------------ composición final
def armar_pie(c, fuente, fuentes_capas=()):
    c = {**CREDITOS_BASE, **(c or {})}; partes = []
    if c["elaboracion"].strip(): partes.append(f"©  {c['elaboracion'].strip()}")
    if c["inspirado"].strip(): partes.append(f"Diseño inspirado en {c['inspirado'].strip()}")
    partes.append("Datos: " + (c["altura"].strip() or NOMBRES_FUENTE[fuente]))
    if c["limite"].strip(): partes.append(f"Límites: {c['limite'].strip()}")
    if fuentes_capas: partes.append("Capas: " + ", ".join(fuentes_capas))
    if c["render"].strip(): partes.append(f"Render: {c['render'].strip()}")
    if c["nota"].strip(): partes.append(c["nota"].strip())
    return " · ".join(partes)


def _componer(src, salida, titulo, subtitulo, pie, info, fondo="blanco", proy=None, tam_rotulos=None, plano=False):
    bg = FONDOS.get(fondo, FONDOS["blanco"]) if not str(fondo).startswith("#") else tuple(int(str(fondo)[i:i + 2], 16) for i in (1, 3, 5))
    tinta = (255, 255, 255) if sum(bg) < 300 else (35, 35, 35)
    r = Image.open(src).convert("RGBA"); a_ = np.asarray(r).copy(); al = a_[..., 3].astype(np.float32) / 255
    hh, ww = al.shape; m = int(0.05 * max(hh, ww)); ramp = lambda n: np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) / m, 0, 1) ** 2
    if plano: pass
    else: al = np.where(al > 0.95, al, np.clip((al - 0.012) / 0.988, 0, 1) * ramp(hh)[:, None] * ramp(ww)[None, :])      # sombra sin borde de cuadro
    a_[..., 3] = (al * 255).astype(np.uint8); r = Image.fromarray(a_, "RGBA"); RW, RH = r.size; S = RW / 3600.0
    if proy and any(info["capas"].values()):
        proy = dict(proy, s=max(RW, RH) / proy["ortho"]); r = dibujar_capas(r, info["capas"], dict(proy, z=info["z"]), tam_rotulos)
    sup, inf = int(520 * S), int(700 * S); CW, CH = RW, RH + sup + inf
    img = Image.new("RGBA", (CW, CH), bg + (255,)); img.alpha_composite(r, (0, sup)); img = img.convert("RGB"); dr = ImageDraw.Draw(img)
    F = lambda s, neg=False: _fuente(int(s * S), neg)
    tam_t = 230                                                                   # título: se achica hasta caber (nombres largos)
    while tam_t > 90 and dr.textlength(titulo, font=F(tam_t)) > CW * 0.9: tam_t -= 5
    dr.text((CW - 150 * S - dr.textlength(subtitulo, font=F(150)), 60 * S), subtitulo, font=F(150), fill=tinta)
    dr.text((CW - 150 * S - dr.textlength(titulo, font=F(tam_t)), (60 + 170) * S + (230 - tam_t) * 0.3 * S), titulo, font=F(tam_t), fill=tinta)
    # leyenda: barra vertical (degradé) o cuadros por clases, abajo a la izquierda
    lx, ly, lw, lh = int(170 * S), CH - inf + int(150 * S), int(95 * S), int(400 * S); vmax = info["vmax"]
    dr.text((lx - 20 * S, ly - 150 * S), "altura (m)", font=F(78), fill=tinta)
    if info.get("leyenda") == "clases":
        n = len(CLASES); alto = lh / n
        for k, c in enumerate(reversed(CLASES)):
            y = ly + k * alto; col = tuple(int(v) for v in colorear_clases(np.array([[c[0] + 1.0]], np.float32), info["paleta"])[0, 0])
            dr.rectangle([lx, y, lx + lw, y + alto - 6 * S], fill=col, outline=tinta, width=max(1, int(2 * S)))
            dr.text((lx + lw + 40 * S, y + alto / 2 - 3 * S), etiqueta_clase(c), font=F(62), fill=tinta, anchor="lm")
    else:
        col = colorear(np.linspace(vmax, 0, lh)[:, None] * np.ones((1, 4)), vmax, info["paleta"])[:, :1, :]
        img.paste(Image.fromarray(np.repeat(col, lw, axis=1)).convert("RGB"), (lx, ly)); dr.rectangle([lx, ly, lx + lw, ly + lh], outline=tinta, width=max(1, int(2 * S)))
        paso = 10 if vmax > 25 else 5
        for v in list(range(0, int(vmax) + 1, paso)):
            y = ly + lh - lh * v / vmax; dr.line([lx + lw, y, lx + lw + 22 * S, y], fill=tinta, width=max(1, int(3 * S)))
            dr.text((lx + lw + 40 * S, y), str(v), font=F(66), fill=tinta, anchor="lm")
    if info.get("cobertura") is not None:
        dr.text((lx + lw + 560 * S, ly + 120 * S), f"Dosel > 5 m: {info['cobertura']:.0f} % de la provincia", font=F(68), fill=tinta)
        dr.text((lx + lw + 560 * S, ly + 220 * S), f"Altura media: {info['media']:.1f} m", font=F(68), fill=tinta)
    tam = 58
    while tam > 28 and dr.textlength(pie, font=F(tam)) > 0.94 * CW: tam -= 1
    dr.text((CW / 2, CH - 70 * S), pie, font=F(tam), fill=tinta, anchor="mm")
    img.save(salida, quality=94); return img


# ------------------------------------------------------------------ principal
def generar(provincia, salida=None, fuente="meta", estadistico="max", res=10, calidad="borrador (1400 px, 12 muestras)", inclinacion=50, azimut=315, elevacion=35,
            exageracion=None, paleta="bosque", fondo="blanco", titulo=None, subtitulo=None, creditos=None, pueblos=0, picos=0, montanas=0, rios=False, tam_rotulos=None,
            gpu=False, blender=None, trabajo="trabajo_dosel", datos="datos_dosel", progreso=None, mostrar=False, reutilizar_render=False, modo="3d", leyenda="continua"):
    """Genera el mapa y devuelve la ruta del JPG. fuente: 'meta' (Meta+WRI 1 m, agregado a `res` m) o 'eth' (ETH 10 m).
    estadistico (solo Meta): 'max', 'p90' o 'media' del bloque de 1 m. exageracion=None -> automática. inclinacion: 0 = cenital, 50 = oblicua, 65 = baja."""
    P = progreso or (lambda f, t="": None); ancho, muestras = CALIDAD[calidad] if isinstance(calidad, str) else calidad
    nombre = _nombre_oficial(provincia)
    info = preparar(provincia, trabajo, datos, fuente, estadistico, res, paleta, pueblos, picos, montanas, rios, P, leyenda)
    Wm, Hm = (info["w"] - 1) * info["cs"], (info["h"] - 1) * info["cs"]; L = max(Wm, Hm)
    out = os.path.join(info["carpeta"], "render.png" if modo == "3d" else "plano.png")
    if modo == "2d":                                                          # mapa plano: la propia textura, sin Blender
        print(f"{nombre}: altura media {info['media']:.1f} m, dosel>5 m en {info['cobertura']:.0f} %; mapa 2D plano, {ancho} px")
        im = Image.open(os.path.join(info["carpeta"], "color.png")).convert("RGBA"); im = im.resize((ancho, int(round(ancho * im.height / im.width))), Image.LANCZOS); im.save(out)
        fh = Hm / Wm * 1.0; ex = 0.0; T = 0.0; uc = 0.0
        proy = dict(x0=info["x0"], y0=info["y0"], cs=info["cs"], w=info["w"], h=info["h"], ex=0.0, Wm=Wm, Hm=Hm, cosT=1.0, sinT=0.0, uc=0.0, ortho=max(Wm, Hm))
    else:
        ex = exageracion if exageracion else float(np.clip(0.03 * L / max(info["p99"], 8.0), 8, 250))
        T = math.radians(inclinacion); rel = info["vmax"] * ex
        fh = (Hm * math.cos(T) + rel * math.sin(T)) * 1.05 / Hm + 0.05 * Wm / Hm; uc = rel * math.sin(T) / 2
        par = dict(carpeta=info["carpeta"], salida=out, ancho=ancho, muestras=muestras, paso=1, azimut=azimut, elevacion=elevacion, exageracion=ex, sol=3.2, ambiente=0.6,
                   gpu=gpu, zmin=0.0, sol_ang=8, marco=[1.08, fh, 0.0], suelo=True, separacion_m=2, inclinacion=inclinacion, centro_u=uc)
        pj = os.path.join(info["carpeta"], "params.json"); json.dump(par, open(pj, "w"))
        print(f"{nombre}: altura media {info['media']:.1f} m, dosel>5 m en {info['cobertura']:.0f} %; exageración ×{ex:.0f}; malla cada {info['cs']:.0f} m; render {ancho} px")
        P(0.62, "Blender: construyendo la malla y renderizando…")
        if not (reutilizar_render and os.path.exists(out)):
            if os.path.exists(out): os.remove(out)
            r = subprocess.run(_comando_blender(pj, blender), capture_output=True, text=True)
            if r.returncode or not os.path.exists(out): print(r.stdout[-1500:], r.stderr[-2500:]); raise SystemExit("falló el render de Blender")
            lin = next((l for l in r.stdout.splitlines() if l.startswith("DISPOSITIVO:")), "DISPOSITIVO: desconocido"); print("Render con:", lin.split(":", 1)[1].strip())
        proy = dict(x0=info["x0"], y0=info["y0"], cs=info["cs"], w=info["w"], h=info["h"], ex=ex, Wm=Wm, Hm=Hm, cosT=math.cos(T), sinT=math.sin(T), uc=uc, ortho=max(1.08 * Wm, fh * Hm))
    P(0.93, "Componiendo título, leyenda y créditos…")
    c = dict(CREDITOS_BASE); c.update(creditos or {})
    if modo == "2d" and c.get("render", "").strip().lower() == "blender": c["render"] = ""      # el mapa plano no usa Blender
    sal = salida or os.path.join("salidas_dosel", f"dosel_{_slug(provincia)}_{fuente}.jpg"); os.makedirs(os.path.dirname(os.path.abspath(sal)), exist_ok=True)
    img = _componer(out, sal, (titulo or nombre).upper(), subtitulo if subtitulo is not None else "Altura del dosel", armar_pie(c, fuente, info["fuentes_capas"]), info, fondo, proy, tam_rotulos, modo == "2d")
    P(1.0, "Listo")
    if mostrar:
        try:
            from IPython.display import display; display(img.resize((img.width // 3, img.height // 3), Image.LANCZOS))
        except Exception: pass
    return sal


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Mapa 3D de la altura del dosel de una provincia de RD")
    ap.add_argument("provincia"); ap.add_argument("-o", "--salida"); ap.add_argument("--fuente", choices=["meta", "eth"], default="meta")
    ap.add_argument("--estadistico", choices=list(dd.ESTADISTICOS), default="max"); ap.add_argument("--res", type=int, default=10)
    ap.add_argument("--calidad", default="borrador (1400 px, 12 muestras)", help="borrador | media | alta (o el texto completo)")
    ap.add_argument("--inclinacion", type=float, default=50); ap.add_argument("--azimut", type=float, default=315); ap.add_argument("--exageracion", type=float)
    ap.add_argument("--paleta", choices=list(PALETAS), default="bosque"); ap.add_argument("--fondo", default="blanco")
    ap.add_argument("--pueblos", type=int, default=0); ap.add_argument("--picos", type=int, default=0); ap.add_argument("--montanas", type=int, default=0); ap.add_argument("--rios", action="store_true")
    ap.add_argument("--modo", choices=["3d", "2d"], default="3d"); ap.add_argument("--leyenda", choices=["continua", "clases"], default="continua")
    ap.add_argument("--gpu", action="store_true"); ap.add_argument("--blender"); a = ap.parse_args()
    cal = next((k for k in CALIDAD if k.startswith(a.calidad)), a.calidad)
    print(generar(a.provincia, a.salida, a.fuente, a.estadistico, a.res, cal, a.inclinacion, a.azimut, 35, a.exageracion, a.paleta, a.fondo, pueblos=a.pueblos, picos=a.picos,
                  montanas=a.montanas, rios=a.rios, gpu=a.gpu, blender=a.blender, modo=a.modo, leyenda=a.leyenda))
