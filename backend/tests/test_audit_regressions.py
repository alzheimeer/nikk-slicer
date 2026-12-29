#!/usr/bin/env python3
"""
Pruebas de regresión derivadas de la auditoría empírica de nikk-slicer:
1. Miniatura multicolor individual en Creator 5 Pro (PETG): arquetipo, temp <= 232/236,
   velocidad <= 45, torre 20 mm / 8 mm³, sin purga en relleno, cámara 0, Z=0.28.
2. Lote de 2 miniaturas: mantiene protección de miniatura, respeta outer_wall_speed_override=45
   en capas <= 0.12 mm, y nombres únicos derivados del stem en import_models_to_plate.
3. Pieza funcional esbelta en FLSUN V400 (PLA): no se clasifica como PLANAR_OBJECT_OR_BOX,
   sin rot_x=30°, sin temp_boost a 229°C, soporte Z >= 0.24 mm.
4. Guardia anti-escalonado facial en evaluate_orientations_with_ai.
5. Error legible en español cuando FlashForge LAN devuelve Printer is busy / ReadError.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import get_printer_config
from app.connectors import flashforge_lan
from app.core.ai_copilot import _heuristic_recommend, evaluate_orientations_with_ai
from app.core.json_patcher import patch_profiles_for_job
from app.core.mesh_analyzer import analyze_model_file, import_models_to_plate
from app.models.schemas import AIRecommendRequest, DimensionsMM, ExtruderSlotConfig, SliceRequest

MANU_BOLSO = REPO_ROOT / "modelopruebas" / "manuela" / "manu-conBolsoAmiga.3mf"
MANU_BRASOS = REPO_ROOT / "modelopruebas" / "manuela" / "manu-brasosAbiertos.3mf"
MANU_DOS_DEDOS = REPO_ROOT / "modelopruebas" / "manuela" / "manu-dosDedos.3mf"
CUCHARILLA = REPO_ROOT / "modelopruebas" / "cucharilla_endoscopio_5_5mm_29mm.stl"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_miniature_single_c5pro_petg(tmp_path: Path):
    assert MANU_BOLSO.is_file(), f"Falta modelo de prueba: {MANU_BOLSO}"
    printer = get_printer_config("creator5_pro")
    analysis = analyze_model_file(MANU_BOLSO, printer, material="petg")

    assert analysis.detected_recipe is not None
    assert analysis.detected_recipe.archetype == "MINIATURE_MULTICOLOR"
    assert analysis.detected_recipe.params["nozzle_temp"] <= 232
    assert analysis.detected_recipe.params["nozzle_temp_initial_layer"] <= 236
    assert analysis.detected_recipe.params["support_top_z_distance"] == 0.28
    assert analysis.detected_recipe.params["prime_volume"] == 8
    assert analysis.detected_recipe.params["flush_into_infill"] is False

    req_rec = AIRecommendRequest(
        printer_id="creator5_pro",
        material="petg",
        dimensions_mm=DimensionsMM(**analysis.dimensions_mm.model_dump()),
        overhang_ratio=analysis.overhang_ratio,
        base_contact_area_mm2=analysis.base_contact_area_mm2,
        is_watertight=analysis.is_watertight,
        is_multicolor=True,
        detected_extruder_count=4,
        multimaterial_parts_count=4,
        extruder_colors=["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"],
    )
    rec = _heuristic_recommend(req_rec)
    assert rec.nozzle_temp <= 232
    assert rec.nozzle_temp_initial_layer <= 236
    assert rec.support_on_build_plate_only is True
    assert rec.support_z_distance == 0.28
    assert "purga en relleno" in rec.prime_tower_reason.lower()
    assert "sin purga en relleno" in rec.prime_tower_reason.lower()

    slice_req = SliceRequest(
        mesh_id="test_mini_single",
        printer_id="creator5_pro",
        material="petg",
        quality_preset="estandar",
        nozzle_temp=246,
        nozzle_temp_initial_layer=251,
        bed_temp=80,
        layer_height_override=0.12,
        supports=True,
        support_on_build_plate_only=True,
        enable_prime_tower=True,
        archetype="MINIATURE_MULTICOLOR",
        extruders_config=[
            ExtruderSlotConfig(extruder_index=i, material="petg", color_hex=c, nozzle_temp=246, nozzle_temp_initial_layer=251)
            for i, c in enumerate(["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"])
        ],
    )
    patched = patch_profiles_for_job(
        slice_req,
        tmp_path / "job_single",
        multimaterial_3mf=True,
        is_multicolor=True,
        model_dimensions_mm=(27.38, 18.59, 40.0),
    )
    proc = _load_json(patched.process_json)
    mach = _load_json(patched.machine_json)
    assert float(str(proc["outer_wall_speed"]).rstrip("%")) <= 45.0
    assert str(proc["flush_into_infill"]) == "0"
    assert str(proc["prime_volume"]) == "8"
    assert float(str(proc["prime_tower_width"])) == 20.0
    assert str(mach.get("activate_chamber_temp_control", "0")) == "0"
    for fpath in patched.filament_jsons:
        fdata = _load_json(fpath)
        t_norm = int(float(fdata["nozzle_temperature"][0]))
        t_init = int(float(fdata["nozzle_temperature_initial_layer"][0]))
        assert t_norm <= 232, f"{fpath.name} nozzle_temperature={t_norm} > 232"
        assert t_init <= 236, f"{fpath.name} nozzle_temperature_initial_layer={t_init} > 236"


def test_miniature_batch_respects_outer_wall_speed_and_names(tmp_path: Path):
    slice_req = SliceRequest(
        mesh_id="test_mini_batch",
        printer_id="creator5_pro",
        material="petg",
        quality_preset="estandar",
        nozzle_temp=246,
        nozzle_temp_initial_layer=251,
        bed_temp=80,
        layer_height_override=0.12,
        outer_wall_speed_override=45,
        supports=True,
        support_on_build_plate_only=True,
        enable_prime_tower=True,
        extruders_config=[
            ExtruderSlotConfig(extruder_index=i, material="petg", color_hex=c, nozzle_temp=246, nozzle_temp_initial_layer=251)
            for i, c in enumerate(["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"])
        ],
    )
    patched = patch_profiles_for_job(
        slice_req,
        tmp_path / "job_batch",
        multimaterial_3mf=True,
        is_multicolor=True,
        model_dimensions_mm=(110.0, 45.0, 40.0),
    )
    proc = _load_json(patched.process_json)
    ow = float(str(proc["outer_wall_speed"]).rstrip("%"))
    assert ow <= 45.0, f"Se esperaba outer_wall_speed <= 45, se obtuvo {ow}"
    for fpath in patched.filament_jsons:
        fdata = _load_json(fpath)
        assert int(float(fdata["nozzle_temperature"][0])) <= 232

    assert MANU_BRASOS.is_file() and MANU_DOS_DEDOS.is_file()
    _resolved_id, _base, imported = import_models_to_plate(
        [
            (MANU_BRASOS, MANU_BRASOS.name),
            (MANU_DOS_DEDOS, MANU_DOS_DEDOS.name),
        ],
        base_mesh_id=None,
    )
    names = [obj.name for obj in imported]
    assert "manu-brasosAbiertos" in names, f"Nombres obtenidos: {names}"
    assert "manu-dosDedos" in names, f"Nombres obtenidos: {names}"
    assert len(set(names)) == len(names), f"Nombres duplicados: {names}"


def test_slender_functional_v400_pla(tmp_path: Path):
    assert CUCHARILLA.is_file(), f"Falta modelo de prueba: {CUCHARILLA}"
    printer = get_printer_config("flsun_v400")
    analysis = analyze_model_file(CUCHARILLA, printer, material="pla")

    assert analysis.detected_recipe is not None
    assert analysis.detected_recipe.archetype == "SLENDER_FUNCTIONAL", (
        f"Se esperaba SLENDER_FUNCTIONAL, se obtuvo {analysis.detected_recipe.archetype}"
    )
    rot = analysis.detected_recipe.suggested_rotation or {}
    assert rot.get("rot_x") != 30.0

    rec = _heuristic_recommend(
        AIRecommendRequest(
            printer_id="flsun_v400",
            material="pla",
            dimensions_mm=DimensionsMM(**analysis.dimensions_mm.model_dump()),
            overhang_ratio=analysis.overhang_ratio,
            base_contact_area_mm2=analysis.base_contact_area_mm2,
            is_watertight=analysis.is_watertight,
        )
    )
    assert rec.nozzle_temp <= 213
    assert rec.support_z_distance >= 0.24
    assert rec.support_on_build_plate_only is True

    slice_req = SliceRequest(
        mesh_id="test_slender_v400",
        printer_id="flsun_v400",
        material="pla",
        quality_preset="estandar",
        nozzle_temp=218,
        nozzle_temp_initial_layer=224,
        bed_temp=60,
        layer_height_override=0.12,
        supports=True,
        support_on_build_plate_only=True,
        archetype="SLENDER_FUNCTIONAL",
    )
    patched = patch_profiles_for_job(
        slice_req,
        tmp_path / "job_slender",
        model_dimensions_mm=(7.85, 27.14, 7.73),
    )
    proc = _load_json(patched.process_json)
    fdata = _load_json(patched.filament_jsons[0])
    assert int(float(fdata["nozzle_temperature"][0])) <= 213
    assert float(str(proc["support_top_z_distance"])) >= 0.24


def test_orientation_guard_protects_hero_face():
    geom_result = {
        "mesh_id": "m1",
        "model_name": "manu-conBolsoAmiga.3mf",
        "is_multicolor": True,
        "multicolor_parts_count": 4,
        "hero_face_detected": True,
        "hero_face_normal": [0.0, -1.0, 0.0],
        "recommended_id": "original",
        "options": [
            {
                "id": "original",
                "title": "Posición Original",
                "badge": "Original",
                "rotation": {"rx": 0.0, "ry": 0.0, "rz": 0.0},
                "z_height_mm": 40.0,
                "overhang_ratio_pct": 12.4,
                "contact_area_mm2": 23.5,
                "estimated_time_delta_pct": "Base",
                "explanation": "Vertical original.",
                "stability_warning": None,
                "fits_bed": True,
                "hero_face_elevation_deg": 0.0,
            },
            {
                "id": "tilted_45_alt",
                "title": "Inclinado 45° Alterno",
                "badge": "-30% tiempo",
                "rotation": {"rx": -45.0, "ry": 0.0, "rz": 0.0},
                "z_height_mm": 27.1,
                "overhang_ratio_pct": 14.7,
                "contact_area_mm2": 1.5,
                "estimated_time_delta_pct": "-30% tiempo",
                "explanation": "Inclina rostro.",
                "stability_warning": "Base muy pequeña",
                "fits_bed": True,
                "hero_face_elevation_deg": 45.0,
            },
        ],
    }
    with patch(
        "app.core.ai_copilot._call_ai_json",
        return_value=({"recommended_id": "tilted_45_alt", "explanations": {}}, "DEEPSEEK_API"),
    ):
        res = evaluate_orientations_with_ai(
            geom_result,
            printer_name="FlashForge Creator 5 Pro",
            material="petg",
        )
    assert res.recommended_id == "original", f"Se esperaba original, se obtuvo {res.recommended_id}"


def test_flashforge_upload_busy_error(tmp_path: Path):
    dummy_file = tmp_path / "test.gcode.3mf"
    dummy_file.write_bytes(b"PK\x03\x04dummy")
    cfg = {"ip": "192.168.40.202", "port": 8899, "serial_number": "SN123", "access_code": "AC123"}

    class FakeResp:
        status_code = 200

        def __init__(self, data: dict):
            self._data = data

        def json(self) -> dict:
            return self._data

    async def fake_post_busy(self, url: str, *args, **kwargs):
        return FakeResp({"code": 2, "message": "Printer is busy"})

    with (
        patch.object(
            flashforge_lan,
            "_resolve_flashforge_target",
            new=AsyncMock(return_value=("192.168.40.202", "SN123", "AC123", {"status": "ready"})),
        ),
        patch.object(httpx.AsyncClient, "post", new=fake_post_busy),
    ):
        with pytest.raises(RuntimeError) as exc_info:
            asyncio.run(flashforge_lan.upload_and_start_flashforge(cfg, dummy_file, "test.gcode.3mf"))
        assert "ocupada" in str(exc_info.value).lower()

    async def fake_post_read_error(self, url: str, *args, **kwargs):
        if "/detail" in url:
            return FakeResp({"code": 0, "detail": {"status": "printing"}})
        raise httpx.ReadError("Server disconnected")

    with (
        patch.object(
            flashforge_lan,
            "_resolve_flashforge_target",
            new=AsyncMock(return_value=("192.168.40.202", "SN123", "AC123", {"status": "ready"})),
        ),
        patch.object(httpx.AsyncClient, "post", new=fake_post_read_error),
    ):
        with pytest.raises(RuntimeError) as exc_info2:
            asyncio.run(flashforge_lan.upload_and_start_flashforge(cfg, dummy_file, "test.gcode.3mf"))
        assert "ocupada" in str(exc_info2.value).lower()


def test_spool_range_always_respected_in_recipes_and_miniatures(tmp_path: Path):
    # 1) PETG miniatura con carrete de etiqueta más alta (240-265°C) y receta 232/236
    req_high_petg = SliceRequest(
        mesh_id="test_high_petg",
        printer_id="creator5_pro",
        material="petg",
        quality_preset="estandar",
        nozzle_temp=250,
        nozzle_temp_initial_layer=255,
        bed_temp=80,
        layer_height_override=0.12,
        supports=True,
        enable_prime_tower=True,
        archetype="MINIATURE_MULTICOLOR",
        recipe_overrides={"nozzle_temp": 232, "nozzle_temp_initial_layer": 236},
        extruders_config=[
            ExtruderSlotConfig(extruder_index=i, material="petg", color_hex=c, spool_min=240, spool_max=265, nozzle_temp=250, nozzle_temp_initial_layer=255)
            for i, c in enumerate(["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"])
        ],
    )
    patched_high = patch_profiles_for_job(
        req_high_petg,
        tmp_path / "job_high_petg",
        multimaterial_3mf=True,
        is_multicolor=True,
        model_dimensions_mm=(27.38, 18.59, 40.0),
    )
    for fpath in patched_high.filament_jsons:
        fd = _load_json(fpath)
        nt = int(float(fd["nozzle_temperature"][0]))
        ni = int(float(fd["nozzle_temperature_initial_layer"][0]))
        assert 240 <= nt <= 243, f"Esperado 240..243, obtenido {nt}"
        assert ni >= nt and ni <= 265

    # 2) PETG miniatura con carrete estándar (230-255°C) sin recipe_overrides -> 232 / 236
    req_std_petg = SliceRequest(
        mesh_id="test_std_petg",
        printer_id="creator5_pro",
        material="petg",
        quality_preset="estandar",
        nozzle_temp=246,
        nozzle_temp_initial_layer=251,
        bed_temp=80,
        layer_height_override=0.12,
        supports=True,
        enable_prime_tower=True,
        archetype="MINIATURE_MULTICOLOR",
        extruders_config=[
            ExtruderSlotConfig(extruder_index=i, material="petg", color_hex=c, spool_min=230, spool_max=255, nozzle_temp=246, nozzle_temp_initial_layer=251)
            for i, c in enumerate(["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"])
        ],
    )
    patched_std = patch_profiles_for_job(
        req_std_petg,
        tmp_path / "job_std_petg",
        multimaterial_3mf=True,
        is_multicolor=True,
        model_dimensions_mm=(27.38, 18.59, 40.0),
    )
    for fpath in patched_std.filament_jsons:
        fd = _load_json(fpath)
        assert int(float(fd["nozzle_temperature"][0])) == 232
        assert int(float(fd["nozzle_temperature_initial_layer"][0])) == 236

    # 3) FLSUN V400 PLA+ pieza pequeña con carrete 215-230°C y receta 210/215 -> nunca baja de 215°C
    from app.core import json_patcher

    fake_fils = tmp_path / "fils"
    fake_fils.mkdir(parents=True, exist_ok=True)
    orig_pla = _load_json(json_patcher.FILAMENTS_DIR / "pla_master.json")
    orig_pla["nozzle_temperature_range_low"] = ["215"]
    orig_pla["nozzle_temperature_range_high"] = ["230"]
    (fake_fils / "pla_master.json").write_text(json.dumps(orig_pla), encoding="utf-8")

    req_v400_plus = SliceRequest(
        mesh_id="test_v400_pla_plus",
        printer_id="flsun_v400",
        material="pla",
        quality_preset="estandar",
        nozzle_temp=220,
        nozzle_temp_initial_layer=225,
        bed_temp=60,
        layer_height_override=0.12,
        supports=True,
        archetype="SLENDER_FUNCTIONAL",
        recipe_overrides={"nozzle_temp": 210, "nozzle_temp_initial_layer": 215},
    )
    with patch.object(json_patcher, "FILAMENTS_DIR", fake_fils):
        patched_v400 = patch_profiles_for_job(
            req_v400_plus,
            tmp_path / "job_v400_plus",
            model_dimensions_mm=(7.85, 27.14, 7.73),
        )
    fd_v400 = _load_json(patched_v400.filament_jsons[0])
    nt_v = int(float(fd_v400["nozzle_temperature"][0]))
    ni_v = int(float(fd_v400["nozzle_temperature_initial_layer"][0]))
    assert 215 <= nt_v <= 218, f"Esperado 215..218, obtenido {nt_v}"
    assert ni_v >= nt_v and ni_v <= 230


def test_thin_wall_recipe_overrides_not_clobbered(tmp_path: Path):
    req = SliceRequest(
        mesh_id="test_thin_wall_ov",
        printer_id="creator5_pro",
        material="petg",
        quality_preset="estandar",
        nozzle_temp=246,
        nozzle_temp_initial_layer=251,
        bed_temp=80,
        layer_height_override=0.12,
        supports=True,
        enable_prime_tower=True,
        archetype="MINIATURE_MULTICOLOR",
        recipe_overrides={
            "wall_generator": "classic",
            "outer_wall_line_width": 0.28,
            "min_wall_width": "30%",
            "min_feature_size": "5%",
            "seam_position": "back",
        },
        extruders_config=[
            ExtruderSlotConfig(extruder_index=i, material="petg", color_hex=c, spool_min=230, spool_max=255, nozzle_temp=246, nozzle_temp_initial_layer=251)
            for i, c in enumerate(["#FDBA74", "#1E1E1E", "#F8FAFC", "#92400E"])
        ],
    )
    patched = patch_profiles_for_job(
        req,
        tmp_path / "job_thin_ov",
        multimaterial_3mf=True,
        is_multicolor=True,
        model_dimensions_mm=(26.65, 28.97, 45.0),
    )
    proc = _load_json(patched.process_json)
    assert proc["wall_generator"] == "classic"
    assert proc["outer_wall_line_width"] == "0.28"
    assert proc["min_wall_width"] == "30%"
    assert proc["min_feature_size"] == "5%"
    assert proc["seam_position"] == "back"


def test_telemetry_skips_zero_progress_warmup_compendium(tmp_path: Path):
    from app.core import print_telemetry_recorder as ptr

    recorder = ptr.PrintTelemetryRecorder()
    sid = "sess_warmup_test"
    pid = "creator5_pro_test"
    sess_path = tmp_path / f"{sid}.json"
    session = {
        "session_id": sid,
        "printer_id": pid,
        "display_name": "Creator 5 Pro",
        "filename": "carlosAmig02_PETG_C5Pro.gcode.3mf",
        "detected_material": "PETG",
        "status": "active",
        "last_progress_pct": 0.0,
        "samples": [
            {"timestamp": 1000.0 + i * 20.0, "nozzle_temp": 238.0, "bed_temp": 45.0 + i * 6.0, "progress_percent": 0.0}
            for i in range(6)
        ],
    }
    recorder._active_by_printer[pid] = session
    recorder._session_paths[pid] = sess_path

    with patch.object(ptr, "generate_post_print_compendium") as mock_gen:
        asyncio.run(recorder._finalize_session(pid, "cancelled", 1120.0))
        mock_gen.assert_not_called()

    saved = _load_json(sess_path)
    assert saved["status"] == "aborted_warmup"
    assert "compendium" not in saved

    # Verificar que get_machine_material_learnings ignora registros históricos basura (<10 muestras)
    fake_index = tmp_path / "completed_compendiums.json"
    fake_index.write_text(
        json.dumps([
            {
                "compendium_id": "bad_warmup",
                "printer_id": "creator5_pro_1",
                "detected_material": "PETG",
                "is_partial": False,
                "stats": {"samples_count": 6, "duration_recorded_seconds": 241, "overall": {"nozzle_avg": 238.0, "bed_avg": 59.0}},
                "improvements": ["Elevar cámara a 40°C"],
            },
            {
                "compendium_id": "good_print",
                "printer_id": "creator5_pro_1",
                "detected_material": "PETG",
                "is_partial": False,
                "stats": {"samples_count": 200, "duration_recorded_seconds": 12000, "overall": {"nozzle_avg": 232.0, "bed_avg": 80.0}},
                "improvements": ["Buena adherencia"],
            },
        ]),
        encoding="utf-8",
    )
    with patch.object(ptr, "COMPLETED_INDEX_PATH", fake_index), patch.object(ptr.telemetry_recorder, "load_persisted_state"):
        learnings = ptr.get_machine_material_learnings("creator5_pro_1", "PETG", limit=5)
    assert learnings.runs_count == 1
    assert learnings.avg_nozzle_temp == 232.0
    assert "Elevar cámara a 40°C" not in learnings.accumulated_improvements


