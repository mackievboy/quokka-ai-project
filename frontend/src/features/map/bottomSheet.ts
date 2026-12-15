export type MapSheetStage = 'minimized' | 'default' | 'expanded'

export interface MapSheetHeights {
  minimized: number
  default: number
  expanded: number
}

const STAGE_ORDER: readonly MapSheetStage[] = ['minimized', 'default', 'expanded']

export function resolveMapSheetHeights(containerHeight: number): MapSheetHeights {
  const safeHeight = Number.isFinite(containerHeight) && containerHeight > 0 ? containerHeight : 680
  const minimized = Math.min(104, Math.max(82, Math.round(safeHeight * 0.14)))
  const rawDefault = Math.min(316, Math.max(226, Math.round(safeHeight * 0.38)))
  const defaultHeight = Math.max(minimized + 96, Math.min(rawDefault, Math.round(safeHeight * 0.52)))
  const maxExpanded = Math.max(defaultHeight + 80, Math.round(safeHeight * 0.68))
  const expanded = Math.min(560, maxExpanded)
  return { minimized, default: defaultHeight, expanded }
}

export function clampMapSheetHeight(height: number, heights: MapSheetHeights): number {
  return Math.max(heights.minimized, Math.min(heights.expanded, height))
}

export function resolveNextSheetStage(
  currentStage: MapSheetStage,
  startHeight: number,
  gestureDy: number,
  gestureVy: number,
  heights: MapSheetHeights,
): MapSheetStage {
  const released = clampMapSheetHeight(startHeight - gestureDy, heights)
  const currentIndex = STAGE_ORDER.indexOf(currentStage)

  if (gestureVy < -0.45 || gestureDy < -44) {
    if (released >= (heights.default + heights.expanded) / 2) return 'expanded'
    return STAGE_ORDER[Math.min(STAGE_ORDER.length - 1, currentIndex + 1)]!
  }
  if (gestureVy > 0.45 || gestureDy > 44) {
    if (released <= (heights.minimized + heights.default) / 2) return 'minimized'
    return STAGE_ORDER[Math.max(0, currentIndex - 1)]!
  }

  let closest: MapSheetStage = 'default'
  let minDistance = Number.POSITIVE_INFINITY
  for (const stage of STAGE_ORDER) {
    const distance = Math.abs(released - heights[stage])
    if (distance < minDistance) {
      minDistance = distance
      closest = stage
    }
  }
  return closest
}

export function cycleMapSheetStage(stage: MapSheetStage): MapSheetStage {
  if (stage === 'minimized') return 'default'
  if (stage === 'default') return 'expanded'
  return 'minimized'
}

export function stageOnMarkerSelect(stage: MapSheetStage): MapSheetStage {
  return stage === 'minimized' ? 'default' : stage
}

export function floatingControlBottom(sheetHeight: number, containerHeight: number): number {
  const safeContainer = Number.isFinite(containerHeight) && containerHeight > 0 ? containerHeight : 680
  const maxBottom = Math.max(108, safeContainer - 235)
  return Math.min(sheetHeight + 12, maxBottom)
}
