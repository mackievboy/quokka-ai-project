import { ApiClientError } from '../../api/client.ts'
import {
  classifyPublicReadError,
  createPublicReadHttpRequester,
  fetchPublicMenuPage,
  fetchPublicStoreDetail,
  type PublicReadRequester,
} from '../../api/publicRead.ts'
import type { PublicBusinessSession, PublicMenuItem } from '../../api/publicReadModels.ts'
import {
  createOwnerAdJobSubmissionAttempt, getOwnerAdJob, listOwnerAdJobEvents,
  normalizeOwnerAdJobInput, type OwnerAdJobCreateInput, type OwnerAdJob,
  type OwnerAdJobState, type OwnerAdJobEvent,
} from '../../api/ownerAdJobs.ts'
import type { AuthenticatedRequester } from '../../api/authenticatedClient.ts'

export const OWNER_ID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
export const ownerAdStateLabel: Record<OwnerAdJobState, string> = {
  accepted: '접수 완료',
  processing: '처리 중',
  needs_reconciliation: '결과 확인 중',
  failed: '작업 실패',
}

export type PublicStoreAdSelectionResult =
  | {
      status: 'ready'
      storeName: string
      menus: readonly PublicMenuItem[]
      sessions: readonly (PublicBusinessSession & { kind: 'current' | 'next' })[]
    }
  | { status: 'private-store' }
  | { status: 'cancelled' }
  | { status: 'error'; message: string }

/**
 * Loads publicly listed menus and current/next business sessions for an already-authorized
 * managed store using existing public-read contracts (`GET /stores/{id}`, `GET /stores/{id}/menus`).
 *
 * Policy boundary:
 * - Never fabricates mock menus/sessions when the store is unlisted/private (404 -> 'private-store').
 * - Backend still enforces JWT + active store_memberships and re-reads DB rows on POST /ad-jobs.
 */
export async function loadPublicStoreAdSelection(
  storeId: string,
  signal?: AbortSignal,
  requester?: PublicReadRequester,
): Promise<PublicStoreAdSelectionResult> {
  if (!OWNER_ID_PATTERN.test(storeId)) return { status: 'error', message: '매장 식별자가 올바르지 않습니다.' }
  const req = requester ?? createPublicReadHttpRequester(signal)
  try {
    const [detail, menuPage] = await Promise.all([
      fetchPublicStoreDetail(storeId, {}, req),
      fetchPublicMenuPage(storeId, { limit: 100 }, req),
    ])
    if (signal?.aborted) return { status: 'cancelled' }
    const sessions: (PublicBusinessSession & { kind: 'current' | 'next' })[] = []
    if (detail.currentSession) sessions.push({ ...detail.currentSession, kind: 'current' })
    if (detail.nextSession && !sessions.some(item => item.id === detail.nextSession?.id)) {
      sessions.push({ ...detail.nextSession, kind: 'next' })
    }
    return {
      status: 'ready',
      storeName: detail.name,
      menus: menuPage.items,
      sessions,
    }
  } catch (error) {
    if (signal?.aborted) return { status: 'cancelled' }
    const classified = classifyPublicReadError(error)
    if (classified.kind === 'cancelled') return { status: 'cancelled' }
    if (classified.kind === 'not-found') return { status: 'private-store' }
    if (classified.kind === 'configuration') {
      return { status: 'error', message: 'Backend 주소 설정을 확인해 주세요.' }
    }
    if (classified.kind === 'timeout' || classified.kind === 'network' || classified.kind === 'unavailable') {
      return { status: 'error', message: '공개 메뉴·영업 회차 조회가 지연되고 있습니다. 잠시 후 다시 시도해 주세요.' }
    }
    return { status: 'error', message: '공개 메뉴·영업 회차 정보를 불러오지 못했습니다.' }
  }
}

export function validatedAdSelection(storeId: string, menuIds: string, featuredMenuId: string, sessionId: string, mood: string, promotion: string) {
  const input: OwnerAdJobCreateInput = {
    menuIds: menuIds.split(',').map(value => value.trim()), featuredMenuId: featuredMenuId.trim(),
    sessionId: sessionId.trim(), mood, promotion,
  }
  if (!OWNER_ID_PATTERN.test(storeId)) throw new TypeError('store id')
  normalizeOwnerAdJobInput(input)
  return input
}

export function ownerAdFailure(error: unknown) {
  if (error instanceof ApiClientError) {
    if (error.status === 401) return '세션이 만료되었습니다. 다시 로그인해 주세요.'
    if (error.status === 403) return '이 매장의 광고 작업에 접근할 권한이 없습니다.'
    if (error.status === 404) return '매장 또는 광고 작업을 조회할 권한이 없습니다.'
    if (error.status === 409) return '이 접수 키에 다른 입력이 등록되어 있습니다. 입력을 확인해 주세요.'
    if (error.status === 422 || error.status === 400) return '선택한 메뉴와 영업 회차를 확인해 주세요.'
    if (error.status === 503) return '서비스를 잠시 이용할 수 없습니다. 같은 접수 키로 다시 확인해 주세요.'
    if (error.kind === 'timeout' || error.kind === 'network') return '응답을 확인하지 못했습니다. 같은 접수 키로 상태를 확인해 주세요.'
    if (error.kind === 'configuration') return '안전한 Backend 주소를 설정해 주세요.'
    if (error.kind === 'cancelled') return '요청이 취소되었습니다.'
  }
  return '광고 작업을 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.'
}

export function createOwnerAdFlow(storeId: string, input: OwnerAdJobCreateInput, key: string, requester?: AuthenticatedRequester) {
  const attempt = createOwnerAdJobSubmissionAttempt(storeId, input, key)
  let controller = new AbortController()
  let generation = 0
  let job: OwnerAdJob | null = null
  let pendingSubmit: Promise<import('../../api/ownerAdJobs.ts').OwnerAdJobAdmission | null> | null = null
  let eventCursor: number | undefined
  let events: OwnerAdJobEvent[] = []
  const begin = () => { controller.abort(); controller = new AbortController(); return { generation: ++generation, signal: controller.signal } }
  const accepts = (run: number) => run === generation && !controller.signal.aborted
  return {
    get job() { return job },
    cancel() { ++generation; controller.abort() },
    submit(token: string) {
      if (pendingSubmit) return pendingSubmit
      const run = begin()
      let pending: Promise<import('../../api/ownerAdJobs.ts').OwnerAdJobAdmission | null>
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
