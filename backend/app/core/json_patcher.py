"""Parcheador dinámico de perfiles JSON maestros por trabajo de laminado."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import (
    DEFAULT_SUPPORT_Z_BY_MATERIAL,
    FILAMENTS_DIR,
    MATERIAL_TO_PROFILE,
    PRESET_TO_PROFILE,
    PROCESS_DIR,
    clamp_speed_by_volumetric_flow,
    compute_default_support_xy,
    compute_heterogeneous_speed_cap,
    compute_lithophane_process_overrides,
    compute_optimal_temperatures,
    get_machine_thermal_kinematic_limits,
    get_optimal_chamber_config,
    get_printer_config,
    get_slot_volumetric_limit,
    load_catalog,
    negotiate_multimaterial_bed_temp,
)
from app.models.schemas import ExtruderSlotConfig, SliceRequest

LINE_WIDTH_SCALE_KEYS: dict[str, float] = {
    "line_width": 1.05,
    "outer_wall_line_width": 1.05,
    "inner_wall_line_width": 1.125,
    "initial_layer_line_width": 1.25,
    "internal_solid_infill_line_width": 1.05,
    "sparse_infill_line_width": 1.125,
    "top_surface_line_width": 1.05,
    "support_line_width": 1.0,
}

DEFAULT_SLOT_COLORS: tuple[str, str, str, str] = (
    "#22d3ee",
    "#f97316",
    "#22c55e",
    "#a855f7",
)

# Claves vectoriales que deben existir en los 4 JSONs de Creator 5 Pro para evitar
# `ConfigOptionVector::set_with_restore_2(): invalid size found` al mezclar PLA/PETG/ABS/TPU
CREATOR_UNIFORM_FILAMENT_DEFAULTS: dict[str, list[str]] = {
    "additional_cooling_fan_speed": ["70"],
    "enable_pressure_advance": ["1"],
    "pressure_advance": ["0.045"],
    "z_hop": ["0.2"],
    "z_hop_types": ["Slope Lift"],
    "wipe": ["1"],
    "wipe_distance": ["1.5"],
    "retract_before_wipe": ["70%"],
    "filament_retraction_length": ["1.2"],
    "filament_retraction_speed": ["40"],
    "filament_deretraction_speed": ["35"],
    "retraction_length_when_changing_material": ["1.6"],
    "support_material_interface_fan_speed": ["-1"],
}


@dataclass(frozen=True)
class PatchedProfileSet:
    """Rutas de perfiles clonados y parcheados dentro de `backend/temp/<job_id>/`."""

    job_dir: Path
    machine_json: Path
    filament_json: Path
    filament_jsons: list[Path]
    process_json: Path
    filament_slots: int
    volumetric_guard: dict[str, Any] | None = None


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


VALID_SUPPORT_TYPES: tuple[str, ...] = (
    "normal(auto)",
    "tree(auto)",
    "normal(manual)",
    "tree(manual)",
)
VALID_BRIM_TYPES: tuple[str, ...] = (
    "auto_brim",
    "brim_ears",
    "painted",
    "outer_only",
    "inner_only",
    "outer_and_inner",
    "no_brim",
)


def _save_json(path: Path, data: dict[str, Any]) -> None:
    """Escritura atómica de JSON (write + flush + os.fsync + os.replace)."""
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


def _safe_float_str(
    raw: Any,
    default: float,
    min_val: float,
    max_val: float,
    decimals: int = 2,
) -> str:
    try:
        cleaned = str(raw).strip().rstrip("%")
        val = float(cleaned)
    except (TypeError, ValueError):
        val = default
    if not math.isfinite(val):
        val = default
    val = max(min_val, min(max_val, val))
    if decimals == 0:
        return str(int(round(val)))
    return f"{val:.{decimals}f}"


def _fmt(val: float, decimals: int = 2) -> str:
    """Formatea un float finito con `decimals` decimales (o entero si `decimals <= 0`)."""
    if not math.isfinite(val):
        val = 0.0
    if decimals <= 0:
        return str(int(round(val)))
    formatted = f"{val:.{decimals}f}"
    return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted


def _hex_luminance(hex_color: str) -> float:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) < 6:
        return 0.5
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    except ValueError:
        return 0.5


def _scale_flush_volumes_matrix(
    process_data: dict[str, Any],
    slot_colors: list[str] | None = None,
    *,
    factor: float = 1.20,
) -> None:
    """Escala `flush_volumes_matrix` (descarga externa) en transiciones oscuro→claro sin tocar relleno ni torre."""
    raw_mat = process_data.get("flush_volumes_matrix")
    n_tools = 4
    if isinstance(raw_mat, list) and len(raw_mat) >= 4:
        n_tools = int(round(len(raw_mat) ** 0.5)) or 4
        vals = []
        for x in raw_mat:
            try:
                vals.append(float(x))
            except (TypeError, ValueError):
                vals.append(140.0)
    else:
        vals = [0.0 if (i // n_tools) == (i % n_tools) else 140.0 for i in range(n_tools * n_tools)]

    colors = list(slot_colors or [])
    scaled: list[str] = []
    for idx, v in enumerate(vals):
        r = idx // n_tools
        c = idx % n_tools
        if r == c:
            scaled.append("0")
            continue
        is_dark_to_light = True
        if r < len(colors) and c < len(colors) and colors[r] and colors[c]:
            lum_from = _hex_luminance(colors[r])
            lum_to = _hex_luminance(colors[c])
            is_dark_to_light = lum_from < 0.35 and lum_to > 0.50
        eff = v * factor if is_dark_to_light else v
        scaled.append(str(int(round(max(0.0, min(800.0, eff))))))

    process_data["flush_volumes_matrix"] = scaled
    process_data["flush_into_infill"] = "0"
    process_data["flush_into_objects"] = "0"


def _apply_ai_quality_overrides(
    process_data: dict[str, Any],
    machine_data: dict[str, Any],
    filament_jsons: list[Path],
    request: SliceRequest,
) -> None:
    """Inyecta parámetros reales seleccionados en el árbol de Análisis IA (quality_overrides)."""
    raw = {str(x).strip() for x in (getattr(request, "quality_overrides", None) or []) if str(x).strip()}
    if not raw:
        return
    if "full_character_polish" in raw:
        raw |= {"adaptive_layers", "dense_support_interface", "high_contrast_purge"}

    if "adaptive_layers" in raw:
        mat_low = str(getattr(request, "material", "pla") or "pla").strip().lower()
        adap_min = "0.12" if mat_low in ("petg", "abs", "asa") else ("0.16" if mat_low == "tpu" else "0.08")
        adap_max = "0.20" if mat_low in ("petg", "pla") else "0.24"
        process_data["adaptive_layer_height"] = "1"
        machine_data["adaptive_layer_height"] = "1"
        if isinstance(machine_data.get("min_layer_height"), list) and machine_data["min_layer_height"]:
            machine_data["min_layer_height"] = [adap_min for _ in machine_data["min_layer_height"]]
        if isinstance(machine_data.get("max_layer_height"), list) and machine_data["max_layer_height"]:
            machine_data["max_layer_height"] = [adap_max for _ in machine_data["max_layer_height"]]

    if "dense_support_interface" in raw:
        mat_low = str(getattr(request, "material", "pla") or "pla").strip().lower()
        sup_style_low = str(getattr(request, "support_style", "") or "").strip().lower()
        is_org = sup_style_low in ("organic", "tree_hybrid") or "tree" in str(getattr(request, "support_type", "")).lower()
        eff_pat = "concentric" if is_org else "rectilinear"
        if mat_low == "petg":
            eff_top_z = max(0.26, min(0.32, float(getattr(request, "support_z_distance", 0.28) or 0.28)))
            eff_bot_z = 0.25
            eff_xy = max(0.65, min(0.80, float(getattr(request, "support_xy_distance", 0.70) or 0.70)))
            eff_top_layers = 3
            eff_bot_layers = 2
            eff_spacing = 0.12
            eff_angle = 42
            eff_bridge = 22
            eff_fan = 90
        elif mat_low in ("abs", "asa"):
            eff_top_z = max(0.22, min(0.28, float(getattr(request, "support_z_distance", 0.24) or 0.24)))
            eff_bot_z = 0.22
            eff_xy = max(0.60, float(getattr(request, "support_xy_distance", 0.65) or 0.65))
            eff_top_layers = 3
            eff_bot_layers = 2
            eff_spacing = 0.15
            eff_angle = 45
            eff_bridge = 25
            eff_fan = 20
        elif mat_low == "tpu":
            eff_top_z = max(0.28, float(getattr(request, "support_z_distance", 0.32) or 0.32))
            eff_bot_z = 0.25
            eff_xy = max(0.75, float(getattr(request, "support_xy_distance", 0.80) or 0.80))
            eff_top_layers = 2
            eff_bot_layers = 2
            eff_spacing = 0.25
            eff_angle = 50
            eff_bridge = 20
            eff_fan = 70
        else:
            eff_top_z = max(0.18, min(0.22, float(getattr(request, "support_z_distance", 0.18) or 0.18)))
            eff_bot_z = 0.20
            eff_xy = max(0.55, min(0.65, float(getattr(request, "support_xy_distance", 0.60) or 0.60)))
            eff_top_layers = 3
            eff_bot_layers = 2
            eff_spacing = 0.10
            eff_angle = 45
            eff_bridge = 25
            eff_fan = 100

        process_data["support_interface_top_layers"] = str(eff_top_layers)
        process_data["support_interface_bottom_layers"] = str(eff_bot_layers)
        process_data["support_interface_pattern"] = eff_pat
        process_data["support_interface_spacing"] = _fmt(eff_spacing, 2)
        process_data["support_threshold_angle"] = str(eff_angle)
        process_data["support_top_z_distance"] = _fmt(eff_top_z, 2)
        process_data["support_bottom_z_distance"] = _fmt(eff_bot_z, 2)
        process_data["support_object_xy_distance"] = _fmt(eff_xy, 2)
        process_data["bridge_speed"] = str(eff_bridge)
        for f_path in filament_jsons:
            try:
                f_data = _load_json(f_path)
                f_data["overhang_fan_speed"] = [str(eff_fan)]
                f_data["bridge_fan_speed"] = [str(eff_fan)]
                _save_json(f_path, f_data)
            except Exception:
                pass

    if "high_contrast_purge" in raw:
        process_data["avoid_crossing_perimeters"] = "1"
        process_data["flush_into_infill"] = "0"
        process_data["flush_into_support"] = "1"
        process_data["flush_into_objects"] = "0"
        slot_colors = [
            str(getattr(s, "color", "") or "")
            for s in (getattr(request, "extruders_config", None) or [])
        ]
        _scale_flush_volumes_matrix(process_data, slot_colors=slot_colors, factor=1.20)
        try:
            cur_fm = float(str(process_data.get("flush_multiplier", "1.0") or "1.0"))
        except ValueError:
            cur_fm = 1.0
        process_data["flush_multiplier"] = f"{max(cur_fm, 1.20):.2f}"
        if str(process_data.get("enable_prime_tower", "0")) == "1":
            try:
                cur_pv = float(str(process_data.get("prime_volume", "5") or "5"))
            except ValueError:
                cur_pv = 5.0
            process_data["prime_volume"] = _fmt(min(max(cur_pv, 5.0), 8.0), 0)
            try:
                cur_pw = float(str(process_data.get("prime_tower_width", "20") or "20"))
            except ValueError:
                cur_pw = 20.0
            process_data["prime_tower_width"] = _fmt(max(cur_pw, 20.0), 1)


def _validate_and_normalize_process_data(process_data: dict[str, Any]) -> None:
    """Verifica tipos y rangos válidos del esquema Flash Studio / OrcaSlicer."""
    # Traducir/limpiar clave ajena `support_placement` si existiera en algún JSON legado
    legacy_placement = process_data.pop("support_placement", None)
    if legacy_placement is not None and "support_on_build_plate_only" not in process_data:
        process_data["support_on_build_plate_only"] = (
            "1" if str(legacy_placement).lower() in ("buildplate", "build_plate_only", "1", "true") else "0"
        )

    sup_type = str(process_data.get("support_type", "tree(auto)")).strip()
    if sup_type not in VALID_SUPPORT_TYPES:
        sup_type = "tree(auto)"
    process_data["support_type"] = sup_type

    plate_raw = str(process_data.get("support_on_build_plate_only", "0")).strip().lower()
    process_data["support_on_build_plate_only"] = "1" if plate_raw in ("1", "true", "yes") else "0"

    brim_type = str(process_data.get("brim_type", "no_brim")).strip()
    if brim_type not in VALID_BRIM_TYPES:
        brim_type = "no_brim"
    process_data["brim_type"] = brim_type

    process_data["brim_width"] = _safe_float_str(
        process_data.get("brim_width", "5"), default=5.0, min_val=0.0, max_val=100.0, decimals=0
    )
    process_data["support_top_z_distance"] = _safe_float_str(
        process_data.get("support_top_z_distance", "0.20"), default=0.20, min_val=0.0, max_val=2.0, decimals=2
    )
    process_data["support_bottom_z_distance"] = _safe_float_str(
        process_data.get("support_bottom_z_distance", process_data["support_top_z_distance"]),
        default=0.20,
        min_val=0.0,
        max_val=2.0,
        decimals=2,
    )
    process_data["support_object_xy_distance"] = _safe_float_str(
        process_data.get("support_object_xy_distance", "0.50"), default=0.50, min_val=0.0, max_val=10.0, decimals=2
    )
    process_data["support_interface_top_layers"] = _safe_float_str(
        process_data.get("support_interface_top_layers", "2"), default=2.0, min_val=0.0, max_val=10.0, decimals=0
    )
    process_data["support_interface_spacing"] = _safe_float_str(
        process_data.get("support_interface_spacing", "0.25"), default=0.25, min_val=0.0, max_val=5.0, decimals=2
    )


def _apply_bed_temps(filament_data: dict[str, Any], bed_temp: int) -> None:
    bed_str = [str(bed_temp)]
    for bed_key in (
        "hot_plate_temp",
        "hot_plate_temp_initial_layer",
        "textured_plate_temp",
        "textured_plate_temp_initial_layer",
        "eng_plate_temp",
        "eng_plate_temp_initial_layer",
        "cool_plate_temp",
        "cool_plate_temp_initial_layer",
    ):
        filament_data[bed_key] = bed_str


def _build_creator_slots(request: SliceRequest) -> list[ExtruderSlotConfig]:
    by_idx = {s.extruder_index: s for s in (request.extruders_config or [])}
    init_temp = request.nozzle_temp_initial_layer or request.nozzle_temp
    slots: list[ExtruderSlotConfig] = []
    for idx in range(4):
        if idx in by_idx:
            slots.append(by_idx[idx])
        else:
            slots.append(
                ExtruderSlotConfig(
                    extruder_index=idx,
                    material=request.material,
                    color_hex=DEFAULT_SLOT_COLORS[idx],
                    nozzle_temp=request.nozzle_temp,
                    nozzle_temp_initial_layer=init_temp,
                )
            )
    return slots


def _apply_first_layer_perfection(
    process_data: dict[str, Any],
    filament_jsons: list[Path],
    request: SliceRequest,
    profile_id: str,
    nozzle_d: float,
) -> None:
    """Inyecta parámetros globales de primera capa impecable (cero surcos, cicatrices ni esquinas abultadas)."""
    mat = "pla" if request.lithophane_mode else request.material
    is_petg = mat == "petg"
    is_bowden = profile_id == "flsun_sr"
    is_slow_bed = profile_id in ("ender3_s1_pro", "flsun_sr")

    init_lw = round(nozzle_d * 1.2, 2)  # 0.40 mm -> 0.48 mm
    init_flow = "0.95" if is_petg else "0.98"
    init_speed = "20" if is_slow_bed else ("25" if is_petg else "30")
    init_infill_speed = "35" if is_petg else "45"

    process_data["bottom_surface_pattern"] = "monotonic"
    process_data["initial_layer_line_width"] = f"{init_lw:.2f}"
    process_data["initial_layer_flow_ratio"] = init_flow
    process_data["elefant_foot_compensation"] = "0.15"
    process_data["initial_layer_speed"] = init_speed
    process_data["initial_layer_infill_speed"] = init_infill_speed
    process_data["initial_layer_travel_speed"] = "120"
    process_data["reduce_crossing_wall"] = "1"

    for f_idx, f_path in enumerate(filament_jsons):
        try:
            f_data = _load_json(f_path)
            slot_mat = (
                request.extruders_config[f_idx].material
                if (request.extruders_config and f_idx < len(request.extruders_config))
                else mat
            )
            slot_petg = slot_mat == "petg"
            slot_abs = slot_mat == "abs"

            f_data["z_hop"] = ["0.5" if slot_petg else "0.2"]
            f_data["z_hop_types"] = ["Slope Lift"]
            f_data["wipe"] = ["1"]
            f_data["wipe_distance"] = ["1.5"]
            f_data["retract_before_wipe"] = ["70%"]
            f_data["close_fan_the_first_layers"] = ["3" if (slot_petg or slot_abs) else "1"]
            f_data["enable_pressure_advance"] = ["1"]
            slot_cfg_ref = (
                request.extruders_config[f_idx]
                if (request.extruders_config and f_idx < len(request.extruders_config))
                else None
            )
            if slot_petg:
                pa_val = "0.075" if is_bowden else "0.045"
                if is_bowden:
                    f_data["filament_retraction_length"] = ["4.5"]
                    f_data["filament_retraction_speed"] = ["45"]
                else:
                    eff_ret_len = (
                        f"{slot_cfg_ref.retraction_length:.2f}"
                        if (slot_cfg_ref and slot_cfg_ref.retraction_length is not None)
                        else "0.7"
                    )
                    eff_ret_spd = (
                        f"{slot_cfg_ref.retraction_speed:g}"
                        if (slot_cfg_ref and slot_cfg_ref.retraction_speed is not None)
                        else "30"
                    )
                    f_data["filament_retraction_length"] = [eff_ret_len]
                    f_data["filament_retraction_speed"] = [eff_ret_spd]
                    f_data["filament_deretraction_speed"] = ["28"]
                    f_data["retraction_length_when_changing_material"] = ["1.4"]
            else:
                pa_val = "0.055" if is_bowden else "0.025"
            f_data["pressure_advance"] = [pa_val]
            _save_json(f_path, f_data)
        except Exception:
            pass


def _apply_anti_stringing_and_tower_positioning(
    process_data: dict[str, Any],
    filament_jsons: list[Path],
    request: SliceRequest,
    profile_id: str,
    *,
    is_multicolor: bool,
    model_dimensions_mm: tuple[float, float, float] | None,
) -> None:
    """Optimiza viajes rápidos, anti-pelillos en PETG (estilo Flash Studio / Creator 5 Pro) y posición de torre."""
    if profile_id == "creator5_pro":
        process_data["travel_speed"] = "500"
    elif profile_id in ("flsun_v400", "flsun_t1_pro"):
        process_data["travel_speed"] = "320"

    if is_multicolor:
        is_independent_multi = profile_id == "creator5_pro"
        if str(process_data.get("enable_prime_tower", "0")) == "1":
            process_data["ooze_prevention"] = "1"
            if is_independent_multi:
                # OrcaSlicer IDEX/multi-toolhead usa -5 a -10 °C (evita caídas térmicas bruscas y sub-extrusión)
                process_data["standby_temperature_delta"] = "-10"
                process_data["preheat_time"] = "20"
                process_data["preheat_steps"] = "1"
        # Nunca purgar filamento oscuro dentro del relleno (evita manchas); sí purgar en soportes
        process_data["flush_into_infill"] = "0"
        process_data["flush_into_support"] = "1"
        process_data["flush_into_objects"] = "0"
        process_data["avoid_crossing_perimeters"] = "1"
        if is_independent_multi:
            process_data.setdefault("wall_sequence", "inner-outer")
        is_miniature_detail = False
        if model_dimensions_mm and len(model_dimensions_mm) >= 3:
            _dx = float(model_dimensions_mm[0] or 0.0)
            _dy = float(model_dimensions_mm[1] or 0.0)
            _dz = float(model_dimensions_mm[2] or 0.0)
            m_dim = max(_dx, _dy, _dz)
            if 0.0 < m_dim <= 65.0 or (0.0 < _dz <= 55.0 and max(_dx, _dy) <= 180.0):
                is_miniature_detail = True
        if str(getattr(request, "ai_preset", "") or "").strip().lower() in ("char_ultra", "char_premium"):
            is_miniature_detail = True
        if str(getattr(request, "archetype", "") or "").strip().upper() == "MINIATURE_MULTICOLOR":
            is_miniature_detail = True

        if is_independent_multi and is_multicolor and is_miniature_detail:
            try:
                cur_ow = float(str(process_data.get("outer_wall_speed", "60")).rstrip("%") or 60)
                ow_cap = 40 if any(
                    any(k in str(_load_json(fp).get("filament_type", "")).lower() for k in ("petg", "tpu", "tpe"))
                    for fp in filament_jsons
                ) else 48
                if cur_ow > ow_cap:
                    process_data["outer_wall_speed"] = str(ow_cap)
            except Exception:
                pass
            try:
                cur_iw = float(str(process_data.get("inner_wall_speed", "110")).rstrip("%") or 110)
                if cur_iw > 65:
                    process_data["inner_wall_speed"] = "65"
            except Exception:
                pass
            recipe_ov_m = getattr(request, "recipe_overrides", None) or {}
            manual_ov_m = set(getattr(request, "manual_overrides", None) or [])
            if "small_perimeter_speed" not in recipe_ov_m and "small_perimeter_speed" not in manual_ov_m:
                process_data["small_perimeter_speed"] = "35%"
            if "wall_generator" not in recipe_ov_m and "wall_generator" not in manual_ov_m:
                process_data["wall_generator"] = "arachne"
            if "min_wall_width" not in recipe_ov_m and "min_wall_width" not in manual_ov_m:
                process_data["min_wall_width"] = "55%"
            if "min_feature_size" not in recipe_ov_m and "min_feature_size" not in manual_ov_m:
                process_data["min_feature_size"] = "18%"
            process_data["detect_thin_wall"] = "1"
            process_data["ensure_vertical_shell_thickness"] = "1"
            try:
                cur_wl = int(float(str(process_data.get("wall_loops", "3") or "3")))
                if cur_wl < 4:
                    process_data["wall_loops"] = "4"
            except Exception:
                process_data["wall_loops"] = "4"
            try:
                cur_inf = float(str(process_data.get("sparse_infill_density", "15%")).rstrip("%") or 15)
                if cur_inf < 25:
                    process_data["sparse_infill_density"] = "25%"
            except Exception:
                process_data["sparse_infill_density"] = "25%"

        has_petg = False
        for f_idx, f_path in enumerate(filament_jsons):
            try:
                f_data = _load_json(f_path)
                changed_fil = False
                slot_mat = (
                    request.extruders_config[f_idx].material
                    if (request.extruders_config and f_idx < len(request.extruders_config))
                    else request.material
                )
                if slot_mat == "petg":
                    has_petg = True
                    if is_independent_multi:
                        # Valores exactos Flash Studio / Orca-Flashforge para Creator 5 Pro + PETG
                        if is_miniature_detail and is_multicolor:
                            # Anti-ooze térmico en rostros/miniaturas <= 65mm: Flash Studio ignora standby delta,
                            # por lo que limitar boquillas PETG a la zona baja del carrete (10% print / 25% 1.ª capa)
                            # evita goteo negro/café respetando siempre [spool_min, spool_max] de la etiqueta.
                            manual_ov_fil = set(getattr(request, "manual_overrides", None) or [])
                            recipe_ov_fil = getattr(request, "recipe_overrides", None) or {}
                            user_set_temp = (
                                "nozzle_temperature" in manual_ov_fil
                                or "nozzle_temp" in manual_ov_fil
                                or "nozzle_temp" in recipe_ov_fil
                            )
                            if not user_set_temp:
                                try:
                                    cur_t = int(float((f_data.get("nozzle_temperature") or ["240"])[0]))
                                    cur_it = int(float((f_data.get("nozzle_temperature_initial_layer") or [str(cur_t)])[0]))
                                    sp_lo = int(float((f_data.get("nozzle_temperature_range_low") or ["220"])[0]))
                                    sp_hi = int(float((f_data.get("nozzle_temperature_range_high") or [str(sp_lo + 25)])[0]))
                                    span = max(5, sp_hi - sp_lo)
                                    safe_print = max(sp_lo, min(sp_hi, sp_lo + round(span * 0.10)))
                                    safe_init = max(safe_print, min(sp_hi, sp_lo + round(span * 0.25)))
                                    new_t = max(sp_lo, min(cur_t, safe_print))
                                    new_it = max(new_t, min(cur_it, safe_init))
                                    f_data["nozzle_temperature"] = [str(new_t)]
                                    f_data["nozzle_temperature_initial_layer"] = [str(new_it)]
                                except Exception:
                                    pass
                        f_data["retraction_length"] = ["0.8"]
                        f_data["retract_length_toolchange"] = ["1.8" if (is_miniature_detail and is_multicolor) else "2"]
                        f_data["retraction_speed"] = ["30"]
                        f_data["deretraction_speed"] = ["30"]
                        f_data["z_hop"] = ["0.4"]
                        f_data["z_hop_types"] = ["Auto Lift"]
                        f_data["wipe"] = ["1"]
                        f_data["wipe_distance"] = ["2.0"]
                        f_data["retract_before_wipe"] = ["100%"]
                        f_data["retract_when_changing_layer"] = ["1"]
                        f_data["fan_min_speed"] = ["30" if (is_miniature_detail and is_multicolor) else "40"]
                        f_data["fan_max_speed"] = ["45" if (is_miniature_detail and is_multicolor) else "70"]
                        f_data["overhang_fan_speed"] = ["65" if (is_miniature_detail and is_multicolor) else "90"]
                        f_data["overhang_fan_threshold"] = ["10%"]
                        f_data["slow_down_for_layer_cooling"] = ["1"]
                        f_data["slow_down_layer_time"] = ["10" if (is_miniature_detail and is_multicolor) else "8"]
                        f_data["slow_down_min_speed"] = ["12" if (is_miniature_detail and is_multicolor) else "15"]
                        f_data["filament_minimal_purge_on_wipe_tower"] = ["12" if (is_miniature_detail and is_multicolor) else "10"]
                    else:
                        raw_t = f_data.get("nozzle_temperature")
                        if isinstance(raw_t, list) and raw_t:
                            cur_t = int(float(raw_t[0]))
                            f_data["nozzle_temperature"] = [str(max(225, cur_t - 5))]
                        f_data["filament_minimal_purge_on_wipe_tower"] = ["20"]
                        f_data["retraction_length"] = ["1.0"]
                        f_data["wipe"] = ["1"]
                        f_data["wipe_distance"] = ["2.0"]
                        f_data["retract_before_wipe"] = ["70%"]
                        f_data["z_hop"] = ["0.4"]
                    changed_fil = True
                elif is_independent_multi and str(process_data.get("enable_prime_tower", "0")) == "1":
                    f_data["filament_minimal_purge_on_wipe_tower"] = ["8"]
                    changed_fil = True
                if changed_fil:
                    _save_json(f_path, f_data)
            except Exception:
                pass
        if not is_independent_multi:
            try:
                cur_fm = float(str(process_data.get("flush_multiplier", "1.0") or "1.0"))
            except ValueError:
                cur_fm = 1.0
            target_fm = 1.8 if has_petg else 1.5
            if cur_fm < target_fm:
                process_data["flush_multiplier"] = f"{target_fm:.2f}"

    if process_data.get("enable_prime_tower") == "1":
        printer = get_printer_config(request.printer_id)
        dx = float(model_dimensions_mm[0]) if model_dimensions_mm else 80.0
        dy = float(model_dimensions_mm[1]) if model_dimensions_mm else 80.0
        tower_w = float(process_data.get("prime_tower_width", "24") or 24.0)
        if printer.origin == "center":
            max_r = (printer.diameter_mm or 260.0) / 2.0 - tower_w - 8.0
            cand_x = request.offset_x + dx / 2.0 + 20.0
            if abs(cand_x) > max_r:
                cand_x = request.offset_x - dx / 2.0 - 20.0 - tower_w
            cand_x = max(-max_r, min(max_r, cand_x))
            cand_y = max(-max_r * 0.6, min(max_r * 0.6, request.offset_y))
        else:
            bx, by, _ = printer.bed_mm or (256.0, 256.0, 256.0)
            cx, cy = bx / 2.0, by / 2.0
            cand_x = cx + request.offset_x + dx / 2.0 + 20.0
            if cand_x + tower_w > bx - 10.0:
                cand_x = cx + request.offset_x - dx / 2.0 - 20.0 - tower_w
            cand_x = max(12.0, min(bx - tower_w - 12.0, cand_x))
            cand_y = max(12.0, min(by - tower_w - 12.0, cy + request.offset_y))
        process_data["prime_tower_position_x"] = f"{cand_x:.1f}"
        process_data["prime_tower_position_y"] = f"{cand_y:.1f}"


def _apply_prime_tower_anti_detachment(
    process_data: dict[str, Any],
    machine_data: dict[str, Any],
    filament_jsons: list[Path],
    model_dimensions_mm: tuple[float, float, float] | None,
    *,
    is_multimaterial: bool,
) -> None:
    """Anclaje reforzado automático para evitar desprendimiento de la torre de purga en impresiones medianas/altas."""
    tower_active = str(process_data.get("enable_prime_tower", "0")) == "1"
    if not (tower_active or (is_multimaterial and tower_active)):
        return

    is_independent_multi = (
        str(machine_data.get("single_extruder_multi_material", "0")).strip() == "0"
        and str(machine_data.get("purge_in_prime_tower", "0")).strip() == "0"
    )
    if not is_independent_multi:
        return

    max_z_mm = (
        float(model_dimensions_mm[2])
        if (model_dimensions_mm and len(model_dimensions_mm) >= 3)
        else 0.0
    )

    has_oozy_mat = False
    for f_path in filament_jsons:
        try:
            f_data = _load_json(f_path)
            ft = str((f_data.get("filament_type") or [""])[0] if isinstance(f_data.get("filament_type"), list) else f_data.get("filament_type") or "").strip().lower()
            if any(k in ft for k in ("petg", "tpu", "tpe", "abs", "asa", "pa", "nylon")):
                has_oozy_mat = True
                break
        except Exception:
            pass

    try:
        cur_brim_w = float(str(process_data.get("prime_tower_brim_width", "3.5")).strip() or "3.5")
    except ValueError:
        cur_brim_w = 3.5

    is_miniature_ooze = (0.0 < max_z_mm <= 65.0) and is_multimaterial and has_oozy_mat
    target_prime_vol = "8" if is_miniature_ooze else ("6" if has_oozy_mat else "5")
    if max_z_mm > 85.0:
        process_data["prime_tower_brim_width"] = _fmt(max(cur_brim_w, 5.0), 1)
        process_data["prime_tower_width"] = "20.0"
        process_data["prime_volume"] = target_prime_vol
        process_data["wipe_tower_cone_angle"] = "3"
    else:
        # Torre compacta óptima para 4 cabezales independientes (20 mm ancho, 5-6 mm³ volumen, 110% gap, sin No sparse layers)
        process_data["prime_tower_width"] = "20.0"
        process_data["prime_tower_brim_width"] = "-1"
        process_data["prime_volume"] = target_prime_vol
        process_data["wipe_tower_cone_angle"] = "0"
    process_data["wipe_tower_no_sparse_layers"] = "0"
    process_data["wipe_tower_rib_width"] = "0"
    process_data["prime_tower_rib_width"] = "0"
    process_data["wipe_tower_extra_rib_length"] = "0"
    process_data["wipe_tower_fillet_wall"] = "0"
    process_data["wipe_tower_wall_type"] = "rectangle"
    process_data["prime_tower_infill_gap"] = "110%"
    process_data["prime_tower_skip_points"] = "1"
    process_data["enable_prime_tower_interface"] = "0"
    process_data["prime_tower_enable_framework"] = "0"

    if "wipe_tower_bridging" not in process_data:
        process_data["wipe_tower_bridging"] = "10"
    p_area = machine_data.get("printable_area")
    if isinstance(p_area, list) and len(p_area) >= 3:
        try:
            pts = [
                (float(pt.split("x")[0]), float(pt.split("x")[1]))
                for pt in p_area
                if isinstance(pt, str) and "x" in pt
            ]
            if pts:
                min_x, max_x = min(x for x, _ in pts), max(x for x, _ in pts)
                min_y, max_y = min(y for _, y in pts), max(y for _, y in pts)
                if min_x >= -1.0 and min_y >= -1.0 and max_x >= 100.0 and max_y >= 100.0:
                    process_data.setdefault("wipe_tower_x", [f"{min(max_x - 45.0, max(35.0, max_x * 0.18)):.1f}"])
                    process_data.setdefault("wipe_tower_y", [f"{max(45.0, max_y - 45.0):.1f}"])
        except Exception:
            pass
    process_data["wipe_tower_extra_flow"] = "105%"
    process_data["wipe_tower_extra_spacing"] = "110%"
    try:
        cur_purge_spd = float(str(process_data.get("wipe_tower_max_purge_speed", "90")).strip() or "90")
    except ValueError:
        cur_purge_spd = 90.0
    process_data["wipe_tower_max_purge_speed"] = _fmt(min(cur_purge_spd, 50.0), 0)

    # 3. Primera capa lenta (<= 25 mm/s), flujo completo (100%-105%) y Z-hop >= 0.4 mm anti-golpes
    try:
        cur_init_spd = float(str(process_data.get("initial_layer_speed", "25")).strip() or "25")
    except ValueError:
        cur_init_spd = 25.0
    process_data["initial_layer_speed"] = _fmt(min(cur_init_spd, 25.0), 0)

    try:
        cur_init_flow = float(str(process_data.get("initial_layer_flow_ratio", "1.02")).strip() or "1.02")
    except ValueError:
        cur_init_flow = 1.02
    clamped_flow = max(1.00, min(1.05, cur_init_flow if cur_init_flow >= 1.0 else 1.02))
    process_data["initial_layer_flow_ratio"] = _fmt(clamped_flow, 2)
    try:
        cur_bot_flow = float(str(process_data.get("bottom_solid_infill_flow_ratio", "1.02")).strip() or "1.02")
    except ValueError:
        cur_bot_flow = 1.02
    if cur_bot_flow < 1.00:
        process_data["bottom_solid_infill_flow_ratio"] = _fmt(clamped_flow, 2)

    raw_mach_zhop = machine_data.get("z_hop")
    if isinstance(raw_mach_zhop, list) and raw_mach_zhop:
        new_mach_zhop: list[str] = []
        for zv in raw_mach_zhop:
            try:
                new_mach_zhop.append(_fmt(max(0.4, float(zv)), 2))
            except (TypeError, ValueError):
                new_mach_zhop.append("0.4")
        machine_data["z_hop"] = new_mach_zhop

    for f_path in filament_jsons:
        try:
            f_data = _load_json(f_path)
            raw_zhop = f_data.get("z_hop")
            if isinstance(raw_zhop, list) and raw_zhop:
                cur_zhop = max(float(raw_zhop[0]), 0.4)
                f_data["z_hop"] = [_fmt(cur_zhop, 2) for _ in raw_zhop]
            else:
                f_data["z_hop"] = ["0.4"]
            f_data["z_hop_types"] = ["Slope Lift"]
            _save_json(f_path, f_data)
        except Exception:
            pass


def patch_profiles_for_job(
    request: SliceRequest,
    job_dir: Path,
    multimaterial_3mf: bool = False,
    safe_clean_base: bool = False,
    is_multicolor: bool = False,
    model_dimensions_mm: tuple[float, float, float] | None = None,
) -> PatchedProfileSet:
    """Clona los JSON maestros en `job_dir` e inyecta boquilla, HS, temperaturas, soportes, balsa y T0..T3."""
    job_dir.mkdir(parents=True, exist_ok=True)
    printer = get_printer_config(request.printer_id)
    profile_id = printer.profile_id
    catalog = load_catalog()

    effective_material = "pla" if request.lithophane_mode else request.material
    filament_key = MATERIAL_TO_PROFILE[effective_material]
    process_key = PRESET_TO_PROFILE[request.quality_preset]

    src_machine = printer.machine_profile
    src_filament = FILAMENTS_DIR / f"{filament_key}.json"
    src_process = PROCESS_DIR / f"{process_key}.json"

    dst_machine = job_dir / f"machine_{profile_id}.json"
    dst_process = job_dir / f"process_{process_key}.json"

    # 1. Parchear máquina: diámetro de boquilla, límites físicos y multicabezal Creator 5 Pro
    machine_data = _load_json(src_machine)
    nozzle_d = round(float(request.nozzle_diameter), 2)
    max_lh_for_nozzle = round(nozzle_d * 0.75, 2)
    min_lh_for_nozzle = round(max(0.04, nozzle_d * 0.2), 2)
    slots = printer.extruder_slots

    machine_data["nozzle_diameter"] = [str(nozzle_d)] * slots
    machine_data["printer_variant"] = str(nozzle_d)
    machine_data["max_layer_height"] = [str(max_lh_for_nozzle)] * slots
    machine_data["min_layer_height"] = [str(min_lh_for_nozzle)] * slots

    # Adaptar geometría de cama, firmware y multicolor para impresoras personalizadas del catálogo OrcaSlicer
    if printer.printer_id != printer.profile_id:
        machine_data["printable_height"] = str(int(round(printer.height_mm)))
        if printer.gcode_flavor in ("klipper", "marlin2", "reprap"):
            machine_data["gcode_flavor"] = printer.gcode_flavor
        if printer.bed_shape == "circular" and printer.diameter_mm:
            r = printer.diameter_mm / 2.0
            pts = []
            for i in range(72):
                ang = (2.0 * math.pi * i) / 72.0
                pts.append(f"{r * math.cos(ang):.2f}x{r * math.sin(ang):.2f}")
            machine_data["printable_area"] = pts
        elif printer.bed_mm:
            bx, by, _ = printer.bed_mm
            machine_data["printable_area"] = ["0x0", f"{bx:.1f}x0", f"{bx:.1f}x{by:.1f}", f"0x{by:.1f}"]
        if printer.is_multicolor and slots > 1 and profile_id != "creator5_pro":
            # Solo activar single_extruder_multi_material si la máquina base no es multi-cabezal independiente
            if str(machine_data.get("single_extruder_multi_material", "0")) == "1":
                machine_data["single_extruder_multi_material"] = "1"

    flow_table_key = (
        "high_speed_volumetric_limits_mm3_s"
        if request.high_speed_filament
        else "volumetric_limits_mm3_s"
    )

    filament_jsons: list[Path] = []

    active_slot_indices: set[int] = {request.model_extruder}
    active_slot_flows: list[float] = []
    active_slot_mats: list[str] = []

    if profile_id == "creator5_pro":
        creator_slots = _build_creator_slots(request)
        if multimaterial_3mf:
            if request.part_extruder_map:
                active_slot_indices = {
                    max(0, min(3, int(ext) if str(key).startswith("zone_") else int(ext) - 1))
                    for key, ext in request.part_extruder_map.items()
                }
            else:
                active_slot_indices = {0, 1, 2, 3}
        else:
            active_slot_indices = {request.model_extruder}
        if request.supports and request.support_extruder >= 0:
            active_slot_indices.add(request.support_extruder)
        for zr in request.z_color_ranges:
            active_slot_indices.add(zr.extruder_index)

        active_mats_all = [creator_slots[i].material for i in sorted(active_slot_indices)]
        distinct_body_mats = {m for m in active_mats_all if m != "soporte"}
        eff_bed_temp = (
            negotiate_multimaterial_bed_temp(active_mats_all)
            if len(distinct_body_mats) > 1
            else request.bed_temp
        )
        chamber_cfg = get_optimal_chamber_config(
            active_mats_all,
            override_temp=request.chamber_temp_target,
        )

        machine_data["extruder_colour"] = [s.color_hex for s in creator_slots]
        machine_data["idle_temperature"] = [
            "155" if (s.material in ("petg", "abs") and not request.lithophane_mode) else "140"
            for s in creator_slots
        ]
        _save_json(dst_machine, machine_data)

        for idx, slot_cfg in enumerate(creator_slots):
            is_support_mat = slot_cfg.material == "soporte"
            eff_slot_mat = "pla" if (request.lithophane_mode or is_support_mat) else slot_cfg.material
            slot_mat_key = MATERIAL_TO_PROFILE[eff_slot_mat]
            slot_src = FILAMENTS_DIR / f"{slot_mat_key}.json"
            slot_data = _load_json(slot_src)

            slot_temps = compute_optimal_temperatures(
                request.printer_id,
                eff_slot_mat,
                spool_min=slot_cfg.spool_min,
                spool_max=slot_cfg.spool_max,
                high_speed=bool(slot_cfg.high_speed),
                nozzle_diameter=nozzle_d,
            )
            slot_lo = slot_cfg.spool_min if slot_cfg.spool_min is not None else slot_temps["spool_min"]
            slot_hi = slot_cfg.spool_max if slot_cfg.spool_max is not None else slot_temps["spool_max"]
            raw_print_t = slot_cfg.nozzle_temp or slot_temps["nozzle_temp"]
            raw_init_t = slot_cfg.nozzle_temp_initial_layer or slot_temps["nozzle_temp_initial_layer"]
            slot_print_temp = max(slot_lo, min(slot_hi, int(raw_print_t)))
            slot_init_temp = max(slot_lo, min(slot_hi, int(raw_init_t)))

            slot_name = f"SlicerHub {slot_cfg.material.upper()} T{idx}"
            slot_data["name"] = slot_name
            slot_data["filament_settings_id"] = [slot_name]
            slot_data["nozzle_temperature"] = [str(slot_print_temp)]
            slot_data["nozzle_temperature_initial_layer"] = [str(slot_init_temp)]
            slot_data["nozzle_temperature_range_low"] = [str(slot_lo)]
            slot_data["nozzle_temperature_range_high"] = [str(slot_hi)]
            slot_data["filament_colour"] = [slot_cfg.color_hex]
            slot_data["filament_type"] = [
                "PLA" if (request.lithophane_mode or is_support_mat) else slot_cfg.material.upper()
            ]
            slot_data["filament_is_support"] = ["1" if is_support_mat else "0"]
            slot_data["idle_temperature"] = ["155" if eff_slot_mat in ("petg", "abs") else "140"]
            slot_data["activate_chamber_temp_control"] = ["0"]
            slot_data["chamber_temperature"] = [str(chamber_cfg["target_temp"])]
            if request.lithophane_mode:
                slot_data["fan_min_speed"] = ["85"]
                slot_data["fan_max_speed"] = ["100"]
                slot_data["overhang_fan_speed"] = ["100"]
            elif eff_slot_mat == "petg":
                slot_data["fan_min_speed"] = ["30"]
                slot_data["fan_max_speed"] = ["55"]
                slot_data["overhang_fan_speed"] = ["60"]
                slot_data["support_interface_fan_speed"] = ["100"]
            elif eff_slot_mat == "abs":
                slot_data["fan_min_speed"] = ["15"]
                slot_data["fan_max_speed"] = ["30"]
                slot_data["overhang_fan_speed"] = ["40"]
            elif eff_slot_mat == "tpu":
                slot_data["fan_min_speed"] = ["40"]
                slot_data["fan_max_speed"] = ["60"]
                slot_data["overhang_fan_speed"] = ["70"]
            else:
                slot_data["fan_min_speed"] = ["70"]
                slot_data["fan_max_speed"] = ["100"]
                slot_data["overhang_fan_speed"] = ["100"]
                slot_data["support_interface_fan_speed"] = ["100"]
            _apply_bed_temps(slot_data, eff_bed_temp)

            vol_lim = (
                float(slot_cfg.max_volumetric_speed)
                if slot_cfg.max_volumetric_speed is not None
                else get_slot_volumetric_limit(
                    request.printer_id,
                    eff_slot_mat,
                    high_speed=bool(slot_cfg.high_speed),
                )
            )
            slot_data["filament_max_volumetric_speed"] = [f"{vol_lim:g}"]

            if slot_cfg.flow_ratio is not None:
                slot_data["filament_flow_ratio"] = [f"{slot_cfg.flow_ratio:.2f}"]
            elif request.flow_ratio_override is not None:
                slot_data["filament_flow_ratio"] = [f"{request.flow_ratio_override:.2f}"]

            if slot_cfg.retraction_length is not None:
                slot_data["filament_retraction_length"] = [f"{slot_cfg.retraction_length:.2f}"]
            elif eff_slot_mat == "petg":
                slot_data["filament_retraction_length"] = ["0.7"]
            elif eff_slot_mat == "tpu":
                slot_data["filament_retraction_length"] = ["0.8"]

            if slot_cfg.retraction_speed is not None:
                slot_data["filament_retraction_speed"] = [f"{slot_cfg.retraction_speed:g}"]
            elif eff_slot_mat == "petg":
                slot_data["filament_retraction_speed"] = ["30"]
            elif eff_slot_mat == "tpu":
                slot_data["filament_retraction_speed"] = ["25"]

            if idx in active_slot_indices:
                active_slot_flows.append(vol_lim)
                active_slot_mats.append(eff_slot_mat)

            for u_key, u_val in CREATOR_UNIFORM_FILAMENT_DEFAULTS.items():
                slot_data.setdefault(u_key, list(u_val))

            dst_slot = job_dir / f"filament_slot_{idx}.json"
            _save_json(dst_slot, slot_data)
            filament_jsons.append(dst_slot)
    else:
        _save_json(dst_machine, machine_data)
        dst_filament = job_dir / f"filament_{filament_key}.json"
        filament_data = _load_json(src_filament)
        init_temp = request.nozzle_temp_initial_layer or request.nozzle_temp
        filament_data["nozzle_temperature_initial_layer"] = [str(init_temp)]
        filament_data["nozzle_temperature"] = [str(request.nozzle_temp)]
        filament_data["overhang_fan_speed"] = ["100"]
        if request.lithophane_mode:
            filament_data["fan_min_speed"] = ["85"]
            filament_data["fan_max_speed"] = ["100"]
        elif profile_id in ("flsun_v400", "flsun_t1_pro") and filament_key == "petg_master":
            # En V400/T1 Pro con PETG limitar ventilador de capa para garantizar fusión y evitar curling
            filament_data["fan_min_speed"] = ["15"] if profile_id == "flsun_v400" else ["30"]
            filament_data["fan_max_speed"] = ["35"] if profile_id == "flsun_v400" else ["45"]
        _apply_bed_temps(filament_data, request.bed_temp)

        volumetric_limit = (
            catalog.get(flow_table_key, {})
            .get(filament_key, {})
            .get(profile_id, printer.max_volumetric_flow_mm3_s)
        )
        mat_var = str(getattr(request, "material_variant", None) or "").strip().lower()
        if effective_material in ("tpu", "tpe"):
            filament_data["filament_type"] = ["TPU"] if effective_material == "tpu" else ["TPE"]
            filament_data["fan_min_speed"] = ["80"]
            filament_data["fan_max_speed"] = ["100"]
            if mat_var in ("", "tpu_95a"):
                if not request.high_speed_filament:
                    volumetric_limit = min(float(volumetric_limit), 4.5)
                filament_data["filament_retraction_length"] = ["0.4"]
            elif mat_var == "tpu_90a":
                volumetric_limit = min(float(volumetric_limit), 4.5 if not request.high_speed_filament else 6.0)
                filament_data["filament_retraction_length"] = ["0.4"]
            elif mat_var in ("tpu_85a", "tpe_85a"):
                volumetric_limit = min(float(volumetric_limit), 4.0)
                filament_data["filament_retraction_length"] = ["0.4"]
            elif mat_var in ("tpu_82a", "tpe_80a"):
                volumetric_limit = min(float(volumetric_limit), 3.2)
                filament_data["filament_retraction_length"] = ["0.2"]
            elif mat_var in ("tpu_70a", "tpe_70a"):
                volumetric_limit = min(float(volumetric_limit), 2.2)
                filament_data["filament_retraction_length"] = ["0.0"]
        elif effective_material in ("asa", "pa", "pc"):
            filament_data["filament_type"] = [effective_material.upper()]
            filament_data["fan_min_speed"] = ["10"]
            filament_data["fan_max_speed"] = ["25"]
            if effective_material == "pa":
                volumetric_limit = min(float(volumetric_limit), 8.0)
        filament_data["filament_max_volumetric_speed"] = [str(volumetric_limit)]
        if request.flow_ratio_override is not None:
            filament_data["filament_flow_ratio"] = [f"{request.flow_ratio_override:.2f}"]
        _save_json(dst_filament, filament_data)
        filament_jsons = [dst_filament] * slots

    # 3. Parchear proceso: anchos por boquilla, soportes avanzados, balsa y asignación T0..T3
    process_data = _load_json(src_process)
    for lw_key, factor in LINE_WIDTH_SCALE_KEYS.items():
        process_data[lw_key] = f"{nozzle_d * factor:.2f}"

    cur_lh = float(process_data.get("layer_height", "0.2"))
    cur_init_lh = float(process_data.get("initial_layer_print_height", "0.2"))
    if cur_lh > max_lh_for_nozzle:
        process_data["layer_height"] = f"{max_lh_for_nozzle:.2f}"
    if cur_init_lh > max_lh_for_nozzle:
        process_data["initial_layer_print_height"] = f"{max_lh_for_nozzle:.2f}"

    if profile_id == "creator5_pro":
        if multimaterial_3mf:
            # 0 = usar asignación individual por parte (--load-filament-ids) en Flash Studio
            process_data["wall_filament"] = "0"
            process_data["sparse_infill_filament"] = "0"
            process_data["solid_infill_filament"] = "0"
        else:
            model_fil = str(request.model_extruder + 1)
            process_data["wall_filament"] = model_fil
            process_data["sparse_infill_filament"] = model_fil
            process_data["solid_infill_filament"] = model_fil

        has_multi_sources = (
            multimaterial_3mf
            or (request.supports and request.support_extruder >= 0 and request.support_extruder != request.model_extruder)
            or len(request.z_color_ranges) > 0
        )
        if request.enable_prime_tower is not None:
            use_tower = bool(request.enable_prime_tower)
        elif request.prime_tower_mode == "off":
            use_tower = False
        elif request.prime_tower_mode == "ultra_save":
            use_tower = has_multi_sources
        else:
            # Modo 'auto': desactivada por defecto en 4 cabezales independientes salvo contraste explícito
            use_tower = False

        machine_data["purge_in_prime_tower"] = "0"
        process_data["enable_prime_tower"] = "1" if use_tower else "0"
        process_data["flush_into_infill"] = "0"
        process_data["flush_into_support"] = "1"
        process_data["flush_into_objects"] = "0"
        if use_tower:
            is_oozy_mat = any(m in ("petg", "tpu", "tpe", "abs", "asa", "pa") for m in active_slot_mats) or request.material in ("petg", "tpu", "tpe", "abs", "asa", "pa")
            process_data["prime_tower_width"] = "20"
            process_data["prime_volume"] = "6" if is_oozy_mat else "5"
            process_data["prime_tower_brim_width"] = "-1"
            process_data["wipe_tower_wall_type"] = "rectangle"
            process_data["prime_tower_infill_gap"] = "110%"
            process_data["prime_tower_skip_points"] = "1"
            process_data["enable_prime_tower_interface"] = "0"
            process_data["wipe_tower_cone_angle"] = "0"
            process_data["wipe_tower_max_purge_speed"] = "90"
            process_data["prime_tower_enable_framework"] = "0"

        sup_fil = "0" if request.support_extruder < 0 else str(request.support_extruder + 1)
        process_data["support_filament"] = sup_fil
        process_data["support_interface_filament"] = sup_fil
        # Omitir capas sin cambio de color en torre de purga (reduce tiempo y material).
        # Desactivar si el modelo está hundido/elevado (Z=0 OFF) O si la posición relativa
        # modelo-tower no satisface la restricción (error exit=4294967232 frecuente con C5 Pro).
        # Mantener deshabilitado permanentemente para Creator 5 Pro hasta que OrcaSlicer
        # mejore la validación de posición relativa.
        process_data["wipe_tower_no_sparse_layers"] = "0"

        # Limitar velocidades lineales si algún extrusor activo tiene caudal bajo (TPU o boquilla 0.2)
        if active_slot_flows and (
            any(m == "tpu" for m in active_slot_mats)
            or min(active_slot_flows) <= 13.0
            or nozzle_d <= 0.25
        ):
            speed_caps = compute_heterogeneous_speed_cap(
                active_slot_flows, active_slot_mats, nozzle_diameter=nozzle_d
            )
            for key, cap in (
                ("outer_wall_speed", speed_caps["outer_wall_cap"]),
                ("inner_wall_speed", speed_caps["inner_wall_cap"]),
                ("sparse_infill_speed", speed_caps["infill_cap"]),
                ("internal_solid_infill_speed", speed_caps["infill_cap"]),
                ("top_surface_speed", speed_caps["outer_wall_cap"]),
            ):
                cur_val = float(str(process_data.get(key, cap)).rstrip("%") or cap)
                process_data[key] = str(int(min(cur_val, cap)))

    paint_sources = list(getattr(request, "scene_objects", None) or []) or list(getattr(request, "instances", None) or [])
    has_paint_blockers = bool(getattr(request, "support_blockers", None)) or any(
        2 in (getattr(src, "support_paint_map", None) or {}).values()
        for src in paint_sources
    )
    has_paint_enforcers = any(
        1 in (getattr(src, "support_paint_map", None) or {}).values()
        for src in paint_sources
    )
    enforcers_only_sources = [
        src for src in paint_sources
        if getattr(src, "support_paint_mode", "auto") == "enforcers_only"
    ]
    all_enforcers_only = bool(enforcers_only_sources) and len(enforcers_only_sources) == len(paint_sources) and not has_paint_blockers

    if request.supports or has_paint_blockers or has_paint_enforcers:
        z_dist = (
            request.support_z_distance
            if request.support_z_distance is not None
            else DEFAULT_SUPPORT_Z_BY_MATERIAL.get(request.material, 0.20)
        )
        xy_dist = (
            request.support_xy_distance
            if request.support_xy_distance is not None
            else compute_default_support_xy(request.material, nozzle_d)
        )
        process_data["enable_support"] = "1"
        base_sup_type = request.support_type
        if all_enforcers_only:
            base_sup_type = "normal(manual)" if str(base_sup_type).startswith("normal") else "tree(manual)"
        process_data["support_type"] = base_sup_type
        if getattr(request, "support_style", None):
            process_data["support_style"] = str(request.support_style).strip() or "default"
        process_data["support_on_build_plate_only"] = (
            "1" if request.support_on_build_plate_only else "0"
        )
        mat_sup_low = str(getattr(request, "material", "pla") or "pla").strip().lower()
        sup_bot_z = 0.25 if mat_sup_low in ("petg", "tpu", "tpe") else (0.22 if mat_sup_low in ("abs", "asa", "pa", "pc") else 0.20)
        if profile_id == "creator5_pro" and request.support_z_distance is None and mat_sup_low == "petg":
            z_dist = 0.28
        sup_top_layers = "2" if mat_sup_low in ("tpu", "tpe") else "3"
        sup_bot_layers = "2"
        sup_spacing = "0.25" if mat_sup_low in ("tpu", "tpe") else ("0" if profile_id == "creator5_pro" else "0.15")
        sup_angle = "42" if mat_sup_low == "petg" else ("30" if mat_sup_low in ("tpu", "tpe") else "45")
        sup_pattern = (
            "rectilinear"
            if profile_id == "creator5_pro"
            else (
                "concentric"
                if (str(getattr(request, "support_style", "") or "").lower() == "organic" or str(base_sup_type).startswith("tree"))
                else "rectilinear"
            )
        )
        process_data["support_top_z_distance"] = f"{z_dist:.2f}"
        process_data["support_bottom_z_distance"] = f"{sup_bot_z:.2f}"
        process_data["support_object_xy_distance"] = f"{xy_dist:.2f}"
        process_data["support_interface_top_layers"] = sup_top_layers
        process_data["support_interface_bottom_layers"] = sup_bot_layers
        process_data["support_interface_spacing"] = sup_spacing
        process_data["support_interface_pattern"] = sup_pattern
        process_data["support_threshold_angle"] = sup_angle
        process_data["support_base_pattern"] = "rectilinear" if profile_id == "creator5_pro" else str(process_data.get("support_base_pattern", "default"))
        process_data["support_base_pattern_spacing"] = "1.5" if profile_id == "creator5_pro" else str(process_data.get("support_base_pattern_spacing", "2.5"))
        process_data["support_remove_small_overhang"] = "1"
        process_data.setdefault("support_expansion", "0")
        if profile_id == "creator5_pro":
            process_data["bridge_no_support"] = "0"
        if str(base_sup_type).startswith("tree"):
            process_data.setdefault("tree_support_tip_diameter", "0.8")
            process_data.setdefault("tree_support_branch_distance", "1")
            process_data.setdefault("tree_support_branch_density", "30%")
            process_data.setdefault("tree_support_branch_diameter", "2")
            process_data.setdefault("tree_support_branch_diameter_angle", "2")
            process_data.setdefault("tree_support_branch_angle", "45" if profile_id == "creator5_pro" else "40")
            process_data.setdefault("tree_support_preferred_branch_angle", "25")
            sup_style_low = str(getattr(request, "support_style", "") or "").strip().lower()
            if mat_sup_low in ("tpu", "tpe") or sup_style_low in ("tree_slim", "organic"):
                try:
                    if float(process_data.get("tree_support_branch_diameter", 5)) > 2.0:
                        process_data["tree_support_branch_diameter"] = "2"
                except Exception:
                    process_data["tree_support_branch_diameter"] = "2"
                try:
                    if float(process_data.get("tree_support_branch_diameter_angle", 5)) > 2.0:
                        process_data["tree_support_branch_diameter_angle"] = "2"
                except Exception:
                    process_data["tree_support_branch_diameter_angle"] = "2"
                try:
                    if int(round(float(process_data.get("tree_support_wall_count", 1)))) > 1:
                        process_data["tree_support_wall_count"] = "1"
                except Exception:
                    process_data["tree_support_wall_count"] = "1"
    else:
        process_data["enable_support"] = "0"

    if request.adhesion_type == "raft":
        process_data["raft_layers"] = "2"
        process_data["raft_contact_distance"] = "0.18"
        process_data["brim_type"] = "no_brim"
    elif request.adhesion_type == "brim":
        bw = int(round(max(4.0, min(10.0, float(request.brim_width_mm)))))
        process_data["raft_layers"] = "0"
        process_data["brim_type"] = "outer_only"
        process_data["brim_width"] = str(bw)
        process_data["brim_object_gap"] = "0.12"
    else:
        process_data["raft_layers"] = "0"
        process_data["brim_type"] = "no_brim"

    if not safe_clean_base:
        # Optimización física de puentes (bridging) y voladizos para minimizar soportes
        process_data["bridge_speed"] = "25" if profile_id == "ender3_s1_pro" else "35"
        process_data["bridge_flow"] = "0.92"
        process_data["bridge_fan_speed"] = "100"
        process_data["thick_bridges"] = "1"
        process_data["bridge_no_support"] = "1"
        process_data["enable_overhang_speed"] = "1"
        process_data["overhang_1_4_speed"] = "100%"
        process_data["overhang_2_4_speed"] = "75%"
        process_data["overhang_3_4_speed"] = "50%"
        process_data["overhang_4_4_speed"] = "25%"

    if request.lithophane_mode:
        litho_overrides = compute_lithophane_process_overrides(
            profile_id=profile_id,
            high_speed=request.high_speed_filament,
            nozzle_diameter=nozzle_d,
            brim_width_mm=request.brim_width_mm,
        )
        process_data.update(litho_overrides)

    if request.layer_height_override is not None:
        lh_clamped = max(0.08, min(max_lh_for_nozzle, float(request.layer_height_override)))
        process_data["layer_height"] = f"{lh_clamped:.2f}"
    if request.outer_wall_speed_override is not None:
        process_data["outer_wall_speed"] = str(int(request.outer_wall_speed_override))
    if request.infill_density_override is not None:
        process_data["sparse_infill_density"] = f"{int(request.infill_density_override)}%"
        if int(request.infill_density_override) >= 98:
            process_data["sparse_infill_pattern"] = "rectilinear"
            process_data["wall_loops"] = "5"
    if request.ai_strategy_label and "estructural" in request.ai_strategy_label.lower():
        process_data["wall_loops"] = "4"
    if request.fuzzy_skin:
        eff_fuzzy = (
            request.fuzzy_skin_mode
            if getattr(request, "fuzzy_skin_mode", "external") in ("external", "all", "allwalls")
            else "external"
        )
        process_data["fuzzy_skin"] = eff_fuzzy
        process_data["fuzzy_skin_first_layer"] = "0"
        process_data["fuzzy_skin_thickness"] = f"{float(request.fuzzy_skin_thickness):.2f}"
        process_data["fuzzy_skin_point_distance"] = f"{float(request.fuzzy_skin_point_distance):.2f}"
    else:
        process_data["fuzzy_skin"] = "none"

    process_data["slicing_mode"] = str(getattr(request, "slicing_mode", "regular") or "regular")
    process_data["print_sequence"] = str(getattr(request, "print_sequence", "by layer") or "by layer")
    process_data["print_order"] = str(getattr(request, "print_order", "default") or "default")
    if getattr(request, "spiral_mode", False):
        process_data["spiral_mode"] = "1"
        process_data["enable_prime_tower"] = "0"
    else:
        process_data["spiral_mode"] = "0"

    recipe_ov = getattr(request, "recipe_overrides", None) or {}
    if isinstance(recipe_ov, dict) and recipe_ov:
        _FILAMENT_RECIPE_KEYS = {
            "fan_min_speed",
            "fan_max_speed",
            "overhang_fan_speed",
            "bridge_fan_speed",
            "slow_down_for_layer_cooling",
            "slow_down_layer_time",
            "slow_down_min_speed",
            "nozzle_temp",
            "nozzle_temp_initial_layer",
            "nozzle_temperature",
            "nozzle_temperature_initial_layer",
        }
        _FILAMENT_KEY_MAP = {
            "nozzle_temp": "nozzle_temperature",
            "nozzle_temp_initial_layer": "nozzle_temperature_initial_layer",
        }
        _MACHINE_RECIPE_KEYS = {
            "adaptive_layer_height",
            "min_layer_height",
            "max_layer_height",
        }
        fil_recipe_updates: dict[str, str] = {}
        for rk, rv in recipe_ov.items():
            if rv is None:
                continue
            if rk in _FILAMENT_RECIPE_KEYS:
                mapped_fk = _FILAMENT_KEY_MAP.get(rk, rk)
                fil_recipe_updates[mapped_fk] = ("1" if rv else "0") if isinstance(rv, bool) else str(rv)
                if mapped_fk == "bridge_fan_speed":
                    process_data["bridge_fan_speed"] = fil_recipe_updates[mapped_fk]
                continue
            if rk in _MACHINE_RECIPE_KEYS:
                if rk == "adaptive_layer_height":
                    val_str = "1" if (isinstance(rv, bool) and rv) or str(rv).lower() in ("1", "true") else "0"
                    machine_data["adaptive_layer_height"] = val_str
                    process_data["adaptive_layer_height"] = val_str
                else:
                    val_str = str(rv)
                    if isinstance(machine_data.get(rk), list) and machine_data[rk]:
                        machine_data[rk] = [val_str for _ in machine_data[rk]]
                    else:
                        machine_data[rk] = [val_str] * slots
                continue
            if rk == "sparse_infill_density":
                process_data["sparse_infill_density"] = f"{int(float(rv))}%"
            elif rk == "print_sequence":
                process_data["print_sequence"] = "by object" if str(rv) in ("by_object", "by object") else "by layer"
            elif isinstance(rv, bool):
                process_data[rk] = "1" if rv else "0"
            else:
                process_data[rk] = str(rv)
        if fil_recipe_updates and filament_jsons:
            seen_fpaths: set[Path] = set()
            for f_path in filament_jsons:
                if f_path in seen_fpaths:
                    continue
                seen_fpaths.add(f_path)
                try:
                    f_data = _load_json(f_path)
                    sp_lo = int(float((f_data.get("nozzle_temperature_range_low") or ["170"])[0]))
                    sp_hi = int(float((f_data.get("nozzle_temperature_range_high") or ["300"])[0]))
                    if sp_hi <= sp_lo:
                        sp_hi = sp_lo + 5
                    span = max(5, sp_hi - sp_lo)
                    for fk, fv in fil_recipe_updates.items():
                        if fk in ("nozzle_temperature", "nozzle_temperature_initial_layer"):
                            try:
                                req_t = int(round(float(fv)))
                                if req_t < sp_lo:
                                    ratio = 0.25 if fk == "nozzle_temperature_initial_layer" else 0.10
                                    req_t = sp_lo + round(span * ratio)
                                req_t = max(sp_lo, min(sp_hi, req_t))
                                f_data[fk] = [str(req_t)]
                            except (TypeError, ValueError):
                                f_data[fk] = [fv]
                        else:
                            f_data[fk] = [fv]
                    if "nozzle_temperature" in fil_recipe_updates or "nozzle_temperature_initial_layer" in fil_recipe_updates:
                        nt_val = int(float((f_data.get("nozzle_temperature") or [str(sp_lo)])[0]))
                        ni_val = int(float((f_data.get("nozzle_temperature_initial_layer") or [str(nt_val)])[0]))
                        if ni_val < nt_val:
                            f_data["nozzle_temperature_initial_layer"] = [str(min(sp_hi, nt_val))]
                    _save_json(f_path, f_data)
                except Exception:
                    pass
        if str(process_data.get("spiral_mode", "0")) == "1":
            process_data["enable_prime_tower"] = "0"

    # 4. Aceleraciones, blindaje en capas extremas y seguro matemático de caudal volumétrico
    machine_limits = get_machine_thermal_kinematic_limits(request.printer_id)
    default_accel = int(machine_limits["default_acceleration"])
    outer_accel = int(machine_limits["outer_wall_acceleration"])

    eff_lh = float(process_data.get("layer_height", "0.20") or 0.20)
    if eff_lh <= 0.12:
        # Capas ultra finas (0.08 / 0.12 mm): Arachne + pared exterior 0.40 mm para nitidez de rostro
        cur_init = float(process_data.get("initial_layer_print_height", "0.20") or 0.20)
        process_data["initial_layer_print_height"] = f"{max(0.16, min(0.25, cur_init)):.2f}"
        if profile_id == "creator5_pro":
            manual_ov_lh = set(getattr(request, "manual_overrides", None) or [])
            if "wall_generator" not in recipe_ov and "wall_generator" not in manual_ov_lh:
                process_data["wall_generator"] = "arachne"
            if "outer_wall_line_width" not in recipe_ov and "outer_wall_line_width" not in manual_ov_lh:
                process_data["outer_wall_line_width"] = "0.40"
            if "min_wall_width" not in recipe_ov and "min_wall_width" not in manual_ov_lh:
                process_data["min_wall_width"] = "70%"
            if "min_feature_size" not in recipe_ov and "min_feature_size" not in manual_ov_lh:
                process_data["min_feature_size"] = "20%"
            process_data["precise_wall"] = "1"
            if not request.lithophane_mode and "seam_position" not in recipe_ov and "seam_position" not in manual_ov_lh:
                process_data["seam_position"] = "aligned"
            process_data["only_one_wall_top"] = "1"
            process_data["slow_down_for_layer_cooling"] = "1"
            has_explicit_ow = (
                request.outer_wall_speed_override is not None
                or "outer_wall_speed" in recipe_ov
                or "outer_wall_speed" in manual_ov_lh
            )
            is_mini_z = bool(
                model_dimensions_mm
                and len(model_dimensions_mm) >= 3
                and 0.0 < float(model_dimensions_mm[2] or 0.0) <= 65.0
            )
            cur_ow = float(str(process_data.get("outer_wall_speed", "160")).rstrip("%") or 160)
            if (
                not has_explicit_ow
                and not bool(is_multicolor or multimaterial_3mf)
                and not is_mini_z
                and cur_ow < 150
                and nozzle_d >= 0.35
                and not any(m == "tpu" for m in active_slot_mats)
            ):
                process_data["outer_wall_speed"] = "160"
        else:
            outer_accel = max(800, int(round(outer_accel * 0.65)))
    elif eff_lh >= 0.24 and nozzle_d <= 0.45:
        # Capas gruesas (0.24 / 0.28 mm): ancho 0.46-0.48 mm para mayor solapamiento
        thick_lw = 0.48 if eff_lh >= 0.27 else 0.46
        process_data["line_width"] = f"{thick_lw:.2f}"
        process_data["outer_wall_line_width"] = f"{thick_lw:.2f}"
        process_data["inner_wall_line_width"] = f"{thick_lw + 0.02:.2f}"

    if isinstance(recipe_ov, dict):
        if recipe_ov.get("default_acceleration") is not None:
            try:
                default_accel = min(default_accel, int(round(float(recipe_ov["default_acceleration"]))))
            except (TypeError, ValueError):
                pass
        if recipe_ov.get("outer_wall_acceleration") is not None:
            try:
                outer_accel = min(outer_accel, int(round(float(recipe_ov["outer_wall_acceleration"]))))
            except (TypeError, ValueError):
                pass

    process_data["default_acceleration"] = str(default_accel)
    process_data["outer_wall_acceleration"] = str(outer_accel)

    # Limitar travel_jerk, travel_acceleration y sparse_infill_acceleration para evitar golpes Klipper a los soportes
    eff_mat_clamp = "pla" if request.lithophane_mode else request.material
    max_travel_jerk = 15 if (request.supports or eff_mat_clamp == "petg") else 25
    try:
        cur_tj = float(str(process_data.get("travel_jerk", "25") or "25"))
    except ValueError:
        cur_tj = 25.0
    process_data["travel_jerk"] = str(int(min(cur_tj, max_travel_jerk)))

    max_travel_acc = 4500 if eff_mat_clamp == "petg" else 5500
    try:
        cur_ta = float(str(process_data.get("travel_acceleration", "5000") or "5000"))
    except ValueError:
        cur_ta = 5000.0
    process_data["travel_acceleration"] = str(int(min(cur_ta, max_travel_acc)))

    max_infill_acc = 4500 if eff_mat_clamp == "petg" else 6000
    try:
        cur_ia = float(str(process_data.get("sparse_infill_acceleration", "6000") or "6000"))
    except ValueError:
        cur_ia = 6000.0
    process_data["sparse_infill_acceleration"] = str(int(min(cur_ia, max_infill_acc)))

    if (
        request.supports
        and "tree" in str(request.support_type).lower()
        and (eff_mat_clamp == "petg" or len(request.scene_objects) > 1 or len(request.instances) > 1)
    ):
        process_data["tree_support_wall_count"] = "2"

    if eff_mat_clamp == "petg" and profile_id not in ("creator5_pro", "flsun_sr"):
        if isinstance(machine_data.get("retraction_speed"), list) and machine_data["retraction_speed"]:
            machine_data["retraction_speed"] = ["32" for _ in machine_data["retraction_speed"]]
        if isinstance(machine_data.get("deretraction_speed"), list) and machine_data["deretraction_speed"]:
            machine_data["deretraction_speed"] = ["28" for _ in machine_data["deretraction_speed"]]

    eff_lw = float(process_data.get("line_width", f"{nozzle_d * 1.05:.2f}") or (nozzle_d * 1.05))
    speed_keys = (
        "outer_wall_speed",
        "inner_wall_speed",
        "sparse_infill_speed",
        "internal_solid_infill_speed",
        "top_surface_speed",
    )
    requested_speeds: dict[str, float] = {}
    for sk in speed_keys:
        raw_sv = str(process_data.get(sk, "120")).strip().rstrip("%")
        try:
            requested_speeds[sk] = float(raw_sv)
        except ValueError:
            requested_speeds[sk] = 120.0

    flow_guard = clamp_speed_by_volumetric_flow(
        request.printer_id,
        "pla" if request.lithophane_mode else request.material,
        eff_lh,
        eff_lw,
        requested_speeds,
        high_speed=bool(request.high_speed_filament),
    )
    for sk, clamped_v in flow_guard["clamped_speeds"].items():
        process_data[sk] = str(clamped_v)

    is_small_part = False
    if model_dimensions_mm and len(model_dimensions_mm) >= 3:
        _sdx = float(model_dimensions_mm[0] or 0.0)
        _sdy = float(model_dimensions_mm[1] or 0.0)
        _sdz = float(model_dimensions_mm[2] or 0.0)
        if 0.0 < max(_sdx, _sdy, _sdz) <= 65.0 or (0.0 < _sdz <= 35.0 and (_sdx * _sdy) <= 2500.0):
            is_small_part = True

    temp_boost = 0 if is_small_part else int(flow_guard.get("temp_boost_c") or 0)
    manual_ov_temp = set(getattr(request, "manual_overrides", None) or [])
    if (
        (
            temp_boost > 0
            or (eff_lh >= 0.24 and profile_id in ("flsun_v400", "creator5_pro"))
            or (is_small_part and profile_id == "flsun_v400" and filament_key == "pla_master")
        )
        and profile_id != "creator5_pro"
        and filament_jsons
    ):
        try:
            f_data = _load_json(filament_jsons[0])
            if temp_boost > 0:
                cur_t = int(float(f_data.get("nozzle_temperature", [str(request.nozzle_temp)])[0]))
                cur_init_t = int(float(f_data.get("nozzle_temperature_initial_layer", [str(cur_t)])[0]))
                raw_hi = f_data.get("nozzle_temperature_range_high", ["300"])
                spool_ceil = int(float(raw_hi[0])) if isinstance(raw_hi, list) and raw_hi else 300
                f_data["nozzle_temperature"] = [str(min(spool_ceil, cur_t + temp_boost))]
                f_data["nozzle_temperature_initial_layer"] = [str(min(spool_ceil, cur_init_t + temp_boost))]
            if (
                is_small_part
                and profile_id == "flsun_v400"
                and filament_key == "pla_master"
                and "nozzle_temperature" not in manual_ov_temp
                and "nozzle_temp" not in manual_ov_temp
            ):
                cur_t = int(float(f_data.get("nozzle_temperature", [str(request.nozzle_temp)])[0]))
                cur_init_t = int(float(f_data.get("nozzle_temperature_initial_layer", [str(cur_t)])[0]))
                sp_lo = int(float((f_data.get("nozzle_temperature_range_low") or ["190"])[0]))
                sp_hi = int(float((f_data.get("nozzle_temperature_range_high") or ["230"])[0]))
                if sp_hi <= sp_lo:
                    sp_hi = sp_lo + 5
                span = max(5, sp_hi - sp_lo)
                if sp_lo >= 213:
                    safe_print = max(sp_lo, min(sp_hi, sp_lo + round(span * 0.10)))
                else:
                    safe_print = max(sp_lo, min(213, sp_lo + round(span * 0.60)))
                safe_init = max(safe_print, min(sp_hi, safe_print + 5))
                new_t = max(sp_lo, min(cur_t, safe_print))
                new_it = max(new_t, min(cur_init_t, safe_init))
                f_data["nozzle_temperature"] = [str(new_t)]
                f_data["nozzle_temperature_initial_layer"] = [str(new_it)]
            if eff_lh >= 0.24 and profile_id == "flsun_v400":
                if filament_key == "petg_master":
                    f_data["fan_min_speed"] = ["15"]
                    f_data["fan_max_speed"] = ["30"]
                elif filament_key == "pla_master":
                    f_data["fan_min_speed"] = ["65"]
                    f_data["fan_max_speed"] = ["80"]
            _save_json(filament_jsons[0], f_data)
        except Exception:
            pass

    if profile_id != "creator5_pro":
        if request.enable_prime_tower is True:
            process_data["enable_prime_tower"] = "1"
        elif request.enable_prime_tower is False:
            process_data["enable_prime_tower"] = "0"

    _apply_first_layer_perfection(
        process_data,
        filament_jsons,
        request,
        profile_id,
        nozzle_d,
    )
    _apply_anti_stringing_and_tower_positioning(
        process_data,
        filament_jsons,
        request,
        profile_id,
        is_multicolor=bool(is_multicolor or multimaterial_3mf),
        model_dimensions_mm=model_dimensions_mm,
    )
    _apply_prime_tower_anti_detachment(
        process_data,
        machine_data,
        filament_jsons,
        model_dimensions_mm,
        is_multimaterial=bool(
            is_multicolor
            or multimaterial_3mf
            or len(request.z_color_ranges) > 0
            or (request.supports and request.support_extruder >= 0 and request.support_extruder != request.model_extruder)
        ),
    )
    _apply_ai_quality_overrides(process_data, machine_data, filament_jsons, request)
    _apply_profile_overrides(process_data, machine_data, filament_jsons, request)
    manual_ov_z = set(getattr(request, "manual_overrides", None) or [])
    if (
        eff_lh <= 0.12
        and request.support_z_distance is None
        and "support_top_z_distance" not in manual_ov_z
        and "support_top_z_distance" not in (recipe_ov if isinstance(recipe_ov, dict) else {})
    ):
        min_fine_z = round(max(0.28 if effective_material == "petg" else 0.0, 2.0 * eff_lh), 2)
        try:
            cur_sz = float(process_data.get("support_top_z_distance", min_fine_z))
            if cur_sz < min_fine_z:
                process_data["support_top_z_distance"] = _fmt(min_fine_z, 2)
        except Exception:
            process_data["support_top_z_distance"] = _fmt(min_fine_z, 2)
    if effective_material in ("tpu", "tpe") and not request.lithophane_mode:
        # Garantizar límites físicos seguros en elastómeros aunque un preset IA o arquetipo intente sobrescribirlos
        manual_ov = set(getattr(request, "manual_overrides", None) or [])
        min_z_flex = 0.34 if effective_material == "tpe" else 0.32
        if request.support_z_distance is None and "support_top_z_distance" not in manual_ov:
            try:
                cur_sz = float(process_data.get("support_top_z_distance", min_z_flex))
                if cur_sz < min_z_flex:
                    process_data["support_top_z_distance"] = _fmt(min_z_flex, 2)
            except Exception:
                process_data["support_top_z_distance"] = _fmt(min_z_flex, 2)
        if "support_bottom_z_distance" not in manual_ov:
            try:
                if float(process_data.get("support_bottom_z_distance", 0.28)) < 0.28:
                    process_data["support_bottom_z_distance"] = "0.28"
            except Exception:
                process_data["support_bottom_z_distance"] = "0.28"
        if "support_interface_spacing" not in manual_ov:
            try:
                if float(process_data.get("support_interface_spacing", 0.50)) < 0.45:
                    process_data["support_interface_spacing"] = "0.50"
            except Exception:
                process_data["support_interface_spacing"] = "0.50"
        if "support_interface_top_layers" not in manual_ov:
            try:
                if int(round(float(process_data.get("support_interface_top_layers", 2)))) > 2:
                    process_data["support_interface_top_layers"] = "2"
            except Exception:
                process_data["support_interface_top_layers"] = "2"
        if request.support_xy_distance is None and "support_object_xy_distance" not in manual_ov:
            try:
                if float(process_data.get("support_object_xy_distance", 0.80)) < 0.75:
                    process_data["support_object_xy_distance"] = "0.80"
            except Exception:
                process_data["support_object_xy_distance"] = "0.80"
        flex_caps = {
            "outer_wall_speed": 35 if effective_material == "tpe" else 45,
            "inner_wall_speed": 45 if effective_material == "tpe" else 55,
            "sparse_infill_speed": 50 if effective_material == "tpe" else 65,
            "internal_solid_infill_speed": 45 if effective_material == "tpe" else 55,
            "top_surface_speed": 35 if effective_material == "tpe" else 45,
            "default_acceleration": 2500 if effective_material == "tpe" else 3000,
            "outer_wall_acceleration": 1500,
            "travel_speed": 180,
        }
        for fk, fcap in flex_caps.items():
            if fk not in manual_ov:
                try:
                    if float(process_data.get(fk, fcap)) > fcap:
                        process_data[fk] = str(fcap)
                except Exception:
                    process_data[fk] = str(fcap)
    # 5. Retroalimentación en bucle cerrado desde telemetría histórica (máquina + material)
    telemetry_badges: list[str] = []
    try:
        from app.core.print_telemetry_recorder import get_printer_material_telemetry_insights

        t_mem = get_printer_material_telemetry_insights(request.printer_id, request.material, limit=15)
        if t_mem.runs_count > 0:
            max_z_t = float(model_dimensions_mm[2]) if (model_dimensions_mm and len(model_dimensions_mm) >= 3) else 0.0
            if t_mem.recurring_detachment and str(process_data.get("brim_type", "no_brim")) == "no_brim" and max_z_t > 65.0:
                process_data["brim_type"] = "outer_only"
                process_data["brim_width"] = _fmt(max(5.0, float(request.brim_width_mm or 5.0)), 1)
                telemetry_badges.append("Brim auto (historial adhesión)")
            if t_mem.recurring_color_bleed and (is_multicolor or multimaterial_3mf or len(request.z_color_ranges) > 0):
                slot_colors_t = [
                    str(getattr(s, "color", "") or "")
                    for s in (getattr(request, "extruders_config", None) or [])
                ]
                _scale_flush_volumes_matrix(process_data, slot_colors=slot_colors_t, factor=1.20)
                telemetry_badges.append("Purga externa 1.20× (historial multicolor)")
            if t_mem.recommended_nozzle_temp is not None:
                telemetry_badges.append(f"Boquilla ref. {t_mem.recommended_nozzle_temp}°C ({t_mem.runs_count} corridas)")
    except Exception:
        pass
    if telemetry_badges:
        try:
            _save_json(job_dir / "telemetry_badges.json", {"badges": telemetry_badges})
        except Exception:
            pass

    # Flash Studio / OrcaSlicer solo permite ooze_prevention=1 cuando single_extruder_multi_material=0 Y enable_prime_tower=1
    if not (
        str(machine_data.get("single_extruder_multi_material", "0")) == "0"
        and str(process_data.get("enable_prime_tower", "0")) == "1"
    ):
        process_data["ooze_prevention"] = "0"
    _validate_and_normalize_process_data(process_data)
    _save_json(dst_machine, machine_data)
    _save_json(dst_process, process_data)

    return PatchedProfileSet(
        job_dir=job_dir,
        machine_json=dst_machine,
        filament_json=filament_jsons[0],
        filament_jsons=filament_jsons,
        process_json=dst_process,
        filament_slots=slots,
        volumetric_guard=flow_guard,
    )


def _apply_profile_overrides(
    process_data: dict[str, Any],
    machine_data: dict[str, Any],
    filament_jsons: list[Path],
    request: SliceRequest,
) -> None:
    """Aplica ediciones directas del Inspector Lateral de Perfil (`profile_overrides`)."""
    ov = getattr(request, "profile_overrides", None)
    if not isinstance(ov, dict) or not ov:
        return

    process_key_map = {
        "layer_height": ("layer_height", "float"),
        "initial_layer_height": ("initial_layer_print_height", "float"),
        "line_width": ("line_width", "float"),
        "outer_wall_line_width": ("outer_wall_line_width", "float"),
        "inner_wall_line_width": ("inner_wall_line_width", "float"),
        "top_surface_line_width": ("top_surface_line_width", "float"),
        "infill_line_width": ("internal_solid_infill_line_width", "float"),
        "support_line_width": ("support_line_width", "float"),
        "wall_generator": ("wall_generator", "str"),
        "min_wall_width": ("min_wall_width", "pct"),
        "min_feature_size": ("min_feature_size", "pct"),
        "precise_wall": ("precise_wall", "bool"),
        "only_one_wall_top": ("only_one_wall_top", "bool"),
        "slow_down_for_layer_cooling": ("slow_down_for_layer_cooling", "bool"),
        "seam_position": ("seam_position", "str"),
        "ironing_type": ("ironing_type", "str"),
        "top_surface_pattern": ("top_surface_pattern", "str"),
        "bottom_surface_pattern": ("bottom_surface_pattern", "str"),
        "wall_loops": ("wall_loops", "int"),
        "top_shell_layers": ("top_shell_layers", "int"),
        "bottom_shell_layers": ("bottom_shell_layers", "int"),
        "sparse_infill_density": ("sparse_infill_density", "pct"),
        "sparse_infill_pattern": ("sparse_infill_pattern", "str"),
        "infill_wall_overlap": ("infill_wall_overlap", "pct"),
        "outer_wall_speed": ("outer_wall_speed", "float"),
        "inner_wall_speed": ("inner_wall_speed", "float"),
        "initial_layer_speed": ("initial_layer_speed", "float"),
        "sparse_infill_speed": ("sparse_infill_speed", "float"),
        "top_surface_speed": ("top_surface_speed", "float"),
        "overhang_speed": ("overhang_2_4_speed", "float"),
        "bridge_speed": ("bridge_speed", "float"),
        "travel_speed": ("travel_speed", "float"),
        "acceleration_print": ("default_acceleration", "float"),
        "default_acceleration": ("default_acceleration", "float"),
        "default_jerk": ("default_jerk", "int"),
        "smooth_spiral": ("smooth_spiral", "bool"),
        "ooze_prevention": ("ooze_prevention", "bool"),
        "standby_temperature_delta": ("standby_temperature_delta", "int"),
        "preheat_time": ("preheat_time", "int"),
        "enable_support": ("enable_support", "bool"),
        "support_type": ("support_type", "str"),
        "support_style": ("support_style", "str"),
        "support_threshold_angle": ("support_threshold_angle", "float"),
        "support_on_build_plate_only": ("support_on_build_plate_only", "bool"),
        "support_remove_small_overhang": ("support_remove_small_overhang", "bool"),
        "support_expansion": ("support_expansion", "float"),
        "support_base_pattern": ("support_base_pattern", "str"),
        "support_base_pattern_spacing": ("support_base_pattern_spacing", "float"),
        "support_top_z_distance": ("support_top_z_distance", "float"),
        "support_bottom_z_distance": ("support_bottom_z_distance", "float"),
        "support_object_xy_distance": ("support_object_xy_distance", "float"),
        "support_interface_top_layers": ("support_interface_top_layers", "int"),
        "support_interface_bottom_layers": ("support_interface_bottom_layers", "int"),
        "support_interface_spacing": ("support_interface_spacing", "float"),
        "support_interface_pattern": ("support_interface_pattern", "str"),
        "bridge_no_support": ("bridge_no_support", "bool"),
        "support_interface_ironing": ("support_interface_ironing", "bool"),
        "support_interface_ironing_pattern": ("support_interface_ironing_pattern", "str"),
        "support_interface_ironing_flow": ("support_interface_ironing_flow", "pct"),
        "support_interface_ironing_spacing": ("support_interface_ironing_spacing", "float"),
        "tree_support_tip_diameter": ("tree_support_tip_diameter", "float"),
        "tree_support_branch_distance": ("tree_support_branch_distance", "float"),
        "tree_support_branch_density": ("tree_support_branch_density", "pct"),
        "tree_support_branch_diameter": ("tree_support_branch_diameter", "float"),
        "tree_support_branch_diameter_angle": ("tree_support_branch_diameter_angle", "float"),
        "tree_support_branch_angle": ("tree_support_branch_angle", "float"),
        "tree_support_preferred_branch_angle": ("tree_support_preferred_branch_angle", "float"),
        "enable_prime_tower": ("enable_prime_tower", "bool"),
        "prime_tower_skip_points": ("prime_tower_skip_points", "bool"),
        "enable_prime_tower_interface": ("enable_prime_tower_interface", "bool"),
        "prime_volume": ("prime_volume", "float"),
        "prime_tower_width": ("prime_tower_width", "float"),
        "prime_tower_brim_width": ("prime_tower_brim_width", "float"),
        "prime_tower_infill_gap": ("prime_tower_infill_gap", "pct"),
        "wipe_tower_wall_type": ("wipe_tower_wall_type", "str"),
        "wipe_tower_cone_angle": ("wipe_tower_cone_angle", "float"),
        "wipe_tower_no_sparse_layers": ("wipe_tower_no_sparse_layers", "bool"),
        "prime_tower_rib_width": ("wipe_tower_rib_width", "float"),
        # Calidad avanzada
        "ensure_vertical_shell_thickness": ("ensure_vertical_shell_thickness", "bool"),
        "detect_overhang_wall": ("detect_overhang_wall", "bool"),
        "precise_outer_wall": ("precise_outer_wall", "bool"),
        "enable_arc_fitting": ("enable_arc_fitting", "bool"),
        "reduce_crossing_wall": ("reduce_crossing_wall", "bool"),
        # Pie de elefante
        "elefant_foot_compensation": ("elefant_foot_compensation", "float"),
        "elefant_foot_compensation_layers": ("elefant_foot_compensation_layers", "int"),
        "initial_layer_flow_ratio": ("initial_layer_flow_ratio", "pct"),
        # Puentes
        "bridge_angle": ("bridge_angle", "float"),
        "bridge_density": ("bridge_density", "pct"),
        "bridge_flow": ("bridge_flow", "pct"),
        "bridge_fan_speed": ("bridge_fan_speed", "int"),
        "max_bridge_length": ("max_bridge_length", "float"),
        "thick_bridges": ("thick_bridges", "bool"),
        # Ironing detallado
        "ironing_angle": ("ironing_angle", "float"),
        "ironing_flow": ("ironing_flow", "pct"),
        "ironing_spacing": ("ironing_spacing", "float"),
        "ironing_speed": ("ironing_speed", "float"),
        # Velocidades detalladas
        "travel_speed_z": ("travel_speed_z", "float"),
        "gap_infill_speed": ("gap_infill_speed", "float"),
        "internal_solid_infill_speed": ("internal_solid_infill_speed", "float"),
        "small_perimeter_speed": ("small_perimeter_speed", "float"),
        # Aceleraciones detalladas
        "outer_wall_acceleration": ("outer_wall_acceleration", "float"),
        "inner_wall_acceleration": ("inner_wall_acceleration", "float"),
        "initial_layer_acceleration": ("initial_layer_acceleration", "float"),
        "bridge_acceleration": ("bridge_acceleration", "float"),
        "travel_acceleration": ("travel_acceleration", "float"),
        "sparse_infill_acceleration": ("sparse_infill_acceleration", "float"),
        "top_surface_acceleration": ("top_surface_acceleration", "float"),
        # Relleno avanzado
        "internal_solid_infill_line_width": ("internal_solid_infill_line_width", "float"),
        "internal_solid_infill_pattern": ("internal_solid_infill_pattern", "str"),
        "reduce_infill_retraction": ("reduce_infill_retraction", "bool"),
        "sparse_infill_line_width": ("sparse_infill_line_width", "float"),
        # Falda/Balsa
        "skirt_distance": ("skirt_distance", "float"),
        "skirt_height": ("skirt_height", "int"),
        "raft_layers": ("raft_layers", "int"),
        "raft_first_layer_density": ("raft_first_layer_density", "pct"),
        "raft_contact_distance": ("raft_contact_distance", "float"),
        # Compensación dimensional
        "xy_contour_compensation": ("xy_contour_compensation", "float"),
        "xy_hole_compensation": ("xy_hole_compensation", "float"),
        # Torre purga
        "wipe_tower_max_purge_speed": ("wipe_tower_max_purge_speed", "float"),
        "wipe_tower_rotation_angle": ("wipe_tower_rotation_angle", "float"),
        "wipe_tower_extruder": ("wipe_tower_extruder", "int"),
        "wipe_tower_rib_width": ("wipe_tower_rib_width", "float"),
        "flush_into_infill": ("flush_into_infill", "bool"),
        "flush_into_support": ("flush_into_support", "bool"),
        "wall_filament": ("wall_filament", "int"),
        "sparse_infill_filament": ("sparse_infill_filament", "int"),
        "solid_infill_filament": ("solid_infill_filament", "int"),
        "support_filament": ("support_filament", "int"),
        "support_interface_filament": ("support_interface_filament", "int"),
        "brim_type": ("brim_type", "str"),
        "brim_width": ("brim_width", "float"),
        "skirt_loops": ("skirt_loops", "int"),
    }

    machine_key_map = {
        "retraction_length": ("retraction_length", "float"),
        "retraction_speed": ("retraction_speed", "int"),
        "deretraction_speed": ("deretraction_speed", "int"),
        "z_hop": ("z_hop", "str"),
        "wipe": ("wipe", "bool"),
        "wipe_distance": ("wipe_distance", "float"),
    }

    for k, raw_val in ov.items():
        if k == "filaments" or raw_val is None:
            continue
        mspec = machine_key_map.get(k)
        if mspec:
            mkey, mkind = mspec
            try:
                if mkind == "bool":
                    mval = "1" if bool(raw_val) and str(raw_val).lower() not in ("0", "false") else "0"
                elif mkind == "int":
                    mval = str(int(round(float(raw_val))))
                elif mkind == "float":
                    mval = _fmt(float(raw_val), 2)
                else:
                    mval = str(raw_val)
                if isinstance(machine_data.get(mkey), list):
                    n_slots = max(1, len(machine_data[mkey]))
                    machine_data[mkey] = [mval] * n_slots
                else:
                    machine_data[mkey] = mval
            except Exception:
                pass
        spec = process_key_map.get(k)
        if not spec:
            continue
        target_key, kind = spec
        try:
            if kind == "bool":
                process_data[target_key] = "1" if bool(raw_val) and str(raw_val).lower() not in ("0", "false") else "0"
            elif kind == "int":
                process_data[target_key] = str(int(round(float(raw_val))))
            elif kind == "float":
                process_data[target_key] = _fmt(float(raw_val), 2)
            elif kind == "pct":
                s = str(raw_val).strip()
                process_data[target_key] = s if s.endswith("%") else f"{_fmt(float(s), 0)}%"
            else:
                process_data[target_key] = str(raw_val)
        except Exception:
            continue

    fil_overrides = ov.get("filaments")
    if isinstance(fil_overrides, list):
        for idx, item in enumerate(fil_overrides):
            if not isinstance(item, dict) or idx >= len(filament_jsons):
                continue
            fpath = filament_jsons[idx]
            try:
                fdata = _load_json(fpath)
            except Exception:
                continue
            fil_map = {
                "nozzle_temp_initial": "nozzle_temperature_initial_layer",
                "nozzle_temp": "nozzle_temperature",
                "bed_temp_initial": "hot_plate_temp_initial_layer",
                "bed_temp": "hot_plate_temp",
                "fan_min_speed": "fan_min_speed",
                "fan_max_speed": "fan_max_speed",
                "close_fan_the_first_x_layers": "close_fan_the_first_x_layers",
                "overhang_fan_speed": "overhang_fan_speed",
                "support_interface_fan_speed": "support_interface_fan_speed",
                "retraction_length": "filament_retraction_length",
                "retraction_speed": "filament_retraction_speed",
                "z_hop": "z_hop",
                "flow_ratio": "filament_flow_ratio",
                "max_volumetric_flow": "filament_max_volumetric_speed",
                "density_g_cm3": "filament_density",
            }
            changed = False
            for src_k, dst_k in fil_map.items():
                if src_k in item and item[src_k] is not None:
                    try:
                        val_str = (
                            str(max(0, int(round(float(item[src_k])))))
                            if dst_k == "close_fan_the_first_x_layers"
                            else _fmt(float(item[src_k]), 2)
                        )
                        if isinstance(fdata.get(dst_k), list):
                            fdata[dst_k] = [val_str]
                        else:
                            fdata[dst_k] = [val_str] if dst_k in ("nozzle_temperature", "nozzle_temperature_initial_layer", "hot_plate_temp", "hot_plate_temp_initial_layer", "fan_min_speed", "fan_max_speed", "close_fan_the_first_x_layers", "overhang_fan_speed", "filament_retraction_length", "filament_retraction_speed", "z_hop", "filament_flow_ratio", "filament_max_volumetric_speed", "filament_density") else val_str
                        changed = True
                    except Exception:
                        continue
            if changed:
                _save_json(fpath, fdata)


def _as_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, list) and val:
        val = val[0]
    try:
        s = str(val).replace("%", "").strip()
        return round(float(s), 3)
    except Exception:
        return default


def _as_int(val: Any, default: int = 0) -> int:
    return int(round(_as_float(val, float(default))))


def _as_str(val: Any, default: str = "") -> str:
    if isinstance(val, list) and val:
        val = val[0]
    if val is None:
        return default
    return str(val)


def build_sliced_profile_snapshot(
    *,
    patched: PatchedProfileSet,
    request: SliceRequest,
    printer_name: str,
    slicer_engine: str,
    gcode_filename: str = "",
    applied_pauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construye la instantánea completa de 7 secciones del perfil efectivo usado en el corte."""
    proc = _load_json(patched.process_json) if patched.process_json.is_file() else {}
    mach = _load_json(patched.machine_json) if patched.machine_json.is_file() else {}

    active_tools: list[str] = []
    filaments_out: list[dict[str, Any]] = []
    slots = list(request.extruders_config or [])

    for idx, fpath in enumerate(patched.filament_jsons):
        fdata = _load_json(fpath) if fpath.is_file() else {}
        slot_cfg = slots[idx] if idx < len(slots) else None
        slot_idx = slot_cfg.extruder_index if slot_cfg else idx
        slot_name = f"T{slot_idx}"
        active_tools.append(slot_name)
        mat = (slot_cfg.material if slot_cfg else request.material).upper()
        color_hex = slot_cfg.color_hex if slot_cfg else "#38BDF8"
        brand_or_name = _as_str(fdata.get("name"), f"{mat} {slot_name}")

        filaments_out.append(
            {
                "slot": slot_name,
                "material": mat,
                "brand_or_name": brand_or_name,
                "color_hex": color_hex,
                "nozzle_temp_initial": _as_float(fdata.get("nozzle_temperature_initial_layer"), 215.0),
                "nozzle_temp": _as_float(fdata.get("nozzle_temperature"), 215.0),
                "bed_temp_initial": _as_float(fdata.get("hot_plate_temp_initial_layer") or fdata.get("textured_plate_temp_initial_layer"), 60.0),
                "bed_temp": _as_float(fdata.get("hot_plate_temp") or fdata.get("textured_plate_temp"), 60.0),
                "fan_min_speed": _as_float(fdata.get("fan_min_speed"), 35.0),
                "fan_max_speed": _as_float(fdata.get("fan_max_speed"), 100.0),
                "close_fan_the_first_x_layers": _as_int(fdata.get("close_fan_the_first_x_layers"), 1),
                "overhang_fan_speed": _as_float(fdata.get("overhang_fan_speed"), 100.0),
                "support_interface_fan_speed": _as_float(fdata.get("support_interface_fan_speed"), 100.0),
                "retraction_length": _as_float(fdata.get("retraction_length") or mach.get("retraction_length"), 0.8),
                "retraction_speed": _as_float(fdata.get("retraction_speed") or mach.get("retraction_speed"), 40.0),
                "max_volumetric_flow": _as_float(fdata.get("filament_max_volumetric_speed"), 18.0),
                "density_g_cm3": _as_float(fdata.get("filament_density"), 1.24),
                "cost_per_kg_cop": _as_float(fdata.get("filament_cost"), 85000.0),
            }
        )

    qmax = _as_float(
        (patched.volumetric_guard or {}).get("max_volumetric_speed_mm3_s")
        or (filaments_out[0]["max_volumetric_flow"] if filaments_out else 18.0),
        18.0,
    )

    per_object_support_overrides: list[dict[str, Any]] = []
    per_object_adhesion_overrides: list[dict[str, Any]] = []
    for idx_obj, sc_obj in enumerate(getattr(request, "scene_objects", None) or [], start=1):
        ov = getattr(sc_obj, "overrides", None)
        if ov is None:
            continue
        obj_name = str(getattr(sc_obj, "name", f"Pieza {idx_obj}"))
        if ov.enable_support != "inherit" or ov.support_type != "inherit" or ov.support_style != "inherit":
            per_object_support_overrides.append(
                {
                    "name": obj_name,
                    "enable_support": ov.enable_support,
                    "support_type": ov.support_type,
                    "support_style": ov.support_style,
                }
            )
        if ov.brim_type != "inherit":
            per_object_adhesion_overrides.append(
                {
                    "name": obj_name,
                    "brim_type": ov.brim_type,
                    "brim_width": float(ov.brim_width),
                    "raft_layers": int(ov.raft_layers),
                }
            )

    if not per_object_support_overrides and not per_object_adhesion_overrides:
        for idx_inst, inst in enumerate(getattr(request, "instances", None) or [], start=1):
            ov = getattr(inst, "overrides", None)
            if ov is None:
                continue
            inst_name = f"Pieza #{idx_inst}"
            if ov.enable_support != "inherit" or ov.support_type != "inherit" or ov.support_style != "inherit":
                per_object_support_overrides.append(
                    {
                        "name": inst_name,
                        "enable_support": ov.enable_support,
                        "support_type": ov.support_type,
                        "support_style": ov.support_style,
                    }
                )
            if ov.brim_type != "inherit":
                per_object_adhesion_overrides.append(
                    {
                        "name": inst_name,
                        "brim_type": ov.brim_type,
                        "brim_width": float(ov.brim_width),
                        "raft_layers": int(ov.raft_layers),
                    }
                )

    if _as_str(proc.get("enable_prime_tower"), "0") == "1":
        uniform_raft = _as_int(proc.get("raft_layers"), 0)
        for ov_entry in per_object_adhesion_overrides:
            ov_entry["raft_layers"] = uniform_raft

    return {
        "quality": {
            "layer_height": _as_float(proc.get("layer_height"), 0.2),
            "initial_layer_height": _as_float(proc.get("initial_layer_print_height") or proc.get("initial_layer_height"), 0.2),
            "line_width": _as_float(proc.get("line_width"), 0.42),
            "outer_wall_line_width": _as_float(proc.get("outer_wall_line_width"), 0.42),
            "inner_wall_line_width": _as_float(proc.get("inner_wall_line_width"), 0.45),
            "top_surface_line_width": _as_float(proc.get("top_surface_line_width"), 0.42),
            "infill_line_width": _as_float(proc.get("internal_solid_infill_line_width") or proc.get("sparse_infill_line_width"), 0.45),
            "support_line_width": _as_float(proc.get("support_line_width"), 0.42),
            "wall_generator": _as_str(proc.get("wall_generator"), "arachne"),
            "min_wall_width": _as_str(proc.get("min_wall_width"), "70%"),
            "min_feature_size": _as_str(proc.get("min_feature_size"), "20%"),
            "precise_wall": _as_str(proc.get("precise_wall"), "0") == "1",
            "only_one_wall_top": _as_str(proc.get("only_one_wall_top"), "0") == "1",
            "slow_down_for_layer_cooling": _as_str(proc.get("slow_down_for_layer_cooling"), "1") == "1",
            "seam_position": _as_str(proc.get("seam_position"), "aligned"),
            "ironing_type": _as_str(proc.get("ironing_type"), "no ironing"),
            "top_surface_pattern": _as_str(proc.get("top_surface_pattern"), "monotonicline"),
            "bottom_surface_pattern": _as_str(proc.get("bottom_surface_pattern"), "monotonic"),
            "ensure_vertical_shell_thickness": _as_str(proc.get("ensure_vertical_shell_thickness"), "0") == "1",
            "detect_overhang_wall": _as_str(proc.get("detect_overhang_wall"), "1") == "1",
            "precise_outer_wall": _as_str(proc.get("precise_outer_wall"), "0") == "1",
            "enable_arc_fitting": _as_str(proc.get("enable_arc_fitting"), "1") == "1",
            "reduce_crossing_wall": _as_str(proc.get("reduce_crossing_wall"), "1") == "1",
            "elefant_foot_compensation": _as_float(proc.get("elefant_foot_compensation"), 0.15),
            "elefant_foot_compensation_layers": _as_int(proc.get("elefant_foot_compensation_layers"), 1),
            "initial_layer_flow_ratio": _as_str(proc.get("initial_layer_flow_ratio"), "0.95"),
            "bridge_angle": _as_float(proc.get("bridge_angle"), 0.0),
            "bridge_density": _as_str(proc.get("bridge_density"), "100%"),
            "bridge_flow": _as_str(proc.get("bridge_flow"), "100%"),
            "bridge_fan_speed": _as_int(proc.get("bridge_fan_speed"), 100),
            "max_bridge_length": _as_float(proc.get("max_bridge_length"), 10.0),
            "thick_bridges": _as_str(proc.get("thick_bridges"), "0") == "1",
            "ironing_angle": _as_float(proc.get("ironing_angle"), -1.0),
            "ironing_flow": _as_str(proc.get("ironing_flow"), "10%"),
            "ironing_spacing": _as_float(proc.get("ironing_spacing"), 0.1),
            "ironing_speed": _as_float(proc.get("ironing_speed"), 15.0),
        },
        "strength": {
            "wall_loops": _as_int(proc.get("wall_loops"), 2),
            "top_shell_layers": _as_int(proc.get("top_shell_layers"), 4),
            "bottom_shell_layers": _as_int(proc.get("bottom_shell_layers"), 3),
            "sparse_infill_density": _as_str(proc.get("sparse_infill_density"), "15%"),
            "sparse_infill_pattern": _as_str(proc.get("sparse_infill_pattern"), "gyroid"),
            "infill_wall_overlap": _as_str(proc.get("infill_wall_overlap"), "25%"),
            "internal_solid_infill_line_width": _as_float(proc.get("internal_solid_infill_line_width"), 0.45),
            "internal_solid_infill_pattern": _as_str(proc.get("internal_solid_infill_pattern"), "auto"),
            "reduce_infill_retraction": _as_str(proc.get("reduce_infill_retraction"), "1") == "1",
            "sparse_infill_line_width": _as_float(proc.get("sparse_infill_line_width"), 0.45),
        },
        "speed": {
            "outer_wall_speed": _as_float(proc.get("outer_wall_speed"), 120.0),
            "inner_wall_speed": _as_float(proc.get("inner_wall_speed"), 180.0),
            "initial_layer_speed": _as_float(proc.get("initial_layer_speed"), 45.0),
            "sparse_infill_speed": _as_float(proc.get("sparse_infill_speed"), 200.0),
            "top_surface_speed": _as_float(proc.get("top_surface_speed"), 120.0),
            "overhang_speed": _as_float(proc.get("overhang_2_4_speed") or proc.get("overhang_speed"), 30.0),
            "overhang_1_4_speed": _as_float(proc.get("overhang_1_4_speed"), 60.0),
            "overhang_2_4_speed": _as_float(proc.get("overhang_2_4_speed"), 30.0),
            "overhang_3_4_speed": _as_float(proc.get("overhang_3_4_speed"), 20.0),
            "overhang_4_4_speed": _as_float(proc.get("overhang_4_4_speed"), 15.0),
            "bridge_speed": _as_float(proc.get("bridge_speed"), 35.0),
            "travel_speed": _as_float(proc.get("travel_speed"), 500.0),
            "max_volumetric_speed_qmax": qmax,
            "acceleration_print": _as_float(proc.get("default_acceleration"), 5000.0),
            "retraction_length": _as_float(mach.get("retraction_length"), 0.8),
            "retraction_speed": _as_float(mach.get("retraction_speed"), 30.0),
            "deretraction_speed": _as_float(mach.get("deretraction_speed"), 30.0),
            "z_hop": _as_str(mach.get("z_hop"), "0.4 Auto Lift"),
            "wipe": _as_str(mach.get("wipe"), "1") == "1",
            "wipe_distance": _as_float(mach.get("wipe_distance"), 2.0),
            "ooze_prevention": _as_str(proc.get("ooze_prevention"), "1") == "1",
            "standby_temperature_delta": _as_int(proc.get("standby_temperature_delta"), -100),
            "preheat_time": _as_int(proc.get("preheat_time"), 20),
            "travel_speed_z": _as_float(proc.get("travel_speed_z"), 60.0),
            "gap_infill_speed": _as_float(proc.get("gap_infill_speed") or proc.get("gap_fill_speed"), 30.0),
            "internal_solid_infill_speed": _as_float(proc.get("internal_solid_infill_speed"), 200.0),
            "small_perimeter_speed": _as_float(proc.get("small_perimeter_speed"), 25.0),
            "outer_wall_acceleration": _as_float(proc.get("outer_wall_acceleration"), 5000.0),
            "inner_wall_acceleration": _as_float(proc.get("inner_wall_acceleration"), 5000.0),
            "initial_layer_acceleration": _as_float(proc.get("initial_layer_acceleration"), 500.0),
            "bridge_acceleration": _as_float(proc.get("bridge_acceleration"), 5000.0),
            "travel_acceleration": _as_float(proc.get("travel_acceleration"), 10000.0),
            "sparse_infill_acceleration": _as_float(proc.get("sparse_infill_acceleration"), 10000.0),
            "top_surface_acceleration": _as_float(proc.get("top_surface_acceleration"), 2000.0),
        },
        "support": {
            "enable_support": _as_str(proc.get("enable_support"), "0") == "1",
            "support_type": _as_str(proc.get("support_type"), "tree(auto)"),
            "support_style": _as_str(proc.get("support_style"), "default"),
            "support_threshold_angle": _as_float(proc.get("support_threshold_angle"), 42.0),
            "support_on_build_plate_only": _as_str(proc.get("support_on_build_plate_only"), "0") == "1",
            "support_remove_small_overhang": _as_str(proc.get("support_remove_small_overhang"), "1") == "1",
            "support_expansion": _as_float(proc.get("support_expansion"), 0.0),
            "support_base_pattern": _as_str(proc.get("support_base_pattern"), "rectilinear"),
            "support_base_pattern_spacing": _as_float(proc.get("support_base_pattern_spacing"), 1.5),
            "support_top_z_distance": _as_float(proc.get("support_top_z_distance"), 0.28),
            "support_bottom_z_distance": _as_float(proc.get("support_bottom_z_distance"), 0.25),
            "support_object_xy_distance": _as_float(proc.get("support_object_xy_distance"), 0.7),
            "support_interface_top_layers": _as_int(proc.get("support_interface_top_layers"), 3),
            "support_interface_bottom_layers": _as_int(proc.get("support_interface_bottom_layers"), 2),
            "support_interface_spacing": _as_float(proc.get("support_interface_spacing"), 0.0),
            "support_interface_pattern": _as_str(proc.get("support_interface_pattern"), "rectilinear"),
            "bridge_no_support": _as_str(proc.get("bridge_no_support"), "0") == "1",
            "support_interface_ironing": _as_str(proc.get("support_interface_ironing"), "0") == "1",
            "support_interface_ironing_pattern": _as_str(proc.get("support_interface_ironing_pattern"), "rectilinear"),
            "support_interface_ironing_flow": _as_str(proc.get("support_interface_ironing_flow"), "10%"),
            "support_interface_ironing_spacing": _as_float(proc.get("support_interface_ironing_spacing"), 0.1),
            "tree_support_tip_diameter": _as_float(proc.get("tree_support_tip_diameter"), 0.8),
            "tree_support_branch_distance": _as_float(proc.get("tree_support_branch_distance"), 1.0),
            "tree_support_branch_density": _as_str(proc.get("tree_support_branch_density"), "30%"),
            "tree_support_branch_diameter": _as_float(proc.get("tree_support_branch_diameter"), 2.0),
            "tree_support_branch_diameter_angle": _as_float(proc.get("tree_support_branch_diameter_angle"), 5.0),
            "tree_support_branch_angle": _as_float(proc.get("tree_support_branch_angle"), 45.0),
            "tree_support_preferred_branch_angle": _as_float(proc.get("tree_support_preferred_branch_angle"), 25.0),
            "per_object_overrides": per_object_support_overrides,
        },
        "multimaterial": {
            "active_tools": active_tools,
            "tool_mapping": dict(request.part_extruder_map or {}),
            "enable_prime_tower": _as_str(proc.get("enable_prime_tower"), "0") == "1",
            "prime_tower_skip_points": _as_str(proc.get("prime_tower_skip_points"), "1") == "1",
            "enable_prime_tower_interface": _as_str(proc.get("enable_prime_tower_interface"), "0") == "1",
            "flush_into_infill": _as_str(proc.get("flush_into_infill"), "0") == "1",
            "flush_into_support": _as_str(proc.get("flush_into_support"), "1") == "1",
            "prime_volume": _as_float(proc.get("prime_volume"), 10.0),
            "prime_tower_width": _as_float(proc.get("prime_tower_width"), 12.0),
            "prime_tower_brim_width": _as_float(proc.get("prime_tower_brim_width"), -1.0),
            "prime_tower_infill_gap": _as_str(proc.get("prime_tower_infill_gap"), "165%"),
            "wipe_tower_wall_type": _as_str(proc.get("wipe_tower_wall_type"), "rectangle"),
            "wipe_tower_cone_angle": _as_float(proc.get("wipe_tower_cone_angle"), 0.0),
            "prime_tower_rib_width": _as_float(proc.get("wipe_tower_rib_width") or proc.get("prime_tower_rib_width"), 0.0),
            "prime_tower_anti_detachment": _as_str(proc.get("enable_prime_tower"), "0") == "1",
            "flush_volumes": proc.get("flush_volumes_matrix") or proc.get("flush_multiplier") or "1.0",
            "wall_filament": _as_int(proc.get("wall_filament"), 0),
            "sparse_infill_filament": _as_int(proc.get("sparse_infill_filament"), 0),
            "solid_infill_filament": _as_int(proc.get("solid_infill_filament"), 0),
            "support_filament": _as_int(proc.get("support_filament"), 0),
            "support_interface_filament": _as_int(proc.get("support_interface_filament"), 0),
            "z_color_changes": [z.model_dump() for z in (request.z_color_ranges or [])],
            "wipe_tower_no_sparse_layers": _as_str(proc.get("wipe_tower_no_sparse_layers"), "1") == "1",
            "wipe_tower_max_purge_speed": _as_float(proc.get("wipe_tower_max_purge_speed"), 90.0),
            "wipe_tower_rotation_angle": _as_float(proc.get("wipe_tower_rotation_angle"), 45.0),
            "wipe_tower_extruder": _as_int(proc.get("wipe_tower_extruder"), 0),
        },
        "others": {
            "brim_type": _as_str(proc.get("brim_type"), "no_brim"),
            "brim_width": _as_float(proc.get("brim_width"), 5.0),
            "skirt_loops": _as_int(proc.get("skirt_loops"), 1),
            "layer_pauses": list(applied_pauses or []),
            "anti_stringing_active": any(f["retraction_length"] > 0 for f in filaments_out),
            "chamber_temp": _as_float(request.chamber_temp_target or mach.get("chamber_temperature"), 0.0),
            "bed_temp": filaments_out[0]["bed_temp"] if filaments_out else float(request.bed_temp),
            "gcode_filename": gcode_filename,
            "printer_name": printer_name,
            "slicer_engine": slicer_engine,
            "sliced_at_timestamp": datetime.now(timezone.utc).isoformat(),
            "per_object_overrides": per_object_adhesion_overrides,
            "telemetry_calibrated": (
                list(_load_json(patched.job_dir / "telemetry_badges.json").get("badges") or [])
                if (patched.job_dir / "telemetry_badges.json").is_file()
                else []
            ),
            "skirt_distance": _as_float(proc.get("skirt_distance"), 2.0),
            "skirt_height": _as_int(proc.get("skirt_height"), 1),
            "raft_layers": _as_int(proc.get("raft_layers"), 2),
            "raft_first_layer_density": _as_str(proc.get("raft_first_layer_density"), "90%"),
            "raft_contact_distance": _as_float(proc.get("raft_contact_distance"), 0.1),
            "xy_contour_compensation": _as_float(proc.get("xy_contour_compensation"), 0.0),
            "xy_hole_compensation": _as_float(proc.get("xy_hole_compensation"), 0.0),
        },
        "filaments": filaments_out,
    }


def inject_profile_snapshot_into_gcode(gcode_path: Path, snapshot: dict[str, Any]) -> None:
    """Inyecta `; NIKK_SLICER_PROFILE_JSON: {...}` al final del .gcode para trazabilidad portátil."""
    if not gcode_path.is_file():
        return
    compact = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False)
    marker_line = f"; NIKK_SLICER_PROFILE_JSON: {compact}"
    raw_lines = gcode_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    filtered = [ln for ln in raw_lines if not ln.lstrip().startswith("; NIKK_SLICER_PROFILE_JSON:")]
    filtered.append(marker_line)
    tmp_path = gcode_path.with_suffix(".gcode.tmp")
    tmp_path.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    os.replace(tmp_path, gcode_path)
