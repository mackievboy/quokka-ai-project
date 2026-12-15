import {
  requestAuthenticatedAsset,
  requestAuthenticatedJson,
  type AuthenticatedRequester,
  type AuthenticatedResponse,
} from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'
import {
  getOwnerAdResult,
  ownerResultImageSource,
  type ConfirmedOwnerResult,
  type OwnerAdResult,
  type OwnerResultAssetName,
} from './ownerAdResults.ts'

export const OWNER_RESULT_ASSET_NAMES: readonly OwnerResultAssetName[] = [
  'sns_final',
  'app_thumbnail',
  'landing_image',
]

export type OwnerResultFailureKind = 'authentication' | 'missing' | 'unavailable' | 'configuration' | 'failed'

export type OwnerResultImageSource =
  | { uri: string }
  | { uri: string; headers: { Authorization: string } }

export type OwnerResultAssetSlot =
  | {
      status: 'ready'
      uri: string
      source: OwnerResultImageSource
      isBlobUrl: boolean
      contentType: 'image/png' | 'image/jpeg'
      byteLength: number | null
    }
  | { status: 'error'; failure: OwnerResultFailureKind; message: string }
  | { status: 'missing'; message: string }

export type OwnerResultAssetFetcher = (
  path: `/${string}`,
  expectedContentType: 'image/png' | 'image/jpeg',
  accessToken: string,
  signal: AbortSignal,
) => Promise<AuthenticatedResponse<Blob>>

export function classifyOwnerResultFailure(error: unknown): OwnerResultFailureKind {
  if (error instanceof ApiClientError) {
    if (error.status === 401) return 'authentication'
    if (error.status === 403 || error.status === 404) return 'missing'
    if (error.status === 503 || error.kind === 'timeout' || error.kind === 'network') return 'unavailable'
    if (error.kind === 'configuration') return 'configuration'
  }
  return 'failed'
}

export function isAuthOrAccessRevocationError(error: unknown): boolean {
  return error instanceof ApiClientError
    && (error.status === 401 || error.status === 403 || error.status === 404)
}

export function isAbortLikeError(error: unknown): boolean {
  return (error instanceof Error && error.name === 'AbortError')
    || (error instanceof ApiClientError && error.kind === 'cancelled')
}

export function describeAssetFailure(failure: OwnerResultFailureKind): string {
  if (failure === 'missing') return '권한이 없거나 해당 이미지를 서버에서 찾을 수 없습니다 (403/404).'
  if (failure === 'unavailable') return '이미지 조회가 일시적으로 지연되거나 네트워크 오류가 발생했습니다 (503/네트워크).'
  if (failure === 'configuration') return 'Backend 주소 또는 이미지 경로 설정을 확인해 주세요.'
  return '이미지 응답 형식을 확인하지 못했거나 불러오기에 실패했습니다.'
}

export function isRevisionPinnedInAssetUri(uri: string, revision: number): boolean {
  return uri.includes(`/revisions/${revision}/`)
}

export function createReadOnlyRequester(baseRequester: AuthenticatedRequester = requestAuthenticatedJson): AuthenticatedRequester {
  return (path, options) => {
    const method = (options.method ?? 'GET').toUpperCase()
    if (method !== 'GET') {
      throw new ApiClientError('읽기 전용 결과 조회에서는 변경 요청을 보낼 수 없습니다.', 'configuration')
    }
    return baseRequester(path, { ...options, method: 'GET' })
  }
}

export interface LoadAuthenticatedAssetsOptions {
  useBlobFetch: boolean
  fetchAsset?: OwnerResultAssetFetcher
  isCurrent?: () => boolean
  /** The caller owns every created URL and must revoke it on replacement or cancellation. */
  onCreatedBlobUrl: (url: string) => void
}

export interface LoadedAuthenticatedAssets {
  assets: Record<OwnerResultAssetName, OwnerResultAssetSlot>
  fetchedAnyAsset: boolean
  allAssetsRevisionPinned: boolean
  failedAssetCount: number
  missingAssetCount: number
}

/**
 * Shared Bearer-authenticated image loader used by both:
 * - General owner ad result screen (BackendAdJobScreen)
 * - RC2 read-only integration review screen (OwnerRc2ResultReviewScreen)
 *
 * On Web (`useBlobFetch: true`), HTML <img> does not send Authorization headers, so each asset is fetched
 * via `GET` + `Authorization: Bearer` + `Cache-Control: no-store` + `redirect: 'error'` and converted to
 * an Object URL tracked for deterministic cleanup.
 */
export async function loadAuthenticatedResultAssets(
  confirmed: ConfirmedOwnerResult,
  accessToken: string,
  signal: AbortSignal,
  options: LoadAuthenticatedAssetsOptions,
): Promise<LoadedAuthenticatedAssets> {
  const fetchAsset = options.fetchAsset ?? requestAuthenticatedAsset
  const assets = {} as Record<OwnerResultAssetName, OwnerResultAssetSlot>
  let fetchedAnyAsset = false
  let allAssetsRevisionPinned = true
  let failedAssetCount = 0
  let missingAssetCount = 0
  const assertCurrent = () => {
    signal.throwIfAborted()
    if (options.isCurrent && !options.isCurrent()) throw new ApiClientError('이전 계정의 결과 조회가 취소되었습니다.', 'cancelled')
  }

  for (const name of OWNER_RESULT_ASSET_NAMES) {
    assertCurrent()
    const asset = confirmed.assets[name]
    if (!asset) {
      missingAssetCount += 1
      allAssetsRevisionPinned = false
      assets[name] = {
        status: 'missing',
        message: '확정 결과 응답에 이 이미지 자산이 포함되지 않았습니다.',
      }
      continue
    }

    if (!isRevisionPinnedInAssetUri(asset.uri, confirmed.revision)) {
      allAssetsRevisionPinned = false
    }

    if (!options.useBlobFetch) {
      const nativeSource = ownerResultImageSource(asset, accessToken)
      assets[name] = {
        status: 'ready',
        uri: nativeSource.uri,
        source: nativeSource,
        isBlobUrl: false,
        contentType: asset.contentType,
        byteLength: null,
      }
      continue
    }

    fetchedAnyAsset = true
    try {
      const response = await fetchAsset(asset.uri as `/${string}`, asset.contentType, accessToken, signal)
      assertCurrent()
      const uri = URL.createObjectURL(response.data)
      options.onCreatedBlobUrl(uri)
      assets[name] = {
        status: 'ready',
        uri,
        source: { uri },
        isBlobUrl: true,
        contentType: asset.contentType,
        byteLength: response.data.size,
      }
    } catch (error) {
      if (signal.aborted || isAbortLikeError(error)) throw error
      if (isAuthOrAccessRevocationError(error)) throw error
      failedAssetCount += 1
      const failure = classifyOwnerResultFailure(error)
      assets[name] = {
        status: 'error',
        failure,
        message: describeAssetFailure(failure),
      }
    }
  }

  return {
    assets,
    fetchedAnyAsset,
    allAssetsRevisionPinned,
    failedAssetCount,
    missingAssetCount,
  }
}

export interface GeneralOwnerResultRequestDeps {
  useBlobFetch: boolean
  requester?: AuthenticatedRequester
  fetchAsset?: OwnerResultAssetFetcher
  isCurrent?: () => boolean
}

export interface GeneralOwnerResultLoaded {
  result: OwnerAdResult
  assets: Record<OwnerResultAssetName, OwnerResultAssetSlot>
  imageSources: Partial<Record<OwnerResultAssetName, OwnerResultImageSource>>
  confirmedRevision: number | null
  failedAssetCount: number
  revisionRecheckedAfterImages: boolean
  cancelForImage: (uri: string) => boolean
}

/**
 * General owner ad result request controller (GET-only).
 * - Fetches confirmed result JSON via GET
 * - On Web, loads all 3 assets via Bearer-authenticated fetch -> Blob Object URL
 * - Immediately revokes all Object URLs on cancel, 401/403/404, revision drift, decode error, or unmount
 * - Re-checks confirmed_revision after fetching web blobs so images and copy stay tied to the same revision
 */
export function createOwnerAdResultRequest(deps: GeneralOwnerResultRequestDeps) {
  const controller = new AbortController()
  const { signal } = controller
  const urls: string[] = []
  const readOnlyRequester = createReadOnlyRequester(deps.requester)
  const assertCurrent = () => {
    signal.throwIfAborted()
    if (deps.isCurrent && !deps.isCurrent()) throw new ApiClientError('이전 계정의 결과 조회가 취소되었습니다.', 'cancelled')
  }

  const revokeImages = () => {
    for (const url of urls.splice(0)) URL.revokeObjectURL(url)
  }

  const cancel = () => {
    controller.abort()
    revokeImages()
  }

  const cancelForImage = (uri: string) => {
    if (signal.aborted) return false
    if (deps.useBlobFetch && !urls.includes(uri)) return false
    cancel()
    return true
  }

  return {
    signal,
    async load(storeId: string, jobId: string, accessToken: string): Promise<GeneralOwnerResultLoaded> {
      try {
        assertCurrent()
        const initial = await getOwnerAdResult(storeId, jobId, accessToken, readOnlyRequester, signal)
        assertCurrent()

        if (!initial.confirmedResult) {
          const emptyAssets = Object.fromEntries(
            OWNER_RESULT_ASSET_NAMES.map(name => [
              name,
              { status: 'missing', message: '확정 결과가 아직 등록되지 않았습니다.' } as OwnerResultAssetSlot,
            ]),
          ) as Record<OwnerResultAssetName, OwnerResultAssetSlot>
          return {
            result: initial,
            assets: emptyAssets,
            imageSources: {},
            confirmedRevision: null,
            failedAssetCount: 0,
            revisionRecheckedAfterImages: false,
            cancelForImage,
          }
        }

        const expectedRevision = initial.confirmedResult.revision
        const loadedAssets = await loadAuthenticatedResultAssets(initial.confirmedResult, accessToken, signal, {
          useBlobFetch: deps.useBlobFetch,
          fetchAsset: deps.fetchAsset,
          isCurrent: deps.isCurrent,
          onCreatedBlobUrl: (url) => { urls.push(url) },
        })

        let finalResult = initial
        let revisionRecheckedAfterImages = false

        if (deps.useBlobFetch && loadedAssets.fetchedAnyAsset) {
          const rechecked = await getOwnerAdResult(storeId, jobId, accessToken, readOnlyRequester, signal)
          assertCurrent()
          revisionRecheckedAfterImages = true
          if (!rechecked.confirmedResult || rechecked.confirmedRevision !== expectedRevision || rechecked.confirmedResult.revision !== expectedRevision) {
            revokeImages()
            throw new ApiClientError('결과 조회 중 확정 revision이 변경되었습니다. 다시 조회해 주세요.', 'invalid-response')
          }
          finalResult = rechecked
        }

        const imageSources: Partial<Record<OwnerResultAssetName, OwnerResultImageSource>> = {}
        for (const name of OWNER_RESULT_ASSET_NAMES) {
          const slot = loadedAssets.assets[name]
          if (slot.status === 'ready') {
            imageSources[name] = slot.source
          }
        }

        return {
          result: finalResult,
          assets: loadedAssets.assets,
          imageSources,
          confirmedRevision: finalResult.confirmedResult?.revision ?? null,
          failedAssetCount: loadedAssets.failedAssetCount,
          revisionRecheckedAfterImages,
          cancelForImage,
        }
      } catch (error) {
        revokeImages()
        throw error
      }
    },
    cancel,
    cancelForImage,
  }
}
