export const DEV_FRONTEND_ORIGIN = 'https://quokka-foodtruck-dev.soulflight.workers.dev'
export const REVIEW_API_PREFIX = '/dev-owner-review'
export const REVIEW_STORE_ID = '0e90db5b-ff2e-5eff-a7cd-e3f8989a3cbc'
export const REVIEW_JOB_ID = '85fcec09-8b25-4f40-a665-a3302475ea0a'
export const REVIEW_RESULT_PATH = `/owner/stores/${REVIEW_STORE_ID}/ad-jobs/${REVIEW_JOB_ID}/result` as const

export const REVIEW_IMAGES = {
  sns_final: { label: 'SNS 최종 이미지', contentType: 'image/png', byteLength: 3121538, width: 1122, height: 1687 },
  app_thumbnail: { label: '앱 썸네일', contentType: 'image/jpeg', byteLength: 76154, width: 512, height: 512 },
  landing_image: { label: '랜딩 이미지', contentType: 'image/png', byteLength: 2877659, width: 1122, height: 1402 },
} as const

export type ReviewImageName = keyof typeof REVIEW_IMAGES
export const REVIEW_IMAGE_NAMES = Object.keys(REVIEW_IMAGES) as ReviewImageName[]

export function isDevArchiveReviewEnabled(): boolean {
  return process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW === '1'
    && process.env.EXPO_PUBLIC_AUTH_MODE === 'supabase'
    && globalThis.navigator?.product !== 'ReactNative'
    && typeof window !== 'undefined'
    && window.location?.origin === DEV_FRONTEND_ORIGIN
}
