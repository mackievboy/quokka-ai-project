import AsyncStorage from '@react-native-async-storage/async-storage'
import type { NavigationState } from '@react-navigation/native'

const STORAGE_KEY = 'quokka.nav.session.v1'
const MAX_RESTORE_AGE_MS = 30 * 60 * 1000

const OWNER_TAB_ROUTES = new Set(['OwnerDashboard', 'OwnerTruck', 'OwnerMenu', 'OwnerAds'])
const CUSTOMER_TAB_ROUTES = new Set(['CustomerHome', 'CustomerMap', 'CustomerSearchTab', 'CustomerFavorites', 'CustomerProfile'])
const SAFE_OWNER_STACK_ROUTES = new Set([
  'OwnerTabs',
  'OwnerAdCreator',
  'BackendAdHistory',
  'BackendStoreManagement',
  'BackendMenuManagement',
  'BackendScheduleManagement',
])
const SAFE_CUSTOMER_STACK_ROUTES = new Set(['CustomerTabs', 'CustomerSearch'])

export interface PersistedNavigationSnapshot {
  version: 1
  savedAt: number
  accountId: string | null
  ownerRoute: boolean
  rootName: string
  nestedTabName?: string
}

function getActiveRoute(state: NavigationState | undefined): { rootName: string; nestedTabName?: string } | null {
  if (!state || !Array.isArray(state.routes) || state.routes.length === 0) return null
  const idx = typeof state.index === 'number' && state.index >= 0 && state.index < state.routes.length
    ? state.index
    : state.routes.length - 1
  const root = state.routes[idx]
  if (!root || typeof root.name !== 'string') return null
  const childState = root.state as NavigationState | undefined
  if (childState && Array.isArray(childState.routes) && childState.routes.length > 0) {
    const childIdx = typeof childState.index === 'number' && childState.index >= 0 && childState.index < childState.routes.length
      ? childState.index
      : childState.routes.length - 1
    const child = childState.routes[childIdx]
    if (child && typeof child.name === 'string') {
      return { rootName: root.name, nestedTabName: child.name }
    }
  }
  return { rootName: root.name }
}

/**
 * Extracts a minimal, allowlisted route snapshot safe to restore after Android process recreation.
 * Explicitly excludes transient/sensitive routes (SessionBootstrap, OwnerLogin, BackendAdReview, BackendAdJob).
 */
export function buildSafeNavigationSnapshot(
  state: NavigationState | undefined,
  accountId: string | null,
  nowMs: number = Date.now(),
): PersistedNavigationSnapshot | null {
  const active = getActiveRoute(state)
  if (!active) return null

  if (SAFE_OWNER_STACK_ROUTES.has(active.rootName)) {
    if (!accountId) return null
    if (active.rootName === 'OwnerTabs') {
      const tab = active.nestedTabName && OWNER_TAB_ROUTES.has(active.nestedTabName)
        ? active.nestedTabName
        : 'OwnerDashboard'
      return { version: 1, savedAt: nowMs, accountId, ownerRoute: true, rootName: 'OwnerTabs', nestedTabName: tab }
    }
    return { version: 1, savedAt: nowMs, accountId, ownerRoute: true, rootName: active.rootName }
  }

  if (SAFE_CUSTOMER_STACK_ROUTES.has(active.rootName)) {
    if (active.rootName === 'CustomerTabs') {
      const tab = active.nestedTabName && CUSTOMER_TAB_ROUTES.has(active.nestedTabName)
        ? active.nestedTabName
        : 'CustomerHome'
      return { version: 1, savedAt: nowMs, accountId, ownerRoute: false, rootName: 'CustomerTabs', nestedTabName: tab }
    }
    return { version: 1, savedAt: nowMs, accountId, ownerRoute: false, rootName: active.rootName }
  }

  return null
}

export function isRestorableSnapshot(
  snapshot: PersistedNavigationSnapshot | null,
  context: { accountId: string | null; hasOwnerAccess: boolean; nowMs?: number },
): boolean {
  if (!snapshot || snapshot.version !== 1) return false
  const nowMs = context.nowMs ?? Date.now()
  if (!Number.isFinite(snapshot.savedAt) || nowMs - snapshot.savedAt > MAX_RESTORE_AGE_MS || nowMs < snapshot.savedAt - 60_000) {
    return false
  }
  if (snapshot.ownerRoute) {
    return Boolean(
      context.accountId
      && snapshot.accountId === context.accountId
      && context.hasOwnerAccess
      && SAFE_OWNER_STACK_ROUTES.has(snapshot.rootName),
    )
  }
  if (snapshot.accountId !== null && snapshot.accountId !== context.accountId) return false
  return SAFE_CUSTOMER_STACK_ROUTES.has(snapshot.rootName)
}

export async function saveNavigationSnapshot(state: NavigationState | undefined, accountId: string | null): Promise<void> {
  const snapshot = buildSafeNavigationSnapshot(state, accountId)
  if (!snapshot) return
  try {
    await AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot))
  } catch {
    // Ignore storage write errors so navigation never breaks.
  }
}

export async function loadNavigationSnapshot(): Promise<PersistedNavigationSnapshot | null> {
  try {
    const raw = await AsyncStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<PersistedNavigationSnapshot>
    if (
      parsed
      && parsed.version === 1
      && typeof parsed.savedAt === 'number'
      && typeof parsed.ownerRoute === 'boolean'
      && typeof parsed.rootName === 'string'
      && (parsed.accountId === null || typeof parsed.accountId === 'string')
    ) {
      return {
        version: 1,
        savedAt: parsed.savedAt,
        accountId: parsed.accountId,
        ownerRoute: parsed.ownerRoute,
        rootName: parsed.rootName,
        nestedTabName: typeof parsed.nestedTabName === 'string' ? parsed.nestedTabName : undefined,
      }
    }
    return null
  } catch {
    return null
  }
}

export async function clearNavigationSnapshot(): Promise<void> {
  try {
    await AsyncStorage.removeItem(STORAGE_KEY)
  } catch {
    // Ignore storage cleanup errors.
  }
}
