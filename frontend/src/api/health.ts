import { ApiClientError, readApiConfiguration, requestJson } from './client'
import { parseBackendHealthDto } from './adapters/healthAdapter'

export interface BackendHealthResponse {
  status: 'ok'
}

export type BackendConnectionState =
  | { state: 'checking' }
  | { state: 'not-configured' }
  | { state: 'invalid-configuration' }
  | { state: 'reachable' }
  | { state: 'unreachable'; reason: 'timeout' | 'network' | 'http' | 'invalid-response' }

export async function getBackendHealth(): Promise<BackendHealthResponse> {
  const response = await requestJson<unknown>('/health')
  const dto = parseBackendHealthDto(response)
  if (dto?.status !== 'ok') {
    throw new ApiClientError('Backend health 응답 형식이 예상과 다릅니다.', 'invalid-response')
  }
  return { status: 'ok' }
}

export async function checkBackendConnection(): Promise<BackendConnectionState> {
  const configuration = readApiConfiguration()
  if (configuration.state === 'missing') return { state: 'not-configured' }
  if (configuration.state === 'invalid') return { state: 'invalid-configuration' }

  try {
    await getBackendHealth()
    return { state: 'reachable' }
  } catch (error) {
    if (error instanceof ApiClientError && error.kind !== 'configuration') {
      return { state: 'unreachable', reason: error.kind === 'cancelled' ? 'network' : error.kind }
    }
    return { state: 'unreachable', reason: 'network' }
  }
}
