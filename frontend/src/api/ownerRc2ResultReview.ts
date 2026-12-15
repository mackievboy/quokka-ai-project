import {
  requestAuthenticatedAsset,
  requestAuthenticatedJson,
  type AuthenticatedRequester,
  type AuthenticatedResponse,
} from './authenticatedClient.ts'
import { ApiClientError } from './client.ts'
import {
  getOwnerAdResult,
  type OwnerAdResult,
  type OwnerResultAssetName,
} from './ownerAdResults.ts'
import {
  isDevRc2ResultReviewEnabled,
  RC2_RESULT_ASSET_NAMES,
} from '../features/ownerApi/rc2ResultReviewTarget.ts'

export type Rc2ReviewFailure = 'authentication' | 'missing' | 'unavailable' | 'configuration' | 'failed'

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

export type Rc2AssetFetcher = (
  path: `/${string}`,
  expectedContentType: 'image/png' | 'image/jpeg',
  accessToken: string,
  signal: AbortSignal,
) => Promise<AuthenticatedResponse<Blob>>

export interface Rc2ResultReviewDeps {
  requester?: AuthenticatedRequester
  fetchAsset?: Rc2AssetFetcher
}

export function rc2ReviewFailure(error: unknown): Rc2ReviewFailure {
  if (error instanceof ApiClientError) {
    if (error.status === 401) return 'authentication'
    if (error.status === 403 || error.status === 404) return 'missing'
    if (error.status === 503 || error.kind === 'timeout' || error.kind === 'network') return 'unavailable'
    if (error.kind === 'configuration') return 'configuration'
  }
  return 'failed'
}

function assetFailureMessage(failure: Rc2ReviewFailure): string {
  if (failure === 'missing') return '권한이 없거나 해당 이미지를 서버에서 찾을 수 없습니다 (403/404).'
  if (failure === 'unavailable') return '이미지 조회가 일시적으로 지연되거나 네트워크 오류가 발생했습니다 (503/네트워크).'
  if (failure === 'configuration') return 'Backend 주소 또는 이미지 경로 설정을 확인해 주세요.'
  return '이미지 응답 형식을 확인하지 못했거나 불러오기에 실패했습니다.'
}

function isAbortError(error: unknown): boolean {
  return (error instanceof Error && error.name === 'AbortError')
    || (error instanceof ApiClientError && error.kind === 'cancelled')
}

function isRevisionPinnedInAssetUri(uri: string, expectedRevision: number): boolean {
  return uri.includes(`/revisions/${expectedRevision}/`)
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
  const baseRequester = deps.requester ?? requestAuthenticatedJson
  const fetchAsset = deps.fetchAsset ?? requestAuthenticatedAsset

  const readOnlyRequester: AuthenticatedRequester = (path, options) => {
    const method = (options.method ?? 'GET').toUpperCase()
    if (method !== 'GET') {
      throw new ApiClientError('RC2 읽기 전용 결과 조회에서는 변경 요청을 보낼 수 없습니다.', 'configuration')
    }
    return baseRequester(path, { ...options, method: 'GET' })
  }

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

        const assets = {} as Record<OwnerResultAssetName, Rc2AssetSlot>
        let fetchedAnyAsset = false
        let allAssetsRevisionPinned = true
        let failedAssetCount = 0
        let missingAssetCount = 0

        for (const name of RC2_RESULT_ASSET_NAMES) {
          const asset = initial.confirmedResult.assets[name]
          if (!asset) {
            missingAssetCount += 1
            allAssetsRevisionPinned = false
            assets[name] = {
              status: 'missing',
              message: '확정 결과 응답에 이 이미지 자산이 포함되지 않았습니다.',
            }
            continue
          }

          if (!isRevisionPinnedInAssetUri(asset.uri, expectedRevision)) {
            allAssetsRevisionPinned = false
          }

          fetchedAnyAsset = true
          try {
            const response = await fetchAsset(asset.uri as `/${string}`, asset.contentType, accessToken, signal)
            signal.throwIfAborted()
            const uri = URL.createObjectURL(response.data)
            urls.push(uri)
            assets[name] = {
              status: 'ready',
              uri,
              contentType: asset.contentType,
              byteLength: response.data.size,
            }
          } catch (error) {
            if (signal.aborted || isAbortError(error)) throw error
            if (error instanceof ApiClientError && [401, 403, 404].includes(error.status ?? 0)) throw error
            failedAssetCount += 1
            const failure = rc2ReviewFailure(error)
            assets[name] = {
              status: 'error',
              failure,
              message: assetFailureMessage(failure),
            }
          }
        }

        let finalResult = initial
        let revisionRecheckedAfterImages = false

        if (fetchedAnyAsset) {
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

        return {
          status: 'ready',
          storeId,
          jobId,
          expectedRevision,
          confirmedRevision: expectedRevision,
          result: finalResult,
          assets,
          failedAssetCount,
          missingAssetCount,
          imageRevisionPinnedByPath: fetchedAnyAsset && allAssetsRevisionPinned,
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
