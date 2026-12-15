export type LocationSearchKind = 'address' | 'keyword'

export interface LocationSearchItem {
  name: string
  address: string
  latitude: number
  longitude: number
}

export interface LocationSearchPage {
  items: LocationSearchItem[]
  next_page: number | null
}

export type LocationSearchRequest = (query: string, kind: LocationSearchKind, page: number, signal: AbortSignal) => Promise<LocationSearchPage>
export const LOCATION_SEARCH_PAGE_SIZE = 10

export function validateLocationSearchQuery(value: string): { query: string; error: string | null } {
  const query = value.trim()
  const points = Array.from(query)
  if (points.length === 0) return { query, error: '검색어를 입력해 주세요.' }
  if (points.length > 100) return { query, error: '검색어는 100자 이내로 입력해 주세요.' }
  let bytes = 0
  for (const point of points) {
    const code = point.codePointAt(0)!
    if (code < 32 || (code >= 127 && code <= 159) || (code >= 0xd800 && code <= 0xdfff)) {
      return { query, error: '검색어에 사용할 수 없는 문자가 있습니다.' }
    }
    bytes += code <= 0x7f ? 1 : code <= 0x7ff ? 2 : code <= 0xffff ? 3 : 4
  }
  if (bytes > 400) return { query, error: '검색어는 UTF-8 기준 400바이트 이내로 입력해 주세요.' }
  return { query, error: null }
}

export function createLocationSearchGuard() {
  let generation = 0
  let controller: AbortController | null = null
  return {
    cancel() { generation += 1; controller?.abort(); controller = null },
    start() {
      controller?.abort()
      controller = new AbortController()
      const token = ++generation
      return { signal: controller.signal, isCurrent: () => generation === token && !controller?.signal.aborted }
    },
  }
}

function validDisplayText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0 && Array.from(value).length <= 200
    && !/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]/u.test(value)
}

export function hasValidLocationCoordinates(item: unknown): item is LocationSearchItem {
  if (item === null || typeof item !== 'object') return false
  const candidate = item as Partial<LocationSearchItem>
  return validDisplayText(candidate.name) && validDisplayText(candidate.address)
    && typeof candidate.latitude === 'number' && Number.isFinite(candidate.latitude) && Math.abs(candidate.latitude) <= 90
    && typeof candidate.longitude === 'number' && Number.isFinite(candidate.longitude) && Math.abs(candidate.longitude) <= 180
}

export function parseLocationSearchPage(value: unknown, page: number): LocationSearchPage {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new Error('invalid-location-page')
  const candidate = value as Partial<LocationSearchPage>
  const nextPage: unknown = candidate.next_page
  if (!Array.isArray(candidate.items) || candidate.items.length > LOCATION_SEARCH_PAGE_SIZE
    || !candidate.items.every(hasValidLocationCoordinates)
    || (candidate.items.length === 0 && nextPage !== null)
    || (nextPage !== null && (typeof nextPage !== 'number' || !Number.isInteger(nextPage) || nextPage <= page))) {
    throw new Error('invalid-location-page')
  }
  return { items: candidate.items, next_page: nextPage }
}

// 지도 동선 확인 전용 예시. 공개 매장 데이터나 영업 위치와 결합하지 않습니다.
const examples: LocationSearchItem[] = [
  { name: '성수동', address: '서울특별시 성동구 성수동1가', latitude: 37.5437, longitude: 127.0438 },
  { name: '성수역', address: '서울특별시 성동구 성수이로 100', latitude: 37.5446, longitude: 127.0559 },
  { name: '서울숲', address: '서울특별시 성동구 뚝섬로 273', latitude: 37.5445, longitude: 127.0374 },
  { name: '강남역', address: '서울특별시 강남구 강남대로 396', latitude: 37.4979, longitude: 127.0276 },
  { name: '홍대입구역', address: '서울특별시 마포구 양화로 160', latitude: 37.5572, longitude: 126.9254 },
  ...Array.from({ length: 7 }, (_, index) => ({
    name: `지도 QA 예시 ${index + 1}`,
    address: `서울특별시 Mock 검색 위치 ${index + 1}`,
    latitude: 37.5 + index * 0.001,
    longitude: 127.0 + index * 0.001,
  })),
]

export async function searchMockLocations(query: string, kind: LocationSearchKind, page: number, signal: AbortSignal): Promise<LocationSearchPage> {
  await new Promise<void>((resolve, reject) => {
    if (signal.aborted) { reject(new Error('cancelled')); return }
    const timer = setTimeout(() => { signal.removeEventListener('abort', cancel); resolve() }, 120)
    const cancel = () => { clearTimeout(timer); reject(new Error('cancelled')) }
    signal.addEventListener('abort', cancel, { once: true })
  })
  const matched = examples.filter((item) => (kind === 'address' ? item.address : `${item.name} ${item.address}`).includes(query.trim()))
  const start = (page - 1) * LOCATION_SEARCH_PAGE_SIZE
  return { items: matched.slice(start, start + LOCATION_SEARCH_PAGE_SIZE), next_page: start + LOCATION_SEARCH_PAGE_SIZE < matched.length ? page + 1 : null }
}
