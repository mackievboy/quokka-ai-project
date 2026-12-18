import { requestAuthenticatedJson, type AuthenticatedRequester } from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u
export const INSTAGRAM_PLAN_HASH_PATTERN = /^[0-9a-f]{64}$/u
const SHA256_PATTERN = /^[0-9a-f]{64}$/u
const MEDIA_ID_PATTERN = /^[0-9]{1,32}$/u

export const INSTAGRAM_PUBLICATION_STATES = [
  'prepared',
  'sending',
  'unknown',
  'published_id_unknown',
  'published',
  'not_sent',
  'rejected',
] as const

export type OwnerInstagramPublicationState = typeof INSTAGRAM_PUBLICATION_STATES[number]

export interface OwnerInstagramPublication {
  state: OwnerInstagramPublicationState
  caption: string
  planHash: string
  revision: number
  imageSha256: string
  mediaId: string | null
}

export type OwnerInstagramErrorKind =
  | 'cancelled'
  | 'auth'
  | 'forbidden'
  | 'not-found'
  | 'confirmation-pending'
  | 'input-changed'
  | 'expired'
  | 'restart-forbidden'
  | 'limit'
  | 'approval-revoked'
  | 'stale-approval'
  | 'conflict'
  | 'unavailable'
  | 'network'
  | 'configuration'
  | 'invalid-response'
  | 'error'

export interface OwnerInstagramFailure {
  kind: OwnerInstagramErrorKind
  httpStatus?: number
  backendCode?: string
  message: string
  blocksRepublish: boolean
}

const PUBLICATION_KEYS = [
  'state',
  'caption',
  'plan_hash',
  'revision',
  'image_sha256',
  'media_id',
] as const

function invalid(): never {
  throw new ApiClientError('Instagram 게시 응답 형식이 올바르지 않습니다.', 'invalid-response')
}

function record(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function exactKeys(value: Record<string, unknown>, expected: readonly string[]) {
  return Object.keys(value).length === expected.length && expected.every(key => key in value)
}

function instagramBasePath(storeId: string, jobId: string): `/${string}` {
  if (!UUID.test(storeId) || !UUID.test(jobId)) {
    throw new TypeError('owner instagram identifiers')
  }
  return `/owner/stores/${storeId}/ad-jobs/${jobId}/instagram`
}

/**
 * PR #114 strict header rule:
 * `If-Match: "<64-lowercase-hex>"` with surrounding double quotes.
 * Validates locally before issuing any HTTP request.
 */
export function formatInstagramIfMatchHeader(planHash: string): string {
  if (typeof planHash !== 'string' || !INSTAGRAM_PLAN_HASH_PATTERN.test(planHash)) {
    throw new TypeError('Instagram plan_hash must be a 64-character lowercase hex string.')
  }
  return `"${planHash}"`
}

export function parseOwnerInstagramPublication(value: unknown): OwnerInstagramPublication {
  if (!record(value) || !exactKeys(value, PUBLICATION_KEYS)) invalid()
  if (!INSTAGRAM_PUBLICATION_STATES.includes(value.state as OwnerInstagramPublicationState)) invalid()
  if (typeof value.caption !== 'string' || !value.caption.trim()) invalid()
  if (typeof value.plan_hash !== 'string' || !INSTAGRAM_PLAN_HASH_PATTERN.test(value.plan_hash)) invalid()
  if (typeof value.revision !== 'number' || !Number.isInteger(value.revision) || value.revision < 0) invalid()
  if (typeof value.image_sha256 !== 'string' || !SHA256_PATTERN.test(value.image_sha256)) invalid()
  if (!(value.media_id === null || (typeof value.media_id === 'string' && MEDIA_ID_PATTERN.test(value.media_id)))) invalid()
  return {
    state: value.state as OwnerInstagramPublicationState,
    caption: value.caption,
    planHash: value.plan_hash,
    revision: value.revision,
    imageSha256: value.image_sha256,
    mediaId: value.media_id as string | null,
  }
}

/**
 * Explicit approval is ONLY allowed when a server-prepared plan exists in `prepared` state
 * with a valid 64-char lowercase hex plan_hash. Never approve from sending/unknown/published/rejected/not_sent.
 */
export function canExplicitlyApproveInstagram(publication: OwnerInstagramPublication | null): boolean {
  return Boolean(
    publication
    && publication.state === 'prepared'
    && INSTAGRAM_PLAN_HASH_PATTERN.test(publication.planHash),
  )
}

export function isInstagramRepublishBlocked(
  publication: OwnerInstagramPublication | null,
  failure: OwnerInstagramFailure | null,
): boolean {
  if (failure?.blocksRepublish) return true
  if (!publication) return false
  return publication.state !== 'prepared'
}

export function describeInstagramPublicationState(state: OwnerInstagramPublicationState): {
  label: string
  tone: 'green' | 'orange' | 'red' | 'gray'
  description: string
} {
  if (state === 'prepared') {
    return {
      label: '게시 준비 완료',
      tone: 'orange',
      description: '서버가 확정한 문구와 이미지로 게시 계획이 준비되었습니다. 자동 승인하지 않으며, 점주가 직접 승인 버튼을 눌러야만 게시를 요청합니다.',
    }
  }
  if (state === 'sending') {
    return {
      label: '게시 전송 중',
      tone: 'orange',
      description: 'Instagram 게시 전송이 진행 중입니다. 자동 재전송이나 중복 승인을 차단합니다.',
    }
  }
  if (state === 'unknown') {
    return {
      label: '게시 결과 불명',
      tone: 'red',
      description: '외부 Instagram 응답을 확인하지 못했습니다. 중복 게시를 막기 위해 자동 재게시와 재승인을 모두 차단합니다. 상태 조회로만 확인하세요.',
    }
  }
  if (state === 'published_id_unknown') {
    return {
      label: '게시 확인 중 (ID 미확정)',
      tone: 'orange',
      description: '게시가 접수되었으나 외부 게시물 식별자 확인이 남아 있습니다. 자동 재게시를 차단합니다.',
    }
  }
  if (state === 'published') {
    return {
      label: '게시 완료',
      tone: 'green',
      description: '서비스 제공자 비즈니스 계정에 게시가 완료되었습니다. 동일 작업은 중복 게시하지 않습니다.',
    }
  }
  if (state === 'not_sent') {
    return {
      label: '전송 중단됨',
      tone: 'red',
      description: '전송이 완료되지 않았습니다. 자동 재게시하지 않으며 서버 상태 확인이 필요합니다.',
    }
  }
  return {
    label: '게시 거절됨',
    tone: 'red',
    description: '외부 정책 또는 검증 사유로 게시가 거절되었습니다. 자동 재게시하지 않습니다.',
  }
}

export async function getOwnerInstagramStatus(
  storeId: string,
  jobId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPublication> {
  const response = await requester<unknown>(instagramBasePath(storeId, jobId), {
    method: 'GET',
    accessToken,
    signal,
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPublication(response.data)
}

export async function prepareOwnerInstagram(
  storeId: string,
  jobId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPublication> {
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/prepare` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPublication(response.data)
}

export async function approveOwnerInstagram(
  storeId: string,
  jobId: string,
  planHash: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPublication> {
  const ifMatch = formatInstagramIfMatchHeader(planHash)
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/approve` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
    headers: { 'If-Match': ifMatch },
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPublication(response.data)
}

export function classifyOwnerInstagramError(error: unknown): OwnerInstagramFailure {
  if (error instanceof ApiClientError) {
    if (error.kind === 'cancelled') {
      return { kind: 'cancelled', message: 'Instagram 요청이 취소되었습니다.', blocksRepublish: false }
    }
    if (error.status === 401) {
      return { kind: 'auth', httpStatus: 401, backendCode: error.backendCode, message: '세션이 만료되었습니다. 다시 로그인해 주세요.', blocksRepublish: false }
    }
    if (error.status === 403) {
      return { kind: 'forbidden', httpStatus: 403, backendCode: error.backendCode, message: '이 작업의 Instagram 게시 권한이 없습니다 (403).', blocksRepublish: false }
    }
    if (error.status === 404) {
      return {
        kind: 'not-found',
        httpStatus: 404,
        backendCode: error.backendCode,
        message: '준비된 Instagram 게시 계획이 없거나 별도 게시 승인 권한이 부여되지 않았습니다 (404). 권한이 있다면 [Instagram 게시 준비]를 실행해 주세요.',
        blocksRepublish: false,
      }
    }
    if (error.status === 409) {
      const code = error.backendCode
      if (code === 'PUBLICATION_CONFIRMATION_PENDING') {
        return {
          kind: 'confirmation-pending',
          httpStatus: 409,
          backendCode: code,
          message: '외부 Instagram 게시 또는 준비 결과를 확인 중입니다 (409). 중복 게시를 방지하기 위해 자동 재시도와 재승인을 차단합니다.',
          blocksRepublish: true,
        }
      }
      if (code === 'INPUT_CHANGED') {
        return {
          kind: 'input-changed',
          httpStatus: 409,
          backendCode: code,
          message: '확정된 문구·이미지 또는 plan_hash(If-Match)가 변경되었습니다 (409). 상태를 다시 조회해 주세요.',
          blocksRepublish: false,
        }
      }
      if (code === 'EXPIRED') {
        return {
          kind: 'expired',
          httpStatus: 409,
          backendCode: code,
          message: '준비된 게시 계획 또는 게시 권한이 만료되었습니다 (409). 자동 재게시하지 않습니다.',
          blocksRepublish: true,
        }
      }
      if (code === 'PREPARATION_RESTART_FORBIDDEN') {
        return {
          kind: 'restart-forbidden',
          httpStatus: 409,
          backendCode: code,
          message: '이전 준비 상태가 확정되지 않아 다시 준비할 수 없습니다 (409). 상태 확인이 필요합니다.',
          blocksRepublish: true,
        }
      }
      if (code === 'PUBLICATION_LIMIT') {
        return {
          kind: 'limit',
          httpStatus: 409,
          backendCode: code,
          message: 'Instagram 게시 허용 한도에 도달했습니다 (409). 잠시 후 상태를 다시 확인해 주세요.',
          blocksRepublish: true,
        }
      }
      if (code === 'APPROVAL_REVOKED') {
        return {
          kind: 'approval-revoked',
          httpStatus: 409,
          backendCode: code,
          message: '별도 Instagram 게시 권한이 회수되었습니다 (409). 게시할 수 없습니다.',
          blocksRepublish: true,
        }
      }
      if (code === 'STALE_APPROVAL') {
        return {
          kind: 'stale-approval',
          httpStatus: 409,
          backendCode: code,
          message: '이전 revision에 대한 승인입니다 (409). 최신 확정 결과에 대한 새 승인이 필요합니다.',
          blocksRepublish: true,
        }
      }
      return {
        kind: 'conflict',
        httpStatus: 409,
        backendCode: code,
        message: 'Instagram 게시 상태가 충돌했습니다 (409). 자동 재게시하지 않으며 상태를 다시 확인해 주세요.',
        blocksRepublish: true,
      }
    }
    if (error.status === 503) {
      return {
        kind: 'unavailable',
        httpStatus: 503,
        backendCode: error.backendCode,
        message: 'Instagram 게시 서비스를 잠시 이용할 수 없습니다 (503). 잠시 후 상태를 다시 조회해 주세요.',
        blocksRepublish: false,
      }
    }
    if (error.kind === 'timeout' || error.kind === 'network') {
      return {
        kind: 'network',
        message: 'Instagram 응답을 확인하지 못했습니다. 중복 게시를 막기 위해 자동 재승인하지 말고 [상태 조회]로 먼저 확인해 주세요.',
        blocksRepublish: false,
      }
    }
    if (error.kind === 'configuration') {
      return { kind: 'configuration', message: '안전한 Backend 주소를 설정해 주세요.', blocksRepublish: false }
    }
    if (error.kind === 'invalid-response') {
      return { kind: 'invalid-response', message: 'Instagram 게시 응답 형식이 올바르지 않습니다.', blocksRepublish: false }
    }
    return { kind: 'error', httpStatus: error.status, backendCode: error.backendCode, message: 'Instagram 게시 요청을 처리하지 못했습니다.', blocksRepublish: false }
  }
  return { kind: 'error', message: 'Instagram 게시 요청을 처리하지 못했습니다.', blocksRepublish: false }
}
