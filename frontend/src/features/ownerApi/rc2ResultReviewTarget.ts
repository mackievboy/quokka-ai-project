import { DEV_FRONTEND_ORIGIN, isDevArchiveReviewEnabled } from './archiveReviewTarget.ts'
import type { OwnerResultAssetName } from '../../api/ownerAdResults.ts'

const UUID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/u
const REVISION_PATTERN = /^\d+$/u
const MAX_REVISION = 999_999

export const RC2_RESULT_ASSETS: Record<
  OwnerResultAssetName,
  { label: string; contentType: 'image/png' | 'image/jpeg'; defaultAspectRatio: number }
> = {
  sns_final: { label: 'SNS 최종 이미지', contentType: 'image/png', defaultAspectRatio: 1122 / 1687 },
  app_thumbnail: { label: '앱 썸네일 (512px)', contentType: 'image/jpeg', defaultAspectRatio: 1 },
  landing_image: { label: '랜딩 이미지', contentType: 'image/png', defaultAspectRatio: 1122 / 1402 },
}

export const RC2_RESULT_ASSET_NAMES: readonly OwnerResultAssetName[] = ['sns_final', 'app_thumbnail', 'landing_image']

export function isLocalDevWebOrigin(origin: string | undefined): boolean {
  if (!origin) return false
  try {
    const parsed = new URL(origin)
    return parsed.protocol === 'http:'
      && (parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1')
      && !parsed.username
      && !parsed.password
      && !parsed.search
      && !parsed.hash
      && parsed.pathname === '/'
  } catch {
    return false
  }
}

/**
 * RC2 통합 시험용 읽기 전용 결과 조회 활성화 가드.
 * - 명시적 개발 플래그(EXPO_PUBLIC_DEV_RC2_RESULT_REVIEW=1) 필수
 * - 실제 Supabase 인증 + Backend 점주 API 모드 필수 (Mock/체험용 APK/일반 사용자 접근 차단)
 * - React Native 네이티브 앱(APK)에서 차단, 승인된 개발 웹 Origin 또는 로컬 개발 웹(localhost/127.0.0.1)에서만 허용
 */
export function isDevRc2ResultReviewEnabled(): boolean {
  return process.env.EXPO_PUBLIC_DEV_RC2_RESULT_REVIEW === '1'
    && process.env.EXPO_PUBLIC_AUTH_MODE === 'supabase'
    && process.env.EXPO_PUBLIC_OWNER_API_MODE === 'backend'
    && globalThis.navigator?.product !== 'ReactNative'
    && typeof window !== 'undefined'
    && (window.location?.origin === DEV_FRONTEND_ORIGIN || isLocalDevWebOrigin(window.location?.origin))
}

export function isDevEmailOtpEnabled(): boolean {
  return isDevArchiveReviewEnabled() || isDevRc2ResultReviewEnabled()
}

export interface ValidatedRc2QueryInput {
  storeId: string
  jobId: string
  expectedRevision: number
}

export function validateRc2QueryInput(
  storeIdRaw: string,
  jobIdRaw: string,
  expectedRevisionRaw: string,
): { ok: true; value: ValidatedRc2QueryInput } | { ok: false; error: string } {
  const storeId = storeIdRaw.trim().toLowerCase()
  const jobId = jobIdRaw.trim().toLowerCase()
  const revisionText = expectedRevisionRaw.trim()

  if (!storeId || !UUID_PATTERN.test(storeId)) {
    return { ok: false, error: '권한이 확인된 매장을 먼저 선택해 주세요.' }
  }
  if (!jobId || !UUID_PATTERN.test(jobId)) {
    return { ok: false, error: 'Backend가 전달한 작업 ID(UUID 형식)를 정확히 입력해 주세요.' }
  }
  if (!revisionText || !REVISION_PATTERN.test(revisionText)) {
    return { ok: false, error: '예상 확정 revision은 0 이상의 정수로 입력해 주세요.' }
  }
  const expectedRevision = Number(revisionText)
  if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 0 || expectedRevision > MAX_REVISION) {
    return { ok: false, error: `예상 확정 revision은 0~${MAX_REVISION} 범위의 정수여야 합니다.` }
  }
  return { ok: true, value: { storeId, jobId, expectedRevision } }
}
