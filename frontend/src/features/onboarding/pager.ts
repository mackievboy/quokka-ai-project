export const ONBOARDING_SLIDE_COUNT = 3

export function clampOnboardingPage(page: number, total = ONBOARDING_SLIDE_COUNT): number {
  if (!Number.isFinite(page) || total <= 1) return 0
  return Math.max(0, Math.min(total - 1, Math.round(page)))
}

export function resolveOnboardingPageFromOffset(
  offsetX: number,
  pageWidth: number,
  total = ONBOARDING_SLIDE_COUNT,
): number {
  if (!Number.isFinite(offsetX) || !Number.isFinite(pageWidth) || pageWidth <= 0 || total <= 1) return 0
  return clampOnboardingPage(Math.round(offsetX / pageWidth), total)
}

/**
 * Resolves a horizontal swipe gesture (primarily for Web pointer/touch drag fallback).
 * Strictly requires horizontal movement to dominate vertical movement so vertical scroll
 * on small screens or high font scales never triggers accidental page changes.
 */
export function resolveHorizontalSwipeDelta(
  dx: number,
  dy: number,
  vx: number,
  pageWidth: number,
): -1 | 0 | 1 {
  if (!Number.isFinite(dx) || !Number.isFinite(dy) || !Number.isFinite(vx)) return 0
  const absDx = Math.abs(dx)
  const absDy = Math.abs(dy)
  if (absDx < 16 || absDx <= absDy * 1.2) return 0
  const distanceThreshold = Math.max(36, Math.min(64, (Number.isFinite(pageWidth) && pageWidth > 0 ? pageWidth : 360) * 0.16))
  if (absDx >= distanceThreshold || Math.abs(vx) >= 0.35) {
    return dx < 0 ? 1 : -1
  }
  return 0
}

export function resolveNextOnboardingAction(
  currentPage: number,
  total = ONBOARDING_SLIDE_COUNT,
): { kind: 'move'; target: number } | { kind: 'finish' } {
  const clamped = clampOnboardingPage(currentPage, total)
  if (clamped >= total - 1) return { kind: 'finish' }
  return { kind: 'move', target: clamped + 1 }
}

/**
 * Synchronizes page indicator state during scroll while preventing flicker when
 * a programmatic button press (`다음`/`이전`/dot) animates across intermediate offsets.
 */
export function shouldSyncScrollOffset(
  offsetPage: number,
  currentPage: number,
  programmaticTarget: number | null,
  total = ONBOARDING_SLIDE_COUNT,
): { nextPage: number; clearProgrammaticTarget: boolean } {
  const clampedOffset = clampOnboardingPage(offsetPage, total)
  const clampedCurrent = clampOnboardingPage(currentPage, total)
  if (programmaticTarget !== null) {
    const clampedTarget = clampOnboardingPage(programmaticTarget, total)
    if (clampedOffset === clampedTarget) {
      return { nextPage: clampedTarget, clearProgrammaticTarget: true }
    }
    return { nextPage: clampedCurrent, clearProgrammaticTarget: false }
  }
  return { nextPage: clampedOffset, clearProgrammaticTarget: false }
}
