import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useThree, type ThreeEvent } from '@react-three/fiber';
import { Grid, OrbitControls, TransformControls } from '@react-three/drei';
import * as THREE from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { ThreeMFLoader } from 'three/examples/jsm/loaders/3MFLoader.js';
import { toCreasedNormals } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { applyPaintColorsToBufferGeometry, applyThreeMfTrianglePaintGroups } from '../utils/threeMfPaint';
import {
  buildAllTrianglesSupportMap,
  buildSupportPaintOverlayGeometry,
  getGeometryTriangleCount,
  paintPlanarOnMesh,
  paintSphereWorldOnMesh,
  smartFillOnGeometry,
  type SupportPaintMap,
  type SupportPaintValue,
} from '../utils/supportPaint';
import {
  buildColorPaintOverlayGeometry,
  paintColorHeightRangeOnMesh,
  paintColorSmartFillOnGeometry,
  paintColorSphereWorldOnMesh,
  paintColorTriangleOnGeometry,
  type ColorPaintMap,
  type ColorPaintToolMode,
} from '../utils/colorPaint';
import { useI18n } from '../i18n/I18nContext';
import {
  ArrowDownToLine,
  Ban,
  Box,
  Calculator,
  Check,
  ChevronLeft,
  ChevronRight,
  Columns3,
  Compass,
  CopyPlus,
  Download,
  Eye,
  EyeOff,
  FlipVertical2,
  FolderOpen,
  Layers,
  LayoutGrid,
  Loader2,
  Lock,
  Maximize2,
  MousePointerClick,
  Move,
  Paintbrush,
  Pause,
  Play,
  Plus,
  RotateCcw,
  RotateCw,
  Ruler,
  Scaling,
  Scissors,
  SlidersHorizontal,
  Sparkles,
  StepForward,
  Trash2,
  TreePine,
  Unlock,
  Wand2,
  X,
} from 'lucide-react';
import { API_BASE_URL } from '../services/api';
import type {
  AIOrientationsResponse,
  AnalyzeSupportsAIResponse,
  LayerPauseItem,
  LayOnFaceCandidate,
  ModelInstanceTransform,
  ModelTransform,
  MultimaterialPartInfo,
  ObjectPrintOverrides,
  OrientationOption,
  PlateItem,
  PrinterInfo,
  SceneObjectTransform,
  SupportBlockerItem,
  SupportPaintMode,
  SupportPieceRecommendation,
} from '../services/api';
import {
  applyVisibleRolesToGeometry,
  formatDurationCompact,
  parseGcodeLayers,
  type ExtrusionRoleId,
  type GcodeColorScheme,
  type ParsedGcode,
} from '../utils/gcodeParser';

export type CadToolMode =
  | 'select'
  | 'move'
  | 'rotate'
  | 'scale'
  | 'lay_on_face'
  | 'cut'
  | 'support_blocker'
  | 'color_paint'
  | 'measure';

interface Viewport3DProps {
  printer: PrinterInfo | null;
  stlFile: File | null;
  meshId?: string | null;
  fitsInVolume: boolean;
  recommendedScalePercent: number;
  modelTriangleCount?: number;
  transform: ModelTransform;
  onChangeTransform: (next: ModelTransform) => void;
  onAutoOrient: () => void;
  isAutoOrienting?: boolean;
  orientationsAttempt?: number;
  orientationsError?: string | null;
  onCancelOrientations?: () => void;
  onDismissOrientationsError?: () => void;
  autoOrientMessage?: string | null;
  orientationsData?: AIOrientationsResponse | null;
  selectedOrientationId?: string | null;
  onSelectOrientation?: (option: OrientationOption) => void;
  onCloseOrientations?: () => void;
  onAutoArrange?: (instances: ModelInstanceTransform[], opts?: { spread?: boolean }) => Promise<void> | void;
  isAutoArranging?: boolean;
  onFetchLayOnFaces?: () => Promise<LayOnFaceCandidate[]>;
  onCutMesh?: (params: {
    cutZMm: number;
    tiltXDeg: number;
    tiltYDeg: number;
    keepMode: 'upper' | 'lower' | 'both';
  }) => Promise<void>;
  isCuttingMesh?: boolean;
  extruderColors?: string[];
  multimaterialParts?: MultimaterialPartInfo[];
  partExtruderMap?: Record<string, number>;
  gcodeText: string | null;
  slicedEstimatedTimeSec?: number | null;
  forceViewModeSignal?: { mode: 'stl' | 'gcode'; seq: number } | null;
  isAnalyzing?: boolean;
  layerPauses?: LayerPauseItem[];
  onAddLayerPause?: (layer: number, zMm: number, note: string) => void;
  onRemoveLayerPause?: (layer: number) => void;
  sceneObjects?: SceneObjectTransform[];
  selectedObjectIds?: string[];
  onSelectObjects?: (ids: string[]) => void;
  onChangeSceneObjects?: (next: SceneObjectTransform[]) => void;
  onSplitObjects?: () => Promise<void> | void;
  onMergeObjects?: () => void;
  onSplitSceneObject?: (objectId: string) => Promise<void> | void;
  onMergeSceneObjects?: (objectIds: string[]) => Promise<void> | void;
  isSplittingObjects?: boolean;
  hasSlicedProfile?: boolean;
  onOpenProfileInspector?: () => void;
  supportBlockers?: SupportBlockerItem[];
  onChangeSupportBlockers?: (next: SupportBlockerItem[]) => void;
  onExportSelection?: (opts: {
    format: 'stl' | '3mf' | 'obj';
    applyTransforms: boolean;
    centerOnBed: boolean;
    exportAllPlate: boolean;
  }) => Promise<void> | void;
  isExporting?: boolean;
  onOpenProjects?: () => void;
  onImportModels?: () => void;
  isImportingModels?: boolean;
  plates?: PlateItem[];
  activePlateId?: string;
  onAddPlate?: () => void;
  onSelectPlate?: (plateId: string) => void;
  onDeletePlate?: (plateId: string) => void;
  onToggleLockPlate?: (plateId: string) => void;
  onMoveObjectToPlate?: (targetId: string, destPlateId: string) => void;
  onSliceActivePlate?: () => void;
  isSlicing?: boolean;
  onOpenQuoteCalculator?: () => void;
  onAnalyzeSupportsAI?: () => void;
  isAnalyzingSupportsAI?: boolean;
  supportsAIData?: AnalyzeSupportsAIResponse | null;
  supportsAIError?: string | null;
  supportsPreviewMode?: 'tree' | 'normal';
  onChangeSupportsPreviewMode?: (mode: 'tree' | 'normal') => void;
  supportsPreviewStyle?: string;
  onChangeSupportsPreviewStyle?: (style: string) => void;
  supportsPreviewVisible?: boolean;
  onToggleSupportsPreviewVisible?: () => void;
  onApplySupportsAI?: (
    data: AnalyzeSupportsAIResponse,
    modeOverride?: 'tree' | 'normal',
    styleOverride?: string,
  ) => void;
  onCloseSupportsAI?: () => void;
  onDismissSupportsAIError?: () => void;
}

function buildInitialInstances(t: ModelTransform): ModelInstanceTransform[] {
  if (t.instances && t.instances.length > 0) return t.instances;
  return [
    {
      instance_id: 'inst_1',
      offset_x: t.offsetX ?? 0,
      offset_y: t.offsetY ?? 0,
      offset_z: t.offsetZ ?? 0,
      scale_percent: t.scalePercent,
      scale_x: t.scaleX ?? null,
      scale_y: t.scaleY ?? null,
      scale_z: t.scaleZ ?? null,
      rot_x: t.rotX,
      rot_y: t.rotY,
      rot_z: t.rotZ,
      drop_to_bed: t.dropToBed ?? true,
    },
  ];
}

function DeltaCircularGrid({ radius }: { radius: number }) {
  const { minorGeo, majorGeo } = useMemo(() => {
    const minor: number[] = [];
    const major: number[] = [];
    const step = 10;
    const limit = Math.floor(radius / step) * step;

    for (let coord = -limit; coord <= limit; coord += step) {
      const span = Math.sqrt(Math.max(0, radius * radius - coord * coord));
      if (span < 0.5) continue;
      const target = coord % 50 === 0 ? major : minor;
      target.push(-span, 0.04, coord, span, 0.04, coord);
      target.push(coord, 0.04, -span, coord, 0.04, span);
    }

    const gMinor = new THREE.BufferGeometry();
    gMinor.setAttribute('position', new THREE.Float32BufferAttribute(minor, 3));
    const gMajor = new THREE.BufferGeometry();
    gMajor.setAttribute('position', new THREE.Float32BufferAttribute(major, 3));
    return { minorGeo: gMinor, majorGeo: gMajor };
  }, [radius]);

  useEffect(() => {
    return () => {
      minorGeo.dispose();
      majorGeo.dispose();
    };
  }, [minorGeo, majorGeo]);

  return (
    <group>
      <lineSegments geometry={minorGeo}>
        <lineBasicMaterial color="#334155" />
      </lineSegments>
      <lineSegments geometry={majorGeo}>
        <lineBasicMaterial color="#475569" />
      </lineSegments>
    </group>
  );
}

function BuildPlate({
  printer,
  centerOffset = [0, 0],
  isActive = true,
  onSelect,
}: {
  printer: PrinterInfo | null;
  centerOffset?: [number, number];
  isActive?: boolean;
  onSelect?: () => void;
}) {
  const isDelta = printer?.kinematics === 'delta';
  const radius = (printer?.diameter_mm ?? 260) / 2;
  const bedX = printer?.bed_mm?.[0] ?? 220;
  const bedY = printer?.bed_mm?.[1] ?? 220;
  const height = printer?.height_mm ?? 270;

  const { boxBedEdges, boxVolumeEdges, deltaVolumeEdges } = useMemo(() => {
    const bBed = new THREE.BoxGeometry(bedX, 0.1, bedY);
    const bVol = new THREE.BoxGeometry(bedX, height, bedY);
    const dVol = new THREE.CylinderGeometry(radius, radius, height, 64, 1, true);
    const eBed = new THREE.EdgesGeometry(bBed);
    const eVol = new THREE.EdgesGeometry(bVol);
    const eDelta = new THREE.EdgesGeometry(dVol, 15);
    bBed.dispose();
    bVol.dispose();
    dVol.dispose();
    return {
      boxBedEdges: eBed,
      boxVolumeEdges: eVol,
      deltaVolumeEdges: eDelta,
    };
  }, [bedX, bedY, height, radius]);

  useEffect(() => {
    return () => {
      boxBedEdges.dispose();
      boxVolumeEdges.dispose();
      deltaVolumeEdges.dispose();
    };
  }, [boxBedEdges, boxVolumeEdges, deltaVolumeEdges]);

  const ringColor = isActive ? '#10b981' : '#334155';
  const volColor = isActive ? '#22d3ee' : '#334155';
  return (
    <group
      position={[centerOffset[0], 0, -centerOffset[1]]}
      onClick={(ev) => {
        if (!onSelect) return;
        ev.stopPropagation();
        onSelect();
      }}
    >
      {isDelta ? (
        <group>
          <mesh position={[0, -0.9, 0]} receiveShadow>
            <cylinderGeometry args={[radius, radius, 1.8, 72]} />
            <meshStandardMaterial color="#172238" roughness={0.55} metalness={0.25} />
          </mesh>
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.06, 0]}>
            <ringGeometry args={[radius - 1.8, radius, 72]} />
            <meshBasicMaterial color={ringColor} side={THREE.DoubleSide} />
          </mesh>
          <DeltaCircularGrid radius={radius} />
          {isActive && (
            <lineSegments position={[0, height / 2, 0]} geometry={deltaVolumeEdges}>
              <lineBasicMaterial color={volColor} transparent opacity={0.22} />
            </lineSegments>
          )}
        </group>
      ) : (
        <group>
          <mesh position={[0, -0.9, 0]} receiveShadow>
            <boxGeometry args={[bedX, 1.8, bedY]} />
            <meshStandardMaterial color="#172238" roughness={0.55} metalness={0.25} />
          </mesh>
          <lineSegments position={[0, 0.08, 0]} geometry={boxBedEdges}>
            <lineBasicMaterial color={ringColor} />
          </lineSegments>
          {isActive && (
            <lineSegments position={[0, height / 2, 0]} geometry={boxVolumeEdges}>
              <lineBasicMaterial color={volColor} transparent opacity={0.22} />
            </lineSegments>
          )}
          <Grid
            position={[0, 0.03, 0]}
            args={[bedX, bedY]}
            cellSize={10}
            cellThickness={0.7}
            cellColor="#334155"
            sectionSize={50}
            sectionThickness={1.3}
            sectionColor="#475569"
            fadeDistance={650}
            infiniteGrid={false}
          />
        </group>
      )}
      {isActive && <axesHelper args={[35]} />}
    </group>
  );
}

interface LoadedRawModel {
  stlGeo: THREE.BufferGeometry | null;
  threeMfGroup: THREE.Group | null;
  baseExtents: [number, number, number];
}

function computeRealWorldBounds(root: THREE.Object3D): THREE.Box3 {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3();
  const v = new THREE.Vector3();
  root.traverse((child) => {
    const m = child as THREE.Mesh;
    if (!m.isMesh || !m.geometry || m.userData?.isHelper || m.userData?.isOverlay) return;
    const posAttr = m.geometry.getAttribute('position');
    if (!posAttr) return;
    const matWorld = m.matrixWorld;
    for (let i = 0; i < posAttr.count; i++) {
      v.fromBufferAttribute(posAttr, i).applyMatrix4(matWorld);
      box.expandByPoint(v);
    }
  });
  return box;
}

function computeRotateGizmoEuler(
  grp: THREE.Object3D,
  curRot: { rot_x: number; rot_y: number; rot_z: number },
): { rot_x: number; rot_y: number; rot_z: number } {
  const qThree = grp.quaternion.clone();
  const qZ2Y = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
  const qY2Z = qZ2Y.clone().invert();
  const qSlicerDelta = qY2Z.multiply(qThree).multiply(qZ2Y);

  const qCur = new THREE.Quaternion().setFromEuler(
    new THREE.Euler(
      THREE.MathUtils.degToRad(curRot.rot_x),
      THREE.MathUtils.degToRad(curRot.rot_y),
      THREE.MathUtils.degToRad(curRot.rot_z),
      'ZYX',
    ),
  );
  const qTotal = qSlicerDelta.multiply(qCur);
  const eOut = new THREE.Euler().setFromQuaternion(qTotal, 'ZYX');
  const normDeg = (rad: number) =>
    Math.round((((THREE.MathUtils.radToDeg(rad) % 360) + 360) % 360) * 10) / 10;
  return {
    rot_x: normDeg(eOut.x),
    rot_y: normDeg(eOut.y),
    rot_z: normDeg(eOut.z),
  };
}

function buildTransformedInstanceGeometry(
  rawGeo: THREE.BufferGeometry,
  inst: ModelInstanceTransform,
): { geo: THREE.BufferGeometry; size: [number, number, number] } {
  const g = rawGeo.clone();
  const sx = Math.max(0.01, (inst.scale_x ?? inst.scale_percent) / 100);
  const sy = Math.max(0.01, (inst.scale_y ?? inst.scale_percent) / 100);
  const sz = Math.max(0.01, (inst.scale_z ?? inst.scale_percent) / 100);
  g.scale(sx, sy, sz);

  if (inst.rot_x !== 0 || inst.rot_y !== 0 || inst.rot_z !== 0) {
    const euler = new THREE.Euler(
      THREE.MathUtils.degToRad(inst.rot_x),
      THREE.MathUtils.degToRad(inst.rot_y),
      THREE.MathUtils.degToRad(inst.rot_z),
      'ZYX',
    );
    g.applyMatrix4(new THREE.Matrix4().makeRotationFromEuler(euler));
  }

  g.rotateX(-Math.PI / 2);
  g.computeBoundingBox();
  const box = g.boundingBox;
  let size: [number, number, number] = [0, 0, 0];
  if (box) {
    const cx = (box.min.x + box.max.x) / 2;
    const cz = (box.min.z + box.max.z) / 2;
    const minY = box.min.y;
    g.translate(-cx, -minY, -cz);
    size = [
      Math.round((box.max.x - box.min.x) * 100) / 100,
      Math.round((box.max.z - box.min.z) * 100) / 100,
      Math.round((box.max.y - box.min.y) * 100) / 100,
    ];
  }
  g.computeVertexNormals();
  return { geo: g, size };
}

function applyCadCreasedNormals(
  geo: THREE.BufferGeometry,
  creaseAngle = Math.PI / 6,
): THREE.BufferGeometry {
  const vertCount = geo.index ? geo.index.count : (geo.attributes.position?.count ?? 0);
  if (vertCount > 0 && vertCount <= 750_000) {
    const next = toCreasedNormals(geo, creaseAngle);
    if (next !== geo) {
      next.userData = { ...geo.userData };
      if (next.groups.length === 0 && geo.groups.length > 0) {
        for (const grp of geo.groups) {
          next.addGroup(grp.start, grp.count, grp.materialIndex);
        }
      }
      geo.dispose();
    }
    return next;
  }
  if (geo.index) {
    const next = geo.toNonIndexed();
    next.userData = { ...geo.userData };
    geo.dispose();
    next.computeVertexNormals();
    return next;
  }
  geo.computeVertexNormals();
  return geo;
}

function applyAlwaysOnTopGizmoStyle(ctrl: unknown) {
  const root = ctrl as THREE.Object3D | null;
  if (!root || typeof root.traverse !== 'function') return;
  root.traverse((child) => {
    child.renderOrder = 999;
    const mat = (child as THREE.Mesh).material;
    if (Array.isArray(mat)) {
      mat.forEach((m) => {
        if (m) {
          m.depthTest = false;
          m.depthWrite = false;
          m.transparent = true;
          m.needsUpdate = true;
        }
      });
    } else if (mat) {
      mat.depthTest = false;
      mat.depthWrite = false;
      mat.transparent = true;
      mat.needsUpdate = true;
    }
  });
}

export interface SupportPaintBrushConfig {
  active: boolean;
  isTarget: boolean;
  tool: 'sphere' | 'smart_fill' | 'planar';
  action: SupportPaintValue;
  radiusMm: number;
  smartFillAngle: number;
  overhangsOnly: boolean;
  highlightOverhangs: boolean;
  overhangThresholdDeg: number;
  planeOffsetMm?: number;    // Distancia máxima al plano para Relleno Planar (mm)
  planarConnected?: boolean; // Solo triángulos conectados al clickeado
  onUpdatePaintMap: (next: SupportPaintMap) => void;
  onHoverCursor: (
    cursor: { pos: [number, number, number]; normal: [number, number, number] } | null,
  ) => void;
  onPaintingChange?: (painting: boolean) => void;
  onHoverMeshChange?: (hovering: boolean) => void;
  onReportTriCount?: (count: number) => void;
}

export interface ColorPaintBrushConfig {
  active: boolean;
  isTarget: boolean;
  tool: ColorPaintToolMode;
  extruder: number; // 0 = borrar, 1..4 = cabezal
  radiusMm: number;
  smartFillAngle: number;
  heightBandMm: number;
  extruderColors: string[];
  onUpdateColorMap: (next: ColorPaintMap) => void;
  onHoverCursor: (
    cursor: { pos: [number, number, number]; normal: [number, number, number] } | null,
  ) => void;
  onPaintingChange?: (painting: boolean) => void;
  onHoverMeshChange?: (hovering: boolean) => void;
  onReportTriCount?: (count: number) => void;
}

function SceneObjectItemPreview({
  obj,
  isSelected,
  fitsInVolume,
  ghostMode,
  extruderColors,
  partExtruderMap,
  activeCadTool,
  supportPaintConfig,
  colorPaintConfig,
  onSelect,
  onObjectContextMenu,
  onCommitOffset,
  onDraggingChange,
  onStartDirectDrag,
}: {
  obj: SceneObjectTransform;
  isSelected: boolean;
  fitsInVolume: boolean;
  ghostMode: boolean;
  extruderColors?: string[];
  partExtruderMap?: Record<string, number>;
  activeCadTool: CadToolMode | null;
  supportPaintConfig?: SupportPaintBrushConfig;
  colorPaintConfig?: ColorPaintBrushConfig;
  onSelect: (ev: ThreeEvent<MouseEvent>) => void;
  onObjectContextMenu?: (ev: ThreeEvent<MouseEvent>) => void;
  onCommitOffset: (patch: Partial<SceneObjectTransform>) => void;
  onDraggingChange: (dragging: boolean) => void;
  onStartDirectDrag?: (ev: ThreeEvent<PointerEvent>) => void;
}) {
  const [rawGeo, setRawGeo] = useState<THREE.BufferGeometry | null>(null);
  const [groupNode, setGroupNode] = useState<THREE.Group | null>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const controlsRef = useRef<any>(null);
  const latestMapRef = useRef<SupportPaintMap>(obj.support_paint_map ?? {});
  latestMapRef.current = obj.support_paint_map ?? {};
  const latestColorMapRef = useRef<ColorPaintMap>(obj.color_paint_map ?? {});
  latestColorMapRef.current = obj.color_paint_map ?? {};

  useEffect(() => {
    let cancelled = false;
    let loadedGeo: THREE.BufferGeometry | null = null;
    if (!obj.mesh_url) return;
    const loader = new STLLoader();
    const paintUrl = obj.mesh_url.replace(/\.stl$/i, '.paint.json');
    Promise.all([
      fetch(obj.mesh_url).then((r) => r.arrayBuffer()),
      fetch(paintUrl)
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ])
      .then(([buf, paintData]) => {
        if (cancelled) return;
        const g = loader.parse(buf);
        const pcs = paintData?.paint_colors as Array<string | null> | undefined;
        const pal = (paintData?.palette as string[] | undefined) || [];
        if (Array.isArray(pcs) && pcs.length > 0) {
          applyPaintColorsToBufferGeometry(g, pcs, pal);
        } else {
          g.computeVertexNormals();
        }
        loadedGeo = g;
        setRawGeo(g);
      })
      .catch(() => { });
    return () => {
      cancelled = true;
      loadedGeo?.dispose();
    };
  }, [obj.mesh_url]);

  const transformed = useMemo(() => {
    if (!rawGeo) return null;
    return buildTransformedInstanceGeometry(rawGeo, {
      instance_id: obj.object_id,
      offset_x: obj.offset_x,
      offset_y: obj.offset_y,
      offset_z: obj.offset_z,
      scale_percent: obj.scale_percent,
      scale_x: obj.scale_x ?? null,
      scale_y: obj.scale_y ?? null,
      scale_z: obj.scale_z ?? null,
      rot_x: obj.rot_x,
      rot_y: obj.rot_y,
      rot_z: obj.rot_z,
      drop_to_bed: obj.drop_to_bed,
    });
  }, [
    rawGeo,
    obj.object_id,
    obj.offset_x,
    obj.offset_y,
    obj.offset_z,
    obj.scale_percent,
    obj.scale_x,
    obj.scale_y,
    obj.scale_z,
    obj.rot_x,
    obj.rot_y,
    obj.rot_z,
    obj.drop_to_bed,
  ]);

  useEffect(() => () => transformed?.geo.dispose(), [transformed]);

  useEffect(() => {
    const ctrl = controlsRef.current;
    if (!ctrl) return;
    applyAlwaysOnTopGizmoStyle(ctrl);
    const raf = window.requestAnimationFrame(() => applyAlwaysOnTopGizmoStyle(ctrl));
    const cb = (ev: { value: boolean }) => {
      onDraggingChange(ev.value);
      if (!ev.value && groupNode) {
        if (activeCadTool === 'rotate') {
          const nextRot = computeRotateGizmoEuler(groupNode, obj);
          groupNode.rotation.set(0, 0, 0);
          groupNode.position.set(obj.offset_x, obj.drop_to_bed ? 0 : obj.offset_z, -obj.offset_y);
          onCommitOffset(nextRot);
        } else if (activeCadTool === 'scale') {
          const baseSx = obj.scale_x ?? obj.scale_percent;
          const baseSy = obj.scale_y ?? obj.scale_percent;
          const baseSz = obj.scale_z ?? obj.scale_percent;
          const nextSx = Math.max(5, Math.round(baseSx * groupNode.scale.x * 10) / 10);
          const nextSy = Math.max(5, Math.round(baseSy * groupNode.scale.z * 10) / 10);
          const nextSz = Math.max(5, Math.round(baseSz * groupNode.scale.y * 10) / 10);
          groupNode.scale.set(1, 1, 1);
          onCommitOffset({ scale_x: nextSx, scale_y: nextSy, scale_z: nextSz });
        } else {
          const p = groupNode.position;
          onCommitOffset({
            offset_x: Math.round(p.x * 10) / 10,
            offset_y: Math.round(-p.z * 10) / 10,
            offset_z: obj.drop_to_bed ? 0 : Math.round(p.y * 10) / 10,
          });
        }
      }
    };
    ctrl.addEventListener('dragging-changed', cb);
    return () => {
      window.cancelAnimationFrame(raf);
      ctrl.removeEventListener('dragging-changed', cb);
    };
  }, [groupNode, activeCadTool, onDraggingChange, onCommitOffset, obj]);

  useEffect(() => {
    if (!groupNode) return;
    groupNode.rotation.set(0, 0, 0);
    groupNode.scale.set(1, 1, 1);
    groupNode.updateMatrixWorld(true);
  }, [groupNode, transformed, ghostMode]);

  useEffect(() => {
    if (!groupNode || !obj.drop_to_bed || !transformed) return;
    const snapObj = () => {
      groupNode.rotation.set(0, 0, 0);
      groupNode.scale.set(1, 1, 1);
      groupNode.position.set(obj.offset_x, 0, -obj.offset_y);
      const realBox = computeRealWorldBounds(groupNode);
      if (!realBox.isEmpty() && Math.abs(realBox.min.y) > 0.01) {
        groupNode.position.y -= realBox.min.y;
        groupNode.updateMatrixWorld(true);
      }
    };
    snapObj();
    const raf = window.requestAnimationFrame(snapObj);
    return () => window.cancelAnimationFrame(raf);
  }, [groupNode, obj.drop_to_bed, obj.offset_x, obj.offset_y, transformed]);

  const explicitPartExt = partExtruderMap?.[obj.object_id];
  const hasZoneMapping = Boolean(
    partExtruderMap && Object.keys(partExtruderMap).some((k) => k.startsWith('zone_')),
  );
  const hasPaintGroups =
    Boolean(transformed?.geo.userData?.paintedExtruderGroups) &&
    (!explicitPartExt || hasZoneMapping);
  const paintedPalette = (transformed?.geo.userData?.paintedPalette as string[] | undefined) || [];
  const fallbackPalette = ['#EC8B20', '#1C1A18', '#E1DDDC', '#DB3B25'];

  const effMonochromeExt = hasZoneMapping ? undefined : explicitPartExt;
  const slotIdx = effMonochromeExt
    ? Math.max(0, effMonochromeExt - 1)
    : Math.max(0, (obj.extruder || 1) - 1);
  const color = ghostMode
    ? '#22c55e'
    : !fitsInVolume
      ? '#f97316'
      : extruderColors?.[slotIdx] || obj.color_hex || (isSelected ? '#38bdf8' : '#94a3b8');

  const multiMaterials = useMemo(() => {
    if (!hasPaintGroups) return null;
    return [0, 1, 2, 3].map((s) => {
      const mappedSlot = obj.color_zone_map?.[s] ?? partExtruderMap?.[`zone_${s}`] ?? s;
      const hex = ghostMode
        ? '#22c55e'
        : !fitsInVolume
          ? '#f87171'
          : extruderColors?.[mappedSlot] || extruderColors?.[s] || paintedPalette[s] || fallbackPalette[s];
      return new THREE.MeshStandardMaterial({
        color: hex,
        roughness: ghostMode ? 0.6 : 0.42,
        metalness: 0.12,
        transparent: ghostMode,
        opacity: ghostMode ? 0.25 : 1,
      });
    });
  }, [hasPaintGroups, ghostMode, fitsInVolume, extruderColors, partExtruderMap, obj.color_zone_map, paintedPalette]);

  useEffect(() => {
    return () => {
      multiMaterials?.forEach((mat) => mat.dispose());
    };
  }, [multiMaterials]);

  const supportOverlayGeo = useMemo(() => {
    if (!transformed || ghostMode) return null;
    const pMap = obj.support_paint_map ?? {};
    const showOverhangs = Boolean(supportPaintConfig?.active && supportPaintConfig?.isTarget && supportPaintConfig?.highlightOverhangs);
    if (Object.keys(pMap).length === 0 && !showOverhangs) return null;
    return buildSupportPaintOverlayGeometry(
      transformed.geo,
      pMap,
      showOverhangs,
      supportPaintConfig?.overhangThresholdDeg ?? 40,
    );
  }, [
    transformed,
    ghostMode,
    obj.support_paint_map,
    supportPaintConfig?.active,
    supportPaintConfig?.isTarget,
    supportPaintConfig?.highlightOverhangs,
    supportPaintConfig?.overhangThresholdDeg,
  ]);

  useEffect(() => () => supportOverlayGeo?.dispose(), [supportOverlayGeo]);

  const colorOverlayGeo = useMemo(() => {
    if (!transformed || ghostMode) return null;
    const cMap = obj.color_paint_map ?? {};
    if (Object.keys(cMap).length === 0) return null;
    return buildColorPaintOverlayGeometry(
      transformed.geo,
      cMap,
      // Fix #cc80e92062: extruderColors prop (live) tiene prioridad sobre colorPaintConfig
      // para que los cambios de filamento actualicen el gizmo de pintura inmediatamente
      (extruderColors && extruderColors.length > 0 ? extruderColors : colorPaintConfig?.extruderColors) ?? [],
    );
  }, [transformed, ghostMode, obj.color_paint_map, colorPaintConfig?.extruderColors, extruderColors]);

  useEffect(() => () => colorOverlayGeo?.dispose(), [colorOverlayGeo]);

  useEffect(() => {
    if (transformed?.geo && supportPaintConfig?.isTarget) {
      supportPaintConfig.onReportTriCount?.(getGeometryTriangleCount(transformed.geo));
    }
    if (transformed?.geo && colorPaintConfig?.isTarget) {
      colorPaintConfig.onReportTriCount?.(getGeometryTriangleCount(transformed.geo));
    }
  }, [transformed, supportPaintConfig?.isTarget, colorPaintConfig?.isTarget]);

  const selectionEdgeGeo = useMemo(() => {
    if (!transformed) return null;
    const b = new THREE.BoxGeometry(
      transformed.size[0] + 1.2,
      transformed.size[2] + 1.2,
      transformed.size[1] + 1.2,
    );
    const e = new THREE.EdgesGeometry(b);
    b.dispose();
    return e;
  }, [transformed]);

  useEffect(() => () => selectionEdgeGeo?.dispose(), [selectionEdgeGeo]);

  if (!transformed) return null;

  const applyPaintAtEvent = (
    e: ThreeEvent<PointerEvent>,
    isMove: boolean,
  ) => {
    if (!supportPaintConfig?.active || !groupNode) return;
    if (!supportPaintConfig.isTarget) {
      if (!isMove) onSelect(e as unknown as ThreeEvent<MouseEvent>);
      return;
    }
    const hitMesh = (e.object as THREE.Mesh | undefined);
    if (!hitMesh || !hitMesh.geometry) return;
    hitMesh.updateMatrixWorld(true);
    const worldNormal = e.face
      ? e.face.normal.clone().transformDirection(hitMesh.matrixWorld).normalize()
      : new THREE.Vector3(0, 1, 0);
    supportPaintConfig.onHoverMeshChange?.(true);
    supportPaintConfig.onHoverCursor({
      pos: [e.point.x, e.point.y, e.point.z],
      normal: [worldNormal.x, worldNormal.y, worldNormal.z],
    });
    if (!isMove) {
      supportPaintConfig.onPaintingChange?.(true);
    }
    if (isMove && !(e.buttons & 1) && !(e.buttons & 2)) return;
    if (isMove && (supportPaintConfig.tool === 'smart_fill' || supportPaintConfig.tool === 'planar')) return;
    const effAction: SupportPaintValue = e.shiftKey
      ? 0
      : e.button === 2 || (e.buttons & 2) !== 0
        ? 2
        : supportPaintConfig.action;
    const curMap = latestMapRef.current;
    const targetGeo = hitMesh.geometry as THREE.BufferGeometry;
    let nextMap: SupportPaintMap | null = null;
    if (supportPaintConfig.tool === 'planar' && e.faceIndex != null) {
      nextMap = paintPlanarOnMesh(
        hitMesh,
        e.faceIndex,
        supportPaintConfig.planeOffsetMm ?? 0.5,
        supportPaintConfig.planarConnected ?? false,
        effAction,
        curMap,
      );
    } else if (supportPaintConfig.tool === 'smart_fill' && e.faceIndex != null) {
      nextMap = smartFillOnGeometry(
        targetGeo,
        e.faceIndex,
        supportPaintConfig.smartFillAngle,
        effAction,
        supportPaintConfig.overhangsOnly,
        supportPaintConfig.overhangThresholdDeg,
        curMap,
      );
    } else {
      nextMap = paintSphereWorldOnMesh(
        hitMesh,
        e.point,
        supportPaintConfig.radiusMm,
        effAction,
        supportPaintConfig.overhangsOnly,
        supportPaintConfig.overhangThresholdDeg,
        curMap,
        e.faceIndex,
      );
    }
    if (nextMap) {
      latestMapRef.current = nextMap;
      supportPaintConfig.onUpdatePaintMap(nextMap);
    }
  };

  const applyColorPaintAtEvent = (
    e: ThreeEvent<PointerEvent>,
    isMove: boolean,
  ) => {
    if (!colorPaintConfig?.active || !groupNode) return;
    if (!colorPaintConfig.isTarget) {
      if (!isMove) onSelect(e as unknown as ThreeEvent<MouseEvent>);
      return;
    }
    const hitMesh = e.object as THREE.Mesh | undefined;
    if (!hitMesh || !hitMesh.geometry) return;
    hitMesh.updateMatrixWorld(true);
    const worldNormal = e.face
      ? e.face.normal.clone().transformDirection(hitMesh.matrixWorld).normalize()
      : new THREE.Vector3(0, 1, 0);
    colorPaintConfig.onHoverMeshChange?.(true);
    colorPaintConfig.onHoverCursor({
      pos: [e.point.x, e.point.y, e.point.z],
      normal: [worldNormal.x, worldNormal.y, worldNormal.z],
    });
    if (!isMove) {
      colorPaintConfig.onPaintingChange?.(true);
    }
    if (isMove && !(e.buttons & 1) && !(e.buttons & 2)) return;
    if (isMove && colorPaintConfig.tool !== 'sphere') return;
    const effExt = e.shiftKey || e.button === 2 || (e.buttons & 2) !== 0 ? 0 : colorPaintConfig.extruder;
    const curMap = latestColorMapRef.current;
    const targetGeo = hitMesh.geometry as THREE.BufferGeometry;
    let nextMap: ColorPaintMap | null = null;
    if (colorPaintConfig.tool === 'smart_fill' && e.faceIndex != null) {
      nextMap = paintColorSmartFillOnGeometry(
        targetGeo,
        e.faceIndex,
        colorPaintConfig.smartFillAngle,
        effExt,
        curMap,
      );
    } else if (colorPaintConfig.tool === 'height_range') {
      nextMap = paintColorHeightRangeOnMesh(
        hitMesh,
        e.point,
        colorPaintConfig.heightBandMm,
        effExt,
        curMap,
      );
    } else if (colorPaintConfig.tool === 'triangle' && e.faceIndex != null) {
      nextMap = paintColorTriangleOnGeometry(targetGeo, e.faceIndex, effExt, curMap);
    } else {
      nextMap = paintColorSphereWorldOnMesh(
        hitMesh,
        e.point,
        colorPaintConfig.radiusMm,
        effExt,
        curMap,
      );
    }
    if (nextMap) {
      latestColorMapRef.current = nextMap;
      colorPaintConfig.onUpdateColorMap(nextMap);
    }
  };

  const showGizmo =
    !ghostMode &&
    isSelected &&
    (activeCadTool === 'move' || activeCadTool === 'rotate' || activeCadTool === 'scale');

  return (
    <>
      <group
        ref={setGroupNode}
        position={[obj.offset_x, obj.drop_to_bed ? 0 : obj.offset_z, -obj.offset_y]}
        onClick={(e) => {
          e.stopPropagation();
          if (supportPaintConfig?.active && supportPaintConfig.isTarget) return;
          if (colorPaintConfig?.active && colorPaintConfig.isTarget) return;
          onSelect(e);
        }}
        onPointerDown={(e) => {
          if (supportPaintConfig?.active) {
            e.stopPropagation();
            applyPaintAtEvent(e, false);
            return;
          }
          if (colorPaintConfig?.active) {
            e.stopPropagation();
            applyColorPaintAtEvent(e, false);
            return;
          }
          if (
            !ghostMode &&
            isSelected &&
            e.button === 0 &&
            activeCadTool !== 'cut' &&
            activeCadTool !== 'measure' &&
            activeCadTool !== 'lay_on_face' &&
            onStartDirectDrag
          ) {
            e.stopPropagation();
            onStartDirectDrag(e);
          }
        }}
        onPointerMove={(e) => {
          if (supportPaintConfig?.active) {
            e.stopPropagation();
            applyPaintAtEvent(e, true);
            return;
          }
          if (colorPaintConfig?.active) {
            e.stopPropagation();
            applyColorPaintAtEvent(e, true);
          }
        }}
        onPointerOut={() => {
          if (supportPaintConfig?.active) {
            supportPaintConfig.onHoverCursor(null);
            supportPaintConfig.onHoverMeshChange?.(false);
          }
          if (colorPaintConfig?.active) {
            colorPaintConfig.onHoverCursor(null);
            colorPaintConfig.onHoverMeshChange?.(false);
          }
        }}
        onContextMenu={(e) => {
          if (supportPaintConfig?.active || colorPaintConfig?.active) {
            e.stopPropagation();
            e.nativeEvent.preventDefault();
            return;
          }
          if (onObjectContextMenu) {
            e.stopPropagation();
            e.nativeEvent.preventDefault();
            onObjectContextMenu(e);
          }
        }}
      >
        <mesh
          geometry={transformed.geo}
          material={multiMaterials ?? undefined}
          castShadow
          receiveShadow
        >
          {!multiMaterials && (
            <meshStandardMaterial
              color={color}
              roughness={ghostMode ? 0.6 : 0.35}
              metalness={0.08}
              transparent={ghostMode}
              opacity={ghostMode ? 0.25 : 1}
            />
          )}
        </mesh>
        {colorOverlayGeo && (
          <mesh geometry={colorOverlayGeo} renderOrder={9} raycast={() => null} userData={{ isOverlay: true }}>
            <meshStandardMaterial
              vertexColors
              roughness={0.35}
              metalness={0.08}
              side={THREE.DoubleSide}
              polygonOffset
              polygonOffsetFactor={-1}
              polygonOffsetUnits={-1}
            />
          </mesh>
        )}
        {supportOverlayGeo && (
          <mesh geometry={supportOverlayGeo} renderOrder={10} raycast={() => null} userData={{ isOverlay: true }}>
            <meshBasicMaterial
              vertexColors
              transparent
              opacity={0.85}
              side={THREE.DoubleSide}
              polygonOffset
              polygonOffsetFactor={-1}
              polygonOffsetUnits={-1}
              depthWrite={false}
            />
          </mesh>
        )}
        {isSelected && !ghostMode && selectionEdgeGeo && (
          <lineSegments position={[0, transformed.size[2] / 2, 0]} geometry={selectionEdgeGeo} raycast={() => null}>
            <lineBasicMaterial color="#22d3ee" transparent opacity={0.65} />
          </lineSegments>
        )}
      </group>
      {showGizmo && groupNode && (
        <TransformControls
          ref={controlsRef}
          object={groupNode}
          mode={activeCadTool === 'rotate' ? 'rotate' : activeCadTool === 'scale' ? 'scale' : 'translate'}
          showY={activeCadTool !== 'move' || !obj.drop_to_bed}
          size={1.25}
        />
      )}
    </>
  );
}

function MarqueeProjector({
  projectorRef,
}: {
  projectorRef: React.MutableRefObject<((pos: [number, number, number]) => { x: number; y: number } | null) | null>;
}) {
  const { camera, size } = useThree();
  useEffect(() => {
    projectorRef.current = (pos: [number, number, number]) => {
      const v = new THREE.Vector3(pos[0], pos[1], pos[2]).project(camera);
      if (v.z > 1) return null;
      return {
        x: ((v.x + 1) / 2) * size.width,
        y: ((-v.y + 1) / 2) * size.height,
      };
    };
    return () => {
      projectorRef.current = null;
    };
  }, [camera, size, projectorRef]);
  return null;
}

function BedPlaneDragController({
  dragState,
  onUpdateDelta,
  onCommit,
}: {
  dragState: {
    startWorldX: number;
    startWorldZ: number;
    planeY: number;
    deltaX: number;
    deltaY: number;
    targetIds: string[];
  } | null;
  onUpdateDelta: (dx: number, dy: number) => void;
  onCommit: (dx: number, dy: number, targetIds: string[]) => void;
}) {
  const { camera, gl } = useThree();
  const latestDeltaRef = useRef<{ dx: number; dy: number }>({ dx: 0, dy: 0 });
  latestDeltaRef.current = dragState
    ? { dx: dragState.deltaX, dy: dragState.deltaY }
    : { dx: 0, dy: 0 };

  useEffect(() => {
    if (!dragState) return;
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -dragState.planeY);
    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const hit = new THREE.Vector3();

    const onMove = (ev: PointerEvent) => {
      const rect = gl.domElement.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      ndc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      ndc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(ndc, camera);
      if (raycaster.ray.intersectPlane(plane, hit)) {
        const dx = Math.round((hit.x - dragState.startWorldX) * 10) / 10;
        const dy = Math.round((-(hit.z - dragState.startWorldZ)) * 10) / 10;
        latestDeltaRef.current = { dx, dy };
        onUpdateDelta(dx, dy);
      }
    };

    const onUp = () => {
      onCommit(
        latestDeltaRef.current.dx,
        latestDeltaRef.current.dy,
        dragState.targetIds,
      );
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, { once: true });
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
  }, [dragState?.startWorldX, dragState?.startWorldZ, dragState?.planeY, camera, gl, onUpdateDelta, onCommit]);

  return null;
}

function GroupMoveGizmo({
  centroid,
  allowZ,
  onCommitDelta,
  onDraggingChange,
}: {
  centroid: { x: number; y: number; z: number };
  allowZ: boolean;
  onCommitDelta: (dx: number, dy: number, dz: number) => void;
  onDraggingChange: (dragging: boolean) => void;
}) {
  const [anchorNode, setAnchorNode] = useState<THREE.Group | null>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const controlsRef = useRef<any>(null);
  const startPosRef = useRef<{ x: number; y: number; z: number }>({
    x: centroid.x,
    y: centroid.y,
    z: centroid.z,
  });

  useEffect(() => {
    startPosRef.current = { x: centroid.x, y: centroid.y, z: centroid.z };
  }, [centroid.x, centroid.y, centroid.z]);

  useEffect(() => {
    const ctrl = controlsRef.current;
    if (!ctrl) return;
    applyAlwaysOnTopGizmoStyle(ctrl);
    const raf = window.requestAnimationFrame(() => applyAlwaysOnTopGizmoStyle(ctrl));
    const cb = (ev: { value: boolean }) => {
      onDraggingChange(ev.value);
      if (ev.value) {
        startPosRef.current = { x: centroid.x, y: centroid.y, z: centroid.z };
      } else if (anchorNode) {
        const p = anchorNode.position;
        const dx = Math.round((p.x - startPosRef.current.x) * 10) / 10;
        const dy = Math.round((-p.z - startPosRef.current.y) * 10) / 10;
        const dz = allowZ ? Math.round((p.y - startPosRef.current.z) * 10) / 10 : 0;
        if (Math.abs(dx) > 0.05 || Math.abs(dy) > 0.05 || Math.abs(dz) > 0.05) {
          onCommitDelta(dx, dy, dz);
        }
      }
    };
    ctrl.addEventListener('dragging-changed', cb);
    return () => {
      window.cancelAnimationFrame(raf);
      ctrl.removeEventListener('dragging-changed', cb);
    };
  }, [anchorNode, allowZ, centroid.x, centroid.y, centroid.z, onCommitDelta, onDraggingChange]);

  return (
    <>
      <group ref={setAnchorNode} position={[centroid.x, centroid.z, -centroid.y]}>
        <mesh renderOrder={998}>
          <sphereGeometry args={[2.6, 12, 12]} />
          <meshBasicMaterial color="#22d3ee" depthTest={false} depthWrite={false} transparent />
        </mesh>
      </group>
      {anchorNode && (
        <TransformControls
          ref={controlsRef}
          object={anchorNode}
          mode="translate"
          showY={allowZ}
          size={1.25}
        />
      )}
    </>
  );
}

export function arrangeSceneObjectsOnBed(
  allObjects: SceneObjectTransform[],
  targetIds: Set<string>,
  printer: PrinterInfo | null,
  spread = false,
): SceneObjectTransform[] {
  const toArrange = allObjects.filter((o) => targetIds.has(o.object_id));
  if (toArrange.length === 0) return allObjects;

  const isDelta = printer?.kinematics === 'delta';
  const maxR = ((printer?.diameter_mm ?? 260) / 2) - 6;
  const maxWidth = isDelta
    ? Math.max(80, ((printer?.diameter_mm ?? 260) * 0.72))
    : Math.max(80, (printer?.bed_mm?.[0] ?? 256) - 16);
  const maxDepth = isDelta
    ? maxWidth
    : Math.max(80, (printer?.bed_mm?.[1] ?? 256) - 16);

  const sorted = [...toArrange].sort((a, b) => {
    const ha = (a.dimensions_mm?.[1] || 40) * ((a.scale_y ?? a.scale_percent) / 100);
    const hb = (b.dimensions_mm?.[1] || 40) * ((b.scale_y ?? b.scale_percent) / 100);
    return hb - ha;
  });

  const packWithSpacing = (spacing: number) => {
    let curX = 0;
    let curY = 0;
    let rowMaxH = 0;
    const placed: Array<{ id: string; px: number; py: number; w: number; h: number }> = [];

    for (const obj of sorted) {
      const w = Math.max(8, (obj.dimensions_mm?.[0] || 40) * ((obj.scale_x ?? obj.scale_percent) / 100));
      const h = Math.max(8, (obj.dimensions_mm?.[1] || 40) * ((obj.scale_y ?? obj.scale_percent) / 100));
      if (curX > 0 && curX + w > maxWidth) {
        curX = 0;
        curY += rowMaxH + spacing;
        rowMaxH = 0;
      }
      placed.push({ id: obj.object_id, px: curX + w / 2, py: curY + h / 2, w, h });
      curX += w + spacing;
      rowMaxH = Math.max(rowMaxH, h);
    }

    const minX = Math.min(...placed.map((p) => p.px - p.w / 2));
    const maxX = Math.max(...placed.map((p) => p.px + p.w / 2));
    const minY = Math.min(...placed.map((p) => p.py - p.h / 2));
    const maxY = Math.max(...placed.map((p) => p.py + p.h / 2));
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;

    const fits = placed.every((p) => {
      const ox = p.px - cx;
      const oy = p.py - cy;
      const hw = p.w / 2;
      const hh = p.h / 2;
      if (isDelta) {
        return (
          Math.hypot(ox - hw, oy - hh) <= maxR &&
          Math.hypot(ox + hw, oy - hh) <= maxR &&
          Math.hypot(ox - hw, oy + hh) <= maxR &&
          Math.hypot(ox + hw, oy + hh) <= maxR
        );
      }
      return Math.abs(ox) + hw <= maxWidth / 2 + 4 && Math.abs(oy) + hh <= maxDepth / 2 + 4;
    });

    return { placed, cx, cy, fits };
  };

  let best = packWithSpacing(4);
  if (spread && toArrange.length >= 2 && best.fits) {
    let lo = 4;
    let hi = Math.min(80, Math.max(20, maxWidth * 0.4));
    for (let i = 0; i < 10; i++) {
      const mid = Math.round(((lo + hi) / 2) * 10) / 10;
      if (mid <= lo + 0.3) break;
      const cand = packWithSpacing(mid);
      if (cand.fits) {
        best = cand;
        lo = mid;
      } else {
        hi = mid;
      }
    }
  }

  const byId = new Map(
    best.placed.map((p) => [
      p.id,
      {
        offset_x: Math.round((p.px - best.cx) * 10) / 10,
        offset_y: Math.round((p.py - best.cy) * 10) / 10,
      },
    ]),
  );

  return allObjects.map((o) => {
    const nextPos = byId.get(o.object_id);
    if (!nextPos) return o;
    return {
      ...o,
      offset_x: nextPos.offset_x,
      offset_y: nextPos.offset_y,
      offset_z: 0,
      drop_to_bed: true,
    };
  });
}

export function doesFootprintFitBed(
  items: Array<{
    offset_x: number;
    offset_y: number;
    dimensions_mm?: [number, number, number] | null;
    scale_percent?: number;
    scale_x?: number | null;
    scale_y?: number | null;
  }>,
  printer: PrinterInfo | null,
): boolean {
  if (!printer) return true;
  const margin = 4;
  if (printer.kinematics === 'delta' && printer.diameter_mm) {
    const maxR = printer.diameter_mm / 2 - margin;
    return items.every((o) => {
      const sp = o.scale_percent ?? 100;
      const w = Math.max(8, (o.dimensions_mm?.[0] || 40) * ((o.scale_x ?? sp) / 100));
      const h = Math.max(8, (o.dimensions_mm?.[1] || 40) * ((o.scale_y ?? sp) / 100));
      return Math.hypot(Math.abs(o.offset_x) + w / 2, Math.abs(o.offset_y) + h / 2) <= maxR;
    });
  }
  if (printer.bed_mm) {
    const halfX = printer.bed_mm[0] / 2 - margin;
    const halfY = printer.bed_mm[1] / 2 - margin;
    return items.every((o) => {
      const sp = o.scale_percent ?? 100;
      const w = Math.max(8, (o.dimensions_mm?.[0] || 40) * ((o.scale_x ?? sp) / 100));
      const h = Math.max(8, (o.dimensions_mm?.[1] || 40) * ((o.scale_y ?? sp) / 100));
      return Math.abs(o.offset_x) + w / 2 <= halfX && Math.abs(o.offset_y) + h / 2 <= halfY;
    });
  }
  return true;
}

export function placeNewSceneObjectsWithoutCollision(
  existingObjects: SceneObjectTransform[],
  newObjects: SceneObjectTransform[],
  printer: PrinterInfo | null,
): SceneObjectTransform[] {
  if (newObjects.length === 0) return [];
  const spacing = 6;
  const isDelta = printer?.kinematics === 'delta';
  const radius = isDelta ? Math.max(60, (printer?.diameter_mm ?? 260) / 2 - 8) : 0;
  const halfW = isDelta ? radius : Math.max(60, (printer?.bed_mm?.[0] ?? 256) / 2 - 8);
  const halfH = isDelta ? radius : Math.max(60, (printer?.bed_mm?.[1] ?? 256) / 2 - 8);

  const getDims = (o: SceneObjectTransform) => ({
    w: Math.max(8, (o.dimensions_mm?.[0] || 30) * ((o.scale_x ?? o.scale_percent) / 100)),
    h: Math.max(8, (o.dimensions_mm?.[1] || 30) * ((o.scale_y ?? o.scale_percent) / 100)),
  });

  const occupied: Array<{ minX: number; maxX: number; minY: number; maxY: number }> =
    existingObjects.map((o) => {
      const { w, h } = getDims(o);
      return {
        minX: o.offset_x - w / 2 - spacing / 2,
        maxX: o.offset_x + w / 2 + spacing / 2,
        minY: o.offset_y - h / 2 - spacing / 2,
        maxY: o.offset_y + h / 2 + spacing / 2,
      };
    });

  const collides = (cx: number, cy: number, w: number, h: number): boolean => {
    const aMinX = cx - w / 2 - spacing / 2;
    const aMaxX = cx + w / 2 + spacing / 2;
    const aMinY = cy - h / 2 - spacing / 2;
    const aMaxY = cy + h / 2 + spacing / 2;
    for (const b of occupied) {
      if (aMinX < b.maxX && aMaxX > b.minX && aMinY < b.maxY && aMaxY > b.minY) {
        return true;
      }
    }
    return false;
  };

  const fitsBed = (cx: number, cy: number, w: number, h: number): boolean => {
    if (isDelta) {
      const corners = [
        [cx - w / 2, cy - h / 2],
        [cx + w / 2, cy - h / 2],
        [cx - w / 2, cy + h / 2],
        [cx + w / 2, cy + h / 2],
      ];
      return corners.every(([x, y]) => Math.hypot(x, y) <= radius);
    }
    return Math.abs(cx) + w / 2 <= halfW && Math.abs(cy) + h / 2 <= halfH;
  };

  return newObjects.map((obj) => {
    const { w, h } = getDims(obj);
    let chosenX: number | null = null;
    let chosenY: number | null = null;

    // Búsqueda espiral/anillo desde el centro hacia afuera
    const step = 10;
    const maxRing = Math.ceil(Math.max(halfW, halfH) / step) + 2;
    outer: for (let ring = 0; ring <= maxRing; ring += 1) {
      for (let gx = -ring; gx <= ring; gx += 1) {
        for (let gy = -ring; gy <= ring; gy += 1) {
          if (Math.abs(gx) !== ring && Math.abs(gy) !== ring) continue;
          const cx = gx * step;
          const cy = gy * step;
          if (!fitsBed(cx, cy, w, h)) continue;
          if (!collides(cx, cy, w, h)) {
            chosenX = cx;
            chosenY = cy;
            break outer;
          }
        }
      }
    }

    if (chosenX === null || chosenY === null) {
      const rightEdge = occupied.length > 0 ? Math.max(...occupied.map((b) => b.maxX)) : 0;
      chosenX = Math.round((rightEdge + w / 2 + spacing) * 10) / 10;
      chosenY = 0;
    }

    occupied.push({
      minX: chosenX - w / 2 - spacing / 2,
      maxX: chosenX + w / 2 + spacing / 2,
      minY: chosenY - h / 2 - spacing / 2,
      maxY: chosenY + h / 2 + spacing / 2,
    });

    return {
      ...obj,
      offset_x: Math.round(chosenX * 10) / 10,
      offset_y: Math.round(chosenY * 10) / 10,
      offset_z: 0,
      drop_to_bed: true,
    };
  });
}

function SingleInstancePreview({
  loaded,
  inst,
  isSelected,
  fitsInVolume,
  ghostMode,
  extruderColors,
  multimaterialParts,
  partExtruderMap,
  activeCadTool,
  isDraggingGizmo,
  supportPaintConfig,
  colorPaintConfig,
  onSelectInstance,
  onSurfaceClick,
  onCommitOffset,
  onDraggingChange,
  onStartDirectDrag,
}: {
  loaded: LoadedRawModel;
  inst: ModelInstanceTransform;
  isSelected: boolean;
  fitsInVolume: boolean;
  ghostMode: boolean;
  extruderColors?: string[];
  multimaterialParts?: MultimaterialPartInfo[];
  partExtruderMap?: Record<string, number>;
  activeCadTool: CadToolMode | null;
  isDraggingGizmo: boolean;
  supportPaintConfig?: SupportPaintBrushConfig;
  colorPaintConfig?: ColorPaintBrushConfig;
  onSelectInstance: () => void;
  onSurfaceClick?: (point: THREE.Vector3) => void;
  onCommitOffset: (next: { offset_x?: number; offset_y?: number; offset_z?: number; rot_x?: number; rot_y?: number; rot_z?: number }) => void;
  onDraggingChange: (dragging: boolean) => void;
  onStartDirectDrag?: (ev: ThreeEvent<PointerEvent>) => void;
}) {
  const groupRef = useRef<THREE.Group | null>(null);
  const latestInstMapRef = useRef<SupportPaintMap>(inst.support_paint_map ?? {});
  latestInstMapRef.current = inst.support_paint_map ?? {};
  const latestInstColorMapRef = useRef<ColorPaintMap>(inst.color_paint_map ?? {});
  latestInstColorMapRef.current = inst.color_paint_map ?? {};
  const [gizmoTarget, setGizmoTarget] = useState<THREE.Group | null>(null);
  const handleGroupRef = useCallback((el: THREE.Group | null) => {
    groupRef.current = el;
    setGizmoTarget((prev) => (prev === el ? prev : el));
  }, []);

  const sx = Math.max(0.01, (inst.scale_x ?? inst.scale_percent) / 100);
  const sy = Math.max(0.01, (inst.scale_y ?? inst.scale_percent) / 100);
  const sz = Math.max(0.01, (inst.scale_z ?? inst.scale_percent) / 100);
  const isUniform = Math.abs(sx - sy) < 1e-4 && Math.abs(sy - sz) < 1e-4;
  const hasRotation = inst.rot_x !== 0 || inst.rot_y !== 0 || inst.rot_z !== 0;

  // Geometría STL base en rotación actual (100% escala) para re-escalar instantáneamente en GPU
  const stlBaseResult = useMemo(() => {
    if (!loaded.stlGeo) return null;
    if (!isUniform && hasRotation) {
      return buildTransformedInstanceGeometry(loaded.stlGeo, inst);
    }
    return buildTransformedInstanceGeometry(loaded.stlGeo, {
      ...inst,
      scale_percent: 100,
      scale_x: null,
      scale_y: null,
      scale_z: null,
    });
  }, [
    loaded.stlGeo,
    inst.rot_x,
    inst.rot_y,
    inst.rot_z,
    isUniform,
    hasRotation,
    !isUniform && hasRotation ? sx : 1,
    !isUniform && hasRotation ? sy : 1,
    !isUniform && hasRotation ? sz : 1,
  ]);

  // Grupo .3MF rotado a escala 100%; la escala se aplica directamente en GPU (<group scale=...>)
  const threeMfBaseResult = useMemo(() => {
    if (!loaded.threeMfGroup) return null;
    const root = new THREE.Group();
    const inner = loaded.threeMfGroup.clone(true);
    const mat = new THREE.Matrix4();

    if (inst.rot_x !== 0 || inst.rot_y !== 0 || inst.rot_z !== 0) {
      const euler = new THREE.Euler(
        THREE.MathUtils.degToRad(inst.rot_x),
        THREE.MathUtils.degToRad(inst.rot_y),
        THREE.MathUtils.degToRad(inst.rot_z),
        'ZYX',
      );
      mat.premultiply(new THREE.Matrix4().makeRotationFromEuler(euler));
    }
    mat.premultiply(new THREE.Matrix4().makeRotationX(-Math.PI / 2));

    let meshIdx = 0;
    inner.traverse((child) => {
      const m = child as THREE.Mesh;
      if (!m.isMesh || !m.geometry) return;
      m.castShadow = !ghostMode;
      m.receiveShadow = !ghostMode;

      if (ghostMode) {
        m.material = new THREE.MeshBasicMaterial({
          color: '#22c55e',
          transparent: true,
          opacity: 0.16,
          depthWrite: false,
          side: THREE.DoubleSide,
        });
        return;
      }

      if (m.userData?.paintedExtruderGroups) {
        const paintedPalette = (m.userData.paintedPalette as string[] | undefined) || [];
        const fallbackPalette = ['#EC8B20', '#1C1A18', '#E1DDDC', '#DB3B25'];
        m.material = [0, 1, 2, 3].map((slotIdx) => {
          const mappedSlot = partExtruderMap?.[`zone_${slotIdx}`] ?? slotIdx;
          const hex = !fitsInVolume
            ? '#f87171'
            : extruderColors?.[mappedSlot] || extruderColors?.[slotIdx] || paintedPalette[slotIdx] || fallbackPalette[slotIdx];
          return new THREE.MeshStandardMaterial({
            color: hex,
            roughness: 0.42,
            metalness: 0.12,
          });
        });
        meshIdx += 1;
        return;
      }

      const partInfo = multimaterialParts?.[meshIdx];
      meshIdx += 1;
      const mappedExt =
        partInfo && partExtruderMap?.[partInfo.part_id]
          ? partExtruderMap[partInfo.part_id]
          : partInfo?.extruder;

      let hexColor: string | null = null;
      if (!fitsInVolume) {
        hexColor = '#f87171';
      } else if (mappedExt && extruderColors && extruderColors[mappedExt - 1]) {
        hexColor = extruderColors[mappedExt - 1];
      } else if (partInfo?.color_hex) {
        hexColor = partInfo.color_hex;
      }

      if (hexColor) {
        m.material = new THREE.MeshStandardMaterial({
          color: hexColor,
          roughness: 0.42,
          metalness: 0.12,
        });
      }
    });

    inner.applyMatrix4(mat);
    inner.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(inner);
    if (!box.isEmpty()) {
      const cx = (box.min.x + box.max.x) / 2;
      const cz = (box.min.z + box.max.z) / 2;
      inner.position.x -= cx;
      inner.position.y -= box.min.y;
      inner.position.z -= cz;
      inner.updateMatrixWorld(true);
    }

    root.add(inner);
    return root;
  }, [
    loaded.threeMfGroup,
    inst.rot_x,
    inst.rot_y,
    inst.rot_z,
    ghostMode,
    fitsInVolume,
    extruderColors,
    multimaterialParts,
    partExtruderMap,
  ]);

  useEffect(() => {
    return () => {
      if (!threeMfBaseResult) return;
      threeMfBaseResult.traverse((child) => {
        const m = child as THREE.Mesh;
        if (!m.isMesh || !m.material) return;
        if (Array.isArray(m.material)) {
          m.material.forEach((mat) => mat.dispose());
        } else {
          m.material.dispose();
        }
      });
    };
  }, [threeMfBaseResult]);

  useEffect(() => {
    return () => {
      stlBaseResult?.geo.dispose();
    };
  }, [stlBaseResult]);

  useEffect(() => {
    return () => {
      threeMfBaseResult?.traverse((child) => {
        const m = child as THREE.Mesh;
        if (m.isMesh && m.material) {
          if (Array.isArray(m.material)) m.material.forEach((mt) => mt.dispose());
          else m.material.dispose();
        }
      });
    };
  }, [threeMfBaseResult]);

  const gpuScale: [number, number, number] =
    loaded.stlGeo && !isUniform && hasRotation ? [1, 1, 1] : [sx, sz, sy];

  const worldPos: [number, number, number] = [
    inst.offset_x,
    inst.drop_to_bed ? 0 : inst.offset_z,
    -inst.offset_y,
  ];

  // Garantía física post-render: calcular vértices reales en mundo y asentar minY == 0.00 mm
  useEffect(() => {
    const grp = groupRef.current;
    if (!grp || !inst.drop_to_bed) return;
    const snapToBed = () => {
      grp.position.set(inst.offset_x, 0, -inst.offset_y);
      const realBox = computeRealWorldBounds(grp);
      if (!realBox.isEmpty() && Math.abs(realBox.min.y) > 0.01) {
        grp.position.y -= realBox.min.y;
        grp.updateMatrixWorld(true);
      }
    };
    snapToBed();
    const raf = window.requestAnimationFrame(snapToBed);
    return () => window.cancelAnimationFrame(raf);
  }, [
    inst.drop_to_bed,
    inst.offset_x,
    inst.offset_y,
    inst.rot_x,
    inst.rot_y,
    inst.rot_z,
    sx,
    sy,
    sz,
    stlBaseResult,
    threeMfBaseResult,
  ]);

  const showMoveGizmo = !ghostMode && isSelected && activeCadTool === 'move';
  const showRotateGizmo = !ghostMode && isSelected && activeCadTool === 'rotate';

  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    if (ghostMode) return;
    e.stopPropagation();
    if (activeCadTool === 'measure' && onSurfaceClick) {
      onSurfaceClick(e.point.clone());
    } else if (supportPaintConfig?.active && !supportPaintConfig.isTarget) {
      onSelectInstance();
    } else if (supportPaintConfig?.active && supportPaintConfig.isTarget) {
      return;
    } else if (!isDraggingGizmo) {
      onSelectInstance();
    }
  };

  const threeMfPaintGeo = useMemo(() => {
    if (stlBaseResult || !threeMfBaseResult) return null;
    threeMfBaseResult.updateMatrixWorld(true);
    const invRoot = threeMfBaseResult.matrixWorld.clone().invert();
    const posChunks: Float32Array[] = [];
    const normChunks: Float32Array[] = [];
    let totalVerts = 0;
    let triOffset = 0;
    const relMat = new THREE.Matrix4();
    const vTmp = new THREE.Vector3();
    const nTmp = new THREE.Vector3();
    const normMat = new THREE.Matrix3();

    threeMfBaseResult.traverse((child) => {
      const m = child as THREE.Mesh;
      if (!m.isMesh || !m.geometry?.attributes?.position) return;
      const g = m.geometry;
      const triCount = getGeometryTriangleCount(g);
      m.userData.__triOffset = triOffset;
      triOffset += triCount;
      if (triCount <= 0) return;

      m.updateMatrixWorld(true);
      relMat.multiplyMatrices(invRoot, m.matrixWorld);
      normMat.getNormalMatrix(relMat);

      const posAttr = g.attributes.position;
      const normAttr = g.attributes.normal;
      const idxAttr = g.index;
      const vCount = triCount * 3;
      const pArr = new Float32Array(vCount * 3);
      const nArr = new Float32Array(vCount * 3);

      for (let i = 0; i < vCount; i++) {
        const vi = idxAttr ? idxAttr.getX(i) : i;
        vTmp.fromBufferAttribute(posAttr, vi).applyMatrix4(relMat);
        pArr[i * 3] = vTmp.x;
        pArr[i * 3 + 1] = vTmp.y;
        pArr[i * 3 + 2] = vTmp.z;
        if (normAttr) {
          nTmp.fromBufferAttribute(normAttr, vi).applyMatrix3(normMat).normalize();
          nArr[i * 3] = nTmp.x;
          nArr[i * 3 + 1] = nTmp.y;
          nArr[i * 3 + 2] = nTmp.z;
        }
      }
      posChunks.push(pArr);
      normChunks.push(nArr);
      totalVerts += vCount;
    });

    if (totalVerts === 0) return null;
    const mergedPos = new Float32Array(totalVerts * 3);
    const mergedNorm = new Float32Array(totalVerts * 3);
    let offset = 0;
    for (let k = 0; k < posChunks.length; k++) {
      mergedPos.set(posChunks[k], offset);
      mergedNorm.set(normChunks[k], offset);
      offset += posChunks[k].length;
    }
    const mergedGeo = new THREE.BufferGeometry();
    mergedGeo.setAttribute('position', new THREE.BufferAttribute(mergedPos, 3));
    mergedGeo.setAttribute('normal', new THREE.BufferAttribute(mergedNorm, 3));
    if (!mergedNorm.some((v) => v !== 0)) {
      mergedGeo.computeVertexNormals();
    }
    mergedGeo.computeBoundingBox();
    mergedGeo.computeBoundingSphere();
    return mergedGeo;
  }, [stlBaseResult, threeMfBaseResult]);

  useEffect(() => () => threeMfPaintGeo?.dispose(), [threeMfPaintGeo]);

  const paintTargetGeo = stlBaseResult?.geo ?? threeMfPaintGeo;

  const resolvePaintTarget = (hitMesh: THREE.Mesh, rawFaceIdx?: number | null) => {
    if (stlBaseResult) {
      return { targetMesh: hitMesh, targetFaceIdx: rawFaceIdx ?? undefined };
    }
    if (!threeMfBaseResult || !paintTargetGeo) return null;
    threeMfBaseResult.updateMatrixWorld(true);
    const proxy = new THREE.Mesh(paintTargetGeo);
    proxy.matrixAutoUpdate = false;
    proxy.matrixWorld.copy(threeMfBaseResult.matrixWorld);
    const triOff = (hitMesh.userData?.__triOffset as number | undefined) ?? 0;
    return {
      targetMesh: proxy,
      targetFaceIdx: rawFaceIdx != null ? rawFaceIdx + triOff : undefined,
    };
  };

  const applySinglePaintAtEvent = (
    e: ThreeEvent<PointerEvent>,
    isMove: boolean,
  ) => {
    if (!supportPaintConfig?.active || !paintTargetGeo || !groupRef.current) return;
    if (!supportPaintConfig.isTarget) {
      if (!isMove) onSelectInstance();
      return;
    }
    const hitMesh = e.object as THREE.Mesh | undefined;
    if (!hitMesh || !hitMesh.geometry) return;
    const resolved = resolvePaintTarget(hitMesh, e.faceIndex);
    if (!resolved) return;
    const { targetMesh, targetFaceIdx } = resolved;
    hitMesh.updateMatrixWorld(true);
    const worldNormal = e.face
      ? e.face.normal.clone().transformDirection(hitMesh.matrixWorld).normalize()
      : new THREE.Vector3(0, 1, 0);
    supportPaintConfig.onHoverMeshChange?.(true);
    supportPaintConfig.onHoverCursor({
      pos: [e.point.x, e.point.y, e.point.z],
      normal: [worldNormal.x, worldNormal.y, worldNormal.z],
    });
    if (!isMove) {
      supportPaintConfig.onPaintingChange?.(true);
    }
    if (isMove && !(e.buttons & 1) && !(e.buttons & 2)) return;
    if (isMove && (supportPaintConfig.tool === 'smart_fill' || supportPaintConfig.tool === 'planar')) return;
    const effAction: SupportPaintValue = e.shiftKey
      ? 0
      : e.button === 2 || (e.buttons & 2) !== 0
        ? 2
        : supportPaintConfig.action;
    const curMap = latestInstMapRef.current;
    let nextMap: SupportPaintMap | null = null;
    if (supportPaintConfig.tool === 'planar' && targetFaceIdx != null) {
      nextMap = paintPlanarOnMesh(
        targetMesh,
        targetFaceIdx,
        supportPaintConfig.planeOffsetMm ?? 0.5,
        supportPaintConfig.planarConnected ?? false,
        effAction,
        curMap,
      );
    } else if (supportPaintConfig.tool === 'smart_fill' && targetFaceIdx != null) {
      nextMap = smartFillOnGeometry(
        paintTargetGeo,
        targetFaceIdx,
        supportPaintConfig.smartFillAngle,
        effAction,
        supportPaintConfig.overhangsOnly,
        supportPaintConfig.overhangThresholdDeg,
        curMap,
      );
    } else {
      nextMap = paintSphereWorldOnMesh(
        targetMesh,
        e.point,
        supportPaintConfig.radiusMm,
        effAction,
        supportPaintConfig.overhangsOnly,
        supportPaintConfig.overhangThresholdDeg,
        curMap,
        targetFaceIdx,
      );
    }
    if (nextMap) {
      latestInstMapRef.current = nextMap;
      supportPaintConfig.onUpdatePaintMap(nextMap);
    }
  };

  const applySingleColorPaintAtEvent = (
    e: ThreeEvent<PointerEvent>,
    isMove: boolean,
  ) => {
    if (!colorPaintConfig?.active || !paintTargetGeo || !groupRef.current) return;
    if (!colorPaintConfig.isTarget) {
      if (!isMove) onSelectInstance();
      return;
    }
    const hitMesh = e.object as THREE.Mesh | undefined;
    if (!hitMesh || !hitMesh.geometry) return;
    const resolved = resolvePaintTarget(hitMesh, e.faceIndex);
    if (!resolved) return;
    const { targetMesh, targetFaceIdx } = resolved;
    hitMesh.updateMatrixWorld(true);
    const worldNormal = e.face
      ? e.face.normal.clone().transformDirection(hitMesh.matrixWorld).normalize()
      : new THREE.Vector3(0, 1, 0);
    colorPaintConfig.onHoverMeshChange?.(true);
    colorPaintConfig.onHoverCursor({
      pos: [e.point.x, e.point.y, e.point.z],
      normal: [worldNormal.x, worldNormal.y, worldNormal.z],
    });
    if (!isMove) {
      colorPaintConfig.onPaintingChange?.(true);
    }
    if (isMove && !(e.buttons & 1) && !(e.buttons & 2)) return;
    if (isMove && colorPaintConfig.tool !== 'sphere') return;
    const effExt = e.shiftKey || e.button === 2 || (e.buttons & 2) !== 0 ? 0 : colorPaintConfig.extruder;
    const curMap = latestInstColorMapRef.current;
    let nextMap: ColorPaintMap | null = null;
    if (colorPaintConfig.tool === 'smart_fill' && targetFaceIdx != null) {
      nextMap = paintColorSmartFillOnGeometry(
        paintTargetGeo,
        targetFaceIdx,
        colorPaintConfig.smartFillAngle,
        effExt,
        curMap,
      );
    } else if (colorPaintConfig.tool === 'height_range') {
      nextMap = paintColorHeightRangeOnMesh(
        targetMesh,
        e.point,
        colorPaintConfig.heightBandMm,
        effExt,
        curMap,
      );
    } else if (colorPaintConfig.tool === 'triangle' && targetFaceIdx != null) {
      nextMap = paintColorTriangleOnGeometry(paintTargetGeo, targetFaceIdx, effExt, curMap);
    } else {
      nextMap = paintColorSphereWorldOnMesh(
        targetMesh,
        e.point,
        colorPaintConfig.radiusMm,
        effExt,
        curMap,
      );
    }
    if (nextMap) {
      latestInstColorMapRef.current = nextMap;
      colorPaintConfig.onUpdateColorMap(nextMap);
    }
  };

  const singleColorOverlayGeo = useMemo(() => {
    if (!paintTargetGeo || ghostMode) return null;
    const cMap = inst.color_paint_map ?? {};
    if (Object.keys(cMap).length === 0) return null;
    return buildColorPaintOverlayGeometry(
      paintTargetGeo,
      cMap,
      (extruderColors && extruderColors.length > 0 ? extruderColors : colorPaintConfig?.extruderColors) ?? [],
    );
  }, [paintTargetGeo, ghostMode, inst.color_paint_map, colorPaintConfig?.extruderColors, extruderColors]);

  useEffect(() => () => singleColorOverlayGeo?.dispose(), [singleColorOverlayGeo]);

  useEffect(() => {
    if (paintTargetGeo && colorPaintConfig?.isTarget) {
      colorPaintConfig.onReportTriCount?.(getGeometryTriangleCount(paintTargetGeo));
    }
  }, [paintTargetGeo, colorPaintConfig?.isTarget]);

  const singleSupportOverlayGeo = useMemo(() => {
    if (!paintTargetGeo || ghostMode) return null;
    const pMap = inst.support_paint_map ?? {};
    const showOverhangs = Boolean(
      supportPaintConfig?.active &&
      supportPaintConfig?.isTarget &&
      supportPaintConfig?.highlightOverhangs,
    );
    if (Object.keys(pMap).length === 0 && !showOverhangs) return null;
    return buildSupportPaintOverlayGeometry(
      paintTargetGeo,
      pMap,
      showOverhangs,
      supportPaintConfig?.overhangThresholdDeg ?? 40,
    );
  }, [
    paintTargetGeo,
    ghostMode,
    inst.support_paint_map,
    supportPaintConfig?.active,
    supportPaintConfig?.isTarget,
    supportPaintConfig?.highlightOverhangs,
    supportPaintConfig?.overhangThresholdDeg,
  ]);

  useEffect(() => () => singleSupportOverlayGeo?.dispose(), [singleSupportOverlayGeo]);

  useEffect(() => {
    if (paintTargetGeo && supportPaintConfig?.isTarget) {
      supportPaintConfig.onReportTriCount?.(getGeometryTriangleCount(paintTargetGeo));
    }
  }, [paintTargetGeo, supportPaintConfig?.isTarget]);

  const commitGizmo = () => {
    onDraggingChange(false);
    const grp = groupRef.current;
    if (!grp) return;

    if (activeCadTool === 'move') {
      const nextX = Math.round(grp.position.x * 10) / 10;
      const nextY = Math.round(-grp.position.z * 10) / 10;
      const nextZ = inst.drop_to_bed ? 0 : Math.round(grp.position.y * 10) / 10;
      grp.position.set(nextX, nextZ, -nextY);
      onCommitOffset({ offset_x: nextX, offset_y: nextY, offset_z: nextZ });
    } else if (activeCadTool === 'rotate') {
      const nextRot = computeRotateGizmoEuler(grp, inst);
      grp.rotation.set(0, 0, 0);
      grp.position.set(...worldPos);
      onCommitOffset(nextRot);
    }
  };

  const handlePointerMove = (e: ThreeEvent<PointerEvent>) => {
    if (ghostMode) return;
    if (supportPaintConfig?.active) {
      e.stopPropagation();
      applySinglePaintAtEvent(e, true);
      return;
    }
    if (colorPaintConfig?.active) {
      e.stopPropagation();
      applySingleColorPaintAtEvent(e, true);
      return;
    }
    if (e.buttons !== 1) return;
    if (activeCadTool === 'support_blocker' && onSurfaceClick) {
      e.stopPropagation();
      onSurfaceClick(e.point.clone());
    }
  };

  const overlaysContent = (
    <>
      {singleColorOverlayGeo && (
        <mesh geometry={singleColorOverlayGeo} scale={gpuScale} renderOrder={9} raycast={() => null}>
          <meshStandardMaterial
            vertexColors
            roughness={0.35}
            metalness={0.08}
            side={THREE.DoubleSide}
            polygonOffset
            polygonOffsetFactor={-1}
            polygonOffsetUnits={-1}
          />
        </mesh>
      )}
      {singleSupportOverlayGeo && (
        <mesh geometry={singleSupportOverlayGeo} scale={gpuScale} renderOrder={10} raycast={() => null}>
          <meshBasicMaterial
            vertexColors
            transparent
            opacity={0.85}
            side={THREE.DoubleSide}
            polygonOffset
            polygonOffsetFactor={-1}
            polygonOffsetUnits={-1}
            depthWrite={false}
          />
        </mesh>
      )}
    </>
  );

  const innerContent = threeMfBaseResult ? (
    <>
      <primitive
        object={threeMfBaseResult}
        scale={gpuScale}
        onClick={handleClick}
        onPointerDown={(e: ThreeEvent<PointerEvent>) => {
          if (supportPaintConfig?.active) {
            e.stopPropagation();
            applySinglePaintAtEvent(e, false);
            return;
          }
          if (colorPaintConfig?.active) {
            e.stopPropagation();
            applySingleColorPaintAtEvent(e, false);
            return;
          }
          if (
            !ghostMode &&
            isSelected &&
            e.button === 0 &&
            activeCadTool !== 'cut' &&
            activeCadTool !== 'measure' &&
            activeCadTool !== 'lay_on_face' &&
            onStartDirectDrag
          ) {
            e.stopPropagation();
            onStartDirectDrag(e);
          }
        }}
        onPointerMove={handlePointerMove}
        onPointerOut={() => {
          if (supportPaintConfig?.active) {
            supportPaintConfig.onHoverCursor(null);
            supportPaintConfig.onHoverMeshChange?.(false);
          }
          if (colorPaintConfig?.active) {
            colorPaintConfig.onHoverCursor(null);
            colorPaintConfig.onHoverMeshChange?.(false);
          }
        }}
        onContextMenu={(e: ThreeEvent<MouseEvent>) => {
          if (supportPaintConfig?.active || colorPaintConfig?.active) {
            e.stopPropagation();
            e.nativeEvent.preventDefault();
          }
        }}
      />
      {overlaysContent}
    </>
  ) : stlBaseResult ? (
    <>
      <mesh
        geometry={stlBaseResult.geo}
        scale={gpuScale}
        castShadow={!ghostMode}
        receiveShadow={!ghostMode}
        onClick={handleClick}
        onPointerDown={(e) => {
          if (supportPaintConfig?.active) {
            e.stopPropagation();
            applySinglePaintAtEvent(e, false);
            return;
          }
          if (colorPaintConfig?.active) {
            e.stopPropagation();
            applySingleColorPaintAtEvent(e, false);
            return;
          }
          if (
            !ghostMode &&
            isSelected &&
            e.button === 0 &&
            activeCadTool !== 'cut' &&
            activeCadTool !== 'measure' &&
            activeCadTool !== 'lay_on_face' &&
            onStartDirectDrag
          ) {
            e.stopPropagation();
            onStartDirectDrag(e);
          }
        }}
        onPointerMove={handlePointerMove}
        onPointerOut={() => {
          if (supportPaintConfig?.active) {
            supportPaintConfig.onHoverCursor(null);
            supportPaintConfig.onHoverMeshChange?.(false);
          }
          if (colorPaintConfig?.active) {
            colorPaintConfig.onHoverCursor(null);
            colorPaintConfig.onHoverMeshChange?.(false);
          }
        }}
        onContextMenu={(e) => {
          if (supportPaintConfig?.active || colorPaintConfig?.active) {
            e.stopPropagation();
            e.nativeEvent.preventDefault();
          }
        }}
      >
        {ghostMode ? (
          <meshBasicMaterial
            color="#22c55e"
            transparent
            opacity={0.16}
            depthWrite={false}
            side={THREE.DoubleSide}
          />
        ) : (
          <meshStandardMaterial
            color={fitsInVolume ? (isSelected ? '#cbd5e1' : '#94a3b8') : '#f87171'}
            emissive={fitsInVolume ? (isSelected ? '#083344' : '#0f172a') : '#450a0a'}
            emissiveIntensity={fitsInVolume ? (isSelected ? 0.22 : 0.08) : 0.25}
            roughness={0.42}
            metalness={0.18}
          />
        )}
      </mesh>
      {overlaysContent}
    </>
  ) : null;

  return (
    <>
      <group ref={handleGroupRef} position={worldPos}>
        {innerContent}
      </group>
      {(showMoveGizmo || showRotateGizmo) && gizmoTarget && (
        <TransformControls
          object={gizmoTarget}
          mode={showMoveGizmo ? 'translate' : 'rotate'}
          showY={showRotateGizmo || !inst.drop_to_bed}
          size={0.75}
          onMouseDown={() => onDraggingChange(true)}
          onMouseUp={commitGizmo}
        />
      )}
    </>
  );
}

function SupportPreviewOverlay({
  pieces,
  previewMode,
  previewStyle = 'organic',
}: {
  pieces: SupportPieceRecommendation[];
  previewMode: 'tree' | 'normal';
  previewStyle?: string;
}) {
  const effectiveStyle =
    previewStyle && previewStyle !== 'default'
      ? previewStyle
      : previewMode === 'normal'
        ? 'snug'
        : 'organic';

  const treeMeshes = useMemo(() => {
    if (previewMode !== 'tree') return [];
    const radiusScale =
      effectiveStyle === 'tree_slim'
        ? 0.6
        : effectiveStyle === 'tree_strong'
          ? 1.4
          : 1.0;
    const baseFlangeScale = effectiveStyle === 'tree_strong' ? 2.1 : 1.55;
    const items: Array<{
      key: string;
      tubeGeo: THREE.TubeGeometry;
      contactPos: [number, number, number];
      basePos: [number, number, number];
      radius: number;
      baseFlangeScale: number;
    }> = [];
    for (let pIdx = 0; pIdx < pieces.length; pIdx += 1) {
      const piece = pieces[pIdx];
      if (!piece?.contact_clusters?.length) continue;
      for (let cIdx = 0; cIdx < piece.contact_clusters.length; cIdx += 1) {
        const cl = piece.contact_clusters[cIdx];
        if (effectiveStyle === 'tree_hybrid' && cl.is_flat) continue;
        const [cx, cy, cz] = cl.position;
        const [bx, by, bz] = cl.base_position;
        const pBase = new THREE.Vector3(bx, Math.max(0, bz), -by);
        const pTop = new THREE.Vector3(cx, Math.max(0.4, cz), -cy);
        if (pBase.distanceTo(pTop) < 0.8) continue;

        const dirX = pTop.x - pBase.x;
        const dirZ = pTop.z - pBase.z;
        const h = pTop.y - pBase.y;
        const pMid1 = new THREE.Vector3(
          pBase.x + dirX * 0.08,
          pBase.y + h * 0.42,
          pBase.z + dirZ * 0.08,
        );
        const pMid2 = new THREE.Vector3(
          pBase.x + dirX * 0.45,
          pBase.y + h * 0.78,
          pBase.z + dirZ * 0.45,
        );
        const curve = new THREE.CatmullRomCurve3([pBase, pMid1, pMid2, pTop]);
        const r =
          Math.max(0.75, Math.min(3.2, (cl.radius_mm || 2.4) * 0.5)) * radiusScale;
        const tubeGeo = new THREE.TubeGeometry(curve, 16, r, 10, false);
        items.push({
          key: `tree-${pIdx}-${cIdx}`,
          tubeGeo,
          contactPos: [pTop.x, pTop.y, pTop.z],
          basePos: [pBase.x, pBase.y, pBase.z],
          radius: r,
          baseFlangeScale,
        });
      }
    }
    return items;
  }, [pieces, previewMode, effectiveStyle]);

  useEffect(() => {
    return () => {
      for (const item of treeMeshes) {
        item.tubeGeo.dispose();
      }
    };
  }, [treeMeshes]);

  const hybridFlatBlocks =
    previewMode === 'tree' && effectiveStyle === 'tree_hybrid'
      ? pieces.flatMap((piece, pIdx) =>
        (piece.contact_clusters || [])
          .map((cl, cIdx) => ({ cl, cIdx }))
          .filter(({ cl }) => cl.is_flat)
          .map(({ cl, cIdx }) => {
            const [cx, cy, cz] = cl.position;
            const [bx, by, bz] = cl.base_position;
            const h = Math.max(0.8, cz - Math.max(0, bz));
            const w = Math.max(2.0, Math.min(11.0, (cl.radius_mm || 2.4) * 1.25));
            return (
              <mesh
                key={`hyb-${pIdx}-${cIdx}`}
                position={[(cx + bx) * 0.5, Math.max(0, bz) + h * 0.5, -((cy + by) * 0.5)]}
                raycast={() => null}
              >
                <boxGeometry args={[w, h, w]} />
                <meshStandardMaterial
                  color="#38bdf8"
                  emissive="#0369a1"
                  emissiveIntensity={0.22}
                  transparent
                  opacity={0.4}
                  depthWrite={false}
                />
              </mesh>
            );
          }),
      )
      : null;

  if (previewMode === 'tree') {
    const branchColor =
      effectiveStyle === 'tree_slim'
        ? '#34d399'
        : effectiveStyle === 'tree_strong'
          ? '#0d9488'
          : '#2dd4bf';
    return (
      <group>
        {treeMeshes.map((item) => (
          <group key={item.key}>
            <mesh geometry={item.tubeGeo} raycast={() => null}>
              <meshStandardMaterial
                color={branchColor}
                emissive="#0f766e"
                emissiveIntensity={0.25}
                transparent
                opacity={0.48}
                depthWrite={false}
              />
            </mesh>
            <mesh position={[item.basePos[0], item.basePos[1] + 1.8, item.basePos[2]]} raycast={() => null}>
              <cylinderGeometry
                args={[
                  item.radius * 1.05,
                  item.radius * (item.baseFlangeScale + 0.65),
                  3.6,
                  16,
                ]}
              />
              <meshStandardMaterial
                color={branchColor}
                emissive="#0f766e"
                emissiveIntensity={0.22}
                transparent
                opacity={0.5}
                depthWrite={false}
              />
            </mesh>
            <mesh position={[item.basePos[0], item.basePos[1] + 0.18, item.basePos[2]]} raycast={() => null}>
              <cylinderGeometry
                args={[
                  item.radius * (item.baseFlangeScale + 1.3),
                  item.radius * (item.baseFlangeScale + 1.4),
                  0.35,
                  20,
                ]}
              />
              <meshBasicMaterial color="#14b8a6" transparent opacity={0.35} depthWrite={false} />
            </mesh>
            <mesh position={item.contactPos} raycast={() => null}>
              <sphereGeometry args={[item.radius * 1.05, 10, 8]} />
              <meshBasicMaterial color="#5eead4" transparent opacity={0.55} depthWrite={false} />
            </mesh>
          </group>
        ))}
        {hybridFlatBlocks}
      </group>
    );
  }

  const isGrid = effectiveStyle === 'grid';
  return (
    <group>
      {pieces.flatMap((piece, pIdx) =>
        (piece.contact_clusters || []).map((cl, cIdx) => {
          const [cx, cy, cz] = cl.position;
          const [bx, by, bz] = cl.base_position;
          const baseZ = Math.max(0, bz);
          const h = Math.max(0.8, cz - baseZ);
          const midX = (cx + bx) * 0.5;
          const midY = baseZ + h * 0.5;
          const midZ = -((cy + by) * 0.5);
          const colR = Math.max(0.95, Math.min(5.5, (cl.radius_mm || 2.4) * 0.62));
          if (isGrid) {
            const boxW = colR * 2.35;
            return (
              <group key={`grid-${pIdx}-${cIdx}`}>
                <mesh position={[midX, midY, midZ]} raycast={() => null}>
                  <boxGeometry args={[boxW, h, boxW]} />
                  <meshStandardMaterial
                    color="#60a5fa"
                    emissive="#1d4ed8"
                    emissiveIntensity={0.22}
                    transparent
                    opacity={0.38}
                    depthWrite={false}
                  />
                </mesh>
                <mesh position={[bx, baseZ + 0.25, -by]} raycast={() => null}>
                  <boxGeometry args={[boxW * 1.35, 0.5, boxW * 1.35]} />
                  <meshBasicMaterial color="#93c5fd" transparent opacity={0.45} depthWrite={false} />
                </mesh>
              </group>
            );
          }
          return (
            <group key={`norm-${pIdx}-${cIdx}`}>
              <mesh position={[midX, midY, midZ]} raycast={() => null}>
                <cylinderGeometry args={[colR * 0.9, colR * 0.96, h, 10]} />
                <meshStandardMaterial
                  color="#38bdf8"
                  emissive="#0369a1"
                  emissiveIntensity={0.25}
                  transparent
                  opacity={0.42}
                  depthWrite={false}
                />
              </mesh>
              <mesh position={[cx, cz, -cy]} raycast={() => null}>
                <cylinderGeometry args={[colR * 1.05, colR * 0.9, 0.45, 10]} />
                <meshBasicMaterial color="#7dd3fc" transparent opacity={0.55} depthWrite={false} />
              </mesh>
            </group>
          );
        }),
      )}
    </group>
  );
}

function CutPlaneOverlay({
  cutZMm,
  tiltXDeg,
  tiltYDeg,
  bedSpan,
}: {
  cutZMm: number;
  tiltXDeg: number;
  tiltYDeg: number;
  bedSpan: number;
}) {
  const rotEuler = useMemo(() => {
    const qSlicer = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(THREE.MathUtils.degToRad(tiltXDeg), THREE.MathUtils.degToRad(tiltYDeg), 0, 'XYZ'),
    );
    const qZ2Y = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
    const qThree = qZ2Y.clone().multiply(qSlicer).multiply(qZ2Y.clone().invert());
    return new THREE.Euler().setFromQuaternion(qThree);
  }, [tiltXDeg, tiltYDeg]);

  const boxEdgeGeo = useMemo(() => {
    const b = new THREE.BoxGeometry(bedSpan * 0.85, 0.2, bedSpan * 0.85);
    const e = new THREE.EdgesGeometry(b);
    b.dispose();
    return e;
  }, [bedSpan]);

  useEffect(() => {
    return () => {
      boxEdgeGeo.dispose();
    };
  }, [boxEdgeGeo]);

  return (
    <group position={[0, cutZMm, 0]} rotation={rotEuler}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} raycast={() => null}>
        <planeGeometry args={[bedSpan * 0.85, bedSpan * 0.85]} />
        <meshBasicMaterial
          color="#06b6d4"
          transparent
          opacity={0.22}
          side={THREE.DoubleSide}
          depthWrite={false}
        />
      </mesh>
      <lineSegments geometry={boxEdgeGeo}>
        <lineBasicMaterial color="#22d3ee" />
      </lineSegments>
    </group>
  );
}

function LayOnFaceMarkers({
  candidates,
  offsetX,
  offsetY,
  offsetZ,
  onPickCandidate,
}: {
  candidates: LayOnFaceCandidate[];
  offsetX: number;
  offsetY: number;
  offsetZ: number;
  onPickCandidate: (cand: LayOnFaceCandidate) => void;
}) {
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  return (
    <group position={[offsetX, offsetZ, -offsetY]}>
      {candidates.map((cand) => {
        const pos = new THREE.Vector3(cand.center[0], cand.center[2], -cand.center[1]);
        const nrm = new THREE.Vector3(
          cand.normal[0],
          cand.normal[2],
          -cand.normal[1],
        ).normalize();
        const quat = new THREE.Quaternion().setFromUnitVectors(
          new THREE.Vector3(0, 0, 1),
          nrm,
        );
        const radius = Math.min(18, Math.max(4.5, Math.sqrt(cand.area_mm2 / Math.PI) * 0.35));
        const isHov = hoveredId === cand.face_id;
        return (
          <mesh
            key={cand.face_id}
            position={pos.clone().addScaledVector(nrm, 0.8)}
            quaternion={quat}
            onPointerOver={(e) => {
              e.stopPropagation();
              setHoveredId(cand.face_id);
            }}
            onPointerOut={() => setHoveredId(null)}
            onClick={(e) => {
              e.stopPropagation();
              onPickCandidate(cand);
            }}
          >
            <circleGeometry args={[radius, 28]} />
            <meshBasicMaterial
              color={isHov ? '#34d399' : '#22d3ee'}
              transparent
              opacity={isHov ? 0.85 : 0.55}
              side={THREE.DoubleSide}
              depthWrite={false}
            />
          </mesh>
        );
      })}
    </group>
  );
}

function MeasureOverlay({
  points,
  pointDiameterMm = 0.8,
}: {
  points: THREE.Vector3[];
  pointDiameterMm?: number;
}) {
  const radius = Math.max(0.1, pointDiameterMm / 2);
  const lineObj = useMemo(() => {
    const g = new THREE.BufferGeometry();
    if (points.length === 2) {
      g.setFromPoints(points);
    }
    const m = new THREE.LineBasicMaterial({ color: '#facc15' });
    return new THREE.Line(g, m);
  }, [points]);

  useEffect(() => {
    return () => {
      lineObj.geometry.dispose();
      (lineObj.material as THREE.Material).dispose();
    };
  }, [lineObj]);

  return (
    <group>
      {points.map((pt, i) => (
        <mesh key={i} position={pt}>
          <sphereGeometry args={[radius, 16, 16]} />
          <meshBasicMaterial color={i === 0 ? '#22d3ee' : '#f59e0b'} />
        </mesh>
      ))}
      {points.length === 2 && <primitive object={lineObj} />}
    </group>
  );
}

function NozzleHead3D({
  position,
  colorHex,
}: {
  position: [number, number, number];
  colorHex: string;
}) {
  return (
    <group position={position}>
      {/* Punta fina metálica del nozzle tocando exactamente (0,0,0) local */}
      <mesh position={[0, 3.2, 0]} rotation={[Math.PI, 0, 0]}>
        <coneGeometry args={[2.1, 6.4, 20]} />
        <meshStandardMaterial
          color="#fbbf24"
          metalness={0.85}
          roughness={0.25}
          transparent
          opacity={0.88}
        />
      </mesh>
      {/* Anillo indicador de extrusor activo (T0-T3) */}
      <mesh position={[0, 1.4, 0]}>
        <cylinderGeometry args={[1.45, 1.05, 1.1, 20]} />
        <meshStandardMaterial
          color={colorHex}
          emissive={colorHex}
          emissiveIntensity={0.85}
          roughness={0.2}
        />
      </mesh>
      {/* Bloque calefactor */}
      <mesh position={[0, 9.2, 0]}>
        <boxGeometry args={[11, 5.6, 11]} />
        <meshStandardMaterial
          color="#94a3b8"
          metalness={0.75}
          roughness={0.3}
          transparent
          opacity={0.75}
        />
      </mesh>
      {/* Disipador superior */}
      <mesh position={[0, 15.5, 0]}>
        <cylinderGeometry args={[4.4, 4.4, 7.0, 20]} />
        <meshStandardMaterial
          color="#334155"
          metalness={0.65}
          roughness={0.35}
          transparent
          opacity={0.65}
        />
      </mesh>
    </group>
  );
}

function GcodePreview({
  parsed,
  maxVisibleLayer,
  stepIndex,
  stepFraction = 0,
  showTravel,
  colorScheme,
  visibleRoles,
}: {
  parsed: ParsedGcode;
  maxVisibleLayer: number;
  stepIndex: number | null;
  stepFraction?: number;
  showTravel: boolean;
  colorScheme: GcodeColorScheme;
  visibleRoles: Record<ExtrusionRoleId, boolean>;
}) {
  const activeLayer =
    parsed.layers.length > 0
      ? parsed.layers[Math.min(parsed.layers.length - 1, Math.max(0, maxVisibleLayer - 1))]
      : null;

  const layerStartSeg = activeLayer ? Math.floor(activeLayer.startIndex / 12) : 0;
  const layerEndSeg = activeLayer ? Math.floor(activeLayer.endIndex / 12) : 0;
  const layerSegCount = Math.max(0, layerEndSeg - layerStartSeg);
  const clampedStep =
    stepIndex === null ? layerSegCount : Math.max(0, Math.min(layerSegCount, stepIndex));
  const clampedFrac =
    stepIndex === null || clampedStep >= layerSegCount
      ? 0
      : Math.max(0, Math.min(0.9999, stepFraction));

  const partialSegRef = useRef<{ segIdx: number; origEnd: Float32Array } | null>(null);

  useEffect(() => {
    const posAttr = parsed.geometry.getAttribute('position') as THREE.BufferAttribute | undefined;
    const posArr = posAttr ? (posAttr.array as Float32Array) : null;
    let posDirty = false;

    if (partialSegRef.current && posArr) {
      const prev = partialSegRef.current;
      const prevBase = prev.segIdx * 6 * 3 + 9;
      if (prevBase + 8 < posArr.length) {
        posArr.set(prev.origEnd, prevBase);
        posDirty = true;
      }
      partialSegRef.current = null;
    }

    if (activeLayer && posArr && clampedStep < layerSegCount && clampedFrac > 0.001) {
      const activeSegIdx = layerStartSeg + clampedStep;
      const pBase = activeSegIdx * 6 * 3;
      if (pBase + 17 < posArr.length) {
        const origEnd = posArr.slice(pBase + 9, pBase + 18);
        partialSegRef.current = { segIdx: activeSegIdx, origEnd };
        for (let k = 0; k < 9; k++) {
          posArr[pBase + 9 + k] = posArr[pBase + k] + (origEnd[k] - posArr[pBase + k]) * clampedFrac;
        }
        posDirty = true;
        parsed.geometry.setDrawRange(0, (layerStartSeg + clampedStep + 1) * 12);
      } else {
        parsed.geometry.setDrawRange(0, (layerStartSeg + clampedStep) * 12);
      }
    } else {
      const endIdx = activeLayer ? (layerStartSeg + clampedStep) * 12 : 0;
      parsed.geometry.setDrawRange(0, endIdx);
    }

    if (posDirty && posAttr) {
      posAttr.needsUpdate = true;
    }
  }, [parsed, activeLayer, layerStartSeg, layerSegCount, clampedStep, clampedFrac]);

  useEffect(() => {
    const attr = parsed.geometry.getAttribute('color') as THREE.BufferAttribute | undefined;
    if (!attr) return;
    let targetArr = parsed.typeColors;
    if (colorScheme === 'tool') targetArr = parsed.toolColors;
    else if (colorScheme === 'speed') targetArr = parsed.speedColors;
    else if (colorScheme === 'flow') targetArr = parsed.flowColors;
    else if (colorScheme === 'temp') targetArr = parsed.tempColors;
    (attr.array as Float32Array).set(targetArr);
    attr.needsUpdate = true;
  }, [parsed, colorScheme]);

  useEffect(() => {
    applyVisibleRolesToGeometry(parsed, visibleRoles);
  }, [parsed, visibleRoles]);

  useEffect(() => {
    return () => {
      parsed.geometry.dispose();
    };
  }, [parsed]);

  const travelGeo = useMemo(() => {
    const g = new THREE.BufferGeometry();
    let arr = new Float32Array(0);
    if (showTravel && activeLayer) {
      const full = activeLayer.travelPositions;
      if (stepIndex === null || layerSegCount === 0 || clampedStep >= layerSegCount) {
        arr = full;
      } else {
        const lineCount = Math.floor(full.length / 6);
        const visibleLines = Math.round((clampedStep / layerSegCount) * lineCount);
        arr = full.subarray(0, visibleLines * 6);
      }
    }
    g.setAttribute('position', new THREE.BufferAttribute(arr, 3));
    return g;
  }, [activeLayer, showTravel, stepIndex, layerSegCount, clampedStep]);

  const nozzleState = useMemo<{
    pos: [number, number, number];
    color: string;
  } | null>(() => {
    if (!activeLayer || layerSegCount === 0) return null;
    const posAttr = parsed.geometry.getAttribute('position') as THREE.BufferAttribute | undefined;
    if (!posAttr) return null;
    const posArr = posAttr.array as Float32Array;
    if (clampedStep < layerSegCount && clampedFrac > 0.001) {
      const segIdx = layerStartSeg + clampedStep;
      const pBase = segIdx * 6 * 3;
      if (pBase + 14 >= posArr.length) return null;
      const v1x = posArr[pBase + 3];
      const v1y = posArr[pBase + 4];
      const v1z = posArr[pBase + 5];
      const partial = partialSegRef.current;
      const v4x = partial && partial.segIdx === segIdx ? partial.origEnd[3] : posArr[pBase + 12];
      const v4y = partial && partial.segIdx === segIdx ? partial.origEnd[4] : posArr[pBase + 13];
      const v4z = partial && partial.segIdx === segIdx ? partial.origEnd[5] : posArr[pBase + 14];
      const r = Math.round((parsed.toolColors[pBase + 3] ?? 0.13) * 255);
      const g = Math.round((parsed.toolColors[pBase + 4] ?? 0.83) * 255);
      const b = Math.round((parsed.toolColors[pBase + 5] ?? 0.93) * 255);
      return {
        pos: [
          v1x + (v4x - v1x) * clampedFrac,
          v1y + (v4y - v1y) * clampedFrac,
          v1z + (v4z - v1z) * clampedFrac,
        ],
        color: `rgb(${r}, ${g}, ${b})`,
      };
    }

    const isStart = clampedStep === 0;
    const segIdx = isStart ? layerStartSeg : layerStartSeg + clampedStep - 1;
    const pBase = segIdx * 6 * 3;
    // Vértice 1 (inicio) o vértice 4 (fin) guardan la coordenada superior del cordón
    const vOff = isStart ? pBase + 3 : pBase + 12;
    if (vOff + 2 >= posArr.length) return null;
    const r = Math.round((parsed.toolColors[vOff] ?? 0.13) * 255);
    const g = Math.round((parsed.toolColors[vOff + 1] ?? 0.83) * 255);
    const b = Math.round((parsed.toolColors[vOff + 2] ?? 0.93) * 255);
    return {
      pos: [posArr[vOff], posArr[vOff + 1], posArr[vOff + 2]],
      color: `rgb(${r}, ${g}, ${b})`,
    };
  }, [parsed, activeLayer, layerStartSeg, layerSegCount, clampedStep, clampedFrac]);

  useEffect(() => {
    return () => {
      travelGeo.dispose();
    };
  }, [travelGeo]);

  return (
    <group>
      <mesh geometry={parsed.geometry} castShadow receiveShadow>
        <meshStandardMaterial
          vertexColors
          roughness={0.38}
          metalness={0.04}
          side={THREE.DoubleSide}
        />
      </mesh>
      {nozzleState && <NozzleHead3D position={nozzleState.pos} colorHex={nozzleState.color} />}
      {showTravel && (
        <lineSegments geometry={travelGeo}>
          <lineBasicMaterial color="#94a3b8" transparent opacity={0.45} />
        </lineSegments>
      )}
    </group>
  );
}

export function Viewport3D({
  printer,
  stlFile,
  meshId,
  fitsInVolume,
  recommendedScalePercent,
  modelTriangleCount = 0,
  transform,
  onChangeTransform,
  onAutoOrient,
  isAutoOrienting = false,
  orientationsAttempt = 1,
  orientationsError = null,
  onCancelOrientations,
  onDismissOrientationsError,
  autoOrientMessage = null,
  orientationsData = null,
  selectedOrientationId = null,
  onSelectOrientation,
  onCloseOrientations,
  onAutoArrange,
  isAutoArranging = false,
  onFetchLayOnFaces,
  onCutMesh,
  isCuttingMesh = false,
  extruderColors,
  multimaterialParts,
  partExtruderMap,
  gcodeText,
  slicedEstimatedTimeSec = null,
  forceViewModeSignal = null,
  isAnalyzing = false,
  layerPauses = [],
  onAddLayerPause,
  onRemoveLayerPause,
  sceneObjects = [],
  selectedObjectIds = [],
  onSelectObjects,
  onChangeSceneObjects,
  onSplitObjects,
  onSplitSceneObject,
  onMergeSceneObjects,
  isSplittingObjects = false,
  hasSlicedProfile = false,
  onOpenProfileInspector,
  supportBlockers = [],
  onChangeSupportBlockers,
  onExportSelection,
  isExporting = false,
  onOpenProjects,
  onImportModels,
  isImportingModels = false,
  plates = [{ id: 'plate_1', index: 1, name: 'Placa 01', center_offset: [0, 0], locked: false }],
  activePlateId = 'plate_1',
  onAddPlate,
  onSelectPlate,
  onDeletePlate,
  onToggleLockPlate,
  onMoveObjectToPlate,
  onSliceActivePlate,
  isSlicing = false,
  onOpenQuoteCalculator,
  onAnalyzeSupportsAI,
  isAnalyzingSupportsAI = false,
  supportsAIData = null,
  supportsAIError = null,
  supportsPreviewMode = 'tree',
  onChangeSupportsPreviewMode,
  supportsPreviewStyle = 'organic',
  onChangeSupportsPreviewStyle,
  supportsPreviewVisible = true,
  onToggleSupportsPreviewVisible,
  onApplySupportsAI,
  onCloseSupportsAI,
  onDismissSupportsAIError,
}: Viewport3DProps) {
  const { t } = useI18n();
  const [bedContextMenu, setBedContextMenu] = useState<{ x: number; y: number } | null>(null);
  const [objectContextMenu, setObjectContextMenu] = useState<{
    x: number;
    y: number;
    objectId: string;
  } | null>(null);
  const [directDrag, setDirectDrag] = useState<{
    startWorldX: number;
    startWorldZ: number;
    planeY: number;
    deltaX: number;
    deltaY: number;
    targetIds: string[];
  } | null>(null);
  const justFinishedDirectDragRef = useRef(false);
  const [viewMode, setViewMode] = useState<'stl' | 'gcode'>('stl');
  const [pauseNoteDraft, setPauseNoteDraft] = useState<string>('');
  const [showPauseInput, setShowPauseInput] = useState<boolean>(false);
  const [isParsingModel, setIsParsingModel] = useState<boolean>(false);
  const [currentLayer, setCurrentLayer] = useState<number>(1);
  const [showTravel, setShowTravel] = useState<boolean>(false);
  const [showGhostMesh, setShowGhostMesh] = useState<boolean>(true);
  const [colorScheme, setColorScheme] = useState<GcodeColorScheme>('type');
  const [visibleRoles, setVisibleRoles] = useState<Record<ExtrusionRoleId, boolean>>({
    0: true,
    1: true,
    2: true,
    3: true,
    4: true,
    5: true,
    6: true,
    7: true,
  });

  // Estado CAD 3D (Vista STL / 3MF)
  const [loadedModel, setLoadedModel] = useState<LoadedRawModel | null>(null);
  const [activeCadTool, setActiveCadTool] = useState<CadToolMode | null>('select');
  const [activeInstanceIdx, setActiveInstanceIdx] = useState<number>(0);
  const [selectedInstanceIndices, setSelectedInstanceIndices] = useState<number[]>([0]);
  const [isDraggingGizmo, setIsDraggingGizmo] = useState<boolean>(false);
  const [cloneCount, setCloneCount] = useState<number>(2);
  const [layCandidates, setLayCandidates] = useState<LayOnFaceCandidate[]>([]);
  const [isLoadingFaces, setIsLoadingFaces] = useState<boolean>(false);
  const [cutZMm, setCutZMm] = useState<number>(10);
  const [cutTiltX, setCutTiltX] = useState<number>(0);
  const [cutTiltY, setCutTiltY] = useState<number>(0);
  const [cutKeepMode, setCutKeepMode] = useState<'upper' | 'lower' | 'both'>('both');
  const [blockerRadius, setBlockerRadius] = useState<number>(8);
  const [exportMenuOpen, setExportMenuOpen] = useState<boolean>(false);
  const [orientCarouselIdx, setOrientCarouselIdx] = useState<number>(0);

  useEffect(() => {
    setOrientCarouselIdx(0);
  }, [orientationsData]);
  const [exportApplyTransforms, setExportApplyTransforms] = useState<boolean>(true);
  const [exportCenterOnBed, setExportCenterOnBed] = useState<boolean>(true);
  const [supportBrushTool, setSupportBrushTool] = useState<'sphere' | 'smart_fill' | 'planar'>('sphere');
  const [supportBrushAction, setSupportBrushAction] = useState<1 | 2 | 0>(2);
  const [supportSmartFillAngle, setSupportSmartFillAngle] = useState<number>(35);
  const [supportOverhangsOnly, setSupportOverhangsOnly] = useState<boolean>(false);
  const [supportHighlightOverhangs, setSupportHighlightOverhangs] = useState<boolean>(true);
  const [supportOverhangThresholdDeg, setSupportOverhangThresholdDeg] = useState<number>(45);
  const [supportPlanarOffsetMm, setSupportPlanarOffsetMm] = useState<number>(0.5);
  const [supportPlanarConnected, setSupportPlanarConnected] = useState<boolean>(false);
  const [targetPaintTriCount, setTargetPaintTriCount] = useState<number>(0);
  const [hoveredBrushCursor, setHoveredBrushCursor] = useState<{
    pos: [number, number, number];
    normal: [number, number, number];
  } | null>(null);
  const [isPaintingSupport, setIsPaintingSupport] = useState<boolean>(false);
  const [isHoveringPaintMesh, setIsHoveringPaintMesh] = useState<boolean>(false);
  const [colorBrushTool, setColorBrushTool] = useState<ColorPaintToolMode>('sphere');
  const [colorBrushExtruder, setColorBrushExtruder] = useState<number>(1);
  const [colorBrushRadius, setColorBrushRadius] = useState<number>(8);
  const [colorSmartFillAngle, setColorSmartFillAngle] = useState<number>(35);
  const [colorHeightBandMm, setColorHeightBandMm] = useState<number>(3);
  const [colorPaintTriCount, setColorPaintTriCount] = useState<number>(0);

  useEffect(() => {
    if (!isPaintingSupport) return;
    const handleUp = () => setIsPaintingSupport(false);
    window.addEventListener('pointerup', handleUp);
    return () => window.removeEventListener('pointerup', handleUp);
  }, [isPaintingSupport]);
  const [measurePoints, setMeasurePoints] = useState<THREE.Vector3[]>([]);
  const [measurePointDiameterMm, setMeasurePointDiameterMm] = useState<number>(0.8);

  const [groupScalePct, setGroupScalePct] = useState<number>(100);
  const [marqueeRect, setMarqueeRect] = useState<{
    startX: number;
    startY: number;
    curX: number;
    curY: number;
  } | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const projectorRef = useRef<
    ((pos: [number, number, number]) => { x: number; y: number } | null) | null
  >(null);

  const selectedSet = useMemo(() => new Set(selectedObjectIds), [selectedObjectIds]);
  const selectedSceneObjs = useMemo(
    () => sceneObjects.filter((o) => selectedSet.has(o.object_id)),
    [sceneObjects, selectedSet],
  );
  const groupCentroid = useMemo(() => {
    if (selectedSceneObjs.length === 0) return { x: 0, y: 0, z: 0 };
    const sx = selectedSceneObjs.reduce((acc, o) => acc + o.offset_x, 0);
    const sy = selectedSceneObjs.reduce((acc, o) => acc + o.offset_y, 0);
    const sz = selectedSceneObjs.reduce(
      (acc, o) => acc + (o.drop_to_bed ? 0 : o.offset_z),
      0,
    );
    return {
      x: Math.round((sx / selectedSceneObjs.length) * 10) / 10,
      y: Math.round((sy / selectedSceneObjs.length) * 10) / 10,
      z: Math.round((sz / selectedSceneObjs.length) * 10) / 10,
    };
  }, [selectedSceneObjs]);

  useEffect(() => {
    setGroupScalePct(100);
  }, [selectedObjectIds.join(',')]);

  const handleDeleteSelectedObjects = useCallback(() => {
    if (sceneObjects.length === 0 || selectedObjectIds.length === 0 || !onChangeSceneObjects) return;
    const rem = sceneObjects.filter((o) => !selectedSet.has(o.object_id));
    onChangeSceneObjects(rem);
    onSelectObjects?.(rem.length > 0 ? [rem[0].object_id] : []);
  }, [sceneObjects, selectedObjectIds.length, selectedSet, onChangeSceneObjects, onSelectObjects]);

  const removeActiveInstanceRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== 'Delete' && ev.key !== 'Backspace') return;
      const target = ev.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target?.isContentEditable) return;
      if (sceneObjects.length > 0 && selectedObjectIds.length > 0) {
        ev.preventDefault();
        handleDeleteSelectedObjects();
      } else if (sceneObjects.length === 0 && removeActiveInstanceRef.current) {
        ev.preventDefault();
        removeActiveInstanceRef.current();
      }
    };
    window.addEventListener('keydown', onKey, { capture: true });
    return () => window.removeEventListener('keydown', onKey, { capture: true });
  }, [sceneObjects.length, selectedObjectIds.length, handleDeleteSelectedObjects]);

  const instances = useMemo(() => buildInitialInstances(transform), [transform]);
  const safeIdx = Math.min(instances.length - 1, Math.max(0, activeInstanceIdx));
  useEffect(() => {
    setSelectedInstanceIndices((prev) => {
      const valid = prev.filter((i) => i >= 0 && i < instances.length);
      if (valid.length === 0 && instances.length > 0) return [safeIdx];
      return valid;
    });
  }, [instances.length, safeIdx]);
  const selectedSceneObj =
    selectedSceneObjs.length === 1 ? selectedSceneObjs[0] : null;
  const activeInstance: ModelInstanceTransform = selectedSceneObj
    ? {
      instance_id: selectedSceneObj.object_id,
      offset_x: selectedSceneObj.offset_x,
      offset_y: selectedSceneObj.offset_y,
      offset_z: selectedSceneObj.offset_z,
      scale_percent: selectedSceneObj.scale_percent,
      scale_x: selectedSceneObj.scale_x ?? null,
      scale_y: selectedSceneObj.scale_y ?? null,
      scale_z: selectedSceneObj.scale_z ?? null,
      rot_x: selectedSceneObj.rot_x,
      rot_y: selectedSceneObj.rot_y,
      rot_z: selectedSceneObj.rot_z,
      drop_to_bed: selectedSceneObj.drop_to_bed,
    }
    : instances[safeIdx];
  const uniformScale = transform.uniformScale ?? true;

  // Cargar geometría raw del STL / 3MF una vez por archivo
  useEffect(() => {
    setMeasurePoints([]);
    setLayCandidates([]);
    if (!stlFile) {
      setLoadedModel(null);
      setIsParsingModel(false);
      setActiveCadTool('select');
      setExportMenuOpen(false);
      setViewMode('stl');
      return;
    }
    let cancelled = false;
    let parsedGeo: THREE.BufferGeometry | null = null;
    let parsedGroup: THREE.Group | null = null;
    const lowerName = stlFile.name.toLowerCase();
    const is3mf = lowerName.endsWith('.3mf');
    const isGlb = lowerName.endsWith('.glb') || lowerName.endsWith('.gltf');
    const isNativeStl = lowerName.endsWith('.stl');
    const isHeavyFile = stlFile.size > (is3mf ? 12 : 25) * 1024 * 1024;
    const use3mfPreview = isGlb || (is3mf && isHeavyFile);
    const needsBackendPreview = (!is3mf && !isNativeStl) || isHeavyFile;
    setIsParsingModel(true);

    if (needsBackendPreview && !meshId) {
      return () => {
        cancelled = true;
      };
    }

    const bufferPromise = needsBackendPreview && meshId
      ? fetch(
        `${API_BASE_URL}/models/${encodeURIComponent(meshId)}/${use3mfPreview ? 'preview.3mf' : 'preview.stl'}`,
      ).then((r) => {
        if (!r.ok) throw new Error(`Preview HTTP ${r.status}`);
        return r.arrayBuffer();
      })
      : stlFile.arrayBuffer();

    bufferPromise
      .then((buffer) => {
        if (cancelled) return;
        if ((is3mf && !isHeavyFile) || (use3mfPreview && Boolean(meshId))) {
          const loader = new ThreeMFLoader();
          const grp = loader.parse(buffer);
          applyThreeMfTrianglePaintGroups(buffer, grp);
          const normRot = new THREE.Matrix4().makeRotationX(-Math.PI / 2);
          const cloneCheck = grp.clone(true);
          cloneCheck.applyMatrix4(normRot);
          cloneCheck.updateMatrixWorld(true);
          const box = new THREE.Box3().setFromObject(cloneCheck);
          const ex: [number, number, number] = !box.isEmpty()
            ? [box.max.x - box.min.x, box.max.z - box.min.z, box.max.y - box.min.y]
            : [50, 50, 50];
          grp.traverse((child) => {
            const m = child as THREE.Mesh;
            if (m.isMesh && m.geometry) {
              m.geometry = applyCadCreasedNormals(m.geometry);
            }
          });
          parsedGroup = grp;
          setLoadedModel({ stlGeo: null, threeMfGroup: grp, baseExtents: ex });
          setCutZMm(Math.max(1, Math.round(ex[2] * 5) / 10));
        } else {
          const loader = new STLLoader();
          const geo = loader.parse(buffer);
          geo.computeBoundingBox();
          const b = geo.boundingBox;
          const ex: [number, number, number] = b
            ? [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z]
            : [50, 50, 50];
          parsedGeo = geo;
          setLoadedModel({ stlGeo: geo, threeMfGroup: null, baseExtents: ex });
          setCutZMm(Math.max(1, Math.round(ex[2] * 5) / 10));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsParsingModel(false);
        }
      });

    return () => {
      cancelled = true;
      parsedGeo?.dispose();
      parsedGroup?.traverse((child) => {
        const m = child as THREE.Mesh;
        if (m.isMesh) m.geometry?.dispose();
      });
    };
  }, [stlFile, meshId]);

  // Dimensiones base (escala 100%) en la rotación actual para convertir % ↔ mm sin clonar mallas al escalar
  const baseDimensionsMm = useMemo<[number, number, number]>(() => {
    if (!loadedModel) return [0, 0, 0];
    if (loadedModel.stlGeo) {
      const { geo, size } = buildTransformedInstanceGeometry(loadedModel.stlGeo, {
        ...activeInstance,
        scale_percent: 100,
        scale_x: null,
        scale_y: null,
        scale_z: null,
      });
      geo.dispose();
      return size;
    }
    if (
      loadedModel.threeMfGroup &&
      (activeInstance.rot_x !== 0 || activeInstance.rot_y !== 0 || activeInstance.rot_z !== 0)
    ) {
      const temp = loadedModel.threeMfGroup.clone(true);
      const euler = new THREE.Euler(
        THREE.MathUtils.degToRad(activeInstance.rot_x),
        THREE.MathUtils.degToRad(activeInstance.rot_y),
        THREE.MathUtils.degToRad(activeInstance.rot_z),
        'ZYX',
      );
      const mat = new THREE.Matrix4()
        .makeRotationX(-Math.PI / 2)
        .multiply(new THREE.Matrix4().makeRotationFromEuler(euler));
      temp.applyMatrix4(mat);
      temp.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(temp);
      if (!box.isEmpty()) {
        return [
          Math.round((box.max.x - box.min.x) * 100) / 100,
          Math.round((box.max.z - box.min.z) * 100) / 100,
          Math.round((box.max.y - box.min.y) * 100) / 100,
        ];
      }
    }
    return loadedModel.baseExtents;
  }, [
    loadedModel,
    activeInstance.rot_x,
    activeInstance.rot_y,
    activeInstance.rot_z,
  ]);

  const activeSizeMm = useMemo<[number, number, number]>(() => {
    const sx = (activeInstance.scale_x ?? activeInstance.scale_percent) / 100;
    const sy = (activeInstance.scale_y ?? activeInstance.scale_percent) / 100;
    const sz = (activeInstance.scale_z ?? activeInstance.scale_percent) / 100;
    return [
      Math.round(baseDimensionsMm[0] * sx * 100) / 100,
      Math.round(baseDimensionsMm[1] * sy * 100) / 100,
      Math.round(baseDimensionsMm[2] * sz * 100) / 100,
    ];
  }, [
    baseDimensionsMm,
    activeInstance.scale_percent,
    activeInstance.scale_x,
    activeInstance.scale_y,
    activeInstance.scale_z,
  ]);

  // Borradores locales tipo string para Redimensionar (evitan llamadas al backend mientras se escribe)
  const formatPctStr = (val: number) => String(Math.round(val * 10) / 10);
  const formatMmStr = (val: number) => String(Math.round(val * 10) / 10);
  const parseDraftNum = (raw: string): number | null => {
    const normalized = raw.trim().replace(',', '.');
    if (!normalized) return null;
    const num = Number(normalized);
    return Number.isFinite(num) ? num : null;
  };

  const [draftGlobalPct, setDraftGlobalPct] = useState<string>(
    formatPctStr(activeInstance.scale_percent),
  );
  const [draftAxisPct, setDraftAxisPct] = useState<[string, string, string]>([
    formatPctStr(activeInstance.scale_x ?? activeInstance.scale_percent),
    formatPctStr(activeInstance.scale_y ?? activeInstance.scale_percent),
    formatPctStr(activeInstance.scale_z ?? activeInstance.scale_percent),
  ]);
  const [draftAxisMm, setDraftAxisMm] = useState<[string, string, string]>([
    formatMmStr(activeSizeMm[0]),
    formatMmStr(activeSizeMm[1]),
    formatMmStr(activeSizeMm[2]),
  ]);

  const syncScaleDraftsFromState = useCallback(() => {
    const pX = activeInstance.scale_x ?? activeInstance.scale_percent;
    const pY = activeInstance.scale_y ?? activeInstance.scale_percent;
    const pZ = activeInstance.scale_z ?? activeInstance.scale_percent;
    setDraftGlobalPct(formatPctStr(activeInstance.scale_percent));
    setDraftAxisPct([formatPctStr(pX), formatPctStr(pY), formatPctStr(pZ)]);
    setDraftAxisMm([
      formatMmStr((baseDimensionsMm[0] * pX) / 100),
      formatMmStr((baseDimensionsMm[1] * pY) / 100),
      formatMmStr((baseDimensionsMm[2] * pZ) / 100),
    ]);
  }, [
    activeInstance.scale_percent,
    activeInstance.scale_x,
    activeInstance.scale_y,
    activeInstance.scale_z,
    baseDimensionsMm,
  ]);

  useEffect(() => {
    syncScaleDraftsFromState();
  }, [safeIdx, uniformScale, syncScaleDraftsFromState]);

  // Refrescar facetas planas cuando se abre Lay on Face o cambia rotación/malla
  useEffect(() => {
    if (activeCadTool === 'lay_on_face' && onFetchLayOnFaces && stlFile) {
      setIsLoadingFaces(true);
      onFetchLayOnFaces()
        .then((cands) => setLayCandidates(cands))
        .catch(() => setLayCandidates([]))
        .finally(() => setIsLoadingFaces(false));
    }
  }, [activeCadTool, meshId, activeInstance.rot_x, activeInstance.rot_y, activeInstance.rot_z]);

  const bedOrigin = printer?.origin ?? 'corner';
  const bedWidth =
    bedOrigin === 'center' ? (printer?.diameter_mm ?? 260) : (printer?.bed_mm?.[0] ?? 220);
  const bedDepth =
    bedOrigin === 'center' ? (printer?.diameter_mm ?? 260) : (printer?.bed_mm?.[1] ?? 220);
  const extruderColorsKey = (extruderColors ?? []).join(',');

  const parsedGcode = useMemo<ParsedGcode | null>(() => {
    if (!gcodeText || !printer) return null;
    const offX = bedOrigin === 'center' ? 0 : bedWidth / 2;
    const offY = bedOrigin === 'center' ? 0 : bedDepth / 2;
    return parseGcodeLayers(gcodeText, offX, offY, bedWidth, bedDepth, extruderColors, {
      kinematics: printer.kinematics,
      profileId: printer.profile_id,
      printerId: printer.printer_id,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    gcodeText,
    bedOrigin,
    bedWidth,
    bedDepth,
    extruderColorsKey,
    printer?.kinematics,
    printer?.profile_id,
    printer?.printer_id,
  ]);

  const isCreatorPrinter =
    printer?.profile_id === 'creator5_pro' || printer?.printer_id === 'creator5_pro';

  useEffect(() => {
    if (parsedGcode && parsedGcode.layers.length > 0) {
      setCurrentLayer(parsedGcode.layers.length);
      setViewMode('gcode');
      setColorScheme(isCreatorPrinter ? 'tool' : 'type');
      setVisibleRoles({ 0: true, 1: true, 2: true, 3: true, 4: true, 5: true, 6: true, 7: true });
      setIsSimulatingLayer(false);
    } else {
      setViewMode('stl');
      setIsSimulatingLayer(false);
    }
  }, [parsedGcode, isCreatorPrinter]);

  useEffect(() => {
    if (!forceViewModeSignal) return;
    setViewMode(forceViewModeSignal.mode);
    if (forceViewModeSignal.mode === 'stl') {
      setIsSimulatingLayer(false);
    }
  }, [forceViewModeSignal]);

  const activeSimLayer =
    parsedGcode && parsedGcode.layers.length > 0
      ? parsedGcode.layers[Math.min(parsedGcode.layers.length - 1, Math.max(0, currentLayer - 1))]
      : null;
  const activeLayerSegCount = activeSimLayer
    ? Math.max(0, Math.floor((activeSimLayer.endIndex - activeSimLayer.startIndex) / 12))
    : 0;

  const [layerStepIndex, setLayerStepIndex] = useState<number>(0);
  const [layerSegFrac, setLayerSegFrac] = useState<number>(0);
  const [isSimulatingLayer, setIsSimulatingLayer] = useState<boolean>(false);
  const [simSpeed, setSimSpeed] = useState<1 | 5 | 15 | 50>(1);
  const [autoAdvanceLayer, setAutoAdvanceLayer] = useState<boolean>(true);
  const skipStepResetOnAutoAdvanceRef = useRef<boolean>(false);
  const layerStepRef = useRef<{ step: number; frac: number }>({ step: 0, frac: 0 });
  layerStepRef.current = { step: layerStepIndex, frac: layerSegFrac };

  // Al cambiar manualmente de capa o cargar G-code, mostrar la capa al 100%
  useEffect(() => {
    if (skipStepResetOnAutoAdvanceRef.current) {
      skipStepResetOnAutoAdvanceRef.current = false;
      return;
    }
    setLayerStepIndex(activeLayerSegCount);
    setLayerSegFrac(0);
  }, [currentLayer, activeLayerSegCount]);

  // Bucle de animación intra-capa basado en reloj real (deltaTime) y duración física por segmento
  useEffect(() => {
    if (
      !isSimulatingLayer ||
      viewMode !== 'gcode' ||
      !parsedGcode ||
      !activeSimLayer ||
      activeLayerSegCount === 0
    ) {
      return;
    }
    let rafId = 0;
    let lastTs = performance.now();
    const totalL = parsedGcode.layers.length;
    const layerStartSeg = Math.floor(activeSimLayer.startIndex / 12);
    const durations = parsedGcode.segmentDurationsSec;

    let curStep = Math.max(0, Math.min(activeLayerSegCount - 1, layerStepRef.current.step));
    const initDur = Math.max(1e-4, durations[layerStartSeg + curStep] ?? 0.05);
    let elapsedInSeg = Math.max(0, Math.min(initDur, layerStepRef.current.frac * initDur));

    const tick = (now: number) => {
      const dtReal = Math.min(0.1, Math.max(0, (now - lastTs) / 1000));
      lastTs = now;
      let simDeltaSeconds = dtReal * simSpeed;

      while (simDeltaSeconds > 0 && curStep < activeLayerSegCount) {
        const segDur = Math.max(1e-4, durations[layerStartSeg + curStep] ?? 0.05);
        const rem = segDur - elapsedInSeg;
        if (simDeltaSeconds >= rem) {
          simDeltaSeconds -= rem;
          curStep += 1;
          elapsedInSeg = 0;
        } else {
          elapsedInSeg += simDeltaSeconds;
          simDeltaSeconds = 0;
        }
      }

      if (curStep >= activeLayerSegCount) {
        if (autoAdvanceLayer && currentLayer < totalL) {
          skipStepResetOnAutoAdvanceRef.current = true;
          setLayerStepIndex(0);
          setLayerSegFrac(0);
          setCurrentLayer((c) => Math.min(totalL, c + 1));
          return;
        }
        setLayerStepIndex(activeLayerSegCount);
        setLayerSegFrac(0);
        setIsSimulatingLayer(false);
        return;
      }

      const activeDur = Math.max(1e-4, durations[layerStartSeg + curStep] ?? 0.05);
      setLayerStepIndex(curStep);
      setLayerSegFrac(Math.min(0.9999, Math.max(0, elapsedInSeg / activeDur)));
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [
    isSimulatingLayer,
    viewMode,
    parsedGcode,
    activeSimLayer,
    activeLayerSegCount,
    simSpeed,
    autoAdvanceLayer,
    currentLayer,
  ]);

  const activeSegSpeedMmS = useMemo(() => {
    if (!parsedGcode || !activeSimLayer || activeLayerSegCount === 0) return 0;
    const layerStartSeg = Math.floor(activeSimLayer.startIndex / 12);
    const localIdx = Math.min(
      activeLayerSegCount - 1,
      Math.max(0, layerStepIndex >= activeLayerSegCount ? activeLayerSegCount - 1 : layerStepIndex),
    );
    return Math.round(parsedGcode.segmentSpeedsMmS[layerStartSeg + localIdx] ?? 0);
  }, [parsedGcode, activeSimLayer, activeLayerSegCount, layerStepIndex]);

  const handleTogglePlaySimulation = useCallback(() => {
    if (viewMode !== 'gcode' || activeLayerSegCount === 0) return;
    if (isSimulatingLayer) {
      setIsSimulatingLayer(false);
      return;
    }
    if (layerStepRef.current.step >= activeLayerSegCount) {
      setLayerStepIndex(0);
      setLayerSegFrac(0);
    }
    setIsSimulatingLayer(true);
  }, [viewMode, activeLayerSegCount, isSimulatingLayer]);

  const handleStepForwardSimulation = useCallback(() => {
    if (viewMode !== 'gcode' || !parsedGcode || activeLayerSegCount === 0) return;
    setIsSimulatingLayer(false);
    setLayerSegFrac(0);
    setLayerStepIndex((prev) => {
      if (prev < activeLayerSegCount) return prev + 1;
      if (currentLayer < parsedGcode.layers.length) {
        skipStepResetOnAutoAdvanceRef.current = true;
        setCurrentLayer((c) => c + 1);
        return 0;
      }
      return prev;
    });
  }, [viewMode, parsedGcode, activeLayerSegCount, currentLayer]);

  // Atajo Barra Espaciadora en Vista de laminado para Play/Pausa
  useEffect(() => {
    if (viewMode !== 'gcode') return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.code !== 'Space') return;
      const tag = (ev.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || tag === 'button') return;
      ev.preventDefault();
      handleTogglePlaySimulation();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [viewMode, handleTogglePlaySimulation]);

  const resolvePlateIdAtXY = useCallback(
    (x: number, y: number): string => {
      for (const pl of plates) {
        const cx = pl.center_offset?.[0] ?? 0;
        const cy = pl.center_offset?.[1] ?? 0;
        const lx = x - cx;
        const ly = y - cy;
        if (printer?.kinematics === 'delta' && printer.diameter_mm) {
          if (Math.hypot(lx, ly) <= printer.diameter_mm / 2 + 0.5) return pl.id;
        } else if (printer?.bed_mm) {
          if (
            Math.abs(lx) <= printer.bed_mm[0] / 2 + 0.5 &&
            Math.abs(ly) <= printer.bed_mm[1] / 2 + 0.5
          ) {
            return pl.id;
          }
        } else {
          return pl.id;
        }
      }
      return 'outside';
    },
    [plates, printer],
  );

  const applyGroupMoveDelta = useCallback(
    (dx: number, dy: number, dz = 0) => {
      if (sceneObjects.length === 0 || !onChangeSceneObjects) return;
      const targetAll = selectedObjectIds.length === 0;
      onChangeSceneObjects(
        sceneObjects.map((o) => {
          if (!targetAll && !selectedSet.has(o.object_id)) return o;
          const nextX = Math.round((o.offset_x + dx) * 10) / 10;
          const nextY = Math.round((o.offset_y + dy) * 10) / 10;
          return {
            ...o,
            offset_x: nextX,
            offset_y: nextY,
            plate_id: resolvePlateIdAtXY(nextX, nextY),
            ...(dz !== 0 && !o.drop_to_bed
              ? { offset_z: Math.round((o.offset_z + dz) * 10) / 10 }
              : {}),
          };
        }),
      );
    },
    [sceneObjects, selectedObjectIds.length, selectedSet, onChangeSceneObjects, resolvePlateIdAtXY],
  );

  const applyGroupScaleFactor = useCallback(
    (factor: number, nextGroupPct: number) => {
      if (sceneObjects.length === 0 || !onChangeSceneObjects || factor <= 0) return;
      setGroupScalePct(nextGroupPct);
      const targetAll = selectedObjectIds.length === 0;
      onChangeSceneObjects(
        sceneObjects.map((o) => {
          if (!targetAll && !selectedSet.has(o.object_id)) return o;
          const nextSp = Math.max(5, Math.min(2000, Math.round(o.scale_percent * factor * 10) / 10));
          return {
            ...o,
            scale_percent: nextSp,
            scale_x: o.scale_x ? Math.round(o.scale_x * factor * 10) / 10 : null,
            scale_y: o.scale_y ? Math.round(o.scale_y * factor * 10) / 10 : null,
            scale_z: o.scale_z ? Math.round(o.scale_z * factor * 10) / 10 : null,
            offset_x: Math.round((groupCentroid.x + (o.offset_x - groupCentroid.x) * factor) * 10) / 10,
            offset_y: Math.round((groupCentroid.y + (o.offset_y - groupCentroid.y) * factor) * 10) / 10,
            drop_to_bed: true,
            offset_z: 0,
          };
        }),
      );
    },
    [sceneObjects, selectedObjectIds.length, selectedSet, groupCentroid.x, groupCentroid.y, onChangeSceneObjects],
  );

  const updateActiveInstance = useCallback(
    (patch: Partial<ModelInstanceTransform>, extraRootPatch?: Partial<ModelTransform>) => {
      if (sceneObjects.length > 0 && onChangeSceneObjects) {
        const targetAll = selectedObjectIds.length === 0;
        const nextObjs = sceneObjects.map((o) => {
          if (!targetAll && !selectedSet.has(o.object_id)) return o;
          const nextX = patch.offset_x !== undefined ? patch.offset_x : o.offset_x;
          const nextY = patch.offset_y !== undefined ? patch.offset_y : o.offset_y;
          const nextPlateId =
            patch.offset_x !== undefined || patch.offset_y !== undefined
              ? resolvePlateIdAtXY(nextX, nextY)
              : o.plate_id;
          return {
            ...o,
            ...(patch.offset_x !== undefined ? { offset_x: patch.offset_x } : {}),
            ...(patch.offset_y !== undefined ? { offset_y: patch.offset_y } : {}),
            ...(nextPlateId !== undefined ? { plate_id: nextPlateId } : {}),
            ...(patch.offset_z !== undefined ? { offset_z: patch.offset_z } : {}),
            ...(patch.rot_x !== undefined ? { rot_x: patch.rot_x } : {}),
            ...(patch.rot_y !== undefined ? { rot_y: patch.rot_y } : {}),
            ...(patch.rot_z !== undefined ? { rot_z: patch.rot_z } : {}),
            ...(patch.scale_percent !== undefined ? { scale_percent: patch.scale_percent } : {}),
            ...(patch.scale_x !== undefined ? { scale_x: patch.scale_x } : {}),
            ...(patch.scale_y !== undefined ? { scale_y: patch.scale_y } : {}),
            ...(patch.scale_z !== undefined ? { scale_z: patch.scale_z } : {}),
            ...(patch.drop_to_bed !== undefined ? { drop_to_bed: patch.drop_to_bed } : {}),
          };
        });
        onChangeSceneObjects(nextObjs);
        return;
      }
      const updated = instances.map((it, idx) =>
        idx === safeIdx ? { ...it, ...patch } : it,
      );
      const act = updated[safeIdx];
      onChangeTransform({
        ...transform,
        ...extraRootPatch,
        scalePercent: act.scale_percent,
        scaleX: act.scale_x ?? undefined,
        scaleY: act.scale_y ?? undefined,
        scaleZ: act.scale_z ?? undefined,
        rotX: act.rot_x,
        rotY: act.rot_y,
        rotZ: act.rot_z,
        offsetX: act.offset_x,
        offsetY: act.offset_y,
        offsetZ: act.drop_to_bed ? 0 : act.offset_z,
        dropToBed: act.drop_to_bed,
        instances: updated,
      });
    },
    [
      sceneObjects,
      selectedObjectIds.length,
      selectedSet,
      onChangeSceneObjects,
      instances,
      safeIdx,
      transform,
      onChangeTransform,
    ],
  );

  const rotateAxis = (axis: 'rot_x' | 'rot_y' | 'rot_z', delta: number) => {
    if (sceneObjects.length > 0 && selectedSceneObjs.length >= 2 && onChangeSceneObjects) {
      onChangeSceneObjects(
        sceneObjects.map((o) => {
          if (!selectedSet.has(o.object_id)) return o;
          const nextVal = Math.round((((o[axis] + delta) % 360) + 360) % 360 * 10) / 10;
          return { ...o, [axis]: nextVal, drop_to_bed: true, offset_z: 0 };
        }),
      );
      return;
    }
    const nextVal = Math.round((((activeInstance[axis] + delta) % 360) + 360) % 360 * 10) / 10;
    updateActiveInstance({
      [axis]: nextVal,
      ...(activeInstance.drop_to_bed ? { offset_z: 0 } : {}),
    });
  };

  const adjustUniformScale = (nextScale: number) => {
    const clamped = Math.max(1.1, Math.min(2000, Math.round(nextScale * 10) / 10));
    updateActiveInstance({
      scale_percent: clamped,
      scale_x: null,
      scale_y: null,
      scale_z: null,
    });
  };

  const handleEditGlobalPct = (raw: string) => {
    setDraftGlobalPct(raw);
    const val = parseDraftNum(raw);
    if (val !== null && val > 0) {
      setDraftAxisPct([raw, raw, raw]);
      setDraftAxisMm([
        formatMmStr((baseDimensionsMm[0] * val) / 100),
        formatMmStr((baseDimensionsMm[1] * val) / 100),
        formatMmStr((baseDimensionsMm[2] * val) / 100),
      ]);
    }
  };

  const handleEditAxisPct = (idx: 0 | 1 | 2, raw: string) => {
    const val = parseDraftNum(raw);
    if (uniformScale) {
      setDraftGlobalPct(raw);
      setDraftAxisPct([raw, raw, raw]);
      if (val !== null && val > 0) {
        setDraftAxisMm([
          formatMmStr((baseDimensionsMm[0] * val) / 100),
          formatMmStr((baseDimensionsMm[1] * val) / 100),
          formatMmStr((baseDimensionsMm[2] * val) / 100),
        ]);
      }
      return;
    }
    setDraftAxisPct((prev) => {
      const next: [string, string, string] = [...prev];
      next[idx] = raw;
      return next;
    });
    if (val !== null && val > 0) {
      setDraftAxisMm((prev) => {
        const next: [string, string, string] = [...prev];
        next[idx] = formatMmStr((baseDimensionsMm[idx] * val) / 100);
        return next;
      });
    }
  };

  const handleEditAxisMm = (idx: 0 | 1 | 2, raw: string) => {
    const mmVal = parseDraftNum(raw);
    const baseMm = Math.max(0.1, baseDimensionsMm[idx]);
    if (uniformScale) {
      if (mmVal !== null && mmVal > 0) {
        const pct = (mmVal / baseMm) * 100;
        const pctStr = formatPctStr(pct);
        setDraftGlobalPct(pctStr);
        setDraftAxisPct([pctStr, pctStr, pctStr]);
        setDraftAxisMm([
          idx === 0 ? raw : formatMmStr((baseDimensionsMm[0] * pct) / 100),
          idx === 1 ? raw : formatMmStr((baseDimensionsMm[1] * pct) / 100),
          idx === 2 ? raw : formatMmStr((baseDimensionsMm[2] * pct) / 100),
        ]);
      } else {
        setDraftAxisMm((prev) => {
          const next: [string, string, string] = [...prev];
          next[idx] = raw;
          return next;
        });
      }
      return;
    }
    setDraftAxisMm((prev) => {
      const next: [string, string, string] = [...prev];
      next[idx] = raw;
      return next;
    });
    if (mmVal !== null && mmVal > 0) {
      const pctStr = formatPctStr((mmVal / baseMm) * 100);
      setDraftAxisPct((prev) => {
        const next: [string, string, string] = [...prev];
        next[idx] = pctStr;
        return next;
      });
    }
  };

  const commitDraftScale = (source?: { kind: 'global' | 'axisPct' | 'axisMm' | 'apply'; idx?: 0 | 1 | 2 }) => {
    if (uniformScale) {
      let targetPct = parseDraftNum(draftGlobalPct);
      if (source?.kind === 'axisPct' && source.idx !== undefined) {
        targetPct = parseDraftNum(draftAxisPct[source.idx]);
      } else if (source?.kind === 'axisMm' && source.idx !== undefined) {
        const mmVal = parseDraftNum(draftAxisMm[source.idx]);
        const baseMm = Math.max(0.1, baseDimensionsMm[source.idx]);
        targetPct = mmVal !== null && mmVal > 0 ? (mmVal / baseMm) * 100 : null;
      }
      if (targetPct === null || targetPct <= 1 || targetPct > 2000) {
        syncScaleDraftsFromState();
        return;
      }
      const rounded = Math.round(targetPct * 10) / 10;
      if (rounded <= 1 || rounded > 2000) {
        syncScaleDraftsFromState();
        return;
      }
      if (
        Math.abs(rounded - activeInstance.scale_percent) > 0.05 ||
        activeInstance.scale_x !== null
      ) {
        adjustUniformScale(rounded);
      } else {
        syncScaleDraftsFromState();
      }
      return;
    }

    const curVec: [number, number, number] = [
      activeInstance.scale_x ?? activeInstance.scale_percent,
      activeInstance.scale_y ?? activeInstance.scale_percent,
      activeInstance.scale_z ?? activeInstance.scale_percent,
    ];
    const parsedVec = [0, 1, 2].map((i) => {
      if (source?.kind === 'axisMm' && source.idx === i) {
        const mmVal = parseDraftNum(draftAxisMm[i]);
        const baseMm = Math.max(0.1, baseDimensionsMm[i]);
        return mmVal !== null && mmVal > 0 ? (mmVal / baseMm) * 100 : null;
      }
      return parseDraftNum(draftAxisPct[i]);
    });
    if (parsedVec.some((v) => v === null || v <= 1 || v > 2000)) {
      syncScaleDraftsFromState();
      return;
    }
    const nextVec = parsedVec.map((v) => Math.round((v as number) * 10) / 10) as [number, number, number];
    if (nextVec.some((v) => v <= 1 || v > 2000)) {
      syncScaleDraftsFromState();
      return;
    }
    const changed = nextVec.some((v, i) => Math.abs(v - curVec[i]) > 0.05);
    if (changed) {
      updateActiveInstance({
        scale_x: nextVec[0],
        scale_y: nextVec[1],
        scale_z: nextVec[2],
      });
    } else {
      syncScaleDraftsFromState();
    }
  };

  const isAllDropToBed =
    sceneObjects.length > 0 && selectedSceneObjs.length > 0
      ? selectedSceneObjs.every((o) => o.drop_to_bed)
      : activeInstance.drop_to_bed;

  const handleToggleGravity = () => {
    const nextDrop = !isAllDropToBed;
    if (sceneObjects.length > 0 && onChangeSceneObjects) {
      const targetAll = selectedObjectIds.length === 0;
      onChangeSceneObjects(
        sceneObjects.map((o) => {
          if (!targetAll && !selectedSet.has(o.object_id)) return o;
          return {
            ...o,
            drop_to_bed: nextDrop,
            ...(nextDrop ? { offset_z: 0 } : {}),
          };
        }),
      );
      return;
    }
    updateActiveInstance({
      drop_to_bed: nextDrop,
      offset_z: nextDrop ? 0 : activeInstance.offset_z,
    });
  };

  const [cloneLimitNotice, setCloneLimitNotice] = useState<string | null>(null);

  const cloneCapacityInfo = useMemo(() => {
    const HARD_MAX_OBJECTS = 150;
    const MAX_SAFE_TRIS = 20_000_000;
    const isSceneMode = sceneObjects.length > 0;
    const onActivePlate = isSceneMode
      ? sceneObjects.filter((o) => (o.plate_id || 'plate_1') === activePlateId)
      : instances.filter((it) => (it.plate_id || 'plate_1') === activePlateId);
    const currentCount = onActivePlate.length;
    const remainingObjCap = Math.max(0, HARD_MAX_OBJECTS - currentCount);

    const targets = isSceneMode
      ? selectedSceneObjs.length > 0
        ? selectedSceneObjs
        : [sceneObjects[0]]
      : [activeInstance];
    const targetCount = Math.max(1, targets.length);

    let maxByTris = remainingObjCap;
    if (modelTriangleCount > 0) {
      const totalExisting = Math.max(1, isSceneMode ? sceneObjects.length : instances.length);
      const perUnitTris = Math.max(500, Math.round(modelTriangleCount / totalExisting));
      const curPlateTris = currentCount * perUnitTris;
      const perBatchTris = targetCount * perUnitTris;
      const budget = Math.max(0, MAX_SAFE_TRIS - curPlateTris);
      maxByTris = Math.min(remainingObjCap, Math.floor(budget / Math.max(1, perBatchTris)));
    }

    // Evaluar cuántas tandas de copia caben físicamente en la cama activa
    const upperBound = Math.min(100, Math.max(1, remainingObjCap));
    let maxByBed = 0;
    const baseSim: SceneObjectTransform[] = isSceneMode
      ? (onActivePlate as SceneObjectTransform[])
      : (onActivePlate as ModelInstanceTransform[]).map((it, idx) => ({
          object_id: it.instance_id || `inst_${idx}`,
          name: `Pieza ${idx + 1}`,
          extruder: 1,
          color_hex: null,
          mesh_url: '',
          offset_x: it.offset_x,
          offset_y: it.offset_y,
          offset_z: it.offset_z,
          rot_x: it.rot_x,
          rot_y: it.rot_y,
          rot_z: it.rot_z,
          scale_percent: it.scale_percent,
          scale_x: it.scale_x,
          scale_y: it.scale_y,
          scale_z: it.scale_z,
          drop_to_bed: it.drop_to_bed,
          dimensions_mm: activeSizeMm,
          plate_id: it.plate_id || activePlateId,
        }));

    const simTargets: SceneObjectTransform[] = isSceneMode
      ? (targets as SceneObjectTransform[])
      : [
          {
            object_id: 'target_inst',
            name: 'Pieza',
            extruder: 1,
            color_hex: null,
            mesh_url: '',
            offset_x: activeInstance.offset_x,
            offset_y: activeInstance.offset_y,
            offset_z: activeInstance.offset_z,
            rot_x: activeInstance.rot_x,
            rot_y: activeInstance.rot_y,
            rot_z: activeInstance.rot_z,
            scale_percent: activeInstance.scale_percent,
            scale_x: activeInstance.scale_x,
            scale_y: activeInstance.scale_y,
            scale_z: activeInstance.scale_z,
            drop_to_bed: activeInstance.drop_to_bed,
            dimensions_mm: activeSizeMm,
            plate_id: activePlateId,
          },
        ];

    // Búsqueda binaria sobre k = 0..upperBound usando arrangeSceneObjectsOnBed + doesFootprintFitBed
    let lo = 0;
    let hi = upperBound;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (mid === 0) {
        lo = 1;
        continue;
      }
      const simAll = [...baseSim];
      for (let k = 1; k <= mid; k++) {
        for (let tIdx = 0; tIdx < simTargets.length; tIdx++) {
          simAll.push({
            ...simTargets[tIdx],
            object_id: `__sim_${k}_${tIdx}`,
          });
        }
      }
      const arranged = arrangeSceneObjectsOnBed(
        simAll,
        new Set(simAll.map((o) => o.object_id)),
        printer,
      );
      if (doesFootprintFitBed(arranged, printer)) {
        maxByBed = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }

    const maxAllowed = Math.max(0, Math.min(maxByBed, maxByTris));
    const reason: 'bed' | 'complexity' | 'ok' =
      maxByTris < maxByBed ? 'complexity' : maxByBed < upperBound ? 'bed' : 'ok';
    return { maxAllowed, maxByBed, maxByTris, reason };
  }, [
    sceneObjects,
    instances,
    activePlateId,
    selectedSceneObjs,
    activeInstance,
    activeSizeMm,
    modelTriangleCount,
    printer,
  ]);

  const handleCloneCopies = (countToAdd: number) => {
    const requested = Math.max(1, Math.round(countToAdd));
    const { maxAllowed, maxByBed, maxByTris, reason } = cloneCapacityInfo;
    if (maxAllowed <= 0) {
      setCloneLimitNotice(
        reason === 'complexity'
          ? 'Límite máximo alcanzado: demasiados triángulos para laminar sin trabar la app (máx. 20M triángulos / 150 piezas).'
          : 'No caben más copias en esta cama por tamaño físico.',
      );
      return;
    }
    const n = Math.min(requested, maxAllowed);
    if (requested > maxAllowed) {
      const bedLabel =
        printer?.kinematics === 'delta' && printer.diameter_mm
          ? `Ø${printer.diameter_mm} mm`
          : printer?.bed_mm
            ? `${printer.bed_mm[0]}×${printer.bed_mm[1]} mm`
            : 'cama actual';
      setCloneLimitNotice(
        maxByTris < maxByBed
          ? `Límite máximo seguro: ${maxAllowed} copias (máx. 20M triángulos / 150 piezas para laminar sin trabarse).`
          : `Límite máximo por tamaño en ${bedLabel}: ${maxAllowed} copias.`,
      );
    } else {
      setCloneLimitNotice(null);
    }

    if (sceneObjects.length > 0 && onChangeSceneObjects) {
      const targets =
        selectedSceneObjs.length > 0
          ? selectedSceneObjs
          : [sceneObjects[0]];
      const stamp = Date.now().toString(36);
      const additions: SceneObjectTransform[] = [];
      let copySeq = 0;
      for (const srcObj of targets) {
        const baseName = srcObj.name.replace(/\s*\(Copia\s*\d+\)$/i, '');
        for (let k = 1; k <= n; k++) {
          copySeq += 1;
          additions.push({
            ...srcObj,
            object_id: `${srcObj.object_id}__clone_${stamp}_${copySeq}`,
            name: `${baseName} (Copia ${k})`,
            plate_id: srcObj.plate_id || activePlateId,
            offset_x: Math.round((srcObj.offset_x + k * 25) * 10) / 10,
            offset_y: Math.round((srcObj.offset_y + (copySeq % 2) * 20) * 10) / 10,
          });
        }
      }
      const nextAll = [...sceneObjects, ...additions];
      const activePlate = plates.find((p) => p.id === activePlateId) ?? plates[0];
      const [pcx, pcy] = activePlate?.center_offset ?? [0, 0];
      const onActivePlate = nextAll.filter(
        (o) => (o.plate_id || 'plate_1') === activePlateId,
      );
      if (onActivePlate.length > 1) {
        const arrangedLocal = arrangeSceneObjectsOnBed(
          onActivePlate,
          new Set(onActivePlate.map((o) => o.object_id)),
          printer,
        );
        const arrangedMap = new Map(
          arrangedLocal.map((o) => [
            o.object_id,
            {
              ...o,
              offset_x: Math.round((o.offset_x + pcx) * 100) / 100,
              offset_y: Math.round((o.offset_y + pcy) * 100) / 100,
            },
          ]),
        );
        onChangeSceneObjects(nextAll.map((o) => arrangedMap.get(o.object_id) ?? o));
      } else {
        onChangeSceneObjects(nextAll);
      }
      return;
    }

    const additions: ModelInstanceTransform[] = [];
    for (let k = 0; k < n; k++) {
      const idx = instances.length + k + 1;
      const col = (idx - 1) % 3;
      const row = Math.floor((idx - 1) / 3);
      additions.push({
        ...activeInstance,
        instance_id: `inst_${Date.now()}_${idx}`,
        offset_x: Math.round((activeInstance.offset_x + (col - 1) * (activeSizeMm[0] + 10)) * 10) / 10,
        offset_y: Math.round((activeInstance.offset_y + row * (activeSizeMm[1] + 10)) * 10) / 10,
      });
    }
    const nextInstances = [...instances, ...additions];
    onChangeTransform({ ...transform, instances: nextInstances });
    if (onAutoArrange) {
      void onAutoArrange(nextInstances);
    }
  };

  const handleRemoveInstance = (idxToRemove: number) => {
    if (instances.length <= 1) return;
    const next = instances.filter((_, i) => i !== idxToRemove);
    setActiveInstanceIdx(Math.max(0, Math.min(next.length - 1, idxToRemove)));
    setSelectedInstanceIndices([0]);
    onChangeTransform({ ...transform, instances: next });
  };
  const handleRemoveSelectedInstances = () => {
    if (instances.length <= 1 || selectedInstanceIndices.length === 0) return;
    const selSet = new Set(selectedInstanceIndices);
    const next = instances.filter((_, i) => !selSet.has(i));
    const finalNext = next.length > 0 ? next : [instances[0]];
    setActiveInstanceIdx(0);
    setSelectedInstanceIndices([0]);
    onChangeTransform({ ...transform, instances: finalNext });
  };
  removeActiveInstanceRef.current =
    instances.length > 1 ? () => handleRemoveInstance(safeIdx) : null;

  const handleMeasureClick = (pt: THREE.Vector3) => {
    setMeasurePoints((prev) => (prev.length >= 2 ? [pt] : [...prev, pt]));
  };

  const measureMetrics = useMemo(() => {
    if (measurePoints.length !== 2) return null;
    const [p1, p2] = measurePoints;
    const dx = Math.abs(p2.x - p1.x);
    const dy = Math.abs(-(p2.z - p1.z));
    const dz = Math.abs(p2.y - p1.y);
    const dist = Math.hypot(dx, dy, dz);
    const angle = (Math.atan2(dz, Math.hypot(dx, dy)) * 180) / Math.PI;
    return {
      dist: dist.toFixed(2),
      dx: dx.toFixed(2),
      dy: dy.toFixed(2),
      dz: dz.toFixed(2),
      angle: angle.toFixed(1),
    };
  }, [measurePoints]);

  const totalLayers = parsedGcode?.layers.length ?? 0;
  const activeLayerData =
    parsedGcode && currentLayer >= 1 && currentLayer <= totalLayers
      ? parsedGcode.layers[currentLayer - 1]
      : null;

  const bedSpan =
    printer?.origin === 'center'
      ? (printer?.diameter_mm ?? 260)
      : Math.max(printer?.bed_mm?.[0] ?? 220, printer?.bed_mm?.[1] ?? 220);

  return (
    <div
      ref={containerRef}
      onContextMenu={(e) => {
        if (viewMode !== 'stl' || activeCadTool === 'support_blocker' || activeCadTool === 'color_paint' || !onImportModels) return;
        if (!(e.target instanceof HTMLCanvasElement)) return;
        e.preventDefault();
        setObjectContextMenu(null);
        const rect = containerRef.current?.getBoundingClientRect();
        if (!rect) return;
        setBedContextMenu({
          x: Math.max(8, Math.min(rect.width - 180, e.clientX - rect.left)),
          y: Math.max(8, Math.min(rect.height - 60, e.clientY - rect.top)),
        });
      }}
      onPointerDown={(e) => {
        if (bedContextMenu) setBedContextMenu(null);
        if (objectContextMenu) setObjectContextMenu(null);
        if (e.button !== 0 || viewMode !== 'stl' || sceneObjects.length === 0) return;
        if (e.shiftKey && e.target instanceof HTMLCanvasElement) {
          const rect = containerRef.current?.getBoundingClientRect();
          if (!rect) return;
          const x = e.clientX - rect.left;
          const y = e.clientY - rect.top;
          setMarqueeRect({ startX: x, startY: y, curX: x, curY: y });
        }
      }}
      onPointerMove={(e) => {
        if (!marqueeRect) return;
        const rect = containerRef.current?.getBoundingClientRect();
        if (!rect) return;
        setMarqueeRect((prev) =>
          prev ? { ...prev, curX: e.clientX - rect.left, curY: e.clientY - rect.top } : null,
        );
      }}
      onPointerUp={() => {
        if (!marqueeRect) return;
        const minX = Math.min(marqueeRect.startX, marqueeRect.curX);
        const maxX = Math.max(marqueeRect.startX, marqueeRect.curX);
        const minY = Math.min(marqueeRect.startY, marqueeRect.curY);
        const maxY = Math.max(marqueeRect.startY, marqueeRect.curY);
        if (maxX - minX > 6 || maxY - minY > 6) {
          const proj = projectorRef.current;
          if (proj) {
            const hits = sceneObjects
              .filter((obj) => {
                const pt = proj([obj.offset_x, (obj.dimensions_mm?.[2] || 10) * 0.4, -obj.offset_y]);
                return pt && pt.x >= minX && pt.x <= maxX && pt.y >= minY && pt.y <= maxY;
              })
              .map((obj) => obj.object_id);
            if (hits.length > 0) {
              onSelectObjects?.(hits);
            }
          }
        }
        setMarqueeRect(null);
      }}
      className="relative h-full w-full overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 shadow-2xl"
    >
      {marqueeRect && (
        <div
          style={{
            left: Math.min(marqueeRect.startX, marqueeRect.curX),
            top: Math.min(marqueeRect.startY, marqueeRect.curY),
            width: Math.abs(marqueeRect.curX - marqueeRect.startX),
            height: Math.abs(marqueeRect.curY - marqueeRect.startY),
          }}
          className="pointer-events-none absolute z-30 border border-dashed border-cyan-400 bg-cyan-400/15"
        />
      )}
      {bedContextMenu && onImportModels && (
        <div
          style={{ left: bedContextMenu.x, top: bedContextMenu.y }}
          className="absolute z-50 w-44 rounded-xl border border-slate-700 bg-slate-900/95 p-1.5 text-xs shadow-2xl backdrop-blur"
          onMouseLeave={() => setBedContextMenu(null)}
        >
          <button
            type="button"
            onClick={() => {
              setBedContextMenu(null);
              onImportModels();
            }}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/20"
          >
            <Plus className="h-3.5 w-3.5 text-cyan-400" />
            <span>Agregar modelo...</span>
          </button>
        </div>
      )}
      {objectContextMenu && (() => {
        const ctxSelIds = selectedSet.has(objectContextMenu.objectId)
          ? selectedObjectIds
          : [objectContextMenu.objectId];
        const ctxMulti = ctxSelIds.length >= 2;
        const ctxObj = sceneObjects.find((o) => o.object_id === objectContextMenu.objectId);
        return (
          <div
            style={{ left: objectContextMenu.x, top: objectContextMenu.y }}
            className="absolute z-50 w-56 rounded-xl border border-slate-700 bg-slate-900/95 p-1.5 text-xs shadow-2xl backdrop-blur"
            onMouseLeave={() => setObjectContextMenu(null)}
          >
            <div className="truncate px-2 py-1 text-[10px] font-semibold text-slate-400">
              {ctxMulti ? `${ctxSelIds.length} objetos seleccionados` : (ctxObj?.name || 'Pieza')}
            </div>
            {!ctxMulti && onSplitSceneObject && (
              <button
                type="button"
                disabled={isSplittingObjects}
                onClick={() => {
                  const targetId = objectContextMenu.objectId;
                  setObjectContextMenu(null);
                  void onSplitSceneObject(targetId);
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[11px] font-semibold text-purple-200 hover:bg-purple-500/20 disabled:opacity-50"
              >
                <Layers className="h-3.5 w-3.5 text-purple-400" />
                <span>Separar objeto en partes</span>
              </button>
            )}
            {ctxMulti && onMergeSceneObjects && (
              <button
                type="button"
                disabled={isSplittingObjects}
                onClick={() => {
                  setObjectContextMenu(null);
                  void onMergeSceneObjects(ctxSelIds);
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
              >
                <Box className="h-3.5 w-3.5 text-cyan-400" />
                <span>Unir {ctxSelIds.length} objetos en uno</span>
              </button>
            )}
            {sceneObjects.length > ctxSelIds.length && onChangeSceneObjects && (
              <button
                type="button"
                onClick={() => {
                  const delSet = new Set(ctxSelIds);
                  const rem = sceneObjects.filter((o) => !delSet.has(o.object_id));
                  setObjectContextMenu(null);
                  onChangeSceneObjects(rem);
                  onSelectObjects?.(rem[0]?.object_id ? [rem[0].object_id] : []);
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[11px] font-semibold text-rose-200 hover:bg-rose-500/20"
              >
                <Trash2 className="h-3.5 w-3.5 text-rose-400" />
                <span>{ctxMulti ? `Eliminar ${ctxSelIds.length} objetos` : 'Eliminar objeto'}</span>
              </button>
            )}
          </div>
        );
      })()}
      {/* Contenedor superior HUD + Submenú CAD (flujo vertical para evitar solapamientos) */}
      <div className="pointer-events-none absolute inset-x-4 top-4 z-20 flex flex-col items-start gap-2.5">
        {/* Barra superior HUD */}
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="pointer-events-auto flex items-center gap-2 rounded-xl border border-slate-800/90 bg-slate-900/90 px-3 py-1.5 backdrop-blur">
            <span className="h-2 w-2 rounded-full bg-cyan-400" />
            <span className="text-xs font-medium text-slate-200">
              {printer ? printer.display_name : 'Cargando impresora...'}
              {printer?.ip ? (
                <span className="ml-1.5 font-mono text-[11px] text-emerald-300">
                  · {printer.ip}
                </span>
              ) : null}
            </span>
            {printer && (
              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-400">
                {printer.kinematics === 'delta'
                  ? `Ø${printer.diameter_mm}×${printer.height_mm} mm`
                  : `${printer.bed_mm?.join('×')} mm`}
              </span>
            )}
          </div>

          {/* Barra de Herramientas CAD 3D (activa en Vista STL / 3MF cuando hay archivo) */}
          {stlFile && viewMode === 'stl' && (
            <div className="pointer-events-auto flex flex-wrap items-center gap-1 rounded-xl border border-slate-800/95 bg-slate-900/90 p-1 backdrop-blur">
              {(
                [
                  ['select', t.step2.select, MousePointerClick],
                  ['move', t.step2.move, Move],
                  ['rotate', t.step2.rotate, RotateCw],
                  ['scale', t.step2.scale, Scaling],
                  ['lay_on_face', t.step2.place, FlipVertical2],
                  ['cut', t.step2.cut, Scissors],
                  ['support_blocker', 'No Soportes', Ban],
                  ...(extruderColors && extruderColors.length > 0
                    ? [['color_paint', 'Pintar Color', Paintbrush] as const]
                    : []),
                  ['measure', t.step2.measure, Ruler],
                ] as const
              ).map(([toolId, label, Icon]) => {
                const active = activeCadTool === toolId;
                return (
                  <button
                    key={toolId}
                    type="button"
                    title={label}
                    onClick={() =>
                      setActiveCadTool((cur) => (cur === toolId ? null : toolId))
                    }
                    className={`flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium transition ${active
                      ? 'bg-cyan-500/25 text-cyan-200 ring-1 ring-cyan-500/50'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                      }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span className="hidden xl:inline">{label.split(' ')[0]}</span>
                  </button>
                );
              })}

              <div className="mx-0.5 h-4 w-px bg-slate-700" />

              <button
                type="button"
                onClick={handleToggleGravity}
                title="Gravedad: caer automáticamente sobre Z = 0.0 mm"
                className={`flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition ${isAllDropToBed
                  ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                  : 'bg-slate-800 text-slate-300 ring-1 ring-slate-600/60'
                  }`}
              >
                <ArrowDownToLine className="h-3.5 w-3.5" />
                <span>Z=0 {isAllDropToBed ? 'ON' : 'OFF'}</span>
              </button>

              {onAddPlate && (
                <button
                  type="button"
                  onClick={onAddPlate}
                  title={t.step2.addPlate}
                  className="flex items-center gap-1 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-2 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25"
                >
                  <LayoutGrid className="h-3.5 w-3.5" />
                  <Plus className="h-3 w-3 -ml-0.5" />
                  <span>{t.step2.addPlate}</span>
                </button>
              )}

              {onImportModels && (
                <button
                  type="button"
                  disabled={isImportingModels}
                  onClick={onImportModels}
                  title="Importar / agregar pieza(s) al plato actual (Cmd+I / Ctrl+I)"
                  className="flex items-center gap-1 rounded-lg border border-cyan-500/45 bg-cyan-500/15 px-2 py-1 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                >
                  {isImportingModels ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Plus className="h-3.5 w-3.5" />
                  )}
                  <span>Importar</span>
                </button>
              )}

              {(() => {
                const activePlateObjs = sceneObjects.filter(
                  (o) => (o.plate_id || 'plate_1') === activePlateId,
                );
                const selectedInScene = selectedObjectIds.filter((id) =>
                  sceneObjects.some((o) => o.object_id === id),
                );
                const showMergeSelected = selectedInScene.length >= 2 && Boolean(onMergeSceneObjects);
                const showMergePlate = !showMergeSelected && activePlateObjs.length >= 2 && Boolean(onMergeSceneObjects);
                const showSplitSelected = selectedInScene.length === 1 && Boolean(onSplitSceneObject);
                const showSplitLegacy = sceneObjects.length === 0 && Boolean(onSplitObjects);

                return (
                  <>
                    {showMergeSelected && onMergeSceneObjects && (
                      <button
                        type="button"
                        disabled={isSplittingObjects}
                        onClick={() => void onMergeSceneObjects(selectedInScene)}
                        title={`Unir los ${selectedInScene.length} objetos seleccionados manteniendo sus cambios y colores`}
                        className="flex items-center gap-1 rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-2 py-1 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                      >
                        {isSplittingObjects ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Box className="h-3.5 w-3.5" />
                        )}
                        <span>Unir Selección ({selectedInScene.length})</span>
                      </button>
                    )}
                    {showMergePlate && onMergeSceneObjects && (
                      <button
                        type="button"
                        disabled={isSplittingObjects}
                        onClick={() =>
                          void onMergeSceneObjects(activePlateObjs.map((o) => o.object_id))
                        }
                        title="Unir los objetos actuales de esta placa manteniendo sus cambios y colores"
                        className="flex items-center gap-1 rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-2 py-1 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                      >
                        {isSplittingObjects ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Box className="h-3.5 w-3.5" />
                        )}
                        <span>Unir Objetos</span>
                      </button>
                    )}
                    {showSplitSelected && onSplitSceneObject && (
                      <button
                        type="button"
                        disabled={isSplittingObjects}
                        onClick={() => void onSplitSceneObject(selectedInScene[0])}
                        title="Dividir el objeto seleccionado en partes independientes"
                        className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950/70 px-2 py-1 text-[11px] font-medium text-purple-200 hover:border-purple-500/60 disabled:opacity-50"
                      >
                        {isSplittingObjects ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Layers className="h-3.5 w-3.5" />
                        )}
                        <span>Dividir Objeto</span>
                      </button>
                    )}
                    {showSplitLegacy && onSplitObjects && (
                      <button
                        type="button"
                        disabled={isSplittingObjects}
                        onClick={() => void onSplitObjects()}
                        title="Dividir malla en objetos independientes"
                        className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950/70 px-2 py-1 text-[11px] font-medium text-purple-200 hover:border-purple-500/60 disabled:opacity-50"
                      >
                        {isSplittingObjects ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Layers className="h-3.5 w-3.5" />
                        )}
                        <span>{t.step2.splitObjects}</span>
                      </button>
                    )}
                  </>
                );
              })()}

              {(onAutoArrange || sceneObjects.length > 1) && (() => {
                const triggerArrange = (spreadMode: boolean) => {
                  if (sceneObjects.length > 1 && onChangeSceneObjects) {
                    const activePlate =
                      plates.find((p) => p.id === activePlateId) ?? plates[0];
                    const [pcx, pcy] = activePlate?.center_offset ?? [0, 0];
                    const onActivePlate = sceneObjects.filter(
                      (o) => (o.plate_id || 'plate_1') === activePlateId,
                    );
                    const pool = onActivePlate.length > 0 ? onActivePlate : sceneObjects;
                    const useSelection =
                      selectedObjectIds.length >= 2 &&
                      selectedObjectIds.length < pool.length;
                    const targetSetIds = useSelection
                      ? new Set(selectedObjectIds)
                      : new Set(pool.map((o) => o.object_id));
                    const arrangedLocal = arrangeSceneObjectsOnBed(
                      pool,
                      targetSetIds,
                      printer,
                      spreadMode,
                    );
                    const arrangedMap = new Map(
                      arrangedLocal.map((o) => [
                        o.object_id,
                        {
                          ...o,
                          offset_x: Math.round((o.offset_x + pcx) * 100) / 100,
                          offset_y: Math.round((o.offset_y + pcy) * 100) / 100,
                        },
                      ]),
                    );
                    onChangeSceneObjects(
                      sceneObjects.map((o) => arrangedMap.get(o.object_id) ?? o),
                    );
                  } else if (onAutoArrange) {
                    void onAutoArrange(instances, { spread: spreadMode });
                  }
                };
                return (
                  <>
                    <button
                      type="button"
                      disabled={isAutoArranging}
                      onClick={() => triggerArrange(false)}
                      title="Auto-Ordenar piezas en la cama (compacto)"
                      className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950/70 px-2 py-1 text-[11px] font-medium text-cyan-200 hover:border-cyan-500/60 disabled:opacity-50"
                    >
                      {isAutoArranging ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <LayoutGrid className="h-3.5 w-3.5" />
                      )}
                      <span>Ordenar</span>
                    </button>
                    <button
                      type="button"
                      disabled={isAutoArranging}
                      onClick={() => triggerArrange(true)}
                      title="Distribuir piezas lo más alejadas posible en toda la cama para evitar colisiones"
                      className="flex items-center gap-1 rounded-lg border border-emerald-700/60 bg-emerald-950/40 px-2 py-1 text-[11px] font-medium text-emerald-200 hover:border-emerald-400/70 disabled:opacity-50"
                    >
                      {isAutoArranging ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Maximize2 className="h-3.5 w-3.5" />
                      )}
                      <span>Distribuir</span>
                    </button>
                  </>
                );
              })()}

              {onExportSelection && (
                <div className="relative">
                  <button
                    type="button"
                    disabled={isExporting}
                    onClick={() => setExportMenuOpen((v) => !v)}
                    className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${exportMenuOpen
                      ? 'border-emerald-500 bg-emerald-500/20 text-emerald-200'
                      : 'border-slate-700 bg-slate-950/70 text-emerald-200 hover:border-emerald-500/60'
                      }`}
                  >
                    {isExporting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    <span>{isExporting ? t.exportMenu.exporting : t.exportMenu.exportSelection}</span>
                  </button>
                  {exportMenuOpen && (
                    <div className="absolute right-0 top-full z-40 mt-1.5 w-64 space-y-2 rounded-xl border border-slate-700 bg-slate-900/95 p-2.5 text-[11px] shadow-2xl backdrop-blur">
                      <label className="flex cursor-pointer items-center justify-between gap-2 text-slate-200">
                        <span>{t.exportMenu.applyTransforms}</span>
                        <input
                          type="checkbox"
                          checked={exportApplyTransforms}
                          onChange={(e) => setExportApplyTransforms(e.target.checked)}
                          className="accent-emerald-400"
                        />
                      </label>
                      <div className="grid grid-cols-2 gap-1">
                        <button
                          type="button"
                          onClick={() => setExportCenterOnBed(true)}
                          className={`rounded-lg border px-1.5 py-1 text-[10px] font-medium transition ${exportCenterOnBed
                            ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400'
                            }`}
                        >
                          {t.exportMenu.centerOnZ0}
                        </button>
                        <button
                          type="button"
                          onClick={() => setExportCenterOnBed(false)}
                          className={`rounded-lg border px-1.5 py-1 text-[10px] font-medium transition ${!exportCenterOnBed
                            ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400'
                            }`}
                        >
                          {t.exportMenu.keepBedPosition}
                        </button>
                      </div>
                      <div className="space-y-1 border-t border-slate-800 pt-1.5">
                        {(
                          [
                            ['3mf', false, t.exportMenu.export3mf],
                            ['stl', false, t.exportMenu.exportStl],
                            ['obj', false, t.exportMenu.exportObj],
                            ['3mf', true, t.exportMenu.exportFullPlate3mf],
                          ] as const
                        ).map(([fmt, allPlate, label]) => (
                          <button
                            key={`${fmt}-${allPlate ? 'all' : 'sel'}`}
                            type="button"
                            disabled={isExporting}
                            onClick={() => {
                              setExportMenuOpen(false);
                              void onExportSelection({
                                format: fmt,
                                applyTransforms: exportApplyTransforms,
                                centerOnBed: exportCenterOnBed,
                                exportAllPlate: allPlate,
                              });
                            }}
                            className="flex w-full items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1.5 text-left text-[10px] font-medium text-slate-200 hover:border-emerald-500/50 hover:text-emerald-200"
                          >
                            <Download className="h-3 w-3 shrink-0 text-emerald-400" />
                            <span>{label}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {(stlFile || meshId || sceneObjects.length > 0 || (parsedGcode && totalLayers > 0)) && (() => {
            const hasGcodeLayers = Boolean(parsedGcode && totalLayers > 0);
            const activePlateNum = String(
              plates.find((p) => p.id === activePlateId)?.index ?? 1,
            ).padStart(2, '0');
            return (
              <div className="pointer-events-auto flex items-center gap-1.5 rounded-xl border border-slate-800/90 bg-slate-900/90 p-1 backdrop-blur">
                <button
                  type="button"
                  onClick={() => setViewMode('stl')}
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition ${viewMode === 'stl'
                    ? 'bg-cyan-500/20 text-cyan-300'
                    : 'text-slate-400 hover:text-slate-200'
                    }`}
                >
                  <Box className="h-3.5 w-3.5" />
                  Vista STL / 3MF
                </button>
                <button
                  type="button"
                  disabled={!hasGcodeLayers}
                  onClick={() => {
                    if (hasGcodeLayers) setViewMode('gcode');
                  }}
                  title={
                    hasGcodeLayers
                      ? undefined
                      : 'Lamina una placa para ver las capas'
                  }
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition ${!hasGcodeLayers
                    ? 'cursor-not-allowed text-slate-500 opacity-50'
                    : viewMode === 'gcode'
                      ? 'bg-orange-500/20 text-orange-300'
                      : 'text-slate-400 hover:text-slate-200'
                    }`}
                >
                  <Layers className="h-3.5 w-3.5" />
                  {hasGcodeLayers
                    ? `Vista de laminado (${totalLayers})`
                    : 'Vista de laminado'}
                </button>
                <button
                  type="button"
                  onClick={() => onOpenProfileInspector?.()}
                  title={
                    hasSlicedProfile
                      ? t.profileInspector.savedBadge
                      : t.profileInspector.buttonLabel
                  }
                  className="flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium text-cyan-200 transition hover:bg-cyan-500/20"
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" />
                  <span>{t.profileInspector.buttonLabel}</span>
                </button>
                {onSliceActivePlate && viewMode === 'stl' && (() => {
                  const actPl = plates.find((p) => p.id === activePlateId) ?? plates[0];
                  const actProf = actPl?.profile;
                  const profLh =
                    typeof actProf?.layer_height === 'number'
                      ? `${actProf.layer_height.toFixed(2)} mm`
                      : actProf?.dynamic_profile_id === 'calidad'
                        ? '0.12 mm'
                        : actProf?.dynamic_profile_id === 'velocidad'
                          ? '0.28 mm'
                          : '0.20 mm';
                  const activePlateHasObjects =
                    sceneObjects.length > 0
                      ? sceneObjects.some(
                          (o) =>
                            (o.plate_id || 'plate_1') === activePlateId &&
                            resolvePlateIdAtXY(o.offset_x, o.offset_y) === activePlateId,
                        )
                      : instances.length > 0
                        ? instances.some(
                            (it) =>
                              (it.plate_id || 'plate_1') === activePlateId &&
                              resolvePlateIdAtXY(it.offset_x, it.offset_y) === activePlateId,
                          )
                        : activePlateId === (plates[0]?.id ?? 'plate_1');
                  return (
                    <div className="ml-1 flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={isSlicing || !activePlateHasObjects}
                        onClick={onSliceActivePlate}
                        title={activePlateHasObjects ? undefined : t.step2.emptyPlateWarning}
                        className={`flex items-center gap-1.5 rounded-lg border px-3 py-1 text-xs font-bold shadow-sm transition ${
                          !activePlateHasObjects
                            ? 'cursor-not-allowed border-slate-700 bg-slate-800/60 text-slate-400 opacity-50'
                            : 'border-emerald-400/60 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-50'
                        }`}
                      >
                        {isSlicing ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Play className="h-3.5 w-3.5" />
                        )}
                        <span>
                          {t.step2.slicePlate} ({activePlateNum})
                        </span>
                      </button>
                      {actProf && (
                        <span className="hidden rounded-md border border-slate-700/80 bg-slate-950/75 px-2 py-0.5 text-[10px] font-medium text-slate-300 xl:inline-block">
                          {profLh} ·{' '}
                          {actProf.supports ? t.step2.supportsShort : t.step2.noSupportsShort} ·{' '}
                          {actProf.adhesion_type === 'raft'
                            ? t.step2.raftShort
                            : actProf.adhesion_type === 'brim'
                              ? t.step2.brimShort
                              : t.step2.noAdhesionShort}
                        </span>
                      )}
                    </div>
                  );
                })()}
              </div>
            );
          })()}
        </div>

        {/* Barra flotante de gestión multi-placa (01, 02, 03...) */}
        {stlFile && viewMode === 'stl' && plates.length > 1 && (
          <div className="pointer-events-auto flex flex-wrap items-center gap-1.5 self-end rounded-xl border border-slate-800/95 bg-slate-900/90 px-2.5 py-1.5 text-[11px] backdrop-blur">
            {plates.map((pl) => {
              const isAct = pl.id === activePlateId;
              const numLabel = String(pl.index).padStart(2, '0');
              return (
                <div
                  key={pl.id}
                  className={`flex items-center gap-1 rounded-lg border px-2 py-0.5 transition ${
                    isAct
                      ? 'border-emerald-400/70 bg-emerald-500/20 text-emerald-200'
                      : 'border-slate-700 bg-slate-950/80 text-slate-300'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => onSelectPlate?.(pl.id)}
                    className="flex items-center gap-1 font-semibold"
                  >
                    <span className="rounded bg-emerald-500/30 px-1 font-mono text-[10px] text-emerald-200">
                      {numLabel}
                    </span>
                    <span>{pl.name}</span>
                  </button>
                  {onToggleLockPlate && (
                    <button
                      type="button"
                      onClick={() => onToggleLockPlate(pl.id)}
                      title={pl.locked ? t.step2.unlockPlate : t.step2.lockPlate}
                      className="text-slate-400 hover:text-amber-300"
                    >
                      {pl.locked ? (
                        <Lock className="h-3 w-3 text-amber-300" />
                      ) : (
                        <Unlock className="h-3 w-3" />
                      )}
                    </button>
                  )}
                  {plates.length > 1 && onDeletePlate && (
                    <button
                      type="button"
                      onClick={() => onDeletePlate(pl.id)}
                      title={t.step2.deletePlate}
                      className="text-slate-400 hover:text-rose-400"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Submenú flotante CAD activo (Vista STL / 3MF) */}
        {stlFile && viewMode === 'stl' && activeCadTool && (
          <div className="pointer-events-auto max-h-[60vh] w-72 space-y-2 overflow-y-auto rounded-2xl border border-slate-800/95 bg-slate-900/92 p-3 text-xs shadow-2xl backdrop-blur">
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-1.5">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Herramienta CAD
              </span>
              <button
                type="button"
                onClick={() => setActiveCadTool(null)}
                title="Cerrar panel de herramienta"
                aria-label="Cerrar panel de herramienta"
                className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
              >
                <span>Cerrar</span>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            {activeCadTool === 'select' && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">
                    Instancias en Plato ({sceneObjects.length > 0 ? sceneObjects.length : instances.length})
                  </span>
                  <button
                    type="button"
                    onClick={() => handleCloneCopies(1)}
                    className="flex items-center gap-1 rounded-md border border-cyan-500/40 bg-cyan-500/15 px-2 py-0.5 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25"
                  >
                    <CopyPlus className="h-3 w-3" />
                    +1
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <span className="text-[11px] text-slate-400">Clonar</span>
                  <input
                    type="number"
                    min={1}
                    max={Math.max(1, cloneCapacityInfo.maxAllowed)}
                    value={cloneCount}
                    onChange={(e) => {
                      setCloneLimitNotice(null);
                      setCloneCount(Math.max(1, Number(e.target.value) || 1));
                    }}
                    className="w-12 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-center font-mono text-xs text-slate-100"
                  />
                  <button
                    type="button"
                    onClick={() => handleCloneCopies(cloneCount)}
                    className="flex-1 rounded-lg bg-cyan-500/20 py-1 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/30"
                  >
                    Multiplicar + Ordenar
                  </button>
                </div>
                <div className="flex items-center justify-between text-[10px] text-slate-400">
                  <span>
                    Límite máx. en cama:{' '}
                    <strong className="font-mono text-cyan-300">
                      {cloneCapacityInfo.maxAllowed}
                    </strong>
                  </span>
                  <span className="text-slate-500">
                    {cloneCapacityInfo.reason === 'complexity'
                      ? '20M triángulos máx.'
                      : 'Por tamaño de cama'}
                  </span>
                </div>
                {cloneLimitNotice && (
                  <div className="rounded-lg border border-amber-500/45 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-200">
                    {cloneLimitNotice}
                  </div>
                )}

                <div className="max-h-36 space-y-1 overflow-y-auto pr-0.5">
                  {sceneObjects.length > 0 ? (
                    <>
                      <div className="mb-1 flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => onSelectObjects?.(sceneObjects.map((o) => o.object_id))}
                          className="flex-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-1.5 py-1 text-[10px] font-semibold text-cyan-200 hover:bg-cyan-500/25"
                        >
                          Seleccionar Todo ({sceneObjects.length})
                        </button>
                        <button
                          type="button"
                          onClick={() => onSelectObjects?.([])}
                          className="rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[10px] text-slate-300 hover:border-slate-500"
                        >
                          Deseleccionar
                        </button>
                        {selectedObjectIds.length > 0 && sceneObjects.length > 1 && (
                          <button
                            type="button"
                            onClick={handleDeleteSelectedObjects}
                            title="Eliminar piezas seleccionadas (Supr)"
                            className="rounded-lg border border-rose-500/45 bg-rose-500/15 px-1.5 py-1 text-[10px] font-semibold text-rose-200 hover:bg-rose-500/25"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        )}
                      </div>
                      {sceneObjects.map((obj) => {
                        const isSel = selectedSet.has(obj.object_id);
                        return (
                          <div
                            key={obj.object_id}
                            onClick={(e) => {
                              if (e.shiftKey || e.metaKey || e.ctrlKey) {
                                onSelectObjects?.(
                                  isSel
                                    ? selectedObjectIds.filter((id) => id !== obj.object_id)
                                    : [...selectedObjectIds, obj.object_id],
                                );
                              } else {
                                onSelectObjects?.([obj.object_id]);
                              }
                            }}
                            className={`flex cursor-pointer items-center justify-between gap-1.5 rounded-lg border px-2 py-1 text-[11px] ${isSel
                              ? 'border-cyan-500/60 bg-cyan-500/15 text-cyan-100'
                              : 'border-slate-800 bg-slate-950/70 text-slate-300'
                              }`}
                          >
                            <input
                              type="checkbox"
                              checked={isSel}
                              onChange={(e) => {
                                e.stopPropagation();
                                onSelectObjects?.(
                                  isSel
                                    ? selectedObjectIds.filter((id) => id !== obj.object_id)
                                    : [...selectedObjectIds, obj.object_id],
                                );
                              }}
                              onClick={(e) => e.stopPropagation()}
                              className="accent-cyan-400"
                            />
                            <span className="min-w-0 flex-1 truncate">
                              {obj.name} · ({obj.offset_x}, {obj.offset_y})
                            </span>
                          </div>
                        );
                      })}
                    </>
                  ) : (
                    <>
                      <div className="mb-1 flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => setSelectedInstanceIndices(instances.map((_, i) => i))}
                          className="flex-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-1.5 py-1 text-[10px] font-semibold text-cyan-200 hover:bg-cyan-500/25"
                        >
                          Seleccionar Todo ({instances.length})
                        </button>
                        <button
                          type="button"
                          onClick={() => setSelectedInstanceIndices([])}
                          className="rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[10px] text-slate-300 hover:border-slate-500"
                        >
                          Deseleccionar
                        </button>
                        {selectedInstanceIndices.length > 0 && instances.length > 1 && (
                          <button
                            type="button"
                            onClick={handleRemoveSelectedInstances}
                            title="Eliminar piezas seleccionadas"
                            className="rounded-lg border border-rose-500/45 bg-rose-500/15 px-1.5 py-1 text-[10px] font-semibold text-rose-200 hover:bg-rose-500/25"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        )}
                      </div>
                      {instances.map((it, idx) => {
                        const isInstSel = selectedInstanceIndices.includes(idx);
                        return (
                          <div
                            key={it.instance_id}
                            onClick={(e) => {
                              setActiveInstanceIdx(idx);
                              if (e.shiftKey || e.metaKey || e.ctrlKey) {
                                setSelectedInstanceIndices((prev) =>
                                  prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx],
                                );
                              } else {
                                setSelectedInstanceIndices([idx]);
                              }
                            }}
                            className={`flex cursor-pointer items-center justify-between gap-1.5 rounded-lg border px-2 py-1 text-[11px] ${isInstSel || idx === safeIdx
                              ? 'border-cyan-500/60 bg-cyan-500/15 text-cyan-100'
                              : 'border-slate-800 bg-slate-950/70 text-slate-300'
                              }`}
                          >
                            <input
                              type="checkbox"
                              checked={isInstSel}
                              onChange={(e) => {
                                e.stopPropagation();
                                setActiveInstanceIdx(idx);
                                setSelectedInstanceIndices((prev) =>
                                  prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx],
                                );
                              }}
                              onClick={(e) => e.stopPropagation()}
                              className="accent-cyan-400"
                            />
                            <span className="min-w-0 flex-1 truncate">
                              Pieza #{idx + 1} · ({it.offset_x}, {it.offset_y}) mm
                            </span>
                            {instances.length > 1 && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleRemoveInstance(idx);
                                }}
                                className="text-slate-500 hover:text-rose-400"
                                title="Eliminar copia"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                        );
                      })}
                    </>
                  )}
                </div>
              </>
            )}

            {activeCadTool === 'move' && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">
                    {selectedSceneObjs.length >= 2
                      ? `Mover ${selectedSceneObjs.length} piezas seleccionadas`
                      : `Mover Pieza (mm)`}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      if (selectedSceneObjs.length >= 2) {
                        applyGroupMoveDelta(-groupCentroid.x, -groupCentroid.y);
                      } else {
                        updateActiveInstance({ offset_x: 0, offset_y: 0, offset_z: 0 });
                      }
                    }}
                    className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-cyan-500"
                  >
                    {selectedSceneObjs.length >= 2 ? 'Centrar grupo' : 'Centrar'}
                  </button>
                </div>
                <div className="grid grid-cols-3 gap-1.5">
                  <div>
                    <label className="mb-0.5 block text-[10px] text-slate-400">
                      {selectedSceneObjs.length >= 2 ? 'Cx (mm)' : 'X (mm)'}
                    </label>
                    <input
                      type="number"
                      step={1}
                      value={selectedSceneObjs.length >= 2 ? groupCentroid.x : activeInstance.offset_x}
                      onChange={(e) => {
                        const val = Number(e.target.value) || 0;
                        if (selectedSceneObjs.length >= 2) {
                          applyGroupMoveDelta(val - groupCentroid.x, 0);
                        } else {
                          updateActiveInstance({ offset_x: val });
                        }
                      }}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 font-mono text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[10px] text-slate-400">
                      {selectedSceneObjs.length >= 2 ? 'Cy (mm)' : 'Y (mm)'}
                    </label>
                    <input
                      type="number"
                      step={1}
                      value={selectedSceneObjs.length >= 2 ? groupCentroid.y : activeInstance.offset_y}
                      onChange={(e) => {
                        const val = Number(e.target.value) || 0;
                        if (selectedSceneObjs.length >= 2) {
                          applyGroupMoveDelta(0, val - groupCentroid.y);
                        } else {
                          updateActiveInstance({ offset_y: val });
                        }
                      }}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 font-mono text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[10px] text-slate-400">
                      {selectedSceneObjs.length >= 2
                        ? isAllDropToBed
                          ? 'Cz (Fija)'
                          : 'Cz (mm)'
                        : `Z ${isAllDropToBed ? '(Fija)' : '(mm)'}`}
                    </label>
                    <input
                      type="number"
                      min={isAllDropToBed ? 0 : undefined}
                      step={1}
                      disabled={isAllDropToBed}
                      value={
                        isAllDropToBed
                          ? 0
                          : selectedSceneObjs.length >= 2
                            ? groupCentroid.z
                            : activeInstance.offset_z
                      }
                      onChange={(e) => {
                        const val = Number(e.target.value) || 0;
                        if (selectedSceneObjs.length >= 2) {
                          applyGroupMoveDelta(0, 0, val - groupCentroid.z);
                        } else {
                          updateActiveInstance({ offset_z: val });
                        }
                      }}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-1 font-mono text-xs text-slate-100 disabled:opacity-45"
                    />
                  </div>
                </div>
                <p className="text-[10px] text-slate-400">
                  Usa el gizmo 3D sobre la pieza o ajusta coordenadas exactas.
                </p>
              </>
            )}

            {activeCadTool === 'rotate' && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">Rotar (°)</span>
                  <button
                    type="button"
                    onClick={() => updateActiveInstance({ rot_x: 0, rot_y: 0, rot_z: 0 })}
                    className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300"
                  >
                    Reset 0°
                  </button>
                </div>
                {(
                  [
                    ['rot_x', 'Eje X'],
                    ['rot_y', 'Eje Y'],
                    ['rot_z', 'Eje Z'],
                  ] as const
                ).map(([axisKey, label]) => (
                  <div key={axisKey} className="flex items-center justify-between gap-1.5">
                    <span className="w-10 text-[11px] text-slate-400">{label}</span>
                    <button
                      type="button"
                      onClick={() => rotateAxis(axisKey, -90)}
                      className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-cyan-500"
                    >
                      -90°
                    </button>
                    <button
                      type="button"
                      onClick={() => rotateAxis(axisKey, -45)}
                      className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-cyan-500"
                    >
                      -45°
                    </button>
                    <input
                      type="number"
                      step={5}
                      value={Math.round(activeInstance[axisKey] * 10) / 10}
                      onChange={(e) =>
                        updateActiveInstance({
                          [axisKey]: (((Number(e.target.value) || 0) % 360) + 360) % 360,
                        })
                      }
                      className="w-14 rounded border border-slate-700 bg-slate-950 px-1 py-0.5 text-center font-mono text-xs text-cyan-300"
                    />
                    <button
                      type="button"
                      onClick={() => rotateAxis(axisKey, 45)}
                      className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-cyan-500"
                    >
                      +45°
                    </button>
                    <button
                      type="button"
                      onClick={() => rotateAxis(axisKey, 90)}
                      className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-cyan-500"
                    >
                      +90°
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  disabled={isAutoOrienting}
                  onClick={onAutoOrient}
                  className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-emerald-500/45 bg-emerald-500/15 py-1.5 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
                >
                  {isAutoOrienting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Compass className="h-3.5 w-3.5" />
                  )}
                  Auto-Orientar sin Escalar
                </button>
              </>
            )}

            {activeCadTool === 'scale' && selectedSceneObjs.length >= 2 && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">
                    Redimensionar {selectedSceneObjs.length} piezas
                  </span>
                  <span className="font-mono text-[10px] text-cyan-300">
                    {groupScalePct}%
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      const nextPct = Math.max(10, groupScalePct - 10);
                      applyGroupScaleFactor(nextPct / groupScalePct, nextPct);
                    }}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-300 hover:border-cyan-500/60"
                  >
                    -10%
                  </button>
                  <input
                    type="number"
                    min={10}
                    max={500}
                    step={5}
                    value={groupScalePct}
                    onChange={(e) => {
                      const nextPct = Math.max(10, Math.min(500, Number(e.target.value) || 100));
                      applyGroupScaleFactor(nextPct / groupScalePct, nextPct);
                    }}
                    className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-center font-mono text-xs text-cyan-300"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const nextPct = Math.min(500, groupScalePct + 10);
                      applyGroupScaleFactor(nextPct / groupScalePct, nextPct);
                    }}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-300 hover:border-cyan-500/60"
                  >
                    +10%
                  </button>
                </div>
                <p className="text-[10px] text-slate-400">
                  Escala proporcionalmente alrededor del centroide manteniendo separación.
                </p>
              </>
            )}

            {activeCadTool === 'scale' && selectedSceneObjs.length < 2 && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">Redimensionar</span>
                  <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-300">
                    <input
                      type="checkbox"
                      checked={uniformScale}
                      onChange={(e) => {
                        const uni = e.target.checked;
                        updateActiveInstance(
                          uni
                            ? { scale_x: null, scale_y: null, scale_z: null }
                            : {
                              scale_x: activeInstance.scale_percent,
                              scale_y: activeInstance.scale_percent,
                              scale_z: activeInstance.scale_percent,
                            },
                          { uniformScale: uni },
                        );
                      }}
                      className="accent-cyan-500"
                    />
                    Escala uniforme
                  </label>
                </div>

                {uniformScale ? (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => adjustUniformScale(activeInstance.scale_percent - 10)}
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-300 hover:border-cyan-500/60"
                    >
                      -10%
                    </button>
                    <div className="flex flex-1 items-center rounded border border-slate-700 bg-slate-950 px-2 py-1 focus-within:border-cyan-400">
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label="Escala global (%)"
                        value={draftGlobalPct}
                        onChange={(e) => handleEditGlobalPct(e.target.value)}
                        onBlur={() => commitDraftScale({ kind: 'global' })}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            commitDraftScale({ kind: 'global' });
                          } else if (e.key === 'Escape') {
                            syncScaleDraftsFromState();
                          }
                        }}
                        className="w-full bg-transparent text-right font-mono text-xs text-slate-100 focus:outline-none"
                      />
                      <span className="ml-1 text-[11px] text-slate-400">%</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => adjustUniformScale(activeInstance.scale_percent + 10)}
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-300 hover:border-cyan-500/60"
                    >
                      +10%
                    </button>
                  </div>
                ) : null}

                <div className="space-y-1.5">
                  {(['X', 'Y', 'Z'] as const).map((label, rawIdx) => {
                    const idx = rawIdx as 0 | 1 | 2;
                    return (
                      <div key={label} className="grid grid-cols-[20px_1fr_1fr] items-center gap-1.5">
                        <span className="font-mono text-[11px] text-slate-400">{label}</span>
                        <div className="flex items-center rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 focus-within:border-cyan-400">
                          <input
                            type="text"
                            inputMode="decimal"
                            aria-label={`Escala ${label} (%)`}
                            value={draftAxisPct[idx]}
                            onChange={(e) => handleEditAxisPct(idx, e.target.value)}
                            onBlur={() => commitDraftScale({ kind: 'axisPct', idx })}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                commitDraftScale({ kind: 'axisPct', idx });
                              } else if (e.key === 'Escape') {
                                syncScaleDraftsFromState();
                              }
                            }}
                            className="w-full bg-transparent text-right font-mono text-[11px] text-slate-100 focus:outline-none"
                          />
                          <span className="ml-0.5 text-[10px] text-slate-500">%</span>
                        </div>
                        <div className="flex items-center rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 focus-within:border-cyan-400">
                          <input
                            type="text"
                            inputMode="decimal"
                            aria-label={`Tamaño ${label} (mm)`}
                            value={draftAxisMm[idx]}
                            onChange={(e) => handleEditAxisMm(idx, e.target.value)}
                            onBlur={() => commitDraftScale({ kind: 'axisMm', idx })}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                commitDraftScale({ kind: 'axisMm', idx });
                              } else if (e.key === 'Escape') {
                                syncScaleDraftsFromState();
                              }
                            }}
                            className="w-full bg-transparent text-right font-mono text-[11px] text-cyan-300 focus:outline-none"
                          />
                          <span className="ml-0.5 text-[10px] text-slate-500">mm</span>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="grid grid-cols-[auto_1fr] gap-1.5">
                  <button
                    type="button"
                    onClick={() => commitDraftScale({ kind: 'apply' })}
                    className="rounded-lg border border-emerald-500/50 bg-emerald-500/20 px-3 py-1.5 text-[11px] font-semibold text-emerald-100 hover:bg-emerald-500/30"
                  >
                    Aplicar
                  </button>
                  <button
                    type="button"
                    onClick={() => adjustUniformScale(recommendedScalePercent)}
                    className="flex items-center justify-center gap-1.5 rounded-lg border border-cyan-500/45 bg-cyan-500/15 py-1.5 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/25"
                  >
                    <Maximize2 className="h-3.5 w-3.5" />
                    Auto-Ajustar ({recommendedScalePercent}%)
                  </button>
                </div>
              </>
            )}

            {activeCadTool === 'lay_on_face' && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">
                    Colocar en Cara (Casco Convexo)
                  </span>
                  {isLoadingFaces && <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />}
                </div>
                <p className="text-[10px] text-slate-400">
                  Haz clic en una faceta iluminada en el 3D o en la lista para apoyarla plana sobre Z = 0.
                </p>
                <div className="max-h-36 space-y-1 overflow-y-auto pr-0.5">
                  {layCandidates.slice(0, 8).map((cand) => (
                    <button
                      key={cand.face_id}
                      type="button"
                      onClick={() =>
                        updateActiveInstance({
                          rot_x: cand.rot_x,
                          rot_y: cand.rot_y,
                          rot_z: cand.rot_z,
                          drop_to_bed: true,
                          offset_z: 0,
                        })
                      }
                      className="flex w-full items-center justify-between rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 text-left text-[11px] text-slate-200 hover:border-emerald-500/60"
                    >
                      <span>Cara #{cand.face_id + 1}</span>
                      <span className="font-mono text-[10px] text-emerald-300">
                        {cand.area_mm2.toFixed(0)} mm²
                      </span>
                    </button>
                  ))}
                </div>
              </>
            )}

            {activeCadTool === 'cut' && (
              <>
                <span className="block font-semibold text-slate-100">
                  Cortar Modelo por Plano
                </span>
                <div>
                  <div className="mb-0.5 flex items-center justify-between text-[11px]">
                    <span className="text-slate-400">Altura Z (mm)</span>
                    <span className="font-mono text-cyan-300">
                      {cutZMm.toFixed(1)} / {activeSizeMm[2].toFixed(1)} mm
                    </span>
                  </div>
                  <input
                    type="range"
                    min={0.5}
                    max={Math.max(1, activeSizeMm[2] - 0.5)}
                    step={0.5}
                    value={cutZMm}
                    onChange={(e) => setCutZMm(Number(e.target.value))}
                    className="w-full cursor-pointer accent-cyan-500"
                  />
                </div>

                <div className="grid grid-cols-2 gap-1.5">
                  <div>
                    <label className="mb-0.5 block text-[10px] text-slate-400">Inclin. X (°)</label>
                    <input
                      type="number"
                      min={-45}
                      max={45}
                      value={cutTiltX}
                      onChange={(e) => setCutTiltX(Number(e.target.value) || 0)}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 font-mono text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[10px] text-slate-400">Inclin. Y (°)</label>
                    <input
                      type="number"
                      min={-45}
                      max={45}
                      value={cutTiltY}
                      onChange={(e) => setCutTiltY(Number(e.target.value) || 0)}
                      className="w-full rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 font-mono text-xs text-slate-100"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-1">
                  {(
                    [
                      ['upper', 'Superior'],
                      ['lower', 'Inferior'],
                      ['both', 'Ambas'],
                    ] as const
                  ).map(([m, lbl]) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setCutKeepMode(m)}
                      className={`rounded-md border py-1 text-[10px] font-semibold ${cutKeepMode === m
                        ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                        : 'border-slate-800 bg-slate-950 text-slate-400'
                        }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>

                {onCutMesh && (
                  <button
                    type="button"
                    disabled={isCuttingMesh}
                    onClick={() =>
                      void onCutMesh({
                        cutZMm,
                        tiltXDeg: cutTiltX,
                        tiltYDeg: cutTiltY,
                        keepMode: cutKeepMode,
                      })
                    }
                    className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-cyan-500/25 py-1.5 text-[11px] font-semibold text-cyan-100 hover:bg-cyan-500/35 disabled:opacity-50"
                  >
                    {isCuttingMesh ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Scissors className="h-3.5 w-3.5" />
                    )}
                    Ejecutar Corte Cerrado
                  </button>
                )}
              </>
            )}

            {activeCadTool === 'color_paint' && (() => {
              const isMultiScene = sceneObjects.length > 1;
              const targetSceneObj =
                sceneObjects.length === 1
                  ? sceneObjects[0]
                  : selectedSceneObjs.length === 1
                    ? selectedSceneObjs[0]
                    : null;
              const targetInst = sceneObjects.length === 0 ? activeInstance : null;
              const hasTarget = Boolean(targetSceneObj || targetInst);
              const targetName = targetSceneObj
                ? targetSceneObj.name
                : targetInst
                  ? `Pieza #${safeIdx + 1}`
                  : '';
              const curMap: ColorPaintMap =
                (targetSceneObj ? targetSceneObj.color_paint_map : targetInst?.color_paint_map) ?? {};
              const totalPainted = Object.keys(curMap).length;
              const palette = extruderColors ?? ['#F68D11', '#191919', '#DBDADA', '#EC120B'];

              const updateTargetColorPaint = (nextMap: ColorPaintMap) => {
                if (targetSceneObj && onChangeSceneObjects) {
                  onChangeSceneObjects(
                    sceneObjects.map((o) =>
                      o.object_id === targetSceneObj.object_id ? { ...o, color_paint_map: nextMap } : o,
                    ),
                  );
                } else if (targetInst) {
                  updateActiveInstance({ color_paint_map: nextMap });
                }
              };

              return (
                <>
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-semibold text-cyan-200">Pintar Color (Orca)</span>
                    {(totalPainted > 0 || colorPaintTriCount > 0) && (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        <span className="text-cyan-300">{totalPainted.toLocaleString()}</span>
                        {colorPaintTriCount > 0 ? ` / ${colorPaintTriCount.toLocaleString()}` : ''}
                      </span>
                    )}
                  </div>

                  {isMultiScene && !targetSceneObj ? (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                      Selecciona 1 pieza en el plato para pintarla.
                    </div>
                  ) : (
                    <div className="rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2 py-1 text-[10px] text-cyan-100">
                      <span className="text-slate-400">Pintando: </span>
                      <strong className="font-semibold">{targetName}</strong>
                    </div>
                  )}

                  {hasTarget && (
                    <>
                      <div className="grid grid-cols-5 gap-1">
                        {[1, 2, 3, 4].map((extNum) => {
                          const hex = palette[extNum - 1] || '#94a3b8';
                          const active = colorBrushExtruder === extNum;
                          return (
                            <button
                              key={extNum}
                              type="button"
                              onClick={() => setColorBrushExtruder(extNum)}
                              title={`Filamento T${extNum - 1}`}
                              className={`flex items-center justify-center gap-1 rounded-lg border py-1 text-[10px] font-bold transition ${active
                                ? 'border-cyan-400 bg-cyan-500/20 text-white ring-1 ring-cyan-400/50'
                                : 'border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-600'
                                }`}
                            >
                              <span
                                className="h-2.5 w-2.5 rounded-full border border-white/40"
                                style={{ backgroundColor: hex }}
                              />
                              <span>T{extNum - 1}</span>
                            </button>
                          );
                        })}
                        <button
                          type="button"
                          onClick={() => setColorBrushExtruder(0)}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${colorBrushExtruder === 0
                            ? 'border-rose-400 bg-rose-500/20 text-rose-100'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          Borrar
                        </button>
                      </div>

                      <div className="grid grid-cols-2 gap-1">
                        {(
                          [
                            ['sphere', 'Esfera'],
                            ['smart_fill', 'Relleno'],
                            ['height_range', 'Altura Z'],
                            ['triangle', 'Triángulo'],
                          ] as const
                        ).map(([mode, label]) => (
                          <button
                            key={mode}
                            type="button"
                            onClick={() => setColorBrushTool(mode)}
                            className={`rounded-lg border py-1 text-[10px] font-semibold transition ${colorBrushTool === mode
                              ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                              : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                              }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>

                      {colorBrushTool === 'sphere' && (
                        <div>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">Radio Pincel</span>
                            <span className="font-mono font-semibold text-cyan-300">{colorBrushRadius} mm</span>
                          </div>
                          <input
                            type="range"
                            min={1}
                            max={25}
                            step={1}
                            value={colorBrushRadius}
                            onChange={(e) => setColorBrushRadius(Number(e.target.value))}
                            className="h-1.5 w-full cursor-pointer accent-cyan-400"
                          />
                        </div>
                      )}
                      {colorBrushTool === 'smart_fill' && (
                        <div>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">Ángulo Relleno</span>
                            <span className="font-mono font-semibold text-cyan-300">{colorSmartFillAngle}°</span>
                          </div>
                          <input
                            type="range"
                            min={5}
                            max={80}
                            step={5}
                            value={colorSmartFillAngle}
                            onChange={(e) => setColorSmartFillAngle(Number(e.target.value))}
                            className="h-1.5 w-full cursor-pointer accent-cyan-400"
                          />
                        </div>
                      )}
                      {colorBrushTool === 'height_range' && (
                        <div>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">Franja Altura Z</span>
                            <span className="font-mono font-semibold text-cyan-300">{colorHeightBandMm} mm</span>
                          </div>
                          <input
                            type="range"
                            min={0.5}
                            max={20}
                            step={0.5}
                            value={colorHeightBandMm}
                            onChange={(e) => setColorHeightBandMm(Number(e.target.value))}
                            className="h-1.5 w-full cursor-pointer accent-cyan-400"
                          />
                        </div>
                      )}

                      <div className="flex items-center justify-between gap-1 text-[10px] text-slate-400">
                        <span>Click: pintar · Shift/Click der.: borrar</span>
                        {totalPainted > 0 && (
                          <button
                            type="button"
                            onClick={() => updateTargetColorPaint({})}
                            className="rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-rose-200 hover:bg-rose-500/25"
                          >
                            Limpiar
                          </button>
                        )}
                      </div>
                    </>
                  )}
                </>
              );
            })()}

            {activeCadTool === 'support_blocker' && (() => {
              const isMultiScene = sceneObjects.length > 1;
              const targetSceneObj =
                sceneObjects.length === 1
                  ? sceneObjects[0]
                  : selectedSceneObjs.length === 1
                    ? selectedSceneObjs[0]
                    : null;
              const targetInst = sceneObjects.length === 0 ? activeInstance : null;
              const hasTarget = Boolean(targetSceneObj || targetInst);
              const targetName = targetSceneObj
                ? targetSceneObj.name
                : targetInst
                  ? `Pieza #${safeIdx + 1}`
                  : '';
              const curMap: SupportPaintMap =
                (targetSceneObj ? targetSceneObj.support_paint_map : targetInst?.support_paint_map) ?? {};
              const curMode: SupportPaintMode =
                (targetSceneObj ? targetSceneObj.support_paint_mode : targetInst?.support_paint_mode) ?? 'auto';

              let enforcerCount = 0;
              let blockerCount = 0;
              for (const v of Object.values(curMap)) {
                if (v === 1) enforcerCount += 1;
                else if (v === 2) blockerCount += 1;
              }
              const totalPainted = enforcerCount + blockerCount;

              const updateTargetPaint = (patch: {
                support_paint_map?: SupportPaintMap;
                support_paint_mode?: SupportPaintMode;
              }) => {
                if (targetSceneObj && onChangeSceneObjects) {
                  onChangeSceneObjects(
                    sceneObjects.map((o) =>
                      o.object_id === targetSceneObj.object_id ? { ...o, ...patch } : o,
                    ),
                  );
                } else if (targetInst) {
                  updateActiveInstance(patch);
                }
              };

              return (
                <>
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-semibold text-cyan-200">{t.supportPainting.title}</span>
                    {(totalPainted > 0 || targetPaintTriCount > 0) && (
                      <span
                        title={`${enforcerCount} forzados · ${blockerCount} bloqueados`}
                        className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        <span className={blockerCount >= enforcerCount ? 'text-rose-400' : 'text-emerald-400'}>
                          {totalPainted.toLocaleString()}
                        </span>
                        {targetPaintTriCount > 0 ? ` / ${targetPaintTriCount.toLocaleString()}` : ''}
                      </span>
                    )}
                  </div>

                  {isMultiScene && !targetSceneObj ? (
                    <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                      {t.supportPainting.selectObjectFirst}
                    </div>
                  ) : (
                    <div className="rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2 py-1 text-[10px] text-cyan-100">
                      <span className="text-slate-400">{t.supportPainting.editingObject} </span>
                      <strong className="font-semibold">{targetName}</strong>
                    </div>
                  )}

                  {hasTarget && (
                    <>
                      {/* Acción: Forzar (Verde) / Bloquear (Rojo) / Borrar */}
                      <div className="grid grid-cols-3 gap-1">
                        {(
                          [
                            [1, t.supportPainting.brushActionEnforce, 'emerald'],
                            [2, t.supportPainting.brushActionBlock, 'rose'],
                            [0, t.supportPainting.brushActionErase, 'slate'],
                          ] as const
                        ).map(([act, label, tone]) => {
                          const active = supportBrushAction === act;
                          const activeCls =
                            tone === 'emerald'
                              ? 'border-emerald-500 bg-emerald-500/20 text-emerald-200'
                              : tone === 'rose'
                                ? 'border-rose-500 bg-rose-500/20 text-rose-200'
                                : 'border-cyan-500 bg-cyan-500/20 text-cyan-200';
                          return (
                            <button
                              key={act}
                              type="button"
                              onClick={() => setSupportBrushAction(act)}
                              className={`rounded-lg border py-1 text-[10px] font-semibold transition ${active ? activeCls : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                                }`}
                            >
                              {label}
                            </button>
                          );
                        })}
                      </div>

                      {/* Herramienta: Pincel Esférico vs Relleno Inteligente vs Relleno Planar */}
                      <div className="grid grid-cols-3 gap-1">
                        <button
                          type="button"
                          onClick={() => setSupportBrushTool('sphere')}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${supportBrushTool === 'sphere'
                            ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          {t.supportPainting.toolSphere}
                        </button>
                        <button
                          type="button"
                          onClick={() => setSupportBrushTool('smart_fill')}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${supportBrushTool === 'smart_fill'
                            ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          {t.supportPainting.toolSmartFill}
                        </button>
                        <button
                          type="button"
                          onClick={() => setSupportBrushTool('planar')}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${supportBrushTool === 'planar'
                            ? 'border-violet-500 bg-violet-500/20 text-violet-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          R. Planar
                        </button>
                      </div>

                      {supportBrushTool === 'sphere' ? (
                        <div>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">{t.supportPainting.brushSizeLabel}</span>
                            <span className="font-mono font-semibold text-cyan-300">{blockerRadius} mm</span>
                          </div>
                          <input
                            type="range"
                            min={1}
                            max={25}
                            step={1}
                            value={Math.min(25, Math.max(1, blockerRadius))}
                            onChange={(e) => setBlockerRadius(Number(e.target.value))}
                            className="h-1.5 w-full cursor-pointer accent-cyan-400"
                          />
                        </div>
                      ) : supportBrushTool === 'smart_fill' ? (
                        <div>
                          <div className="mb-0.5 flex items-center justify-between text-[11px]">
                            <span className="text-slate-300">{t.supportPainting.smartFillAngleLabel}</span>
                            <span className="font-mono font-semibold text-cyan-300">{supportSmartFillAngle}°</span>
                          </div>
                          <input
                            type="range"
                            min={5}
                            max={80}
                            step={5}
                            value={supportSmartFillAngle}
                            onChange={(e) => setSupportSmartFillAngle(Number(e.target.value))}
                            className="h-1.5 w-full cursor-pointer accent-cyan-400"
                          />
                        </div>
                      ) : (
                        /* Relleno Planar controls */
                        <div className="space-y-1.5">
                          <div>
                            <div className="mb-0.5 flex items-center justify-between text-[11px]">
                              <span className="text-slate-300">Offset plano</span>
                              <span className="font-mono font-semibold text-violet-300">{supportPlanarOffsetMm.toFixed(1)} mm</span>
                            </div>
                            <input
                              type="range"
                              min={0}
                              max={10}
                              step={0.1}
                              value={supportPlanarOffsetMm}
                              onChange={(e) => setSupportPlanarOffsetMm(Number(e.target.value))}
                              className="h-1.5 w-full cursor-pointer accent-violet-400"
                            />
                          </div>
                          <label className="flex cursor-pointer items-center justify-between gap-2 text-[10px] text-slate-300">
                            <span>Solo conectados</span>
                            <input
                              type="checkbox"
                              checked={supportPlanarConnected}
                              onChange={(e) => setSupportPlanarConnected(e.target.checked)}
                              className="accent-violet-400"
                            />
                          </label>
                        </div>
                      )}

                      {/* Filtros de voladizo (> umbral°) */}
                      <div className="space-y-1 rounded-lg border border-slate-800 bg-slate-950/70 p-2">
                        <label className="flex cursor-pointer items-center justify-between gap-2 text-[10px] text-slate-300">
                          <span>{t.supportPainting.highlightOverhangsLabel}</span>
                          <input
                            type="checkbox"
                            checked={supportHighlightOverhangs}
                            onChange={(e) => setSupportHighlightOverhangs(e.target.checked)}
                            className="accent-amber-400"
                          />
                        </label>
                        <label className="flex cursor-pointer items-center justify-between gap-2 text-[10px] text-slate-300">
                          <span>{t.supportPainting.overhangsOnlyLabel}</span>
                          <input
                            type="checkbox"
                            checked={supportOverhangsOnly}
                            onChange={(e) => setSupportOverhangsOnly(e.target.checked)}
                            className="accent-amber-400"
                          />
                        </label>
                        {(supportHighlightOverhangs || supportOverhangsOnly) && (
                          <div>
                            <div className="flex items-center justify-between text-[10px]">
                              <span className="text-slate-400">{t.supportPainting.overhangThresholdLabel}</span>
                              <span className="font-mono text-amber-300">{supportOverhangThresholdDeg}°</span>
                            </div>
                            <input
                              type="range"
                              min={15}
                              max={75}
                              step={5}
                              value={supportOverhangThresholdDeg}
                              onChange={(e) => setSupportOverhangThresholdDeg(Number(e.target.value))}
                              className="h-1 w-full cursor-pointer accent-amber-400"
                            />
                          </div>
                        )}
                      </div>

                      {/* Modo: Auto + Bloqueadores vs Solo Forzadores */}
                      <div className="grid grid-cols-2 gap-1">
                        <button
                          type="button"
                          onClick={() => updateTargetPaint({ support_paint_mode: 'auto' })}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${curMode === 'auto'
                            ? 'border-cyan-500 bg-cyan-500/20 text-cyan-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          {t.supportPainting.modeAutoBlockers}
                        </button>
                        <button
                          type="button"
                          onClick={() => updateTargetPaint({ support_paint_mode: 'enforcers_only' })}
                          className={`rounded-lg border py-1 text-[10px] font-semibold transition ${curMode === 'enforcers_only'
                            ? 'border-emerald-500 bg-emerald-500/20 text-emerald-200'
                            : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                            }`}
                        >
                          {t.supportPainting.modeEnforcersOnly}
                        </button>
                      </div>

                      {/* Acciones por objeto: Bloquear todo / Limpiar */}
                      <div className="grid grid-cols-2 gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            if (targetSceneObj?.mesh_url) {
                              new STLLoader().load(targetSceneObj.mesh_url, (geo) => {
                                updateTargetPaint({
                                  support_paint_map: buildAllTrianglesSupportMap(geo, 2),
                                });
                                geo.dispose();
                              });
                            } else if (loadedModel?.stlGeo) {
                              updateTargetPaint({
                                support_paint_map: buildAllTrianglesSupportMap(loadedModel.stlGeo, 2),
                              });
                            }
                          }}
                          className="rounded-lg border border-rose-500/40 bg-rose-500/15 py-1 text-[10px] font-semibold text-rose-200 hover:bg-rose-500/25"
                        >
                          {t.supportPainting.blockAllObject}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            updateTargetPaint({ support_paint_map: {} });
                            onChangeSupportBlockers?.([]);
                          }}
                          className="rounded-lg border border-slate-700 bg-slate-900 py-1 text-[10px] font-semibold text-slate-300 hover:border-slate-500"
                        >
                          {t.supportPainting.clearObjectPaint}
                        </button>
                      </div>

                      <p className="text-[9px] text-slate-400">{t.supportPainting.mouseHint}</p>
                    </>
                  )}
                </>
              );
            })()}

            {activeCadTool === 'measure' && (
              <>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">Medir (Regla 3D)</span>
                  <button
                    type="button"
                    onClick={() => setMeasurePoints([])}
                    className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300"
                  >
                    Limpiar
                  </button>
                </div>
                <p className="text-[10px] text-slate-400">
                  Haz clic en 2 puntos de la superficie del modelo ({measurePoints.length}/2).
                </p>
                <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-2 py-1">
                  <span className="text-[10px] text-slate-400">Diámetro punto:</span>
                  <div className="flex items-center gap-1">
                    {[0.4, 0.8, 1.5, 3.0].map((d) => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => setMeasurePointDiameterMm(d)}
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] transition ${
                          measurePointDiameterMm === d
                            ? 'bg-cyan-500/25 text-cyan-200 border border-cyan-400/50'
                            : 'bg-slate-900 text-slate-400 hover:text-slate-200 border border-slate-800'
                        }`}
                      >
                        {d}
                      </button>
                    ))}
                  </div>
                </div>
                {measureMetrics && (
                  <div className="space-y-1 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2 font-mono text-[11px] text-amber-100">
                    <div className="flex justify-between font-bold text-amber-300">
                      <span>Distancia:</span>
                      <span>{measureMetrics.dist} mm</span>
                    </div>
                    <div className="flex justify-between text-[10px] text-slate-300">
                      <span>ΔX {measureMetrics.dx}</span>
                      <span>ΔY {measureMetrics.dy}</span>
                      <span>ΔZ {measureMetrics.dz}</span>
                    </div>
                    <div className="flex justify-between text-[10px] text-cyan-300">
                      <span>Ángulo plano XY:</span>
                      <span>{measureMetrics.angle}°</span>
                    </div>
                  </div>
                )}
              </>
            )}

            {/* Acceso rápido por pieza: Soportes y Balsa/Brim en Herramienta CAD */}
            {(selectedSceneObjs.length === 1 || (sceneObjects.length === 0 && Boolean(activeInstance))) && (() => {
              const targetSceneObj = selectedSceneObjs.length === 1 ? selectedSceneObjs[0] : null;
              const currentOv: ObjectPrintOverrides =
                (targetSceneObj ? targetSceneObj.overrides : activeInstance?.overrides) ?? {};
              const supportModeVal =
                currentOv.enable_support === false
                  ? 'none'
                  : currentOv.support_type === 'tree(auto)'
                    ? 'tree'
                    : currentOv.support_type === 'normal(auto)'
                      ? 'normal'
                      : currentOv.enable_support === true
                        ? 'tree'
                        : 'inherit';
              const adhesionModeVal = currentOv.brim_type ?? 'inherit';
              const applyCadOverrides = (patch: Partial<ObjectPrintOverrides>) => {
                const merged: ObjectPrintOverrides = { ...currentOv, ...patch };
                if (targetSceneObj && onChangeSceneObjects) {
                  onChangeSceneObjects(
                    sceneObjects.map((o) =>
                      o.object_id === targetSceneObj.object_id ? { ...o, overrides: merged } : o,
                    ),
                  );
                } else if (activeInstance) {
                  updateActiveInstance({ overrides: merged });
                }
              };
              return (
                <div className="space-y-1.5 border-t border-slate-800/90 pt-2">
                  <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
                    <span className="truncate">
                      {targetSceneObj ? targetSceneObj.name : `Pieza #${safeIdx + 1}`}
                    </span>
                    <span className="text-[9px] text-slate-400">Por Pieza</span>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <label className="space-y-0.5">
                      <span className="block text-[10px] text-slate-400">
                        Soportes de esta pieza
                      </span>
                      <select
                        value={supportModeVal}
                        onChange={(e) => {
                          const v = e.target.value;
                          if (v === 'inherit') {
                            applyCadOverrides({
                              enable_support: 'inherit',
                              support_type: 'inherit',
                              support_style: 'inherit',
                            });
                          } else if (v === 'none') {
                            applyCadOverrides({
                              enable_support: false,
                              support_type: 'inherit',
                              support_style: 'inherit',
                            });
                          } else if (v === 'tree') {
                            const curStyle = currentOv.support_style ?? 'inherit';
                            const resetStyle =
                              curStyle === 'grid' || curStyle === 'snug' ? 'inherit' : curStyle;
                            applyCadOverrides({
                              enable_support: true,
                              support_type: 'tree(auto)',
                              support_style: resetStyle,
                            });
                          } else if (v === 'normal') {
                            const curStyle = currentOv.support_style ?? 'inherit';
                            const resetStyle =
                              curStyle === 'tree_slim' ||
                                curStyle === 'tree_strong' ||
                                curStyle === 'tree_hybrid' ||
                                curStyle === 'organic'
                                ? 'inherit'
                                : curStyle;
                            applyCadOverrides({
                              enable_support: true,
                              support_type: 'normal(auto)',
                              support_style: resetStyle,
                            });
                          }
                        }}
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100 focus:border-cyan-500 focus:outline-none"
                      >
                        <option value="inherit">Global</option>
                        <option value="tree">Árbol</option>
                        <option value="normal">Normal</option>
                        <option value="none">No</option>
                      </select>
                    </label>
                    {supportModeVal !== 'none' && (
                      <label className="space-y-0.5">
                        <span className="block text-[10px] text-slate-400">
                          {t.step2.supportStyleLabel}
                        </span>
                        <select
                          value={currentOv.support_style ?? 'inherit'}
                          onChange={(e) => {
                            applyCadOverrides({
                              support_style: e.target.value as NonNullable<
                                ObjectPrintOverrides['support_style']
                              >,
                            });
                          }}
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100 focus:border-cyan-500 focus:outline-none"
                        >
                          <option value="inherit">Global</option>
                          <option value="default">{t.step2.styleDefault}</option>
                          {supportModeVal === 'normal' ? (
                            <>
                              <option value="grid">{t.step2.styleGrid}</option>
                              <option value="snug">{t.step2.styleSnug}</option>
                            </>
                          ) : (
                            <>
                              <option value="tree_slim">{t.step2.styleTreeSlim}</option>
                              <option value="tree_strong">{t.step2.styleTreeStrong}</option>
                              <option value="tree_hybrid">{t.step2.styleTreeHybrid}</option>
                              <option value="organic">{t.step2.styleOrganic}</option>
                            </>
                          )}
                        </select>
                      </label>
                    )}
                    <label className="space-y-0.5">
                      <span className="block text-[10px] text-slate-400">
                        Balsa/Brim de esta pieza
                      </span>
                      <select
                        value={adhesionModeVal}
                        onChange={(e) => {
                          const v = e.target.value as NonNullable<ObjectPrintOverrides['brim_type']>;
                          applyCadOverrides({
                            brim_type: v,
                            brim_width: v === 'outer_only' || v === 'brim_and_skirt' ? 5 : 0,
                            raft_layers: v === 'raft' ? 2 : 0,
                          });
                        }}
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100 focus:border-cyan-500 focus:outline-none"
                      >
                        <option value="inherit">Global</option>
                        <option value="no_brim">Sin Balsa</option>
                        <option value="outer_only">Brim (5 mm)</option>
                        <option value="raft">Balsa (Raft 2)</option>
                      </select>
                    </label>
                    {targetSceneObj && onChangeSceneObjects && (
                      targetSceneObj.has_paint_colors || (targetSceneObj.paint_palette?.length ?? 0) > 0 ? (
                        <div className="col-span-2 space-y-1 rounded-lg border border-purple-500/30 bg-purple-950/20 p-1.5">
                          <span className="block text-[10px] font-semibold text-purple-200">
                            Colores de esta pieza (T0–T3)
                          </span>
                          <div className="grid grid-cols-2 gap-1">
                            {(targetSceneObj.paint_palette && targetSceneObj.paint_palette.length > 0
                              ? targetSceneObj.paint_palette.slice(0, 4)
                              : ['#F68D11', '#191919', '#DBDADA', '#EC120B']
                            ).map((zoneHex, zIdx) => {
                              const assignedSlot =
                                targetSceneObj.color_zone_map?.[zIdx] ??
                                partExtruderMap?.[`zone_${zIdx}`] ??
                                zIdx;
                              return (
                                <label
                                  key={zIdx}
                                  className="flex items-center gap-1 rounded border border-slate-700/80 bg-slate-950/80 px-1 py-0.5"
                                >
                                  <span
                                    className="h-2.5 w-2.5 shrink-0 rounded-full border border-white/25"
                                    style={{ backgroundColor: zoneHex || '#94a3b8' }}
                                    title={`Color original zona ${zIdx + 1}: ${zoneHex}`}
                                  />
                                  <select
                                    value={assignedSlot}
                                    onChange={(e) => {
                                      const nextSlot = Number(e.target.value);
                                      const nextMap: Record<number, number> = {
                                        ...(targetSceneObj.color_zone_map ?? {}),
                                        [zIdx]: nextSlot,
                                      };
                                      onChangeSceneObjects(
                                        sceneObjects.map((o) =>
                                          o.object_id === targetSceneObj.object_id
                                            ? { ...o, color_zone_map: nextMap }
                                            : o,
                                        ),
                                      );
                                    }}
                                    className="w-full bg-transparent text-[10px] text-slate-100 focus:outline-none"
                                  >
                                    {[0, 1, 2, 3].map((slot) => (
                                      <option key={slot} value={slot} className="bg-slate-950 text-slate-100">
                                        {`T${slot} · ${extruderColors?.[slot] || `Slot ${slot + 1}`}`}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                              );
                            })}
                          </div>
                        </div>
                      ) : (
                        <label className="space-y-0.5">
                          <span className="block text-[10px] text-slate-400">
                            Cabezal de esta pieza
                          </span>
                          <select
                            value={targetSceneObj.extruder || 1}
                            onChange={(e) => {
                              const nextExt = Number(e.target.value);
                              onChangeSceneObjects(
                                sceneObjects.map((o) =>
                                  o.object_id === targetSceneObj.object_id
                                    ? {
                                        ...o,
                                        extruder: nextExt,
                                        color_hex: extruderColors?.[nextExt - 1] ?? o.color_hex,
                                      }
                                    : o,
                                ),
                              );
                            }}
                            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100 focus:border-cyan-500 focus:outline-none"
                          >
                            {[1, 2, 3, 4].map((extNum) => (
                              <option key={extNum} value={extNum}>
                                {`T${extNum - 1} · ${extruderColors?.[extNum - 1] || `Slot ${extNum}`}`}
                              </option>
                            ))}
                          </select>
                        </label>
                      )
                    )}
                    {plates.length > 1 && onMoveObjectToPlate && (
                      <label className="space-y-0.5 col-span-2">
                        <span className="block text-[10px] text-slate-400">
                          {t.step2.moveToPlate}
                        </span>
                        <select
                          value={
                            (targetSceneObj
                              ? targetSceneObj.plate_id
                              : activeInstance?.plate_id) || 'plate_1'
                          }
                          onChange={(e) => {
                            const tid = targetSceneObj
                              ? targetSceneObj.object_id
                              : activeInstance?.instance_id;
                            if (tid) onMoveObjectToPlate(tid, e.target.value);
                          }}
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-1.5 py-1 text-[11px] text-slate-100 focus:border-cyan-500 focus:outline-none"
                        >
                          {plates.map((pl) => (
                            <option key={pl.id} value={pl.id}>
                              {String(pl.index).padStart(2, '0')} · {pl.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                </div>
              );
            })()}
          </div>
        )}
      </div>

      {/* Barra inferior compacta cuando está en Vista STL */}
      {stlFile && viewMode === 'stl' && (
        <div className="pointer-events-auto absolute inset-x-4 bottom-4 z-10 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-800/95 bg-slate-900/90 px-3 py-2 backdrop-blur">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-mono text-[11px] text-slate-300">
              {activeSizeMm[0]}×{activeSizeMm[1]}×{activeSizeMm[2]} mm
            </span>
            {autoOrientMessage && (
              <span className="rounded bg-cyan-500/15 px-2 py-0.5 text-[11px] text-cyan-200">
                {autoOrientMessage}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => adjustUniformScale(recommendedScalePercent)}
              className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${!fitsInVolume
                ? 'border-amber-400/70 bg-amber-500/20 text-amber-200'
                : 'border-cyan-500/40 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20'
                }`}
            >
              <Maximize2 className="h-3.5 w-3.5" />
              Auto-Ajustar a Cama
            </button>
            <button
              type="button"
              disabled={isAutoOrienting}
              onClick={onAutoOrient}
              className="flex items-center gap-1 rounded-lg border border-emerald-500/45 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
            >
              {isAutoOrienting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Compass className="h-3.5 w-3.5" />
              )}
              {t.step2.autoOrient}
            </button>
            {onAnalyzeSupportsAI && (
              <button
                type="button"
                disabled={isAnalyzingSupportsAI}
                onClick={onAnalyzeSupportsAI}
                className="flex items-center gap-1 rounded-lg border border-cyan-500/45 bg-cyan-500/15 px-2.5 py-1 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
              >
                {isAnalyzingSupportsAI ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Wand2 className="h-3.5 w-3.5" />
                )}
                {isAnalyzingSupportsAI ? t.step2.analyzingSupportsAI : t.step2.supportsAI}
              </button>
            )}
            <button
              type="button"
              onClick={() =>
                onChangeTransform({
                  scalePercent: 100,
                  rotX: 0,
                  rotY: 0,
                  rotZ: 0,
                  offsetX: 0,
                  offsetY: 0,
                  offsetZ: 0,
                  dropToBed: true,
                  uniformScale: true,
                  instances: undefined,
                })
              }
              className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-300 hover:border-slate-500"
            >
              <RotateCcw className="h-3 w-3" />
              Reset
            </button>
          </div>
        </div>
      )}

      {/* Panel Flotante "Resultado del Corte" en Vista Capas G-code */}
      {viewMode === 'gcode' && parsedGcode && totalLayers > 0 && (
        <>
          <div className="pointer-events-auto absolute left-4 top-16 z-20 w-80 space-y-2.5 rounded-2xl border border-slate-800/95 bg-slate-900/92 p-3 text-xs shadow-2xl backdrop-blur">
            <div className="flex items-center justify-between border-b border-slate-800 pb-2">
              <span className="font-semibold text-slate-100">Resultado del Corte</span>
              <button
                type="button"
                onClick={() => setShowGhostMesh((v) => !v)}
                className={`rounded-md border px-2 py-0.5 text-[10px] font-medium transition ${showGhostMesh
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                  : 'border-slate-700 bg-slate-950 text-slate-400'
                  }`}
              >
                Silueta {showGhostMesh ? 'ON' : 'OFF'}
              </button>
            </div>

            {(() => {
              const realTimeSec =
                slicedEstimatedTimeSec && slicedEstimatedTimeSec > 0
                  ? slicedEstimatedTimeSec
                  : parsedGcode.stats.headerEstimatedTimeSec;
              const hasRealTime = typeof realTimeSec === 'number' && realTimeSec > 0;
              return (
                <div className={`grid ${hasRealTime ? 'grid-cols-3' : 'grid-cols-2'} gap-1.5 text-center text-[11px]`}>
                  {hasRealTime && (
                    <div className="rounded-lg bg-slate-950/80 px-1.5 py-1">
                      <span className="block text-[9px] uppercase text-slate-500">Tiempo</span>
                      <span className="font-mono font-bold text-slate-100">
                        {formatDurationCompact(realTimeSec)}
                      </span>
                    </div>
                  )}
                  <div className="rounded-lg bg-slate-950/80 px-1.5 py-1">
                    <span className="block text-[9px] uppercase text-slate-500">Metros</span>
                    <span className="font-mono font-bold text-cyan-300">
                      {parsedGcode.stats.totalMeters.toFixed(2)} m
                    </span>
                  </div>
                  <div className="rounded-lg bg-slate-950/80 px-1.5 py-1">
                    <span className="block text-[9px] uppercase text-slate-500">Gramos</span>
                    <span className="font-mono font-bold text-orange-300">
                      {parsedGcode.stats.totalGrams.toFixed(1)} g
                    </span>
                  </div>
                </div>
              );
            })()}

            <div>
              <label className="mb-1 block text-[10px] font-medium uppercase tracking-wide text-slate-400">
                Esquema de colores
              </label>
              <select
                value={colorScheme}
                onChange={(e) => setColorScheme(e.target.value as GcodeColorScheme)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-medium text-slate-100 focus:border-cyan-400 focus:outline-none"
              >
                <option value="type">Tipo de línea</option>
                <option value="tool">Filamento (T0–T3)</option>
                <option value="speed">Velocidad (mm/s)</option>
                <option value="flow">Flujo volumétrico (mm³/s)</option>
                <option value="temp">Temperatura (°C)</option>
              </select>
            </div>

            {colorScheme === 'type' && (
              <div className="max-h-56 overflow-y-auto pr-0.5">
                <table className="w-full text-left text-[10px]">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-500">
                      <th className="py-1 font-medium">Tipo</th>
                      <th className="py-1 text-right font-medium">Tiempo</th>
                      <th className="py-1 text-right font-medium">%</th>
                      <th className="py-1 text-right font-medium">m / g</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {parsedGcode.stats.roleStats.map((row) => {
                      const checked = visibleRoles[row.id] !== false;
                      return (
                        <tr key={row.id} className="hover:bg-slate-800/40">
                          <td className="py-1 pr-1">
                            <label className="flex cursor-pointer items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) =>
                                  setVisibleRoles((prev) => ({
                                    ...prev,
                                    [row.id]: e.target.checked,
                                  }))
                                }
                                className="accent-cyan-500"
                              />
                              <span
                                className="h-2.5 w-2.5 shrink-0 rounded-sm border border-white/20"
                                style={{ backgroundColor: row.color }}
                              />
                              <span className="truncate text-slate-200">{row.label}</span>
                            </label>
                          </td>
                          <td className="py-1 text-right font-mono text-slate-300">
                            {formatDurationCompact(row.timeSec)}
                          </td>
                          <td className="py-1 text-right font-mono text-slate-400">
                            {row.percentTime.toFixed(1)}%
                          </td>
                          <td className="py-1 text-right font-mono text-slate-300">
                            {row.meters.toFixed(1)}m/{row.grams.toFixed(1)}g
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {colorScheme === 'tool' && (
              <div className="grid grid-cols-2 gap-1.5 pt-0.5">
                {parsedGcode.extruderColors.map((col, idx) => (
                  <div
                    key={idx}
                    className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 text-[11px]"
                  >
                    <span
                      className="h-3 w-3 rounded-sm border border-white/25"
                      style={{ backgroundColor: col }}
                    />
                    <span className="font-mono font-semibold text-slate-200">
                      Slot {idx + 1} (T{idx})
                    </span>
                    <span className="ml-auto font-mono text-[10px] text-slate-500">
                      {col.toUpperCase()}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {(colorScheme === 'speed' || colorScheme === 'flow' || colorScheme === 'temp') && (
              <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950 p-2">
                <div
                  className="h-2.5 w-full rounded-full"
                  style={{
                    background:
                      'linear-gradient(90deg, #2563EB 0%, #06B6D4 20%, #22C55E 40%, #FACC15 65%, #F97316 82%, #DC2626 100%)',
                  }}
                />
                <div className="flex justify-between font-mono text-[10px] text-slate-300">
                  {colorScheme === 'speed' && (
                    <>
                      <span>{parsedGcode.stats.minSpeed} mm/s</span>
                      <span>
                        {((parsedGcode.stats.minSpeed + parsedGcode.stats.maxSpeed) * 0.5).toFixed(0)} mm/s
                      </span>
                      <span>{parsedGcode.stats.maxSpeed} mm/s</span>
                    </>
                  )}
                  {colorScheme === 'flow' && (
                    <>
                      <span>{parsedGcode.stats.minFlow} mm³/s</span>
                      <span>
                        {((parsedGcode.stats.minFlow + parsedGcode.stats.maxFlow) * 0.5).toFixed(1)} mm³/s
                      </span>
                      <span>{parsedGcode.stats.maxFlow} mm³/s</span>
                    </>
                  )}
                  {colorScheme === 'temp' && (
                    <>
                      <span>{parsedGcode.stats.minTemp} °C</span>
                      <span>
                        {((parsedGcode.stats.minTemp + parsedGcode.stats.maxTemp) * 0.5).toFixed(0)} °C
                      </span>
                      <span>{parsedGcode.stats.maxTemp} °C</span>
                    </>
                  )}
                </div>
              </div>
            )}

            {onOpenQuoteCalculator && (
              <button
                type="button"
                onClick={onOpenQuoteCalculator}
                className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-amber-400/50 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/25"
              >
                <Calculator className="h-3.5 w-3.5" />
                <span>Cotizar · Calculadora de Venta</span>
              </button>
            )}
          </div>

          {/* Slider vertical de capas en borde derecho */}
          <div className="absolute bottom-4 right-4 top-20 z-10 flex flex-col items-center justify-between gap-3 rounded-2xl border border-slate-800/90 bg-slate-900/85 px-3 py-3 backdrop-blur">
            <div className="text-center">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Capa
              </p>
              <p className="font-mono text-sm font-bold text-orange-400">
                {currentLayer}/{totalLayers}
              </p>
              {activeLayerData && (
                <p className="font-mono text-[10px] text-slate-400">
                  Z {activeLayerData.z.toFixed(2)}mm
                </p>
              )}
            </div>

            <div className="relative flex flex-1 items-center justify-center py-2">
              <input
                type="range"
                min={1}
                max={totalLayers}
                value={currentLayer}
                onChange={(e) => setCurrentLayer(Number(e.target.value))}
                aria-label="Selector de capa G-code"
                className="h-44 cursor-pointer accent-orange-500 [writing-mode:vertical-lr] [direction:rtl]"
              />
              {layerPauses.map((p) => {
                const clamped = Math.max(1, Math.min(totalLayers, p.layer));
                const bottomPct =
                  totalLayers > 1 ? ((clamped - 1) / (totalLayers - 1)) * 100 : 0;
                return (
                  <button
                    key={p.layer}
                    type="button"
                    onClick={() => setCurrentLayer(clamped)}
                    title={`Pausa Capa ${p.layer}${p.note ? ` · ${p.note}` : ''}`}
                    style={{ bottom: `calc(${bottomPct}% * 0.88 + 6%)` }}
                    className="absolute right-0.5 h-2.5 w-2.5 rounded-full border border-amber-200 bg-amber-400 shadow"
                  />
                );
              })}
            </div>

            {onAddLayerPause && (
              <div className="flex w-full flex-col items-center gap-1">
                {(() => {
                  const existingHere = layerPauses.find((p) => p.layer === currentLayer);
                  if (existingHere && onRemoveLayerPause) {
                    return (
                      <button
                        type="button"
                        onClick={() => onRemoveLayerPause(currentLayer)}
                        title="Quitar pausa en esta capa"
                        className="flex w-full items-center justify-center gap-1 rounded-lg border border-amber-400/60 bg-amber-500/20 px-2 py-1 text-[10px] font-semibold text-amber-200 hover:bg-amber-500/30"
                      >
                        <Pause className="h-3 w-3" />
                        Quitar Pausa
                      </button>
                    );
                  }
                  return (
                    <>
                      <button
                        type="button"
                        onClick={() => {
                          if (!showPauseInput) {
                            setShowPauseInput(true);
                          } else {
                            onAddLayerPause(
                              currentLayer,
                              activeLayerData?.z ?? 0,
                              pauseNoteDraft.trim(),
                            );
                            setPauseNoteDraft('');
                            setShowPauseInput(false);
                          }
                        }}
                        title="Agregar pausa en la capa actual"
                        className="flex w-full items-center justify-center gap-1 rounded-lg border border-amber-500/45 bg-amber-500/15 px-2 py-1 text-[10px] font-semibold text-amber-200 hover:bg-amber-500/25"
                      >
                        <Plus className="h-3 w-3" />
                        + Pausa aquí
                      </button>
                      {showPauseInput && (
                        <div className="flex w-28 flex-col gap-1 rounded-lg border border-slate-700 bg-slate-950 p-1.5">
                          <input
                            type="text"
                            value={pauseNoteDraft}
                            onChange={(e) => setPauseNoteDraft(e.target.value)}
                            placeholder="Ej. Insertar imán"
                            className="w-full rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-100 placeholder:text-slate-500"
                          />
                          <div className="flex gap-1">
                            <button
                              type="button"
                              onClick={() => {
                                onAddLayerPause(
                                  currentLayer,
                                  activeLayerData?.z ?? 0,
                                  pauseNoteDraft.trim(),
                                );
                                setPauseNoteDraft('');
                                setShowPauseInput(false);
                              }}
                              className="flex-1 rounded bg-amber-500/30 py-0.5 text-[9px] font-semibold text-amber-100 hover:bg-amber-500/45"
                            >
                              Guardar
                            </button>
                            <button
                              type="button"
                              onClick={() => setShowPauseInput(false)}
                              className="rounded bg-slate-800 px-1.5 py-0.5 text-[9px] text-slate-400"
                            >
                              ×
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            )}

            <button
              type="button"
              onClick={() => setShowTravel((prev) => !prev)}
              title="Mostrar/ocultar viajes en vacío"
              className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition ${showTravel
                ? 'border-slate-600 bg-slate-800 text-slate-100'
                : 'border-slate-800 bg-slate-950/60 text-slate-400 hover:text-slate-200'
                }`}
            >
              {showTravel ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}
              Viajes
            </button>
          </div>
        </>
      )}

      {/* Escena 3D */}
      <Canvas
        shadows
        gl={{ preserveDrawingBuffer: true }}
        camera={{ position: [230, 210, 250], fov: 42, near: 0.5, far: 5000 }}
        onPointerMissed={() => {
          if (!marqueeRect) onSelectObjects?.([]);
        }}
      >
        <MarqueeProjector projectorRef={projectorRef} />
        <color attach="background" args={['#070b14']} />
        <hemisphereLight
          args={['#f8fafc', '#334155', viewMode === 'gcode' ? 1.35 : 0.9]}
        />
        <ambientLight intensity={viewMode === 'gcode' ? 0.85 : 0.32} />
        <directionalLight
          position={[220, 320, 180]}
          intensity={viewMode === 'gcode' ? 1.45 : 1.1}
          castShadow
        />
        <directionalLight
          position={[-200, 180, -180]}
          intensity={viewMode === 'gcode' ? 0.95 : 0.65}
        />

        {(viewMode === 'stl' ? plates : [plates.find((p) => p.id === activePlateId) ?? plates[0]]).map((pl) => (
          <BuildPlate
            key={pl.id}
            printer={printer}
            centerOffset={viewMode === 'stl' ? pl.center_offset : [0, 0]}
            isActive={pl.id === activePlateId}
            onSelect={viewMode === 'stl' ? () => onSelectPlate?.(pl.id) : undefined}
          />
        ))}

        {/* Objetos independientes de .3MF / Dividir Objetos o Instancias STL normales */}
        {sceneObjects.length > 0 &&
          (viewMode === 'stl' || (viewMode === 'gcode' && showGhostMesh)) ? (
          <>
            {(viewMode === 'gcode'
              ? (() => {
                  const actPl = plates.find((p) => p.id === activePlateId) ?? plates[0];
                  const cx = actPl?.center_offset?.[0] ?? 0;
                  const cy = actPl?.center_offset?.[1] ?? 0;
                  return sceneObjects
                    .filter(
                      (o) =>
                        (o.plate_id || 'plate_1') === activePlateId &&
                        resolvePlateIdAtXY(o.offset_x, o.offset_y) === activePlateId,
                    )
                    .map((o) => ({
                      ...o,
                      offset_x: o.offset_x - cx,
                      offset_y: o.offset_y - cy,
                    }));
                })()
              : sceneObjects
            ).map((obj) => {
              const isSel = selectedSet.has(obj.object_id);
              const isDragged = Boolean(
                viewMode === 'stl' && directDrag && directDrag.targetIds.includes(obj.object_id),
              );
              const effectiveObj = isDragged
                ? {
                    ...obj,
                    offset_x: Math.round((obj.offset_x + directDrag!.deltaX) * 10) / 10,
                    offset_y: Math.round((obj.offset_y + directDrag!.deltaY) * 10) / 10,
                  }
                : obj;
              const isPaintTarget =
                viewMode === 'stl' &&
                (activeCadTool === 'support_blocker' || activeCadTool === 'color_paint') &&
                (sceneObjects.length === 1 || (selectedSceneObjs.length === 1 && isSel));
              return (
                <SceneObjectItemPreview
                  key={obj.object_id}
                  obj={effectiveObj}
                  isSelected={isSel}
                  fitsInVolume={fitsInVolume}
                  ghostMode={viewMode === 'gcode'}
                  extruderColors={extruderColors}
                  partExtruderMap={partExtruderMap}
                  activeCadTool={
                    viewMode === 'stl' && selectedSceneObjs.length === 1
                      ? activeCadTool
                      : null
                  }
                  colorPaintConfig={
                    viewMode === 'stl' && activeCadTool === 'color_paint'
                      ? {
                        active: true,
                        isTarget: isPaintTarget,
                        tool: colorBrushTool,
                        extruder: colorBrushExtruder,
                        radiusMm: colorBrushRadius,
                        smartFillAngle: colorSmartFillAngle,
                        heightBandMm: colorHeightBandMm,
                        extruderColors: extruderColors ?? ['#F68D11', '#191919', '#DBDADA', '#EC120B'],
                        onUpdateColorMap: (nextMap) => {
                          onChangeSceneObjects?.(
                            sceneObjects.map((o) =>
                              o.object_id === obj.object_id
                                ? { ...o, color_paint_map: nextMap }
                                : o,
                            ),
                          );
                        },
                        onHoverCursor: setHoveredBrushCursor,
                        onPaintingChange: setIsPaintingSupport,
                        onHoverMeshChange: setIsHoveringPaintMesh,
                        onReportTriCount: setColorPaintTriCount,
                      }
                      : undefined
                  }
                  onObjectContextMenu={(ev) => {
                    if (viewMode !== 'stl') return;
                    if (!selectedSet.has(obj.object_id)) {
                      onSelectObjects?.([obj.object_id]);
                    }
                    const rect = containerRef.current?.getBoundingClientRect();
                    if (!rect) return;
                    setBedContextMenu(null);
                    setObjectContextMenu({
                      x: Math.max(8, Math.min(rect.width - 230, ev.nativeEvent.clientX - rect.left)),
                      y: Math.max(8, Math.min(rect.height - 130, ev.nativeEvent.clientY - rect.top)),
                      objectId: obj.object_id,
                    });
                  }}
                  supportPaintConfig={
                    viewMode === 'stl' && activeCadTool === 'support_blocker'
                      ? {
                        active: true,
                        isTarget: isPaintTarget,
                        tool: supportBrushTool,
                        action: supportBrushAction,
                        radiusMm: blockerRadius,
                        smartFillAngle: supportSmartFillAngle,
                        overhangsOnly: supportOverhangsOnly,
                        highlightOverhangs: supportHighlightOverhangs,
                        overhangThresholdDeg: supportOverhangThresholdDeg,
                        planeOffsetMm: supportPlanarOffsetMm,
                        planarConnected: supportPlanarConnected,
                        onUpdatePaintMap: (nextMap) => {
                          onChangeSceneObjects?.(
                            sceneObjects.map((o) =>
                              o.object_id === obj.object_id
                                ? { ...o, support_paint_map: nextMap }
                                : o,
                            ),
                          );
                        },
                        onHoverCursor: setHoveredBrushCursor,
                        onPaintingChange: setIsPaintingSupport,
                        onHoverMeshChange: setIsHoveringPaintMesh,
                        onReportTriCount: setTargetPaintTriCount,
                      }
                      : undefined
                  }
                  onSelect={(ev) => {
                    if (justFinishedDirectDragRef.current) return;
                    if (ev.shiftKey || ev.metaKey || ev.ctrlKey) {
                      onSelectObjects?.(
                        isSel
                          ? selectedObjectIds.filter((id) => id !== obj.object_id)
                          : [...selectedObjectIds, obj.object_id],
                      );
                    } else {
                      onSelectObjects?.([obj.object_id]);
                    }
                  }}
                  onStartDirectDrag={(ev) => {
                    const targetIds =
                      selectedObjectIds.length > 0 && selectedSet.has(obj.object_id)
                        ? selectedObjectIds
                        : [obj.object_id];
                    setDirectDrag({
                      startWorldX: ev.point.x,
                      startWorldZ: ev.point.z,
                      planeY: ev.point.y,
                      deltaX: 0,
                      deltaY: 0,
                      targetIds,
                    });
                  }}
                  onCommitOffset={(patch) => {
                    if (!onChangeSceneObjects) return;
                    onChangeSceneObjects(
                      sceneObjects.map((o) => {
                        if (o.object_id !== obj.object_id) return o;
                        const nextX = patch.offset_x !== undefined ? patch.offset_x : o.offset_x;
                        const nextY = patch.offset_y !== undefined ? patch.offset_y : o.offset_y;
                        const nextPlateId =
                          patch.offset_x !== undefined || patch.offset_y !== undefined
                            ? resolvePlateIdAtXY(nextX, nextY)
                            : o.plate_id;
                        return {
                          ...o,
                          ...patch,
                          ...(nextPlateId !== undefined ? { plate_id: nextPlateId } : {}),
                        };
                      }),
                    );
                  }}
                  onDraggingChange={setIsDraggingGizmo}
                />
              );
            })}
            {viewMode === 'stl' &&
              selectedSceneObjs.length >= 2 &&
              activeCadTool === 'move' && (
                <GroupMoveGizmo
                  centroid={groupCentroid}
                  allowZ={!isAllDropToBed}
                  onCommitDelta={applyGroupMoveDelta}
                  onDraggingChange={setIsDraggingGizmo}
                />
              )}
          </>
        ) : (
          loadedModel &&
          (viewMode === 'stl' || (viewMode === 'gcode' && showGhostMesh)) &&
          (viewMode === 'gcode'
            ? (() => {
                const actPl = plates.find((p) => p.id === activePlateId) ?? plates[0];
                const cx = actPl?.center_offset?.[0] ?? 0;
                const cy = actPl?.center_offset?.[1] ?? 0;
                return instances
                  .filter(
                    (it) =>
                      (it.plate_id || 'plate_1') === activePlateId &&
                      resolvePlateIdAtXY(it.offset_x, it.offset_y) === activePlateId,
                  )
                  .map((it) => ({
                    ...it,
                    offset_x: it.offset_x - cx,
                    offset_y: it.offset_y - cy,
                  }));
              })()
            : instances
          ).map((inst, idx) => {
            const isDraggedInst = Boolean(
              viewMode === 'stl' && directDrag && directDrag.targetIds.includes(inst.instance_id),
            );
            const effectiveInst = isDraggedInst
              ? {
                  ...inst,
                  offset_x: Math.round((inst.offset_x + directDrag!.deltaX) * 10) / 10,
                  offset_y: Math.round((inst.offset_y + directDrag!.deltaY) * 10) / 10,
                }
              : inst;
            return (
            <SingleInstancePreview
              key={inst.instance_id}
              loaded={loadedModel}
              inst={effectiveInst}
              isSelected={idx === safeIdx}
              fitsInVolume={fitsInVolume}
              ghostMode={viewMode === 'gcode'}
              extruderColors={extruderColors}
              multimaterialParts={multimaterialParts}
              partExtruderMap={partExtruderMap}
              activeCadTool={viewMode === 'stl' ? activeCadTool : null}
              isDraggingGizmo={isDraggingGizmo}
              colorPaintConfig={
                viewMode === 'stl' && activeCadTool === 'color_paint'
                  ? {
                    active: true,
                    isTarget: idx === safeIdx,
                    tool: colorBrushTool,
                    extruder: colorBrushExtruder,
                    radiusMm: colorBrushRadius,
                    smartFillAngle: colorSmartFillAngle,
                    heightBandMm: colorHeightBandMm,
                    extruderColors: extruderColors ?? ['#F68D11', '#191919', '#DBDADA', '#EC120B'],
                    onUpdateColorMap: (nextMap) => {
                      const nextInstances = instances.map((it, i) =>
                        i === idx ? { ...it, color_paint_map: nextMap } : it,
                      );
                      onChangeTransform({ ...transform, instances: nextInstances });
                    },
                    onHoverCursor: setHoveredBrushCursor,
                    onPaintingChange: setIsPaintingSupport,
                    onHoverMeshChange: setIsHoveringPaintMesh,
                    onReportTriCount: setColorPaintTriCount,
                  }
                  : undefined
              }
              supportPaintConfig={
                viewMode === 'stl' && activeCadTool === 'support_blocker'
                  ? {
                    active: true,
                    isTarget: idx === safeIdx,
                    tool: supportBrushTool,
                    action: supportBrushAction,
                    radiusMm: blockerRadius,
                    smartFillAngle: supportSmartFillAngle,
                    overhangsOnly: supportOverhangsOnly,
                    highlightOverhangs: supportHighlightOverhangs,
                    overhangThresholdDeg: supportOverhangThresholdDeg,
                    planeOffsetMm: supportPlanarOffsetMm,
                    planarConnected: supportPlanarConnected,
                    onUpdatePaintMap: (nextMap) => {
                      const nextInstances = instances.map((it, i) =>
                        i === idx ? { ...it, support_paint_map: nextMap } : it,
                      );
                      onChangeTransform({ ...transform, instances: nextInstances });
                    },
                    onHoverCursor: setHoveredBrushCursor,
                    onPaintingChange: setIsPaintingSupport,
                    onHoverMeshChange: setIsHoveringPaintMesh,
                    onReportTriCount: setTargetPaintTriCount,
                  }
                  : undefined
              }
              onSelectInstance={() => {
                if (justFinishedDirectDragRef.current) return;
                setActiveInstanceIdx(idx);
              }}
              onStartDirectDrag={(ev) => {
                setDirectDrag({
                  startWorldX: ev.point.x,
                  startWorldZ: ev.point.z,
                  planeY: ev.point.y,
                  deltaX: 0,
                  deltaY: 0,
                  targetIds: [inst.instance_id],
                });
              }}
              onSurfaceClick={(pt) => {
                if (activeCadTool === 'support_blocker' && onChangeSupportBlockers) {
                  const nx = Math.round(pt.x * 10) / 10;
                  const ny = Math.round(-pt.z * 10) / 10;
                  const nz = Math.max(0, Math.round(pt.y * 10) / 10);
                  const tooClose = supportBlockers.some(
                    (b) => Math.hypot(b.x - nx, b.y - ny, b.z - nz) < blockerRadius * 0.45,
                  );
                  if (tooClose) return;
                  onChangeSupportBlockers([
                    ...supportBlockers,
                    {
                      id: Math.random().toString(36).slice(2, 9),
                      x: nx,
                      y: ny,
                      z: nz,
                      radius: blockerRadius,
                    },
                  ]);
                } else {
                  handleMeasureClick(pt);
                }
              }}
              onCommitOffset={(patch) => updateActiveInstance(patch)}
              onDraggingChange={setIsDraggingGizmo}
            />
            );
          })
        )}

        {/* Aro 3D del pincel de pintura de soportes o color proyectado sobre la superficie */}
        {viewMode === 'stl' &&
          stlFile &&
          (activeCadTool === 'support_blocker' || activeCadTool === 'color_paint') &&
          hoveredBrushCursor && (() => {
            const n = new THREE.Vector3(...hoveredBrushCursor.normal).normalize();
            const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
            const p = new THREE.Vector3(...hoveredBrushCursor.pos).addScaledVector(n, 0.15);
            const isColorMode = activeCadTool === 'color_paint';
            const ringR = isColorMode
              ? (colorBrushTool === 'sphere' ? colorBrushRadius : 2.5)
              : (supportBrushTool === 'sphere' ? blockerRadius : 2.5);
            const ringColor = isColorMode
              ? (colorBrushExtruder === 0
                ? '#f43f5e'
                : (extruderColors?.[colorBrushExtruder - 1] || '#38bdf8'))
              : (supportBrushAction === 1
                ? '#10b981'
                : supportBrushAction === 2
                  ? '#ef4444'
                  : '#38bdf8');
            return (
              <mesh position={[p.x, p.y, p.z]} quaternion={q} raycast={() => null}>
                <ringGeometry args={[Math.max(0.5, ringR * 0.85), ringR, 40]} />
                <meshBasicMaterial
                  color={ringColor}
                  side={THREE.DoubleSide}
                  transparent
                  opacity={0.9}
                  depthTest={false}
                />
              </mesh>
            );
          })()}

        {/* Plano de corte 3D cuando está activa la herramienta Cortar */}
        {viewMode === 'stl' && stlFile && activeCadTool === 'cut' && (
          <CutPlaneOverlay
            cutZMm={cutZMm}
            tiltXDeg={cutTiltX}
            tiltYDeg={cutTiltY}
            bedSpan={bedSpan}
          />
        )}

        {/* Volúmenes bloqueadores de soportes (No Soportes) */}
        {viewMode === 'stl' &&
          stlFile &&
          supportBlockers.map((b) => (
            <group
              key={b.id}
              position={[b.x, b.z, -b.y]}
              onClick={(ev) => {
                if (activeCadTool !== 'support_blocker') return;
                ev.stopPropagation();
                onChangeSupportBlockers?.(supportBlockers.filter((x) => x.id !== b.id));
              }}
            >
              <mesh>
                <sphereGeometry args={[b.radius, 20, 16]} />
                <meshBasicMaterial color="#ef4444" transparent opacity={0.34} depthWrite={false} />
              </mesh>
              <mesh>
                <sphereGeometry args={[b.radius, 12, 10]} />
                <meshBasicMaterial color="#fca5a5" wireframe transparent opacity={0.45} />
              </mesh>
            </group>
          ))}

        {/* Facetas iluminadas de Colocar en Cara */}
        {viewMode === 'stl' &&
          stlFile &&
          activeCadTool === 'lay_on_face' &&
          layCandidates.length > 0 && (
            <LayOnFaceMarkers
              candidates={layCandidates}
              offsetX={activeInstance.offset_x}
              offsetY={activeInstance.offset_y}
              offsetZ={activeInstance.drop_to_bed ? 0 : activeInstance.offset_z}
              onPickCandidate={(cand) =>
                updateActiveInstance({
                  rot_x: cand.rot_x,
                  rot_y: cand.rot_y,
                  rot_z: cand.rot_z,
                  drop_to_bed: true,
                  offset_z: 0,
                })
              }
            />
          )}

        {/* Marcadores y línea cotada de Medición 3D */}
        {viewMode === 'stl' && stlFile && activeCadTool === 'measure' && measurePoints.length > 0 && (
          <MeasureOverlay
            points={measurePoints}
            pointDiameterMm={measurePointDiameterMm}
          />
        )}

        {/* Previsualización 3D de Soportes IA antes de laminar */}
        {viewMode === 'stl' &&
          stlFile &&
          supportsPreviewVisible &&
          supportsAIData &&
          supportsAIData.pieces.length > 0 && (
            <SupportPreviewOverlay
              pieces={supportsAIData.pieces}
              previewMode={supportsPreviewMode}
              previewStyle={supportsPreviewStyle}
            />
          )}

        {/* Capas G-Code */}
        {viewMode === 'gcode' && parsedGcode && totalLayers > 0 && (
          <GcodePreview
            parsed={parsedGcode}
            maxVisibleLayer={currentLayer}
            stepIndex={layerStepIndex}
            stepFraction={layerSegFrac}
            showTravel={showTravel}
            colorScheme={colorScheme}
            visibleRoles={visibleRoles}
          />
        )}

        <BedPlaneDragController
          dragState={directDrag}
          onUpdateDelta={(dx, dy) => {
            setDirectDrag((prev) => (prev ? { ...prev, deltaX: dx, deltaY: dy } : null));
          }}
          onCommit={(dx, dy, targetIds) => {
            setDirectDrag(null);
            if (Math.abs(dx) > 0.05 || Math.abs(dy) > 0.05) {
              justFinishedDirectDragRef.current = true;
              window.setTimeout(() => {
                justFinishedDirectDragRef.current = false;
              }, 80);
              if (sceneObjects.length > 0 && onChangeSceneObjects) {
                const targetSetDrag = new Set(targetIds);
                onChangeSceneObjects(
                  sceneObjects.map((o) => {
                    if (!targetSetDrag.has(o.object_id)) return o;
                    const nextX = Math.round((o.offset_x + dx) * 10) / 10;
                    const nextY = Math.round((o.offset_y + dy) * 10) / 10;
                    return {
                      ...o,
                      offset_x: nextX,
                      offset_y: nextY,
                      plate_id: resolvePlateIdAtXY(nextX, nextY),
                    };
                  }),
                );
              } else if (instances.length > 0) {
                const targetSetDrag = new Set(targetIds);
                const updated = instances.map((it) => {
                  if (!targetSetDrag.has(it.instance_id)) return it;
                  const nextX = Math.round((it.offset_x + dx) * 10) / 10;
                  const nextY = Math.round((it.offset_y + dy) * 10) / 10;
                  return {
                    ...it,
                    offset_x: nextX,
                    offset_y: nextY,
                    plate_id: resolvePlateIdAtXY(nextX, nextY),
                  };
                });
                const act = updated[safeIdx] ?? updated[0];
                onChangeTransform({
                  ...transform,
                  offsetX: act.offset_x,
                  offsetY: act.offset_y,
                  instances: updated,
                });
              }
            }
          }}
        />

        <OrbitControls
          makeDefault
          enabled={!isDraggingGizmo && !directDrag && !marqueeRect && !isPaintingSupport && !((activeCadTool === 'support_blocker' || activeCadTool === 'color_paint') && isHoveringPaintMesh)}
          enableDamping
          dampingFactor={0.08}
          minDistance={25}
          maxDistance={1400}
        />
      </Canvas>

      {/* Simulador Horizontal Intra-Capa en Vista de Laminado */}
      {viewMode === 'gcode' && parsedGcode && totalLayers > 0 && (
        <div className="pointer-events-auto absolute inset-x-4 bottom-3 z-20 mx-auto flex max-w-2xl flex-wrap items-center gap-2.5 rounded-2xl border border-slate-700/80 bg-slate-900/92 px-3.5 py-2 text-xs shadow-2xl backdrop-blur">
          <button
            type="button"
            onClick={handleTogglePlaySimulation}
            title={isSimulatingLayer ? t.simulator.pause : t.simulator.play}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-cyan-500 text-slate-950 shadow-sm transition hover:bg-cyan-400"
          >
            {isSimulatingLayer ? (
              <Pause className="h-3.5 w-3.5 fill-current" />
            ) : (
              <Play className="h-3.5 w-3.5 translate-x-0.5 fill-current" />
            )}
          </button>

          <button
            type="button"
            onClick={handleStepForwardSimulation}
            title={t.simulator.nextStep}
            className="flex h-7 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 text-[10px] font-semibold text-slate-200 transition hover:border-cyan-500/60 hover:text-cyan-200"
          >
            <StepForward className="h-3 w-3" />
            <span className="hidden sm:inline">{t.simulator.stepLabel}</span>
          </button>

          <div className="flex min-w-[140px] flex-1 items-center gap-2">
            <input
              type="range"
              min={0}
              max={Math.max(1, activeLayerSegCount)}
              value={Math.min(layerStepIndex, activeLayerSegCount)}
              onChange={(e) => {
                setIsSimulatingLayer(false);
                setLayerSegFrac(0);
                setLayerStepIndex(Number(e.target.value));
              }}
              aria-label={t.simulator.simulateLayer}
              className="h-1.5 flex-1 cursor-pointer accent-cyan-400"
            />
            <span className="shrink-0 text-right font-mono text-[10px] text-slate-300">
              {Math.min(layerStepIndex, activeLayerSegCount)}/{activeLayerSegCount}
              <span className="ml-1.5 text-cyan-300">{activeSegSpeedMmS} mm/s</span>
            </span>
          </div>

          <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-0.5">
            {([1, 5, 15, 50] as const).map((spd) => (
              <button
                key={spd}
                type="button"
                onClick={() => setSimSpeed(spd)}
                title={spd === 1 ? t.simulator.realTimeTooltip : `${t.simulator.speed}: ${spd}x`}
                className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] font-semibold transition ${simSpeed === spd
                  ? 'bg-cyan-500/25 text-cyan-200'
                  : 'text-slate-400 hover:text-slate-200'
                  }`}
              >
                {spd}x
              </button>
            ))}
          </div>

          <label className="flex cursor-pointer items-center gap-1.5 text-[10px] font-medium text-slate-300 select-none">
            <input
              type="checkbox"
              checked={autoAdvanceLayer}
              onChange={(e) => setAutoAdvanceLayer(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950 accent-cyan-400"
            />
            <span>{t.simulator.autoAdvance}</span>
          </label>
        </div>
      )}

      {/* Overlay de carga UX solo en la carga inicial de un archivo nuevo (nunca al re-escalar o rotar) */}
      {stlFile &&
        viewMode === 'stl' &&
        (isParsingModel || (isAnalyzing && !meshId)) && (
          <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center bg-slate-950/65 backdrop-blur-md transition-opacity duration-300">
            <div className="flex flex-col items-center gap-3 rounded-2xl border border-cyan-500/35 bg-slate-900/90 px-6 py-5 shadow-2xl shadow-cyan-500/15">
              <Loader2 className="h-8 w-8 animate-spin text-cyan-400" />
              <p className="font-mono text-xs font-semibold tracking-wider text-cyan-100">
                {stlFile.name.toLowerCase().endsWith('.3mf')
                  ? 'CARGANDO MODELO 3MF Y EXTRUSORES...'
                  : 'CARGANDO MALLA 3D...'}
              </p>
              <span className="max-w-xs truncate text-[11px] text-slate-400">
                {stlFile.name}
              </span>
            </div>
          </div>
        )}

      {stlFile && viewMode === 'stl' && isAutoOrienting && (
        <div className="pointer-events-auto absolute inset-0 z-30 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm">
          <div className="flex flex-col items-center gap-2.5 rounded-2xl border border-emerald-500/40 bg-slate-900/95 px-6 py-4 shadow-2xl">
            <Loader2 className="h-7 w-7 animate-spin text-emerald-400" />
            <p className="text-xs font-semibold text-emerald-100">
              {t.orientationsModal.calculatingTitle}
            </p>
            <span className="text-[11px] text-slate-400">
              {orientationsAttempt >= 2
                ? t.orientationsModal.retryingSubtitle
                : t.orientationsModal.calculatingSubtitle}
            </span>
            {onCancelOrientations && (
              <button
                type="button"
                onClick={onCancelOrientations}
                className="mt-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
              >
                {t.orientationsModal.cancel}
              </button>
            )}
          </div>
        </div>
      )}

      {stlFile && viewMode === 'stl' && !isAutoOrienting && orientationsError && (
        <div className="pointer-events-auto absolute inset-x-3 bottom-3 z-20 rounded-2xl border border-rose-500/45 bg-slate-900/95 p-3.5 text-xs shadow-2xl backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-0.5">
              <p className="font-semibold text-rose-200">{t.orientationsModal.errorTitle}</p>
              <p className="text-[11px] text-slate-300">
                {orientationsError || t.orientationsModal.timeoutError}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={onAutoOrient}
                className="rounded-lg border border-emerald-500/50 bg-emerald-500/20 px-3 py-1.5 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-500/30"
              >
                {t.orientationsModal.retry}
              </button>
              {onDismissOrientationsError && (
                <button
                  type="button"
                  onClick={onDismissOrientationsError}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
                >
                  {t.orientationsModal.close}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {stlFile &&
        viewMode === 'stl' &&
        !isAutoOrienting &&
        orientationsData &&
        orientationsData.options.length > 0 && (
          <div className="pointer-events-auto absolute inset-x-3 bottom-3 z-20 rounded-2xl border border-emerald-500/35 bg-slate-900/94 p-3 text-xs shadow-2xl backdrop-blur">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <div className="flex items-center gap-2">
                <Compass className="h-4 w-4 text-emerald-400" />
                <span className="font-semibold text-slate-100">
                  Orientaciones IA · Previsualización en Vivo
                </span>
                {orientationsData.is_multicolor && (
                  <span className="rounded-full border border-purple-500/40 bg-purple-500/15 px-2 py-0.5 text-[10px] font-semibold text-purple-200">
                    Multicolor ({orientationsData.multicolor_parts_count} partes)
                  </span>
                )}
                <span className="rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-slate-400">
                  {orientationsData.ai_provider}
                </span>
                {orientationsData.semantic_summary && (
                  <span className="rounded-full border border-cyan-500/35 bg-cyan-500/10 px-2 py-0.5 text-[10px] text-cyan-200">
                    {orientationsData.semantic_summary}
                  </span>
                )}
                {orientationsData.options.length > 4 && (
                  <span className="rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] font-mono text-slate-300">
                    {Math.min(orientCarouselIdx + 1, orientationsData.options.length)}–
                    {Math.min(orientCarouselIdx + 4, orientationsData.options.length)} / {orientationsData.options.length}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                {orientationsData.options.length > 4 && (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setOrientCarouselIdx((prev) => Math.max(0, prev - 1))}
                      disabled={orientCarouselIdx === 0}
                      title="Opciones anteriores"
                      className="rounded-lg border border-slate-700 bg-slate-950/90 p-1 text-slate-200 transition hover:border-emerald-400/60 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-35"
                    >
                      <ChevronLeft className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setOrientCarouselIdx((prev) =>
                          Math.min(Math.max(0, orientationsData.options.length - 4), prev + 1),
                        )
                      }
                      disabled={orientCarouselIdx >= orientationsData.options.length - 4}
                      title="Más opciones"
                      className="rounded-lg border border-slate-700 bg-slate-950/90 p-1 text-slate-200 transition hover:border-emerald-400/60 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-35"
                    >
                      <ChevronRight className="h-4 w-4" />
                    </button>
                  </div>
                )}
                <button
                  type="button"
                  onClick={onCloseOrientations}
                  className="flex items-center gap-1 rounded-lg border border-emerald-500/45 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25"
                >
                  Usar Orientación Seleccionada
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <div className="flex items-stretch gap-2">
              {orientationsData.options.length > 4 && (
                <button
                  type="button"
                  onClick={() => setOrientCarouselIdx((prev) => Math.max(0, prev - 1))}
                  disabled={orientCarouselIdx === 0}
                  aria-label="Desplazar orientaciones a la izquierda"
                  className="hidden sm:flex shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-slate-950/85 px-1.5 text-slate-300 transition hover:border-emerald-500/50 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
              )}
              <div className="grid flex-1 grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {orientationsData.options
                  .slice(orientCarouselIdx, orientCarouselIdx + 4)
                  .map((opt) => {
                  const isSelected = selectedOrientationId === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => onSelectOrientation?.(opt)}
                      className={`flex flex-col justify-between rounded-xl border p-2.5 text-left transition ${isSelected
                        ? 'border-emerald-400 bg-emerald-500/15 ring-1 ring-emerald-400/50'
                        : 'border-slate-800 bg-slate-950/80 hover:border-slate-600'
                        }`}
                    >
                      <div className="space-y-1">
                        <div className="flex items-start justify-between gap-1">
                          <span className="text-[11px] font-semibold leading-tight text-slate-100">
                            {opt.title}
                          </span>
                          <span
                            className={`shrink-0 rounded-md px-1.5 py-0.5 text-[9px] font-semibold ${opt.is_recommended
                              ? 'bg-amber-500/25 text-amber-200 border border-amber-400/40'
                              : 'bg-slate-800 text-slate-300'
                              }`}
                          >
                            {opt.is_recommended ? (
                              <span className="inline-flex items-center gap-0.5">
                                <Sparkles className="h-2.5 w-2.5" />
                                {opt.badge}
                              </span>
                            ) : (
                              opt.badge
                            )}
                          </span>
                        </div>
                        <p className="line-clamp-2 text-[10px] leading-snug text-slate-400">
                          {opt.explanation}
                        </p>
                        {opt.aesthetic_badge && (
                          <p
                            className={`rounded-md border px-1.5 py-0.5 text-[9px] font-medium ${
                              opt.aesthetic_status === 'protected'
                                ? 'border-emerald-500/40 bg-emerald-500/12 text-emerald-200'
                                : opt.aesthetic_status === 'exposed'
                                  ? 'border-rose-500/40 bg-rose-500/12 text-rose-200'
                                  : 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                            }`}
                          >
                            {opt.aesthetic_badge}
                          </p>
                        )}
                        {opt.stability_warning && (
                          <p className="rounded-md border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[9px] font-medium text-amber-200">
                            {opt.stability_warning}
                          </p>
                        )}
                      </div>

                      <div className="mt-2 space-y-1 border-t border-slate-800/80 pt-1.5 font-mono text-[10px]">
                        <div className="flex items-center justify-between text-slate-300">
                          <span>
                            X/Y/Z: {opt.rotation.rx}°/{opt.rotation.ry}°/{opt.rotation.rz}°
                          </span>
                        </div>
                        <div className="flex items-center justify-between text-slate-400">
                          <span>Z: {opt.z_height_mm} mm</span>
                          <span>
                            {opt.overhang_ratio_pct === 0
                              ? '0.0% · Sin Soportes'
                              : `Voladizos: ${opt.overhang_ratio_pct}%`}
                          </span>
                        </div>
                        <div
                          className={`text-[10px] font-semibold ${opt.estimated_time_delta_pct.startsWith('-')
                            ? 'text-emerald-300'
                            : opt.estimated_time_delta_pct.startsWith('+')
                              ? 'text-amber-300'
                              : 'text-slate-400'
                            }`}
                        >
                          {opt.estimated_time_delta_pct}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
              {orientationsData.options.length > 4 && (
                <button
                  type="button"
                  onClick={() =>
                    setOrientCarouselIdx((prev) =>
                      Math.min(Math.max(0, orientationsData.options.length - 4), prev + 1),
                    )
                  }
                  disabled={orientCarouselIdx >= orientationsData.options.length - 4}
                  aria-label="Desplazar orientaciones a la derecha"
                  className="hidden sm:flex shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-slate-950/85 px-1.5 text-slate-300 transition hover:border-emerald-500/50 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        )}

      {stlFile && viewMode === 'stl' && !isAnalyzingSupportsAI && supportsAIError && (
        <div className="pointer-events-auto absolute inset-x-3 bottom-3 z-20 rounded-2xl border border-rose-500/45 bg-slate-900/95 p-3.5 text-xs shadow-2xl backdrop-blur">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-0.5">
              <p className="font-semibold text-rose-200">{t.step2.supportsAI}</p>
              <p className="text-[11px] text-slate-300">{supportsAIError}</p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {onAnalyzeSupportsAI && (
                <button
                  type="button"
                  onClick={onAnalyzeSupportsAI}
                  className="rounded-lg border border-cyan-500/50 bg-cyan-500/20 px-3 py-1.5 text-[11px] font-semibold text-cyan-200 transition hover:bg-cyan-500/30"
                >
                  {t.orientationsModal.retry}
                </button>
              )}
              {onDismissSupportsAIError && (
                <button
                  type="button"
                  onClick={onDismissSupportsAIError}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
                >
                  {t.orientationsModal.close}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {stlFile &&
        viewMode === 'stl' &&
        !isAnalyzingSupportsAI &&
        supportsAIData && (
          <div className="pointer-events-auto absolute inset-x-3 bottom-3 z-20 rounded-2xl border border-cyan-500/40 bg-slate-900/95 p-3 text-xs shadow-2xl backdrop-blur">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <div className="flex flex-wrap items-center gap-2">
                <Wand2 className="h-4 w-4 text-cyan-400" />
                <span className="font-semibold text-slate-100">{t.step2.supportsAI}</span>
                <span className="rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[10px] text-slate-300">
                  {supportsAIData.source === 'AI'
                    ? t.step2.supportsSourceAI
                    : t.step2.supportsSourceHeuristic}
                </span>
                <span className="text-[11px] text-slate-300">{supportsAIData.summary}</span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {onToggleSupportsPreviewVisible && (
                  <button
                    type="button"
                    onClick={onToggleSupportsPreviewVisible}
                    className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${supportsPreviewVisible
                      ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200'
                      : 'border-slate-700 bg-slate-950 text-slate-400'
                      }`}
                  >
                    {supportsPreviewVisible ? (
                      <Eye className="h-3.5 w-3.5" />
                    ) : (
                      <EyeOff className="h-3.5 w-3.5" />
                    )}
                    {t.step2.supportsPreviewToggle}: {supportsPreviewVisible ? 'ON' : 'OFF'}
                  </button>
                )}
                {onChangeSupportsPreviewMode && (
                  <div className="flex items-center rounded-lg border border-slate-700 bg-slate-950 p-0.5">
                    <button
                      type="button"
                      onClick={() => onChangeSupportsPreviewMode('tree')}
                      className={`flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${supportsPreviewMode === 'tree'
                        ? 'bg-emerald-500/25 text-emerald-200'
                        : 'text-slate-400 hover:text-slate-200'
                        }`}
                    >
                      <TreePine className="h-3 w-3" />
                      {t.step2.supportsTree}
                    </button>
                    <button
                      type="button"
                      onClick={() => onChangeSupportsPreviewMode('normal')}
                      className={`flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${supportsPreviewMode === 'normal'
                        ? 'bg-sky-500/25 text-sky-200'
                        : 'text-slate-400 hover:text-slate-200'
                        }`}
                    >
                      <Columns3 className="h-3 w-3" />
                      {t.step2.supportsNormal}
                    </button>
                  </div>
                )}
                {onChangeSupportsPreviewStyle && (
                  <select
                    value={supportsPreviewStyle}
                    onChange={(e) => onChangeSupportsPreviewStyle(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] font-medium text-slate-100 focus:border-cyan-500 focus:outline-none"
                  >
                    {supportsPreviewMode === 'normal' ? (
                      <>
                        <option value="snug">{t.step2.styleSnug}</option>
                        <option value="grid">{t.step2.styleGrid}</option>
                      </>
                    ) : (
                      <>
                        <option value="organic">{t.step2.styleOrganic}</option>
                        <option value="tree_slim">{t.step2.styleTreeSlim}</option>
                        <option value="tree_strong">{t.step2.styleTreeStrong}</option>
                        <option value="tree_hybrid">{t.step2.styleTreeHybrid}</option>
                      </>
                    )}
                  </select>
                )}
                {onApplySupportsAI && (
                  <button
                    type="button"
                    onClick={() =>
                      onApplySupportsAI(supportsAIData, supportsPreviewMode, supportsPreviewStyle)
                    }
                    className="flex items-center gap-1 rounded-lg border border-emerald-500/50 bg-emerald-500/20 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-500/30"
                  >
                    <Check className="h-3.5 w-3.5" />
                    {t.step2.applyRecommendedSupports}
                  </button>
                )}
                {onCloseSupportsAI && (
                  <button
                    type="button"
                    onClick={onCloseSupportsAI}
                    className="rounded-lg border border-slate-700 bg-slate-950 p-1 text-slate-400 hover:text-white"
                    title={t.orientationsModal.close}
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            <div className="grid max-h-40 grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
              {supportsAIData.pieces.map((piece) => {
                const badgeLabel =
                  piece.recommended_type === 'tree(auto)'
                    ? t.step2.supportsTree
                    : piece.recommended_type === 'normal(auto)'
                      ? t.step2.supportsNormal
                      : piece.recommended_type === 'tree(hybrid)'
                        ? t.step2.supportsHybrid
                        : t.step2.supportsNone;
                const badgeTone =
                  piece.recommended_type === 'none'
                    ? 'border-slate-700 bg-slate-800/80 text-slate-300'
                    : piece.recommended_type.startsWith('tree')
                      ? 'border-emerald-500/45 bg-emerald-500/15 text-emerald-200'
                      : 'border-sky-500/45 bg-sky-500/15 text-sky-200';
                const zDist = piece.suggested_settings?.support_top_z_distance;
                const xyDist = piece.suggested_settings?.support_object_xy_distance;
                return (
                  <div
                    key={piece.object_id}
                    className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/85 p-2.5"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-semibold text-slate-100">
                          {piece.name}
                        </span>
                        <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold ${badgeTone}`}>
                          {badgeLabel}
                        </span>
                      </div>
                      <p className="text-[11px] leading-snug text-slate-300">{piece.reason}</p>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-1.5 font-mono text-[10px] text-slate-400">
                      <span>
                        {t.step2.supportsConfidence}: {Math.round((piece.confidence || 0) * 100)}%
                      </span>
                      <span>
                        {typeof zDist === 'number' ? `Z=${zDist.toFixed(2)}mm` : ''}
                        {typeof zDist === 'number' && typeof xyDist === 'number' ? ' · ' : ''}
                        {typeof xyDist === 'number' ? `XY=${xyDist.toFixed(2)}mm` : ''}
                        {piece.suggested_settings?.requires_brim ? ' · Brim' : ''}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

      {/* Placeholder de pantalla de inicio cuando aún no hay STL */}
      {!stlFile && (
        <div className="pointer-events-none absolute inset-x-0 bottom-5 flex justify-center px-4">
          <div className="pointer-events-auto flex flex-wrap items-center gap-3 rounded-2xl border border-cyan-500/25 bg-slate-900/90 px-4 py-2.5 text-xs text-slate-300 shadow-xl backdrop-blur">
            <img
              src="/nikk-mascot.jpg"
              alt="Nikk Slider Mascot"
              className="h-11 w-11 rounded-xl object-cover object-top ring-1 ring-cyan-500/40"
            />
            <div>
              <p className="font-semibold text-cyan-200">Nikk Slider 3D</p>
              <p className="text-[11px] text-slate-400">
                Arrastra un archivo <span className="font-mono text-cyan-300">.stl</span> o{' '}
                <span className="font-mono text-purple-300">.3mf</span> en el Paso 2 para previsualizarlo
              </p>
            </div>
            {onOpenProjects && (
              <button
                type="button"
                onClick={onOpenProjects}
                className="ml-1 flex items-center gap-1.5 rounded-xl border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-[11px] font-semibold text-cyan-200 transition hover:bg-cyan-500/25"
              >
                <FolderOpen className="h-3.5 w-3.5 text-cyan-300" />
                {t.startup.openProject}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
