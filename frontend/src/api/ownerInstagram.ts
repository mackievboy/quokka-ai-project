import {
  readAuthenticatedApiBaseUrl,
  requestAuthenticatedAsset,
  requestAuthenticatedJson,
  type AuthenticatedRequester,
} from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'
import type { OwnerPublishContractState } from './ownerAdResults.ts'

const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
const HEX64 = /^[a-f0-9]{64}$/u

export type OwnerInstagramBackendState =
  | 'prepared'
  | 'sending'
  | 'published'
  | 'failed'
  | 'unknown'

export interface OwnerInstagramPreview {
  state: OwnerInstagramBackendState
  caption: string
  planHash: string
  revision: number
  imageSha256: string
  mediaId: string | null
}

export interface OwnerInstagramConsentPreview {
  caption: string
  previewHash: string
  captionSha256: string
  validUntil: string
}

export interface OwnerInstagramConsent {
  approvalId: string
  previewHash: string
  captionSha256: string
  validUntil: string
}

export interface OwnerInstagramAssetResult {
  replayed: boolean
  status: 200 | 201
  item: Record<string, unknown>
}

export type OwnerInstagramImageSource =
  | { uri: string }
  | {
      uri: string
      headers: {
        Authorization: string
        'Cache-Control': 'no-store'
      }
      cache: 'reload'
    }

export type OwnerInstagramAction = 'asset' | 'preview' | 'consent-preview' | 'consent' | 'prepare' | 'status' | 'approve'

export type OwnerInstagramErrorKind =
  | 'cancelled'
  | 'auth'
  | 'not-found'
  | 'confirmation-pending'
  | 'conflict'
  | 'unsupported-image'
  | 'busy'
  | 'unavailable'
  | 'network'
  | 'configuration'
  | 'invalid-response'
  | 'error'

export interface OwnerInstagramFailure {
  kind: OwnerInstagramErrorKind
  httpStatus?: number
  backendCode?: string
  blocksRetry: boolean
  message: string
}

export function isOwnerInstagramPublicationPending(action: OwnerInstagramAction, failure: OwnerInstagramFailure, consentRecorded: boolean): boolean {
  return action === 'status' && failure.kind === 'not-found' && consentRecorded
}

function invalid(message = 'Instagram 게시 응답 형식이 올바르지 않습니다.'): never {
  throw new ApiClientError(message, 'invalid-response')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function instagramBasePath(storeId: string, jobId: string): `/${string}` {
  if (!UUID.test(storeId) || !UUID.test(jobId)) {
    throw new TypeError('owner instagram identifiers')
  }
  return `/owner/stores/${storeId}/ad-jobs/${jobId}/instagram`
}

export function isValidInstagramPlanHash(value: string | null | undefined): value is string {
  return typeof value === 'string' && HEX64.test(value)
}

export function formatInstagramIfMatchHeader(planHash: string): string {
  if (!isValidInstagramPlanHash(planHash)) {
    throw new TypeError('instagram plan_hash must be 64 lowercase hex chars')
  }
  return `"${planHash}"`
}

export function toOwnerPublishContractState(
  preview: OwnerInstagramPreview | null,
  failure?: OwnerInstagramFailure | null,
): OwnerPublishContractState {
  if (failure?.kind === 'confirmation-pending' || failure?.blocksRetry) return 'unknown'
  if (!preview) return 'not_prepared'
  if (preview.state === 'published') return 'published'
  if (preview.state === 'prepared') return 'prepared'
  if (preview.state === 'sending' || preview.state === 'unknown') return 'unknown'
  return 'not_prepared'
}

export function parseOwnerInstagramPreview(value: unknown): OwnerInstagramPreview {
  if (!isRecord(value)) invalid()
  const rawState = value.state
  const state: OwnerInstagramBackendState =
    rawState === 'prepared'
      || rawState === 'sending'
      || rawState === 'published'
      || rawState === 'failed'
      || rawState === 'unknown'
      ? rawState
      : 'unknown' // Fail-closed: treat unrecognized states as unknown to prevent duplicate publish

  if (typeof value.caption !== 'string' || !value.caption.trim()) invalid()
  if (typeof value.plan_hash !== 'string' || !HEX64.test(value.plan_hash)) invalid()
  if (typeof value.revision !== 'number' || !Number.isInteger(value.revision) || value.revision < 0) invalid()
  if (typeof value.image_sha256 !== 'string' || !HEX64.test(value.image_sha256)) invalid()

  const rawMediaId = value.media_id
  if (rawMediaId !== null && rawMediaId !== undefined && typeof rawMediaId !== 'string') invalid()
  const mediaId = typeof rawMediaId === 'string' && rawMediaId.trim() ? rawMediaId.trim() : null

  return {
    state,
    caption: value.caption,
    planHash: value.plan_hash,
    revision: value.revision,
    imageSha256: value.image_sha256,
    mediaId,
  }
}

function parseConsentFields(value: unknown): Pick<OwnerInstagramConsentPreview, 'previewHash' | 'captionSha256' | 'validUntil'> {
  if (!isRecord(value) || typeof value.preview_hash !== 'string' || !HEX64.test(value.preview_hash)
    || typeof value.caption_sha256 !== 'string' || !HEX64.test(value.caption_sha256)
    || typeof value.valid_until !== 'string' || !Number.isFinite(Date.parse(value.valid_until))) invalid()
  return { previewHash: value.preview_hash, captionSha256: value.caption_sha256, validUntil: value.valid_until }
}

export async function getOwnerInstagramConsentPreview(
  storeId: string, jobId: string, accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal,
): Promise<OwnerInstagramConsentPreview> {
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/consent-preview`, { method: 'GET', accessToken, signal })
  if (response.status !== 200 || !isRecord(response.data) || typeof response.data.caption !== 'string' || !response.data.caption.trim()) invalid()
  return { ...parseConsentFields(response.data), caption: response.data.caption }
}

export async function consentOwnerInstagramPublish(
  storeId: string, jobId: string, previewHash: string, accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson, signal?: AbortSignal,
): Promise<OwnerInstagramConsent> {
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/consent`, {
    method: 'POST', accessToken, signal, headers: {
      'If-Match': formatInstagramIfMatchHeader(previewHash),
      'X-Instagram-Posting-Scope': 'single-and-regional-carousel',
    },
  })
  if (response.status !== 201 || !isRecord(response.data) || typeof response.data.approval_id !== 'string' || !response.data.approval_id.trim()) invalid()
  const fields = parseConsentFields(response.data)
  if (fields.previewHash !== previewHash) invalid()
  return { ...fields, approvalId: response.data.approval_id }
}

export async function registerOwnerInstagramPublishAsset(
  storeId: string,
  jobId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramAssetResult> {
  // Backend contract (#123/#801fcc5): POST empty body only; server derives all source identity.
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/publish-asset` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
  })
  if ((response.status !== 200 && response.status !== 201) || !isRecord(response.data) || !isRecord(response.data.item)) {
    invalid('게시 자산 등록 응답 형식이 올바르지 않습니다.')
  }
  return {
    status: response.status,
    replayed: response.status === 200,
    item: response.data.item,
  }
}

export function ownerInstagramPublishAssetImageSource(
  storeId: string,
  jobId: string,
  accessToken: string,
): Extract<OwnerInstagramImageSource, { headers: unknown }> {
  const base = readAuthenticatedApiBaseUrl()
  if (
    !base
    || !UUID.test(storeId)
    || !UUID.test(jobId)
    || !accessToken
    || accessToken !== accessToken.trim()
    || accessToken.length > 16_384
    || /[\u0000-\u001F\u007F]/u.test(accessToken)
  ) {
    throw new ApiClientError('게시용 JPEG 미리보기 설정이 올바르지 않습니다.', 'configuration')
  }
  return {
    uri: `${base}${instagramBasePath(storeId, jobId)}/publish-asset/content`,
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'Cache-Control': 'no-store',
    },
    cache: 'reload',
  }
}

export async function fetchOwnerInstagramPublishAssetBlob(
  storeId: string,
  jobId: string,
  accessToken: string,
  signal: AbortSignal,
  fetcher = requestAuthenticatedAsset,
): Promise<Blob> {
  const response = await fetcher(
    `${instagramBasePath(storeId, jobId)}/publish-asset/content` as `/${string}`,
    'image/jpeg',
    accessToken,
    signal,
  )
  return response.data
}

export async function prepareOwnerInstagramPublish(
  storeId: string,
  jobId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPreview> {
  // Backend contract (74ff886 / 82c57e1): empty body only; never sends account, URL, or caption.
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/prepare` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPreview(response.data)
}

export async function getOwnerInstagramStatus(
  storeId: string,
  jobId: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPreview> {
  const response = await requester<unknown>(instagramBasePath(storeId, jobId), {
    method: 'GET',
    accessToken,
    signal,
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPreview(response.data)
}

export async function approveOwnerInstagramPublish(
  storeId: string,
  jobId: string,
  planHash: string,
  accessToken: string,
  requester: AuthenticatedRequester = requestAuthenticatedJson,
  signal?: AbortSignal,
): Promise<OwnerInstagramPreview> {
  const ifMatch = formatInstagramIfMatchHeader(planHash)
  const response = await requester<unknown>(`${instagramBasePath(storeId, jobId)}/approve` as `/${string}`, {
    method: 'POST',
    accessToken,
    signal,
    headers: { 'If-Match': ifMatch },
  })
  if (response.status !== 200) invalid()
  return parseOwnerInstagramPreview(response.data)
}

export function classifyOwnerInstagramError(error: unknown, action: OwnerInstagramAction): OwnerInstagramFailure {
  if (error instanceof ApiClientError) {
    if (error.kind === 'cancelled') {
      return { kind: 'cancelled', blocksRetry: false, message: '요청이 취소되었습니다.' }
    }
    if (error.status === 401) {
      return {
        kind: 'auth',
        httpStatus: 401,
        backendCode: error.backendCode,
        blocksRetry: false,
        message: '세션이 만료되었습니다. 다시 로그인해 주세요.',
      }
    }
    if (error.status === 404 || error.backendCode === 'PUBLICATION_NOT_FOUND') {
      return {
        kind: 'not-found',
        httpStatus: 404,
        backendCode: error.backendCode,
        blocksRetry: false,
        message: action === 'status'
          ? '아직 준비된 게시 내역이 없거나 게시 API가 연결되지 않았습니다.'
          : '게시 기능 연결 대기 중이거나 게시 대상을 찾을 수 없습니다.',
      }
    }
    if (error.status === 409) {
      const code = error.backendCode
      if (code === 'PUBLICATION_CONFIRMATION_PENDING') {
        return {
          kind: 'confirmation-pending',
          httpStatus: 409,
          backendCode: code,
          blocksRetry: true,
          message: '게시 결과를 확인하는 중입니다. 중복 게시를 막기 위해 재승인·재게시를 차단하며 상태 확인만 허용합니다.',
        }
      }
      const message =
        code === 'INPUT_CHANGED'
          ? '광고 결과나 게시 승인 정보가 변경되었습니다. 최신 상태를 다시 확인해 주세요.'
          : code === 'EXPIRED'
            ? '게시 준비 유효기간이 만료되었습니다. 최신 상태를 확인해 주세요.'
            : code === 'PREPARATION_RESTART_FORBIDDEN'
              ? '이미 진행되었거나 확정된 게시 준비는 다시 시작할 수 없습니다. 상태 확인만 가능합니다.'
              : code === 'PUBLICATION_LIMIT'
                ? 'Instagram 게시 한도에 도달했습니다. 잠시 후 다시 확인해 주세요.'
                : code === 'APPROVAL_REVOKED'
                  ? '게시 승인이 철회되어 실행할 수 없습니다.'
                  : code === 'STALE_APPROVAL'
                    ? '이전 승인 정보입니다. 최신 상태를 확인해 주세요.'
                    : '게시 상태가 충돌했습니다 (409). 상태를 다시 확인해 주세요.'
      return {
        kind: 'conflict',
        httpStatus: 409,
        backendCode: code,
        blocksRetry: code === 'PREPARATION_RESTART_FORBIDDEN',
        message,
      }
    }
    if (error.status === 422 || error.backendCode === 'PUBLISH_IMAGE_UNSUPPORTED') {
      return {
        kind: 'unsupported-image',
        httpStatus: 422,
        backendCode: error.backendCode,
        blocksRetry: false,
        message: '게시용 JPEG 변환이 지원되지 않는 이미지입니다. 광고 결과 이미지를 확인해 주세요.',
      }
    }
    if (error.status === 429 || error.backendCode === 'PUBLISH_CONVERSION_BUSY') {
      return {
        kind: 'busy',
        httpStatus: 429,
        backendCode: error.backendCode,
        blocksRetry: false,
        message: '게시용 이미지 변환 요청이 혼잡합니다. 잠시 후 다시 시도해 주세요.',
      }
    }
    if (error.status === 503 || error.backendCode === 'PUBLICATION_UNAVAILABLE') {
      return {
        kind: 'unavailable',
        httpStatus: 503,
        backendCode: error.backendCode,
        blocksRetry: action === 'approve' || action === 'consent',
        message: action === 'approve' || action === 'consent'
          ? '승인 요청 응답을 확정하지 못했습니다. 중복 게시 방지를 위해 재승인하지 말고 상태를 먼저 확인해 주세요.'
          : 'Instagram 게시 기능이 현재 비활성화되어 있거나 연결 대기 중입니다.',
      }
    }
    if (error.kind === 'timeout' || error.kind === 'network') {
      return {
        kind: action === 'approve' || action === 'consent' ? 'confirmation-pending' : 'network',
        blocksRetry: action === 'approve' || action === 'consent',
        message: action === 'approve' || action === 'consent'
          ? '게시 승인 응답이 지연되어 결과를 확정하지 못했습니다. 중복 게시를 막기 위해 재승인·재게시를 차단합니다. 상태 확인으로 결과를 확인해 주세요.'
          : 'Instagram 게시 서버 응답이 지연되고 있습니다. 네트워크를 확인해 주세요.',
      }
    }
    if (error.kind === 'configuration') {
      return {
        kind: 'configuration',
        blocksRetry: false,
        message: '안전한 Backend 주소가 설정되지 않아 게시 기능을 사용할 수 없습니다.',
      }
    }
    if (error.kind === 'invalid-response') {
      return {
        kind: 'invalid-response',
        blocksRetry: action === 'approve' || action === 'consent',
        message: action === 'approve' || action === 'consent'
          ? '승인 응답 형식을 확인하지 못했습니다. 중복 게시 방지를 위해 재승인하지 말고 상태를 확인해 주세요.'
          : 'Instagram 게시 응답 형식을 확인할 수 없습니다.',
      }
    }
    return {
      kind: 'error',
      httpStatus: error.status,
      backendCode: error.backendCode,
      blocksRetry: action === 'approve' || action === 'consent',
      message: 'Instagram 게시 요청을 처리하지 못했습니다.',
    }
  }
  return {
    kind: 'error',
    blocksRetry: action === 'approve' || action === 'consent',
    message: 'Instagram 게시 요청을 처리하지 못했습니다.',
  }
}
