#!/usr/bin/env python3
"""
Pruebas unitarias del clasificador geométrico _classify_mesh_geometry
y del flujo completo evaluate_orientation_candidates (regresión UnboundLocalError).
Uso: python -m pytest backend/tests/test_orientation_classifier.py -v
"""
import sys
import tempfile
from pathlib import Path

# Asegurar que backend/ esté en el path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import math
import numpy as np
import pytest
import trimesh

from backend.app.core.mesh_analyzer import _classify_mesh_geometry, evaluate_orientation_candidates
from backend.app.config import get_printer_config


def _make_flat_plate(wx=100.0, wy=80.0, wz=5.0) -> trimesh.Trimesh:
    """Crea una placa plana rectangular."""
    return trimesh.creation.box(extents=[wx, wy, wz])


def _make_sphere_on_box() -> trimesh.Trimesh:
    """Simula un busto: esfera encima de un cubo."""
    s = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    s.vertices[:, 2] += 50.0
    b = trimesh.creation.box(extents=[30.0, 20.0, 50.0])
    return trimesh.util.concatenate([s, b])


def _make_cylinder(r=10.0, h=80.0) -> trimesh.Trimesh:
    """Crea un cilindro con vértices en la sección central (dos mitades apiladas)."""
    half = h / 2.0
    cyl1 = trimesh.creation.cylinder(radius=r, height=half, sections=64)
    cyl1.vertices[:, 2] += half / 2.0
    cyl2 = trimesh.creation.cylinder(radius=r, height=half, sections=64)
    cyl2.vertices[:, 2] -= half / 2.0
    return trimesh.util.concatenate([cyl1, cyl2])


class TestClassifyMeshGeometry:

    def test_flat_plate_classified_as_planar(self):
        mesh = _make_flat_plate()
        result = _classify_mesh_geometry(
            mesh, [], False, False, "plate", scale_factor=1.0
        )
        assert result["category"] == "PLANAR_OBJECT_OR_BOX", (
            f"Expected PLANAR_OBJECT_OR_BOX, got {result['category']} — {result['semantic_summary']}"
        )

    def test_character_bust_classified(self):
        mesh = _make_sphere_on_box()
        # Forzar nombre de personaje
        result = _classify_mesh_geometry(
            mesh, [], False, False, "bust_figure", scale_factor=1.0
        )
        assert result["category"] in ("CHARACTER_OR_FACE", "GENERAL", "MECHANICAL_OR_TUBULAR"), (
            f"Expected CHARACTER_OR_FACE, GENERAL, or MECHANICAL_OR_TUBULAR, got {result['category']}"
        )

    def test_cylinder_classified_as_mechanical(self):
        mesh = _make_cylinder()
        result = _classify_mesh_geometry(
            mesh, [], False, False, "shaft", scale_factor=1.0
        )
        assert result["category"] == "MECHANICAL_OR_TUBULAR", (
            f"Expected MECHANICAL_OR_TUBULAR, got {result['category']} — {result['semantic_summary']}"
        )

    def test_planar_has_aesthetic_face(self):
        mesh = _make_flat_plate()
        result = _classify_mesh_geometry(
            mesh, [], False, False, "lid", scale_factor=1.0
        )
        assert result["aesthetic_face_normal"] is not None, "Placa plana debe tener cara estética"
        assert result["back_face_normal"] is not None, "Placa plana debe tener cara trasera"

    def test_all_fields_present(self):
        for mesh, name in [
            (_make_flat_plate(), "box"),
            (_make_cylinder(), "cylinder"),
            (_make_sphere_on_box(), "figure"),
        ]:
            result = _classify_mesh_geometry(mesh, [], False, False, name)
            for key in ("category", "aesthetic_face_normal", "aesthetic_face_area_pct",
                        "back_face_normal", "semantic_summary", "aesthetic_badge"):
                assert key in result, f"Falta clave '{key}' en resultado para {name}"

    def test_bed_dimensions_not_violated(self):
        """La función no evalúa cama (eso es del evaluador), pero verifica que no explota."""
        mesh = _make_flat_plate(200, 200, 2)
        result = _classify_mesh_geometry(mesh, [], False, False, "big_plate")
        assert result["category"] == "PLANAR_OBJECT_OR_BOX"


class TestEvaluateOrientationCandidates:
    """Pruebas de regresión para evaluate_orientation_candidates (sin UnboundLocalError)."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def _save_stl(self, mesh: trimesh.Trimesh, path: Path) -> None:
        mesh.export(str(path), file_type="stl")

    def test_flat_plate_no_unbound_error(self, printer, tmp_path):
        """Placa plana (PLANAR_OBJECT_OR_BOX) no lanza UnboundLocalError."""
        stl = tmp_path / "plate.stl"
        self._save_stl(_make_flat_plate(), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_plate", scale_percent=100.0)
        assert "options" in result
        assert len(result["options"]) >= 2
        assert result["object_category"] == "PLANAR_OBJECT_OR_BOX"

    def test_cylinder_no_unbound_error(self, printer, tmp_path):
        """Cilindro (MECHANICAL_OR_TUBULAR) no lanza UnboundLocalError."""
        stl = tmp_path / "cyl.stl"
        self._save_stl(_make_cylinder(), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_cyl", scale_percent=100.0)
        assert "options" in result
        assert len(result["options"]) >= 2
        assert result["object_category"] == "MECHANICAL_OR_TUBULAR"

    def test_character_no_unbound_error(self, printer, tmp_path):
        """Personaje (CHARACTER_OR_FACE) no lanza UnboundLocalError."""
        stl = tmp_path / "bust_figure.stl"
        self._save_stl(_make_sphere_on_box(), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_bust", scale_percent=100.0)
        assert "options" in result
        assert len(result["options"]) >= 2

    def test_all_options_have_fits_bed(self, printer, tmp_path):
        """Todas las opciones tienen el campo fits_bed."""
        stl = tmp_path / "plate2.stl"
        self._save_stl(_make_flat_plate(80, 60, 8), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_plate2")
        for opt in result["options"]:
            assert "fits_bed" in opt, f"Falta fits_bed en opción {opt.get('id')}"

    def test_recommended_is_marked(self, printer, tmp_path):
        """Exactamente una opción tiene is_recommended=True."""
        stl = tmp_path / "plate3.stl"
        self._save_stl(_make_flat_plate(), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_plate3")
        recommended = [o for o in result["options"] if o.get("is_recommended")]
        assert len(recommended) == 1, f"Se esperaba 1 recomendada, hay {len(recommended)}"

    def test_aesthetic_status_present(self, printer, tmp_path):
        """Todas las opciones tienen aesthetic_status (puede ser None o string)."""
        stl = tmp_path / "plate4.stl"
        self._save_stl(_make_flat_plate(), stl)
        result = evaluate_orientation_candidates(stl, printer, "test_plate4")
        for opt in result["options"]:
            assert "aesthetic_status" in opt, f"Falta aesthetic_status en {opt.get('id')}"


class TestCurvedOrganicShell:
    """Pruebas del arquetipo CURVED_ORGANIC_SHELL, cavidades y ruteo de receta PETG."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def test_synthetic_ellipsoid_classified_as_curved_shell(self):
        s = trimesh.creation.icosphere(subdivisions=3, radius=30.0)
        s.apply_scale([1.3, 0.85, 0.72])
        res = _classify_mesh_geometry(s, [], False, False, "organic_head", scale_factor=1.0)
        assert res["category"] == "CURVED_ORGANIC_SHELL", f"Got {res['category']}"

    def test_01_cabeza_naranja_orientation_and_archetype(self, printer):
        sample_3mf = Path("/Volumes/Mao/Archivos_3D/MaoSlicer/modelosTest/igy/01_cabeza_naranja.3mf")
        if not sample_3mf.exists():
            pytest.skip("Modelo de prueba 01_cabeza_naranja.3mf no disponible en disco")
        result = evaluate_orientation_candidates(sample_3mf, printer, "test_cabeza", scale_percent=100.0)
        assert result["object_category"] == "CURVED_ORGANIC_SHELL"
        assert result["recommended_id"] == "side_profile"
        rec = next(o for o in result["options"] if o["is_recommended"])
        assert rec["rotation"]["ry"] in (-90.0, 90.0)
        assert rec["aesthetic_status"] == "protected"
        assert rec["overhang_ratio_pct"] < 10.0

    def test_curved_shell_petg_recipe_and_patcher_routing(self, tmp_path):
        import json
        from backend.app.core.mesh_analyzer import build_recipe_for_archetype
        from backend.app.core.json_patcher import patch_profiles_for_job
        from backend.app.models.schemas import SliceRequest

        recipe = build_recipe_for_archetype("CURVED_ORGANIC_SHELL", printer_id="flsun_t1_pro", material="petg")
        assert recipe.archetype == "CURVED_ORGANIC_SHELL"
        assert recipe.params["overhang_fan_speed"] == 95
        assert recipe.params["support_threshold_angle"] == 28
        assert recipe.params["raft_layers"] == 0

        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="petg",
            nozzle_temp=245,
            bed_temp=80,
            nozzle_diameter=0.4,
            supports=True,
            support_type="tree(auto)",
            adhesion_type="brim",
            recipe_overrides=recipe.params,
        )
        patched = patch_profiles_for_job(req, tmp_path / "job_curved_petg")
        proc = json.loads(patched.process_json.read_text(encoding="utf-8"))
        mach = json.loads(patched.machine_json.read_text(encoding="utf-8"))
        fil = json.loads(patched.filament_json.read_text(encoding="utf-8"))

        assert fil["overhang_fan_speed"] == ["95"]
        assert fil["fan_min_speed"] == ["30"]
        assert fil["fan_max_speed"] == ["45"]
        assert fil["slow_down_layer_time"] == ["12"]
        assert mach["adaptive_layer_height"] == "1"
        assert mach["min_layer_height"][0] == "0.1" or mach["min_layer_height"][0] == "0.10"
        assert proc["adaptive_layer_height"] == "1"
        assert proc["support_threshold_angle"] == "28"
        assert proc["overhang_1_4_speed"] == "40"
        assert proc["overhang_4_4_speed"] == "10"
        assert int(proc["outer_wall_acceleration"]) <= 2500
        assert int(proc["default_acceleration"]) <= 4500


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
