import { requestArchiveReviewData } from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'
import {
  REVIEW_IMAGE_NAMES, REVIEW_IMAGES, REVIEW_JOB_ID, REVIEW_RESULT_PATH, REVIEW_STORE_ID, type ReviewImageName,
} from '../features/ownerApi/archiveReviewTarget.ts'

export interface ArchiveReview {
  revision: number
  caption: string
  shortPost: string | null
  landingIntro: string
  hashtags: string[]
}

export function archiveReviewFailure(error: unknown) {
  if (error instanceof ApiClientError) {
    if (error.status === 401) return 'authentication'
    if (error.status === 403 || error.status === 404) return 'missing'
    if (error.status === 503 || error.kind === 'timeout' || error.kind === 'network') return 'unavailable'
  }
  return 'failed'
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function invalid(): never {
  throw new ApiClientError('광고 결과 응답 형식을 확인할 수 없습니다.', 'invalid-response')
}

export function parseArchiveReview(response: unknown): ArchiveReview | null {
  if (!isRecord(response) || !isRecord(response.item)) return invalid()
  const item = response.item
  if (item.store_id !== REVIEW_STORE_ID || item.job_id !== REVIEW_JOB_ID) return invalid()
  if (item.confirmed_result === null) return null
  if (item.mode !== 'archive' || item.fixture_id !== 'x024-bindae-pair' || item.publish_eligible !== false
    || item.confirmed_revision !== 1 || item.state !== 'stored' || !isRecord(item.confirmed_result)) return invalid()
  const result = item.confirmed_result
  const { instagram_caption: caption, short_post: rawShortPost, landing_intro: landingIntro, hashtags, assets } = result
  if (result.revision !== 1 || typeof caption !== 'string' || !caption.trim() || typeof landingIntro !== 'string' || !landingIntro.trim()
    || !Array.isArray(hashtags) || !hashtags.every(tag => typeof tag === 'string') || !isRecord(assets)
    || Object.keys(assets).length !== REVIEW_IMAGE_NAMES.length) return invalid()
  if (rawShortPost !== undefined && rawShortPost !== null && typeof rawShortPost !== 'string') return invalid()
  const shortPost = typeof rawShortPost === 'string' && rawShortPost.trim().length > 0 ? rawShortPost : null
  for (const name of REVIEW_IMAGE_NAMES) {
    const image = assets[name]
    if (!isRecord(image) || image.uri !== `${REVIEW_RESULT_PATH}/assets/${name}` || image.content_type !== REVIEW_IMAGES[name].contentType) return invalid()
  }
  return { revision: result.revision, caption, shortPost, landingIntro, hashtags }
}

export async function getArchiveReview(accessToken: string, signal: AbortSignal) {
  const response = await requestArchiveReviewData<unknown>(null, accessToken, signal, result => result.json())
  return parseArchiveReview(response.data)
}

export async function getArchiveImage(name: ReviewImageName, accessToken: string, signal: AbortSignal) {
  const expected = REVIEW_IMAGES[name]
  const response = await requestArchiveReviewData(name, accessToken, signal, async result => {
    if (result.headers.get('content-type') !== expected.contentType) return invalid()
    const image = await result.blob()
    if (image.size !== expected.byteLength) return invalid()
    return image
  })
  return response.data
}

export function createArchiveReviewRequest() {
  const controller = new AbortController()
  const { signal } = controller
  const urls: string[] = []
  const revokeImages = () => { for (const url of urls.splice(0)) URL.revokeObjectURL(url) }
  const cancel = () => {
    controller.abort()
    revokeImages()
  }

  return {
    signal,
    async load(accessToken: string) {
      try {
        signal.throwIfAborted()
        const review = await getArchiveReview(accessToken, signal)
        signal.throwIfAborted()
        if (!review) return null
        const images = {} as Record<ReviewImageName, string>
        for (const name of REVIEW_IMAGE_NAMES) {
          const image = await getArchiveImage(name, accessToken, signal)
          signal.throwIfAborted()
          const url = URL.createObjectURL(image)
          urls.push(url)
          images[name] = url
        }
        return { review, images }
      } catch (error) {
        revokeImages()
        throw error
      }
    },
    cancel,
    cancelForImage(uri: string) {
      if (signal.aborted || !urls.includes(uri)) return false
      cancel()
      return true
    },
  }
}
