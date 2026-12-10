import { ApiClientError } from '../../api/client.ts'
import { createPublicReadHttpRequester, type PublicReadRequester } from '../../api/publicRead.ts'

export type OfficialPublicReadMode = 'fixture' | 'backend'

export function readOfficialPublicReadMode(): OfficialPublicReadMode {
  const value = process.env.EXPO_PUBLIC_PUBLIC_READ_MODE?.trim().toLowerCase()
  if (!value || value === 'fixture') return 'fixture'
  if (value === 'backend') return 'backend'
  throw new ApiClientError('공개 조회 모드 설정을 확인할 수 없습니다.', 'configuration')
}

export function isOfficialPublicReadBackendEnabled() {
  const value = process.env.EXPO_PUBLIC_PUBLIC_READ_MODE?.trim().toLowerCase()
  return Boolean(value && value !== 'fixture')
}

export function createOfficialPublicReadRequester(signal?: AbortSignal): PublicReadRequester {
  try {
    if (readOfficialPublicReadMode() === 'backend') return createPublicReadHttpRequester(signal)
  } catch (error) {
    return async () => { throw error }
  }
  return async () => { throw new ApiClientError('공식 화면은 Fixture 모드에서 기존 Mock 데이터를 유지합니다.', 'configuration') }
}

