import type { PublicStoreListItem } from '../../api/publicReadModels.ts'

export interface PublicReadRequestCoordinator {
  beginSearch(): number
  beginNextPage(): number | null
  finishNextPage(token: number): void
  invalidate(): void
  isCurrent(token: number): boolean
}

export function createPublicReadRequestCoordinator(): PublicReadRequestCoordinator {
  let generation = 0
  let nextPagePending = false

  return {
    beginSearch() {
      generation += 1
      nextPagePending = false
      return generation
    },
    beginNextPage() {
      if (nextPagePending) return null
      nextPagePending = true
      return generation
    },
    finishNextPage(token) {
      if (token === generation) nextPagePending = false
    },
    invalidate() {
      generation += 1
      nextPagePending = false
    },
    isCurrent(token) {
      return token === generation
    },
  }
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
