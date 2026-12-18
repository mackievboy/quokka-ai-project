import { ApiClientError } from './client.ts'
import { requestAuthenticatedJson, type AuthenticatedRequester } from './authenticatedClient.ts'

export type OwnerAdJobState = 'accepted' | 'processing' | 'needs_reconciliation' | 'failed'
export interface OwnerStore { id: string; name: string; categoryCode: string }
export interface OwnerStorePage { items: OwnerStore[]; nextAfter: string | null }
export interface OwnerAdJobCreateInput { menuIds: string[]; featuredMenuId: string; sessionId: string; mood: string | null; promotion: string | null }
export interface OwnerAdJob { id: string; storeId: string; state: OwnerAdJobState; version: number; inputSnapshot: unknown; createdAt: string; updatedAt: string }
export interface OwnerAdJobAdmission { item: OwnerAdJob; replayed: boolean; status: 200 | 202 }
export interface OwnerAdJobEvent { version: number; previousState: OwnerAdJobState | null; state: OwnerAdJobState; happenedAt: string }
export interface OwnerAdJobEventPage { items: OwnerAdJobEvent[]; nextAfterVersion: number | null }

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u
const KEY = /^[A-Za-z0-9._:-]{16,128}$/u
const STATES = ['accepted', 'processing', 'needs_reconciliation', 'failed'] as const
function fail(message = '점주 광고 API 응답 형식이 올바르지 않습니다.'): never { throw new ApiClientError(message, 'invalid-response') }
function record(value: unknown): value is Record<string, unknown> { return Boolean(value) && typeof value === 'object' && !Array.isArray(value) }
function keys(value: Record<string, unknown>, expected: readonly string[]) { return Object.keys(value).length === expected.length && expected.every((key) => key in value) }
function uuid(value: unknown) { if (typeof value !== 'string' || !UUID.test(value)) fail(); return value }
function text(value: unknown, max: number) { if (typeof value !== 'string' || !value || value !== value.trim() || value.length > max || /[\u0000-\u001F\u007F]/u.test(value)) fail(); return value }
function time(value: unknown) { if (typeof value !== 'string' || value.length > 64 || !/(?:Z|[+-]\d{2}:\d{2})$/u.test(value) || !Number.isFinite(Date.parse(value))) fail(); return value }
function state(value: unknown): OwnerAdJobState { if (!STATES.includes(value as OwnerAdJobState)) fail(); return value as OwnerAdJobState }

export function normalizeOwnerAdJobInput(input: OwnerAdJobCreateInput) {
  if (!Array.isArray(input.menuIds) || input.menuIds.length < 1 || input.menuIds.length > 10) throw new TypeError('menuIds length')
  const menu_ids = input.menuIds.map((id) => { if (!UUID.test(id)) throw new TypeError('menu id'); return id })
  if (new Set(menu_ids).size !== menu_ids.length || !UUID.test(input.featuredMenuId) || !menu_ids.includes(input.featuredMenuId) || !UUID.test(input.sessionId)) throw new TypeError('job identifiers')
  const normalize = (value: string | null, max: number) => {
    if (value === null) return null
    const normalized = value.normalize('NFC').trim()
    if (normalized.length > max || /[\u0000-\u001F\u007F]/u.test(normalized)) throw new TypeError('job text')
    return normalized || null
  }
  return { menu_ids, featured_menu_id: input.featuredMenuId, session_id: input.sessionId, mood: normalize(input.mood, 100), promotion: normalize(input.promotion, 1000) }
}

function nullableText(value: unknown, max: number) { return value === null ? null : text(value, max) }
function nullableNumber(value: unknown) { if (value === null) return null; if (typeof value !== 'number' || !Number.isFinite(value)) fail(); return value }
function parseInputSnapshot(value: unknown) {
  if (!record(value) || !keys(value, ['schema_version', 'store', 'menus', 'session', 'featured_menu_id', 'mood', 'promotion']) || value.schema_version !== 1 || !record(value.store) || !record(value.session) || !Array.isArray(value.menus) || value.menus.length < 1 || value.menus.length > 10) fail()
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
  return { schema_version: 1 as const, store, menus, session, featured_menu_id, mood: nullableText(value.mood, 100), promotion: nullableText(value.promotion, 1000) }
}

function parseJob(value: unknown): OwnerAdJob {
  if (!record(value) || !keys(value, ['id', 'store_id', 'state', 'version', 'input_snapshot', 'created_at', 'updated_at']) || !record(value.input_snapshot)) fail()
  if (!Number.isInteger(value.version) || (value.version as number) < 0) fail()
  const storeId = uuid(value.store_id); const inputSnapshot = parseInputSnapshot(value.input_snapshot)
  if (inputSnapshot.store.id !== storeId) fail()
  return { id: uuid(value.id), storeId, state: state(value.state), version: value.version as number, inputSnapshot, createdAt: time(value.created_at), updatedAt: time(value.updated_at) }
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

export async function listOwnerStores(accessToken: string, options: { limit?: number; after?: string; signal?: AbortSignal } = {}, requester: AuthenticatedRequester = requestAuthenticatedJson) {
  const limit = options.limit ?? 20
  if (!Number.isInteger(limit) || limit < 1 || limit > 100 || (options.after && !UUID.test(options.after))) throw new TypeError('owner store page')
  const query = new URLSearchParams({ limit: String(limit) }); if (options.after) query.set('after', options.after)
  const response = await requester<unknown>(`/owner/stores?${query}` as `/${string}`, { method: 'GET', accessToken, signal: options.signal })
  if (response.status !== 200) fail()
  return parseOwnerStorePage(response.data)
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
