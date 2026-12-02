import { adaptPublicMenuPage, adaptPublicStoreDetail, adaptPublicStorePage, InvalidPublicReadResponse, parsePublicMenuPage, parsePublicStoreDetail, parsePublicStorePage } from './adapters/publicReadAdapter.ts'
import { ApiClientError, requestJson } from './client.ts'
import type { PublicMenuItem, PublicPage, PublicStoreDetail, PublicStoreListItem } from './publicReadModels'

export interface PublicStoreSearchQuery {
  q?: string
  category?: string
  region?: string
  openNow?: boolean
  sort?: 'newest' | 'distance'
  latitude?: number
  longitude?: number
  limit?: number
  cursor?: string
}

export interface PublicMenuQuery {
  limit?: number
  cursor?: string
}

export type PublicReadErrorKind =
  | 'invalid-query'
  | 'invalid-cursor'
  | 'not-found'
  | 'unavailable'
  | 'internal'
  | 'timeout'
  | 'cancelled'
  | 'network'
  | 'invalid-response'
  | 'configuration'
  | 'unknown'

export interface ClassifiedPublicReadError {
  kind: PublicReadErrorKind
  fields: readonly string[]
  canRetry: boolean
  canRestartFromFirstPage: boolean
}

export type PublicReadRequester = (path: `/${string}`) => Promise<unknown>

const defaultRequester: PublicReadRequester = (path) => requestJson<unknown>(path)
const CURSOR_MAX_LENGTH = 2048
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const SAFE_ERROR_FIELD_PATTERN = /^[a-z0-9_.\[\]-]{1,64}$/i

function boundedText(value: string, key: string, minimum: number, maximum: number, trim = false) {
  const parsed = trim ? value.trim() : value
  let length = 0
  for (const _codePoint of parsed) {
    length += 1
    if (length > maximum) throw new TypeError(`${key} length is invalid.`)
  }
  if (length < minimum) throw new TypeError(`${key} length is invalid.`)
  return parsed
}

function appendBoundedString(params: URLSearchParams, key: string, value: string | undefined, minimum: number, maximum: number, trim = false) {
  if (value !== undefined) params.append(key, boundedText(value, key, minimum, maximum, trim))
}

function appendNumber(params: URLSearchParams, key: string, value: number | undefined) {
  if (value === undefined) return
  if (!Number.isFinite(value)) throw new TypeError(`${key} must be finite.`)
  params.append(key, String(value))
}

function appendLimit(params: URLSearchParams, value: number | undefined) {
  if (value === undefined) return
  if (!Number.isInteger(value) || value < 1 || value > 100) throw new TypeError('limit must be an integer from 1 to 100.')
  params.append('limit', String(value))
}

function appendCursor(params: URLSearchParams, value: string | undefined) {
  if (value === undefined) return
  params.append('cursor', boundedText(value, 'cursor', 1, CURSOR_MAX_LENGTH))
}

function validatedCoordinates(latitude: number | undefined, longitude: number | undefined) {
  if ((latitude === undefined) !== (longitude === undefined)) {
    throw new TypeError('latitude and longitude must be supplied together.')
  }
  if (latitude !== undefined && (!Number.isFinite(latitude) || latitude < -90 || latitude > 90)) {
    throw new TypeError('latitude is invalid.')
  }
  if (longitude !== undefined && (!Number.isFinite(longitude) || longitude < -180 || longitude > 180)) {
    throw new TypeError('longitude is invalid.')
  }
  return { latitude, longitude }
}

function canonicalStoreId(storeId: string) {
  if (!UUID_PATTERN.test(storeId)) throw new TypeError('storeId must be a hyphenated UUID.')
  return storeId.toLowerCase()
}

function pathWithQuery(path: string, params: URLSearchParams): `/${string}` {
  const query = params.toString()
  return `${path}${query ? `?${query}` : ''}` as `/${string}`
}

export function buildPublicStoreListPath(query: PublicStoreSearchQuery = {}): `/${string}` {
  const params = new URLSearchParams()
  appendBoundedString(params, 'q', query.q, 0, 100, true)
  appendBoundedString(params, 'category', query.category, 1, 64)
  appendBoundedString(params, 'region', query.region, 1, 64)
  if (query.openNow !== undefined) {
    if (typeof query.openNow !== 'boolean') throw new TypeError('openNow must be a boolean.')
    params.append('open_now', String(query.openNow))
  }
  if (query.sort !== undefined && query.sort !== 'newest' && query.sort !== 'distance') {
    throw new TypeError('sort is invalid.')
  }
  if (query.sort !== undefined) params.append('sort', query.sort)
  const origin = validatedCoordinates(query.latitude, query.longitude)
  if (query.sort === 'distance' && origin.latitude === undefined) {
    throw new TypeError('distance sort requires latitude and longitude.')
  }
  appendNumber(params, 'latitude', origin.latitude)
  appendNumber(params, 'longitude', origin.longitude)
  appendLimit(params, query.limit)
  appendCursor(params, query.cursor)
  return pathWithQuery('/stores', params)
}

export function buildPublicStoreDetailPath(storeId: string, coordinates: Pick<PublicStoreSearchQuery, 'latitude' | 'longitude'> = {}): `/${string}` {
  const params = new URLSearchParams()
  const origin = validatedCoordinates(coordinates.latitude, coordinates.longitude)
  appendNumber(params, 'latitude', origin.latitude)
  appendNumber(params, 'longitude', origin.longitude)
  return pathWithQuery(`/stores/${canonicalStoreId(storeId)}`, params)
}

export function buildPublicMenuListPath(storeId: string, query: PublicMenuQuery = {}): `/${string}` {
  const params = new URLSearchParams()
  appendLimit(params, query.limit)
  appendCursor(params, query.cursor)
  return pathWithQuery(`/stores/${canonicalStoreId(storeId)}/menus`, params)
}

function invalidResponse(): ApiClientError {
  return new ApiClientError('Backend 공개 조회 응답 형식을 확인할 수 없습니다.', 'invalid-response')
}

function parseResponse<T>(value: unknown, parser: (input: unknown) => T): T {
  try {
    return parser(value)
  } catch (error) {
    if (error instanceof InvalidPublicReadResponse) throw invalidResponse()
    throw error
  }
}

export async function fetchPublicStorePage(query: PublicStoreSearchQuery = {}, requester: PublicReadRequester = defaultRequester): Promise<PublicPage<PublicStoreListItem>> {
  const raw = await requester(buildPublicStoreListPath(query))
  return adaptPublicStorePage(parseResponse(raw, parsePublicStorePage))
}

export async function fetchPublicStoreDetail(storeId: string, coordinates: Pick<PublicStoreSearchQuery, 'latitude' | 'longitude'> = {}, requester: PublicReadRequester = defaultRequester): Promise<PublicStoreDetail> {
  const expectedStoreId = canonicalStoreId(storeId)
  const raw = await requester(buildPublicStoreDetailPath(storeId, coordinates))
  const detail = adaptPublicStoreDetail(parseResponse(raw, parsePublicStoreDetail))
  if (detail.id !== expectedStoreId) throw invalidResponse()
  return detail
}

export async function fetchPublicMenuPage(storeId: string, query: PublicMenuQuery = {}, requester: PublicReadRequester = defaultRequester): Promise<PublicPage<PublicMenuItem>> {
  const expectedStoreId = canonicalStoreId(storeId)
  const raw = await requester(buildPublicMenuListPath(storeId, query))
  const page = adaptPublicMenuPage(parseResponse(raw, parsePublicMenuPage))
  if (page.items.some((item) => item.storeId !== expectedStoreId)) throw invalidResponse()
  return page
}

export function restartPublicStoreSearch(query: PublicStoreSearchQuery, changes: Partial<Omit<PublicStoreSearchQuery, 'cursor'>> = {}): PublicStoreSearchQuery {
  const { cursor: _discarded, ...firstPage } = query
  return { ...firstPage, ...changes }
}

export function restartPublicMenuList(query: PublicMenuQuery): PublicMenuQuery {
  const { cursor: _discarded, ...firstPage } = query
  return firstPage
}

export function classifyPublicReadError(error: unknown): ClassifiedPublicReadError {
  if (!(error instanceof ApiClientError)) {
    return { kind: 'unknown', fields: [], canRetry: false, canRestartFromFirstPage: false }
  }
  if (error.kind === 'timeout') return { kind: 'timeout', fields: [], canRetry: true, canRestartFromFirstPage: false }
  if (error.kind === 'cancelled') return { kind: 'cancelled', fields: [], canRetry: false, canRestartFromFirstPage: false }
  if (error.kind === 'network') return { kind: 'network', fields: [], canRetry: true, canRestartFromFirstPage: false }
  if (error.kind === 'invalid-response') return { kind: 'invalid-response', fields: [], canRetry: true, canRestartFromFirstPage: false }
  if (error.kind === 'configuration') return { kind: 'configuration', fields: [], canRetry: false, canRestartFromFirstPage: false }
  const fields = error.fields.filter((field) => SAFE_ERROR_FIELD_PATTERN.test(field)).slice(0, 20)
  if (error.backendCode === 'INVALID_CURSOR') return { kind: 'invalid-cursor', fields, canRetry: true, canRestartFromFirstPage: true }
  if (error.backendCode === 'INVALID_QUERY' || error.status === 400) return { kind: 'invalid-query', fields, canRetry: false, canRestartFromFirstPage: false }
  if (error.backendCode === 'STORE_NOT_FOUND' || error.status === 404) return { kind: 'not-found', fields, canRetry: false, canRestartFromFirstPage: false }
  if (error.backendCode === 'SERVICE_UNAVAILABLE' || error.status === 503) return { kind: 'unavailable', fields, canRetry: true, canRestartFromFirstPage: false }
  if (error.backendCode === 'INTERNAL_ERROR' || error.status === 500) return { kind: 'internal', fields, canRetry: true, canRestartFromFirstPage: false }
  return { kind: 'unknown', fields, canRetry: false, canRestartFromFirstPage: false }
}

export interface CursorRecoveryResult<T> {
  page: PublicPage<T>
  restartedFromFirstPage: boolean
}

export interface CursorRecoveryCallbacks {
  onRecoveryStart?(): void
}

export function createPublicReadHttpRequester(signal?: AbortSignal): PublicReadRequester {
  return (path) => requestJson<unknown>(path, { signal })
}

export async function fetchPublicStorePageWithCursorRecovery(query: PublicStoreSearchQuery, requester: PublicReadRequester = defaultRequester, callbacks: CursorRecoveryCallbacks = {}): Promise<CursorRecoveryResult<PublicStoreListItem>> {
  try {
    return { page: await fetchPublicStorePage(query, requester), restartedFromFirstPage: false }
  } catch (error) {
    const classification = classifyPublicReadError(error)
    if (!query.cursor || !classification.canRestartFromFirstPage) throw error
    callbacks.onRecoveryStart?.()
    const firstPage = restartPublicStoreSearch(query)
    return { page: await fetchPublicStorePage(firstPage, requester), restartedFromFirstPage: true }
  }
}

export async function fetchPublicMenuPageWithCursorRecovery(storeId: string, query: PublicMenuQuery, requester: PublicReadRequester = defaultRequester, callbacks: CursorRecoveryCallbacks = {}): Promise<CursorRecoveryResult<PublicMenuItem>> {
  try {
    return { page: await fetchPublicMenuPage(storeId, query, requester), restartedFromFirstPage: false }
  } catch (error) {
    const classification = classifyPublicReadError(error)
    if (!query.cursor || !classification.canRestartFromFirstPage) throw error
    callbacks.onRecoveryStart?.()
    const firstPage = restartPublicMenuList(query)
    return { page: await fetchPublicMenuPage(storeId, firstPage, requester), restartedFromFirstPage: true }
  }
}

export interface PublicReadDataSource {
  readonly kind: 'backend-candidate'
  listStores(query?: PublicStoreSearchQuery): Promise<PublicPage<PublicStoreListItem>>
  getStore(storeId: string, coordinates?: Pick<PublicStoreSearchQuery, 'latitude' | 'longitude'>): Promise<PublicStoreDetail>
  listMenus(storeId: string, query?: PublicMenuQuery): Promise<PublicPage<PublicMenuItem>>
}

export function createPublicReadDataSource(requester: PublicReadRequester = defaultRequester): PublicReadDataSource {
  return {
    kind: 'backend-candidate',
    listStores: (query = {}) => fetchPublicStorePage(query, requester),
    getStore: (storeId, coordinates = {}) => fetchPublicStoreDetail(storeId, coordinates, requester),
    listMenus: (storeId, query = {}) => fetchPublicMenuPage(storeId, query, requester),
  }
}
