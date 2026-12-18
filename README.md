# Altura del dosel en 3D · provincias de República Dominicana

[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Eliu0731/altura_dosel/blob/main/altura_dosel_colab.ipynb)

Mapas 3D de la **altura del dosel** (canopy height) por provincia, al estilo de
[3d-canopy-height-maps](https://github.com/milos-agathon/3d-canopy-height-maps) de Milos Popovic: la altura de los árboles es el relieve y también el color
(del beige al verde oscuro), con cámara inclinada y sombra, renderizado con Blender (Cycles). Título, leyenda de altura y créditos incluidos.

## Fuentes de altura del dosel (a elegir)

| Fuente | Resolución | Notas |
|---|---|---|
| **Meta + WRI** · High Resolution Canopy Height Map | 1 m (se agrega a 10–30 m) | Teselas COG de AWS Open Data (`dataforgood-fb-data`). No bajan teselas enteras: se leen **solo las filas de tu provincia** por rangos HTTP y se agregan al vuelo (máximo, percentil 90 o media del bloque). |
| **ETH Zürich** · Global Canopy Height 2020 v1 | 10 m | Teselas de 3°×3° (`ETH_GlobalCanopyHeight_10m_2020_N18W072_Map.tif`, etc.); se bajan una vez y se guardan en `datos_dosel/eth/`. Si la descarga automática falla, baja la tesela desde el [navegador de teselas](https://langnico.github.io/globalcanopyheight) y déjala en esa carpeta. |

Ambas licencias: CC BY 4.0.

## Uso en Google Colab

Abre `altura_dosel_colab.ipynb`, ejecuta la celda 1 (clona el repo) y la celda 2 (panel). El panel tiene dos pestañas:

- **Generar**: provincia (lista desplegable), fuente del dosel, agregación, **tipo de mapa (3D con Blender o 2D plano)**, **leyenda (degradé continuo o por clases 0–5, 5–10, 10–20, 20–30, >30 m)**, resolución, calidad del render, inclinación, luz, exageración, paleta, fondo, título y subtítulo.
  **Capas opcionales**: pueblos, picos, montañas y ríos (con tamaño de rótulo ajustable). Opción de GPU.
- **Créditos**: elaboración (por defecto `@elisaurysuárez`), «inspirado en» (vacío = se omite), fuente de los datos, límites, render y nota. Con vista previa del pie.

## Uso en Python

```python
import dosel
dosel.generar("Peravia")                                   # Meta/WRI, borrador
dosel.generar("La Vega", fuente="eth", calidad="alta (3600 px, 64 muestras)", pueblos=6, picos=4)
dosel.generar("Santiago", modo="2d", leyenda="clases")     # mapa plano, sin Blender
```

También por línea de comandos: `python dosel.py "San Juan" --fuente meta --res 15 --calidad media --pueblos 6 --picos 4 --gpu`; `--modo 2d --leyenda clases` para el mapa plano con leyenda por clases.

Necesita Blender: en Colab `dosel.instalar_blender()` (el panel lo hace solo); en tu PC `pip install bpy` o pasa `blender=r"C:\...\blender.exe"`.

## Cómo funciona

1. Límite de la provincia: `provincias.gpkg` (IGN, División Político-Administrativa 2023).
2. Altura del dosel sobre una rejilla UTM 19N (EPSG:32619) de 10–30 m (`datos_dosel.py`).
3. Textura: altura → paleta; relieve: la misma altura, con exageración automática según el tamaño de la provincia (editable).
4. Capas opcionales dibujadas sobre la textura: pueblos, picos y montañas (GeoNames), ríos (OpenStreetMap).
5. Blender: malla ≤ 3,5 M de vértices, cámara ortográfica inclinada, sol y suelo que solo recibe sombra (`render_bl.py`).
6. Composición final con título que se ajusta al ancho, leyenda de altura (m), estadísticas y créditos.

## Límites conocidos

- El dosel de Meta/WRI y ETH es una **estimación** de la altura de la copa (modelos con imágenes satelitales y lidar GEDI); en cultivos, manglares o zonas urbanas puede diferir del terreno real.
- El límite del IGN incluye algo de franja costera: el mar sale con altura 0 (color del suelo).
- La lectura de Meta/WRI tarda de 1 a 5 minutos por provincia, según el tamaño y la velocidad de red.

Datos: Meta y WRI (Tolan et al., 2024, *Remote Sensing of Environment*); Lang et al. (2023), *A high-resolution canopy height model of the Earth*, Nature Ecology & Evolution.
