"""Analizador, centrador, extractor `.3mf` multicolor y auto-orientador geométrico."""

from __future__ import annotations

import itertools
import json
import math
import os
import re
import threading
import uuid
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
import zipfile
from collections import OrderedDict
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import numpy as np
import trimesh

from app.config import MESH_CACHE_DIR, PrinterConfig
from app.models.schemas import (
    AutoArrangeResponse,
    AutoOrientResponse,
    DetectedColorInfo,
    DimensionsMM,
    LayOnFaceCandidate,
    LayOnFaceResponse,
    MeshAnalysisResponse,
    ModelInstanceTransform,
    MultimaterialPartInfo,
    PlateItem,
    SceneObjectInfo,
    SceneObjectTransform,
    SuggestedRecipeInfo,
)

CRITICAL_OVERHANG_COS = math.cos(math.radians(50.0))  # ~0.6428 -> nz < -0.6428 implica >50°

_THREEMF_CACHE_LOCK = threading.Lock()
_THREEMF_CACHE_MAX = 6
_THREEMF_INSPECT_CACHE: OrderedDict[tuple[str, int, int], dict[str, object]] = OrderedDict()
_THREEMF_PARTS_CACHE: OrderedDict[
    tuple[str, int, int], list[tuple[MultimaterialPartInfo, trimesh.Trimesh]]
] = OrderedDict()
_THREEMF_SCENE_OBJS_CACHE: OrderedDict[
    tuple[str, tuple[str, int, int] | None], list[SceneObjectInfo]
] = OrderedDict()
_RAW_MESH_CACHE: OrderedDict[tuple[str, int, int], trimesh.Trimesh] = OrderedDict()
_RAW_MESH_CACHE_MAX = 4
_THREEMF_STREAM_CACHE: OrderedDict[tuple[str, int, int], dict[str, object]] = OrderedDict()
_THREEMF_STREAM_CACHE_MAX = 3
_HEAVY_3MF_XML_BYTES = 32 * 1024 * 1024
_HEAVY_STL_BYTES = 20 * 1024 * 1024


def _parse_3mf_matrix(raw: str | None) -> np.ndarray:
    """Convierte el atributo `transform` (12 floats 3MF) en matriz homogénea 4x4."""
    mat = np.eye(4, dtype=np.float64)
    if not raw:
        return mat
    try:
        vals = [float(x) for x in raw.strip().split()]
        if len(vals) == 12:
            mat[:3, 0] = [vals[0], vals[1], vals[2]]
            mat[:3, 1] = [vals[3], vals[4], vals[5]]
            mat[:3, 2] = [vals[6], vals[7], vals[8]]
            mat[:3, 3] = [vals[9], vals[10], vals[11]]
    except ValueError:
        pass
    return mat


def _parse_3mf_streaming_cached(threemf_path: Path) -> dict[str, object]:
    """Parser SAX/streaming con `libexpat` (`xml.parsers.expat`) estilo OrcaSlicer `bbs_3mf.cpp`.

    Evita construir árboles DOM en memoria para `.3mf` grandes (>200 MB XML) y extrae en una
    sola pasada: paleta (`project_settings.config`), extrusores/nombres (`model_settings.config`),
    vértices, triángulos, `paint_color`, `pid`/`p1`, `components` y `<build><item>`.
    """
    cache_key = _threemf_cache_key(threemf_path)
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            cached = _THREEMF_STREAM_CACHE.get(cache_key)
            if cached is not None:
                _THREEMF_STREAM_CACHE.move_to_end(cache_key)
                return cached

    project_palette: list[str] = []
    obj_meta_extruder: dict[str, int] = {}
    obj_meta_name: dict[str, str] = {}
    part_meta_list: dict[str, list[dict[str, object]]] = {}

    objects_by_key: dict[tuple[str, str], dict[str, object]] = {}
    colors_by_group: dict[tuple[str, str], list[str]] = {}
    build_items: list[tuple[str, np.ndarray]] = []
    root_model_path: str | None = None

    with zipfile.ZipFile(threemf_path, "r") as zf:
        names = zf.namelist()
        names_lower = {n.lower(): n for n in names}

        if "metadata/project_settings.config" in names_lower:
            try:
                proj = json.loads(
                    zf.read(names_lower["metadata/project_settings.config"]).decode(
                        "utf-8", errors="ignore"
                    )
                )
                for col in proj.get("filament_colour", []):
                    norm = _normalize_hex(str(col))
                    if norm:
                        project_palette.append(norm)
            except (ValueError, KeyError):
                pass

        if "metadata/model_settings.config" in names_lower:
            try:
                ms_root = ET.fromstring(
                    zf.read(names_lower["metadata/model_settings.config"]).decode(
                        "utf-8", errors="ignore"
                    )
                )
                for obj_el in ms_root:
                    if _strip_ns(obj_el.tag) != "object":
                        continue
                    oid = obj_el.attrib.get("id", "")
                    if not oid:
                        continue
                    parts_here: list[dict[str, object]] = []
                    for ch in obj_el:
                        cname = _strip_ns(ch.tag)
                        if cname == "metadata":
                            k = ch.attrib.get("key", "")
                            v = ch.attrib.get("value", "")
                            if k == "name" and v:
                                obj_meta_name[oid] = v
                            elif k == "extruder":
                                try:
                                    obj_meta_extruder[oid] = max(1, int(v))
                                except ValueError:
                                    pass
                        elif cname == "part":
                            p_ext: int | None = None
                            p_name = ""
                            p_mat = np.eye(4, dtype=np.float64)
                            for pch in ch:
                                if _strip_ns(pch.tag) != "metadata":
                                    continue
                                pk = pch.attrib.get("key", "")
                                pv = pch.attrib.get("value", "")
                                if pk == "name" and pv:
                                    p_name = pv
                                elif pk == "extruder":
                                    try:
                                        p_ext = max(1, int(pv))
                                    except ValueError:
                                        pass
                                elif pk == "matrix" and pv:
                                    try:
                                        nums = [float(x) for x in pv.split()]
                                        if len(nums) == 16:
                                            p_mat = np.array(nums, dtype=np.float64).reshape(4, 4)
                                    except ValueError:
                                        pass
                            parts_here.append(
                                {
                                    "name": p_name,
                                    "extruder": p_ext,
                                    "matrix": p_mat,
                                }
                            )
                    if parts_here:
                        part_meta_list[oid] = parts_here
            except Exception:
                pass

        model_files = [n for n in names if n.lower().endswith(".model")]
        for mf in model_files:
            norm_mf = _norm_zip_path(mf)
            if norm_mf.lower() == "3d/3dmodel.model" or root_model_path is None:
                root_model_path = norm_mf

            cur_obj: dict[str, object] | None = None
            cur_group_id: str | None = None
            cur_group_cols: list[str] = []
            in_build = False
            verts_buf: list[float] = []
            tris_buf: list[int] = []
            paint_buf: list[str | None] = []
            has_any_paint_here = False
            has_pid_here = False
            counts_here: dict[int, int] = {}

            def start_el(tag: str, attrs: dict[str, str]) -> None:
                nonlocal cur_obj, cur_group_id, cur_group_cols, in_build
                nonlocal verts_buf, tris_buf, paint_buf, has_any_paint_here, has_pid_here, counts_here
                local = tag.rsplit(":", 1)[-1]

                if local == "object":
                    oid = attrs.get("id", "")
                    if oid:
                        cur_obj = {
                            "id": oid,
                            "name": attrs.get("name", ""),
                            "pid": attrs.get("pid"),
                            "pindex": attrs.get("pindex"),
                            "verts": None,
                            "tris": None,
                            "paint_colors": None,
                            "has_paint_color_attr": False,
                            "has_tri_pid_attr": False,
                            "counts": {},
                            "components": [],
                        }
                        verts_buf = []
                        tris_buf = []
                        paint_buf = []
                        has_any_paint_here = False
                        has_pid_here = False
                        counts_here = {}
                elif cur_obj is not None:
                    if local == "vertex":
                        verts_buf.append(float(attrs.get("x", 0.0)))
                        verts_buf.append(float(attrs.get("y", 0.0)))
                        verts_buf.append(float(attrs.get("z", 0.0)))
                    elif local == "triangle":
                        tris_buf.append(int(attrs.get("v1", 0)))
                        tris_buf.append(int(attrs.get("v2", 0)))
                        tris_buf.append(int(attrs.get("v3", 0)))
                        pc = attrs.get("paint_color")
                        if pc is not None:
                            has_any_paint_here = True
                            paint_buf.append(pc)
                            ext = decode_paint_color_extruder(pc)
                            counts_here[ext - 1] = counts_here.get(ext - 1, 0) + 1
                        elif "pid" in attrs and "p1" in attrs:
                            has_pid_here = True
                            try:
                                p1_idx = int(attrs["p1"])
                            except ValueError:
                                p1_idx = 0
                            counts_here[p1_idx] = counts_here.get(p1_idx, 0) + 1
                            ext = (p1_idx % 4) + 1
                            paint_buf.append(_PAINT_DIRECT_CODE.get(ext, "4"))
                        else:
                            paint_buf.append(None)
                            counts_here[0] = counts_here.get(0, 0) + 1
                    elif local == "component":
                        cid = attrs.get("objectid")
                        if cid:
                            p_attr = next(
                                (v for k, v in attrs.items() if k == "path" or k.endswith(":path")),
                                None,
                            )
                            next_mp = _norm_zip_path(p_attr) if p_attr else norm_mf
                            mat = _parse_3mf_matrix(attrs.get("transform"))
                            comps: list[tuple[str, str, np.ndarray]] = cur_obj["components"]  # type: ignore[assignment]
                            comps.append((next_mp, cid, mat))
                elif local in ("basematerials", "colorgroup"):
                    gid = attrs.get("id", "")
                    if gid:
                        cur_group_id = gid
                        cur_group_cols = []
                elif cur_group_id is not None and local in ("base", "color"):
                    c = _normalize_hex(attrs.get("color") or attrs.get("displaycolor"))
                    if c:
                        cur_group_cols.append(c)
                elif local == "build":
                    in_build = True
                elif in_build and local == "item":
                    oid = attrs.get("objectid")
                    if oid:
                        build_items.append((oid, _parse_3mf_matrix(attrs.get("transform"))))

            def end_el(tag: str) -> None:
                nonlocal cur_obj, cur_group_id, cur_group_cols, in_build
                nonlocal verts_buf, tris_buf, paint_buf
                local = tag.rsplit(":", 1)[-1]
                if local == "object" and cur_obj is not None:
                    if verts_buf and tris_buf:
                        cur_obj["verts"] = np.array(verts_buf, dtype=np.float64).reshape(-1, 3)
                        cur_obj["tris"] = np.array(tris_buf, dtype=np.int64).reshape(-1, 3)
                        cur_obj["paint_colors"] = (
                            paint_buf if (has_any_paint_here or has_pid_here) else None
                        )
                        cur_obj["has_paint_color_attr"] = has_any_paint_here
                        cur_obj["has_tri_pid_attr"] = has_pid_here
                        cur_obj["counts"] = counts_here
                    objects_by_key[(norm_mf, str(cur_obj["id"]))] = cur_obj
                    cur_obj = None
                    verts_buf = []
                    tris_buf = []
                    paint_buf = []
                elif local in ("basematerials", "colorgroup") and cur_group_id is not None:
                    if cur_group_cols:
                        colors_by_group[(norm_mf, cur_group_id)] = cur_group_cols
                    cur_group_id = None
                    cur_group_cols = []
                elif local == "build":
                    in_build = False

            parser = expat.ParserCreate()
            parser.StartElementHandler = start_el
            parser.EndElementHandler = end_el
            with zf.open(mf, "r") as stream:
                while True:
                    chunk = stream.read(4 * 1024 * 1024)
                    if not chunk:
                        parser.Parse(b"", True)
                        break
                    parser.Parse(chunk, False)

    if not project_palette and colors_by_group:
        project_palette = list(next(iter(colors_by_group.values())))

    data: dict[str, object] = {
        "project_palette": project_palette,
        "obj_meta_extruder": obj_meta_extruder,
        "obj_meta_name": obj_meta_name,
        "part_meta_list": part_meta_list,
        "objects_by_key": objects_by_key,
        "colors_by_group": colors_by_group,
        "build_items": build_items,
        "root_model_path": root_model_path,
    }
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            _THREEMF_STREAM_CACHE[cache_key] = data
            _THREEMF_STREAM_CACHE.move_to_end(cache_key)
            while len(_THREEMF_STREAM_CACHE) > _THREEMF_STREAM_CACHE_MAX:
                _THREEMF_STREAM_CACHE.popitem(last=False)
    return data


def _fast_extract_3mf_geometry_only(
    zf: zipfile.ZipFile,
    model_name: str,
) -> list[tuple[MultimaterialPartInfo, trimesh.Trimesh]]:
    """Extrae solo geometría por regex sobre `.model` XMLs >20 MB sin construir árbol DOM."""
    import re as _re

    v_re = _re.compile(rb'<vertex\s+x="([^"]+)"\s+y="([^"]+)"\s+z="([^"]+)"')
    v_re_alt = _re.compile(rb'<vertex\b[^>]*?\bx="([^"]+)"[^>]*?\by="([^"]+)"[^>]*?\bz="([^"]+)"')
    t_re = _re.compile(rb'<triangle\b[^>]*?\bv1="(\d+)"[^>]*?\bv2="(\d+)"[^>]*?\bv3="(\d+)"')

    parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    model_files = [
        inf.filename
        for inf in zf.infolist()
        if inf.filename.lower().endswith(".model") and inf.file_size > 0
    ]
    for mf in model_files:
        raw_bytes = zf.read(mf)
        if b"<vertex" not in raw_bytes or b"<triangle" not in raw_bytes:
            continue
        v_iter = v_re.finditer(raw_bytes)
        verts = np.fromiter(
            (float(val) for m in v_iter for val in m.groups()),
            dtype=np.float64,
        )
        if len(verts) == 0:
            verts = np.fromiter(
                (float(val) for m in v_re_alt.finditer(raw_bytes) for val in m.groups()),
                dtype=np.float64,
            )
        if len(verts) < 9:
            continue
        verts = verts.reshape(-1, 3)
        tris = np.fromiter(
            (int(val) for m in t_re.finditer(raw_bytes) for val in m.groups()),
            dtype=np.int64,
        )
        if len(tris) < 9:
            continue
        tris = tris.reshape(-1, 3)
        tm = trimesh.Trimesh(vertices=verts, faces=tris, process=False)
        idx = len(parts)
        parts.append(
            (
                MultimaterialPartInfo(
                    part_id=f"fast_{idx + 1}",
                    name=Path(model_name or mf).stem if idx == 0 else f"Parte {idx + 1}",
                    extruder=1,
                    color_hex=None,
                    triangle_count=int(len(tris)),
                ),
                tm,
            )
        )
    return parts
_THREEMF_COLOR_VERTS_CACHE: OrderedDict[
    tuple[str, int, int], dict[int, np.ndarray]
] = OrderedDict()


def _threemf_cache_key(threemf_path: Path) -> tuple[str, int, int] | None:
    try:
        st = threemf_path.stat()
        return (str(threemf_path.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _clone_inspect_info(info: dict[str, object]) -> dict[str, object]:
    cloned = dict(info)
    if isinstance(cloned.get("extruder_triangle_percentages"), dict):
        cloned["extruder_triangle_percentages"] = dict(cloned["extruder_triangle_percentages"])  # type: ignore[arg-type]
    if isinstance(cloned.get("detected_filament_colors"), list):
        cloned["detected_filament_colors"] = list(cloned["detected_filament_colors"])  # type: ignore[arg-type]
    return cloned


def sanitize_euler_rotation(
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
) -> tuple[float, float, float]:
    """Sanitiza ángulos Euler [rx, ry, rz]: reemplaza NaN/Inf y suprime micro-ángulos < 0.01°."""
    cleaned: list[float] = []
    for raw in (rot_x, rot_y, rot_z):
        try:
            val = float(raw)
        except (TypeError, ValueError):
            val = 0.0
        if not math.isfinite(val):
            val = 0.0
        mod = val % 360.0
        if mod < 0.01 or abs(mod - 360.0) < 0.01:
            cleaned.append(0.0)
        elif abs(val) < 0.01:
            cleaned.append(0.0)
        else:
            cleaned.append(round(val, 2))
    return (cleaned[0], cleaned[1], cleaned[2])


def _bed_center_xy(printer: PrinterConfig | None) -> tuple[float, float]:
    """Retorna el centro objetivo XY del plato según el origen de coordenadas del firmware."""
    if printer is not None and printer.origin == "bottom_left" and printer.bed_mm is not None:
        return printer.bed_mm[0] / 2.0, printer.bed_mm[1] / 2.0
    return 0.0, 0.0


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _norm_zip_path(path_str: str) -> str:
    return path_str.lstrip("/").replace("\\", "/")


def _normalize_hex(raw: str | None) -> str | None:
    if not raw:
        return None
    clean = raw.strip().lstrip("#")
    if len(clean) >= 6:
        return f"#{clean[:6].upper()}"
    return None


def _parse_3mf_transform(attr: str | None) -> np.ndarray:
    mat = np.eye(4, dtype=float)
    if not attr:
        return mat
    vals = [float(v) for v in attr.strip().split()]
    if len(vals) != 12:
        return mat
    mat[0, :3] = [vals[0], vals[3], vals[6]]
    mat[1, :3] = [vals[1], vals[4], vals[7]]
    mat[2, :3] = [vals[2], vals[5], vals[8]]
    mat[:3, 3] = [vals[9], vals[10], vals[11]]
    return mat


_PAINT_DIRECT_CODE: dict[int, str] = {
    1: "4",
    2: "8",
    3: "0C",
    4: "1C",
}
_PAINT_FAST_MAP: dict[str, int] = {
    "4": 1,
    "8": 2,
    "0C": 3,
    "1C": 4,
    "2C": 4,  # fallback clamp to 4
}


def decode_paint_color_extruder(paint_hex: str | None) -> int:
    """Decodifica el atributo `paint_color` (árbol nibbles Orca/Bambu) a extrusor 1..16."""
    if not paint_hex:
        return 1
    code = paint_hex.strip().upper()
    if not code:
        return 1
    fast = _PAINT_FAST_MAP.get(code)
    if fast is not None:
        return fast

    # Recorrido derecha->izquierda del árbol cuaternario codificado en nibbles hex
    idx = len(code) - 1
    counts: dict[int, int] = {}  # índice 0 = sin pintar, 1..N = T0..T(N-1)
    stack = [1]  # número de hijos restantes en el nodo actual (raíz = 1)
    while idx >= 0 and stack:
        ch = code[idx]
        idx -= 1
        try:
            nib = int(ch, 16)
        except ValueError:
            break
        split_sides = nib & 0x3
        if split_sides == 0:
            state = nib >> 2
            if state == 3 and idx >= 0:
                try:
                    ext_off = int(code[idx], 16)
                    idx -= 1
                    state = 3 + ext_off
                except ValueError:
                    state = 3
            slot = max(0, min(16, state))
            counts[slot] = counts.get(slot, 0) + 1
        else:
            # Nodo dividido en 4 sub-triángulos
            stack.append(4)
            continue

        while stack:
            stack[-1] -= 1
            if stack[-1] == 0:
                stack.pop()
            else:
                break

    painted_keys = [k for k in counts if k >= 1 and counts[k] > 0]
    if not painted_keys:
        return 1
    return max(painted_keys, key=lambda e: counts[e])


def inspect_3mf_multicolor_info(threemf_path: Path) -> dict[str, object]:
    """Inspecciona pintado por triángulo (`paint_color` o `pid`/`p1`) y paleta embebida en `.3mf` (1..N colores)."""
    cache_key = _threemf_cache_key(threemf_path)
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            cached = _THREEMF_INSPECT_CACHE.get(cache_key)
            if cached is not None:
                _THREEMF_INSPECT_CACHE.move_to_end(cache_key)
                return _clone_inspect_info(cached)

    counts: dict[int, int] = {}  # 0..N-1 (T0..T(N-1))
    total_paint_tris = 0
    has_paint_color_attr = False
    has_tri_pid_attr = False
    project_palette: list[str] = []

    with zipfile.ZipFile(threemf_path, "r") as zf:
        names = zf.namelist()
        names_lower = {n.lower(): n for n in names}

        total_model_xml = sum(
            inf.file_size for inf in zf.infolist() if inf.filename.lower().endswith(".model")
        )
        if total_model_xml > _HEAVY_3MF_XML_BYTES:
            sdata = _parse_3mf_streaming_cached(threemf_path)
            s_objs: dict[tuple[str, str], dict[str, object]] = sdata["objects_by_key"]  # type: ignore[assignment]
            s_root_mp: str | None = sdata.get("root_model_path")  # type: ignore[assignment]
            s_build: list[tuple[str, np.ndarray]] = sdata.get("build_items", [])  # type: ignore[assignment]
            s_palette: list[str] = list(sdata.get("project_palette", []))  # type: ignore[arg-type]
            s_visited: set[tuple[str, str]] = set()

            def _walk_stream_paint(mp: str, oid: str) -> None:
                nonlocal total_paint_tris, has_paint_color_attr, has_tri_pid_attr
                o = s_objs.get((mp, oid))
                if o is None:
                    return
                if o.get("tris") is not None and (mp, oid) not in s_visited:
                    s_visited.add((mp, oid))
                    tris_arr: np.ndarray = o["tris"]  # type: ignore[assignment]
                    total_paint_tris += int(len(tris_arr))
                    if o.get("has_paint_color_attr"):
                        has_paint_color_attr = True
                    if o.get("has_tri_pid_attr"):
                        has_tri_pid_attr = True
                    ocounts: dict[int, int] = o.get("counts", {})  # type: ignore[assignment]
                    for k_ext, v_cnt in ocounts.items():
                        counts[k_ext] = counts.get(k_ext, 0) + v_cnt
                for next_mp, cid, _ in o.get("components", []):  # type: ignore[attr-defined]
                    _walk_stream_paint(next_mp, cid)

            if s_root_mp:
                if s_build:
                    for b_oid, _ in s_build:
                        _walk_stream_paint(s_root_mp, b_oid)
                else:
                    for mp_k, oid_k in s_objs:
                        _walk_stream_paint(mp_k, oid_k)

            s_active = sum(1 for c in counts.values() if c > 0)
            s_pcts: dict[str, float] = {}
            if total_paint_tris > 0 and (has_paint_color_attr or (has_tri_pid_attr and s_active > 1)):
                for i_s in sorted(counts.keys()):
                    c_s = counts[i_s]
                    if c_s > 0:
                        s_pcts[f"T{i_s}"] = round((c_s / total_paint_tris) * 100.0, 1)

            stream_res: dict[str, object] = {
                "has_triangle_painting": bool(
                    total_paint_tris > 0 and (has_paint_color_attr or (has_tri_pid_attr and s_active > 1))
                ),
                "active_painted_extruders": s_active,
                "extruder_triangle_percentages": s_pcts,
                "detected_filament_colors": s_palette,
                "geometry_only_fast_mode": False,
            }
            if cache_key is not None:
                with _THREEMF_CACHE_LOCK:
                    _THREEMF_INSPECT_CACHE[cache_key] = _clone_inspect_info(stream_res)
                    _THREEMF_INSPECT_CACHE.move_to_end(cache_key)
                    while len(_THREEMF_INSPECT_CACHE) > _THREEMF_CACHE_MAX:
                        _THREEMF_INSPECT_CACHE.popitem(last=False)
            return stream_res

        if "metadata/project_settings.config" in names_lower:
            try:
                proj = json.loads(
                    zf.read(names_lower["metadata/project_settings.config"]).decode(
                        "utf-8", errors="ignore"
                    )
                )
                for col in proj.get("filament_colour", []):
                    norm = _normalize_hex(str(col))
                    if norm:
                        project_palette.append(norm)
            except (ValueError, KeyError):
                pass

        objects_by_key: dict[tuple[str, str], ET.Element] = {}
        colors_by_group: dict[tuple[str, str], list[str]] = {}
        root_model_path: str | None = None
        root_tree: ET.Element | None = None

        for mf in [n for n in names if n.lower().endswith(".model")]:
            norm_mf = _norm_zip_path(mf)
            el_root = ET.fromstring(zf.read(mf))
            if norm_mf.lower() == "3d/3dmodel.model" or root_model_path is None:
                root_model_path = norm_mf
                root_tree = el_root

            for res_el in el_root:
                if _strip_ns(res_el.tag) != "resources":
                    continue
                for child in res_el:
                    cname = _strip_ns(child.tag)
                    cid = child.attrib.get("id", "")
                    if cname == "object" and cid:
                        objects_by_key[(norm_mf, cid)] = child
                    elif cname in ("colorgroup", "basematerials") and cid:
                        cols = [
                            c
                            for c in (
                                _normalize_hex(ce.attrib.get("color") or ce.attrib.get("displaycolor"))
                                for ce in child
                            )
                            if c
                        ]
                        if cols:
                            colors_by_group[(norm_mf, cid)] = cols

        if root_tree is not None and root_model_path is not None:
            visited_meshes: set[tuple[str, str]] = set()
            tri_pids_seen: set[int] = set()

            def walk_paint(model_path: str, obj_id: str) -> None:
                nonlocal total_paint_tris, has_paint_color_attr, has_tri_pid_attr
                obj_el = objects_by_key.get((model_path, obj_id))
                if obj_el is None:
                    return
                for ch in obj_el:
                    tn = _strip_ns(ch.tag)
                    if tn == "mesh" and (model_path, obj_id) not in visited_meshes:
                        visited_meshes.add((model_path, obj_id))
                        for sub in ch:
                            if _strip_ns(sub.tag) != "triangles":
                                continue
                            for tri in sub:
                                total_paint_tris += 1
                                pc = tri.attrib.get("paint_color")
                                if pc is not None:
                                    has_paint_color_attr = True
                                    ext = decode_paint_color_extruder(pc)
                                    counts[ext - 1] = counts.get(ext - 1, 0) + 1
                                elif "pid" in tri.attrib and "p1" in tri.attrib:
                                    has_tri_pid_attr = True
                                    try:
                                        p1_idx = int(tri.attrib["p1"])
                                    except ValueError:
                                        p1_idx = 0
                                    tri_pids_seen.add(p1_idx)
                                    counts[p1_idx] = counts.get(p1_idx, 0) + 1
                                else:
                                    counts[0] = counts.get(0, 0) + 1
                    elif tn == "components":
                        for comp in ch:
                            c_id = comp.attrib.get("objectid")
                            if not c_id:
                                continue
                            p_attr = next(
                                (v for k, v in comp.attrib.items() if k == "path" or k.endswith("}path")),
                                None,
                            )
                            next_mp = _norm_zip_path(p_attr) if p_attr else model_path
                            walk_paint(next_mp, c_id)

            for child in root_tree:
                if _strip_ns(child.tag) == "build":
                    for item in child:
                        if _strip_ns(item.tag) == "item" and item.attrib.get("objectid"):
                            walk_paint(root_model_path, item.attrib["objectid"])

            if not project_palette and colors_by_group:
                first_group = next(iter(colors_by_group.values()))
                project_palette = list(first_group)

    active_slots = sum(1 for c in counts.values() if c > 0)
    percentages: dict[str, float] = {}
    if total_paint_tris > 0 and (has_paint_color_attr or (has_tri_pid_attr and active_slots > 1)):
        for i in sorted(counts.keys()):
            c = counts[i]
            if c > 0:
                percentages[f"T{i}"] = round((c / total_paint_tris) * 100.0, 1)

    result: dict[str, object] = {
        "has_triangle_painting": bool(
            total_paint_tris > 0 and (has_paint_color_attr or (has_tri_pid_attr and active_slots > 1))
        ),
        "active_painted_extruders": active_slots,
        "extruder_triangle_percentages": percentages,
        "detected_filament_colors": project_palette,
    }
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            _THREEMF_INSPECT_CACHE[cache_key] = _clone_inspect_info(result)
            _THREEMF_INSPECT_CACHE.move_to_end(cache_key)
            while len(_THREEMF_INSPECT_CACHE) > _THREEMF_CACHE_MAX:
                _THREEMF_INSPECT_CACHE.popitem(last=False)
    return result


def extract_3mf_parts_and_meshes(
    threemf_path: Path,
) -> list[tuple[MultimaterialPartInfo, trimesh.Trimesh]]:
    """Extrae sub-mallas, nombres, colores y extrusores (`1..4`) de archivos `.3mf`."""
    cache_key = _threemf_cache_key(threemf_path)
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            cached = _THREEMF_PARTS_CACHE.get(cache_key)
            if cached is not None:
                _THREEMF_PARTS_CACHE.move_to_end(cache_key)
                return [(p.model_copy(), m.copy()) for p, m in cached]

    with zipfile.ZipFile(threemf_path, "r") as zf:
        names = zf.namelist()
        names_lower = {n.lower(): n for n in names}

        total_model_xml = sum(
            inf.file_size for inf in zf.infolist() if inf.filename.lower().endswith(".model")
        )
        if total_model_xml > _HEAVY_3MF_XML_BYTES:
            sdata = _parse_3mf_streaming_cached(threemf_path)
            s_objs: dict[tuple[str, str], dict[str, object]] = sdata["objects_by_key"]  # type: ignore[assignment]
            s_root_mp: str | None = sdata.get("root_model_path")  # type: ignore[assignment]
            s_build: list[tuple[str, np.ndarray]] = sdata.get("build_items", [])  # type: ignore[assignment]
            s_palette: list[str] = list(sdata.get("project_palette", []))  # type: ignore[arg-type]
            s_obj_ext: dict[str, int] = sdata.get("obj_meta_extruder", {})  # type: ignore[assignment]
            s_obj_name: dict[str, str] = sdata.get("obj_meta_name", {})  # type: ignore[assignment]
            s_part_meta: dict[str, list[dict[str, object]]] = sdata.get("part_meta_list", {})  # type: ignore[assignment]

            stream_parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []

            def _collect_item_meshes(
                mp: str,
                oid: str,
                cur_mat: np.ndarray,
                acc_meshes: list[trimesh.Trimesh],
                acc_names: list[str],
            ) -> None:
                o = s_objs.get((mp, oid))
                if o is None:
                    return
                v_arr: np.ndarray | None = o.get("verts")  # type: ignore[assignment]
                t_arr: np.ndarray | None = o.get("tris")  # type: ignore[assignment]
                if v_arr is not None and t_arr is not None and len(v_arr) > 0 and len(t_arr) > 0:
                    verts_tx = v_arr if np.allclose(cur_mat, np.eye(4)) else (v_arr @ cur_mat[:3, :3].T + cur_mat[:3, 3])
                    acc_meshes.append(trimesh.Trimesh(vertices=verts_tx, faces=t_arr, process=False))
                    if o.get("name"):
                        acc_names.append(str(o["name"]))
                for next_mp, cid, cmat in o.get("components", []):  # type: ignore[attr-defined]
                    _collect_item_meshes(next_mp, cid, cur_mat @ cmat, acc_meshes, acc_names)

            def _append_grouped_part(root_oid: str, meshes_here: list[trimesh.Trimesh], sub_names: list[str]) -> None:
                if not meshes_here:
                    return
                merged_tm = meshes_here[0] if len(meshes_here) == 1 else trimesh.util.concatenate(meshes_here)
                p_metas = s_part_meta.get(root_oid, [])
                ext_val = int(
                    s_obj_ext.get(root_oid)
                    or (p_metas[0].get("extruder") if p_metas else None)
                    or 1
                )
                ext_val = max(1, ext_val)
                pname = str(
                    s_obj_name.get(root_oid)
                    or (sub_names[0] if len(sub_names) == 1 else "")
                    or (p_metas[0].get("name") if p_metas else "")
                    or f"Objeto {len(stream_parts) + 1}"
                )
                c_hex = s_palette[ext_val - 1] if 1 <= ext_val <= len(s_palette) else None
                stream_parts.append(
                    (
                        MultimaterialPartInfo(
                            part_id=f"obj_{root_oid}",
                            name=pname,
                            extruder=ext_val,
                            color_hex=c_hex,
                            triangle_count=int(len(merged_tm.faces)),
                        ),
                        merged_tm,
                    )
                )

            if s_root_mp and s_build:
                for b_oid, b_mat in s_build:
                    m_acc: list[trimesh.Trimesh] = []
                    n_acc: list[str] = []
                    _collect_item_meshes(s_root_mp, b_oid, b_mat, m_acc, n_acc)
                    _append_grouped_part(b_oid, m_acc, n_acc)
            else:
                for (mp_k, oid_k) in s_objs:
                    o_k = s_objs[(mp_k, oid_k)]
                    if o_k.get("tris") is not None:
                        m_acc = []
                        n_acc = []
                        _collect_item_meshes(mp_k, oid_k, np.eye(4, dtype=np.float64), m_acc, n_acc)
                        _append_grouped_part(oid_k, m_acc, n_acc)

            if stream_parts:
                if cache_key is not None:
                    with _THREEMF_CACHE_LOCK:
                        _THREEMF_PARTS_CACHE[cache_key] = [
                            (p.model_copy(), m.copy()) for p, m in stream_parts
                        ]
                        _THREEMF_PARTS_CACHE.move_to_end(cache_key)
                        while len(_THREEMF_PARTS_CACHE) > _THREEMF_CACHE_MAX:
                            _THREEMF_PARTS_CACHE.popitem(last=False)
                return stream_parts

        project_palette: list[str] = []
        if "metadata/project_settings.config" in names_lower:
            try:
                proj = json.loads(
                    zf.read(names_lower["metadata/project_settings.config"]).decode(
                        "utf-8", errors="ignore"
                    )
                )
                for col in proj.get("filament_colour", []):
                    norm = _normalize_hex(str(col))
                    if norm:
                        project_palette.append(norm)
            except (ValueError, KeyError):
                pass

        # Mapear part_id -> (name, extruder) desde Metadata/model_settings.config
        settings_by_id: dict[str, tuple[str | None, int | None]] = {}
        settings_by_name: dict[str, int] = {}
        if "metadata/model_settings.config" in names_lower:
            ms_root = ET.fromstring(zf.read(names_lower["metadata/model_settings.config"]))
            for part_el in ms_root.iter("part"):
                pid = part_el.attrib.get("id", "")
                pname: str | None = None
                pext: int | None = None
                for md in part_el.findall("metadata"):
                    k = md.attrib.get("key")
                    v = md.attrib.get("value")
                    if k == "name" and v:
                        pname = v
                    elif k == "extruder" and v and v.isdigit():
                        pext = max(1, min(4, int(v)))
                if pid:
                    settings_by_id[pid] = (pname, pext)
                if pname and pext is not None:
                    settings_by_name[pname] = pext

        # Parsear todos los documentos .model dentro del paquete 3MF
        objects_by_key: dict[tuple[str, str], ET.Element] = {}
        colors_by_group: dict[tuple[str, str], list[str]] = {}
        root_model_path: str | None = None
        root_tree: ET.Element | None = None

        model_files = [n for n in names if n.lower().endswith(".model")]
        for mf in model_files:
            norm_mf = _norm_zip_path(mf)
            el_root = ET.fromstring(zf.read(mf))
            if norm_mf.lower() == "3d/3dmodel.model" or root_model_path is None:
                root_model_path = norm_mf
                root_tree = el_root

            for res_el in el_root:
                if _strip_ns(res_el.tag) != "resources":
                    continue
                for child in res_el:
                    cname = _strip_ns(child.tag)
                    cid = child.attrib.get("id", "")
                    if cname == "object" and cid:
                        objects_by_key[(norm_mf, cid)] = child
                    elif cname in ("colorgroup", "basematerials") and cid:
                        cols: list[str] = []
                        for col_el in child:
                            raw_c = col_el.attrib.get("color") or col_el.attrib.get("displaycolor")
                            norm_c = _normalize_hex(raw_c)
                            if norm_c:
                                cols.append(norm_c)
                        if cols:
                            colors_by_group[(norm_mf, cid)] = cols

        if root_tree is None or root_model_path is None:
            raise ValueError("Archivo .3mf sin 3D/3dmodel.model válido.")

        extracted: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
        seen_idx = 0

        def walk_object(model_path: str, obj_id: str, cur_mat: np.ndarray) -> None:
            nonlocal seen_idx
            obj_el = objects_by_key.get((model_path, obj_id))
            if obj_el is None:
                return

            mesh_el: ET.Element | None = None
            comps_el: ET.Element | None = None
            for ch in obj_el:
                tn = _strip_ns(ch.tag)
                if tn == "mesh":
                    mesh_el = ch
                elif tn == "components":
                    comps_el = ch

            if mesh_el is not None:
                verts_el: ET.Element | None = None
                tris_el: ET.Element | None = None
                for ch in mesh_el:
                    tn = _strip_ns(ch.tag)
                    if tn == "vertices":
                        verts_el = ch
                    elif tn == "triangles":
                        tris_el = ch

                if verts_el is not None and tris_el is not None:
                    verts = np.array(
                        [
                            (
                                float(v.attrib["x"]),
                                float(v.attrib["y"]),
                                float(v.attrib["z"]),
                            )
                            for v in verts_el
                        ],
                        dtype=np.float64,
                    )
                    tri_rows: list[tuple[int, int, int]] = []
                    tri_pid: str | None = None
                    tri_p1: int | None = None
                    for t in tris_el:
                        tri_rows.append(
                            (int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"]))
                        )
                        if tri_pid is None and "pid" in t.attrib and "p1" in t.attrib:
                            tri_pid = t.attrib["pid"]
                            tri_p1 = int(t.attrib["p1"])

                    if len(verts) > 0 and len(tri_rows) > 0:
                        faces = np.array(tri_rows, dtype=np.int64)
                        sub_mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
                        if not np.allclose(cur_mat, np.eye(4)):
                            sub_mesh.apply_transform(cur_mat)

                        seen_idx += 1
                        obj_name = obj_el.attrib.get("name")
                        ms_name, ms_ext = settings_by_id.get(obj_id, (None, None))
                        part_name = ms_name or obj_name or f"Parte_{seen_idx}"

                        # Determinar extrusor (1..4) y color hex
                        pid_attr = obj_el.attrib.get("pid") or tri_pid
                        pidx_attr = obj_el.attrib.get("pindex")
                        pidx = int(pidx_attr) if pidx_attr is not None else tri_p1

                        color_hex: str | None = None
                        extruder: int | None = ms_ext or settings_by_name.get(part_name)

                        if pid_attr and (model_path, pid_attr) in colors_by_group and pidx is not None:
                            cg = colors_by_group[(model_path, pid_attr)]
                            if 0 <= pidx < len(cg):
                                color_hex = cg[pidx]
                            if extruder is None:
                                extruder = (pidx % 4) + 1

                        if extruder is None:
                            extruder = ((seen_idx - 1) % 4) + 1

                        if color_hex is None and 0 <= extruder - 1 < len(project_palette):
                            color_hex = project_palette[extruder - 1]

                        info = MultimaterialPartInfo(
                            part_id=f"{obj_id}_{seen_idx}",
                            name=part_name,
                            extruder=extruder,
                            color_hex=color_hex,
                            triangle_count=int(len(faces)),
                        )
                        extracted.append((info, sub_mesh))

            if comps_el is not None:
                for comp in comps_el:
                    c_id = comp.attrib.get("objectid")
                    if not c_id:
                        continue
                    p_attr = None
                    for ak, av in comp.attrib.items():
                        if _strip_ns(ak) == "path":
                            p_attr = _norm_zip_path(av)
                            break
                    target_model = p_attr or model_path
                    c_mat = _parse_3mf_transform(comp.attrib.get("transform"))
                    walk_object(target_model, c_id, cur_mat @ c_mat)

        # Recorrer todos los elementos <item> en <build>
        for ch in root_tree:
            if _strip_ns(ch.tag) == "build":
                for item in ch:
                    oid = item.attrib.get("objectid")
                    if oid:
                        walk_object(
                            root_model_path,
                            oid,
                            _parse_3mf_transform(item.attrib.get("transform")),
                        )

        if not extracted:
            # Fallback a cargador genérico Trimesh si el 3MF no usó <build> estándar
            loaded = trimesh.load(str(threemf_path), force="scene")
            if isinstance(loaded, trimesh.Scene):
                for idx, (gname, geom) in enumerate(loaded.geometry.items(), start=1):
                    if isinstance(geom, trimesh.Trimesh) and len(geom.faces) > 0:
                        extracted.append(
                            (
                                MultimaterialPartInfo(
                                    part_id=str(idx),
                                    name=gname,
                                    extruder=((idx - 1) % 4) + 1,
                                    triangle_count=int(len(geom.faces)),
                                ),
                                geom,
                            )
                        )

        if not extracted:
            raise ValueError("El archivo .3mf no contiene mallas triangulares válidas.")
        if cache_key is not None:
            with _THREEMF_CACHE_LOCK:
                _THREEMF_PARTS_CACHE[cache_key] = [(p.model_copy(), m.copy()) for p, m in extracted]
                _THREEMF_PARTS_CACHE.move_to_end(cache_key)
                while len(_THREEMF_PARTS_CACHE) > _THREEMF_CACHE_MAX:
                    _THREEMF_PARTS_CACHE.popitem(last=False)
        return extracted


def load_raw_mesh(model_path: Path) -> trimesh.Trimesh:
    """Carga un `.stl` o `.3mf` y lo unifica en una única malla triangular válida."""
    if model_path.suffix.lower() == ".3mf":
        parts = extract_3mf_parts_and_meshes(model_path)
        meshes = [m for _, m in parts]
        return meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)

    cache_key: tuple[str, int, int] | None = None
    file_size = 0
    try:
        st = model_path.stat()
        file_size = int(st.st_size)
        cache_key = (str(model_path.resolve()), file_size, int(st.st_mtime_ns))
        with _THREEMF_CACHE_LOCK:
            cached = _RAW_MESH_CACHE.get(cache_key)
            if cached is not None:
                _RAW_MESH_CACHE.move_to_end(cache_key)
                return cached.copy()
    except OSError:
        pass

    use_fast = file_size > _HEAVY_STL_BYTES
    loaded = trimesh.load(str(model_path), force="mesh", process=not use_fast)
    mesh = loaded.dump(concatenate=True) if isinstance(loaded, trimesh.Scene) else loaded
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError("El archivo STL no contiene una malla triangular válida.")
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            _RAW_MESH_CACHE[cache_key] = mesh.copy()
            _RAW_MESH_CACHE.move_to_end(cache_key)
            while len(_RAW_MESH_CACHE) > _RAW_MESH_CACHE_MAX:
                _RAW_MESH_CACHE.popitem(last=False)
    return mesh


def get_or_build_preview_stl(mesh_id: str, max_faces: int = 180000) -> Path:
    """Genera y cachea un STL binario sólido ligero (<=180k caras) por vertex-clustering."""
    preview_path = MESH_CACHE_DIR / f"{mesh_id}_preview_v2.stl"
    if preview_path.is_file() and preview_path.stat().st_size > 84:
        return preview_path

    cached_path: Path | None = None
    for ext in (".3mf", ".stl", ".obj", ".amf"):
        cand = MESH_CACHE_DIR / f"{mesh_id}{ext}"
        if cand.is_file():
            cached_path = cand
            break
    if cached_path is None:
        raise FileNotFoundError(f"Modelo '{mesh_id}' no encontrado en caché.")

    raw = load_raw_mesh(cached_path)
    n_faces = len(raw.faces)
    if n_faces > max_faces:
        verts = np.asarray(raw.vertices, dtype=np.float64)
        faces = np.asarray(raw.faces, dtype=np.int64)
        b_min = verts.min(axis=0)
        span = float(np.max(verts.max(axis=0) - b_min)) or 1.0
        # Resolución adaptativa (~220 celdas en el eje mayor -> ~140k-200k caras sólidas)
        cell = span / 220.0
        q = np.floor((verts - b_min) / cell).astype(np.int64)
        _, inv, counts = np.unique(q, axis=0, return_inverse=True, return_counts=True)
        n_cells = len(counts)
        new_verts = np.column_stack(
            [
                np.bincount(inv, weights=verts[:, 0], minlength=n_cells) / counts,
                np.bincount(inv, weights=verts[:, 1], minlength=n_cells) / counts,
                np.bincount(inv, weights=verts[:, 2], minlength=n_cells) / counts,
            ]
        )
        new_faces = inv[faces]
        valid = (
            (new_faces[:, 0] != new_faces[:, 1])
            & (new_faces[:, 1] != new_faces[:, 2])
            & (new_faces[:, 0] != new_faces[:, 2])
        )
        new_faces = new_faces[valid]
        if len(new_faces) > 0:
            sorted_f = np.sort(new_faces, axis=1)
            _, uniq_idx = np.unique(sorted_f, axis=0, return_index=True)
            new_faces = new_faces[uniq_idx]
        preview_mesh = trimesh.Trimesh(vertices=new_verts, faces=new_faces, process=False)
    else:
        preview_mesh = raw

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    preview_mesh.export(str(preview_path), file_type="stl")
    return preview_path


def get_or_build_preview_3mf(mesh_id: str, max_faces: int = 240_000) -> Path:
    """Genera y cachea un `.3mf` ligero (<=240k caras) preservando `paint_color` y paleta para el visor 3D."""
    if not mesh_id.isalnum():
        raise FileNotFoundError(f"mesh_id inválido: '{mesh_id}'.")
    preview_path = MESH_CACHE_DIR / f"{mesh_id}_preview_v1.3mf"
    if preview_path.is_file() and preview_path.stat().st_size > 256:
        return preview_path

    cached_3mf = MESH_CACHE_DIR / f"{mesh_id}.3mf"
    if not cached_3mf.is_file():
        raise FileNotFoundError(f"Archivo .3mf '{mesh_id}' no encontrado en caché.")

    raw_parts, palette = _extract_raw_3mf_parts_with_paint(cached_3mf)
    if not raw_parts:
        return cached_3mf

    total_faces = sum(len(r[3]) for r in raw_parts)
    if total_faces <= max_faces and cached_3mf.stat().st_size <= 12 * 1024 * 1024:
        return cached_3mf

    extracted = extract_3mf_parts_and_meshes(cached_3mf)
    part_ext_by_idx = {
        i: max(1, min(4, int(p.extruder or 1)))
        for i, (p, _) in enumerate(extracted)
    }

    decimated_parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    decimated_paint: dict[str, list[str | None]] = {}

    for idx, (pid_str, pname, verts, tri_rows) in enumerate(raw_parts):
        if len(tri_rows) == 0 or len(verts) == 0:
            continue
        faces = np.array([(r[0], r[1], r[2]) for r in tri_rows], dtype=np.int64)
        paints = [r[3] for r in tri_rows]
        part_budget = max(20_000, int(max_faces * len(faces) / max(1, total_faces)))

        if len(faces) > part_budget:
            v_arr = np.asarray(verts, dtype=np.float64)
            b_min = v_arr.min(axis=0)
            span = float(np.max(v_arr.max(axis=0) - b_min)) or 1.0
            grid_res = max(160, min(260, int((part_budget ** 0.5) * 0.52)))
            cell = span / float(grid_res)
            q = np.floor((v_arr - b_min) / cell).astype(np.int64)
            _, inv, counts = np.unique(q, axis=0, return_inverse=True, return_counts=True)
            n_cells = len(counts)
            new_verts = np.column_stack(
                [
                    np.bincount(inv, weights=v_arr[:, 0], minlength=n_cells) / counts,
                    np.bincount(inv, weights=v_arr[:, 1], minlength=n_cells) / counts,
                    np.bincount(inv, weights=v_arr[:, 2], minlength=n_cells) / counts,
                ]
            )
            new_faces = inv[faces]
            valid = (
                (new_faces[:, 0] != new_faces[:, 1])
                & (new_faces[:, 1] != new_faces[:, 2])
                & (new_faces[:, 0] != new_faces[:, 2])
            )
            valid_indices = np.flatnonzero(valid)
            new_faces = new_faces[valid]
            if len(new_faces) > 0:
                sorted_f = np.sort(new_faces, axis=1)
                _, uniq_idx = np.unique(sorted_f, axis=0, return_index=True)
                new_faces = new_faces[uniq_idx]
                kept_orig_indices = valid_indices[uniq_idx]
            else:
                kept_orig_indices = np.empty(0, dtype=np.int64)
            p_mesh = trimesh.Trimesh(vertices=new_verts, faces=new_faces, process=False)
            p_paint = [paints[int(i)] for i in kept_orig_indices]
        else:
            p_mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
            p_paint = paints

        if len(p_mesh.faces) == 0:
            continue
        p_id = f"prev_{idx + 1}"
        decimated_parts.append(
            (
                MultimaterialPartInfo(
                    part_id=p_id,
                    name=pname or f"Pieza_{idx + 1}",
                    extruder=part_ext_by_idx.get(idx, 1),
                    triangle_count=int(len(p_mesh.faces)),
                ),
                p_mesh,
            )
        )
        if any(p_paint):
            decimated_paint[p_id] = p_paint

    if not decimated_parts:
        return cached_3mf

    return _write_parts_to_3mf(decimated_parts, decimated_paint, palette, preview_path)


def _resolve_scale_vec(
    scale_percent: float = 100.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
) -> tuple[float, float, float]:
    sx = (scale_x if scale_x is not None else scale_percent) / 100.0
    sy = (scale_y if scale_y is not None else scale_percent) / 100.0
    sz = (scale_z if scale_z is not None else scale_percent) / 100.0
    return max(0.001, sx), max(0.001, sy), max(0.001, sz)


def apply_transform_to_mesh(
    mesh: trimesh.Trimesh,
    printer: PrinterConfig | None = None,
    scale_percent: float = 100.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
    copy: bool = False,
) -> trimesh.Trimesh:
    """Aplica escala (uniforme o XYZ), rotación Euler XYZ, centra/desplaza en plato y aplica gravedad."""
    target = mesh.copy() if copy else mesh

    sx, sy, sz = _resolve_scale_vec(scale_percent, scale_x, scale_y, scale_z)
    if abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4 or abs(sz - 1.0) > 1e-4:
        target.apply_transform(np.diag([sx, sy, sz, 1.0]))

    rot_x, rot_y, rot_z = sanitize_euler_rotation(rot_x, rot_y, rot_z)
    if abs(rot_x) >= 0.01 or abs(rot_y) >= 0.01 or abs(rot_z) >= 0.01:
        rot_mat = trimesh.transformations.euler_matrix(
            math.radians(rot_x),
            math.radians(rot_y),
            math.radians(rot_z),
            axes="sxyz",
        )
        target.apply_transform(rot_mat)

    bounds = target.bounds
    cx = float((bounds[0][0] + bounds[1][0]) / 2.0)
    cy = float((bounds[0][1] + bounds[1][1]) / 2.0)
    min_z = float(bounds[0][2])
    target_cx, target_cy = _bed_center_xy(printer)
    # Cuando drop_to_bed=False, offset_z puede ser negativo (hundir) o positivo (elevar)
    z_lift = 0.0 if drop_to_bed else float(offset_z)
    target.apply_translation(
        [target_cx + float(offset_x) - cx, target_cy + float(offset_y) - cy, -min_z + z_lift]
    )
    return target


def transform_and_export_3mf_parts(
    threemf_path: Path,
    out_dir: Path,
    printer: PrinterConfig,
    scale_percent: float = 100.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    part_extruder_map: dict[str, int] | None = None,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
    instances: list[ModelInstanceTransform] | None = None,
) -> tuple[Path, list[int]]:
    """Transforma las partes del `.3mf` solidariamente (1 o N instancias) y empaqueta un `.3mf` limpio."""
    parts = extract_3mf_parts_and_meshes(threemf_path)
    eff_instances = instances if instances else [
        ModelInstanceTransform(
            instance_id="inst_1",
            offset_x=offset_x,
            offset_y=offset_y,
            offset_z=offset_z,
            scale_percent=scale_percent,
            scale_x=scale_x,
            scale_y=scale_y,
            scale_z=scale_z,
            rot_x=rot_x,
            rot_y=rot_y,
            rot_z=rot_z,
            drop_to_bed=drop_to_bed,
        )
    ]

    override_map = part_extruder_map or {}
    filament_ids: list[int] = []
    target_cx, target_cy = _bed_center_xy(printer)

    model_chunks: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
        ' <metadata name="Application">OrcaSlicer-2.2.0</metadata>',
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        " <resources>",
    ]
    all_part_settings: list[tuple[int, str, int]] = []
    next_obj_id = 1
    comp_ids: list[int] = []

    for inst_idx, inst in enumerate(eff_instances, start=1):
        sx, sy, sz = _resolve_scale_vec(
            inst.scale_percent, inst.scale_x, inst.scale_y, inst.scale_z
        )
        has_scale = abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4 or abs(sz - 1.0) > 1e-4
        has_rot = abs(inst.rot_x) > 1e-3 or abs(inst.rot_y) > 1e-3 or abs(inst.rot_z) > 1e-3
        rot_mat = (
            trimesh.transformations.euler_matrix(
                math.radians(inst.rot_x),
                math.radians(inst.rot_y),
                math.radians(inst.rot_z),
                axes="sxyz",
            )
            if has_rot
            else None
        )

        transformed: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
        min_pts: list[np.ndarray] = []
        max_pts: list[np.ndarray] = []

        for info, sub in parts:
            m = sub.copy()
            if has_scale:
                m.apply_transform(np.diag([sx, sy, sz, 1.0]))
            if rot_mat is not None:
                m.apply_transform(rot_mat)
            b = m.bounds
            min_pts.append(b[0])
            max_pts.append(b[1])
            transformed.append((info, m))

        g_min = np.min(np.vstack(min_pts), axis=0)
        g_max = np.max(np.vstack(max_pts), axis=0)
        # offset_z puede ser negativo (hundir bajo la cama) — no clampear a 0
        z_lift = 0.0 if inst.drop_to_bed else float(inst.offset_z)
        shift = [
            target_cx + float(inst.offset_x) - float((g_min[0] + g_max[0]) / 2.0),
            target_cy + float(inst.offset_y) - float((g_min[1] + g_max[1]) / 2.0),
            -float(g_min[2]) + z_lift,
        ]

        for info, m in transformed:
            oid = next_obj_id
            next_obj_id += 1
            comp_ids.append(oid)
            m.apply_translation(shift)
            assigned = override_map.get(info.part_id, info.extruder)
            assigned_ext = max(1, min(4, int(assigned)))
            filament_ids.append(assigned_ext)

            part_label = f"{info.name}" if len(eff_instances) == 1 else f"{info.name}_{inst_idx}"
            safe_name = xml_escape(part_label, {'"': "&quot;", "'": "&apos;"})
            v_lines = [f'     <vertex x="{v[0]:.5f}" y="{v[1]:.5f}" z="{v[2]:.5f}"/>' for v in m.vertices]
            f_lines = [f'     <triangle v1="{int(f[0])}" v2="{int(f[1])}" v3="{int(f[2])}"/>' for f in m.faces]

            model_chunks.append(f'  <object id="{oid}" name="{safe_name}" type="model">')
            model_chunks.append("   <mesh>")
            model_chunks.append("    <vertices>")
            model_chunks.extend(v_lines)
            model_chunks.append("    </vertices>")
            model_chunks.append("    <triangles>")
            model_chunks.extend(f_lines)
            model_chunks.append("    </triangles>")
            model_chunks.append("   </mesh>")
            model_chunks.append("  </object>")
            all_part_settings.append((oid, safe_name, assigned_ext))

    asm_id = next_obj_id
    model_chunks.append(f'  <object id="{asm_id}" name="Assembly" type="model">')
    model_chunks.append("   <components>")
    for oid in comp_ids:
        model_chunks.append(f'    <component objectid="{oid}"/>')
    model_chunks.extend([
        "   </components>",
        "  </object>",
        " </resources>",
        " <build>",
        f'  <item objectid="{asm_id}"/>',
        " </build>",
        "</model>",
    ])

    settings_chunks: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<config>",
        f' <object id="{asm_id}">',
        '  <metadata key="name" value="Assembly"/>',
    ]
    for oid, safe_name, assigned_ext in all_part_settings:
        settings_chunks.extend([
            f'  <part id="{oid}" subtype="normal_part">',
            f'   <metadata key="name" value="{safe_name}"/>',
            f'   <metadata key="extruder" value="{assigned_ext}"/>',
            "  </part>",
        ])
    settings_chunks.extend([" </object>", "</config>"])

    out_3mf = out_dir / "assembled_multicolor.3mf"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        '<Default Extension="config" ContentType="text/xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )

    tmp_3mf = out_3mf.with_suffix(".3mf.tmp")
    with tmp_3mf.open("wb") as raw_fh:
        with zipfile.ZipFile(raw_fh, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels_xml)
            zf.writestr("3D/3dmodel.model", "\n".join(model_chunks))
            zf.writestr("Metadata/model_settings.config", "\n".join(settings_chunks))
        raw_fh.flush()
        os.fsync(raw_fh.fileno())
    os.replace(tmp_3mf, out_3mf)

    return out_3mf, filament_ids


def _decimate_mesh_preserve_paint(
    verts: np.ndarray,
    faces: np.ndarray,
    paints: list[str | None] | None,
    target_faces: int = 450_000,
) -> tuple[np.ndarray, np.ndarray, list[str | None] | None]:
    """Simplifica mallas ultra-densas (>600k caras) con QEM preservando `paint_color` por centroide."""
    if len(faces) <= max(target_faces, 600_000):
        return verts, faces, paints
    try:
        m = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        m_dec = m.simplify_quadric_decimation(face_count=target_faces)
        if not isinstance(m_dec, trimesh.Trimesh) or len(m_dec.faces) == 0:
            return verts, faces, paints
        dec_verts = np.asarray(m_dec.vertices, dtype=np.float64)
        dec_faces = np.asarray(m_dec.faces, dtype=np.int64)
        if paints and len(paints) == len(faces):
            from scipy.spatial import cKDTree

            orig_c = (verts[faces[:, 0]] + verts[faces[:, 1]] + verts[faces[:, 2]]) / 3.0
            dec_c = (dec_verts[dec_faces[:, 0]] + dec_verts[dec_faces[:, 1]] + dec_verts[dec_faces[:, 2]]) / 3.0
            _, nn_idx = cKDTree(orig_c).query(dec_c, workers=-1)
            dec_paints: list[str | None] | None = [paints[int(i)] for i in nn_idx]
        else:
            dec_paints = None
        return dec_verts, dec_faces, dec_paints
    except Exception:
        return verts, faces, paints


def prepare_painted_3mf_for_slicer(
    threemf_path: Path,
    out_dir: Path,
    printer: PrinterConfig,
    scale_percent: float = 100.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
    instances: list[ModelInstanceTransform] | None = None,
    part_extruder_map: dict[str, int] | None = None,
) -> Path:
    """Reempaqueta un `.3mf` pintado por triángulo transformado al plato, preservando o remapeando `paint_color`."""
    zone_map: dict[int, int] = {}
    if part_extruder_map:
        for key, val in part_extruder_map.items():
            if key.startswith("zone_"):
                try:
                    z_idx = int(key.split("_", 1)[1])
                    target_ext = max(0, min(3, int(val))) + 1
                    zone_map[z_idx + 1] = target_ext
                except (ValueError, TypeError):
                    pass

    extracted_raw, _pal = _extract_raw_3mf_parts_with_paint(threemf_path)
    raw_parts: list[tuple[str, np.ndarray, list[tuple[int, int, int, str | None]]]] = []
    for _pid_str, pname, verts, tri_rows in extracted_raw:
        if len(verts) == 0 or not tri_rows:
            continue
        if zone_map:
            remapped_rows: list[tuple[int, int, int, str | None]] = []
            for v1, v2, v3, pc in tri_rows:
                if pc is not None:
                    ext = decode_paint_color_extruder(pc)
                    mapped_ext = zone_map.get(ext, ext)
                    if mapped_ext != ext:
                        pc = _PAINT_DIRECT_CODE.get(mapped_ext, pc)
                remapped_rows.append((v1, v2, v3, pc))
            tri_rows = remapped_rows
        if len(tri_rows) > 1_500_000:
            orig_faces = np.array([(r[0], r[1], r[2]) for r in tri_rows], dtype=np.int64)
            orig_paints = [r[3] for r in tri_rows]
            verts, dec_faces, dec_paints = _decimate_mesh_preserve_paint(verts, orig_faces, orig_paints, 900_000)
            p_arr = dec_paints or [None] * len(dec_faces)
            tri_rows = [(int(f[0]), int(f[1]), int(f[2]), p_arr[i]) for i, f in enumerate(dec_faces)]
        raw_parts.append((pname or f"Object_{len(raw_parts) + 1}", verts, tri_rows))

    if not raw_parts:
        raise ValueError("No se encontraron mallas pintadas válidas en el archivo .3mf.")

    eff_instances = instances if instances else [
        ModelInstanceTransform(
            instance_id="inst_1",
            offset_x=offset_x,
            offset_y=offset_y,
            offset_z=offset_z,
            scale_percent=scale_percent,
            scale_x=scale_x,
            scale_y=scale_y,
            scale_z=scale_z,
            rot_x=rot_x,
            rot_y=rot_y,
            rot_z=rot_z,
            drop_to_bed=drop_to_bed,
        )
    ]

    target_cx, target_cy = _bed_center_xy(printer)
    model_chunks: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">',
        ' <metadata name="Application">OrcaSlicer-2.2.0</metadata>',
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        ' <metadata name="BambuStudio:MmPaintingVersion">1</metadata>',
        " <resources>",
    ]
    next_oid = 1
    build_ids: list[int] = []
    settings_chunks: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<config>",
    ]

    for inst_idx, inst in enumerate(eff_instances, start=1):
        sx, sy, sz = _resolve_scale_vec(
            inst.scale_percent, inst.scale_x, inst.scale_y, inst.scale_z
        )
        has_rot = abs(inst.rot_x) > 1e-3 or abs(inst.rot_y) > 1e-3 or abs(inst.rot_z) > 1e-3
        rot_mat3 = (
            trimesh.transformations.euler_matrix(
                math.radians(inst.rot_x),
                math.radians(inst.rot_y),
                math.radians(inst.rot_z),
                axes="sxyz",
            )[:3, :3]
            if has_rot
            else np.eye(3, dtype=np.float64)
        )

        transformed_parts: list[tuple[str, np.ndarray, list[tuple[int, int, int, str | None]]]] = []
        min_pts: list[np.ndarray] = []
        max_pts: list[np.ndarray] = []
        scale_vec = np.array([sx, sy, sz], dtype=np.float64)

        for pname, verts, tri_rows in raw_parts:
            v_tx = (verts * scale_vec) @ rot_mat3.T
            min_pts.append(v_tx.min(axis=0))
            max_pts.append(v_tx.max(axis=0))
            transformed_parts.append((pname, v_tx, tri_rows))

        g_min = np.min(np.vstack(min_pts), axis=0)
        g_max = np.max(np.vstack(max_pts), axis=0)
        # offset_z puede ser negativo (hundir bajo la cama) — no clampear a 0
        z_lift = 0.0 if inst.drop_to_bed else float(inst.offset_z)
        shift = np.array(
            [
                target_cx + float(inst.offset_x) - float((g_min[0] + g_max[0]) / 2.0),
                target_cy + float(inst.offset_y) - float((g_min[1] + g_max[1]) / 2.0),
                -float(g_min[2]) + z_lift,
            ],
            dtype=np.float64,
        )

        inst_parts: list[tuple[int, str]] = []
        for pname, v_tx, tri_rows in transformed_parts:
            oid = next_oid
            next_oid += 1
            v_final = v_tx + shift
            part_label = pname if len(eff_instances) == 1 else f"{pname}_{inst_idx}"
            safe_name = xml_escape(part_label, {'"': "&quot;", "'": "&apos;"})
            inst_parts.append((oid, safe_name))

            v_lines = [
                f'     <vertex x="{vx:.5f}" y="{vy:.5f}" z="{vz:.5f}"/>'
                for vx, vy, vz in v_final
            ]
            f_lines = [
                (
                    f'     <triangle v1="{v1}" v2="{v2}" v3="{v3}" paint_color="{pc}"/>'
                    if pc
                    else f'     <triangle v1="{v1}" v2="{v2}" v3="{v3}"/>'
                )
                for v1, v2, v3, pc in tri_rows
            ]

            model_chunks.append(f'  <object id="{oid}" name="{safe_name}" type="model">')
            model_chunks.append("   <mesh>")
            model_chunks.append("    <vertices>")
            model_chunks.extend(v_lines)
            model_chunks.append("    </vertices>")
            model_chunks.append("    <triangles>")
            model_chunks.extend(f_lines)
            model_chunks.append("    </triangles>")
            model_chunks.append("   </mesh>")
            model_chunks.append("  </object>")

        if len(inst_parts) > 1:
            asm_oid = next_oid
            next_oid += 1
            build_ids.append(asm_oid)
            model_chunks.append(f'  <object id="{asm_oid}" name="Assembly_{inst_idx}" type="model">')
            model_chunks.append("   <components>")
            for p_oid, _ in inst_parts:
                model_chunks.append(
                    f'    <component objectid="{p_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>'
                )
            model_chunks.append("   </components>")
            model_chunks.append("  </object>")
            settings_chunks.extend([
                f' <object id="{asm_oid}">',
                f'  <metadata key="name" value="Assembly_{inst_idx}"/>',
            ])
            for p_oid, safe_name in inst_parts:
                settings_chunks.extend([
                    f'  <part id="{p_oid}" subtype="normal_part">',
                    f'   <metadata key="name" value="{safe_name}"/>',
                    '   <metadata key="extruder" value="1"/>',
                    "  </part>",
                ])
            settings_chunks.append(" </object>")
        elif inst_parts:
            oid, safe_name = inst_parts[0]
            build_ids.append(oid)
            settings_chunks.extend([
                f' <object id="{oid}">',
                f'  <metadata key="name" value="{safe_name}"/>',
                f'  <part id="{oid}" subtype="normal_part">',
                f'   <metadata key="name" value="{safe_name}"/>',
                '   <metadata key="extruder" value="1"/>',
                "  </part>",
                " </object>",
            ])

    model_chunks.append(" </resources>")
    model_chunks.append(" <build>")
    for oid in build_ids:
        model_chunks.append(f'  <item objectid="{oid}"/>')
    model_chunks.extend([" </build>", "</model>"])
    settings_chunks.append("</config>")

    out_3mf = out_dir / "painted_multicolor.3mf"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        '<Default Extension="config" ContentType="text/xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )

    tmp_3mf = out_3mf.with_suffix(".3mf.tmp")
    with tmp_3mf.open("wb") as raw_fh:
        with zipfile.ZipFile(raw_fh, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels_xml)
            zf.writestr("3D/3dmodel.model", "\n".join(model_chunks))
            zf.writestr("Metadata/model_settings.config", "\n".join(settings_chunks))
        raw_fh.flush()
        os.fsync(raw_fh.fileno())
    os.replace(tmp_3mf, out_3mf)

    return out_3mf


def load_and_transform_mesh(
    model_path: Path,
    printer: PrinterConfig | None = None,
    scale_percent: float = 100.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
    instances: list[ModelInstanceTransform] | None = None,
) -> trimesh.Trimesh:
    """Carga `.stl`/`.3mf` y ensambla 1 o N instancias transformadas sobre el plato."""
    raw = load_raw_mesh(model_path)
    if instances and len(instances) > 0:
        parts = [
            apply_transform_to_mesh(
                raw,
                printer=printer,
                scale_percent=inst.scale_percent,
                rot_x=inst.rot_x,
                rot_y=inst.rot_y,
                rot_z=inst.rot_z,
                scale_x=inst.scale_x,
                scale_y=inst.scale_y,
                scale_z=inst.scale_z,
                offset_x=inst.offset_x,
                offset_y=inst.offset_y,
                offset_z=inst.offset_z,
                drop_to_bed=inst.drop_to_bed,
                copy=True,
            )
            for inst in instances
        ]
        return parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)

    return apply_transform_to_mesh(
        raw,
        printer=printer,
        scale_percent=scale_percent,
        rot_x=rot_x,
        rot_y=rot_y,
        rot_z=rot_z,
        scale_x=scale_x,
        scale_y=scale_y,
        scale_z=scale_z,
        offset_x=offset_x,
        offset_y=offset_y,
        offset_z=offset_z,
        drop_to_bed=drop_to_bed,
        copy=False,
    )


def is_local_offset_inside_bed(printer: PrinterConfig, lx: float, ly: float) -> bool:
    """Indica si el centro local `(lx, ly)` respecto a la placa está dentro del área física de la cama."""
    if printer.kinematics == "delta" and printer.diameter_mm is not None:
        max_radius = float(printer.diameter_mm) / 2.0
        return math.hypot(float(lx), float(ly)) <= max_radius + 0.5
    if printer.bed_mm is not None:
        bed_x, bed_y, _ = printer.bed_mm
        return abs(float(lx)) <= (float(bed_x) / 2.0) + 0.5 and abs(float(ly)) <= (float(bed_y) / 2.0) + 0.5
    return True


def analyze_mesh_object(
    mesh: trimesh.Trimesh,
    printer: PrinterConfig,
    mesh_id: str,
    scale_percent: float = 100.0,
    file_format: str = "stl",
    multimaterial_parts: list[MultimaterialPartInfo] | None = None,
    detected_extruder_count: int = 1,
    is_multicolor: bool = False,
    extruder_triangle_percentages: dict[str, float] | None = None,
    detected_filament_colors: list[str] | None = None,
    detected_colors: list[DetectedColorInfo] | None = None,
    scene_objects: list[SceneObjectInfo] | None = None,
    plates: list[PlateItem] | None = None,
) -> MeshAnalysisResponse:
    """Evalúa dimensiones, encaje en cama, auto-escala 95%, área base y voladizos > 50°."""
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return MeshAnalysisResponse(
            mesh_id=mesh_id,
            file_format="3mf" if file_format == "3mf" else "stl",
            fits_in_volume=True,
            dimensions_mm=DimensionsMM(x=0.0, y=0.0, z=0.0),
            triangle_count=0,
            is_watertight=True,
            overhang_ratio=0.0,
            suggests_supports=False,
            base_contact_area_mm2=0.0,
            suggests_raft=False,
            recommended_scale_percent=round(scale_percent, 1),
            multimaterial_parts=multimaterial_parts or [],
            detected_extruder_count=detected_extruder_count,
            is_multicolor=is_multicolor,
            extruder_triangle_percentages=extruder_triangle_percentages or {},
            detected_filament_colors=detected_filament_colors or [],
            plates=plates or [],
            detected_colors=detected_colors or [],
            scene_objects=scene_objects or [],
            warnings=["La placa seleccionada no tiene objetos dentro de la cama."],
        )

    extents = mesh.extents
    dim_x = round(float(extents[0]), 2)
    dim_y = round(float(extents[1]), 2)
    dim_z = round(float(extents[2]), 2)
    dimensions = DimensionsMM(x=dim_x, y=dim_y, z=dim_z)

    warnings: list[str] = []
    fits = True
    recommended_scale_percent = round(scale_percent, 1)

    if not mesh.is_watertight:
        warnings.append("Malla non-manifold (el laminador la reparará automáticamente).")

    # Validación de envolvente física por cinemática respecto al plato real
    b_min, b_max = mesh.bounds
    max_z_pos = float(b_max[2])
    min_z_pos = float(b_min[2])

    if printer.kinematics == "delta" and printer.diameter_mm is not None:
        max_radius = printer.diameter_mm / 2.0
        verts_xy = mesh.vertices[:, :2]
        model_radius = float(np.linalg.norm(verts_xy, axis=1).max())
        xy_center = (verts_xy.min(axis=0) + verts_xy.max(axis=0)) / 2.0
        centered_radius = float(np.linalg.norm(verts_xy - xy_center, axis=1).max())

        fit_ratio_r = (max_radius * 0.95) / max(centered_radius, 1e-6)
        fit_ratio_z = (printer.height_mm * 0.95) / max(dim_z, 1e-6)
        fit_ratio = min(fit_ratio_r, fit_ratio_z)
        recommended_scale_percent = max(1.0, round(scale_percent * fit_ratio, 1))

        if model_radius > max_radius + 0.05:
            fits = False
            warnings.append(
                f"Radio XY ({model_radius:.1f} mm) excede la cama de {printer.display_name} ({max_radius:.1f} mm)."
            )
        if max_z_pos > printer.height_mm + 0.05:
            fits = False
            warnings.append(
                f"Altura Z ({max_z_pos:.1f} mm) supera el máximo de {printer.display_name} ({printer.height_mm:.0f} mm)."
            )
        elif (
            printer.usable_edge_z_mm
            and max_z_pos > printer.usable_edge_z_mm
            and model_radius > max_radius * 0.65
        ):
            warnings.append(
                f"Advertencia Delta: Z={max_z_pos:.1f} mm con radio={model_radius:.1f} mm cerca del límite útil ({printer.usable_edge_z_mm:.0f} mm)."
            )
    elif printer.bed_mm is not None:
        bed_x, bed_y, bed_z = printer.bed_mm
        fit_ratio = min(
            (bed_x * 0.95) / max(dim_x, 1e-6),
            (bed_y * 0.95) / max(dim_y, 1e-6),
            (bed_z * 0.95) / max(dim_z, 1e-6),
        )
        recommended_scale_percent = max(1.0, round(scale_percent * fit_ratio, 1))

        if dim_x > bed_x + 0.05 or dim_y > bed_y + 0.05 or dim_z > bed_z + 0.05:
            fits = False
            warnings.append(
                f"Dimensiones ({dim_x:.1f}×{dim_y:.1f}×{dim_z:.1f} mm) exceden {printer.display_name} ({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm)."
            )
        elif (
            b_min[0] < -0.05
            or b_max[0] > bed_x + 0.05
            or b_min[1] < -0.05
            or b_max[1] > bed_y + 0.05
            or max_z_pos > bed_z + 0.05
        ):
            fits = False
            warnings.append(
                f"Posición/instancias fuera del volumen de {printer.display_name} ({bed_x:.0f}×{bed_y:.0f}×{bed_z:.0f} mm)."
            )
        elif min_z_pos < -0.05:
            # Modelo intencionalmente hundido bajo la cama (Z=0 OFF).
            # La parte bajo Z=0 se recortará al laminar — no bloquear fits_in_volume.
            warnings.append(
                f"Modelo hundido {abs(min_z_pos):.1f} mm bajo la cama (Z=0 OFF). "
                f"Solo se laminará la geometría sobre Z=0 ({max_z_pos:.1f} mm de alto)."
            )

    # Detección de voladizos críticos (> 50°) y área de apoyo en la base Z=0
    min_z = float(mesh.bounds[0][2])
    face_centers_z = mesh.triangles_center[:, 2]
    normals_z = mesh.face_normals[:, 2]
    areas = mesh.area_faces
    total_area = float(areas.sum()) or 1.0

    critical_mask = (normals_z < -CRITICAL_OVERHANG_COS) & (face_centers_z > min_z + 0.25)
    overhang_area = float(areas[critical_mask].sum())
    overhang_ratio = round(overhang_area / total_area, 4)
    suggests_supports = overhang_ratio > 0.015

    base_faces_mask = (normals_z < -0.75) & (face_centers_z <= min_z + 0.6)
    flat_contact_area = float(areas[base_faces_mask].sum())
    if flat_contact_area < 20.0:
        low_verts = mesh.vertices[mesh.vertices[:, 2] <= min_z + 0.8, :2]
        if len(low_verts) >= 3:
            span = low_verts.max(axis=0) - low_verts.min(axis=0)
            flat_contact_area = max(flat_contact_area, float(span[0] * span[1]) * 0.25)
    base_contact_area_mm2 = round(flat_contact_area, 2)

    slenderness = dim_z / max(math.sqrt(base_contact_area_mm2), 1.0)
    suggests_raft = (dim_z > 45.0 and base_contact_area_mm2 < 320.0) or (
        dim_z > 70.0 and slenderness > 4.5
    )

    if suggests_supports:
        warnings.append(
            f"Voladizos > 50° ({overhang_ratio * 100:.1f}% del área); se sugiere activar soportes."
        )
    if suggests_raft:
        warnings.append(
            f"Base de contacto reducida ({base_contact_area_mm2:.0f} mm² para Z={dim_z:.1f} mm); se recomienda Balsa (Raft) o Brim."
        )

    fmt_literal = "3mf" if file_format == "3mf" else "stl"
    return MeshAnalysisResponse(
        mesh_id=mesh_id,
        file_format=fmt_literal,
        fits_in_volume=fits,
        dimensions_mm=dimensions,
        triangle_count=int(len(mesh.faces)),
        is_watertight=bool(mesh.is_watertight),
        overhang_ratio=overhang_ratio,
        suggests_supports=suggests_supports,
        base_contact_area_mm2=base_contact_area_mm2,
        suggests_raft=suggests_raft,
        recommended_scale_percent=recommended_scale_percent,
        multimaterial_parts=multimaterial_parts or [],
        detected_extruder_count=detected_extruder_count,
        is_multicolor=is_multicolor,
        extruder_triangle_percentages=extruder_triangle_percentages or {},
        detected_filament_colors=detected_filament_colors or [],
        detected_colors=detected_colors or [],
        scene_objects=scene_objects or [],
        plates=plates or [],
        warnings=warnings,
    )


def _compute_plate_grid_offsets(count: int, printer: PrinterConfig | None) -> list[list[float]]:
    """Calcula centros XY en cuadrícula estilo OrcaSlicer (`PartPlateList::compute_shape_position`)."""
    if count <= 1:
        return [[0.0, 0.0]]
    bed_w = (
        float(printer.diameter_mm or 260.0)
        if printer is not None and printer.kinematics == "delta"
        else float(printer.bed_mm[0] if printer is not None and printer.bed_mm else 256.0)
    )
    bed_d = (
        float(printer.diameter_mm or 260.0)
        if printer is not None and printer.kinematics == "delta"
        else float(printer.bed_mm[1] if printer is not None and printer.bed_mm else 256.0)
    )
    stride_x = bed_w * 1.25
    stride_y = bed_d * 1.25
    cols = max(2, math.ceil(math.sqrt(count)))
    offsets: list[list[float]] = []
    for idx in range(count):
        row = idx // cols
        col = idx % cols
        offsets.append([round(col * stride_x, 2), round(-row * stride_y, 2)])
    return offsets


def _parse_3mf_plates_metadata(
    threemf_path: Path,
    printer: PrinterConfig | None,
    scene_objects_list: list[SceneObjectInfo],
) -> list[PlateItem]:
    """Lee `<plate>` de `Metadata/model_settings.config` y `Metadata/plate_*.json` en `.3mf`."""
    default_plates = [
        PlateItem(id="plate_1", index=1, name="Placa 01", center_offset=[0.0, 0.0], locked=False)
    ]
    try:
        with zipfile.ZipFile(threemf_path, "r") as zf:
            names_lower = {n.lower(): n for n in zf.namelist()}
            plate_defs: list[dict[str, Any]] = []
            obj_to_plate_idx: dict[str, int] = {}

            # 1) Metadata/model_settings.config (<plate> + <model_instance>)
            if "metadata/model_settings.config" in names_lower:
                try:
                    ms_root = ET.fromstring(zf.read(names_lower["metadata/model_settings.config"]))
                    for plate_el in ms_root.findall("plate"):
                        p_idx = len(plate_defs) + 1
                        p_name = ""
                        p_locked = False
                        for md in plate_el.findall("metadata"):
                            k = (md.attrib.get("key") or "").strip()
                            v = (md.attrib.get("value") or "").strip()
                            if k == "plater_id" and v.isdigit():
                                p_idx = max(1, int(v))
                            elif k == "plater_name" and v:
                                p_name = v
                            elif k == "locked":
                                p_locked = v.lower() in ("1", "true", "yes")
                        for mi in plate_el.findall("model_instance"):
                            oid = ""
                            for md in mi.findall("metadata"):
                                if (md.attrib.get("key") or "").strip() == "object_id":
                                    oid = (md.attrib.get("value") or "").strip()
                            if oid and oid not in obj_to_plate_idx:
                                obj_to_plate_idx[oid] = p_idx
                        plate_defs.append(
                            {
                                "index": p_idx,
                                "name": p_name or f"Placa {p_idx:02d}",
                                "locked": p_locked,
                            }
                        )
                except Exception:
                    pass

            # 2) Metadata/plate_*.json (OrcaSlicer / Bambu Studio / Flashforge)
            for low_name, orig_name in sorted(names_lower.items()):
                if low_name.startswith("metadata/plate_") and low_name.endswith(".json"):
                    try:
                        p_json = json.loads(zf.read(orig_name).decode("utf-8", errors="ignore"))
                        if not isinstance(p_json, dict):
                            continue
                        raw_idx = p_json.get("plate_id") or p_json.get("index")
                        if isinstance(raw_idx, int) and raw_idx >= 1:
                            if not any(d["index"] == raw_idx for d in plate_defs):
                                plate_defs.append(
                                    {
                                        "index": raw_idx,
                                        "name": str(p_json.get("name") or f"Placa {raw_idx:02d}"),
                                        "locked": bool(p_json.get("locked", False)),
                                    }
                                )
                    except Exception:
                        continue

            if len(plate_defs) <= 1:
                return default_plates

            plate_defs.sort(key=lambda d: int(d["index"]))
            offsets = _compute_plate_grid_offsets(len(plate_defs), printer)
            plates: list[PlateItem] = []
            idx_to_plate: dict[int, PlateItem] = {}
            for i, d in enumerate(plate_defs):
                p_idx = int(d["index"])
                item = PlateItem(
                    id=f"plate_{p_idx}",
                    index=p_idx,
                    name=str(d["name"]),
                    center_offset=offsets[i],
                    locked=bool(d["locked"]),
                )
                plates.append(item)
                idx_to_plate[p_idx] = item

            # Asignar scene_objects a su placa correspondiente y normalizar su posición al centro de la placa
            if scene_objects_list:
                obj_plate_pairs: list[tuple[SceneObjectInfo, PlateItem]] = []
                for idx_obj, sc_info in enumerate(scene_objects_list):
                    assigned_pidx = obj_to_plate_idx.get(sc_info.object_id)
                    if assigned_pidx is None and sc_info.object_id.startswith("obj_"):
                        assigned_pidx = obj_to_plate_idx.get(sc_info.object_id[4:])
                    if assigned_pidx is None:
                        assigned_pidx = plate_defs[idx_obj % len(plate_defs)]["index"]
                    target_plate = idx_to_plate.get(assigned_pidx) or plates[0]
                    sc_info.plate_id = target_plate.id
                    obj_plate_pairs.append((sc_info, target_plate))

                # Centrar cada placa por el centroide XY de sus propios objetos (evita arrastre entre placas)
                by_plate_xy: dict[str, list[tuple[float, float]]] = {}
                for sc_info, t_pl in obj_plate_pairs:
                    px = float(sc_info.position[0]) if len(sc_info.position) >= 1 else 0.0
                    py = float(sc_info.position[1]) if len(sc_info.position) >= 2 else 0.0
                    by_plate_xy.setdefault(t_pl.id, []).append((px, py))
                plate_centroids = {
                    pid_k: (
                        sum(x for x, _ in pts) / len(pts),
                        sum(y for _, y in pts) / len(pts),
                    )
                    for pid_k, pts in by_plate_xy.items()
                }
                for sc_info, target_plate in obj_plate_pairs:
                    px = float(sc_info.position[0]) if len(sc_info.position) >= 1 else 0.0
                    py = float(sc_info.position[1]) if len(sc_info.position) >= 2 else 0.0
                    pz = float(sc_info.position[2]) if len(sc_info.position) >= 3 else 0.0
                    pcx, pcy = plate_centroids.get(target_plate.id, (0.0, 0.0))
                    sc_info.position = [
                        round((px - pcx) + target_plate.center_offset[0], 2),
                        round((py - pcy) + target_plate.center_offset[1], 2),
                        round(pz, 2),
                    ]
            return plates
    except Exception:
        return default_plates


def _extract_3mf_color_verts_cached(threemf_path: Path) -> dict[int, np.ndarray]:
    """Extrae y cachea por `cache_key` los vértices únicos en coordenadas mundo por cada zona de color."""
    cache_key = _threemf_cache_key(threemf_path)
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            cached = _THREEMF_COLOR_VERTS_CACHE.get(cache_key)
            if cached is not None:
                _THREEMF_COLOR_VERTS_CACHE.move_to_end(cache_key)
                return cached

    color_chunks: dict[int, list[np.ndarray]] = {}

    with zipfile.ZipFile(threemf_path, "r") as zf:
        names = zf.namelist()
        total_model_xml = sum(
            inf.file_size for inf in zf.infolist() if inf.filename.lower().endswith(".model")
        )
        if total_model_xml > _HEAVY_3MF_XML_BYTES:
            sdata = _parse_3mf_streaming_cached(threemf_path)
            s_objs: dict[tuple[str, str], dict[str, object]] = sdata["objects_by_key"]  # type: ignore[assignment]
            s_root_mp: str | None = sdata.get("root_model_path")  # type: ignore[assignment]
            s_build: list[tuple[str, np.ndarray]] = sdata.get("build_items", [])  # type: ignore[assignment]

            def _walk_stream_z(mp: str, oid: str, cur_mat: np.ndarray) -> None:
                o = s_objs.get((mp, oid))
                if o is None:
                    return
                v_arr: np.ndarray | None = o.get("verts")  # type: ignore[assignment]
                t_arr: np.ndarray | None = o.get("tris")  # type: ignore[assignment]
                p_list: list[str | None] | None = o.get("paint_colors")  # type: ignore[assignment]
                if v_arr is not None and t_arr is not None and len(v_arr) > 0 and len(t_arr) > 0:
                    verts_tx = v_arr if np.allclose(cur_mat, np.eye(4)) else (v_arr @ cur_mat[:3, :3].T + cur_mat[:3, 3])
                    if p_list is not None:
                        tri_by_c: dict[int, list[int]] = {}
                        for t_idx, pc in enumerate(p_list):
                            c_idx = (decode_paint_color_extruder(pc) - 1) if pc is not None else 0
                            tri_by_c.setdefault(c_idx, []).append(t_idx)
                        for c_idx, t_indices in tri_by_c.items():
                            v_idx = np.unique(t_arr[t_indices].ravel())
                            color_chunks.setdefault(c_idx, []).append(verts_tx[v_idx])
                    else:
                        color_chunks.setdefault(0, []).append(verts_tx)
                for next_mp, cid, cmat in o.get("components", []):  # type: ignore[attr-defined]
                    _walk_stream_z(next_mp, cid, cur_mat @ cmat)

            if s_root_mp and s_build:
                for b_oid, b_mat in s_build:
                    _walk_stream_z(s_root_mp, b_oid, b_mat)
            else:
                for (mp_k, oid_k) in s_objs:
                    if s_objs[(mp_k, oid_k)].get("tris") is not None:
                        _walk_stream_z(mp_k, oid_k, np.eye(4, dtype=np.float64))

            res_stream = {
                c_idx: np.vstack(chunks) if len(chunks) > 1 else chunks[0]
                for c_idx, chunks in color_chunks.items()
                if chunks
            }
            if cache_key is not None:
                with _THREEMF_CACHE_LOCK:
                    _THREEMF_COLOR_VERTS_CACHE[cache_key] = res_stream
                    _THREEMF_COLOR_VERTS_CACHE.move_to_end(cache_key)
                    while len(_THREEMF_COLOR_VERTS_CACHE) > _THREEMF_CACHE_MAX:
                        _THREEMF_COLOR_VERTS_CACHE.popitem(last=False)
            return res_stream

        objects_by_key: dict[tuple[str, str], ET.Element] = {}
        root_model_path: str | None = None
        root_tree: ET.Element | None = None

        for mf in [n for n in names if n.lower().endswith(".model")]:
            norm_mf = _norm_zip_path(mf)
            el_root = ET.fromstring(zf.read(mf))
            if norm_mf.lower() == "3d/3dmodel.model" or root_model_path is None:
                root_model_path = norm_mf
                root_tree = el_root
            for res_el in el_root:
                if _strip_ns(res_el.tag) != "resources":
                    continue
                for child in res_el:
                    if _strip_ns(child.tag) == "object" and child.attrib.get("id"):
                        objects_by_key[(norm_mf, child.attrib["id"])] = child

        if root_tree is None or root_model_path is None:
            return {}

        def walk_z(model_path: str, obj_id: str, cur_mat: np.ndarray) -> None:
            obj_el = objects_by_key.get((model_path, obj_id))
            if obj_el is None:
                return
            for ch in obj_el:
                tn = _strip_ns(ch.tag)
                if tn == "mesh":
                    verts_raw: list[list[float]] = []
                    tris_el: ET.Element | None = None
                    for sub in ch:
                        stn = _strip_ns(sub.tag)
                        if stn == "vertices":
                            for v in sub:
                                verts_raw.append(
                                    [
                                        float(v.attrib.get("x", 0.0)),
                                        float(v.attrib.get("y", 0.0)),
                                        float(v.attrib.get("z", 0.0)),
                                    ]
                                )
                        elif stn == "triangles":
                            tris_el = sub
                    if not verts_raw or tris_el is None:
                        continue
                    v_arr = np.asarray(verts_raw, dtype=np.float64)
                    ones = np.ones((len(v_arr), 1), dtype=np.float64)
                    v_world = (np.hstack([v_arr, ones]) @ cur_mat.T)[:, :3]
                    v_idx_by_color: dict[int, list[int]] = {}
                    for tri in tris_el:
                        v1 = int(tri.attrib["v1"])
                        v2 = int(tri.attrib["v2"])
                        v3 = int(tri.attrib["v3"])
                        pc = tri.attrib.get("paint_color")
                        if pc is not None:
                            c_idx = decode_paint_color_extruder(pc) - 1
                        elif "pid" in tri.attrib and "p1" in tri.attrib:
                            try:
                                c_idx = int(tri.attrib["p1"])
                            except ValueError:
                                c_idx = 0
                        else:
                            c_idx = 0
                        lst = v_idx_by_color.get(c_idx)
                        if lst is None:
                            v_idx_by_color[c_idx] = [v1, v2, v3]
                        else:
                            lst.extend((v1, v2, v3))
                    for c_idx, idxs in v_idx_by_color.items():
                        uniq = np.unique(np.asarray(idxs, dtype=np.int64))
                        color_chunks.setdefault(c_idx, []).append(v_world[uniq])
                elif tn == "components":
                    for comp in ch:
                        c_id = comp.attrib.get("objectid")
                        if not c_id:
                            continue
                        comp_mat = cur_mat @ _parse_3mf_transform(comp.attrib.get("transform"))
                        p_attr = next(
                            (v for k, v in comp.attrib.items() if k == "path" or k.endswith("}path")),
                            None,
                        )
                        next_mp = _norm_zip_path(p_attr) if p_attr else model_path
                        walk_z(next_mp, c_id, comp_mat)

        for child in root_tree:
            if _strip_ns(child.tag) == "build":
                for item in child:
                    if _strip_ns(item.tag) == "item" and item.attrib.get("objectid"):
                        item_mat = _parse_3mf_transform(item.attrib.get("transform"))
                        walk_z(root_model_path, item.attrib["objectid"], item_mat)

    merged: dict[int, np.ndarray] = {
        c_idx: (chunks[0] if len(chunks) == 1 else np.vstack(chunks))
        for c_idx, chunks in color_chunks.items()
        if chunks
    }
    if cache_key is not None:
        with _THREEMF_CACHE_LOCK:
            _THREEMF_COLOR_VERTS_CACHE[cache_key] = merged
            _THREEMF_COLOR_VERTS_CACHE.move_to_end(cache_key)
            while len(_THREEMF_COLOR_VERTS_CACHE) > _THREEMF_CACHE_MAX:
                _THREEMF_COLOR_VERTS_CACHE.popitem(last=False)
    return merged


def _compute_3mf_color_z_ranges(
    threemf_path: Path,
    rot_mat: np.ndarray,
    s_vec: np.ndarray,
) -> dict[int, tuple[float, float]]:
    """Calcula `(z_min_mm, z_max_mm)` relativo a la cama por cada zona de color `0..N-1` en `.3mf`."""
    color_verts = _extract_3mf_color_verts_cached(threemf_path)
    if not color_verts:
        return {}

    z_proj = rot_mat[2, :] * s_vec
    z_bounds: dict[int, tuple[float, float]] = {}
    global_z_min = float("inf")
    for c_idx, pts in color_verts.items():
        if len(pts) == 0:
            continue
        z_vals = pts @ z_proj
        z0 = float(z_vals.min())
        z1 = float(z_vals.max())
        z_bounds[c_idx] = (z0, z1)
        if z0 < global_z_min:
            global_z_min = z0

    if not math.isfinite(global_z_min):
        global_z_min = 0.0
    return {
        c_idx: (
            round(max(0.0, z0 - global_z_min), 2),
            round(max(0.0, z1 - global_z_min), 2),
        )
        for c_idx, (z0, z1) in z_bounds.items()
    }


def analyze_model_file(
    model_path: Path,
    printer: PrinterConfig,
    mesh_id: str = "",
    scale_percent: float = 100.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
    instances: list[ModelInstanceTransform] | None = None,
    scene_objects: list[SceneObjectTransform] | None = None,
    material: str = "pla",
) -> MeshAnalysisResponse:
    """Lee un `.stl` o `.3mf`, extrae partes multicolor, ensambla instancias y evalúa geometría."""
    is_3mf = model_path.suffix.lower() == ".3mf"
    parts_info: list[MultimaterialPartInfo] = []
    detected_extruder_count = 1
    is_multicolor = False
    extruder_triangle_percentages: dict[str, float] = {}
    detected_filament_colors: list[str] = []
    detected_colors_list: list[DetectedColorInfo] = []
    scene_objects_list: list[SceneObjectInfo] = []

    if is_3mf:
        extracted = extract_3mf_parts_and_meshes(model_path)
        parts_info = [p for p, _ in extracted]
        raw = extracted[0][1] if len(extracted) == 1 else trimesh.util.concatenate([m for _, m in extracted])

        paint_info = inspect_3mf_multicolor_info(model_path)
        part_extruders = {p.extruder for p in parts_info}
        painted_exts = int(paint_info.get("active_painted_extruders", 1))
        has_tri_paint = bool(paint_info.get("has_triangle_painting", False))
        detected_extruder_count = max(
            1,
            painted_exts if has_tri_paint else 1,
            len(part_extruders),
            len(parts_info) if len(parts_info) > 1 and len(part_extruders) > 1 else 1,
        )
        is_multicolor = detected_extruder_count >= 2 or has_tri_paint and painted_exts >= 2
        extruder_triangle_percentages = dict(paint_info.get("extruder_triangle_percentages", {}))  # type: ignore[arg-type]
        detected_filament_colors = list(paint_info.get("detected_filament_colors", []))  # type: ignore[arg-type]

        if not detected_filament_colors and parts_info:
            slot_colors: list[str] = [""] * 4
            for p in parts_info:
                if p.color_hex and 1 <= p.extruder <= 4 and not slot_colors[p.extruder - 1]:
                    slot_colors[p.extruder - 1] = p.color_hex
            detected_filament_colors = [c for c in slot_colors if c]

        # Calcular rangos verticales [z_min_mm, z_max_mm] por parte tras rotación/escala activa
        if extracted:
            eff_inst = instances[0] if (instances and len(instances) > 0) else None
            p_rx = eff_inst.rot_x if eff_inst else rot_x
            p_ry = eff_inst.rot_y if eff_inst else rot_y
            p_rz = eff_inst.rot_z if eff_inst else rot_z
            p_sp = eff_inst.scale_percent if eff_inst else scale_percent
            p_sx = eff_inst.scale_x if eff_inst else scale_x
            p_sy = eff_inst.scale_y if eff_inst else scale_y
            p_sz = eff_inst.scale_z if eff_inst else scale_z
            rot_mat = trimesh.transformations.euler_matrix(
                math.radians(p_rx),
                math.radians(p_ry),
                math.radians(p_rz),
                axes="sxyz",
            )[:3, :3]
            s_vec = _resolve_scale_vec(p_sp, p_sx, p_sy, p_sz)
            raw_z_bounds: list[tuple[float, float]] = []
            global_z_min = float("inf")
            for _, p_mesh in extracted:
                if len(p_mesh.vertices) == 0:
                    raw_z_bounds.append((0.0, 0.0))
                    continue
                pts = (p_mesh.vertices * s_vec) @ rot_mat.T
                z0 = float(pts[:, 2].min())
                z1 = float(pts[:, 2].max())
                raw_z_bounds.append((z0, z1))
                if z0 < global_z_min:
                    global_z_min = z0
            if not math.isfinite(global_z_min):
                global_z_min = 0.0
            for idx, (z0, z1) in enumerate(raw_z_bounds):
                parts_info[idx].z_min_mm = round(max(0.0, z0 - global_z_min), 2)
                parts_info[idx].z_max_mm = round(max(0.0, z1 - global_z_min), 2)

            if len(parts_info) > 4:
                slot_intervals: dict[int, list[tuple[float, float]]] = {0: [], 1: [], 2: [], 3: []}
                for idx, p in enumerate(parts_info):
                    if idx < 4:
                        base_slot = max(0, min(3, p.extruder - 1))
                        p.suggested_slot = base_slot
                        slot_intervals[base_slot].append((p.z_min_mm, p.z_max_mm))
                    else:
                        chosen_slot: int | None = None
                        for cand in range(4):
                            if all(ex_max < p.z_min_mm for _, ex_max in slot_intervals[cand]):
                                chosen_slot = cand
                                break
                        if chosen_slot is None:
                            chosen_slot = 0
                        p.suggested_slot = chosen_slot
                        slot_intervals[chosen_slot].append((p.z_min_mm, p.z_max_mm))

            # Construir lista unificada `detected_colors` (Color #1 .. Color #N) con rangos Z
            color_z_map = _compute_3mf_color_z_ranges(model_path, rot_mat, s_vec) if has_tri_paint else {}
            if extruder_triangle_percentages:
                sorted_zones = sorted(
                    extruder_triangle_percentages.items(),
                    key=lambda kv: int(kv[0][1:]) if kv[0].startswith("T") and kv[0][1:].isdigit() else 999,
                )
                slot_int_colors: dict[int, list[tuple[float, float]]] = {0: [], 1: [], 2: [], 3: []}
                for order_idx, (t_key, pct_val) in enumerate(sorted_zones):
                    z_num = int(t_key[1:]) if t_key.startswith("T") and t_key[1:].isdigit() else order_idx
                    z_min_c, z_max_c = color_z_map.get(z_num, (0.0, round(float(max((p.z_max_mm for p in parts_info), default=0.0)), 2)))
                    hex_c = (
                        detected_filament_colors[z_num]
                        if z_num < len(detected_filament_colors)
                        else "#94A3B8"
                    )
                    if order_idx < 4:
                        sug_slot = order_idx
                    else:
                        sug_slot = next(
                            (
                                cand
                                for cand in range(4)
                                if all(ex_max + 0.4 <= z_min_c for _, ex_max in slot_int_colors[cand])
                            ),
                            0,
                        )
                    slot_int_colors[sug_slot].append((z_min_c, z_max_c))
                    detected_colors_list.append(
                        DetectedColorInfo(
                            index=order_idx + 1,
                            zone_key=f"zone_{z_num}",
                            name=f"Color #{order_idx + 1}",
                            hex_color=hex_c,
                            percentage=float(pct_val),
                            z_min_mm=z_min_c,
                            z_max_mm=z_max_c,
                            suggested_slot=sug_slot,
                        )
                    )
            elif len(parts_info) > 1:
                total_tris = max(1, sum(p.triangle_count for p in parts_info))
                for order_idx, p in enumerate(parts_info):
                    sug = p.suggested_slot if p.suggested_slot is not None else min(3, max(0, p.extruder - 1))
                    detected_colors_list.append(
                        DetectedColorInfo(
                            index=order_idx + 1,
                            zone_key=p.part_id,
                            name=p.name or f"Color #{order_idx + 1}",
                            hex_color=p.color_hex or "#94A3B8",
                            percentage=round((p.triangle_count / total_tris) * 100.0, 1),
                            z_min_mm=p.z_min_mm,
                            z_max_mm=p.z_max_mm,
                            suggested_slot=sug,
                        )
                    )

        if len(extracted) > 1 and mesh_id:
            scene_cache_key = (mesh_id, _threemf_cache_key(model_path))
            cached_scene_objs: list[SceneObjectInfo] | None = None
            with _THREEMF_CACHE_LOCK:
                found = _THREEMF_SCENE_OBJS_CACHE.get(scene_cache_key)
                if found is not None:
                    _THREEMF_SCENE_OBJS_CACHE.move_to_end(scene_cache_key)
                    cached_scene_objs = [s.model_copy() for s in found]

            if cached_scene_objs is not None:
                scene_objects_list = cached_scene_objs
            else:
                paint_map_init: dict[str, list[str | None]] = {}
                palette_init: list[str] = []
                parts_for_scene = extracted
                if has_tri_paint:
                    raw_p_init, palette_init = _extract_raw_3mf_parts_with_paint(model_path)
                    for idx_r, (_, _, _, t_rows) in enumerate(raw_p_init):
                        if idx_r < len(extracted):
                            paint_map_init[extracted[idx_r][0].part_id] = [r[3] for r in t_rows]
                grouped_res = _group_3mf_parts_by_build_assemblies(
                    model_path,
                    extracted,
                    paint_map=paint_map_init,
                    palette=palette_init,
                )
                if grouped_res is not None:
                    parts_for_scene, paint_map_init, palette_init = grouped_res
                scene_objects_list = _export_scene_objects_to_cache(
                    mesh_id,
                    parts_for_scene,
                    paint_colors_by_id=paint_map_init or None,
                    palette=palette_init or None,
                )
                with _THREEMF_CACHE_LOCK:
                    _THREEMF_SCENE_OBJS_CACHE[scene_cache_key] = [
                        s.model_copy() for s in scene_objects_list
                    ]
                    _THREEMF_SCENE_OBJS_CACHE.move_to_end(scene_cache_key)
                    while len(_THREEMF_SCENE_OBJS_CACHE) > _THREEMF_CACHE_MAX:
                        _THREEMF_SCENE_OBJS_CACHE.popitem(last=False)
    else:
        raw = load_raw_mesh(model_path)

    plates_list: list[PlateItem] = [
        PlateItem(id="plate_1", index=1, name="Placa 01", center_offset=[0.0, 0.0], locked=False)
    ]
    if is_3mf and not paint_info.get("geometry_only_fast_mode"):
        plates_list = _parse_3mf_plates_metadata(model_path, printer, scene_objects_list)

    if (
        not scene_objects
        and not instances
        and is_3mf
        and len(plates_list) > 1
        and scene_objects_list
        and mesh_id
    ):
        first_plate = plates_list[0]
        fcx = float(first_plate.center_offset[0]) if len(first_plate.center_offset) >= 2 else 0.0
        fcy = float(first_plate.center_offset[1]) if len(first_plate.center_offset) >= 2 else 0.0
        first_plate_objs: list[trimesh.Trimesh] = []
        for so in scene_objects_list:
            if (so.plate_id or "plate_1") != first_plate.id:
                continue
            ox = float(so.position[0]) - fcx if so.position and len(so.position) >= 2 else 0.0
            oy = float(so.position[1]) - fcy if so.position and len(so.position) >= 2 else 0.0
            if not is_local_offset_inside_bed(printer, ox, oy):
                continue
            obj_stl = get_scene_object_stl_path(mesh_id, so.object_id)
            if obj_stl is None:
                continue
            raw_obj = load_raw_mesh(obj_stl)
            tx_obj = apply_transform_to_mesh(
                raw_obj,
                printer=printer,
                scale_percent=scale_percent,
                rot_x=rot_x,
                rot_y=rot_y,
                rot_z=rot_z,
                scale_x=scale_x,
                scale_y=scale_y,
                scale_z=scale_z,
                offset_x=ox,
                offset_y=oy,
                offset_z=offset_z,
                drop_to_bed=drop_to_bed,
                copy=False,
            )
            first_plate_objs.append(tx_obj)
        if first_plate_objs:
            mesh = (
                first_plate_objs[0]
                if len(first_plate_objs) == 1
                else trimesh.util.concatenate(first_plate_objs)
            )
        else:
            mesh = trimesh.Trimesh()
    elif scene_objects and len(scene_objects) > 0 and mesh_id:
        obj_meshes: list[trimesh.Trimesh] = []
        for sc_obj in scene_objects:
            obj_stl = get_scene_object_stl_path(mesh_id, sc_obj.object_id)
            if obj_stl is None:
                continue
            raw_obj = load_raw_mesh(obj_stl)
            tx_obj = apply_transform_to_mesh(
                raw_obj,
                printer=printer,
                scale_percent=sc_obj.scale_percent,
                rot_x=sc_obj.rot_x,
                rot_y=sc_obj.rot_y,
                rot_z=sc_obj.rot_z,
                scale_x=sc_obj.scale_x,
                scale_y=sc_obj.scale_y,
                scale_z=sc_obj.scale_z,
                offset_x=sc_obj.offset_x,
                offset_y=sc_obj.offset_y,
                offset_z=sc_obj.offset_z,
                drop_to_bed=sc_obj.drop_to_bed,
                copy=False,
            )
            obj_meshes.append(tx_obj)
        if obj_meshes:
            mesh = obj_meshes[0] if len(obj_meshes) == 1 else trimesh.util.concatenate(obj_meshes)
        else:
            mesh = apply_transform_to_mesh(
                raw,
                printer=printer,
                scale_percent=scale_percent,
                rot_x=rot_x,
                rot_y=rot_y,
                rot_z=rot_z,
                scale_x=scale_x,
                scale_y=scale_y,
                scale_z=scale_z,
                offset_x=offset_x,
                offset_y=offset_y,
                offset_z=offset_z,
                drop_to_bed=drop_to_bed,
                copy=is_3mf,
            )
    elif instances and len(instances) > 0:
        inst_meshes = [
            apply_transform_to_mesh(
                raw,
                printer=printer,
                scale_percent=inst.scale_percent,
                rot_x=inst.rot_x,
                rot_y=inst.rot_y,
                rot_z=inst.rot_z,
                scale_x=inst.scale_x,
                scale_y=inst.scale_y,
                scale_z=inst.scale_z,
                offset_x=inst.offset_x,
                offset_y=inst.offset_y,
                offset_z=inst.offset_z,
                drop_to_bed=inst.drop_to_bed,
                copy=True,
            )
            for inst in instances
        ]
        mesh = inst_meshes[0] if len(inst_meshes) == 1 else trimesh.util.concatenate(inst_meshes)
    else:
        mesh = apply_transform_to_mesh(
            raw,
            printer=printer,
            scale_percent=scale_percent,
            rot_x=rot_x,
            rot_y=rot_y,
            rot_z=rot_z,
            scale_x=scale_x,
            scale_y=scale_y,
            scale_z=scale_z,
            offset_x=offset_x,
            offset_y=offset_y,
            offset_z=offset_z,
            drop_to_bed=drop_to_bed,
            copy=is_3mf,
        )

    analysis_res = analyze_mesh_object(
        mesh,
        printer,
        mesh_id=mesh_id,
        scale_percent=scale_percent,
        file_format="3mf" if is_3mf else "stl",
        multimaterial_parts=parts_info,
        detected_extruder_count=detected_extruder_count,
        is_multicolor=is_multicolor,
        extruder_triangle_percentages=extruder_triangle_percentages,
        detected_filament_colors=detected_filament_colors,
        detected_colors=detected_colors_list,
        scene_objects=scene_objects_list,
        plates=plates_list,
    )
    if is_3mf and paint_info.get("geometry_only_fast_mode"):
        analysis_res.warnings.insert(
            0,
            "3MF externo / alta densidad: cargada solo geometría para respuesta rápida.",
        )

    if len(mesh.faces) > 0 and len(mesh.faces) <= 600_000:
        try:
            cls_info = _classify_mesh_geometry(
                mesh,
                [],
                is_3mf=is_3mf,
                is_multicolor=is_multicolor,
                model_path_stem=model_path.stem,
                scale_factor=1.0,
            )
            # Si hay múltiples objetos independientes en escena (>= 3) y no es figura multicolor, clasificar como Lote
            if (
                len(scene_objects_list) >= 3
                and not is_multicolor
                and cls_info.get("category") in ("GENERAL", "PLANAR_OBJECT_OR_BOX", "MECHANICAL_OR_TUBULAR")
            ):
                analysis_res.detected_recipe = build_recipe_for_archetype(
                    "MULTI_OBJECT_BATCH",
                    printer_id=printer.profile_id,
                    reason=f"Lote de {len(scene_objects_list)} piezas independientes en el plato",
                    material=material,
                )
            else:
                if (
                    len(scene_objects_list) == 2
                    and not is_multicolor
                    and cls_info.get("category") == "PLANAR_OBJECT_OR_BOX"
                ):
                    # La caja combinada de 2 piezas separadas puede parecer plana; verificar piezas individuales
                    indiv_cats: list[str] = []
                    for so in scene_objects_list:
                        so_stl = get_scene_object_stl_path(mesh_id, str(so.object_id))
                        if so_stl is not None:
                            try:
                                so_m = load_raw_mesh(so_stl)
                                so_clf = _classify_mesh_geometry(
                                    so_m, [], is_3mf=False, is_multicolor=False,
                                    model_path_stem=so.name or model_path.stem, scale_factor=1.0,
                                )
                                indiv_cats.append(str(so_clf.get("category") or "GENERAL"))
                            except Exception:
                                pass
                    for pref_cat in ("CURVED_ORGANIC_SHELL", "CHARACTER_OR_FACE"):
                        if pref_cat in indiv_cats:
                            cls_info["category"] = pref_cat
                            cls_info["detected_recipe"] = build_recipe_for_archetype(
                                pref_cat,
                                printer_id=printer.profile_id,
                                reason=f"Piezas orgánicas independientes ({len(scene_objects_list)} objetos)",
                                material=material,
                            )
                            break
                raw_det = cls_info.get("detected_recipe")
                if raw_det is not None:
                    analysis_res.detected_recipe = build_recipe_for_archetype(
                        raw_det.archetype,
                        printer_id=printer.profile_id,
                        has_front_relief=bool(cls_info.get("has_front_relief", False)),
                        reason=raw_det.reason,
                        confidence=raw_det.confidence,
                        material=material,
                        suggested_rotation=raw_det.suggested_rotation,
                        is_multicolor=is_multicolor,
                    )
            analysis_res.available_recipes = get_available_recipes(
                printer_id=printer.profile_id,
                has_front_relief=bool(cls_info.get("has_front_relief", False)),
                material=material,
                is_multicolor=is_multicolor,
            )
        except Exception:
            analysis_res.detected_recipe = build_recipe_for_archetype("GENERAL", printer_id=printer.profile_id, material=material, is_multicolor=is_multicolor)
            analysis_res.available_recipes = get_available_recipes(printer_id=printer.profile_id, material=material, is_multicolor=is_multicolor)
    else:
        _fallback_arch = (
            "MINIATURE_MULTICOLOR"
            if (is_multicolor and float(analysis_res.dimensions_mm.z) <= 65.0)
            else ("CHARACTER_OR_FACE" if is_multicolor else "GENERAL")
        )
        analysis_res.detected_recipe = build_recipe_for_archetype(
            _fallback_arch,
            printer_id=printer.profile_id,
            material=material,
            is_multicolor=is_multicolor,
        )
        analysis_res.available_recipes = get_available_recipes(
            printer_id=printer.profile_id,
            has_front_relief=is_multicolor,
            material=material,
            is_multicolor=is_multicolor,
        )

    # Reglas preventivas según geometría real por pieza (contacto en cama, curvas delgadas y detalles finos)
    if analysis_res.detected_recipe is not None:
        parts_or_objs = max(
            1,
            len(scene_objects_list),
            len(parts_info) if not is_multicolor else 1,
        )
        contact_per_part = float(analysis_res.base_contact_area_mm2 or 0.0) / parts_or_objs
        max_dim = max(
            float(analysis_res.dimensions_mm.x or 0.0),
            float(analysis_res.dimensions_mm.y or 0.0),
            float(analysis_res.dimensions_mm.z or 0.0),
        )
        vol_cm3 = (
            float(analysis_res.dimensions_mm.x or 0.0)
            * float(analysis_res.dimensions_mm.y or 0.0)
            * float(analysis_res.dimensions_mm.z or 0.0)
        ) / 1000.0
        mat_low = (material or "").strip().lower()
        is_petg = mat_low == "petg"
        is_thin_curved_part = (
            0.0 < contact_per_part < 60.0
            and float(analysis_res.overhang_ratio or 0.0) >= 0.12
        )
        is_small_detail = (
            (0.0 < max_dim <= 35.0)
            or (0.0 < vol_cm3 <= 12.0)
            or (
                0.0 < max_dim <= 65.0
                and analysis_res.detected_recipe.archetype == "CHARACTER_OR_FACE"
            )
        )

        p = analysis_res.detected_recipe.params
        if is_thin_curved_part:
            if "layer_height" in p:
                p["layer_height"] = min(float(p["layer_height"]), 0.16)
            else:
                p["layer_height"] = 0.16
            p["wall_loops"] = max(int(p.get("wall_loops") or 0), 4)
            p["bottom_shell_layers"] = max(int(p.get("bottom_shell_layers") or 0), 5)
            p["brim_type"] = "outer_only"
            p["brim_width"] = max(int(p.get("brim_width") or 0), 5)
            p["support_type"] = "tree(auto)"
            p["support_style"] = "organic"
            p["support_on_build_plate_only"] = True
            is_flex_mat = mat_low in ("tpu", "tpe")
            p["support_top_z_distance"] = 0.34 if mat_low == "tpe" else (0.32 if mat_low == "tpu" else (0.28 if is_petg else 0.20))
            if is_flex_mat:
                p["support_interface_top_layers"] = 2
                p["support_interface_spacing"] = 0.50
                p["support_object_xy_distance"] = 0.80
                p["outer_wall_speed"] = min(int(p.get("outer_wall_speed") or 40), 40)
                p["inner_wall_speed"] = min(int(p.get("inner_wall_speed") or 45), 45)
                p["sparse_infill_speed"] = min(int(p.get("sparse_infill_speed") or 50), 50)
                p["default_acceleration"] = min(int(p.get("default_acceleration") or 2500), 2500)
                p["bed_temp"] = 50
            else:
                p["outer_wall_speed"] = min(int(p.get("outer_wall_speed") or 80), 80)
                p["inner_wall_speed"] = min(int(p.get("inner_wall_speed") or 120), 120)
                p["sparse_infill_speed"] = min(int(p.get("sparse_infill_speed") or 130), 130)
                p["default_acceleration"] = min(int(p.get("default_acceleration") or 5000), 5000)
            if is_petg:
                p["bed_temp"] = 72
                analysis_res.warnings.append(
                    f"Contacto bajo por pieza (~{contact_per_part:.0f} mm²) con voladizos: se recomienda Brim 5 mm, 4 paredes, 5 capas base, capa 0.16 mm y cama PETG ≤ 72 °C en PEI."
                )
        if is_small_detail:
            detail_ow = 40 if mat_low in ("petg", "tpu", "tpe") else 48
            p["outer_wall_speed"] = min(int(p.get("outer_wall_speed") or detail_ow), detail_ow)
            p["inner_wall_speed"] = min(int(p.get("inner_wall_speed") or 65), 65)
            p["small_perimeter_speed"] = 35
            p["wall_generator"] = "arachne"
            p["min_wall_width"] = 55
            p["min_feature_size"] = 18
            p["detect_thin_wall"] = True
            p["ensure_vertical_shell_thickness"] = True
            p["wall_loops"] = max(int(p.get("wall_loops") or 0), 4)
            p["slow_down_layer_time"] = max(int(p.get("slow_down_layer_time") or 0), 10)

    return analysis_res


def _rot_z_mat(deg: float) -> np.ndarray:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _rot_x_mat(deg: float) -> np.ndarray:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _rot_y_mat(deg: float) -> np.ndarray:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def auto_orient_mesh(
    model_path: Path,
    printer: PrinterConfig,
    mesh_id: str,
    scale_percent: float = 100.0,
) -> AutoOrientResponse:
    """Calcula con `trimesh.bounds.oriented_bounds` la rotación óptima manteniendo la escala."""
    is_3mf = model_path.suffix.lower() == ".3mf"
    parts_info: list[MultimaterialPartInfo] = []
    if is_3mf:
        extracted = extract_3mf_parts_and_meshes(model_path)
        parts_info = [p for p, _ in extracted]
        raw_mesh = (
            extracted[0][1]
            if len(extracted) == 1
            else trimesh.util.concatenate([m for _, m in extracted])
        )
    else:
        raw_mesh = load_raw_mesh(model_path)

    eval_mesh = raw_mesh.convex_hull if len(raw_mesh.vertices) > 15000 else raw_mesh
    verts = eval_mesh.vertices.copy()
    if abs(scale_percent - 100.0) > 1e-3:
        verts = verts * (scale_percent / 100.0)

    to_origin, _ = trimesh.bounds.oriented_bounds(eval_mesh)
    r_obb = to_origin[:3, :3]

    candidates: list[tuple[np.ndarray, float]] = [(np.eye(3), 0.0), (_rot_z_mat(45.0), 0.05)]

    base_obb_rotations: list[np.ndarray] = []
    for perm in itertools.permutations([0, 1, 2]):
        for sx, sy, sz in itertools.product([-1.0, 1.0], repeat=3):
            p_mat = np.zeros((3, 3))
            p_mat[0, perm[0]] = sx
            p_mat[1, perm[1]] = sy
            p_mat[2, perm[2]] = sz
            if round(float(np.linalg.det(p_mat))) == 1:
                r_cand = p_mat @ r_obb
                base_obb_rotations.append(r_cand)
                candidates.append((r_cand, 0.0))
                candidates.append((_rot_z_mat(45.0) @ r_cand, 0.05))

    for r_cand in base_obb_rotations[:6]:
        for angle in (20.0, -20.0, 35.0, -35.0, 45.0, -45.0):
            candidates.append((_rot_x_mat(angle) @ r_cand, 1.0))
            candidates.append((_rot_y_mat(angle) @ r_cand, 1.0))

    best_score: tuple[float, ...] | None = None
    best_euler = (0.0, 0.0, 0.0)

    for r_mat, tilt_penalty in candidates:
        rot_pts = verts @ r_mat.T
        p_min = rot_pts.min(axis=0)
        p_max = rot_pts.max(axis=0)
        ext = p_max - p_min
        dx, dy, dz = float(ext[0]), float(ext[1]), float(ext[2])

        if printer.kinematics == "delta" and printer.diameter_mm is not None:
            max_rad = printer.diameter_mm / 2.0
            xy_c = (p_min[:2] + p_max[:2]) / 2.0
            rad = float(np.linalg.norm(rot_pts[:, :2] - xy_c, axis=1).max())
            fits = rad <= max_rad and dz <= printer.height_mm
            rec_scale = min(
                (max_rad * 0.95) / max(rad, 1e-6),
                (printer.height_mm * 0.95) / max(dz, 1e-6),
            )
            footprint = rad * rad
        elif printer.bed_mm is not None:
            bed_x, bed_y, bed_z = printer.bed_mm
            fits = dx <= bed_x and dy <= bed_y and dz <= bed_z
            rec_scale = min(
                (bed_x * 0.95) / max(dx, 1e-6),
                (bed_y * 0.95) / max(dy, 1e-6),
                (bed_z * 0.95) / max(dz, 1e-6),
            )
            footprint = dx * dy
        else:
            fits = True
            rec_scale = 1.0
            footprint = dx * dy

        base_fraction = float(np.mean(rot_pts[:, 2] <= float(p_min[2]) + 1.5))

        m4 = np.eye(4)
        m4[:3, :3] = r_mat
        rx, ry, rz = (
            round((math.degrees(a) % 360.0), 1)
            for a in trimesh.transformations.euler_from_matrix(m4, axes="sxyz")
        )

        score = (
            0.0 if fits else 1.0,
            0.0 if fits else -round(rec_scale, 4),
            tilt_penalty,
            round(footprint, 1),
            -round(base_fraction, 3),
        )
        if best_score is None or score < best_score:
            best_score = score
            best_euler = (rx, ry, rz)

    oriented_mesh = apply_transform_to_mesh(
        raw_mesh,
        printer=printer,
        scale_percent=scale_percent,
        rot_x=best_euler[0],
        rot_y=best_euler[1],
        rot_z=best_euler[2],
        copy=False,
    )
    analysis = analyze_mesh_object(
        oriented_mesh,
        printer,
        mesh_id=mesh_id,
        scale_percent=scale_percent,
        file_format="3mf" if is_3mf else "stl",
        multimaterial_parts=parts_info,
    )

    # Clasificación semántica para enriquecer la respuesta del botón Auto-orientar
    _auto_geom_class = _classify_mesh_geometry(
        raw_mesh, parts_info if is_3mf else [], is_3mf,
        is_3mf and (len(parts_info) > 1),
        model_path.stem,
        scale_percent / 100.0,
    )

    if analysis.fits_in_volume:
        msg = (
            f"Auto-orientado al {scale_percent:.0f}% "
            f"({best_euler[0]}°, {best_euler[1]}°, {best_euler[2]}°): cabe en cama sin escalar."
        )
    else:
        msg = (
            f"Orientación óptima de huella mínima ({best_euler[0]}°, {best_euler[1]}°, {best_euler[2]}°) "
            f"al {scale_percent:.0f}%. Escala sugerida máx: {analysis.recommended_scale_percent}%."
        )

    return AutoOrientResponse(
        mesh_id=mesh_id,
        rot_x=best_euler[0],
        rot_y=best_euler[1],
        rot_z=best_euler[2],
        scale_percent=scale_percent,
        message=msg,
        analysis=analysis,
        object_category=_auto_geom_class["category"],
        semantic_summary=_auto_geom_class["semantic_summary"],
        aesthetic_badge=_auto_geom_class["aesthetic_badge"],
    )


def auto_arrange_instances(
    model_path: Path,
    printer: PrinterConfig,
    instances: list[ModelInstanceTransform],
    min_distance_mm: float = 6.0,
    spread: bool = False,
) -> AutoArrangeResponse:
    """Empaqueta N instancias sin colisiones sobre cama circular (Delta) o rectangular."""
    if not instances:
        return AutoArrangeResponse(
            instances=[],
            fits_in_volume=True,
            warnings=[],
            message="Sin instancias que ordenar.",
        )

    raw = load_raw_mesh(model_path)
    eff_instances = [inst.model_copy(deep=True) for inst in instances]

    # Medir huella XY real de cada instancia tras su escala y rotación
    footprints: list[tuple[int, float, float, float]] = []
    for idx, inst in enumerate(eff_instances):
        m = apply_transform_to_mesh(
            raw,
            printer=None,
            scale_percent=inst.scale_percent,
            rot_x=inst.rot_x,
            rot_y=inst.rot_y,
            rot_z=inst.rot_z,
            scale_x=inst.scale_x,
            scale_y=inst.scale_y,
            scale_z=inst.scale_z,
            drop_to_bed=True,
            copy=True,
        )
        ext = m.extents
        w, d, h = float(ext[0]), float(ext[1]), float(ext[2])
        footprints.append((idx, w, d, h))

    # Si solo hay 1 instancia, centrarla en el plato
    if len(eff_instances) == 1:
        eff_instances[0].offset_x = 0.0
        eff_instances[0].offset_y = 0.0
        if eff_instances[0].drop_to_bed:
            eff_instances[0].offset_z = 0.0
        analysis = analyze_model_file(model_path, printer, instances=eff_instances)
        return AutoArrangeResponse(
            instances=eff_instances,
            fits_in_volume=analysis.fits_in_volume,
            warnings=analysis.warnings,
            message="Instancia centrada en el plato.",
        )

    is_delta = printer.kinematics == "delta" and printer.diameter_mm is not None
    edge_margin = 3.0
    max_r = ((printer.diameter_mm / 2.0) - edge_margin) if is_delta and printer.diameter_mm else 0.0
    half_bx = ((printer.bed_mm[0] / 2.0) - edge_margin) if printer.bed_mm else 110.0
    half_by = ((printer.bed_mm[1] / 2.0) - edge_margin) if printer.bed_mm else 110.0
    max_z_bed = printer.height_mm

    # Precalcular candidatos ordenados por cercanía al centro (espiral cartesiana fina)
    bound_lim = max_r if is_delta else max(half_bx, half_by)
    step = 4.0
    coords = np.arange(-bound_lim, bound_lim + step * 0.5, step)
    candidates: list[tuple[float, float]] = []
    for cx in coords:
        for cy in coords:
            if is_delta and math.hypot(cx, cy) > max_r:
                continue
            candidates.append((round(float(cx), 2), round(float(cy), 2)))
    candidates.sort(key=lambda pt: (pt[0] * pt[0] + pt[1] * pt[1], abs(pt[1]), abs(pt[0])))

    def inside_bed(ox: float, oy: float, w: float, d: float) -> bool:
        hw, hd = w * 0.5, d * 0.5
        if is_delta:
            return all(
                math.hypot(ox + sx * hw, oy + sy * hd) <= max_r
                for sx in (-1.0, 1.0)
                for sy in (-1.0, 1.0)
            )
        return (abs(ox) + hw <= half_bx) and (abs(oy) + hd <= half_by)

    def _pack_with_gap(gap_mm: float) -> tuple[dict[int, tuple[float, float]], int]:
        def overlaps(ox: float, oy: float, w: float, d: float, placed_list: list[tuple[float, float, float, float]]) -> bool:
            for px, py, pw, pd in placed_list:
                if (
                    abs(ox - px) < (w + pw) * 0.5 + gap_mm
                    and abs(oy - py) < (d + pd) * 0.5 + gap_mm
                ):
                    return True
            return False

        # Ordenar mayor a menor área para empaquetado óptimo tipo Arrange.cpp
        ordered = sorted(footprints, key=lambda item: (item[1] * item[2], item[3]), reverse=True)
        placed: list[tuple[float, float, float, float]] = []
        p_map: dict[int, tuple[float, float]] = {}
        ov_count = 0

        for idx, w, d, h in ordered:
            found: tuple[float, float] | None = None
            for cx, cy in candidates:
                if not inside_bed(cx, cy, w, d):
                    continue
                if not overlaps(cx, cy, w, d, placed):
                    found = (cx, cy)
                    break

            if found is None:
                ov_count += 1
                # Colocar fuera en anillo auxiliar para visibilidad si excede la cama
                angle = (len(placed) * 2.399963)
                dist = (max_r if is_delta else max(half_bx, half_by)) + max(w, d) * 0.65
                found = (round(math.cos(angle) * dist, 1), round(math.sin(angle) * dist, 1))

            placed.append((found[0], found[1], w, d))
            p_map[idx] = found

        # Recentrar el conjunto completo si cabe holgadamente en la cama para simetría estética
        if ov_count == 0 and placed:
            all_min_x = min(px - pw * 0.5 for px, _, pw, _ in placed)
            all_max_x = max(px + pw * 0.5 for px, _, pw, _ in placed)
            all_min_y = min(py - pd * 0.5 for _, py, _, pd in placed)
            all_max_y = max(py + pd * 0.5 for _, py, _, pd in placed)
            shift_x = -(all_min_x + all_max_x) * 0.5
            shift_y = -(all_min_y + all_max_y) * 0.5
            if all(
                inside_bed(p_map[i][0] + shift_x, p_map[i][1] + shift_y, w, d)
                for i, w, d, _ in footprints
            ):
                for i in p_map:
                    ox, oy = p_map[i]
                    p_map[i] = (round(ox + shift_x, 2), round(oy + shift_y, 2))
        return p_map, ov_count

    eff_gap_mm = float(min_distance_mm)
    placed_map, overflow_count = _pack_with_gap(eff_gap_mm)
    if spread and overflow_count == 0 and len(eff_instances) >= 2:
        # Búsqueda binaria de la máxima holgura uniforme que mantenga todas las piezas dentro del plato
        lo = eff_gap_mm
        hi = min(110.0, max(bound_lim * 0.9, eff_gap_mm + 10.0))
        best_gap = lo
        best_map = placed_map
        for _ in range(10):
            mid = round((lo + hi) * 0.5, 1)
            if mid <= lo + 0.3:
                break
            cand_map, cand_ov = _pack_with_gap(mid)
            if cand_ov == 0:
                best_gap = mid
                best_map = cand_map
                lo = mid
            else:
                hi = mid
        eff_gap_mm = best_gap
        placed_map = best_map

    for i, inst in enumerate(eff_instances):
        ox, oy = placed_map[i]
        inst.offset_x = ox
        inst.offset_y = oy
        if inst.drop_to_bed:
            inst.offset_z = 0.0

    analysis = analyze_model_file(model_path, printer, instances=eff_instances)
    action_lbl = "Distribución amplia" if spread else "Auto-ordenamiento"
    msg = (
        f"{action_lbl} completado para {len(eff_instances)} piezas (holgura {eff_gap_mm:.1f} mm)."
        if overflow_count == 0 and analysis.fits_in_volume
        else f"Auto-ordenamiento parcial: {overflow_count} pieza(s) exceden el área disponible (altura máx {max_z_bed:.0f} mm)."
    )
    return AutoArrangeResponse(
        instances=eff_instances,
        fits_in_volume=analysis.fits_in_volume and overflow_count == 0,
        warnings=analysis.warnings,
        message=msg,
    )


def compute_lay_on_face_candidates(
    model_path: Path,
    mesh_id: str,
    scale_percent: float = 100.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
) -> LayOnFaceResponse:
    """Extrae facetas planas del casco convexo (`LayOnFace.cpp`) y rotaciones para Z = 0."""
    raw = load_raw_mesh(model_path)
    current = apply_transform_to_mesh(
        raw,
        printer=None,
        scale_percent=scale_percent,
        scale_x=scale_x,
        scale_y=scale_y,
        scale_z=scale_z,
        rot_x=rot_x,
        rot_y=rot_y,
        rot_z=rot_z,
        drop_to_bed=True,
        copy=False,
    )

    ch = current.convex_hull
    trimesh.repair.fix_normals(ch)
    normals = ch.face_normals
    areas = ch.area_faces
    centers = ch.triangles_center

    # Asegurar normales hacia afuera del centroide del casco convexo
    hull_centroid = ch.centroid
    flip_mask = np.sum((centers - hull_centroid) * normals, axis=1) < 0
    if np.any(flip_mask):
        normals = normals.copy()
        normals[flip_mask] *= -1.0

    # Agrupar triángulos coplanares con normal similar y distancia al plano coincidente
    n_faces = len(normals)
    visited = np.zeros(n_faces, dtype=bool)
    clusters: list[tuple[np.ndarray, np.ndarray, float]] = []

    for i in range(n_faces):
        if visited[i]:
            continue
        n_ref = normals[i]
        norm_len = float(np.linalg.norm(n_ref))
        if norm_len < 1e-6:
            visited[i] = True
            continue
        n_unit = n_ref / norm_len
        c_ref = centers[i]

        dots = normals @ n_unit
        plane_dists = np.abs((centers - c_ref) @ n_unit)
        group_mask = (~visited) & (dots > 0.999) & (plane_dists < 0.25)
        visited[group_mask] = True

        g_areas = areas[group_mask]
        tot_area = float(g_areas.sum())
        if tot_area <= 1e-6:
            continue
        g_center = (centers[group_mask] * g_areas[:, None]).sum(axis=0) / tot_area
        clusters.append((n_unit, g_center, tot_area))

    # Descartar caras minúsculas (< 5.0 mm²) salvo que el modelo entero sea miniatura
    major = [cl for cl in clusters if cl[2] >= 5.0]
    if not major:
        major = clusters
    major.sort(key=lambda item: item[2], reverse=True)
    major = major[:16]

    r_cur = trimesh.transformations.euler_matrix(
        math.radians(rot_x), math.radians(rot_y), math.radians(rot_z), axes="sxyz"
    )[:3, :3]
    down = np.array([0.0, 0.0, -1.0])

    candidates: list[LayOnFaceCandidate] = []
    for idx, (n_unit, g_center, tot_area) in enumerate(major):
        dot_down = float(np.clip(np.dot(n_unit, down), -1.0, 1.0))
        if dot_down < -1.0 + 1e-6:
            r_align = _rot_x_mat(180.0)
        elif dot_down > 1.0 - 1e-6:
            r_align = np.eye(3)
        else:
            v = np.cross(n_unit, down)
            s = float(np.linalg.norm(v))
            vx = np.array(
                [
                    [0.0, -v[2], v[1]],
                    [v[2], 0.0, -v[0]],
                    [-v[1], v[0], 0.0],
                ]
            )
            r_align = np.eye(3) + vx + (vx @ vx) * ((1.0 - dot_down) / (s * s))

        r_new = r_align @ r_cur
        m4 = np.eye(4)
        m4[:3, :3] = r_new
        nx_deg, ny_deg, nz_deg = (
            round((math.degrees(a) % 360.0), 1)
            for a in trimesh.transformations.euler_from_matrix(m4, axes="sxyz")
        )

        candidates.append(
            LayOnFaceCandidate(
                face_id=idx,
                normal=[round(float(v), 5) for v in n_unit],
                center=[round(float(v), 3) for v in g_center],
                area_mm2=round(float(tot_area), 2),
                rot_x=nx_deg,
                rot_y=ny_deg,
                rot_z=nz_deg,
            )
        )

    return LayOnFaceResponse(mesh_id=mesh_id, candidates=candidates)


def cut_mesh_by_plane(
    model_path: Path,
    printer: PrinterConfig,
    cut_z_mm: float,
    tilt_x_deg: float = 0.0,
    tilt_y_deg: float = 0.0,
    keep_mode: str = "both",
    scale_percent: float = 100.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
) -> tuple[str, Path, int, MeshAnalysisResponse]:
    """Secciona el modelo por plano (`slice_mesh_plane` con cap=True) devolviendo sólido cerrado."""
    raw = load_raw_mesh(model_path)
    base_mesh = apply_transform_to_mesh(
        raw,
        printer=None,
        scale_percent=scale_percent,
        scale_x=scale_x,
        scale_y=scale_y,
        scale_z=scale_z,
        rot_x=rot_x,
        rot_y=rot_y,
        rot_z=rot_z,
        drop_to_bed=True,
        copy=False,
    )

    b_min, b_max = base_mesh.bounds
    if cut_z_mm <= float(b_min[2]) + 0.05 or cut_z_mm >= float(b_max[2]) - 0.05:
        if abs(tilt_x_deg) < 1e-2 and abs(tilt_y_deg) < 1e-2:
            raise ValueError(
                f"La altura de corte Z={cut_z_mm:.1f} mm debe quedar entre {b_min[2]:.1f} y {b_max[2]:.1f} mm."
            )

    n_vec = (_rot_x_mat(tilt_x_deg) @ _rot_y_mat(tilt_y_deg)) @ np.array([0.0, 0.0, 1.0])
    n_vec = n_vec / float(np.linalg.norm(n_vec))
    origin = np.array([0.0, 0.0, float(cut_z_mm)])

    def _safe_slice_plane(mesh_in: trimesh.Trimesh, normal: np.ndarray, orig: np.ndarray) -> trimesh.Trimesh | None:
        try:
            sliced = trimesh.intersections.slice_mesh_plane(
                mesh_in, plane_normal=normal, plane_origin=orig, cap=True
            )
            if sliced is not None and len(sliced.faces) > 0:
                return sliced
        except Exception:
            pass
        sliced_open = trimesh.intersections.slice_mesh_plane(
            mesh_in, plane_normal=normal, plane_origin=orig, cap=False
        )
        if sliced_open is not None and len(sliced_open.faces) > 0:
            try:
                trimesh.repair.fill_holes(sliced_open)
            except Exception:
                pass
            return sliced_open
        return None

    upper_mesh: trimesh.Trimesh | None = None
    lower_mesh: trimesh.Trimesh | None = None

    if keep_mode in ("upper", "both"):
        upper_mesh = _safe_slice_plane(base_mesh, n_vec, origin)

    if keep_mode in ("lower", "both"):
        lower_mesh = _safe_slice_plane(base_mesh, -n_vec, origin)

    if keep_mode == "upper":
        if upper_mesh is None:
            raise ValueError("El corte superior resultó vacío en esa posición de plano.")
        final_mesh = apply_transform_to_mesh(upper_mesh, printer=None, drop_to_bed=True)
        parts_count = 1
    elif keep_mode == "lower":
        if lower_mesh is None:
            raise ValueError("El corte inferior resultó vacío en esa posición de plano.")
        final_mesh = apply_transform_to_mesh(lower_mesh, printer=None, drop_to_bed=True)
        parts_count = 1
    else:
        pieces: list[trimesh.Trimesh] = []
        if lower_mesh is not None:
            l_part = apply_transform_to_mesh(lower_mesh, printer=None, drop_to_bed=True)
            pieces.append(l_part)
        if upper_mesh is not None:
            u_part = apply_transform_to_mesh(upper_mesh, printer=None, drop_to_bed=True)
            pieces.append(u_part)
        if not pieces:
            raise ValueError("El plano de corte no intersectó el volumen del modelo.")
        if len(pieces) == 2:
            gap = 8.0
            lw = float(pieces[0].extents[0])
            uw = float(pieces[1].extents[0])
            pieces[0].apply_translation([-(gap * 0.5 + lw * 0.5), 0.0, 0.0])
            pieces[1].apply_translation([(gap * 0.5 + uw * 0.5), 0.0, 0.0])
            final_mesh = trimesh.util.concatenate(pieces)
            parts_count = 2
        else:
            final_mesh = pieces[0]
            parts_count = 1

    new_mesh_id = uuid.uuid4().hex[:12]
    out_path = MESH_CACHE_DIR / f"{new_mesh_id}.stl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final_mesh.export(str(out_path), file_type="stl")

    analysis = analyze_model_file(out_path, printer, mesh_id=new_mesh_id)
    msg = (
        f"Corte completado ({parts_count} parte{'s' if parts_count > 1 else ''} cerrada{'s' if parts_count > 1 else ''}) a Z={cut_z_mm:.1f} mm."
    )
    return new_mesh_id, out_path, parts_count, analysis


def find_optimal_anti_support_orientation(
    model_path: Path,
    printer: PrinterConfig,
    mesh_id: str,
    scale_percent: float = 100.0,
    current_rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    layer_height_mm: float = 0.20,
    lithophane_mode: bool = False,
) -> tuple[tuple[float, float, float], float, dict[str, Any], MeshAnalysisResponse]:
    """Busca orientación que minimiza tiempo total, altura Z y volumen real de soportes."""
    is_3mf = model_path.suffix.lower() == ".3mf"
    parts_info: list[MultimaterialPartInfo] = []
    if is_3mf:
        extracted = extract_3mf_parts_and_meshes(model_path)
        parts_info = [p for p, _ in extracted]
        raw_mesh = (
            extracted[0][1]
            if len(extracted) == 1
            else trimesh.util.concatenate([m for _, m in extracted])
        )
    else:
        raw_mesh = load_raw_mesh(model_path)

    raw_mesh_hero = _detect_hero_face_normal(raw_mesh, extracted, is_3mf)
    hero_vec_np = np.array(raw_mesh_hero, dtype=np.float64) if raw_mesh_hero is not None else None
    is_character_like = (
        is_multicolor
        or any(
            tok in model_path.stem.lower()
            for tok in ("robot", "char", "fig", "head", "bust", "mini", "toy", "personaje", "figura", "sheep", "oveja")
        )
    )
    hero_face_detected = bool(hero_vec_np is not None and is_character_like)

    hull = raw_mesh.convex_hull
    hull_verts = hull.vertices.copy()
    to_origin, _ = trimesh.bounds.oriented_bounds(hull)
    r_obb = to_origin[:3, :3]

    # Submuestreo estratificado de caras para evaluar rotaciones en <0.4s (incluso >100MB STL)
    n_faces = len(raw_mesh.faces)
    step = max(1, n_faces // 18000)
    normals_sub = raw_mesh.face_normals[::step].copy()
    areas_sub = raw_mesh.area_faces[::step].copy()
    centers_sub = raw_mesh.triangles_center[::step].copy()
    tot_area = float(areas_sub.sum()) or 1.0
    med_area = float(np.median(areas_sub)) if len(areas_sub) > 0 else 1.0
    fine_detail_mask = areas_sub < (med_area * 0.55)

    cur_rx, cur_ry, cur_rz = current_rotation
    r_current = trimesh.transformations.euler_matrix(
        math.radians(cur_rx),
        math.radians(cur_ry),
        math.radians(cur_rz),
        axes="sxyz",
    )[:3, :3]

    # Candidato #0: orientación actual del usuario + rotaciones cardinales, caras planas del convex_hull, OBB e inclinaciones
    candidates: list[tuple[np.ndarray, bool, bool]] = [
        (r_current, True, False),
        (np.eye(3), False, False),
        (_rot_x_mat(90.0), False, False),
        (_rot_x_mat(-90.0), False, False),
        (_rot_x_mat(180.0), False, False),
        (_rot_y_mat(90.0), False, False),
        (_rot_y_mat(-90.0), False, False),
        (_rot_z_mat(45.0), False, False),
        (_rot_z_mat(90.0), False, False),
    ]

    # Apoyos planos principales del convex_hull (orientar la normal de la cara hacia -Z)
    if len(hull.faces) > 0:
        hull_area_order = np.argsort(hull.area_faces)[::-1][:6]
        down_vec = np.array([0.0, 0.0, -1.0])
        for f_idx in hull_area_order:
            n_vec = hull.face_normals[f_idx]
            rot_4x4 = trimesh.geometry.align_vectors(n_vec, down_vec)
            candidates.append((rot_4x4[:3, :3], False, False))

    obb_rots: list[np.ndarray] = []
    for perm in itertools.permutations([0, 1, 2]):
        for sx, sy, sz in itertools.product([-1.0, 1.0], repeat=3):
            p_mat = np.zeros((3, 3))
            p_mat[0, perm[0]] = sx
            p_mat[1, perm[1]] = sy
            p_mat[2, perm[2]] = sz
            if round(float(np.linalg.det(p_mat))) == 1:
                r_cand = p_mat @ r_obb
                obb_rots.append(r_cand)
                candidates.append((r_cand, False, False))
                candidates.append((_rot_z_mat(45.0) @ r_cand, False, False))

    if not lithophane_mode:
        for r_base in [np.eye(3), _rot_x_mat(90.0), _rot_y_mat(90.0)] + obb_rots[:4]:
            for angle in (20.0, -20.0, 35.0, -35.0, 45.0, -45.0):
                candidates.append((_rot_x_mat(angle) @ r_base, False, True))
                candidates.append((_rot_y_mat(angle) @ r_base, False, True))

    scale_factor = scale_percent / 100.0
    base_hull = hull_verts * scale_factor
    base_centers = centers_sub * scale_factor
    oh_48_cos = math.cos(math.radians(48.0))
    flow_factor = 18.0 / max(float(printer.max_volumetric_flow_mm3_s), 8.0)
    try:
        raw_vol_cm3 = abs(float(raw_mesh.volume)) * (scale_factor ** 3) / 1000.0
    except Exception:
        raw_vol_cm3 = 0.0
    if raw_vol_cm3 <= 0.1:
        b_ext = (hull_verts.max(axis=0) - hull_verts.min(axis=0)) * scale_factor
        raw_vol_cm3 = float(b_ext[0] * b_ext[1] * b_ext[2]) * 0.25 / 1000.0

    evaluated: list[dict[str, Any]] = []
    seen_eulers: set[tuple[float, float, float]] = set()
    current_candidate: dict[str, Any] | None = None

    for r_mat, is_current, is_tilt in candidates:
        m4 = np.eye(4)
        m4[:3, :3] = r_mat
        rx, ry, rz = (
            round((math.degrees(a) % 360.0), 1)
            for a in trimesh.transformations.euler_from_matrix(m4, axes="sxyz")
        )
        if rx == 360.0:
            rx = 0.0
        if ry == 360.0:
            ry = 0.0
        if rz == 360.0:
            rz = 0.0

        euler_key = (rx, ry, rz)
        if not is_current and euler_key in seen_eulers:
            continue
        seen_eulers.add(euler_key)

        rot_hull = base_hull @ r_mat.T
        p_min = rot_hull.min(axis=0)
        p_max = rot_hull.max(axis=0)
        ext = p_max - p_min
        dx, dy, dz = float(ext[0]), float(ext[1]), float(ext[2])

        if printer.kinematics == "delta" and printer.diameter_mm is not None:
            max_rad = printer.diameter_mm / 2.0
            xy_c = (p_min[:2] + p_max[:2]) / 2.0
            rad = float(np.linalg.norm(rot_hull[:, :2] - xy_c, axis=1).max())
            fits = rad <= max_rad and dz <= printer.height_mm
            rec_ratio = min(
                (max_rad * 0.95) / max(rad, 1e-6),
                (printer.height_mm * 0.95) / max(dz, 1e-6),
            )
        elif printer.bed_mm is not None:
            bx, by, bz = printer.bed_mm
            fits = dx <= bx and dy <= by and dz <= bz
            rec_ratio = min(
                (bx * 0.95) / max(dx, 1e-6),
                (by * 0.95) / max(dy, 1e-6),
                (bz * 0.95) / max(dz, 1e-6),
            )
        else:
            fits = True
            rec_ratio = 1.0

        rot_n = normals_sub @ r_mat.T
        rot_cz = base_centers @ r_mat[2, :].T
        z_rel = rot_cz - float(rot_cz.min())

        oh_mask = (rot_n[:, 2] < -oh_48_cos) & (z_rel > 0.35)
        steep_mask = (rot_n[:, 2] < -CRITICAL_OVERHANG_COS) & (rot_n[:, 2] > -0.96) & (z_rel > 0.35)
        oh_ratio = float(areas_sub[oh_mask].sum()) / tot_area
        steep_ratio = float(areas_sub[steep_mask].sum()) / tot_area

        # Volumen real de soporte integrando altura `z_rel` de cada triángulo en voladizo (> 48°)
        support_vol_proxy_cm3 = (
            float((areas_sub[oh_mask] * (scale_factor ** 2) * z_rel[oh_mask]).sum()) * 0.45 / 1000.0
        )
        est_support_grams = round(support_vol_proxy_cm3 * 1.24, 2)

        # Estabilidad de base real sobre el plato
        bed_contact_mask = (z_rel <= 1.2) & (rot_n[:, 2] < -0.5)
        base_contact_area_mm2 = float(areas_sub[bed_contact_mask].sum()) * (scale_factor ** 2) * float(step)
        base_contact_frac = float(np.mean(rot_hull[:, 2] <= float(p_min[2]) + 1.5))
        if base_contact_area_mm2 < 5.0:
            base_contact_area_mm2 = max(1.0, base_contact_frac * dx * dy * 0.25)

        fine_oh_area = float(areas_sub[oh_mask & fine_detail_mask].sum())
        fine_tot_area = float(areas_sub[fine_detail_mask].sum()) or tot_area
        detail_down_ratio = fine_oh_area / fine_tot_area

        layers = dz / max(layer_height_mm, 0.08)
        est_time_min = round(
            (raw_vol_cm3 * 0.85 + layers * 0.16 + support_vol_proxy_cm3 * 2.1) * flow_factor,
            1,
        )

        fit_penalty = 0.0 if fits else 500.0
        unstable_penalty = 45.0 if (base_contact_area_mm2 < 60.0 and dz > 60.0) else 0.0
        detail_penalty = detail_down_ratio * 22.0
        tilt_penalty = 8.0 if (is_tilt and not is_current) else 0.0
        mm_penalty = 18.0 if (is_3mf and len(parts_info) > 1 and is_tilt and not is_current) else 0.0
        base_bonus = min(12.0, base_contact_area_mm2 / 120.0)

        litho_penalty = 0.0
        if lithophane_mode:
            # Litofanías: priorizar postura vertical (Z alto, borde plano de imagen vertical)
            if dz < max(dx, dy) * 0.45:
                litho_penalty += 400.0
            else:
                litho_penalty -= 60.0
            if printer.profile_id == "ender3_s1_pro":
                # Cama móvil en Y: alinear el ancho principal paralelo al eje Y para evitar balanceo
                if dx > dy * 1.25:
                    litho_penalty += 140.0
                elif dy >= dx:
                    litho_penalty -= 80.0

        estimated_time_score = round(
            est_time_min
            + fit_penalty
            + unstable_penalty
            + detail_penalty
            + tilt_penalty
            + mm_penalty
            + litho_penalty
            - base_bonus,
            2,
        )

        entry = {
            "rot_x": rx,
            "rot_y": ry,
            "rot_z": rz,
            "is_current": is_current,
            "is_tilt": is_tilt,
            "fits": fits,
            "rec_ratio": rec_ratio,
            "height_z_mm": round(dz, 1),
            "layers": int(round(layers)),
            "overhang_ratio": round(oh_ratio, 4),
            "steep_overhang_ratio": round(steep_ratio, 4),
            "support_volume_proxy_cm3": round(support_vol_proxy_cm3, 2),
            "estimated_support_grams": est_support_grams,
            "base_contact_area_mm2": round(base_contact_area_mm2, 1),
            "detail_protected_pct": round((1.0 - min(1.0, detail_down_ratio)) * 100.0, 1),
            "estimated_time_min": est_time_min,
            "estimated_time_score": estimated_time_score,
        }
        if is_current:
            current_candidate = entry
        evaluated.append(entry)

    evaluated.sort(key=lambda item: (item["estimated_time_score"], item["height_z_mm"]))
    top_candidates = evaluated[:3]
    if current_candidate is None:
        current_candidate = evaluated[0]

    best_cand = top_candidates[0]
    improves_meaningfully = (
        (not current_candidate["fits"] and best_cand["fits"])
        or (best_cand["estimated_time_score"] < current_candidate["estimated_time_score"] * 0.94)
    )

    if not improves_meaningfully:
        chosen = current_candidate
        apply_rotation = False
    else:
        chosen = best_cand
        apply_rotation = (
            abs(chosen["rot_x"] - current_candidate["rot_x"]) > 0.5
            or abs(chosen["rot_y"] - current_candidate["rot_y"]) > 0.5
            or abs(chosen["rot_z"] - current_candidate["rot_z"]) > 0.5
        )

    best_euler = sanitize_euler_rotation(chosen["rot_x"], chosen["rot_y"], chosen["rot_z"])
    best_rec_scale_pct = max(
        1.0, min(scale_percent, round(scale_percent * float(chosen["rec_ratio"]), 1))
    )
    effective_scale = scale_percent if chosen["fits"] else best_rec_scale_pct

    best_metrics: dict[str, Any] = {
        "overhang_ratio": chosen["overhang_ratio"],
        "steep_overhang_ratio": chosen["steep_overhang_ratio"],
        "detail_protected_pct": chosen["detail_protected_pct"],
        "is_multimaterial": is_3mf and len(parts_info) > 1,
        "fits_at_requested_scale": chosen["fits"],
        "apply_rotation": apply_rotation,
        "estimated_time_min": chosen["estimated_time_min"],
        "estimated_support_grams": chosen["estimated_support_grams"],
        "support_volume_proxy_cm3": chosen["support_volume_proxy_cm3"],
        "current_candidate": current_candidate,
        "top_candidates": top_candidates,
    }

    oriented_mesh = apply_transform_to_mesh(
        raw_mesh,
        printer=printer,
        scale_percent=effective_scale,
        rot_x=best_euler[0],
        rot_y=best_euler[1],
        rot_z=best_euler[2],
        copy=False,
    )
    analysis = analyze_mesh_object(
        oriented_mesh,
        printer,
        mesh_id=mesh_id,
        scale_percent=effective_scale,
        file_format="3mf" if is_3mf else "stl",
        multimaterial_parts=parts_info,
    )
    return best_euler, effective_scale, best_metrics, analysis


def _normalize_deg_signed(deg: float) -> float:
    """Normaliza ángulo a [-180, 180] redondeado a 1 decimal."""
    val = ((deg + 180.0) % 360.0) - 180.0
    val = round(val, 1)
    if abs(val) < 0.05:
        return 0.0
    if val <= -179.95:
        return 180.0
    return val


def _count_xy_contact_zones_and_span(
    touch_xy: np.ndarray,
    cluster_radius: float = 15.0,
) -> tuple[int, float]:
    """Agrupa puntos de contacto en XY (z <= min_z + 0.6 mm) y calcula zonas distintas + separación máxima (mm)."""
    if len(touch_xy) == 0:
        return 0, 0.0
    if len(touch_xy) == 1:
        return 1, 0.0

    # Separación máxima entre puntos de apoyo
    # Usar submuestreo si hay muchos puntos para mantener O(1) ms
    pts = touch_xy[:: max(1, len(touch_xy) // 128)]
    diffs = pts[:, None, :] - pts[None, :, :]
    span_mm = float(np.sqrt((diffs * diffs).sum(axis=2)).max())

    # Clustering greedy por radio en XY
    centers: list[np.ndarray] = []
    r2 = cluster_radius * cluster_radius
    for p in pts:
        matched = False
        for c in centers:
            d = p - c
            if float(d[0] * d[0] + d[1] * d[1]) <= r2:
                matched = True
                break
        if not matched:
            centers.append(p)
    return len(centers), span_mm


def _collect_multipoint_candidate_mats(
    raw_mesh: trimesh.Trimesh,
    hull: trimesh.Trimesh,
    pts: np.ndarray,
) -> list[np.ndarray]:
    """Genera matrices candidatas desde compute_stable_poses, caras 3D del convex hull y aristas 2D en YZ/XZ."""
    mats: list[np.ndarray] = []
    # 1) Poses estables físicas de trimesh (sobre convex hull ligero <= ~700 caras para responder en <1.5s)
    try:
        pose_mesh = hull if len(hull.faces) <= 800 else None
        if pose_mesh is None and len(hull.vertices) >= 12:
            v_step = max(1, len(hull.vertices) // 350)
            pose_mesh = trimesh.convex.convex_hull(hull.vertices[::v_step])
        if pose_mesh is None:
            pose_mesh = raw_mesh
        stable_mats, _ = trimesh.poses.compute_stable_poses(pose_mesh, n_samples=16)
        for m4 in stable_mats[:10]:
            mats.append(np.asarray(m4[:3, :3], dtype=np.float64))
    except Exception:
        pass

    # 2) Caras más grandes del convex hull 3D alineadas con -Z
    if len(hull.faces) > 0:
        down_vec = np.array([0.0, 0.0, -1.0])
        for f_idx in np.argsort(hull.area_faces)[::-1][:8]:
            rot_4x4 = trimesh.geometry.align_vectors(hull.face_normals[f_idx], down_vec)
            mats.append(np.asarray(rot_4x4[:3, :3], dtype=np.float64))

    # 3) Aristas del Convex Hull 2D en planos YZ (Rx) y XZ (Ry)
    try:
        from scipy.spatial import ConvexHull  # type: ignore[import-not-found]

        if len(pts) >= 6:
            yz_hull = ConvexHull(pts[:, [1, 2]])
            for simplex in yz_hull.simplices:
                v0, v1 = pts[simplex[0], [1, 2]], pts[simplex[1], [1, 2]]
                ang = math.degrees(math.atan2(float(v1[1] - v0[1]), float(v1[0] - v0[0])))
                mats.append(_rot_x_mat(-ang))
                mats.append(_rot_x_mat(180.0 - ang))

            xz_hull = ConvexHull(pts[:, [0, 2]])
            for simplex in xz_hull.simplices:
                v0, v1 = pts[simplex[0], [0, 2]], pts[simplex[1], [0, 2]]
                ang = math.degrees(math.atan2(float(v1[1] - v0[1]), float(v1[0] - v0[0])))
                mats.append(_rot_y_mat(ang))
                mats.append(_rot_y_mat(180.0 + ang))
    except Exception:
        pass

    # 4) Barrido fino de inclinación trasera (-88°..-55°) para apoyo doble cabeza + talones
    for deg_int in range(-88, -54, 2):
        mats.append(_rot_x_mat(float(deg_int)))
    return mats


_ARCHETYPE_ORDER: tuple[str, ...] = (
    "VASE_SPIRAL",
    "LITHOPHANE",
    "PLANAR_OBJECT_OR_BOX",
    "CHARACTER_OR_FACE",
    "MINIATURE_MULTICOLOR",
    "SLENDER_FUNCTIONAL",
    "CURVED_ORGANIC_SHELL",
    "MECHANICAL_OR_TUBULAR",
    "MULTI_OBJECT_BATCH",
    "GENERAL",
)


_ARCHETYPE_PRINTER_TUNING: dict[str, dict[str, Any]] = {
    "ender3_s1_pro": {
        "label": "Ender 3 S1 Pro",
        "vase": {"outer_wall_speed": 40, "outer_wall_line_width": 0.55, "default_acceleration": 1000},
        "planar": {"outer_wall_speed": 50, "top_surface_speed": 40, "default_acceleration": 1200},
        "character": {"outer_wall_speed": 45, "outer_wall_acceleration": 800, "default_acceleration": 1200},
        "curved_shell": {"outer_wall_speed_pla": 45, "outer_wall_speed_petg": 38, "outer_wall_acceleration": 800, "default_acceleration": 1200},
        "mechanical": {"outer_wall_speed": 45, "outer_wall_acceleration": 900, "xy_hole_compensation": 0.10},
        "batch": {"travel_speed": 180},
    },
    "flsun_sr": {
        "label": "FLSUN Super Racer",
        "vase": {"outer_wall_speed": 55, "outer_wall_line_width": 0.60, "default_acceleration": 2000},
        "planar": {"outer_wall_speed": 80, "top_surface_speed": 65, "default_acceleration": 2500},
        "character": {"outer_wall_speed": 65, "outer_wall_acceleration": 1500, "default_acceleration": 2500},
        "curved_shell": {"outer_wall_speed_pla": 65, "outer_wall_speed_petg": 45, "outer_wall_acceleration": 1200, "default_acceleration": 2000},
        "mechanical": {"outer_wall_speed": 70, "outer_wall_acceleration": 1800, "xy_hole_compensation": 0.10},
        "batch": {"travel_speed": 250},
    },
    "flsun_v400": {
        "label": "FLSUN V400",
        "vase": {"outer_wall_speed": 75, "outer_wall_line_width": 0.65, "default_acceleration": 3500},
        "planar": {"outer_wall_speed": 130, "top_surface_speed": 100, "default_acceleration": 5000},
        "character": {"outer_wall_speed": 95, "outer_wall_acceleration": 2500, "default_acceleration": 4500},
        "curved_shell": {"outer_wall_speed_pla": 85, "outer_wall_speed_petg": 55, "outer_wall_acceleration": 2000, "default_acceleration": 3800},
        "mechanical": {"outer_wall_speed": 110, "outer_wall_acceleration": 3000, "xy_hole_compensation": 0.12},
        "batch": {"travel_speed": 350},
    },
    "creator5_pro": {
        "label": "Creator 5 Pro",
        "vase": {"outer_wall_speed": 85, "outer_wall_line_width": 0.65, "default_acceleration": 4000},
        "planar": {"outer_wall_speed": 160, "top_surface_speed": 120, "default_acceleration": 6000},
        "character": {"outer_wall_speed": 60, "outer_wall_acceleration": 1800, "default_acceleration": 3000},
        "curved_shell": {"outer_wall_speed_pla": 90, "outer_wall_speed_petg": 60, "outer_wall_acceleration": 2000, "default_acceleration": 4000},
        "mechanical": {"outer_wall_speed": 120, "outer_wall_acceleration": 3500, "xy_hole_compensation": 0.10},
        "batch": {"travel_speed": 500},
    },
    "flsun_t1_pro": {
        "label": "FLSUN T1 Pro",
        "vase": {"outer_wall_speed": 100, "outer_wall_line_width": 0.65, "default_acceleration": 5000},
        "planar": {"outer_wall_speed": 200, "top_surface_speed": 140, "default_acceleration": 8000},
        "character": {"outer_wall_speed": 95, "outer_wall_acceleration": 3000, "default_acceleration": 5000},
        "curved_shell": {"outer_wall_speed_pla": 100, "outer_wall_speed_petg": 70, "outer_wall_acceleration": 2500, "default_acceleration": 4500},
        "mechanical": {"outer_wall_speed": 140, "outer_wall_acceleration": 4000, "xy_hole_compensation": 0.12},
        "batch": {"travel_speed": 500},
    },
}


def _resolve_profile_id_for_recipe(printer_id: str | None) -> str:
    if not printer_id:
        return "creator5_pro"
    try:
        from app.config import get_printer_config

        pid = get_printer_config(printer_id).profile_id
        if pid in _ARCHETYPE_PRINTER_TUNING:
            return pid
    except Exception:
        pass
    low = str(printer_id).lower()
    for key in _ARCHETYPE_PRINTER_TUNING:
        if key in low:
            return key
    return "creator5_pro"


def build_recipe_for_archetype(
    archetype: str,
    *,
    printer_id: str | None = None,
    has_front_relief: bool = False,
    reason: str = "",
    confidence: float = 0.88,
    material: str = "pla",
    suggested_rotation: dict[str, float] | None = None,
    is_multicolor: bool = False,
) -> SuggestedRecipeInfo:
    """Construye la receta oficial de parámetros adaptada a la impresora activa."""
    from app.config import LITHOPHANE_MACHINE_PROFILES

    arch = archetype if archetype in _ARCHETYPE_ORDER else "GENERAL"
    profile_id = _resolve_profile_id_for_recipe(printer_id)
    pt = _ARCHETYPE_PRINTER_TUNING.get(profile_id, _ARCHETYPE_PRINTER_TUNING["creator5_pro"])
    m_label = str(pt["label"])

    if arch == "VASE_SPIRAL":
        v = pt["vase"]
        return SuggestedRecipeInfo(
            archetype="VASE_SPIRAL",
            label="Vaso / Espiral",
            description=(
                f"[{m_label}] Modo espiral continuo (1 pared, 0% relleno, sin tapa ni soportes, "
                f"pared {v['outer_wall_line_width']} mm a {v['outer_wall_speed']} mm/s, acel. {v['default_acceleration']} mm/s²)."
            ),
            params={
                "spiral_mode": True,
                "smooth_spiral": True,
                "wall_loops": 1,
                "top_shell_layers": 0,
                "sparse_infill_density": 0,
                "enable_support": False,
                "outer_wall_line_width": v["outer_wall_line_width"],
                "outer_wall_speed": v["outer_wall_speed"],
                "default_acceleration": v["default_acceleration"],
            },
            confidence=confidence,
            reason=reason or "Geometría tubular hueca o vaso sin tapa superior.",
        )
    if arch == "LITHOPHANE":
        litho = LITHOPHANE_MACHINE_PROFILES.get(profile_id, LITHOPHANE_MACHINE_PROFILES["flsun_t1_pro"])
        litho_params: dict[str, Any] = {
            "sparse_infill_density": 99,
            "layer_height": 0.12,
            "wall_generator": "arachne",
            "brim_type": "outer_only",
            "brim_width": 12,
            "outer_wall_speed": int(litho["outer_wall_speed"]),
            "inner_wall_speed": int(litho["inner_wall_speed"]),
            "sparse_infill_speed": int(litho["sparse_infill_speed"]),
            "top_surface_speed": int(litho["top_surface_speed"]),
            "default_acceleration": int(litho["default_acceleration"]),
            "outer_wall_acceleration": int(litho["outer_wall_acceleration"]),
        }
        if "default_jerk" in litho:
            litho_params["default_jerk"] = int(litho["default_jerk"])
        return SuggestedRecipeInfo(
            archetype="LITHOPHANE",
            label="Litofanía",
            description=(
                f"[{m_label}] Alta definición vertical (0.12 mm, 99% relleno, Arachne, brim 12 mm, "
                f"pared ext. {litho['outer_wall_speed']} mm/s, acel. {litho['default_acceleration']} mm/s²)."
            ),
            params=litho_params,
            suggested_rotation={"rot_x": 90.0, "rot_y": 0.0, "rot_z": 0.0},
            confidence=confidence,
            reason=reason or "Placa delgada de alto detalle apta para litofanía vertical.",
        )
    if arch == "PLANAR_OBJECT_OR_BOX":
        pl = pt["planar"]
        params: dict[str, Any] = {
            "only_one_wall_top": True,
            "top_surface_pattern": "monotonicline",
            "elefant_foot_compensation": 0.15,
            "outer_wall_speed": pl["outer_wall_speed"],
            "top_surface_speed": pl["top_surface_speed"],
            "default_acceleration": pl["default_acceleration"],
        }
        rot: dict[str, float] | None = None
        if has_front_relief:
            params["support_on_build_plate_only"] = True
            params["brim_width"] = 10
            rot = {"rot_x": 30.0, "rot_y": 0.0, "rot_z": 0.0}
        return SuggestedRecipeInfo(
            archetype="PLANAR_OBJECT_OR_BOX",
            label="Tapa / Relieve plano",
            description=(
                f"[{m_label}] Superficie limpia (1 pared en techo, monotonicline, pared {pl['outer_wall_speed']} mm/s, "
                f"techo {pl['top_surface_speed']} mm/s"
                + (", inclinación 30° + brim 10 mm)." if has_front_relief else ").")
            ),
            params=params,
            suggested_rotation=rot,
            confidence=confidence,
            reason=reason or "Geometría plana o caja con caras dominantes.",
        )
    if arch == "MINIATURE_MULTICOLOR":
        mat_low = (material or "pla").strip().lower()
        is_petg = mat_low == "petg"
        mm_ow = 32 if is_petg else 42
        mm_z = 0.28 if is_petg else 0.24
        mm_params: dict[str, Any] = {
            "layer_height": 0.12,
            "wall_generator": "arachne",
            "wall_loops": 4,
            "outer_wall_line_width": 0.32,
            "line_width": 0.34,
            "min_wall_width": 35,
            "min_feature_size": 8,
            "detect_thin_wall": True,
            "resolution": 0.006,
            "mmu_segmented_region_max_width": 0,
            "seam_position": "back",
            "wall_sequence": "inner-outer",
            "support_type": "tree(auto)",
            "support_style": "organic",
            "support_on_build_plate_only": True,
            "support_top_z_distance": mm_z,
            "support_filament": 0,
            "brim_type": "outer_only",
            "brim_width": 8,
            "slow_down_for_layer_cooling": True,
            "slow_down_layer_time": 10,
            "slow_down_min_speed": 12,
            "small_perimeter_speed": 35,
            "outer_wall_speed": mm_ow,
            "inner_wall_speed": 65,
            "flush_into_infill": False,
            "prime_tower_width": 20,
            "prime_volume": 8,
        }
        if is_petg:
            mm_params["nozzle_temp"] = 232
            mm_params["nozzle_temp_initial_layer"] = 236
        return SuggestedRecipeInfo(
            archetype="MINIATURE_MULTICOLOR",
            label="Miniatura Multicolor",
            description=(
                f"[{m_label} · {mat_low.upper()}] Capa 0.12 mm, Arachne, 4 paredes, "
                f"pared ext. {mm_ow} mm/s, torre 20 mm / 8 mm³ sin purga en relleno, "
                f"soportes árbol solo en cama (Z={mm_z:.2f} mm), brim 8 mm"
                + (", PETG 232°C/236°C." if is_petg else ".")
            ),
            params=mm_params,
            suggested_rotation=None,
            confidence=confidence,
            reason=reason or "Miniatura multicolor con rostro (≤65 mm).",
        )
    if arch == "SLENDER_FUNCTIONAL":
        mat_low = (material or "pla").strip().lower()
        sf_z = 0.28 if mat_low == "petg" else 0.24
        sf_ow = 42 if mat_low == "petg" else 50
        sf_params: dict[str, Any] = {
            "layer_height": 0.12,
            "wall_generator": "arachne",
            "wall_loops": 4,
            "support_type": "tree(auto)",
            "support_style": "organic",
            "support_on_build_plate_only": True,
            "support_top_z_distance": sf_z,
            "support_object_xy_distance": 0.80,
            "brim_type": "outer_only",
            "brim_width": 5,
            "outer_wall_speed": sf_ow,
            "slow_down_for_layer_cooling": True,
            "slow_down_layer_time": 10,
        }
        if mat_low in ("pla", "pla+"):
            sf_params["nozzle_temp"] = 210
            sf_params["nozzle_temp_initial_layer"] = 215
        return SuggestedRecipeInfo(
            archetype="SLENDER_FUNCTIONAL",
            label="Pieza Funcional Esbelta",
            description=(
                f"[{m_label} · {mat_low.upper()}] Orientación plana longitudinal, capa 0.12 mm, "
                f"4 paredes, soportes árbol solo en cama (Z={sf_z:.2f} mm, XY=0.80 mm), brim 5 mm"
                + (", PLA 210°C/215°C." if mat_low in ("pla", "pla+") else ".")
            ),
            params=sf_params,
            suggested_rotation=suggested_rotation,
            confidence=confidence,
            reason=reason or "Pieza pequeña y esbelta: imprimir acostada para máxima resistencia y enfriamiento.",
        )
    if arch == "CHARACTER_OR_FACE":
        ch = pt["character"]
        mat_low = (material or "pla").strip().lower()
        ch_ow = (
            min(int(ch["outer_wall_speed"]), 35 if mat_low == "tpe" else 42)
            if mat_low in ("petg", "tpu", "tpe")
            else int(ch["outer_wall_speed"])
        )
        ch_accel = min(int(ch["outer_wall_acceleration"]), 1400) if mat_low in ("petg", "tpu", "tpe") else int(ch["outer_wall_acceleration"])
        ch_z = 0.28 if mat_low == "petg" else 0.24
        return SuggestedRecipeInfo(
            archetype="CHARACTER_OR_FACE",
            label="Busto / Mascota / Figura",
            description=(
                f"[{m_label} · {mat_low.upper()}] Costura trasera oculta, árbol en cama (Z={ch_z:.2f} mm), "
                f"enfriamiento por capa, pared {ch_ow} mm/s y acel. ext. {ch_accel} mm/s²."
            ),
            params={
                "seam_position": "back",
                "support_type": "tree(auto)",
                "support_on_build_plate_only": True,
                "support_top_z_distance": ch_z,
                "slow_down_for_layer_cooling": True,
                "slow_down_layer_time": 10 if mat_low in ("petg", "tpu", "tpe") else 8,
                "small_perimeter_speed": 35 if mat_low in ("petg", "tpu", "tpe") else 45,
                "wall_generator": "arachne",
                "min_wall_width": 55,
                "min_feature_size": 18,
                "detect_thin_wall": True,
                "ensure_vertical_shell_thickness": True,
                "outer_wall_speed": ch_ow,
                "outer_wall_acceleration": ch_accel,
                "default_acceleration": ch["default_acceleration"],
            },
            confidence=confidence,
            reason=reason or "Figura orgánica, busto o personaje multicolor.",
        )
    if arch == "CURVED_ORGANIC_SHELL":
        cs = pt["curved_shell"]
        mat_low = (material or "pla").strip().lower()
        is_petg = mat_low == "petg"
        if is_petg:
            ow_speed = int(cs["outer_wall_speed_petg"])
            min_lh = 0.10
            max_lh = 0.20
            oh1, oh2, oh3, oh4 = 40, 25, 15, 10
            fan_min, fan_max = 30, 45
            oh_fan, br_fan = 95, 100
            layer_time, min_spd = 12, 10
            sup_z, sup_xy, sup_if_layers, sup_if_sp = 0.28, 0.65, 3, 0.40
        elif mat_low in ("tpu", "tpe"):
            ow_speed = 35
            min_lh = 0.16
            max_lh = 0.24
            oh1, oh2, oh3, oh4 = 25, 20, 15, 10
            fan_min, fan_max = 80, 100
            oh_fan, br_fan = 100, 100
            layer_time, min_spd = 10, 10
            sup_z = 0.34 if mat_low == "tpe" else 0.32
            sup_xy, sup_if_layers, sup_if_sp = 0.80, 2, 0.50
        else:
            ow_speed = int(cs["outer_wall_speed_pla"])
            min_lh = 0.08 if mat_low == "pla" else 0.12
            max_lh = 0.20
            oh1, oh2, oh3, oh4 = 55, 35, 20, 12
            fan_min = 75 if mat_low == "pla" else 25
            fan_max = 100 if mat_low == "pla" else 40
            oh_fan = 100 if mat_low == "pla" else 60
            br_fan = 100 if mat_low == "pla" else 60
            layer_time, min_spd = 8, 12
            sup_z = 0.20 if mat_low == "pla" else 0.24
            sup_xy, sup_if_layers, sup_if_sp = 0.55, 3, 0.20

        mat_label = mat_low.upper()
        return SuggestedRecipeInfo(
            archetype="CURVED_ORGANIC_SHELL",
            label="Esfera / Carcasa Curva",
            description=(
                f"[{m_label} · {mat_label}] Capa adaptativa ({min_lh:.2f}–{max_lh:.2f} mm), "
                f"voladizos progresivos ({oh1}/{oh2}/{oh3}/{oh4} mm/s), fan voladizos {oh_fan}%, "
                f"cuna árbol solo en cama (28°) y brim 6 mm sin balsa."
            ),
            params={
                "layer_height": 0.16,
                "adaptive_layer_height": True,
                "min_layer_height": min_lh,
                "max_layer_height": max_lh,
                "wall_generator": "arachne",
                "detect_overhang_wall": True,
                "wall_sequence": "inner-outer",
                "seam_position": "back",
                "outer_wall_speed": ow_speed,
                "outer_wall_acceleration": int(cs["outer_wall_acceleration"]),
                "default_acceleration": int(cs["default_acceleration"]),
                "enable_overhang_speed": True,
                "overhang_1_4_speed": oh1,
                "overhang_2_4_speed": oh2,
                "overhang_3_4_speed": oh3,
                "overhang_4_4_speed": oh4,
                "fan_min_speed": fan_min,
                "fan_max_speed": fan_max,
                "overhang_fan_speed": oh_fan,
                "bridge_fan_speed": br_fan,
                "slow_down_for_layer_cooling": True,
                "slow_down_layer_time": layer_time,
                "slow_down_min_speed": min_spd,
                "enable_support": True,
                "support_type": "tree(auto)",
                "support_style": "organic",
                "support_on_build_plate_only": True,
                "dont_support_bridges": True,
                "support_threshold_angle": 28,
                "support_top_z_distance": sup_z,
                "support_interface_top_layers": sup_if_layers,
                "support_interface_spacing": sup_if_sp,
                "support_object_xy_distance": sup_xy,
                "brim_type": "outer_only",
                "brim_width": 6,
                "raft_layers": 0,
            },
            suggested_rotation=suggested_rotation,
            confidence=confidence,
            reason=reason or "Carcasa o esfera orgánica curva sin base plana dominante.",
        )
    if arch == "MECHANICAL_OR_TUBULAR":
        mc = pt["mechanical"]
        return SuggestedRecipeInfo(
            archetype="MECHANICAL_OR_TUBULAR",
            label="Pieza mecánica / Encastre",
            description=(
                f"[{m_label}] Pared precisa, arcos G2/G3, comp. agujeros +{mc['xy_hole_compensation']:.2f} mm, "
                f"pared {mc['outer_wall_speed']} mm/s y árbol solo en cama (protege encastres)."
            ),
            params={
                "precise_outer_wall": True,
                "enable_arc_fitting": True,
                "xy_hole_compensation": mc["xy_hole_compensation"],
                "outer_wall_speed": mc["outer_wall_speed"],
                "outer_wall_acceleration": mc["outer_wall_acceleration"],
                "support_type": "tree(auto)",
                "support_style": "organic",
                "support_on_build_plate_only": True,
            },
            confidence=confidence,
            reason=reason or "Pieza técnica, cilíndrica o de encastre dimensional.",
        )
    if arch == "MULTI_OBJECT_BATCH":
        ba = pt["batch"]
        seq_mode = "by layer" if is_multicolor else "by_object"
        seq_desc = (
            "Impresión por capas (compatible con torre de purga multicolor)"
            if is_multicolor
            else f"Impresión secuencial por objeto (by_object)"
        )
        return SuggestedRecipeInfo(
            archetype="MULTI_OBJECT_BATCH",
            label="Lote de varias piezas",
            description=(
                f"[{m_label}] {seq_desc} con viajes a {ba['travel_speed']} mm/s."
            ),
            params={
                "print_sequence": seq_mode,
                "travel_speed": ba["travel_speed"],
            },
            confidence=confidence,
            reason=reason or "Múltiples piezas independientes detectadas en el plato.",
        )
    return SuggestedRecipeInfo(
        archetype="GENERAL",
        label="Estándar",
        description=f"[{m_label}] Mantiene los valores base calibrados de la impresora activa.",
        params={},
        confidence=1.0,
        reason=reason or "Pieza general estándar.",
    )


def get_available_recipes(
    *,
    printer_id: str | None = None,
    has_front_relief: bool = False,
    material: str = "pla",
    is_multicolor: bool = False,
) -> list[SuggestedRecipeInfo]:
    """Devuelve el catálogo completo de recetas adaptado a la impresora y material activos."""
    return [
        build_recipe_for_archetype(
            arch,
            printer_id=printer_id,
            has_front_relief=has_front_relief,
            material=material,
            is_multicolor=is_multicolor,
        )
        for arch in _ARCHETYPE_ORDER
    ]


def _detect_concave_cavity_info(eval_mesh: trimesh.Trimesh) -> tuple[float, list[float] | None]:
    """Detecta caras cóncavas internas (agujeros/sockets) y devuelve (% área, dirección promedio)."""
    try:
        normals = np.asarray(eval_mesh.face_normals, dtype=np.float64)
        areas = np.asarray(eval_mesh.area_faces, dtype=np.float64)
        centers = np.asarray(eval_mesh.triangles_center, dtype=np.float64)
        total_area = float(areas.sum()) or 1.0
        if len(centers) < 20:
            return (0.0, None)

        centroid = centers.mean(axis=0)
        dirs = centers - centroid
        norms = np.linalg.norm(dirs, axis=1, keepdims=True)
        valid = norms[:, 0] > 1e-6
        if not np.any(valid):
            return (0.0, None)

        dirs_n = np.zeros_like(dirs)
        dirs_n[valid] = dirs[valid] / norms[valid]
        inward_dot = np.sum(normals * dirs_n, axis=1)
        inw_mask = valid & (inward_dot < -0.15)
        concave_area_pct = float(areas[inw_mask].sum()) / total_area * 100.0
        if concave_area_pct < 0.5:
            return (round(concave_area_pct, 2), None)

        w = areas[inw_mask]
        avg_dir = (dirs_n[inw_mask] * w[:, None]).sum(axis=0)
        dir_norm = float(np.linalg.norm(avg_dir))
        if dir_norm < 1e-6:
            return (round(concave_area_pct, 2), None)
        unit = avg_dir / dir_norm
        return (
            round(concave_area_pct, 2),
            [round(float(unit[0]), 4), round(float(unit[1]), 4), round(float(unit[2]), 4)],
        )
    except Exception:
        return (0.0, None)


def _classify_mesh_geometry(
    eval_mesh: trimesh.Trimesh,
    extracted_parts: list[tuple[Any, trimesh.Trimesh]],
    is_3mf: bool,
    is_multicolor: bool,
    model_path_stem: str,
    scale_factor: float = 1.0,
) -> dict[str, Any]:
    """Clasifica la geometría en PLANAR_OBJECT_OR_BOX, CHARACTER_OR_FACE,
    MECHANICAL_OR_TUBULAR o GENERAL para orientación semántica inteligente.

    Retorna:
      category, aesthetic_face_normal, aesthetic_face_area_pct,
      back_face_normal, semantic_summary, aesthetic_badge
    """
    try:
        normals = np.asarray(eval_mesh.face_normals, dtype=np.float64)
        areas = np.asarray(eval_mesh.area_faces, dtype=np.float64)
        total_area = float(areas.sum()) or 1.0

        bounds = eval_mesh.bounds
        extents = (bounds[1] - bounds[0]) * scale_factor
        sorted_ext = np.sort(extents)
        thin_ratio = float(sorted_ext[0]) / max(float(sorted_ext[2]), 1e-6)
        mid_ratio = float(sorted_ext[1]) / max(float(sorted_ext[2]), 1e-6)

        FACE_AXES: list[tuple[str, np.ndarray]] = [
            ("+X", np.array([1.0, 0.0, 0.0])),
            ("-X", np.array([-1.0, 0.0, 0.0])),
            ("+Y", np.array([0.0, 1.0, 0.0])),
            ("-Y", np.array([0.0, -1.0, 0.0])),
            ("+Z", np.array([0.0, 0.0, 1.0])),
            ("-Z", np.array([0.0, 0.0, -1.0])),
        ]
        normal_area_pct: dict[str, float] = {}
        for label, axis in FACE_AXES:
            cos_sim = normals @ axis
            mask = cos_sim > 0.7
            normal_area_pct[label] = float(areas[mask].sum()) / total_area

        pairs = [("+X", "-X"), ("+Y", "-Y"), ("+Z", "-Z")]
        max_pair_pct = max(
            normal_area_pct[a] + normal_area_pct[b] for a, b in pairs
        )

        max_ext = float(max(extents))
        mid_ext = float(sorted_ext[1])
        min_ext = float(min(extents))
        is_slender_functional = (
            not is_multicolor
            and max_ext <= 65.0
            and (max_ext / max(mid_ext, 0.5)) >= 2.2
            and (float(extents[0]) * float(extents[1]) < 600.0 or min_ext <= 12.0)
        )

        # PLANAR_OBJECT_OR_BOX: forma plana o par de caras dominante >= 50%
        is_planar = (not is_slender_functional) and ((thin_ratio < 0.30 and mid_ratio < 0.80) or max_pair_pct >= 0.50)

        # MECHANICAL_OR_TUBULAR: simetría radial en sección central
        is_cylindrical = False
        try:
            verts = eval_mesh.vertices
            z_c = float(verts[:, 2].mean())
            z_r = float(verts[:, 2].max()) - float(verts[:, 2].min())
            mid_v = verts[
                (verts[:, 2] > z_c - z_r * 0.1) & (verts[:, 2] < z_c + z_r * 0.1)
            ]
            if len(mid_v) >= 20:
                xy_c = mid_v[:, :2].mean(axis=0)
                radii = np.linalg.norm(mid_v[:, :2] - xy_c, axis=1)
                r_mean = float(radii.mean()) or 1e-6
                r_cv = float(radii.std()) / r_mean
                is_cylindrical = (
                    r_cv < 0.22
                    and float(extents[2]) > max(float(extents[0]), float(extents[1])) * 0.6
                )
        except Exception:
            pass

        # Entropía de distribución de normales
        normal_entropy = 0.0
        try:
            pmf = np.array(list(normal_area_pct.values()))
            pmf = pmf[pmf > 1e-6]
            pmf /= pmf.sum()
            normal_entropy = float(-np.sum(pmf * np.log(pmf + 1e-9)))
        except Exception:
            pass

        char_keywords = (
            "robot", "char", "fig", "head", "bust", "mini", "toy",
            "personaje", "figura", "sheep", "oveja", "cat", "dog",
            "bunny", "dragon", "skull", "face", "rostro", "cara",
            "cuerpo", "body", "mando", "bebe", "baby",
            "cabeza", "torso", "casco", "esfera", "huevo",
        )
        is_character_name = any(tok in model_path_stem.lower() for tok in char_keywords)
        x_sym = 1.0 - abs(normal_area_pct["+X"] - normal_area_pct["-X"]) / max(
            normal_area_pct["+X"] + normal_area_pct["-X"], 1e-6
        )
        y_sym = 1.0 - abs(normal_area_pct["+Y"] - normal_area_pct["-Y"]) / max(
            normal_area_pct["+Y"] + normal_area_pct["-Y"], 1e-6
        )
        is_character = (
            is_character_name
            or (
                is_multicolor
                and not is_planar
                and not is_cylindrical
                and normal_entropy > 1.5
            )
            or (
                normal_entropy > 1.6
                and max(x_sym, y_sym) > 0.75
                and not is_planar
                and not is_cylindrical
            )
        )

        hull_vol_ratio = 0.0
        try:
            hull_v = abs(float(eval_mesh.convex_hull.volume))
            if hull_v > 1e-6:
                hull_vol_ratio = abs(float(eval_mesh.volume)) / hull_v
        except Exception:
            hull_vol_ratio = 0.0

        bottom_flat_area_mm2 = 0.0
        try:
            z_min_m = float(eval_mesh.vertices[:, 2].min()) * scale_factor
            centers_z_m = eval_mesh.triangles_center[:, 2] * scale_factor
            bot_mask_m = (centers_z_m <= z_min_m + 0.45) & (normals[:, 2] < -0.85)
            bottom_flat_area_mm2 = float(areas[bot_mask_m].sum()) * (scale_factor ** 2)
        except Exception:
            bottom_flat_area_mm2 = 0.0

        xy_proj_area = float(extents[0] * extents[1])
        concave_area_pct, cavity_normal = _detect_concave_cavity_info(eval_mesh)

        aesthetic_face_normal: list[float] | None = None
        aesthetic_face_area_pct: float = 0.0
        back_face_normal: list[float] | None = None

        FACE_AXES_DICT = dict(FACE_AXES)
        OPP = {"+X": "-X", "-X": "+X", "+Y": "-Y", "-Y": "+Y", "+Z": "-Z", "-Z": "+Z"}

        if is_planar:
            # Cara con más triángulos finos = cara estética (frontal/decorada)
            best_dir: str | None = None
            best_fine_pct: float = -1.0
            for label, axis in FACE_AXES:
                cos_sim = normals @ axis
                mask = cos_sim > 0.7
                if not np.any(mask):
                    continue
                face_areas_here = areas[mask]
                q25 = float(np.percentile(face_areas_here, 25))
                fine_ratio = float(np.sum(face_areas_here <= q25)) / max(len(face_areas_here), 1)
                # Penalizar cara de cama (-Z) como estética
                z_penalty = 0.5 if label == "-Z" else 1.0
                if fine_ratio * z_penalty > best_fine_pct:
                    best_fine_pct = fine_ratio * z_penalty
                    best_dir = label
            if best_dir is not None:
                v = FACE_AXES_DICT[best_dir]
                aesthetic_face_normal = [round(float(v[0]), 3), round(float(v[1]), 3), round(float(v[2]), 3)]
                aesthetic_face_area_pct = round(normal_area_pct[best_dir] * 100.0, 1)
                opp_dir = OPP.get(best_dir, "-Z")
                v2 = FACE_AXES_DICT[opp_dir]
                back_face_normal = [round(float(v2[0]), 3), round(float(v2[1]), 3), round(float(v2[2]), 3)]

        elif is_character:
            hero = _detect_hero_face_normal(eval_mesh, extracted_parts, is_3mf)
            if hero is not None:
                aesthetic_face_normal = hero
                aesthetic_face_area_pct = 25.0

        # Ajustar aesthetic_face_area_pct con partes de detalle multicolor
        if is_multicolor and len(extracted_parts) > 1:
            try:
                total_a = float(np.asarray(eval_mesh.area_faces).sum()) or 1.0
                detail_area = sum(
                    float(np.asarray(pm.area_faces).sum())
                    for _, pm in extracted_parts
                    if 0.001 * total_a <= float(np.asarray(pm.area_faces).sum()) <= 0.18 * total_a
                )
                aesthetic_face_area_pct = max(aesthetic_face_area_pct, round(detail_area / total_a * 100.0, 1))
            except Exception:
                pass

        stem_low = (model_path_stem or "").lower()
        is_vase = (
            is_cylindrical
            and not is_multicolor
            and (
                any(tok in stem_low for tok in ("vase", "vaso", "jarron", "espiral", "spiral", "maceta", "planter"))
                or (normal_area_pct["+Z"] < 0.08 and float(extents[2]) >= 35.0)
            )
        )
        is_litho = any(tok in stem_low for tok in ("litho", "litofan", "litofania")) or (
            is_planar
            and thin_ratio < 0.12
            and float(sorted_ext[0]) <= 8.0
            and float(sorted_ext[2]) >= 50.0
            and len(eval_mesh.faces) >= 40000
        )
        is_batch = (
            len(extracted_parts) >= 3
            and not is_multicolor
            and not is_character
            and not is_vase
            and not is_litho
        )
        is_curved_shell = (
            not is_planar
            and not is_cylindrical
            and not is_vase
            and not is_litho
            and not is_batch
            and normal_entropy >= 1.55
            and hull_vol_ratio >= 0.78
            and bottom_flat_area_mm2 < max(120.0, xy_proj_area * 0.05)
        )
        has_front_relief = bool(is_multicolor or aesthetic_face_area_pct >= 10.0)
        suggested_rot_cls: dict[str, float] | None = None

        is_miniature_multicolor = (
            is_multicolor
            and not is_vase
            and not is_litho
            and float(extents[2]) <= 65.0
            and max_ext <= 75.0
        )

        if is_vase:
            category = "VASE_SPIRAL"
            semantic_summary = f"Vaso o recipiente hueco ({round(float(extents[2]), 1)} mm altura)"
            aesthetic_badge = "Modo Espiral sugerido"
        elif is_litho:
            category = "LITHOPHANE"
            semantic_summary = f"Litofanía / relieve fino ({round(float(sorted_ext[0]), 1)} mm espesor)"
            aesthetic_badge = "Litofanía 99% · 0.12 mm"
        elif is_batch:
            category = "MULTI_OBJECT_BATCH"
            semantic_summary = f"Lote de {len(extracted_parts)} piezas independientes"
            aesthetic_badge = "Impresión por objeto"
        elif is_slender_functional and not is_cylindrical:
            category = "SLENDER_FUNCTIONAL"
            if float(extents[2]) >= max(float(extents[0]), float(extents[1])) * 1.4:
                suggested_rot_cls = {"rot_x": 90.0, "rot_y": 0.0, "rot_z": 0.0}
            semantic_summary = (
                f"Pieza funcional esbelta "
                f"({round(float(extents[0]), 1)}×{round(float(extents[1]), 1)}×{round(float(extents[2]), 1)} mm)"
            )
            aesthetic_badge = "Acostada plana · Soportes solo cama"
        elif is_cylindrical:
            category = "MECHANICAL_OR_TUBULAR"
            semantic_summary = (
                f"Pieza cilíndrica o tubular "
                f"(simetría radial, relación Z={round(float(extents[2]) / max(float(extents[0]), float(extents[1])), 1)}x)"
            )
            aesthetic_badge = "Cara exterior · Sin restricción de frente"
        elif is_planar:
            category = "PLANAR_OBJECT_OR_BOX"
            if thin_ratio < 0.15:
                semantic_summary = f"Placa o tapa plana (ratio={round(thin_ratio, 2)})"
            else:
                semantic_summary = (
                    f"Carcasa o cuadro (par dominante {round(max_pair_pct * 100.0, 0):.0f}%)"
                )
            aesthetic_badge = "Cara decorada hacia arriba (protected)" if aesthetic_face_normal else "Cara plana"
        elif is_miniature_multicolor:
            category = "MINIATURE_MULTICOLOR"
            if aesthetic_face_normal is None:
                hero_mm = _detect_hero_face_normal(eval_mesh, extracted_parts, is_3mf)
                if hero_mm is not None:
                    aesthetic_face_normal = hero_mm
                    aesthetic_face_area_pct = max(aesthetic_face_area_pct, 25.0)
            semantic_summary = (
                f"Miniatura multicolor "
                f"({round(float(extents[0]), 1)}×{round(float(extents[1]), 1)}×{round(float(extents[2]), 1)} mm)"
            )
            aesthetic_badge = "Vertical 0° · Anti-ooze rostro (protected)"
        elif is_curved_shell:
            category = "CURVED_ORGANIC_SHELL"
            if cavity_normal is not None:
                aesthetic_face_normal = cavity_normal
                aesthetic_face_area_pct = max(aesthetic_face_area_pct, round(concave_area_pct, 1))
            elif aesthetic_face_normal is None:
                hero_fb = _detect_hero_face_normal(eval_mesh, extracted_parts, is_3mf)
                if hero_fb is not None:
                    aesthetic_face_normal = hero_fb
                    aesthetic_face_area_pct = max(aesthetic_face_area_pct, 25.0)

            cav_ref = np.array(aesthetic_face_normal, dtype=np.float64) if aesthetic_face_normal is not None else None
            rot_cands = [
                (0.0, 0.0, 0.0, np.eye(3)),
                (-90.0, 0.0, 0.0, _rot_x_mat(-90.0)),
                (90.0, 0.0, 0.0, _rot_x_mat(90.0)),
                (0.0, -90.0, 0.0, _rot_y_mat(-90.0)),
                (0.0, 90.0, 0.0, _rot_y_mat(90.0)),
                (-45.0, 0.0, 0.0, _rot_x_mat(-45.0)),
            ]
            best_cand_key: tuple[int, float, float] | None = None
            verts_scaled = np.asarray(eval_mesh.vertices, dtype=np.float64) * scale_factor
            centers_scaled = np.asarray(eval_mesh.triangles_center, dtype=np.float64) * scale_factor
            for rx_c, ry_c, rz_c, r_c in rot_cands:
                rot_cz_c = centers_scaled @ r_c[2, :].T
                rot_n_c = normals @ r_c.T
                z_min_c = float((verts_scaled @ r_c[2, :].T).min())
                contact_c = float(areas[(rot_cz_c - z_min_c <= 0.4) & (rot_n_c[:, 2] < -0.5)].sum()) * (scale_factor ** 2)
                cav_up = 1 if (cav_ref is not None and float((r_c @ cav_ref)[2]) >= 0.5) else 0
                if cav_ref is not None and float((r_c @ cav_ref)[2]) < -0.1:
                    continue
                cand_key = (cav_up, contact_c, -float((verts_scaled @ r_c[2, :].T).max() - z_min_c))
                if best_cand_key is None or cand_key > best_cand_key:
                    best_cand_key = cand_key
                    suggested_rot_cls = {"rot_x": rx_c, "rot_y": ry_c, "rot_z": rz_c}

            semantic_summary = (
                f"Esfera o carcasa curva ({round(float(extents[0]), 1)}×{round(float(extents[1]), 1)}×{round(float(extents[2]), 1)} mm"
                + (f", cavidades={concave_area_pct:.1f}%" if concave_area_pct >= 0.5 else "")
                + ")"
            )
            aesthetic_badge = "Cavidades protegidas (+Z) · Cuna curva (protected)"
        elif is_character:
            category = "CHARACTER_OR_FACE"
            semantic_summary = (
                f"Personaje o figura "
                f"(entropía={round(normal_entropy, 2)}, multicolor={is_multicolor})"
            )
            aesthetic_badge = "Frente protegido · Soportes en espalda (protected)"
        else:
            category = "GENERAL"
            semantic_summary = (
                f"Pieza general "
                f"({round(float(extents[0]), 1)}×{round(float(extents[1]), 1)}×{round(float(extents[2]), 1)} mm)"
            )
            aesthetic_badge = ""

        detected_recipe = build_recipe_for_archetype(
            category,
            has_front_relief=has_front_relief,
            reason=semantic_summary,
            suggested_rotation=suggested_rot_cls,
            is_multicolor=is_multicolor,
        )

        return {
            "category": category,
            "aesthetic_face_normal": aesthetic_face_normal,
            "aesthetic_face_area_pct": aesthetic_face_area_pct,
            "back_face_normal": back_face_normal,
            "cavity_normal": cavity_normal,
            "concave_area_pct": concave_area_pct,
            "semantic_summary": semantic_summary,
            "aesthetic_badge": aesthetic_badge,
            "has_front_relief": has_front_relief,
            "detected_recipe": detected_recipe,
        }
    except Exception:
        return {
            "category": "GENERAL",
            "aesthetic_face_normal": None,
            "aesthetic_face_area_pct": 0.0,
            "back_face_normal": None,
            "semantic_summary": "",
            "aesthetic_badge": "",
        }


def _detect_hero_face_normal(
    raw_mesh: trimesh.Trimesh,
    extracted_parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    is_3mf: bool,
) -> list[float] | None:
    """Detecta el vector normal de la zona frontal/rostro por concentración de detalle fino y cambios de color .3mf."""
    try:
        areas = np.asarray(raw_mesh.area_faces, dtype=np.float64)
        centers = np.asarray(raw_mesh.triangles_center, dtype=np.float64)
        normals = np.asarray(raw_mesh.face_normals, dtype=np.float64)
        if len(areas) < 50:
            return None

        mesh_center = centers.mean(axis=0)
        q25 = float(np.percentile(areas, 25))
        fine_mask = areas <= max(q25, 1e-6)
        if not np.any(fine_mask):
            return None

        # Ponderar triángulos pequeños y su dirección desde el centroide + normal superficial
        fine_dirs = centers[fine_mask] - mesh_center
        fine_norms = np.linalg.norm(fine_dirs, axis=1, keepdims=True)
        valid = (fine_norms[:, 0] > 1e-3)
        if not np.any(valid):
            return None

        unit_dirs = fine_dirs[valid] / fine_norms[valid]
        w = 1.0 / (areas[fine_mask][valid] + 1e-4)
        # Refuerzo con normales orientadas hacia afuera
        dir_vec = ((unit_dirs * 0.65 + normals[fine_mask][valid] * 0.35) * w[:, None]).sum(axis=0)

        # Si es .3mf con múltiples partes (ej. ojos, boca, emblemas pequeños), reforzar hacia esas partes
        if is_3mf and len(extracted_parts) > 1:
            total_area = float(areas.sum()) or 1.0
            for _, p_mesh in extracted_parts:
                p_area = float(np.asarray(p_mesh.area_faces).sum())
                if 0.0005 * total_area <= p_area <= 0.22 * total_area:
                    p_center = np.asarray(p_mesh.triangles_center).mean(axis=0)
                    p_dir = p_center - mesh_center
                    p_norm = float(np.linalg.norm(p_dir))
                    if p_norm > 1e-3:
                        dir_vec += (p_dir / p_norm) * (float(w.sum()) * 0.35)

        vec_norm = float(np.linalg.norm(dir_vec))
        if vec_norm < 1e-6:
            return None
        hero = dir_vec / vec_norm
        return [round(float(hero[0]), 4), round(float(hero[1]), 4), round(float(hero[2]), 4)]
    except Exception:
        return None


def evaluate_orientation_candidates(
    model_path: Path,
    printer: PrinterConfig,
    mesh_id: str,
    scale_percent: float = 100.0,
) -> dict[str, Any]:
    """Evalúa 5 orientaciones clave sobre la malla STL/3MF para previsualización en vivo."""
    is_3mf = model_path.suffix.lower() == ".3mf"
    parts_info: list[MultimaterialPartInfo] = []
    extracted: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    is_multicolor = False
    multicolor_parts_count = 1
    if is_3mf:
        mc_info = inspect_3mf_multicolor_info(model_path)
        extracted = extract_3mf_parts_and_meshes(model_path)
        parts_info = [p for p, _ in extracted]
        multicolor_parts_count = max(len(parts_info), int(mc_info.get("parts_count") or 1))
        is_multicolor = (
            len(parts_info) > 1
            or bool(mc_info.get("has_paint_colors"))
            or bool(mc_info.get("is_multicolor"))
        )
        raw_mesh = (
            extracted[0][1]
            if len(extracted) == 1
            else trimesh.util.concatenate([m for _, m in extracted])
        )
    else:
        raw_mesh = load_raw_mesh(model_path)

    # Aceleración para mallas densas (> 35.000 triángulos, ej. Meshy 500k): simplificar a ~15.000
    eval_mesh = raw_mesh
    if len(raw_mesh.faces) > 35000:
        simplified_mesh = None
        try:
            simplified_mesh = raw_mesh.simplify_quadric_decimation(face_count=15000)
        except Exception:
            simplified_mesh = None
        if simplified_mesh is not None and len(simplified_mesh.faces) >= 500:
            eval_mesh = simplified_mesh
        else:
            sample_idx = np.linspace(0, len(raw_mesh.faces) - 1, 15000, dtype=np.int64)
            eval_mesh = raw_mesh.submesh([sample_idx], append=True)

    raw_mesh_hero = _detect_hero_face_normal(eval_mesh, extracted, is_3mf)
    hero_vec_np = np.array(raw_mesh_hero, dtype=np.float64) if raw_mesh_hero is not None else None
    is_character_like = (
        is_multicolor
        or any(
            tok in model_path.stem.lower()
            for tok in (
                "robot", "char", "fig", "head", "bust", "mini", "toy",
                "personaje", "figura", "sheep", "oveja",
                "cabeza", "torso", "casco", "esfera", "huevo",
            )
        )
    )

    # scale_factor debe estar definido ANTES de _classify_mesh_geometry y _eval_r_mat
    scale_factor = max(0.05, scale_percent / 100.0)

    # Clasificación semántica de la pieza
    geom_class = _classify_mesh_geometry(
        eval_mesh, extracted, is_3mf, is_multicolor, model_path.stem, scale_factor
    )
    object_category = geom_class["category"]
    hero_face_detected = bool(
        hero_vec_np is not None
        and (is_character_like or object_category in ("CHARACTER_OR_FACE", "CURVED_ORGANIC_SHELL"))
    )
    aesthetic_face_normal_raw = geom_class["aesthetic_face_normal"]
    aesthetic_face_np = (
        np.array(aesthetic_face_normal_raw, dtype=np.float64)
        if aesthetic_face_normal_raw is not None
        else None
    )
    cavity_normal_raw = geom_class.get("cavity_normal")
    cavity_vec_np = (
        np.array(cavity_normal_raw, dtype=np.float64)
        if cavity_normal_raw is not None
        else None
    )
    # Para CHARACTER_OR_FACE: usar hero_vec_np como aesthetic si disponible
    if object_category == "CHARACTER_OR_FACE" and hero_vec_np is not None:
        aesthetic_face_np = hero_vec_np
    elif object_category == "CURVED_ORGANIC_SHELL":
        if cavity_vec_np is not None:
            aesthetic_face_np = cavity_vec_np
        elif hero_vec_np is not None and aesthetic_face_np is None:
            aesthetic_face_np = hero_vec_np
    # Umbral: voladizo sobre cara estética = soporte que daña la pieza
    _AESTHETIC_OH_COS = math.cos(math.radians(45.0))

    hull = eval_mesh.convex_hull
    hull_verts = hull.vertices.copy()
    to_origin, _ = trimesh.bounds.oriented_bounds(hull)
    r_obb = to_origin[:3, :3]

    n_faces = len(eval_mesh.faces)
    step = max(1, n_faces // 18000)
    normals_sub = eval_mesh.face_normals[::step].copy()
    areas_sub = eval_mesh.area_faces[::step].copy()
    centers_sub = eval_mesh.triangles_center[::step].copy()
    tot_area = float(areas_sub.sum()) or 1.0

    # scale_factor ya fue inicializado antes de _classify_mesh_geometry
    base_hull = hull_verts * scale_factor
    base_centers = centers_sub * scale_factor
    oh_45_cos = math.cos(math.radians(45.0))

    try:
        raw_vol_cm3 = abs(float(eval_mesh.volume)) * (scale_factor ** 3) / 1000.0
    except Exception:
        raw_vol_cm3 = 0.0
    if raw_vol_cm3 <= 0.1:
        b_ext = (hull_verts.max(axis=0) - hull_verts.min(axis=0)) * scale_factor
        raw_vol_cm3 = float(b_ext[0] * b_ext[1] * b_ext[2]) * 0.25 / 1000.0

    def _eval_r_mat(r_mat: np.ndarray, explicit_euler: tuple[float, float, float] | None = None) -> dict[str, Any]:
        m4 = np.eye(4)
        m4[:3, :3] = r_mat
        # trimesh quaternion_from_matrix devuelve [w, x, y, z] -> convertir a [qx, qy, qz, qw]
        q_wxyz = trimesh.transformations.quaternion_from_matrix(m4)
        quat_xyzw = [
            round(float(q_wxyz[1]), 6),
            round(float(q_wxyz[2]), 6),
            round(float(q_wxyz[3]), 6),
            round(float(q_wxyz[0]), 6),
        ]
        if explicit_euler is not None:
            rx, ry, rz = (_normalize_deg_signed(a) for a in explicit_euler)
        else:
            rx, ry, rz = (
                _normalize_deg_signed(math.degrees(a))
                for a in trimesh.transformations.euler_from_matrix(m4, axes="sxyz")
            )
            # Evitar descomposición redundante 180° / ry / 180° -> simplificar a rotación limpia
            if abs(abs(rx) - 180.0) < 1.0 and abs(abs(rz) - 180.0) < 1.0:
                rx = 0.0
                ry = _normalize_deg_signed(180.0 - ry)
                rz = 0.0

        rot_hull = base_hull @ r_mat.T
        p_min = rot_hull.min(axis=0)
        p_max = rot_hull.max(axis=0)
        ext = p_max - p_min
        dx, dy, dz = float(ext[0]), float(ext[1]), float(ext[2])

        if printer.kinematics == "delta" and printer.diameter_mm is not None:
            max_rad = printer.diameter_mm / 2.0
            xy_c = (p_min[:2] + p_max[:2]) / 2.0
            rad = float(np.linalg.norm(rot_hull[:, :2] - xy_c, axis=1).max())
            fits = rad <= max_rad and dz <= printer.height_mm
        elif printer.bed_mm is not None:
            bx, by, bz = printer.bed_mm
            fits = dx <= bx and dy <= by and dz <= bz
        else:
            fits = True

        rot_n = normals_sub @ r_mat.T
        rot_cz = base_centers @ r_mat[2, :].T
        z_rel = rot_cz - float(rot_cz.min())
        z_bed_rel = rot_cz - float(p_min[2])

        oh_mask = (rot_n[:, 2] < -oh_45_cos) & (z_rel > 0.35)
        oh_ratio = float(areas_sub[oh_mask].sum()) / tot_area

        # Área acumulada de todas las caras coplanares apoyadas en la cama (z <= min_z + 0.4 mm)
        bed_contact_mask = (z_bed_rel <= 0.4) & (rot_n[:, 2] < -0.5)
        base_contact_area_mm2 = float(areas_sub[bed_contact_mask].sum()) * (scale_factor ** 2) * float(step)
        if base_contact_area_mm2 < 1.0:
            bed_pts = rot_hull[rot_hull[:, 2] <= float(p_min[2]) + 0.4]
            if len(bed_pts) >= 3:
                b_ext_2d = bed_pts[:, :2].max(axis=0) - bed_pts[:, :2].min(axis=0)
                base_contact_area_mm2 = max(1.0, float(b_ext_2d[0] * b_ext_2d[1]) * 0.5)
            else:
                base_contact_area_mm2 = 1.0

        is_fixed_bed = printer.kinematics in ("delta", "corexy")
        stability_warning: str | None = None
        if base_contact_area_mm2 < 120.0:
            if is_fixed_bed and base_contact_area_mm2 >= 20.0:
                stability_warning = "Base estrecha · Usar Brim 8 mm"
            else:
                stability_warning = "Base muy pequeña · Requiere Brim/Balsa y Soportes"

        purge_weight = 0.55 if is_multicolor else 0.0
        hero_elev_deg: float | None = None
        hero_penalty = 1.0
        if hero_face_detected and hero_vec_np is not None:
            rot_hero = r_mat @ hero_vec_np
            hero_elev_deg = round(
                math.degrees(math.asin(max(-1.0, min(1.0, float(rot_hero[2]))))),
                1,
            )
            if hero_elev_deg < -8.0:
                # Prohibido: cara mirando hacia abajo (-Z) -> soportes sobre el rostro
                hero_penalty = 9.0
            elif hero_elev_deg > 65.0:
                # Cara casi paralela a la cama (<25° respecto a XY) -> efecto escalera en frente/ojos
                hero_penalty = 1.55
            elif 15.0 <= hero_elev_deg <= 60.0:
                # Ángulo óptimo de personaje (reclinado 20-45° / elevación frontal 45-75°)
                hero_penalty = 0.72

        # Penalización de cara estética: si voladizos caen sobre zona estética → 10x penalidad
        aesthetic_status = "neutral"
        visible_face_support_pct = 0.0
        if aesthetic_face_np is not None:
            rot_aes = r_mat @ aesthetic_face_np
            aes_z = float(rot_aes[2])
            # Cara estética mirando hacia abajo → soportes dañarían la pieza
            if aes_z < -0.3:
                # Medir qué % de voladizos caen en el hemisferio de la cara estética
                rot_n_local = normals_sub @ r_mat.T
                rot_aes_dir = rot_n_local @ aesthetic_face_np  # similitud con cara estética original
                oh_aes_mask = (rot_n_local[:, 2] < -_AESTHETIC_OH_COS) & (rot_aes_dir > 0.4)
                aes_oh_pct = float(areas_sub[oh_aes_mask].sum()) / tot_area * 100.0
                visible_face_support_pct = round(aes_oh_pct, 1)
                if aes_oh_pct > 1.5:
                    hero_penalty = max(hero_penalty, 10.0)   # 10× penalidad
                    aesthetic_status = "exposed"
                else:
                    aesthetic_status = "caution" if aes_z < 0.0 else "neutral"
            elif aes_z > 0.3:
                aesthetic_status = "protected"
            else:
                aesthetic_status = "caution"
            # PLANAR_OBJECT_OR_BOX: nunca boca abajo si cara estética = +Z
            if object_category == "PLANAR_OBJECT_OR_BOX" and aes_z < -0.5:
                hero_penalty = max(hero_penalty, 10.0)
                aesthetic_status = "exposed"
            # CHARACTER_OR_FACE: prohibir cara mirando hacia cama
            if object_category == "CHARACTER_OR_FACE" and aes_z < -0.1:
                hero_penalty = max(hero_penalty, 9.0)
                aesthetic_status = "exposed"

        if object_category == "CURVED_ORGANIC_SHELL":
            cav_target = cavity_vec_np if cavity_vec_np is not None else aesthetic_face_np
            if cav_target is not None:
                cav_z = float((r_mat @ cav_target)[2])
                if cav_z < -0.1:
                    hero_penalty = max(hero_penalty, 10.0)
                    aesthetic_status = "exposed"
                elif cav_z > 0.85:
                    # Cara curva casi horizontal mirando arriba -> efecto escalera en frente/ojos
                    hero_penalty = max(hero_penalty, 1.45)
                    aesthetic_status = "protected"
                else:
                    # Cara vertical/inclinada: mínimo contacto de soporte y sin escalones frontales
                    hero_penalty = min(hero_penalty, 0.85)
                    aesthetic_status = "protected"

        # Zonas de contacto y separación máxima (span_mm) en z <= min_z + 0.6 mm
        touch_xy = rot_hull[rot_hull[:, 2] <= float(p_min[2]) + 0.6][:, :2]
        contact_zones_count, contact_span_mm = _count_xy_contact_zones_and_span(touch_xy)

        est_time_proxy = (
            dz * (1.0 + oh_ratio * 0.45 + purge_weight)
            + raw_vol_cm3 * 0.55
        )
        return {
            "rx": rx,
            "ry": ry,
            "rz": rz,
            "quaternion": quat_xyzw,
            "dx": round(dx, 1),
            "dy": round(dy, 1),
            "dz": round(dz, 1),
            "fits_bed": bool(fits),
            "overhang_ratio_pct": round(oh_ratio * 100.0, 1),
            "contact_area_mm2": round(base_contact_area_mm2, 1),
            "contact_zones_count": int(contact_zones_count),
            "contact_span_mm": round(contact_span_mm, 1),
            "stability_warning": stability_warning,
            "est_time_proxy": est_time_proxy,
            "hero_face_elevation_deg": hero_elev_deg,
            "hero_face_penalty": hero_penalty,
            "aesthetic_status": aesthetic_status,
            "visible_face_support_pct": visible_face_support_pct,
        }

    orig_eval = _eval_r_mat(np.eye(3), (0.0, 0.0, 0.0))
    back_eval = _eval_r_mat(_rot_x_mat(-90.0), (-90.0, 0.0, 0.0))

    # Evaluar inclinaciones diagonales de 45° en ambos ejes (Rx ±45° y Ry ±45°)
    tilt_candidates = [
        ("rx-45", _eval_r_mat(_rot_x_mat(-45.0), (-45.0, 0.0, 0.0))),
        ("rx+45", _eval_r_mat(_rot_x_mat(45.0), (45.0, 0.0, 0.0))),
        ("ry-45", _eval_r_mat(_rot_y_mat(-45.0), (0.0, -45.0, 0.0))),
        ("ry+45", _eval_r_mat(_rot_y_mat(45.0), (0.0, 45.0, 0.0))),
    ]
    def _tilt_key(pair: tuple[str, dict[str, Any]]) -> tuple[int, int, int, float, float, float]:
        _, ev = pair
        c_area = float(ev.get("contact_area_mm2", 0.0))
        dz_v = float(ev.get("dz", 0.0))
        unstable = 1 if (c_area < 12.0 or (dz_v > 55.0 and c_area < 20.0)) else 0
        return (
            0 if ev["fits_bed"] else 1,
            1 if ev.get("aesthetic_status") == "exposed" else 0,
            unstable,
            float(ev.get("hero_face_penalty", 1.0)) * (float(ev["overhang_ratio_pct"]) + 2.5),
            dz_v,
            -c_area,
        )

    tilt_candidates_sorted = sorted(tilt_candidates, key=_tilt_key)
    tilt_axis_tag, tilt_eval = tilt_candidates_sorted[0]
    tilt_alt_eval: dict[str, Any] | None = None
    for alt_tag, alt_ev in tilt_candidates_sorted[1:]:
        # Incluir una segunda inclinación 45° en el eje perpendicular si cabe en cama y no expone cara estética
        if (alt_tag[:2] != tilt_axis_tag[:2]) and alt_ev["fits_bed"] and alt_ev.get("aesthetic_status") != "exposed":
            tilt_alt_eval = alt_ev
            break

    # De Lado / Perfil (Cara Limpia): evalúa Ry = -90° y Ry = +90° y elige el que mejor protege el rostro
    side_neg = _eval_r_mat(_rot_y_mat(-90.0), (0.0, -90.0, 0.0))
    side_pos = _eval_r_mat(_rot_y_mat(90.0), (0.0, 90.0, 0.0))
    side_eval = min(
        [side_neg, side_pos],
        key=lambda e: (
            0 if e["fits_bed"] else 1,
            float(e.get("hero_face_penalty", 1.0)),
            e["overhang_ratio_pct"],
            e["dz"],
        ),
    )

    # Apoyo Multi-Punto en Cama (multi_point_bed_contact) desde compute_stable_poses + Convex Hull 3D/2D (YZ/XZ)
    mp_mats = _collect_multipoint_candidate_mats(eval_mesh, hull, base_hull)
    mp_evals: list[dict[str, Any]] = []
    seen_keys: set[tuple[float, float, float]] = set()
    used_keys = {
        (orig_eval["rx"], orig_eval["ry"], orig_eval["rz"]),
        (back_eval["rx"], back_eval["ry"], back_eval["rz"]),
        (tilt_eval["rx"], tilt_eval["ry"], tilt_eval["rz"]),
        (side_eval["rx"], side_eval["ry"], side_eval["rz"]),
    }
    for r_m in mp_mats:
        ev = _eval_r_mat(r_m)
        if abs(ev["rx"]) < 5.0 and abs(ev["ry"]) < 5.0:
            continue
        if hero_face_detected and ev.get("hero_face_elevation_deg") is not None and float(ev["hero_face_elevation_deg"]) < -8.0:
            continue
        key = (ev["rx"], ev["ry"], ev["rz"])
        if key in seen_keys or key in used_keys:
            continue
        seen_keys.add(key)
        mp_evals.append(ev)

    fitting_mp = [e for e in mp_evals if e["fits_bed"]] or mp_evals or [back_eval]
    multi_eval = max(
        fitting_mp,
        key=lambda e: (
            1 if int(e.get("contact_zones_count", 1)) >= 2 else 0,
            1 if float(e.get("contact_span_mm", 0.0)) >= 40.0 else 0,
            1 if ((abs(e["ry"]) < 1.0 and abs(e["rz"]) < 1.0) or (abs(e["rx"]) < 1.0 and abs(e["rz"]) < 1.0)) else 0,
            min(4, int(e.get("contact_zones_count", 1))),
            -float(e.get("hero_face_penalty", 1.0)),
            -float(e["overhang_ratio_pct"]),
            -float(e["dz"]),
            float(e.get("contact_span_mm", 0.0)),
        ),
    )

    orig_time = max(orig_eval["est_time_proxy"], 1e-6)
    orig_dz = max(orig_eval["dz"], 1.0)

    def _time_delta_label(ev: dict[str, Any], is_orig: bool = False) -> str:
        if is_orig:
            return "Base de referencia"
        pct = round(((ev["est_time_proxy"] - orig_time) / orig_time) * 100)
        suffix = " · menos purgas Z" if is_multicolor and ev["dz"] < orig_dz * 0.85 else ""
        return f"{pct:+d}% tiempo{suffix}"

    def _dynamic_badge(oid: str, ev: dict[str, Any]) -> str:
        oh = float(ev["overhang_ratio_pct"])
        warn = ev.get("stability_warning")
        if oh <= 2.0 and not warn and float(ev["contact_area_mm2"]) >= 20.0:
            return "Sin Soportes"
        if oid == "original":
            return "Original"
        if oid == "double_support":
            z_cnt = int(ev.get("contact_zones_count", 1))
            span = float(ev.get("contact_span_mm", 0.0))
            return f"{z_cnt} zonas · {span:.0f} mm"
        if oid == "side_profile":
            return "Rostro de perfil · Sin escalones"
        if oid == "back_down":
            return "Espalda apoyada · Frente libre"
        if oid in ("tilted_45", "tilted_45_alt"):
            return f"Inclinado 45° · {oh:.1f}% voladizo"
        return "Requiere Soportes"

    is_vertical_figure = (
        orig_eval["dz"] > max(orig_eval["dx"], orig_eval["dy"]) * 1.25
        and orig_eval["dz"] > 80.0
    )

    mp_zones = int(multi_eval.get("contact_zones_count", 1))
    mp_span = float(multi_eval.get("contact_span_mm", 0.0))
    mp_title = (
        "Apoyo Doble en Cama (Cabeza + Base)"
        if mp_zones >= 2 and mp_span >= 40.0
        else "Apoyo Multi-Punto Optimizado"
    )
    mp_oh_delta = round(float(multi_eval["overhang_ratio_pct"]) - float(orig_eval["overhang_ratio_pct"]), 1)

    raw_options = [
        {
            "id": "original",
            "title": "Posición Original",
            "badge": _dynamic_badge("original", orig_eval),
            "ev": orig_eval,
            "is_orig": True,
            "explanation": (
                f"Orientación de archivo asentada en Z=0 ({orig_eval['dz']} mm en Z, {orig_eval['overhang_ratio_pct']}% voladizos)."
            ),
        },
        {
            "id": "double_support",
            "title": mp_title,
            "badge": _dynamic_badge("double_support", multi_eval),
            "ev": multi_eval,
            "is_orig": False,
            "explanation": (
                f"{mp_zones} zonas de apoyo simultáneo en Z=0 (separación {mp_span:.0f} mm); "
                f"voladizos {multi_eval['overhang_ratio_pct']}% ({mp_oh_delta:+.1f}%), {_time_delta_label(multi_eval)}."
            ),
        },
        {
            "id": "side_profile",
            "title": "De Lado / Perfil (Cara Limpia)",
            "badge": _dynamic_badge("side_profile", side_eval),
            "ev": side_eval,
            "is_orig": False,
            "explanation": (
                f"Acuesta sobre costado (Ry={side_eval['ry']}°) a Z=0: reduce Z a {side_eval['dz']} mm evitando escalones en el rostro."
            ),
        },
        {
            "id": "back_down",
            "title": "Espalda Plana en Cama / Frente Libre",
            "badge": _dynamic_badge("back_down", back_eval),
            "ev": back_eval,
            "is_orig": False,
            "explanation": (
                f"Apoya la espalda en Z=0 ({orig_eval['dz']}→{back_eval['dz']} mm en Z), dejando rostro y pecho libres de soportes."
            ),
        },
        {
            "id": "tilted_45",
            "title": (
                f"Inclinado 45° ({'Ry=' + str(tilt_eval['ry']) + '°' if abs(tilt_eval['ry']) > 1.0 else 'Rx=' + str(tilt_eval['rx']) + '°'})"
            ),
            "badge": _dynamic_badge("tilted_45", tilt_eval),
            "ev": tilt_eval,
            "is_orig": False,
            "explanation": (
                f"Inclina 45° ({'Ry=' + str(tilt_eval['ry']) + '°' if abs(tilt_eval['ry']) > 1.0 else 'Rx=' + str(tilt_eval['rx']) + '°'}) en Z=0 "
                f"({tilt_eval['overhang_ratio_pct']}% voladizos, Z={tilt_eval['dz']} mm); reduce marcas de soporte."
            ),
        },
    ]
    if tilt_alt_eval is not None:
        alt_axis_lbl = (
            f"Ry={tilt_alt_eval['ry']}°"
            if abs(tilt_alt_eval["ry"]) > 1.0
            else f"Rx={tilt_alt_eval['rx']}°"
        )
        raw_options.append(
            {
                "id": "tilted_45_alt",
                "title": f"Inclinado 45° Alterno ({alt_axis_lbl})",
                "badge": _dynamic_badge("tilted_45_alt", tilt_alt_eval),
                "ev": tilt_alt_eval,
                "is_orig": False,
                "explanation": (
                    f"Inclinación 45° en eje alterno ({alt_axis_lbl}) a Z=0: "
                    f"{tilt_alt_eval['overhang_ratio_pct']}% voladizos, base {tilt_alt_eval['contact_area_mm2']} mm²."
                ),
            }
        )

    is_fixed_bed_rank = printer.kinematics in ("delta", "corexy")

    def _rank_score(o: dict[str, Any]) -> tuple[int, int, int, float]:
        ev = o["ev"]
        fits_pen = 0 if ev["fits_bed"] else 1
        exposed_pen = 1 if ev.get("aesthetic_status") == "exposed" else 0
        contact_area = float(ev.get("contact_area_mm2", 0.0))
        dz_val = float(ev.get("dz", 0.0))
        slenderness = dz_val / max(1.0, math.sqrt(max(contact_area, 1.0)))
        extreme_instab_pen = (
            1
            if (contact_area < 12.0 or (dz_val > 45.0 and contact_area < 25.0) or slenderness > 14.0)
            else 0
        )

        if contact_area >= 120.0:
            stab_factor = 1.0
        elif contact_area < 35.0 and dz_val > 35.0:
            stab_factor = 1.45
        elif is_fixed_bed_rank:
            stab_factor = 1.08
        elif dz_val > 70.0:
            stab_factor = 1.45
        else:
            stab_factor = 1.20

        time_tiebreaker = 1.0 + 0.08 * (float(ev["est_time_proxy"]) / max(orig_time, 1e-6))
        aesthetic_score = (
            (float(ev["overhang_ratio_pct"]) + 2.5)
            * float(ev.get("hero_face_penalty", 1.0))
            * stab_factor
            * time_tiebreaker
        )
        return (fits_pen, exposed_pen, extreme_instab_pen, aesthetic_score)

    best_opt = min(raw_options, key=_rank_score)
    recommended_id = best_opt["id"]

    # Ordenar colocando primero la recomendada, luego viables y al final opciones con stability_warning
    raw_options_sorted = sorted(
        raw_options,
        key=lambda o: (
            0 if o["id"] == recommended_id else 1,
            _rank_score(o),
        ),
    )

    options_out: list[dict[str, Any]] = []
    for item in raw_options_sorted:
        ev = item["ev"]
        options_out.append(
            {
                "id": item["id"],
                "title": item["title"],
                "badge": item["badge"],
                "rotation": {"rx": ev["rx"], "ry": ev["ry"], "rz": ev["rz"]},
                "quaternion": ev.get("quaternion"),
                "z_height_mm": ev["dz"],
                "overhang_ratio_pct": ev["overhang_ratio_pct"],
                "contact_area_mm2": ev["contact_area_mm2"],
                "estimated_time_delta_pct": _time_delta_label(ev, item["is_orig"]),
                "explanation": item["explanation"],
                "stability_warning": ev.get("stability_warning"),
                "fits_bed": ev["fits_bed"],
                "hero_face_elevation_deg": ev.get("hero_face_elevation_deg"),
                "is_recommended": item["id"] == recommended_id,
                "aesthetic_status": ev.get("aesthetic_status"),
                "aesthetic_badge": geom_class["aesthetic_badge"] if item["id"] == recommended_id else ev.get("aesthetic_badge_local"),
                "visible_face_support_pct": ev.get("visible_face_support_pct"),
            }
        )

    return {
        "mesh_id": mesh_id,
        "model_name": model_path.stem,
        "is_multicolor": is_multicolor,
        "multicolor_parts_count": multicolor_parts_count,
        "hero_face_detected": hero_face_detected,
        "hero_face_normal": raw_mesh_hero if hero_face_detected else None,
        "recommended_id": recommended_id,
        "options": options_out,
        "object_category": object_category,
        "semantic_summary": geom_class["semantic_summary"],
        "aesthetic_badge": geom_class["aesthetic_badge"],
    }


def _detect_dominant_flat_base(
    mesh: trimesh.Trimesh,
    scale_factor: float = 1.0,
    min_flat_area_mm2: float = 200.0,
) -> tuple[bool, float]:
    """Detecta si una pieza posee una suela o base plana dominante en Z=0 (>= 200 mm²)."""
    if len(mesh.faces) == 0:
        return (False, 0.0)
    z_min = float(mesh.vertices[:, 2].min()) * scale_factor
    centers_z = mesh.triangles_center[:, 2] * scale_factor
    areas = mesh.area_faces * (scale_factor ** 2)
    normals_z = mesh.face_normals[:, 2]
    bottom_mask = (centers_z <= z_min + 0.45) & (normals_z < -0.85)
    bottom_area = float(areas[bottom_mask].sum())
    return (bottom_area >= min_flat_area_mm2, round(bottom_area, 2))


def evaluate_plate_orientation_candidates(
    mesh_id: str,
    scene_objects: list[dict[str, Any]],
    printer: PrinterConfig,
    scale_percent: float = 100.0,
) -> dict[str, Any]:
    """Evalúa orientaciones por pieza: conserva suelas/bases planas en Z=0 y rota solo piezas orgánicas."""
    flat_ids: list[str] = []
    organic_evals: list[tuple[str, int, dict[str, Any]]] = []
    primary_geom: dict[str, Any] | None = None
    primary_tris = -1

    for obj in scene_objects:
        oid = str(obj.get("object_id") or "")
        if not oid:
            continue
        stl_path = get_scene_object_stl_path(mesh_id, oid)
        if stl_path is None:
            continue
        obj_mesh = load_raw_mesh(stl_path)
        obj_scale = float(obj.get("scale_percent") or scale_percent or 100.0)
        has_flat, flat_area = _detect_dominant_flat_base(obj_mesh, scale_factor=obj_scale / 100.0)
        if has_flat:
            flat_ids.append(oid)
            continue

        res = evaluate_orientation_candidates(
            stl_path,
            printer=printer,
            mesh_id=mesh_id,
            scale_percent=obj_scale,
        )
        n_tris = len(obj_mesh.faces)
        organic_evals.append((oid, n_tris, res))
        if n_tris > primary_tris:
            primary_tris = n_tris
            primary_geom = res

    if primary_geom is None:
        # Todas las piezas tienen base plana dominante -> mantener todas en Z=0
        first_stl = None
        for obj in scene_objects:
            p = get_scene_object_stl_path(mesh_id, str(obj.get("object_id") or ""))
            if p is not None:
                first_stl = p
                break
        if first_stl is None:
            raise ValueError("No se encontraron objetos divididos válidos en caché.")
        base_res = evaluate_orientation_candidates(
            first_stl, printer=printer, mesh_id=mesh_id, scale_percent=scale_percent
        )
        zero_map = {
            str(o["object_id"]): {"rx": 0.0, "ry": 0.0, "rz": 0.0}
            for o in scene_objects
            if o.get("object_id")
        }
        for opt in base_res["options"]:
            opt["per_object_rotations"] = zero_map
            if opt["id"] == "original":
                opt["title"] = "Base Plana en Cama"
                opt["explanation"] = "Todas las piezas tienen base/suela plana estable asentada en Z=0."
        base_res["recommended_id"] = "original"
        base_res["flat_base_preserved_ids"] = flat_ids
        return base_res

    # Construir per_object_rotations para cada opción: bases planas -> (0,0,0),
    # para la recomendada de placa cada pieza orgánica usa su propia mejor orientación individual
    opts_by_oid: dict[str, dict[str, dict[str, float]]] = {}
    best_by_oid: dict[str, dict[str, float]] = {}
    for oid, _, o_res in organic_evals:
        o_map = {
            str(opt["id"]): dict(opt["rotation"])
            for opt in o_res.get("options", [])
        }
        opts_by_oid[oid] = o_map
        rec_oid = str(o_res.get("recommended_id") or "")
        if rec_oid in o_map:
            best_by_oid[oid] = o_map[rec_oid]

    primary_rec_id = str(primary_geom.get("recommended_id") or "")
    for opt in primary_geom.get("options", []):
        opt_id = str(opt["id"])
        per_map: dict[str, dict[str, float]] = {}
        for fid in flat_ids:
            per_map[fid] = {"rx": 0.0, "ry": 0.0, "rz": 0.0}
        for oid, o_opts in opts_by_oid.items():
            if opt_id == primary_rec_id and oid in best_by_oid:
                per_map[oid] = dict(best_by_oid[oid])
            else:
                per_map[oid] = o_opts.get(opt_id) or dict(opt["rotation"])
        opt["per_object_rotations"] = per_map
        if flat_ids and opt_id != "original":
            opt["explanation"] = (
                f"{opt['explanation']} ({len(flat_ids)} pieza(s) con base/suela plana permanecen en Z=0)."
            )

    primary_geom["flat_base_preserved_ids"] = flat_ids
    primary_geom["is_multicolor"] = True
    primary_geom["multicolor_parts_count"] = len(scene_objects)
    return primary_geom


def _scene_objects_dir(mesh_id: str) -> Path:
    clean_id = "".join(ch for ch in mesh_id if ch.isalnum() or ch in ("-", "_"))
    return MESH_CACHE_DIR / f"{clean_id}_objs"


def get_scene_object_stl_path(mesh_id: str, object_id: str) -> Path | None:
    clean_obj = "".join(ch for ch in object_id if ch.isalnum() or ch in ("-", "_"))
    if not clean_obj:
        return None
    obj_dir = _scene_objects_dir(mesh_id)
    cand = obj_dir / f"{clean_obj}.stl"
    if cand.is_file():
        return cand
    if "__clone_" in clean_obj:
        base_id = clean_obj.split("__clone_", 1)[0]
        if base_id:
            base_cand = obj_dir / f"{base_id}.stl"
            if base_cand.is_file():
                return base_cand
    return None


def _extract_raw_3mf_parts_with_paint(
    threemf_path: Path,
    zone_map: dict[int, int] | None = None,
) -> tuple[list[tuple[str, str, np.ndarray, list[tuple[int, int, int, str | None]]]], list[str]]:
    """Extrae mallas crudas del `.3mf` conservando vértices, triángulos y `paint_color` por triángulo."""
    raw_parts: list[tuple[str, str, np.ndarray, list[tuple[int, int, int, str | None]]]] = []
    zmap = zone_map or {}
    try:
        palette = list(inspect_3mf_multicolor_info(threemf_path).get("detected_filament_colors", []))  # type: ignore[arg-type]
    except Exception:
        palette = []

    with zipfile.ZipFile(threemf_path, "r") as zf:
        names = zf.namelist()
        total_model_xml = sum(
            inf.file_size for inf in zf.infolist() if inf.filename.lower().endswith(".model")
        )
        if total_model_xml > _HEAVY_3MF_XML_BYTES:
            sdata = _parse_3mf_streaming_cached(threemf_path)
            s_objs: dict[tuple[str, str], dict[str, object]] = sdata["objects_by_key"]  # type: ignore[assignment]
            s_root_mp: str | None = sdata.get("root_model_path")  # type: ignore[assignment]
            s_build: list[tuple[str, np.ndarray]] = sdata.get("build_items", [])  # type: ignore[assignment]

            def _collect_raw_item(
                mp: str,
                oid: str,
                cur_mat: np.ndarray,
                verts_acc: list[np.ndarray],
                tri_rows_acc: list[tuple[int, int, int, str | None]],
                v_offset_box: list[int],
                names_acc: list[str],
            ) -> None:
                o = s_objs.get((mp, oid))
                if o is None:
                    return
                v_arr: np.ndarray | None = o.get("verts")  # type: ignore[assignment]
                t_arr: np.ndarray | None = o.get("tris")  # type: ignore[assignment]
                p_list: list[str | None] | None = o.get("paint_colors")  # type: ignore[assignment]
                if v_arr is not None and t_arr is not None and len(v_arr) > 0 and len(t_arr) > 0:
                    verts_tx = v_arr if np.allclose(cur_mat, np.eye(4)) else (v_arr @ cur_mat[:3, :3].T + cur_mat[:3, 3])
                    v_off = v_offset_box[0]
                    v_offset_box[0] += len(verts_tx)
                    verts_acc.append(verts_tx)
                    if o.get("name"):
                        names_acc.append(str(o["name"]))
                    if p_list is not None:
                        for idx_t in range(len(t_arr)):
                            pc = p_list[idx_t]
                            if pc is not None and zmap:
                                ext = decode_paint_color_extruder(pc)
                                mapped_ext = zmap.get(ext, ext)
                                if mapped_ext != ext:
                                    pc = _PAINT_DIRECT_CODE.get(mapped_ext, pc)
                            tri_rows_acc.append((int(t_arr[idx_t, 0]) + v_off, int(t_arr[idx_t, 1]) + v_off, int(t_arr[idx_t, 2]) + v_off, pc))
                    else:
                        for idx_t in range(len(t_arr)):
                            tri_rows_acc.append((int(t_arr[idx_t, 0]) + v_off, int(t_arr[idx_t, 1]) + v_off, int(t_arr[idx_t, 2]) + v_off, None))
                for next_mp, cid, cmat in o.get("components", []):  # type: ignore[attr-defined]
                    _collect_raw_item(next_mp, cid, cur_mat @ cmat, verts_acc, tri_rows_acc, v_offset_box, names_acc)

            if s_root_mp and s_build:
                for b_oid, b_mat in s_build:
                    va: list[np.ndarray] = []
                    tra: list[tuple[int, int, int, str | None]] = []
                    na: list[str] = []
                    _collect_raw_item(s_root_mp, b_oid, b_mat, va, tra, [0], na)
                    if va and tra:
                        merged_v = va[0] if len(va) == 1 else np.vstack(va)
                        raw_parts.append((f"obj_{b_oid}", na[0] if na else f"Object_{b_oid}", merged_v, tra))
            else:
                for (mp_k, oid_k) in s_objs:
                    if s_objs[(mp_k, oid_k)].get("tris") is not None:
                        va = []
                        tra = []
                        na = []
                        _collect_raw_item(mp_k, oid_k, np.eye(4, dtype=np.float64), va, tra, [0], na)
                        if va and tra:
                            merged_v = va[0] if len(va) == 1 else np.vstack(va)
                            raw_parts.append((f"obj_{oid_k}", na[0] if na else f"Object_{oid_k}", merged_v, tra))
            return raw_parts, palette

        objects_by_key: dict[tuple[str, str], ET.Element] = {}
        root_model_path: str | None = None
        root_tree: ET.Element | None = None

        for mf in [n for n in names if n.lower().endswith(".model")]:
            norm_mf = _norm_zip_path(mf)
            el_root = ET.fromstring(zf.read(mf))
            if norm_mf.lower() == "3d/3dmodel.model" or root_model_path is None:
                root_model_path = norm_mf
                root_tree = el_root
            for res_el in el_root:
                if _strip_ns(res_el.tag) != "resources":
                    continue
                for child in res_el:
                    if _strip_ns(child.tag) == "object" and child.attrib.get("id"):
                        objects_by_key[(norm_mf, child.attrib["id"])] = child

        if root_tree is None or root_model_path is None:
            return raw_parts, palette

        def walk_raw(model_path: str, obj_id: str, cur_mat: np.ndarray) -> None:
            obj_el = objects_by_key.get((model_path, obj_id))
            if obj_el is None:
                return
            mesh_el: ET.Element | None = None
            comps_el: ET.Element | None = None
            for ch in obj_el:
                tn = _strip_ns(ch.tag)
                if tn == "mesh":
                    mesh_el = ch
                elif tn == "components":
                    comps_el = ch

            if mesh_el is not None:
                verts_el: ET.Element | None = None
                tris_el: ET.Element | None = None
                for ch in mesh_el:
                    tn = _strip_ns(ch.tag)
                    if tn == "vertices":
                        verts_el = ch
                    elif tn == "triangles":
                        tris_el = ch
                if verts_el is not None and tris_el is not None:
                    verts = np.array(
                        [(float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])) for v in verts_el],
                        dtype=np.float64,
                    )
                    if not np.allclose(cur_mat, np.eye(4)):
                        verts = verts @ cur_mat[:3, :3].T + cur_mat[:3, 3]
                    tri_rows: list[tuple[int, int, int, str | None]] = []
                    for t in tris_el:
                        pc = t.attrib.get("paint_color")
                        if pc is None and "pid" in t.attrib and "p1" in t.attrib:
                            try:
                                ext = (int(t.attrib["p1"]) % 4) + 1
                            except ValueError:
                                ext = 1
                            ext = zmap.get(ext, ext)
                            pc = _PAINT_DIRECT_CODE.get(ext, "4")
                        elif pc is not None and zmap:
                            ext = decode_paint_color_extruder(pc)
                            mapped_ext = zmap.get(ext, ext)
                            if mapped_ext != ext:
                                pc = _PAINT_DIRECT_CODE.get(mapped_ext, pc)
                        tri_rows.append(
                            (int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"]), pc)
                        )
                    if len(verts) > 0 and tri_rows:
                        pname = obj_el.attrib.get("name") or f"Object_{len(raw_parts) + 1}"
                        pid_str = f"mesh_{len(raw_parts)}"
                        raw_parts.append((pid_str, pname, verts, tri_rows))

            if comps_el is not None:
                for comp in comps_el:
                    c_id = comp.attrib.get("objectid")
                    if not c_id:
                        continue
                    c_mat = _parse_3mf_transform(comp.attrib.get("transform"))
                    p_attr = next(
                        (v for k, v in comp.attrib.items() if k == "path" or k.endswith("}path")),
                        None,
                    )
                    next_mp = _norm_zip_path(p_attr) if p_attr else model_path
                    walk_raw(next_mp, c_id, cur_mat @ c_mat)

        for child in root_tree:
            if _strip_ns(child.tag) == "build":
                for item in child:
                    if _strip_ns(item.tag) == "item" and item.attrib.get("objectid"):
                        walk_raw(
                            root_model_path,
                            item.attrib["objectid"],
                            _parse_3mf_transform(item.attrib.get("transform")),
                        )
    return raw_parts, palette


def _derive_group_display_name(
    sub_slice: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    fallback_name: str,
) -> str:
    """Deriva un nombre legible para un grupo de sub-partes (ej. Zapato_Izq_Naranja + Zapato_Izq_Blanco -> Zapato_Izq)."""
    names = [str(p.name or "").strip() for p, _ in sub_slice if str(p.name or "").strip()]
    if not names:
        return fallback_name
    if len(names) == 1:
        return names[0]
    tokenized = [n.split("_") for n in names]
    min_len = min(len(t) for t in tokenized)
    common_tokens: list[str] = []
    for i in range(min_len):
        tok = tokenized[0][i]
        if all(t[i] == tok for t in tokenized[1:]):
            common_tokens.append(tok)
        else:
            break
    if len(common_tokens) >= 2 or (len(common_tokens) == 1 and len(common_tokens[0]) >= 3):
        return "_".join(common_tokens)
    # Si no comparten prefijo (ej. ojo_blanco_izq / pupila_negra_izq), usar la malla principal (más triángulos)
    primary = max(sub_slice, key=lambda item: len(item[1].faces))
    return str(primary[0].name or "").strip() or fallback_name


def _group_3mf_parts_by_build_assemblies(
    threemf_path: Path,
    extracted: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    paint_map: dict[str, list[str | None]] | None = None,
    palette: list[str] | None = None,
) -> tuple[
    list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    dict[str, list[str | None]],
    list[str],
] | None:
    """Agrupa sub-partes de un `.3mf` por `<item>` de `<build>` o por proximidad espacial AABB.

    Ejemplo: `10_zapatos.3mf` tiene 1 ensamblaje `<item>` con 4 sub-objetos (`Zapato_Izq_Naranja`,
    `Zapato_Izq_Blanco`, `Zapato_Der_Naranja`, `Zapato_Der_Blanco`). Al agrupar por proximidad espacial,
    el usuario recibe 2 zapatos unidos con sus colores intactos en `.paint.json` en lugar de 4 piezas sueltas.
    """
    if len(extracted) < 2:
        return None
    base_paint = paint_map or {}
    try:
        with zipfile.ZipFile(threemf_path, "r") as zf:
            names = zf.namelist()
            names_lower = {n.lower(): n for n in names}
            root_path = names_lower.get("3d/3dmodel.model")
            if not root_path:
                return None
            root_xml = ET.fromstring(zf.read(root_path))

            resolved_pal: list[str] = list(palette or [])
            if not resolved_pal and "metadata/project_settings.config" in names_lower:
                try:
                    proj = json.loads(
                        zf.read(names_lower["metadata/project_settings.config"]).decode("utf-8", errors="ignore")
                    )
                    for col in proj.get("filament_colour", []):
                        hx = _normalize_hex(str(col))
                        if hx:
                            resolved_pal.append(hx)
                except Exception:
                    pass

            obj_names: dict[str, str] = {}
            if "metadata/model_settings.config" in names_lower:
                try:
                    ms_root = ET.fromstring(zf.read(names_lower["metadata/model_settings.config"]))
                    for obj_el in ms_root.findall("object"):
                        oid = obj_el.attrib.get("id", "")
                        for md in obj_el.findall("metadata"):
                            if md.attrib.get("key") == "name" and md.attrib.get("value"):
                                obj_names[oid] = str(md.attrib["value"])
                except Exception:
                    pass

        objs_by_id: dict[str, ET.Element] = {}
        build_items: list[str] = []
        for ch in root_xml:
            tn = _strip_ns(ch.tag)
            if tn == "resources":
                for o in ch:
                    if _strip_ns(o.tag) == "object" and o.attrib.get("id"):
                        objs_by_id[o.attrib["id"]] = o
            elif tn == "build":
                for it in ch:
                    if _strip_ns(it.tag) == "item" and it.attrib.get("objectid"):
                        build_items.append(it.attrib["objectid"])

        def _collect_leaf_ids(oid: str, acc: list[str]) -> None:
            o = objs_by_id.get(oid)
            if o is None:
                return
            has_mesh = any(_strip_ns(c.tag) == "mesh" for c in o)
            if has_mesh:
                acc.append(oid)
            for c in o:
                if _strip_ns(c.tag) == "components":
                    for comp in c:
                        cid = comp.attrib.get("objectid")
                        if cid:
                            _collect_leaf_ids(cid, acc)

        def _combine_group(
            sub_slice: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
            new_pid: str,
            group_name: str,
        ) -> tuple[MultimaterialPartInfo, trimesh.Trimesh, list[str | None] | None]:
            nonlocal resolved_pal
            if len(sub_slice) == 1:
                p_info, p_mesh = sub_slice[0]
                return (
                    p_info.model_copy(update={"part_id": new_pid, "name": group_name or p_info.name}),
                    p_mesh,
                    base_paint.get(p_info.part_id),
                )
            united_info, united_mesh, united_paint, res_pal = _combine_parts_into_single_mesh(
                sub_slice,
                base_paint,
                resolved_pal,
                group_name,
            )
            if res_pal:
                resolved_pal = res_pal
            return (
                united_info.model_copy(update={"part_id": new_pid}),
                united_mesh,
                united_paint,
            )

        # 1) Si hay >= 2 ítems en <build> y al menos uno es ensamblaje multi-componente, agrupar por <item>
        if len(build_items) >= 2:
            item_groups: list[tuple[str, str, list[str]]] = []
            has_multi_comp_assembly = False
            for idx_b, b_oid in enumerate(build_items, start=1):
                leaves: list[str] = []
                _collect_leaf_ids(b_oid, leaves)
                if len(leaves) >= 2:
                    has_multi_comp_assembly = True
                o_el = objs_by_id.get(b_oid)
                b_name = (
                    obj_names.get(b_oid)
                    or (o_el.attrib.get("name") if o_el is not None else None)
                    or f"Ensamblaje_{idx_b}"
                )
                item_groups.append((b_oid, b_name, leaves))

            total_leaves = sum(len(g[2]) for g in item_groups)
            if has_multi_comp_assembly and total_leaves == len(extracted):
                grouped_parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
                paint_by_id: dict[str, list[str | None]] = {}
                cursor = 0
                for idx_g, (b_oid, b_name, leaves) in enumerate(item_groups, start=1):
                    sub_slice = extracted[cursor : cursor + len(leaves)]
                    cursor += len(leaves)
                    if not sub_slice:
                        continue
                    new_pid = f"asm_{b_oid}_{idx_g}"
                    g_info, g_mesh, g_paint = _combine_group(sub_slice, new_pid, b_name)
                    grouped_parts.append((g_info, g_mesh))
                    if g_paint and any(g_paint):
                        paint_by_id[new_pid] = g_paint
                if len(grouped_parts) >= 2:
                    return grouped_parts, paint_by_id, resolved_pal

        # 2) Fallback: un único <item> en <build> con múltiples sub-partes (ej. 10_zapatos.3mf, 03_ojos_izq_der.3mf).
        # Agrupar sub-partes cuyos bounding boxes se solapan o tocan (tolerancia 0.5 mm).
        n_parts = len(extracted)
        bounds_list = [m.bounds for _, m in extracted]
        tol = 0.5
        adj: list[list[int]] = [[] for _ in range(n_parts)]
        for i in range(n_parts):
            b1 = bounds_list[i]
            for j in range(i + 1, n_parts):
                b2 = bounds_list[j]
                if (
                    b1[0][0] <= b2[1][0] + tol and b1[1][0] + tol >= b2[0][0]
                    and b1[0][1] <= b2[1][1] + tol and b1[1][1] + tol >= b2[0][1]
                    and b1[0][2] <= b2[1][2] + tol and b1[1][2] + tol >= b2[0][2]
                ):
                    adj[i].append(j)
                    adj[j].append(i)

        seen = [False] * n_parts
        spatial_groups: list[list[int]] = []
        for i in range(n_parts):
            if seen[i]:
                continue
            stack = [i]
            seen[i] = True
            comp: list[int] = []
            while stack:
                u = stack.pop()
                comp.append(u)
                for v in adj[u]:
                    if not seen[v]:
                        seen[v] = True
                        stack.append(v)
            comp.sort()
            spatial_groups.append(comp)

        if len(spatial_groups) < n_parts:
            grouped_parts = []
            paint_by_id = {}
            for idx_g, idxs in enumerate(spatial_groups, start=1):
                sub_slice = [extracted[k] for k in idxs]
                g_name = _derive_group_display_name(sub_slice, f"Objeto_{idx_g}")
                new_pid = f"asm_grp_{idx_g}"
                g_info, g_mesh, g_paint = _combine_group(sub_slice, new_pid, g_name)
                grouped_parts.append((g_info, g_mesh))
                if g_paint and any(g_paint):
                    paint_by_id[new_pid] = g_paint
            if grouped_parts:
                return grouped_parts, paint_by_id, resolved_pal

        return None
    except Exception:
        return None


def _export_scene_objects_to_cache(
    mesh_id: str,
    parts_with_meshes: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    paint_colors_by_id: dict[str, list[str | None]] | None = None,
    palette: list[str] | None = None,
) -> list[SceneObjectInfo]:
    """Exporta cada objeto de un `.3mf` como `.stl` independiente centrado localmente y su mapa `paint_color`."""
    obj_dir = _scene_objects_dir(mesh_id)
    obj_dir.mkdir(parents=True, exist_ok=True)

    all_bounds = [m.bounds for _, m in parts_with_meshes if len(m.vertices) > 0]
    if all_bounds:
        g_min = np.min([b[0] for b in all_bounds], axis=0)
        g_max = np.max([b[1] for b in all_bounds], axis=0)
        global_cx = float((g_min[0] + g_max[0]) / 2.0)
        global_cy = float((g_min[1] + g_max[1]) / 2.0)
        global_zmin = float(g_min[2])
    else:
        global_cx = global_cy = global_zmin = 0.0

    out: list[SceneObjectInfo] = []
    for idx, (p_info, p_mesh) in enumerate(parts_with_meshes):
        if len(p_mesh.vertices) == 0:
            continue
        obj_id = "".join(ch for ch in (p_info.part_id or f"obj_{idx + 1}") if ch.isalnum() or ch in ("-", "_"))
        if not obj_id:
            obj_id = f"obj_{idx + 1}"
        b = p_mesh.bounds
        lcx = float((b[0][0] + b[1][0]) / 2.0)
        lcy = float((b[0][1] + b[1][1]) / 2.0)
        lz0 = float(b[0][2])

        local_mesh = p_mesh.copy()
        local_mesh.apply_translation([-lcx, -lcy, -lz0])

        stl_path = obj_dir / f"{obj_id}.stl"
        exported = local_mesh.export(file_type="stl")
        stl_bytes = exported if isinstance(exported, (bytes, bytearray)) else str(exported).encode("utf-8")
        stl_path.write_bytes(bytes(stl_bytes))

        wrote_paint = False
        if paint_colors_by_id and p_info.part_id in paint_colors_by_id:
            pc_list = paint_colors_by_id[p_info.part_id]
            if any(pc_list):
                paint_path = obj_dir / f"{obj_id}.paint.json"
                paint_path.write_text(
                    json.dumps({"paint_colors": pc_list, "palette": palette or []}, separators=(",", ":")),
                    encoding="utf-8",
                )
                wrote_paint = True

        ext = local_mesh.extents
        out.append(
            SceneObjectInfo(
                object_id=obj_id,
                name=p_info.name or f"Pieza {idx + 1}",
                extruder=max(1, min(4, int(p_info.extruder))),
                color_hex=p_info.color_hex,
                mesh_url=f"/api/models/{mesh_id}/objects/{obj_id}.stl",
                position=[
                    round(lcx - global_cx, 2),
                    round(lcy - global_cy, 2),
                    round(max(0.0, lz0 - global_zmin), 2),
                ],
                rotation=[0.0, 0.0, 0.0],
                scale=[100.0, 100.0, 100.0],
                dimensions_mm=[round(float(ext[0]), 2), round(float(ext[1]), 2), round(float(ext[2]), 2)],
                has_paint_colors=wrote_paint,
                paint_palette=(palette[:4] if wrote_paint and palette else []),
            )
        )
    return out


def split_mesh_into_scene_objects(
    model_path: Path,
    mesh_id: str,
) -> list[SceneObjectInfo]:
    """Divide una malla `.stl` o `.3mf` en componentes geométricos conservando `paint_color` por triángulo."""
    is_3mf = model_path.suffix.lower() == ".3mf"
    if is_3mf:
        raw_parts, palette = _extract_raw_3mf_parts_with_paint(model_path)
        if len(raw_parts) > 1:
            extracted = extract_3mf_parts_and_meshes(model_path)
            paint_map: dict[str, list[str | None]] = {}
            parts_meshes: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
            for idx, (pid_str, pname, verts, tri_rows) in enumerate(raw_parts):
                faces = np.array([(r[0], r[1], r[2]) for r in tri_rows], dtype=np.int64)
                m = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
                p_info = extracted[idx][0] if idx < len(extracted) else MultimaterialPartInfo(
                    part_id=pid_str,
                    name=pname,
                    extruder=1,
                    triangle_count=len(tri_rows),
                )
                paint_map[p_info.part_id] = [r[3] for r in tri_rows]
                parts_meshes.append((p_info, m))
            return _export_scene_objects_to_cache(
                mesh_id, parts_meshes, paint_colors_by_id=paint_map, palette=palette
            )
        if len(raw_parts) == 1:
            _, base_name, verts, tri_rows = raw_parts[0]
            faces = np.array([(r[0], r[1], r[2]) for r in tri_rows], dtype=np.int64)
            raw = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
            comp_labels = trimesh.graph.connected_components(raw.face_adjacency, nodes=np.arange(len(faces)))
            shells_idx: list[np.ndarray] = [np.asarray(c, dtype=np.int64) for c in comp_labels if len(c) >= 10]
            if not shells_idx:
                shells_idx = [np.arange(len(faces), dtype=np.int64)]
            shells_idx.sort(key=lambda idxs: float(np.prod(raw.submesh([idxs], append=True).extents)), reverse=True)

            paint_map_single: dict[str, list[str | None]] = {}
            parts_list: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
            for idx, f_idxs in enumerate(shells_idx[:32]):
                sub_faces = faces[f_idxs]
                used_v, inv = np.unique(sub_faces, return_inverse=True)
                sub_verts = verts[used_v]
                remapped_faces = inv.reshape((-1, 3))
                sh = trimesh.Trimesh(vertices=sub_verts, faces=remapped_faces, process=False)
                pid = f"split_{idx + 1}"
                paint_map_single[pid] = [tri_rows[int(fi)][3] for fi in f_idxs]
                parts_list.append(
                    (
                        MultimaterialPartInfo(
                            part_id=pid,
                            name=f"{base_name}_{idx + 1}" if len(shells_idx) > 1 else base_name,
                            extruder=1,
                            triangle_count=int(len(sh.faces)),
                        ),
                        sh,
                    )
                )
            return _export_scene_objects_to_cache(
                mesh_id, parts_list, paint_colors_by_id=paint_map_single, palette=palette
            )
        extracted = extract_3mf_parts_and_meshes(model_path)
        raw = extracted[0][1]
    else:
        raw = load_raw_mesh(model_path)

    shells = [m for m in raw.split(only_watertight=False) if len(m.faces) >= 10]
    if not shells:
        shells = [raw]
    shells.sort(key=lambda m: float(np.prod(m.extents)), reverse=True)

    parts_list_stl: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    for idx, sh in enumerate(shells[:32]):
        parts_list_stl.append(
            (
                MultimaterialPartInfo(
                    part_id=f"split_{idx + 1}",
                    name=f"Pieza {idx + 1}",
                    extruder=1,
                    triangle_count=int(len(sh.faces)),
                ),
                sh,
            )
        )
    return _export_scene_objects_to_cache(mesh_id, parts_list_stl)


SUPPORTED_IMPORT_EXTENSIONS = {".stl", ".3mf", ".obj", ".amf", ".step", ".stp", ".glb", ".gltf", ".zip"}

_GLB_MAX_FACES_BEFORE_DECIMATE = 400_000
_GLB_DECIMATE_TARGET_FACES = 300_000


def _load_glb_gltf_parts(
    model_path: Path,
    stem: str,
) -> tuple[list[tuple[MultimaterialPartInfo, trimesh.Trimesh]], dict[str, list[str | None]], list[str]]:
    """Carga un `.glb`/`.gltf` (referencia OrcaSlicer AssimpImport/TextureToColor): Y-up->Z-up, m->mm, decimación y textura->paint_color."""
    loaded = trimesh.load(str(model_path), force="scene")
    if isinstance(loaded, trimesh.Scene):
        dumped = [
            m for m in loaded.dump(concatenate=False)
            if isinstance(m, trimesh.Trimesh) and len(m.faces) > 0 and len(m.vertices) > 0
        ]
    elif isinstance(loaded, trimesh.Trimesh) and len(loaded.faces) > 0:
        dumped = [loaded]
    else:
        dumped = []

    if not dumped:
        raise ValueError(f"El archivo '{model_path.name}' no contiene mallas triangulares válidas.")

    # Detectar escala en metros (estándar glTF) -> convertir a milímetros
    all_mins = np.min([m.bounds[0] for m in dumped], axis=0)
    all_maxs = np.max([m.bounds[1] for m in dumped], axis=0)
    combined_max_extent = float(np.max(all_maxs - all_mins))
    scale_factor = 1000.0 if (0.0 < combined_max_extent < 5.0) else 1.0

    parts_out: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    paint_map: dict[str, list[str | None]] = {}
    palette: list[str] = []

    # Cuantizar textura/colores en una sola paleta compartida de hasta 4 colores si hay múltiples tonos
    raw_part_data: list[tuple[str, trimesh.Trimesh, np.ndarray | None, list[str] | None]] = []
    for idx, m in enumerate(dumped):
        verts = np.asarray(m.vertices, dtype=np.float64)
        # glTF usa +Y arriba y +Z al frente -> rotar +90° en X: (x, y, z) -> (x, -z, y)
        verts_zup = np.column_stack([verts[:, 0], -verts[:, 2], verts[:, 1]]) * scale_factor
        faces = np.asarray(m.faces, dtype=np.int64)

        orig_vertex_labels: np.ndarray | None = None
        local_pal: list[str] | None = None
        try:
            vis = m.visual
            if hasattr(vis, "uv") and vis.uv is not None and hasattr(vis, "material"):
                img = getattr(vis.material, "image", None)
                if img is None:
                    img = getattr(vis.material, "baseColorTexture", None)
                if img is not None:
                    from PIL import Image as _PILImage

                    rgb_img = img.convert("RGB")
                    q_img = rgb_img.quantize(
                        colors=4,
                        method=_PILImage.Quantize.MEDIANCUT,
                        dither=_PILImage.Dither.NONE,
                    )
                    pal_raw = q_img.getpalette() or []
                    n_pal = min(4, len(pal_raw) // 3)
                    if n_pal >= 2:
                        local_pal = [
                            f"#{pal_raw[i * 3]:02X}{pal_raw[i * 3 + 1]:02X}{pal_raw[i * 3 + 2]:02X}"
                            for i in range(n_pal)
                        ]
                        q_arr = np.asarray(q_img, dtype=np.int32)
                        h_img, w_img = q_arr.shape[:2]
                        uv = np.asarray(vis.uv, dtype=np.float64)
                        u = np.mod(uv[:, 0], 1.0)
                        v = 1.0 - np.mod(uv[:, 1], 1.0)
                        px = np.clip((u * max(1, w_img - 1)).astype(np.int32), 0, w_img - 1)
                        py = np.clip((v * max(1, h_img - 1)).astype(np.int32), 0, h_img - 1)
                        orig_vertex_labels = q_arr[py, px]
        except Exception:
            orig_vertex_labels = None
            local_pal = None

        m_zup = trimesh.Trimesh(vertices=verts_zup, faces=faces, process=False)
        if len(m_zup.faces) > _GLB_MAX_FACES_BEFORE_DECIMATE:
            try:
                m_dec = m_zup.simplify_quadric_decimation(face_count=_GLB_DECIMATE_TARGET_FACES)
                if isinstance(m_dec, trimesh.Trimesh) and len(m_dec.faces) > 0:
                    m_zup = m_dec
            except Exception:
                pass

        face_labels: np.ndarray | None = None
        if orig_vertex_labels is not None and local_pal:
            try:
                from scipy.spatial import cKDTree

                tree = cKDTree(verts_zup)
                centroids = m_zup.vertices[m_zup.faces].mean(axis=1)
                _, nn_idx = tree.query(centroids, workers=-1)
                face_labels = orig_vertex_labels[nn_idx]
            except Exception:
                face_labels = None

        raw_part_data.append((f"glb_{idx + 1}", m_zup, face_labels, local_pal))

    for idx, (pid_str, m_zup, face_labels, local_pal) in enumerate(raw_part_data):
        part_name = f"{stem}_{idx + 1}" if len(raw_part_data) > 1 else stem
        color_hex: str | None = None
        if face_labels is not None and local_pal:
            counts = np.bincount(face_labels, minlength=len(local_pal))
            # Ordenar de más frecuente a menos frecuente para que Slot 1 sea el color principal
            order = np.argsort(-counts)
            remap = np.zeros(len(local_pal), dtype=np.int32)
            ordered_pal: list[str] = []
            for new_slot_0, old_idx in enumerate(order):
                if counts[old_idx] <= 0 and len(ordered_pal) >= 1:
                    continue
                remap[old_idx] = len(ordered_pal) + 1
                ordered_pal.append(local_pal[int(old_idx)])
            if not palette and ordered_pal:
                palette = ordered_pal[:4]
            color_hex = ordered_pal[0] if ordered_pal else None
            mapped_slots = remap[np.clip(face_labels, 0, len(local_pal) - 1)]
            paint_map[pid_str] = [_PAINT_DIRECT_CODE.get(int(s), "4") for s in mapped_slots]

        parts_out.append(
            (
                MultimaterialPartInfo(
                    part_id=pid_str,
                    name=part_name,
                    extruder=1,
                    color_hex=color_hex,
                    triangle_count=int(len(m_zup.faces)),
                ),
                m_zup,
            )
        )

    return parts_out, paint_map, palette


def _load_meshes_from_file(
    model_path: Path,
    display_name: str | None = None,
) -> tuple[list[tuple[MultimaterialPartInfo, trimesh.Trimesh]], dict[str, list[str | None]], list[str]]:
    """Carga un archivo `.stl`, `.3mf`, `.obj`, `.amf`, `.step`/`.stp` o `.zip` devolviendo sus mallas individuales."""
    import tempfile
    import zipfile

    ext = model_path.suffix.lower()
    stem = Path(display_name or model_path.name).stem or "Pieza"
    paint_map: dict[str, list[str | None]] = {}
    palette: list[str] = []

    if ext == ".zip":
        all_parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
        with tempfile.TemporaryDirectory(prefix="nikk_zip_") as tmp_dir:
            with zipfile.ZipFile(model_path, "r") as zf:
                zf.extractall(tmp_dir)
            tmp_root = Path(tmp_dir)
            candidates = sorted(
                p
                for p in tmp_root.rglob("*")
                if p.is_file()
                and not p.name.startswith(".")
                and "__MACOSX" not in p.parts
                and p.suffix.lower() in (SUPPORTED_IMPORT_EXTENSIONS - {".zip"})
            )
            if not candidates:
                raise ValueError(f"El archivo '{model_path.name}' no contiene modelos 3D compatibles (.stl, .3mf, .obj, .amf, .step).")
            for idx, cand in enumerate(candidates):
                sub_parts, sub_paint, sub_pal = _load_meshes_from_file(cand, cand.name)
                for p_info, m in sub_parts:
                    uid = f"{p_info.part_id}_{idx}"
                    if p_info.part_id in sub_paint:
                        paint_map[uid] = sub_paint[p_info.part_id]
                    p_copy = p_info.model_copy(update={"part_id": uid})
                    all_parts.append((p_copy, m))
                if sub_pal and not palette:
                    palette = sub_pal
        return all_parts, paint_map, palette

    if ext == ".3mf":
        raw_parts, palette = _extract_raw_3mf_parts_with_paint(model_path)
        if raw_parts:
            extracted = extract_3mf_parts_and_meshes(model_path)
            parts_meshes: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
            for idx, (pid_str, pname, verts, tri_rows) in enumerate(raw_parts):
                faces = np.array([(r[0], r[1], r[2]) for r in tri_rows], dtype=np.int64)
                m = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
                if len(m.faces) == 0:
                    continue
                clean_name = pname if pname and not pname.startswith("object_") else (
                    f"{stem}_{idx + 1}" if len(raw_parts) > 1 else stem
                )
                p_info = (
                    extracted[idx][0].model_copy(update={"name": clean_name})
                    if idx < len(extracted)
                    else MultimaterialPartInfo(
                        part_id=pid_str,
                        name=clean_name,
                        extruder=1,
                        triangle_count=len(tri_rows),
                    )
                )
                paint_map[p_info.part_id] = [r[3] for r in tri_rows]
                parts_meshes.append((p_info, m))
            if parts_meshes:
                return parts_meshes, paint_map, palette
        extracted = extract_3mf_parts_and_meshes(model_path)
        return [
            (
                p.model_copy(update={"name": f"{stem}_{i + 1}" if len(extracted) > 1 else stem}),
                m,
            )
            for i, (p, m) in enumerate(extracted)
            if len(m.faces) > 0
        ], paint_map, palette

    if ext in (".glb", ".gltf"):
        return _load_glb_gltf_parts(model_path, stem)

    if ext in (".step", ".stp"):
        try:
            loaded = trimesh.load(str(model_path), force="scene")
        except Exception as exc:
            raise ValueError(
                f"No se pudo teselar el archivo CAD '{model_path.name}' ({ext.upper()}). "
                "En este equipo falta la dependencia de importación STEP ('cascadio'). "
                "Instala 'cascadio' en el entorno Python o exporta el modelo a .STL / .3MF / .OBJ."
            ) from exc
    else:
        try:
            loaded = trimesh.load(str(model_path), force="scene")
        except Exception:
            loaded = trimesh.load(str(model_path), force="mesh")

    parts_out: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    if isinstance(loaded, trimesh.Scene):
        dumped = loaded.dump(concatenate=False)
        valid_meshes = [m for m in dumped if isinstance(m, trimesh.Trimesh) and len(m.faces) > 0]
        if len(valid_meshes) == 0:
            raise ValueError(f"El archivo '{model_path.name}' no contiene mallas triangulares válidas.")
        for idx, m in enumerate(valid_meshes):
            part_name = f"{stem}_{idx + 1}" if len(valid_meshes) > 1 else stem
            parts_out.append(
                (
                    MultimaterialPartInfo(
                        part_id=f"part_{idx + 1}",
                        name=part_name,
                        extruder=1,
                        triangle_count=int(len(m.faces)),
                    ),
                    m,
                )
            )
        return parts_out, paint_map, palette

    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
        raise ValueError(f"El archivo '{model_path.name}' no contiene una malla triangular válida.")

    return [
        (
            MultimaterialPartInfo(
                part_id="part_1",
                name=stem,
                extruder=1,
                triangle_count=int(len(loaded.faces)),
            ),
            loaded,
        )
    ], paint_map, palette


def _write_parts_to_3mf(
    valid: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    paint_map: dict[str, list[str | None]],
    palette: list[str],
    dst_3mf_path: Path,
) -> Path:
    """Escribe una lista de partes (con `paint_color` y `filament_colour`) a un `.3mf` válido."""

    xml_objects: list[str] = []
    xml_items: list[str] = []
    cfg_objects: list[str] = []

    for oid_idx, (p_info, p_mesh) in enumerate(valid, start=1):
        verts = np.asarray(p_mesh.vertices, dtype=np.float64)
        faces = np.asarray(p_mesh.faces, dtype=np.int64)
        p_paint = paint_map.get(p_info.part_id)
        has_p_paint = bool(p_paint and len(p_paint) == len(faces))

        v_lines = "\n".join(
            f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />'
            for v in verts
        )
        if has_p_paint and p_paint is not None:
            t_lines = "\n".join(
                f'          <triangle v1="{int(f[0])}" v2="{int(f[1])}" v3="{int(f[2])}"'
                + (f' paint_color="{p_paint[fi]}"' if p_paint[fi] else "")
                + " />"
                for fi, f in enumerate(faces)
            )
        else:
            t_lines = "\n".join(
                f'          <triangle v1="{int(f[0])}" v2="{int(f[1])}" v3="{int(f[2])}" />'
                for f in faces
            )

        safe_name = xml_escape(p_info.name or f"Pieza_{oid_idx}")
        xml_objects.append(
            f'    <object id="{oid_idx}" type="model" name="{safe_name}">\n'
            f'      <mesh>\n        <vertices>\n{v_lines}\n        </vertices>\n'
            f'        <triangles>\n{t_lines}\n        </triangles>\n      </mesh>\n    </object>'
        )
        xml_items.append(f'    <item objectid="{oid_idx}" printable="1" />')
        ext_num = max(1, min(4, int(p_info.extruder or 1)))
        cfg_objects.append(
            f'  <object id="{oid_idx}">\n'
            f'    <metadata key="name" value="{safe_name}"/>\n'
            f'    <metadata key="extruder" value="{ext_num}"/>\n'
            f'  </object>'
        )

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">\n'
        '  <metadata name="Application">NikkSlicer</metadata>\n'
        '  <resources>\n'
        + "\n".join(xml_objects)
        + '\n  </resources>\n  <build>\n'
        + "\n".join(xml_items)
        + '\n  </build>\n</model>\n'
    )
    model_settings_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
        + "\n".join(cfg_objects)
        + "\n</config>\n"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '  <Default Extension="config" ContentType="text/plain"/>\n'
        '</Types>\n'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n'
    )

    dst_3mf_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst_3mf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)
        if palette:
            zf.writestr(
                "Metadata/project_settings.config",
                json.dumps({"filament_colour": palette[:4]}, indent=2),
            )
    return dst_3mf_path


def convert_model_file_to_3mf(
    src_path: Path,
    dst_3mf_path: Path,
    display_name: str | None = None,
) -> Path:
    """Convierte `.glb`, `.gltf`, `.obj`, `.step`, `.amf` o `.zip` a un `.3mf` válido en caché."""
    parts, paint_map, palette = _load_meshes_from_file(src_path, display_name or src_path.name)
    valid = [(pi, pm) for pi, pm in parts if len(pm.faces) > 0 and len(pm.vertices) > 0]
    if not valid:
        raise ValueError(f"No se encontraron mallas 3D válidas en '{src_path.name}'.")
    return _write_parts_to_3mf(valid, paint_map, palette, dst_3mf_path)


def _combine_parts_into_single_mesh(
    parts: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]],
    paint_map: dict[str, list[str | None]],
    palette: list[str],
    fallback_name: str,
) -> tuple[MultimaterialPartInfo, trimesh.Trimesh, list[str | None] | None, list[str]]:
    """Une submallas de un `.3mf` o escena en un único objeto preservando `paint_color` y paleta."""
    valid = [(pi, pm) for pi, pm in parts if len(pm.faces) > 0 and len(pm.vertices) > 0]
    if not valid:
        raise ValueError(f"No se encontraron mallas 3D válidas en '{fallback_name}'.")

    clean_stem = Path(fallback_name).stem or "Pieza 1"
    default_palette = ["#F68D11", "#191919", "#DBDADA", "#EC120B"]
    resolved_palette = [
        (palette[i] if i < len(palette) and palette[i] else default_palette[i])
        for i in range(4)
    ]

    if len(valid) == 1:
        p_info, p_mesh = valid[0]
        raw_pc = paint_map.get(p_info.part_id)
        pc_out = raw_pc if (raw_pc and len(raw_pc) == len(p_mesh.faces) and any(raw_pc)) else None
        ext = max(1, min(4, int(p_info.extruder or 1)))
        if p_info.color_hex and ext - 1 < 4 and (ext - 1 >= len(palette) or not palette[ext - 1]):
            resolved_palette[ext - 1] = p_info.color_hex
        single_info = p_info.model_copy(
            update={
                "part_id": "united_1",
                "name": p_info.name or clean_stem,
                "extruder": ext,
                "triangle_count": int(len(p_mesh.faces)),
            }
        )
        return single_info, p_mesh, pc_out, resolved_palette

    vert_chunks: list[np.ndarray] = []
    face_chunks: list[np.ndarray] = []
    combined_paint: list[str | None] = []
    had_explicit_paint = False
    v_offset = 0

    for p_info, p_mesh in valid:
        v_arr = np.asarray(p_mesh.vertices, dtype=np.float64)
        f_arr = np.asarray(p_mesh.faces, dtype=np.int64)
        n_faces = int(len(f_arr))
        ext = max(1, min(4, int(p_info.extruder or 1)))
        if p_info.color_hex and ext - 1 < 4 and (ext - 1 >= len(palette) or not palette[ext - 1]):
            resolved_palette[ext - 1] = p_info.color_hex
        fallback_code = _PAINT_DIRECT_CODE.get(ext, "4")

        raw_pc = paint_map.get(p_info.part_id)
        if raw_pc and len(raw_pc) == n_faces and any(raw_pc):
            had_explicit_paint = True
            combined_paint.extend([pc if pc else fallback_code for pc in raw_pc])
        else:
            combined_paint.extend([fallback_code] * n_faces)

        vert_chunks.append(v_arr)
        face_chunks.append(f_arr + v_offset)
        v_offset += int(len(v_arr))

    combined_mesh = trimesh.Trimesh(
        vertices=np.vstack(vert_chunks),
        faces=np.vstack(face_chunks),
        process=False,
    )
    distinct_codes = {c for c in combined_paint if c}
    final_paint: list[str | None] | None = (
        combined_paint if (had_explicit_paint or len(distinct_codes) > 1) else None
    )
    first_ext = max(1, min(4, int(valid[0][0].extruder or 1)))
    first_color = valid[0][0].color_hex or resolved_palette[first_ext - 1]
    united_info = MultimaterialPartInfo(
        part_id="united_1",
        name=clean_stem,
        extruder=first_ext,
        color_hex=first_color,
        triangle_count=int(len(combined_mesh.faces)),
    )
    return united_info, combined_mesh, final_paint, resolved_palette


def _load_united_entries_from_file(
    file_path: Path,
    orig_name: str,
) -> list[tuple[MultimaterialPartInfo, trimesh.Trimesh, list[str | None] | None, list[str]]]:
    """Carga cada archivo 3D como una única pieza unida (preservando colores multicolor)."""
    import tempfile
    import zipfile

    ext = file_path.suffix.lower()
    if ext == ".zip":
        entries: list[tuple[MultimaterialPartInfo, trimesh.Trimesh, list[str | None] | None, list[str]]] = []
        with tempfile.TemporaryDirectory(prefix="nikk_zip_u_") as tmp_dir:
            with zipfile.ZipFile(file_path, "r") as zf:
                zf.extractall(tmp_dir)
            tmp_root = Path(tmp_dir)
            candidates = sorted(
                p
                for p in tmp_root.rglob("*")
                if p.is_file()
                and not p.name.startswith(".")
                and "__MACOSX" not in p.parts
                and p.suffix.lower() in (SUPPORTED_IMPORT_EXTENSIONS - {".zip"})
            )
            if not candidates:
                raise ValueError(
                    f"El archivo '{orig_name}' no contiene modelos 3D compatibles (.stl, .3mf, .obj, .amf, .step)."
                )
            for cand in candidates:
                entries.extend(_load_united_entries_from_file(cand, cand.name))
        return entries

    parts, paint_map, palette = _load_meshes_from_file(file_path, orig_name)
    if ext == ".3mf" and len(parts) > 1:
        grouped_res = _group_3mf_parts_by_build_assemblies(
            file_path,
            parts,
            paint_map=paint_map,
            palette=palette,
        )
        if grouped_res is not None:
            g_parts, g_paint, g_pal = grouped_res
            return [
                (p_info, p_mesh, g_paint.get(p_info.part_id), g_pal)
                for p_info, p_mesh in g_parts
            ]
    return [_combine_parts_into_single_mesh(parts, paint_map, palette, orig_name)]


def import_models_to_plate(
    files_with_names: list[tuple[Path, str]],
    *,
    base_mesh_id: str | None = None,
    has_existing_scene_objects: bool = False,
    base_extruder: int = 1,
    base_name: str = "Pieza 1",
) -> tuple[str, list[SceneObjectInfo], list[SceneObjectInfo]]:
    """Importa uno o más archivos 3D/CAD al plato actual preservando objetos existentes unidos."""
    resolved_id = (base_mesh_id or "").strip() or uuid.uuid4().hex[:12]
    obj_dir = _scene_objects_dir(resolved_id)
    obj_dir.mkdir(parents=True, exist_ok=True)

    base_objects: list[SceneObjectInfo] = []
    if base_mesh_id and not has_existing_scene_objects:
        # Materializar el modelo actual como UN solo objeto intacto (sin dividir submallas)
        cached_candidate: Path | None = None
        for ext in (".3mf", ".stl", ".obj", ".amf"):
            cand = MESH_CACHE_DIR / f"{resolved_id}{ext}"
            if cand.is_file():
                cached_candidate = cand
                break
        if cached_candidate is not None:
            if cached_candidate.suffix.lower() == ".3mf":
                b_parts, b_paint, b_pal = _load_meshes_from_file(cached_candidate, base_name)
            else:
                b_mesh = load_raw_mesh(cached_candidate)
                b_parts = [
                    (
                        MultimaterialPartInfo(
                            part_id="orig_1",
                            name=Path(base_name).stem or "Pieza 1",
                            extruder=max(1, min(4, int(base_extruder))),
                            triangle_count=int(len(b_mesh.faces)),
                        ),
                        b_mesh,
                    )
                ]
                b_paint, b_pal = {}, []
            if b_parts:
                united_info, united_mesh, united_paint, resolved_pal = _combine_parts_into_single_mesh(
                    b_parts,
                    b_paint,
                    b_pal,
                    base_name,
                )
                eff_ext = (
                    max(1, min(4, int(base_extruder)))
                    if united_paint is None
                    else united_info.extruder
                )
                single_info = united_info.model_copy(
                    update={"part_id": "orig_1", "extruder": eff_ext}
                )
                renamed_paint = {"orig_1": united_paint} if united_paint else None
                base_objects = _export_scene_objects_to_cache(
                    resolved_id,
                    [(single_info, united_mesh)],
                    paint_colors_by_id=renamed_paint,
                    palette=resolved_pal or None,
                )

    imported_objects: list[SceneObjectInfo] = []
    batch_tag = uuid.uuid4().hex[:6]
    seq_idx = 0
    first_mesh_for_cache: trimesh.Trimesh | None = None
    _GENERIC_NAMES = {"object", "mesh", "model", "body", "part", "pieza"}
    used_names: dict[str, int] = {}
    for bo in base_objects:
        if bo.name:
            used_names[bo.name] = used_names.get(bo.name, 0) + 1

    def _is_generic_3mf_name(val: str) -> bool:
        low = val.strip().lower()
        if not low:
            return True
        if low in _GENERIC_NAMES:
            return True
        for prefix in ("object_", "mesh_", "model_", "body_", "part_"):
            if low.startswith(prefix) and low[len(prefix):].isdigit():
                return True
        return False

    for file_path, orig_name in files_with_names:
        stem_name = Path(orig_name).stem.strip() if orig_name else ""
        for p_info, p_mesh, united_paint, palette in _load_united_entries_from_file(file_path, orig_name):
            if len(p_mesh.faces) == 0:
                continue
            seq_idx += 1
            if first_mesh_for_cache is None:
                first_mesh_for_cache = p_mesh
            obj_id = f"imp_{batch_tag}_{seq_idx}"
            raw_name = (p_info.name or "").strip()
            base_display = stem_name if (_is_generic_3mf_name(raw_name) and stem_name) else (raw_name or stem_name or f"Pieza {seq_idx}")
            cnt = used_names.get(base_display, 0)
            used_names[base_display] = cnt + 1
            display_name = base_display if cnt == 0 else f"{base_display} ({cnt + 1})"
            b = p_mesh.bounds
            lcx = float((b[0][0] + b[1][0]) / 2.0)
            lcy = float((b[0][1] + b[1][1]) / 2.0)
            lz0 = float(b[0][2])

            local_mesh = p_mesh.copy()
            local_mesh.apply_translation([-lcx, -lcy, -lz0])

            stl_path = obj_dir / f"{obj_id}.stl"
            exported = local_mesh.export(file_type="stl")
            stl_bytes = exported if isinstance(exported, (bytes, bytearray)) else str(exported).encode("utf-8")
            stl_path.write_bytes(bytes(stl_bytes))

            has_paint = bool(united_paint and any(united_paint))
            if has_paint:
                paint_path = obj_dir / f"{obj_id}.paint.json"
                paint_path.write_text(
                    json.dumps({"paint_colors": united_paint, "palette": palette}, separators=(",", ":")),
                    encoding="utf-8",
                )

            ext = local_mesh.extents
            imported_objects.append(
                SceneObjectInfo(
                    object_id=obj_id,
                    name=display_name,
                    extruder=max(1, min(4, int(p_info.extruder))),
                    color_hex=p_info.color_hex,
                    mesh_url=f"/api/models/{resolved_id}/objects/{obj_id}.stl",
                    position=[round(lcx, 2), round(lcy, 2), 0.0],
                    rotation=[0.0, 0.0, 0.0],
                    scale=[100.0, 100.0, 100.0],
                    dimensions_mm=[round(float(ext[0]), 2), round(float(ext[1]), 2), round(float(ext[2]), 2)],
                    has_paint_colors=has_paint,
                    paint_palette=(palette[:4] if has_paint and palette else []),
                )
            )

    if not base_mesh_id and first_mesh_for_cache is not None:
        cache_stl = MESH_CACHE_DIR / f"{resolved_id}.stl"
        if not cache_stl.exists():
            exp = first_mesh_for_cache.export(file_type="stl")
            cache_stl.write_bytes(bytes(exp) if isinstance(exp, (bytes, bytearray)) else str(exp).encode("utf-8"))

    if not imported_objects:
        raise ValueError("No se encontraron mallas 3D válidas en los archivos seleccionados.")

    return resolved_id, base_objects, imported_objects


def split_single_scene_object(
    mesh_id: str,
    object_id: str,
) -> list[SceneObjectInfo]:
    """Divide un objeto específico de la escena en sus componentes geométricos conservando `paint_color`."""
    stl_path = get_scene_object_stl_path(mesh_id, object_id)
    if stl_path is None:
        raise FileNotFoundError(f"No se encontró el objeto '{object_id}' en caché.")

    paint_path = stl_path.with_name(f"{object_id}.paint.json")
    raw_pcs: list[str | None] | None = None
    palette: list[str] = []
    if paint_path.is_file():
        loaded_raw = trimesh.load(str(stl_path), force="mesh", process=False)
        raw = loaded_raw.dump(concatenate=True) if isinstance(loaded_raw, trimesh.Scene) else loaded_raw
        try:
            p_data = json.loads(paint_path.read_text(encoding="utf-8"))
            cand_pcs = p_data.get("paint_colors")
            if isinstance(cand_pcs, list) and len(cand_pcs) == len(raw.faces):
                raw_pcs = cand_pcs
            pal_raw = p_data.get("palette")
            if isinstance(pal_raw, list):
                palette = [str(c) for c in pal_raw]
        except Exception:
            raw_pcs = None
    else:
        raw = load_raw_mesh(stl_path)

    if len(raw.faces) == 0:
        raise ValueError("El objeto seleccionado no contiene triángulos válidos.")

    verts = np.asarray(raw.vertices, dtype=np.float64)
    faces = np.asarray(raw.faces, dtype=np.int64)
    adj_mesh = raw.copy()
    adj_mesh.merge_vertices()
    comp_labels = trimesh.graph.connected_components(adj_mesh.face_adjacency, nodes=np.arange(len(faces)))
    shells_idx: list[np.ndarray] = [np.asarray(c, dtype=np.int64) for c in comp_labels if len(c) >= 10]
    if not shells_idx:
        shells_idx = [np.arange(len(faces), dtype=np.int64)]

    # Calcular envolvente global para devolver posiciones relativas exactas respecto al objeto original
    b_all = raw.bounds
    g_cx = float((b_all[0][0] + b_all[1][0]) / 2.0)
    g_cy = float((b_all[0][1] + b_all[1][1]) / 2.0)
    g_zmin = float(b_all[0][2])

    shells_idx.sort(key=lambda idxs: float(np.prod(raw.submesh([idxs], append=True).extents)), reverse=True)
    obj_dir = _scene_objects_dir(mesh_id)
    batch = uuid.uuid4().hex[:6]
    out: list[SceneObjectInfo] = []

    for idx, f_idxs in enumerate(shells_idx[:48]):
        sub_faces = faces[f_idxs]
        used_v, inv = np.unique(sub_faces, return_inverse=True)
        sub_verts = verts[used_v]
        remapped = inv.reshape((-1, 3))
        sh = trimesh.Trimesh(vertices=sub_verts, faces=remapped, process=False)

        b = sh.bounds
        lcx = float((b[0][0] + b[1][0]) / 2.0)
        lcy = float((b[0][1] + b[1][1]) / 2.0)
        lz0 = float(b[0][2])
        local_mesh = sh.copy()
        local_mesh.apply_translation([-lcx, -lcy, -lz0])

        new_id = f"{object_id}_s{batch}_{idx + 1}"
        out_stl = obj_dir / f"{new_id}.stl"
        exp = local_mesh.export(file_type="stl")
        out_stl.write_bytes(bytes(exp) if isinstance(exp, (bytes, bytearray)) else str(exp).encode("utf-8"))

        part_ext = 1
        part_hex: str | None = None
        if raw_pcs is not None:
            sub_pcs = [raw_pcs[int(fi)] for fi in f_idxs]
            if any(sub_pcs):
                out_paint = obj_dir / f"{new_id}.paint.json"
                out_paint.write_text(
                    json.dumps({"paint_colors": sub_pcs, "palette": palette}, separators=(",", ":")),
                    encoding="utf-8",
                )
                first_non_null = next((c for c in sub_pcs if c), None)
                if first_non_null:
                    part_ext = max(1, min(4, decode_paint_color_extruder(first_non_null)))
                    if part_ext - 1 < len(palette):
                        part_hex = palette[part_ext - 1]

        ext_mm = local_mesh.extents
        out.append(
            SceneObjectInfo(
                object_id=new_id,
                name=f"Parte {idx + 1}",
                extruder=part_ext,
                color_hex=part_hex,
                mesh_url=f"/api/models/{mesh_id}/objects/{new_id}.stl",
                position=[
                    round(lcx - g_cx, 2),
                    round(lcy - g_cy, 2),
                    round(max(0.0, lz0 - g_zmin), 2),
                ],
                rotation=[0.0, 0.0, 0.0],
                scale=[100.0, 100.0, 100.0],
                dimensions_mm=[round(float(ext_mm[0]), 2), round(float(ext_mm[1]), 2), round(float(ext_mm[2]), 2)],
            )
        )
    return out


def merge_selected_scene_objects(
    mesh_id: str,
    objects: list[SceneObjectTransform],
) -> SceneObjectInfo:
    """Une múltiples objetos seleccionados en un único objeto multicolor preservando posiciones relativas."""
    if len(objects) < 2:
        raise ValueError("Selecciona al menos 2 objetos para unirlos.")

    parts_with_meshes: list[tuple[MultimaterialPartInfo, trimesh.Trimesh]] = []
    paint_map: dict[str, list[str | None]] = {}
    palette: list[str] = []

    for idx, obj in enumerate(objects):
        stl_path = get_scene_object_stl_path(mesh_id, obj.object_id)
        if stl_path is None:
            continue
        paint_path = stl_path.with_suffix(".paint.json")
        if paint_path.is_file():
            loaded_raw = trimesh.load(str(stl_path), force="mesh", process=False)
            raw = loaded_raw.dump(concatenate=True) if isinstance(loaded_raw, trimesh.Scene) else loaded_raw
        else:
            raw = load_raw_mesh(stl_path)

        tx = apply_transform_to_mesh(
            raw,
            printer=None,
            scale_percent=obj.scale_percent,
            rot_x=obj.rot_x,
            rot_y=obj.rot_y,
            rot_z=obj.rot_z,
            scale_x=obj.scale_x,
            scale_y=obj.scale_y,
            scale_z=obj.scale_z,
            offset_x=obj.offset_x,
            offset_y=obj.offset_y,
            offset_z=obj.offset_z,
            drop_to_bed=obj.drop_to_bed,
            copy=False,
        )

        pid = f"m_{idx + 1}"
        obj_ext = max(1, min(4, int(obj.extruder or 1)))
        pcs: list[str | None] | None = None
        if paint_path.is_file():
            try:
                p_data = json.loads(paint_path.read_text(encoding="utf-8"))
                raw_pcs = p_data.get("paint_colors")
                if isinstance(raw_pcs, list) and len(raw_pcs) == len(tx.faces):
                    pcs = list(raw_pcs)
                if not palette and isinstance(p_data.get("palette"), list):
                    palette = [str(c) for c in p_data["palette"]]
            except Exception:
                pcs = None

        raw_cmap = getattr(obj, "color_paint_map", None) or {}
        if raw_cmap:
            base_code = _PAINT_DIRECT_CODE.get(obj_ext, "4")
            if pcs is None:
                pcs = [base_code] * len(tx.faces)
            for k, v in raw_cmap.items():
                try:
                    ki = int(k)
                    vi = int(v)
                except (TypeError, ValueError):
                    continue
                if 0 <= ki < len(pcs) and 1 <= vi <= 4:
                    pcs[ki] = _PAINT_DIRECT_CODE[vi]

        if pcs is not None:
            paint_map[pid] = pcs

        parts_with_meshes.append(
            (
                MultimaterialPartInfo(
                    part_id=pid,
                    name=obj.name or f"Pieza {idx + 1}",
                    extruder=obj_ext,
                    color_hex=obj.color_hex,
                    triangle_count=int(len(tx.faces)),
                ),
                tx,
            )
        )

    if len(parts_with_meshes) < 2:
        raise ValueError("No se encontraron suficientes piezas válidas en caché para unir.")

    united_info, united_mesh, united_paint, resolved_pal = _combine_parts_into_single_mesh(
        parts_with_meshes,
        paint_map,
        palette,
        objects[0].name or "Pieza_Unida",
    )

    b = united_mesh.bounds
    cx = float((b[0][0] + b[1][0]) / 2.0)
    cy = float((b[0][1] + b[1][1]) / 2.0)
    z0 = float(b[0][2])
    local_mesh = united_mesh.copy()
    local_mesh.apply_translation([-cx, -cy, -z0])

    new_id = f"merged_{uuid.uuid4().hex[:8]}"
    obj_dir = _scene_objects_dir(mesh_id)
    stl_out = obj_dir / f"{new_id}.stl"
    exp = local_mesh.export(file_type="stl")
    stl_out.write_bytes(bytes(exp) if isinstance(exp, (bytes, bytearray)) else str(exp).encode("utf-8"))

    if united_paint and any(united_paint):
        paint_out = obj_dir / f"{new_id}.paint.json"
        paint_out.write_text(
            json.dumps({"paint_colors": united_paint, "palette": resolved_pal}, separators=(",", ":")),
            encoding="utf-8",
        )

    ext_mm = local_mesh.extents
    return SceneObjectInfo(
        object_id=new_id,
        name=united_info.name,
        extruder=united_info.extruder,
        color_hex=united_info.color_hex,
        mesh_url=f"/api/models/{mesh_id}/objects/{new_id}.stl",
        position=[round(cx, 2), round(cy, 2), round(max(0.0, z0), 2)],
        rotation=[0.0, 0.0, 0.0],
        scale=[100.0, 100.0, 100.0],
        dimensions_mm=[round(float(ext_mm[0]), 2), round(float(ext_mm[1]), 2), round(float(ext_mm[2]), 2)],
    )


def _weld_vertices_preserve_faces(
    verts: np.ndarray, faces: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Fusiona vértices duplicados sin alterar el orden ni el índice de ninguna cara."""
    if len(verts) == 0 or len(faces) == 0:
        return verts, faces
    try:
        v_round = np.round(verts, 5)
        _, uniq_idx, inv = np.unique(
            v_round, axis=0, return_index=True, return_inverse=True
        )
        if len(uniq_idx) < len(verts):
            return verts[uniq_idx], inv[faces]
    except Exception:
        pass
    return verts, faces


def _encode_custom_supports_attr(state: Any) -> str:
    """Codifica el estado de TriangleSelector (1=Enforcer -> '4', 2=Blocker -> '8')."""
    try:
        val = int(state)
    except (TypeError, ValueError):
        return ""
    if val == 1:
        return "4"
    if val == 2:
        return "8"
    return ""


def _build_clustered_blocker_boxes(
    verts: np.ndarray,
    faces: np.ndarray,
    blocked_indices: list[int],
    *,
    forced_indices: list[int] | None = None,
    cell_mm: float = 10.0,
    pad_xy_mm: float = 1.6,
    pad_z_down_mm: float = 0.5,
    pad_z_up_mm: float = 1.2,
    max_boxes: int = 8,
) -> list[trimesh.Trimesh]:
    """Agrupa triángulos bloqueados en cajas volumétricas 3D `support_blocker` sin invadir zonas forzadas."""
    if not blocked_indices:
        return []
    valid_idx = np.array([i for i in blocked_indices if 0 <= i < len(faces)], dtype=np.int64)
    if len(valid_idx) == 0:
        return []
    tri_verts = verts[faces[valid_idx]]
    centroids = tri_verts.mean(axis=1)

    forced_centroids: np.ndarray | None = None
    if forced_indices:
        valid_f = np.array([i for i in forced_indices if 0 <= i < len(faces)], dtype=np.int64)
        if len(valid_f) > 0:
            forced_centroids = verts[faces[valid_f]].mean(axis=1)

    step = float(cell_mm)
    buckets: dict[tuple[int, int, int], list[np.ndarray]] = {}
    for _ in range(6):
        buckets.clear()
        keys = np.floor(centroids / step).astype(np.int64)
        for idx_k in range(len(valid_idx)):
            key = (int(keys[idx_k, 0]), int(keys[idx_k, 1]), int(keys[idx_k, 2]))
            c_pt = centroids[idx_k]
            b_entry = buckets.get(key)
            if b_entry is None:
                buckets[key] = [c_pt.copy(), c_pt.copy()]
            else:
                b_entry[0] = np.minimum(b_entry[0], c_pt)
                b_entry[1] = np.maximum(b_entry[1], c_pt)
        if len(buckets) <= max_boxes:
            break
        step *= 1.8

    boxes: list[trimesh.Trimesh] = []
    for bmin, bmax in list(buckets.values())[:max_boxes]:
        lo = [
            float(bmin[0] - pad_xy_mm),
            float(bmin[1] - pad_xy_mm),
            max(0.0, float(bmin[2] - pad_z_down_mm)),
        ]
        hi = [
            float(bmax[0] + pad_xy_mm),
            float(bmax[1] + pad_xy_mm),
            max(lo[2] + 0.8, float(bmax[2] + pad_z_up_mm)),
        ]
        if forced_centroids is not None:
            in_xy = (
                (forced_centroids[:, 0] >= lo[0])
                & (forced_centroids[:, 0] <= hi[0])
                & (forced_centroids[:, 1] >= lo[1])
                & (forced_centroids[:, 1] <= hi[1])
                & (forced_centroids[:, 2] < hi[2])
            )
            if np.any(in_xy):
                max_fz = float(forced_centroids[in_xy, 2].max())
                lo[2] = max(lo[2], max_fz + 1.5)
                if lo[2] >= hi[2] - 0.5:
                    continue
        boxes.append(trimesh.creation.box(bounds=[lo, hi]))
    return boxes


def assemble_scene_objects_for_slicer(
    mesh_id: str,
    scene_objects: list[SceneObjectTransform],
    job_dir: Path,
    printer: PrinterConfig,
    part_extruder_map: dict[str, int] | None = None,
    uniform_raft_layers: int | None = None,
) -> Path:
    """Reconstruye un `.3mf` multi-objeto con `paint_color`, `paint_supports` y volúmenes `support_blocker`."""
    bed_cx, bed_cy = _bed_center_xy(printer)
    override_map = part_extruder_map or {}
    zone_map: dict[int, int] = {}
    for key, val in override_map.items():
        if key.startswith("zone_"):
            try:
                z_idx = int(key.split("_", 1)[1])
                zone_map[z_idx + 1] = max(0, min(3, int(val))) + 1
            except (ValueError, TypeError):
                pass

    xml_objects: list[str] = []
    xml_items: list[str] = []
    settings_chunks: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<config>",
    ]
    has_any_paint = False
    has_any_support_paint = False
    next_oid = 1
    # Incluir también partes hundidas (offset_z < 0) como "no en cama"
    has_floating_parts = len(scene_objects) > 1 and any(
        (not getattr(o, "drop_to_bed", True)) and abs(float(getattr(o, "offset_z", 0.0) or 0.0)) > 0.05
        for o in scene_objects
    )
    assembly_parts: list[tuple[int, str, int | None, list[int]]] = []

    for obj in scene_objects:
        stl_path = get_scene_object_stl_path(mesh_id, obj.object_id)
        if stl_path is None:
            continue
        paint_path = stl_path.with_suffix(".paint.json")
        if paint_path.is_file():
            loaded_raw = trimesh.load(str(stl_path), force="mesh", process=False)
            mesh = (
                loaded_raw.dump(concatenate=True)
                if isinstance(loaded_raw, trimesh.Scene)
                else loaded_raw
            )
            # Soldar vértices duplicados del STL manteniendo orden exacto de caras para Flash Studio
            mesh.merge_vertices()
        else:
            mesh = load_raw_mesh(stl_path)
        transformed = apply_transform_to_mesh(
            mesh,
            printer=None,
            scale_percent=obj.scale_percent,
            rot_x=obj.rot_x,
            rot_y=obj.rot_y,
            rot_z=obj.rot_z,
            scale_x=obj.scale_x,
            scale_y=obj.scale_y,
            scale_z=obj.scale_z,
            offset_x=bed_cx + obj.offset_x,
            offset_y=bed_cy + obj.offset_y,
            offset_z=obj.offset_z,
            drop_to_bed=obj.drop_to_bed,
            copy=False,
        )

        explicit_part_ext = override_map.get(obj.object_id)
        obj_zone_map: dict[int, int] = dict(zone_map)
        raw_obj_zmap = getattr(obj, "color_zone_map", None) or {}
        for zk, zv in raw_obj_zmap.items():
            try:
                obj_zone_map[int(zk) + 1] = max(0, min(3, int(zv))) + 1
            except (TypeError, ValueError):
                pass

        paint_list: list[str | None] | None = None
        if paint_path.is_file() and (explicit_part_ext is None or explicit_part_ext == 0 or bool(obj_zone_map)):
            try:
                p_data = json.loads(paint_path.read_text(encoding="utf-8"))
                raw_pcs = p_data.get("paint_colors")
                if isinstance(raw_pcs, list) and len(raw_pcs) == len(transformed.faces):
                    paint_list = list(raw_pcs)
            except Exception:
                paint_list = None

        raw_cmap = getattr(obj, "color_paint_map", None) or {}
        if (explicit_part_ext is None or explicit_part_ext == 0) and raw_cmap:
            base_ext = max(1, min(4, int(obj.extruder or 1)))
            base_code = _PAINT_DIRECT_CODE.get(base_ext, "4")
            if paint_list is None:
                paint_list = [base_code] * len(transformed.faces)
            for k, v in raw_cmap.items():
                try:
                    ki = int(k)
                    vi = int(v)
                except (TypeError, ValueError):
                    continue
                if 0 <= ki < len(paint_list) and 1 <= vi <= 4:
                    paint_list[ki] = _PAINT_DIRECT_CODE[vi]

        verts, faces = _weld_vertices_preserve_faces(transformed.vertices, transformed.faces)
        v_lines = "\n".join(f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />' for v in verts)

        raw_sup_map = getattr(obj, "support_paint_map", None) or {}
        sup_paint_map: dict[int, str] = {}
        blocked_indices: list[int] = []
        for k, v in raw_sup_map.items():
            code = _encode_custom_supports_attr(v)
            if code:
                try:
                    ki = int(k)
                    sup_paint_map[ki] = code
                    if code == "8":
                        blocked_indices.append(ki)
                except (TypeError, ValueError):
                    pass
        if sup_paint_map:
            has_any_support_paint = True

        part_oid = next_oid
        next_oid += 1
        part_ext_num: int | None = None

        if paint_list is not None:
            has_any_paint = True
            t_rows: list[str] = []
            for f_idx, f in enumerate(faces):
                pc = paint_list[f_idx]
                if pc and obj_zone_map:
                    ext = decode_paint_color_extruder(pc)
                    mapped_ext = obj_zone_map.get(ext, ext)
                    if mapped_ext != ext:
                        pc = _PAINT_DIRECT_CODE.get(mapped_ext, pc)
                sup_code = sup_paint_map.get(f_idx, "")
                extra_attrs = ""
                if pc:
                    extra_attrs += f' paint_color="{pc}"'
                if sup_code:
                    extra_attrs += f' paint_supports="{sup_code}" slic3rpe:custom_supports="{sup_code}"'
                t_rows.append(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}"{extra_attrs} />')
            t_lines = "\n".join(t_rows)
            obj_open = f'    <object id="{part_oid}" type="model" name="{obj.name}">'
        else:
            part_ext_num = max(
                1,
                min(
                    4,
                    int(explicit_part_ext)
                    if (explicit_part_ext and explicit_part_ext > 0 and not obj_zone_map)
                    else int(obj.extruder or 1),
                ),
            )
            t_rows_single: list[str] = []
            for f_idx, f in enumerate(faces):
                sup_code = sup_paint_map.get(f_idx, "")
                sup_attr = f' paint_supports="{sup_code}" slic3rpe:custom_supports="{sup_code}"' if sup_code else ""
                t_rows_single.append(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}"{sup_attr} />')
            t_lines = "\n".join(t_rows_single)
            obj_open = f'    <object id="{part_oid}" type="model" name="{obj.name}" p:extruder="{part_ext_num}">'

        xml_objects.append(
            f'{obj_open}\n'
            f'      <mesh>\n'
            f'        <vertices>\n{v_lines}\n        </vertices>\n'
            f'        <triangles>\n{t_lines}\n        </triangles>\n'
            f'      </mesh>\n'
            f'    </object>'
        )

        blocker_boxes = (
            _build_clustered_blocker_boxes(
                verts,
                faces,
                blocked_indices,
                forced_indices=[k for k, c in sup_paint_map.items() if c == "4"],
                pad_z_down_mm=0.5,
                pad_z_up_mm=1.2,
            )
            if blocked_indices
            else []
        )
        blocker_oids: list[int] = []
        for bm in blocker_boxes:
            b_oid = next_oid
            next_oid += 1
            blocker_oids.append(b_oid)
            b_vs = "\n".join(f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />' for v in bm.vertices)
            b_ts = "\n".join(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}" />' for f in bm.faces)
            xml_objects.append(
                f'    <object id="{b_oid}" type="model">\n'
                f'      <mesh>\n'
                f'        <vertices>\n{b_vs}\n        </vertices>\n'
                f'        <triangles>\n{b_ts}\n        </triangles>\n'
                f'      </mesh>\n'
                f'    </object>'
            )
        safe_name = (
            str(obj.name or f"Pieza_{part_oid}")
            .replace("&", "&amp;")
            .replace('"', "&quot;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

        if has_floating_parts:
            assembly_parts.append((part_oid, safe_name, part_ext_num, blocker_oids))
            continue

        if blocker_boxes:
            comp_lines = [
                f'        <component objectid="{part_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
            ]
            for b_oid in blocker_oids:
                comp_lines.append(
                    f'        <component objectid="{b_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
                )
            asm_oid = next_oid
            next_oid += 1
            xml_objects.append(
                f'    <object id="{asm_oid}" type="model">\n'
                f'      <components>\n'
                + "\n".join(comp_lines)
                + '\n      </components>\n    </object>'
            )
            xml_items.append(f'    <item objectid="{asm_oid}" printable="1" />')
            config_oid = asm_oid
        else:
            xml_items.append(f'    <item objectid="{part_oid}" printable="1" />')
            config_oid = part_oid
        ov = getattr(obj, "overrides", None)
        paint_mode = getattr(obj, "support_paint_mode", "auto")
        has_obj_paint = bool(sup_paint_map)
        meta_lines: list[str] = [
            f'    <metadata type="object" key="name" value="{safe_name}"/>'
        ]
        if part_ext_num is not None:
            meta_lines.append(f'    <metadata type="object" key="extruder" value="{part_ext_num}"/>')
        if paint_mode == "enforcers_only" and (ov is None or ov.enable_support != False):
            meta_lines.append('    <metadata type="object" key="enable_support" value="1"/>')
            if ov is None or ov.support_type == "inherit":
                meta_lines.append('    <metadata type="object" key="support_type" value="tree(manual)"/>')
        elif has_obj_paint and (ov is None or ov.enable_support == "inherit"):
            meta_lines.append('    <metadata type="object" key="enable_support" value="1"/>')
        if ov is not None:
            if ov.enable_support is True:
                meta_lines.append('    <metadata type="object" key="enable_support" value="1"/>')
            elif ov.enable_support is False:
                meta_lines.append('    <metadata type="object" key="enable_support" value="0"/>')
            if ov.support_type != "inherit":
                meta_lines.append(
                    f'    <metadata type="object" key="support_type" value="{ov.support_type}"/>'
                )
            if getattr(ov, "support_style", "inherit") != "inherit":
                meta_lines.append(
                    f'    <metadata type="object" key="support_style" value="{ov.support_style}"/>'
                )
            if ov.brim_type != "inherit":
                if ov.brim_type == "raft":
                    meta_lines.append('    <metadata type="object" key="brim_type" value="no_brim"/>')
                    r_val = int(uniform_raft_layers) if uniform_raft_layers is not None else int(ov.raft_layers)
                    meta_lines.append(
                        f'    <metadata type="object" key="raft_layers" value="{r_val}"/>'
                    )
                elif ov.brim_type == "no_brim":
                    meta_lines.append('    <metadata type="object" key="brim_type" value="no_brim"/>')
                    r_val = int(uniform_raft_layers) if uniform_raft_layers is not None else 0
                    meta_lines.append(f'    <metadata type="object" key="raft_layers" value="{r_val}"/>')
                else:
                    meta_lines.append(
                        f'    <metadata type="object" key="brim_type" value="{ov.brim_type}"/>'
                    )
                    meta_lines.append(
                        f'    <metadata type="object" key="brim_width" value="{float(ov.brim_width):g}"/>'
                    )
                    r_val = int(uniform_raft_layers) if uniform_raft_layers is not None else 0
                    meta_lines.append(f'    <metadata type="object" key="raft_layers" value="{r_val}"/>')
            elif uniform_raft_layers is not None:
                meta_lines.append(
                    f'    <metadata type="object" key="raft_layers" value="{int(uniform_raft_layers)}"/>'
                )
        elif uniform_raft_layers is not None:
            meta_lines.append(
                f'    <metadata type="object" key="raft_layers" value="{int(uniform_raft_layers)}"/>'
            )

        if blocker_oids:
            meta_lines.append(f'    <part id="{part_oid}" subtype="normal_part">')
            meta_lines.append(f'      <metadata key="name" value="{safe_name}"/>')
            if part_ext_num is not None:
                meta_lines.append(f'      <metadata key="extruder" value="{part_ext_num}"/>')
            meta_lines.append("    </part>")
            for k_b, b_oid in enumerate(blocker_oids, start=1):
                meta_lines.append(f'    <part id="{b_oid}" subtype="support_blocker">')
                meta_lines.append(f'      <metadata key="name" value="support_blocker_{k_b}"/>')
                meta_lines.append("    </part>")

        settings_chunks.append(f'  <object id="{config_oid}">')
        settings_chunks.extend(meta_lines)
        settings_chunks.append("  </object>")

    if has_floating_parts and assembly_parts:
        root_asm_oid = next_oid
        next_oid += 1
        root_comp_lines: list[str] = []
        root_meta_lines: list[str] = [
            '    <metadata type="object" key="name" value="Assembly"/>'
        ]
        if uniform_raft_layers is not None:
            root_meta_lines.append(
                f'    <metadata type="object" key="raft_layers" value="{int(uniform_raft_layers)}"/>'
            )
        for p_oid, p_name, p_ext, p_blockers in assembly_parts:
            root_comp_lines.append(
                f'        <component objectid="{p_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
            )
            root_meta_lines.append(f'    <part id="{p_oid}" subtype="normal_part">')
            root_meta_lines.append(f'      <metadata key="name" value="{p_name}"/>')
            if p_ext is not None:
                root_meta_lines.append(f'      <metadata key="extruder" value="{p_ext}"/>')
            root_meta_lines.append("    </part>")
            for k_b, b_oid in enumerate(p_blockers, start=1):
                root_comp_lines.append(
                    f'        <component objectid="{b_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
                )
                root_meta_lines.append(f'    <part id="{b_oid}" subtype="support_blocker">')
                root_meta_lines.append(f'      <metadata key="name" value="support_blocker_{k_b}"/>')
                root_meta_lines.append("    </part>")
        xml_objects.append(
            f'    <object id="{root_asm_oid}" type="model">\n'
            f'      <components>\n'
            + "\n".join(root_comp_lines)
            + '\n      </components>\n    </object>'
        )
        xml_items.append(f'    <item objectid="{root_asm_oid}" printable="1" />')
        settings_chunks.append(f'  <object id="{root_asm_oid}">')
        settings_chunks.extend(root_meta_lines)
        settings_chunks.append("  </object>")

    if not xml_objects:
        raise ValueError("No hay objetos activos válidos para ensamblar el .3mf.")

    meta_chunks: list[str] = [
        '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n',
    ]
    if has_any_paint or has_any_support_paint:
        meta_chunks.append('  <metadata name="BambuStudio:3mfVersion">1</metadata>\n')
    if has_any_paint:
        meta_chunks.append('  <metadata name="BambuStudio:MmPaintingVersion">1</metadata>\n')
    if has_any_support_paint:
        meta_chunks.append('  <metadata name="BambuStudio:FdmSupportsPaintingVersion">1</metadata>\n')
        meta_chunks.append('  <metadata name="slic3rpe:Version3mf">1</metadata>\n')
        meta_chunks.append('  <metadata name="slic3rpe:FdmSupportsPaintingVersion">1</metadata>\n')
    meta_block = "".join(meta_chunks)
    slic3rpe_ns = ' xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06"' if has_any_support_paint else ""
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" '
        'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"'
        + slic3rpe_ns
        + '>\n'
        '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n'
        + meta_block
        + '  <resources>\n'
        + "\n".join(xml_objects)
        + "\n  </resources>\n  <build>\n"
        + "\n".join(xml_items)
        + "\n  </build>\n</model>\n"
    )
    settings_chunks.append("</config>")
    model_settings_xml = "\n".join(settings_chunks) + "\n"

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n'
        '  <Default Extension="config" ContentType="text/xml" />\n'
        '</Types>\n'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2015/02/3dmodel" />\n'
        '</Relationships>\n'
    )

    out_3mf = job_dir / "scene_objects_assembled.3mf"
    with zipfile.ZipFile(out_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)
    return out_3mf


def _remap_preview_paint_map_to_raw(
    mesh_path: Path,
    raw_mesh: trimesh.Trimesh,
    raw_map: dict[Any, Any],
) -> dict[int, int]:
    """Si el usuario pintó sobre `_preview_v2.stl` (malla pesada >25MB), remapea índices al STL original por centroide 3D."""
    if not raw_map:
        return {}
    clean_map: dict[int, int] = {}
    for k, v in raw_map.items():
        try:
            ki = int(k)
            vi = int(v)
        except (TypeError, ValueError):
            continue
        if vi > 0:
            clean_map[ki] = vi
    if not clean_map:
        return {}

    preview_path = mesh_path.with_name(f"{mesh_path.stem}_preview_v2.stl")
    if not preview_path.is_file():
        return clean_map

    try:
        prev_mesh = load_raw_mesh(preview_path)
    except Exception:
        return clean_map

    n_prev = len(prev_mesh.faces)
    n_raw = len(raw_mesh.faces)
    if n_prev <= 0 or n_raw <= n_prev or max(clean_map.keys()) >= n_prev:
        return clean_map

    try:
        from scipy.spatial import cKDTree

        pv = np.asarray(prev_mesh.vertices, dtype=np.float64)
        pf = np.asarray(prev_mesh.faces, dtype=np.int64)
        p_cent = (pv[pf[:, 0]] + pv[pf[:, 1]] + pv[pf[:, 2]]) / 3.0
        p_labels = np.zeros(n_prev, dtype=np.int32)
        for ki, vi in clean_map.items():
            p_labels[ki] = vi

        rv = np.asarray(raw_mesh.vertices, dtype=np.float64)
        rf = np.asarray(raw_mesh.faces, dtype=np.int64)
        r_cent = (rv[rf[:, 0]] + rv[rf[:, 1]] + rv[rf[:, 2]]) / 3.0
        _, nn = cKDTree(p_cent).query(r_cent, workers=-1)
        r_labels = p_labels[nn]
        nz = np.flatnonzero(r_labels > 0)
        return {int(i): int(r_labels[i]) for i in nz}
    except Exception:
        return clean_map


def export_instances_with_support_paint_3mf(
    mesh_path: Path,
    job_dir: Path,
    printer: PrinterConfig,
    instances: list[ModelInstanceTransform],
) -> Path:
    """Exporta un modelo STL/3MF de instancia única/múltiple a `.3mf` con `slic3rpe:custom_supports`."""
    bed_cx, bed_cy = _bed_center_xy(printer)
    raw_mesh = load_raw_mesh(mesh_path)
    xml_objects: list[str] = []
    xml_items: list[str] = []
    settings_chunks: list[str] = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
    has_any_support_paint = False
    next_oid = 1

    for idx_i, inst in enumerate(instances, start=1):
        transformed = apply_transform_to_mesh(
            raw_mesh,
            scale_percent=inst.scale_percent,
            rot_x=inst.rot_x,
            rot_y=inst.rot_y,
            rot_z=inst.rot_z,
            scale_x=inst.scale_x,
            scale_y=inst.scale_y,
            scale_z=inst.scale_z,
            offset_x=bed_cx + inst.offset_x,
            offset_y=bed_cy + inst.offset_y,
            offset_z=inst.offset_z,
            drop_to_bed=inst.drop_to_bed,
            copy=True,
        )
        raw_sup_map = _remap_preview_paint_map_to_raw(
            mesh_path, raw_mesh, getattr(inst, "support_paint_map", None) or {}
        )
        sup_paint_map: dict[int, str] = {}
        blocked_indices: list[int] = []
        for k, v in raw_sup_map.items():
            code = _encode_custom_supports_attr(v)
            if code:
                try:
                    ki = int(k)
                    sup_paint_map[ki] = code
                    if code == "8":
                        blocked_indices.append(ki)
                except (TypeError, ValueError):
                    pass
        if sup_paint_map:
            has_any_support_paint = True

        raw_cmap = _remap_preview_paint_map_to_raw(
            mesh_path, raw_mesh, getattr(inst, "color_paint_map", None) or {}
        )
        color_paint_attr_map: dict[int, str] = {}
        if raw_cmap:
            base_code = _PAINT_DIRECT_CODE.get(1, "4")
            for f_i in range(len(transformed.faces)):
                color_paint_attr_map[f_i] = base_code
            for k, v in raw_cmap.items():
                try:
                    ki = int(k)
                    vi = int(v)
                except (TypeError, ValueError):
                    continue
                if 0 <= ki < len(transformed.faces) and 1 <= vi <= 4:
                    color_paint_attr_map[ki] = _PAINT_DIRECT_CODE[vi]

        part_oid = next_oid
        next_oid += 1

        verts, faces = _weld_vertices_preserve_faces(transformed.vertices, transformed.faces)
        v_lines = "\n".join(f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />' for v in verts)
        t_rows = []
        for f_idx, f in enumerate(faces):
            sc = sup_paint_map.get(f_idx, "")
            pc = color_paint_attr_map.get(f_idx, "")
            sa = f' paint_supports="{sc}" slic3rpe:custom_supports="{sc}"' if sc else ""
            pa = f' paint_color="{pc}"' if pc else ""
            t_rows.append(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}"{pa}{sa} />')
        t_lines = "\n".join(t_rows)
        xml_objects.append(
            f'    <object id="{part_oid}" type="model" name="Pieza_{idx_i}">\n'
            f'      <mesh>\n        <vertices>\n{v_lines}\n        </vertices>\n'
            f'        <triangles>\n{t_lines}\n        </triangles>\n      </mesh>\n    </object>'
        )

        blocker_boxes = (
            _build_clustered_blocker_boxes(
                verts,
                faces,
                blocked_indices,
                forced_indices=[k for k, c in sup_paint_map.items() if c == "4"],
                pad_z_down_mm=0.5,
                pad_z_up_mm=1.2,
            )
            if blocked_indices
            else []
        )
        blocker_oids: list[int] = []
        if blocker_boxes:
            comp_lines = [
                f'        <component objectid="{part_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
            ]
            for bm in blocker_boxes:
                b_oid = next_oid
                next_oid += 1
                blocker_oids.append(b_oid)
                b_vs = "\n".join(f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />' for v in bm.vertices)
                b_ts = "\n".join(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}" />' for f in bm.faces)
                xml_objects.append(
                    f'    <object id="{b_oid}" type="model">\n'
                    f'      <mesh>\n        <vertices>\n{b_vs}\n        </vertices>\n'
                    f'        <triangles>\n{b_ts}\n        </triangles>\n      </mesh>\n    </object>'
                )
                comp_lines.append(
                    f'        <component objectid="{b_oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />'
                )
            asm_oid = next_oid
            next_oid += 1
            xml_objects.append(
                f'    <object id="{asm_oid}" type="model">\n'
                f'      <components>\n'
                + "\n".join(comp_lines)
                + '\n      </components>\n    </object>'
            )
            xml_items.append(f'    <item objectid="{asm_oid}" printable="1" />')
            config_oid = asm_oid
        else:
            xml_items.append(f'    <item objectid="{part_oid}" printable="1" />')
            config_oid = part_oid

        settings_chunks.append(f'  <object id="{config_oid}">')
        settings_chunks.append(f'    <metadata type="object" key="name" value="Pieza_{idx_i}"/>')
        if getattr(inst, "support_paint_mode", "auto") == "enforcers_only":
            settings_chunks.append('    <metadata type="object" key="enable_support" value="1"/>')
            settings_chunks.append('    <metadata type="object" key="support_type" value="tree(manual)"/>')
        elif sup_paint_map:
            settings_chunks.append('    <metadata type="object" key="enable_support" value="1"/>')
        if blocker_oids:
            settings_chunks.append(f'    <part id="{part_oid}" subtype="normal_part">')
            settings_chunks.append(f'      <metadata key="name" value="Pieza_{idx_i}"/>')
            settings_chunks.append("    </part>")
            for k_b, b_oid in enumerate(blocker_oids, start=1):
                settings_chunks.append(f'    <part id="{b_oid}" subtype="support_blocker">')
                settings_chunks.append(f'      <metadata key="name" value="support_blocker_{k_b}"/>')
                settings_chunks.append("    </part>")
        settings_chunks.append("  </object>")

    settings_chunks.append("</config>")
    meta_block = (
        '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n'
        '  <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
        '  <metadata name="BambuStudio:FdmSupportsPaintingVersion">1</metadata>\n'
        '  <metadata name="slic3rpe:Version3mf">1</metadata>\n'
        '  <metadata name="slic3rpe:FdmSupportsPaintingVersion">1</metadata>\n'
        if has_any_support_paint
        else '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n'
    )
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">\n'
        '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n'
        + meta_block
        + '  <resources>\n'
        + "\n".join(xml_objects)
        + "\n  </resources>\n  <build>\n"
        + "\n".join(xml_items)
        + "\n  </build>\n</model>\n"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n'
        '  <Default Extension="config" ContentType="text/xml" />\n'
        '</Types>\n'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2015/02/3dmodel" />\n'
        '</Relationships>\n'
    )
    out_3mf = job_dir / "instances_support_paint.3mf"
    with zipfile.ZipFile(out_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", "\n".join(settings_chunks) + "\n")
    return out_3mf


def _find_cached_mesh_path(mesh_id: str | None) -> Path | None:
    """Busca un archivo de modelo en caché (`MESH_CACHE_DIR`) por `mesh_id`."""
    if not mesh_id:
        return None
    clean_id = "".join(ch for ch in str(mesh_id) if ch.isalnum() or ch in ("-", "_"))
    if not clean_id:
        return None
    for ext in (".stl", ".3mf", ".obj"):
        cand = MESH_CACHE_DIR / f"{clean_id}{ext}"
        if cand.is_file():
            return cand
    return None


def export_selection_to_file(
    mesh_id: str,
    out_dir: Path,
    printer: PrinterConfig,
    *,
    fmt: str = "3mf",
    apply_transforms: bool = True,
    center_on_bed: bool = True,
    scene_objects: list[SceneObjectTransform] | None = None,
    instances: list[ModelInstanceTransform] | None = None,
    part_extruder_map: dict[str, int] | None = None,
    filename_base: str = "export",
) -> Path:
    """Exporta las piezas seleccionadas (o el plato completo) a .3mf, .stl o .obj."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_base = re.sub(r"\.(stl|3mf|obj)$", "", (filename_base or "export").strip(), flags=re.IGNORECASE)
    safe_base = "".join(
        ch if ch.isalnum() or ch in ("-", "_", ".") else "_"
        for ch in raw_base
    ).strip("_.") or "export"
    fmt_clean = fmt.lower().strip(".")
    if fmt_clean not in ("stl", "3mf", "obj"):
        fmt_clean = "3mf"

    sc_list = list(scene_objects or [])
    inst_list = list(instances or [])
    if not apply_transforms:
        sc_list = [
            o.model_copy(
                update={
                    "rot_x": 0.0,
                    "rot_y": 0.0,
                    "rot_z": 0.0,
                    "scale_percent": 100.0,
                    "scale_x": None,
                    "scale_y": None,
                    "scale_z": None,
                }
            )
            for o in sc_list
        ]
        inst_list = [
            it.model_copy(
                update={
                    "rot_x": 0.0,
                    "rot_y": 0.0,
                    "rot_z": 0.0,
                    "scale_percent": 100.0,
                    "scale_x": None,
                    "scale_y": None,
                    "scale_z": None,
                }
            )
            for it in inst_list
        ]

    if center_on_bed and sc_list:
        cx_avg = sum(o.offset_x for o in sc_list) / len(sc_list)
        cy_avg = sum(o.offset_y for o in sc_list) / len(sc_list)
        if len(sc_list) == 1:
            sc_list = [
                sc_list[0].model_copy(
                    update={
                        "offset_x": 0.0,
                        "offset_y": 0.0,
                        "offset_z": 0.0,
                        "drop_to_bed": True,
                    }
                )
            ]
        else:
            # Conservar desplazamientos Z relativos en grupos apilados; si ninguno toca Z=0, bajar al bloque más bajo
            has_grounded = any(getattr(o, "drop_to_bed", True) or abs(float(o.offset_z)) < 1e-4 for o in sc_list)
            min_off_z = 0.0 if has_grounded else min(float(o.offset_z) for o in sc_list)
            sc_list = [
                o.model_copy(
                    update={
                        "offset_x": round(o.offset_x - cx_avg, 3),
                        "offset_y": round(o.offset_y - cy_avg, 3),
                        **(
                            {}
                            if has_grounded
                            else {"offset_z": round(float(o.offset_z) - min_off_z, 3)}
                        ),
                    }
                )
                for o in sc_list
            ]
    elif center_on_bed and inst_list:
        cx_avg = sum(it.offset_x for it in inst_list) / len(inst_list)
        cy_avg = sum(it.offset_y for it in inst_list) / len(inst_list)
        if len(inst_list) == 1:
            inst_list = [
                inst_list[0].model_copy(
                    update={
                        "offset_x": 0.0,
                        "offset_y": 0.0,
                        "offset_z": 0.0,
                        "drop_to_bed": True,
                    }
                )
            ]
        else:
            has_grounded = any(getattr(it, "drop_to_bed", True) or abs(float(it.offset_z)) < 1e-4 for it in inst_list)
            min_off_z = 0.0 if has_grounded else min(float(it.offset_z) for it in inst_list)
            inst_list = [
                it.model_copy(
                    update={
                        "offset_x": round(it.offset_x - cx_avg, 3),
                        "offset_y": round(it.offset_y - cy_avg, 3),
                        **(
                            {}
                            if has_grounded
                            else {"offset_z": round(float(it.offset_z) - min_off_z, 3)}
                        ),
                    }
                )
                for it in inst_list
            ]

    if fmt_clean == "3mf":
        if sc_list:
            assembled = assemble_scene_objects_for_slicer(
                mesh_id, sc_list, out_dir, printer, part_extruder_map=part_extruder_map
            )
            target = out_dir / f"{safe_base}.3mf"
            os.replace(assembled, target)
            return target
        cached_path = _find_cached_mesh_path(mesh_id)
        if cached_path is None:
            raise FileNotFoundError(f"No se encontró la malla en caché: {mesh_id}")
        eff_insts = inst_list or [ModelInstanceTransform()]
        if cached_path.suffix.lower() == ".3mf":
            parts_3mf = extract_3mf_parts_and_meshes(cached_path)
            paint_info = inspect_3mf_multicolor_info(cached_path)
            has_tri_paint = bool(paint_info.get("has_triangle_painting", False))
            if has_tri_paint:
                out_p = prepare_painted_3mf_for_slicer(
                    cached_path,
                    out_dir,
                    printer,
                    instances=eff_insts,
                    part_extruder_map=part_extruder_map,
                )
            elif len(parts_3mf) > 1:
                out_p, _ = transform_and_export_3mf_parts(
                    cached_path,
                    out_dir,
                    printer,
                    part_extruder_map=part_extruder_map,
                    instances=eff_insts,
                )
            else:
                out_p = export_instances_with_support_paint_3mf(
                    cached_path, out_dir, printer, eff_insts
                )
        else:
            out_p = export_instances_with_support_paint_3mf(
                cached_path, out_dir, printer, eff_insts
            )
        target = out_dir / f"{safe_base}.3mf"
        os.replace(out_p, target)
        return target

    # Formato .stl (binario) o .obj
    meshes_to_join: list[trimesh.Trimesh] = []
    bed_cx, bed_cy = _bed_center_xy(printer)
    if sc_list:
        for obj in sc_list:
            stl_p = get_scene_object_stl_path(mesh_id, obj.object_id)
            if stl_p is None:
                continue
            raw_m = load_raw_mesh(stl_p)
            tx_m = apply_transform_to_mesh(
                raw_m,
                scale_percent=obj.scale_percent,
                rot_x=obj.rot_x,
                rot_y=obj.rot_y,
                rot_z=obj.rot_z,
                scale_x=obj.scale_x,
                scale_y=obj.scale_y,
                scale_z=obj.scale_z,
                offset_x=0.0 if center_on_bed else bed_cx + obj.offset_x,
                offset_y=0.0 if center_on_bed else bed_cy + obj.offset_y,
                offset_z=obj.offset_z,
                drop_to_bed=obj.drop_to_bed,
                copy=False,
            )
            if center_on_bed and len(sc_list) > 1:
                tx_m.apply_translation([obj.offset_x, obj.offset_y, 0.0])
            meshes_to_join.append(tx_m)
    else:
        cached_path = _find_cached_mesh_path(mesh_id)
        if cached_path is None:
            raise FileNotFoundError(f"No se encontró la malla en caché: {mesh_id}")
        eff_insts = inst_list or [ModelInstanceTransform()]
        tx_m = load_and_transform_mesh(
            cached_path,
            printer=printer,
            instances=eff_insts,
        )
        if center_on_bed:
            b = tx_m.bounds
            cx = float((b[0][0] + b[1][0]) * 0.5)
            cy = float((b[0][1] + b[1][1]) * 0.5)
            min_z = float(b[0][2])
            tx_m.apply_translation([-cx, -cy, -min_z])
        meshes_to_join.append(tx_m)

    if not meshes_to_join:
        raise ValueError("No hay geometría válida para exportar.")
    combined = (
        meshes_to_join[0]
        if len(meshes_to_join) == 1
        else trimesh.util.concatenate(meshes_to_join)
    )
    if center_on_bed and sc_list:
        b = combined.bounds
        cx = float((b[0][0] + b[1][0]) * 0.5)
        cy = float((b[0][1] + b[1][1]) * 0.5)
        min_z = float(b[0][2])
        combined.apply_translation([-cx, -cy, -min_z])

    target = out_dir / f"{safe_base}.{fmt_clean}"
    exported = combined.export(file_type=fmt_clean)
    data_bytes = exported if isinstance(exported, (bytes, bytearray)) else str(exported).encode("utf-8")
    target.write_bytes(bytes(data_bytes))
    return target


def inject_support_blockers_into_3mf(
    model_path: Path,
    out_dir: Path,
    printer: PrinterConfig,
    blockers: list[Any],
) -> Path:
    """Empaqueta el modelo (.stl o .3mf) junto con volúmenes `subtype='support_blocker'` en un .3mf."""
    if not blockers:
        return model_path

    bed_cx, bed_cy = _bed_center_xy(printer)
    blocker_meshes: list[tuple[str, trimesh.Trimesh]] = []
    for idx, b in enumerate(blockers, start=1):
        bx = float(getattr(b, "x", 0.0) if not isinstance(b, dict) else b.get("x", 0.0))
        by = float(getattr(b, "y", 0.0) if not isinstance(b, dict) else b.get("y", 0.0))
        bz = float(getattr(b, "z", 0.0) if not isinstance(b, dict) else b.get("z", 0.0))
        rad = max(1.0, min(80.0, float(getattr(b, "radius", 10.0) if not isinstance(b, dict) else b.get("radius", 10.0))))
        sph = trimesh.creation.icosphere(subdivisions=2, radius=rad)
        sph.apply_translation([bed_cx + bx, bed_cy + by, max(0.0, bz)])
        blocker_meshes.append((f"support_blocker_{idx}", sph))

    def _mesh_obj_xml(obj_id: int, m: trimesh.Trimesh) -> str:
        vs = "\n".join(
            f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />'
            for v in m.vertices
        )
        ts = "\n".join(
            f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}" />'
            for f in m.faces
        )
        return (
            f'    <object id="{obj_id}" type="model">\n'
            f"      <mesh>\n"
            f"        <vertices>\n{vs}\n        </vertices>\n"
            f"        <triangles>\n{ts}\n        </triangles>\n"
            f"      </mesh>\n"
            f"    </object>"
        )

    out_3mf = out_dir / "model_with_blockers.3mf"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        '<Default Extension="config" ContentType="text/xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )

    if model_path.suffix.lower() != ".3mf":
        base_mesh = load_raw_mesh(model_path)
        obj_blocks = [_mesh_obj_xml(2, base_mesh)]
        comp_blocks = ['        <component objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 0" />']
        part_blocks = ['    <part id="2" subtype="normal_part"><metadata key="name" value="model"/></part>']
        for i, (bname, bm) in enumerate(blocker_meshes, start=3):
            obj_blocks.append(_mesh_obj_xml(i, bm))
            comp_blocks.append(f'        <component objectid="{i}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />')
            part_blocks.append(
                f'    <part id="{i}" subtype="support_blocker"><metadata key="name" value="{bname}"/></part>'
            )
        model_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<model unit="millimeter" xml:lang="en-US" '
            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
            'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">\n'
            '  <metadata name="Application">OrcaSlicer-2.2.0</metadata>\n'
            "  <resources>\n"
            + "\n".join(obj_blocks)
            + '\n    <object id="1" type="model">\n      <components>\n'
            + "\n".join(comp_blocks)
            + "\n      </components>\n    </object>\n  </resources>\n  <build>\n"
            '    <item objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0" printable="1" />\n'
            "  </build>\n</model>\n"
        )
        settings_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <object id="1">\n'
            '    <metadata key="name" value="model"/>\n'
            + "\n".join(part_blocks)
            + "\n  </object>\n</config>\n"
        )
        with zipfile.ZipFile(out_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels_xml)
            zf.writestr("3D/3dmodel.model", model_xml)
            zf.writestr("Metadata/model_settings.config", settings_xml)
        return out_3mf

    with zipfile.ZipFile(model_path, "r") as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    model_key = next((k for k in entries if k.lower() == "3d/3dmodel.model"), None)
    if not model_key:
        return model_path

    model_text = entries[model_key].decode("utf-8", errors="ignore")
    used_ids = [int(x) for x in re.findall(r'<object\b[^>]*\bid="(\d+)"', model_text)]
    next_id = (max(used_ids) if used_ids else 10) + 1
    has_components = "</components>" in model_text

    extra_objs: list[str] = []
    extra_comps: list[str] = []
    extra_parts: list[str] = []
    for bname, bm in blocker_meshes:
        oid = next_id
        next_id += 1
        extra_objs.append(_mesh_obj_xml(oid, bm))
        extra_comps.append(f'        <component objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />')
        extra_parts.append(
            f'    <part id="{oid}" subtype="support_blocker"><metadata key="name" value="{bname}"/></part>'
        )

    asm_id: int | None = None
    orig_item_id: int | None = None
    if has_components:
        model_text = model_text.replace("</components>", "\n".join(extra_comps) + "\n      </components>", 1)
    else:
        m_item = re.search(r'<item\b[^>]*\bobjectid="(\d+)"', model_text)
        orig_item_id = int(m_item.group(1)) if m_item else (used_ids[0] if used_ids else 1)
        asm_id = next_id
        next_id += 1
        asm_obj = (
            f'    <object id="{asm_id}" type="model">\n'
            f"      <components>\n"
            f'        <component objectid="{orig_item_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0" />\n'
            + "\n".join(extra_comps)
            + "\n      </components>\n    </object>"
        )
        extra_objs.append(asm_obj)
        model_text = re.sub(
            r'(<item\b[^>]*\bobjectid=")\d+(")',
            rf'\g<1>{asm_id}\g<2>',
            model_text,
            count=1,
        )

    model_text = model_text.replace("</resources>", "\n".join(extra_objs) + "\n  </resources>", 1)
    entries[model_key] = model_text.encode("utf-8")

    cfg_key = next((k for k in entries if k.lower() == "metadata/model_settings.config"), None)
    if cfg_key:
        cfg_text = entries[cfg_key].decode("utf-8", errors="ignore")
        if asm_id is not None and orig_item_id is not None:
            cfg_text = re.sub(
                rf'(<object\b[^>]*\bid="){orig_item_id}(")',
                rf'\g<1>{asm_id}\g<2>',
                cfg_text,
                count=1,
            )
        if "</object>" in cfg_text:
            cfg_text = cfg_text.replace("</object>", "\n".join(extra_parts) + "\n  </object>", 1)
        entries[cfg_key] = cfg_text.encode("utf-8")
    else:
        root_obj_id = asm_id if asm_id is not None else 1
        entries["Metadata/model_settings.config"] = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <object id="{root_obj_id}">\n'
            + "\n".join(extra_parts)
            + "\n  </object>\n</config>\n"
        ).encode("utf-8")

    with zipfile.ZipFile(out_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for k, v in entries.items():
            zout.writestr(k, v)
    return out_3mf


def analyze_piece_supports_geometry(
    mesh: trimesh.Trimesh,
    *,
    object_id: str,
    name: str,
) -> dict[str, Any]:
    """Analiza voladizos (>45°), rayos -Z y clústeres de contacto para una malla ya transformada en cama."""
    work = mesh
    if len(work.faces) > 35000:
        try:
            work = work.simplify_quadric_decimation(face_count=15000)
        except Exception:
            step = max(1, len(work.faces) // 15000)
            idx = np.arange(0, len(work.faces), step, dtype=np.int64)[:15000]
            work = work.submesh([idx], append=True)

    if len(work.faces) == 0:
        return {
            "object_id": object_id,
            "name": name,
            "overhang_percent": 0.0,
            "flat_overhang_percent": 0.0,
            "organic_overhang_percent": 0.0,
            "mean_z_mm": 0.0,
            "max_z_mm": 0.0,
            "hits_bed_ratio": 1.0,
            "hits_model_ratio": 0.0,
            "base_area_mm2": 0.0,
            "slenderness": 1.0,
            "contact_clusters": [],
        }

    bounds = work.bounds
    z_min = float(bounds[0][2])
    z_max = float(bounds[1][2])
    height_z = max(1.0, z_max - z_min)

    normals = np.asarray(work.face_normals, dtype=np.float64)
    areas = np.asarray(work.area_faces, dtype=np.float64)
    centers = np.asarray(work.triangles_center, dtype=np.float64)
    total_area = float(np.sum(areas)) or 1.0

    # Área de contacto en base (Z <= z_min + 0.6 mm y normal hacia abajo)
    base_mask = (centers[:, 2] <= (z_min + 0.6)) & (normals[:, 2] <= -0.85)
    base_area_mm2 = float(np.sum(areas[base_mask]))
    if base_area_mm2 < 1.0:
        ext = work.extents
        base_area_mm2 = max(10.0, float(ext[0] * ext[1]) * 0.25)
    slenderness = round(height_z / max(math.sqrt(base_area_mm2), 1.0), 2)

    # Voladizos > ~35° por encima de la base (nz < -0.58) omitiendo biseles < 0.8 mm en Z=0
    ov_mask = (normals[:, 2] < -0.58) & (centers[:, 2] > (z_min + 0.8))
    ov_indices = np.where(ov_mask)[0]
    if len(ov_indices) == 0:
        return {
            "object_id": object_id,
            "name": name,
            "overhang_percent": 0.0,
            "flat_overhang_percent": 0.0,
            "organic_overhang_percent": 0.0,
            "mean_z_mm": 0.0,
            "max_z_mm": 0.0,
            "hits_bed_ratio": 1.0,
            "hits_model_ratio": 0.0,
            "base_area_mm2": round(base_area_mm2, 1),
            "slenderness": slenderness,
            "contact_clusters": [],
        }

    ov_areas = areas[ov_indices]
    ov_normals = normals[ov_indices]
    ov_centers = centers[ov_indices]
    ov_total_area = float(np.sum(ov_areas)) or 1.0
    overhang_percent = round((ov_total_area / total_area) * 100.0, 2)

    flat_mask = ov_normals[:, 2] < -0.92
    flat_area = float(np.sum(ov_areas[flat_mask]))
    flat_overhang_percent = round((flat_area / ov_total_area) * 100.0, 1)
    organic_overhang_percent = round(100.0 - flat_overhang_percent, 1)

    mean_z_mm = round(float(np.average(ov_centers[:, 2], weights=ov_areas)), 2)
    max_z_mm = round(float(np.max(ov_centers[:, 2])), 2)

    # Agrupar en clústeres espaciales (celdas ~14 mm en XY y ~10 mm en Z)
    buckets: dict[tuple[int, int, int], list[int]] = {}
    for local_i in range(len(ov_indices)):
        pt = ov_centers[local_i]
        key = (int(math.floor(pt[0] / 14.0)), int(math.floor(pt[1] / 14.0)), int(math.floor(pt[2] / 10.0)))
        buckets.setdefault(key, []).append(local_i)

    # Priorizar clústeres elevados y relevantes, manteniendo hasta 28 zonas
    sorted_buckets = sorted(
        buckets.values(),
        key=lambda idxs: float(np.sum(ov_areas[idxs])) * (1.0 + 0.04 * float(np.mean(ov_centers[idxs, 2]))),
        reverse=True,
    )[:28]

    piece_cx = float((bounds[0][0] + bounds[1][0]) * 0.5)
    piece_cy = float((bounds[0][1] + bounds[1][1]) * 0.5)

    cluster_origins: list[list[float]] = []
    cluster_meta: list[tuple[float, bool, float]] = []
    for idxs in sorted_buckets:
        c_areas = ov_areas[idxs]
        c_pts = ov_centers[idxs]
        c_norms = ov_normals[idxs]
        w_sum = float(np.sum(c_areas)) or 1.0
        pos = np.average(c_pts, axis=0, weights=c_areas)
        is_flat = float(np.mean(c_norms[:, 2])) < -0.90
        radius = max(1.8, min(14.0, math.sqrt(w_sum / math.pi)))
        cluster_origins.append([float(pos[0]), float(pos[1]), float(pos[2])])
        cluster_meta.append((w_sum, is_flat, radius))

    # Rayos verticales hacia -Z para saber si golpean cama (Z=0) o modelo
    hits_model_count = 0
    contact_clusters: list[dict[str, Any]] = []
    if cluster_origins:
        ray_origins = np.array([[p[0], p[1], p[2] - 0.18] for p in cluster_origins], dtype=np.float64)
        ray_dirs = np.tile(np.array([[0.0, 0.0, -1.0]], dtype=np.float64), (len(ray_origins), 1))
        hit_map: dict[int, float] = {}
        try:
            locs, idx_ray, _ = work.ray.intersects_location(ray_origins, ray_dirs, multiple_hits=False)
            for r_i, loc in zip(idx_ray, locs):
                hz = float(loc[2])
                if hz > 0.25 and hz < float(cluster_origins[r_i][2]) - 0.25:
                    hit_map[int(r_i)] = hz
        except Exception:
            hit_map = {}

        for i, pos in enumerate(cluster_origins):
            w_sum, is_flat, radius = cluster_meta[i]
            hz = hit_map.get(i)
            hits_model = hz is not None
            if hits_model:
                hits_model_count += 1
            bz = round(float(hz if hz is not None else 0.0), 2)
            bx, by = float(pos[0]), float(pos[1])
            if not hits_model:
                dx = bx - piece_cx
                dy = by - piece_cy
                d_xy = math.hypot(dx, dy)
                if d_xy > 0.5:
                    shift = min(6.5, max(2.5, float(pos[2]) * 0.12))
                    bx += (dx / d_xy) * shift
                    by += (dy / d_xy) * shift
            contact_clusters.append(
                {
                    "position": [round(pos[0], 2), round(pos[1], 2), round(pos[2], 2)],
                    "base_position": [round(bx, 2), round(by, 2), bz],
                    "radius_mm": round(float(radius), 2),
                    "area_mm2": round(float(w_sum), 1),
                    "is_flat": bool(is_flat),
                    "hits_model": bool(hits_model),
                }
            )

    n_cl = max(1, len(contact_clusters))
    hits_model_ratio = round(hits_model_count / n_cl, 2)
    hits_bed_ratio = round(1.0 - hits_model_ratio, 2)

    return {
        "object_id": object_id,
        "name": name,
        "overhang_percent": overhang_percent,
        "flat_overhang_percent": flat_overhang_percent,
        "organic_overhang_percent": organic_overhang_percent,
        "mean_z_mm": mean_z_mm,
        "max_z_mm": max_z_mm,
        "hits_bed_ratio": hits_bed_ratio,
        "hits_model_ratio": hits_model_ratio,
        "base_area_mm2": round(base_area_mm2, 1),
        "slenderness": slenderness,
        "contact_clusters": contact_clusters,
    }


def analyze_plate_supports_geometry(
    mesh_id: str | None,
    printer: PrinterConfig,
    *,
    scene_objects: list[SceneObjectTransform] | None = None,
    instances: list[ModelInstanceTransform] | None = None,
    scale_percent: float = 100.0,
    scale_x: float | None = None,
    scale_y: float | None = None,
    scale_z: float | None = None,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    offset_z: float = 0.0,
    drop_to_bed: bool = True,
) -> list[dict[str, Any]]:
    """Analiza geometría de voladizos de todas las piezas activas del plato con su transformación."""
    if not mesh_id:
        raise ValueError("Debes cargar un modelo 3D antes de analizar soportes.")
    def _recenter_clusters(res_dict: dict[str, Any]) -> dict[str, Any]:
        cx_bed, cy_bed = _bed_center_xy(printer)
        if abs(cx_bed) > 1e-6 or abs(cy_bed) > 1e-6:
            for cl in res_dict.get("contact_clusters") or []:
                cl["position"][0] = round(float(cl["position"][0]) - cx_bed, 2)
                cl["position"][1] = round(float(cl["position"][1]) - cy_bed, 2)
                cl["base_position"][0] = round(float(cl["base_position"][0]) - cx_bed, 2)
                cl["base_position"][1] = round(float(cl["base_position"][1]) - cy_bed, 2)
        return res_dict

    results: list[dict[str, Any]] = []
    if scene_objects:
        for obj in scene_objects:
            stl_p = get_scene_object_stl_path(mesh_id, obj.object_id)
            if stl_p is None:
                continue
            raw_m = load_raw_mesh(stl_p)
            tx_m = apply_transform_to_mesh(
                raw_m,
                printer=printer,
                scale_percent=obj.scale_percent,
                scale_x=obj.scale_x,
                scale_y=obj.scale_y,
                scale_z=obj.scale_z,
                rot_x=obj.rot_x,
                rot_y=obj.rot_y,
                rot_z=obj.rot_z,
                offset_x=obj.offset_x,
                offset_y=obj.offset_y,
                offset_z=obj.offset_z,
                drop_to_bed=obj.drop_to_bed,
                copy=False,
            )
            results.append(
                _recenter_clusters(
                    analyze_piece_supports_geometry(tx_m, object_id=obj.object_id, name=obj.name)
                )
            )
        if results:
            return results

    # Modelo único o instancias de un único STL/3MF
    cached_path: Path | None = None
    for ext in (".3mf", ".stl", ".obj", ".amf"):
        cand = MESH_CACHE_DIR / f"{mesh_id}{ext}"
        if cand.is_file():
            cached_path = cand
            break
    if cached_path is None:
        raise FileNotFoundError(f"Modelo '{mesh_id}' no encontrado en caché.")

    raw_base = load_raw_mesh(cached_path)
    inst_list = list(instances or [])
    if not inst_list:
        tx_m = apply_transform_to_mesh(
            raw_base,
            printer=printer,
            scale_percent=scale_percent,
            scale_x=scale_x,
            scale_y=scale_y,
            scale_z=scale_z,
            rot_x=rot_x,
            rot_y=rot_y,
            rot_z=rot_z,
            offset_x=offset_x,
            offset_y=offset_y,
            offset_z=offset_z,
            drop_to_bed=drop_to_bed,
            copy=True,
        )
        return [
            _recenter_clusters(
                analyze_piece_supports_geometry(tx_m, object_id="inst_1", name="Pieza #1")
            )
        ]

    for idx, inst in enumerate(inst_list):
        tx_m = apply_transform_to_mesh(
            raw_base,
            printer=printer,
            scale_percent=inst.scale_percent,
            scale_x=inst.scale_x,
            scale_y=inst.scale_y,
            scale_z=inst.scale_z,
            rot_x=inst.rot_x,
            rot_y=inst.rot_y,
            rot_z=inst.rot_z,
            offset_x=inst.offset_x,
            offset_y=inst.offset_y,
            offset_z=inst.offset_z,
            drop_to_bed=inst.drop_to_bed,
            copy=True,
        )
        results.append(
            _recenter_clusters(
                analyze_piece_supports_geometry(
                    tx_m,
                    object_id=inst.instance_id or f"inst_{idx + 1}",
                    name=f"Pieza #{idx + 1}",
                )
            )
        )
    return results
