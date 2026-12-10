import type { PublicStoreSearchQuery } from '../../api/publicRead.ts'
import type { PublicStoreListItem } from '../../api/publicReadModels.ts'

export interface PublicReadPageRequest {
  token: number
  query: PublicStoreSearchQuery
}

export interface PublicReadRequestCoordinator {
  beginSearch(query: PublicStoreSearchQuery): PublicReadPageRequest
  beginNextPage(): PublicReadPageRequest | null
  acceptPage(token: number, nextCursor: string | null): boolean
  finishNextPage(token: number): void
  invalidate(): void
  isCurrent(token: number): boolean
  currentQuery(): PublicStoreSearchQuery
  currentCursor(): string | null
}

function firstPageQuery(query: PublicStoreSearchQuery): PublicStoreSearchQuery {
  const { cursor: _discarded, ...withoutCursor } = query
  return { ...withoutCursor }
}

export function createPublicReadRequestCoordinator(
  initialQuery: PublicStoreSearchQuery = {},
): PublicReadRequestCoordinator {
  let generation = 0
  let nextPagePending = false
  let appliedQuery = firstPageQuery(initialQuery)
  let nextCursor: string | null = null

  return {
    beginSearch(query) {
      generation += 1
      nextPagePending = false
      appliedQuery = firstPageQuery(query)
      nextCursor = null
      return { token: generation, query: { ...appliedQuery } }
    },
    beginNextPage() {
      if (nextPagePending || nextCursor === null) return null
      nextPagePending = true
      return { token: generation, query: { ...appliedQuery, cursor: nextCursor } }
    },
    acceptPage(token, cursor) {
      if (token !== generation) return false
      nextCursor = cursor
      return true
    },
    finishNextPage(token) {
      if (token === generation) nextPagePending = false
    },
    invalidate() {
      generation += 1
      nextPagePending = false
      nextCursor = null
    },
    isCurrent(token) {
      return token === generation
    },
    currentQuery() {
      return { ...appliedQuery }
    },
    currentCursor() {
      return nextCursor
    },
  }
}

export interface RecoveredSelection {
  selectedId: string | null
  shouldClearDetail: boolean
  shouldReloadDetail: boolean
}

export interface PublicReadDetailRequest {
  token: number
  storeId: string
}

export interface PublicReadDetailRequestCoordinator {
  begin(storeId: string): PublicReadDetailRequest
  invalidate(): void
  isCurrent(token: number): boolean
}

export interface PublicReadMenuPageRequest {
  token: number
  storeId: string
  cursor?: string
}

export interface PublicReadMenuRequestCoordinator {
  beginStore(storeId: string): PublicReadMenuPageRequest
  beginNextPage(): PublicReadMenuPageRequest | null
  acceptPage(token: number, storeId: string, nextCursor: string | null): boolean
  finishNextPage(token: number): void
  invalidate(): void
  isCurrent(token: number, storeId: string): boolean
  currentStoreId(): string | null
  currentCursor(): string | null
}

export interface PublicReadRecoveredSelectionResetActions {
  abortRequests(): void
  clearState(): void
  detailCoordinator: Pick<PublicReadDetailRequestCoordinator, 'invalidate'>
  menuCoordinator: Pick<PublicReadMenuRequestCoordinator, 'invalidate'>
}

export function createPublicReadDetailRequestCoordinator(): PublicReadDetailRequestCoordinator {
  let generation = 0

  return {
    begin(storeId) {
      generation += 1
      return { token: generation, storeId }
    },
    invalidate() {
      generation += 1
    },
    isCurrent(token) {
      return token === generation
    },
  }
}

export function createPublicReadMenuRequestCoordinator(): PublicReadMenuRequestCoordinator {
  let generation = 0
  let storeId: string | null = null
  let nextCursor: string | null = null
  let nextPagePending = false

  return {
    beginStore(nextStoreId) {
      generation += 1
      storeId = nextStoreId
      nextCursor = null
      nextPagePending = false
      return { token: generation, storeId: nextStoreId }
    },
    beginNextPage() {
      if (storeId === null || nextCursor === null || nextPagePending) return null
      nextPagePending = true
      return { token: generation, storeId, cursor: nextCursor }
    },
    acceptPage(token, requestStoreId, cursor) {
      if (token !== generation || requestStoreId !== storeId) return false
      nextCursor = cursor
      return true
    },
    finishNextPage(token) {
      if (token === generation) nextPagePending = false
    },
    invalidate() {
      generation += 1
      storeId = null
      nextCursor = null
      nextPagePending = false
    },
    isCurrent(token, requestStoreId) {
      return token === generation && requestStoreId === storeId
    },
    currentStoreId() {
      return storeId
    },
    currentCursor() {
      return nextCursor
    },
  }
}

export function resetPublicReadSelectionAfterCursorRecovery({
  abortRequests,
  clearState,
  detailCoordinator,
  menuCoordinator,
}: PublicReadRecoveredSelectionResetActions) {
  // Abort first so an in-flight response cannot complete between state cleanup
  // and generation invalidation. Tokens still provide the final stale-write guard.
  abortRequests()
  detailCoordinator.invalidate()
  menuCoordinator.invalidate()
  clearState()
}

export function reconcileRecoveredSelection(
  selectedId: string | null,
  items: readonly PublicStoreListItem[],
): RecoveredSelection {
  if (selectedId !== null && items.some((item) => item.id === selectedId)) {
    return { selectedId, shouldClearDetail: false, shouldReloadDetail: false }
  }
  const firstId = items[0]?.id ?? null
  return { selectedId: firstId, shouldClearDetail: true, shouldReloadDetail: firstId !== null }
}

export function appendUniquePublicStores<T extends Pick<PublicStoreListItem, 'id'>>(
  current: readonly T[],
  incoming: readonly T[],
) {
  const seen = new Set(current.map((item) => item.id))
  return [...current, ...incoming.filter((item) => !seen.has(item.id))]
}

export function publicOpenStatus(value: boolean | null) {
  if (value === true) return '영업 중'
  if (value === false) return '영업 종료'
  return '영업 정보 없음'
}

export function publicDistance(value: number | null) {
  return value === null ? null : `${value.toLocaleString('ko-KR')}m`
}

export function publicPrice(value: number | null) {
  return value === null ? '가격 정보 없음' : `${value.toLocaleString('ko-KR')}원`
}

export function publicSessionTime(value: string) {
  return value.replace('T', ' ').replace(/Z$/, ' UTC')
}
