import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Activity, AlertTriangle, Box, Calculator, Cpu, FolderOpen, Globe, Plus, Redo2, Server, Settings, Sliders, Undo2, Video, X } from 'lucide-react';
import { useI18n } from './i18n/I18nContext';
import { useSessionHistory } from './hooks/useSessionHistory';
import { ErrorJournalModal } from './components/ErrorJournalModal';
import { QuoteCalculatorModal } from './components/QuoteCalculatorModal';
import { SuggestedRecipeModal } from './components/SuggestedRecipeModal';
import { SystemSetupModal } from './components/SystemSetupModal';
import { TimelapseModal } from './components/TimelapseModal';
import {
  API_BASE_URL,
  analyzeMesh,
  applyLayerPauses,
  armLocalTimelapse,
  autoArrangeModels,
  clearLastSession,
  cutMeshByPlane,
  deleteFullProject,
  deleteUserPrinter,
  fetchAIRecommendation,
  fetchArchetypeRecipes,
  fetchCachedMeshFile,
  fetchCatalog,
  fetchFullProject,
  fetchGcodeText,
  fetchLayOnFaceCandidates,
  fetchLocalTimelapses,
  fetchPrintersConfig,
  fetchRecentProjects,
  fetchSavedProjects,
  fetchSystemEnvironment,
  fetchUserPrefs,
  fetchUploadProgress,
  quickProbePrinter,
  getProjectModelFileUrl,
  importModelsToPlate,
  mergeSceneObjects,
  requestAIAnalyzeModel,
  requestAIOrientations,
  requestAIOptimizeSlice,
  requestAISupportOrient,
  saveFullProject,
  exportSelection,
  saveUserPrefs,
  sliceModel,
  splitMeshObjects,
  splitSceneObject,
  uploadJobToPrinter,
  analyzeSupportsAI,
  type AIAnalyzeModelResponse,
  type AIPriorityMode,
  type AIOrientationsResponse,
  type AIOptimizeSliceResponse,
  type AISupportOrientResponse,
  type AnalyzeSupportsAIResponse,
  type FullProjectSummary,
  type OrientationOption,
  type AdhesionType,
  type ExtruderSlotConfig,
  type LayerPauseItem,
  type LayOnFaceCandidate,
  type MachineProfileInfo,
  type MaterialType,
  type MeshAnalysisResponse,
  type ModelArchetypeId,
  type ModelInstanceTransform,
  type ModelTransform,
  type NozzleDiameter,
  type PlateItem,
  type PlateProfile,
  type PrinterId,
  type PrinterInfo,
  type PrintersConfigResponse,
  type ProfileId,
  type SlicedProfileSnapshot,
  type SupportBlockerItem,
  type QualityPreset,
  type SavedProjectRecord,
  type SceneObjectTransform,
  type SliceResponse,
  type SuggestedRecipeInfo,
  type SupportType,
  type UploadProgressResponse,
  type ZColorRange,
} from './services/api';
import { AddPrinterModal } from './components/AddPrinterModal';
import { FarmDashboard } from './components/FarmDashboard';
import { PrinterSettingsModal } from './components/PrinterSettingsModal';
import {
  MATERIAL_DEFAULTS,
  PRINTER_SUPPORTED_MATERIALS,
  SlicerWizard,
  computeAutoTemperatures,
  computeDefaultSupportXY,
  computeSlotThermalConfig,
  getSupportedFlexibleVariants,
  negotiateMultiMaterialBedTemp,
} from './components/SlicerWizard';
import {
  Viewport3D,
  arrangeSceneObjectsOnBed,
  placeNewSceneObjectsWithoutCollision,
} from './components/Viewport3D';
import { GlobalProcessingOverlay } from './components/GlobalProcessingOverlay';

const DEFAULT_TRANSFORM: ModelTransform = {
  scalePercent: 100,
  rotX: 0,
  rotY: 0,
  rotZ: 0,
  offsetX: 0,
  offsetY: 0,
  offsetZ: 0,
  dropToBed: true,
  uniformScale: true,
};

const DEFAULT_EXTRUDERS: ExtruderSlotConfig[] = [
  { extruder_index: 0, material: 'pla', color_hex: '#22d3ee', high_speed: false, spool_min: 190, spool_max: 225, nozzle_temp: 213, nozzle_temp_initial_layer: 220, max_volumetric_speed: 32 },
  { extruder_index: 1, material: 'pla', color_hex: '#f97316', high_speed: false, spool_min: 190, spool_max: 225, nozzle_temp: 213, nozzle_temp_initial_layer: 220, max_volumetric_speed: 32 },
  { extruder_index: 2, material: 'pla', color_hex: '#22c55e', high_speed: false, spool_min: 190, spool_max: 225, nozzle_temp: 213, nozzle_temp_initial_layer: 220, max_volumetric_speed: 32 },
  { extruder_index: 3, material: 'pla', color_hex: '#a855f7', high_speed: false, spool_min: 190, spool_max: 225, nozzle_temp: 213, nozzle_temp_initial_layer: 220, max_volumetric_speed: 32 },
];

function normalizeExtruderSlots(slots: ExtruderSlotConfig[]): ExtruderSlotConfig[] {
  return slots.map((s, idx) => ({
    ...DEFAULT_EXTRUDERS[idx],
    ...s,
    material: s.material === 'soporte' ? 'pla' : s.material,
    extruder_index: idx,
  }));
}

const PREFS_STORAGE_KEY = 'nikk_slider_prefs_v1';

interface SavedUserPrefs {
  selectedPrinterId?: PrinterId;
  material?: MaterialType;
  nozzleDiameter?: NozzleDiameter;
  highSpeedFilament?: boolean;
  lithophaneMode?: boolean;
  spoolMinTemp?: number;
  spoolMaxTemp?: number;
  qualityPreset?: QualityPreset;
  autoLeveling?: boolean;
  extrudersConfig?: ExtruderSlotConfig[];
  modelExtruder?: number;
  supportExtruder?: number;
  last_session?: LastSessionData;
}

interface LastSessionData {
  mesh_id: string;
  file_name: string;
  printer_id?: PrinterId;
  material?: MaterialType;
  transform?: ModelTransform;
  part_extruder_map?: Record<string, number>;
  z_color_ranges?: ZColorRange[];
  supports?: boolean;
  support_type?: SupportType;
  support_style?: string;
  support_on_build_plate_only?: boolean;
  support_z_distance?: number;
  support_xy_distance?: number;
  adhesion_type?: AdhesionType;
  brim_width_mm?: number;
  layer_height_override?: number | null;
  outer_wall_speed_override?: number | null;
  infill_density_override?: number | null;
  spiral_mode?: boolean;
  print_sequence?: 'by layer' | 'by object';
  archetype?: ModelArchetypeId;
  recipe_overrides?: Record<string, unknown>;
  manual_overrides?: string[];
  scene_objects?: SceneObjectTransform[];
  selected_object_ids?: string[];
  plates?: PlateItem[];
  active_plate_id?: string;
  support_blockers?: SupportBlockerItem[];
  active_project_id?: string | null;
  active_project_title?: string | null;
  saved_at?: string;
}

function loadSavedUserPrefs(): SavedUserPrefs {
  try {
    const raw = window.localStorage.getItem(PREFS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Partial<SavedUserPrefs>;
    return typeof parsed === 'object' && parsed ? parsed : {};
  } catch {
    return {};
  }
}

function formatSecondsDiff(sec: number): string {
  const abs = Math.max(0, Math.round(sec));
  const h = Math.floor(abs / 3600);
  const m = Math.floor((abs % 3600) / 60);
  const s = abs % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`;
  if (m > 0) return `${m}m ${String(s).padStart(2, '0')}s`;
  return `${s}s`;
}

function parseTimeStrToSeconds(txt: string): number {
  let total = 0;
  const re = /(\d+)\s*([dhms])/gi;
  let m: RegExpExecArray | null;
  while ((m = re.exec(txt)) !== null) {
    const val = Number(m[1]);
    const unit = m[2].toLowerCase();
    if (unit === 'd') total += val * 86400;
    else if (unit === 'h') total += val * 3600;
    else if (unit === 'm') total += val * 60;
    else if (unit === 's') total += val;
  }
  return total;
}

export function App() {
  const { lang, toggleLang, t } = useI18n();
  const [initialPrefs] = useState<SavedUserPrefs>(() => loadSavedUserPrefs());
  const initLithophane = Boolean(initialPrefs.lithophaneMode);
  const initMat: MaterialType = initLithophane
    ? 'pla'
    : initialPrefs.material && initialPrefs.material in MATERIAL_DEFAULTS
      ? initialPrefs.material
      : 'pla';
  const initNozzle: NozzleDiameter =
    initialPrefs.nozzleDiameter &&
      [0.2, 0.4, 0.6, 0.8].includes(initialPrefs.nozzleDiameter)
      ? initialPrefs.nozzleDiameter
      : 0.4;

  const [activeTab, setActiveTab] = useState<'wizard' | 'monitor'>('wizard');
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [isLoadingExternalFile, setIsLoadingExternalFile] = useState<string | null>(null);
  const dragCounterRef = useRef(0);
  const suppressRestorePromptRef = useRef(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [journalOpen, setJournalOpen] = useState(false);
  const [quoteCalculatorOpen, setQuoteCalculatorOpen] = useState(false);
  const [systemSetupOpen, setSystemSetupOpen] = useState(false);
  const [timelapseModalOpen, setTimelapseModalOpen] = useState(false);
  const [activeTimelapseCount, setActiveTimelapseCount] = useState(0);

  useEffect(() => {
    const syncActiveTimelapses = () => {
      void fetchLocalTimelapses()
        .then((res) => setActiveTimelapseCount(res.active.length))
        .catch(() => { });
    };
    syncActiveTimelapses();
    const timer = window.setInterval(syncActiveTimelapses, 15000);
    return () => window.clearInterval(timer);
  }, []);

  const [printers, setPrinters] = useState<PrinterInfo[]>([]);
  const [machineProfiles, setMachineProfiles] = useState<MachineProfileInfo[]>([]);
  const [printersConfig, setPrintersConfig] =
    useState<PrintersConfigResponse | null>(null);
  const [volumetricLimits, setVolumetricLimits] = useState<
    Record<string, Record<string, number>>
  >({});
  const [highSpeedVolumetricLimits, setHighSpeedVolumetricLimits] = useState<
    Record<string, Record<string, number>>
  >({});
  const [selectedPrinterId, setSelectedPrinterId] = useState<PrinterId>(
    initialPrefs.selectedPrinterId || 'flsun_t1_pro_1',
  );
  const [addPrinterOpen, setAddPrinterOpen] = useState(false);

  const [stlFile, setStlFile] = useState<File | null>(null);
  const [meshId, setMeshId] = useState<string | null>(null);
  const [transform, setTransform] = useState<ModelTransform>(DEFAULT_TRANSFORM);
  const [analysis, setAnalysis] = useState<MeshAnalysisResponse | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isAutoOrienting, setIsAutoOrienting] = useState(false);
  const [orientationsAttempt, setOrientationsAttempt] = useState(1);
  const [orientationsError, setOrientationsError] = useState<string | null>(null);
  const orientationsAbortRef = useRef<AbortController | null>(null);
  const orientationsUserCancelledRef = useRef(false);
  const [isAutoArranging, setIsAutoArranging] = useState(false);
  const [isCuttingMesh, setIsCuttingMesh] = useState(false);
  const [isSplittingObjects, setIsSplittingObjects] = useState(false);
  const [sceneObjects, setSceneObjects] = useState<SceneObjectTransform[]>([]);
  const [selectedObjectIds, setSelectedObjectIds] = useState<string[]>([]);
  const [plates, setPlates] = useState<PlateItem[]>([
    { id: 'plate_1', index: 1, name: 'Placa 01', center_offset: [0, 0], locked: false },
  ]);
  const [activePlateId, setActivePlateId] = useState<string>('plate_1');
  const platesRef = useRef<PlateItem[]>(plates);
  const activePlateIdRef = useRef<string>(activePlateId);
  const plateGcodeCacheRef = useRef<
    Record<string, { sliceResult: SliceResponse; gcodeText: string | null }>
  >({});
  const isSwitchingPlateProfileRef = useRef<boolean>(false);
  useEffect(() => {
    platesRef.current = plates;
  }, [plates]);
  useEffect(() => {
    activePlateIdRef.current = activePlateId;
  }, [activePlateId]);
  const [autoOrientMsg, setAutoOrientMsg] = useState<string | null>(null);
  const [orientationsData, setOrientationsData] =
    useState<AIOrientationsResponse | null>(null);
  const [selectedOrientationId, setSelectedOrientationId] = useState<string | null>(
    null,
  );
  const [supportsAIData, setSupportsAIData] =
    useState<AnalyzeSupportsAIResponse | null>(null);
  const [isAnalyzingSupportsAI, setIsAnalyzingSupportsAI] = useState(false);
  const [supportsAIError, setSupportsAIError] = useState<string | null>(null);
  const [supportsPreviewMode, setSupportsPreviewMode] = useState<'tree' | 'normal'>('tree');
  const [supportsPreviewStyle, setSupportsPreviewStyle] = useState<string>('organic');
  const [supportsPreviewVisible, setSupportsPreviewVisible] = useState<boolean>(true);
  const supportsAIAbortRef = useRef<AbortController | null>(null);

  const [material, setMaterial] = useState<MaterialType>(initMat);
  const [materialVariant, setMaterialVariant] = useState<string>('tpu_95a');
  const [nozzleDiameter, setNozzleDiameter] = useState<NozzleDiameter>(initNozzle);
  const [highSpeedFilament, setHighSpeedFilament] = useState<boolean>(
    Boolean(initialPrefs.highSpeedFilament),
  );
  const [lithophaneMode, setLithophaneMode] = useState<boolean>(initLithophane);
  const [spoolMinTemp, setSpoolMinTemp] = useState<number>(
    typeof initialPrefs.spoolMinTemp === 'number'
      ? initialPrefs.spoolMinTemp
      : MATERIAL_DEFAULTS[initMat].recMin,
  );
  const [spoolMaxTemp, setSpoolMaxTemp] = useState<number>(
    typeof initialPrefs.spoolMaxTemp === 'number'
      ? initialPrefs.spoolMaxTemp
      : MATERIAL_DEFAULTS[initMat].recMax,
  );
  const [nozzleTempInitial, setNozzleTempInitial] = useState<number>(
    MATERIAL_DEFAULTS[initMat].nozzleInitial,
  );
  const [nozzleTemp, setNozzleTemp] = useState<number>(
    MATERIAL_DEFAULTS[initMat].nozzle,
  );
  const [bedTemp, setBedTemp] = useState<number>(MATERIAL_DEFAULTS[initMat].bed);

  const [supports, setSupports] = useState<boolean>(false);
  const [supportType, setSupportType] = useState<SupportType>('tree(auto)');
  const [supportStyle, setSupportStyle] = useState<string>('default');
  const [supportOnBuildPlateOnly, setSupportOnBuildPlateOnly] =
    useState<boolean>(true);
  const [supportZDistance, setSupportZDistance] = useState<number>(
    MATERIAL_DEFAULTS[initMat].defaultSupportZ,
  );
  const [supportXyDistance, setSupportXyDistance] = useState<number>(
    computeDefaultSupportXY(initMat, initNozzle),
  );
  const [adhesionType, setAdhesionType] = useState<AdhesionType>(
    initLithophane ? 'brim' : 'none',
  );
  const [brimWidthMm, setBrimWidthMm] = useState<number>(initLithophane ? 8 : 6);
  const [adhesionLabel, setAdhesionLabel] = useState<string | null>(
    initLithophane ? 'Brim Exterior 8 mm · Gap 0.12 mm (Litofanía)' : null,
  );
  const [primeTowerEnabled, setPrimeTowerEnabled] = useState<boolean>(true);
  const [primeTowerReason, setPrimeTowerReason] = useState<string | null>(
    'Torre de Purga activa por defecto en Creator 5 Pro (puedes desactivarla si deseas)',
  );
  const [primeTowerBrimOverride, setPrimeTowerBrimOverride] = useState<number | null>(null);
  const [enableTimelapse, setEnableTimelapse] = useState<boolean>(false);
  const [autoLeveling, setAutoLeveling] = useState<boolean>(
    Boolean(initialPrefs.autoLeveling),
  );
  const [qualityPreset, setQualityPreset] = useState<QualityPreset>(
    initialPrefs.qualityPreset || 'estandar',
  );
  const [specializedProfileId, setSpecializedProfileId] = useState<
    | 'none'
    | 'detalle_fino'
    | 'detalle_optimo'
    | 'piel_difusa'
    | 'rapido_funcional'
    | 'litofania_hd'
    | 'litofania_ultra'
    | 'litofania_vertical'
  >('none');

  const [isOptimizingAI, setIsOptimizingAI] = useState(false);
  const [aiReasoning, setAiReasoning] = useState<string | null>(null);
  const [aiProvider, setAiProvider] = useState<string | null>(null);
  const [isOptimizingSupportAI, setIsOptimizingSupportAI] = useState(false);
  const [aiSupportStatus, setAiSupportStatus] =
    useState<AISupportOrientResponse | null>(null);
  const [isAnalyzingAI, setIsAnalyzingAI] = useState(false);
  const [aiAnalysisResult, setAiAnalysisResult] =
    useState<AIAnalyzeModelResponse | null>(null);
  const [aiPriority, setAiPriority] = useState<AIPriorityMode>('balanced');
  const aiSupportProfileOverridesRef = useRef<Record<string, string | number | boolean> | null>(null);
  const [aiPreviewSelectedId, setAiPreviewSelectedId] = useState<string | null>(null);
  const [aiPreviewChanges, setAiPreviewChanges] = useState<string[]>([]);
  const [beforeAiSnapshot, setBeforeAiSnapshot] = useState<{
    transform: ModelTransform;
    sceneObjects: SceneObjectTransform[];
    supports: boolean;
    supportType: SupportType;
    supportStyle: string;
    supportOnBuildPlateOnly: boolean;
    supportZDistance: number;
    supportXyDistance: number;
    adhesionType: AdhesionType;
    brimWidthMm: number;
    nozzleTemp: number;
    bedTemp: number;
    layerHeightOverride: number | null;
    outerWallSpeedOverride: number | null;
    flowRatioOverride: number | null;
    infillDensityOverride: number | null;
    fuzzySkin: boolean;
    fuzzySkinThickness: number;
    fuzzySkinPointDistance: number;
    aiStrategyLabel: string | null;
    qualityPreset: QualityPreset;
    specializedProfileId:
      | 'none'
      | 'detalle_fino'
      | 'detalle_optimo'
      | 'piel_difusa'
      | 'rapido_funcional'
      | 'litofania_hd'
      | 'litofania_ultra'
      | 'litofania_vertical';
    aiQualityOverrides: string[];
    slicedProfileSnapshot: SlicedProfileSnapshot | null;
  } | null>(null);
  const [forceViewModeSignal, setForceViewModeSignal] = useState<{
    mode: 'stl' | 'gcode';
    seq: number;
  } | null>(null);
  const [aiQualityOverrides, setAiQualityOverrides] = useState<string[]>([]);
  const [isOptimizingSliceAI, setIsOptimizingSliceAI] = useState(false);
  const [aiOptimizeComparison, setAiOptimizeComparison] = useState<{
    strategyLabel: string;
    explanation: string;
    before: { time: string; grams: number; supportGrams: number; rot: string };
    after: {
      time: string;
      grams: number;
      supportGrams: number;
      rot: string;
      layerHeight: number;
      fuzzySkin: boolean;
    };
  } | null>(null);

  const [layerHeightOverride, setLayerHeightOverride] = useState<number | null>(null);
  const [outerWallSpeedOverride, setOuterWallSpeedOverride] = useState<number | null>(null);
  const [flowRatioOverride, setFlowRatioOverride] = useState<number | null>(null);
  const [infillDensityOverride, setInfillDensityOverride] = useState<number | null>(null);
  const [fuzzySkin, setFuzzySkin] = useState(false);
  const [fuzzySkinMode, setFuzzySkinMode] = useState<'none' | 'external' | 'all' | 'allwalls'>('external');
  const [fuzzySkinThickness, setFuzzySkinThickness] = useState(0.25);
  const [fuzzySkinPointDistance, setFuzzySkinPointDistance] = useState(0.4);
  const [slicingMode, setSlicingMode] = useState<'regular' | 'even_odd' | 'close_holes'>('regular');
  const [printSequence, setPrintSequence] = useState<'by layer' | 'by object'>('by layer');
  const [printOrder, setPrintOrder] = useState<'default' | 'as_obj_list'>('default');
  const [spiralMode, setSpiralMode] = useState(false);
  const [aiStrategyLabel, setAiStrategyLabel] = useState<string | null>(null);
  const [activeArchetype, setActiveArchetype] = useState<ModelArchetypeId>('GENERAL');
  const [manualOverrides, setManualOverrides] = useState<string[]>([]);
  const [recipeOverrides, setRecipeOverrides] = useState<Record<string, unknown>>({});
  const [availableRecipes, setAvailableRecipes] = useState<SuggestedRecipeInfo[]>([]);
  const [suggestedRecipeModal, setSuggestedRecipeModal] = useState<{
    open: boolean;
    initialRecipe: SuggestedRecipeInfo | null;
  }>({ open: false, initialRecipe: null });

  const [initialSliceSnapshot, setInitialSliceSnapshot] = useState<{
    sliceResult: SliceResponse;
    gcodeText: string | null;
    transform: ModelTransform;
    analysis: MeshAnalysisResponse | null;
    supports: boolean;
    supportType: SupportType;
    supportOnBuildPlateOnly: boolean;
    supportZDistance: number;
    supportXyDistance: number;
    adhesionType: AdhesionType;
    brimWidthMm: number;
    nozzleTemp: number;
    bedTemp: number;
    layerHeightOverride: number | null;
    outerWallSpeedOverride: number | null;
    flowRatioOverride: number | null;
    infillDensityOverride: number | null;
    fuzzySkin: boolean;
    aiStrategyLabel: string | null;
    qualityPreset: QualityPreset;
    specializedProfileId:
      | 'none'
      | 'detalle_fino'
      | 'detalle_optimo'
      | 'piel_difusa'
      | 'rapido_funcional'
      | 'litofania_hd'
      | 'litofania_ultra'
      | 'litofania_vertical';
  } | null>(null);

  const [savedProjects, setSavedProjects] = useState<SavedProjectRecord[]>([]);
  const [recentProjects, setRecentProjects] = useState<FullProjectSummary[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [activeProjectTitle, setActiveProjectTitle] = useState<string | null>(null);
  const activeProjectIdRef = useRef<string | null>(null);
  activeProjectIdRef.current = activeProjectId;
  const [windowSessionId] = useState<string>(() => {
    const p = new URLSearchParams(window.location.search).get('window_session_id');
    return p || `win_${Math.random().toString(36).slice(2, 10)}`;
  });
  const windowAccent = (() => {
    const palette = [
      { name: 'Cian Eléctrico', hex: '#22d3ee' },
      { name: 'Ámbar Dorado', hex: '#f59e0b' },
      { name: 'Esmeralda', hex: '#10b981' },
      { name: 'Violeta', hex: '#a855f7' },
      { name: 'Coral', hex: '#fb7185' },
    ];
    let h = 0;
    for (let i = 0; i < windowSessionId.length; i += 1) {
      h = (h * 31 + windowSessionId.charCodeAt(i)) >>> 0;
    }
    return palette[h % palette.length];
  })();
  const [openWindows, setOpenWindows] = useState<
    Record<string, { windowId: string; title: string; color: string; updatedAt: number }>
  >({});
  const [externalProjectsOpen, setExternalProjectsOpen] = useState(false);
  const [projectToast, setProjectToast] = useState<string | null>(null);
  const [isLoadingProjects, setIsLoadingProjects] = useState(false);

  const [isSlicing, setIsSlicing] = useState(false);
  const [sliceResult, setSliceResult] = useState<SliceResponse | null>(null);
  const [slicedProfileSnapshot, setSlicedProfileSnapshot] = useState<SlicedProfileSnapshot | null>(null);
  const [profileDrawerOpen, setProfileDrawerOpen] = useState(false);
  const [supportBlockers, setSupportBlockers] = useState<SupportBlockerItem[]>([]);
  const [gcodeText, setGcodeText] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [uploadActionMode, setUploadActionMode] = useState<
    'upload_only' | 'upload_and_print' | null
  >(null);
  const [liveUploadProgress, setLiveUploadProgress] =
    useState<UploadProgressResponse | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
  const [sendPrintMsg, setSendPrintMsg] = useState<string | null>(null);

  const [extrudersConfig, setExtrudersConfig] = useState<ExtruderSlotConfig[]>(() => {
    if (
      Array.isArray(initialPrefs.extrudersConfig) &&
      initialPrefs.extrudersConfig.length === 4
    ) {
      return normalizeExtruderSlots(initialPrefs.extrudersConfig);
    }
    return DEFAULT_EXTRUDERS;
  });
  const [modelExtruder, setModelExtruder] = useState<number>(() =>
    typeof initialPrefs.modelExtruder === 'number' &&
      initialPrefs.modelExtruder >= 0 &&
      initialPrefs.modelExtruder <= 3
      ? initialPrefs.modelExtruder
      : 0,
  );
  const [supportExtruder, setSupportExtruder] = useState<number>(() =>
    typeof initialPrefs.supportExtruder === 'number' &&
      initialPrefs.supportExtruder >= -1 &&
      initialPrefs.supportExtruder <= 3
      ? initialPrefs.supportExtruder
      : -1,
  );
  const [zColorRanges, setZColorRanges] = useState<ZColorRange[]>([]);
  const [layerPauses, setLayerPauses] = useState<LayerPauseItem[]>([]);
  const [partExtruderMap, setPartExtruderMap] = useState<Record<string, number>>({});
  const [chamberTempTarget, setChamberTempTarget] = useState<number | null>(null);
  const [pendingRestoreSession, setPendingRestoreSession] =
    useState<LastSessionData | null>(null);
  const [isRestoringSession, setIsRestoringSession] = useState(false);

  const analyzeSeqRef = useRef(0);
  const prefsLoadedRef = useRef(false);
  const lastSupportSyncKeyRef = useRef<string>('');

  const sessionSnapshot = useMemo(
    () => ({
      selectedPrinterId,
      transform,
      sceneObjects,
      selectedObjectIds,
      material,
      nozzleDiameter,
      highSpeedFilament,
      lithophaneMode,
      spoolMinTemp,
      spoolMaxTemp,
      nozzleTempInitial,
      nozzleTemp,
      bedTemp,
      supports,
      supportType,
      supportStyle,
      supportOnBuildPlateOnly,
      supportZDistance,
      supportXyDistance,
      adhesionType,
      brimWidthMm,
      primeTowerEnabled,
      qualityPreset,
      specializedProfileId,
      layerHeightOverride,
      outerWallSpeedOverride,
      flowRatioOverride,
      infillDensityOverride,
      fuzzySkin,
      fuzzySkinThickness,
      fuzzySkinPointDistance,
      extrudersConfig,
      modelExtruder,
      supportExtruder,
      partExtruderMap,
      layerPauses,
      supportBlockers,
    }),
    [
      selectedPrinterId,
      transform,
      sceneObjects,
      selectedObjectIds,
      material,
      nozzleDiameter,
      highSpeedFilament,
      lithophaneMode,
      spoolMinTemp,
      spoolMaxTemp,
      nozzleTempInitial,
      nozzleTemp,
      bedTemp,
      supports,
      supportType,
      supportStyle,
      supportOnBuildPlateOnly,
      supportZDistance,
      supportXyDistance,
      adhesionType,
      brimWidthMm,
      primeTowerEnabled,
      qualityPreset,
      specializedProfileId,
      layerHeightOverride,
      outerWallSpeedOverride,
      flowRatioOverride,
      infillDensityOverride,
      fuzzySkin,
      fuzzySkinThickness,
      fuzzySkinPointDistance,
      extrudersConfig,
      modelExtruder,
      supportExtruder,
      partExtruderMap,
      layerPauses,
      supportBlockers,
    ],
  );

  const applySessionSnapshot = useCallback((snap: typeof sessionSnapshot) => {
    setSelectedPrinterId(snap.selectedPrinterId);
    setTransform(snap.transform);
    setSceneObjects(snap.sceneObjects);
    setSelectedObjectIds(snap.selectedObjectIds);
    setMaterial(snap.material);
    setNozzleDiameter(snap.nozzleDiameter);
    setHighSpeedFilament(snap.highSpeedFilament);
    setLithophaneMode(snap.lithophaneMode);
    setSpoolMinTemp(snap.spoolMinTemp);
    setSpoolMaxTemp(snap.spoolMaxTemp);
    setNozzleTempInitial(snap.nozzleTempInitial);
    setNozzleTemp(snap.nozzleTemp);
    setBedTemp(snap.bedTemp);
    setSupports(snap.supports);
    setSupportType(snap.supportType);
    setSupportStyle(snap.supportStyle);
    setSupportOnBuildPlateOnly(snap.supportOnBuildPlateOnly);
    setSupportZDistance(snap.supportZDistance);
    setSupportXyDistance(snap.supportXyDistance);
    setAdhesionType(snap.adhesionType);
    setBrimWidthMm(snap.brimWidthMm);
    setPrimeTowerEnabled(snap.primeTowerEnabled);
    setQualityPreset(snap.qualityPreset);
    setSpecializedProfileId(snap.specializedProfileId);
    setLayerHeightOverride(snap.layerHeightOverride);
    setOuterWallSpeedOverride(snap.outerWallSpeedOverride);
    setFlowRatioOverride(snap.flowRatioOverride);
    setInfillDensityOverride(snap.infillDensityOverride);
    setFuzzySkin(snap.fuzzySkin);
    setFuzzySkinThickness(snap.fuzzySkinThickness);
    setFuzzySkinPointDistance(snap.fuzzySkinPointDistance);
    setExtrudersConfig(snap.extrudersConfig);
    setModelExtruder(snap.modelExtruder);
    setSupportExtruder(snap.supportExtruder);
    setPartExtruderMap(snap.partExtruderMap);
    setLayerPauses(snap.layerPauses);
    setSupportBlockers(snap.supportBlockers);
  }, []);

  const {
    canUndo,
    canRedo,
    undoCount,
    redoCount,
    undo: undoSession,
    redo: redoSession,
    resetHistory: resetSessionHistory,
  } = useSessionHistory({
    currentSnapshot: sessionSnapshot,
    onApplySnapshot: applySessionSnapshot,
    maxSteps: 80,
    debounceMs: 280,
  });

  useEffect(() => {
    const onGlobalKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const key = e.key.toLowerCase();
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName ?? '';
      const isTextInput =
        (tag === 'INPUT' &&
          !['range', 'checkbox', 'radio', 'button', 'submit'].includes(
            (target as HTMLInputElement).type || '',
          )) ||
        tag === 'TEXTAREA' ||
        Boolean(target?.isContentEditable);

      const isUndo = key === 'z' && !e.shiftKey;
      const isRedo =
        (e.ctrlKey && !e.metaKey && key === 'r') ||
        (e.metaKey && key === 'y') ||
        (e.ctrlKey && key === 'y') ||
        (key === 'z' && e.shiftKey);

      if (isTextInput && !isRedo) return;

      if (isUndo) {
        e.preventDefault();
        e.stopPropagation();
        undoSession();
      } else if (isRedo) {
        e.preventDefault();
        e.stopPropagation();
        redoSession();
      }
    };
    window.addEventListener('keydown', onGlobalKeyDown, { capture: true });
    return () => window.removeEventListener('keydown', onGlobalKeyDown, { capture: true });
  }, [undoSession, redoSession]);

  const activePrinter =
    printers.find((p) => p.printer_id === selectedPrinterId) ?? null;
  const activeProfileId: ProfileId =
    activePrinter?.profile_id ?? 'flsun_t1_pro';

  const refreshCatalog = () =>
    fetchCatalog()
      .then((catalog) => {
        setPrinters(catalog.printers);
        setMachineProfiles(catalog.machine_profiles ?? []);
        setVolumetricLimits(catalog.volumetric_limits_mm3_s);
        setHighSpeedVolumetricLimits(
          catalog.high_speed_volumetric_limits_mm3_s ?? {},
        );
        setSelectedPrinterId((cur) => {
          if (catalog.printers.some((p) => p.printer_id === cur)) return cur;
          return catalog.printers[0]?.printer_id ?? cur;
        });
      })
      .catch((err: unknown) => {
        setErrorMsg(
          err instanceof Error
            ? `No se pudo conectar con el backend FastAPI: ${err.message}`
            : 'Error cargando el catálogo de impresoras.',
        );
      });

  useEffect(() => {
    void refreshCatalog();

    fetchPrintersConfig()
      .then((cfg) => setPrintersConfig(cfg))
      .catch(() => {
        // Opcional en arranque si aún se está conectando
      });

    fetchUserPrefs()
      .then((raw) => {
        const p = raw as SavedUserPrefs;
        if (typeof p.selectedPrinterId === 'string' && p.selectedPrinterId) {
          setSelectedPrinterId(p.selectedPrinterId);
        }
        if (p.material && p.material in MATERIAL_DEFAULTS) {
          setMaterial(p.material);
        }
        if (p.nozzleDiameter && [0.2, 0.4, 0.6, 0.8].includes(p.nozzleDiameter)) {
          setNozzleDiameter(p.nozzleDiameter);
        }
        if (typeof p.highSpeedFilament === 'boolean') {
          setHighSpeedFilament(p.highSpeedFilament);
        }
        if (typeof p.lithophaneMode === 'boolean') {
          setLithophaneMode(p.lithophaneMode);
        }
        const effMatForSpool: MaterialType =
          p.material && ['pla', 'petg', 'abs', 'tpu'].includes(p.material)
            ? p.material
            : initMat;
        const matBounds = MATERIAL_DEFAULTS[effMatForSpool];
        const validSavedSpool =
          typeof p.spoolMinTemp === 'number' &&
          typeof p.spoolMaxTemp === 'number' &&
          p.spoolMaxTemp >= matBounds.nozzleMin &&
          p.spoolMinTemp <= matBounds.nozzleMax;
        if (validSavedSpool) {
          setSpoolMinTemp(p.spoolMinTemp as number);
          setSpoolMaxTemp(p.spoolMaxTemp as number);
        } else {
          setSpoolMinTemp(matBounds.recMin);
          setSpoolMaxTemp(matBounds.recMax);
        }
        if (p.qualityPreset) setQualityPreset(p.qualityPreset);
        if (typeof p.autoLeveling === 'boolean') setAutoLeveling(p.autoLeveling);
        if (Array.isArray(p.extrudersConfig) && p.extrudersConfig.length === 4) {
          setExtrudersConfig(normalizeExtruderSlots(p.extrudersConfig));
        }
        if (typeof p.modelExtruder === 'number' && p.modelExtruder >= 0 && p.modelExtruder <= 3) {
          setModelExtruder(p.modelExtruder);
        }
        if (typeof p.supportExtruder === 'number' && p.supportExtruder >= -1 && p.supportExtruder <= 3) {
          setSupportExtruder(p.supportExtruder);
        }
        if (
          !suppressRestorePromptRef.current &&
          p.last_session &&
          typeof p.last_session.mesh_id === 'string' &&
          p.last_session.mesh_id &&
          typeof p.last_session.file_name === 'string' &&
          p.last_session.file_name
        ) {
          setPendingRestoreSession(p.last_session);
        }
      })
      .catch(() => {
        // Fallback a localStorage si el backend aún está iniciando
      })
      .finally(() => {
        prefsLoadedRef.current = true;
      });
  }, []);

  // Persistir última configuración del usuario en localStorage y en disco del backend
  useEffect(() => {
    const payload = {
      selectedPrinterId,
      material,
      nozzleDiameter,
      highSpeedFilament,
      lithophaneMode,
      spoolMinTemp,
      spoolMaxTemp,
      qualityPreset,
      autoLeveling,
      extrudersConfig,
      modelExtruder,
      supportExtruder,
    };
    try {
      window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // Ignorar errores de cuota de localStorage
    }
    if (!prefsLoadedRef.current) return;
    const timer = window.setTimeout(() => {
      void saveUserPrefs(payload).catch(() => { });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [
    selectedPrinterId,
    material,
    nozzleDiameter,
    highSpeedFilament,
    lithophaneMode,
    spoolMinTemp,
    spoolMaxTemp,
    qualityPreset,
    autoLeveling,
    extrudersConfig,
    modelExtruder,
    supportExtruder,
  ]);

  // Guardar última sesión de modelo importado en disco para ofrecer reabrirlo al iniciar
  useEffect(() => {
    if (!prefsLoadedRef.current || !meshId || !stlFile) return;
    const timer = window.setTimeout(() => {
      void saveUserPrefs({
        last_session: {
          mesh_id: meshId,
          file_name: stlFile.name,
          printer_id: selectedPrinterId,
          material,
          transform,
          part_extruder_map: partExtruderMap,
          z_color_ranges: zColorRanges,
          supports,
          support_type: supportType,
          support_style: supportStyle,
          support_on_build_plate_only: supportOnBuildPlateOnly,
          support_z_distance: supportZDistance,
          support_xy_distance: supportXyDistance,
          adhesion_type: adhesionType,
          brim_width_mm: brimWidthMm,
          layer_height_override: layerHeightOverride,
          outer_wall_speed_override: outerWallSpeedOverride,
          infill_density_override: infillDensityOverride,
          spiral_mode: spiralMode,
          print_sequence: printSequence,
          archetype: activeArchetype,
          recipe_overrides: recipeOverrides,
          manual_overrides: manualOverrides,
          scene_objects: sceneObjects,
          selected_object_ids: selectedObjectIds,
          plates,
          active_plate_id: activePlateId,
          support_blockers: supportBlockers,
          active_project_id: activeProjectId,
          active_project_title: activeProjectTitle,
          saved_at: new Date().toISOString(),
        },
      }).catch(() => { });
    }, 450);
    return () => window.clearTimeout(timer);
  }, [
    meshId,
    stlFile,
    selectedPrinterId,
    material,
    transform,
    partExtruderMap,
    zColorRanges,
    supports,
    supportType,
    supportStyle,
    supportOnBuildPlateOnly,
    supportZDistance,
    supportXyDistance,
    adhesionType,
    brimWidthMm,
    layerHeightOverride,
    outerWallSpeedOverride,
    infillDensityOverride,
    spiralMode,
    printSequence,
    activeArchetype,
    recipeOverrides,
    manualOverrides,
    sceneObjects,
    selectedObjectIds,
    plates,
    activePlateId,
    supportBlockers,
  ]);

  // Recalcular temperaturas/caudal de T0..T3 si cambia boquilla o perfil y negociar cama en Creator 5 Pro
  useEffect(() => {
    if (activeProfileId !== 'creator5_pro') return;
    setPrimeTowerEnabled(true);
    setPrimeTowerReason('Torre de Purga activa por defecto en Creator 5 Pro (puedes desactivarla si deseas)');
    setExtrudersConfig((prev) =>
      prev.map((slot) => {
        const calc = computeSlotThermalConfig(
          slot,
          activeProfileId,
          nozzleDiameter,
          volumetricLimits,
          highSpeedVolumetricLimits,
        );
        if (
          slot.nozzle_temp === calc.nozzleNormal &&
          slot.nozzle_temp_initial_layer === calc.nozzleInitial &&
          slot.max_volumetric_speed === calc.maxVolFlow
        ) {
          return slot;
        }
        return {
          ...slot,
          spool_min: calc.spoolMin,
          spool_max: calc.spoolMax,
          nozzle_temp: calc.nozzleNormal,
          nozzle_temp_initial_layer: calc.nozzleInitial,
          max_volumetric_speed: calc.maxVolFlow,
        };
      }),
    );
  }, [activeProfileId, nozzleDiameter, volumetricLimits, highSpeedVolumetricLimits]);

  useEffect(() => {
    if (activeProfileId !== 'creator5_pro') return;
    const bodySlots = extrudersConfig.filter((s) => s.material !== 'soporte');
    const primarySlot =
      extrudersConfig[modelExtruder]?.material !== 'soporte'
        ? extrudersConfig[modelExtruder]
        : bodySlots[0];
    const effBodyMat: MaterialType =
      primarySlot && primarySlot.material in MATERIAL_DEFAULTS
        ? (primarySlot.material as MaterialType)
        : material;

    if (primarySlot && !lithophaneMode && effBodyMat !== material) {
      handleChangeMaterial(effBodyMat);
    } else if (primarySlot && !lithophaneMode) {
      const matMeta = MATERIAL_DEFAULTS[effBodyMat];
      if (spoolMaxTemp < matMeta.nozzleMin || spoolMinTemp > matMeta.nozzleMax) {
        setSpoolMinTemp(matMeta.recMin);
        setSpoolMaxTemp(matMeta.recMax);
      }
    }

    const supportSlot = supportExtruder >= 0 ? extrudersConfig[supportExtruder] : undefined;
    const supMat = supportSlot?.material ?? effBodyMat;
    const syncKey = `${supMat}_${effBodyMat}_${nozzleDiameter}`;
    if (!lithophaneMode && lastSupportSyncKeyRef.current !== syncKey) {
      lastSupportSyncKeyRef.current = syncKey;
      if (supMat === 'soporte') {
        setSupportZDistance(0.15);
        setSupportXyDistance(computeDefaultSupportXY(effBodyMat, nozzleDiameter));
      } else if (supMat in MATERIAL_DEFAULTS) {
        const m = supMat as MaterialType;
        setSupportZDistance(MATERIAL_DEFAULTS[m].defaultSupportZ);
        setSupportXyDistance(computeDefaultSupportXY(m, nozzleDiameter));
      }
    }

    const distinctBody = new Set(bodySlots.map((s) => s.material));
    if (distinctBody.size > 1) {
      setBedTemp(negotiateMultiMaterialBedTemp(extrudersConfig.map((s) => s.material)));
    }
  }, [
    activeProfileId,
    extrudersConfig,
    modelExtruder,
    supportExtruder,
    nozzleDiameter,
    lithophaneMode,
  ]);

  // Recalcular automáticamente las 3 temperaturas óptimas según perfil, material, rango y HS
  useEffect(() => {
    const matMeta = MATERIAL_DEFAULTS[material];
    const effMin =
      spoolMaxTemp < matMeta.nozzleMin || spoolMinTemp > matMeta.nozzleMax
        ? matMeta.recMin
        : spoolMinTemp;
    const effMax =
      spoolMaxTemp < matMeta.nozzleMin || spoolMinTemp > matMeta.nozzleMax
        ? matMeta.recMax
        : spoolMaxTemp;
    if (effMin !== spoolMinTemp || effMax !== spoolMaxTemp) {
      setSpoolMinTemp(effMin);
      setSpoolMaxTemp(effMax);
    }
    const auto = computeAutoTemperatures(
      activeProfileId,
      material,
      effMin,
      effMax,
      highSpeedFilament,
      nozzleDiameter,
    );
    setNozzleTempInitial(auto.nozzleInitial);
    setNozzleTemp(auto.nozzleNormal);
    setBedTemp(auto.bed);
  }, [
    activeProfileId,
    material,
    spoolMinTemp,
    spoolMaxTemp,
    highSpeedFilament,
    nozzleDiameter,
  ]);

  const runAnalysis = async (
    printerId: PrinterId,
    nextTransform: ModelTransform,
    options: {
      file?: File;
      cachedMeshId?: string;
      preserveUserSettings?: boolean;
      sceneObjectsOverride?: SceneObjectTransform[];
      activePlateIdOverride?: string;
      platesOverride?: PlateItem[];
    },
  ) => {
    const seq = ++analyzeSeqRef.current;
    setIsAnalyzing(true);
    setErrorMsg(null);
    setSliceResult(null);
    setSendPrintMsg(null);
    setGcodeText(null);
    const effSceneObjs = options.sceneObjectsOverride ?? sceneObjects;
    const effActivePlateId = options.activePlateIdOverride ?? activePlateIdRef.current;
    const effPlates = options.platesOverride ?? platesRef.current;
    try {
      let res: MeshAnalysisResponse;
      try {
        res = await analyzeMesh({
          printerId,
          file: options.cachedMeshId ? undefined : options.file,
          meshId: options.cachedMeshId,
          transform: nextTransform,
          sceneObjects: effSceneObjs.length > 0 ? effSceneObjs : undefined,
          activePlateId: effActivePlateId,
          plates: effPlates,
          material,
        });
      } catch (cachedErr) {
        const fallbackFile = options.file ?? stlFile;
        if (options.cachedMeshId && fallbackFile) {
          res = await analyzeMesh({
            printerId,
            file: fallbackFile,
            transform: nextTransform,
            sceneObjects: effSceneObjs.length > 0 ? effSceneObjs : undefined,
            activePlateId: effActivePlateId,
            plates: effPlates,
            material,
          });
        } else {
          throw cachedErr;
        }
      }
      if (seq !== analyzeSeqRef.current) return;
      setMeshId(res.mesh_id);
      setAnalysis(res);
      if (Array.isArray(res.available_recipes) && res.available_recipes.length > 0) {
        setAvailableRecipes(res.available_recipes);
      }
      if (!options.preserveUserSettings) {
        setSupports(res.suggests_supports);
        setAdhesionType(res.suggests_raft ? 'raft' : 'none');
      }
      if (
        !options.preserveUserSettings &&
        options.file &&
        res.detected_recipe &&
        res.detected_recipe.archetype !== 'GENERAL'
      ) {
        const curVals = buildCurrentProfileValuesForRecipe();
        const params = res.detected_recipe.params || {};
        const diffCount = Object.entries(params).filter(([k, v]) => {
          const cur = curVals[k];
          if (cur === undefined || cur === null) return true;
          return String(cur) !== String(v);
        }).length;
        if (diffCount >= 2) {
          setSuggestedRecipeModal({ open: true, initialRecipe: res.detected_recipe });
        }
      }

      if (!options.preserveUserSettings && options.file && res.plates && res.plates.length > 1) {
        platesRef.current = res.plates;
        activePlateIdRef.current = res.plates[0].id;
        setPlates(res.plates);
        setActivePlateId(res.plates[0].id);
      } else if (!options.preserveUserSettings && options.file) {
        const initPlates: PlateItem[] = [
          { id: 'plate_1', index: 1, name: 'Placa 01', center_offset: [0, 0], locked: false },
        ];
        platesRef.current = initPlates;
        activePlateIdRef.current = 'plate_1';
        setPlates(initPlates);
        setActivePlateId('plate_1');
      }

      if (
        !options.preserveUserSettings &&
        options.file &&
        !options.sceneObjectsOverride &&
        res.scene_objects &&
        res.scene_objects.length > 1
      ) {
        const defaultPlateId = res.plates?.[0]?.id || 'plate_1';
        const autoSceneObjs: SceneObjectTransform[] = res.scene_objects.map((o) => ({
          object_id: o.object_id,
          name: o.name,
          extruder: o.extruder,
          color_hex: o.color_hex,
          mesh_url: o.mesh_url,
          offset_x: Math.round((o.position?.[0] ?? 0) * 100) / 100,
          offset_y: Math.round((o.position?.[1] ?? 0) * 100) / 100,
          offset_z: Math.round((o.position?.[2] ?? 0) * 100) / 100,
          rot_x: 0,
          rot_y: 0,
          rot_z: 0,
          scale_percent: 100,
          scale_x: null,
          scale_y: null,
          scale_z: null,
          drop_to_bed: (o.position?.[2] ?? 0) <= 0.05,
          plate_id: o.plate_id || defaultPlateId,
          has_paint_colors: Boolean(o.has_paint_colors),
          dimensions_mm: o.dimensions_mm,
        }));
        setSceneObjects(autoSceneObjs);
        setSelectedObjectIds(autoSceneObjs.map((o) => o.object_id));
      }

      // Al cargar un archivo .3mf nuevo, inicializar mapeo de partes y zonas de color hacia T0..T3
      // SIN sobrescribir los colores físicos reales configurados en los carretes T0..T3
      if (!options.preserveUserSettings && options.file) {
        const nextMap: Record<string, number> = {};
        if (!res.is_multicolor && res.multimaterial_parts && res.multimaterial_parts.length > 0) {
          for (const p of res.multimaterial_parts) {
            nextMap[p.part_id] = p.extruder;
          }
        }
        const zoneCount =
          res.detected_colors && res.detected_colors.length > 0
            ? res.detected_colors.length
            : (res.detected_extruder_count ?? 1);
        if (res.is_multicolor && zoneCount > 1) {
          for (let z = 0; z < Math.min(4, zoneCount); z += 1) {
            nextMap[`zone_${z}`] = z;
          }
        }
        setPartExtruderMap(nextMap);
      }
    } catch (err: unknown) {
      if (seq !== analyzeSeqRef.current) return;
      setAnalysis(null);
      setErrorMsg(
        err instanceof Error ? err.message : 'Error analizando el archivo STL.',
      );
    } finally {
      if (seq === analyzeSeqRef.current) {
        setIsAnalyzing(false);
      }
    }
  };

  const handleSelectPrinter = (id: PrinterId) => {
    setSelectedPrinterId(id);
    setAutoOrientMsg(null);
    setAiSupportStatus(null);
    setSendPrintMsg(null);
    setErrorMsg(null);
    if (!stlFile) {
      if (meshId) setMeshId(null);
      return;
    }
    if (meshId) {
      void runAnalysis(id, transform, { cachedMeshId: meshId });
    } else {
      void runAnalysis(id, transform, { file: stlFile });
    }
  };

  const handleSelectStl = (file: File) => {
    setActiveProjectId(null);
    setActiveProjectTitle(null);
    activeProjectIdRef.current = null;
    setStlFile(file);
    setMeshId(null);
    setSceneObjects([]);
    setSelectedObjectIds([]);
    setTransform(DEFAULT_TRANSFORM);
    setAutoOrientMsg(null);
    setAiReasoning(null);
    setAiProvider(null);
    setAiSupportStatus(null);
    setSendPrintMsg(null);
    void runAnalysis(selectedPrinterId, DEFAULT_TRANSFORM, { file });
  };

  const transformAnalyzeTimerRef = useRef<number | null>(null);

  const handleChangeTransform = (nextTransform: ModelTransform) => {
    setTransform(nextTransform);
    setAutoOrientMsg(null);
    if (transformAnalyzeTimerRef.current !== null) {
      window.clearTimeout(transformAnalyzeTimerRef.current);
      transformAnalyzeTimerRef.current = null;
    }
    if (meshId) {
      transformAnalyzeTimerRef.current = window.setTimeout(() => {
        transformAnalyzeTimerRef.current = null;
        void runAnalysis(selectedPrinterId, nextTransform, {
          cachedMeshId: meshId,
          preserveUserSettings: true,
        });
      }, 220);
    } else if (stlFile) {
      void runAnalysis(selectedPrinterId, nextTransform, { file: stlFile });
    }
  };

  const applyRotationToTransform = (
    prev: ModelTransform,
    rx: number,
    ry: number,
    rz: number,
  ): ModelTransform => ({
    ...prev,
    rotX: rx,
    rotY: ry,
    rotZ: rz,
    offsetX: 0,
    offsetY: 0,
    offsetZ: 0,
    dropToBed: true,
    ...(prev.instances && prev.instances.length > 0
      ? {
        instances: prev.instances.map((inst) => ({
          ...inst,
          rot_x: rx,
          rot_y: ry,
          rot_z: rz,
          offset_x: 0,
          offset_y: 0,
          offset_z: 0,
          drop_to_bed: true,
        })),
      }
      : {}),
  });

  const applyOrientationToScene = (
    opt: OrientationOption,
    targetObjectId?: string | null,
  ) => {
    if (sceneObjects.length > 0) {
      if (targetObjectId) {
        setSceneObjects((prev) =>
          prev.map((obj) =>
            obj.object_id === targetObjectId
              ? {
                ...obj,
                rot_x: opt.rotation.rx,
                rot_y: opt.rotation.ry,
                rot_z: opt.rotation.rz,
                offset_z: 0,
                drop_to_bed: true,
              }
              : obj,
          ),
        );
        return;
      }

      const perObj = opt.per_object_rotations;
      setSceneObjects((prev) => {
        const rotated = prev.map((obj) => {
          const r = perObj?.[obj.object_id] ?? opt.rotation;
          return {
            ...obj,
            rot_x: r.rx,
            rot_y: r.ry,
            rot_z: r.rz,
            offset_z: 0,
            drop_to_bed: true,
          };
        });
        return rotated.length > 1
          ? arrangeSceneObjectsOnBed(
            rotated,
            new Set(rotated.map((o) => o.object_id)),
            activePrinter,
          )
          : rotated;
      });
      return;
    }

    handleChangeTransform(
      applyRotationToTransform(
        transform,
        opt.rotation.rx,
        opt.rotation.ry,
        opt.rotation.rz,
      ),
    );
  };

  const handleCancelAutoOrient = () => {
    orientationsUserCancelledRef.current = true;
    orientationsAbortRef.current?.abort();
    orientationsAbortRef.current = null;
    setIsAutoOrienting(false);
    setOrientationsError(null);
  };

  const reevaluateSettingsForOrientation = useCallback(
    async (
      opt: OrientationOption,
      targetObjectId?: string | null,
      options?: {
        meshIdOverride?: string | null;
        recipeOverride?: SuggestedRecipeInfo | null;
        signal?: AbortSignal;
      },
    ) => {
      const effMeshId = options?.meshIdOverride ?? meshId;
      if (!effMeshId) return;

      let localController: AbortController | null = null;
      let localTimer: number | null = null;
      let effSignal = options?.signal;
      if (!effSignal) {
        if (supportsAIAbortRef.current) {
          supportsAIAbortRef.current.abort();
        }
        localController = new AbortController();
        supportsAIAbortRef.current = localController;
        effSignal = localController.signal;
        localTimer = window.setTimeout(() => {
          localController?.abort(new DOMException('Timeout', 'TimeoutError'));
        }, 12000);
      }

      try {
        const nextTransform =
          sceneObjects.length === 0
            ? applyRotationToTransform(
                transform,
                opt.rotation.rx,
                opt.rotation.ry,
                opt.rotation.rz,
              )
            : transform;

        let nextSceneObjects: SceneObjectTransform[] | undefined;
        if (sceneObjects.length > 0) {
          if (targetObjectId) {
            nextSceneObjects = sceneObjects.map((obj) =>
              obj.object_id === targetObjectId
                ? {
                    ...obj,
                    rot_x: opt.rotation.rx,
                    rot_y: opt.rotation.ry,
                    rot_z: opt.rotation.rz,
                    offset_z: 0,
                    drop_to_bed: true,
                  }
                : obj,
            );
          } else {
            const perObj = opt.per_object_rotations;
            nextSceneObjects = sceneObjects.map((obj) => {
              const r = perObj?.[obj.object_id] ?? opt.rotation;
              return {
                ...obj,
                rot_x: r.rx,
                rot_y: r.ry,
                rot_z: r.rz,
                offset_z: 0,
                drop_to_bed: true,
              };
            });
          }
        }

        const supRes = await analyzeSupportsAI(
          {
            printer_id: selectedPrinterId,
            material,
            mesh_id: effMeshId,
            lang: lang === 'en' ? 'en' : 'es',
            scale_percent: nextTransform.scalePercent,
            scale_x: nextTransform.scaleX ?? null,
            scale_y: nextTransform.scaleY ?? null,
            scale_z: nextTransform.scaleZ ?? null,
            rot_x: nextTransform.rotX,
            rot_y: nextTransform.rotY,
            rot_z: nextTransform.rotZ,
            offset_x: nextTransform.offsetX,
            offset_y: nextTransform.offsetY,
            offset_z: nextTransform.offsetZ,
            drop_to_bed: nextTransform.dropToBed,
            scene_objects: nextSceneObjects,
            instances:
              !nextSceneObjects && nextTransform.instances?.length
                ? nextTransform.instances
                : undefined,
          },
          effSignal,
        );
        if (effSignal.aborted) return;

        const activeArch =
          options?.recipeOverride?.archetype ?? activeArchetypeRef.current;
        const activeRecipeObj =
          options?.recipeOverride ??
          availableRecipes.find((r) => r.archetype === activeArch) ??
          null;

        const pieces = supRes.pieces || [];
        const allNone =
          pieces.length > 0 && pieces.every((p) => p.recommended_type === 'none');
        const finalSupports = !(allNone && opt.overhang_ratio_pct <= 2.5);

        let finalSupportType: SupportType = supportType;
        let finalSupportStyle: string = supportStyle;
        if (
          activeArch === 'CURVED_ORGANIC_SHELL' ||
          activeArch === 'CHARACTER_OR_FACE'
        ) {
          finalSupportType = 'tree(auto)';
          finalSupportStyle = 'organic';
          setSupportOnBuildPlateOnly(true);
        } else {
          finalSupportType =
            supRes.overall_recommended_type === 'normal(auto)'
              ? 'normal(auto)'
              : 'tree(auto)';
          const recStyle = pieces[0]?.recommended_style;
          if (recStyle && recStyle !== 'default') {
            finalSupportStyle = recStyle;
          } else {
            finalSupportStyle =
              finalSupportType === 'normal(auto)' ? 'snug' : 'organic';
          }
        }

        setSupports(finalSupports);
        setSupportType(finalSupportType);
        setSupportStyle(finalSupportStyle as typeof supportStyle);

        const recipeParams = activeRecipeObj?.params || {};
        const primarySup = pieces[0]?.suggested_settings;
        if (
          typeof recipeParams.support_top_z_distance !== 'number' &&
          typeof primarySup?.support_top_z_distance === 'number'
        ) {
          setSupportZDistance(primarySup.support_top_z_distance);
        }
        if (
          typeof recipeParams.support_object_xy_distance !== 'number' &&
          typeof primarySup?.support_object_xy_distance === 'number'
        ) {
          setSupportXyDistance(primarySup.support_object_xy_distance);
        }

        const requiresBrim =
          pieces.some((p) => p.suggested_settings?.requires_brim) ||
          Boolean(opt.stability_warning);
        const contactArea = opt.contact_area_mm2;
        let finalAdhesion: AdhesionType = 'none';
        let finalBrimWidth = 6;

        if (activeArch === 'CURVED_ORGANIC_SHELL') {
          if (contactArea < 250 || requiresBrim) {
            finalAdhesion = 'brim';
            finalBrimWidth = contactArea < 120 ? 8 : 6;
          }
        } else if (contactArea >= 350 && !requiresBrim) {
          finalAdhesion = 'none';
        } else if (
          contactArea < 60 &&
          opt.z_height_mm > 65 &&
          activeArch !== 'CHARACTER_OR_FACE'
        ) {
          finalAdhesion = 'raft';
        } else {
          finalAdhesion = 'brim';
          finalBrimWidth = contactArea < 120 ? 8 : 6;
        }

        setAdhesionType(finalAdhesion);
        setBrimWidthMm(finalBrimWidth);
        aiAuditSeqRef.current += 1;

        setRecipeOverrides((prev) => ({
          ...prev,
          ...(activeRecipeObj && activeArch !== 'GENERAL' ? activeRecipeObj.params : {}),
          enable_support: finalSupports,
          support_type: finalSupportType,
          support_style: finalSupportStyle,
          brim_type: finalAdhesion === 'brim' ? 'outer_only' : 'no_brim',
          brim_width: finalBrimWidth,
          raft_layers: finalAdhesion === 'raft' ? 2 : 0,
        }));

        const supLabel = finalSupports ? `Soportes ${finalSupportType}` : 'Sin soportes';
        const adhLabel =
          finalAdhesion === 'brim'
            ? `Brim ${finalBrimWidth} mm`
            : finalAdhesion === 'raft'
              ? 'Balsa (Raft)'
              : 'Sin adherencia';
        setAutoOrientMsg(`${opt.title} · ${supLabel} · ${adhLabel}`);
      } catch {
        /* silencioso si fue abortado o timeout */
      } finally {
        if (localTimer !== null) window.clearTimeout(localTimer);
        if (localController && supportsAIAbortRef.current === localController) {
          supportsAIAbortRef.current = null;
        }
      }
    },
    [
      meshId,
      sceneObjects,
      transform,
      selectedPrinterId,
      material,
      lang,
      availableRecipes,
      supportType,
      supportStyle,
    ],
  );

  const handleAutoOrient = async () => {
    if (!meshId && !stlFile) return;
    orientationsUserCancelledRef.current = false;
    setIsAutoOrienting(true);
    setOrientationsAttempt(1);
    setOrientationsError(null);
    setErrorMsg(null);
    setSliceResult(null);
    setSendPrintMsg(null);
    setGcodeText(null);
    const seq = ++analyzeSeqRef.current;
    const singleSelectedObj =
      sceneObjects.length > 0 && selectedObjectIds.length === 1
        ? sceneObjects.find((o) => o.object_id === selectedObjectIds[0]) ?? null
        : null;
    try {
      let res: AIOrientationsResponse | null = null;
      let lastErr: unknown = null;
      for (let attempt = 1; attempt <= 2; attempt += 1) {
        if (orientationsUserCancelledRef.current || seq !== analyzeSeqRef.current) return;
        setOrientationsAttempt(attempt);
        const controller = new AbortController();
        orientationsAbortRef.current = controller;
        const timerId = window.setTimeout(() => {
          controller.abort(new DOMException('Timeout', 'TimeoutError'));
        }, 25000);
        try {
          res = await requestAIOrientations({
            printerId: selectedPrinterId,
            material,
            meshId,
            file: meshId ? null : stlFile,
            scalePercent: singleSelectedObj?.scale_percent || transform.scalePercent || 100,
            objectId: singleSelectedObj?.object_id ?? null,
            sceneObjects: !singleSelectedObj && sceneObjects.length > 1 ? sceneObjects : undefined,
            signal: controller.signal,
          });
          lastErr = null;
          break;
        } catch (err: unknown) {
          lastErr = err;
          if (orientationsUserCancelledRef.current || seq !== analyzeSeqRef.current) return;
        } finally {
          window.clearTimeout(timerId);
          if (orientationsAbortRef.current === controller) {
            orientationsAbortRef.current = null;
          }
        }
      }

      if (orientationsUserCancelledRef.current || seq !== analyzeSeqRef.current) return;
      if (!res) {
        const isTimeout =
          lastErr instanceof DOMException &&
          (lastErr.name === 'TimeoutError' || lastErr.name === 'AbortError');
        const msg = isTimeout
          ? 'Tiempo de espera agotado al analizar la geometría o conectar con la IA.'
          : lastErr instanceof Error && lastErr.message
            ? lastErr.message
            : 'Error al calcular orientaciones con IA.';
        setOrientationsError(msg);
        setErrorMsg(msg);
        return;
      }

      setMeshId(res.mesh_id);
      setOrientationsData(res);
      const rec =
        res.options.find((o) => o.id === res.recommended_id) ?? res.options[0];
      if (rec) {
        setSelectedOrientationId(rec.id);
        applyOrientationToScene(rec, res.target_object_id);
        setAutoOrientMsg(`${rec.title}: ${rec.explanation}`);
        void reevaluateSettingsForOrientation(rec, res.target_object_id, {
          meshIdOverride: res.mesh_id,
        });
      }
    } finally {
      orientationsAbortRef.current = null;
      setIsAutoOrienting(false);
    }
  };

  const handleSelectOrientation = (opt: OrientationOption) => {
    setSelectedOrientationId(opt.id);
    setAutoOrientMsg(`${opt.title}: ${opt.explanation}`);
    applyOrientationToScene(opt, orientationsData?.target_object_id);
    void reevaluateSettingsForOrientation(opt, orientationsData?.target_object_id);
  };

  const handleAnalyzeSupportsAI = async () => {
    if (!meshId && !stlFile) return;
    if (supportsAIAbortRef.current) {
      supportsAIAbortRef.current.abort();
    }
    const controller = new AbortController();
    supportsAIAbortRef.current = controller;
    setIsAnalyzingSupportsAI(true);
    setSupportsAIError(null);
    setErrorMsg(null);
    const timerId = window.setTimeout(() => {
      controller.abort(new DOMException('Timeout', 'TimeoutError'));
    }, 10000);
    try {
      const res = await analyzeSupportsAI(
        {
          printer_id: selectedPrinterId,
          material,
          mesh_id: meshId,
          lang: lang === 'en' ? 'en' : 'es',
          scale_percent: transform.scalePercent,
          scale_x: transform.scaleX ?? null,
          scale_y: transform.scaleY ?? null,
          scale_z: transform.scaleZ ?? null,
          rot_x: transform.rotX,
          rot_y: transform.rotY,
          rot_z: transform.rotZ,
          offset_x: transform.offsetX,
          offset_y: transform.offsetY,
          offset_z: transform.offsetZ,
          drop_to_bed: transform.dropToBed,
          scene_objects: sceneObjects.length > 0 ? sceneObjects : undefined,
          instances:
            sceneObjects.length === 0 && transform.instances?.length
              ? transform.instances
              : undefined,
        },
        controller.signal,
      );
      setSupportsAIData(res);
      setSupportsPreviewVisible(true);
      const isNorm = res.overall_recommended_type === 'normal(auto)';
      setSupportsPreviewMode(isNorm ? 'normal' : 'tree');
      const recStyle = res.pieces?.[0]?.recommended_style;
      setSupportsPreviewStyle(
        recStyle && recStyle !== 'default'
          ? recStyle
          : isNorm
            ? 'snug'
            : res.overall_recommended_type === 'tree(hybrid)'
              ? 'tree_hybrid'
              : 'organic',
      );
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : 'No se pudo completar el análisis de soportes IA.';
      setSupportsAIError(msg);
    } finally {
      window.clearTimeout(timerId);
      if (supportsAIAbortRef.current === controller) {
        supportsAIAbortRef.current = null;
      }
      setIsAnalyzingSupportsAI(false);
    }
  };

  const handleApplySupportsAI = (
    data: AnalyzeSupportsAIResponse,
    modeOverride?: 'tree' | 'normal',
    styleOverride?: string,
  ) => {
    const pieces = data.pieces || [];
    const distinctModes = new Set(
      pieces.map((p) => `${p.recommended_type}:${p.recommended_style ?? 'default'}`),
    );
    const allNone =
      pieces.length > 0 && pieces.every((p) => p.recommended_type === 'none');

    if (allNone && !modeOverride) {
      setSupports(false);
    } else {
      setSupports(true);
      const effectiveType: SupportType = modeOverride
        ? modeOverride === 'normal'
          ? 'normal(auto)'
          : 'tree(auto)'
        : data.overall_recommended_type === 'normal(auto)'
          ? 'normal(auto)'
          : 'tree(auto)';
      setSupportType(effectiveType);

      const fallbackStyle =
        pieces[0]?.recommended_style && pieces[0].recommended_style !== 'default'
          ? pieces[0].recommended_style
          : effectiveType === 'normal(auto)'
            ? 'snug'
            : 'organic';
      const chosenStyle = styleOverride || fallbackStyle;
      const validForType =
        effectiveType === 'normal(auto)'
          ? new Set(['default', 'grid', 'snug'])
          : new Set(['default', 'tree_slim', 'tree_strong', 'tree_hybrid', 'organic']);
      setSupportStyle(validForType.has(chosenStyle) ? chosenStyle : 'default');
    }

    const primary = pieces[0];
    if (typeof primary?.suggested_settings?.support_top_z_distance === 'number') {
      setSupportZDistance(primary.suggested_settings.support_top_z_distance);
    }
    if (typeof primary?.suggested_settings?.support_object_xy_distance === 'number') {
      setSupportXyDistance(primary.suggested_settings.support_object_xy_distance);
    }
    if (pieces.some((p) => p.suggested_settings?.requires_brim) && adhesionType === 'none') {
      setAdhesionType('brim');
    }

    if (sceneObjects.length > 1 && distinctModes.size > 1) {
      const recMap = new Map(pieces.map((p) => [p.object_id, p]));
      setSceneObjects((prev) =>
        prev.map((obj) => {
          const rec = recMap.get(obj.object_id);
          if (!rec) return obj;
          const isNone = rec.recommended_type === 'none';
          const isNorm = rec.recommended_type === 'normal(auto)';
          return {
            ...obj,
            overrides: {
              ...(obj.overrides ?? {}),
              enable_support: isNone ? false : true,
              support_type: isNone ? 'inherit' : isNorm ? 'normal(auto)' : 'tree(auto)',
              support_style: isNone ? 'inherit' : (rec.recommended_style ?? 'default'),
            },
          };
        }),
      );
    }

    setAutoOrientMsg(data.summary);
  };

  const computePlateGridOffsets = (count: number): [number, number][] => {
    if (count <= 1) return [[0, 0]];
    const pr = printers.find((p) => p.printer_id === selectedPrinterId) ?? null;
    const bedW = pr?.kinematics === 'delta' ? (pr.diameter_mm ?? 260) : (pr?.bed_mm?.[0] ?? 256);
    const bedD = pr?.kinematics === 'delta' ? (pr.diameter_mm ?? 260) : (pr?.bed_mm?.[1] ?? 256);
    const strideX = bedW * 1.25;
    const strideY = bedD * 1.25;
    const cols = Math.max(2, Math.ceil(Math.sqrt(count)));
    return Array.from({ length: count }, (_, idx) => {
      const row = Math.floor(idx / cols);
      const col = idx % cols;
      return [Math.round(col * strideX * 100) / 100, Math.round(-row * strideY * 100) / 100];
    });
  };

  const clonePlateProfile = (prof: PlateProfile): PlateProfile => ({
    ...prof,
    layer_pauses: [...(prof.layer_pauses || [])],
    ai_quality_overrides: [...(prof.ai_quality_overrides || [])],
  });

  const buildCurrentProfileValuesForRecipe = useCallback((): Record<
    string,
    string | number | boolean | null | undefined
  > => {
    const lh =
      layerHeightOverride ??
      (qualityPreset === 'rapidez_extrema' ? 0.28 : 0.2);
    return {
      spiral_mode: spiralMode,
      smooth_spiral: false,
      wall_loops: 2,
      top_shell_layers: 4,
      sparse_infill_density: infillDensityOverride ?? 15,
      enable_support: supports,
      support_type: supportType,
      support_on_build_plate_only: supportOnBuildPlateOnly,
      layer_height: lh,
      wall_generator: 'arachne',
      brim_type: adhesionType === 'brim' ? 'outer_only' : 'no_brim',
      brim_width: adhesionType === 'brim' ? brimWidthMm : 0,
      outer_wall_speed: outerWallSpeedOverride ?? 150,
      only_one_wall_top: false,
      top_surface_pattern: 'monotonicline',
      bottom_surface_pattern: 'monotonic',
      elefant_foot_compensation: 0.1,
      seam_position: 'aligned',
      slow_down_for_layer_cooling: true,
      precise_outer_wall: false,
      enable_arc_fitting: false,
      xy_hole_compensation: 0,
      print_sequence: printSequence === 'by object' ? 'by_object' : 'by_layer',
      ...(recipeOverrides as Record<string, string | number | boolean | null | undefined>),
    };
  }, [
    adhesionType,
    brimWidthMm,
    infillDensityOverride,
    layerHeightOverride,
    outerWallSpeedOverride,
    printSequence,
    qualityPreset,
    recipeOverrides,
    spiralMode,
    supportOnBuildPlateOnly,
    supportType,
    supports,
  ]);

  const applyArchetypeRecipeToActivePlate = useCallback(
    (recipe: SuggestedRecipeInfo, options?: { applyRotation?: boolean }) => {
      aiAuditSeqRef.current += 1;
      setActiveArchetype(recipe.archetype);
      const params = recipe.params || {};
      if (recipe.archetype === 'GENERAL') {
        setRecipeOverrides({});
        setSpiralMode(false);
        return;
      }
      setRecipeOverrides({ ...params });
      if (typeof params.spiral_mode === 'boolean') {
        setSpiralMode(params.spiral_mode);
      } else {
        setSpiralMode(false);
      }
      if (typeof params.layer_height === 'number') {
        setLayerHeightOverride(params.layer_height);
      }
      if (typeof params.sparse_infill_density === 'number') {
        setInfillDensityOverride(params.sparse_infill_density);
      }
      if (typeof params.enable_support === 'boolean') {
        setSupports(params.enable_support);
      }
      if (typeof params.enable_prime_tower === 'boolean') {
        setPrimeTowerEnabled(params.enable_prime_tower);
      }
      if (params.support_type === 'tree(auto)' || params.support_type === 'normal(auto)') {
        setSupportType(params.support_type);
      }
      if (typeof params.support_style === 'string' && params.support_style) {
        setSupportStyle(params.support_style as typeof supportStyle);
      }
      if (typeof params.support_on_build_plate_only === 'boolean') {
        setSupportOnBuildPlateOnly(params.support_on_build_plate_only);
      }
      if (params.brim_type === 'no_brim' && params.raft_layers === 0) {
        setAdhesionType('none');
      } else if (params.brim_type === 'outer_only' || params.brim_type === 'brim_only') {
        setAdhesionType('brim');
      }
      if (typeof params.brim_width === 'number') {
        setBrimWidthMm(params.brim_width);
      }
      if (typeof params.support_top_z_distance === 'number') {
        setSupportZDistance(params.support_top_z_distance);
      }
      if (typeof params.support_object_xy_distance === 'number') {
        setSupportXyDistance(params.support_object_xy_distance);
      }
      if (typeof params.outer_wall_speed === 'number') {
        setOuterWallSpeedOverride(params.outer_wall_speed);
      }
      if (typeof params.bed_temp === 'number') {
        setBedTemp(params.bed_temp);
      }
      if (params.print_sequence === 'by_object' || params.print_sequence === 'by object') {
        setPrintSequence('by object');
      }
      if (recipe.archetype === 'LITHOPHANE') {
        setLithophaneMode(true);
      }
      if (options?.applyRotation && recipe.suggested_rotation) {
        const sr = recipe.suggested_rotation;
        setTransform((prev) => ({
          ...prev,
          rotX: typeof sr.rot_x === 'number' ? sr.rot_x : prev.rotX,
          rotY: typeof sr.rot_y === 'number' ? sr.rot_y : prev.rotY,
          rotZ: typeof sr.rot_z === 'number' ? sr.rot_z : prev.rotZ,
        }));
      }
    },
    [],
  );

  const autoPrepareAfterArchetype = useCallback(
    async (recipe: SuggestedRecipeInfo) => {
      if (!meshId && !stlFile) return;
      if (recipe.archetype === 'VASE_SPIRAL' || recipe.archetype === 'LITHOPHANE') {
        return;
      }
      orientationsUserCancelledRef.current = false;
      setIsAutoOrienting(true);
      setOrientationsError(null);
      setAutoOrientMsg('Calculando posición óptima, soportes y adherencia...');

      const controller = new AbortController();
      orientationsAbortRef.current = controller;
      const timerId = window.setTimeout(() => {
        controller.abort(new DOMException('Timeout', 'TimeoutError'));
      }, 20000);

      try {
        const isMultiPlate = sceneObjects.length > 1;
        const singleSelectedObj =
          !isMultiPlate && sceneObjects.length === 1 && selectedObjectIds.length === 1
            ? sceneObjects.find((o) => o.object_id === selectedObjectIds[0]) ?? null
            : null;
        const orientRes = await requestAIOrientations({
          printerId: selectedPrinterId,
          material,
          meshId,
          file: meshId ? null : stlFile,
          scalePercent: singleSelectedObj?.scale_percent || transform.scalePercent || 100,
          objectId: isMultiPlate ? null : (singleSelectedObj?.object_id ?? null),
          sceneObjects: isMultiPlate ? sceneObjects : undefined,
          signal: controller.signal,
        });
        if (orientationsUserCancelledRef.current) return;

        setMeshId(orientRes.mesh_id);
        const rec =
          orientRes.options.find((o) => o.id === orientRes.recommended_id) ??
          orientRes.options[0];
        if (!rec) return;

        setSelectedOrientationId(rec.id);
        applyOrientationToScene(rec, orientRes.target_object_id);

        await reevaluateSettingsForOrientation(rec, orientRes.target_object_id, {
          meshIdOverride: orientRes.mesh_id,
          recipeOverride: recipe,
          signal: controller.signal,
        });
      } catch {
        /* silencioso si el usuario canceló o hubo timeout; la receta base ya quedó aplicada */
      } finally {
        window.clearTimeout(timerId);
        if (orientationsAbortRef.current === controller) {
          orientationsAbortRef.current = null;
        }
        setIsAutoOrienting(false);
      }
    },
    [
      meshId,
      stlFile,
      sceneObjects,
      selectedObjectIds,
      selectedPrinterId,
      material,
      transform,
      reevaluateSettingsForOrientation,
    ],
  );

  const activeArchetypeRef = useRef<ModelArchetypeId>('GENERAL');
  activeArchetypeRef.current = activeArchetype;
  const prevPrinterForRecipesRef = useRef<PrinterId | null>(null);
  const prevMaterialForRecipesRef = useRef<string | null>(null);
  const analysisRefForRecipes = useRef<MeshAnalysisResponse | null>(null);
  analysisRefForRecipes.current = analysis;
  const autoPrepareAfterArchetypeRef = useRef(autoPrepareAfterArchetype);
  autoPrepareAfterArchetypeRef.current = autoPrepareAfterArchetype;
  const meshIdRefForRecipes = useRef(meshId);
  meshIdRefForRecipes.current = meshId;
  const stlFileRefForRecipes = useRef(stlFile);
  stlFileRefForRecipes.current = stlFile;

  useEffect(() => {
    if (!selectedPrinterId) return;
    if (prevPrinterForRecipesRef.current === null && prevMaterialForRecipesRef.current === null) {
      prevPrinterForRecipesRef.current = selectedPrinterId;
      prevMaterialForRecipesRef.current = material;
      return;
    }
    if (
      prevPrinterForRecipesRef.current === selectedPrinterId
      && prevMaterialForRecipesRef.current === material
    ) {
      return;
    }
    prevPrinterForRecipesRef.current = selectedPrinterId;
    prevMaterialForRecipesRef.current = material;

    let cancelled = false;
    const hasFrontRelief = Boolean(analysisRefForRecipes.current?.is_multicolor);
    void fetchArchetypeRecipes(selectedPrinterId, hasFrontRelief, material)
      .then((recipes) => {
        if (cancelled || !Array.isArray(recipes) || recipes.length === 0) return;
        setAvailableRecipes(recipes);
        const targetArch =
          activeArchetypeRef.current && activeArchetypeRef.current !== 'GENERAL'
            ? activeArchetypeRef.current
            : (analysisRefForRecipes.current?.detected_recipe?.archetype ?? 'GENERAL');
        const matched = recipes.find((r) => r.archetype === targetArch);
        const hasLoadedModel = Boolean(meshIdRefForRecipes.current || stlFileRefForRecipes.current);
        if (hasLoadedModel && matched) {
          if (targetArch !== 'GENERAL') {
            const isFixedOrient =
              matched.archetype === 'LITHOPHANE' || matched.archetype === 'VASE_SPIRAL';
            applyArchetypeRecipeToActivePlate(matched, { applyRotation: isFixedOrient });
          }
          void autoPrepareAfterArchetypeRef.current(matched);
        }
        setSuggestedRecipeModal((prev) => {
          if (!prev.open || !prev.initialRecipe) return prev;
          const updated = recipes.find((r) => r.archetype === prev.initialRecipe?.archetype);
          return updated ? { ...prev, initialRecipe: updated } : prev;
        });
      })
      .catch(() => {
        /* silencioso si el backend aún está iniciando */
      });

    return () => {
      cancelled = true;
    };
  }, [selectedPrinterId, material, applyArchetypeRecipeToActivePlate]);

  const buildCurrentPlateProfile = useCallback(
    (): PlateProfile => ({
      lithophane_mode: lithophaneMode,
      dynamic_profile_id: qualityPreset,
      specialized_profile_id: specializedProfileId,
      layer_height: layerHeightOverride,
      material,
      nozzle_diameter: nozzleDiameter,
      high_speed_filament: highSpeedFilament,
      nozzle_temp_initial: nozzleTempInitial,
      nozzle_temp: nozzleTemp,
      bed_temp: bedTemp,
      supports,
      support_type: supportType,
      support_style: supportStyle,
      support_on_build_plate_only: supportOnBuildPlateOnly,
      support_z_distance: supportZDistance,
      support_xy_distance: supportXyDistance,
      adhesion_type: adhesionType,
      brim_width_mm: brimWidthMm,
      infill_density: infillDensityOverride,
      infill_pattern: 'gyroid',
      outer_wall_speed: outerWallSpeedOverride,
      flow_ratio: flowRatioOverride,
      fuzzy_skin: fuzzySkin,
      fuzzy_skin_mode: fuzzySkinMode,
      fuzzy_skin_thickness: fuzzySkinThickness,
      fuzzy_skin_point_distance: fuzzySkinPointDistance,
      slicing_mode: slicingMode,
      print_sequence: printSequence,
      print_order: printOrder,
      spiral_mode: spiralMode,
      auto_leveling: autoLeveling,
      enable_timelapse: enableTimelapse,
      layer_pauses: [...layerPauses],
      ai_quality_overrides: [...aiQualityOverrides],
      ai_strategy_label: aiStrategyLabel,
      archetype: activeArchetype,
      manual_overrides: [...manualOverrides],
      recipe_overrides: { ...recipeOverrides },
    }),
    [
      lithophaneMode,
      qualityPreset,
      specializedProfileId,
      layerHeightOverride,
      material,
      nozzleDiameter,
      highSpeedFilament,
      nozzleTempInitial,
      nozzleTemp,
      bedTemp,
      supports,
      supportType,
      supportStyle,
      supportOnBuildPlateOnly,
      supportZDistance,
      supportXyDistance,
      adhesionType,
      brimWidthMm,
      infillDensityOverride,
      outerWallSpeedOverride,
      flowRatioOverride,
      fuzzySkin,
      fuzzySkinMode,
      fuzzySkinThickness,
      fuzzySkinPointDistance,
      slicingMode,
      printSequence,
      printOrder,
      spiralMode,
      autoLeveling,
      enableTimelapse,
      layerPauses,
      aiQualityOverrides,
      aiStrategyLabel,
      activeArchetype,
      manualOverrides,
      recipeOverrides,
    ],
  );

  const applyPlateProfileToLeftMenu = useCallback((prof: PlateProfile) => {
    isSwitchingPlateProfileRef.current = true;
    setLithophaneMode(Boolean(prof.lithophane_mode));
    if (
      prof.dynamic_profile_id === 'fino' ||
      prof.dynamic_profile_id === 'estandar' ||
      prof.dynamic_profile_id === 'rapido'
    ) {
      setQualityPreset(prof.dynamic_profile_id as QualityPreset);
    }
    if (prof.specialized_profile_id) {
      setSpecializedProfileId(prof.specialized_profile_id as typeof specializedProfileId);
    }
    setLayerHeightOverride(prof.layer_height ?? null);
    if (
      prof.material === 'pla' ||
      prof.material === 'petg' ||
      prof.material === 'abs' ||
      prof.material === 'tpu' ||
      prof.material === 'pa'
    ) {
      setMaterial(prof.material as MaterialType);
    }
    if (
      prof.nozzle_diameter === 0.2 ||
      prof.nozzle_diameter === 0.4 ||
      prof.nozzle_diameter === 0.6 ||
      prof.nozzle_diameter === 0.8
    ) {
      setNozzleDiameter(prof.nozzle_diameter);
    }
    setHighSpeedFilament(Boolean(prof.high_speed_filament));
    if (typeof prof.nozzle_temp_initial === 'number') {
      setNozzleTempInitial(prof.nozzle_temp_initial);
    }
    if (typeof prof.nozzle_temp === 'number') setNozzleTemp(prof.nozzle_temp);
    if (typeof prof.bed_temp === 'number') setBedTemp(prof.bed_temp);
    setSupports(Boolean(prof.supports));
    if (prof.support_type === 'tree(auto)' || prof.support_type === 'normal(auto)') {
      setSupportType(prof.support_type);
    }
    setSupportStyle(prof.support_style || 'default');
    setSupportOnBuildPlateOnly(Boolean(prof.support_on_build_plate_only));
    if (typeof prof.support_z_distance === 'number') {
      setSupportZDistance(prof.support_z_distance);
    }
    if (typeof prof.support_xy_distance === 'number') {
      setSupportXyDistance(prof.support_xy_distance);
    }
    if (
      prof.adhesion_type === 'none' ||
      prof.adhesion_type === 'brim' ||
      prof.adhesion_type === 'raft'
    ) {
      setAdhesionType(prof.adhesion_type);
    }
    if (typeof prof.brim_width_mm === 'number') setBrimWidthMm(prof.brim_width_mm);
    setInfillDensityOverride(prof.infill_density ?? null);
    setOuterWallSpeedOverride(prof.outer_wall_speed ?? null);
    setFlowRatioOverride(prof.flow_ratio ?? null);
    setFuzzySkin(Boolean(prof.fuzzy_skin));
    if (
      prof.fuzzy_skin_mode === 'none' ||
      prof.fuzzy_skin_mode === 'external' ||
      prof.fuzzy_skin_mode === 'all' ||
      prof.fuzzy_skin_mode === 'allwalls'
    ) {
      setFuzzySkinMode(prof.fuzzy_skin_mode);
    }
    if (typeof prof.fuzzy_skin_thickness === 'number') {
      setFuzzySkinThickness(prof.fuzzy_skin_thickness);
    }
    if (typeof prof.fuzzy_skin_point_distance === 'number') {
      setFuzzySkinPointDistance(prof.fuzzy_skin_point_distance);
    }
    if (
      prof.slicing_mode === 'regular' ||
      prof.slicing_mode === 'even_odd' ||
      prof.slicing_mode === 'close_holes'
    ) {
      setSlicingMode(prof.slicing_mode);
    }
    if (prof.print_sequence === 'by layer' || prof.print_sequence === 'by object') {
      setPrintSequence(prof.print_sequence);
    }
    if (prof.print_order === 'default' || prof.print_order === 'as_obj_list') {
      setPrintOrder(prof.print_order);
    }
    setSpiralMode(Boolean(prof.spiral_mode));
    setAutoLeveling(Boolean(prof.auto_leveling));
    setEnableTimelapse(Boolean(prof.enable_timelapse));
    setLayerPauses(Array.isArray(prof.layer_pauses) ? [...prof.layer_pauses] : []);
    setAiQualityOverrides(
      Array.isArray(prof.ai_quality_overrides) ? [...prof.ai_quality_overrides] : [],
    );
    setAiStrategyLabel(prof.ai_strategy_label ?? null);
    setActiveArchetype(prof.archetype || 'GENERAL');
    setManualOverrides(Array.isArray(prof.manual_overrides) ? [...prof.manual_overrides] : []);
    setRecipeOverrides(
      prof.recipe_overrides && typeof prof.recipe_overrides === 'object'
        ? { ...prof.recipe_overrides }
        : {},
    );
    window.setTimeout(() => {
      isSwitchingPlateProfileRef.current = false;
    }, 0);
  }, []);

  // Sincronizar cambios del menú lateral izquierdo en tiempo real al perfil de la placa activa
  useEffect(() => {
    if (isSwitchingPlateProfileRef.current) return;
    const curProf = buildCurrentPlateProfile();
    const curActiveId = activePlateIdRef.current;
    setPlates((prev) => {
      const next = prev.map((p) =>
        p.id === curActiveId ? { ...p, profile: curProf } : p,
      );
      platesRef.current = next;
      return next;
    });
  }, [buildCurrentPlateProfile]);

  const handleAddPlate = () => {
    const curProf = buildCurrentPlateProfile();
    const curActiveId = activePlateIdRef.current;
    const nextCount = plates.length + 1;
    const offsets = computePlateGridOffsets(nextCount);
    const nextIdx = nextCount;
    const newId = `plate_${nextIdx}_${Date.now().toString(36).slice(-4)}`;
    const updated: PlateItem[] = [
      ...plates.map((p, i) => ({
        ...p,
        index: i + 1,
        center_offset: offsets[i],
        profile: p.id === curActiveId ? curProf : (p.profile ?? clonePlateProfile(curProf)),
      })),
      {
        id: newId,
        index: nextIdx,
        name: `${t.step2.plateLabel} ${String(nextIdx).padStart(2, '0')}`,
        center_offset: offsets[nextCount - 1],
        locked: false,
        profile: clonePlateProfile(curProf),
      },
    ];
    platesRef.current = updated;
    activePlateIdRef.current = newId;
    setPlates(updated);
    setActivePlateId(newId);
    setSliceResult(null);
    setGcodeText(null);
    if (meshId) {
      void runAnalysis(selectedPrinterId, transform, {
        cachedMeshId: meshId,
        preserveUserSettings: true,
        activePlateIdOverride: newId,
        platesOverride: updated,
      });
    }
  };

  const handleSelectPlate = (plateId: string) => {
    const prevId = activePlateIdRef.current;
    if (prevId !== plateId) {
      const outgoingProf = buildCurrentPlateProfile();
      const updated = platesRef.current.map((p) =>
        p.id === prevId ? { ...p, profile: outgoingProf } : p,
      );
      platesRef.current = updated;
      setPlates(updated);
      const targetPlate = updated.find((p) => p.id === plateId);
      if (targetPlate?.profile) {
        applyPlateProfileToLeftMenu(targetPlate.profile);
      }
      const cachedGcode = plateGcodeCacheRef.current[plateId];
      if (cachedGcode) {
        setSliceResult(cachedGcode.sliceResult);
        setGcodeText(cachedGcode.gcodeText);
      } else {
        setSliceResult(null);
        setGcodeText(null);
      }
    }
    activePlateIdRef.current = plateId;
    setActivePlateId(plateId);
    if (meshId) {
      void runAnalysis(selectedPrinterId, transform, {
        cachedMeshId: meshId,
        preserveUserSettings: true,
        activePlateIdOverride: plateId,
      });
    }
  };

  const handleCopyProfileToOtherPlates = () => {
    const curProf = buildCurrentPlateProfile();
    const next = platesRef.current.map((p) => ({
      ...p,
      profile: clonePlateProfile(curProf),
    }));
    platesRef.current = next;
    setPlates(next);
    setSendPrintMsg(t.step2.copiedProfileNotice);
    window.setTimeout(() => setSendPrintMsg(null), 2500);
  };

  const handleToggleLockPlate = (plateId: string) => {
    setPlates((prev) =>
      prev.map((p) => (p.id === plateId ? { ...p, locked: !p.locked } : p)),
    );
  };

  const handleDeletePlate = (plateId: string) => {
    if (plates.length <= 1) return;
    const removedIdx = plates.findIndex((p) => p.id === plateId);
    const prevAvailableIdx = Math.max(0, removedIdx - 1);
    const remaining = plates.filter((p) => p.id !== plateId);
    const fallbackPlate = remaining[prevAvailableIdx] ?? remaining[0];
    const removedPlate = plates.find((p) => p.id === plateId);
    const offsets = computePlateGridOffsets(remaining.length);
    const reindexed = remaining.map((p, i) => ({
      ...p,
      index: i + 1,
      center_offset: offsets[i],
    }));

    // Limpieza estricta de memoria: purgar caché de G-code, Soportes IA y selección huérfana del plato eliminado
    delete plateGcodeCacheRef.current[plateId];
    const validPlateIds = new Set(reindexed.map((p) => p.id));
    for (const k of Object.keys(plateGcodeCacheRef.current)) {
      if (!validPlateIds.has(k)) {
        delete plateGcodeCacheRef.current[k];
      }
    }
    if (activePlateId === plateId) {
      setSupportsAIData(null);
      setSupportsAIError(null);
    }

    const dx = fallbackPlate.center_offset[0] - (removedPlate?.center_offset[0] ?? 0);
    const dy = fallbackPlate.center_offset[1] - (removedPlate?.center_offset[1] ?? 0);
    platesRef.current = reindexed;
    const nextActivePlate = reindexed[prevAvailableIdx] ?? reindexed[0];
    if (activePlateId === plateId) {
      activePlateIdRef.current = nextActivePlate.id;
      setActivePlateId(nextActivePlate.id);
      if (nextActivePlate.profile) {
        applyPlateProfileToLeftMenu(nextActivePlate.profile);
      }
      const cachedGcode = plateGcodeCacheRef.current[nextActivePlate.id];
      if (cachedGcode) {
        setSliceResult(cachedGcode.sliceResult);
        setGcodeText(cachedGcode.gcodeText);
      } else {
        setSliceResult(null);
        setGcodeText(null);
      }
    }
    setSelectedObjectIds((prevSel) =>
      prevSel.filter((id) => sceneObjects.some((o) => o.object_id === id)),
    );
    if (sceneObjects.length > 0) {
      handleChangeSceneObjects(
        sceneObjects.map((o) =>
          (o.plate_id || 'plate_1') === plateId
            ? {
                ...o,
                plate_id: fallbackPlate.id,
                offset_x: Math.round((o.offset_x + dx) * 100) / 100,
                offset_y: Math.round((o.offset_y + dy) * 100) / 100,
              }
            : o,
        ),
      );
    } else if (transform.instances && transform.instances.length > 0) {
      handleChangeTransform({
        ...transform,
        instances: transform.instances.map((it) =>
          (it.plate_id || 'plate_1') === plateId
            ? {
                ...it,
                plate_id: fallbackPlate.id,
                offset_x: Math.round((it.offset_x + dx) * 100) / 100,
                offset_y: Math.round((it.offset_y + dy) * 100) / 100,
              }
            : it,
        ),
      });
    }
    setPlates(reindexed);
  };

  const handleMoveObjectToPlate = (targetId: string, destPlateId: string) => {
    const destPlate = plates.find((p) => p.id === destPlateId);
    if (!destPlate) return;
    activePlateIdRef.current = destPlate.id;
    setActivePlateId(destPlate.id);
    if (sceneObjects.length > 0) {
      handleChangeSceneObjects(
        sceneObjects.map((o) => {
          if (o.object_id !== targetId) return o;
          const srcPlate = plates.find((p) => p.id === (o.plate_id || 'plate_1'));
          const dx = destPlate.center_offset[0] - (srcPlate?.center_offset[0] ?? 0);
          const dy = destPlate.center_offset[1] - (srcPlate?.center_offset[1] ?? 0);
          return {
            ...o,
            plate_id: destPlate.id,
            offset_x: Math.round((o.offset_x + dx) * 100) / 100,
            offset_y: Math.round((o.offset_y + dy) * 100) / 100,
            offset_z: 0,
            drop_to_bed: true,
          };
        }),
      );
    } else if (transform.instances && transform.instances.length > 0) {
      handleChangeTransform({
        ...transform,
        instances: transform.instances.map((it) => {
          if (it.instance_id !== targetId) return it;
          const srcPlate = plates.find((p) => p.id === (it.plate_id || 'plate_1'));
          const dx = destPlate.center_offset[0] - (srcPlate?.center_offset[0] ?? 0);
          const dy = destPlate.center_offset[1] - (srcPlate?.center_offset[1] ?? 0);
          return {
            ...it,
            plate_id: destPlate.id,
            offset_x: Math.round((it.offset_x + dx) * 100) / 100,
            offset_y: Math.round((it.offset_y + dy) * 100) / 100,
            offset_z: 0,
            drop_to_bed: true,
          };
        }),
      });
    }
  };

  const handleSliceActivePlate = () => {
    const hasObjsOnPlate =
      sceneObjects.length > 0
        ? sceneObjects.some((o) => (o.plate_id || 'plate_1') === activePlateId)
        : (transform.instances && transform.instances.length > 0
            ? transform.instances.some((it) => (it.plate_id || 'plate_1') === activePlateId)
            : activePlateId === (plates[0]?.id ?? 'plate_1'));
    if (!hasObjsOnPlate) {
      setErrorMsg(t.step2.emptyPlateWarning);
      return;
    }
    void handleSlice();
  };

  const sceneAnalyzeTimerRef = useRef<number | null>(null);
  const handleChangeSceneObjects = (nextObjs: SceneObjectTransform[]) => {
    setSceneObjects(nextObjs);
    setSliceResult(null);
    setGcodeText(null);
    if (!meshId) return;
    if (sceneAnalyzeTimerRef.current !== null) {
      window.clearTimeout(sceneAnalyzeTimerRef.current);
    }
    sceneAnalyzeTimerRef.current = window.setTimeout(() => {
      void runAnalysis(selectedPrinterId, transform, {
        cachedMeshId: meshId,
        sceneObjectsOverride: nextObjs,
        preserveUserSettings: true,
      });
    }, 220);
  };

  const handleSplitObjects = async () => {
    if (!meshId && !stlFile) return;
    setIsSplittingObjects(true);
    setErrorMsg(null);
    try {
      const res = await splitMeshObjects({
        printerId: selectedPrinterId,
        meshId,
        file: meshId ? null : stlFile,
      });
      setMeshId(res.mesh_id);
      const effInstances =
        transform.instances && transform.instances.length > 0
          ? transform.instances
          : [
              {
                instance_id: 'inst_1',
                offset_x: transform.offsetX ?? 0,
                offset_y: transform.offsetY ?? 0,
                offset_z: transform.offsetZ ?? 0,
                rot_x: transform.rotX ?? 0,
                rot_y: transform.rotY ?? 0,
                rot_z: transform.rotZ ?? 0,
                scale_percent: transform.scalePercent ?? 100,
                scale_x: transform.scaleX ?? null,
                scale_y: transform.scaleY ?? null,
                scale_z: transform.scaleZ ?? null,
                drop_to_bed: transform.dropToBed ?? true,
                plate_id: activePlateIdRef.current,
              },
            ];
      const mappedObjs: SceneObjectTransform[] = [];
      effInstances.forEach((inst, instIdx) => {
        const isx = Math.max(0.01, (inst.scale_x ?? inst.scale_percent ?? 100) / 100);
        const isy = Math.max(0.01, (inst.scale_y ?? inst.scale_percent ?? 100) / 100);
        const isz = Math.max(0.01, (inst.scale_z ?? inst.scale_percent ?? 100) / 100);
        const rzRad = ((inst.rot_z ?? 0) * Math.PI) / 180;
        const cosZ = Math.cos(rzRad);
        const sinZ = Math.sin(rzRad);
        for (const o of res.scene_objects) {
          const px = (o.position?.[0] ?? 0) * isx;
          const py = (o.position?.[1] ?? 0) * isy;
          const rxOff = px * cosZ - py * sinZ;
          const ryOff = px * sinZ + py * cosZ;
          mappedObjs.push({
            object_id:
              instIdx === 0 ? o.object_id : `${o.object_id}__clone_split_${instIdx}`,
            name: effInstances.length > 1 ? `${o.name} (#${instIdx + 1})` : o.name,
            extruder: o.extruder,
            color_hex: o.color_hex,
            mesh_url: o.mesh_url,
            offset_x: Math.round(((inst.offset_x ?? 0) + rxOff) * 100) / 100,
            offset_y: Math.round(((inst.offset_y ?? 0) + ryOff) * 100) / 100,
            offset_z: inst.drop_to_bed === false ? (inst.offset_z ?? 0) : 0,
            rot_x: inst.rot_x ?? 0,
            rot_y: inst.rot_y ?? 0,
            rot_z: inst.rot_z ?? 0,
            scale_percent: inst.scale_percent ?? 100,
            scale_x: inst.scale_x ?? null,
            scale_y: inst.scale_y ?? null,
            scale_z: inst.scale_z ?? null,
            drop_to_bed: inst.drop_to_bed ?? true,
            plate_id: inst.plate_id || activePlateIdRef.current,
            dimensions_mm: [
              Math.round(((o.dimensions_mm?.[0] ?? 0) * isx) * 100) / 100,
              Math.round(((o.dimensions_mm?.[1] ?? 0) * isy) * 100) / 100,
              Math.round(((o.dimensions_mm?.[2] ?? 0) * isz) * 100) / 100,
            ],
          });
        }
      });
      setSceneObjects(mappedObjs);
      setSelectedObjectIds(mappedObjs[0]?.object_id ? [mappedObjs[0].object_id] : []);
      void runAnalysis(selectedPrinterId, transform, {
        cachedMeshId: res.mesh_id,
        sceneObjectsOverride: mappedObjs,
        preserveUserSettings: true,
      });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error dividiendo el modelo en objetos.',
      );
    } finally {
      setIsSplittingObjects(false);
    }
  };

  const [isImportingModels, setIsImportingModels] = useState(false);
  const importInputRef = useRef<HTMLInputElement | null>(null);
  const handleImportFilesRef = useRef<(files: File[]) => Promise<void>>(async () => { });

  const triggerImportModelsPicker = useCallback(() => {
    setActiveTab('wizard');
    importInputRef.current?.click();
  }, []);

  const handleImportFilesToPlate = async (files: File[]) => {
    const validFiles = files.filter((f) =>
      /\.(stl|3mf|obj|amf|step|stp|glb|gltf|zip)$/i.test(f.name),
    );
    if (validFiles.length === 0) {
      setErrorMsg(
        'Formato no compatible. Admite .3MF, .STL, .GLB, .GLTF, .OBJ, .AMF, .STEP/.STP y .ZIP.',
      );
      return;
    }

    if (
      !meshId &&
      !stlFile &&
      validFiles.length === 1 &&
      /\.(stl|3mf|glb|gltf|obj|amf|step|stp)$/i.test(validFiles[0].name)
    ) {
      setActiveTab('wizard');
      handleSelectStl(validFiles[0]);
      return;
    }

    setActiveTab('wizard');
    setIsImportingModels(true);
    setErrorMsg(null);
    setSliceResult(null);
    setSendPrintMsg(null);
    setGcodeText(null);
    try {
      const res = await importModelsToPlate({
        printerId: selectedPrinterId,
        meshId,
        hasExistingSceneObjects: sceneObjects.length > 0,
        baseExtruder: modelExtruder,
        baseName: stlFile?.name || 'Pieza 1',
        files: validFiles,
      });

      let existingObjs: SceneObjectTransform[] = sceneObjects;
      if (existingObjs.length === 0 && res.base_objects.length > 0) {
        const sx = Math.max(0.01, (transform.scaleX ?? transform.scalePercent) / 100);
        const sy = Math.max(0.01, (transform.scaleY ?? transform.scalePercent) / 100);
        const sz = Math.max(0.01, (transform.scaleZ ?? transform.scalePercent) / 100);
        existingObjs = res.base_objects.map((o) => {
          const relZ = Math.round(((o.position?.[2] ?? 0) * sz) * 100) / 100;
          const keepRelativeZ = relZ > 0.05;
          return {
            object_id: o.object_id,
            name: o.name,
            extruder: o.extruder,
            color_hex: o.color_hex,
            mesh_url: o.mesh_url,
            offset_x: Math.round(((transform.offsetX ?? 0) + (o.position?.[0] ?? 0) * sx) * 100) / 100,
            offset_y: Math.round(((transform.offsetY ?? 0) + (o.position?.[1] ?? 0) * sy) * 100) / 100,
            offset_z: keepRelativeZ ? relZ : (transform.dropToBed === false ? (transform.offsetZ ?? 0) : 0),
            rot_x: transform.rotX,
            rot_y: transform.rotY,
            rot_z: transform.rotZ,
            scale_percent: transform.scalePercent,
            scale_x: transform.scaleX ?? null,
            scale_y: transform.scaleY ?? null,
            scale_z: transform.scaleZ ?? null,
            drop_to_bed: keepRelativeZ ? false : (transform.dropToBed ?? true),
            has_paint_colors: Boolean(o.has_paint_colors),
            paint_palette: o.paint_palette ?? [],
            dimensions_mm: [
              Math.round(((o.dimensions_mm?.[0] ?? 0) * sx) * 100) / 100,
              Math.round(((o.dimensions_mm?.[1] ?? 0) * sy) * 100) / 100,
              Math.round(((o.dimensions_mm?.[2] ?? 0) * sz) * 100) / 100,
            ],
          };
        });
      }

      const rawNewObjs: SceneObjectTransform[] = res.imported_objects.map((o) => ({
        object_id: o.object_id,
        name: o.name,
        extruder: o.extruder,
        color_hex: o.color_hex,
        mesh_url: o.mesh_url,
        offset_x: 0,
        offset_y: 0,
        offset_z: 0,
        rot_x: 0,
        rot_y: 0,
        rot_z: 0,
        scale_percent: 100,
        scale_x: null,
        scale_y: null,
        scale_z: null,
        drop_to_bed: true,
        has_paint_colors: Boolean(o.has_paint_colors),
        paint_palette: o.paint_palette ?? [],
        dimensions_mm: o.dimensions_mm,
      }));

      const placedNewObjs = placeNewSceneObjectsWithoutCollision(
        existingObjs,
        rawNewObjs,
        activePrinter,
      );
      const nextSceneObjs = [...existingObjs, ...placedNewObjs];

      if (!stlFile) {
        setStlFile(validFiles[0]);
      }
      setMeshId(res.mesh_id);
      setSceneObjects(nextSceneObjs);
      setSelectedObjectIds(placedNewObjs.map((o) => o.object_id));

      await runAnalysis(selectedPrinterId, transform, {
        cachedMeshId: res.mesh_id,
        preserveUserSettings: true,
        sceneObjectsOverride: nextSceneObjs,
      });
      showProjectToast(
        placedNewObjs.length === 1
          ? `Pieza agregada al plato: ${placedNewObjs[0].name}`
          : `${placedNewObjs.length} piezas agregadas al plato`,
      );
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error importando el modelo al plato.',
      );
    } finally {
      setIsImportingModels(false);
    }
  };
  handleImportFilesRef.current = handleImportFilesToPlate;

  const handleMergeObjects = () => {
    setSceneObjects([]);
    setSelectedObjectIds([]);
  };

  const handleSplitSingleObject = async (objectId: string) => {
    if (!meshId) return;
    const targetObj = sceneObjects.find((o) => o.object_id === objectId);
    if (!targetObj) return;
    setIsSplittingObjects(true);
    setErrorMsg(null);
    try {
      const res = await splitSceneObject({
        meshId,
        printerId: selectedPrinterId,
        objectId,
      });
      if (res.scene_objects.length <= 1) {
        showProjectToast(`"${targetObj.name}" es una sola malla continua.`);
        return;
      }
      const sx = Math.max(0.01, (targetObj.scale_x ?? targetObj.scale_percent) / 100);
      const sy = Math.max(0.01, (targetObj.scale_y ?? targetObj.scale_percent) / 100);
      const sz = Math.max(0.01, (targetObj.scale_z ?? targetObj.scale_percent) / 100);
      const splitMapped: SceneObjectTransform[] = res.scene_objects.map((o) => {
        return {
          object_id: o.object_id,
          name: `${targetObj.name} · ${o.name}`,
          extruder: o.extruder || targetObj.extruder,
          color_hex: o.color_hex ?? targetObj.color_hex,
          mesh_url: o.mesh_url,
          offset_x: Math.round(((targetObj.offset_x ?? 0) + (o.position?.[0] ?? 0) * sx) * 100) / 100,
          offset_y: Math.round(((targetObj.offset_y ?? 0) + (o.position?.[1] ?? 0) * sy) * 100) / 100,
          offset_z: 0,
          rot_x: targetObj.rot_x,
          rot_y: targetObj.rot_y,
          rot_z: targetObj.rot_z,
          scale_percent: targetObj.scale_percent,
          scale_x: targetObj.scale_x ?? null,
          scale_y: targetObj.scale_y ?? null,
          scale_z: targetObj.scale_z ?? null,
          drop_to_bed: true,
          dimensions_mm: [
            Math.round(((o.dimensions_mm?.[0] ?? 0) * sx) * 100) / 100,
            Math.round(((o.dimensions_mm?.[1] ?? 0) * sy) * 100) / 100,
            Math.round(((o.dimensions_mm?.[2] ?? 0) * sz) * 100) / 100,
          ],
        };
      });
      const nextScene = sceneObjects.flatMap((o) =>
        o.object_id === objectId ? splitMapped : [o],
      );
      setSceneObjects(nextScene);
      setSelectedObjectIds(splitMapped.map((o) => o.object_id));
      showProjectToast(`"${targetObj.name}" dividido en ${splitMapped.length} partes.`);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error dividiendo el objeto seleccionado.',
      );
    } finally {
      setIsSplittingObjects(false);
    }
  };

  const handleMergeSelectedObjects = async (objectIds: string[]) => {
    if (!meshId) return;
    const idSet = new Set(objectIds);
    const targets = sceneObjects.filter((o) => idSet.has(o.object_id));
    if (targets.length < 2) return;
    setIsSplittingObjects(true);
    setErrorMsg(null);
    try {
      const res = await mergeSceneObjects({
        meshId,
        printerId: selectedPrinterId,
        objects: targets,
      });
      const mo = res.merged_object;
      const mergedZ = Math.round((mo.position?.[2] ?? 0) * 100) / 100;
      const mergedTransform: SceneObjectTransform = {
        object_id: mo.object_id,
        name: mo.name || `${targets[0].name} (Unido)`,
        extruder: mo.extruder,
        color_hex: mo.color_hex,
        mesh_url: mo.mesh_url,
        offset_x: Math.round((mo.position?.[0] ?? 0) * 100) / 100,
        offset_y: Math.round((mo.position?.[1] ?? 0) * 100) / 100,
        offset_z: mergedZ,
        rot_x: 0,
        rot_y: 0,
        rot_z: 0,
        scale_percent: 100,
        scale_x: null,
        scale_y: null,
        scale_z: null,
        drop_to_bed: mergedZ <= 0.05,
        dimensions_mm: mo.dimensions_mm,
      };
      let inserted = false;
      const nextScene: SceneObjectTransform[] = [];
      for (const o of sceneObjects) {
        if (idSet.has(o.object_id)) {
          if (!inserted) {
            nextScene.push(mergedTransform);
            inserted = true;
          }
        } else {
          nextScene.push(o);
        }
      }
      setSceneObjects(nextScene);
      setSelectedObjectIds([mergedTransform.object_id]);
      showProjectToast(`${targets.length} objetos unidos en "${mergedTransform.name}".`);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error uniendo los objetos seleccionados.',
      );
    } finally {
      setIsSplittingObjects(false);
    }
  };

  const handleAutoArrange = async (
    instances: ModelInstanceTransform[],
    opts?: { spread?: boolean },
  ) => {
    if (!meshId) return;
    setIsAutoArranging(true);
    setErrorMsg(null);
    setSliceResult(null);
    setGcodeText(null);
    try {
      const res = await autoArrangeModels({
        printer_id: selectedPrinterId,
        mesh_id: meshId,
        instances,
        min_distance_mm: 6,
        spread: Boolean(opts?.spread),
      });
      const act = res.instances[0];
      const nextTransform: ModelTransform = {
        ...transform,
        ...(act
          ? {
            offsetX: act.offset_x,
            offsetY: act.offset_y,
            offsetZ: act.offset_z,
          }
          : {}),
        instances: res.instances,
      };
      setTransform(nextTransform);
      setAutoOrientMsg(res.message);
      await runAnalysis(selectedPrinterId, nextTransform, { cachedMeshId: meshId });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error al auto-ordenar instancias en cama.',
      );
    } finally {
      setIsAutoArranging(false);
    }
  };

  const handleFetchLayOnFaces = async (): Promise<LayOnFaceCandidate[]> => {
    if (!meshId && !stlFile) return [];
    const res = await fetchLayOnFaceCandidates({
      printerId: selectedPrinterId,
      meshId,
      file: meshId ? null : stlFile,
      transform,
    });
    return res.candidates;
  };

  const handleCutMesh = async ({
    cutZMm,
    tiltXDeg,
    tiltYDeg,
    keepMode,
  }: {
    cutZMm: number;
    tiltXDeg: number;
    tiltYDeg: number;
    keepMode: 'upper' | 'lower' | 'both';
  }) => {
    if (!meshId && !stlFile) return;
    setIsCuttingMesh(true);
    setErrorMsg(null);
    setSliceResult(null);
    setGcodeText(null);
    try {
      const res = await cutMeshByPlane({
        printerId: selectedPrinterId,
        meshId,
        file: meshId ? null : stlFile,
        cutZMm,
        tiltXDeg,
        tiltYDeg,
        keepMode,
        transform,
      });
      const nextFile = await fetchCachedMeshFile(res.mesh_id, `cut_${res.mesh_id}.stl`);
      setStlFile(nextFile);
      setMeshId(res.mesh_id);
      setTransform(DEFAULT_TRANSFORM);
      setAnalysis(res.analysis);
      setSupports(res.analysis.suggests_supports);
      setAdhesionType(res.analysis.suggests_raft ? 'raft' : 'none');
      setAutoOrientMsg(res.message);
      setPartExtruderMap({});
      if (res.parts_count > 1) {
        try {
          const splitRes = await splitMeshObjects({
            printerId: selectedPrinterId,
            meshId: res.mesh_id,
          });
          const mappedObjs: SceneObjectTransform[] = splitRes.scene_objects.map((o) => ({
            object_id: o.object_id,
            name: o.name,
            extruder: o.extruder,
            color_hex: o.color_hex,
            mesh_url: o.mesh_url,
            offset_x: o.position?.[0] ?? 0,
            offset_y: o.position?.[1] ?? 0,
            offset_z: o.position?.[2] ?? 0,
            rot_x: o.rotation?.[0] ?? 0,
            rot_y: o.rotation?.[1] ?? 0,
            rot_z: o.rotation?.[2] ?? 0,
            scale_percent: o.scale?.[0] ?? 100,
            scale_x: null,
            scale_y: null,
            scale_z: null,
            drop_to_bed: true,
            dimensions_mm: o.dimensions_mm ?? [0, 0, 0],
          }));
          setSceneObjects(mappedObjs);
          setSelectedObjectIds(mappedObjs.length > 0 ? [mappedObjs[0].object_id] : []);
          setMeshId(splitRes.mesh_id);
        } catch {
          setSceneObjects([]);
          setSelectedObjectIds([]);
        }
      } else {
        setSceneObjects([]);
        setSelectedObjectIds([]);
      }
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error ejecutando el corte geométrico.',
      );
    } finally {
      setIsCuttingMesh(false);
    }
  };

  const handleChangeMaterialVariant = (nextVarId: string) => {
    setMaterialVariant(nextVarId);
    if (material === 'tpu' || material === 'tpe') {
      const vList = getSupportedFlexibleVariants(activeProfileId, material);
      const vInfo = vList.find((v) => v.id === nextVarId);
      if (vInfo) {
        setSpoolMinTemp(vInfo.recMin);
        setSpoolMaxTemp(vInfo.recMax);
        setBedTemp(vInfo.bed);
        const calc = computeAutoTemperatures(
          selectedPrinterId,
          material,
          vInfo.recMin,
          vInfo.recMax,
          highSpeedFilament,
          nozzleDiameter,
        );
        setNozzleTempInitial(calc.nozzleInitial);
        setNozzleTemp(calc.nozzleNormal);
      }
    }
  };

  useEffect(() => {
    const supported = PRINTER_SUPPORTED_MATERIALS[activeProfileId] ?? ['pla', 'petg', 'abs', 'tpu'];
    if (!supported.includes(material)) {
      const plaMeta = MATERIAL_DEFAULTS.pla;
      setMaterial('pla');
      setSpoolMinTemp(plaMeta.recMin);
      setSpoolMaxTemp(plaMeta.recMax);
      setSupportZDistance(plaMeta.defaultSupportZ);
      setSupportXyDistance(computeDefaultSupportXY('pla', nozzleDiameter));
    } else if (material === 'tpu' || material === 'tpe') {
      const variants = getSupportedFlexibleVariants(activeProfileId, material);
      if (variants.length > 0 && !variants.some((v) => v.id === materialVariant)) {
        handleChangeMaterialVariant(variants[0].id);
      }
    }
  }, [activeProfileId]);

  const handleChangeMaterial = (nextMat: MaterialType) => {
    if (lithophaneMode && nextMat !== 'pla') {
      return;
    }
    const meta = MATERIAL_DEFAULTS[nextMat];
    setMaterial(nextMat);
    if (nextMat === 'tpu' || nextMat === 'tpe') {
      const variants = getSupportedFlexibleVariants(activeProfileId, nextMat);
      const defVar = variants[0];
      if (defVar) {
        setMaterialVariant(defVar.id);
        setSpoolMinTemp(defVar.recMin);
        setSpoolMaxTemp(defVar.recMax);
        setBedTemp(defVar.bed);
      } else {
        setSpoolMinTemp(meta.recMin);
        setSpoolMaxTemp(meta.recMax);
      }
    } else {
      setSpoolMinTemp(meta.recMin);
      setSpoolMaxTemp(meta.recMax);
    }
    setSupportZDistance(meta.defaultSupportZ);
    setSupportXyDistance(computeDefaultSupportXY(nextMat, nozzleDiameter));
    setAiReasoning(null);
    setAiSupportStatus(null);
  };

  const handleToggleLithophaneMode = (enabled: boolean) => {
    setLithophaneMode(enabled);
    setAiReasoning(null);
    setAiSupportStatus(null);
    if (enabled) {
      const plaMeta = MATERIAL_DEFAULTS.pla;
      setMaterial('pla');
      setSpoolMinTemp(plaMeta.recMin);
      setSpoolMaxTemp(plaMeta.recMax);
      setSupportZDistance(plaMeta.defaultSupportZ);
      setSupportXyDistance(computeDefaultSupportXY('pla', nozzleDiameter));
      setSupports(false);
      setAdhesionType('brim');
      setBrimWidthMm(8);
      setAdhesionLabel('Brim Exterior 8 mm · Gap 0.12 mm (Litofanía)');
      handleSelectDynamicProfile('litofania_hd');
    } else if (specializedProfileId.startsWith('litofania_')) {
      handleSelectDynamicProfile('estandar');
    }
  };

  const handleChangeNozzleDiameter = (nextNozzle: NozzleDiameter) => {
    setNozzleDiameter(nextNozzle);
    setSupportXyDistance(computeDefaultSupportXY(material, nextNozzle));
  };

  const skipNextAutoAuditRef = useRef(false);
  const sliceAbortRef = useRef<AbortController | null>(null);

  const runRealSlice = async (overrides?: {
    meshIdOverride?: string | null;
    transformOverride?: ModelTransform;
    supportsOverride?: boolean;
    supportTypeOverride?: SupportType;
    plateOnlyOverride?: boolean;
    zDistOverride?: number;
    xyDistOverride?: number;
    adhesionOverride?: AdhesionType;
    brimWidthOverride?: number;
    nozzleTempOverride?: number;
    bedTempOverride?: number;
    layerHeightOverride?: number | null;
    outerWallSpeedOverride?: number | null;
    flowRatioOverride?: number | null;
    infillDensityOverride?: number | null;
    fuzzySkinOverride?: boolean;
    fuzzySkinThicknessOverride?: number;
    fuzzySkinPointDistanceOverride?: number;
    aiStrategyLabelOverride?: string | null;
    profileOverrides?: Record<string, unknown>;
  }): Promise<{ res: SliceResponse; rawGcode: string }> => {
    const minBound = Math.min(spoolMinTemp, spoolMaxTemp - 5);
    const maxBound = Math.max(spoolMaxTemp, minBound + 5);
    const safeInitial = Math.min(maxBound, Math.max(minBound, nozzleTempInitial));
    const safeNormal =
      overrides?.nozzleTempOverride !== undefined
        ? overrides.nozzleTempOverride
        : Math.min(maxBound, Math.max(minBound, nozzleTemp));

    const effSupports = lithophaneMode
      ? false
      : overrides?.supportsOverride !== undefined
        ? overrides.supportsOverride
        : supports;
    const effAdhesion: AdhesionType = lithophaneMode
      ? 'brim'
      : (overrides?.adhesionOverride ?? adhesionType);
    const rawBrim =
      overrides?.brimWidthOverride !== undefined ? overrides.brimWidthOverride : brimWidthMm;
    const effBrim = lithophaneMode ? Math.max(8, Math.min(10, rawBrim)) : rawBrim;

    const effMeshId =
      overrides?.meshIdOverride !== undefined ? overrides.meshIdOverride : meshId;
    const effLh =
      overrides?.layerHeightOverride !== undefined ? overrides.layerHeightOverride : layerHeightOverride;
    const effOuterSpeed =
      overrides?.outerWallSpeedOverride !== undefined
        ? overrides.outerWallSpeedOverride
        : outerWallSpeedOverride;
    const effFlow =
      overrides?.flowRatioOverride !== undefined ? overrides.flowRatioOverride : flowRatioOverride;
    const effInfill =
      overrides?.infillDensityOverride !== undefined
        ? overrides.infillDensityOverride
        : infillDensityOverride;
    const effFuzzy =
      overrides?.fuzzySkinOverride !== undefined ? overrides.fuzzySkinOverride : fuzzySkin;
    const effFuzzyThick = overrides?.fuzzySkinThicknessOverride ?? fuzzySkinThickness;
    const effFuzzyDist = overrides?.fuzzySkinPointDistanceOverride ?? fuzzySkinPointDistance;
    const effStrategy =
      overrides?.aiStrategyLabelOverride !== undefined
        ? overrides.aiStrategyLabelOverride
        : aiStrategyLabel;

    const res = await sliceModel({
      printer_id: selectedPrinterId,
      material: lithophaneMode ? 'pla' : material,
      material_variant:
        !lithophaneMode && (material === 'tpu' || material === 'tpe')
          ? materialVariant
          : null,
      nozzle_temp: safeNormal,
      nozzle_temp_initial_layer: safeInitial,
      bed_temp: overrides?.bedTempOverride !== undefined ? overrides.bedTempOverride : bedTemp,
      nozzle_diameter: nozzleDiameter,
      high_speed_filament: highSpeedFilament,
      lithophane_mode: lithophaneMode,
      supports: effSupports,
      support_type: overrides?.supportTypeOverride ?? supportType,
      support_style: supportStyle,
      support_on_build_plate_only:
        overrides?.plateOnlyOverride !== undefined
          ? overrides.plateOnlyOverride
          : supportOnBuildPlateOnly,
      support_z_distance:
        overrides?.zDistOverride !== undefined ? overrides.zDistOverride : supportZDistance,
      support_xy_distance:
        overrides?.xyDistOverride !== undefined ? overrides.xyDistOverride : supportXyDistance,
      adhesion_type: effAdhesion,
      brim_width_mm: effBrim,
      ...(effLh !== null ? { layer_height_override: effLh } : {}),
      ...(effOuterSpeed !== null ? { outer_wall_speed_override: effOuterSpeed } : {}),
      ...(effFlow !== null ? { flow_ratio_override: effFlow } : {}),
      ...(effInfill !== null ? { infill_density_override: effInfill } : {}),
      fuzzy_skin: effFuzzy,
      fuzzy_skin_mode: fuzzySkinMode,
      fuzzy_skin_thickness: effFuzzyThick,
      fuzzy_skin_point_distance: effFuzzyDist,
      slicing_mode: slicingMode,
      print_sequence: printSequence,
      print_order: printOrder,
      spiral_mode: spiralMode,
      ...(effStrategy ? { ai_strategy_label: effStrategy } : {}),
      ...(stlFile?.name ? { model_filename: stlFile.name } : {}),
      prime_tower_mode: primeTowerEnabled ? 'ultra_save' : 'off',
      enable_prime_tower: primeTowerEnabled,
      enable_timelapse: enableTimelapse,
      auto_leveling: autoLeveling,
      quality_preset: qualityPreset,
      mesh_id: effMeshId,
      file: effMeshId ? null : stlFile,
      transform: overrides?.transformOverride ?? transform,
      layer_pauses: layerPauses,
      ...(aiQualityOverrides.length > 0 ? { quality_overrides: aiQualityOverrides } : {}),
      ...(primeTowerEnabled && primeTowerBrimOverride !== null
        ? {
          profile_overrides: {
            prime_tower_brim_width: primeTowerBrimOverride,
            ...(overrides?.profileOverrides ?? {}),
          },
        }
        : overrides?.profileOverrides && Object.keys(overrides.profileOverrides).length > 0
          ? { profile_overrides: overrides.profileOverrides }
          : {}),
      ...(Object.keys(recipeOverrides).length > 0 ? { recipe_overrides: recipeOverrides } : {}),
      archetype: activeArchetype,
      ...(supportBlockers.length > 0 ? { support_blockers: supportBlockers } : {}),
      ...(sceneObjects.length > 0 ? { scene_objects: sceneObjects } : {}),
      active_plate_id: activePlateId,
      plates,
      ...(activeProfileId === 'creator5_pro'
        ? {
          extruders_config: extrudersConfig,
          model_extruder: modelExtruder,
          support_extruder: supportExtruder,
          z_color_ranges: zColorRanges,
          part_extruder_map: partExtruderMap,
          ...(chamberTempTarget !== null ? { chamber_temp_target: chamberTempTarget } : {}),
        }
        : {}),
    }, sliceAbortRef.current?.signal);
    const rawGcode = await fetchGcodeText(res.gcode_url);
    if (res.applied_pauses && res.applied_pauses.length > 0) {
      setLayerPauses(res.applied_pauses);
    }
    plateGcodeCacheRef.current[activePlateIdRef.current] = {
      sliceResult: res,
      gcodeText: rawGcode,
    };
    return { res, rawGcode };
  };

  const syncPausesToGcode = async (nextPauses: LayerPauseItem[]) => {
    if (!sliceResult?.job_id) return;
    try {
      const res = await applyLayerPauses({
        jobId: sliceResult.job_id,
        printerId: selectedPrinterId,
        pauses: nextPauses,
      });
      setLayerPauses(res.applied_pauses);
      setGcodeText(res.gcode_text);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error al inyectar pausas en el G-code.',
      );
    }
  };

  const handleAddLayerPause = (layer: number, zMm: number | null, note: string) => {
    const effLayer = Math.max(1, Math.round(layer));
    const next = [
      ...layerPauses.filter((p) => p.layer !== effLayer),
      { layer: effLayer, z_mm: zMm, note, source: 'manual' as const },
    ].sort((a, b) => a.layer - b.layer);
    setLayerPauses(next);
    void syncPausesToGcode(next);
  };

  const handleRemoveLayerPause = (layer: number) => {
    const next = layerPauses.filter((p) => p.layer !== layer);
    setLayerPauses(next);
    void syncPausesToGcode(next);
  };

  const refreshSavedProjects = async () => {
    setIsLoadingProjects(true);
    try {
      const [list, recents] = await Promise.all([
        fetchSavedProjects(),
        fetchRecentProjects(0).catch(() => []),
      ]);
      setSavedProjects(list);
      setRecentProjects(recents);
    } catch {
      // Silencioso si backend aún no tiene proyectos
    } finally {
      setIsLoadingProjects(false);
    }
  };

  const showProjectToast = (msg: string) => {
    setProjectToast(msg);
    window.setTimeout(() => {
      setProjectToast((cur) => (cur === msg ? null : cur));
    }, 3500);
  };

  const captureViewportThumbnail = (): string | null => {
    try {
      const canvas = document.querySelector('canvas');
      return canvas ? canvas.toDataURL('image/png') : null;
    } catch {
      return null;
    }
  };

  const saveCurrentProject = async (opts?: {
    forceNew?: boolean;
    customTitle?: string;
    overrideSlice?: SliceResponse | null;
    overrideAi?: AIAnalyzeModelResponse | null;
  }): Promise<FullProjectSummary | null> => {
    if (!stlFile && !meshId) return null;
    const effSlice = opts?.overrideSlice ?? sliceResult;
    const effAi = opts?.overrideAi ?? aiAnalysisResult;
    const targetProjectId = opts?.forceNew ? null : activeProjectIdRef.current;
    const title =
      (opts?.customTitle || '').trim() ||
      (targetProjectId ? activeProjectTitle?.trim() : '') ||
      effAi?.short_spanish_title?.trim() ||
      activeProjectTitle ||
      (stlFile?.name || 'Proyecto 3D').replace(/\.(stl|3mf)$/i, '');

    try {
      const saved = await saveFullProject({
        project_id: targetProjectId,
        title,
        original_filename: stlFile?.name || 'modelo.stl',
        printer_id: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        mesh_id: meshId,
        job_id: effSlice?.job_id ?? null,
        thumbnail_base64: captureViewportThumbnail(),
        state: {
          printer_id: selectedPrinterId,
          material: lithophaneMode ? 'pla' : material,
          material_variant:
            !lithophaneMode && (material === 'tpu' || material === 'tpe')
              ? materialVariant
              : null,
          nozzle_diameter: nozzleDiameter,
          high_speed_filament: highSpeedFilament,
          lithophane_mode: lithophaneMode,
          extruders_config: extrudersConfig,
          part_extruder_map: partExtruderMap,
          z_color_ranges: zColorRanges,
          transform,
          scene_objects: sceneObjects,
          selected_object_ids: selectedObjectIds,
          plates,
          active_plate_id: activePlateId,
          support_blockers: supportBlockers,
          supports,
          support_type: supportType,
          support_on_build_plate_only: supportOnBuildPlateOnly,
          support_z_distance: supportZDistance,
          support_xy_distance: supportXyDistance,
          adhesion_type: adhesionType,
          brim_width_mm: brimWidthMm,
          instances: (sceneObjects.length > 0
            ? sceneObjects.map((o, idx) => ({
              id: o.object_id,
              name: o.name,
              sourceSubmeshIndex: idx,
              position: [o.offset_x, o.offset_y, o.offset_z],
              rotation: [o.rot_x, o.rot_y, o.rot_z],
              scale: [
                o.scale_x ?? o.scale_percent,
                o.scale_y ?? o.scale_percent,
                o.scale_z ?? o.scale_percent,
              ],
              drop_to_bed: o.drop_to_bed,
              overrides: o.overrides,
              assignedExtruder: o.extruder,
              supportPaintMap: o.support_paint_map,
              supportPaintMode: o.support_paint_mode,
            }))
            : (transform.instances ?? []).map((it, idx) => ({
              id: it.instance_id,
              name: `Pieza #${idx + 1}`,
              position: [it.offset_x, it.offset_y, it.offset_z],
              rotation: [it.rot_x, it.rot_y, it.rot_z],
              scale: [
                it.scale_x ?? it.scale_percent,
                it.scale_y ?? it.scale_percent,
                it.scale_z ?? it.scale_percent,
              ],
              drop_to_bed: it.drop_to_bed,
              overrides: it.overrides,
              supportPaintMap: it.support_paint_map,
              supportPaintMode: it.support_paint_mode,
            }))),
          quality_preset: qualityPreset,
          ai_analysis_result: effAi ?? null,
          layer_pauses: layerPauses,
          mesh_id: meshId,
          job_id: effSlice?.job_id ?? null,
          sliced_profile_snapshot:
            effSlice?.sliced_profile_snapshot ?? slicedProfileSnapshot ?? null,
          slice_metrics: effSlice
            ? {
              estimated_time: effSlice.estimated_time,
              filament_grams: effSlice.filament_grams,
              filament_meters: effSlice.filament_meters,
            }
            : {},
        },
      });
      setActiveProjectId(saved.project_id);
      activeProjectIdRef.current = saved.project_id;
      setActiveProjectTitle(saved.title);
      const recents = await fetchRecentProjects(0).catch(() => []);
      setRecentProjects(recents);
      showProjectToast(
        targetProjectId
          ? `Proyecto actualizado: ${saved.title}`
          : `Proyecto guardado: ${saved.title}`,
      );
      return saved;
    } catch {
      return null;
    }
  };

  const handleLoadFullProject = async (projectId: string) => {
    setErrorMsg(null);
    setProjectLoadState({
      active: true,
      progress: 20,
      subtitle: t.projectLoading.step1,
    });
    try {
      const proj = await fetchFullProject(projectId);
      const st = (proj.state || {}) as Record<string, unknown>;
      if (typeof proj.printer_id === 'string' && proj.printer_id) {
        setSelectedPrinterId(proj.printer_id as PrinterId);
      }
      if (typeof proj.material === 'string') {
        setMaterial(proj.material as MaterialType);
      }
      if (typeof st.material_variant === 'string' && st.material_variant) {
        setMaterialVariant(st.material_variant);
      }
      if (typeof st.nozzle_diameter === 'number') {
        setNozzleDiameter(st.nozzle_diameter as NozzleDiameter);
      }
      if (typeof st.high_speed_filament === 'boolean') {
        setHighSpeedFilament(st.high_speed_filament);
      }
      if (typeof st.lithophane_mode === 'boolean') {
        setLithophaneMode(st.lithophane_mode);
      }
      if (Array.isArray(st.extruders_config) && st.extruders_config.length === 4) {
        setExtrudersConfig(st.extruders_config as ExtruderSlotConfig[]);
      }
      if (st.part_extruder_map && typeof st.part_extruder_map === 'object') {
        setPartExtruderMap(st.part_extruder_map as Record<string, number>);
      }
      if (Array.isArray(st.z_color_ranges)) {
        setZColorRanges(st.z_color_ranges as ZColorRange[]);
      }
      if (Array.isArray(st.layer_pauses)) {
        setLayerPauses(st.layer_pauses as LayerPauseItem[]);
      }
      if (st.ai_analysis_result && typeof st.ai_analysis_result === 'object') {
        setAiAnalysisResult(st.ai_analysis_result as AIAnalyzeModelResponse);
      }
      if (st.sliced_profile_snapshot && typeof st.sliced_profile_snapshot === 'object') {
        setSlicedProfileSnapshot(st.sliced_profile_snapshot as SlicedProfileSnapshot);
      } else {
        setSlicedProfileSnapshot(null);
      }
      const rawTransform =
        st.transform && typeof st.transform === 'object'
          ? (st.transform as ModelTransform)
          : DEFAULT_TRANSFORM;
      const savedSceneObjs = Array.isArray(st.scene_objects)
        ? (st.scene_objects as SceneObjectTransform[])
        : [];
      let nextTransform: ModelTransform = rawTransform;
      if (
        savedSceneObjs.length === 0 &&
        (!rawTransform.instances || rawTransform.instances.length === 0) &&
        Array.isArray(st.instances) &&
        st.instances.length > 0
      ) {
        nextTransform = {
          ...rawTransform,
          instances: (st.instances as Array<Record<string, unknown>>).map((it, idx) => {
            const pos = Array.isArray(it.position) ? (it.position as number[]) : [0, 0, 0];
            const rot = Array.isArray(it.rotation) ? (it.rotation as number[]) : [0, 0, 0];
            const scl = Array.isArray(it.scale) ? (it.scale as number[]) : [100, 100, 100];
            return {
              instance_id: typeof it.id === 'string' && it.id ? it.id : `inst_restored_${idx + 1}`,
              offset_x: Number(pos[0] ?? rawTransform.offsetX ?? 0),
              offset_y: Number(pos[1] ?? rawTransform.offsetY ?? 0),
              offset_z: Number(pos[2] ?? rawTransform.offsetZ ?? 0),
              rot_x: Number(rot[0] ?? rawTransform.rotX ?? 0),
              rot_y: Number(rot[1] ?? rawTransform.rotY ?? 0),
              rot_z: Number(rot[2] ?? rawTransform.rotZ ?? 0),
              scale_percent: Number(scl[0] ?? rawTransform.scalePercent ?? 100),
              scale_x: scl[0] != null ? Number(scl[0]) : null,
              scale_y: scl[1] != null ? Number(scl[1]) : null,
              scale_z: scl[2] != null ? Number(scl[2]) : null,
              drop_to_bed:
                typeof it.drop_to_bed === 'boolean'
                  ? it.drop_to_bed
                  : (rawTransform.dropToBed ?? true),
              overrides: (it.overrides as ModelInstanceTransform['overrides']) ?? undefined,
              support_paint_map:
                (it.supportPaintMap as ModelInstanceTransform['support_paint_map']) ?? undefined,
              support_paint_mode: (it.supportPaintMode as ModelInstanceTransform['support_paint_mode']) ?? undefined,
            };
          }),
        };
      }
      setTransform(nextTransform);
      if (typeof st.supports === 'boolean') setSupports(st.supports);
      if (typeof st.support_type === 'string') setSupportType(st.support_type as SupportType);
      if (typeof st.support_on_build_plate_only === 'boolean') {
        setSupportOnBuildPlateOnly(st.support_on_build_plate_only);
      }
      if (typeof st.support_z_distance === 'number') setSupportZDistance(st.support_z_distance);
      if (typeof st.support_xy_distance === 'number') setSupportXyDistance(st.support_xy_distance);
      if (typeof st.adhesion_type === 'string') setAdhesionType(st.adhesion_type as AdhesionType);
      if (typeof st.brim_width_mm === 'number') setBrimWidthMm(st.brim_width_mm);
      if (Array.isArray(st.support_blockers)) {
        setSupportBlockers(st.support_blockers as SupportBlockerItem[]);
      }
      const savedPlates =
        Array.isArray(st.plates) && st.plates.length > 0 ? (st.plates as PlateItem[]) : platesRef.current;
      if (Array.isArray(st.plates) && st.plates.length > 0) {
        platesRef.current = savedPlates;
        setPlates(savedPlates);
      }
      const savedActivePlateId =
        typeof st.active_plate_id === 'string' && st.active_plate_id
          ? st.active_plate_id
          : activePlateIdRef.current;
      if (typeof st.active_plate_id === 'string' && st.active_plate_id) {
        activePlateIdRef.current = savedActivePlateId;
        setActivePlateId(savedActivePlateId);
      }
      setActiveProjectId(proj.project_id);
      activeProjectIdRef.current = proj.project_id;
      setActiveProjectTitle(proj.title);
      if (proj.gcode_text) {
        setGcodeText(proj.gcode_text);
      }

      if (proj.model_url) {
        setProjectLoadState({
          active: true,
          progress: 55,
          subtitle: t.projectLoading.step2,
        });
        const resp = await fetch(getProjectModelFileUrl(proj.project_id));
        if (resp.ok) {
          const blob = await resp.blob();
          const loadedFile = new File([blob], proj.original_filename || 'modelo.stl', {
            type: 'application/octet-stream',
          });
          setStlFile(loadedFile);
          const restoredMeshId =
            typeof st.mesh_id === 'string' && st.mesh_id ? st.mesh_id : null;
          let activeMid = restoredMeshId;
          if (restoredMeshId) {
            setMeshId(restoredMeshId);
            await runAnalysis(
              (proj.printer_id as PrinterId) || selectedPrinterId,
              nextTransform,
              {
                cachedMeshId: restoredMeshId,
                file: loadedFile,
                preserveUserSettings: true,
                sceneObjectsOverride: savedSceneObjs,
                platesOverride: savedPlates,
                activePlateIdOverride: savedActivePlateId,
              },
            );
          } else {
            await runAnalysis(
              (proj.printer_id as PrinterId) || selectedPrinterId,
              nextTransform,
              {
                file: loadedFile,
                preserveUserSettings: true,
                sceneObjectsOverride: savedSceneObjs,
                platesOverride: savedPlates,
                activePlateIdOverride: savedActivePlateId,
              },
            );
          }
          if (proj.gcode_text) {
            setGcodeText(proj.gcode_text);
          }

          setProjectLoadState({
            active: true,
            progress: 85,
            subtitle: t.projectLoading.step3,
          });
          if (savedSceneObjs.length > 0) {
            try {
              let splitRes;
              try {
                splitRes = await splitMeshObjects({
                  printerId: (proj.printer_id as PrinterId) || selectedPrinterId,
                  meshId: activeMid || undefined,
                  file: activeMid ? undefined : loadedFile,
                });
              } catch {
                splitRes = await splitMeshObjects({
                  printerId: (proj.printer_id as PrinterId) || selectedPrinterId,
                  file: loadedFile,
                });
              }
              const freshById = new Map(splitRes.scene_objects.map((f) => [f.object_id, f]));
              const freshByBaseName = new Map(
                splitRes.scene_objects.map((f) => [
                  f.name.replace(/\s*\(Copia\s*\d+\)$/i, '').trim(),
                  f,
                ]),
              );
              const restoredObjs: SceneObjectTransform[] = savedSceneObjs.map((saved) => {
                const baseId = saved.object_id.includes('__clone_')
                  ? saved.object_id.split('__clone_')[0]
                  : saved.object_id;
                const cleanName = saved.name.replace(/\s*\(Copia\s*\d+\)$/i, '').trim();
                const freshMatch =
                  freshById.get(saved.object_id) ??
                  freshById.get(baseId) ??
                  freshByBaseName.get(cleanName) ??
                  splitRes.scene_objects[0];
                return {
                  ...saved,
                  mesh_url: freshMatch?.mesh_url ?? saved.mesh_url,
                };
              });
              setSceneObjects(restoredObjs);
              setMeshId(splitRes.mesh_id);
              const validIds = new Set(restoredObjs.map((o) => o.object_id));
              const savedSel = Array.isArray(st.selected_object_ids)
                ? (st.selected_object_ids as string[]).filter((id) => validIds.has(id))
                : [];
              setSelectedObjectIds(
                savedSel.length > 0
                  ? savedSel
                  : restoredObjs.length > 0
                    ? [restoredObjs[0].object_id]
                    : [],
              );
            } catch {
              setSceneObjects(savedSceneObjs);
            }
          } else {
            setSceneObjects([]);
            setSelectedObjectIds([]);
          }
        }
      }
      setProjectLoadState({
        active: true,
        progress: 100,
        subtitle: t.projectLoading.step4,
      });
      showProjectToast(`Proyecto abierto: ${proj.title}`);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error al abrir el proyecto guardado.',
      );
    } finally {
      setProjectLoadState((prev) => ({ ...prev, active: false }));
    }
  };

  const handleOpenProjectNewWindow = (projectId: string) => {
    const pyApi = (
      window as unknown as {
        pywebview?: { api?: { open_new_window?: (pid?: string | null) => void } };
      }
    ).pywebview?.api;
    if (pyApi?.open_new_window) {
      pyApi.open_new_window(projectId);
    } else {
      const wsid = Math.random().toString(36).slice(2, 10);
      window.open(
        `/?window_session_id=${wsid}&project_id=${encodeURIComponent(projectId)}`,
        '_blank',
      );
    }
  };

  const handleDeleteFullProject = async (projectId: string) => {
    try {
      await deleteFullProject(projectId);
      setRecentProjects((prev) => prev.filter((p) => p.project_id !== projectId));
      if (activeProjectId === projectId) {
        setActiveProjectId(null);
        setActiveProjectTitle(null);
      }
    } catch {
      // silencioso
    }
  };

  useEffect(() => {
    (window as unknown as { __nikkHasModel?: boolean }).__nikkHasModel = Boolean(
      stlFile || meshId,
    );
    const fullTitle = activeProjectTitle
      ? `Nikk Slicer — ${activeProjectTitle}`
      : 'Nikk Slicer';
    document.title = fullTitle;
    const pyApi = (
      window as unknown as {
        pywebview?: { api?: { set_window_title?: (t: string) => void } };
      }
    ).pywebview?.api;
    pyApi?.set_window_title?.(fullTitle);
  }, [stlFile, meshId, activeProjectTitle]);

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return;
    const ch = new BroadcastChannel('nikk_slicer_windows');
    const shortTitle =
      activeProjectTitle ||
      (stlFile?.name ? stlFile.name.replace(/\.(stl|3mf)$/i, '') : 'Sin proyecto');

    const announce = () => {
      const payload = {
        type: 'announce',
        windowId: windowSessionId,
        title: shortTitle,
        color: windowAccent.hex,
        updatedAt: Date.now(),
      };
      setOpenWindows((prev) => ({
        ...prev,
        [windowSessionId]: {
          windowId: windowSessionId,
          title: shortTitle,
          color: windowAccent.hex,
          updatedAt: Date.now(),
        },
      }));
      ch.postMessage(payload);
    };

    ch.onmessage = (ev) => {
      const data = ev.data as {
        type?: string;
        windowId?: string;
        targetWindowId?: string;
        title?: string;
        color?: string;
        updatedAt?: number;
      };
      if (!data?.type) return;
      if (data.type === 'announce' && data.windowId) {
        setOpenWindows((prev) => ({
          ...prev,
          [data.windowId!]: {
            windowId: data.windowId!,
            title: data.title || 'Proyecto 3D',
            color: data.color || '#22d3ee',
            updatedAt: Date.now(),
          },
        }));
      } else if (data.type === 'ping') {
        announce();
      } else if (data.type === 'bye' && data.windowId) {
        setOpenWindows((prev) => {
          const next = { ...prev };
          delete next[data.windowId!];
          return next;
        });
      } else if (data.type === 'focus' && data.targetWindowId === windowSessionId) {
        window.focus();
      }
    };

    announce();
    ch.postMessage({ type: 'ping' });
    const interval = window.setInterval(() => {
      announce();
      const now = Date.now();
      setOpenWindows((prev) => {
        const next: typeof prev = {};
        for (const [k, v] of Object.entries(prev)) {
          if (k === windowSessionId || now - v.updatedAt < 8000) {
            next[k] = v;
          }
        }
        return next;
      });
    }, 2500);

    const onUnload = () => {
      ch.postMessage({ type: 'bye', windowId: windowSessionId });
    };
    window.addEventListener('beforeunload', onUnload);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener('beforeunload', onUnload);
      ch.postMessage({ type: 'bye', windowId: windowSessionId });
      ch.close();
    };
  }, [windowSessionId, windowAccent.hex, activeProjectTitle, stlFile?.name]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const pid = params.get('project_id');
    if (pid) {
      suppressRestorePromptRef.current = true;
      void handleLoadFullProject(pid);
    }
    void fetchRecentProjects(0)
      .then((list) => setRecentProjects(list))
      .catch(() => { });
    void fetchSystemEnvironment()
      .then((env) => {
        if (!env.has_primary_slicer) {
          setSystemSetupOpen(true);
        }
      })
      .catch(() => { });
  }, []);

  useEffect(() => {
    const onOpenProjects = () => {
      setExternalProjectsOpen(true);
    };
    const onSaveProject = () => {
      void saveCurrentProject();
    };
    const onSaveProjectAs = () => {
      const suggested =
        activeProjectTitle ||
        aiAnalysisResult?.short_spanish_title ||
        (stlFile?.name || 'Proyecto 3D').replace(/\.(stl|3mf)$/i, '');
      const custom = window.prompt('Guardar proyecto como:', suggested);
      if (custom && custom.trim()) {
        void saveCurrentProject({ forceNew: true, customTitle: custom.trim() });
      }
    };
    const onCloseProject = () => {
      analyzeSeqRef.current += 1;
      setStlFile(null);
      setMeshId(null);
      setAnalysis(null);
      setIsAnalyzing(false);
      setActiveProjectId(null);
      setActiveProjectTitle(null);
      setSceneObjects([]);
      setSelectedObjectIds([]);
      setTransform(DEFAULT_TRANSFORM);
      setIsSlicing(false);
      setSliceResult(null);
      setSlicedProfileSnapshot(null);
      setProfileDrawerOpen(false);
      setGcodeText(null);
      setInitialSliceSnapshot(null);
      setSupportBlockers([]);
      setLayerPauses([]);
      setZColorRanges([]);
      setPartExtruderMap({});
      setAutoOrientMsg(null);
      setIsAutoOrienting(false);
      setIsAutoArranging(false);
      setIsCuttingMesh(false);
      setIsSplittingObjects(false);
      setOrientationsData(null);
      setSelectedOrientationId(null);
      setIsOptimizingAI(false);
      setAiReasoning(null);
      setAiProvider(null);
      setIsOptimizingSupportAI(false);
      setAiSupportStatus(null);
      setIsAnalyzingAI(false);
      setAiAnalysisResult(null);
      setAiQualityOverrides([]);
      setIsOptimizingSliceAI(false);
      setAiOptimizeComparison(null);
      setLayerHeightOverride(null);
      setOuterWallSpeedOverride(null);
      setFlowRatioOverride(null);
      setInfillDensityOverride(null);
      setFuzzySkin(false);
      setFuzzySkinThickness(0.25);
      setFuzzySkinPointDistance(0.4);
      setAiStrategyLabel(null);
      setSupports(false);
      setSupportType('tree(auto)');
      setSupportStyle('default');
      setSupportOnBuildPlateOnly(true);
      setAdhesionType(lithophaneMode ? 'brim' : 'none');
      setAdhesionLabel(null);
      setPrimeTowerEnabled(false);
      setPrimeTowerReason(null);
      setPrimeTowerBrimOverride(null);
      setErrorMsg(null);
      setSendPrintMsg(null);
      setUploadActionMode(null);
      setProjectToast(null);
      setExternalProjectsOpen(false);
      setQuoteCalculatorOpen(false);
      setPendingRestoreSession(null);
      setActiveTab('wizard');
      resetSessionHistory();
      void clearLastSession().catch(() => { });
    };
    const onOpenSpecific = (ev: Event) => {
      const detail = (ev as CustomEvent<{ projectId?: string }>).detail;
      if (detail?.projectId) {
        void handleLoadFullProject(detail.projectId);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (!(ev.metaKey || ev.ctrlKey)) return;
      const k = ev.key.toLowerCase();
      if (k === 's') {
        ev.preventDefault();
        if (ev.shiftKey) {
          onSaveProjectAs();
        } else {
          onSaveProject();
        }
      } else if (k === 'o') {
        ev.preventDefault();
        onOpenProjects();
      } else if (k === 'i') {
        ev.preventDefault();
        triggerImportModelsPicker();
      } else if (
        k === 'w' &&
        Boolean((window as unknown as { pywebview?: unknown }).pywebview)
      ) {
        ev.preventDefault();
        onCloseProject();
      }
    };

    const onMenuImportModels = () => {
      triggerImportModelsPicker();
    };

    window.addEventListener('nikk:menu-open-projects', onOpenProjects);
    window.addEventListener('nikk:menu-import-models', onMenuImportModels);
    window.addEventListener('nikk:menu-save-project', onSaveProject);
    window.addEventListener('nikk:menu-save-project-as', onSaveProjectAs);
    window.addEventListener('nikk:menu-close-project', onCloseProject);
    window.addEventListener('nikk:open-project', onOpenSpecific);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('nikk:menu-open-projects', onOpenProjects);
      window.removeEventListener('nikk:menu-import-models', onMenuImportModels);
      window.removeEventListener('nikk:menu-save-project', onSaveProject);
      window.removeEventListener('nikk:menu-save-project-as', onSaveProjectAs);
      window.removeEventListener('nikk:menu-close-project', onCloseProject);
      window.removeEventListener('nikk:open-project', onOpenSpecific);
      window.removeEventListener('keydown', onKeyDown);
    };
  });

  const handleSelectDynamicProfile = (
    id:
      | QualityPreset
      | 'detalle_fino'
      | 'detalle_optimo'
      | 'piel_difusa'
      | 'rapido_funcional'
      | 'litofania_hd'
      | 'litofania_ultra'
      | 'litofania_vertical',
    speedHintMmS?: number,
    layerHeightHintMm?: number,
  ) => {
    const effLh = typeof layerHeightHintMm === 'number' ? layerHeightHintMm : null;
    if (
      id === 'estandar' ||
      id === 'mecanico_resistente' ||
      id === 'alta_velocidad' ||
      id === 'rapidez_extrema'
    ) {
      setSpecializedProfileId('none');
      setQualityPreset(id);
      setLayerHeightOverride(effLh);
      setOuterWallSpeedOverride(speedHintMmS ?? null);
      setInfillDensityOverride(id === 'mecanico_resistente' ? 25 : null);
      setFuzzySkin(false);
      setAiStrategyLabel(
        effLh !== null ? `${id === 'mecanico_resistente' ? 'Mecánico / Estructural' : 'Estándar'} (${effLh.toFixed(2)} mm)` : null,
      );
      return;
    }

    setQualityPreset('estandar');
    setSpecializedProfileId(id);
    if (id === 'detalle_fino') {
      setLayerHeightOverride(effLh ?? 0.12);
      setOuterWallSpeedOverride(speedHintMmS ?? 55);
      setInfillDensityOverride(15);
      setFuzzySkin(false);
      setAiStrategyLabel(`Detalle Fino (${(effLh ?? 0.12).toFixed(2)} mm)`);
    } else if (id === 'detalle_optimo') {
      setLayerHeightOverride(effLh ?? 0.16);
      setOuterWallSpeedOverride(speedHintMmS ?? null);
      setInfillDensityOverride(15);
      setFuzzySkin(false);
      setAiStrategyLabel(`Detalle Óptimo (${(effLh ?? 0.16).toFixed(2)} mm)`);
    } else if (id === 'rapido_funcional') {
      setLayerHeightOverride(effLh ?? 0.24);
      setOuterWallSpeedOverride(speedHintMmS ?? null);
      setInfillDensityOverride(12);
      setFuzzySkin(false);
      setAiStrategyLabel(`Rápido Funcional (${(effLh ?? 0.24).toFixed(2)} mm)`);
    } else if (id === 'piel_difusa') {
      setLayerHeightOverride(effLh ?? 0.2);
      setOuterWallSpeedOverride(speedHintMmS ?? null);
      setInfillDensityOverride(12);
      setFuzzySkin(true);
      setFuzzySkinPointDistance(0.15);
      setFuzzySkinThickness(0.4);
      setAiStrategyLabel(`Piel Difusa / Textura (${(effLh ?? 0.2).toFixed(2)} mm)`);
    } else if (id === 'litofania_ultra') {
      setLayerHeightOverride(effLh ?? 0.08);
      setOuterWallSpeedOverride(speedHintMmS ?? 45);
      setInfillDensityOverride(100);
      setFuzzySkin(false);
      setSupports(false);
      setAiStrategyLabel(`Litofanía Ultra HD (${(effLh ?? 0.08).toFixed(2)} mm)`);
    } else if (id === 'litofania_hd') {
      setLayerHeightOverride(effLh ?? 0.12);
      setOuterWallSpeedOverride(speedHintMmS ?? 50);
      setInfillDensityOverride(100);
      setFuzzySkin(false);
      setSupports(false);
      setAiStrategyLabel(`Litofanía HD (${(effLh ?? 0.12).toFixed(2)} mm)`);
    } else if (id === 'litofania_vertical') {
      setLayerHeightOverride(effLh ?? 0.12);
      setOuterWallSpeedOverride(speedHintMmS ?? 48);
      setInfillDensityOverride(100);
      setFuzzySkin(false);
      setSupports(false);
      setAdhesionType('brim');
      setBrimWidthMm(10);
      setAiStrategyLabel(`Litofanía Vertical Estable (${(effLh ?? 0.12).toFixed(2)} mm)`);
    }
  };

  const buildCurrentAiProfileContext = (effSlice?: SliceResponse | null) => {
    const snap = effSlice?.sliced_profile_snapshot ?? slicedProfileSnapshot;
    const activePlate = plates.find((p) => p.id === activePlateId);
    const activePrinter = printersConfig?.printers?.[selectedPrinterId];
    return {
      printer_id: selectedPrinterId,
      printer_name: activePrinter?.name ?? selectedPrinterId,
      active_plate_id: activePlateId,
      active_plate_name: activePlate?.name ?? 'Placa 01',
      nozzle_diameter: nozzleDiameter,
      material: lithophaneMode ? 'pla' : material,
      is_multicolor: Boolean(analysis?.is_multicolor),
      layer_height: layerHeightOverride ?? Number(snap?.quality?.layer_height ?? 0.2),
      outer_wall_speed: outerWallSpeedOverride ?? Number(snap?.speed?.outer_wall_speed ?? 80),
      enable_support: Boolean(supports),
      support_type: supportType,
      support_style: supportStyle,
      support_top_z_distance: supportZDistance,
      support_object_xy_distance: supportXyDistance,
      support_interface_top_layers: Number(snap?.support?.support_interface_top_layers ?? 3),
      bridge_speed: Number(snap?.speed?.bridge_speed ?? 25),
      fan_speed: Number(snap?.filaments?.[0]?.fan_max_speed ?? 85),
      infill_density: infillDensityOverride ?? parseSnapshotInfillPct(snap) ?? 15,
      bed_adhesion: adhesionType,
      brim_width_mm: brimWidthMm,
    };
  };

  const handleAnalyzeModelAI = async (
    overrideSlice?: SliceResponse | null,
    priorityOverride?: AIPriorityMode,
    userNotesOverride = '',
  ): Promise<AIAnalyzeModelResponse | null> => {
    const effSlice = overrideSlice ?? sliceResult;
    const effPriority = priorityOverride ?? aiPriority;
    if (priorityOverride) {
      setAiPriority(priorityOverride);
    }
    // Primera instrucción síncrona para respuesta visual instantánea (0 ms)
    setIsAnalyzingAI(true);
    if ((!meshId && !stlFile) || !effSlice || !analysis) {
      setIsAnalyzingAI(false);
      return null;
    }
    setErrorMsg(null);
    setSendPrintMsg(null);
    try {
      const res = await requestAIAnalyzeModel({
        printer_id: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        filename: stlFile?.name || 'modelo.stl',
        nozzle_diameter: nozzleDiameter,
        high_speed_filament: highSpeedFilament,
        lithophane_mode: lithophaneMode,
        priority: effPriority,
        user_notes: userNotesOverride,
        mesh_id: meshId,
        scale_percent: transform.scalePercent,
        rot_x: transform.rotX,
        rot_y: transform.rotY,
        rot_z: transform.rotZ,
        dimensions_mm: analysis.dimensions_mm,
        volume_cm3:
          (analysis.dimensions_mm.x * analysis.dimensions_mm.y * analysis.dimensions_mm.z) / 1000,
        base_contact_area_mm2: analysis.base_contact_area_mm2,
        overhang_ratio: analysis.overhang_ratio,
        parts_count: analysis.multimaterial_parts?.length ?? 1,
        is_multicolor: Boolean(analysis.is_multicolor),
        detected_extruder_count: analysis.detected_extruder_count ?? 1,
        has_supports: Boolean(supports),
        layer_height: layerHeightOverride ?? undefined,
        color_list: extrudersConfig.map((e) => e.color_hex),
        hero_face_detected:
          effPriority === 'character_faces' ||
          Boolean(analysis.is_multicolor) ||
          /robot|char|fig|head|bust|mini|toy|personaje|figura|sheep|oveja/i.test(
            stlFile?.name || '',
          ),
        current_profile: buildCurrentAiProfileContext(effSlice),
        current_slice_metrics: {
          estimated_time: effSlice.estimated_time,
          estimated_time_seconds: effSlice.estimated_time_seconds,
          filament_grams: effSlice.filament_grams,
          support_weight_g: effSlice.support_weight_g ?? 0,
          support_percentage: effSlice.support_percentage ?? 0,
          active_slots_count: effSlice.filament_by_slot?.filter((s) => s.grams > 0).length ?? 1,
        },
      });
      setAiAnalysisResult(res);
      if (res.short_spanish_title && !activeProjectTitle) {
        setActiveProjectTitle(res.short_spanish_title);
      }
      if (res.model_category === 'lithophane_flat') {
        if (material !== 'pla') setMaterial('pla');
        if (!lithophaneMode) handleToggleLithophaneMode(true);
      }
      return res;
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Error analizando el modelo con IA.');
      return null;
    } finally {
      setIsAnalyzingAI(false);
    }
  };

  const parseSnapshotInfillPct = (snap?: SlicedProfileSnapshot | null): number | null => {
    const raw = snap?.strength?.sparse_infill_density;
    if (raw === undefined || raw === null) return null;
    const num = Number.parseFloat(String(raw).replace('%', '').trim());
    if (!Number.isFinite(num)) return null;
    return Math.max(0, Math.min(100, Math.round(num)));
  };

  const syncDynamicCardFromAI = (
    presetId: string,
    opt: { fuzzy_skin?: boolean; infill_density?: number | null },
  ) => {
    if (opt.fuzzy_skin || /fuzzy|piel_difusa/i.test(presetId)) {
      setSpecializedProfileId('piel_difusa');
      setQualityPreset('estandar');
    } else if (presetId === 'litho_vertical') {
      setSpecializedProfileId('litofania_vertical');
      setQualityPreset('estandar');
    } else if (presetId === 'litho_ultra') {
      setSpecializedProfileId('litofania_ultra');
      setQualityPreset('estandar');
    } else if (presetId === 'litho_hd' || lithophaneMode) {
      setSpecializedProfileId('litofania_hd');
      setQualityPreset('estandar');
    } else if (
      /structural|mecanico|resistente/i.test(presetId) ||
      (typeof opt.infill_density === 'number' && opt.infill_density >= 25 && opt.infill_density < 100)
    ) {
      setSpecializedProfileId('none');
      setQualityPreset('mecanico_resistente');
    } else {
      setSpecializedProfileId('none');
      setQualityPreset('estandar');
    }
  };

  const handlePreviewAiOption = async (
    presetId: string,
    userNotes = '',
    targetLayerHeight?: number,
    optionId?: string,
    qualityOverrides: string[] = [],
  ) => {
    if ((!meshId && !stlFile) || !sliceResult || !analysis) return;
    setIsOptimizingSliceAI(true);
    setErrorMsg(null);
    setSendPrintMsg(null);

    if (!beforeAiSnapshot) {
      setBeforeAiSnapshot({
        transform: { ...transform, instances: transform.instances ? transform.instances.map((i) => ({ ...i })) : undefined },
        sceneObjects: sceneObjects.map((o) => ({ ...o })),
        supports,
        supportType,
        supportStyle,
        supportOnBuildPlateOnly,
        supportZDistance,
        supportXyDistance,
        adhesionType,
        brimWidthMm,
        nozzleTemp,
        bedTemp,
        layerHeightOverride,
        outerWallSpeedOverride,
        flowRatioOverride,
        infillDensityOverride,
        fuzzySkin,
        fuzzySkinThickness,
        fuzzySkinPointDistance,
        aiStrategyLabel,
        qualityPreset,
        specializedProfileId,
        aiQualityOverrides: [...aiQualityOverrides],
        slicedProfileSnapshot: sliceResult?.sliced_profile_snapshot ?? slicedProfileSnapshot ?? null,
      });
    }

    try {
      const opt: AIOptimizeSliceResponse = await requestAIOptimizeSlice({
        printer_id: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        filename: stlFile?.name || 'modelo.stl',
        nozzle_diameter: nozzleDiameter,
        high_speed_filament: highSpeedFilament,
        lithophane_mode: lithophaneMode,
        priority: aiPriority,
        preset_id: presetId,
        ...(typeof targetLayerHeight === 'number' ? { target_layer_height: targetLayerHeight } : {}),
        user_notes: userNotes,
        mesh_id: meshId,
        scale_percent: transform.scalePercent,
        rot_x: transform.rotX,
        rot_y: transform.rotY,
        rot_z: transform.rotZ,
        dimensions_mm: analysis.dimensions_mm,
        overhang_ratio: analysis.overhang_ratio,
        base_contact_area_mm2: analysis.base_contact_area_mm2,
        parts_count: analysis.multimaterial_parts?.length ?? 1,
        is_multicolor: Boolean(analysis.is_multicolor),
        filament_changes: sliceResult.filament_by_slot?.filter((s) => s.grams > 0).length ?? 0,
        current_profile: buildCurrentAiProfileContext(sliceResult),
        manual_overrides: manualOverrides,
        current_support_config: {
          enabled: supports,
          support_type: supportType,
          support_style: supportStyle,
          placement: supportOnBuildPlateOnly ? 'buildplate' : 'everywhere',
          support_top_z_distance: supportZDistance,
          support_object_xy_distance: supportXyDistance,
        },
        current_slice_metrics: {
          estimated_time: sliceResult.estimated_time,
          estimated_time_seconds: sliceResult.estimated_time_seconds,
          filament_grams: sliceResult.filament_grams,
          support_weight_g: sliceResult.support_weight_g ?? 0,
          active_slots_count: sliceResult.filament_by_slot?.filter((s) => s.grams > 0).length ?? 1,
        },
      });

      const effSup = lithophaneMode ? false : opt.supports_required;
      const effAdh: AdhesionType = lithophaneMode ? 'brim' : opt.adhesion_type;
      const effStyle = opt.support_style || 'organic';

      // Cambiar automáticamente el visor 3D a Vista STL / 3MF para previsualizar postura y soportes
      setForceViewModeSignal({ mode: 'stl', seq: Date.now() });

      if (opt.apply_rotation) {
        const effPlateId = activePlateIdRef.current || 'plate_1';
        const nextTransform: ModelTransform = {
          ...transform,
          rotX: opt.rot_x,
          rotY: opt.rot_y,
          rotZ: opt.rot_z,
          offsetZ: 0,
          dropToBed: true,
          ...(transform.instances && transform.instances.length > 0
            ? {
                instances: transform.instances.map((inst) =>
                  (inst.plate_id || 'plate_1') === effPlateId
                    ? {
                        ...inst,
                        rot_x: opt.rot_x,
                        rot_y: opt.rot_y,
                        rot_z: opt.rot_z,
                        offset_z: 0,
                        drop_to_bed: true,
                      }
                    : inst,
                ),
              }
            : {}),
        };
        setTransform(nextTransform);
        if (sceneObjects.length > 0) {
          setSceneObjects((prev) =>
            prev.map((obj) =>
              (obj.plate_id || 'plate_1') === effPlateId
                ? {
                    ...obj,
                    rot_x: opt.rot_x,
                    rot_y: opt.rot_y,
                    rot_z: opt.rot_z,
                    offset_z: 0,
                    drop_to_bed: true,
                  }
                : obj,
            ),
          );
        }
      }

      setSupports(effSup);
      setSupportType(opt.support_type);
      setSupportStyle(effStyle);
      setSupportOnBuildPlateOnly(opt.support_on_build_plate_only);
      setSupportZDistance(opt.support_z_distance);
      setSupportXyDistance(opt.support_xy_distance);
      setAdhesionType(effAdh);
      setBrimWidthMm(opt.brim_width_mm);
      if (opt.nozzle_temp) {
        const clampedTemp =
          spoolMaxTemp >= spoolMinTemp && spoolMinTemp > 0
            ? Math.max(spoolMinTemp, Math.min(spoolMaxTemp, opt.nozzle_temp))
            : opt.nozzle_temp;
        setNozzleTemp(clampedTemp);
      }
      setLayerHeightOverride(opt.layer_height);
      setOuterWallSpeedOverride(opt.outer_wall_speed ?? null);
      setFlowRatioOverride(opt.flow_ratio ?? null);
      setInfillDensityOverride(opt.infill_density ?? null);
      setFuzzySkin(opt.fuzzy_skin);
      setFuzzySkinThickness(opt.fuzzy_skin_thickness);
      setFuzzySkinPointDistance(opt.fuzzy_skin_point_distance);
      setAiStrategyLabel(opt.strategy_label);
      setAiQualityOverrides(qualityOverrides);
      const matchedCtx = optionId
        ? aiAnalysisResult?.contextual_options?.find((c) => c.id === optionId)
        : undefined;
      if (matchedCtx) {
        const extraOv: Record<string, unknown> = {};
        if (typeof matchedCtx.wall_loops === 'number') extraOv.wall_loops = matchedCtx.wall_loops;
        if (typeof matchedCtx.bottom_shell_layers === 'number') {
          extraOv.bottom_shell_layers = matchedCtx.bottom_shell_layers;
        }
        if (typeof matchedCtx.inner_wall_speed === 'number') {
          extraOv.inner_wall_speed = matchedCtx.inner_wall_speed;
        }
        if (typeof matchedCtx.sparse_infill_speed === 'number') {
          extraOv.sparse_infill_speed = matchedCtx.sparse_infill_speed;
        }
        if (typeof matchedCtx.default_acceleration === 'number') {
          extraOv.default_acceleration = matchedCtx.default_acceleration;
        }
        if (Object.keys(extraOv).length > 0) {
          setRecipeOverrides((prev) => ({ ...prev, ...extraOv }));
        }
        if (typeof matchedCtx.bed_temp === 'number') {
          setBedTemp(matchedCtx.bed_temp);
        }
        if (matchedCtx.brim_type === 'outer_only' && typeof matchedCtx.brim_width_mm === 'number') {
          setAdhesionType('brim');
          setBrimWidthMm(matchedCtx.brim_width_mm);
        }
      }
      syncDynamicCardFromAI(presetId, opt);

      // Actualizar vista previa 3D de soportes
      const isNormSup = String(opt.support_type || '').startsWith('normal');
      setSupportsPreviewMode(isNormSup ? 'normal' : 'tree');
      setSupportsPreviewStyle(effStyle);

      // Sincronizar las 7 pestañas del inspector Perfil en tiempo real antes de relaminar
      const baseSnap = sliceResult?.sliced_profile_snapshot ?? slicedProfileSnapshot;
      if (baseSnap) {
        const updatedSnap: SlicedProfileSnapshot = {
          ...baseSnap,
          quality: {
            ...baseSnap.quality,
            layer_height: opt.layer_height,
          },
          strength: {
            ...baseSnap.strength,
            ...(typeof opt.infill_density === 'number'
              ? { sparse_infill_density: `${opt.infill_density}%` }
              : {}),
          },
          speed: {
            ...baseSnap.speed,
            ...(typeof opt.outer_wall_speed === 'number'
              ? { outer_wall_speed: opt.outer_wall_speed }
              : {}),
            ...(typeof opt.bridge_speed === 'number'
              ? { bridge_speed: opt.bridge_speed }
              : {}),
          },
          support: {
            ...baseSnap.support,
            enable_support: effSup,
            support_type: opt.support_type,
            support_style: effStyle,
            support_threshold_angle: opt.support_threshold_angle ?? 42,
            support_top_z_distance: opt.support_z_distance,
            support_bottom_z_distance: opt.support_bottom_z_distance ?? opt.support_z_distance,
            support_object_xy_distance: opt.support_xy_distance,
            support_interface_top_layers: opt.support_interface_top_layers ?? 3,
            support_interface_bottom_layers: opt.support_interface_bottom_layers ?? 2,
            support_interface_spacing: opt.support_interface_spacing ?? 0.15,
            support_interface_pattern: opt.support_interface_pattern ?? 'rectilinear',
          },
          filaments:
            typeof opt.fan_speed === 'number'
              ? (baseSnap.filaments || []).map((f) => ({
                  ...f,
                  fan_max_speed: opt.fan_speed as number,
                  overhang_fan_speed: opt.fan_speed as number,
                }))
              : baseSnap.filaments,
          others: {
            ...baseSnap.others,
            brim_width: opt.brim_width_mm,
          },
        };
        setSlicedProfileSnapshot(updatedSnap);
      }

      aiSupportProfileOverridesRef.current = {
        support_threshold_angle: opt.support_threshold_angle ?? 42,
        support_top_z_distance: opt.support_z_distance,
        support_bottom_z_distance: opt.support_bottom_z_distance ?? opt.support_z_distance,
        support_object_xy_distance: opt.support_xy_distance,
        support_interface_top_layers: opt.support_interface_top_layers ?? 3,
        support_interface_bottom_layers: opt.support_interface_bottom_layers ?? 2,
        support_interface_spacing: opt.support_interface_spacing ?? 0.15,
        support_interface_pattern: opt.support_interface_pattern ?? 'rectilinear',
        ...(typeof opt.bridge_speed === 'number' ? { bridge_speed: opt.bridge_speed } : {}),
      };
      setAiPreviewSelectedId(optionId ?? presetId);
      setAiPreviewChanges(opt.changed_params ?? []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Error previsualizando recomendación IA.');
    } finally {
      setIsOptimizingSliceAI(false);
    }
  };

  const lastAiContextKeyRef = useRef<string>('');

  useEffect(() => {
    const nextKey = `${selectedPrinterId}|${lithophaneMode ? 'pla' : material}|${nozzleDiameter}|${highSpeedFilament}`;
    if (lastAiContextKeyRef.current === nextKey) return;
    lastAiContextKeyRef.current = nextKey;
    if (!aiAnalysisResult || !sliceResult || !analysis) return;
    setAiPreviewSelectedId(null);
    setAiPreviewChanges([]);
    void handleAnalyzeModelAI(sliceResult, aiPriority, '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedPrinterId, material, nozzleDiameter, highSpeedFilament, lithophaneMode]);

  const handleRestoreBeforeAiPreview = () => {
    if (!beforeAiSnapshot) return;
    setTransform(beforeAiSnapshot.transform);
    setSceneObjects(beforeAiSnapshot.sceneObjects);
    setSupports(beforeAiSnapshot.supports);
    setSupportType(beforeAiSnapshot.supportType);
    setSupportStyle(beforeAiSnapshot.supportStyle);
    setSupportOnBuildPlateOnly(beforeAiSnapshot.supportOnBuildPlateOnly);
    setSupportZDistance(beforeAiSnapshot.supportZDistance);
    setSupportXyDistance(beforeAiSnapshot.supportXyDistance);
    setAdhesionType(beforeAiSnapshot.adhesionType);
    setBrimWidthMm(beforeAiSnapshot.brimWidthMm);
    setNozzleTemp(beforeAiSnapshot.nozzleTemp);
    setBedTemp(beforeAiSnapshot.bedTemp);
    setLayerHeightOverride(beforeAiSnapshot.layerHeightOverride);
    setOuterWallSpeedOverride(beforeAiSnapshot.outerWallSpeedOverride);
    setFlowRatioOverride(beforeAiSnapshot.flowRatioOverride);
    setInfillDensityOverride(beforeAiSnapshot.infillDensityOverride);
    setFuzzySkin(beforeAiSnapshot.fuzzySkin);
    setFuzzySkinThickness(beforeAiSnapshot.fuzzySkinThickness);
    setFuzzySkinPointDistance(beforeAiSnapshot.fuzzySkinPointDistance);
    setAiStrategyLabel(beforeAiSnapshot.aiStrategyLabel);
    setQualityPreset(beforeAiSnapshot.qualityPreset);
    setSpecializedProfileId(beforeAiSnapshot.specializedProfileId);
    setAiQualityOverrides(beforeAiSnapshot.aiQualityOverrides);
    setSlicedProfileSnapshot(beforeAiSnapshot.slicedProfileSnapshot);
    setAiPreviewSelectedId(null);
    setAiPreviewChanges([]);
    setBeforeAiSnapshot(null);
  };

  const handleResliceSelectedAiOption = async () => {
    const ov = aiSupportProfileOverridesRef.current;
    aiSupportProfileOverridesRef.current = null;
    setAiPreviewSelectedId(null);
    setAiPreviewChanges([]);
    setBeforeAiSnapshot(null);
    await handleSlice(ov ?? undefined);
  };

  const handleOptimizeSliceWithAI = async (
    presetId: string,
    userNotes = '',
    targetLayerHeight?: number,
  ) => {
    if ((!meshId && !stlFile) || !sliceResult || !analysis) return;
    setIsOptimizingSliceAI(true);
    setErrorMsg(null);
    setSendPrintMsg(null);

    const baselineSnap = initialSliceSnapshot ?? {
      sliceResult,
      gcodeText,
      transform: { ...transform },
      analysis,
      supports,
      supportType,
      supportOnBuildPlateOnly,
      supportZDistance,
      supportXyDistance,
      adhesionType,
      brimWidthMm,
      nozzleTemp,
      bedTemp,
      layerHeightOverride,
      outerWallSpeedOverride,
      flowRatioOverride,
      infillDensityOverride,
      fuzzySkin,
      aiStrategyLabel,
      qualityPreset,
      specializedProfileId,
    };
    if (!initialSliceSnapshot) {
      setInitialSliceSnapshot(baselineSnap);
    }

    try {
      const opt: AIOptimizeSliceResponse = await requestAIOptimizeSlice({
        printer_id: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        filename: stlFile?.name || 'modelo.stl',
        nozzle_diameter: nozzleDiameter,
        high_speed_filament: highSpeedFilament,
        lithophane_mode: lithophaneMode,
        preset_id: presetId,
        ...(typeof targetLayerHeight === 'number' ? { target_layer_height: targetLayerHeight } : {}),
        user_notes: userNotes,
        mesh_id: meshId,
        scale_percent: transform.scalePercent,
        rot_x: transform.rotX,
        rot_y: transform.rotY,
        rot_z: transform.rotZ,
        dimensions_mm: analysis.dimensions_mm,
        overhang_ratio: analysis.overhang_ratio,
        base_contact_area_mm2: analysis.base_contact_area_mm2,
        manual_overrides: manualOverrides,
        current_support_config: {
          enabled: supports,
          support_type: supportType,
          placement: supportOnBuildPlateOnly ? 'buildplate' : 'everywhere',
          support_top_z_distance: supportZDistance,
          support_object_xy_distance: supportXyDistance,
        },
        current_slice_metrics: {
          estimated_time: sliceResult.estimated_time,
          filament_grams: sliceResult.filament_grams,
          support_weight_g: sliceResult.support_weight_g ?? 0,
        },
      });

      const nextTransform: ModelTransform = opt.apply_rotation
        ? {
          ...transform,
          rotX: opt.rot_x,
          rotY: opt.rot_y,
          rotZ: opt.rot_z,
        }
        : { ...transform };

      const effSup = lithophaneMode ? false : opt.supports_required;
      const effAdh: AdhesionType = lithophaneMode ? 'brim' : opt.adhesion_type;

      setTransform(nextTransform);
      setSupports(effSup);
      setSupportType(opt.support_type);
      setSupportOnBuildPlateOnly(opt.support_on_build_plate_only);
      setSupportZDistance(opt.support_z_distance);
      setSupportXyDistance(opt.support_xy_distance);
      setAdhesionType(effAdh);
      setBrimWidthMm(opt.brim_width_mm);
      if (opt.nozzle_temp) {
        const clampedTemp =
          spoolMaxTemp >= spoolMinTemp && spoolMinTemp > 0
            ? Math.max(spoolMinTemp, Math.min(spoolMaxTemp, opt.nozzle_temp))
            : opt.nozzle_temp;
        setNozzleTemp(clampedTemp);
      }
      setLayerHeightOverride(opt.layer_height);
      setOuterWallSpeedOverride(opt.outer_wall_speed ?? null);
      setFlowRatioOverride(opt.flow_ratio ?? null);
      setInfillDensityOverride(opt.infill_density ?? null);
      setFuzzySkin(opt.fuzzy_skin);
      setFuzzySkinThickness(opt.fuzzy_skin_thickness);
      setFuzzySkinPointDistance(opt.fuzzy_skin_point_distance);
      setAiStrategyLabel(opt.strategy_label);
      syncDynamicCardFromAI(presetId, opt);

      const { res, rawGcode } = await runRealSlice({
        transformOverride: nextTransform,
        supportsOverride: effSup,
        supportTypeOverride: opt.support_type,
        plateOnlyOverride: opt.support_on_build_plate_only,
        zDistOverride: opt.support_z_distance,
        xyDistOverride: opt.support_xy_distance,
        adhesionOverride: effAdh,
        brimWidthOverride: opt.brim_width_mm,
        nozzleTempOverride: opt.nozzle_temp ?? undefined,
        layerHeightOverride: opt.layer_height,
        outerWallSpeedOverride: opt.outer_wall_speed ?? null,
        flowRatioOverride: opt.flow_ratio ?? null,
        infillDensityOverride: opt.infill_density ?? null,
        fuzzySkinOverride: opt.fuzzy_skin,
        fuzzySkinThicknessOverride: opt.fuzzy_skin_thickness,
        fuzzySkinPointDistanceOverride: opt.fuzzy_skin_point_distance,
        aiStrategyLabelOverride: opt.strategy_label,
      });

      setSliceResult(res);
      if (res.sliced_profile_snapshot) {
        setSlicedProfileSnapshot(res.sliced_profile_snapshot);
        if (opt.infill_density == null) {
          const snapInfill = parseSnapshotInfillPct(res.sliced_profile_snapshot);
          if (snapInfill !== null) setInfillDensityOverride(snapInfill);
        }
      }
      setGcodeText(rawGcode);
      setAiOptimizeComparison({
        strategyLabel: opt.strategy_label,
        explanation: opt.explanation,
        before: {
          time: baselineSnap.sliceResult.estimated_time,
          grams: baselineSnap.sliceResult.filament_grams,
          supportGrams: baselineSnap.sliceResult.support_weight_g ?? 0,
          rot: `${baselineSnap.transform.rotX.toFixed(0)}°/${baselineSnap.transform.rotY.toFixed(0)}°/${baselineSnap.transform.rotZ.toFixed(0)}°`,
        },
        after: {
          time: res.estimated_time,
          grams: res.filament_grams,
          supportGrams: res.support_weight_g ?? 0,
          rot: `${nextTransform.rotX.toFixed(0)}°/${nextTransform.rotY.toFixed(0)}°/${nextTransform.rotZ.toFixed(0)}°`,
          layerHeight: opt.layer_height,
          fuzzySkin: opt.fuzzy_skin,
        },
      });
      await saveCurrentProject({ overrideSlice: res });
      void refreshSavedProjects();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Error optimizando laminado con IA.');
    } finally {
      setIsOptimizingSliceAI(false);
    }
  };

  const handleResliceWithAiOverrides = async () => {
    if ((!meshId && !stlFile) || !sliceResult || !analysis || aiQualityOverrides.length === 0) return;
    setIsOptimizingSliceAI(true);
    setErrorMsg(null);
    setSendPrintMsg(null);

    const baselineSnap = initialSliceSnapshot ?? {
      sliceResult,
      gcodeText,
      transform: { ...transform },
      analysis,
      supports,
      supportType,
      supportOnBuildPlateOnly,
      supportZDistance,
      supportXyDistance,
      adhesionType,
      brimWidthMm,
      nozzleTemp,
      bedTemp,
      layerHeightOverride,
      outerWallSpeedOverride,
      flowRatioOverride,
      infillDensityOverride,
      fuzzySkin,
      aiStrategyLabel,
      qualityPreset,
      specializedProfileId,
    };
    if (!initialSliceSnapshot) {
      setInitialSliceSnapshot(baselineSnap);
    }

    try {
      const matchedOpts = (aiAnalysisResult?.contextual_options ?? []).filter((opt) =>
        (opt.quality_overrides ?? []).some((ov) => aiQualityOverrides.includes(ov)),
      );
      const primaryOpt = matchedOpts[0];
      const nextLh =
        primaryOpt && typeof primaryOpt.layer_height === 'number' && Number.isFinite(primaryOpt.layer_height)
          ? primaryOpt.layer_height
          : layerHeightOverride;
      const nextSpeed =
        primaryOpt &&
        typeof primaryOpt.calibrated_speed_mms === 'number' &&
        Number.isFinite(primaryOpt.calibrated_speed_mms)
          ? primaryOpt.calibrated_speed_mms
          : outerWallSpeedOverride;
      const nextTemp =
        primaryOpt &&
        typeof primaryOpt.calibrated_temp_c === 'number' &&
        Number.isFinite(primaryOpt.calibrated_temp_c)
          ? primaryOpt.calibrated_temp_c
          : nozzleTemp;
      const hasDenseSupport =
        aiQualityOverrides.includes('dense_support_interface') ||
        aiQualityOverrides.includes('full_character_polish');
      const nextZDist = hasDenseSupport ? 0.16 : supportZDistance;

      const labelMap: Record<string, string> = {
        adaptive_layers: 'Capa Adaptativa',
        dense_support_interface: 'Soportes Anti-Cicatriz',
        high_contrast_purge: 'Purga 1.20×',
        full_character_polish: 'Acabado Profesional Completo',
      };
      const strategyLabel = aiQualityOverrides.map((ov) => labelMap[ov] ?? ov).join(' + ');

      if (nextLh !== null && nextLh !== undefined) setLayerHeightOverride(nextLh);
      if (nextSpeed !== null && nextSpeed !== undefined) setOuterWallSpeedOverride(nextSpeed);
      if (nextTemp) setNozzleTemp(nextTemp);
      if (hasDenseSupport) setSupportZDistance(nextZDist);
      setAiStrategyLabel(strategyLabel);

      const { res, rawGcode } = await runRealSlice({
        layerHeightOverride: nextLh ?? null,
        outerWallSpeedOverride: nextSpeed ?? null,
        nozzleTempOverride: nextTemp,
        zDistOverride: nextZDist,
        aiStrategyLabelOverride: strategyLabel,
      });

      setSliceResult(res);
      setGcodeText(rawGcode);
      if (res.sliced_profile_snapshot) {
        setSlicedProfileSnapshot(res.sliced_profile_snapshot);
        const snapInfill = parseSnapshotInfillPct(res.sliced_profile_snapshot);
        if (snapInfill !== null && (infillDensityOverride === null || snapInfill !== infillDensityOverride)) {
          setInfillDensityOverride(snapInfill);
        }
        const snapLhRaw = res.sliced_profile_snapshot?.quality?.layer_height;
        const snapLh = Number.parseFloat(String(snapLhRaw ?? ''));
        if (Number.isFinite(snapLh) && snapLh > 0) {
          setLayerHeightOverride(Number(snapLh.toFixed(2)));
        }
      }

      const effLhAfter =
        (typeof nextLh === 'number' && Number.isFinite(nextLh) ? nextLh : undefined) ??
        (() => {
          const parsed = Number.parseFloat(String(res.sliced_profile_snapshot?.quality?.layer_height ?? ''));
          return Number.isFinite(parsed) && parsed > 0 ? Number(parsed.toFixed(2)) : 0.2;
        })();

      setAiOptimizeComparison({
        strategyLabel,
        explanation:
          matchedOpts.map((o) => o.description).filter(Boolean).join(' · ') ||
          `Mejoras IA aplicadas: ${strategyLabel}.`,
        before: {
          time: baselineSnap.sliceResult.estimated_time,
          grams: baselineSnap.sliceResult.filament_grams,
          supportGrams: baselineSnap.sliceResult.support_weight_g ?? 0,
          rot: `${baselineSnap.transform.rotX.toFixed(0)}°/${baselineSnap.transform.rotY.toFixed(0)}°/${baselineSnap.transform.rotZ.toFixed(0)}°`,
        },
        after: {
          time: res.estimated_time,
          grams: res.filament_grams,
          supportGrams: res.support_weight_g ?? 0,
          rot: `${transform.rotX.toFixed(0)}°/${transform.rotY.toFixed(0)}°/${transform.rotZ.toFixed(0)}°`,
          layerHeight: effLhAfter,
          fuzzySkin,
        },
      });
      await saveCurrentProject({ overrideSlice: res });
      void refreshSavedProjects();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Error re-laminando con mejoras de IA.');
    } finally {
      setIsOptimizingSliceAI(false);
    }
  };

  const handleRollbackToInitialSlice = () => {
    if (!initialSliceSnapshot) return;
    setSliceResult(initialSliceSnapshot.sliceResult);
    setGcodeText(initialSliceSnapshot.gcodeText);
    setTransform(initialSliceSnapshot.transform);
    setAnalysis(initialSliceSnapshot.analysis);
    setSupports(initialSliceSnapshot.supports);
    setSupportType(initialSliceSnapshot.supportType);
    setSupportOnBuildPlateOnly(initialSliceSnapshot.supportOnBuildPlateOnly);
    setSupportZDistance(initialSliceSnapshot.supportZDistance);
    setSupportXyDistance(initialSliceSnapshot.supportXyDistance);
    setAdhesionType(initialSliceSnapshot.adhesionType);
    setBrimWidthMm(initialSliceSnapshot.brimWidthMm);
    setNozzleTemp(initialSliceSnapshot.nozzleTemp);
    setBedTemp(initialSliceSnapshot.bedTemp);
    setLayerHeightOverride(initialSliceSnapshot.layerHeightOverride);
    setOuterWallSpeedOverride(initialSliceSnapshot.outerWallSpeedOverride);
    setFlowRatioOverride(initialSliceSnapshot.flowRatioOverride);
    setInfillDensityOverride(initialSliceSnapshot.infillDensityOverride);
    setFuzzySkin(initialSliceSnapshot.fuzzySkin);
    setAiStrategyLabel(initialSliceSnapshot.aiStrategyLabel);
    setQualityPreset(initialSliceSnapshot.qualityPreset);
    setSpecializedProfileId(initialSliceSnapshot.specializedProfileId);
    setAiOptimizeComparison(null);
    setSendPrintMsg('Restaurado al laminado inicial.');
  };

  const handleRollbackToUnsliced = () => {
    setSliceResult(null);
    setGcodeText(null);
    setTransform(DEFAULT_TRANSFORM);
    setLayerHeightOverride(null);
    setOuterWallSpeedOverride(null);
    setFlowRatioOverride(null);
    setInfillDensityOverride(null);
    setFuzzySkin(false);
    setAiStrategyLabel(null);
    setAiAnalysisResult(null);
    setAiOptimizeComparison(null);
    setInitialSliceSnapshot(null);
    setSendPrintMsg('Modelo restaurado al estado inicial sin laminar.');
  };

  const handleLoadSavedProject = (proj: SavedProjectRecord) => {
    if (proj.printer_id) setSelectedPrinterId(proj.printer_id);
    if (proj.material) setMaterial(proj.material);
    if (proj.nozzle_diameter) setNozzleDiameter(proj.nozzle_diameter as NozzleDiameter);
    if (proj.quality_preset) setQualityPreset(proj.quality_preset);
    if (proj.transform) {
      setTransform({
        ...DEFAULT_TRANSFORM,
        scalePercent: proj.transform.scale_percent ?? 100,
        rotX: proj.transform.rot_x ?? 0,
        rotY: proj.transform.rot_y ?? 0,
        rotZ: proj.transform.rot_z ?? 0,
      });
    }
    const p = proj.params || {};
    if (typeof p.nozzle_temp === 'number') setNozzleTemp(p.nozzle_temp);
    if (typeof p.bed_temp === 'number') setBedTemp(p.bed_temp);
    if (typeof p.chamber_temp_target === 'number') setChamberTempTarget(p.chamber_temp_target);
    setLayerHeightOverride(typeof p.layer_height === 'number' ? p.layer_height : null);
    setOuterWallSpeedOverride(typeof p.outer_wall_speed === 'number' ? p.outer_wall_speed : null);
    setFlowRatioOverride(typeof p.flow_ratio === 'number' ? p.flow_ratio : null);
    setInfillDensityOverride(typeof p.infill_density === 'number' ? p.infill_density : null);
    setFuzzySkin(Boolean(p.fuzzy_skin));
    if (typeof p.supports === 'boolean') setSupports(p.supports);
    if (typeof p.support_type === 'string') setSupportType(p.support_type as SupportType);
    if (typeof p.support_z_distance === 'number') setSupportZDistance(p.support_z_distance);
    if (typeof p.support_xy_distance === 'number') setSupportXyDistance(p.support_xy_distance);
    if (typeof p.adhesion_type === 'string') setAdhesionType(p.adhesion_type as AdhesionType);
    if (typeof p.brim_width_mm === 'number') setBrimWidthMm(p.brim_width_mm);
    setSendPrintMsg(`Parámetros del proyecto '${proj.model_filename}' cargados.`);
  };

  const handleApplyDefectCorrection = async (
    proj: SavedProjectRecord,
    corrected: Record<string, unknown>,
  ) => {
    handleLoadSavedProject(proj);
    const lh = typeof corrected.layer_height_override === 'number' ? corrected.layer_height_override : null;
    const spd = typeof corrected.outer_wall_speed_override === 'number' ? corrected.outer_wall_speed_override : null;
    const flw = typeof corrected.flow_ratio_override === 'number' ? corrected.flow_ratio_override : null;
    const inf = typeof corrected.infill_density_override === 'number' ? corrected.infill_density_override : null;
    const nTemp = typeof corrected.nozzle_temp === 'number' ? corrected.nozzle_temp : undefined;
    const bTemp = typeof corrected.bed_temp === 'number' ? corrected.bed_temp : undefined;
    const sup = typeof corrected.supports === 'boolean' ? corrected.supports : undefined;
    const supType = typeof corrected.support_type === 'string' ? (corrected.support_type as SupportType) : undefined;
    const zDist = typeof corrected.support_z_distance === 'number' ? corrected.support_z_distance : undefined;
    const xyDist = typeof corrected.support_xy_distance === 'number' ? corrected.support_xy_distance : undefined;
    const adh = typeof corrected.adhesion_type === 'string' ? (corrected.adhesion_type as AdhesionType) : undefined;
    const brimW = typeof corrected.brim_width_mm === 'number' ? corrected.brim_width_mm : undefined;
    const fz = typeof corrected.fuzzy_skin === 'boolean' ? corrected.fuzzy_skin : undefined;

    if (lh !== null) setLayerHeightOverride(lh);
    if (spd !== null) setOuterWallSpeedOverride(spd);
    if (flw !== null) setFlowRatioOverride(flw);
    if (inf !== null) setInfillDensityOverride(inf);
    if (nTemp !== undefined) setNozzleTemp(nTemp);
    if (bTemp !== undefined) setBedTemp(bTemp);
    if (sup !== undefined) setSupports(sup);
    if (supType !== undefined) setSupportType(supType);
    if (zDist !== undefined) setSupportZDistance(zDist);
    if (xyDist !== undefined) setSupportXyDistance(xyDist);
    if (adh !== undefined) setAdhesionType(adh);
    if (brimW !== undefined) setBrimWidthMm(brimW);
    if (fz !== undefined) setFuzzySkin(fz);

    if (!stlFile && !meshId) return;
    setIsSlicing(true);
    setErrorMsg(null);
    try {
      const { res, rawGcode } = await runRealSlice({
        layerHeightOverride: lh,
        outerWallSpeedOverride: spd,
        flowRatioOverride: flw,
        infillDensityOverride: inf,
        nozzleTempOverride: nTemp,
        bedTempOverride: bTemp,
        supportsOverride: sup,
        supportTypeOverride: supType,
        zDistOverride: zDist,
        xyDistOverride: xyDist,
        adhesionOverride: adh,
        brimWidthOverride: brimW,
        fuzzySkinOverride: fz,
        aiStrategyLabelOverride: 'Corrección Defecto IA',
      });
      setSliceResult(res);
      setGcodeText(rawGcode);
      setSendPrintMsg('Perfil corregido aplicado y re-laminado con éxito.');
      void refreshSavedProjects();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Error re-laminando tras corrección.');
    } finally {
      setIsSlicing(false);
    }
  };

  const handleAISupportOrient = async () => {
    if ((!meshId && !stlFile) || !sliceResult) return;
    setIsOptimizingSupportAI(true);
    setErrorMsg(null);
    setSendPrintMsg(null);

    // 1. Snapshot completo del laminado baseline real actual
    const baselineSlice = sliceResult;
    const baselineGcodeText = gcodeText;
    const baselineMeshId = meshId;
    const baselineTransform = { ...transform };
    const baselineAnalysis = analysis;
    const baselineSupports = supports;
    const baselineSupportType = supportType;
    const baselinePlateOnly = supportOnBuildPlateOnly;
    const baselineZDist = supportZDistance;
    const baselineXyDist = supportXyDistance;
    const baselineAdhesion = adhesionType;
    const baselineBrimWidth = brimWidthMm;
    const baselineAdhesionLabel = adhesionLabel;
    const baselineAutoOrientMsg = autoOrientMsg;
    const baselineAiSupportStatus = aiSupportStatus;

    const sanitizeAngle = (deg: number): number => {
      if (!Number.isFinite(deg)) return 0;
      const mod = ((deg % 360) + 360) % 360;
      if (mod < 0.01 || Math.abs(mod - 360) < 0.01 || Math.abs(deg) < 0.01) return 0;
      return Number(deg.toFixed(2));
    };

    try {
      // 2. Obtener propuesta IA con métricas reales del baseline
      const aiRes = await requestAISupportOrient({
        printerId: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        nozzleDiameter,
        highSpeedFilament,
        lithophaneMode,
        meshId: baselineMeshId,
        file: baselineMeshId ? null : stlFile,
        scalePercent: baselineTransform.scalePercent,
        rotX: baselineTransform.rotX,
        rotY: baselineTransform.rotY,
        rotZ: baselineTransform.rotZ,
        currentSupportConfig: {
          enabled: baselineSupports,
          support_type: baselineSupportType,
          placement: baselinePlateOnly ? 'buildplate' : 'everywhere',
          support_top_z_distance: baselineZDist,
          support_object_xy_distance: baselineXyDist,
        },
        currentSliceMetrics: {
          estimated_time_str: baselineSlice.estimated_time,
          estimated_time_seconds:
            baselineSlice.estimated_time_seconds ||
            parseTimeStrToSeconds(baselineSlice.estimated_time),
          filament_weight_g: baselineSlice.filament_grams,
          filament_length_m: baselineSlice.filament_meters,
          support_time_seconds: baselineSlice.support_time_seconds ?? 0,
          support_weight_g: baselineSlice.support_weight_g ?? 0,
          support_percentage: baselineSlice.support_percentage ?? 0,
        },
      });

      const nextTransform: ModelTransform =
        aiRes.apply_rotation !== false
          ? {
            ...DEFAULT_TRANSFORM,
            scalePercent: aiRes.scale_percent,
            rotX: sanitizeAngle(aiRes.rot_x),
            rotY: sanitizeAngle(aiRes.rot_y),
            rotZ: sanitizeAngle(aiRes.rot_z),
          }
          : {
            ...baselineTransform,
            scalePercent: aiRes.scale_percent,
            rotX: sanitizeAngle(baselineTransform.rotX),
            rotY: sanitizeAngle(baselineTransform.rotY),
            rotZ: sanitizeAngle(baselineTransform.rotZ),
          };

      const nextXy =
        aiRes.support_xy_distance ?? computeDefaultSupportXY(material, nozzleDiameter);
      const nextBrim =
        typeof aiRes.brim_width_mm === 'number' ? aiRes.brim_width_mm : baselineBrimWidth;

      const effSupReq = lithophaneMode ? false : aiRes.supports_required;
      const effAdh: AdhesionType = lithophaneMode ? 'brim' : aiRes.adhesion_type;
      const effBrimW = lithophaneMode
        ? Math.max(8, Math.min(10, nextBrim || 8))
        : nextBrim;

      // Aplicar propuesta en el visor y controles
      skipNextAutoAuditRef.current = true;
      setMeshId(aiRes.mesh_id);
      setTransform(nextTransform);
      setAnalysis(aiRes.analysis);
      setSupports(effSupReq);
      setSupportType(aiRes.support_type);
      setSupportOnBuildPlateOnly(aiRes.support_on_build_plate_only);
      setSupportZDistance(aiRes.support_z_distance);
      setSupportXyDistance(nextXy);
      setAdhesionType(effAdh);
      setBrimWidthMm(effBrimW);
      if (aiRes.adhesion_label) setAdhesionLabel(aiRes.adhesion_label);

      const sameRotation =
        Math.abs(nextTransform.rotX - baselineTransform.rotX) < 0.5 &&
        Math.abs(nextTransform.rotY - baselineTransform.rotY) < 0.5 &&
        Math.abs(nextTransform.rotZ - baselineTransform.rotZ) < 0.5 &&
        Math.abs(nextTransform.scalePercent - baselineTransform.scalePercent) < 0.2;
      const sameParams =
        sameRotation &&
        aiRes.supports_required === baselineSupports &&
        aiRes.support_type === baselineSupportType &&
        aiRes.support_on_build_plate_only === baselinePlateOnly &&
        aiRes.adhesion_type === baselineAdhesion &&
        Math.abs(aiRes.support_z_distance - baselineZDist) < 0.01 &&
        Math.abs(nextXy - baselineXyDist) < 0.01;

      const baseSec =
        baselineSlice.estimated_time_seconds ||
        parseTimeStrToSeconds(baselineSlice.estimated_time);
      const baseGrams = baselineSlice.filament_grams;

      if (sameParams) {
        setAiSupportStatus({
          ...aiRes,
          badge_label: `Tu Orientación Actual Ya Es la Más Rápida (${baselineSlice.estimated_time})`,
          estimated_savings_summary: `Corte verificado: ${baselineSlice.estimated_time} (${baseGrams} g)`,
          reasoning:
            aiRes.reasoning ||
            'La posición y parámetros actuales ofrecen el menor tiempo de impresión y menor gasto de filamento sin comprometer estabilidad.',
        });
        setAutoOrientMsg(
          `Tu Orientación Actual Ya Es la Más Rápida (${baselineSlice.estimated_time})`,
        );
        return;
      }

      // 3. Re-laminar automáticamente con el motor real
      const { res: newSlice, rawGcode: newGcodeText } = await runRealSlice({
        meshIdOverride: aiRes.mesh_id,
        transformOverride: nextTransform,
        supportsOverride: aiRes.supports_required,
        supportTypeOverride: aiRes.support_type,
        plateOnlyOverride: aiRes.support_on_build_plate_only,
        zDistOverride: aiRes.support_z_distance,
        xyDistOverride: nextXy,
        adhesionOverride: aiRes.adhesion_type,
        brimWidthOverride: nextBrim,
      });

      const newSec =
        newSlice.estimated_time_seconds || parseTimeStrToSeconds(newSlice.estimated_time);
      const newGrams = newSlice.filament_grams;
      const timeDiff = newSec - baseSec;
      const gramsDiff = Number((newGrams - baseGrams).toFixed(2));
      const comparisonLine = `Antes: ${baselineSlice.estimated_time} (${baseGrams} g) → Ahora: ${newSlice.estimated_time} (${newGrams} g)`;

      const overhangPct = (aiRes.analysis.overhang_ratio || 0) * 100;
      const baseArea = aiRes.analysis.base_contact_area_mm2 || 0;
      const prevOverhangPct = (baselineAnalysis?.overhang_ratio ?? aiRes.analysis.overhang_ratio) * 100;
      const prevBaseArea = baselineAnalysis?.base_contact_area_mm2 ?? baseArea;
      const addedMandatorySupports =
        !baselineSupports && aiRes.supports_required && overhangPct > 15;
      const addedMandatoryAdhesion =
        baselineAdhesion === 'none' &&
        aiRes.adhesion_type !== 'none' &&
        (baseArea < 60 || prevBaseArea < 60 || baseArea < 350);
      const needsSafetySupport = addedMandatorySupports || addedMandatoryAdhesion;

      // 4. Decisión real Antes vs. Después
      if (timeDiff < -5 || (timeDiff <= 10 && gramsDiff < -0.1)) {
        // Caso A: Mejora real verificada por el slicer
        setSliceResult(newSlice);
        setGcodeText(newGcodeText);
        const savedParts: string[] = [];
        if (timeDiff < 0) savedParts.push(formatSecondsDiff(Math.abs(timeDiff)));
        if (gramsDiff < 0) savedParts.push(`${Math.abs(gramsDiff).toFixed(2)} g`);
        const title =
          timeDiff < -5
            ? `Optimización Aplicada · Ahorro Real -${formatSecondsDiff(Math.abs(timeDiff))}`
            : `Optimización Aplicada · Ahorro ${Math.abs(gramsDiff).toFixed(2)} g`;
        const supDesc = aiRes.supports_required
          ? `soportes ${aiRes.support_type === 'tree(auto)' ? 'en árbol' : 'normales'} (Z=${aiRes.support_z_distance.toFixed(2)} mm / XY=${nextXy.toFixed(2)} mm)`
          : 'puentes optimizados sin soportes';
        const adhDesc =
          aiRes.adhesion_type === 'brim'
            ? `y brim de ${Math.round(nextBrim)} mm`
            : aiRes.adhesion_type === 'raft'
              ? 'y balsa mínima'
              : 'y sin balsa adicional';
        setAiSupportStatus({
          ...aiRes,
          badge_label: title,
          estimated_savings_summary: `${comparisonLine}${savedParts.length ? ` · Ahorro de ${savedParts.join(' y ')}` : ''}`,
          reasoning: `Se re-laminó con ${supDesc} ${adhDesc}. ${aiRes.reasoning}`,
        });
        setAutoOrientMsg(`${title} · ${comparisonLine}`);
      } else if (needsSafetySupport) {
        // Caso B: Sube tiempo/material por seguridad obligatoria (voladizos críticos >15% o base <60 mm²)
        setSliceResult(newSlice);
        setGcodeText(newGcodeText);
        const extraTimeTxt = timeDiff > 0 ? ` (+${formatSecondsDiff(timeDiff)})` : '';
        const supLabel =
          aiRes.support_type === 'tree(auto)' ? 'soportes en árbol' : 'soportes normales';
        const adhLabel =
          aiRes.adhesion_type === 'brim'
            ? ` y brim de ${Math.round(nextBrim)} mm`
            : aiRes.adhesion_type === 'raft'
              ? ' y balsa mínima'
              : '';
        const title = `Soportes y Adherencia Activados por Seguridad${extraTimeTxt}`;
        setAiSupportStatus({
          ...aiRes,
          badge_status: 'SOPORTES_OBLIGATORIOS',
          badge_label: title,
          estimated_savings_summary: comparisonLine,
          reasoning: `El tiempo cambió de ${baselineSlice.estimated_time} a ${newSlice.estimated_time}${extraTimeTxt} porque se activaron ${supLabel}${adhLabel} (Z=${aiRes.support_z_distance.toFixed(2)} mm / XY=${nextXy.toFixed(2)} mm), indispensables para sostener voladizos críticos del ${overhangPct.toFixed(1)}% y evitar que la pieza se despegue.`,
        });
        setAutoOrientMsg(`${title} · ${comparisonLine}`);
      } else if (overhangPct >= prevOverhangPct - 1.5) {
        // Caso C: Empeora tiempo/material sin aportar seguridad ni reducir voladizos -> REVERSIÓN AUTOMÁTICA
        skipNextAutoAuditRef.current = true;
        setMeshId(baselineMeshId);
        setTransform(baselineTransform);
        setAnalysis(baselineAnalysis);
        setSupports(baselineSupports);
        setSupportType(baselineSupportType);
        setSupportOnBuildPlateOnly(baselinePlateOnly);
        setSupportZDistance(baselineZDist);
        setSupportXyDistance(baselineXyDist);
        setAdhesionType(baselineAdhesion);
        setBrimWidthMm(baselineBrimWidth);
        setAdhesionLabel(baselineAdhesionLabel);
        setSliceResult(baselineSlice);
        setGcodeText(baselineGcodeText);
        const title = `Tu Orientación Actual Ya Es la Más Rápida (${baselineSlice.estimated_time})`;
        setAiSupportStatus({
          ...aiRes,
          rot_x: baselineTransform.rotX,
          rot_y: baselineTransform.rotY,
          rot_z: baselineTransform.rotZ,
          scale_percent: baselineTransform.scalePercent,
          apply_rotation: false,
          badge_status: baselineSupports ? 'SOPORTES_OBLIGATORIOS' : 'SIN_SOPORTES',
          badge_label: title,
          estimated_savings_summary: `Mantenido: ${baselineSlice.estimated_time} (${baseGrams} g) · Alternativa descartada: ${newSlice.estimated_time} (${newGrams} g)`,
          reasoning: `Se probó una orientación alternativa (tardaba ${newSlice.estimated_time} y gastaba ${newGrams} g frente a ${baselineSlice.estimated_time} y ${baseGrams} g actual). Se mantuvo tu configuración original porque ya es más rápida y gasta menos material.`,
        });
        setAutoOrientMsg(baselineAutoOrientMsg ?? title);
      } else {
        // Caso intermedio: redujo voladizos notablemente
        setSliceResult(newSlice);
        setGcodeText(newGcodeText);
        setAiSupportStatus({
          ...aiRes,
          badge_label: 'Configuración Ajustada para Reducir Voladizos',
          estimated_savings_summary: comparisonLine,
        });
        setAutoOrientMsg(`Voladizos reducidos a ${overhangPct.toFixed(1)}% · ${comparisonLine}`);
      }
    } catch (err: unknown) {
      // Revertir ante error en re-laminado para no dejar estado inconsistente
      skipNextAutoAuditRef.current = true;
      setMeshId(baselineMeshId);
      setTransform(baselineTransform);
      setAnalysis(baselineAnalysis);
      setSupports(baselineSupports);
      setSupportType(baselineSupportType);
      setSupportOnBuildPlateOnly(baselinePlateOnly);
      setSupportZDistance(baselineZDist);
      setSupportXyDistance(baselineXyDist);
      setAdhesionType(baselineAdhesion);
      setBrimWidthMm(baselineBrimWidth);
      setAdhesionLabel(baselineAdhesionLabel);
      setSliceResult(baselineSlice);
      setGcodeText(baselineGcodeText);
      setAiSupportStatus(baselineAiSupportStatus);
      setAutoOrientMsg(baselineAutoOrientMsg);
      setErrorMsg(
        err instanceof Error
          ? err.message
          : 'Error analizando y re-laminando con DeepSeek.',
      );
    } finally {
      setIsOptimizingSupportAI(false);
    }
  };

  // Auditoría automática con DeepSeek (debounce 600 ms) SOLO cuando hay un modelo cargado (meshId != null)
  const aiAuditSeqRef = useRef(0);
  useEffect(() => {
    if (!meshId || !analysis) {
      setIsOptimizingAI(false);
      setAiReasoning(null);
      setAiProvider(null);
      return;
    }
    if (skipNextAutoAuditRef.current) {
      skipNextAutoAuditRef.current = false;
      return;
    }

    const seq = ++aiAuditSeqRef.current;
    const timer = window.setTimeout(() => {
      setIsOptimizingAI(true);
      fetchAIRecommendation({
        printer_id: selectedPrinterId,
        material: lithophaneMode ? 'pla' : material,
        dimensions_mm: analysis.dimensions_mm,
        overhang_ratio: analysis.overhang_ratio,
        base_contact_area_mm2: analysis.base_contact_area_mm2,
        is_watertight: analysis.is_watertight,
        fits_in_volume: analysis.fits_in_volume,
        nozzle_diameter: nozzleDiameter,
        high_speed_filament: highSpeedFilament,
        lithophane_mode: lithophaneMode,
        multimaterial_parts_count: analysis.multimaterial_parts?.length ?? 0,
        detected_extruder_count: analysis.detected_extruder_count ?? 1,
        is_multicolor: Boolean(analysis.is_multicolor),
        extruder_colors: extrudersConfig.map((s) => s.color_hex),
        extruders_config: activeProfileId === 'creator5_pro' ? extrudersConfig : undefined,
        extruder_triangle_percentages: analysis.extruder_triangle_percentages,
      })
        .then((rec) => {
          if (seq !== aiAuditSeqRef.current) return;
          const hasSpecificArchetype =
            Boolean(activeArchetypeRef.current) && activeArchetypeRef.current !== 'GENERAL';
          if (!hasSpecificArchetype) {
            setSupports(lithophaneMode ? false : rec.supports);
            setSupportType(rec.support_type);
            setSupportOnBuildPlateOnly(rec.support_on_build_plate_only);
            setSupportZDistance(rec.support_z_distance);
            setSupportXyDistance(
              rec.support_xy_distance ?? computeDefaultSupportXY(material, nozzleDiameter),
            );
            setAdhesionType(lithophaneMode ? 'brim' : rec.adhesion_type);
            if (typeof rec.brim_width_mm === 'number') {
              setBrimWidthMm(
                lithophaneMode ? Math.max(8, Math.min(10, rec.brim_width_mm)) : rec.brim_width_mm,
              );
            }
            setAdhesionLabel(rec.adhesion_label || null);
          }
          if (typeof rec.prime_tower_enabled === 'boolean') {
            setPrimeTowerEnabled(rec.prime_tower_enabled);
          }
          setPrimeTowerReason(rec.prime_tower_reason || null);
          setAiReasoning(rec.reasoning);
          setAiProvider(rec.provider);
        })
        .catch(() => {
          // Silencioso en auditoría de fondo para no interrumpir flujo manual
        })
        .finally(() => {
          if (seq === aiAuditSeqRef.current) {
            setIsOptimizingAI(false);
          }
        });
    }, 600);

    return () => {
      window.clearTimeout(timer);
    };
  }, [
    meshId,
    analysis,
    selectedPrinterId,
    material,
    nozzleDiameter,
    highSpeedFilament,
    lithophaneMode,
    spoolMinTemp,
    spoolMaxTemp,
  ]);

  const handleSlice = async (
    profileOverrides?: Record<string, unknown>,
    directOverrides?: Parameters<typeof runRealSlice>[0],
  ) => {
    if (!stlFile && !meshId) return;
    sliceAbortRef.current?.abort();
    const ctrl = new AbortController();
    sliceAbortRef.current = ctrl;
    setIsSlicing(true);
    setErrorMsg(null);
    setSendPrintMsg(null);

    try {
      const mergedOverrides =
        profileOverrides && Object.keys(profileOverrides).length > 0
          ? { ...(directOverrides ?? {}), profileOverrides }
          : directOverrides;
      const { res, rawGcode } = await runRealSlice(mergedOverrides);
      setSliceResult(res);
      if (res.sliced_profile_snapshot) {
        setSlicedProfileSnapshot(res.sliced_profile_snapshot);
      }
      setGcodeText(rawGcode);
      await saveCurrentProject({ overrideSlice: res });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error ejecutando el laminado.',
      );
    } finally {
      if (sliceAbortRef.current === ctrl) {
        sliceAbortRef.current = null;
      }
      setIsSlicing(false);
    }
  };

  const handleCancelSlice = () => {
    sliceAbortRef.current?.abort();
    sliceAbortRef.current = null;
    setIsSlicing(false);
    setErrorMsg('Laminado cancelado por el usuario.');
  };

  const handleCancelUpload = () => {
    uploadAbortRef.current?.abort();
    uploadAbortRef.current = null;
    setUploadActionMode(null);
    setLiveUploadProgress(null);
    setErrorMsg('Envío a impresora cancelado por el usuario.');
  };

  const handleSendToPrinter = async (
    mode: 'network' | 'usb_serial' | 'sd_volume',
    sdPath?: string,
    startPrint = true,
    overrideAutoLeveling?: boolean,
    customFilename?: string,
  ) => {
    if (!sliceResult) return;
    if (uploadAbortRef.current) {
      uploadAbortRef.current.abort();
    }
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    const uploadId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `up_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

    setUploadActionMode(startPrint ? 'upload_and_print' : 'upload_only');
    setLiveUploadProgress(null);
    setSendPrintMsg(null);
    setErrorMsg(null);

    let stopped = false;
    const pollTimer = window.setInterval(() => {
      if (stopped) return;
      void fetchUploadProgress(selectedPrinterId, uploadId, controller.signal)
        .then((prog) => {
          if (!stopped && prog) {
            setLiveUploadProgress(prog);
          }
        })
        .catch(() => {});
    }, 500);

    try {
      const res = await uploadJobToPrinter(
        selectedPrinterId,
        {
          job_id: sliceResult.job_id,
          start_print: startPrint,
          mode,
          sd_volume_path: sdPath,
          enable_timelapse: enableTimelapse,
          auto_leveling:
            overrideAutoLeveling !== undefined ? overrideAutoLeveling : autoLeveling,
          custom_filename: customFilename,
          upload_id: uploadId,
        },
        controller.signal,
      );
      setSendPrintMsg(res.message);
      void saveCurrentProject({ overrideSlice: sliceResult });
    } catch (err: unknown) {
      if (controller.signal.aborted) {
        return;
      }
      setErrorMsg(
        err instanceof Error ? err.message : 'Error enviando G-code a la impresora.',
      );
    } finally {
      stopped = true;
      window.clearInterval(pollTimer);
      if (uploadAbortRef.current === controller) {
        uploadAbortRef.current = null;
      }
      setUploadActionMode(null);
      setLiveUploadProgress(null);
    }
  };

  const configuredSdVolume =
    printersConfig?.printers[selectedPrinterId]?.sd_volume_path ??
    Object.values(printersConfig?.printers ?? {}).find(
      (p) => p.profile_id === 'ender3_s1_pro',
    )?.sd_volume_path ??
    '';

  const handleSelectStlRef = useRef(handleSelectStl);
  handleSelectStlRef.current = handleSelectStl;

  const handleSliceRef = useRef(handleSlice);
  handleSliceRef.current = handleSlice;

  // Sincronización en vivo del estado abierto hacia MCP (/api/live/state)
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fetch('/api/live/state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model_filename: stlFile?.name ?? null,
          mesh_id: meshId,
          job_id: sliceResult?.job_id ?? null,
          printer_id: selectedPrinterId,
          material,
          quality_preset: qualityPreset,
          layer_height_override: layerHeightOverride,
          infill_density_override: infillDensityOverride,
          outer_wall_speed_override: outerWallSpeedOverride,
          flow_ratio_override: flowRatioOverride,
          nozzle_temp: nozzleTemp,
          bed_temp: bedTemp,
          supports,
          adhesion_type: adhesionType,
          brim_width_mm: brimWidthMm,
          part_extruder_map: partExtruderMap,
          slice_metrics: sliceResult
            ? {
              estimated_time: sliceResult.estimated_time,
              filament_grams: sliceResult.filament_grams,
              filament_meters: sliceResult.filament_meters,
            }
            : null,
          sliced_profile_snapshot: sliceResult?.sliced_profile_snapshot ?? slicedProfileSnapshot,
          updated_at: new Date().toISOString(),
        }),
      }).catch(() => { });
    }, 400);
    return () => window.clearTimeout(timer);
  }, [
    stlFile?.name,
    meshId,
    sliceResult,
    slicedProfileSnapshot,
    selectedPrinterId,
    material,
    qualityPreset,
    layerHeightOverride,
    infillDensityOverride,
    outerWallSpeedOverride,
    flowRatioOverride,
    nozzleTemp,
    bedTemp,
    supports,
    adhesionType,
    brimWidthMm,
    partExtruderMap,
  ]);

  // Polling de comandos en vivo desde MCP (/api/live/commands/poll)
  useEffect(() => {
    const id = window.setInterval(async () => {
      try {
        const resp = await fetch('/api/live/commands/poll');
        if (!resp.ok) return;
        const data = (await resp.json()) as {
          commands?: Array<{
            id: string;
            action: string;
            params?: Record<string, unknown>;
            reslice?: boolean;
          }>;
        };
        const cmds = data.commands ?? [];
        if (cmds.length === 0) return;

        for (const cmd of cmds) {
          if (cmd.action !== 'update_profile_and_reslice') continue;
          const p = cmd.params ?? {};
          const direct: Parameters<typeof runRealSlice>[0] = {};

          if (typeof p.layer_height_mm === 'number') {
            setLayerHeightOverride(p.layer_height_mm);
            direct.layerHeightOverride = p.layer_height_mm;
          }
          if (typeof p.infill_density === 'number') {
            setInfillDensityOverride(p.infill_density);
            direct.infillDensityOverride = p.infill_density;
          }
          if (typeof p.outer_wall_speed === 'number') {
            setOuterWallSpeedOverride(p.outer_wall_speed);
            direct.outerWallSpeedOverride = p.outer_wall_speed;
          }
          if (typeof p.flow_ratio === 'number') {
            setFlowRatioOverride(p.flow_ratio);
            direct.flowRatioOverride = p.flow_ratio;
          }
          if (typeof p.nozzle_temp === 'number') {
            setNozzleTemp(p.nozzle_temp);
            direct.nozzleTempOverride = p.nozzle_temp;
          }
          if (typeof p.bed_temp === 'number') {
            setBedTemp(p.bed_temp);
            direct.bedTempOverride = p.bed_temp;
          }
          if (typeof p.supports === 'boolean') {
            setSupports(p.supports);
            direct.supportsOverride = p.supports;
          }
          if (typeof p.lithophane_mode === 'boolean') {
            setLithophaneMode(p.lithophane_mode);
          }
          if (p.adhesion_type === 'none' || p.adhesion_type === 'brim' || p.adhesion_type === 'raft') {
            setAdhesionType(p.adhesion_type);
            direct.adhesionOverride = p.adhesion_type;
          }
          if (typeof p.brim_width_mm === 'number') {
            setBrimWidthMm(p.brim_width_mm);
            direct.brimWidthOverride = p.brim_width_mm;
          }
          if (p.part_extruder_map && typeof p.part_extruder_map === 'object') {
            setPartExtruderMap(p.part_extruder_map as Record<string, number>);
          }

          const profOv =
            p.profile_overrides && typeof p.profile_overrides === 'object'
              ? (p.profile_overrides as Record<string, unknown>)
              : undefined;

          showProjectToast(
            cmd.reslice !== false
              ? 'Perfil actualizado vía MCP — re-laminando en vivo...'
              : 'Perfil actualizado vía MCP.',
          );

          if (cmd.reslice !== false) {
            void handleSliceRef.current(profOv, direct);
          }
        }
      } catch {
        // Silencioso si backend reinicia
      }
    }, 1500);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const hasFiles = (e: DragEvent) =>
      Array.from(e.dataTransfer?.types ?? []).includes('Files');

    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragCounterRef.current += 1;
      setIsDraggingFile(true);
    };

    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) {
        e.dataTransfer.dropEffect = 'copy';
      }
    };

    const onDragLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
      if (dragCounterRef.current === 0) {
        setIsDraggingFile(false);
      }
    };

    const onDrop = (e: DragEvent) => {
      e.preventDefault();
      dragCounterRef.current = 0;
      setIsDraggingFile(false);

      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length === 0) return;

      const validFiles = files.filter((f) =>
        /\.(stl|3mf|obj|amf|step|stp|zip)$/i.test(f.name),
      );
      if (validFiles.length === 0) {
        setErrorMsg(
          'Formato no compatible: se admiten .3MF, .STL, .OBJ, .AMF, .STEP/.STP y .ZIP.',
        );
        return;
      }

      setActiveTab('wizard');
      void handleImportFilesRef.current(validFiles);
    };

    window.addEventListener('dragenter', onDragEnter);
    window.addEventListener('dragover', onDragOver);
    window.addEventListener('dragleave', onDragLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragenter', onDragEnter);
      window.removeEventListener('dragover', onDragOver);
      window.removeEventListener('dragleave', onDragLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, []);

  useEffect(() => {
    const consumePendingMacFile = async () => {
      const api = (
        window as unknown as {
          pywebview?: {
            api?: {
              has_pending_open_file?: () => Promise<boolean>;
              get_pending_open_file?: () => Promise<{ name: string; path: string } | null>;
            };
          };
        }
      ).pywebview?.api;
      if (!api?.get_pending_open_file) return;
      try {
        if (api.has_pending_open_file) {
          const hasFile = await api.has_pending_open_file();
          if (hasFile) {
            suppressRestorePromptRef.current = true;
            setPendingRestoreSession(null);
          }
        }
        const pending = await api.get_pending_open_file();
        if (!pending?.path || !pending?.name) return;
        suppressRestorePromptRef.current = true;
        setPendingRestoreSession(null);
        setIsLoadingExternalFile(pending.name);
        const resp = await fetch(
          `/api/desktop/open-file?path=${encodeURIComponent(pending.path)}`,
        );
        if (!resp.ok) {
          throw new Error(`No se pudo abrir ${pending.name}`);
        }
        const blob = await resp.blob();
        const file = new File([blob], pending.name);
        setActiveTab('wizard');
        handleSelectStlRef.current(file);
      } catch {
        // Ignorar si pywebview aún no está listo
      } finally {
        setIsLoadingExternalFile(null);
      }
    };

    const onOpenEvent = () => {
      void consumePendingMacFile();
    };
    window.addEventListener('nikk-open-pending-file', onOpenEvent);
    window.addEventListener('pywebviewready', onOpenEvent);
    void consumePendingMacFile();
    return () => {
      window.removeEventListener('nikk-open-pending-file', onOpenEvent);
      window.removeEventListener('pywebviewready', onOpenEvent);
    };
  }, []);

  const [isExportingSelection, setIsExportingSelection] = useState(false);
  const [projectLoadState, setProjectLoadState] = useState<{
    active: boolean;
    progress: number;
    subtitle: string;
  }>({ active: false, progress: 0, subtitle: '' });

  const handleExportSelection = async (opts: {
    format: 'stl' | '3mf' | 'obj';
    applyTransforms: boolean;
    centerOnBed: boolean;
    exportAllPlate: boolean;
  }) => {
    if (!meshId) return;
    setIsExportingSelection(true);
    setErrorMsg(null);
    try {
      const selSet = new Set(selectedObjectIds);
      const targetSceneObjs =
        sceneObjects.length > 0
          ? opts.exportAllPlate
            ? sceneObjects
            : sceneObjects.filter((o) => selSet.has(o.object_id))
          : [];
      const effSceneObjs =
        targetSceneObjs.length > 0 ? targetSceneObjs : sceneObjects;
      const baseName =
        !opts.exportAllPlate && effSceneObjs.length === 1
          ? effSceneObjs[0].name
          : (stlFile?.name || 'modelo').replace(/\.(stl|3mf|obj)$/i, '');
      const effInstances =
        effSceneObjs.length === 0
          ? (transform.instances && transform.instances.length > 0
            ? transform.instances
            : [
              {
                instance_id: 'inst_1',
                offset_x: transform.offsetX ?? 0,
                offset_y: transform.offsetY ?? 0,
                offset_z: transform.offsetZ ?? 0,
                scale_percent: transform.scalePercent ?? 100,
                scale_x: transform.scaleX ?? null,
                scale_y: transform.scaleY ?? null,
                scale_z: transform.scaleZ ?? null,
                rot_x: transform.rotX ?? 0,
                rot_y: transform.rotY ?? 0,
                rot_z: transform.rotZ ?? 0,
                drop_to_bed: transform.dropToBed ?? true,
              },
            ])
          : [];
      const exportPayload = {
        mesh_id: meshId,
        printer_id: selectedPrinterId,
        format: opts.format,
        apply_transforms: opts.applyTransforms,
        center_on_bed: opts.centerOnBed,
        export_all_plate: opts.exportAllPlate,
        scene_objects: effSceneObjs,
        instances: effInstances,
        part_extruder_map: partExtruderMap,
        filename_base: baseName,
      };
      const cleanSuggestedBase = (baseName || 'modelo').replace(/\.(stl|3mf|obj)$/i, '') || 'modelo';
      const suggestedFilename = `${cleanSuggestedBase}.${opts.format}`;
      const pySavePost = (
        window as unknown as {
          pywebview?: {
            api?: {
              save_post_file?: (
                url: string,
                payloadJson: string,
                suggestedName: string,
                fileTypes?: string[],
              ) => Promise<{ saved?: boolean; cancelled?: boolean; path?: string; error?: string }>;
            };
          };
        }
      ).pywebview?.api?.save_post_file;

      if (pySavePost) {
        const fileTypes =
          opts.format === 'stl'
            ? ['STL Binary (*.stl)', 'All files (*.*)']
            : opts.format === 'obj'
              ? ['Wavefront OBJ (*.obj)', 'All files (*.*)']
              : ['3MF Project (*.3mf)', 'All files (*.*)'];
        const saveRes = await pySavePost(
          `${API_BASE_URL}/export-selection`,
          JSON.stringify(exportPayload),
          suggestedFilename,
          fileTypes,
        );
        if (saveRes?.error) {
          throw new Error(saveRes.error);
        }
        if (saveRes?.saved && saveRes.path) {
          setAutoOrientMsg(`Exportado en: ${saveRes.path}`);
        }
        return;
      }

      const { blob, filename } = await exportSelection(exportPayload);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setAutoOrientMsg(`Exportado: ${filename}`);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : 'Error al exportar la selección.',
      );
    } finally {
      setIsExportingSelection(false);
    }
  };

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-950 text-slate-100">
      <GlobalProcessingOverlay
        active={projectLoadState.active}
        mode="project_load"
        printerName={activeProjectTitle || stlFile?.name || 'Nikk Slicer'}
        controlledProgress={projectLoadState.progress}
        controlledSubtitle={projectLoadState.subtitle}
      />
      {isLoadingExternalFile && (
        <div className="fixed inset-0 z-[9995] flex flex-col items-center justify-center bg-slate-950/90 backdrop-blur-md">
          <div className="h-12 w-12 animate-spin rounded-full border-4 border-cyan-400/25 border-t-cyan-400" />
          <p className="mt-4 text-sm font-semibold text-white">
            Abriendo {isLoadingExternalFile}...
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Cargando modelo 3D en Nikk Slicer
          </p>
        </div>
      )}
      {isDraggingFile && (
        <div className="pointer-events-none fixed inset-4 z-[9990] flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-cyan-400 bg-slate-950/75 backdrop-blur-sm">
          <Box className="mb-3 h-12 w-12 text-cyan-400" />
          <p className="text-base font-bold text-white">
            {stlFile || meshId || sceneObjects.length > 0
              ? 'Soltar para agregar al plato actual'
              : 'Suelta tu modelo (.3MF, .STL, .GLB, .OBJ, .AMF, .STEP, .ZIP) para abrirlo'}
          </p>
          <p className="mt-1 text-xs text-cyan-200/80">
            {stlFile || meshId || sceneObjects.length > 0
              ? 'Se posicionará automáticamente sin colisionar con las piezas existentes'
              : 'Se cargará automáticamente en el Laminador'}
          </p>
        </div>
      )}
      <input
        ref={importInputRef}
        type="file"
        multiple
        accept=".3mf,.stl,.glb,.gltf,.obj,.amf,.step,.stp,.zip"
        className="hidden"
        onChange={(e) => {
          const picked = Array.from(e.target.files ?? []);
          e.target.value = '';
          if (picked.length > 0) {
            void handleImportFilesToPlate(picked);
          }
        }}
      />
      {/* Cabecera con acento de color por ventana, pestañas de proyectos abiertos y navegación */}
      <header
        style={{
          borderTop: `2px solid ${windowAccent.hex}`,
          backgroundImage: `linear-gradient(90deg, ${windowAccent.hex}1a 0%, rgba(15, 23, 42, 0.72) 45%, rgba(15, 23, 42, 0.72) 100%)`,
        }}
        className="z-20 flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-900/70 px-6 py-2.5 backdrop-blur"
      >
        <div className="flex flex-wrap items-center gap-3">
          <img
            src="/nikk-logo.jpg"
            alt="Nikk Slider Logo"
            style={{ boxShadow: `0 0 0 1px ${windowAccent.hex}80` }}
            className="h-10 w-10 rounded-xl object-cover shadow-md"
          />
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-bold tracking-tight text-slate-100">
                Nikk Slider
              </h1>
              <span
                style={{
                  borderColor: `${windowAccent.hex}66`,
                  backgroundColor: `${windowAccent.hex}1f`,
                  color: windowAccent.hex,
                }}
                className="rounded-full border px-2 py-0.5 text-[10px] font-semibold"
              >
                {activeProjectTitle || windowAccent.name}
              </span>
              {(stlFile || meshId || activeProjectId) && (
                <button
                  type="button"
                  onClick={() =>
                    window.dispatchEvent(new CustomEvent('nikk:menu-close-project'))
                  }
                  title={t.header.closeProjectTitle}
                  className="flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[10px] font-semibold text-rose-200 transition hover:border-rose-400 hover:bg-rose-500/20"
                >
                  <X className="h-3 w-3" />
                  <span>{t.header.closeProject}</span>
                </button>
              )}
            </div>
            <p className="text-[11px] text-slate-400">
              Laminador Unificado · Granja FDM de {printers.length || 6} Impresoras
            </p>
          </div>

          {/* Conmutador rápido de ventanas/proyectos abiertos */}
          <div className="flex flex-wrap items-center gap-1 rounded-xl border border-slate-800 bg-slate-950/80 p-1">
            {Object.values(openWindows).map((winInfo) => {
              const isCurrent = winInfo.windowId === windowSessionId;
              return (
                <button
                  key={winInfo.windowId}
                  type="button"
                  onClick={() => {
                    if (isCurrent) return;
                    const pyApi = (
                      window as unknown as {
                        pywebview?: {
                          api?: { focus_window_by_id?: (id: string) => void };
                        };
                      }
                    ).pywebview?.api;
                    pyApi?.focus_window_by_id?.(winInfo.windowId);
                    if (typeof BroadcastChannel !== 'undefined') {
                      const ch = new BroadcastChannel('nikk_slicer_windows');
                      ch.postMessage({ type: 'focus', targetWindowId: winInfo.windowId });
                      ch.close();
                    }
                  }}
                  title={isCurrent ? 'Ventana actual' : `Cambiar a: ${winInfo.title}`}
                  className={`flex max-w-[160px] items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium transition ${isCurrent
                    ? 'bg-slate-800 text-white shadow-sm'
                    : 'text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                >
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: winInfo.color }}
                  />
                  <span className="truncate">{winInfo.title}</span>
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => {
                const pyApi = (
                  window as unknown as {
                    pywebview?: { api?: { open_new_window?: (pid?: string | null) => void } };
                  }
                ).pywebview?.api;
                if (pyApi?.open_new_window) {
                  pyApi.open_new_window(null);
                } else {
                  const wsid = Math.random().toString(36).slice(2, 10);
                  window.open(`/?window_session_id=${wsid}`, '_blank');
                }
              }}
              title="Nueva ventana independiente (Cmd+N)"
              className="flex h-6 w-6 items-center justify-center rounded-lg border border-slate-700/70 bg-slate-900 text-slate-300 hover:border-cyan-500/60 hover:text-cyan-200"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <nav className="flex items-center gap-1 rounded-xl border border-slate-800 bg-slate-950/90 p-1">
          <button
            type="button"
            onClick={() => setActiveTab('wizard')}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${activeTab === 'wizard'
              ? 'bg-cyan-500/20 text-cyan-200'
              : 'text-slate-400 hover:text-slate-200'
              }`}
          >
            <Sliders className="h-3.5 w-3.5" />
            {t.header.wizard}
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('monitor')}
            className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${activeTab === 'monitor'
              ? 'bg-emerald-500/20 text-emerald-200'
              : 'text-slate-400 hover:text-slate-200'
              }`}
          >
            <Activity className="h-3.5 w-3.5" />
            {t.header.liveMonitor} ({printers.filter((p) => p.show_in_monitor !== false).length} {t.header.machines})
          </button>
        </nav>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 rounded-xl border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => undoSession()}
              disabled={!canUndo}
              title={`Deshacer (Ctrl+Z / Cmd+Z)${undoCount > 0 ? ` · ${undoCount}` : ''}`}
              className="flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-slate-200 transition hover:bg-slate-800 hover:text-cyan-300 disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Undo2 className="h-3.5 w-3.5" />
              {undoCount > 0 && <span className="font-mono text-[10px] text-cyan-300">{undoCount}</span>}
            </button>
            <button
              type="button"
              onClick={() => redoSession()}
              disabled={!canRedo}
              title={`Rehacer (Ctrl+R / Cmd+Y)${redoCount > 0 ? ` · ${redoCount}` : ''}`}
              className="flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-slate-200 transition hover:bg-slate-800 hover:text-emerald-300 disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Redo2 className="h-3.5 w-3.5" />
              {redoCount > 0 && <span className="font-mono text-[10px] text-emerald-300">{redoCount}</span>}
            </button>
          </div>
          <div className="hidden items-center gap-2 rounded-full border border-slate-800 bg-slate-950 px-3 py-1 text-xs text-slate-300 sm:flex">
            <Cpu className="h-3.5 w-3.5 text-emerald-400" />
            <span className="font-mono text-emerald-400">127.0.0.1:8000</span>
          </div>
          <button
            type="button"
            onClick={() => setQuoteCalculatorOpen(true)}
            title={t.header.quoteTitle}
            className="flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200 hover:border-amber-400"
          >
            <Calculator className="h-3.5 w-3.5 text-amber-400" />
            {t.header.quote}
          </button>
          <button
            type="button"
            onClick={() => setTimelapseModalOpen(true)}
            title="Ver timelapses locales (en proceso y finalizados)"
            className="flex items-center gap-1.5 rounded-xl border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:border-cyan-400"
          >
            <Video className="h-3.5 w-3.5 text-cyan-400" />
            <span>Timelapse</span>
            {activeTimelapseCount > 0 && (
              <span className="flex items-center gap-1 rounded-full bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-bold text-rose-300">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-rose-500" />
                {activeTimelapseCount}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setJournalOpen(true)}
            title={t.header.journalTitle}
            className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-amber-500/60"
          >
            <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
            {t.header.journal}
          </button>
          <button
            type="button"
            onClick={() => setSystemSetupOpen(true)}
            title={t.header.envMcpTitle}
            className="flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:border-emerald-400"
          >
            <Server className="h-3.5 w-3.5 text-emerald-400" />
            {t.header.envMcp}
          </button>
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title={t.header.settingsTitle}
            className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-500/60"
          >
            <Settings className="h-3.5 w-3.5 text-cyan-400" />
            {t.header.settings}
          </button>
          <button
            type="button"
            onClick={toggleLang}
            title={t.header.languageTitle}
            className="flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-semibold text-slate-200 transition hover:border-cyan-500/60 hover:text-cyan-200"
          >
            <Globe className="h-3.5 w-3.5 text-cyan-400" />
            <span>{lang === 'es' ? 'ES | EN' : 'EN | ES'}</span>
          </button>
        </div>
      </header>

      {/* Contenido principal según pestaña activa */}
      {activeTab === 'wizard' ? (
        <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-hidden p-4 lg:grid-cols-[420px_1fr] lg:grid-rows-[minmax(0,1fr)]">
          <SlicerWizard
            printers={printers}
            volumetricLimits={volumetricLimits}
            highSpeedVolumetricLimits={highSpeedVolumetricLimits}
            selectedPrinterId={selectedPrinterId}
            onSelectPrinter={handleSelectPrinter}
            onOpenAddPrinter={() => setAddPrinterOpen(true)}
            onDeletePrinter={(id) => {
              void deleteUserPrinter(id).then(() => refreshCatalog());
            }}
            stlFile={stlFile}
            onSelectStl={handleSelectStl}
            analysis={analysis}
            isAnalyzing={isAnalyzing}
            material={material}
            onChangeMaterial={handleChangeMaterial}
            materialVariant={materialVariant}
            onChangeMaterialVariant={handleChangeMaterialVariant}
            nozzleDiameter={nozzleDiameter}
            onChangeNozzleDiameter={handleChangeNozzleDiameter}
            highSpeedFilament={highSpeedFilament}
            onToggleHighSpeedFilament={setHighSpeedFilament}
            lithophaneMode={lithophaneMode}
            onToggleLithophaneMode={handleToggleLithophaneMode}
            spoolMinTemp={spoolMinTemp}
            onChangeSpoolMinTemp={setSpoolMinTemp}
            spoolMaxTemp={spoolMaxTemp}
            onChangeSpoolMaxTemp={setSpoolMaxTemp}
            nozzleTempInitial={nozzleTempInitial}
            onChangeNozzleTempInitial={setNozzleTempInitial}
            nozzleTemp={nozzleTemp}
            onChangeNozzleTemp={setNozzleTemp}
            bedTemp={bedTemp}
            onChangeBedTemp={setBedTemp}
            supports={supports}
            onToggleSupports={(val) => {
              setSupports(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0 ? { ...prev, enable_support: val } : prev,
              );
            }}
            supportType={supportType}
            onChangeSupportType={(val) => {
              setSupportType(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0 ? { ...prev, support_type: val } : prev,
              );
            }}
            supportStyle={supportStyle}
            onChangeSupportStyle={(val) => {
              setSupportStyle(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0 ? { ...prev, support_style: val } : prev,
              );
            }}
            supportOnBuildPlateOnly={supportOnBuildPlateOnly}
            onChangeSupportOnBuildPlateOnly={(val) => {
              setSupportOnBuildPlateOnly(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0 ? { ...prev, support_on_build_plate_only: val } : prev,
              );
            }}
            supportZDistance={supportZDistance}
            onChangeSupportZDistance={setSupportZDistance}
            supportXyDistance={supportXyDistance}
            onChangeSupportXyDistance={setSupportXyDistance}
            adhesionType={adhesionType}
            onChangeAdhesionType={(val) => {
              setAdhesionType(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0
                  ? {
                      ...prev,
                      brim_type: val === 'brim' ? 'outer_only' : 'no_brim',
                      raft_layers: val === 'raft' ? 2 : 0,
                    }
                  : prev,
              );
            }}
            brimWidthMm={brimWidthMm}
            onChangeBrimWidthMm={(val) => {
              setBrimWidthMm(val);
              setRecipeOverrides((prev) =>
                Object.keys(prev).length > 0 ? { ...prev, brim_width: val } : prev,
              );
            }}
            adhesionLabel={adhesionLabel}
            primeTowerEnabled={primeTowerEnabled}
            onTogglePrimeTower={(en) => {
              setPrimeTowerEnabled(en);
              setPrimeTowerReason(
                en
                  ? 'Activada (≥45 mm) + Anclaje Reforzado + Purga en Relleno (manual)'
                  : 'Torre de Purga: Desactivada (Ahorro 4 cabezales · manual)',
              );
            }}
            primeTowerReason={primeTowerReason}
            primeTowerBrimWidthMm={primeTowerBrimOverride}
            onChangePrimeTowerBrimWidthMm={setPrimeTowerBrimOverride}
            qualityPreset={qualityPreset}
            onChangePreset={setQualityPreset}
            specializedProfileId={specializedProfileId}
            onSelectDynamicProfile={handleSelectDynamicProfile}
            isOptimizingAI={isOptimizingAI}
            aiReasoning={aiReasoning}
            aiProvider={aiProvider}
            onAISupportOrient={handleAISupportOrient}
            isOptimizingSupportAI={isOptimizingSupportAI}
            aiSupportStatus={aiSupportStatus}
            onAnalyzeModelAI={(prio?: AIPriorityMode, notes?: string) => {
              void handleAnalyzeModelAI(undefined, prio, notes);
            }}
            isAnalyzingAI={isAnalyzingAI}
            aiAnalysisResult={aiAnalysisResult}
            aiPriority={aiPriority}
            onChangeAiPriority={setAiPriority}
            aiPreviewSelectedId={aiPreviewSelectedId}
            aiPreviewChanges={aiPreviewChanges}
            canRestoreBeforeAi={Boolean(beforeAiSnapshot)}
            onPreviewAiOption={(
              presetId: string,
              userNotes?: string,
              targetLayerHeight?: number,
              optionId?: string,
              qualityOverrides?: string[],
            ) => void handlePreviewAiOption(presetId, userNotes, targetLayerHeight, optionId, qualityOverrides)}
            onResliceSelectedAiOption={() => void handleResliceSelectedAiOption()}
            onRestoreBeforeAiPreview={handleRestoreBeforeAiPreview}
            aiQualityOverrides={aiQualityOverrides}
            onToggleAiQualityOverride={(ovId: string) => {
              setAiQualityOverrides((prev) =>
                prev.includes(ovId) ? prev.filter((x) => x !== ovId) : [...prev, ovId],
              );
            }}
            onClearAiQualityOverrides={() => setAiQualityOverrides([])}
            onOptimizeSliceWithAI={handleOptimizeSliceWithAI}
            onResliceWithAiOverrides={() => void handleResliceWithAiOverrides()}
            isOptimizingSliceAI={isOptimizingSliceAI}
            aiOptimizeComparison={aiOptimizeComparison}
            canRollbackInitialSlice={Boolean(initialSliceSnapshot)}
            onRollbackToInitialSlice={handleRollbackToInitialSlice}
            onRollbackToUnsliced={handleRollbackToUnsliced}
            layerHeightOverride={layerHeightOverride}
            outerWallSpeedOverride={outerWallSpeedOverride}
            aiStrategyLabel={aiStrategyLabel}
            savedProjects={savedProjects}
            isLoadingProjects={isLoadingProjects}
            onRefreshSavedProjects={refreshSavedProjects}
            onLoadSavedProject={handleLoadSavedProject}
            onApplyDefectCorrection={handleApplyDefectCorrection}
            onSlice={() => void handleSlice()}
            onCancelSlice={handleCancelSlice}
            isSlicing={isSlicing}
            sliceResult={sliceResult}
            slicedProfileSnapshot={sliceResult?.sliced_profile_snapshot ?? slicedProfileSnapshot}
            infillDensityOverride={infillDensityOverride}
            onChangeInfillDensityOverride={setInfillDensityOverride}
            profileDrawerOpen={profileDrawerOpen}
            onSetProfileDrawerOpen={setProfileDrawerOpen}
            onApplyProfileAndReslice={(ov) => handleSlice(ov)}
            plates={plates}
            activePlateId={activePlateId}
            onCopyProfileToOtherPlates={handleCopyProfileToOtherPlates}
            activeArchetype={activeArchetype}
            availableRecipes={availableRecipes}
            onSelectArchetype={(recipe) => {
              const isFixedOrient =
                recipe.archetype === 'LITHOPHANE' || recipe.archetype === 'VASE_SPIRAL';
              applyArchetypeRecipeToActivePlate(recipe, { applyRotation: isFixedOrient });
              void autoPrepareAfterArchetype(recipe);
            }}
            onMarkManualOverride={(key) => {
              setManualOverrides((prev) => (prev.includes(key) ? prev : [...prev, key]));
            }}
            errorMsg={errorMsg}
            detectedVolumes={printersConfig?.detected_volumes ?? []}
            configuredSdVolume={configuredSdVolume}
            enableTimelapse={enableTimelapse}
            onToggleEnableTimelapse={(nextVal) => {
              setEnableTimelapse(nextVal);
              const curPrinter = printersConfig?.printers?.[selectedPrinterId];
              if (
                curPrinter?.protocol === 'flashforge_lan' ||
                selectedPrinterId.startsWith('creator5_pro')
              ) {
                void armLocalTimelapse(selectedPrinterId, nextVal).catch(() => { });
              }
            }}
            autoLeveling={autoLeveling}
            onToggleAutoLeveling={setAutoLeveling}
            fuzzySkin={fuzzySkin}
            onChangeFuzzySkin={setFuzzySkin}
            fuzzySkinMode={fuzzySkinMode}
            onChangeFuzzySkinMode={setFuzzySkinMode}
            fuzzySkinThickness={fuzzySkinThickness}
            onChangeFuzzySkinThickness={setFuzzySkinThickness}
            fuzzySkinPointDistance={fuzzySkinPointDistance}
            onChangeFuzzySkinPointDistance={setFuzzySkinPointDistance}
            slicingMode={slicingMode}
            onChangeSlicingMode={setSlicingMode}
            printSequence={printSequence}
            onChangePrintSequence={setPrintSequence}
            printOrder={printOrder}
            onChangePrintOrder={setPrintOrder}
            spiralMode={spiralMode}
            onChangeSpiralMode={setSpiralMode}
            onSendToPrinter={handleSendToPrinter}
            uploadActionMode={uploadActionMode}
            liveUploadProgress={liveUploadProgress}
            onCancelUpload={handleCancelUpload}
            onQuickProbe={() => quickProbePrinter(selectedPrinterId)}
            sendPrintMsg={sendPrintMsg}
            extrudersConfig={extrudersConfig}
            onChangeExtrudersConfig={setExtrudersConfig}
            modelExtruder={modelExtruder}
            onChangeModelExtruder={setModelExtruder}
            supportExtruder={supportExtruder}
            onChangeSupportExtruder={setSupportExtruder}
            zColorRanges={zColorRanges}
            onChangeZColorRanges={setZColorRanges}
            partExtruderMap={partExtruderMap}
            onChangePartExtruderMap={setPartExtruderMap}
            chamberTempTarget={chamberTempTarget}
            onChangeChamberTempTarget={setChamberTempTarget}
            layerPauses={layerPauses}
            onAddLayerPause={handleAddLayerPause}
            onRemoveLayerPause={handleRemoveLayerPause}
            recentProjects={recentProjects}
            onLoadFullProject={handleLoadFullProject}
            onOpenProjectNewWindow={handleOpenProjectNewWindow}
            onDeleteFullProject={handleDeleteFullProject}
            externalProjectsOpen={externalProjectsOpen}
            onChangeExternalProjectsOpen={setExternalProjectsOpen}
            sceneObjects={sceneObjects}
            selectedObjectIds={selectedObjectIds}
            onSelectObjects={(ids) => {
              setSelectedObjectIds(ids);
              if (ids.length === 1) {
                const targetObj = sceneObjects.find((o) => o.object_id === ids[0]);
                const targetPid = targetObj?.plate_id || 'plate_1';
                if (
                  targetObj &&
                  targetPid !== 'outside' &&
                  targetPid !== activePlateIdRef.current &&
                  platesRef.current.some((p) => p.id === targetPid)
                ) {
                  handleSelectPlate(targetPid);
                }
              }
            }}
            onChangeSceneObjects={handleChangeSceneObjects}
            instances={transform.instances}
            onChangeInstances={(next) =>
              handleChangeTransform({ ...transform, instances: next })
            }
          />

          <Viewport3D
            printer={activePrinter}
            stlFile={stlFile}
            meshId={meshId}
            fitsInVolume={analysis ? analysis.fits_in_volume : true}
            recommendedScalePercent={analysis?.recommended_scale_percent ?? 100}
            modelTriangleCount={analysis?.triangle_count ?? 0}
            transform={transform}
            onChangeTransform={handleChangeTransform}
            onAutoOrient={handleAutoOrient}
            isAutoOrienting={isAutoOrienting}
            orientationsAttempt={orientationsAttempt}
            orientationsError={orientationsError}
            onCancelOrientations={handleCancelAutoOrient}
            onDismissOrientationsError={() => setOrientationsError(null)}
            autoOrientMessage={autoOrientMsg}
            orientationsData={orientationsData}
            selectedOrientationId={selectedOrientationId}
            onSelectOrientation={handleSelectOrientation}
            onCloseOrientations={() => setOrientationsData(null)}
            {...(false
              ? {
                  onAnalyzeSupportsAI: handleAnalyzeSupportsAI,
                  isAnalyzingSupportsAI,
                  supportsAIData,
                  supportsAIError,
                  supportsPreviewMode,
                  onChangeSupportsPreviewMode: (nextMode: 'tree' | 'normal') => {
                    setSupportsPreviewMode(nextMode);
                    setSupportsPreviewStyle(nextMode === 'normal' ? 'snug' : 'organic');
                  },
                  supportsPreviewStyle,
                  onChangeSupportsPreviewStyle: setSupportsPreviewStyle,
                  supportsPreviewVisible,
                  onToggleSupportsPreviewVisible: () =>
                    setSupportsPreviewVisible((prev) => !prev),
                  onApplySupportsAI: handleApplySupportsAI,
                  onCloseSupportsAI: () => setSupportsAIData(null),
                  onDismissSupportsAIError: () => setSupportsAIError(null),
                }
              : {})}
            onAutoArrange={handleAutoArrange}
            isAutoArranging={isAutoArranging}
            hasSlicedProfile={Boolean(sliceResult?.sliced_profile_snapshot ?? slicedProfileSnapshot)}
            onOpenProfileInspector={() => setProfileDrawerOpen(true)}
            onOpenQuoteCalculator={() => setQuoteCalculatorOpen(true)}
            supportBlockers={supportBlockers}
            onChangeSupportBlockers={setSupportBlockers}
            onFetchLayOnFaces={handleFetchLayOnFaces}
            onCutMesh={handleCutMesh}
            isCuttingMesh={isCuttingMesh}
            layerPauses={layerPauses}
            onAddLayerPause={handleAddLayerPause}
            onRemoveLayerPause={handleRemoveLayerPause}
            sceneObjects={sceneObjects}
            selectedObjectIds={selectedObjectIds}
            onSelectObjects={(ids) => {
              setSelectedObjectIds(ids);
              if (ids.length === 1) {
                const targetObj = sceneObjects.find((o) => o.object_id === ids[0]);
                const targetPid = targetObj?.plate_id || 'plate_1';
                if (
                  targetObj &&
                  targetPid !== 'outside' &&
                  targetPid !== activePlateIdRef.current &&
                  platesRef.current.some((p) => p.id === targetPid)
                ) {
                  handleSelectPlate(targetPid);
                }
              }
            }}
            onChangeSceneObjects={handleChangeSceneObjects}
            onSplitObjects={handleSplitObjects}
            onMergeObjects={handleMergeObjects}
            onSplitSceneObject={handleSplitSingleObject}
            onMergeSceneObjects={handleMergeSelectedObjects}
            isSplittingObjects={isSplittingObjects}
            onImportModels={triggerImportModelsPicker}
            isImportingModels={isImportingModels}
            plates={plates}
            activePlateId={activePlateId}
            onAddPlate={handleAddPlate}
            onSelectPlate={handleSelectPlate}
            onDeletePlate={handleDeletePlate}
            onToggleLockPlate={handleToggleLockPlate}
            onMoveObjectToPlate={handleMoveObjectToPlate}
            onSliceActivePlate={handleSliceActivePlate}
            isSlicing={isSlicing}
            extruderColors={
              activeProfileId === 'creator5_pro'
                ? [0, 1, 2, 3].map(
                  (slotIdx) => extrudersConfig[slotIdx]?.color_hex ?? '#ffffff',
                )
                : undefined
            }
            multimaterialParts={analysis?.multimaterial_parts}
            partExtruderMap={partExtruderMap}
            gcodeText={gcodeText}
            slicedEstimatedTimeSec={sliceResult?.estimated_time_seconds ?? null}
            forceViewModeSignal={forceViewModeSignal}
            isAnalyzing={isAnalyzing}
            onExportSelection={handleExportSelection}
            isExporting={isExportingSelection}
            onOpenProjects={() => setExternalProjectsOpen(true)}
          />
        </main>
      ) : (
        <main className="min-h-0 flex-1 overflow-hidden">
          <FarmDashboard />
        </main>
      )}

      <footer className="z-10 flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-800/70 bg-slate-900/75 px-6 py-1.5 text-[11px] text-slate-400">
        <span className="font-medium text-slate-300">
          Nikk Slider · Control y Laminado FDM
        </span>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>
            Creador:{' '}
            <strong className="font-semibold text-cyan-300">
              Niklauss Mauricio Quintero
            </strong>
          </span>
          <a
            href="mailto:niklaussmauricio@gmal.com"
            className="text-slate-300 underline-offset-2 hover:text-cyan-300 hover:underline"
          >
            niklaussmauricio@gmal.com
          </a>
          <a
            href="https://wa.me/573187244914"
            target="_blank"
            rel="noreferrer"
            className="font-mono text-emerald-300 underline-offset-2 hover:underline"
          >
            WhatsApp: 3187244914
          </a>
          <a
            href="https://github.com/alzheimeer"
            target="_blank"
            rel="noreferrer"
            className="text-slate-300 underline-offset-2 hover:text-cyan-300 hover:underline"
          >
            GitHub: alzheimeer
          </a>
        </div>
      </footer>

      <PrinterSettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        machineProfiles={machineProfiles}
        onOpenAddCatalog={() => setAddPrinterOpen(true)}
        onSaved={(cfg) => {
          setPrintersConfig(cfg);
          void refreshCatalog();
        }}
      />

      <AddPrinterModal
        open={addPrinterOpen}
        onClose={() => setAddPrinterOpen(false)}
        onAdded={(newPrinterId) => {
          void refreshCatalog().then(() => {
            handleSelectPrinter(newPrinterId);
          });
        }}
      />

      <ErrorJournalModal
        open={journalOpen}
        onClose={() => setJournalOpen(false)}
      />

      <SystemSetupModal
        open={systemSetupOpen}
        onClose={() => setSystemSetupOpen(false)}
      />

      <TimelapseModal
        open={timelapseModalOpen}
        onClose={() => setTimelapseModalOpen(false)}
        onActiveCountChange={setActiveTimelapseCount}
      />

      <QuoteCalculatorModal
        open={quoteCalculatorOpen}
        onClose={() => setQuoteCalculatorOpen(false)}
        initialData={{
          modelName: stlFile?.name,
          printerProfileId: activeProfileId,
          printerName: activePrinter?.display_name || selectedPrinterId,
          material,
          ...(sliceResult
            ? (() => {
              const hMatch = /(\d+)\s*h/i.exec(sliceResult.estimated_time || '');
              const mMatch = /(\d+)\s*m/i.exec(sliceResult.estimated_time || '');
              return {
                hours: hMatch ? Number(hMatch[1]) : 0,
                minutes: mMatch ? Number(mMatch[1]) : 0,
                grams: sliceResult.filament_grams,
                filamentBySlot: sliceResult.filament_by_slot,
              };
            })()
            : {}),
        }}
      />

      <SuggestedRecipeModal
        open={suggestedRecipeModal.open}
        initialRecipe={suggestedRecipeModal.initialRecipe}
        availableRecipes={availableRecipes}
        currentProfileValues={buildCurrentProfileValuesForRecipe()}
        onApplyRecipe={(recipe) => {
          const isFixedOrient =
            recipe.archetype === 'LITHOPHANE' || recipe.archetype === 'VASE_SPIRAL';
          applyArchetypeRecipeToActivePlate(recipe, { applyRotation: isFixedOrient });
          setSuggestedRecipeModal({ open: false, initialRecipe: null });
          void autoPrepareAfterArchetype(recipe);
        }}
        onKeepProfile={() => {
          setSuggestedRecipeModal({ open: false, initialRecipe: null });
        }}
      />

      {pendingRestoreSession && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-3 rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl">
            <div className="space-y-1">
              <h2 className="text-sm font-semibold text-slate-100">
                {t.startup.title}
              </h2>
              <p className="text-xs text-slate-400">
                {t.startup.subtitle}
              </p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 text-xs">
              <p className="truncate font-semibold text-cyan-200" title={pendingRestoreSession.file_name}>
                {pendingRestoreSession.file_name}
              </p>
              <p className="mt-0.5 font-mono text-[10px] text-slate-400">
                {t.startup.printerLabel} {pendingRestoreSession.printer_id || selectedPrinterId}
                {pendingRestoreSession.saved_at
                  ? ` · ${new Date(pendingRestoreSession.saved_at).toLocaleString()}`
                  : ''}
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={isRestoringSession}
                onClick={() => {
                  setPendingRestoreSession(null);
                  void clearLastSession().catch(() => { });
                  setExternalProjectsOpen(true);
                }}
                className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:border-cyan-500/60 hover:bg-slate-800 disabled:opacity-40"
              >
                <FolderOpen className="h-3.5 w-3.5 text-cyan-400" />
                {t.startup.openProject}
              </button>
              <button
                type="button"
                disabled={isRestoringSession}
                onClick={() => {
                  setPendingRestoreSession(null);
                  void clearLastSession().catch(() => { });
                }}
                className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800 disabled:opacity-40"
              >
                {t.startup.newProject}
              </button>
              <button
                type="button"
                disabled={isRestoringSession}
                onClick={async () => {
                  const sess = pendingRestoreSession;
                  setIsRestoringSession(true);
                  setProjectLoadState({
                    active: true,
                    progress: 20,
                    subtitle: t.projectLoading.step1,
                  });
                  try {
                    const restoredPlates =
                      Array.isArray(sess.plates) && sess.plates.length > 0
                        ? sess.plates
                        : [
                            {
                              id: 'plate_1',
                              index: 1,
                              name: `${t.step2.plateLabel} 01`,
                              center_offset: [0, 0] as [number, number],
                              locked: false,
                            },
                          ];
                    const restoredActivePlateId =
                      typeof sess.active_plate_id === 'string' &&
                      restoredPlates.some((p) => p.id === sess.active_plate_id)
                        ? sess.active_plate_id
                        : restoredPlates[0].id;
                    const activePlateProf = restoredPlates.find(
                      (p) => p.id === restoredActivePlateId,
                    )?.profile;

                    const targetPrinter = sess.printer_id || selectedPrinterId;
                    const targetMaterial = (
                      sess.material ?? activePlateProf?.material ?? material
                    ) as MaterialType;
                    skipNextAutoAuditRef.current = true;
                    aiAuditSeqRef.current += 1;
                    prevPrinterForRecipesRef.current = targetPrinter;
                    prevMaterialForRecipesRef.current = targetMaterial;

                    if (sess.printer_id) {
                      setSelectedPrinterId(sess.printer_id);
                    }
                    setMaterial(targetMaterial);

                    const nextTx = sess.transform ?? DEFAULT_TRANSFORM;
                    setTransform(nextTx);
                    if (sess.part_extruder_map) setPartExtruderMap(sess.part_extruder_map);
                    if (sess.z_color_ranges) setZColorRanges(sess.z_color_ranges);
                    if (typeof sess.supports === 'boolean') setSupports(sess.supports);
                    if (sess.support_type) setSupportType(sess.support_type);
                    const effSupportStyle =
                      sess.support_style ?? activePlateProf?.support_style;
                    if (effSupportStyle) {
                      setSupportStyle(effSupportStyle as typeof supportStyle);
                    }
                    if (typeof sess.support_on_build_plate_only === 'boolean') {
                      setSupportOnBuildPlateOnly(sess.support_on_build_plate_only);
                    }
                    if (typeof sess.support_z_distance === 'number') {
                      setSupportZDistance(sess.support_z_distance);
                    }
                    if (typeof sess.support_xy_distance === 'number') {
                      setSupportXyDistance(sess.support_xy_distance);
                    }
                    if (sess.adhesion_type) setAdhesionType(sess.adhesion_type);
                    if (typeof sess.brim_width_mm === 'number') {
                      setBrimWidthMm(sess.brim_width_mm);
                    }
                    const effLh =
                      sess.layer_height_override !== undefined
                        ? sess.layer_height_override
                        : (activePlateProf?.layer_height ?? null);
                    setLayerHeightOverride(effLh);
                    const effOuterSpd =
                      sess.outer_wall_speed_override !== undefined
                        ? sess.outer_wall_speed_override
                        : (activePlateProf?.outer_wall_speed ?? null);
                    setOuterWallSpeedOverride(effOuterSpd);
                    const effInfill =
                      sess.infill_density_override !== undefined
                        ? sess.infill_density_override
                        : (activePlateProf?.infill_density ?? null);
                    setInfillDensityOverride(effInfill);
                    const effSpiral =
                      sess.spiral_mode ?? activePlateProf?.spiral_mode ?? false;
                    setSpiralMode(Boolean(effSpiral));
                    const effSeq =
                      sess.print_sequence ?? activePlateProf?.print_sequence;
                    if (effSeq === 'by layer' || effSeq === 'by object') {
                      setPrintSequence(effSeq);
                    }
                    const effArch =
                      sess.archetype ?? activePlateProf?.archetype ?? 'GENERAL';
                    activeArchetypeRef.current = effArch;
                    setActiveArchetype(effArch);
                    const effRecipeOv =
                      sess.recipe_overrides ?? activePlateProf?.recipe_overrides ?? {};
                    setRecipeOverrides({ ...effRecipeOv });
                    const effManualOv =
                      sess.manual_overrides ?? activePlateProf?.manual_overrides ?? [];
                    setManualOverrides([...effManualOv]);

                    if (sess.active_project_id) {
                      setActiveProjectId(sess.active_project_id);
                      activeProjectIdRef.current = sess.active_project_id;
                    }
                    if (sess.active_project_title) {
                      setActiveProjectTitle(sess.active_project_title);
                    }

                    setProjectLoadState({
                      active: true,
                      progress: 55,
                      subtitle: t.projectLoading.step2,
                    });
                    platesRef.current = restoredPlates;
                    activePlateIdRef.current = restoredActivePlateId;
                    setPlates(restoredPlates);
                    setActivePlateId(restoredActivePlateId);

                    const restoredFile = await fetchCachedMeshFile(sess.mesh_id, sess.file_name);
                    setStlFile(restoredFile);
                    setMeshId(sess.mesh_id);
                    setSliceResult(null);
                    setGcodeText(null);
                    setPendingRestoreSession(null);
                    if (Array.isArray(sess.scene_objects) && sess.scene_objects.length > 0) {
                      setSceneObjects(sess.scene_objects);
                      if (Array.isArray(sess.selected_object_ids)) {
                        setSelectedObjectIds(sess.selected_object_ids);
                      }
                    }
                    await runAnalysis(targetPrinter, nextTx, {
                      cachedMeshId: sess.mesh_id,
                      preserveUserSettings: true,
                      sceneObjectsOverride:
                        Array.isArray(sess.scene_objects) && sess.scene_objects.length > 0
                          ? sess.scene_objects
                          : undefined,
                      platesOverride: restoredPlates,
                      activePlateIdOverride: restoredActivePlateId,
                    });
                    setProjectLoadState({
                      active: true,
                      progress: 85,
                      subtitle: t.projectLoading.step3,
                    });
                    if (sess.part_extruder_map) setPartExtruderMap(sess.part_extruder_map);
                    if (Array.isArray(sess.support_blockers)) setSupportBlockers(sess.support_blockers);
                    if (Array.isArray(sess.scene_objects) && sess.scene_objects.length > 0) {
                      setSceneObjects(sess.scene_objects);
                      if (Array.isArray(sess.selected_object_ids)) {
                        setSelectedObjectIds(sess.selected_object_ids);
                      }
                    }
                    setProjectLoadState({
                      active: true,
                      progress: 100,
                      subtitle: t.projectLoading.step4,
                    });
                  } catch (err: unknown) {
                    setPendingRestoreSession(null);
                    setErrorMsg(
                      err instanceof Error
                        ? `No se pudo restaurar el último modelo: ${err.message}`
                        : 'No se pudo restaurar el último modelo.',
                    );
                  } finally {
                    setIsRestoringSession(false);
                    setProjectLoadState((prev) => ({ ...prev, active: false }));
                  }
                }}
                className="rounded-xl bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
              >
                {isRestoringSession ? '...' : t.startup.openLastProject}
              </button>
            </div>
          </div>
        </div>
      )}
      {projectToast && (
        <div className="fixed bottom-4 right-4 z-50 rounded-xl border border-emerald-500/45 bg-slate-900/95 px-3.5 py-2 text-xs font-semibold text-emerald-200 shadow-2xl backdrop-blur">
          {projectToast}
        </div>
      )}
    </div>
  );
}

export default App;
