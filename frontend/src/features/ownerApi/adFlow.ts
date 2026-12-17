import { ApiClientError } from '../../api/client.ts'
import {
  createOwnerAdJobSubmissionAttempt,
  getOwnerAdJob,
  listOwnerAdJobEvents,
  listOwnerAdJobs,
  listOwnerBusinessSessions,
  listOwnerMenus,
  normalizeOwnerAdJobInput,
  type OwnerAdJob,
  type OwnerAdJobAdmission,
  type OwnerAdJobCreateInput,
  type OwnerAdJobEvent,
  type OwnerAdJobState,
  type OwnerBusinessSession,
  type OwnerMenu,
} from '../../api/ownerAdJobs.ts'
import type { AuthenticatedRequester } from '../../api/authenticatedClient.ts'

export const OWNER_ID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
export const ownerAdStateLabel: Record<OwnerAdJobState, string> = {
  accepted: '접수 완료',
  processing: '처리 중',
  needs_reconciliation: '결과 확인 중',
  failed: '작업 실패',
}

export type OwnerListErrorKind =
  | 'auth'
  | 'forbidden'
  | 'not-found'
  | 'invalid-query'
  | 'unavailable'
  | 'network'
  | 'configuration'
  | 'invalid-response'
  | 'error'

export type OwnerPageLoadResult<T> =
  | { status: 'ok'; items: readonly T[]; nextAfter: string | null }
  | { status: 'cancelled' }
  | { status: 'error'; kind: OwnerListErrorKind; httpStatus?: number; message: string }

function classifyOwnerListError(error: unknown, resourceLabel: string): Exclude<OwnerPageLoadResult<never>, { status: 'ok' }> {
  if (error instanceof ApiClientError) {
    if (error.kind === 'cancelled') return { status: 'cancelled' }
    if (error.status === 401) {
      return { status: 'error', kind: 'auth', httpStatus: 401, message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }
    }
    if (error.status === 403) {
      return { status: 'error', kind: 'forbidden', httpStatus: 403, message: `이 매장의 ${resourceLabel}에 접근할 권한이 없습니다.` }
    }
    if (error.status === 404) {
      return { status: 'error', kind: 'not-found', httpStatus: 404, message: `매장을 찾을 수 없거나 ${resourceLabel} 조회 권한이 없습니다.` }
    }
    if (error.status === 400) {
      return { status: 'error', kind: 'invalid-query', httpStatus: 400, message: `${resourceLabel} 조회 커서가 올바르지 않습니다. 처음부터 다시 불러와 주세요.` }
    }
    if (error.status === 503) {
      return { status: 'error', kind: 'unavailable', httpStatus: 503, message: `${resourceLabel} 조회 서비스를 잠시 이용할 수 없습니다. 잠시 후 다시 시도해 주세요.` }
    }
    if (error.kind === 'timeout' || error.kind === 'network') {
      return { status: 'error', kind: 'network', message: `${resourceLabel} 조회가 지연되고 있습니다. 네트워크를 확인한 뒤 다시 시도해 주세요.` }
    }
    if (error.kind === 'configuration') {
      return { status: 'error', kind: 'configuration', message: '안전한 Backend 주소를 설정해 주세요.' }
    }
    if (error.kind === 'invalid-response') {
      return { status: 'error', kind: 'invalid-response', message: `${resourceLabel} 응답 형식이 올바르지 않습니다.` }
    }
    return { status: 'error', kind: 'error', httpStatus: error.status, message: `${resourceLabel}을(를) 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.` }
  }
  return { status: 'error', kind: 'error', message: `${resourceLabel}을(를) 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.` }
}

export async function loadOwnerMenuPage(
  storeId: string,
  accessToken: string,
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester?: AuthenticatedRequester,
): Promise<OwnerPageLoadResult<OwnerMenu>> {
  if (options.signal?.aborted) return { status: 'cancelled' }
  if (!OWNER_ID_PATTERN.test(storeId) || (options.after !== undefined && !OWNER_ID_PATTERN.test(options.after))) {
    return { status: 'error', kind: 'invalid-query', message: '메뉴 조회 요청 값이 올바르지 않습니다.' }
  }
  try {
    const page = await listOwnerMenus(storeId, accessToken, options, requester)
    if (options.signal?.aborted) return { status: 'cancelled' }
    return { status: 'ok', items: page.items, nextAfter: page.nextAfter }
  } catch (error) {
    if (options.signal?.aborted) return { status: 'cancelled' }
    return classifyOwnerListError(error, '메뉴 목록')
  }
}

export async function loadOwnerBusinessSessionPage(
  storeId: string,
  accessToken: string,
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester?: AuthenticatedRequester,
): Promise<OwnerPageLoadResult<OwnerBusinessSession>> {
  if (options.signal?.aborted) return { status: 'cancelled' }
  if (!OWNER_ID_PATTERN.test(storeId) || (options.after !== undefined && !OWNER_ID_PATTERN.test(options.after))) {
    return { status: 'error', kind: 'invalid-query', message: '영업 회차 조회 요청 값이 올바르지 않습니다.' }
  }
  try {
    const page = await listOwnerBusinessSessions(storeId, accessToken, options, requester)
    if (options.signal?.aborted) return { status: 'cancelled' }
    return { status: 'ok', items: page.items, nextAfter: page.nextAfter }
  } catch (error) {
    if (options.signal?.aborted) return { status: 'cancelled' }
    return classifyOwnerListError(error, '영업 회차 목록')
  }
}

export async function loadOwnerAdJobPage(
  storeId: string,
  accessToken: string,
  options: { limit?: number; after?: string; signal?: AbortSignal } = {},
  requester?: AuthenticatedRequester,
): Promise<OwnerPageLoadResult<OwnerAdJob>> {
  if (options.signal?.aborted) return { status: 'cancelled' }
  if (!OWNER_ID_PATTERN.test(storeId) || (options.after !== undefined && !OWNER_ID_PATTERN.test(options.after))) {
    return { status: 'error', kind: 'invalid-query', message: '광고 작업 이력 조회 요청 값이 올바르지 않습니다.' }
  }
  try {
    const page = await listOwnerAdJobs(storeId, accessToken, options, requester)
    if (options.signal?.aborted) return { status: 'cancelled' }
    return { status: 'ok', items: page.items, nextAfter: page.nextAfter }
  } catch (error) {
    if (options.signal?.aborted) return { status: 'cancelled' }
    return classifyOwnerListError(error, '광고 작업 이력')
  }
}

export function describeMenuUnavailability(menu: OwnerMenu): string | null {
  if (menu.adSelectable) return null
  const reasons: string[] = []
  if (!menu.isSelling) reasons.push('판매 중단')
  if (menu.isSoldOut) reasons.push('품절')
  if (menu.price === null) reasons.push('가격 미입력')
  return reasons.length > 0 ? reasons.join(' · ') : '선택 불가'
}

export const MAX_AD_SESSION_DURATION_MS = 24 * 60 * 60 * 1000

export function isAdSessionDurationWithinLimit(session: Pick<OwnerBusinessSession, 'startAt' | 'endAt'>): boolean {
  const startMs = Date.parse(session.startAt)
  const endMs = Date.parse(session.endAt)
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return false
  return endMs - startMs <= MAX_AD_SESSION_DURATION_MS
}

export function isAdSessionSelectable(session: OwnerBusinessSession): boolean {
  return session.adSelectable && isAdSessionDurationWithinLimit(session)
}

export function describeSessionUnavailability(session: OwnerBusinessSession, nowMs: number = Date.now()): string | null {
  const exceedsDurationLimit = !isAdSessionDurationWithinLimit(session)
  if (session.adSelectable && !exceedsDurationLimit) return null
  const reasons: string[] = []
  if (exceedsDurationLimit) reasons.push('24시간 초과')
  if (session.isClosedAll) reasons.push('임시 휴무')
  if (session.earlyEndAt !== null) reasons.push('조기 종료')
  const normalizedStatus = session.status.toLowerCase()
  if (normalizedStatus === 'cancelled' || normalizedStatus === 'canceled') {
    reasons.push('취소됨')
  } else if (normalizedStatus !== 'confirmed') {
    reasons.push('미확정')
  }
  const endMs = Date.parse(session.endAt)
  if (Number.isFinite(endMs) && endMs <= nowMs) {
    reasons.push('영업 종료')
  }
  return reasons.length > 0 ? reasons.join(' · ') : '선택 불가'
}

const KST_OFFSET_MS = 9 * 60 * 60 * 1000
const KST_WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'] as const

function toKstParts(date: Date) {
  try {
    const formatter = new Intl.DateTimeFormat('ko-KR', {
      timeZone: 'Asia/Seoul',
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    })
    const map = new Map(formatter.formatToParts(date).map(part => [part.type, part.value]))
    const year = map.get('year')
    const month = map.get('month')
    const day = map.get('day')
    const weekday = map.get('weekday')
    const rawHour = map.get('hour')
    const minute = map.get('minute')
    if (year && month && day && weekday && rawHour && minute) {
      const monthNum = Number(month)
      const dayNum = Number(day)
      const hour = rawHour === '24' ? '00' : rawHour.padStart(2, '0')
      return {
        year,
        month: String(monthNum),
        day: String(dayNum),
        monthPad: String(monthNum).padStart(2, '0'),
        dayPad: String(dayNum).padStart(2, '0'),
        weekday,
        hour,
        minute: minute.padStart(2, '0'),
      }
    }
  } catch {
    // Fall back to deterministic UTC+9 math (Korea has no DST).
  }
  const shifted = new Date(date.getTime() + KST_OFFSET_MS)
  const year = String(shifted.getUTCFullYear())
  const monthNum = shifted.getUTCMonth() + 1
  const dayNum = shifted.getUTCDate()
  return {
    year,
    month: String(monthNum),
    day: String(dayNum),
    monthPad: String(monthNum).padStart(2, '0'),
    dayPad: String(dayNum).padStart(2, '0'),
    weekday: KST_WEEKDAYS[shifted.getUTCDay()] ?? '',
    hour: String(shifted.getUTCHours()).padStart(2, '0'),
    minute: String(shifted.getUTCMinutes()).padStart(2, '0'),
  }
}

export function formatKstDateTime(iso: string): string {
  const date = new Date(iso)
  if (!Number.isFinite(date.getTime())) return iso
  const p = toKstParts(date)
  return `${p.year}.${p.monthPad}.${p.dayPad} ${p.hour}:${p.minute} KST`
}

export function formatKstSessionRange(startIso: string, endIso: string, earlyEndIso?: string | null): string {
  const start = new Date(startIso)
  const end = new Date(endIso)
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime())) return `${startIso} ~ ${endIso}`
  const s = toKstParts(start)
  const e = toKstParts(end)
  const sameDay = s.year === e.year && s.monthPad === e.monthPad && s.dayPad === e.dayPad
  const base = sameDay
    ? `${s.month}월 ${s.day}일 (${s.weekday}) ${s.hour}:${s.minute}–${e.hour}:${e.minute} KST`
    : `${s.month}월 ${s.day}일 (${s.weekday}) ${s.hour}:${s.minute} – ${e.month}월 ${e.day}일 (${e.weekday}) ${e.hour}:${e.minute} KST`
  if (earlyEndIso) {
    const early = new Date(earlyEndIso)
    if (Number.isFinite(early.getTime())) {
      const ee = toKstParts(early)
      return `${base} (조기 종료 ${ee.hour}:${ee.minute})`
    }
  }
  return base
}

export function validatedAdSelection(
  storeId: string,
  menuIds: string,
  featuredMenuId: string,
  sessionId: string,
  mood: string,
  promotion: string,
  sourceAssetId?: string | null,
) {
  const input: OwnerAdJobCreateInput = {
    menuIds: menuIds.split(',').map(value => value.trim()),
    featuredMenuId: featuredMenuId.trim(),
    sessionId: sessionId.trim(),
    ...(sourceAssetId !== undefined ? { sourceAssetId: sourceAssetId === null ? null : sourceAssetId.trim() } : {}),
    mood,
    promotion,
  }
  if (!OWNER_ID_PATTERN.test(storeId)) throw new TypeError('store id')
  normalizeOwnerAdJobInput(input)
  return input
}

export type OwnerAdSubmissionFailureKind =
  | 'rejected'
  | 'auth'
  | 'forbidden'
  | 'not-found'
  | 'indeterminate'
  | 'cancelled'
  | 'configuration'
  | 'error'

export interface OwnerAdSubmissionFailure {
  kind: OwnerAdSubmissionFailureKind
  /** True when the server explicitly rejected the submission and created no job. */
  isDefinitiveRejection: boolean
  httpStatus?: number
  backendCode?: string
  fields: readonly string[]
  message: string
}

export function classifyOwnerAdSubmissionFailure(error: unknown): OwnerAdSubmissionFailure {
  if (error instanceof ApiClientError) {
    if (error.kind === 'cancelled') {
      return { kind: 'cancelled', isDefinitiveRejection: false, fields: [], message: '요청이 취소되었습니다.' }
    }
    if (error.status === 401) {
      return { kind: 'auth', isDefinitiveRejection: true, httpStatus: 401, backendCode: error.backendCode, fields: error.fields, message: '세션이 만료되었습니다. 다시 로그인해 주세요.' }
    }
    if (error.status === 403) {
      return { kind: 'forbidden', isDefinitiveRejection: true, httpStatus: 403, backendCode: error.backendCode, fields: error.fields, message: '이 매장의 광고 작업에 접근할 권한이 없습니다.' }
    }
    if (error.status === 404) {
      return { kind: 'not-found', isDefinitiveRejection: true, httpStatus: 404, backendCode: error.backendCode, fields: error.fields, message: '매장 또는 광고 작업을 조회할 권한이 없습니다.' }
    }
    if (error.status === 409) {
      return { kind: 'rejected', isDefinitiveRejection: true, httpStatus: 409, backendCode: error.backendCode, fields: error.fields, message: '이 접수 키에 다른 입력이 등록되어 있습니다. 입력을 확인해 주세요.' }
    }
    if (error.status === 413) {
      return { kind: 'rejected', isDefinitiveRejection: true, httpStatus: 413, backendCode: error.backendCode, fields: error.fields, message: '첨부한 원본 사진 크기가 허용 한도를 초과했습니다. 다른 사진으로 다시 시도해 주세요.' }
    }
    if (error.status === 415) {
      return { kind: 'rejected', isDefinitiveRejection: true, httpStatus: 415, backendCode: error.backendCode, fields: error.fields, message: '지원하지 않는 요청 형식입니다. 입력을 확인해 주세요.' }
    }
    if (error.status === 422 || error.status === 400) {
      let message = '선택한 메뉴와 영업 회차를 확인해 주세요.'
      if (error.backendCode === 'INVALID_SELECTION') {
        if (error.fields.includes('session_id')) {
          message = '선택한 영업 회차를 광고에 사용할 수 없습니다. 24시간 이내의 확정된 영업 회차를 선택해 주세요.'
        } else if (error.fields.includes('source_asset_id')) {
          message = '첨부한 원본 사진을 광고 접수에 사용할 수 없습니다. 사진을 다시 확인하거나 해제한 뒤 시도해 주세요.'
        } else if (error.fields.includes('menu_ids') || error.fields.includes('featured_menu_id')) {
          message = '선택한 메뉴 또는 대표 메뉴가 광고 접수 조건을 충족하지 않습니다. 최신 메뉴 목록을 확인해 주세요.'
        } else {
          message = '선택한 메뉴 또는 영업 회차가 광고 접수 조건을 충족하지 않습니다. 최신 목록을 확인해 주세요.'
        }
      } else if (error.backendCode === 'INVALID_SOURCE_ASSET' || error.fields.includes('source_asset_id')) {
        message = '첨부한 원본 사진을 광고 접수에 사용할 수 없습니다. 사진을 다시 확인하거나 해제한 뒤 시도해 주세요.'
      } else if (error.backendCode === 'VALIDATION_ERROR') {
        message = '광고 접수 요청 형식이 서버 기준과 맞지 않습니다. 입력값과 첨부 사진 상태를 확인해 주세요.'
      }
      return { kind: 'rejected', isDefinitiveRejection: true, httpStatus: error.status, backendCode: error.backendCode, fields: error.fields, message }
    }
    if (error.status === 500) {
      return { kind: 'indeterminate', isDefinitiveRejection: false, httpStatus: 500, backendCode: error.backendCode, fields: error.fields, message: '서버 내부 오류로 접수 결과를 확인하지 못했습니다. 같은 접수 키로 상태를 다시 확인해 주세요.' }
    }
    if (error.status === 503) {
      return { kind: 'indeterminate', isDefinitiveRejection: false, httpStatus: 503, backendCode: error.backendCode, fields: error.fields, message: '서비스를 잠시 이용할 수 없습니다. 같은 접수 키로 다시 확인해 주세요.' }
    }
    if (error.kind === 'invalid-response') {
      return { kind: 'indeterminate', isDefinitiveRejection: false, fields: [], message: '광고 작업 응답 형식이 올바르지 않습니다. 같은 접수 키로 상태를 다시 확인해 주세요.' }
    }
    if (error.kind === 'timeout' || error.kind === 'network') {
      return { kind: 'indeterminate', isDefinitiveRejection: false, fields: [], message: '응답을 확인하지 못했습니다. 같은 접수 키로 상태를 확인해 주세요.' }
    }
    if (error.kind === 'configuration') {
      return { kind: 'configuration', isDefinitiveRejection: true, fields: [], message: '안전한 Backend 주소를 설정해 주세요.' }
    }
  }
  return { kind: 'error', isDefinitiveRejection: false, fields: [], message: '광고 작업을 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.' }
}

export function ownerAdFailure(error: unknown) {
  return classifyOwnerAdSubmissionFailure(error).message
}

export interface OwnerAdJobFlow {
  readonly readOnly: boolean
  readonly job: OwnerAdJob | null
  cancel(): void
  submit?: (token: string) => Promise<OwnerAdJobAdmission | null>
  refresh(token: string): Promise<{ job: OwnerAdJob; events: OwnerAdJobEvent[]; nextAfterVersion: number | null } | null>
}

export function createOwnerAdFlow(storeId: string, input: OwnerAdJobCreateInput, key: string, requester?: AuthenticatedRequester): OwnerAdJobFlow {
  const attempt = createOwnerAdJobSubmissionAttempt(storeId, input, key)
  let controller = new AbortController()
  let generation = 0
  let job: OwnerAdJob | null = null
  let pendingSubmit: Promise<OwnerAdJobAdmission | null> | null = null
  let eventCursor: number | undefined
  let events: OwnerAdJobEvent[] = []
  const begin = () => { controller.abort(); controller = new AbortController(); return { generation: ++generation, signal: controller.signal } }
  const accepts = (run: number) => run === generation && !controller.signal.aborted
  return {
    readOnly: false,
    get job() { return job },
    cancel() { ++generation; controller.abort() },
    submit(token: string) {
      if (pendingSubmit) return pendingSubmit
      const run = begin()
      let pending: Promise<OwnerAdJobAdmission | null>
      pending = attempt.submit(token, requester, run.signal).then(result => {
        if (!accepts(run.generation)) return null
        job = result.item
        return result
      }).finally(() => { if (pendingSubmit === pending) pendingSubmit = null })
      pendingSubmit = pending
      return pending
    },
    async refresh(token: string) {
      if (!job) throw new TypeError('job not admitted')
      const run = begin()
      const current = await getOwnerAdJob(storeId, job.id, token, requester, run.signal)
      const page = await listOwnerAdJobEvents(storeId, job.id, token, { limit: 100, afterVersion: eventCursor, signal: run.signal }, requester)
      if (!accepts(run.generation)) return null
      job = current
      const next = page.items.filter(event => eventCursor === undefined || event.version > eventCursor)
      events = [...events, ...next]
      eventCursor = page.nextAfterVersion ?? next.at(-1)?.version ?? eventCursor
      return { job: current, events: [...events], nextAfterVersion: page.nextAfterVersion }
    },
  }
}

export function createOwnerExistingAdJobFlow(storeId: string, existingJob: OwnerAdJob, requester?: AuthenticatedRequester): OwnerAdJobFlow {
  if (!OWNER_ID_PATTERN.test(storeId) || !OWNER_ID_PATTERN.test(existingJob.id) || existingJob.storeId !== storeId) {
    throw new TypeError('existing job store mismatch')
  }
  let controller = new AbortController()
  let generation = 0
  let job: OwnerAdJob = existingJob
  let eventCursor: number | undefined
  let events: OwnerAdJobEvent[] = []
  const begin = () => { controller.abort(); controller = new AbortController(); return { generation: ++generation, signal: controller.signal } }
  const accepts = (run: number) => run === generation && !controller.signal.aborted
  return {
    readOnly: true,
    get job() { return job },
    cancel() { ++generation; controller.abort() },
    async refresh(token: string) {
      const run = begin()
      const current = await getOwnerAdJob(storeId, job.id, token, requester, run.signal)
      const page = await listOwnerAdJobEvents(storeId, job.id, token, { limit: 100, afterVersion: eventCursor, signal: run.signal }, requester)
      if (!accepts(run.generation)) return null
      job = current
      const next = page.items.filter(event => eventCursor === undefined || event.version > eventCursor)
      events = [...events, ...next]
      eventCursor = page.nextAfterVersion ?? next.at(-1)?.version ?? eventCursor
      return { job: current, events: [...events], nextAfterVersion: page.nextAfterVersion }
    },
  }
}
