import { useEffect, useMemo, useState } from 'react';
import { Sparkles, X, RotateCw } from 'lucide-react';
import type { ModelArchetypeId, SuggestedRecipeInfo } from '../services/api';

interface SuggestedRecipeModalProps {
  open: boolean;
  initialRecipe: SuggestedRecipeInfo | null;
  availableRecipes: SuggestedRecipeInfo[];
  currentProfileValues: Record<string, string | number | boolean | null | undefined>;
  onApplyRecipe: (recipe: SuggestedRecipeInfo) => void;
  onKeepProfile: () => void;
}

const PARAM_LABELS: Record<string, string> = {
  spiral_mode: 'Modo Espiral (Vaso)',
  smooth_spiral: 'Espiral Suave',
  wall_loops: 'Paredes (Wall Loops)',
  top_shell_layers: 'Capas Superiores',
  sparse_infill_density: 'Relleno (%)',
  enable_support: 'Soportes',
  outer_wall_line_width: 'Ancho Pared Externa (mm)',
  layer_height: 'Altura de Capa (mm)',
  wall_generator: 'Generador de Paredes',
  brim_type: 'Adherencia / Brim',
  brim_width: 'Ancho Brim (mm)',
  outer_wall_speed: 'Velocidad Pared Externa (mm/s)',
  only_one_wall_top: '1 Pared en Techo',
  top_surface_pattern: 'Patrón Superficie Superior',
  elefant_foot_compensation: 'Compensación Pie Elefante (mm)',
  support_on_build_plate_only: 'Soportes Solo en Cama',
  seam_position: 'Posición de Costura',
  support_type: 'Tipo de Soporte',
  slow_down_for_layer_cooling: 'Desacelerar por Enfriamiento',
  precise_outer_wall: 'Pared Externa Precisa',
  enable_arc_fitting: 'Ajuste de Arcos (G2/G3)',
  xy_hole_compensation: 'Compensación Agujeros XY (mm)',
  print_sequence: 'Secuencia de Impresión',
  adaptive_layer_height: 'Altura de Capa Adaptativa',
  min_layer_height: 'Capa Mínima Adaptativa (mm)',
  max_layer_height: 'Capa Máxima Adaptativa (mm)',
  detect_overhang_wall: 'Detectar Paredes en Voladizo',
  wall_sequence: 'Orden de Paredes',
  outer_wall_acceleration: 'Aceleración Pared Externa (mm/s²)',
  default_acceleration: 'Aceleración General (mm/s²)',
  enable_overhang_speed: 'Control Velocidad Voladizos',
  overhang_1_4_speed: 'Velocidad Voladizo 1/4 (mm/s)',
  overhang_2_4_speed: 'Velocidad Voladizo 2/4 (mm/s)',
  overhang_3_4_speed: 'Velocidad Voladizo 3/4 (mm/s)',
  overhang_4_4_speed: 'Velocidad Voladizo 4/4 (mm/s)',
  fan_min_speed: 'Ventilador Capa Mínimo (%)',
  fan_max_speed: 'Ventilador Capa Máximo (%)',
  overhang_fan_speed: 'Ventilador en Voladizos (%)',
  bridge_fan_speed: 'Ventilador en Puentes (%)',
  slow_down_layer_time: 'Tiempo Mínimo de Capa (s)',
  slow_down_min_speed: 'Velocidad Mínima Enfriamiento (mm/s)',
  dont_support_bridges: 'No Soportar Puentes',
  support_threshold_angle: 'Ángulo Umbral de Soporte (°)',
  support_top_z_distance: 'Distancia Z Superior Soporte (mm)',
  support_interface_top_layers: 'Capas Interfaz Soporte',
  support_interface_spacing: 'Espaciado Interfaz Soporte (mm)',
  support_object_xy_distance: 'Distancia XY Soporte (mm)',
  raft_layers: 'Capas de Balsa (Raft)',
  nozzle_temp: 'Temperatura Boquilla (°C)',
  nozzle_temp_initial_layer: 'Temp. Boquilla 1.ª Capa (°C)',
  bed_temp: 'Temperatura Cama (°C)',
  prime_tower_width: 'Ancho Torre de Purga (mm)',
  prime_volume: 'Volumen de Purga (mm³)',
  flush_into_infill: 'Purga en Relleno',
  support_filament: 'Cabezal de Soportes (0 = Mismo)',
  inner_wall_speed: 'Velocidad Pared Interna (mm/s)',
  small_perimeter_speed: 'Velocidad Perímetros Pequeños (%)',
  support_style: 'Estilo de Soporte',
  min_wall_width: 'Ancho Mínimo Pared (%)',
  min_feature_size: 'Tamaño Mínimo Detalle (%)',
  detect_thin_wall: 'Detectar Paredes Delgadas',
  ensure_vertical_shell_thickness: 'Asegurar Espesor Vertical',
};

function formatVal(val: unknown): string {
  if (val === undefined || val === null || val === '') return '—';
  if (typeof val === 'boolean') return val ? 'ON' : 'OFF';
  return String(val);
}

export function SuggestedRecipeModal({
  open,
  initialRecipe,
  availableRecipes,
  currentProfileValues,
  onApplyRecipe,
  onKeepProfile,
}: SuggestedRecipeModalProps) {
  const [selectedArchetype, setSelectedArchetype] = useState<ModelArchetypeId>(
    initialRecipe?.archetype ?? 'GENERAL',
  );

  useEffect(() => {
    if (open && initialRecipe) {
      setSelectedArchetype(initialRecipe.archetype);
    }
  }, [open, initialRecipe]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onKeepProfile();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onKeepProfile]);

  const activeRecipe = useMemo(() => {
    const found = availableRecipes.find((r) => r.archetype === selectedArchetype);
    if (found) return found;
    if (initialRecipe && initialRecipe.archetype === selectedArchetype) return initialRecipe;
    return (
      initialRecipe ?? {
        archetype: 'GENERAL' as ModelArchetypeId,
        label: 'Estándar',
        description: 'Mantiene los valores base del perfil actual.',
        params: {},
      }
    );
  }, [availableRecipes, selectedArchetype, initialRecipe]);

  const diffRows = useMemo(() => {
    const entries = Object.entries(activeRecipe.params || {});
    return entries.map(([key, sugVal]) => ({
      key,
      label: PARAM_LABELS[key] || key,
      current: formatVal(currentProfileValues[key]),
      suggested: formatVal(sugVal),
    }));
  }, [activeRecipe, currentProfileValues]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[9995] flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm"
      onClick={onKeepProfile}
    >
      <div
        className="w-full max-w-lg space-y-3 rounded-2xl border border-cyan-500/40 bg-slate-900 p-5 text-xs shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-sm font-bold text-cyan-200">
              <Sparkles className="h-4 w-4 text-cyan-400" />
              <span>Receta Sugerida por Arquetipo</span>
            </div>
            <p className="text-[11px] text-slate-400">
              Puedes cambiar el tipo de pieza manualmente si la detección automática no coincide.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={selectedArchetype}
              onChange={(e) => setSelectedArchetype(e.target.value as ModelArchetypeId)}
              className="rounded-lg border border-cyan-500/40 bg-slate-950 px-2.5 py-1.5 text-xs font-semibold text-cyan-100 focus:border-cyan-400 focus:outline-none"
            >
              {availableRecipes.map((r) => (
                <option key={r.archetype} value={r.archetype}>
                  {r.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={onKeepProfile}
              aria-label="Cerrar"
              className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <p className="font-semibold text-slate-100">{activeRecipe.label}</p>
          <p className="mt-0.5 text-[11px] text-slate-300">{activeRecipe.description}</p>
          {activeRecipe.suggested_rotation && (
            <div className="mt-2 inline-flex items-center gap-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-200">
              <RotateCw className="h-3 w-3" />
              <span>
                Rotación sugerida: X={activeRecipe.suggested_rotation.rot_x ?? 0}° · Y=
                {activeRecipe.suggested_rotation.rot_y ?? 0}° · Z=
                {activeRecipe.suggested_rotation.rot_z ?? 0}°
              </span>
            </div>
          )}
        </div>

        {diffRows.length > 0 ? (
          <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/60">
            <table className="w-full text-left text-[11px]">
              <thead className="border-b border-slate-800 bg-slate-900/90 text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-1.5">Parámetro</th>
                  <th className="px-3 py-1.5 text-right">Actual</th>
                  <th className="px-3 py-1.5 text-right text-emerald-300">Sugerido</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {diffRows.map((row) => (
                  <tr key={row.key}>
                    <td className="px-3 py-1.5 text-slate-200">{row.label}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-slate-400">
                      {row.current}
                    </td>
                    <td className="px-3 py-1.5 text-right font-mono font-semibold text-emerald-300">
                      {row.suggested}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-xl border border-slate-800 bg-slate-950/50 px-3 py-2 text-[11px] text-slate-400">
            Modo Estándar: se mantienen los valores actuales de tu perfil sin cambios forzados.
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onKeepProfile}
            className="rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
          >
            Mantener mi perfil
          </button>
          <button
            type="button"
            onClick={() => onApplyRecipe(activeRecipe)}
            className="rounded-xl border border-emerald-400/60 bg-emerald-500/20 px-4 py-2 text-xs font-bold text-emerald-200 transition hover:bg-emerald-500/30"
          >
            Aplicar receta
          </button>
        </div>
      </div>
    </div>
  );
}
