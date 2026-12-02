import { ApiClientError } from '../../api/client.ts'
import { createPublicReadHttpRequester, type PublicReadRequester } from '../../api/publicRead.ts'
import { createPublicReadPreviewRequester, type PublicReadPreviewScenario } from './mockPublicRead.ts'

export type PublicReadPreviewMode = 'fixture' | 'backend'

export interface PublicReadPreviewRequesterOptions {
  mode?: PublicReadPreviewMode
  scenario?: PublicReadPreviewScenario
  signal?: AbortSignal
  development?: boolean
}

function isDevelopmentBuild() {
  return typeof __DEV__ !== 'undefined' && __DEV__
}

export function createPublicReadPreviewModeRequester({
  mode = 'fixture',
  scenario = 'success',
  signal,
  development = isDevelopmentBuild(),
}: PublicReadPreviewRequesterOptions = {}): PublicReadRequester {
  if (mode === 'fixture') return createPublicReadPreviewRequester(scenario, signal)
  if (!development) {
    throw new ApiClientError('Backend 공개 조회 모드는 개발 빌드에서만 사용할 수 있습니다.', 'configuration')
  }
  return createPublicReadHttpRequester(signal)
}
