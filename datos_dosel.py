"""Altura del dosel (canopy height) para una zona: dos fuentes.

  * "meta": Meta + WRI, High Resolution Canopy Height Map, 1 m (CC BY 4.0). Teselas COG de ~0,5-0,9 GB en AWS (Open Data), sin pirámides y
            en franjas de 1 fila: se leen SOLO las filas de la provincia (rangos HTTP) y se agregan al vuelo a ~10 m, sin guardar nada gigante.
  * "eth":  ETH Zürich, Global Canopy Height 2020, 10 m (CC BY 4.0; Lang et al. 2023), teselas de 3°x3° en EPSG:4326.

Ambas devuelven una rejilla UTM 19N (EPSG:32619) con la altura en metros (0 = sin árboles).
"""
import io, math, os, time, zlib
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import requests

META_BASE = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/alsgedi_global_v6_float/chm/"
ETH_URLS = ["https://libdrive.ethz.ch/index.php/s/cO8or7iOe5dT2Rt/download?path=%2F3deg_cogs&files={n}",
            "https://share.phys.ethz.ch/~pf/nlangdata/ETH_GlobalCanopyHeight_10m_2020_version1/3deg_cogs/{n}"]
UTM = 32619
MUNDO = 20037508.342789244
UA = {"User-Agent": "altura-dosel/1.0"}
FUENTES = {"meta": "Meta + WRI, altura del dosel 1 m (agregada a 10 m)", "eth": "ETH Zürich, altura del dosel 10 m (2020, Sentinel-2 + GEDI)"}
ESTADISTICOS = {"max": "máximo (copa más alta del bloque)", "p90": "percentil 90", "media": "media del bloque"}


# ------------------------------------------------------------------ utilidades
def _quadkey(tx, ty, z):
    s = ""
    for i in range(z, 0, -1):
        m = 1 << (i - 1); s += str((1 if tx & m else 0) + (2 if ty & m else 0))
    return s


class _Rango(io.RawIOBase):
    """Archivo de solo lectura sobre HTTP con rangos (lo que pide tifffile): baja bloques de 1 MB y los guarda en memoria."""
    def __init__(self, url, bloque=1 << 20):
        self.url, self.bloque, self.pos, self.cache = url, bloque, 0, {}
        self.s = requests.Session(); self.s.headers.update(UA)
        r = self.s.get(url, headers={"Range": "bytes=0-0"}, timeout=60)
        if r.status_code == 404: raise FileNotFoundError(url)
        r.raise_for_status(); self.size = int(r.headers["Content-Range"].split("/")[1])

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, o, w=0):
        self.pos = o if w == 0 else (self.pos + o if w == 1 else self.size + o); return self.pos

    def _get(self, a, b):
        for k in range(5):
            try:
                r = self.s.get(self.url, headers={"Range": f"bytes={a}-{b}"}, timeout=120); r.raise_for_status(); return r.content
            except Exception:
                if k == 4: raise
                time.sleep(1.5 * (k + 1))

    def read(self, n=-1):
        if n < 0: n = self.size - self.pos
        n = min(n, self.size - self.pos)
        if n <= 0: return b""
        a, b = self.pos // self.bloque, (self.pos + n - 1) // self.bloque; out = []
        for i in range(a, b + 1):
            if i not in self.cache: self.cache[i] = self._get(i * self.bloque, min((i + 1) * self.bloque, self.size) - 1)
            out.append(self.cache[i])
        d = b"".join(out); o = self.pos - a * self.bloque; self.pos += n; return d[o:o + n]

    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)


def _a_rejilla_utm(bloque, src_transform, src_crs, X0, Y1, W, H, RES, nodata=None, remuestreo="bilinear"):
    """Reproyecta `bloque` (float32) a la rejilla UTM del mapa. Devuelve float32 con NaN donde no hay dato."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import reproject, Resampling
    dst = np.full((H, W), np.nan, np.float32)
    reproject(bloque, dst, src_transform=src_transform, src_crs=src_crs, dst_transform=from_origin(X0, Y1, RES, RES), dst_crs=f"EPSG:{UTM}",
              resampling=getattr(Resampling, remuestreo), src_nodata=nodata, dst_nodata=np.nan)
    return dst


def _bbox_3857(X0, Y1, W, H, RES):
    from pyproj import Transformer
    t = Transformer.from_crs(UTM, 3857, always_xy=True)
    xs = [X0, X0 + W * RES]; ys = [Y1 - H * RES, Y1]
    P = [t.transform(x, y) for x in xs for y in ys]
    return min(p[0] for p in P), min(p[1] for p in P), max(p[0] for p in P), max(p[1] for p in P)


# ------------------------------------------------------------------ Meta / WRI (1 m)
def _estadistico(a, f, est):
    """a: (filas multiplo de f, columnas multiplo de f) uint8 -> bloques f×f -> float32."""
    rc, nc = a.shape[0] // f, a.shape[1] // f
    if f == 1: return a.astype(np.float32)
    b = a.reshape(rc, f, nc, f)
    if est == "max": return b.max(axis=(1, 3)).astype(np.float32)
    if est == "media": return b.mean(axis=(1, 3), dtype=np.float32)
    c = b.transpose(0, 2, 1, 3).reshape(rc, nc, f * f); k = int(round(0.9 * (f * f - 1)))
    return np.partition(c, k, axis=2)[..., k].astype(np.float32)


def _tesela_meta(q, bb, RESm, est, hilos, progreso, i_t, n_t):
    """Lee de la tesela `q` solo las filas/columnas dentro de `bb` (EPSG:3857) y las agrega a bloques de ~RESm. Devuelve (array, transform 3857)."""
    import tifffile
    from rasterio.transform import from_origin
    arc = _Rango(META_BASE + q + ".tif"); tf = tifffile.TiffFile(arc); p = tf.pages[0]
    g = p.geotiff_tags; pix = float(g["ModelPixelScale"][0]); tp = g["ModelTiepoint"]; x0t, y1t = tp[3], tp[4]
    N = p.shape[0]; offs = np.asarray(p.dataoffsets, dtype=np.int64); cnt = np.asarray(p.databytecounts, dtype=np.int64)
    lat_med = math.degrees(2 * math.atan(math.exp((bb[1] + bb[3]) / 2 / 6378137.0)) - math.pi / 2)
    f = max(1, int(round(RESm / (pix * math.cos(math.radians(lat_med))))))
    ca = max(0, int(math.floor((bb[0] - x0t) / pix))); cb = min(N, int(math.ceil((bb[2] - x0t) / pix)))
    ra = max(0, int(math.floor((y1t - bb[3]) / pix))); rb = min(N, int(math.ceil((y1t - bb[1]) / pix)))
    if cb <= ca or rb <= ra: return None
    ca -= ca % f; ra -= ra % f
    nc, nr = (cb - ca + f - 1) // f, (rb - ra + f - 1) // f
    out = np.zeros((nr, nc), np.float32); lote = max(1, 192 // f)                  # filas gruesas por petición (~200 filas finas)

    def hacer(i0):
        i1 = min(nr, i0 + lote); r0 = ra + i0 * f; r1 = min(N, ra + i1 * f)
        a, b = int(offs[r0]), int(offs[r1 - 1] + cnt[r1 - 1])
        s = requests.Session(); s.headers.update(UA); raw = None
        for k in range(6):
            try:
                r = s.get(arc.url, headers={"Range": f"bytes={a}-{b - 1}"}, timeout=180); r.raise_for_status(); raw = r.content; break
            except Exception:
                if k == 5: raise
                time.sleep(2 * (k + 1))
        filas = []
        for r_ in range(r0, r1):
            o = int(offs[r_]) - a; seg = p.decode(raw[o:o + int(cnt[r_])], r_)[0]
            filas.append(np.asarray(seg).reshape(-1)[ca:ca + nc * f])
        m = np.zeros(((i1 - i0) * f, nc * f), np.uint8)
        for k_, fila in enumerate(filas): m[k_, :len(fila)] = np.minimum(fila, 80)   # >80 m no existe: ruido
        return i0, _estadistico(m, f, est)
    trabajos = list(range(0, nr, lote)); hecho = 0
    with ThreadPoolExecutor(hilos) as ex:
        for i0, bl in ex.map(hacer, trabajos):
            out[i0:i0 + bl.shape[0]] = bl; hecho += 1
            if progreso: progreso((i_t + hecho / len(trabajos)) / n_t, f"Meta/WRI 1 m · tesela {i_t + 1}/{n_t} · {hecho * 100 // len(trabajos)} %")
    return out, from_origin(x0t + ca * pix, y1t - ra * pix, pix * f, pix * f)


def altura_meta(X0, Y1, W, H, RES, estadistico="max", hilos=4, progreso=None):
    """Altura del dosel Meta/WRI 1 m sobre la rejilla UTM (X0, Y1 = esquina superior izquierda; W×H píxeles de RES m)."""
    bb = _bbox_3857(X0, Y1, W, H, RES); tam = 2 * MUNDO / 512; z = 9
    tx0, tx1 = int((bb[0] + MUNDO) // tam), int((bb[2] + MUNDO) // tam); ty0, ty1 = int((MUNDO - bb[3]) // tam), int((MUNDO - bb[1]) // tam)
    qs = [_quadkey(tx, ty, z) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]
    res = np.full((H, W), np.nan, np.float32); usadas = 0; n_t = len(qs)
    for i, q in enumerate(qs):
        try: r = _tesela_meta(q, bb, RES, estadistico, hilos, progreso, i, n_t)
        except FileNotFoundError: print(f"  (Meta: la tesela {q} no existe; probablemente es mar)"); continue
        if r is None: continue
        arr, tr = r; d = _a_rejilla_utm(arr, tr, "EPSG:3857", X0, Y1, W, H, RES, remuestreo="bilinear"); m = np.isnan(res) & ~np.isnan(d); res[m] = d[m]; usadas += 1
    if not usadas: raise SystemExit("No encontré datos de Meta/WRI para esta zona.")
    return np.nan_to_num(res, nan=0.0)


# ------------------------------------------------------------------ ETH (10 m)
def _nombre_eth(lat, lon):
    la, lo = int(math.floor(lat / 3) * 3), int(math.floor(lon / 3) * 3)
    return f"ETH_GlobalCanopyHeight_10m_2020_{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}_Map.tif"


def _bajar_eth(nombre, carpeta, progreso=None):
    dest = os.path.join(carpeta, nombre)
    if os.path.exists(dest) and os.path.getsize(dest) > 1000: return dest
    os.makedirs(carpeta, exist_ok=True); err = None
    for plantilla in ETH_URLS:
        url = plantilla.format(n=nombre)
        try:
            with requests.get(url, stream=True, timeout=120, headers=UA, allow_redirects=True) as r:
                if r.status_code == 404: err = f"404 en {url.split('/')[2]}"; continue
                r.raise_for_status()
                if "html" in r.headers.get("Content-Type", ""): err = f"{url.split('/')[2]} devolvió una página, no el archivo"; continue
                tot = int(r.headers.get("Content-Length", 0)); n = 0
                with open(dest + ".part", "wb") as fh:
                    for bl in r.iter_content(1 << 20):
                        fh.write(bl); n += len(bl)
                        if progreso and tot: progreso(min(0.99, n / tot), f"ETH · bajando {nombre} {n >> 20}/{tot >> 20} MB")
            os.replace(dest + ".part", dest); return dest
        except Exception as e:
            err = f"{type(e).__name__} en {url.split('/')[2]}"
    raise SystemExit(f"No pude bajar {nombre} de ETH ({err}). Bájala a mano del navegador de teselas (langnico.github.io/globalcanopyheight) y ponla en «{carpeta}».")


def altura_eth(X0, Y1, W, H, RES, carpeta, progreso=None):
    """Altura del dosel ETH 10 m sobre la rejilla UTM. Baja (y cachea) las teselas de 3°×3° que toquen la zona."""
    import rasterio
    from pyproj import Transformer
    t = Transformer.from_crs(UTM, 4326, always_xy=True)
    P = [t.transform(x, y) for x in (X0, X0 + W * RES) for y in (Y1 - H * RES, Y1)]
    w, e = min(p[0] for p in P), max(p[0] for p in P); s, n = min(p[1] for p in P), max(p[1] for p in P)
    nombres = sorted({_nombre_eth(la, lo) for la in (s, n) for lo in (w, e)} | {_nombre_eth(s, w), _nombre_eth(n, e)})
    res = np.full((H, W), np.nan, np.float32); usadas = 0
    for i, nom in enumerate(nombres):
        try: ruta = _bajar_eth(nom, carpeta, (lambda f, tx="": progreso((i + f) / len(nombres), tx)) if progreso else None)
        except SystemExit as ex:
            if len(nombres) == 1: raise
            print("  AVISO:", ex); continue
        from rasterio.transform import from_origin
        from rasterio.warp import reproject, Resampling
        d = np.full((H, W), np.nan, np.float32)
        with rasterio.open(ruta) as ds:
            reproject(rasterio.band(ds, 1), d, dst_transform=from_origin(X0, Y1, RES, RES), dst_crs=f"EPSG:{UTM}", resampling=Resampling.bilinear,
                      src_nodata=255, dst_nodata=np.nan)
        m = np.isnan(res) & ~np.isnan(d); res[m] = d[m]; usadas += 1
    if not usadas: raise SystemExit("No hay datos de ETH para esta zona.")
    return np.clip(np.nan_to_num(res, nan=0.0), 0, 80)


def altura_dosel(fuente, X0, Y1, W, H, RES, carpeta, estadistico="max", progreso=None):
    cache = os.path.join(carpeta, f"dosel_{fuente}_{estadistico if fuente == 'meta' else '10m'}_{X0}_{Y1}_{W}x{H}_{RES}.npy")
    if os.path.exists(cache): return np.load(cache)
    os.makedirs(carpeta, exist_ok=True)
    z = altura_meta(X0, Y1, W, H, RES, estadistico, progreso=progreso) if fuente == "meta" else altura_eth(X0, Y1, W, H, RES, os.path.join(carpeta, "eth"), progreso)
    np.save(cache, z); return z
