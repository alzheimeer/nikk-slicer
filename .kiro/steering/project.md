# Nikk Slicer — Contexto del Proyecto (AI Steering)

## ¿Qué es?
Aplicación nativa de escritorio (Windows / macOS) que unifica todo el flujo de producción FDM: laminador 3D inteligente, visor WebGL multicolor, copiloto IA (DeepSeek / Gemini), monitor de granja multi-impresora y servidor MCP con 22 herramientas.

## Stack técnico
- **Backend**: FastAPI + Uvicorn embebido (`:8000`), Python 3.12+
- **Frontend**: React 19 + Three.js + Vite (SPA servida por FastAPI)
- **Desktop**: `desktop_launcher.py` — abre ventana nativa pywebview (Edge WebView2 en Windows)
- **MCP Server**: `backend/app/mcp_server.py` — 22 tools + 3 resources, `FastMCP("NikkSlicerMCP")`, HTTP `/mcp` y stdio
- **Empaquetado Windows**: PyInstaller `--onedir` → `build_windows.ps1` → `Nikk Slicer.exe`

## Motor de laminado CLI — OrcaSlicer (unificado v1.5.1+)
Desde v1.5.1, **OrcaSlicer** es el motor CLI para **todas las impresoras**. Flash Studio queda como fallback solo para `creator5_pro` si OrcaSlicer no está instalado.

Regla en `backend/app/config.py → resolve_cli_binary()`:
- Todas las impresoras → `orca-slicer.exe` primero
- Fallback: FlsunSlicer, Flash Studio

**Razón**: OrcaSlicer maneja BBL 3MF nativamente sin crashear, soporta `--load-filament-ids`, `idle_temperature`, `activate_chamber_temp_control`, y la función de Z libre (sinking/floating).

## Posicionamiento libre en Z (`Z=0 OFF`) — v1.5.0+
Cuando `drop_to_bed=False` en la request de laminado:

### Z < 0 (hundir bajo la cama)
**Fuente `.3mf`** (`main.py`):
- Copia el 3MF original del caché
- Sustituye SOLO los vértices del sub-modelo con la posición transformada (Z bakeado)
- Reemplaza `Application=FlsunSlicer-X.X` → `Application=OrcaSlicer-2.2.0` en `3D/3dmodel.model`
- Conserva íntegros `paint_color` por triángulo y todos los `Metadata/`
- OrcaSlicer detecta `is_bbl_3mf=true` → NO llama `ensure_on_bed()` per-objeto
- OrcaSlicer clip nativo en Z=0 preservando multicolor (ver `MultiMaterialSegmentation.cpp:1218`)

**Fuente `.stl`**: clip planar Python en Z=0 → STL limpio → `ensure_on_bed()` hace `-0 = 0` (sin mover)

### Z > 0 (elevar en el aire)
Genera 3MF minimal con `Application=OrcaSlicer-2.2.0` + `model_settings.config` → `is_bbl_3mf=true` → soportes desde cama hasta la base.

### Flag CLI
`--ensure-on-bed` se omite cuando `drop_to_bed=False` en cualquier nivel (root, scene_objects, instances).

## BBL 3MF — detección `is_bbl_3mf`
OrcaSlicer/Orca-Flashforge detecta BBL 3MF SOLO si `Application` empieza con `BambuStudio-` o `OrcaSlicer-` (ver `bbs_3mf.cpp:3723`). Con cualquier otro valor (`FlsunSlicer-`, etc.) → non-BBL → `ensure_on_bed()` per-objeto al cargar → todo vuelve a Z=0.

**Siempre incluir** `<metadata name="Application">OrcaSlicer-2.2.0</metadata>` en cualquier 3MF generado para el CLI.

## Clasificador semántico de orientación — v1.5.0+
`backend/app/core/mesh_analyzer.py → _classify_mesh_geometry()`:
- `PLANAR_OBJECT_OR_BOX`: ratio < 0.30, par de caras opuestas ≥ 20% área
- `CHARACTER_OR_FACE`: entropía normales > 1.5, simetría bilateral > 0.75, o palabras clave en nombre
- `MECHANICAL_OR_TUBULAR`: variación radial (CV) < 0.22, sección circular dominante

Penalización 10× si voladizos caen sobre cara estética → `aesthetic_status = 'exposed'`.

## Impresoras soportadas
| Impresora | profile_id | Protocolo |
|---|---|---|
| FLSUN T1 Pro #1/#2 | `flsun_t1_pro` | Moonraker HTTP :7125 |
| FLSUN V400 | `flsun_v400` | Moonraker HTTP :80 |
| FlashForge Creator 5 Pro | `creator5_pro` | FlashForge LAN :8898 |
| FLSUN Super Racer | `flsun_sr` | USB Serial / SD |
| Creality Ender 3 S1 Pro | `ender3_s1_pro` | USB Serial / SD |

## Perfiles JSON (BBL/OrcaSlicer format)
Ubicación: `backend/profiles/`
- `machines/` — perfiles de máquina por impresora
- `filaments/` — PLA Master, PETG Master, ABS Master, TPU Master, Soporte
- `process/` — Estándar, Alta Velocidad, Rápido, Mecánico

## Tests
`backend/tests/`:
- `test_orientation_classifier.py` — 12 tests: clasificación geométrica + regresión UnboundLocalError
- `test_z_free_positioning.py` — 15 tests: Z<0, Z>0, flag CLI --ensure-on-bed

Correr: `python -m pytest backend/tests/ -v`

## MCP Server
- Clase: `FastMCP("NikkSlicerMCP")` (mcp SDK >= 1.30.0)
- HTTP: `http://127.0.0.1:8000/mcp` (interceptado por `_MCPMiddleware` antes del SPA catch-all)
- stdio: `python3 -m backend.app.mcp_server`
- 22 herramientas, 3 recursos (`nikk://printers`, `nikk://projects/recent`, `nikk://environment`)

## Versión actual
`v1.5.2` — ver `desktop_launcher.py` para número de versión de splash.

## Comandos útiles
```powershell
# Build completo Windows
Set-ExecutionPolicy -Scope Process Bypass ; .\build_windows.ps1

# Tests
python -m pytest backend/tests/ -v

# Compilar archivos Python
python -m py_compile backend/app/main.py
python -m py_compile backend/app/core/mesh_analyzer.py
python -m py_compile backend/app/core/slicer_router.py
python -m py_compile backend/app/config.py
```
