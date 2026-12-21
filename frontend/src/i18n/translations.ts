export type Language = 'es' | 'en';

export const LANGUAGE_STORAGE_KEY = 'nikk_slicer_lang';

export function detectInitialLanguage(): Language {
  try {
    const saved = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    if (saved === 'es' || saved === 'en') return saved;
  } catch {
    // Ignore storage access errors
  }
  if (typeof navigator !== 'undefined' && navigator.language) {
    return navigator.language.toLowerCase().startsWith('es') ? 'es' : 'en';
  }
  return 'es';
}

export interface TranslationSchema {
  header: {
    wizard: string;
    liveMonitor: string;
    machines: string;
    quote: string;
    quoteTitle: string;
    journal: string;
    journalTitle: string;
    envMcp: string;
    envMcpTitle: string;
    settings: string;
    settingsTitle: string;
    languageTitle: string;
    newProjectTab: string;
    openInNewWindow: string;
    closeProject: string;
    closeProjectTitle: string;
  };
  startup: {
    title: string;
    subtitle: string;
    printerLabel: string;
    openProject: string;
    newProject: string;
    openLastProject: string;
  };
  projects: {
    galleryTitle: string;
    empty: string;
    open: string;
    delete: string;
    save: string;
    saveAs: string;
    newWindow: string;
    close: string;
  };
  step1: {
    title: string;
    addPrinter: string;
    volumetricLimit: string;
    highSpeedLimit: string;
  };
  step2: {
    title: string;
    dropzone: string;
    select: string;
    move: string;
    rotate: string;
    scale: string;
    place: string;
    cut: string;
    measure: string;
    dropZ0: string;
    splitObjects: string;
    autoArrange: string;
    autoOrient: string;
    autoOrientNoScale: string;
    supportsAI: string;
    analyzingSupportsAI: string;
    supportsPreviewToggle: string;
    supportsTree: string;
    supportsNormal: string;
    supportsHybrid: string;
    supportsNone: string;
    applyRecommendedSupports: string;
    supportsConfidence: string;
    supportsSourceAI: string;
    supportsSourceHeuristic: string;
    supportStyleLabel: string;
    styleDefault: string;
    styleTreeSlim: string;
    styleTreeStrong: string;
    styleTreeHybrid: string;
    styleOrganic: string;
    styleGrid: string;
    styleSnug: string;
    addPlate: string;
    slicePlate: string;
    plateLabel: string;
    arrangePlate: string;
    deletePlate: string;
    lockPlate: string;
    unlockPlate: string;
    moveToPlate: string;
    emptyPlateWarning: string;
    copyProfileToOtherPlates: string;
    copiedProfileNotice: string;
    noSupportsShort: string;
    noAdhesionShort: string;
    treeOrganicShort: string;
    supportsShort: string;
    raftShort: string;
    brimShort: string;
    selectAll: string;
    plateInstances: string;
  };
  step3: {
    title: string;
    dynamicProfiles: string;
    materials: string;
    multicolorMapping: string;
    qualityVsSpeed: string;
    lithophaneMode: string;
    scopeGlobal: string;
    scopePerPart: string;
    overrideInherit: string;
    overrideTree: string;
    overrideNormal: string;
    overrideNoSupport: string;
    overrideNoBrim: string;
    overrideBrim: string;
    overrideRaft: string;
    perPartSupportsHint: string;
    perPartAdhesionHint: string;
    partSupportsLabel: string;
    partAdhesionLabel: string;
    noPartsForOverride: string;
  };
  supportPainting: {
    title: string;
    editingObject: string;
    selectObjectFirst: string;
    toolSphere: string;
    toolSmartFill: string;
    brushActionEnforce: string;
    brushActionBlock: string;
    brushActionErase: string;
    brushSizeLabel: string;
    smartFillAngleLabel: string;
    overhangsOnlyLabel: string;
    overhangThresholdLabel: string;
    highlightOverhangsLabel: string;
    modeAutoBlockers: string;
    modeEnforcersOnly: string;
    blockAllObject: string;
    clearObjectPaint: string;
    mouseHint: string;
    paintedStats: string;
  };
  orientationsModal: {
    calculatingTitle: string;
    calculatingSubtitle: string;
    retryingSubtitle: string;
    cancel: string;
    errorTitle: string;
    timeoutError: string;
    retry: string;
    close: string;
  };
  exportMenu: {
    exportSelection: string;
    export3mf: string;
    exportStl: string;
    exportObj: string;
    exportFullPlate3mf: string;
    applyTransforms: string;
    centerOnZ0: string;
    keepBedPosition: string;
    exporting: string;
  };
  projectLoading: {
    title: string;
    step1: string;
    step2: string;
    step3: string;
    step4: string;
  };
  step4: {
    title: string;
    scheduledPauses: string;
    addPause: string;
    sliceReady: string;
    aiAnalysis: string;
    sliceFirstForAi: string;
    aiPriorityTitle: string;
    aiPriorityQuality: string;
    aiPriorityQualityDesc: string;
    aiPrioritySpeed: string;
    aiPrioritySpeedDesc: string;
    aiPriorityBalanced: string;
    aiPriorityBalancedDesc: string;
    aiPriorityCharacter: string;
    aiPriorityCharacterDesc: string;
    aiGenerateBtn: string;
    aiRegenerateBtn: string;
    aiResliceWithOption: string;
    aiRestoreOriginal: string;
    aiPreviewActiveBadge: string;
    saleCalculator: string;
    uploadOnly: string;
    uploadAndPrint: string;
  };
  simulator: {
    simulateLayer: string;
    play: string;
    pause: string;
    speed: string;
    realTimeTooltip: string;
    nextStep: string;
    autoAdvance: string;
    stepLabel: string;
  };
  profileInspector: {
    buttonLabel: string;
    disabledTooltip: string;
    savedBadge: string;
    currentGcodeHint: string;
    searchPlaceholder: string;
    applyAndReslice: string;
    reslicing: string;
    resetChanges: string;
    noMatches: string;
    tabs: {
      quality: string;
      strength: string;
      speed: string;
      support: string;
      multimaterial: string;
      others: string;
      filaments: string;
    };
    fields: Record<string, string>;
  };
  overlay: {
    loadingModel: string;
    slicing: string;
    uploadingLan: string;
    pleaseWait: string;
  };
  systemSetup: {
    title: string;
    subtitle: string;
    osDetected: string;
    rescan: string;
    scanning: string;
    installed: string;
    missing: string;
    downloadOfficial: string;
    browseManual: string;
    aiProvider: string;
    apiKey: string;
    saveAi: string;
    testConnection: string;
    mcpServer: string;
    copyMcpJson: string;
    copied: string;
    close: string;
  };
  specialSettings: {
    title: string;
    supportActiveFilament: string;
    fuzzySkinLabel: string;
    fuzzyNone: string;
    fuzzyExternal: string;
    fuzzyAll: string;
    fuzzyAllWalls: string;
    fuzzyThickness: string;
    fuzzyPointDistance: string;
    slicingMode: string;
    slicingRegular: string;
    slicingEvenOdd: string;
    slicingCloseHoles: string;
    printSequence: string;
    seqByLayer: string;
    seqByObject: string;
    printOrder: string;
    orderDefault: string;
    orderAsObjList: string;
    spiralVase: string;
  };
}

export const translations: Record<Language, TranslationSchema> = {
  es: {
    header: {
      wizard: 'Laminador (Wizard)',
      liveMonitor: 'Monitor en Vivo',
      machines: 'Máquinas',
      quote: 'Cotizar',
      quoteTitle: 'Calculadora comercial de cotización 3D',
      journal: 'Bitácora',
      journalTitle: 'Consultar bitácora de errores y fallos',
      envMcp: 'Entorno / MCP',
      envMcpTitle: 'Entorno del sistema, laminadores, IA (BYOK) y servidor MCP',
      settings: 'Configuración',
      settingsTitle: 'Configurar IPs, puertos USB/SD y API Keys de IA',
      languageTitle: 'Cambiar idioma (Español / English)',
      newProjectTab: 'Nuevo proyecto',
      openInNewWindow: 'Abrir nueva ventana de proyecto',
      closeProject: 'Cerrar proyecto',
      closeProjectTitle: 'Cerrar proyecto actual, limpiar todo y volver a la pantalla de inicio (Ctrl+W)',
    },
    startup: {
      title: '¿Continuar con el último proyecto?',
      subtitle: 'Se encontró tu sesión anterior guardada antes de cerrar:',
      printerLabel: 'Impresora:',
      openProject: 'Abrir proyecto',
      newProject: 'Proyecto nuevo',
      openLastProject: 'Abrir último proyecto',
    },
    projects: {
      galleryTitle: 'Proyectos guardados',
      empty: 'Aún no hay proyectos guardados.',
      open: 'Abrir',
      delete: 'Eliminar',
      save: 'Guardar proyecto',
      saveAs: 'Guardar como...',
      newWindow: 'Nueva ventana',
      close: 'Cerrar',
    },
    step1: {
      title: 'Paso 1 · Impresora',
      addPrinter: 'Agregar Impresora',
      volumetricLimit: 'Límite volumétrico',
      highSpeedLimit: 'Modo Alta Velocidad',
    },
    step2: {
      title: 'Paso 2 · Modelo 3D',
      dropzone: 'Arrastra un archivo .STL o .3MF aquí',
      select: 'Seleccionar / Clonar',
      move: 'Mover',
      rotate: 'Rotar',
      scale: 'Redimensionar',
      place: 'Colocar',
      cut: 'Cortar',
      measure: 'Medir',
      dropZ0: 'Z=0',
      splitObjects: 'Dividir Objetos',
      autoArrange: 'Ordenar',
      autoOrient: 'Auto-Orientar',
      autoOrientNoScale: 'Auto-Orientar sin Escalar',
      supportsAI: 'Soportes IA',
      analyzingSupportsAI: 'Analizando soportes...',
      supportsPreviewToggle: 'Vista Previa Soportes',
      supportsTree: 'Árbol',
      supportsNormal: 'Normal (Snug)',
      supportsHybrid: 'Árbol Híbrido',
      supportsNone: 'Sin Soportes',
      applyRecommendedSupports: 'Aplicar Soportes Recomendados',
      supportsConfidence: 'Confianza',
      supportsSourceAI: 'IA',
      supportsSourceHeuristic: 'Heurística Local',
      supportStyleLabel: 'Estilo de soporte',
      styleDefault: 'Por defecto',
      styleTreeSlim: 'Árbol delgado',
      styleTreeStrong: 'Árbol fuerte',
      styleTreeHybrid: 'Árbol híbrido',
      styleOrganic: 'Árbol orgánico',
      styleGrid: 'Rejilla',
      styleSnug: 'Ajustado (Snug)',
      addPlate: 'Añadir placa',
      slicePlate: 'Laminar placa',
      plateLabel: 'Placa',
      arrangePlate: 'Ordenar placa',
      deletePlate: 'Eliminar placa',
      lockPlate: 'Bloquear placa',
      unlockPlate: 'Desbloquear placa',
      moveToPlate: 'Mover a placa',
      emptyPlateWarning: 'La placa seleccionada no tiene objetos para laminar',
      copyProfileToOtherPlates: 'Copiar perfil a otras placas',
      copiedProfileNotice: 'Perfil copiado a las demás placas',
      noSupportsShort: 'Sin soportes',
      noAdhesionShort: 'Sin balsa',
      treeOrganicShort: 'Árbol orgánico',
      supportsShort: 'Con soportes',
      raftShort: 'Balsa',
      brimShort: 'Brim',
      selectAll: 'Seleccionar Todo',
      plateInstances: 'Instancias en Plato',
    },
    step3: {
      title: 'Paso 3 · Perfil y Material',
      dynamicProfiles: 'Perfiles Dinámicos',
      materials: 'Materiales',
      multicolorMapping: 'Mapeo Multicolor (T0–T3)',
      qualityVsSpeed: 'Calidad vs. Velocidad',
      lithophaneMode: 'Modo Litofanía HD',
      scopeGlobal: 'Global',
      scopePerPart: 'Por Pieza',
      overrideInherit: 'Global',
      overrideTree: 'Árbol',
      overrideNormal: 'Normal',
      overrideNoSupport: 'No',
      overrideNoBrim: 'Sin Balsa',
      overrideBrim: 'Brim',
      overrideRaft: 'Balsa (Raft)',
      perPartSupportsHint: 'Anula soportes solo en piezas específicas (el resto hereda Global).',
      perPartAdhesionHint: 'Anula Brim o Balsa (Raft) solo en piezas específicas.',
      partSupportsLabel: 'Soportes de esta pieza',
      partAdhesionLabel: 'Balsa/Brim de esta pieza',
      noPartsForOverride: 'Importa o divide un modelo para ajustar piezas individuales.',
    },
    supportPainting: {
      title: 'Pintura de Soportes',
      editingObject: 'Editando soportes de:',
      selectObjectFirst: 'Haz clic en una pieza del plato para editar sus soportes.',
      toolSphere: 'Pincel Esférico',
      toolSmartFill: 'Relleno Inteligente',
      brushActionEnforce: 'Forzar (Verde)',
      brushActionBlock: 'Bloquear (Rojo)',
      brushActionErase: 'Borrar',
      brushSizeLabel: 'Tamaño del pincel',
      smartFillAngleLabel: 'Ángulo relleno inteligente',
      overhangsOnlyLabel: 'Solo en voladizos (> umbral°)',
      overhangThresholdLabel: 'Umbral de voladizo',
      highlightOverhangsLabel: 'Resaltar voladizos',
      modeAutoBlockers: 'Auto + Bloqueadores',
      modeEnforcersOnly: 'Solo Forzadores',
      blockAllObject: 'Bloquear todo este objeto',
      clearObjectPaint: 'Limpiar pintura de este objeto',
      mouseHint: 'Clic izq: acción activa · Clic der: bloquear · Shift+Clic: borrar',
      paintedStats: 'Triángulos pintados',
    },
    orientationsModal: {
      calculatingTitle: 'Calculando orientaciones óptimas con IA...',
      calculatingSubtitle: 'Evaluando altura Z, voladizos y estabilidad en cama',
      retryingSubtitle: 'Reintentando cálculo de orientaciones (intento 2/2)...',
      cancel: 'Cancelar',
      errorTitle: 'Error al calcular orientaciones con IA',
      timeoutError: 'Tiempo de espera agotado al analizar la geometría o conectar con la IA.',
      retry: 'Reintentar',
      close: 'Cerrar',
    },
    exportMenu: {
      exportSelection: 'Exportar Selección',
      export3mf: 'Exportar como .3MF (Multicolor + Config)',
      exportStl: 'Exportar como .STL (Binario)',
      exportObj: 'Exportar como .OBJ',
      exportFullPlate3mf: 'Exportar todo el plato como .3MF',
      applyTransforms: 'Aplicar rotación y escala actuales',
      centerOnZ0: 'Centrar en (0, 0) sobre Z=0',
      keepBedPosition: 'Conservar posición actual en cama',
      exporting: 'Exportando...',
    },
    projectLoading: {
      title: 'Cargando...',
      step1: 'Leyendo metadatos del proyecto y perfil guardado.',
      step2: 'Cargando geometría 3D y colores multicolor.',
      step3: 'Separando piezas divididas y restaurando posiciones en cama.',
      step4: 'Listo.',
    },
    step4: {
      title: 'Paso 4 · Laminado y Envío',
      scheduledPauses: 'Pausas Programadas',
      addPause: '+ Añadir',
      sliceReady: 'Laminado listo',
      aiAnalysis: 'Análisis IA',
      sliceFirstForAi: 'Lamina primero para activar Análisis IA',
      aiPriorityTitle: 'Elige tu prioridad para optimizar',
      aiPriorityQuality: 'Calidad / Acabado Superficial',
      aiPriorityQualityDesc: 'Minimiza marcas de soporte, mejora puentes y capas visibles.',
      aiPrioritySpeed: 'Tiempo / Máxima Velocidad',
      aiPrioritySpeedDesc: 'Reduce tiempo total, altura optimizada y soportes mínimos.',
      aiPriorityBalanced: 'Equilibrado',
      aiPriorityBalancedDesc: 'Balance óptimo entre velocidad, resistencia y limpieza.',
      aiPriorityCharacter: 'Óptimo para Personajes con Rostros',
      aiPriorityCharacterDesc: 'Protege facciones frontales, prioriza Árbol orgánico y capa fina en rostro.',
      aiGenerateBtn: 'Generar Recomendaciones IA',
      aiRegenerateBtn: 'Recalcular con esta prioridad',
      aiResliceWithOption: 'Relaminar con esta opción',
      aiRestoreOriginal: 'Restaurar original',
      aiPreviewActiveBadge: 'Previsualizando en Vista STL / 3MF y Perfil',
      saleCalculator: 'Calculadora de Venta',
      uploadOnly: 'Subir sin Imprimir',
      uploadAndPrint: 'Subir e Imprimir Ahora',
    },
    simulator: {
      simulateLayer: 'Simular capa',
      play: 'Reproducir simulación (Espacio)',
      pause: 'Pausar simulación (Espacio)',
      speed: 'Velocidad',
      realTimeTooltip: 'Velocidad real 1:1 de la impresora',
      nextStep: 'Paso siguiente',
      autoAdvance: 'Auto-avanzar capa',
      stepLabel: 'Paso',
    },
    profileInspector: {
      buttonLabel: 'Perfil',
      disabledTooltip: 'Lamina el modelo o abre un proyecto laminado para inspeccionar su perfil',
      savedBadge: 'Perfil guardado del corte',
      currentGcodeHint: 'Corresponde al .gcode actual del proyecto',
      searchPlaceholder: 'Buscar parámetro (ej. Z, temperatura, ventilador, purga, relleno)...',
      applyAndReslice: 'Aplicar y Re-laminar',
      reslicing: 'Re-laminando...',
      resetChanges: 'Restaurar',
      noMatches: 'Sin parámetros que coincidan con la búsqueda.',
      tabs: {
        quality: 'Calidad',
        strength: 'Fuerza',
        speed: 'Velocidad',
        support: 'Soportes',
        multimaterial: 'Multimaterial',
        others: 'Otros',
        filaments: 'Filamentos',
      },
      fields: {
        layer_height: 'Altura de capa (mm)',
        initial_layer_height: 'Altura capa inicial (mm)',
        line_width: 'Ancho de línea (mm)',
        outer_wall_line_width: 'Ancho pared exterior (mm)',
        inner_wall_line_width: 'Ancho pared interior (mm)',
        top_surface_line_width: 'Ancho superficie superior (mm)',
        infill_line_width: 'Ancho de relleno (mm)',
        support_line_width: 'Ancho de soporte (mm)',
        wall_generator: 'Generador de paredes',
        min_wall_width: 'Ancho mínimo de pared',
        min_feature_size: 'Tamaño mínimo de detalle',
        precise_wall: 'Pared precisa (Precise wall)',
        only_one_wall_top: 'Solo 1 pared en capa superior',
        slow_down_for_layer_cooling: 'Desacelerar para enfriamiento de capa',
        seam_position: 'Posición de costura',
        ironing_type: 'Planchado superior (Ironing)',
        top_surface_pattern: 'Patrón superficie superior',
        bottom_surface_pattern: 'Patrón superficie inferior',
        wall_loops: 'Perímetros / Paredes',
        top_shell_layers: 'Capas sólidas superiores',
        bottom_shell_layers: 'Capas sólidas inferiores',
        sparse_infill_density: 'Densidad de relleno',
        sparse_infill_pattern: 'Patrón de relleno',
        infill_wall_overlap: 'Solapamiento relleno/pared',
        outer_wall_speed: 'Velocidad pared exterior (mm/s)',
        inner_wall_speed: 'Velocidad pared interior (mm/s)',
        initial_layer_speed: 'Velocidad capa inicial (mm/s)',
        sparse_infill_speed: 'Velocidad de relleno (mm/s)',
        top_surface_speed: 'Velocidad superficie superior (mm/s)',
        overhang_speed: 'Velocidad en voladizos (mm/s)',
        overhang_1_4_speed: 'Voladizo 10-25% (mm/s)',
        overhang_2_4_speed: 'Voladizo 25-50% (mm/s)',
        overhang_3_4_speed: 'Voladizo 50-75% (mm/s)',
        overhang_4_4_speed: 'Voladizo 75-100% (mm/s)',
        bridge_speed: 'Velocidad en puentes (mm/s)',
        travel_speed: 'Velocidad de viaje (mm/s)',
        max_volumetric_speed_qmax: 'Flujo volumétrico máx. Qmax (mm³/s)',
        acceleration_print: 'Aceleración de impresión (mm/s²)',
        deretraction_speed: 'Velocidad de desretracción (mm/s)',
        z_hop: 'Elevación Z-Hop',
        wipe: 'Limpieza al retraer (Wipe)',
        wipe_distance: 'Distancia de limpieza Wipe (mm)',
        ooze_prevention: 'Prevención de rezumado (Ooze)',
        standby_temperature_delta: 'Delta temp. standby (°C)',
        preheat_time: 'Tiempo de precalentamiento (s)',
        enable_support: 'Soportes habilitados',
        support_type: 'Tipo de soporte',
        support_style: 'Estilo de soporte',
        support_threshold_angle: 'Ángulo umbral de soporte (°)',
        support_on_build_plate_only: 'Solo en placa de impresión',
        support_remove_small_overhang: 'Eliminar voladizos pequeños',
        support_expansion: 'Expansión X/Y de soporte (mm)',
        support_base_pattern: 'Patrón base de soporte',
        support_base_pattern_spacing: 'Espaciado patrón base (mm)',
        support_top_z_distance: 'Distancia Z superior soporte (mm)',
        support_bottom_z_distance: 'Distancia Z inferior soporte (mm)',
        support_object_xy_distance: 'Distancia X/Y soporte-pieza (mm)',
        support_interface_top_layers: 'Capas interfaz superior soporte',
        support_interface_bottom_layers: 'Capas interfaz inferior soporte',
        support_interface_spacing: 'Espaciado interfaz soporte (mm)',
        support_interface_pattern: 'Patrón interfaz soporte',
        bridge_no_support: 'Sin soporte en puentes',
        support_interface_ironing: 'Planchado interfaz de soporte',
        support_interface_ironing_pattern: 'Patrón planchado interfaz',
        support_interface_ironing_flow: 'Flujo planchado interfaz',
        support_interface_ironing_spacing: 'Espaciado planchado interfaz (mm)',
        tree_support_tip_diameter: 'Diámetro punta árbol (mm)',
        tree_support_branch_distance: 'Distancia ramas árbol (mm)',
        tree_support_branch_density: 'Densidad ramas árbol',
        tree_support_branch_diameter: 'Diámetro rama árbol (mm)',
        tree_support_branch_diameter_angle: 'Ángulo diámetro rama (°)',
        tree_support_branch_angle: 'Ángulo máx. rama árbol (°)',
        tree_support_preferred_branch_angle: 'Ángulo preferido rama (°)',
        active_tools: 'Herramientas activas (T0–T3)',
        tool_mapping: 'Mapeo de extrusores',
        enable_prime_tower: 'Torre de purga / prime',
        prime_tower_skip_points: 'Omitir puntos innecesarios torre',
        enable_prime_tower_interface: 'Interfaz en torre de purga',
        prime_volume: 'Volumen de cebado torre (mm³)',
        prime_tower_width: 'Ancho torre de purga (mm)',
        prime_tower_brim_width: 'Ancho brim torre de purga (mm)',
        prime_tower_infill_gap: 'Hueco relleno torre de purga',
        wipe_tower_wall_type: 'Tipo pared torre de purga',
        wipe_tower_cone_angle: 'Ángulo cono estabilizador torre (°)',
        wipe_tower_no_sparse_layers: 'Omitir capas sin cambio de color en torre',
        prime_tower_rib_width: 'Ancho costilla torre (mm)',
        flush_into_infill: 'Purgar en relleno del objeto',
        flush_into_support: 'Purgar en soportes',
        flush_volumes: 'Volúmenes de purga',
        wall_filament: 'Filamento de paredes',
        sparse_infill_filament: 'Filamento relleno disperso',
        solid_infill_filament: 'Filamento relleno sólido',
        support_filament: 'Filamento de soportes',
        support_interface_filament: 'Filamento interfaz soporte',
        z_color_changes: 'Cambios de color por Z',
        brim_type: 'Tipo de adhesión (Brim)',
        brim_width: 'Ancho de Brim (mm)',
        skirt_loops: 'Vueltas de falda (Skirt)',
        layer_pauses: 'Pausas por capa programadas',
        anti_stringing_active: 'Anti-stringing / Retracción activa',
        chamber_temp: 'Temp. de cámara (°C)',
        gcode_filename: 'Archivo G-code',
        printer_name: 'Impresora',
        slicer_engine: 'Motor laminador',
        sliced_at_timestamp: 'Fecha del corte',
        nozzle_temp_initial: 'Temp. boquilla capa inicial (°C)',
        nozzle_temp: 'Temp. boquilla (°C)',
        bed_temp_initial: 'Temp. cama capa inicial (°C)',
        bed_temp: 'Temp. cama (°C)',
        fan_min_speed: 'Ventilador mínimo (%)',
        fan_max_speed: 'Ventilador máximo (%)',
        close_fan_the_first_x_layers: 'Apagar ventilador primeras capas',
        overhang_fan_speed: 'Ventilador en voladizos (%)',
        support_interface_fan_speed: 'Ventilador interfaz soporte (%)',
        retraction_length: 'Longitud de retracción (mm)',
        retraction_speed: 'Velocidad de retracción (mm/s)',
        max_volumetric_flow: 'Flujo volumétrico máx. (mm³/s)',
        density_g_cm3: 'Densidad (g/cm³)',
        cost_per_kg_cop: 'Costo por kg (COP)',
        // Calidad Avanzada
        ensure_vertical_shell_thickness: 'Garantizar grosor de capa vertical',
        detect_overhang_wall: 'Detectar pared en voladizo',
        precise_outer_wall: 'Pared exterior precisa',
        enable_arc_fitting: 'Ajuste de arcos (G2/G3)',
        reduce_crossing_wall: 'Reducir cruces de pared',
        // Pie de Elefante y Primera Capa
        elefant_foot_compensation: 'Compensación pie de elefante (mm)',
        elefant_foot_compensation_layers: 'Capas compensación pie de elefante',
        initial_layer_flow_ratio: 'Ratio de flujo primera capa',
        // Puentes
        bridge_angle: 'Ángulo de puente (°)',
        bridge_density: 'Densidad de puente',
        bridge_flow: 'Flujo de puente',
        bridge_fan_speed: 'Ventilador en puentes (%)',
        max_bridge_length: 'Longitud máxima de puente (mm)',
        thick_bridges: 'Puentes gruesos',
        // Ironing
        ironing_angle: 'Ángulo de planchado (°)',
        ironing_flow: 'Flujo de planchado',
        ironing_spacing: 'Espaciado de planchado (mm)',
        ironing_speed: 'Velocidad de planchado (mm/s)',
        // Velocidades Detalladas
        travel_speed_z: 'Velocidad viaje en Z (mm/s)',
        gap_infill_speed: 'Velocidad relleno de huecos (mm/s)',
        internal_solid_infill_speed: 'Velocidad relleno sólido interno (mm/s)',
        small_perimeter_speed: 'Velocidad perímetro pequeño (mm/s)',
        // Aceleraciones
        outer_wall_acceleration: 'Aceleración pared exterior (mm/s²)',
        inner_wall_acceleration: 'Aceleración pared interior (mm/s²)',
        initial_layer_acceleration: 'Aceleración primera capa (mm/s²)',
        bridge_acceleration: 'Aceleración en puentes (mm/s²)',
        travel_acceleration: 'Aceleración de viaje (mm/s²)',
        sparse_infill_acceleration: 'Aceleración relleno disperso (mm/s²)',
        top_surface_acceleration: 'Aceleración superficie superior (mm/s²)',
        // Relleno Avanzado
        internal_solid_infill_line_width: 'Ancho línea relleno sólido interno (mm)',
        internal_solid_infill_pattern: 'Patrón relleno sólido interno',
        reduce_infill_retraction: 'Reducir retracción en relleno',
        sparse_infill_line_width: 'Ancho línea relleno disperso (mm)',
        // Falda/Balsa
        skirt_distance: 'Distancia falda al objeto (mm)',
        skirt_height: 'Altura de falda (capas)',
        raft_layers: 'Capas de balsa',
        raft_first_layer_density: 'Densidad primera capa balsa',
        raft_contact_distance: 'Distancia contacto balsa (mm)',
        // Compensación dimensional
        xy_contour_compensation: 'Compensación XY contorno (mm)',
        xy_hole_compensation: 'Compensación XY agujeros (mm)',
        // Torre purga
        wipe_tower_max_purge_speed: 'Velocidad máx. purga torre (mm/s)',
        wipe_tower_rotation_angle: 'Ángulo rotación torre (°)',
        wipe_tower_extruder: 'Extrusor de torre de purga',
      },
    },
    overlay: {
      loadingModel: 'Cargando modelo 3D...',
      slicing: 'Laminando modelo...',
      uploadingLan: 'Transfiriendo por LAN a impresora...',
      pleaseWait: 'Por favor espera, procesando operación en curso...',
    },
    systemSetup: {
      title: 'Entorno Multiplataforma, IA y MCP',
      subtitle: 'Auto-detección de laminadores, claves IA (BYOK) y servidor MCP interno',
      osDetected: 'Sistema Operativo',
      rescan: 'Volver a buscar en el equipo',
      scanning: 'Escaneando...',
      installed: 'Instalado',
      missing: 'Falta instalar',
      downloadOfficial: 'Descargar Oficial',
      browseManual: 'Ubicar manualmente...',
      aiProvider: 'Proveedor de IA (BYOK)',
      apiKey: 'API Key',
      saveAi: 'Guardar clave IA',
      testConnection: 'Probar conexión',
      mcpServer: 'Servidor MCP Interno',
      copyMcpJson: 'Copiar configuración JSON MCP',
      copied: 'Copiado',
      close: 'Cerrar',
    },
    specialSettings: {
      title: 'Ajustes especiales',
      supportActiveFilament: 'Auto · Mismo filamento activo (sin manchas)',
      fuzzySkinLabel: 'Superficie rugosa',
      fuzzyNone: 'Desactivado',
      fuzzyExternal: 'Contorno',
      fuzzyAll: 'Contorno y agujero',
      fuzzyAllWalls: 'Todas las paredes',
      fuzzyThickness: 'Grosor (mm)',
      fuzzyPointDistance: 'Distancia (mm)',
      slicingMode: 'Modo de laminado',
      slicingRegular: 'Normal',
      slicingEvenOdd: 'Par-impar',
      slicingCloseHoles: 'Cerrar orificios',
      printSequence: 'Secuencia de impresión',
      seqByLayer: 'Por capa',
      seqByObject: 'Por objeto',
      printOrder: 'Orden dentro de la capa',
      orderDefault: 'Por defecto',
      orderAsObjList: 'Como lista de objetos',
      spiralVase: 'Vaso en espiral',
    },
  },
  en: {
    header: {
      wizard: 'Slicer (Wizard)',
      liveMonitor: 'Live Monitor',
      machines: 'Machines',
      quote: 'Quote',
      quoteTitle: 'Commercial 3D printing quote calculator',
      journal: 'Logbook',
      journalTitle: 'View error and failure logbook',
      envMcp: 'Env / MCP',
      envMcpTitle: 'System environment, slicers, AI (BYOK), and MCP server',
      settings: 'Settings',
      settingsTitle: 'Configure IPs, USB/SD ports, and AI API Keys',
      languageTitle: 'Switch language (Español / English)',
      newProjectTab: 'New project',
      openInNewWindow: 'Open new project window',
      closeProject: 'Close project',
      closeProjectTitle: 'Close current project, clear workspace, and return to start screen (Ctrl+W)',
    },
    startup: {
      title: 'Continue with last project?',
      subtitle: 'Your previous saved session before closing was found:',
      printerLabel: 'Printer:',
      openProject: 'Open project',
      newProject: 'New project',
      openLastProject: 'Open last project',
    },
    projects: {
      galleryTitle: 'Saved projects',
      empty: 'No saved projects yet.',
      open: 'Open',
      delete: 'Delete',
      save: 'Save project',
      saveAs: 'Save as...',
      newWindow: 'New window',
      close: 'Close',
    },
    step1: {
      title: 'Step 1 · Printer',
      addPrinter: 'Add Printer',
      volumetricLimit: 'Volumetric limit',
      highSpeedLimit: 'High-Speed Mode',
    },
    step2: {
      title: 'Step 2 · 3D Model',
      dropzone: 'Drop an .STL or .3MF file here',
      select: 'Select / Clone',
      move: 'Move',
      rotate: 'Rotate',
      scale: 'Scale',
      place: 'Place on Face',
      cut: 'Cut',
      measure: 'Measure',
      dropZ0: 'Z=0',
      splitObjects: 'Split Objects',
      autoArrange: 'Auto-Arrange',
      autoOrient: 'Auto-Orient',
      autoOrientNoScale: 'Auto-Orient without Scaling',
      supportsAI: 'AI Supports',
      analyzingSupportsAI: 'Analyzing supports...',
      supportsPreviewToggle: 'Supports Preview',
      supportsTree: 'Tree',
      supportsNormal: 'Normal (Snug)',
      supportsHybrid: 'Hybrid Tree',
      supportsNone: 'No Supports',
      applyRecommendedSupports: 'Apply Recommended Supports',
      supportsConfidence: 'Confidence',
      supportsSourceAI: 'AI',
      supportsSourceHeuristic: 'Local Heuristic',
      supportStyleLabel: 'Support style',
      styleDefault: 'Default',
      styleTreeSlim: 'Tree slim',
      styleTreeStrong: 'Tree strong',
      styleTreeHybrid: 'Tree hybrid',
      styleOrganic: 'Tree organic',
      styleGrid: 'Grid',
      styleSnug: 'Snug',
      addPlate: 'Add plate',
      slicePlate: 'Slice plate',
      plateLabel: 'Plate',
      arrangePlate: 'Arrange plate',
      deletePlate: 'Delete plate',
      lockPlate: 'Lock plate',
      unlockPlate: 'Unlock plate',
      moveToPlate: 'Move to plate',
      emptyPlateWarning: 'The selected plate has no objects to slice',
      copyProfileToOtherPlates: 'Copy profile to other plates',
      copiedProfileNotice: 'Profile copied to other plates',
      noSupportsShort: 'No supports',
      noAdhesionShort: 'No adhesion',
      treeOrganicShort: 'Organic tree',
      supportsShort: 'Supports',
      raftShort: 'Raft',
      brimShort: 'Brim',
      selectAll: 'Select All',
      plateInstances: 'Plate Instances',
    },
    step3: {
      title: 'Step 3 · Profile & Material',
      dynamicProfiles: 'Dynamic Profiles',
      materials: 'Materials',
      multicolorMapping: 'Multicolor Mapping (T0–T3)',
      qualityVsSpeed: 'Quality vs. Speed',
      lithophaneMode: 'HD Lithophane Mode',
      scopeGlobal: 'Global',
      scopePerPart: 'Per Part',
      overrideInherit: 'Global',
      overrideTree: 'Tree',
      overrideNormal: 'Normal',
      overrideNoSupport: 'No',
      overrideNoBrim: 'No Brim',
      overrideBrim: 'Brim',
      overrideRaft: 'Raft',
      perPartSupportsHint: 'Override supports on specific parts only (others inherit Global).',
      perPartAdhesionHint: 'Override Brim or Raft on specific parts only.',
      partSupportsLabel: 'Supports for this part',
      partAdhesionLabel: 'Brim/Raft for this part',
      noPartsForOverride: 'Import or split a model to configure individual parts.',
    },
    supportPainting: {
      title: 'Support Painting',
      editingObject: 'Editing supports for:',
      selectObjectFirst: 'Click a part on the bed to paint its supports.',
      toolSphere: 'Sphere Brush',
      toolSmartFill: 'Smart Fill',
      brushActionEnforce: 'Enforce (Green)',
      brushActionBlock: 'Block (Red)',
      brushActionErase: 'Erase',
      brushSizeLabel: 'Brush size',
      smartFillAngleLabel: 'Smart fill angle',
      overhangsOnlyLabel: 'On overhangs only (> threshold°)',
      overhangThresholdLabel: 'Overhang threshold',
      highlightOverhangsLabel: 'Highlight overhangs',
      modeAutoBlockers: 'Auto + Blockers',
      modeEnforcersOnly: 'Enforcers Only',
      blockAllObject: 'Block entire object',
      clearObjectPaint: 'Clear object painting',
      mouseHint: 'Left-click: active tool · Right-click: block · Shift+Click: erase',
      paintedStats: 'Painted triangles',
    },
    orientationsModal: {
      calculatingTitle: 'Calculating optimal AI orientations...',
      calculatingSubtitle: 'Evaluating Z height, overhangs, and bed stability',
      retryingSubtitle: 'Retrying orientation calculation (attempt 2/2)...',
      cancel: 'Cancel',
      errorTitle: 'Could not calculate AI orientations',
      timeoutError: 'Timed out while analyzing geometry or connecting to AI.',
      retry: 'Retry',
      close: 'Close',
    },
    exportMenu: {
      exportSelection: 'Export Selection',
      export3mf: 'Export as .3MF (Multicolor + Settings)',
      exportStl: 'Export as .STL (Binary)',
      exportObj: 'Export as .OBJ',
      exportFullPlate3mf: 'Export entire plate as .3MF',
      applyTransforms: 'Apply current rotation & scale',
      centerOnZ0: 'Center at (0, 0) on Z=0',
      keepBedPosition: 'Keep current bed position',
      exporting: 'Exporting...',
    },
    projectLoading: {
      title: 'Loading...',
      step1: 'Reading project metadata and saved profile.',
      step2: 'Loading 3D geometry and multicolor attributes.',
      step3: 'Splitting parts and restoring bed positions.',
      step4: 'Ready.',
    },
    step4: {
      title: 'Step 4 · Slice & Send',
      scheduledPauses: 'Scheduled Pauses',
      addPause: '+ Add',
      sliceReady: 'Slice ready',
      aiAnalysis: 'AI Analysis',
      sliceFirstForAi: 'Slice first to enable AI Analysis',
      aiPriorityTitle: 'Choose your optimization priority',
      aiPriorityQuality: 'Quality / Surface Finish',
      aiPriorityQualityDesc: 'Minimizes support scars, improves bridges and visible layers.',
      aiPrioritySpeed: 'Time / Maximum Speed',
      aiPrioritySpeedDesc: 'Reduces total time, optimizes layer height and minimizes supports.',
      aiPriorityBalanced: 'Balanced',
      aiPriorityBalancedDesc: 'Optimal balance between speed, strength and clean supports.',
      aiPriorityCharacter: 'Optimal for Characters with Faces',
      aiPriorityCharacterDesc: 'Protects facial features, prioritizes Organic Tree and fine layers.',
      aiGenerateBtn: 'Generate AI Recommendations',
      aiRegenerateBtn: 'Recalculate with this priority',
      aiResliceWithOption: 'Re-slice with this option',
      aiRestoreOriginal: 'Restore original',
      aiPreviewActiveBadge: 'Previewing in STL / 3MF View & Profile',
      saleCalculator: 'Quote Calculator',
      uploadOnly: 'Upload without Printing',
      uploadAndPrint: 'Upload & Print Now',
    },
    simulator: {
      simulateLayer: 'Simulate layer',
      play: 'Play simulation (Space)',
      pause: 'Pause simulation (Space)',
      speed: 'Speed',
      realTimeTooltip: 'Real 1:1 printer speed',
      nextStep: 'Next step',
      autoAdvance: 'Auto-advance layer',
      stepLabel: 'Step',
    },
    profileInspector: {
      buttonLabel: 'Profile',
      disabledTooltip: 'Slice the model or open a sliced project to inspect its profile',
      savedBadge: 'Saved slice profile',
      currentGcodeHint: 'Matches current project .gcode',
      searchPlaceholder: 'Search parameter (e.g. Z, temperature, fan, purge, infill)...',
      applyAndReslice: 'Apply & Re-slice',
      reslicing: 'Re-slicing...',
      resetChanges: 'Reset',
      noMatches: 'No parameters match your search.',
      tabs: {
        quality: 'Quality',
        strength: 'Strength',
        speed: 'Speed',
        support: 'Supports',
        multimaterial: 'Multimaterial',
        others: 'Others',
        filaments: 'Filaments',
      },
      fields: {
        layer_height: 'Layer height (mm)',
        initial_layer_height: 'Initial layer height (mm)',
        line_width: 'Line width (mm)',
        outer_wall_line_width: 'Outer wall line width (mm)',
        inner_wall_line_width: 'Inner wall line width (mm)',
        top_surface_line_width: 'Top surface line width (mm)',
        infill_line_width: 'Infill line width (mm)',
        support_line_width: 'Support line width (mm)',
        wall_generator: 'Wall generator',
        min_wall_width: 'Min wall width',
        min_feature_size: 'Min feature size',
        precise_wall: 'Precise wall',
        only_one_wall_top: 'Only one wall on top',
        slow_down_for_layer_cooling: 'Slow down for layer cooling',
        seam_position: 'Seam position',
        ironing_type: 'Ironing type',
        top_surface_pattern: 'Top surface pattern',
        bottom_surface_pattern: 'Bottom surface pattern',
        wall_loops: 'Wall loops',
        top_shell_layers: 'Top shell layers',
        bottom_shell_layers: 'Bottom shell layers',
        sparse_infill_density: 'Sparse infill density',
        sparse_infill_pattern: 'Sparse infill pattern',
        infill_wall_overlap: 'Infill/wall overlap',
        outer_wall_speed: 'Outer wall speed (mm/s)',
        inner_wall_speed: 'Inner wall speed (mm/s)',
        initial_layer_speed: 'Initial layer speed (mm/s)',
        sparse_infill_speed: 'Sparse infill speed (mm/s)',
        top_surface_speed: 'Top surface speed (mm/s)',
        overhang_speed: 'Overhang speed (mm/s)',
        overhang_1_4_speed: 'Overhang 10-25% (mm/s)',
        overhang_2_4_speed: 'Overhang 25-50% (mm/s)',
        overhang_3_4_speed: 'Overhang 50-75% (mm/s)',
        overhang_4_4_speed: 'Overhang 75-100% (mm/s)',
        bridge_speed: 'Bridge speed (mm/s)',
        travel_speed: 'Travel speed (mm/s)',
        max_volumetric_speed_qmax: 'Max volumetric speed Qmax (mm³/s)',
        acceleration_print: 'Print acceleration (mm/s²)',
        deretraction_speed: 'Deretraction speed (mm/s)',
        z_hop: 'Z-Hop lift mode',
        wipe: 'Wipe on retract',
        wipe_distance: 'Wipe distance (mm)',
        ooze_prevention: 'Ooze prevention',
        standby_temperature_delta: 'Standby temp delta (°C)',
        preheat_time: 'Preheat time (s)',
        enable_support: 'Enable support',
        support_type: 'Support type',
        support_style: 'Support style',
        support_threshold_angle: 'Support threshold angle (°)',
        support_on_build_plate_only: 'On build plate only',
        support_remove_small_overhang: 'Remove small overhangs',
        support_expansion: 'Support XY expansion (mm)',
        support_base_pattern: 'Support base pattern',
        support_base_pattern_spacing: 'Support pattern spacing (mm)',
        support_top_z_distance: 'Support top Z distance (mm)',
        support_bottom_z_distance: 'Support bottom Z distance (mm)',
        support_object_xy_distance: 'Support XY distance (mm)',
        support_interface_top_layers: 'Support interface top layers',
        support_interface_bottom_layers: 'Support interface bottom layers',
        support_interface_spacing: 'Support interface spacing (mm)',
        support_interface_pattern: 'Support interface pattern',
        bridge_no_support: 'Don\'t support bridges',
        support_interface_ironing: 'Support interface ironing',
        support_interface_ironing_pattern: 'Interface ironing pattern',
        support_interface_ironing_flow: 'Interface ironing flow',
        support_interface_ironing_spacing: 'Interface ironing spacing (mm)',
        tree_support_tip_diameter: 'Tree tip diameter (mm)',
        tree_support_branch_distance: 'Tree branch distance (mm)',
        tree_support_branch_density: 'Tree branch density',
        tree_support_branch_diameter: 'Tree branch diameter (mm)',
        tree_support_branch_diameter_angle: 'Tree branch diameter angle (°)',
        tree_support_branch_angle: 'Tree max branch angle (°)',
        tree_support_preferred_branch_angle: 'Tree preferred branch angle (°)',
        active_tools: 'Active tools (T0–T3)',
        tool_mapping: 'Tool mapping',
        enable_prime_tower: 'Enable prime tower',
        prime_tower_skip_points: 'Skip unnecessary prime points',
        enable_prime_tower_interface: 'Prime tower interface',
        prime_volume: 'Prime volume (mm³)',
        prime_tower_width: 'Prime tower width (mm)',
        prime_tower_brim_width: 'Prime tower brim width (mm)',
        prime_tower_infill_gap: 'Prime tower infill gap',
        wipe_tower_wall_type: 'Prime tower wall type',
        wipe_tower_cone_angle: 'Stabilization cone apex angle (°)',
        wipe_tower_no_sparse_layers: 'Skip layers without color change in tower',
        prime_tower_rib_width: 'Prime tower rib width (mm)',
        flush_into_infill: 'Flush into infill',
        flush_into_support: 'Flush into support',
        flush_volumes: 'Flush volumes',
        wall_filament: 'Wall filament',
        sparse_infill_filament: 'Sparse infill filament',
        solid_infill_filament: 'Solid infill filament',
        support_filament: 'Support filament',
        support_interface_filament: 'Support interface filament',
        z_color_changes: 'Z color changes',
        brim_type: 'Brim type',
        brim_width: 'Brim width (mm)',
        skirt_loops: 'Skirt loops',
        layer_pauses: 'Scheduled layer pauses',
        anti_stringing_active: 'Anti-stringing / Retraction active',
        chamber_temp: 'Chamber temp (°C)',
        gcode_filename: 'G-code file',
        printer_name: 'Printer',
        slicer_engine: 'Slicer engine',
        sliced_at_timestamp: 'Sliced at',
        nozzle_temp_initial: 'Initial nozzle temp (°C)',
        nozzle_temp: 'Nozzle temp (°C)',
        bed_temp_initial: 'Initial bed temp (°C)',
        bed_temp: 'Bed temp (°C)',
        fan_min_speed: 'Min fan speed (%)',
        fan_max_speed: 'Max fan speed (%)',
        close_fan_the_first_x_layers: 'Disable fan for first layers',
        overhang_fan_speed: 'Overhang fan speed (%)',
        support_interface_fan_speed: 'Support interface fan speed (%)',
        retraction_length: 'Retraction length (mm)',
        retraction_speed: 'Retraction speed (mm/s)',
        max_volumetric_flow: 'Max volumetric flow (mm³/s)',
        density_g_cm3: 'Density (g/cm³)',
        cost_per_kg_cop: 'Cost per kg (COP)',
        // Advanced Quality
        ensure_vertical_shell_thickness: 'Ensure vertical shell thickness',
        detect_overhang_wall: 'Detect overhang wall',
        precise_outer_wall: 'Precise outer wall',
        enable_arc_fitting: 'Arc fitting (G2/G3)',
        reduce_crossing_wall: 'Reduce wall crossings',
        // Elephant foot
        elefant_foot_compensation: 'Elephant foot compensation (mm)',
        elefant_foot_compensation_layers: 'Elephant foot compensation layers',
        initial_layer_flow_ratio: 'Initial layer flow ratio',
        // Bridges
        bridge_angle: 'Bridge angle (°)',
        bridge_density: 'Bridge density',
        bridge_flow: 'Bridge flow ratio',
        bridge_fan_speed: 'Bridge fan speed (%)',
        max_bridge_length: 'Max bridge length (mm)',
        thick_bridges: 'Thick bridges',
        // Ironing
        ironing_angle: 'Ironing angle (°)',
        ironing_flow: 'Ironing flow ratio',
        ironing_spacing: 'Ironing spacing (mm)',
        ironing_speed: 'Ironing speed (mm/s)',
        // Detailed Speeds
        travel_speed_z: 'Z travel speed (mm/s)',
        gap_infill_speed: 'Gap infill speed (mm/s)',
        internal_solid_infill_speed: 'Internal solid infill speed (mm/s)',
        small_perimeter_speed: 'Small perimeter speed (mm/s)',
        // Accelerations
        outer_wall_acceleration: 'Outer wall acceleration (mm/s²)',
        inner_wall_acceleration: 'Inner wall acceleration (mm/s²)',
        initial_layer_acceleration: 'Initial layer acceleration (mm/s²)',
        bridge_acceleration: 'Bridge acceleration (mm/s²)',
        travel_acceleration: 'Travel acceleration (mm/s²)',
        sparse_infill_acceleration: 'Sparse infill acceleration (mm/s²)',
        top_surface_acceleration: 'Top surface acceleration (mm/s²)',
        // Advanced Infill
        internal_solid_infill_line_width: 'Internal solid infill line width (mm)',
        internal_solid_infill_pattern: 'Internal solid infill pattern',
        reduce_infill_retraction: 'Reduce infill retraction',
        sparse_infill_line_width: 'Sparse infill line width (mm)',
        // Skirt/Raft
        skirt_distance: 'Skirt distance (mm)',
        skirt_height: 'Skirt height (layers)',
        raft_layers: 'Raft layers',
        raft_first_layer_density: 'Raft first layer density',
        raft_contact_distance: 'Raft contact distance (mm)',
        // Dimensional
        xy_contour_compensation: 'XY contour compensation (mm)',
        xy_hole_compensation: 'XY hole compensation (mm)',
        // Prime tower
        wipe_tower_max_purge_speed: 'Prime tower max purge speed (mm/s)',
        wipe_tower_rotation_angle: 'Prime tower rotation angle (°)',
        wipe_tower_extruder: 'Prime tower extruder',
      },
    },
    overlay: {
      loadingModel: 'Loading 3D model...',
      slicing: 'Slicing model...',
      uploadingLan: 'Uploading over LAN to printer...',
      pleaseWait: 'Please wait, processing operation...',
    },
    systemSetup: {
      title: 'Cross-Platform Environment, AI & MCP',
      subtitle: 'Slicer auto-detection, AI keys (BYOK), and internal MCP server',
      osDetected: 'Operating System',
      rescan: 'Rescan computer',
      scanning: 'Scanning...',
      installed: 'Installed',
      missing: 'Not installed',
      downloadOfficial: 'Official Download',
      browseManual: 'Locate manually...',
      aiProvider: 'AI Provider (BYOK)',
      apiKey: 'API Key',
      saveAi: 'Save AI Key',
      testConnection: 'Test connection',
      mcpServer: 'Internal MCP Server',
      copyMcpJson: 'Copy MCP JSON Config',
      copied: 'Copied',
      close: 'Close',
    },
    specialSettings: {
      title: 'Special Settings',
      supportActiveFilament: 'Auto · Active filament (no color bleed)',
      fuzzySkinLabel: 'Fuzzy Skin',
      fuzzyNone: 'None',
      fuzzyExternal: 'Contour',
      fuzzyAll: 'Contour and hole',
      fuzzyAllWalls: 'All walls',
      fuzzyThickness: 'Thickness (mm)',
      fuzzyPointDistance: 'Point distance (mm)',
      slicingMode: 'Slicing mode',
      slicingRegular: 'Normal',
      slicingEvenOdd: 'Even-odd',
      slicingCloseHoles: 'Close holes',
      printSequence: 'Print sequence',
      seqByLayer: 'By layer',
      seqByObject: 'By object',
      printOrder: 'Intra-layer order',
      orderDefault: 'Default',
      orderAsObjList: 'As object list',
      spiralVase: 'Spiral vase',
    },
  },
};
