#!/usr/bin/env python3
"""
Pruebas unitarias para posicionamiento libre en Z (Z=0 OFF):
  Caso A: hundido bajo la cama (offset_z < 0, multicolor .3mf)
  Caso B: elevado en el aire (offset_z > 0, con soportes desde cama)
  Caso C: lógica CLI — --ensure-on-bed omitido cuando drop_to_bed=False
Uso: python -m pytest backend/tests/test_z_free_positioning.py -v
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pytest
import trimesh

from backend.app.core.mesh_analyzer import apply_transform_to_mesh
from backend.app.core.slicer_router import _request_needs_ensure_on_bed
from backend.app.config import get_printer_config
from backend.app.models.schemas import (
    ModelInstanceTransform,
    SceneObjectTransform,
    SliceRequest,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_cube(size: float = 20.0) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=[size, size, size])


def _mesh_min_z(mesh: trimesh.Trimesh) -> float:
    return float(mesh.vertices[:, 2].min())


def _mesh_max_z(mesh: trimesh.Trimesh) -> float:
    return float(mesh.vertices[:, 2].max())


# ---------------------------------------------------------------------------
# Caso A — Hundido bajo la cama (Z < 0)
# ---------------------------------------------------------------------------

class TestSinkingBelowBed:
    """drop_to_bed=False, offset_z < 0 → el modelo queda parcialmente bajo Z=0."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def test_offset_z_negative_applied(self, printer):
        """La parte inferior del cubo queda en offset_z, no en 0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-5.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z - (-5.0)) < 0.1, (
            f"Se esperaba min_z ≈ -5.0 mm, se obtuvo {min_z:.3f} mm"
        )

    def test_offset_z_zero(self, printer):
        """Con offset_z=0 y drop_to_bed=False, la base queda exactamente en Z=0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=0.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z) < 0.1, f"Se esperaba min_z ≈ 0, se obtuvo {min_z:.3f} mm"

    def test_drop_to_bed_ignores_offset_z(self, printer):
        """Cuando drop_to_bed=True se ignora offset_z negativo y queda en Z=0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-10.0, drop_to_bed=True, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z) < 0.1, (
            f"drop_to_bed=True debería poner min_z≈0, se obtuvo {min_z:.3f} mm"
        )

    def test_geometry_above_zero_preserved(self, printer):
        """La parte del modelo por encima de Z=0 se conserva íntegra."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-5.0, drop_to_bed=False, copy=True,
        )
        max_z = _mesh_max_z(result)
        assert abs(max_z - 15.0) < 0.5, (
            f"El tope del cubo debería estar ~15 mm, se obtuvo {max_z:.3f} mm"
        )

    def test_sinking_deep(self, printer):
        """Puede hundir el modelo completamente (offset_z = -(altura entera))."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-20.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        max_z = _mesh_max_z(result)
        assert abs(min_z - (-20.0)) < 0.5, f"min_z esperado -20, obtuvo {min_z:.3f}"
        assert abs(max_z - 0.0) < 0.5, f"max_z esperado 0, obtuvo {max_z:.3f}"


# ---------------------------------------------------------------------------
# Caso B — Elevado en el aire (Z > 0)
# ---------------------------------------------------------------------------

class TestElevatedAboveBed:
    """drop_to_bed=False, offset_z > 0 → el modelo flota sobre la cama."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def test_offset_z_positive_applied(self, printer):
        """La base del cubo queda en +15 mm sobre la cama."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=15.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z - 15.0) < 0.1, (
            f"Se esperaba min_z ≈ +15.0 mm, se obtuvo {min_z:.3f} mm"
        )

    def test_top_z_elevated(self, printer):
        """El tope queda en offset_z + height = 15 + 20 = 35 mm."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=15.0, drop_to_bed=False, copy=True,
        )
        max_z = _mesh_max_z(result)
        assert abs(max_z - 35.0) < 0.5, (
            f"Se esperaba max_z ≈ 35 mm, se obtuvo {max_z:.3f} mm"
        )

    def test_no_max_clamp_at_zero(self, printer):
        """
        REGRESIÓN: el antiguo `max(0.0, offset_z)` impedía valores negativos.
        Verifica que offset_z=-8 produce min_z≈-8, no min_z≈0.
        """
        cube = _make_cube(10)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-8.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert min_z < -0.5, (
            f"REGRESIÓN: min_z debería ser ≈-8 mm pero es {min_z:.3f} mm "
            f"(se estaba aplicando max(0, offset_z))"
        )


# ---------------------------------------------------------------------------
# Caso C — Lógica CLI: --ensure-on-bed condicional
# ---------------------------------------------------------------------------

class TestEnsureOnBedCLIFlag:
    """
    Verifica que _request_needs_ensure_on_bed devuelve False cuando algún
    objeto/instancia tiene drop_to_bed=False, para que el CLI no llame
    ensure_on_bed() y respete el Z nativo del .3mf.
    (Hallazgo de OrcaSlicer.cpp:6367 y PrintConfig.cpp:13286 — ensure_on_bed
     default=false, solo se activa con --ensure-on-bed).
    """

    def _make_scene_obj(self, drop_to_bed: bool, offset_z: float = 0.0) -> SceneObjectTransform:
        return SceneObjectTransform(
            object_id="obj1", name="test",
            extruder=1, color_hex=None,
            mesh_url="/api/mesh/obj1.stl",
            offset_x=0.0, offset_y=0.0, offset_z=offset_z,
            rot_x=0.0, rot_y=0.0, rot_z=0.0,
            scale_percent=100.0,
            drop_to_bed=drop_to_bed,
            dimensions_mm=[20.0, 20.0, 20.0],
        )

    def _make_instance(self, drop_to_bed: bool, offset_z: float = 0.0) -> ModelInstanceTransform:
        return ModelInstanceTransform(
            instance_id="inst1",
            offset_x=0.0, offset_y=0.0, offset_z=offset_z,
            scale_percent=100.0,
            rot_x=0.0, rot_y=0.0, rot_z=0.0,
            drop_to_bed=drop_to_bed,
        )

    def test_no_request_needs_ensure(self):
        """Sin request → usa ensure_on_bed (comportamiento seguro)."""
        assert _request_needs_ensure_on_bed(None) is True

    def test_root_drop_to_bed_false_skips_ensure(self):
        """REGRESIÓN: drop_to_bed=False a nivel raíz (modelo único) → NO pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=False, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            drop_to_bed=False,   # ← STL/3MF único con Z libre
            offset_z=-5.0,
        )
        assert _request_needs_ensure_on_bed(req) is False

    def test_all_drop_to_bed_needs_ensure(self):
        """Todos con drop_to_bed=True → pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=False, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            scene_objects=[self._make_scene_obj(drop_to_bed=True)],
        )
        assert _request_needs_ensure_on_bed(req) is True

    def test_one_scene_obj_free_z_skips_ensure(self):
        """Un objeto con drop_to_bed=False → NO pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=False, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            scene_objects=[self._make_scene_obj(drop_to_bed=False, offset_z=-5.0)],
        )
        assert _request_needs_ensure_on_bed(req) is False

    def test_elevated_obj_skips_ensure(self):
        """Objeto elevado (offset_z > 0, drop_to_bed=False) → NO pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=True, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            scene_objects=[self._make_scene_obj(drop_to_bed=False, offset_z=15.0)],
        )
        assert _request_needs_ensure_on_bed(req) is False

    def test_mixed_objects_skips_ensure(self):
        """Si al menos uno tiene drop_to_bed=False → NO pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=False, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            scene_objects=[
                self._make_scene_obj(drop_to_bed=True),   # normal
                self._make_scene_obj(drop_to_bed=False, offset_z=-3.0),  # hundido
            ],
        )
        assert _request_needs_ensure_on_bed(req) is False

    def test_free_z_instance_skips_ensure(self):
        """ModelInstanceTransform con drop_to_bed=False → NO pasa --ensure-on-bed."""
        req = SliceRequest(
            printer_id="flsun_t1_pro",
            material="pla",
            nozzle_temp=215, nozzle_temp_initial_layer=215,
            bed_temp=60, nozzle_diameter=0.4,
            high_speed_filament=False,
            supports=False, support_type="tree(auto)",
            support_on_build_plate_only=False,
            support_z_distance=0.2,
            adhesion_type="none",
            quality_preset="estandar",
            instances=[self._make_instance(drop_to_bed=False, offset_z=-7.5)],
        )
        assert _request_needs_ensure_on_bed(req) is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_cube(size: float = 20.0) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=[size, size, size])


def _mesh_min_z(mesh: trimesh.Trimesh) -> float:
    return float(mesh.vertices[:, 2].min())


def _mesh_max_z(mesh: trimesh.Trimesh) -> float:
    return float(mesh.vertices[:, 2].max())


# ---------------------------------------------------------------------------
# Caso A — Hundido bajo la cama (Z < 0)
# ---------------------------------------------------------------------------

class TestSinkingBelowBed:
    """drop_to_bed=False, offset_z < 0 → el modelo queda parcialmente bajo Z=0."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def test_offset_z_negative_applied(self, printer):
        """La parte inferior del cubo queda en offset_z, no en 0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-5.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z - (-5.0)) < 0.1, (
            f"Se esperaba min_z ≈ -5.0 mm, se obtuvo {min_z:.3f} mm"
        )

    def test_offset_z_zero(self, printer):
        """Con offset_z=0 y drop_to_bed=False, la base queda exactamente en Z=0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=0.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z) < 0.1, f"Se esperaba min_z ≈ 0, se obtuvo {min_z:.3f} mm"

    def test_drop_to_bed_ignores_offset_z(self, printer):
        """Cuando drop_to_bed=True se ignora offset_z negativo y queda en Z=0."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-10.0, drop_to_bed=True, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z) < 0.1, (
            f"drop_to_bed=True debería poner min_z≈0, se obtuvo {min_z:.3f} mm"
        )

    def test_geometry_above_zero_preserved(self, printer):
        """La parte del modelo por encima de Z=0 se conserva íntegra."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-5.0, drop_to_bed=False, copy=True,
        )
        # Cubo de 20 mm hundido 5 mm: min_z=-5, max_z=15
        max_z = _mesh_max_z(result)
        assert abs(max_z - 15.0) < 0.5, (
            f"El tope del cubo debería estar ~15 mm, se obtuvo {max_z:.3f} mm"
        )

    def test_sinking_deep(self, printer):
        """Puede hundir el modelo completamente (offset_z = -(altura entera))."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-20.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        max_z = _mesh_max_z(result)
        assert abs(min_z - (-20.0)) < 0.5, f"min_z esperado -20, obtuvo {min_z:.3f}"
        assert abs(max_z - 0.0) < 0.5, f"max_z esperado 0, obtuvo {max_z:.3f}"


# ---------------------------------------------------------------------------
# Caso B — Elevado en el aire (Z > 0)
# ---------------------------------------------------------------------------

class TestElevatedAboveBed:
    """drop_to_bed=False, offset_z > 0 → el modelo flota sobre la cama."""

    @pytest.fixture(scope="class")
    def printer(self):
        return get_printer_config("flsun_t1_pro")

    def test_offset_z_positive_applied(self, printer):
        """La base del cubo queda en +15 mm sobre la cama."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=15.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert abs(min_z - 15.0) < 0.1, (
            f"Se esperaba min_z ≈ +15.0 mm, se obtuvo {min_z:.3f} mm"
        )

    def test_top_z_elevated(self, printer):
        """El tope queda en offset_z + height = 15 + 20 = 35 mm."""
        cube = _make_cube(20)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=15.0, drop_to_bed=False, copy=True,
        )
        max_z = _mesh_max_z(result)
        assert abs(max_z - 35.0) < 0.5, (
            f"Se esperaba max_z ≈ 35 mm, se obtuvo {max_z:.3f} mm"
        )

    def test_no_max_clamp_at_zero(self, printer):
        """
        REGRESIÓN: el antiguo `max(0.0, offset_z)` impedía valores negativos.
        Verifica que offset_z=-8 produce min_z≈-8, no min_z≈0.
        """
        cube = _make_cube(10)
        result = apply_transform_to_mesh(
            cube.copy(), printer=printer,
            offset_z=-8.0, drop_to_bed=False, copy=True,
        )
        min_z = _mesh_min_z(result)
        assert min_z < -0.5, (
            f"REGRESIÓN: min_z debería ser ≈-8 mm pero es {min_z:.3f} mm "
            f"(se estaba aplicando max(0, offset_z))"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
