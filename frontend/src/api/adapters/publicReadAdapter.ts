import type {
  PublicCategoryDto,
  PublicDisplayLocationDto,
  PublicMenuDto,
  PublicMenuPageDto,
  PublicPageDto,
  PublicRegionDto,
  PublicSessionDto,
  PublicStoreDetailDto,
  PublicStoreDetailResponseDto,
  PublicStorePageDto,
  PublicStoreSummaryDto,
} from '../dto/publicRead'
import type {
  PublicBusinessSession,
  PublicCategory,
  PublicLocation,
  PublicMenuItem,
  PublicPage,
  PublicRegion,
  PublicStoreDetail,
  PublicStoreListItem,
} from '../publicReadModels'

type UnknownRecord = Record<string, unknown>

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const CODE_PATTERN = /^[a-z0-9][a-z0-9_-]*$/
const AWARE_DATETIME_PATTERN = /(?:Z|[+-]\d{2}:\d{2})$/i
const CURSOR_MAX_LENGTH = 2048

export class InvalidPublicReadResponse extends Error {
  constructor() {
    super('공개 조회 응답 형식이 올바르지 않습니다.')
    this.name = 'InvalidPublicReadResponse'
  }
}

function invalid(): never {
  throw new InvalidPublicReadResponse()
}

function record(value: unknown): UnknownRecord {
  if (!value || typeof value !== 'object' || Array.isArray(value)) invalid()
  return value as UnknownRecord
}

function exactKeys(value: UnknownRecord, keys: readonly string[]) {
  const actual = Object.keys(value).sort()
  const expected = [...keys].sort()
  if (actual.length !== expected.length || actual.some((key, index) => key !== expected[index])) invalid()
}

function stringValue(value: unknown, minimum: number, maximum: number) {
  if (typeof value !== 'string') invalid()
  let length = 0
  for (const _codePoint of value) {
    length += 1
    if (length > maximum) invalid()
  }
  if (length < minimum) invalid()
  return value
}

function normalizedText(value: unknown, maximum: number) {
  const parsed = stringValue(value, 1, maximum)
  if (parsed !== parsed.normalize('NFC').trim()) invalid()
  return parsed
}

function nullableNormalizedText(value: unknown, maximum: number) {
  return value === null ? null : normalizedText(value, maximum)
}

function uuid(value: unknown) {
  const parsed = stringValue(value, 36, 36)
  if (!UUID_PATTERN.test(parsed)) invalid()
  return parsed.toLowerCase()
}

function code(value: unknown) {
  const parsed = stringValue(value, 1, 64)
  if (!CODE_PATTERN.test(parsed)) invalid()
  return parsed
}

function nullableBoolean(value: unknown) {
  if (value !== null && typeof value !== 'boolean') invalid()
  return value
}

function booleanValue(value: unknown) {
  if (typeof value !== 'boolean') invalid()
  return value
}

function nullableInteger(value: unknown, maximum?: number) {
  if (value === null) return null
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0 || (maximum !== undefined && value > maximum)) invalid()
  return value
}

function nullableCoordinate(value: unknown, minimum: number, maximum: number) {
  if (value === null) return null
  if (typeof value !== 'number' || !Number.isFinite(value) || value < minimum || value > maximum) invalid()
  return value
}

function coordinates(value: UnknownRecord) {
  const latitude = nullableCoordinate(value.latitude, -90, 90)
  const longitude = nullableCoordinate(value.longitude, -180, 180)
  if ((latitude === null) !== (longitude === null)) invalid()
  return { latitude, longitude }
}

function awareDatetime(value: unknown) {
  const parsed = stringValue(value, 1, 100)
  if (!AWARE_DATETIME_PATTERN.test(parsed) || !Number.isFinite(Date.parse(parsed))) invalid()
  return parsed
}

function category(value: unknown): PublicCategoryDto {
  const parsed = record(value)
  exactKeys(parsed, ['code', 'name'])
  return { code: code(parsed.code), name: normalizedText(parsed.name, 100) }
}

function region(value: unknown): PublicRegionDto {
  const parsed = record(value)
  exactKeys(parsed, ['code', 'name'])
  return { code: code(parsed.code), name: normalizedText(parsed.name, 100) }
}

function nullableRegion(value: unknown) {
  return value === null ? null : region(value)
}

function displayLocation(value: unknown): PublicDisplayLocationDto {
  const parsed = record(value)
  exactKeys(parsed, ['source', 'region', 'place_name', 'latitude', 'longitude'])
  if (parsed.source !== 'current_session' && parsed.source !== 'next_session' && parsed.source !== 'base_region') invalid()
  const pair = coordinates(parsed)
  if (parsed.source === 'base_region' && pair.latitude !== null) invalid()
  return {
    source: parsed.source,
    region: nullableRegion(parsed.region),
    place_name: nullableNormalizedText(parsed.place_name, 200),
    ...pair,
  }
}

function nullableDisplayLocation(value: unknown) {
  return value === null ? null : displayLocation(value)
}

function session(value: unknown): PublicSessionDto {
  const parsed = record(value)
  exactKeys(parsed, ['id', 'store_id', 'start_at', 'end_at', 'region', 'place_name', 'latitude', 'longitude'])
  const pair = coordinates(parsed)
  const startAt = awareDatetime(parsed.start_at)
  const endAt = awareDatetime(parsed.end_at)
  if (Date.parse(endAt) <= Date.parse(startAt)) invalid()
  return {
    id: uuid(parsed.id),
    store_id: uuid(parsed.store_id),
    start_at: startAt,
    end_at: endAt,
    region: nullableRegion(parsed.region),
    place_name: nullableNormalizedText(parsed.place_name, 200),
    ...pair,
  }
}

function nullableSession(value: unknown) {
  return value === null ? null : session(value)
}

function thumbnailUrl(value: unknown, storeId: string): string | null {
  if (value === null) return null
  const raw = stringValue(value, 1, 2048)
  if (raw !== raw.trim() || /[\u0000-\u0020\u007f\\]/u.test(raw)) invalid()
  // https:// 뒤에 authority가 바로 오는 절대 URL만 허용하고 빈 ?/# 구분자도 차단합니다.
  if (!/^https:\/\/[^/\\]/u.test(raw) || raw.includes('?') || raw.includes('#')) invalid()
  let parsed: URL
  try {
    parsed = new URL(raw)
  } catch {
    return invalid()
  }
  const pathStart = raw.indexOf('/', 'https://'.length)
  if (pathStart === -1 || raw.slice(pathStart) !== parsed.pathname) invalid()
  const prefix = `/stores/${storeId}/thumbnails/`
  if (parsed.protocol !== 'https:' || !parsed.hostname || parsed.username || parsed.password
    || parsed.search || parsed.hash || !parsed.pathname.startsWith(prefix)) invalid()
  const assetId = parsed.pathname.slice(prefix.length)
  if (!UUID_PATTERN.test(assetId) || assetId !== assetId.toLowerCase()) invalid()
  return raw
}

function storeSummary(value: unknown): PublicStoreSummaryDto {
  const parsed = record(value)
  exactKeys(parsed, ['id', 'name', 'category', 'thumbnail_url', 'is_open', 'display_location', 'distance_m'])
  const id = uuid(parsed.id)
  return {
    id,
    name: normalizedText(parsed.name, 100),
    category: category(parsed.category),
    thumbnail_url: thumbnailUrl(parsed.thumbnail_url, id),
    is_open: nullableBoolean(parsed.is_open),
    display_location: nullableDisplayLocation(parsed.display_location),
    distance_m: nullableInteger(parsed.distance_m),
  }
}

function storeDetail(value: unknown): PublicStoreDetailDto {
  const parsed = record(value)
  exactKeys(parsed, [
    'id', 'name', 'category', 'thumbnail_url', 'is_open', 'display_location', 'distance_m',
    'description', 'current_session', 'next_session',
  ])
  const summary = storeSummary({
    id: parsed.id,
    name: parsed.name,
    category: parsed.category,
    thumbnail_url: parsed.thumbnail_url,
    is_open: parsed.is_open,
    display_location: parsed.display_location,
    distance_m: parsed.distance_m,
  })
  const currentSession = nullableSession(parsed.current_session)
  const nextSession = nullableSession(parsed.next_session)
  if (currentSession?.store_id !== undefined && currentSession.store_id !== summary.id) invalid()
  if (nextSession?.store_id !== undefined && nextSession.store_id !== summary.id) invalid()
  return {
    ...summary,
    description: nullableNormalizedText(parsed.description, 2000),
    current_session: currentSession,
    next_session: nextSession,
  }
}

function menu(value: unknown): PublicMenuDto {
  const parsed = record(value)
  exactKeys(parsed, ['id', 'store_id', 'name', 'price', 'currency', 'is_sold_out'])
  if (parsed.currency !== 'KRW') invalid()
  return {
    id: uuid(parsed.id),
    store_id: uuid(parsed.store_id),
    name: normalizedText(parsed.name, 100),
    price: nullableInteger(parsed.price, 100_000_000),
    currency: 'KRW',
    is_sold_out: booleanValue(parsed.is_sold_out),
  }
}

function page<T>(value: unknown, itemParser: (item: unknown) => T): PublicPageDto<T> {
  const parsed = record(value)
  exactKeys(parsed, ['items', 'next_cursor'])
  if (!Array.isArray(parsed.items)) invalid()
  if (parsed.items.length > 100) invalid()
  const nextCursor = parsed.next_cursor === null ? null : stringValue(parsed.next_cursor, 1, CURSOR_MAX_LENGTH)
  return { items: parsed.items.map(itemParser), next_cursor: nextCursor }
}

function uniqueIds<T extends { id: string }>(value: PublicPageDto<T>): PublicPageDto<T> {
  const ids = new Set(value.items.map((item) => item.id))
  if (ids.size !== value.items.length) invalid()
  return value
}

export function parsePublicStorePage(value: unknown): PublicStorePageDto {
  return uniqueIds(page(value, storeSummary))
}

export function parsePublicStoreDetail(value: unknown): PublicStoreDetailResponseDto {
  const parsed = record(value)
  exactKeys(parsed, ['item'])
  return { item: storeDetail(parsed.item) }
}

export function parsePublicMenuPage(value: unknown): PublicMenuPageDto {
  return uniqueIds(page(value, menu))
}

function adaptCategory(value: PublicCategoryDto): PublicCategory {
  return { code: value.code, name: value.name }
}

function adaptRegion(value: PublicRegionDto | null): PublicRegion | null {
  return value ? { code: value.code, name: value.name } : null
}

function adaptLocation(value: PublicDisplayLocationDto | null): PublicLocation | null {
  if (!value) return null
  const sources = {
    current_session: 'current-session',
    next_session: 'next-session',
    base_region: 'base-region',
  } as const
  return {
    source: sources[value.source],
    region: adaptRegion(value.region),
    placeName: value.place_name,
    latitude: value.latitude,
    longitude: value.longitude,
  }
}

function adaptSession(value: PublicSessionDto | null): PublicBusinessSession | null {
  return value ? {
    id: value.id,
    storeId: value.store_id,
    startAt: value.start_at,
    endAt: value.end_at,
    region: adaptRegion(value.region),
    placeName: value.place_name,
    latitude: value.latitude,
    longitude: value.longitude,
  } : null
}

export function adaptPublicStoreSummary(value: PublicStoreSummaryDto): PublicStoreListItem {
  return {
    id: value.id,
    name: value.name,
    category: adaptCategory(value.category),
    imageUrl: value.thumbnail_url,
    isOpen: value.is_open,
    displayLocation: adaptLocation(value.display_location),
    distanceM: value.distance_m,
  }
}

export function adaptPublicStorePage(value: PublicStorePageDto): PublicPage<PublicStoreListItem> {
  return { items: value.items.map(adaptPublicStoreSummary), nextCursor: value.next_cursor }
}

export function adaptPublicStoreDetail(value: PublicStoreDetailResponseDto): PublicStoreDetail {
  return {
    ...adaptPublicStoreSummary(value.item),
    description: value.item.description,
    currentSession: adaptSession(value.item.current_session),
    nextSession: adaptSession(value.item.next_session),
  }
}

export function adaptPublicMenu(value: PublicMenuDto): PublicMenuItem {
  return {
    id: value.id,
    storeId: value.store_id,
    name: value.name,
    price: value.price,
    currency: value.currency,
    isSoldOut: value.is_sold_out,
  }
}

export function adaptPublicMenuPage(value: PublicMenuPageDto): PublicPage<PublicMenuItem> {
  return { items: value.items.map(adaptPublicMenu), nextCursor: value.next_cursor }
}
