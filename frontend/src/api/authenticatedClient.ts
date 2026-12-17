import { ApiClientError } from './client.ts'
import { parseBackendError } from './errors.ts'
import {
  DEV_FRONTEND_ORIGIN, isDevArchiveReviewEnabled, REVIEW_API_PREFIX, REVIEW_IMAGE_NAMES, REVIEW_IMAGES,
  REVIEW_RESULT_PATH, type ReviewImageName,
} from '../features/ownerApi/archiveReviewTarget.ts'

export const OWNER_API_TIMEOUT_MS = 12_000

export interface AuthenticatedResponse<T> {
  status: number
  data: T
}

export interface AuthenticatedRequestOptions extends Omit<RequestInit, 'headers'> {
  accessToken: string
  headers?: Record<string, string>
  timeoutMs?: number
}

export type AuthenticatedRequester = <T>(
  path: `/${string}`,
  options: AuthenticatedRequestOptions,
) => Promise<AuthenticatedResponse<T>>

export function readAuthenticatedApiBaseUrl() {
  const raw = process.env.EXPO_PUBLIC_API_BASE_URL
  if (!raw || raw !== raw.trim() || /[\u0000-\u0020\u007F\\]/u.test(raw)) return null
  try {
    const url = new URL(raw)
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) return null
    return url.toString().replace(/\/$/, '')
  } catch {
    return null
  }
}

function abortError(kind: 'timeout' | 'cancelled') {
  return new ApiClientError(kind === 'timeout' ? 'Backend 연결 시간이 초과되었습니다.' : 'Backend 요청이 취소되었습니다.', kind)
}

async function requestAuthenticatedData<T>(
  baseUrl: string | null,
  path: `/${string}`,
  options: AuthenticatedRequestOptions,
  read: (response: Response) => Promise<T>,
  accept = 'application/json',
): Promise<AuthenticatedResponse<T>> {
  if (!baseUrl) throw new ApiClientError('안전한 Backend 주소가 설정되지 않았습니다.', 'configuration')
  const { accessToken, timeoutMs = OWNER_API_TIMEOUT_MS, headers, signal: externalSignal, ...requestOptions } = options
  if (!accessToken || accessToken !== accessToken.trim() || accessToken.length > 16_384 || /[\u0000-\u001F\u007F]/u.test(accessToken)) {
    throw new ApiClientError('인증 세션을 확인할 수 없습니다.', 'configuration')
  }

  if (!path.startsWith('/') || path.startsWith('//') || /[\u0000-\u0020\u007F\\]/u.test(path)) throw new ApiClientError('Backend 경로가 올바르지 않습니다.', 'configuration')
  if (Object.keys(headers ?? {}).some(key => ['authorization', 'cookie', 'proxy-authorization', 'host'].includes(key.toLowerCase()))) throw new ApiClientError('인증 헤더를 덮어쓸 수 없습니다.', 'configuration')
  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; controller.abort() }, timeoutMs)
  const cancel = () => controller.abort()
  externalSignal?.addEventListener('abort', cancel, { once: true })
  if (externalSignal?.aborted) cancel()

  const classifyAbort = (error: unknown) => {
    if (!controller.signal.aborted && !(error instanceof Error && error.name === 'AbortError')) return null
    return abortError(timedOut ? 'timeout' : 'cancelled')
  }

  try {
    const response = await fetch(`${baseUrl}${path}`, {
      ...requestOptions,
      redirect: 'error',
      signal: controller.signal,
      headers: {
        Accept: accept,
        'Cache-Control': 'no-store',
        Authorization: `Bearer ${accessToken}`,
        ...headers,
      },
    })
    if (!response.ok) {
      let parsed: ReturnType<typeof parseBackendError> = null
      try { parsed = parseBackendError(await response.json()) } catch (error) {
        const abort = classifyAbort(error)
        if (abort) throw abort
      }
      throw new ApiClientError('Backend가 정상 응답을 반환하지 않았습니다.', 'http', response.status, parsed?.code ?? undefined, parsed?.fields ?? [])
    }
    try {
      return { status: response.status, data: await read(response) }
    } catch (error) {
      const abort = classifyAbort(error)
      if (abort) throw abort
      throw new ApiClientError('Backend 응답 형식을 확인할 수 없습니다.', 'invalid-response')
    }
  } catch (error) {
    if (error instanceof ApiClientError) throw error
    const abort = classifyAbort(error)
    if (abort) throw abort
    throw new ApiClientError('Backend에 연결할 수 없습니다.', 'network')
  } finally {
    clearTimeout(timer)
    externalSignal?.removeEventListener('abort', cancel)
  }
}

export const requestAuthenticatedJson: AuthenticatedRequester = <T>(path: `/${string}`, options: AuthenticatedRequestOptions) =>
  requestAuthenticatedData<T>(readAuthenticatedApiBaseUrl(), path, options, response => response.json() as Promise<T>)

export async function requestAuthenticatedNoContent(
  path: `/${string}`,
  options: AuthenticatedRequestOptions,
): Promise<AuthenticatedResponse<void>> {
  return requestAuthenticatedData<void>(
    readAuthenticatedApiBaseUrl(),
    path,
    options,
    async (response) => {
      if (response.status !== 204) {
        throw new ApiClientError('Backend 삭제 응답 형식을 확인할 수 없습니다.', 'invalid-response')
      }
    },
    'application/json',
  )
}

export async function requestAuthenticatedAsset(
  path: `/${string}`,
  expectedContentType: 'image/png' | 'image/jpeg',
  accessToken: string,
  signal: AbortSignal,
): Promise<AuthenticatedResponse<Blob>> {
  return requestAuthenticatedData<Blob>(
    readAuthenticatedApiBaseUrl(),
    path,
    { method: 'GET', accessToken, signal },
    async (response) => {
      const contentType = response.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase()
      if (contentType !== expectedContentType) {
        throw new ApiClientError('결과 이미지 형식을 확인할 수 없습니다.', 'invalid-response')
      }
      const blob = await response.blob()
      if (blob.size <= 0) {
        throw new ApiClientError('결과 이미지가 비어 있습니다.', 'invalid-response')
      }
      return blob
    },
    expectedContentType,
  )
}

export async function requestArchiveReviewData<T>(
  asset: ReviewImageName | null,
  accessToken: string,
  signal: AbortSignal,
  read: (response: Response) => Promise<T>,
): Promise<AuthenticatedResponse<T>> {
  if (!isDevArchiveReviewEnabled() || (asset !== null && !REVIEW_IMAGE_NAMES.includes(asset))) {
    throw new ApiClientError('개발 웹 결과 조회를 사용할 수 없습니다.', 'configuration')
  }
  const path = `${REVIEW_API_PREFIX}${REVIEW_RESULT_PATH}` as const
  return requestAuthenticatedData(DEV_FRONTEND_ORIGIN, asset === null ? path : `${path}/assets/${asset}`,
    { method: 'GET', accessToken, signal }, read, asset === null ? 'application/json' : REVIEW_IMAGES[asset].contentType)
}
