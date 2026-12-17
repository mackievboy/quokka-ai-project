import {
  readAuthenticatedApiBaseUrl,
  requestAuthenticatedAsset,
  requestAuthenticatedJson,
  requestAuthenticatedNoContent,
  type AuthenticatedRequester,
  type AuthenticatedRequestOptions,
  type AuthenticatedResponse,
} from './authenticatedClient.ts'
import { ApiClientError, requestJson } from './client.ts'

export const OWNER_SOURCE_JPEG_MAX_BYTES = 10 * 1024 * 1024
/** Dedicated timeout for raw JPEG binary uploads only (leaves global OWNER_API_TIMEOUT_MS untouched). */
export const OWNER_SOURCE_JPEG_UPLOAD_TIMEOUT_MS = 60_000

export type OwnerSourceAssetImageSource =
  | { uri: string }
  | {
      uri: string
      headers: {
        Authorization: string
        'Cache-Control': 'no-store'
      }
      cache: 'reload'
    }
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u
const CODE = /^[a-z0-9][a-z0-9_-]{0,63}$/u
const SHA256 = /^[0-9a-f]{64}$/u
const KEY = /^[A-Za-z0-9._:-]{16,128}$/u
const UTC_ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]00:00)$/u
const MAX_MENU_PRICE = 100_000_000
const MAX_DISPLAY_ORDER = 9_007_199_254_740_991

export type ManagedSessionStatus = 'draft' | 'confirmed' | 'cancelled'
export type SourceAssetState = 'pending' | 'completed'
export type PublicRegionLevel = 'sido' | 'sigungu'

export interface ManagedStore {
  id: string
  name: string
  description: string | null
  categoryCode: string
  baseRegionCode: string | null
  thumbnailAssetId: string | null
  photoAssetId: string | null
  isPublic: boolean
  isPublicEligible: boolean
  createdAt: string
  updatedAt: string
}

export interface ManagedMenu {
  id: string
  storeId: string
  name: string
  price: number | null
  currency: 'KRW'
  isSelling: boolean
  isSoldOut: boolean
  isPublic: boolean
  displayOrder: number
  description: string | null
  isFeatured: boolean
  imageAssetId: string | null
  adSelectable: boolean
  createdAt: string
  updatedAt: string
}

export interface ManagedMenuPage {
  items: ManagedMenu[]
  nextAfter: string | null
}

export interface ManagedSession {
  id: string
  storeId: string
  startAt: string
  endAt: string
  earlyEndAt: string | null
  status: ManagedSessionStatus
  isClosedAll: boolean
  isPublic: boolean
  regionCode: string | null
  placeName: string | null
  latitude: number | null
  longitude: number | null
  adSelectable: boolean
  createdAt: string
  updatedAt: string
}

export interface ManagedSessionPage {
  items: ManagedSession[]
  nextAfter: string | null
}

export interface OwnerSourceAsset {
  id: string
  storeId: string
  state: SourceAssetState
  contentType: 'image/jpeg'
  byteLength: number
  width: number
  height: number
  sha256: string
  createdAt: string
  updatedAt: string
}

export interface OwnerResourceCreation<T> {
  item: T
  replayed: boolean
  status: 200 | 201
}

export interface PublicCategoryItem {
  code: string
  name: string
}

export interface PublicCategoryPage {
  items: PublicCategoryItem[]
  nextAfter: string | null
}

export interface PublicRegionItem {
  code: string
  name: string
  level: PublicRegionLevel
  parentCode: string | null
}

export interface PublicRegionPage {
  items: PublicRegionItem[]
  nextAfter: string | null
}

export interface ManagedStorePatchInput {
  name?: string
  description?: string | null
  categoryCode?: string
  baseRegionCode?: string | null
  photoAssetId?: string | null
  isPublic?: boolean
  expectedUpdatedAt?: string | null
}

export interface ManagedMenuCreateInput {
  name: string
  price?: number | null
  isSelling?: boolean
  isSoldOut?: boolean
  isPublic?: boolean
  displayOrder?: number
  description?: string | null
  isFeatured?: boolean
  imageAssetId?: string | null
}

export interface ManagedMenuPatchInput {
  name?: string
  price?: number | null
  isSelling?: boolean
  isSoldOut?: boolean
  isPublic?: boolean
  displayOrder?: number
  description?: string | null
  isFeatured?: boolean
  imageAssetId?: string | null
  expectedUpdatedAt?: string | null
}

export interface ManagedSessionCreateInput {
  startAt: string
  endAt: string
  earlyEndAt?: string | null
  status?: ManagedSessionStatus
  isClosedAll?: boolean
  isPublic?: boolean
  regionCode?: string | null
  placeName?: string | null
  latitude?: number | null
  longitude?: number | null
}

export interface ManagedSessionPatchInput {
  startAt?: string
  endAt?: string
  earlyEndAt?: string | null
  status?: ManagedSessionStatus
  isClosedAll?: boolean
  isPublic?: boolean
  regionCode?: string | null
  placeName?: string | null
  latitude?: number | null
  longitude?: number | null
  expectedUpdatedAt?: string | null
}

export type OwnerManagementErrorKind =
  | 'cancelled'
  | 'auth'
  | 'forbidden'
  | 'not-found'
  | 'conflict'
  | 'validation'
  | 'busy'
  | 'unavailable'
  | 'network'
  | 'configuration'
  | 'invalid-response'
  | 'error'

export interface OwnerManagementFailure {
  kind: OwnerManagementErrorKind
  httpStatus?: number
  backendCode?: string
  fields: readonly string[]
  message: string
}

export type RawJpegValidationResult =
  | { ok: true; byteLength: number }
  | { ok: false; code: 'EMPTY' | 'TOO_LARGE' | 'PNG_UNSUPPORTED' | 'NOT_JPEG'; message: string }

export type NoContentRequester = (
  path: `/${string}`,
  options: AuthenticatedRequestOptions,
) => Promise<AuthenticatedResponse<void>>

export type PublicCatalogRequester = <T>(
  path: `/${string}`,
  options?: { signal?: AbortSignal },
) => Promise<T>

function fail(message = '점주 관리 API 응답 형식이 올바르지 않습니다.'): never {
  throw new ApiClientError(message, 'invalid-response')
}

function record(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function exactKeys(value: Record<string, unknown>, expected: readonly string[]) {
  return Object.keys(value).length === expected.length && expected.every(key => key in value)
}

function uuid(value: unknown): string {
  if (typeof value !== 'string' || !UUID.test(value)) fail()
  return value
}

function nullableUuid(value: unknown): string | null {
  return value === null ? null : uuid(value)
}

function codeValue(value: unknown): string {
  if (typeof value !== 'string' || !CODE.test(value)) fail()
  return value
}

function nullableCodeValue(value: unknown): string | null {
  return value === null ? null : codeValue(value)
}

function text(value: unknown, max: number, allowMultiline = false): string {
  if (typeof value !== 'string' || !value || value !== value.trim() || value.length > max) fail()
  for (const ch of value) {
    const code = ch.charCodeAt(0)
    if ((code < 32 && !(allowMultiline && ch === '\n')) || (code >= 127 && code <= 159) || (code >= 0xD800 && code <= 0xDFFF)) {
      fail()
    }
  }
  return value
}

function nullableText(value: unknown, max: number, allowMultiline = false): string | null {
  return value === null ? null : text(value, max, allowMultiline)
}

function utcTime(value: unknown): string {
  if (typeof value !== 'string' || value.length > 64 || !UTC_ISO_TIME.test(value) || !Number.isFinite(Date.parse(value))) fail()
  return value
}

function nullableUtcTime(value: unknown): string | null {
  return value === null ? null : utcTime(value)
}

function cleanInputText(value: string | null | undefined, max: number, allowMultiline = false): string | null | undefined {
  if (value === undefined) return undefined
  if (value === null) return null
  const normalized = value.normalize('NFC').trim()
  if (normalized.length > max) throw new TypeError('input text length')
  for (const ch of normalized) {
    const code = ch.charCodeAt(0)
    if ((code < 32 && !(allowMultiline && ch === '\n')) || (code >= 127 && code <= 159) || (code >= 0xD800 && code <= 0xDFFF)) {
      throw new TypeError('input control char')
    }
  }
  return normalized || null
}

function assertTimezoneIso(value: string, label: string): string {
  const trimmed = value.trim()
  if (!trimmed || trimmed.length > 64 || !/(?:Z|[+-]\d{2}:\d{2})$/u.test(trimmed) || !Number.isFinite(Date.parse(trimmed))) {
    throw new TypeError(label)
  }
  return trimmed
}

function assertStoreId(storeId: string): `/${string}` {
  if (!UUID.test(storeId)) throw new TypeError('storeId')
  return `/owner/stores/${storeId}`
}

function assertIdempotencyKey(idempotencyKey: string): string {
  if (!KEY.test(idempotencyKey)) throw new TypeError('idempotencyKey')
  return idempotencyKey
}

/**
 * Raw JPEG validation executed BEFORE sending network requests.
 * Rejects empty files, > 10 MiB payloads, PNG files (excluded from real upload v1),
 * and any payload lacking the JPEG SOI header (FF D8 FF).
 */
export function validateRawJpegBytes(bytes: Uint8Array, mimeHint?: string | null): RawJpegValidationResult {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 4) {
    return { ok: false, code: 'EMPTY', message: '유효한 원본 JPEG 파일을 선택해 주세요.' }
  }
  if (bytes.byteLength > OWNER_SOURCE_JPEG_MAX_BYTES) {
    return { ok: false, code: 'TOO_LARGE', message: '원본 JPEG 파일은 10MiB 이하만 업로드할 수 있습니다.' }
  }
  const normalizedMime = mimeHint?.split(';', 1)[0]?.trim().toLowerCase() ?? ''
  const isPngSignature = bytes.byteLength >= 8
    && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4E && bytes[3] === 0x47
    && bytes[4] === 0x0D && bytes[5] === 0x0A && bytes[6] === 0x1A && bytes[7] === 0x0A
  if (isPngSignature || normalizedMime === 'image/png') {
    return { ok: false, code: 'PNG_UNSUPPORTED', message: 'PNG 형식은 이번 연동에서 지원하지 않습니다. 원본 JPEG(.jpg/.jpeg) 사진만 업로드해 주세요.' }
  }
  if (normalizedMime && normalizedMime !== 'image/jpeg' && normalizedMime !== 'image/jpg') {
    return { ok: false, code: 'NOT_JPEG', message: '원본 JPEG(image/jpeg) 형식만 업로드할 수 있습니다.' }
  }
  if (bytes[0] !== 0xFF || bytes[1] !== 0xD8 || bytes[2] !== 0xFF) {
    return { ok: false, code: 'NOT_JPEG', message: '파일 내용이 올바른 JPEG 형식이 아닙니다. 원본 JPEG 사진을 선택해 주세요.' }
  }
  return { ok: true, byteLength: bytes.byteLength }
}

const STORE_KEYS = [
  'id', 'name', 'description', 'category_code', 'base_region_code',
  'thumbnail_asset_id', 'photo_asset_id', 'is_public', 'is_public_eligible',
  'created_at', 'updated_at',
] as const

const MENU_KEYS = [
  'id', 'store_id', 'name', 'price', 'currency',
  'is_selling', 'is_sold_out', 'is_public', 'display_order',
  'description', 'is_featured', 'image_asset_id', 'ad_selectable',
  'created_at', 'updated_at',
] as const

const SESSION_KEYS = [
  'id', 'store_id', 'start_at', 'end_at', 'early_end_at',
  'status', 'is_closed_all', 'is_public', 'region_code',
  'place_name', 'latitude', 'longitude', 'ad_selectable',
  'created_at', 'updated_at',
] as const

const SOURCE_ASSET_KEYS = [
  'id', 'store_id', 'state', 'content_type', 'byte_length',
  'width', 'height', 'sha256', 'created_at', 'updated_at',
] as const

export function parseManagedStore(value: unknown, expectedStoreId?: string): ManagedStore {
  if (!record(value) || !exactKeys(value, STORE_KEYS)) fail()
  if (typeof value.is_public !== 'boolean' || typeof value.is_public_eligible !== 'boolean') fail()
  const id = uuid(value.id)
  if (expectedStoreId && id !== expectedStoreId) fail()
  return {
    id,
    name: text(value.name, 100),
    description: nullableText(value.description, 2000, true),
    categoryCode: codeValue(value.category_code),
    baseRegionCode: nullableCodeValue(value.base_region_code),
    thumbnailAssetId: nullableUuid(value.thumbnail_asset_id),
    photoAssetId: nullableUuid(value.photo_asset_id),
    isPublic: value.is_public,
    isPublicEligible: value.is_public_eligible,
    createdAt: utcTime(value.created_at),
    updatedAt: utcTime(value.updated_at),
  }
}

export function parseManagedMenu(value: unknown, expectedStoreId?: string): ManagedMenu {
  if (!record(value) || !exactKeys(value, MENU_KEYS)) fail()
  if (value.currency !== 'KRW'
    || typeof value.is_selling !== 'boolean'
    || typeof value.is_sold_out !== 'boolean'
    || typeof value.is_public !== 'boolean'
    || typeof value.is_featured !== 'boolean'
    || typeof value.ad_selectable !== 'boolean') fail()
  if (!(value.price === null || (Number.isInteger(value.price) && (value.price as number) >= 0 && (value.price as number) <= MAX_MENU_PRICE))) fail()
  if (!Number.isInteger(value.display_order) || (value.display_order as number) < 0 || (value.display_order as number) > MAX_DISPLAY_ORDER) fail()
  const storeId = uuid(value.store_id)
  if (expectedStoreId && storeId !== expectedStoreId) fail()
  return {
    id: uuid(value.id),
    storeId,
    name: text(value.name, 100),
    price: value.price as number | null,
    currency: 'KRW',
    isSelling: value.is_selling,
    isSoldOut: value.is_sold_out,
    isPublic: value.is_public,
    displayOrder: value.display_order as number,
    description: nullableText(value.description, 200, true),
    isFeatured: value.is_featured,
    imageAssetId: nullableUuid(value.image_asset_id),
    adSelectable: value.ad_selectable,
    createdAt: utcTime(value.created_at),
    updatedAt: utcTime(value.updated_at),
  }
}

export function parseManagedMenuPage(value: unknown, expectedStoreId?: string): ManagedMenuPage {
  if (!record(value) || !exactKeys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100) fail()
  const nextAfter = value.next_after === null ? null : uuid(value.next_after)
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    const parsed = parseManagedMenu(item, expectedStoreId)
    if (seen.has(parsed.id)) fail()
    seen.add(parsed.id)
    return parsed
  })
  return { items, nextAfter }
}

export function parseManagedSession(value: unknown, expectedStoreId?: string): ManagedSession {
  if (!record(value) || !exactKeys(value, SESSION_KEYS)) fail()
  if (value.status !== 'draft' && value.status !== 'confirmed' && value.status !== 'cancelled') fail()
  if (typeof value.is_closed_all !== 'boolean' || typeof value.is_public !== 'boolean' || typeof value.ad_selectable !== 'boolean') fail()
  const storeId = uuid(value.store_id)
  if (expectedStoreId && storeId !== expectedStoreId) fail()
  const startAt = utcTime(value.start_at)
  const endAt = utcTime(value.end_at)
  const earlyEndAt = nullableUtcTime(value.early_end_at)
  if (Date.parse(endAt) <= Date.parse(startAt)) fail()
  if (earlyEndAt !== null && (Date.parse(earlyEndAt) <= Date.parse(startAt) || Date.parse(earlyEndAt) > Date.parse(endAt))) fail()
  const lat = value.latitude
  const lng = value.longitude
  if (!(lat === null || (typeof lat === 'number' && Number.isFinite(lat) && lat >= -90 && lat <= 90))) fail()
  if (!(lng === null || (typeof lng === 'number' && Number.isFinite(lng) && lng >= -180 && lng <= 180))) fail()
  if ((lat === null) !== (lng === null)) fail()
  return {
    id: uuid(value.id),
    storeId,
    startAt,
    endAt,
    earlyEndAt,
    status: value.status,
    isClosedAll: value.is_closed_all,
    isPublic: value.is_public,
    regionCode: nullableCodeValue(value.region_code),
    placeName: nullableText(value.place_name, 200),
    latitude: lat as number | null,
    longitude: lng as number | null,
    adSelectable: value.ad_selectable,
    createdAt: utcTime(value.created_at),
    updatedAt: utcTime(value.updated_at),
  }
}

export function parseManagedSessionPage(value: unknown, expectedStoreId?: string): ManagedSessionPage {
  if (!record(value) || !exactKeys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100) fail()
  const nextAfter = value.next_after === null ? null : uuid(value.next_after)
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    const parsed = parseManagedSession(item, expectedStoreId)
    if (seen.has(parsed.id)) fail()
    seen.add(parsed.id)
    return parsed
  })
  return { items, nextAfter }
}

export function parseOwnerSourceAsset(value: unknown, expectedStoreId?: string): OwnerSourceAsset {
  if (!record(value) || !exactKeys(value, SOURCE_ASSET_KEYS)) fail()
  if (value.state !== 'pending' && value.state !== 'completed') fail()
  if (value.content_type !== 'image/jpeg') fail()
  if (!Number.isInteger(value.byte_length) || (value.byte_length as number) <= 0 || (value.byte_length as number) > OWNER_SOURCE_JPEG_MAX_BYTES) fail()
  if (!Number.isInteger(value.width) || (value.width as number) <= 0 || !Number.isInteger(value.height) || (value.height as number) <= 0) fail()
  if (typeof value.sha256 !== 'string' || !SHA256.test(value.sha256)) fail()
  const storeId = uuid(value.store_id)
  if (expectedStoreId && storeId !== expectedStoreId) fail()
  return {
    id: uuid(value.id),
    storeId,
    state: value.state,
    contentType: 'image/jpeg',
    byteLength: value.byte_length as number,
    width: value.width as number,
    height: value.height as number,
    sha256: value.sha256,
    createdAt: utcTime(value.created_at),
    updatedAt: utcTime(value.updated_at),
  }
}

export function parsePublicCategoryPage(value: unknown): PublicCategoryPage {
  if (!record(value) || !exactKeys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100) fail()
  const nextAfter = value.next_after === null ? null : codeValue(value.next_after)
  const seen = new Set<string>()
  const items = value.items.map((entry) => {
    if (!record(entry) || !exactKeys(entry, ['code', 'name'])) fail()
    const code = codeValue(entry.code)
    if (seen.has(code)) fail()
    seen.add(code)
    return { code, name: text(entry.name, 100) }
  })
  return { items, nextAfter }
}

export function parsePublicRegionPage(value: unknown): PublicRegionPage {
  if (!record(value) || !exactKeys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100) fail()
  const nextAfter = value.next_after === null ? null : codeValue(value.next_after)
  const seen = new Set<string>()
  const items = value.items.map((entry) => {
    if (!record(entry) || !exactKeys(entry, ['code', 'name', 'level', 'parent_code'])) fail()
    if (entry.level !== 'sido' && entry.level !== 'sigungu') fail()
    const code = codeValue(entry.code)
    if (seen.has(code)) fail()
    seen.add(code)
    return {
      code,
      name: text(entry.name, 100),
      level: entry.level as PublicRegionLevel,
      parentCode: nullableCodeValue(entry.parent_code),
    }
  })
  return { items, nextAfter }
}

function parseItemEnvelope<T>(value: unknown, parser: (raw: unknown) => T): T {
  if (!record(value) || !exactKeys(value, ['item'])) fail()
  return parser(value.item)
}

function parseCreatedEnvelope<T>(value: unknown, statusCode: number, parser: (raw: unknown) => T): OwnerResourceCreation<T> {
  if ((statusCode !== 200 && statusCode !== 201) || !record(value) || !exactKeys(value, ['item', 'replayed']) || typeof value.replayed !== 'boolean') fail()
  if ((statusCode === 201 && value.replayed) || (statusCode === 200 && !value.replayed)) fail()
  return { item: parser(value.item), replayed: value.replayed, status: statusCode }
}

function buildManagementPageQuery(options: { limit?: number; after?: string }, label: string) {
  const limit = options.limit ?? 20
  if (!Number.isInteger(limit) || limit < 1 || limit > 100 || (options.after !== undefined && !UUID.test(options.after))) {
    throw new TypeError(label)
  }
  const query = new URLSearchParams({ view: 'management', limit: String(limit) })
  if (options.after !== undefined) query.set('after', options.after)
  return query
}

function buildCatalogPageQuery(options: { limit?: number; after?: string }, label: string) {
  const limit = options.limit ?? 50
  if (!Number.isInteger(limit) || limit < 1 || limit > 100 || (options.after !== undefined && !CODE.test(options.after))) {
    throw new TypeError(label)
  }
  const query = new URLSearchParams({ limit: String(limit) })
  if (options.after !== undefined) query.set('after', options.after)
  return query
}

export function serializeManagedStorePatch(input: ManagedStorePatchInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {}
  if (input.name !== undefined) {
    const cleaned = cleanInputText(input.name, 100)
    if (!cleaned) throw new TypeError('store name')
    payload.name = cleaned
  }
  if (input.description !== undefined) {
    payload.description = cleanInputText(input.description, 2000, true)
  }
  if (input.categoryCode !== undefined) {
    if (!CODE.test(input.categoryCode)) throw new TypeError('categoryCode')
    payload.category_code = input.categoryCode
  }
  if (input.baseRegionCode !== undefined) {
    if (input.baseRegionCode !== null && !CODE.test(input.baseRegionCode)) throw new TypeError('baseRegionCode')
    payload.base_region_code = input.baseRegionCode
  }
  if (input.photoAssetId !== undefined) {
    if (input.photoAssetId !== null && !UUID.test(input.photoAssetId)) throw new TypeError('photoAssetId')
    payload.photo_asset_id = input.photoAssetId
  }
  if (input.isPublic !== undefined) payload.is_public = input.isPublic
  if (input.expectedUpdatedAt !== undefined) {
    payload.expected_updated_at = input.expectedUpdatedAt === null ? null : assertTimezoneIso(input.expectedUpdatedAt, 'expectedUpdatedAt')
  }
  const changeCount = Object.keys(payload).filter(k => k !== 'expected_updated_at').length
  if (changeCount === 0) throw new TypeError('empty store patch')
  return payload
}

export function serializeManagedMenuCreate(input: ManagedMenuCreateInput): Record<string, unknown> {
  const name = cleanInputText(input.name, 100)
  if (!name) throw new TypeError('menu name')
  const payload: Record<string, unknown> = { name }
  if (input.price !== undefined) {
    if (input.price !== null && (!Number.isInteger(input.price) || input.price < 0 || input.price > MAX_MENU_PRICE)) throw new TypeError('price')
    payload.price = input.price
  }
  if (input.isSelling !== undefined) payload.is_selling = input.isSelling
  if (input.isSoldOut !== undefined) payload.is_sold_out = input.isSoldOut
  if (input.isPublic !== undefined) payload.is_public = input.isPublic
  if (input.displayOrder !== undefined) {
    if (!Number.isInteger(input.displayOrder) || input.displayOrder < 0 || input.displayOrder > MAX_DISPLAY_ORDER) throw new TypeError('displayOrder')
    payload.display_order = input.displayOrder
  }
  if (input.description !== undefined) payload.description = cleanInputText(input.description, 200, true)
  if (input.isFeatured !== undefined) payload.is_featured = input.isFeatured
  if (input.imageAssetId !== undefined) {
    if (input.imageAssetId !== null && !UUID.test(input.imageAssetId)) throw new TypeError('imageAssetId')
    payload.image_asset_id = input.imageAssetId
  }
  return payload
}

export function serializeManagedMenuPatch(input: ManagedMenuPatchInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {}
  if (input.name !== undefined) {
    const cleaned = cleanInputText(input.name, 100)
    if (!cleaned) throw new TypeError('menu name')
    payload.name = cleaned
  }
  if (input.price !== undefined) {
    if (input.price !== null && (!Number.isInteger(input.price) || input.price < 0 || input.price > MAX_MENU_PRICE)) throw new TypeError('price')
    payload.price = input.price
  }
  if (input.isSelling !== undefined) payload.is_selling = input.isSelling
  if (input.isSoldOut !== undefined) payload.is_sold_out = input.isSoldOut
  if (input.isPublic !== undefined) payload.is_public = input.isPublic
  if (input.displayOrder !== undefined) {
    if (!Number.isInteger(input.displayOrder) || input.displayOrder < 0 || input.displayOrder > MAX_DISPLAY_ORDER) throw new TypeError('displayOrder')
    payload.display_order = input.displayOrder
  }
  if (input.description !== undefined) payload.description = cleanInputText(input.description, 200, true)
  if (input.isFeatured !== undefined) payload.is_featured = input.isFeatured
  if (input.imageAssetId !== undefined) {
    if (input.imageAssetId !== null && !UUID.test(input.imageAssetId)) throw new TypeError('imageAssetId')
    payload.image_asset_id = input.imageAssetId
  }
  if (input.expectedUpdatedAt !== undefined) {
    payload.expected_updated_at = input.expectedUpdatedAt === null ? null : assertTimezoneIso(input.expectedUpdatedAt, 'expectedUpdatedAt')
  }
  const changeCount = Object.keys(payload).filter(k => k !== 'expected_updated_at').length
  if (changeCount === 0) throw new TypeError('empty menu patch')
  return payload
}

export function serializeManagedSessionCreate(input: ManagedSessionCreateInput): Record<string, unknown> {
  const startAt = assertTimezoneIso(input.startAt, 'startAt')
  const endAt = assertTimezoneIso(input.endAt, 'endAt')
  if (Date.parse(endAt) <= Date.parse(startAt)) throw new TypeError('session range')
  const payload: Record<string, unknown> = { start_at: startAt, end_at: endAt }
  if (input.earlyEndAt !== undefined) {
    if (input.earlyEndAt === null) {
      payload.early_end_at = null
    } else {
      const early = assertTimezoneIso(input.earlyEndAt, 'earlyEndAt')
      if (Date.parse(early) <= Date.parse(startAt) || Date.parse(early) > Date.parse(endAt)) throw new TypeError('earlyEndAt')
      payload.early_end_at = early
    }
  }
  if (input.status !== undefined) payload.status = input.status
  if (input.isClosedAll !== undefined) payload.is_closed_all = input.isClosedAll
  if (input.isPublic !== undefined) payload.is_public = input.isPublic
  if (input.regionCode !== undefined) {
    if (input.regionCode !== null && !CODE.test(input.regionCode)) throw new TypeError('regionCode')
    payload.region_code = input.regionCode
  }
  if (input.placeName !== undefined) payload.place_name = cleanInputText(input.placeName, 200)
  if (input.latitude !== undefined || input.longitude !== undefined) {
    const lat = input.latitude ?? null
    const lng = input.longitude ?? null
    if ((lat === null) !== (lng === null)) throw new TypeError('coordinates pair')
    if (lat !== null && (typeof lat !== 'number' || !Number.isFinite(lat) || lat < -90 || lat > 90)) throw new TypeError('latitude')
    if (lng !== null && (typeof lng !== 'number' || !Number.isFinite(lng) || lng < -180 || lng > 180)) throw new TypeError('longitude')
    payload.latitude = lat
    payload.longitude = lng
  }
  return payload
}

export function serializeManagedSessionPatch(input: ManagedSessionPatchInput): Record<string, unknown> {
  const payload: Record<string, unknown> = {}
  if (input.startAt !== undefined) payload.start_at = assertTimezoneIso(input.startAt, 'startAt')
  if (input.endAt !== undefined) payload.end_at = assertTimezoneIso(input.endAt, 'endAt')
  if (input.earlyEndAt !== undefined) {
    payload.early_end_at = input.earlyEndAt === null ? null : assertTimezoneIso(input.earlyEndAt, 'earlyEndAt')
  }
  if (input.status !== undefined) payload.status = input.status
  if (input.isClosedAll !== undefined) payload.is_closed_all = input.isClosedAll
  if (input.isPublic !== undefined) payload.is_public = input.isPublic
  if (input.regionCode !== undefined) {
    if (input.regionCode !== null && !CODE.test(input.regionCode)) throw new TypeError('regionCode')
    payload.region_code = input.regionCode
  }
  if (input.placeName !== undefined) payload.place_name = cleanInputText(input.placeName, 200)
  if (input.latitude !== undefined || input.longitude !== undefined) {
    const lat = input.latitude ?? null
    const lng = input.longitude ?? null
    if ((lat === null) !== (lng === null)) throw new TypeError('coordinates pair')
    if (lat !== null && (typeof lat !== 'number' || !Number.isFinite(lat) || lat < -90 || lat > 90)) throw new TypeError('latitude')
    if (lng !== null && (typeof lng !== 'number' || !Number.isFinite(lng) || lng < -180 || lng > 180)) throw new TypeError('longitude')
    payload.latitude = lat
    payload.longitude = lng
  }
  if (input.expectedUpdatedAt !== undefined) {
    payload.expected_updated_at = input.expectedUpdatedAt === null ? null : assertTimezoneIso(input.expectedUpdatedAt, 'expectedUpdatedAt')
  }
  const changeCount = Object.keys(payload).filter(k => k !== 'expected_updated_at').length
  if (changeCount === 0) throw new TypeError('empty session patch')
  return payload
}

export async function getOwnerManagedStore(
  storeId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<ManagedStore> {
  const response = await requester<unknown>(assertStoreId(storeId), { method: 'GET', accessToken, signal })
  if (response.status !== 200) fail()
  return parseItemEnvelope(response.data, raw => parseManagedStore(raw, storeId))
}

export async function patchOwnerManagedStore(
  storeId: string,
  input: ManagedStorePatchInput,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<ManagedStore> {
  const body = JSON.stringify(serializeManagedStorePatch(input))
  const response = await requester<unknown>(assertStoreId(storeId), {
    method: 'PATCH',
    accessToken,
    signal,
    headers: { 'Content-Type': 'application/json' },
    body,
  })
  if (response.status !== 200) fail()
  return parseItemEnvelope(response.data, raw => parseManagedStore(raw, storeId))
}

export async function deleteOwnerManagedStore(
  storeId: string,
  accessToken: string,
  requester: NoContentRequester = requestAuthenticatedNoContent,
  signal?: AbortSignal,
): Promise<void> {
  const response = await requester(assertStoreId(storeId), { method: 'DELETE', accessToken, signal })
  if (response.status !== 204) fail()
}

export async function listOwnerManagedMenus(
  storeId: string,
  accessToken: string,
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester: AuthenticatedRequester = requestAuthenticatedJson,
): Promise<ManagedMenuPage> {
  const query = buildManagementPageQuery(options, 'managed menu page')
  const response = await requester<unknown>(`${assertStoreId(storeId)}/menus?${query}` as `/${string}`, {
    method: 'GET',
    accessToken,
    signal: options.signal,
  })
  if (response.status !== 200) fail()
  return parseManagedMenuPage(response.data, storeId)
}

export async function createOwnerManagedMenu(
  storeId: string,
  input: ManagedMenuCreateInput,
  idempotencyKey: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerResourceCreation<ManagedMenu>> {
  const body = JSON.stringify(serializeManagedMenuCreate(input))
  const response = await requester<unknown>(`${assertStoreId(storeId)}/menus` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': assertIdempotencyKey(idempotencyKey),
    },
    body,
  })
  return parseCreatedEnvelope(response.data, response.status, raw => parseManagedMenu(raw, storeId))
}

export async function patchOwnerManagedMenu(
  storeId: string,
  menuId: string,
  input: ManagedMenuPatchInput,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<ManagedMenu> {
  if (!UUID.test(menuId)) throw new TypeError('menuId')
  const body = JSON.stringify(serializeManagedMenuPatch(input))
  const response = await requester<unknown>(`${assertStoreId(storeId)}/menus/${menuId}` as `/${string}`, {
    method: 'PATCH',
    accessToken,
    signal,
    headers: { 'Content-Type': 'application/json' },
    body,
  })
  if (response.status !== 200) fail()
  const item = parseItemEnvelope(response.data, raw => parseManagedMenu(raw, storeId))
  if (item.id !== menuId) fail()
  return item
}

export async function deleteOwnerManagedMenu(
  storeId: string,
  menuId: string,
  accessToken: string,
  requester: NoContentRequester = requestAuthenticatedNoContent,
  signal?: AbortSignal,
): Promise<void> {
  if (!UUID.test(menuId)) throw new TypeError('menuId')
  const response = await requester(`${assertStoreId(storeId)}/menus/${menuId}` as `/${string}`, {
    method: 'DELETE',
    accessToken,
    signal,
  })
  if (response.status !== 204) fail()
}

export async function listOwnerManagedSessions(
  storeId: string,
  accessToken: string,
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester: AuthenticatedRequester = requestAuthenticatedJson,
): Promise<ManagedSessionPage> {
  const query = buildManagementPageQuery(options, 'managed session page')
  const response = await requester<unknown>(`${assertStoreId(storeId)}/business-sessions?${query}` as `/${string}`, {
    method: 'GET',
    accessToken,
    signal: options.signal,
  })
  if (response.status !== 200) fail()
  return parseManagedSessionPage(response.data, storeId)
}

export async function createOwnerManagedSession(
  storeId: string,
  input: ManagedSessionCreateInput,
  idempotencyKey: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerResourceCreation<ManagedSession>> {
  const body = JSON.stringify(serializeManagedSessionCreate(input))
  const response = await requester<unknown>(`${assertStoreId(storeId)}/business-sessions` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': assertIdempotencyKey(idempotencyKey),
    },
    body,
  })
  return parseCreatedEnvelope(response.data, response.status, raw => parseManagedSession(raw, storeId))
}

export async function patchOwnerManagedSession(
  storeId: string,
  sessionId: string,
  input: ManagedSessionPatchInput,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<ManagedSession> {
  if (!UUID.test(sessionId)) throw new TypeError('sessionId')
  const body = JSON.stringify(serializeManagedSessionPatch(input))
  const response = await requester<unknown>(`${assertStoreId(storeId)}/business-sessions/${sessionId}` as `/${string}`, {
    method: 'PATCH',
    accessToken,
    signal,
    headers: { 'Content-Type': 'application/json' },
    body,
  })
  if (response.status !== 200) fail()
  const item = parseItemEnvelope(response.data, raw => parseManagedSession(raw, storeId))
  if (item.id !== sessionId) fail()
  return item
}

export async function deleteOwnerManagedSession(
  storeId: string,
  sessionId: string,
  accessToken: string,
  requester: NoContentRequester = requestAuthenticatedNoContent,
  signal?: AbortSignal,
): Promise<void> {
  if (!UUID.test(sessionId)) throw new TypeError('sessionId')
  const response = await requester(`${assertStoreId(storeId)}/business-sessions/${sessionId}` as `/${string}`, {
    method: 'DELETE',
    accessToken,
    signal,
  })
  if (response.status !== 204) fail()
}

export async function uploadOwnerSourceJpeg(
  storeId: string,
  jpegBytes: Uint8Array,
  idempotencyKey: string,
  accessToken: string,
  options: { mimeHint?: string | null; signal?: AbortSignal; timeoutMs?: number } = {},
  requester: AuthenticatedRequester = requestAuthenticatedJson,
): Promise<OwnerResourceCreation<OwnerSourceAsset>> {
  const checked = validateRawJpegBytes(jpegBytes, options.mimeHint)
  if (!checked.ok) {
    throw new ApiClientError(checked.message, 'http', checked.code === 'TOO_LARGE' ? 413 : 415, checked.code, ['file'])
  }
  const response = await requester<unknown>(`${assertStoreId(storeId)}/source-assets` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal: options.signal,
    timeoutMs: options.timeoutMs ?? OWNER_SOURCE_JPEG_UPLOAD_TIMEOUT_MS,
    headers: {
      'Content-Type': 'image/jpeg',
      'Idempotency-Key': assertIdempotencyKey(idempotencyKey),
    },
    body: jpegBytes as unknown as BodyInit,
  })
  return parseCreatedEnvelope(response.data, response.status, raw => parseOwnerSourceAsset(raw, storeId))
}

export async function getOwnerSourceAsset(
  storeId: string,
  assetId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerSourceAsset> {
  if (!UUID.test(assetId)) throw new TypeError('assetId')
  const response = await requester<unknown>(`${assertStoreId(storeId)}/source-assets/${assetId}` as `/${string}`, {
    method: 'GET',
    accessToken,
    signal,
  })
  if (response.status !== 200) fail()
  const item = parseItemEnvelope(response.data, raw => parseOwnerSourceAsset(raw, storeId))
  if (item.id !== assetId) fail()
  return item
}

export async function fetchOwnerSourceAssetBlob(
  storeId: string,
  assetId: string,
  accessToken: string,
  signal: AbortSignal,
  fetcher = requestAuthenticatedAsset,
): Promise<Blob> {
  if (!UUID.test(assetId)) throw new TypeError('assetId')
  const response = await fetcher(`${assertStoreId(storeId)}/source-assets/${assetId}/content` as `/${string}`, 'image/jpeg', accessToken, signal)
  return response.data
}

/**
 * Builds a Bearer-authenticated React Native Image source for Native (Android/iOS) previews
 * without downloading up to 10 MiB into JS Blob memory.
 */
export function ownerSourceAssetImageSource(
  storeId: string,
  assetId: string,
  accessToken: string,
): {
  uri: string
  headers: { Authorization: string; 'Cache-Control': 'no-store' }
  cache: 'reload'
} {
  const base = readAuthenticatedApiBaseUrl()
  if (
    !base
    || !UUID.test(storeId)
    || !UUID.test(assetId)
    || !accessToken
    || accessToken !== accessToken.trim()
    || accessToken.length > 16_384
    || /[\u0000-\u001F\u007F]/u.test(accessToken)
  ) {
    throw new ApiClientError('원본 사진 미리보기 설정이 올바르지 않습니다.', 'configuration')
  }
  return {
    uri: `${base}/owner/stores/${storeId}/source-assets/${assetId}/content`,
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'Cache-Control': 'no-store',
    },
    cache: 'reload',
  }
}

export async function listPublicCategories(
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester: PublicCatalogRequester = requestJson,
): Promise<PublicCategoryPage> {
  const query = buildCatalogPageQuery(options, 'public categories')
  const raw = await requester<unknown>(`/categories?${query}` as `/${string}`, { signal: options.signal })
  return parsePublicCategoryPage(raw)
}

export async function listPublicRegions(
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester: PublicCatalogRequester = requestJson,
): Promise<PublicRegionPage> {
  const query = buildCatalogPageQuery(options, 'public regions')
  const raw = await requester<unknown>(`/regions?${query}` as `/${string}`, { signal: options.signal })
  return parsePublicRegionPage(raw)
}

export function classifyOwnerManagementError(error: unknown, resourceLabel: string): OwnerManagementFailure {
  if (error instanceof ApiClientError) {
    if (error.kind === 'cancelled') {
      return { kind: 'cancelled', fields: [], message: '요청이 취소되었습니다.' }
    }
    if (error.status === 401) {
      return { kind: 'auth', httpStatus: 401, backendCode: error.backendCode, fields: error.fields, message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }
    }
    if (error.status === 403) {
      return { kind: 'forbidden', httpStatus: 403, backendCode: error.backendCode, fields: error.fields, message: `이 매장의 ${resourceLabel}에 접근할 권한이 없습니다.` }
    }
    if (error.status === 404) {
      return { kind: 'not-found', httpStatus: 404, backendCode: error.backendCode, fields: error.fields, message: `${resourceLabel}을(를) 찾을 수 없거나 접근 권한이 없습니다.` }
    }
    if (error.status === 409) {
      const code = error.backendCode
      const message = code === 'VERSION_CONFLICT'
        ? '다른 곳에서 먼저 변경되었습니다. 최신 정보를 새로고침한 뒤 다시 저장해 주세요.'
        : code === 'SESSION_OVERLAP'
          ? '확정된 다른 영업 일정과 시간이 겹칩니다. 시간을 조정해 주세요.'
          : code === 'SOURCE_UPLOAD_EXPIRED'
            ? '업로드 예약이 만료되었습니다. 새 업로드 키로 다시 시도해 주세요.'
            : code === 'IDEMPOTENCY_CONFLICT'
              ? '같은 요청 키로 다른 입력이 전송되었습니다. 내용을 확인한 뒤 다시 시도해 주세요.'
              : `${resourceLabel} 상태가 충돌했습니다 (409). 새로고침 후 다시 확인해 주세요.`
      return { kind: 'conflict', httpStatus: 409, backendCode: code, fields: error.fields, message }
    }
    if (error.status === 413) {
      return { kind: 'validation', httpStatus: 413, backendCode: error.backendCode, fields: error.fields, message: '원본 JPEG 파일 크기가 10MiB 제한을 초과했습니다.' }
    }
    if (error.status === 415) {
      return { kind: 'validation', httpStatus: 415, backendCode: error.backendCode, fields: error.fields, message: '원본 JPEG(image/jpeg) 형식만 업로드할 수 있습니다. PNG는 지원하지 않습니다.' }
    }
    if (error.status === 422 || error.status === 400) {
      const message = error.backendCode === 'INVALID_SOURCE_ASSET'
        ? '선택한 원본 사진을 사용할 수 없습니다. 완료된 원본 JPEG를 다시 업로드해 주세요.'
        : `${resourceLabel} 입력값을 확인해 주세요.`
      return { kind: 'validation', httpStatus: error.status, backendCode: error.backendCode, fields: error.fields, message }
    }
    if (error.status === 429) {
      return { kind: 'busy', httpStatus: 429, backendCode: error.backendCode, fields: error.fields, message: '원본 사진 검증 요청이 혼잡합니다. 잠시 후 다시 시도해 주세요.' }
    }
    if (error.status === 503) {
      return { kind: 'unavailable', httpStatus: 503, backendCode: error.backendCode, fields: error.fields, message: `${resourceLabel} 서비스를 잠시 이용할 수 없습니다 (503). 잠시 후 다시 시도해 주세요.` }
    }
    if (error.kind === 'timeout' || error.kind === 'network') {
      return { kind: 'network', fields: [], message: `${resourceLabel} 요청이 지연되고 있습니다. 네트워크를 확인한 뒤 다시 시도해 주세요.` }
    }
    if (error.kind === 'configuration') {
      return { kind: 'configuration', fields: [], message: '안전한 Backend 주소를 설정해 주세요.' }
    }
    if (error.kind === 'invalid-response') {
      return { kind: 'invalid-response', fields: [], message: `${resourceLabel} 응답 형식이 올바르지 않습니다.` }
    }
    return { kind: 'error', httpStatus: error.status, backendCode: error.backendCode, fields: error.fields, message: `${resourceLabel} 처리에 실패했습니다.` }
  }
  return { kind: 'error', fields: [], message: `${resourceLabel} 처리에 실패했습니다.` }
}
