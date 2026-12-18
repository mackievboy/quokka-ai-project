import type { AuthenticatedRequester } from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'
import {
  getOwnerAdResult,
  type OwnerAdResult,
  type OwnerResultAssetName,
} from './ownerAdResults.ts'
import {
  classifyOwnerResultFailure,
  createReadOnlyRequester,
  loadAuthenticatedResultAssets,
  type OwnerResultAssetFetcher,
  type OwnerResultAssetSlot,
  type OwnerResultFailureKind,
} from './ownerResultAssets.ts'
import { isDevRc2ResultReviewEnabled } from '../features/ownerApi/rc2ResultReviewTarget.ts'

export type Rc2ReviewFailure = OwnerResultFailureKind

export type Rc2AssetSlot =
  | { status: 'ready'; uri: string; contentType: 'image/png' | 'image/jpeg'; byteLength: number }
  | { status: 'error'; failure: Rc2ReviewFailure; message: string }
  | { status: 'missing'; message: string }

export type Rc2ReviewOutcome =
  | {
      status: 'unconfirmed'
      storeId: string
      jobId: string
      expectedRevision: number
      result: OwnerAdResult
    }
  | {
      status: 'revision-mismatch'
      storeId: string
      jobId: string
      expectedRevision: number
      actualRevision: number | null
      result: OwnerAdResult
    }
  | {
      status: 'ready'
      storeId: string
      jobId: string
      expectedRevision: number
      confirmedRevision: number
      result: OwnerAdResult
      assets: Record<OwnerResultAssetName, Rc2AssetSlot>
      failedAssetCount: number
      missingAssetCount: number
      /**
       * 현재 Backend 결과 이미지 경로(/owner/stores/{storeId}/ad-jobs/{jobId}/result/assets/{name})는
       * URL 경로 자체에 revision을 고정하지 않으므로 false를 반환하고 화면에 정직하게 안내합니다.
       */
      imageRevisionPinnedByPath: boolean
      /** 이미지 조회 직후 GET .../result를 한 번 더 조회해 확정 revision이 바뀌지 않았는지 교차 확인했는지 여부 */
      revisionRecheckedAfterImages: boolean
      cancelForImage: (uri: string) => boolean
    }

export type Rc2AssetFetcher = OwnerResultAssetFetcher

export interface Rc2ResultReviewDeps {
  requester?: AuthenticatedRequester
  fetchAsset?: Rc2AssetFetcher
}

export function rc2ReviewFailure(error: unknown): Rc2ReviewFailure {
  return classifyOwnerResultFailure(error)
}

function toRc2AssetSlot(slot: OwnerResultAssetSlot): Rc2AssetSlot {
  if (slot.status === 'ready') {
    return { status: 'ready', uri: slot.uri, contentType: slot.contentType, byteLength: slot.byteLength ?? 0 }
  }
  return slot
}

/**
 * RC2 단건 통합 시험 전용 읽기 전용(GET-only) 결과 조회 요청기.
 * - POST/PUT/PATCH/DELETE 요청을 절대 발행하지 않습니다.
 * - X-024 Archive(mode='archive') 응답은 parseOwnerAdResult 단계에서 차단됩니다.
 * - expectedRevision과 confirmed_revision이 다르면 이전 결과를 성공으로 표시하지 않습니다.
 * - confirmed_result가 null이면 미확정 상태로 반환하며 이미지를 조회하지 않습니다.
 * - 취소, 401, 오류, 언마운트, 이미지 디코딩 오류 시 생성된 모든 blob URL을 즉시 폐기합니다.
 */
export function createRc2ResultReviewRequest(deps: Rc2ResultReviewDeps = {}) {
  const controller = new AbortController()
  const { signal } = controller
  const urls: string[] = []
  const readOnlyRequester = createReadOnlyRequester(deps.requester)

  const revokeImages = () => {
    for (const url of urls.splice(0)) URL.revokeObjectURL(url)
  }

  const cancel = () => {
    controller.abort()
    revokeImages()
  }

  const cancelForImage = (uri: string) => {
    if (signal.aborted || !urls.includes(uri)) return false
    cancel()
    return true
  }

  return {
    signal,
    async load(
      storeId: string,
      jobId: string,
      expectedRevision: number,
      accessToken: string,
    ): Promise<Rc2ReviewOutcome> {
      if (!isDevRc2ResultReviewEnabled()) {
        throw new ApiClientError('RC2 읽기 전용 결과 조회가 활성화되지 않았습니다.', 'configuration')
      }
      if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 0) {
        throw new TypeError('expectedRevision must be a non-negative integer')
      }

      try {
        signal.throwIfAborted()
        const initial = await getOwnerAdResult(storeId, jobId, accessToken, readOnlyRequester, signal)
        signal.throwIfAborted()

        if (initial.confirmedResult === null) {
          return {
            status: 'unconfirmed',
            storeId,
            jobId,
            expectedRevision,
            result: initial,
          }
        }

        if (initial.confirmedRevision !== expectedRevision || initial.confirmedResult.revision !== expectedRevision) {
          return {
            status: 'revision-mismatch',
            storeId,
            jobId,
            expectedRevision,
            actualRevision: initial.confirmedRevision,
            result: initial,
          }
        }

        const loadedAssets = await loadAuthenticatedResultAssets(initial.confirmedResult, accessToken, signal, {
          useBlobFetch: true,
          fetchAsset: deps.fetchAsset,
          onCreatedBlobUrl: url => { urls.push(url) },
        })

        let finalResult = initial
        let revisionRecheckedAfterImages = false

        if (loadedAssets.fetchedAnyAsset) {
          const rechecked = await getOwnerAdResult(storeId, jobId, accessToken, readOnlyRequester, signal)
          signal.throwIfAborted()
          revisionRecheckedAfterImages = true

          if (rechecked.confirmedResult === null) {
            revokeImages()
            return {
              status: 'unconfirmed',
              storeId,
              jobId,
              expectedRevision,
              result: rechecked,
            }
          }
          if (rechecked.confirmedRevision !== expectedRevision || rechecked.confirmedResult.revision !== expectedRevision) {
            revokeImages()
            return {
              status: 'revision-mismatch',
              storeId,
              jobId,
              expectedRevision,
              actualRevision: rechecked.confirmedRevision,
              result: rechecked,
            }
          }
          finalResult = rechecked
        }

        const assets: Record<OwnerResultAssetName, Rc2AssetSlot> = {
          sns_final: toRc2AssetSlot(loadedAssets.assets.sns_final),
          app_thumbnail: toRc2AssetSlot(loadedAssets.assets.app_thumbnail),
          landing_image: toRc2AssetSlot(loadedAssets.assets.landing_image),
        }

        return {
          status: 'ready',
          storeId,
          jobId,
          expectedRevision,
          confirmedRevision: expectedRevision,
          result: finalResult,
          assets,
          failedAssetCount: loadedAssets.failedAssetCount,
          missingAssetCount: loadedAssets.missingAssetCount,
          imageRevisionPinnedByPath: loadedAssets.fetchedAnyAsset && loadedAssets.allAssetsRevisionPinned,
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
