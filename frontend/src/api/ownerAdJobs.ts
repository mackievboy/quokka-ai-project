import { ApiClientError } from './client.ts'
import { requestAuthenticatedJson, type AuthenticatedRequester } from './authenticatedClient.ts'

export type OwnerAdJobState = 'accepted' | 'processing' | 'needs_reconciliation' | 'failed'
export interface OwnerStore { id: string; name: string; categoryCode: string }
export interface OwnerStorePage { items: OwnerStore[]; nextAfter: string | null }
export interface OwnerMenu {
  id: string
  name: string
  price: number | null
  currency: 'KRW'
  isSelling: boolean
  isSoldOut: boolean
  adSelectable: boolean
}
export interface OwnerMenuPage { items: OwnerMenu[]; nextAfter: string | null }
export interface OwnerBusinessSession {
  id: string
  startAt: string
  endAt: string
  earlyEndAt: string | null
  placeName: string | null
  status: string
  isClosedAll: boolean
  adSelectable: boolean
}
export interface OwnerBusinessSessionPage { items: OwnerBusinessSession[]; nextAfter: string | null }
export interface OwnerAdJobCreateInput {
  menuIds: string[]
  featuredMenuId: string
  sessionId: string
  sourceAssetId?: string | null
  mood: string | null
  promotion: string | null
}
export interface OwnerAdJobSnapshotStore { id: string; name: string; category_code: string; category_name: string }
export interface OwnerAdJobSnapshotMenu { id: string; name: string; price: number | null; currency: 'KRW'; is_sold_out: boolean }
export interface OwnerAdJobSnapshotSession { id: string; start_at: string; end_at: string; region_code: string | null; place_name: string | null; latitude: number | null; longitude: number | null }
export interface OwnerAdJobInputSnapshot {
  schema_version: 1
  store: OwnerAdJobSnapshotStore
  menus: OwnerAdJobSnapshotMenu[]
  session: OwnerAdJobSnapshotSession
  featured_menu_id: string
  source_asset_id?: string | null
  mood: string | null
  promotion: string | null
}
export interface OwnerAdJob {
  id: string
  storeId: string
  sourceAssetId?: string | null
  state: OwnerAdJobState
  version: number
  inputSnapshot: OwnerAdJobInputSnapshot
  createdAt: string
  updatedAt: string
}
export interface OwnerAdJobPage { items: OwnerAdJob[]; nextAfter: string | null }
export interface OwnerAdJobAdmission { item: OwnerAdJob; replayed: boolean; status: 200 | 202 }
export interface OwnerAdJobEvent { version: number; previousState: OwnerAdJobState | null; state: OwnerAdJobState; happenedAt: string }
export interface OwnerAdJobEventPage { items: OwnerAdJobEvent[]; nextAfterVersion: number | null }

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u
const KEY = /^[A-Za-z0-9._:-]{16,128}$/u
const UTC_ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]00:00)$/u
const MAX_MENU_PRICE = 100_000_000
export const OWNER_AD_CREATE_LIMITS = { mood: 20, promotion: 100 } as const
const JOB_REQUIRED_KEYS = ['id', 'store_id', 'state', 'version', 'input_snapshot', 'created_at', 'updated_at'] as const
const JOB_OPTIONAL_KEYS = new Set(['source_asset_id'])
const STATES = ['accepted', 'processing', 'needs_reconciliation', 'failed'] as const
function fail(message = '점주 광고 API 응답 형식이 올바르지 않습니다.'): never { throw new ApiClientError(message, 'invalid-response') }
function record(value: unknown): value is Record<string, unknown> { return Boolean(value) && typeof value === 'object' && !Array.isArray(value) }
function keys(value: Record<string, unknown>, expected: readonly string[]) { return Object.keys(value).length === expected.length && expected.every((key) => key in value) }
function keysWithOptional(value: Record<string, unknown>, required: readonly string[], optional: ReadonlySet<string>) {
  return required.every((key) => key in value) && Object.keys(value).every((key) => required.includes(key) || optional.has(key))
}
function uuid(value: unknown) { if (typeof value !== 'string' || !UUID.test(value)) fail(); return value }
function text(value: unknown, max: number) { if (typeof value !== 'string' || !value || value !== value.trim() || value.length > max || /[\u0000-\u001F\u007F]/u.test(value)) fail(); return value }
function time(value: unknown) { if (typeof value !== 'string' || value.length > 64 || !/(?:Z|[+-]\d{2}:\d{2})$/u.test(value) || !Number.isFinite(Date.parse(value))) fail(); return value }
function utcTime(value: unknown) { if (typeof value !== 'string' || value.length > 64 || !UTC_ISO_TIME.test(value) || !Number.isFinite(Date.parse(value))) fail(); return value }
function state(value: unknown): OwnerAdJobState { if (!STATES.includes(value as OwnerAdJobState)) fail(); return value as OwnerAdJobState }

export function normalizeOwnerAdJobInput(input: OwnerAdJobCreateInput) {
  if (!Array.isArray(input.menuIds) || input.menuIds.length < 1 || input.menuIds.length > 10) throw new TypeError('menuIds length')
  const menu_ids = input.menuIds.map((id) => { if (!UUID.test(id)) throw new TypeError('menu id'); return id })
  if (new Set(menu_ids).size !== menu_ids.length || !UUID.test(input.featuredMenuId) || !menu_ids.includes(input.featuredMenuId) || !UUID.test(input.sessionId)) throw new TypeError('job identifiers')
  const normalize = (value: string | null, max: number) => {
    if (value === null) return null
    const normalized = value.normalize('NFC').trim()
    if (Array.from(normalized).length > max || normalized.length > max || /[\u0000-\u001F\u007F]/u.test(normalized)) throw new TypeError('job text')
    return normalized || null
  }
  const normalizedInput: {
    menu_ids: string[]
    featured_menu_id: string
    session_id: string
    source_asset_id?: string | null
    mood: string | null
    promotion: string | null
  } = {
    menu_ids,
    featured_menu_id: input.featuredMenuId,
    session_id: input.sessionId,
    mood: normalize(input.mood, OWNER_AD_CREATE_LIMITS.mood),
    promotion: normalize(input.promotion, OWNER_AD_CREATE_LIMITS.promotion),
  }
  if (input.sourceAssetId !== undefined) {
    if (input.sourceAssetId !== null && !UUID.test(input.sourceAssetId)) {
      throw new TypeError('sourceAssetId')
    }
    normalizedInput.source_asset_id = input.sourceAssetId
  }
  return normalizedInput
}

function nullableText(value: unknown, max: number) { return value === null ? null : text(value, max) }
function nullableNumber(value: unknown) { if (value === null) return null; if (typeof value !== 'number' || !Number.isFinite(value)) fail(); return value }
const INPUT_SNAPSHOT_REQUIRED_KEYS = ['schema_version', 'store', 'menus', 'session', 'featured_menu_id', 'mood', 'promotion'] as const
const INPUT_SNAPSHOT_OPTIONAL_KEYS = new Set(['source_asset_id'])

function parseInputSnapshot(value: unknown): OwnerAdJobInputSnapshot {
  if (!record(value) || !keysWithOptional(value, INPUT_SNAPSHOT_REQUIRED_KEYS, INPUT_SNAPSHOT_OPTIONAL_KEYS) || value.schema_version !== 1 || !record(value.store) || !record(value.session) || !Array.isArray(value.menus) || value.menus.length < 1 || value.menus.length > 10) fail()
  if (!keys(value.store, ['id', 'name', 'category_code', 'category_name'])) fail()
  const store = { id: uuid(value.store.id), name: text(value.store.name, 200), category_code: text(value.store.category_code, 100), category_name: text(value.store.category_name, 200) }
  if (!keys(value.session, ['id', 'start_at', 'end_at', 'region_code', 'place_name', 'latitude', 'longitude'])) fail()
  const session = { id: uuid(value.session.id), start_at: time(value.session.start_at), end_at: time(value.session.end_at), region_code: nullableText(value.session.region_code, 100), place_name: nullableText(value.session.place_name, 300), latitude: nullableNumber(value.session.latitude), longitude: nullableNumber(value.session.longitude) }
  if (Date.parse(session.end_at) <= Date.parse(session.start_at) || (session.latitude !== null && (session.latitude < -90 || session.latitude > 90)) || (session.longitude !== null && (session.longitude < -180 || session.longitude > 180))) fail()
  const seen = new Set<string>()
  const menus = value.menus.map((menu) => {
    if (!record(menu) || !keys(menu, ['id', 'name', 'price', 'currency', 'is_sold_out']) || menu.currency !== 'KRW' || typeof menu.is_sold_out !== 'boolean' || !(menu.price === null || (Number.isInteger(menu.price) && (menu.price as number) >= 0))) fail()
    const id = uuid(menu.id); if (seen.has(id)) fail(); seen.add(id)
    return { id, name: text(menu.name, 200), price: menu.price as number | null, currency: 'KRW' as const, is_sold_out: menu.is_sold_out }
  })
  const featured_menu_id = uuid(value.featured_menu_id)
  if (!seen.has(featured_menu_id)) fail()
  const snapshot: OwnerAdJobInputSnapshot = { schema_version: 1 as const, store, menus, session, featured_menu_id, mood: nullableText(value.mood, 100), promotion: nullableText(value.promotion, 1000) }
  if ('source_asset_id' in value) {
    snapshot.source_asset_id = value.source_asset_id === null ? null : uuid(value.source_asset_id)
  }
  return snapshot
}

function parseJob(value: unknown): OwnerAdJob {
  if (!record(value) || !keysWithOptional(value, JOB_REQUIRED_KEYS, JOB_OPTIONAL_KEYS) || !record(value.input_snapshot)) fail()
  if (!Number.isInteger(value.version) || (value.version as number) < 0) fail()
  const storeId = uuid(value.store_id); const inputSnapshot = parseInputSnapshot(value.input_snapshot)
  if (inputSnapshot.store.id !== storeId) fail()
  const parsed: OwnerAdJob = { id: uuid(value.id), storeId, state: state(value.state), version: value.version as number, inputSnapshot, createdAt: time(value.created_at), updatedAt: time(value.updated_at) }
  if ('source_asset_id' in value) {
    parsed.sourceAssetId = value.source_asset_id === null ? null : uuid(value.source_asset_id)
  } else if (inputSnapshot.source_asset_id !== undefined) {
    parsed.sourceAssetId = inputSnapshot.source_asset_id
  }
  return parsed
}

export function parseOwnerStorePage(value: unknown): OwnerStorePage {
  if (!record(value) || !keys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100 || !(value.next_after === null || (typeof value.next_after === 'string' && UUID.test(value.next_after)))) fail()
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    if (!record(item) || !keys(item, ['id', 'name', 'category_code'])) fail()
    const id = uuid(item.id)
    if (seen.has(id)) fail(); seen.add(id)
    return { id, name: text(item.name, 200), categoryCode: text(item.category_code, 100) }
  })
  return { items, nextAfter: value.next_after as string | null }
}

export function parseOwnerMenuPage(value: unknown): OwnerMenuPage {
  if (!record(value) || !keys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100 || !(value.next_after === null || (typeof value.next_after === 'string' && UUID.test(value.next_after)))) fail()
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    if (!record(item) || !keys(item, ['id', 'name', 'price', 'currency', 'is_selling', 'is_sold_out', 'ad_selectable'])) fail()
    if (item.currency !== 'KRW' || typeof item.is_selling !== 'boolean' || typeof item.is_sold_out !== 'boolean' || typeof item.ad_selectable !== 'boolean') fail()
    if (!(item.price === null || (Number.isInteger(item.price) && (item.price as number) >= 0 && (item.price as number) <= MAX_MENU_PRICE))) fail()
    const id = uuid(item.id)
    if (seen.has(id)) fail(); seen.add(id)
    return {
      id,
      name: text(item.name, 200),
      price: item.price as number | null,
      currency: 'KRW' as const,
      isSelling: item.is_selling,
      isSoldOut: item.is_sold_out,
      adSelectable: item.ad_selectable,
    }
  })
  return { items, nextAfter: value.next_after as string | null }
}

export function parseOwnerBusinessSessionPage(value: unknown): OwnerBusinessSessionPage {
  if (!record(value) || !keys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100 || !(value.next_after === null || (typeof value.next_after === 'string' && UUID.test(value.next_after)))) fail()
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    if (!record(item) || !keys(item, ['id', 'start_at', 'end_at', 'early_end_at', 'place_name', 'status', 'is_closed_all', 'ad_selectable'])) fail()
    if (typeof item.is_closed_all !== 'boolean' || typeof item.ad_selectable !== 'boolean') fail()
    const id = uuid(item.id)
    if (seen.has(id)) fail(); seen.add(id)
    const startAt = utcTime(item.start_at)
    const endAt = utcTime(item.end_at)
    if (Date.parse(endAt) <= Date.parse(startAt)) fail()
    const earlyEndAt = item.early_end_at === null ? null : utcTime(item.early_end_at)
    return {
      id,
      startAt,
      endAt,
      earlyEndAt,
      placeName: nullableText(item.place_name, 300),
      status: text(item.status, 100),
      isClosedAll: item.is_closed_all,
      adSelectable: item.ad_selectable,
    }
  })
  return { items, nextAfter: value.next_after as string | null }
}

export function parseOwnerAdJobPage(value: unknown, expectedStoreId?: string): OwnerAdJobPage {
  if (!record(value) || !keys(value, ['items', 'next_after']) || !Array.isArray(value.items) || value.items.length > 100 || !(value.next_after === null || (typeof value.next_after === 'string' && UUID.test(value.next_after)))) fail()
  const seen = new Set<string>()
  const items = value.items.map((item) => {
    const parsed = parseJob(item)
    if (seen.has(parsed.id)) fail(); seen.add(parsed.id)
    if (expectedStoreId && parsed.storeId !== expectedStoreId) fail()
    return parsed
  })
  return { items, nextAfter: value.next_after as string | null }
}

export function parseOwnerAdJobResponse(value: unknown) {
  if (!record(value) || !keys(value, ['item'])) fail()
  return parseJob(value.item)
}

export function parseOwnerAdJobAdmission(value: unknown, statusCode: number): OwnerAdJobAdmission {
  if ((statusCode !== 200 && statusCode !== 202) || !record(value) || !keys(value, ['item', 'replayed']) || typeof value.replayed !== 'boolean') fail()
  if ((statusCode === 202 && value.replayed) || (statusCode === 200 && !value.replayed)) fail()
  return { item: parseJob(value.item), replayed: value.replayed, status: statusCode }
}

export function parseOwnerAdJobEvents(value: unknown): OwnerAdJobEventPage {
  if (!record(value) || !keys(value, ['items', 'next_after_version']) || !Array.isArray(value.items) || value.items.length > 100 || !(value.next_after_version === null || (Number.isInteger(value.next_after_version) && (value.next_after_version as number) >= 0))) fail()
  let previousVersion = -1
  const items = value.items.map((item) => {
    if (!record(item) || !keys(item, ['version', 'previous_state', 'state', 'happened_at']) || !Number.isInteger(item.version) || (item.version as number) < 0 || (item.version as number) <= previousVersion) fail()
    previousVersion = item.version as number
    return { version: previousVersion, previousState: item.previous_state === null ? null : state(item.previous_state), state: state(item.state), happenedAt: time(item.happened_at) }
  })
  return { items, nextAfterVersion: value.next_after_version as number | null }
}

function storePath(storeId: string) { if (!UUID.test(storeId)) throw new TypeError('storeId'); return `/owner/stores/${storeId}` as const }
function jobPath(storeId: string, jobId: string) { if (!UUID.test(jobId)) throw new TypeError('jobId'); return `${storePath(storeId)}/ad-jobs/${jobId}` as `/${string}` }
function buildCursorPageQuery(options: { limit?: number; after?: string }, label: string) {
  const limit = options.limit ?? 20
  if (!Number.isInteger(limit) || limit < 1 || limit > 100 || (options.after !== undefined && !UUID.test(options.after))) throw new TypeError(label)
  const query = new URLSearchParams({ limit: String(limit) })
  if (options.after !== undefined) query.set('after', options.after)
  return query
}

export async function listOwnerStores(accessToken: string, options: { limit?: number; after?: string; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson) {
  const query = buildCursorPageQuery(options, 'owner store page')
  const response = await requester<unknown>(`/owner/stores?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerStorePage(response.data)
}

export async function listOwnerMenus(storeId: string, accessToken: string, options: { limit?: number; after?: string; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson): Promise<OwnerMenuPage> {
  const query = buildCursorPageQuery(options, 'owner menu page')
  const response = await requester<unknown>(`${storePath(storeId)}/menus?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerMenuPage(response.data)
}

export async function listOwnerBusinessSessions(storeId: string, accessToken: string, options: { limit?: number; after?: string; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson): Promise<OwnerBusinessSessionPage> {
  const query = buildCursorPageQuery(options, 'owner business session page')
  const response = await requester<unknown>(`${storePath(storeId)}/business-sessions?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerBusinessSessionPage(response.data)
}

export async function listOwnerAdJobs(storeId: string, accessToken: string, options: { limit?: number; after?: string; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson): Promise<OwnerAdJobPage> {
  const query = buildCursorPageQuery(options, 'owner ad job page')
  const response = await requester<unknown>(`${storePath(storeId)}/ad-jobs?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerAdJobPage(response.data, storeId)
}

export async function submitOwnerAdJob(storeId: string, input: OwnerAdJobCreateInput, idempotencyKey: string, accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
  if (!KEY.test(idempotencyKey)) throw new TypeError('idempotencyKey')
  const response = await requester<unknown>(`${storePath(storeId)}/ad-jobs` as `/${string}`, { method: 'POST', accessToken, signal, headers: { 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey }, body: JSON.stringify(normalizeOwnerAdJobInput(input)) })
  const admission = parseOwnerAdJobAdmission(response.data, response.status)
  if (admission.item.storeId !== storeId) fail()
  return admission
}

export async function getOwnerAdJob(storeId: string, jobId: string, accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
  const response = await requester<unknown>(jobPath(storeId, jobId), { method: 'GET', accessToken, signal })
  if (response.status !== 200) fail()
  const job = parseOwnerAdJobResponse(response.data)
  if (job.storeId !== storeId || job.id !== jobId) fail()
  return job
}

export async function listOwnerAdJobEvents(storeId: string, jobId: string, accessToken: string, options: { limit?: number; afterVersion?: number; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson) {
  const limit = options.limit ?? 50
  if (!Number.isInteger(limit) || limit < 1 || limit > 100 || (options.afterVersion !== undefined && (!Number.isInteger(options.afterVersion) || options.afterVersion < 0 || options.afterVersion > 2_147_483_647))) throw new TypeError('event page')
  const query = new URLSearchParams({ limit: String(limit) }); if (options.afterVersion !== undefined) query.set('after_version', String(options.afterVersion))
  const response = await requester<unknown>(`${jobPath(storeId, jobId)}/events?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerAdJobEvents(response.data)
}

export function createOwnerAdJobSubmissionAttempt(storeId: string, input: OwnerAdJobCreateInput, idempotencyKey: string) {
  const immutableInput = { ...input, menuIds: [...input.menuIds] }
  let pending: Promise<OwnerAdJobAdmission> | null = null
  return {
    submit(accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
      if (pending) return pending
      const run = submitOwnerAdJob(storeId, immutableInput, idempotencyKey, accessToken, requester, signal)
      let wrapped: Promise<OwnerAdJobAdmission>
      wrapped = run.finally(() => { if (pending === wrapped) pending = null })
      pending = wrapped
      return wrapped
    },
    retry(accessToken: string, requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal) {
      return this.submit(accessToken, requester, signal)
    },
  }
}
