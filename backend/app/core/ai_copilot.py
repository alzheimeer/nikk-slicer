"""Copiloto IA (Gemini / DeepSeek API con fallback heurístico) con prioridad 'Cero Soportes Primero'."""

from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import (
    DEFAULT_SUPPORT_Z_BY_MATERIAL,
    clamp_speed_by_volumetric_flow,
    compute_default_support_xy,
    compute_heterogeneous_speed_cap,
    compute_optimal_temperatures,
    get_machine_thermal_kinematic_limits,
    get_printer_config,
    get_slot_volumetric_limit,
    load_catalog,
    negotiate_multimaterial_bed_temp,
    resolve_profile_id,
)
from app.models.schemas import (
    AIAnalyzeModelRequest,
    AIAnalyzeModelResponse,
    AIDefectDiagnoseRequest,
    AIDefectDiagnoseResponse,
    AILayerResolutionGroup,
    AIOptimizeSliceRequest,
    AIOptimizeSliceResponse,
    AIOrientationsResponse,
    AIPresetOption,
    AISubOption,
    AIRecommendRequest,
    AIRecommendResponse,
    AISupportOrientResponse,
    AITelemetryDiagnosisResponse,
    MeshAnalysisResponse,
    OrientationOption,
    OrientationRotation,
    PostPrintCompendium,
    PrinterLiveStatus,
    TelemetrySessionSummary,
)


def _compute_adhesion_recommendation(
    material: str,
    height_z_mm: float,
    base_area_mm2: float,
) -> tuple[str, float, str]:
    """Calcula adherencia óptima (none / brim 4-10 mm / raft minimalista) para cama PEI texturizada."""
    slenderness = height_z_mm / max(math.sqrt(base_area_mm2), 1.0)
    if (base_area_mm2 < 80.0 and height_z_mm > 80.0) or (base_area_mm2 < 50.0 and height_z_mm > 45.0):
        return (
            "raft",
            6.0,
            f"Balsa Minimalista 2 capas · Apoyo puntual ({base_area_mm2:.0f} mm²)",
        )
    if base_area_mm2 >= 600.0 and material in ("pla", "petg") and slenderness <= 4.5:
        return (
            "none",
            0.0,
            f"Sin Balsa · Base estable {base_area_mm2:,.0f} mm²",
        )
    if material == "abs" or base_area_mm2 < 100.0:
        bw = 10.0
    elif base_area_mm2 < 220.0:
        bw = 8.0
    elif base_area_mm2 < 450.0:
        bw = 6.0
    else:
        bw = 4.0
    return (
        "brim",
        bw,
        f"Brim Exterior {int(bw)} mm · Gap 0.12 mm",
    )


def _hex_luminance(hex_color: str) -> float:
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        return 0.5
    try:
        r = int(clean[0:2], 16) / 255.0
        g = int(clean[2:4], 16) / 255.0
        b = int(clean[4:6], 16) / 255.0
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    except ValueError:
        return 0.5


def _compute_prime_tower_recommendation(
    profile_id: str,
    parts_count: int,
    extruder_colors: list[str],
    detected_extruder_count: int = 1,
    is_multicolor: bool = False,
) -> tuple[bool, str, str]:
    """Evalúa si la Torre de Purga es necesaria en Creator 5 Pro (4 cabezales independientes)."""
    if profile_id != "creator5_pro":
        return False, "off", ""
    eff_colors_count = max(parts_count, detected_extruder_count, 2 if is_multicolor else 1)
    if eff_colors_count <= 1:
        return (
            False,
            "off",
            "Torre de Purga: Desactivada (Ahorro 4 cabezales · pieza monocromo)",
        )
    lums = [_hex_luminance(c) for c in extruder_colors if c]
    contrast = (max(lums) - min(lums)) if len(lums) >= 2 else 0.0
    if contrast >= 0.45 or eff_colors_count >= 3:
        return (
            True,
            "ultra_save",
            "Activada 20 mm · 8 mm³ (sin purga en relleno · colores limpios)",
        )
    return (
        False,
        "off",
        "Torre de Purga: Desactivada (Ahorro 4 cabezales · cabezales independientes)",
    )


def _heuristic_recommend(req: AIRecommendRequest) -> AIRecommendResponse:
    """Sistema experto local con regla #1 'Cero Soportes Primero' y soporte especializado Litofanía."""
    printer = get_printer_config(req.printer_id)
    eff_material = "pla" if req.lithophane_mode else req.material
    temps = compute_optimal_temperatures(
        printer_id=req.printer_id,
        material=eff_material,
        high_speed=req.high_speed_filament,
        nozzle_diameter=req.nozzle_diameter,
    )
    nozzle_init = temps["nozzle_temp_initial_layer"]
    nozzle_norm = temps["nozzle_temp"]
    base_bed = temps["bed_temp"]

    if printer.profile_id == "creator5_pro" and req.extruders_config:
        slot_mats = [s.material for s in req.extruders_config]
        if len({m for m in slot_mats if m != "soporte"}) > 1:
            base_bed = negotiate_multimaterial_bed_temp(slot_mats)

    if req.lithophane_mode:
        dx, dy, dz = req.dimensions_mm.x, req.dimensions_mm.y, req.dimensions_mm.z
        suggest_reorient = False
        rec_rx: float | None = None
        rec_ry: float | None = None
        rec_rz: float | None = None
        orient_note = "Orientación vertical lista para litofanía."
        if dz < max(dx, dy) * 0.45 and dz < 30.0:
            suggest_reorient = True
            rec_rx = 90.0
            orient_note = "Coloca la litofanía en posición vertical (rot_x=90°) para máxima definición."
        elif printer.profile_id == "ender3_s1_pro" and dx > dy * 1.25:
            suggest_reorient = True
            rec_rz = 90.0
            orient_note = "Alinea la litofanía paralela al eje Y (rot_z=90°) para evitar balanceo en Ender 3 S1 Pro."

        pt_enabled, pt_mode, pt_reason = _compute_prime_tower_recommendation(
            printer.profile_id,
            req.multimaterial_parts_count,
            req.extruder_colors,
            detected_extruder_count=req.detected_extruder_count,
            is_multicolor=req.is_multicolor,
        )
        return AIRecommendResponse(
            supports=False,
            support_type="tree(auto)",
            support_on_build_plate_only=True,
            support_z_distance=0.20,
            support_xy_distance=compute_default_support_xy("pla", req.nozzle_diameter),
            adhesion_type="brim",
            brim_width_mm=8.0,
            adhesion_label="Brim Exterior 8 mm · Gap 0.12 mm (Litofanía)",
            prime_tower_enabled=pt_enabled,
            prime_tower_mode=pt_mode,  # type: ignore[arg-type]
            prime_tower_reason=pt_reason,
            nozzle_temp_initial_layer=nozzle_init,
            nozzle_temp=nozzle_norm,
            bed_temp=base_bed,
            quality_preset="estandar",
            reasoning=f"Modo Litofanía (PLA): soportes desactivados sobre la cara de imagen, brim exterior 8 mm y relleno 99% rectilíneo. {orient_note}",
            provider="HEURISTICA_LOCAL",
            suggest_reorient=suggest_reorient,
            recommended_rot_x=rec_rx,
            recommended_rot_y=rec_ry,
            recommended_rot_z=rec_rz,
        )

    # Regla #1: Cero Soportes Primero (tolerancia de puente/voladizo <= 2.5%)
    max_dim = max(req.dimensions_mm.x, req.dimensions_mm.y, req.dimensions_mm.z)
    sorted_dims = sorted([req.dimensions_mm.x, req.dimensions_mm.y, req.dimensions_mm.z])
    is_miniature = max_dim <= 65.0 and (req.is_multicolor or req.detected_extruder_count >= 2)
    is_small_slender = (
        max_dim <= 60.0
        and not is_miniature
        and (max_dim / max(sorted_dims[1], 0.5)) >= 2.2
    )
    mat_low = (req.material or "pla").strip().lower()
    if is_miniature and mat_low == "petg":
        nozzle_norm = min(nozzle_norm, 232)
        nozzle_init = min(nozzle_init, 236)
    elif is_small_slender and mat_low in ("pla", "pla+"):
        nozzle_norm = min(nozzle_norm, 212)
        nozzle_init = min(nozzle_init, 218)

    zero_supports_ok = req.overhang_ratio <= 0.025
    needs_supports = not zero_supports_ok
    suggest_reorient = req.overhang_ratio > 0.04
    support_type = "tree(auto)" if req.overhang_ratio <= 0.25 else "normal(auto)"
    on_plate_only = True if (is_miniature or is_small_slender) else (req.overhang_ratio < 0.09)
    z_dist = float(DEFAULT_SUPPORT_Z_BY_MATERIAL.get(req.material, 0.20))
    xy_dist = compute_default_support_xy(req.material, req.nozzle_diameter)
    if is_miniature:
        z_dist = 0.28 if mat_low == "petg" else 0.24
    elif is_small_slender:
        z_dist = max(z_dist, 0.24)
        xy_dist = max(xy_dist, 0.80)

    adhesion, brim_w, adhesion_lbl = _compute_adhesion_recommendation(
        req.material, req.dimensions_mm.z, req.base_contact_area_mm2
    )
    pt_enabled, pt_mode, pt_reason = _compute_prime_tower_recommendation(
        printer.profile_id,
        req.multimaterial_parts_count,
        req.extruder_colors,
        detected_extruder_count=req.detected_extruder_count,
        is_multicolor=req.is_multicolor,
    )

    if req.material == "tpu":
        preset = "estandar"
    elif max_dim > 180.0 and req.nozzle_diameter >= 0.4 and printer.max_volumetric_flow_mm3_s >= 28.0:
        preset = "rapidez_extrema"
    elif req.high_speed_filament and printer.max_volumetric_flow_mm3_s >= 24.0:
        preset = "alta_velocidad"
    else:
        preset = "estandar"

    notes: list[str] = []
    if zero_supports_ok:
        notes.append(
            "Regla Cero Soportes Primero: voladizos mínimos (<=2.5%), pieza autosoportada sin soportes."
        )
    else:
        origin_label = "solo placa" if on_plate_only else "figura y placa"
        reorient_hint = "Prueba 'Auto-Orientar sin Escalar' si deseas intentar reducirlos. "
        notes.append(
            f"{reorient_hint}Voladizos del {req.overhang_ratio * 100:.1f}% exigen soportes {support_type} ({origin_label}) con Z={z_dist:.2f} mm."
        )

    if adhesion == "raft":
        notes.append(f"{adhesion_lbl}.")
    elif adhesion == "brim":
        notes.append(f"{adhesion_lbl}.")
    else:
        notes.append(f"{adhesion_lbl}.")
    if pt_reason:
        notes.append(pt_reason)

    if printer.profile_id == "creator5_pro" and req.extruders_config:
        slot_mats = [s.material for s in req.extruders_config]
        slot_flows = [
            float(s.max_volumetric_speed)
            if s.max_volumetric_speed is not None
            else get_slot_volumetric_limit(req.printer_id, s.material, high_speed=bool(s.high_speed))
            for s in req.extruders_config
        ]
        distinct_body = sorted({m.upper() for m in slot_mats if m != "soporte"})
        if len(distinct_body) > 1:
            sc = compute_heterogeneous_speed_cap(slot_flows, slot_mats, nozzle_diameter=req.nozzle_diameter)
            notes.append(
                f"Multi-material ({'+'.join(distinct_body)}): cama negociada {base_bed}°C y velocidad tope {sc['max_linear_speed']} mm/s ({sc['min_volumetric_flow']} mm³/s)."
            )
            if "PLA" in distinct_body and ("PETG" in distinct_body or "ABS" in distinct_body):
                notes.append("Alerta: PLA y PETG/ABS tienen baja adhesión estructural entre sí.")
        else:
            notes.append(f"Temperaturas automáticas: 1.ª capa {nozzle_init}°C → impresión {nozzle_norm}°C.")
    else:
        notes.append(f"Temperaturas automáticas: 1.ª capa {nozzle_init}°C → impresión {nozzle_norm}°C.")

    return AIRecommendResponse(
        supports=needs_supports,
        support_type=support_type,
        support_on_build_plate_only=on_plate_only,
        support_z_distance=z_dist,
        support_xy_distance=xy_dist,
        adhesion_type=adhesion,
        brim_width_mm=brim_w,
        adhesion_label=adhesion_lbl,
        prime_tower_enabled=pt_enabled,
        prime_tower_mode=pt_mode,  # type: ignore[arg-type]
        prime_tower_reason=pt_reason,
        nozzle_temp_initial_layer=nozzle_init,
        nozzle_temp=nozzle_norm,
        bed_temp=base_bed,
        quality_preset=preset,
        reasoning=" ".join(notes),
        provider="HEURISTICA_LOCAL",
        suggest_reorient=suggest_reorient,
    )


def _build_prompt(req: AIRecommendRequest, fallback: AIRecommendResponse) -> str:
    printer = get_printer_config(req.printer_id)
    eff_mat = "pla" if req.lithophane_mode else req.material
    learnings_ctx: dict[str, Any] | None = None
    try:
        from app.core.print_telemetry_recorder import get_machine_material_learnings

        learnings = get_machine_material_learnings(req.printer_id, eff_mat, limit=3)
        if learnings.runs_count > 0:
            learnings_ctx = {
                "runs_count": learnings.runs_count,
                "avg_real_nozzle_c": learnings.avg_nozzle_temp,
                "avg_real_bed_c": learnings.avg_bed_temp,
                "avg_real_speed_mms": learnings.avg_speed_mms,
                "avg_mcu_max_c": learnings.avg_mcu_max,
                "accumulated_improvements": learnings.accumulated_improvements,
            }
    except Exception:
        learnings_ctx = None

    slots_summary = [
        {
            "extruder": f"T{s.extruder_index}",
            "material": s.material,
            "high_speed": s.high_speed,
            "spool_min_c": s.spool_min,
            "spool_max_c": s.spool_max,
            "nozzle_temp_initial_layer": s.nozzle_temp_initial_layer,
            "nozzle_temp": s.nozzle_temp,
            "max_volumetric_speed_mm3_s": (
                s.max_volumetric_speed
                if s.max_volumetric_speed is not None
                else get_slot_volumetric_limit(req.printer_id, s.material, high_speed=s.high_speed)
            ),
            "usage_pct": req.extruder_triangle_percentages.get(f"T{s.extruder_index}"),
        }
        for s in req.extruders_config
    ]
    payload = {
        "printer": {
            "id": printer.printer_id,
            "name": printer.display_name,
            "vendor": printer.vendor,
            "model_name": printer.model_name,
            "bed_shape": printer.bed_shape,
            "gcode_flavor": printer.gcode_flavor,
            "kinematics": printer.kinematics,
            "estimated_q_max": printer.max_volumetric_flow_mm3_s,
            "max_volumetric_flow_mm3_s": printer.max_volumetric_flow_mm3_s,
            "is_multicolor": printer.is_multicolor,
            "tool_count": printer.extruder_slots,
            "has_heated_chamber": printer.has_heated_chamber,
            "is_high_speed": printer.is_high_speed,
            "nozzle_diameter": req.nozzle_diameter,
        },
        "material": "pla" if req.lithophane_mode else req.material,
        "nozzle_diameter_mm": req.nozzle_diameter,
        "high_speed_filament": req.high_speed_filament,
        "lithophane_mode": req.lithophane_mode,
        "multimaterial_parts_count": req.multimaterial_parts_count,
        "detected_extruder_count": req.detected_extruder_count,
        "is_multicolor": req.is_multicolor,
        "extruder_colors": req.extruder_colors,
        "extruder_triangle_percentages": req.extruder_triangle_percentages,
        "extruders_t0_t3": slots_summary,
        "past_real_learnings": learnings_ctx,
        "bed_surface": "PEI texturizado",
        "mesh_metrics": {
            "dimensions_mm": req.dimensions_mm.model_dump(),
            "overhang_ratio": req.overhang_ratio,
            "base_contact_area_mm2": req.base_contact_area_mm2,
            "is_watertight": req.is_watertight,
        },
    }
    return (
        "Eres un ingeniero experto en impresión 3D FDM. REGLA ESTRICTA DE PRIORIDAD:\n"
        "1) 'CERO SOPORTES PRIMERO': Evalúa primero si rotando la pieza o aprovechando puentes (overhang_ratio <= 0.025) "
        "se pueden eliminar los soportes por completo (supports=false). Si overhang_ratio > 0.025 pero rotar ayudaría, indica suggest_reorient=true.\n"
        "2) Si la geometría exige soportes obligatoriamente, activa el desprendimiento más limpio según material: "
        "PETG support_z_distance=0.30 / support_xy_distance=0.60, PLA=0.20/0.50, ABS=0.24/0.55, TPU=0.28/0.60.\n"
        "3) Adherencia en cama PEI texturizada: usa 'none' si base_contact_area_mm2 >= 600 en PLA/PETG; usa 'brim' (brim_width_mm entre 4 y 10 mm) si la base es mediana/estrecha o ABS; usa 'raft' solo si es apoyo puntual (<80 mm² y Z>80mm).\n"
        "4) En Creator 5 Pro (4 cabezales independientes T0-T3): revisa tanto detected_extruder_count/is_multicolor (un .3mf pintado por triángulo puede tener 1 objeto con 4 colores) como multimaterial_parts_count. Si es monocromo (detected_extruder_count<=1 y !is_multicolor), pon prime_tower_enabled=false y prime_tower_mode='off'; si hay >=3 colores o alto contraste (ej. Blanco+Negro/Rojo/Naranja), usa prime_tower_enabled=true y prime_tower_mode='ultra_save' (sin purga en relleno para mantener colores limpios).\n"
        "4b) REGLAS EMPÍRICAS POR TAMAÑO: En miniaturas multicolor (<=65 mm) en PETG, limita boquilla a <=232°C (236°C 1.ª capa), usa support_on_build_plate_only=true y support_z_distance=0.28 mm (0.24 mm en PLA). En piezas funcionales pequeñas y esbeltas (<=60 mm) en PLA/PLA+, limita boquilla a 208-213°C, acostadas planas, support_on_build_plate_only=true y support_z_distance>=0.24 mm.\n"
        + (
            "5) APRENDIZAJE REAL DE CORRIDAS PREVIAS DISPONIBLE: si past_real_learnings no es null, ajusta temperaturas/velocidad/soporte considerando lo que funcionó y las mejoras acumuladas en impresiones físicas anteriores de esta misma máquina y material.\n"
            if learnings_ctx
            else ""
        )
        + (
            "6) MODO LITOFANÍA ACTIVO: NUNCA actives soportes sobre la cara de imagen (supports=false siempre), exige brim exterior de 8 a 10 mm ('brim', brim_width_mm=8) y verifica que la pieza esté vertical (y paralela al eje Y si printer.id=='ender3_s1_pro').\n"
            if req.lithophane_mode
            else ""
        )
        + "Responde ÚNICAMENTE con JSON válido con estas claves exactas: "
        "supports (bool), support_type ('tree(auto)'|'normal(auto)'), support_on_build_plate_only (bool), "
        "support_z_distance (float), support_xy_distance (float), adhesion_type ('none'|'brim'|'raft'), brim_width_mm (float 4-10), "
        "prime_tower_enabled (bool), prime_tower_mode ('off'|'ultra_save'), prime_tower_reason (string max 100 chars), "
        "nozzle_temp_initial_layer (int), nozzle_temp (int), bed_temp (int), quality_preset ('estandar'|'mecanico_resistente'|'alta_velocidad'|'rapidez_extrema'), "
        "suggest_reorient (bool), recommended_rot_x (float|null), recommended_rot_y (float|null), recommended_rot_z (float|null), "
        "reasoning (string conciso en español, max 240 chars).\n"
        f"Contexto: {json.dumps(payload, ensure_ascii=False)}\n"
        f"Referencia base: {json.dumps(fallback.model_dump(exclude={'provider', 'reasoning'}), ensure_ascii=False)}"
    )


def _merge_llm_response(
    raw_json: dict[str, Any],
    fallback: AIRecommendResponse,
    provider: str,
    lithophane_mode: bool = False,
) -> AIRecommendResponse:
    valid_presets = {"estandar", "mecanico_resistente", "alta_velocidad", "rapidez_extrema"}
    valid_sup_types = {"tree(auto)", "normal(auto)"}
    valid_adhesion = {"none", "brim", "raft"}

    sup_type = raw_json.get("support_type", fallback.support_type)
    if sup_type not in valid_sup_types:
        sup_type = fallback.support_type

    adhesion = raw_json.get("adhesion_type", fallback.adhesion_type)
    if adhesion not in valid_adhesion:
        adhesion = fallback.adhesion_type

    preset = raw_json.get("quality_preset", fallback.quality_preset)
    if preset not in valid_presets:
        preset = fallback.quality_preset

    z_dist = float(raw_json.get("support_z_distance", fallback.support_z_distance))
    z_dist = round(max(0.12, min(0.45, z_dist)), 2)
    xy_dist = float(raw_json.get("support_xy_distance", fallback.support_xy_distance))
    xy_dist = round(max(0.25, min(1.50, xy_dist)), 2)

    init_t = int(raw_json.get("nozzle_temp_initial_layer", fallback.nozzle_temp_initial_layer))
    norm_t = int(raw_json.get("nozzle_temp", fallback.nozzle_temp))
    bed_t = int(raw_json.get("bed_temp", fallback.bed_temp))

    def _opt_float(key: str) -> float | None:
        v = raw_json.get(key)
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    try:
        brim_w = round(max(4.0, min(10.0, float(raw_json.get("brim_width_mm", fallback.brim_width_mm)))), 1)
    except (TypeError, ValueError):
        brim_w = fallback.brim_width_mm

    if adhesion == "raft":
        adhesion_lbl = fallback.adhesion_label if fallback.adhesion_type == "raft" else "Balsa Minimalista 2 capas"
    elif adhesion == "brim":
        adhesion_lbl = f"Brim Exterior {int(round(brim_w))} mm · Gap 0.12 mm"
    else:
        adhesion_lbl = fallback.adhesion_label if fallback.adhesion_type == "none" else "Sin Balsa · Base estable"

    eff_supports = False if lithophane_mode else bool(raw_json.get("supports", fallback.supports))
    if lithophane_mode:
        adhesion = "brim"
        brim_w = round(max(8.0, min(10.0, brim_w)), 1)
        adhesion_lbl = f"Brim Exterior {int(round(brim_w))} mm · Gap 0.12 mm (Litofanía)"

    if fallback.prime_tower_enabled:
        pt_enabled = True
        pt_mode = "ultra_save"
        pt_reason = fallback.prime_tower_reason
    else:
        pt_enabled = bool(raw_json.get("prime_tower_enabled", fallback.prime_tower_enabled))
        pt_mode_raw = raw_json.get("prime_tower_mode", fallback.prime_tower_mode)
        pt_mode = pt_mode_raw if pt_mode_raw in ("off", "ultra_save") else ("ultra_save" if pt_enabled else "off")
        pt_reason = str(raw_json.get("prime_tower_reason") or fallback.prime_tower_reason)[:120]

    return AIRecommendResponse(
        supports=eff_supports,
        support_type=sup_type,
        support_on_build_plate_only=bool(
            raw_json.get("support_on_build_plate_only", fallback.support_on_build_plate_only)
        ),
        support_z_distance=z_dist,
        support_xy_distance=xy_dist,
        adhesion_type=adhesion,
        brim_width_mm=brim_w,
        adhesion_label=adhesion_lbl,
        prime_tower_enabled=pt_enabled,
        prime_tower_mode=pt_mode,  # type: ignore[arg-type]
        prime_tower_reason=pt_reason,
        nozzle_temp_initial_layer=max(170, min(310, init_t)),
        nozzle_temp=max(170, min(310, norm_t)),
        bed_temp=max(0, min(120, bed_t)),
        quality_preset=preset,
        reasoning=str(raw_json.get("reasoning") or fallback.reasoning)[:260],
        provider=provider,  # type: ignore[arg-type]
        suggest_reorient=bool(raw_json.get("suggest_reorient", fallback.suggest_reorient)),
        recommended_rot_x=_opt_float("recommended_rot_x"),
        recommended_rot_y=_opt_float("recommended_rot_y"),
        recommended_rot_z=_opt_float("recommended_rot_z"),
    )


def _call_gemini(prompt: str, api_key: str, *, timeout: float = 12.0) -> dict[str, Any]:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


def _call_deepseek(prompt: str, api_key: str, *, timeout: float = 20.0) -> dict[str, Any]:
    url = "https://api.deepseek.com/chat/completions"
    body = json.dumps(
        {
            "model": "deepseek-chat",
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["choices"][0]["message"]["content"]
    return json.loads(text)


def generate_ai_recommendation(req: AIRecommendRequest) -> AIRecommendResponse:
    """Consulta Gemini o DeepSeek si hay API key en entorno; si no, usa el motor heurístico."""
    fallback = _heuristic_recommend(req)
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()

    if gemini_key:
        try:
            raw = _call_gemini(_build_prompt(req, fallback), gemini_key)
            return _merge_llm_response(raw, fallback, "GEMINI_API", lithophane_mode=req.lithophane_mode)
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            pass

    if deepseek_key:
        try:
            raw = _call_deepseek(_build_prompt(req, fallback), deepseek_key)
            return _merge_llm_response(raw, fallback, "DEEPSEEK_API", lithophane_mode=req.lithophane_mode)
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            pass

    return fallback


def generate_ai_support_decision(
    printer_id: str,
    material: str,
    nozzle_diameter: float,
    high_speed_filament: bool,
    mesh_id: str,
    best_euler: tuple[float, float, float],
    effective_scale: float,
    metrics: dict[str, Any],
    analysis: MeshAnalysisResponse,
    current_support_config: dict[str, Any] | None = None,
    current_slice_metrics: dict[str, Any] | None = None,
    lithophane_mode: bool = False,
) -> AISupportOrientResponse:
    """Evalúa con DeepSeek API si la pieza orientada requiere soportes o basta con puentes."""
    printer = get_printer_config(printer_id)
    bridge_speed = 25 if printer.profile_id == "ender3_s1_pro" else 35
    z_dist_default = float(DEFAULT_SUPPORT_Z_BY_MATERIAL.get(material, 0.20))
    xy_dist_default = compute_default_support_xy(material, nozzle_diameter)

    overhang_pct = round(analysis.overhang_ratio * 100.0, 2)
    detail_prot = float(metrics.get("detail_protected_pct", 100.0))
    apply_rotation = bool(metrics.get("apply_rotation", True))
    est_time_min = float(metrics.get("estimated_time_min", 0.0))
    est_sup_g = float(metrics.get("estimated_support_grams", 0.0))
    current_cand = metrics.get("current_candidate") or {}
    top_cands = metrics.get("top_candidates") or []

    # Tabla comparativa: Candidato #0 (actual) + Top 3 candidatos
    comparison_table: list[dict[str, Any]] = []
    seen_cmp: set[tuple[float, float, float]] = set()
    for idx_c, cand in enumerate(([current_cand] if current_cand else []) + list(top_cands)):
        if not isinstance(cand, dict):
            continue
        key = (
            float(cand.get("rot_x", 0.0)),
            float(cand.get("rot_y", 0.0)),
            float(cand.get("rot_z", 0.0)),
        )
        if key in seen_cmp:
            continue
        seen_cmp.add(key)
        comparison_table.append(
            {
                "label": "ACTUAL_USUARIO" if cand.get("is_current") else f"CANDIDATO_{idx_c}",
                "rot_x": key[0],
                "rot_y": key[1],
                "rot_z": key[2],
                "height_z_mm": cand.get("height_z_mm"),
                "base_contact_area_mm2": cand.get("base_contact_area_mm2"),
                "overhang_pct": round(float(cand.get("overhang_ratio", 0.0)) * 100.0, 1),
                "estimated_support_grams": cand.get("estimated_support_grams"),
                "estimated_time_min": cand.get("estimated_time_min"),
                "estimated_time_score": cand.get("estimated_time_score"),
                "fits": cand.get("fits", True),
            }
        )

    heuristic_needs = False if lithophane_mode else not (
        analysis.overhang_ratio <= 0.032 and float(metrics.get("steep_overhang_ratio", 0.0)) <= 0.025
    )
    heuristic_sup_type = "tree(auto)" if analysis.overhang_ratio <= 0.28 else "normal(auto)"
    heuristic_plate_only = analysis.overhang_ratio < 0.12
    heuristic_adhesion, heuristic_brim_w, heuristic_adhesion_lbl = _compute_adhesion_recommendation(
        "pla" if lithophane_mode else material,
        analysis.dimensions_mm.z,
        analysis.base_contact_area_mm2,
    )
    if lithophane_mode:
        heuristic_adhesion = "brim"
        heuristic_brim_w = round(max(8.0, min(10.0, heuristic_brim_w)), 1)
        heuristic_adhesion_lbl = f"Brim Exterior {int(round(heuristic_brim_w))} mm · Gap 0.12 mm (Litofanía)"

    heuristic_zone = (
        "Cara vertical de litofanía protegida sin soportes; brim 8 mm en base"
        if lithophane_mode
        else (
            "Puentes horizontales cortos autosoportados"
            if not heuristic_needs
            else f"Voladizos >48° ({overhang_pct:.1f}% del área; base {analysis.base_contact_area_mm2:.0f} mm²)"
        )
    )

    context = {
        "printer": {
            "id": printer.printer_id,
            "name": printer.display_name,
            "bridge_speed_mm_s": bridge_speed,
            "bridge_flow": 0.92,
            "thick_bridges": 1,
            "overhang_fan_speed": 100,
        },
        "material": "pla" if lithophane_mode else material,
        "nozzle_diameter_mm": nozzle_diameter,
        "high_speed_filament": high_speed_filament,
        "lithophane_mode": lithophane_mode,
        "apply_rotation_recommended": apply_rotation,
        "current_support_config": current_support_config or {},
        "current_slice_baseline": current_slice_metrics or {},
        "candidates_comparison": comparison_table,
        "selected_pose": {
            "rot_x": best_euler[0],
            "rot_y": best_euler[1],
            "rot_z": best_euler[2],
            "scale_percent": effective_scale,
            "dimensions_mm": analysis.dimensions_mm.model_dump(),
            "base_contact_area_mm2": analysis.base_contact_area_mm2,
            "overhang_ratio": analysis.overhang_ratio,
            "estimated_time_min": est_time_min,
            "estimated_support_grams": est_sup_g,
            "detail_protected_pct": detail_prot,
            "is_multimaterial": metrics.get("is_multimaterial", False),
        },
    }

    prompt = (
        "Eres el ingeniero jefe de impresión 3D FDM en Nikk Slider (Flash Studio / OrcaSlicer).\n"
        "Compara la orientación ACTUAL_USUARIO frente a los mejores candidatos físicos (altura Z, estabilidad de base y volumen de soporte).\n"
        f"Puentes optimizados activos: velocidad de puente {bridge_speed} mm/s, flujo 0.92, ventilación al 100%.\n"
        "REGLAS ESTRICTAS DE DECISIÓN:\n"
        "1) NUNCA empeores el tiempo ni dispares la altura Z respecto a ACTUAL_USUARIO cuando ACTUAL_USUARIO ya cabe en cama.\n"
        "2) Si `apply_rotation_recommended` es false, mantén `keep_current_orientation=true`.\n"
        "3) Si los voladizos son <= 3.2%, decide supports_required=false; si superan el 3.2%, decide supports_required=true ('tree(auto)' para orgánicas o 'normal(auto)' para rectas).\n"
        f"4) Usa support_z_distance={z_dist_default:.2f} mm y support_xy_distance={xy_dist_default:.2f} mm para {material.upper()}, más adhesion_type ('none'|'brim'|'raft').\n"
        + (
            "5) MODO LITOFANÍA OBLIGATORIO: la pieza es una litofanía. NUNCA actives soportes sobre la cara de imagen (supports_required=false siempre). Verifica que esté en postura vertical (y en ender3_s1_pro paralela al eje Y para evitar balanceo de cama) y mantén adhesion_type='brim' de 8–10 mm.\n"
            if lithophane_mode
            else ""
        )
        + "REGLAS DE REDACCIÓN EN ESPAÑOL HUMANO Y CLARO:\n"
        "- PROHIBIDO mencionar cadenas técnicas o internas como 'Candidato 1', '0.2588>0.032', 'tree(auto)', porcentajes heurísticos inventados o comparativas en minutos estimados ('16.1 min vs 20.5 min').\n"
        "- En `critical_zone_description`: describe brevemente en español qué zonas requieren atención (máx 110 chars).\n"
        "- En `reasoning`: explica en 2 líneas claras qué se ajustó (rotación, tipo de soporte en árbol/normal, separación Z/XY, brim) y por qué protege o agiliza esta pieza.\n"
        "- En `estimated_savings_summary`: resumen humano sin inventar tiempos del slicer (máx 120 chars).\n"
        "Responde ÚNICAMENTE JSON válido con estas claves exactas: "
        "keep_current_orientation (bool), supports_required (bool), support_type ('tree(auto)'|'normal(auto)'), "
        "support_on_build_plate_only (bool), support_z_distance (float), support_xy_distance (float), adhesion_type ('none'|'brim'|'raft'), "
        "estimated_savings_summary (string), critical_zone_description (string), reasoning (string).\n"
        f"Contexto geométrico: {json.dumps(context, ensure_ascii=False)}"
    )

    provider = "HEURISTICA_LOCAL"
    raw_json: dict[str, Any] | None = None
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if deepseek_key:
        try:
            raw_json = _call_deepseek(prompt, deepseek_key)
            provider = "DEEPSEEK_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None
    elif gemini_key:
        try:
            raw_json = _call_gemini(prompt, gemini_key)
            provider = "GEMINI_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None

    if raw_json is not None:
        sup_req = bool(raw_json.get("supports_required", heuristic_needs))
        sup_type = raw_json.get("support_type", heuristic_sup_type)
        if sup_type not in ("tree(auto)", "normal(auto)"):
            sup_type = heuristic_sup_type
        plate_only = bool(raw_json.get("support_on_build_plate_only", heuristic_plate_only))
        try:
            z_d = round(max(0.12, min(0.45, float(raw_json.get("support_z_distance", z_dist_default)))), 2)
        except (TypeError, ValueError):
            z_d = z_dist_default
        try:
            xy_d = round(max(0.25, min(1.50, float(raw_json.get("support_xy_distance", xy_dist_default)))), 2)
        except (TypeError, ValueError):
            xy_d = xy_dist_default
        adh = raw_json.get("adhesion_type", heuristic_adhesion)
        if adh not in ("none", "brim", "raft"):
            adh = heuristic_adhesion
        crit_zone = str(raw_json.get("critical_zone_description") or heuristic_zone).strip()
        reasoning = str(raw_json.get("reasoning") or heuristic_zone).strip()
        savings_summary = str(raw_json.get("estimated_savings_summary") or "").strip()
    else:
        sup_req = heuristic_needs
        sup_type = heuristic_sup_type
        plate_only = heuristic_plate_only
        z_d = z_dist_default
        xy_d = xy_dist_default
        adh = heuristic_adhesion
        crit_zone = heuristic_zone
        savings_summary = ""
        reasoning = (
            f"Ángulo óptimo ({best_euler[0]}°, {best_euler[1]}°, {best_euler[2]}°) con "
            f"{overhang_pct:.1f}% de voladizos; detalles protegidos al {detail_prot:.0f}%."
        )

    if not savings_summary:
        if apply_rotation:
            savings_summary = "Nueva orientación y soportes listos para validar con el laminador real."
        else:
            savings_summary = "Se conserva la orientación actual de menor altura y mayor estabilidad."

    if lithophane_mode:
        sup_req = False
        adh = "brim"
        badge_status = "SIN_SOPORTES"
        badge_label = "MODO LITOFANÍA · SIN SOPORTES + BRIM 8 MM"
    elif not apply_rotation:
        badge_status = "SIN_SOPORTES" if not sup_req else "SOPORTES_OBLIGATORIOS"
        badge_label = "Orientación Actual Confirmada"
    elif not sup_req:
        badge_status = "SIN_SOPORTES"
        badge_label = "SIN SOPORTES (Puentes + Ángulo Óptimo)"
    else:
        badge_status = "SOPORTES_OBLIGATORIOS"
        badge_label = "SOPORTES OBLIGATORIOS ACTIVADOS"

    return AISupportOrientResponse(
        mesh_id=mesh_id,
        rot_x=best_euler[0],
        rot_y=best_euler[1],
        rot_z=best_euler[2],
        scale_percent=effective_scale,
        apply_rotation=apply_rotation,
        estimated_time_min=est_time_min,
        estimated_support_grams=est_sup_g,
        estimated_savings_summary=savings_summary,
        supports_required=sup_req,
        badge_status=badge_status,
        badge_label=badge_label,
        support_type=sup_type,  # type: ignore[arg-type]
        support_on_build_plate_only=plate_only,
        support_z_distance=z_d,
        support_xy_distance=xy_d,
        adhesion_type=adh,  # type: ignore[arg-type]
        brim_width_mm=heuristic_brim_w,
        adhesion_label=heuristic_adhesion_lbl,
        critical_zone_description=crit_zone,
        reasoning=reasoning,
        provider=provider,  # type: ignore[arg-type]
        analysis=analysis,
    )


def diagnose_live_telemetry(status: PrinterLiveStatus) -> AITelemetryDiagnosisResponse:
    """Analiza telemetría en tiempo real con DeepSeek API (y fallback heurístico)."""
    telemetry_ctx = {
        "printer_id": status.printer_id,
        "display_name": status.display_name,
        "protocol": status.protocol,
        "state": status.state,
        "nozzle_temp": status.nozzle_temp,
        "nozzle_target": status.nozzle_target,
        "bed_temp": status.bed_temp,
        "bed_target": status.bed_target,
        "progress_percent": status.progress_percent,
        "current_file": status.current_file,
        "current_layer": status.current_layer,
        "total_layers": status.total_layers,
        "print_speed_mms": status.print_speed_mms,
        "speed_factor_percent": status.speed_factor_percent,
        "flow_factor_percent": status.flow_factor_percent,
        "fan_speed_percent": status.fan_speed_percent,
        "mcu_temp": status.mcu_temp,
        "host_temp": status.host_temp,
        "chamber_temp": status.chamber_temp,
        "chamber_target": status.chamber_target,
        "chamber_mode": status.chamber_mode,
        "filament_used_g": status.filament_used_g,
        "elapsed_seconds": status.elapsed_seconds,
        "eta_seconds": status.eta_seconds,
    }

    # Diagnóstico heurístico base
    recs: list[str] = []
    badge: str = "OPTIMO"
    if not status.online:
        badge = "CRITICO"
        summary = f"{status.display_name} está fuera de línea ({status.message})."
        recs = [
            "Verifica alimentación eléctrica y conectividad Wi-Fi/LAN de la máquina.",
            "Ejecuta 'Auto-Descubrir en Red' en Configuración si cambió la IP DHCP.",
        ]
    else:
        noz_diff = (
            abs((status.nozzle_temp or 0.0) - (status.nozzle_target or 0.0))
            if status.nozzle_target and status.nozzle_target > 0
            else 0.0
        )
        bed_diff = (
            abs((status.bed_temp or 0.0) - (status.bed_target or 0.0))
            if status.bed_target and status.bed_target > 0
            else 0.0
        )
        noz_over = (
            (status.nozzle_temp or 0.0) - (status.nozzle_target or 0.0)
            if status.nozzle_target and status.nozzle_target > 0
            else 0.0
        )
        bed_over = (
            (status.bed_temp or 0.0) - (status.bed_target or 0.0)
            if status.bed_target and status.bed_target > 0
            else 0.0
        )
        is_ff_wipe = (
            status.protocol == "flashforge_lan"
            and status.nozzle_target is not None
            and abs(float(status.nozzle_target) - 170.0) <= 1.0
        )
        if status.mcu_temp is not None and status.mcu_temp >= 65.0:
            badge = "ATENCION"
            recs.append(
                f"MCU a {status.mcu_temp}°C elevado; revisa ventilación de electrónica."
            )
        if is_ff_wipe:
            recs.append(
                "Boquilla en 170°C: fase normal de limpieza/sondeo previo en FlashForge Creator 5 Pro."
            )
        elif noz_over >= 4.0 or bed_over >= 3.0:
            badge = "ATENCION"
            recs.append(
                f"Overshoot térmico detectado (boquilla +{noz_over:.1f}°C, cama +{bed_over:.1f}°C): se recomienda ejecutar calibración PID."
            )
        elif noz_diff > 6.0 or bed_diff > 6.0:
            badge = "ATENCION"
            recs.append(
                f"Desviación térmica detectada (boquilla Δ{noz_diff:.1f}°C, cama Δ{bed_diff:.1f}°C); vigila estabilidad PID."
            )
        if status.chamber_temp is not None:
            is_pla_tpu = (
                status.chamber_mode == "extraction"
                or (status.chamber_target is not None and status.chamber_target <= 35)
                or (status.nozzle_target is not None and 0 < status.nozzle_target <= 225)
            )
            is_abs_asa = (
                status.chamber_mode == "preheat_closed"
                or (status.chamber_target is not None and status.chamber_target >= 48)
                or (status.bed_target is not None and status.bed_target >= 95)
            )
            if is_pla_tpu and status.chamber_temp > 36.0:
                badge = "CRITICO" if status.chamber_temp >= 40.0 else "ATENCION"
                recs.append(
                    f"Cabina a {status.chamber_temp:.1f}°C (>36°C con PLA/TPU): riesgo de atasco por heat creep; activa extracción o abre puerta superior."
                )
            elif is_abs_asa and status.state == "printing" and status.chamber_temp < 42.0:
                badge = "ATENCION"
                recs.append(
                    f"Cabina a {status.chamber_temp:.1f}°C (<42°C con ABS/ASA): riesgo de warping/delaminación; mantén cámara cerrada."
                )
        if status.state == "printing":
            if status.current_layer is not None and status.current_layer <= 2 and status.fan_speed_percent > 30:
                badge = "ATENCION"
                recs.append(
                    "Capa inicial con ventilador >30%: reduce ventilación de capa al 0–20% para mejorar adherencia."
                )
            elif status.fan_speed_percent == 0 and (status.current_layer or 0) > 3 and (status.nozzle_target or 0) <= 225:
                recs.append(
                    "Si imprimes PLA pasado la capa 3 con ventilador en 0%, sube ventilación al 70–100% para evitar stringing."
                )
            if status.speed_factor_percent > 115:
                recs.append(
                    f"Velocidad al {status.speed_factor_percent:.0f}%: verifica flujo ({status.flow_factor_percent:.0f}%) y aumenta +5°C si notas subextrusión."
                )
            if not recs:
                recs = [
                    "Estabilidad térmica de boquilla y cama dentro de rango objetivo.",
                    "Flujo al 100% y velocidad acordes a la cinemática de la impresora.",
                ]
            summary = (
                f"{status.display_name} imprimiendo '{status.current_file or 'trabajo activo'}' "
                f"({status.progress_percent:.1f}%)"
                + (f", capa {status.current_layer}/{status.total_layers}." if status.total_layers else ".")
            )
        else:
            if not recs:
                recs = [
                    f"Máquina en reposo ({status.state}) lista para recibir trabajo desde el Wizard o Memoria.",
                    "Luz, sensores de temperatura y comunicación de red operando con normalidad.",
                ]
            summary = (
                f"{status.display_name} en línea en estado '{status.state}' "
                f"(boquilla {status.nozzle_temp or 0}°C, cama {status.bed_temp or 0}°C)."
            )

    prompt = (
        "Eres el ingeniero jefe de diagnóstico en vivo para una granja de impresión 3D FDM.\n"
        "Analiza esta telemetría real en vivo y responde ÚNICAMENTE JSON válido con las claves exactas:\n"
        "status_badge ('OPTIMO' | 'ATENCION' | 'CRITICO'), "
        "summary (string español claro max 160 chars), "
        "recommendations (array de 2 a 3 strings en español concisos con ajustes accionables: velocidad, flujo, ventilador o temperaturas).\n"
        f"Telemetría actual: {json.dumps(telemetry_ctx, ensure_ascii=False)}"
    )

    provider = "HEURISTICA_LOCAL"
    raw_json: dict[str, Any] | None = None
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if deepseek_key:
        try:
            raw_json = _call_deepseek(prompt, deepseek_key)
            provider = "DEEPSEEK_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None
    elif gemini_key:
        try:
            raw_json = _call_gemini(prompt, gemini_key)
            provider = "GEMINI_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None

    if raw_json is not None:
        raw_badge = str(raw_json.get("status_badge") or badge).upper()
        if raw_badge in ("OPTIMO", "ATENCION", "CRITICO"):
            badge = raw_badge
        if raw_json.get("summary"):
            summary = str(raw_json["summary"])[:200]
        raw_recs = raw_json.get("recommendations")
        if isinstance(raw_recs, list) and raw_recs:
            recs = [str(r)[:180] for r in raw_recs[:3] if str(r).strip()]

    return AITelemetryDiagnosisResponse(
        printer_id=status.printer_id,
        status_badge=badge,  # type: ignore[arg-type]
        summary=summary,
        recommendations=recs,
        provider=provider,  # type: ignore[arg-type]
    )


def _detect_material_from_session(filename: str, stats: TelemetrySessionSummary) -> str:
    upper = (filename or "").upper()
    for token in ("PETG", "TPU", "ABS", "ASA", "PLA"):
        if token in upper:
            return token
    avg_noz = stats.overall.nozzle_avg or 0.0
    avg_bed = stats.overall.bed_avg or 0.0
    if avg_noz >= 252 or avg_bed >= 90:
        return "ABS"
    if avg_noz >= 232 or avg_bed >= 70:
        return "PETG"
    if 0 < avg_noz <= 230:
        return "PLA"
    return "PLA"


def generate_post_print_compendium(
    session_data: dict[str, Any],
    is_partial: bool = False,
) -> PostPrintCompendium:
    """Genera un Compendio Final (o parcial acumulado) de mejoras con DeepSeek API."""
    printer_id = str(session_data.get("printer_id") or "")
    display_name = str(session_data.get("display_name") or printer_id)
    filename = str(session_data.get("filename") or "trabajo_impresion.gcode")
    session_id = str(session_data.get("session_id") or "")
    raw_stats = session_data.get("live_stats") or session_data.get("stats") or {}
    stats = TelemetrySessionSummary.model_validate(raw_stats)
    detected_material = _detect_material_from_session(filename, stats)

    # Heurística base determinística por si falla red o API key
    anomalies = list(stats.anomalies)
    overall = stats.overall
    rating: str = "EXCELENTE"
    improvements: list[str] = []

    raw_samples = session_data.get("samples") or []
    chamber_vals = [
        float(s["chamber_temp"])
        for s in raw_samples
        if isinstance(s, dict) and s.get("chamber_temp") is not None
    ]
    chamber_avg = round(sum(chamber_vals) / len(chamber_vals), 1) if chamber_vals else None
    chamber_max = round(max(chamber_vals), 1) if chamber_vals else None
    chamber_target = (
        30
        if detected_material in ("PLA", "TPU")
        else 50
        if detected_material in ("ABS", "ASA")
        else 40
    )

    if anomalies or (overall.mcu_max is not None and overall.mcu_max >= 65.0):
        rating = "REQUIERE_AJUSTE" if len(anomalies) >= 2 else "BUENA_CON_MEJORAS"
    elif (
        (overall.nozzle_max is not None and overall.nozzle_min is not None and (overall.nozzle_max - overall.nozzle_min) >= 6.0)
        or (stats.phase_initial_0_5.fan_avg is not None and stats.phase_initial_0_5.fan_avg > 35.0)
        or (detected_material in ("PLA", "TPU") and chamber_max is not None and chamber_max > 36.0)
        or (detected_material in ("ABS", "ASA") and chamber_avg is not None and chamber_avg < 42.0)
    ):
        rating = "BUENA_CON_MEJORAS"

    if detected_material in ("PLA", "TPU") and chamber_max is not None and chamber_max > 36.0:
        improvements.append(
            f"Cabina alcanzó {chamber_max:.1f}°C (>36°C con {detected_material}): riesgo de atasco por heat creep; aumenta extracción (M106 P2) o imprime con puerta entreabierta."
        )
    elif detected_material in ("ABS", "ASA") and chamber_avg is not None and chamber_avg < 42.0:
        improvements.append(
            f"Cabina promedió {chamber_avg:.1f}°C (<42°C con {detected_material}, obj {chamber_target}°C): prolonga precalentamiento con cama cerrada para evitar warping."
        )

    if overall.nozzle_avg is not None and overall.nozzle_min is not None and overall.nozzle_max is not None:
        spread = overall.nozzle_max - overall.nozzle_min
        # Ignorar enfriamientos (<200°C) asociados a cambios de herramienta/filamento (T0-T3)
        if spread >= 6.0 and overall.nozzle_min >= 200.0:
            improvements.append(
                f"Estabiliza PID o sube +4°C la boquilla en cuerpo medio (osciló entre {overall.nozzle_min:.1f}°C y {overall.nozzle_max:.1f}°C)."
            )
    if stats.phase_initial_0_5.fan_avg is not None and stats.phase_initial_0_5.fan_avg > 30.0:
        improvements.append(
            f"Reduce ventilación en primeras capas (0–5%) del {stats.phase_initial_0_5.fan_avg:.0f}% actual a 0–25% para reforzar adherencia."
        )
    if overall.mcu_max is not None:
        if overall.mcu_max < 58.0:
            improvements.append(
                f"MCU muy fresca (máx {overall.mcu_max:.1f}°C): margen seguro para elevar velocidad de relleno al 105–110% en el próximo laminado."
            )
        elif overall.mcu_max >= 65.0:
            improvements.append(
                f"MCU alcanzó {overall.mcu_max:.1f}°C: mejora ventilación de electrónica o limita aceleración en tiradas largas."
            )
    if not improvements:
        improvements = [
            f"Mantén el perfil térmico actual para {detected_material} ({overall.nozzle_avg or 210:.0f}°C boquilla / {overall.bed_avg or 60:.0f}°C cama) dada su alta estabilidad.",
            "Conserva el flujo y ventilación observados; puedes probar +5% de velocidad en relleno manteniendo calidad.",
        ]
    if anomalies and len(improvements) < 4:
        improvements.append(f"Revisar eventos detectados durante la corrida: {anomalies[0]}")

    dur_min = max(1, round((stats.real_elapsed_seconds or stats.duration_recorded_seconds or 60) / 60))
    scope_txt = "parcial acumulada" if is_partial else "completa"
    executive_summary = (
        f"Corrida {scope_txt} en {display_name} para '{filename}' ({detected_material}, {stats.samples_count} muestras, ~{dur_min} min): "
        f"boquilla {overall.nozzle_avg or 0:.1f}°C, cama {overall.bed_avg or 0:.1f}°C"
        + (f", MCU máx {overall.mcu_max:.1f}°C." if overall.mcu_max is not None else ".")
    )

    prompt_ctx = {
        "printer_id": printer_id,
        "display_name": display_name,
        "filename": filename,
        "detected_material": detected_material,
        "chamber_target_c": chamber_target,
        "chamber_avg_c": chamber_avg,
        "chamber_max_c": chamber_max,
        "is_partial": is_partial,
        "progress_pct": session_data.get("last_progress_pct", 0.0),
        "session_status": session_data.get("status", "completed"),
        "stats": stats.model_dump(),
    }
    prompt = (
        "Eres el ingeniero jefe de optimización de procesos de una granja de impresión 3D FDM.\n"
        "Analiza la línea de tiempo consolidada por fases (0-5% primera capa, 5-85% cuerpo medio, 85-100% cierre superior) "
        "y responde ÚNICAMENTE con JSON válido con estas claves exactas:\n"
        "rating ('EXCELENTE' | 'BUENA_CON_MEJORAS' | 'REQUIERE_AJUSTE'), "
        "executive_summary (string en español claro max 220 chars resumiendo estabilidad térmica, MCU, velocidad/flujo y duración), "
        "improvements (array de 3 a 4 strings en español concretos y accionables para el próximo laminado de esta pieza citando temperaturas/velocidades/ventilación reales).\n"
        f"Datos de la sesión: {json.dumps(prompt_ctx, ensure_ascii=False)}"
    )

    provider = "HEURISTICA_LOCAL"
    raw_json: dict[str, Any] | None = None
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if deepseek_key:
        try:
            raw_json = _call_deepseek(prompt, deepseek_key)
            provider = "DEEPSEEK_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None
    elif gemini_key:
        try:
            raw_json = _call_gemini(prompt, gemini_key)
            provider = "GEMINI_API"
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError):
            raw_json = None

    if raw_json is not None:
        raw_rating = str(raw_json.get("rating") or rating).upper()
        if raw_rating in ("EXCELENTE", "BUENA_CON_MEJORAS", "REQUIERE_AJUSTE"):
            rating = raw_rating
        if raw_json.get("executive_summary"):
            executive_summary = str(raw_json["executive_summary"])[:260]
        raw_imp = raw_json.get("improvements")
        if isinstance(raw_imp, list) and raw_imp:
            cleaned_imp = [str(item)[:220] for item in raw_imp[:4] if str(item).strip()]
            if cleaned_imp:
                improvements = cleaned_imp

    return PostPrintCompendium(
        compendium_id=uuid.uuid4().hex[:12],
        session_id=session_id,
        printer_id=printer_id,
        display_name=display_name,
        filename=filename,
        detected_material=detected_material,
        rating=rating,  # type: ignore[arg-type]
        executive_summary=executive_summary,
        improvements=improvements,
        provider=provider,  # type: ignore[arg-type]
        generated_at=datetime.now(timezone.utc).isoformat(),
        is_partial=is_partial,
        stats=stats,
    )


def _call_ai_json(prompt: str, *, timeout_sec: float | None = None) -> tuple[dict[str, Any] | None, str]:
    """Llama al proveedor IA activo (DeepSeek o Google Gemini) y devuelve `(json_dict, provider)`."""
    from app.core.platform_detector import get_active_ai_config

    cfg = get_active_ai_config()
    preferred = str(cfg.get("provider") or "deepseek").strip().lower()
    cfg_key = str(cfg.get("api_key") or "").strip()
    deepseek_key = (
        (cfg_key if preferred == "deepseek" and cfg_key else "")
        or os.environ.get("DEEPSEEK_API_KEY", "").strip()
    )
    gemini_key = (
        (cfg_key if preferred == "gemini" and cfg_key else "")
        or os.environ.get("GEMINI_API_KEY", "").strip()
    )

    order = (
        [("gemini", gemini_key), ("deepseek", deepseek_key)]
        if preferred == "gemini"
        else [("deepseek", deepseek_key), ("gemini", gemini_key)]
    )
    for prov, key in order:
        if not key:
            continue
        try:
            if prov == "gemini":
                return _call_gemini(prompt, key, timeout=timeout_sec or 12.0), "GEMINI_API"
            return _call_deepseek(prompt, key, timeout=timeout_sec or 20.0), "DEEPSEEK_API"
        except Exception:
            continue
    return None, "HEURISTICA_LOCAL"


def _format_est_time(seconds: int) -> str:
    sec = max(60, int(seconds))
    h = sec // 3600
    m = (sec % 3600) // 60
    if h > 0:
        return f"~{h}h {m}m"
    return f"~{max(1, m)}m"


def _parse_time_seconds_from_metrics(metrics: dict[str, Any]) -> int:
    raw_sec = metrics.get("estimated_time_seconds")
    if isinstance(raw_sec, (int, float)) and raw_sec > 0:
        return int(raw_sec)
    txt = str(metrics.get("estimated_time") or metrics.get("estimated_time_str") or "")
    total = 0
    mh = re.search(r"(\d+)\s*h", txt, re.I)
    mm = re.search(r"(\d+)\s*m", txt, re.I)
    ms = re.search(r"(\d+)\s*s", txt, re.I)
    if mh:
        total += int(mh.group(1)) * 3600
    if mm:
        total += int(mm.group(1)) * 60
    if ms:
        total += int(ms.group(1))
    return total if total > 0 else 3600


def _calibrated_speed_and_temp_for_layer(
    printer_id: str,
    material: str,
    nozzle_diameter: float,
    layer_height: float,
    high_speed: bool = False,
    speed_factor: float = 0.85,
) -> tuple[int, int]:
    """Devuelve `(outer_wall_speed_mms, nozzle_temp_c)` calibrados por Q_max y altura."""
    raw_mat = (material or "pla").strip().lower()
    mat = "tpu" if raw_mat == "tpe" else ("abs" if raw_mat in ("asa", "pa", "pc") else (raw_mat if raw_mat in ("pla", "petg", "abs", "tpu") else "pla"))
    limits = get_machine_thermal_kinematic_limits(printer_id)
    temps = compute_optimal_temperatures(
        printer_id, raw_mat if raw_mat in ("pla", "petg", "abs", "asa", "tpu", "tpe", "pa", "pc") else mat, high_speed=high_speed, nozzle_diameter=nozzle_diameter
    )
    outer_range = limits["outer_wall_speed_range"].get(mat, (55, 110))
    req_v = outer_range[1] if layer_height >= 0.24 else outer_range[0] + (outer_range[1] - outer_range[0]) * speed_factor
    lw = 0.48 if (layer_height >= 0.27 and nozzle_diameter <= 0.45) else (0.46 if (layer_height >= 0.24 and nozzle_diameter <= 0.45) else round(nozzle_diameter * 1.05, 2))
    guard = clamp_speed_by_volumetric_flow(
        printer_id,
        mat,
        layer_height,
        lw,
        {"outer_wall_speed": req_v},
        high_speed=high_speed,
    )
    spd = int(guard["clamped_speeds"]["outer_wall_speed"])
    if raw_mat == "tpe":
        spd = min(spd, 35)
    elif raw_mat == "tpu":
        spd = min(spd, 45)
    if layer_height <= 0.12:
        face_cap = 40 if raw_mat in ("petg", "tpu", "tpe") else 45
        spd = max(35, min(spd, face_cap))
    temp = min(300, int(temps["nozzle_temp"]) + int(guard.get("temp_boost_c") or 0))
    return spd, temp


def get_material_constraints(material: str, nozzle_diameter: float = 0.4) -> dict[str, Any]:
    """Tabla física de alturas de capa, refrigeración y soportes por material."""
    mat = (material or "pla").strip().lower()
    nz = max(0.2, float(nozzle_diameter or 0.4))
    max_nz = round(min(0.32, nz * 0.75), 2)
    if mat == "petg":
        min_lh = round(max(0.12, nz * 0.25), 2)
        return {
            "material": "petg",
            "min_layer": min_lh,
            "max_layer": min(0.28, max_nz),
            "adaptive_min": max(0.12, min_lh),
            "adaptive_max": min(0.20, max_nz),
            "temp_range": (245, 250),
            "fan_general": 40,
            "fan_bridge": 85,
            "speed_cap": None,
            "support_top_z": 0.30,
            "support_xy": 0.70,
        }
    if mat in ("abs", "asa"):
        min_lh = round(max(0.12, nz * 0.25), 2)
        return {
            "material": mat,
            "min_layer": min_lh,
            "max_layer": min(0.28, max_nz),
            "adaptive_min": max(0.12, min_lh),
            "adaptive_max": min(0.24, max_nz),
            "temp_range": (250, 265),
            "fan_general": 15,
            "fan_bridge": 40,
            "speed_cap": None,
            "support_top_z": 0.24,
            "support_xy": 0.60,
        }
    if mat in ("tpu", "tpe"):
        min_lh = round(max(0.16, nz * 0.40), 2)
        return {
            "material": mat,
            "min_layer": min_lh,
            "max_layer": min(0.28, max_nz),
            "adaptive_min": max(0.16, min_lh),
            "adaptive_max": min(0.24, max_nz),
            "temp_range": (210, 225) if mat == "tpe" else (220, 235),
            "fan_general": 85,
            "fan_bridge": 100,
            "speed_cap": 35 if mat == "tpe" else 45,
            "support_top_z": 0.34 if mat == "tpe" else 0.32,
            "support_xy": 0.80,
        }
    if mat in ("pa", "pc"):
        min_lh = round(max(0.12, nz * 0.25), 2)
        return {
            "material": mat,
            "min_layer": min_lh,
            "max_layer": min(0.28, max_nz),
            "adaptive_min": max(0.12, min_lh),
            "adaptive_max": min(0.24, max_nz),
            "temp_range": (265, 285),
            "fan_general": 15,
            "fan_bridge": 30,
            "speed_cap": 75 if mat == "pa" else 90,
            "support_top_z": 0.25,
            "support_xy": 0.65,
        }
    min_lh = round(max(0.08, nz * 0.20), 2)
    return {
        "material": "pla",
        "min_layer": min_lh,
        "max_layer": min(0.28, max_nz),
        "adaptive_min": max(0.08, min_lh),
        "adaptive_max": min(0.20, max_nz),
        "temp_range": (205, 215),
        "fan_general": 100,
        "fan_bridge": 100,
        "speed_cap": None,
        "support_top_z": 0.20,
        "support_xy": 0.58,
    }


def get_printer_constraints(
    printer_id: str,
    material: str,
    nozzle_diameter: float = 0.4,
) -> dict[str, Any]:
    """Extrae límites reales de cinemática, Q_max, boquilla y volumen de construcción."""
    printer = get_printer_config(printer_id)
    limits = get_machine_thermal_kinematic_limits(printer_id)
    mat = (material or "pla").strip().lower()
    if mat == "tpe":
        mat = "tpu"
    elif mat in ("asa", "pa", "pc"):
        mat = "abs"
    elif mat not in ("pla", "petg", "abs", "tpu"):
        mat = "pla"
    q_max = float(limits["max_volumetric_speed"].get(mat, printer.max_volumetric_flow_mm3_s))
    kinematics = str(printer.kinematics or "cartesian").lower()
    flavor = str(printer.gcode_flavor or "klipper").lower()
    is_fast_delta = kinematics == "delta" and flavor == "klipper"
    is_enclosed_corexy = kinematics == "corexy" or bool(printer.has_heated_chamber)
    is_bed_slinger = (kinematics == "cartesian" and not is_enclosed_corexy) or flavor == "marlin2"

    speed_cap = 90 if is_bed_slinger else None
    if is_fast_delta:
        kin_note = "Delta Klipper · Z-Hop >= 0.4mm · Árbol orgánico"
    elif is_enclosed_corexy:
        kin_note = (
            "CoreXY cerrada · Multicolor 4C · Brim en torre"
            if printer.is_multicolor
            else "CoreXY cerrada · Estabilidad térmica"
        )
    else:
        kin_note = "Cama móvil/Marlin2 · <= 90 mm/s anti-ringing"

    return {
        "printer_id": printer_id,
        "display_name": printer.display_name,
        "kinematics": kinematics,
        "gcode_flavor": flavor,
        "q_max_mm3_s": q_max,
        "nozzle_diameter": float(nozzle_diameter or 0.4),
        "is_fast_delta": is_fast_delta,
        "is_enclosed_corexy": is_enclosed_corexy,
        "is_bed_slinger": is_bed_slinger,
        "speed_cap": speed_cap,
        "is_multicolor": bool(printer.is_multicolor),
        "tool_count": int(printer.extruder_slots),
        "bed_mm": list(printer.bed_mm) if printer.bed_mm else None,
        "diameter_mm": printer.diameter_mm,
        "height_mm": float(printer.height_mm),
        "kinematic_note": kin_note,
    }


def validate_recommendation_for_printer_and_material(
    option: AISubOption,
    printer_id: str,
    material: str,
    nozzle_diameter: float = 0.4,
    high_speed: bool = False,
) -> AISubOption:
    """Sanitiza cualquier opción IA contra `printerConstraints` y `materialConstraints`."""
    mat_c = get_material_constraints(material, nozzle_diameter)
    prt_c = get_printer_constraints(printer_id, material, nozzle_diameter)
    clamped_lh = round(
        max(float(mat_c["min_layer"]), min(float(mat_c["max_layer"]), float(option.layer_height))),
        2,
    )
    spd, temp = _calibrated_speed_and_temp_for_layer(
        printer_id,
        mat_c["material"],
        nozzle_diameter,
        clamped_lh,
        high_speed=high_speed,
        speed_factor=0.80,
    )
    eff_spd = min(int(option.calibrated_speed_mms or spd), spd)
    if prt_c["speed_cap"] is not None:
        eff_spd = min(eff_spd, int(prt_c["speed_cap"]))
    if mat_c["speed_cap"] is not None:
        eff_spd = min(eff_spd, int(mat_c["speed_cap"]))
    eff_spd = max(25, eff_spd)

    eff_label = option.label
    eff_desc = option.description
    if mat_c["material"] == "petg":
        eff_label = eff_label.replace("0.08 mm", "0.12 mm").replace("0.10–0.24 mm", "0.12–0.20 mm")
        eff_desc = eff_desc.replace("0.08 mm", "0.12 mm").replace("0.10–0.12 mm", "0.12–0.14 mm")

    return option.model_copy(
        update={
            "layer_height": clamped_lh,
            "calibrated_speed_mms": eff_spd,
            "calibrated_temp_c": temp,
            "label": eff_label,
            "description": eff_desc,
            "support_top_z_distance": (
                round(
                    max(
                        float(get_material_support_profile(mat_c["material"], priority=option.priority or "balanced")["top_z_min"]),
                        min(
                            float(get_material_support_profile(mat_c["material"], priority=option.priority or "balanced")["top_z_max"]),
                            float(option.support_top_z_distance),
                        ),
                    ),
                    2,
                )
                if option.support_top_z_distance is not None
                else None
            ),
            "support_object_xy_distance": (
                float(get_material_support_profile(mat_c["material"], priority=option.priority or "balanced")["xy"])
                if option.support_object_xy_distance is not None
                else None
            ),
        }
    )


def _build_6_layer_resolutions(
    *,
    base_seconds: int,
    printer_id: str,
    material: str,
    nozzle_diameter: float,
    high_speed: bool,
    recommended_heights: list[float],
) -> list[AILayerResolutionGroup]:
    mat_c = get_material_constraints(material, nozzle_diameter)
    prt_c = get_printer_constraints(printer_id, material, nozzle_diameter)
    mat = str(mat_c["material"])
    q_max = float(prt_c["q_max_mm3_s"])
    flow_slowdown_024 = 1.0 if q_max >= 20.0 else (1.06 if q_max >= 14.0 else 1.12)
    flow_slowdown_028 = 1.0 if q_max >= 22.0 else (1.10 if q_max >= 14.0 else 1.18)

    specs: list[tuple[float, str, str, float]] = [
        (0.08, "Ultra Fino", "Miniaturas / Detalle Extremo", 2.20),
        (0.12, "Alta Calidad", "Figuras / Acabado Premium", 1.62),
        (0.16, "Detalle Óptimo", "Piezas Visibles", 1.25),
        (0.20, "Estándar Equilibrado", "Uso General", 1.00),
        (0.24, "Rápido Funcional", "Piezas Medianas / Soportes", 0.82 * flow_slowdown_024),
        (0.28, "Extra Rápido", "Piezas Grandes / Blindado", 0.71 * flow_slowdown_028),
    ]
    specs = [
        item
        for item in specs
        if float(mat_c["min_layer"]) - 1e-6 <= item[0] <= float(mat_c["max_layer"]) + 1e-6
    ]

    rec_set = {round(h, 2) for h in recommended_heights}
    groups: list[AILayerResolutionGroup] = []
    for lh, title, subtitle, mult in specs:
        base_h_sec = max(120, int(round(base_seconds * mult)))
        spd_group, temp_group = _calibrated_speed_and_temp_for_layer(
            printer_id, mat, nozzle_diameter, lh, high_speed=high_speed
        )
        if lh <= 0.16:
            sub_specs = [
                ("aesthetic_max", "Acabado Estético Máximo", "Pared externa lenta y primera capa segura 0.16–0.20 mm.", 1.04, 0.75),
                ("anti_support_angle", "Detalle + Ángulo Anti-Soportes", "Busca inclinación óptima para reducir marcas de soporte.", 0.96, 0.85),
            ]
        elif abs(lh - 0.20) < 0.01:
            sub_specs = [
                ("balanced", "Equilibrado General", "Balance óptimo de resistencia, calidad y velocidad.", 1.00, 0.85),
                ("fuzzy_skin", "Superficie Rugosa (Fuzzy Skin)", "Textura mate exterior que disimula líneas de capa.", 1.08, 0.75),
                ("anti_support_angle", "Ángulo Anti-Soportes", "Evalúa rotación para eliminar o reducir soportes.", 0.93, 0.85),
            ]
        else:
            sub_specs = [
                ("safe_fast", "Rápido Seguro (Anti-Delaminación)", f"Velocidad <= 0.90·Q_max ({q_max:.0f} mm³/s) + comp. térmica.", 1.00, 0.95),
                ("fuzzy_fast", "Rápido + Superficie Rugosa", "Disimula líneas de capa gruesa con textura exterior.", 1.06, 0.85),
                ("structural_fast", "Rápido Estructural", "Mayor solapamiento de línea y relleno reforzado.", 1.03, 0.90),
            ]

        options = []
        for pid, lbl, desc, sub_mult, spd_fac in sub_specs:
            sec = max(120, int(round(base_h_sec * sub_mult)))
            sub_spd, sub_temp = _calibrated_speed_and_temp_for_layer(
                printer_id, mat, nozzle_diameter, lh, high_speed=high_speed, speed_factor=spd_fac
            )
            sub_opt = AISubOption(
                id=f"{lh:.2f}__{pid}",
                label=lbl,
                description=desc,
                preset_id=pid,
                layer_height=lh,
                calibrated_speed_mms=sub_spd,
                calibrated_temp_c=sub_temp,
                estimated_time_str=_format_est_time(sec),
                estimated_time_seconds=sec,
            )
            options.append(
                validate_recommendation_for_printer_and_material(
                    sub_opt, printer_id, mat, nozzle_diameter, high_speed
                )
            )
        spd_group_eff = options[0].calibrated_speed_mms if options else spd_group
        groups.append(
            AILayerResolutionGroup(
                layer_height=lh,
                title=title,
                subtitle=subtitle,
                calibrated_speed_mms=spd_group_eff,
                calibrated_temp_c=temp_group,
                estimated_time_str=_format_est_time(base_h_sec),
                estimated_time_seconds=base_h_sec,
                is_recommended=(round(lh, 2) in rec_set),
                options=options,
            )
        )
    return groups


MATERIAL_SUPPORT_PROFILES: dict[str, dict[str, Any]] = {
    "petg": {
        "top_z_quality": 0.28,
        "top_z_balanced": 0.28,
        "top_z_speed": 0.30,
        "top_z_min": 0.28,
        "top_z_max": 0.34,
        "bottom_z": 0.25,
        "xy": 0.70,
        "xy_min": 0.65,
        "xy_max": 0.80,
        "interface_top_layers": 3,
        "interface_bottom_layers": 2,
        "interface_spacing_quality": 0.12,
        "interface_spacing_balanced": 0.15,
        "threshold_angle": 42,
        "bridge_speed": 22,
        "fan_speed": 90,
    },
    "pla": {
        "top_z_quality": 0.18,
        "top_z_balanced": 0.20,
        "top_z_speed": 0.20,
        "top_z_min": 0.18,
        "top_z_max": 0.22,
        "bottom_z": 0.20,
        "xy": 0.60,
        "xy_min": 0.55,
        "xy_max": 0.65,
        "interface_top_layers": 3,
        "interface_bottom_layers": 2,
        "interface_spacing_quality": 0.10,
        "interface_spacing_balanced": 0.15,
        "threshold_angle": 45,
        "bridge_speed": 25,
        "fan_speed": 100,
    },
    "abs": {
        "top_z_quality": 0.24,
        "top_z_balanced": 0.24,
        "top_z_speed": 0.26,
        "top_z_min": 0.22,
        "top_z_max": 0.28,
        "bottom_z": 0.22,
        "xy": 0.65,
        "xy_min": 0.60,
        "xy_max": 0.70,
        "interface_top_layers": 3,
        "interface_bottom_layers": 2,
        "interface_spacing_quality": 0.15,
        "interface_spacing_balanced": 0.15,
        "threshold_angle": 45,
        "bridge_speed": 25,
        "fan_speed": 20,
    },
    "tpu": {
        "top_z_quality": 0.32,
        "top_z_balanced": 0.32,
        "top_z_speed": 0.34,
        "top_z_min": 0.30,
        "top_z_max": 0.36,
        "bottom_z": 0.28,
        "xy": 0.80,
        "xy_min": 0.70,
        "xy_max": 0.90,
        "interface_top_layers": 2,
        "interface_bottom_layers": 2,
        "interface_spacing_quality": 0.45,
        "interface_spacing_balanced": 0.50,
        "threshold_angle": 30,
        "bridge_speed": 20,
        "fan_speed": 90,
    },
    "tpe": {
        "top_z_quality": 0.34,
        "top_z_balanced": 0.34,
        "top_z_speed": 0.35,
        "top_z_min": 0.30,
        "top_z_max": 0.38,
        "bottom_z": 0.28,
        "xy": 0.80,
        "xy_min": 0.70,
        "xy_max": 0.90,
        "interface_top_layers": 2,
        "interface_bottom_layers": 2,
        "interface_spacing_quality": 0.45,
        "interface_spacing_balanced": 0.50,
        "threshold_angle": 30,
        "bridge_speed": 18,
        "fan_speed": 90,
    },
}


def get_material_support_profile(
    material: str,
    priority: str = "balanced",
    is_organic: bool = False,
) -> dict[str, Any]:
    """Devuelve la calibración completa de interfaz de soporte por material, prioridad y geometría."""
    mat = (material or "pla").strip().lower()
    if mat in ("asa", "pa", "pc"):
        mat = "abs"
    prof = MATERIAL_SUPPORT_PROFILES.get(mat, MATERIAL_SUPPORT_PROFILES["pla"])
    prio = (priority or "balanced").strip().lower()
    is_q = prio in ("quality", "character_faces")
    top_z = (
        float(prof["top_z_quality"])
        if is_q
        else (float(prof["top_z_speed"]) if prio == "speed" else float(prof["top_z_balanced"]))
    )
    spacing = float(prof["interface_spacing_quality"]) if is_q else float(prof["interface_spacing_balanced"])
    pattern = "concentric" if is_organic else "rectilinear"
    return {
        "top_z": top_z,
        "top_z_min": float(prof["top_z_min"]),
        "top_z_max": float(prof["top_z_max"]),
        "bottom_z": float(prof["bottom_z"]),
        "xy": float(prof["xy"]),
        "xy_min": float(prof["xy_min"]),
        "xy_max": float(prof["xy_max"]),
        "interface_layers": int(prof["interface_top_layers"]),
        "interface_bottom_layers": int(prof["interface_bottom_layers"]),
        "interface_spacing": spacing,
        "interface_pattern": pattern,
        "threshold_angle": int(prof["threshold_angle"]),
        "bridge_speed": int(prof["bridge_speed"]),
        "fan_speed": int(prof["fan_speed"]),
    }


def _material_support_calibration(
    material: str,
    priority: str = "balanced",
    is_organic: bool = False,
) -> dict[str, Any]:
    """Wrapper compatible hacia `get_material_support_profile`."""
    return get_material_support_profile(material, priority=priority, is_organic=is_organic)


def _build_contextual_fixed_options(
    *,
    category: str,
    base_seconds: int,
    printer_id: str,
    material: str,
    nozzle_diameter: float,
    high_speed: bool,
    has_supports: bool = False,
    is_multicolor: bool = False,
    hero_face_detected: bool = False,
    current_layer_height: float | None = None,
    color_list: list[str] | None = None,
    priority: str = "balanced",
    overhang_ratio: float = 0.0,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
    best_euler: tuple[float, float, float] | None = None,
    dimensions_mm: DimensionsMM | None = None,
    base_contact_area_mm2: float = 0.0,
    parts_count: int = 1,
) -> list[AISubOption]:
    mat_c = get_material_constraints(material, nozzle_diameter)
    prt_c = get_printer_constraints(printer_id, material, nozzle_diameter)
    mat = str(mat_c["material"])
    q_max = float(prt_c["q_max_mm3_s"])
    eff_prio = priority if priority in ("quality", "speed", "balanced", "character_faces") else "balanced"
    is_independent_multi = resolve_profile_id(printer_id) == "creator5_pro"
    dx = float(dimensions_mm.x) if dimensions_mm else 60.0
    dy = float(dimensions_mm.y) if dimensions_mm else 60.0
    dz = float(dimensions_mm.z) if dimensions_mm else 60.0
    is_small_detail = max(dx, dy, dz) <= 35.0 or (dx * dy * dz / 1000.0) <= 12.0
    contact_per_part = float(base_contact_area_mm2 or 0.0) / max(1, int(parts_count or 1))
    is_thin_curved_part = (
        0.0 < contact_per_part < 60.0
        and float(overhang_ratio or 0.0) >= 0.12
    )
    sup_cal = get_material_support_profile(
        mat,
        priority=eff_prio,
        is_organic=(category == "character_organic" or hero_face_detected or eff_prio == "character_faces"),
    )
    min_mat_lh = float(mat_c["min_layer"])
    max_mat_lh = float(mat_c["max_layer"])
    has_rot_candidate = (
        best_euler is not None
        and (
            abs(best_euler[0] - rot_x) > 3.0
            or abs(best_euler[1] - rot_y) > 3.0
            or abs(best_euler[2] - rot_z) > 3.0
        )
    )
    rot_list = [round(best_euler[0], 1), round(best_euler[1], 1), round(best_euler[2], 1)] if has_rot_candidate and best_euler else None

    if eff_prio == "speed" and category != "lithophane_flat":
        specs = [
            ("turbo_shielded", f"Extra Rápido ({max_mat_lh:.2f} mm)", f"Velocidad <= 90% Q_max ({q_max:.0f} mm³/s) · Relleno 12%.", max_mat_lh, 0.71, 0.95),
            ("anti_support_fast", "Rápido Funcional Anti-Soportes (0.24 mm)", "Orientación óptima y soportes rápidos · Relleno 12%.", min(max_mat_lh, 0.24), 0.80, 0.90),
            ("safe_fast", "Estándar Rápido (0.20 mm)", "Relleno ligero 10–12% y paredes optimizadas para ahorrar tiempo.", max(min_mat_lh, 0.20), 0.92, 0.90),
        ]
    elif category == "lithophane_flat":
        specs = [
            ("litho_ultra", f"Litofanía Ultra HD ({min_mat_lh:.2f} mm)", "Relleno 100% rectilíneo · Máxima escala de grises.", min_mat_lh, 2.25, 0.70),
            ("litho_hd", "Litofanía Alta Definición (0.12 mm)", "Relleno 100% rectilíneo · Equilibrada y nítida.", max(min_mat_lh, 0.12), 1.62, 0.75),
            ("litho_vertical", "Litofanía Vertical Estable (0.12 mm)", "Balsa/Brim reforzado anti-oscilación + 5 paredes.", max(min_mat_lh, 0.12), 1.66, 0.72),
        ]
    elif category == "character_organic":
        ultra_lh = max(min_mat_lh, 0.08)
        prem_lh = max(min_mat_lh, 0.12)
        smooth_lh = max(min_mat_lh, 0.16)
        specs = [
            ("char_premium", f"Personaje Premium + Soportes Orgánicos ({prem_lh:.2f} mm)", f"{prem_lh:.2f} mm · Soportes árbol suaves y pared fina · Relleno 15%.", prem_lh, 1.62, 0.75),
            ("char_ultra", f"Ultra Detalle Rostro / Miniatura ({ultra_lh:.2f} mm)", f"{ultra_lh:.2f} mm · Máxima definición facial en {mat.upper()} · Relleno 15%.", ultra_lh, 2.20 if ultra_lh <= 0.09 else 1.62, 0.70),
            ("char_smooth", f"Figura Suave Equilibrada ({smooth_lh:.2f} mm)", f"{smooth_lh:.2f} mm · Gran definición con tiempo moderado · Relleno 15%.", smooth_lh, 1.25, 0.85),
            ("solid_100", f"Relleno Sólido 100% ({smooth_lh:.2f} mm)", f"{smooth_lh:.2f} mm · Relleno 100% sólido + Arachne · Ideal piezas macizas.", smooth_lh, 1.35, 0.80),
            ("fuzzy_skin", "Figura Mate / Superficie Rugosa (0.20 mm)", "0.20 mm · Textura orgánica mate exterior · Relleno 15%.", max(min_mat_lh, 0.20), 1.08, 0.75),
        ]
    elif category == "large_enclosure":
        specs = [
            ("turbo_shielded", f"Turbo Blindado Pieza Grande ({max_mat_lh:.2f} mm)", f"Ancho 0.48 mm, +6–8°C, Relleno 12% y velocidad <= 90% Q_max ({q_max:.0f} mm³/s).", max_mat_lh, 0.73, 0.95),
            ("fuzzy_fast", "Rápido con Superficie Rugosa (0.24 mm)", "Disimula capas gruesas con acabado texturizado · Relleno 15%.", min(max_mat_lh, 0.24), 0.86, 0.85),
            ("balanced", "Estándar Limpio (0.20 mm)", "Acabado uniforme para cajas y organizadores · Relleno 15%.", 0.20, 1.00, 0.85),
            ("solid_100", "Relleno Sólido 100% (Máxima Solidez)", "0.20 mm · Relleno 100% sólido para piezas macizas o placas.", 0.20, 1.45, 0.80),
        ]
    else:
        specs = [
            ("structural", "Estructural Reforzado (0.20 mm)", "4 paredes + Gyroid 25% para máxima rigidez.", 0.20, 1.08, 0.80),
            ("solid_100", "Relleno Sólido 100% (Bloqueo Luz / Pieza Maciza)", "0.16 mm · Relleno 100% sólido + Arachne para máxima resistencia.", max(min_mat_lh, 0.16), 1.35, 0.80),
            ("anti_support_fast", "Rápido Funcional Anti-Soportes (0.24 mm)", "Orientación óptima y ahorro de material · Relleno 15%.", min(max_mat_lh, 0.24), 0.82, 0.90),
            ("turbo_shielded", f"Turbo Blindado Pieza Grande ({max_mat_lh:.2f} mm)", f"Seguro anti-delaminación calibrado a Q_max ({q_max:.0f} mm³/s) · Relleno 12%.", max_mat_lh, 0.73, 0.95),
            ("fuzzy_skin", "Acabado Limpio + Superficie Rugosa (0.20 mm)", "Textura mate antideslizante en paredes externas · Relleno 15%.", 0.20, 1.08, 0.75),
        ]

    out: list[AISubOption] = []
    eff_lh = round(
        max(min_mat_lh, min(max_mat_lh, float(current_layer_height or (max(min_mat_lh, 0.12) if category == "character_organic" else 0.20)))),
        2,
    )
    base_spd, base_temp = _calibrated_speed_and_temp_for_layer(
        printer_id, mat, nozzle_diameter, eff_lh, high_speed=high_speed, speed_factor=0.80
    )
    if eff_prio != "speed" and (hero_face_detected or category == "character_organic"):
        adap_min = float(mat_c["adaptive_min"])
        adap_max = float(mat_c["adaptive_max"])
        out.append(
            AISubOption(
                id="qo_adaptive_layers",
                label=f"Capa Adaptativa Rostro/Curvas ({adap_min:.2f}–{adap_max:.2f} mm)",
                description=f"Suaviza rostro y cúpulas a {adap_min:.2f} mm manteniendo velocidad hasta {adap_max:.2f} mm en el cuerpo.",
                preset_id="estandar",
                layer_height=eff_lh,
                calibrated_speed_mms=base_spd,
                calibrated_temp_c=base_temp,
                estimated_time_str=_format_est_time(max(120, int(round(base_seconds * 1.15)))),
                estimated_time_seconds=max(120, int(round(base_seconds * 1.15))),
                quality_overrides=["adaptive_layers"],
                priority=eff_prio,
                support_type="tree(auto)",
                support_style="organic",
                support_top_z_distance=float(sup_cal["top_z"]),
                support_bottom_z_distance=float(sup_cal["bottom_z"]),
                support_object_xy_distance=float(sup_cal["xy"]),
                support_interface_top_layers=int(sup_cal["interface_layers"]),
                support_interface_bottom_layers=int(sup_cal["interface_bottom_layers"]),
                support_interface_spacing=float(sup_cal["interface_spacing"]),
                support_interface_pattern=str(sup_cal["interface_pattern"]),
                support_threshold_angle=int(sup_cal["threshold_angle"]),
            )
        )
    if has_supports or mat == "petg" or overhang_ratio >= 0.08:
        out.append(
            AISubOption(
                id="qo_dense_support_interface",
                label=f"Soportes Limpios {mat.upper()} / Anti-Cicatriz",
                description=(
                    f"Árbol orgánico · Z {sup_cal['top_z']:.2f} mm · Interfaz {sup_cal['interface_layers']} capas "
                    f"({sup_cal['interface_spacing']:.2f} mm, {sup_cal['interface_pattern']}) · Umbral {sup_cal['threshold_angle']}° · Puente {sup_cal['bridge_speed']} mm/s."
                ),
                preset_id="anti_scar_supports",
                layer_height=eff_lh,
                calibrated_speed_mms=base_spd,
                calibrated_temp_c=base_temp,
                estimated_time_str=_format_est_time(max(120, int(round(base_seconds * 1.04)))),
                estimated_time_seconds=max(120, int(round(base_seconds * 1.04))),
                quality_overrides=["dense_support_interface"],
                priority=eff_prio,
                support_type="tree(auto)" if eff_prio in ("quality", "character_faces") else "normal(auto)",
                support_style="organic" if eff_prio in ("quality", "character_faces") else "snug",
                support_top_z_distance=float(sup_cal["top_z"]),
                support_bottom_z_distance=float(sup_cal["bottom_z"]),
                support_object_xy_distance=float(sup_cal["xy"]),
                support_interface_top_layers=int(sup_cal["interface_layers"]),
                support_interface_bottom_layers=int(sup_cal["interface_bottom_layers"]),
                support_interface_spacing=float(sup_cal["interface_spacing"]),
                support_interface_pattern=str(sup_cal["interface_pattern"]),
                support_threshold_angle=int(sup_cal["threshold_angle"]),
                bridge_speed=int(sup_cal["bridge_speed"]),
                fan_speed=int(sup_cal["fan_speed"]),
                changed_params=[
                    f"support_top_z_distance={sup_cal['top_z']:.2f}mm",
                    f"support_object_xy_distance={sup_cal['xy']:.2f}mm",
                    f"interfaz={sup_cal['interface_layers']}c/{sup_cal['interface_spacing']:.2f}mm",
                    f"umbral={sup_cal['threshold_angle']}°",
                ],
            )
        )
    if is_multicolor or (color_list and len(color_list) > 1):
        if is_independent_multi:
            out.append(
                AISubOption(
                    id="qo_high_contrast_purge",
                    label="Torre de Cebado Anti-Pelos (4 Cabezales)",
                    description="Mantiene torre type1 nativa + ooze_prevention y precalentamiento para estabilizar presión sin sub-extrusión.",
                    preset_id="estandar",
                    layer_height=eff_lh,
                    calibrated_speed_mms=min(base_spd, 55) if is_small_detail else base_spd,
                    calibrated_temp_c=min(base_temp, 245) if (mat == "petg" and is_small_detail) else base_temp,
                    estimated_time_str=_format_est_time(max(120, int(round(base_seconds * 1.02)))),
                    estimated_time_seconds=max(120, int(round(base_seconds * 1.02))),
                    quality_overrides=["high_contrast_purge"],
                    support_type="tree(auto)",
                    support_style="organic",
                )
            )
        else:
            out.append(
                AISubOption(
                    id="qo_high_contrast_purge",
                    label="Purga Reforzada Oscuro → Claro (1.20×)",
                    description="Escala 1.20× flush_volumes_matrix en transiciones oscuro→claro (descarga externa), manteniendo flush_into_infill=false y torre compacta ≤25 mm.",
                    preset_id="estandar",
                    layer_height=eff_lh,
                    calibrated_speed_mms=base_spd,
                    calibrated_temp_c=base_temp,
                    estimated_time_str=_format_est_time(max(120, int(round(base_seconds * 1.06)))),
                    estimated_time_seconds=max(120, int(round(base_seconds * 1.06))),
                    quality_overrides=["high_contrast_purge"],
                )
            )
    if category != "lithophane_flat" and (hero_face_detected or has_supports or is_multicolor):
        polish_desc = (
            "Combina Capa Adaptativa + Soportes Anti-Cicatriz + Torre Compacta Anti-Pelos (4 cabezales)."
            if is_independent_multi
            else "Combina Capa Adaptativa + Soportes Anti-Cicatriz + Purga Reforzada 1.20× en descarga externa."
        )
        out.append(
            AISubOption(
                id="qo_full_character_polish",
                label="Acabado Profesional Completo (Todo en 1)",
                description=polish_desc,
                preset_id="estandar",
                layer_height=eff_lh,
                calibrated_speed_mms=min(base_spd, 55) if is_small_detail else base_spd,
                calibrated_temp_c=min(base_temp, 245) if (mat == "petg" and is_small_detail) else base_temp,
                estimated_time_str=_format_est_time(max(120, int(round(base_seconds * 1.16)))),
                estimated_time_seconds=max(120, int(round(base_seconds * 1.16))),
                quality_overrides=["full_character_polish"],
                support_type="tree(auto)",
                support_style="organic",
            )
        )

    for pid, lbl, desc, lh, mult, spd_fac in specs:
        sec = max(120, int(round(base_seconds * mult)))
        eff_spd_fac = min(spd_fac, 0.68) if (is_small_detail and eff_prio != "speed") else spd_fac
        spd, temp = _calibrated_speed_and_temp_for_layer(
            printer_id, mat, nozzle_diameter, lh, high_speed=high_speed, speed_factor=eff_spd_fac
        )
        if is_small_detail and eff_prio != "speed":
            spd = min(spd, 55)
            if mat == "petg":
                temp = min(temp, 245)
        eff_lh_opt = min(lh, 0.16) if (is_thin_curved_part and eff_prio != "speed") else lh
        if is_thin_curved_part and eff_prio != "speed":
            spd = min(spd, 80)
            if mat == "petg":
                temp = min(temp, 240)
        opt_sup_type = "tree(auto)"
        opt_sup_style = "organic"
        if eff_prio == "speed" or pid in ("turbo_shielded", "anti_support_fast", "safe_fast"):
            opt_sup_style = "tree_slim" if overhang_ratio >= 0.10 else "grid"
        elif pid in ("structural", "structural_fast", "solid_100"):
            opt_sup_type = "normal(auto)"
            opt_sup_style = "snug"
        elif eff_prio == "balanced":
            opt_sup_style = "tree_hybrid"
        if is_thin_curved_part and eff_prio != "speed":
            opt_sup_type = "tree(auto)"
            opt_sup_style = "organic"
        opt_rot = rot_list if (pid in ("anti_support_fast", "anti_support_angle") or (eff_prio in ("speed", "character_faces") and has_rot_candidate)) else None
        out.append(
            AISubOption(
                id=f"ctx_{eff_lh_opt:.2f}__{pid}",
                label=lbl,
                description=desc,
                preset_id=pid,
                layer_height=eff_lh_opt,
                calibrated_speed_mms=spd,
                calibrated_temp_c=temp,
                estimated_time_str=_format_est_time(sec),
                estimated_time_seconds=sec,
                priority=eff_prio,
                support_type=opt_sup_type,
                support_style=opt_sup_style,
                support_top_z_distance=float(sup_cal["top_z"]),
                support_bottom_z_distance=float(sup_cal["bottom_z"]),
                support_object_xy_distance=float(sup_cal["xy"]),
                support_interface_top_layers=int(sup_cal["interface_layers"]),
                support_interface_bottom_layers=int(sup_cal["interface_bottom_layers"]),
                support_interface_spacing=float(sup_cal["interface_spacing"]),
                support_interface_pattern=str(sup_cal["interface_pattern"]),
                support_threshold_angle=int(sup_cal["threshold_angle"]),
                bridge_speed=int(sup_cal["bridge_speed"]),
                fan_speed=int(sup_cal["fan_speed"]),
                recommended_rotation=opt_rot,
                wall_loops=4 if (is_thin_curved_part and eff_prio != "speed") else None,
                bottom_shell_layers=5 if (is_thin_curved_part and eff_prio != "speed") else None,
                inner_wall_speed=120 if (is_thin_curved_part and eff_prio != "speed") else None,
                sparse_infill_speed=130 if (is_thin_curved_part and eff_prio != "speed") else None,
                default_acceleration=5000 if (is_thin_curved_part and eff_prio != "speed") else None,
                brim_type="outer_only" if (is_thin_curved_part and eff_prio != "speed") else None,
                brim_width_mm=3.0 if (is_thin_curved_part and eff_prio != "speed") else None,
                bed_temp=72 if (is_thin_curved_part and eff_prio != "speed" and mat == "petg") else None,
                changed_params=[
                    f"layer_height={eff_lh_opt:.2f}mm",
                    f"support_style={opt_sup_style}",
                    f"support_top_z={sup_cal['top_z']:.2f}mm",
                    *(["wall_loops=4", "bottom_layers=5"] if (is_thin_curved_part and eff_prio != "speed") else []),
                    *( [f"rot=({opt_rot[0]:.0f}°,{opt_rot[1]:.0f}°,{opt_rot[2]:.0f}°)"] if opt_rot else [] ),
                ],
            )
        )

    if eff_prio == "speed":
        out = [
            item
            for item in out
            if item.layer_height >= 0.20 - 1e-6 or item.preset_id in ("turbo_shielded", "anti_support_fast", "safe_fast", "fuzzy_fast")
        ]
    elif eff_prio in ("quality", "character_faces"):
        out = [
            item
            for item in out
            if item.layer_height <= 0.20 + 1e-6
        ]

    # Priorizar y ordenar estrictamente según el objetivo elegido por el usuario
    def _priority_score(item: AISubOption) -> tuple[int, float]:
        pid_low = (item.preset_id or "").lower()
        if eff_prio == "quality":
            rank = 0 if pid_low in ("char_ultra", "char_premium", "premium_finish", "aesthetic_max", "anti_scar_supports") or "adaptive_layers" in item.quality_overrides else (1 if item.layer_height <= 0.16 else 2)
            return (rank, item.layer_height)
        if eff_prio == "speed":
            return (0, float(item.estimated_time_seconds))
        if eff_prio == "character_faces":
            rank = 0 if pid_low in ("char_premium", "char_ultra", "char_smooth", "anti_scar_supports") or "adaptive_layers" in item.quality_overrides or "full_character_polish" in item.quality_overrides else 1
            return (rank, item.layer_height)
        if is_small_detail:
            rank = 0 if pid_low in ("char_premium", "char_ultra", "anti_scar_supports") or "adaptive_layers" in item.quality_overrides or item.layer_height <= 0.16 else 1
            return (rank, item.layer_height)
        rank = 0 if pid_low in ("balanced", "char_smooth", "structural", "anti_scar_supports") or 0.15 <= item.layer_height <= 0.22 else 1
        return (rank, abs(item.layer_height - 0.18))

    out = [
        validate_recommendation_for_printer_and_material(
            item, printer_id, mat, nozzle_diameter, high_speed
        )
        for item in out
    ]
    out.sort(key=_priority_score)

    # Marcar múltiples opciones recomendadas (hasta 3) adaptadas al modelo y prioridad
    max_rec = 2 if eff_prio == "speed" else 3
    rec_count = 0
    seen_rec_keys: set[str] = set()
    for idx_o, item in enumerate(out):
        if rec_count >= max_rec:
            break
        key = f"{item.preset_id}:{item.layer_height:.2f}"
        if key in seen_rec_keys:
            continue
        # En piezas pequeñas no recomendar > 0.16 mm salvo prioridad velocidad
        if is_small_detail and eff_prio != "speed" and item.layer_height > 0.16 + 1e-6:
            continue
        seen_rec_keys.add(key)
        out[idx_o] = item.model_copy(update={"is_recommended": True})
        rec_count += 1
    if rec_count == 0 and out:
        out[0] = out[0].model_copy(update={"is_recommended": True})
    return out


def analyze_model_for_ai(
    req: AIAnalyzeModelRequest,
    best_euler: tuple[float, float, float] | None = None,
) -> AIAnalyzeModelResponse:
    """Fase 1 de Análisis IA: clasifica estrictamente el modelo y filtra resoluciones y opciones."""
    dims = req.dimensions_mm
    max_xy = max(dims.x, dims.y, 1.0)
    min_xy = min(dims.x, dims.y)
    aspect_z = dims.z / max_xy
    fname_low = (req.filename or "").lower()
    printer = get_printer_config(req.printer_id)
    eff_mat = "pla" if req.lithophane_mode else req.material

    is_litho = (
        req.lithophane_mode
        or any(tok in fname_low for tok in ("litho", "litof", "photo", "relieve"))
        or (min_xy < 12.0 and dims.z >= 40.0)
        or (dims.z <= 8.0 and max_xy >= 60.0 and req.overhang_ratio < 0.05)
    )
    is_large_box = (
        not is_litho
        and not req.is_multicolor
        and (
            any(tok in fname_low for tok in ("box", "caja", "tray", "bandeja", "organizador", "organizer", "bin", "drawer", "enclosure"))
            or (req.volume_cm3 >= 450.0 and req.overhang_ratio < 0.12)
        )
    )
    is_character = (
        not is_litho
        and (
            req.is_multicolor
            or any(tok in fname_low for tok in ("monty", "char", "fig", "head", "dragon", "cat", "dog", "body", "mask", "bust", "mini", "statue", "toy", "personaje", "figura"))
            or (req.overhang_ratio >= 0.12 and max(dims.x, dims.y, dims.z) < 200.0)
        )
    )

    if is_litho:
        category = "lithophane_flat"
        default_summary = "Detectado: Litofanía / relieve fotográfico de alta precisión Z"
    elif is_character:
        category = "character_organic"
        default_summary = "Detectado: Personaje / figura orgánica con detalles superficiales"
    elif is_large_box:
        category = "large_enclosure"
        default_summary = "Detectado: Caja / organizador o prototipo voluminoso"
    else:
        category = "mechanical_functional"
        default_summary = "Detectado: Pieza mecánica funcional / soporte estructural"

    mat_c = get_material_constraints(eff_mat, req.nozzle_diameter)
    prt_c = get_printer_constraints(req.printer_id, eff_mat, req.nozzle_diameter)
    min_mat_lh = float(mat_c["min_layer"])
    max_mat_lh = float(mat_c["max_layer"])

    eff_prio = req.priority if req.priority in ("quality", "speed", "balanced", "character_faces") else "balanced"
    if req.lithophane_mode or category == "lithophane_flat":
        prio_heights = (0.08, 0.12)
        prio_rec = [h for h in (min_mat_lh, max(min_mat_lh, 0.12)) if h <= max_mat_lh][:2]
    elif eff_prio == "speed":
        prio_heights = (0.28, 0.24, 0.20)
        prio_rec = [max_mat_lh]
    elif eff_prio == "quality":
        prio_heights = (0.08, 0.12, 0.16)
        prio_rec = [min_mat_lh, max(min_mat_lh, 0.16)]
    elif eff_prio == "character_faces":
        prio_heights = (0.08, 0.12, 0.16, 0.20)
        prio_rec = [max(min_mat_lh, 0.12), max(min_mat_lh, 0.16)]
    else:
        prio_heights = (0.20, 0.16, 0.24)
        prio_rec = [0.20, max(min_mat_lh, 0.16)]

    allowed_by_cat: dict[str, tuple[float, ...]] = {
        cat_k: tuple(h for h in prio_heights if min_mat_lh - 1e-6 <= h <= max_mat_lh + 1e-6) or (min_mat_lh,)
        for cat_k in ("lithophane_flat", "character_organic", "mechanical_functional", "large_enclosure")
    }
    rec_by_cat: dict[str, list[float]] = {
        cat_k: [h for h in prio_rec if min_mat_lh - 1e-6 <= h <= max_mat_lh + 1e-6] or [min_mat_lh]
        for cat_k in ("lithophane_flat", "character_organic", "mechanical_functional", "large_enclosure")
    }

    telemetry_mem = None
    try:
        from app.core.print_telemetry_recorder import get_printer_material_telemetry_insights

        telemetry_mem = get_printer_material_telemetry_insights(req.printer_id, eff_mat, limit=15)
    except Exception:
        telemetry_mem = None

    prompt_ctx = {
        "filename": req.filename,
        "printer_id": req.printer_id,
        "material": eff_mat,
        "detected_category": category,
        "allowed_heights": allowed_by_cat[category],
        "dimensions_mm": dims.model_dump(),
        "aspect_z": round(aspect_z, 2),
        "volume_cm3": round(req.volume_cm3, 2),
        "overhang_ratio": round(req.overhang_ratio, 3),
        "is_multicolor": req.is_multicolor,
        "has_supports": req.has_supports,
        "layer_height": req.layer_height,
        "color_list": req.color_list,
        "hero_face_detected": req.hero_face_detected,
        "telemetry_memory": telemetry_mem.model_dump() if (telemetry_mem and telemetry_mem.runs_count > 0) else None,
    }
    prompt = (
        "Eres un ingeniero experto en impresión 3D FDM.\n"
        "Redacta un resumen corto, un título de proyecto en español (2 a 4 palabras máximo, ej. 'Robot Articulado Multicolor', 'Soporte Base Laptop', 'Litofanía Fotográfica', 'Organizador Modular', 'Busto Personaje') y elige 1 o 2 alturas recomendadas DENTRO de `allowed_heights`.\n"
        "Responde SOLO JSON válido con:\n"
        "- detected_type_summary (string en español <= 12 palabras)\n"
        "- short_spanish_title (string en español de 2 a 4 palabras máximo)\n"
        "- recommended_heights (array de 1 o 2 números de `allowed_heights`)\n"
        f"Datos: {json.dumps(prompt_ctx, ensure_ascii=False)}"
    )
    raw_json, provider = _call_ai_json(prompt, timeout_sec=8.0)
    summary = default_summary
    rec_heights = list(rec_by_cat[category])

    fname_low = (req.filename or "").lower()
    if category == "lithophane_flat":
        short_title = "Litofanía Fotográfica"
    elif category == "character_organic":
        if "robot" in fname_low or "robo" in fname_low or "mech" in fname_low:
            short_title = "Robot Articulado Multicolor" if req.is_multicolor else "Robot Articulado 3D"
        elif "bust" in fname_low or "head" in fname_low:
            short_title = "Busto Personaje"
        else:
            short_title = "Figura Coleccionable Multicolor" if req.is_multicolor else "Figura Coleccionable 3D"
    elif category == "large_enclosure":
        if "stand" in fname_low or "laptop" in fname_low:
            short_title = "Soporte Base Laptop"
        else:
            short_title = "Organizador Modular"
    else:
        if "stand" in fname_low or "soporte" in fname_low:
            short_title = "Soporte Funcional 3D"
        elif "box" in fname_low or "case" in fname_low or "caja" in fname_low:
            short_title = "Carcasa Protectora 3D"
        else:
            short_title = "Pieza Mecánica Multicolor" if req.is_multicolor else "Pieza Mecánica Funcional"

    allowed_set = set(allowed_by_cat[category])
    if raw_json:
        raw_sum = str(raw_json.get("detected_type_summary") or "").strip()
        if raw_sum:
            summary = raw_sum[:110]
        raw_title = str(raw_json.get("short_spanish_title") or "").strip()
        if raw_title:
            words = raw_title.split()[:4]
            if words:
                short_title = " ".join(words)[:60]
        raw_heights = raw_json.get("recommended_heights")
        if isinstance(raw_heights, list) and raw_heights:
            valid_h = [round(float(h), 2) for h in raw_heights if round(float(h), 2) in allowed_set]
            if valid_h:
                rec_heights = valid_h[:2]

    base_sec = _parse_time_seconds_from_metrics(req.current_slice_metrics)
    if telemetry_mem and telemetry_mem.runs_count > 0 and telemetry_mem.time_calibration_factor != 1.0:
        base_sec = max(120, int(round(base_sec * telemetry_mem.time_calibration_factor)))
    all_resolutions = _build_6_layer_resolutions(
        base_seconds=base_sec,
        printer_id=req.printer_id,
        material=eff_mat,
        nozzle_diameter=req.nozzle_diameter,
        high_speed=req.high_speed_filament,
        recommended_heights=rec_heights,
    )
    if eff_prio == "speed":
        all_resolutions.sort(key=lambda g: (g.estimated_time_seconds, -g.layer_height))
        if all_resolutions:
            fast_ths = {round(g.layer_height, 2) for g in all_resolutions[:2]}
            all_resolutions = [
                g.model_copy(update={"is_recommended": round(g.layer_height, 2) in fast_ths})
                for g in all_resolutions
            ]
    filtered_resolutions = [g for g in all_resolutions if round(g.layer_height, 2) in allowed_set]
    contextual_options = _build_contextual_fixed_options(
        category=category,
        base_seconds=base_sec,
        printer_id=req.printer_id,
        material=eff_mat,
        nozzle_diameter=req.nozzle_diameter,
        high_speed=req.high_speed_filament,
        has_supports=req.has_supports,
        is_multicolor=req.is_multicolor,
        hero_face_detected=req.hero_face_detected or (category == "character_organic") or req.priority == "character_faces",
        current_layer_height=req.layer_height,
        color_list=req.color_list,
        priority=req.priority,
        overhang_ratio=req.overhang_ratio,
        rot_x=req.rot_x,
        rot_y=req.rot_y,
        rot_z=req.rot_z,
        best_euler=best_euler,
        dimensions_mm=req.dimensions_mm,
        base_contact_area_mm2=req.base_contact_area_mm2,
        parts_count=req.parts_count,
    )

    min_h = min(allowed_by_cat[category])
    max_h = max(allowed_by_cat[category])
    cat_labels = {
        "lithophane_flat": "Modo Litofanía",
        "character_organic": "Modo Personaje/Orgánico",
        "mechanical_functional": "Modo Pieza Mecánica",
        "large_enclosure": "Modo Caja/Prototipo Grande",
    }
    has_flat_base = float(getattr(req, "base_contact_area_mm2", 0.0) or 0.0) >= 40.0
    base_badge = " · Base Monotónica" if has_flat_base else ""
    telemetry_note = (
        f" · {telemetry_mem.summary_text}"
        if (telemetry_mem and telemetry_mem.runs_count > 0 and telemetry_mem.summary_text)
        else ""
    )
    filter_note = (
        f"{printer.display_name} ({prt_c['q_max_mm3_s']:.0f} mm³/s) · {eff_mat.upper()} · "
        f"Rango seguro: {min_mat_lh:.2f}–{max_mat_lh:.2f} mm ({cat_labels[category]}: {min_h:.2f}–{max_h:.2f} mm) · "
        f"{prt_c['kinematic_note']}{base_badge}.{telemetry_note}"
    )

    presets = [
        AIPresetOption(
            id=opt.preset_id,
            label=opt.label,
            description=opt.description,
            badge=f"{opt.layer_height:.2f} mm",
        )
        for opt in contextual_options
    ]

    return AIAnalyzeModelResponse(
        detected_type_summary=summary,
        short_spanish_title=short_title,
        model_category=category,  # type: ignore[arg-type]
        filter_note=filter_note,
        contextual_options=contextual_options,
        recommended_presets=presets,
        layer_resolutions=filtered_resolutions,
        all_layer_resolutions=all_resolutions,
        provider=provider,  # type: ignore[arg-type]
        telemetry_memory=telemetry_mem if (telemetry_mem and telemetry_mem.runs_count > 0) else None,
        telemetry_badges=list(telemetry_mem.calibrated_badges) if (telemetry_mem and telemetry_mem.runs_count > 0) else [],
    )


def optimize_slice_with_ai(
    req: AIOptimizeSliceRequest,
    best_euler: tuple[float, float, float] | None = None,
) -> AIOptimizeSliceResponse:
    """Fase 2 de Análisis IA: calcula ángulo, soportes, capa, velocidad, flujo y fuzzy_skin."""
    printer = get_printer_config(req.printer_id)
    eff_mat = "pla" if req.lithophane_mode else req.material
    temps = compute_optimal_temperatures(
        req.printer_id,
        eff_mat,
        high_speed=req.high_speed_filament,
        nozzle_diameter=req.nozzle_diameter,
    )
    sup_cal = get_material_support_profile(
        eff_mat,
        priority=req.priority or "balanced",
        is_organic=(
            (req.priority or "").lower() == "character_faces"
            or req.is_multicolor
            or req.overhang_ratio >= 0.14
        ),
    )
    base_z = float(sup_cal["top_z"])
    base_bot_z = float(sup_cal["bottom_z"])
    base_xy = float(sup_cal["xy"])
    sup_interface_layers = int(sup_cal["interface_layers"])
    sup_interface_bottom_layers = int(sup_cal["interface_bottom_layers"])
    sup_interface_spacing = float(sup_cal["interface_spacing"])
    sup_interface_pattern = str(sup_cal["interface_pattern"])
    sup_threshold_angle = int(sup_cal["threshold_angle"])
    bridge_speed = int(sup_cal["bridge_speed"])
    fan_speed = int(sup_cal["fan_speed"])
    adh_type, brim_w, _ = _compute_adhesion_recommendation(
        eff_mat, req.dimensions_mm.z, req.base_contact_area_mm2
    )

    preset = (req.preset_id or "balanced").strip().lower()
    prio = (req.priority or "balanced").strip().lower()
    notes_low = (req.user_notes or "").lower()
    want_fuzzy = (
        preset in ("fuzzy_skin", "fuzzy_fast")
        or "difus" in notes_low
        or "textur" in notes_low
        or "fuzzy" in notes_low
    )

    # Heurística base según estrategia elegida
    strategy_labels = {
        "aesthetic_max": "Acabado Estético Máximo",
        "premium_finish": "Acabado Premium",
        "fuzzy_skin": "Superficie Rugosa (Fuzzy Skin)",
        "fuzzy_fast": "Rápido + Superficie Rugosa",
        "safe_fast": "Rápido Seguro (Anti-Delaminación)",
        "structural_fast": "Rápido Estructural",
        "structural": "Estructural Reforzado",
        "turbo_shielded": "Turbo Blindado Pieza Grande",
        "anti_support_fast": "Rápido Funcional Anti-Soportes",
        "litho_ultra": "Litofanía Ultra HD",
        "litho_hd": "Litofanía Alta Definición",
        "litho_vertical": "Litofanía Vertical Estable",
        "char_premium": "Personaje Premium + Soportes Orgánicos",
        "char_ultra": "Ultra Detalle Rostro / Miniatura",
        "char_smooth": "Figura Suave Equilibrada",
        "balanced": "Equilibrado General",
        "speed_opt": "Optimizar Velocidad",
        "anti_support_angle": "Ángulo Anti-Soporte",
    }
    target_lh = float(req.target_layer_height) if req.target_layer_height is not None else None
    base_label = strategy_labels.get(preset, "Optimización IA")
    strategy_label = f"{base_label} ({target_lh:.2f} mm)" if target_lh is not None else base_label

    max_printer_speed = compute_heterogeneous_speed_cap(
        [printer.max_volumetric_flow_mm3_s],
        [eff_mat],
        nozzle_diameter=req.nozzle_diameter,
    )["max_linear_speed"]
    machine_limits = get_machine_thermal_kinematic_limits(req.printer_id)
    profile_id = resolve_profile_id(req.printer_id)
    q_max_mat = float(machine_limits["max_volumetric_speed"].get(eff_mat, 12.0))
    outer_range = machine_limits["outer_wall_speed_range"].get(eff_mat, (55, 110))
    line_w = round(req.nozzle_diameter * 1.05, 2)

    mat_c = get_material_constraints(eff_mat, req.nozzle_diameter)
    prt_c = get_printer_constraints(req.printer_id, eff_mat, req.nozzle_diameter)
    max_lh = float(mat_c["max_layer"])
    min_lh = float(mat_c["min_layer"])
    layer_height = round(max(min_lh, min(max_lh, target_lh)), 2) if target_lh is not None else max(min_lh, 0.20)
    outer_speed = min(outer_range[1], max(outer_range[0], int(round(max_printer_speed * 0.65))))
    if prt_c["speed_cap"] is not None:
        outer_speed = min(outer_speed, int(prt_c["speed_cap"]))
    if mat_c["speed_cap"] is not None:
        outer_speed = min(outer_speed, int(mat_c["speed_cap"]))
    flow_ratio = 0.98 if eff_mat in ("petg", "abs") else 1.00
    infill_density = 15
    nozzle_temp = int(temps["nozzle_temp"])
    apply_rot = False
    rx, ry, rz = req.rot_x, req.rot_y, req.rot_z
    supports_req = req.overhang_ratio >= 0.08
    sup_type = "tree(auto)"
    sup_style = (
        "organic"
        if prio in ("quality", "character_faces")
        else ("tree_slim" if prio == "speed" else "tree_hybrid")
    )
    z_dist = base_z
    explanation = f"Capa {layer_height:.2f} mm calibrada con límites físicos de {printer.display_name}."

    if preset in ("litho_ultra", "litho_hd", "litho_vertical"):
        if target_lh is None:
            layer_height = 0.08 if preset == "litho_ultra" else 0.12
        outer_speed = max(35, min(60, int(round(outer_range[0] * 0.72))))
        infill_density = 100
        supports_req = False
        if preset == "litho_vertical":
            adh_type = "brim"
            brim_w = 10.0
        explanation = f"Litofanía {layer_height:.2f} mm, relleno 100% rectilíneo y {outer_speed} mm/s anti-ghosting."
    elif preset in ("premium_finish", "aesthetic_max", "char_premium", "char_ultra", "char_smooth", "anti_scar_supports"):
        if target_lh is None and preset != "anti_scar_supports":
            layer_height = 0.08 if preset == "char_ultra" else (0.16 if preset == "char_smooth" else 0.12)
        if preset in ("char_ultra", "char_premium") or layer_height <= 0.12:
            outer_speed = 40 if eff_mat in ("petg", "tpu", "tpe") else 45
        else:
            outer_speed = max(35, min(outer_range[1], int(round(outer_range[0] * 0.85))))
        z_dist = base_z
        if preset in ("char_premium", "anti_scar_supports"):
            supports_req = req.overhang_ratio >= 0.06
            sup_type = "tree(auto)"
            sup_style = "organic"
        explanation = (
            f"Capa {layer_height:.2f} mm, pared externa a {outer_speed} mm/s y "
            f"soporte {sup_style} (Z {z_dist:.2f} mm, XY {base_xy:.2f} mm, puente {bridge_speed} mm/s)."
        )
    elif preset in ("fuzzy_skin", "fuzzy_fast"):
        if target_lh is None:
            layer_height = 0.24 if preset == "fuzzy_fast" else 0.20
        outer_speed = max(45, min(outer_range[1], int(round(outer_range[0] * 0.95))))
        explanation = f"Superficie Rugosa exterior en {layer_height:.2f} mm para disimular líneas de capa con textura uniforme."
    elif preset == "solid_100":
        if target_lh is None:
            layer_height = 0.16
        outer_speed = max(40, min(outer_range[1], int(round(outer_range[0] * 0.90))))
        infill_density = 100
        supports_req = req.overhang_ratio >= 0.10
        sup_type = "normal(auto)"
        sup_style = "snug"
        explanation = f"Capa {layer_height:.2f} mm con relleno 100% sólido para bloqueo total de luz y máxima rigidez en trazos finos."
    elif preset in ("speed_opt", "safe_fast", "structural_fast", "structural", "turbo_shielded"):
        if target_lh is None:
            layer_height = 0.28 if preset == "turbo_shielded" else (0.20 if preset == "structural" else 0.24)
        outer_speed = outer_range[1]
        infill_density = 25 if preset == "structural" else (20 if preset == "structural_fast" else 12)
        supports_req = req.overhang_ratio >= 0.14
        sup_style = "snug" if preset in ("structural", "structural_fast") else "tree_slim"
        if preset in ("structural", "structural_fast"):
            sup_type = "normal(auto)"
        explanation = f"Capa {layer_height:.2f} mm protegida por 0.90·Q_max ({q_max_mat:.0f} mm³/s) y compensación térmica."
    elif preset in ("anti_support_angle", "anti_support_fast"):
        if best_euler is not None and (
            abs(best_euler[0] - req.rot_x) > 3.0 or abs(best_euler[1] - req.rot_y) > 3.0
        ):
            apply_rot = True
            rx, ry, rz = best_euler
            supports_req = req.overhang_ratio >= 0.18
            sup_style = "tree_slim"
            explanation = f"Orientación optimizada a ({rx:.1f}°, {ry:.1f}°, {rz:.1f}°) en {layer_height:.2f} mm para reducir soportes."
        else:
            apply_rot = True
            rx = round((req.rot_x + 35.0) % 360.0, 1)
            supports_req = False if req.overhang_ratio < 0.14 else True
            explanation = f"Inclinación estratégica ({rx:.1f}°) en {layer_height:.2f} mm para evitar voladizos."

    if not apply_rot and best_euler is not None and prio in ("speed", "character_faces") and req.overhang_ratio >= 0.12:
        if abs(best_euler[0] - req.rot_x) > 5.0 or abs(best_euler[1] - req.rot_y) > 5.0:
            apply_rot = True
            rx, ry, rz = best_euler

    prompt_ctx = {
        "printer_id": req.printer_id,
        "profile_id": profile_id,
        "printer_profile": {
            "vendor": printer.vendor,
            "model_name": printer.model_name,
            "display_name": printer.display_name,
            "bed_shape": printer.bed_shape,
            "gcode_flavor": printer.gcode_flavor,
            "kinematics": printer.kinematics,
            "estimated_q_max": printer.max_volumetric_flow_mm3_s,
            "is_multicolor": printer.is_multicolor,
            "tool_count": printer.extruder_slots,
            "has_heated_chamber": printer.has_heated_chamber,
            "is_high_speed": printer.is_high_speed,
            "nozzle_diameter": req.nozzle_diameter,
        },
        "printer_max_speed": max_printer_speed,
        "machine_limits": {
            "q_max_mm3_s": q_max_mat,
            "outer_wall_speed_range_mms": outer_range,
            "default_acceleration": machine_limits["default_acceleration"],
            "outer_wall_acceleration": machine_limits["outer_wall_acceleration"],
            "v_max_at_0_20mm": round(q_max_mat / (0.20 * line_w), 1),
            "v_max_at_0_28mm": round(q_max_mat / (0.28 * line_w), 1),
        },
        "material": eff_mat,
        "nozzle_diameter": req.nozzle_diameter,
        "preset_id": preset,
        "user_notes": req.user_notes,
        "current_rotation": {"rot_x": req.rot_x, "rot_y": req.rot_y, "rot_z": req.rot_z},
        "best_euler_candidate": best_euler,
        "dimensions_mm": req.dimensions_mm.model_dump(),
        "overhang_ratio": round(req.overhang_ratio, 3),
        "base_contact_area_mm2": round(req.base_contact_area_mm2, 1),
        "current_support_config": req.current_support_config,
        "current_slice_metrics": req.current_slice_metrics,
        "default_temp": nozzle_temp,
    }
    prompt = (
        "Eres el ingeniero jefe de laminado FDM. Optimiza conjuntamente rotación, soportes y calidad.\n"
        "RESPETA OBLIGATORIAMENTE `machine_limits` (`q_max_mm3_s` y `outer_wall_speed_range_mms`): "
        "nunca sugieras velocidades de T1 Pro para V400, Creator 5 Pro, Super Racer o Ender 3 S1 Pro.\n"
        "Si el usuario pide sin soportes o preset 'anti_support_angle', evalúa inclinar 30-45° o usar best_euler_candidate.\n"
        "Responde SOLO JSON válido con:\n"
        "strategy_label (string), explanation (string en español max 180 chars), "
        "apply_rotation (bool), rot_x (float), rot_y (float), rot_z (float), "
        "supports_required (bool), support_type ('tree(auto)'|'normal(auto)'), "
        "support_on_build_plate_only (bool), support_z_distance (float 0.12..0.35), "
        "layer_height (float 0.12..0.28), outer_wall_speed (int 35..260), "
        "flow_ratio (float 0.90..1.05), nozzle_temp (int), infill_density (int 8..100), "
        "fuzzy_skin (bool), fuzzy_skin_thickness (float 0.15..0.35), fuzzy_skin_point_distance (float 0.3..0.8).\n"
        f"Datos: {json.dumps(prompt_ctx, ensure_ascii=False)}"
    )
    raw_json, provider = _call_ai_json(prompt, timeout_sec=8.0)
    fuzzy_thick = 0.25
    fuzzy_dist = 0.40
    sup_plate_only = True
    if raw_json:
        if raw_json.get("strategy_label"):
            strategy_label = str(raw_json["strategy_label"])[:60]
        if raw_json.get("explanation"):
            explanation = str(raw_json["explanation"])[:220]
        if isinstance(raw_json.get("apply_rotation"), bool):
            apply_rot = raw_json["apply_rotation"]
        for key, default_val in (("rot_x", rx), ("rot_y", ry), ("rot_z", rz)):
            try:
                if raw_json.get(key) is not None:
                    val = float(raw_json[key])
                    if key == "rot_x":
                        rx = val
                    elif key == "rot_y":
                        ry = val
                    else:
                        rz = val
            except (TypeError, ValueError):
                pass
        if isinstance(raw_json.get("supports_required"), bool):
            supports_req = raw_json["supports_required"]
        if raw_json.get("support_type") in ("tree(auto)", "normal(auto)", "tree(manual)", "normal(manual)"):
            sup_type = str(raw_json["support_type"])
        if isinstance(raw_json.get("support_on_build_plate_only"), bool):
            sup_plate_only = raw_json["support_on_build_plate_only"]
        try:
            if raw_json.get("support_z_distance") is not None:
                z_dist = round(max(0.10, min(0.40, float(raw_json["support_z_distance"]))), 2)
        except (TypeError, ValueError):
            pass
        try:
            if target_lh is None and raw_json.get("layer_height") is not None:
                layer_height = round(max(min_lh, min(max_lh, float(raw_json["layer_height"]))), 2)
        except (TypeError, ValueError):
            pass
        try:
            if raw_json.get("outer_wall_speed") is not None:
                outer_speed = max(30, min(max_printer_speed, int(round(float(raw_json["outer_wall_speed"])))))
        except (TypeError, ValueError):
            pass
        try:
            if raw_json.get("flow_ratio") is not None:
                flow_ratio = round(max(0.88, min(1.08, float(raw_json["flow_ratio"]))), 2)
        except (TypeError, ValueError):
            pass
        try:
            if raw_json.get("nozzle_temp") is not None:
                nozzle_temp = max(175, min(300, int(round(float(raw_json["nozzle_temp"])))))
        except (TypeError, ValueError):
            pass
        try:
            if raw_json.get("infill_density") is not None:
                infill_density = max(5, min(100, int(round(float(raw_json["infill_density"])))))
        except (TypeError, ValueError):
            pass
        if isinstance(raw_json.get("fuzzy_skin"), bool):
            want_fuzzy = raw_json["fuzzy_skin"] or preset == "fuzzy_skin"
        try:
            if raw_json.get("fuzzy_skin_thickness") is not None:
                fuzzy_thick = round(max(0.10, min(0.50, float(raw_json["fuzzy_skin_thickness"]))), 2)
        except (TypeError, ValueError):
            pass
        try:
            if raw_json.get("fuzzy_skin_point_distance") is not None:
                fuzzy_dist = round(max(0.20, min(1.20, float(raw_json["fuzzy_skin_point_distance"]))), 2)
        except (TypeError, ValueError):
            pass

    # Seguro físico obligatorio de caudal volumétrico Q_max = h * w * v
    flow_guard = clamp_speed_by_volumetric_flow(
        req.printer_id,
        eff_mat,
        layer_height,
        line_w,
        {"outer_wall_speed": outer_speed},
        high_speed=req.high_speed_filament,
    )
    outer_speed = int(flow_guard["clamped_speeds"]["outer_wall_speed"])
    if prt_c["speed_cap"] is not None:
        outer_speed = min(outer_speed, int(prt_c["speed_cap"]))
    if mat_c["speed_cap"] is not None:
        outer_speed = min(outer_speed, int(mat_c["speed_cap"]))
    temp_boost = int(flow_guard.get("temp_boost_c") or 0)
    if temp_boost > 0:
        nozzle_temp = min(300, nozzle_temp + temp_boost)

    # Blindar calibración anti-cicatriz por material (nunca soldar PETG)
    if preset == "anti_scar_supports" or prio in ("quality", "character_faces"):
        z_dist = float(sup_cal["top_z"])
    else:
        z_dist = round(max(float(sup_cal["top_z_min"]), min(float(sup_cal["top_z_max"]), z_dist)), 2)
    xy_dist = round(max(float(sup_cal["xy_min"]), min(float(sup_cal["xy_max"]), base_xy)), 2)

    changed_params: list[str] = []
    cur_prof = req.current_profile or {}
    cur_sup = req.current_support_config or {}
    if apply_rot:
        changed_params.append(f"Rotación 3D ({rx:.0f}°, {ry:.0f}°, {rz:.0f}°)")
    if cur_prof.get("layer_height") is not None and abs(float(cur_prof["layer_height"]) - layer_height) >= 0.01:
        changed_params.append(f"Altura de capa: {layer_height:.2f} mm")
    if cur_sup.get("support_top_z_distance") is None or abs(float(cur_sup.get("support_top_z_distance") or 0) - z_dist) >= 0.01:
        changed_params.append(f"Soporte Z sup: {z_dist:.2f} mm")
    if cur_sup.get("support_object_xy_distance") is None or abs(float(cur_sup.get("support_object_xy_distance") or 0) - xy_dist) >= 0.02:
        changed_params.append(f"Soporte XY: {xy_dist:.2f} mm")
    if str(cur_sup.get("support_style") or "") != sup_style:
        changed_params.append(f"Estilo soporte: {sup_style}")
    if want_fuzzy:
        changed_params.append("Superficie Rugosa ON")

    manual_set = set(getattr(req, "manual_overrides", None) or [])
    if manual_set:
        if "layer_height" in manual_set and cur_prof.get("layer_height") is not None:
            layer_height = float(cur_prof["layer_height"])
        if "outer_wall_speed" in manual_set and cur_prof.get("outer_wall_speed") is not None:
            outer_speed = int(cur_prof["outer_wall_speed"])
        if (
            ("infill_density" in manual_set or "sparse_infill_density" in manual_set)
            and cur_prof.get("infill_density") is not None
        ):
            infill_density = int(cur_prof["infill_density"])
        if ("supports" in manual_set or "enable_support" in manual_set) and cur_sup.get("enable_support") is not None:
            supports_req = bool(cur_sup["enable_support"])
        if "support_type" in manual_set and cur_sup.get("support_type"):
            sup_type = cur_sup["support_type"]
        if "support_style" in manual_set and cur_sup.get("support_style"):
            sup_style = str(cur_sup["support_style"])
        if ("adhesion_type" in manual_set or "brim_type" in manual_set) and cur_prof.get("adhesion_type"):
            adh_type = cur_prof["adhesion_type"]
        if ("brim_width" in manual_set or "brim_width_mm" in manual_set) and cur_prof.get("brim_width_mm") is not None:
            brim_w = float(cur_prof["brim_width_mm"])
        if "fuzzy_skin" in manual_set and cur_prof.get("fuzzy_skin") is not None:
            want_fuzzy = bool(cur_prof["fuzzy_skin"])

    return AIOptimizeSliceResponse(
        strategy_label=strategy_label,
        explanation=explanation,
        apply_rotation=apply_rot,
        rot_x=round(rx, 2),
        rot_y=round(ry, 2),
        rot_z=round(rz, 2),
        supports_required=supports_req,
        support_type=sup_type,  # type: ignore[arg-type]
        support_style=sup_style,
        support_on_build_plate_only=sup_plate_only,
        support_z_distance=z_dist,
        support_bottom_z_distance=base_bot_z,
        support_xy_distance=xy_dist,
        support_interface_top_layers=sup_interface_layers,
        support_interface_bottom_layers=sup_interface_bottom_layers,
        support_interface_spacing=sup_interface_spacing,
        support_interface_pattern=sup_interface_pattern,
        support_threshold_angle=sup_threshold_angle,
        bridge_speed=bridge_speed,
        fan_speed=fan_speed,
        adhesion_type=adh_type,  # type: ignore[arg-type]
        brim_width_mm=brim_w,
        layer_height=layer_height,
        outer_wall_speed=outer_speed,
        flow_ratio=flow_ratio,
        nozzle_temp=nozzle_temp,
        infill_density=infill_density,
        fuzzy_skin=want_fuzzy,
        fuzzy_skin_thickness=fuzzy_thick,
        fuzzy_skin_point_distance=fuzzy_dist,
        changed_params=changed_params,
        provider=provider,  # type: ignore[arg-type]
    )


def diagnose_print_defect(
    req: AIDefectDiagnoseRequest,
    project_data: dict[str, Any],
) -> AIDefectDiagnoseResponse:
    """Analiza un defecto físico reportado tras imprimir usando los parámetros exactos del proyecto."""
    params = project_data.get("params") if isinstance(project_data.get("params"), dict) else {}
    defect = req.defect_description.strip()
    defect_low = defect.lower()

    cur_lh = float(params.get("layer_height") or 0.20)
    cur_speed = int(params.get("outer_wall_speed") or 120)
    cur_temp = int(params.get("nozzle_temp") or 215)
    cur_bed = int(params.get("bed_temp") or 60)
    cur_flow = float(params.get("flow_ratio") or 1.0)
    cur_z = float(params.get("support_z_distance") or 0.20)
    cur_xy = float(params.get("support_xy_distance") or 0.50)

    proj_pid = str(project_data.get("printer_id") or "creator5_pro_1")
    proj_mat = str(project_data.get("material") or "pla").lower()
    proj_nozzle = float(project_data.get("nozzle_diameter") or 0.4)
    line_w = round(proj_nozzle * 1.05, 2)
    machine_limits = get_machine_thermal_kinematic_limits(proj_pid)
    q_max = float(machine_limits["max_volumetric_speed"].get(proj_mat, 12.0))
    q_real = round(cur_lh * line_w * cur_speed, 2)
    v_max_safe = round(q_max / max(0.02, cur_lh * line_w), 1)
    exceeded_hotend = q_real > (q_max * 0.95)

    corrected: dict[str, Any] = {}
    root_cause = "Desajuste de velocidad/flujo respecto a la geometría del modelo."
    explanation = "Se ajustaron velocidad de pared externa y flujo para estabilizar la extrusión."

    if exceeded_hotend and any(k in defect_low for k in ("delamin", "despeg", "capas", "band", "línea", "linea", "sub", "extrus")):
        safe_speed = max(40, min(int(v_max_safe * 0.85), machine_limits["outer_wall_speed_range"].get(proj_mat, (55, 100))[1]))
        new_temp = min(295, cur_temp + 5)
        corrected = {
            "outer_wall_speed_override": safe_speed,
            "nozzle_temp": new_temp,
            "layer_height_override": cur_lh,
            "flow_ratio_override": round(min(1.03, cur_flow + 0.02), 2),
        }
        root_cause = (
            f"Caudal volumétrico excedido ({q_real:.1f} mm³/s > Q_max {q_max:.1f} mm³/s de {proj_pid} "
            f"a {cur_lh:.2f} mm), causando sub-extrusión/delaminación."
        )
        explanation = (
            f"Recortada pared externa a {safe_speed} mm/s (<= v_max {v_max_safe} mm/s) y +5°C en boquilla ({new_temp}°C)."
        )
    elif any(k in defect_low for k in ("band", "línea", "linea", "capa", "z", "ring", "vibrac", "ghost", "delamin")):
        new_speed = max(45, int(round(cur_speed * 0.68)))
        new_lh = round(max(0.12, cur_lh - 0.04), 2)
        corrected = {
            "outer_wall_speed_override": new_speed,
            "layer_height_override": new_lh,
            "flow_ratio_override": round(max(0.94, cur_flow - 0.02), 2),
        }
        root_cause = f"Velocidad de pared externa ({cur_speed} mm/s) o vibración mecánica generando banding/ringing."
        explanation = f"Reducida pared externa a {new_speed} mm/s, capa a {new_lh} mm y flujo a {corrected['flow_ratio_override']}."
    elif any(k in defect_low for k in ("soport", "cicatriz", "marca", "pegad")):
        new_z = round(min(0.32, cur_z + 0.06), 2)
        new_xy = round(min(1.00, cur_xy + 0.15), 2)
        corrected = {
            "supports": True,
            "support_type": "tree(auto)",
            "support_z_distance": new_z,
            "support_xy_distance": new_xy,
        }
        root_cause = f"Distancia Z de soporte ({cur_z} mm) demasiado pegada al modelo."
        explanation = f"Incrementada separación Z a {new_z} mm y XY a {new_xy} mm con soporte árbol orgánico."
    elif any(k in defect_low for k in ("hilo", "string", "telara", "babeo")):
        new_temp = max(185, cur_temp - 8)
        corrected = {
            "nozzle_temp": new_temp,
            "flow_ratio_override": round(max(0.93, cur_flow - 0.03), 2),
        }
        root_cause = f"Temperatura de boquilla elevada ({cur_temp}°C) provocando rezume en viajes."
        explanation = f"Reducida temperatura de boquilla a {new_temp}°C y flujo a {corrected['flow_ratio_override']}."
    elif any(k in defect_low for k in ("despeg", "warp", "adher", "primera capa")):
        new_bed = min(110, cur_bed + 5)
        corrected = {
            "bed_temp": new_bed,
            "adhesion_type": "brim",
            "brim_width_mm": 8.0,
        }
        root_cause = f"Adherencia insuficiente en primera capa (cama {cur_bed}°C sin brim amplio)."
        explanation = f"Elevada cama a {new_bed}°C y activado Brim exterior de 8 mm."
    else:
        corrected = {
            "outer_wall_speed_override": max(50, int(round(cur_speed * 0.75))),
            "flow_ratio_override": round(max(0.95, cur_flow - 0.02), 2),
        }

    prompt_ctx = {
        "defect_description": defect,
        "volumetric_audit": {
            "q_real_mm3_s": q_real,
            "q_max_mm3_s": q_max,
            "v_max_safe_mms": v_max_safe,
            "exceeded_hotend": exceeded_hotend,
            "machine_limits": machine_limits,
        },
        "project": {
            "printer_id": project_data.get("printer_id"),
            "material": project_data.get("material"),
            "nozzle_diameter": project_data.get("nozzle_diameter"),
            "params": params,
            "metrics": project_data.get("metrics"),
        },
    }
    prompt = (
        "Eres un especialista en control de calidad de impresión 3D FDM.\n"
        "Inspecciona los parámetros exactos del proyecto y el defecto reportado por el usuario.\n"
        "Responde SOLO JSON válido con:\n"
        "- root_cause (string en español citando el parámetro exacto causante)\n"
        "- explanation (string en español max 200 chars con la corrección aplicada)\n"
        "- corrected_params (objeto JSON usando solo claves válidas de: "
        "layer_height_override, outer_wall_speed_override, flow_ratio_override, infill_density_override, "
        "nozzle_temp, bed_temp, supports, support_type, support_z_distance, support_xy_distance, "
        "adhesion_type, brim_width_mm, fuzzy_skin).\n"
        f"Datos: {json.dumps(prompt_ctx, ensure_ascii=False)}"
    )
    raw_json, provider = _call_ai_json(prompt, timeout_sec=8.0)
    if raw_json:
        if raw_json.get("root_cause"):
            root_cause = str(raw_json["root_cause"])[:220]
        if raw_json.get("explanation"):
            explanation = str(raw_json["explanation"])[:240]
        raw_corr = raw_json.get("corrected_params")
        if isinstance(raw_corr, dict) and raw_corr:
            allowed_keys = {
                "layer_height_override",
                "outer_wall_speed_override",
                "flow_ratio_override",
                "infill_density_override",
                "nozzle_temp",
                "bed_temp",
                "supports",
                "support_type",
                "support_z_distance",
                "support_xy_distance",
                "adhesion_type",
                "brim_width_mm",
                "fuzzy_skin",
            }
            filtered = {k: v for k, v in raw_corr.items() if k in allowed_keys}
            if filtered:
                corrected = filtered

    return AIDefectDiagnoseResponse(
        root_cause=root_cause,
        explanation=explanation,
        corrected_params=corrected,
        provider=provider,  # type: ignore[arg-type]
    )


def evaluate_orientations_with_ai(
    geom_result: dict[str, Any],
    *,
    printer_name: str,
    material: str,
) -> AIOrientationsResponse:
    """Enriquece con DeepSeek IA las 5 orientaciones geométricas calculadas con trimesh."""
    raw_options: list[dict[str, Any]] = list(geom_result.get("options") or [])
    recommended_id = str(geom_result.get("recommended_id") or "original")
    is_multicolor = bool(geom_result.get("is_multicolor"))
    multicolor_parts = int(geom_result.get("multicolor_parts_count") or 1)
    model_name = str(geom_result.get("model_name") or "modelo")
    hero_face_detected = bool(geom_result.get("hero_face_detected"))
    hero_face_normal = geom_result.get("hero_face_normal")

    prompt_ctx = {
        "model_name": model_name,
        "printer": printer_name,
        "material": material.upper(),
        "is_multicolor": is_multicolor,
        "multicolor_parts_count": multicolor_parts,
        "hero_face_detected": hero_face_detected,
        "hero_face_normal": hero_face_normal,
        "options": [
            {
                "id": o["id"],
                "title": o["title"],
                "rotation": o["rotation"],
                "z_height_mm": o["z_height_mm"],
                "overhang_ratio_pct": o["overhang_ratio_pct"],
                "contact_area_mm2": o["contact_area_mm2"],
                "stability_warning": o.get("stability_warning"),
                "estimated_time_delta_pct": o["estimated_time_delta_pct"],
                "fits_bed": o["fits_bed"],
                "hero_face_elevation_deg": o.get("hero_face_elevation_deg"),
            }
            for o in raw_options
        ],
    }
    prompt = (
        "Eres un experto en impresión 3D FDM y laminado multicolor (OrcaSlicer). "
        "Analiza estas orientaciones candidatas medidas con trimesh y ya asentadas en Z=0, y devuelve JSON estricto con:\n"
        "- recommended_id: el id de la mejor orientación ('original', 'double_support', 'side_profile', 'back_down', 'tilted_45' o 'tilted_45_alt'). "
        "PRIORIDAD #1 EN TODAS LAS PIEZAS: la estética final tras retirar los soportes, PERO siempre que sea imprimible sin volcarse. "
        "Minimiza `overhang_ratio_pct` (menor área con cicatrices de soporte), protege las caras estéticas/frontales "
        "(NUNCA elijas fits_bed=false o hero_face_elevation_deg < -8° boca abajo si hay alternativa). "
        "Si `hero_face_detected=true` (figuras/miniaturas con rostro <=65 mm), NO elijas inclinaciones ±45° (`tilted_45`, `tilted_45_alt`) solo por ahorrar tiempo si dejan la frente/rostro casi horizontales (anillos concéntricos de escalonado), reducen `contact_area_mm2 < 10 mm²` o empeoran `overhang_ratio_pct` respecto a `original`. "
        "NUNCA elijas una postura alta (>45 mm en Z) con base diminuta (<25 mm²) que se vuelque al imprimir si existe una inclinación a 45° estable, "
        "y en impresoras de cama fija (Delta/CoreXY) acepta bases estrechas (>= 15 mm²) si la altura es moderada (estabilizadas con Brim 8 mm).\n"
        "- explanations: objeto {id: frase_corta_max_150_chars} explicando en español qué mejora y dónde caerán los soportes.\n"
        f"Datos: {json.dumps(prompt_ctx, ensure_ascii=False)}"
    )

    raw_json, provider = _call_ai_json(prompt, timeout_sec=8.0)
    opt_by_id = {str(o["id"]): o for o in raw_options}
    valid_ids = set(opt_by_id.keys())
    ai_explanations: dict[str, str] = {}
    if raw_json:
        cand_rec = str(raw_json.get("recommended_id") or "")
        if cand_rec in valid_ids:
            cand_obj = opt_by_id[cand_rec]
            cand_elev = cand_obj.get("hero_face_elevation_deg")
            cand_area = float(cand_obj.get("contact_area_mm2", 0.0))
            cand_dz = float(cand_obj.get("z_height_mm", 0.0))
            cand_rot = cand_obj.get("rotation") or {}
            cand_rx = abs(float(cand_rot.get("rx", 0.0) or 0.0))
            cand_ry = abs(float(cand_rot.get("ry", 0.0) or 0.0))
            cand_ovh = float(cand_obj.get("overhang_ratio_pct", 0.0))
            orig_opt = opt_by_id.get("original")
            orig_ovh = float(orig_opt.get("overhang_ratio_pct", 100.0)) if orig_opt else 100.0
            is_tilted_face_stairstep = bool(
                hero_face_detected
                and orig_opt is not None
                and bool(orig_opt.get("fits_bed", False))
                and float(orig_opt.get("z_height_mm", 0.0)) <= 65.0
                and (cand_rx >= 25.0 or cand_ry >= 25.0)
                and (cand_area < 10.0 or cand_ovh >= orig_ovh)
            )
            is_face_down = hero_face_detected and cand_elev is not None and float(cand_elev) < -8.0
            is_tall_unstable = cand_dz > 45.0 and cand_area < 25.0
            has_viable_alt = any(
                bool(o["fits_bed"])
                and float(o.get("contact_area_mm2", 0.0)) >= 15.0
                and not (float(o.get("z_height_mm", 0.0)) > 45.0 and float(o.get("contact_area_mm2", 0.0)) < 25.0)
                and not (
                    hero_face_detected
                    and o.get("hero_face_elevation_deg") is not None
                    and float(o["hero_face_elevation_deg"]) < -8.0
                )
                for o in raw_options
            )
            if is_tilted_face_stairstep:
                recommended_id = "original"
            elif (
                not is_face_down
                and not is_tall_unstable
                and bool(cand_obj["fits_bed"])
                and cand_area >= 15.0
            ) or not has_viable_alt:
                recommended_id = cand_rec
        raw_exp = raw_json.get("explanations")
        if isinstance(raw_exp, dict):
            for k, v in raw_exp.items():
                if str(k) in valid_ids and isinstance(v, str) and v.strip():
                    ai_explanations[str(k)] = v.strip()[:180]

    options_models: list[OrientationOption] = []
    for o in raw_options:
        oid = str(o["id"])
        rot = o["rotation"]
        raw_per_obj = o.get("per_object_rotations") or {}
        per_obj_models = {
            str(k): OrientationRotation(
                rx=float(v["rx"]),
                ry=float(v["ry"]),
                rz=float(v["rz"]),
            )
            for k, v in raw_per_obj.items()
            if isinstance(v, dict)
        }
        options_models.append(
            OrientationOption(
                id=oid,
                title=str(o["title"]),
                badge=str(o["badge"]),
                rotation=OrientationRotation(
                    rx=float(rot["rx"]),
                    ry=float(rot["ry"]),
                    rz=float(rot["rz"]),
                ),
                z_height_mm=float(o["z_height_mm"]),
                overhang_ratio_pct=float(o["overhang_ratio_pct"]),
                contact_area_mm2=float(o["contact_area_mm2"]),
                estimated_time_delta_pct=str(o["estimated_time_delta_pct"]),
                explanation=ai_explanations.get(oid, str(o["explanation"])),
                stability_warning=o.get("stability_warning"),
                fits_bed=bool(o["fits_bed"]),
                is_recommended=(oid == recommended_id),
                quaternion=o.get("quaternion"),
                per_object_rotations=per_obj_models,
            )
        )

    options_models.sort(
        key=lambda m: (
            0 if m.is_recommended else 1,
            0 if m.fits_bed else 1,
            1 if m.stability_warning else 0,
        )
    )

    return AIOrientationsResponse(
        mesh_id=str(geom_result.get("mesh_id") or ""),
        model_name=model_name,
        is_multicolor=is_multicolor,
        multicolor_parts_count=multicolor_parts,
        ai_provider=provider,  # type: ignore[arg-type]
        hero_face_detected=hero_face_detected,
        hero_face_normal=hero_face_normal,
        recommended_id=recommended_id,
        target_object_id=geom_result.get("target_object_id"),
        flat_base_preserved_ids=list(geom_result.get("flat_base_preserved_ids") or []),
        options=options_models,
    )


def analyze_supports_ai_for_plate(
    pieces_geom: list[dict[str, Any]],
    *,
    material: str,
    printer_id: str,
    lang: str = "es",
) -> dict[str, Any]:
    """Evalúa soportes óptimos por pieza (Árbol vs Normal vs Sin Soportes) con IA (<=6.5s) y fallback local."""
    mat = (material or "pla").lower()
    is_en = (lang or "es").lower() == "en"
    z_dist = round(float(DEFAULT_SUPPORT_Z_BY_MATERIAL.get(mat, 0.20)), 2)
    xy_dist = 0.60
    telemetry_mem = None
    try:
        from app.core.print_telemetry_recorder import get_printer_material_telemetry_insights

        telemetry_mem = get_printer_material_telemetry_insights(printer_id, mat, limit=15)
    except Exception:
        telemetry_mem = None

    heuristic_pieces: list[dict[str, Any]] = []
    for g in pieces_geom:
        ov_pct = float(g.get("overhang_percent", 0.0))
        flat_pct = float(g.get("flat_overhang_percent", 0.0))
        mean_z = float(g.get("mean_z_mm", 0.0))
        hits_bed = float(g.get("hits_bed_ratio", 1.0))
        hits_model = float(g.get("hits_model_ratio", 0.0))
        base_area = float(g.get("base_area_mm2", 0.0))
        slender = float(g.get("slenderness", 1.0))

        max_z = float(g.get("max_z_mm", 0.0))
        organic_pct = float(g.get("organic_overhang_percent", max(0.0, 100.0 - flat_pct)))
        is_fast_printer = any(tok in (printer_id or "").lower() for tok in ("t1", "v400", "creator5"))

        if ov_pct < 1.8:
            rec_type = "none"
            rec_style = "default"
            conf = 0.92
            reason = (
                "Minimal overhangs (<1.8%): printable without supports."
                if is_en
                else "Voladizos mínimos (<1.8%): imprimible sin soportes."
            )
        elif flat_pct >= 55.0 and mean_z <= 45.0 and hits_bed >= 0.65:
            rec_type = "normal(auto)"
            rec_style = "snug"
            conf = 0.88
            reason = (
                f"Wide flat overhang ({flat_pct:.0f}%) at low height ({mean_z:.1f} mm): Normal Snug gives cleaner underside finish."
                if is_en
                else f"Techo plano amplio ({flat_pct:.0f}%) a baja altura ({mean_z:.1f} mm): Normal Snug ofrece mejor acabado inferior."
            )
        elif hits_model >= 0.45 and flat_pct >= 40.0:
            rec_type = "tree(hybrid)"
            rec_style = "tree_hybrid"
            conf = 0.84
            reason = (
                f"Overhangs above model surfaces ({hits_model*100:.0f}%): Hybrid Tree balances support and easy removal."
                if is_en
                else f"Voladizos sobre el propio modelo ({hits_model*100:.0f}%): Árbol Híbrido facilita el desprendimiento."
            )
        elif max_z > 120.0 and is_fast_printer:
            rec_type = "tree(auto)"
            rec_style = "tree_strong"
            conf = 0.87
            reason = (
                f"Tall part ({max_z:.0f} mm) on high-speed printer: Strong Tree prevents wobble at high accelerations."
                if is_en
                else f"Pieza alta ({max_z:.0f} mm) en impresora rápida: Árbol Fuerte evita vibraciones a alta aceleración."
            )
        elif mean_z < 35.0 and ov_pct < 12.0 and mat != "petg":
            rec_type = "tree(auto)"
            rec_style = "tree_slim"
            conf = 0.86
            reason = (
                f"Light low overhangs ({ov_pct:.1f}%): Slim Tree saves filament and leaves minimal marks."
                if is_en
                else f"Voladizos ligeros a baja altura ({ov_pct:.1f}%): Árbol Delgado ahorra material y facilita el retiro."
            )
        else:
            rec_type = "tree(auto)"
            rec_style = "organic"
            conf = 0.89
            reason = (
                f"Curved/organic overhangs ({organic_pct:.0f}%): Organic Tree avoids scarring vertical walls."
                if is_en
                else f"Superficies curvas/aisladas ({organic_pct:.0f}%): Árbol Orgánico evita marcas en paredes."
            )

        requires_brim = (
            base_area < 250.0
            or slender > 3.5
            or (
                telemetry_mem is not None
                and telemetry_mem.recurring_detachment
                and (max_z > 60.0 or slender > 2.5 or base_area < 350.0)
            )
        )
        heuristic_pieces.append(
            {
                "object_id": str(g.get("object_id") or "obj_1"),
                "name": str(g.get("name") or "Pieza"),
                "recommended_type": rec_type,
                "recommended_style": rec_style,
                "confidence": conf,
                "reason": reason,
                "suggested_settings": {
                    "support_threshold_angle": 45 if ov_pct >= 5.0 else 50,
                    "support_top_z_distance": z_dist,
                    "support_object_xy_distance": xy_dist,
                    "requires_brim": requires_brim,
                },
                "metrics": {
                    "object_id": str(g.get("object_id") or "obj_1"),
                    "name": str(g.get("name") or "Pieza"),
                    "overhang_percent": ov_pct,
                    "flat_overhang_percent": flat_pct,
                    "organic_overhang_percent": float(g.get("organic_overhang_percent", 0.0)),
                    "mean_z_mm": mean_z,
                    "max_z_mm": float(g.get("max_z_mm", 0.0)),
                    "hits_bed_ratio": hits_bed,
                    "hits_model_ratio": hits_model,
                    "base_area_mm2": base_area,
                    "slenderness": slender,
                },
                "contact_clusters": list(g.get("contact_clusters") or []),
            }
        )

    source = "HEURISTICA_LOCAL"
    try:
        compact_payload = [
            {
                "object_id": p["object_id"],
                "name": p["name"],
                **{k: v for k, v in p["metrics"].items() if k not in ("object_id", "name")},
            }
            for p in heuristic_pieces
        ]
        prompt = (
            f"You are an expert FDM 3D printing engineer. Analyze overhang metrics per part for printer '{printer_id}' "
            f"and material '{mat.upper()}'. Reply ONLY with JSON: "
            '{"summary": "<1 concise sentence>", "pieces": [{"object_id": "...", "recommended_type": "tree(auto)|normal(auto)|tree(hybrid)|none", "recommended_style": "default|tree_slim|tree_strong|tree_hybrid|organic|grid|snug", "confidence": 0.0-1.0, "reason": "<1 short technical sentence>"}]}. '
            f"Language: {'English' if is_en else 'Spanish'}.\nParts: {json.dumps(compact_payload, ensure_ascii=False)}"
        )
        ai_json, _provider = _call_ai_json(prompt, timeout_sec=6.5)
        if isinstance(ai_json, dict) and isinstance(ai_json.get("pieces"), list):
            by_id = {str(it.get("object_id")): it for it in ai_json["pieces"] if isinstance(it, dict)}
            valid_types = {"tree(auto)", "normal(auto)", "tree(hybrid)", "none"}
            valid_styles = {"default", "tree_slim", "tree_strong", "tree_hybrid", "organic", "grid", "snug"}
            for p in heuristic_pieces:
                ai_p = by_id.get(p["object_id"])
                if ai_p:
                    rt = str(ai_p.get("recommended_type") or "")
                    if rt in valid_types:
                        p["recommended_type"] = rt
                    rs = str(ai_p.get("recommended_style") or "")
                    if rs in valid_styles:
                        p["recommended_style"] = rs
                    if ai_p.get("reason"):
                        p["reason"] = str(ai_p["reason"])[:220]
                    try:
                        c = float(ai_p.get("confidence", p["confidence"]))
                        p["confidence"] = round(max(0.1, min(1.0, c)), 2)
                    except (TypeError, ValueError):
                        pass
            source = "AI"
            summary = str(ai_json.get("summary") or "")[:240]
        else:
            summary = ""
    except Exception:
        summary = ""

    # Tipo global predominante (ignorando 'none' si alguna pieza requiere soporte)
    non_none = [p["recommended_type"] for p in heuristic_pieces if p["recommended_type"] != "none"]
    overall_type = max(set(non_none), key=non_none.count) if non_none else "none"
    if not summary:
        if overall_type == "none":
            summary = (
                "Model printable without supports based on overhang geometry."
                if is_en
                else "Modelo imprimible sin soportes según la geometría de voladizos."
            )
        else:
            summary = (
                f"Recommended {overall_type} for {mat.upper()} (Z={z_dist:.2f} mm, XY={xy_dist:.2f} mm)."
                if is_en
                else f"Recomendado {overall_type} para {mat.upper()} (Z={z_dist:.2f} mm, XY={xy_dist:.2f} mm)."
            )

    return {
        "source": source,
        "summary": summary,
        "overall_recommended_type": overall_type,
        "pieces": heuristic_pieces,
        "telemetry_memory": telemetry_mem.model_dump() if (telemetry_mem and telemetry_mem.runs_count > 0) else None,
        "telemetry_badges": list(telemetry_mem.calibrated_badges) if (telemetry_mem and telemetry_mem.runs_count > 0) else [],
    }
