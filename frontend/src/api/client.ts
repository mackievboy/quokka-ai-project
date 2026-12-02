import { parseBackendError } from './errors.ts'

export type ApiConfiguration =
  | { state: 'configured'; baseUrl: string }
  | { state: 'missing' }
  | { state: 'invalid' }

const DEFAULT_TIMEOUT_MS = 5_000

export class ApiClientError extends Error {
  readonly kind: 'configuration' | 'timeout' | 'network' | 'http' | 'invalid-response'
  readonly status?: number
  readonly backendCode?: string
  readonly fields: readonly string[]

  constructor(
    message: string,
    kind: 'configuration' | 'timeout' | 'network' | 'http' | 'invalid-response',
    status?: number,
    backendCode?: string,
    fields: readonly string[] = [],
  ) {
    super(message)
    this.name = 'ApiClientError'
    this.kind = kind
    this.status = status
    this.backendCode = backendCode
    this.fields = fields
  }
}
export function readApiConfiguration(): ApiConfiguration {
  const rawBaseUrl = process.env.EXPO_PUBLIC_API_BASE_URL?.trim()
  if (!rawBaseUrl) return { state: 'missing' }

  try {
    const url = new URL(rawBaseUrl)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return { state: 'invalid' }
    return { state: 'configured', baseUrl: url.toString().replace(/\/$/, '') }
  } catch {
    return { state: 'invalid' }
  }
}

interface ApiRequestOptions extends RequestInit {
  timeoutMs?: number
}

function isTimedOut(error: unknown, signal: AbortSignal) {
  return signal.aborted || (error instanceof Error && error.name === 'AbortError')
}

function timeoutError() {
  return new ApiClientError('Backend 연결 시간이 초과되었습니다.', 'timeout')
}

export async function requestJson<T>(path: `/${string}`, options: ApiRequestOptions = {}): Promise<T> {
  const configuration = readApiConfiguration()
  if (configuration.state !== 'configured') {
    throw new ApiClientError('Backend 주소가 설정되지 않았습니다.', 'configuration')
  }

  const controller = new AbortController()
  const { timeoutMs = DEFAULT_TIMEOUT_MS, headers, ...requestOptions } = options
  const timeout = setTimeout(() => controller.abort(), timeoutMs)

  try {
    const response = await fetch(`${configuration.baseUrl}${path}`, {
      ...requestOptions,
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        ...headers,
      },
    })

    if (!response.ok) {
      let parsedError: ReturnType<typeof parseBackendError> = null
      try {
        parsedError = parseBackendError(await response.json())
      } catch (error) {
        if (isTimedOut(error, controller.signal)) throw timeoutError()
        // 오류 본문이 JSON이 아니어도 상태 코드 기반 화면 처리는 유지합니다.
      }
      throw new ApiClientError('Backend가 정상 응답을 반환하지 않았습니다.', 'http', response.status, parsedError?.code ?? undefined, parsedError?.fields ?? [])
    }

    try {
      return (await response.json()) as T
    } catch (error) {
      if (isTimedOut(error, controller.signal)) throw timeoutError()
      throw new ApiClientError('Backend 응답 형식을 확인할 수 없습니다.', 'invalid-response')
    }
  } catch (error) {
    if (error instanceof ApiClientError) throw error
    if (isTimedOut(error, controller.signal)) throw timeoutError()
    throw new ApiClientError('Backend에 연결할 수 없습니다.', 'network')
  } finally {
    clearTimeout(timeout)
  }
}
