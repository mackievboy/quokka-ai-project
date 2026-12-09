import { ApiClientError } from '../../api/client.ts'
import type { PublicReadRequester } from '../../api/publicRead.ts'

export type PublicReadPreviewScenario =
  | 'success'
  | 'empty'
  | 'network'
  | 'timeout'
  | 'invalid-response'
  | 'not-found'
  | 'unavailable'
  | 'cursor-expired'

const STORE_IDS = [
  '10000000-0000-4000-8000-000000000001',
  '10000000-0000-4000-8000-000000000002',
  '10000000-0000-4000-8000-000000000003',
] as const

const stores = [
  {
    id: STORE_IDS[0], name: '미리보기 붕어빵 트럭', category: { code: 'preview-dessert', name: '가상 디저트' },
    thumbnail_url: `https://images.example.test/stores/${STORE_IDS[0]}/thumbnails/20000000-0000-4000-8000-000000000777`, is_open: true,
    display_location: { source: 'current_session', region: { code: 'preview-region-a', name: '가상 지역 A' }, place_name: '미리보기 광장', latitude: 37.5, longitude: 127 },
    distance_m: null,
  },
  {
    id: STORE_IDS[1], name: '미리보기 식사 트럭', category: { code: 'preview-meal', name: '가상 식사' },
    thumbnail_url: `https://images.example.test/stores/${STORE_IDS[1]}/thumbnails/20000000-0000-4000-8000-000000000777`, is_open: false,
    display_location: { source: 'base_region', region: { code: 'preview-region-b', name: '가상 지역 B' }, place_name: null, latitude: null, longitude: null },
    distance_m: 0,
  },
  {
    id: STORE_IDS[2], name: '미리보기 정보 대기 트럭', category: { code: 'preview-dessert', name: '가상 디저트' },
    thumbnail_url: null, is_open: null, display_location: null, distance_m: 420,
  },
] as const

const descriptions: Record<string, string | null> = {
  [STORE_IDS[0]]: 'Adapter로 변환한 가상 공개 매장 상세입니다.',
  [STORE_IDS[1]]: null,
  [STORE_IDS[2]]: '영업 정보가 없는 nullable 상태 확인용 가상 매장입니다.',
}

const menus = {
  [STORE_IDS[0]]: [
    { id: '30000000-0000-4000-8000-000000000001', store_id: STORE_IDS[0], name: '가격 미정 메뉴', price: null, currency: 'KRW', is_sold_out: false },
    { id: '30000000-0000-4000-8000-000000000002', store_id: STORE_IDS[0], name: '무료 시식', price: 0, currency: 'KRW', is_sold_out: false },
    { id: '30000000-0000-4000-8000-000000000003', store_id: STORE_IDS[0], name: '가상 붕어빵', price: 4_000, currency: 'KRW', is_sold_out: true },
  ],
  [STORE_IDS[1]]: [
    { id: '30000000-0000-4000-8000-000000000004', store_id: STORE_IDS[1], name: '가상 식사 메뉴', price: 7_500, currency: 'KRW', is_sold_out: false },
  ],
  [STORE_IDS[2]]: [],
} as const

function wait(milliseconds: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const cancel = () => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', cancel)
      reject(new ApiClientError('가상 요청이 취소되었습니다.', 'cancelled'))
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', cancel)
      resolve()
    }, milliseconds)
    signal?.addEventListener('abort', cancel, { once: true })
    if (signal?.aborted) cancel()
  })
}

function previewError(scenario: PublicReadPreviewScenario): ApiClientError | null {
  if (scenario === 'network') return new ApiClientError('가상 네트워크 오류입니다.', 'network')
  if (scenario === 'timeout') return new ApiClientError('가상 timeout입니다.', 'timeout')
  if (scenario === 'not-found') return new ApiClientError('가상 404입니다.', 'http', 404, 'STORE_NOT_FOUND')
  if (scenario === 'unavailable') return new ApiClientError('가상 503입니다.', 'http', 503, 'SERVICE_UNAVAILABLE')
  return null
}

function detailFor(storeId: string) {
  const store = stores.find((item) => item.id === storeId)
  if (!store) throw new ApiClientError('가상 404입니다.', 'http', 404, 'STORE_NOT_FOUND')
  const hasSessions = store.id === STORE_IDS[0]
  return {
    item: {
      ...store,
      description: descriptions[store.id],
      current_session: hasSessions ? {
        id: '20000000-0000-4000-8000-000000000001', store_id: store.id,
        start_at: '2026-12-02T03:00:00Z', end_at: '2026-12-02T09:00:00Z',
        region: { code: 'preview-region-a', name: '가상 지역 A' }, place_name: '미리보기 광장', latitude: 37.5, longitude: 127,
      } : null,
      next_session: hasSessions ? {
        id: '20000000-0000-4000-8000-000000000002', store_id: store.id,
        start_at: '2026-12-05T04:00:00+09:00', end_at: '2026-12-05T10:00:00+09:00',
        region: { code: 'preview-region-b', name: '가상 지역 B' }, place_name: null, latitude: 37.51, longitude: 127.01,
      } : null,
    },
  }
}

export function createPublicReadPreviewRequester(scenario: PublicReadPreviewScenario, signal?: AbortSignal): PublicReadRequester {
  let rejectedStoreCursor = false
  let rejectedMenuCursor = false

  return async (path) => {
    const url = new URL(`https://preview.invalid${path}`)
    const q = url.searchParams.get('q') ?? ''
    await wait(q === '느린 검색' ? 180 : q === '최신 검색' ? 10 : 35, signal)

    const error = previewError(scenario)
    if (error) throw error
    if (scenario === 'invalid-response') return { items: 'invalid', next_cursor: null }

    const menuMatch = url.pathname.match(/^\/stores\/([^/]+)\/menus$/)
    if (menuMatch) {
      const storeId = menuMatch[1]
      if (!STORE_IDS.includes(storeId as typeof STORE_IDS[number])) throw new ApiClientError('가상 404입니다.', 'http', 404, 'STORE_NOT_FOUND')
      const cursor = url.searchParams.get('cursor')
      if (scenario === 'cursor-expired' && cursor && !rejectedMenuCursor) {
        rejectedMenuCursor = true
        throw new ApiClientError('가상 만료 cursor입니다.', 'http', 400, 'INVALID_CURSOR', ['cursor'])
      }
      const allMenus = menus[storeId as keyof typeof menus]
      const start = cursor === 'preview-menu-page-2' ? 2 : 0
      const items = allMenus.slice(start, start + 2)
      return { items, next_cursor: start === 0 && allMenus.length > 2 ? 'preview-menu-page-2' : null }
    }

    const detailMatch = url.pathname.match(/^\/stores\/([^/]+)$/)
    const detailStoreId = detailMatch?.[1]
    if (detailStoreId) return detailFor(detailStoreId)

    if (url.pathname !== '/stores') return { unexpected: true }
    if (scenario === 'empty') return { items: [], next_cursor: null }

    const cursor = url.searchParams.get('cursor')
    if (scenario === 'cursor-expired' && cursor && !rejectedStoreCursor) {
      rejectedStoreCursor = true
      throw new ApiClientError('가상 만료 cursor입니다.', 'http', 400, 'INVALID_CURSOR', ['cursor'])
    }

    const category = url.searchParams.get('category')
    const effectiveQuery = q === '느린 검색' || q === '최신 검색' ? '' : q.toLocaleLowerCase('ko-KR')
    const filtered = stores.filter((store) => {
      const matchesQuery = !effectiveQuery || store.name.toLocaleLowerCase('ko-KR').includes(effectiveQuery)
      return matchesQuery && (!category || store.category.code === category)
    })
    const pageStart = cursor === 'preview-page-2' ? 2 : 0
    const items = filtered.slice(pageStart, pageStart + 2)
    const nextCursor = pageStart === 0 && filtered.length > 2 ? 'preview-page-2' : null
    return { items, next_cursor: nextCursor }
  }
}

export const publicReadPreviewCategories = [
  { code: '', name: '전체 가상 응답' },
  { code: 'preview-dessert', name: '가상 디저트' },
  { code: 'preview-meal', name: '가상 식사' },
] as const
