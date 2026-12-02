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

export function appendUniquePublicStores(
  current: readonly PublicStoreListItem[],
  incoming: readonly PublicStoreListItem[],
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
