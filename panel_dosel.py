"""Panel interactivo (ipywidgets) para Colab: elegir provincia, fuente de altura del dosel (Meta/WRI 1 m o ETH 10 m), vista, luz, paleta, capas y créditos.

    import panel_dosel as pd_
    pd_.mostrar()
"""
import os, time, traceback
import dosel as ds
import datos_dosel as dd

CAMPOS = [  # (clave, etiqueta, ayuda)
    ("elaboracion", "Elaboración", "Quién hizo el mapa. Ej.: @Tu Nombre"),
    ("inspirado", "Diseño inspirado en", "Opcional; vacío = se omite"),
    ("altura", "Datos de altura", "Vacío = automático según la fuente elegida"),
    ("limite", "Límites", "Fuente de los límites provinciales"),
    ("render", "Render", "Programa de render; vacío = se omite"),
    ("nota", "Nota", "Texto final del pie; vacío = sin nota"),
]


AZUL = "#1a73e8"


def _nvidia_smi():
    """Ruta de nvidia-smi (en Colab puede no estar en el PATH del kernel), o None."""
    import shutil
    for c in (shutil.which("nvidia-smi"), "/usr/bin/nvidia-smi", "/opt/bin/nvidia-smi", "/usr/local/nvidia/bin/nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi"):
        if c and os.path.exists(c): return c
    return None


def _nvidia(args):
    import subprocess
    try:
        r = subprocess.run([_nvidia_smi() or "nvidia-smi"] + args, capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _nombre_gpu():
    """Nombre de la GPU NVIDIA (p. ej. «Tesla T4») o None. Busca de varias formas: nvidia-smi (nombre o -L), el controlador y, si hace falta, torch."""
    import glob
    lin = _nvidia(["--query-gpu=name", "--format=csv,noheader"]).splitlines()
    if lin and lin[0].strip(): return lin[0].strip()
    lin = _nvidia(["-L"]).splitlines()                                    # «GPU 0: Tesla T4 (UUID: …)»
    if lin and ":" in lin[0]: return lin[0].split(":", 1)[1].split("(UUID")[0].strip() or None
    try:                                                                  # controlador cargado aunque nvidia-smi no responda
        for f in glob.glob("/proc/driver/nvidia/gpus/*/information"):
            for l in open(f):
                if l.startswith("Model:"): return l.split(":", 1)[1].strip()
    except Exception: pass
    if os.path.exists("/dev/nvidia0"):                                    # torch solo si de verdad hay un dispositivo NVIDIA (importarlo tarda)
        try:
            import torch
            if torch.cuda.is_available(): return torch.cuda.get_device_name(0)
        except Exception: pass
    return None


def letrero_azul(html):
    """Recuadro azul bien visible para avisar de que la GPU está activa (mismo estilo que Mapas Atlas y el mapa geológico)."""
    return f"<div style='font:13px sans-serif;color:#0b57d0;background:#e8f0fe;border-left:4px solid {AZUL};padding:6px 10px;width:500px'>{html}</div>"


def aviso_gpu(gpu, usar=True, modo="3d"):
    """Recuadro azul si hay GPU y Blender la usará; gris si está desmarcada o el mapa es 2D; naranja si no hay GPU."""
    if not gpu:
        return ("<span style='font:12px sans-serif;color:#a60'>Sin GPU (Entorno de ejecución → Cambiar tipo de entorno → GPU T4): "
                "el render irá por CPU, más lento.</span>")
    if modo == "2d":
        return f"<span style='font:12px sans-serif;color:#555'>GPU detectada ({gpu}); el mapa 2D plano no la necesita.</span>"
    if usar:
        return letrero_azul(f"<b>GPU activa:</b> {gpu}. El render 3D (Blender) se hará con la GPU.")
    return f"<span style='font:12px sans-serif;color:#555'>GPU detectada ({gpu}) pero desmarcada: el render irá por la CPU.</span>"


def mostrar(carpeta="salidas_dosel"):
    import ipywidgets as W
    from IPython.display import display, Image as IPImage, clear_output
    estado = dict(blender=None, gpu=_nombre_gpu()); provs = ds.provincias()
    ancho = W.Layout(width="620px"); est = {"description_width": "170px"}; est2 = {"description_width": "130px"}; sl_w = W.Layout(width="440px")
    nota = lambda t: W.HTML(f"<span style='font:12px sans-serif;color:#555'>{t}</span>")

    # ---------------- créditos ----------------
    cw = {k: W.Text(value=ds.CREDITOS_BASE[k], description=lab, placeholder=ayuda, layout=ancho, style=est) for k, lab, ayuda in CAMPOS}
    vista = W.HTML()
    valores = lambda: {k: w.value for k, w in cw.items()}

    def actualizar(_=None):
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
        vista.value = (f"<div style='font:12px sans-serif;color:#333;border:1px solid #ccc;padding:6px;margin-top:4px;max-width:620px'>"
                       f"<b>Vista previa:</b> {esc(ds.armar_pie(valores(), dd_fuente.value))}</div>")
    for w in cw.values(): w.observe(actualizar, names="value")
    b_reset = W.Button(description="Restablecer créditos", icon="undo", layout=W.Layout(width="200px"))
    b_reset.on_click(lambda _: [setattr(w, "value", ds.CREDITOS_BASE[k]) for k, w in cw.items()])

    # ---------------- generación ----------------
    dd_prov = W.Dropdown(options=provs, value="Peravia" if "Peravia" in provs else provs[0], description="Provincia", layout=W.Layout(width="420px"), style=est2)
    dd_fuente = W.Dropdown(options=[("Meta + WRI · 1 m (agregado)", "meta"), ("ETH Zürich · 10 m (2020)", "eth")], value="meta", description="Altura del dosel", layout=W.Layout(width="440px"), style=est2)
    html_fuente = nota("Meta/WRI: más detalle, lee solo tu provincia (tarda 1-5 min). ETH: baja teselas de 3°×3° (varios cientos de MB) una sola vez.")
    dd_est = W.Dropdown(options=[(v, k) for k, v in dd.ESTADISTICOS.items()], value="max", description="Agregar 1 m →", layout=W.Layout(width="440px"), style=est2)
    dd_modo = W.Dropdown(options=list(ds.MODOS.items()), value="3d", description="Tipo de mapa", layout=W.Layout(width="440px"), style=est2)
    dd_ley = W.Dropdown(options=list(ds.LEYENDAS.items()), value="continua", description="Leyenda", layout=W.Layout(width="440px"), style=est2)
    html_modo = nota("2D plano: la misma paleta y leyenda sin relieve ni Blender (rápido, ideal para imprimir). Con 3D se usan inclinación, luz y exageración.")
    dd_res = W.Dropdown(options=list(ds.RESOLUCIONES.items()), value=10, description="Resolución", layout=W.Layout(width="440px"), style=est2)
    dd_cal = W.Dropdown(options=list(ds.CALIDAD), value=list(ds.CALIDAD)[0], description="Calidad render", layout=W.Layout(width="440px"), style=est2)
    sl_incl = W.IntSlider(value=50, min=0, max=70, step=5, description="Inclinación °", layout=sl_w, style=est2)
    sl_az = W.IntSlider(value=315, min=0, max=360, step=15, description="Luz (azimut °)", layout=sl_w, style=est2)
    sl_el = W.IntSlider(value=35, min=10, max=70, step=5, description="Luz (altura °)", layout=sl_w, style=est2)
    sl_ex = W.FloatSlider(value=0.0, min=0.0, max=250.0, step=5, description="Exageración", readout_format=".0f", layout=sl_w, style=est2)
    html_ex = nota("0 = automática (según el tamaño de la provincia y la altura del dosel). Mayor = árboles más «agudos».")
    dd_pal = W.Dropdown(options=list(ds.PALETAS), value="bosque", description="Paleta", layout=W.Layout(width="440px"), style=est2)
    dd_fondo = W.Dropdown(options=list(ds.FONDOS), value="blanco", description="Fondo", layout=W.Layout(width="440px"), style=est2)
    t_tit = W.Text(value="", description="Título", placeholder="vacío = nombre de la provincia", layout=ancho, style=est2)
    t_sub = W.Text(value="", description="Subtítulo", placeholder="vacío = «Altura del dosel»", layout=ancho, style=est2)
    cb_gpu = W.Checkbox(value=True, description="Usar GPU si hay", indent=False)
    html_gpu = W.HTML()
    cb_desc = W.Checkbox(value=True, description="Descargar al terminar", indent=False)
    cb_pueblos = W.Checkbox(value=False, description="Pueblos", indent=False); cb_picos = W.Checkbox(value=False, description="Picos", indent=False)
    cb_montanas = W.Checkbox(value=False, description="Montañas", indent=False); cb_rios = W.Checkbox(value=False, description="Ríos", indent=False)
    _sl = lambda d: W.IntSlider(value=100, min=40, max=250, step=10, description=d, layout=W.Layout(width="290px"), style={"description_width": "90px"})
    sl_tp, sl_tk, sl_tm = _sl("Pueblos (%)"), _sl("Picos (%)"), _sl("Montañas (%)")

    def _act(_=None):
        sl_tp.disabled = not cb_pueblos.value; sl_tk.disabled = not cb_picos.value; sl_tm.disabled = not cb_montanas.value
        dd_est.disabled = dd_fuente.value != "meta"; es2d = dd_modo.value == "2d"
        for _w in (sl_incl, sl_az, sl_el, sl_ex, cb_gpu): _w.disabled = es2d
        actualiza_gpu(); actualizar()

    def actualiza_gpu(redetectar=False):
        if redetectar: estado["gpu"] = _nombre_gpu()
        html_gpu.value = aviso_gpu(estado["gpu"], cb_gpu.value, dd_modo.value)
    for _cb in (cb_pueblos, cb_picos, cb_montanas, dd_fuente, dd_modo, cb_gpu): _cb.observe(_act, names="value")
    _act()
    panel_cred = W.VBox([W.HTML("<h3>Créditos</h3>"), nota("Edita los textos; se aplican al siguiente mapa. Si activas capas, el pie añade solo las fuentes de las que se dibujaron "
                                                          "(GeoNames / OpenStreetMap)."), *[cw[k] for k, _, _ in CAMPOS], vista, b_reset])

    b_gen = W.Button(description="Generar mapa", button_style="primary", icon="tree", layout=W.Layout(width="200px"))
    barra = W.FloatProgress(value=0, min=0, max=1, description="Progreso", bar_style="info", layout=W.Layout(width="520px"), style=est2)
    etq = nota("En espera")

    def prog(f, t=""):
        barra.value = max(0.0, min(1.0, f)); etq.value = f"<span style='font:12px sans-serif;color:#333'><b>{int(barra.value * 100)} %</b> · {t}</span>"
    out = W.Output(); hist = W.Dropdown(options=[], description="Ya generados", layout=W.Layout(width="520px"), style=est2)
    b_redesc = W.Button(description="Descargar", icon="download", layout=W.Layout(width="130px"))

    def descargar(arch):
        try:
            from google.colab import files
            for a in arch:
                if os.path.exists(a): files.download(a)
        except ImportError: print("(fuera de Colab: los archivos quedan en", os.path.abspath(carpeta), ")")

    def refrescar_hist(): hist.options = sorted(f for f in os.listdir(carpeta) if f.endswith((".png", ".jpg"))) if os.path.isdir(carpeta) else []
    refrescar_hist()

    def al_elegir(c):
        if c["new"]:
            with out: clear_output(wait=True); display(IPImage(filename=os.path.join(carpeta, c["new"]), width=900))
    hist.observe(al_elegir, names="value")
    b_redesc.on_click(lambda _: descargar([os.path.join(carpeta, hist.value)]) if hist.value else None)

    def generar(_):
        b_gen.disabled = True; barra.bar_style = "info"; prog(0.0, "Preparando…")
        with out:
            clear_output(wait=True)
            try:
                t0 = time.time()
                if dd_modo.value == "3d": actualiza_gpu(redetectar=True)          # vuelve a mirar la GPU por si cambió la sesión
                if dd_modo.value == "3d" and estado["blender"] is None and not ds.shutil.which("blender") and not os.environ.get("BLENDER"):
                    prog(0.01, "Instalando Blender (solo la primera vez)…"); estado["blender"] = ds.instalar_blender()
                tam = dict(pueblos=sl_tp.value / 100, picos=sl_tk.value / 100, montanas=sl_tm.value / 100)
                sal = ds.generar(dd_prov.value, os.path.join(carpeta, f"dosel_{ds._slug(dd_prov.value)}_{dd_fuente.value}_{dd_modo.value}.jpg"), dd_fuente.value, dd_est.value, dd_res.value,
                                 dd_cal.value, sl_incl.value, sl_az.value, sl_el.value, sl_ex.value or None, dd_pal.value, dd_fondo.value, t_tit.value or None, t_sub.value or None,
                                 valores(), pueblos=8 if cb_pueblos.value else 0, picos=8 if cb_picos.value else 0, montanas=3 if cb_montanas.value else 0, rios=cb_rios.value,
                                 tam_rotulos=tam, gpu=cb_gpu.value and bool(estado["gpu"]), blender=estado["blender"], progreso=prog, modo=dd_modo.value, leyenda=dd_ley.value)
                barra.bar_style = "success"; prog(1.0, f"Listo en {time.time() - t0:.0f} s: {sal}")
                refrescar_hist(); display(IPImage(filename=sal, width=900))
                if cb_desc.value: descargar([sal])
            except SystemExit as e:
                barra.bar_style = "danger"; print(e)
            except Exception:
                barra.bar_style = "danger"; traceback.print_exc()
            finally:
                b_gen.disabled = False
    b_gen.on_click(generar)
    panel_gen = W.VBox([dd_prov, dd_fuente, html_fuente, dd_est, dd_modo, html_modo, dd_ley, dd_res, dd_cal, sl_incl, sl_az, sl_el, sl_ex, html_ex, dd_pal, dd_fondo, t_tit, t_sub,
                        nota("Capas opcionales (GeoNames / OpenStreetMap):"), W.HBox([cb_pueblos, cb_picos, cb_montanas, cb_rios]), W.HBox([sl_tp, sl_tk]), sl_tm,
                        W.HBox([cb_gpu, cb_desc]), html_gpu, b_gen, barra, etq, W.HBox([hist, b_redesc]), out])
    tab = W.Tab(children=[panel_gen, panel_cred]); tab.set_title(0, "Generar"); tab.set_title(1, "Créditos")
    display(tab)                                                            # sin «return»: Colab mostraría el panel otra vez
