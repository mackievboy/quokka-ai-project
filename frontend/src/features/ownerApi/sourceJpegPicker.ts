import {
  fetchOwnerSourceAssetBlob,
  ownerSourceAssetImageSource,
  uploadOwnerSourceJpeg,
  validateRawJpegBytes,
  type OwnerResourceCreation,
  type OwnerSourceAsset,
  type OwnerSourceAssetImageSource,
  type RawJpegValidationResult,
} from '../../api/ownerManagement.ts'
import type { AuthenticatedRequester } from '../../api/authenticatedClient.ts'
import {
  createWebCanvasRasterAdapter,
  normalizePickedImageToJpeg,
  type ImageRasterAdapter,
  type PreparedSourceJpeg,
  type SourceJpegLimits,
  type SourceJpegNormalizationResult,
} from './sourceJpegNormalizer.ts'
import { createExpoImageManipulatorAdapter } from './expoImageManipulatorAdapter.ts'

export type RawByteReader = (uri: string) => Promise<Uint8Array>

async function defaultReadUriBytes(uri: string): Promise<Uint8Array> {
  const response = await fetch(uri)
  if (!response.ok) {
    throw new Error('선택한 사진 파일을 읽지 못했습니다.')
  }
  const buffer = await response.arrayBuffer()
  return new Uint8Array(buffer)
}

export type PickedJpegResult =
  | { ok: true; bytes: Uint8Array; byteLength: number }
  | { ok: false; code: 'EMPTY' | 'TOO_LARGE' | 'PNG_UNSUPPORTED' | 'NOT_JPEG' | 'READ_ERROR'; message: string }

/**
 * Low-level raw JPEG check without conversion (kept for direct raw-byte validation callers).
 */
export async function readAndValidatePickedJpeg(
  uri: string,
  mimeHint?: string | null,
  readBytes: RawByteReader = defaultReadUriBytes,
): Promise<PickedJpegResult> {
  try {
    const bytes = await readBytes(uri)
    const checked: RawJpegValidationResult = validateRawJpegBytes(bytes, mimeHint)
    if (!checked.ok) {
      return checked
    }
    return { ok: true, bytes, byteLength: checked.byteLength }
  } catch {
    return { ok: false, code: 'READ_ERROR', message: '선택한 JPEG 파일을 읽지 못했습니다. 다시 선택해 주세요.' }
  }
}

/**
 * Reads a picked photo URI and normalizes it according to the upload contract:
 * - Applies EXIF orientation
 * - Preserves aspect ratio with NO upscaling
 * - Enforces max edge <= 4096px, total pixels <= 12MP, JPEG <= 10MiB
 */
export async function readAndNormalizePickedPhoto(
  uri: string,
  options: {
    mimeHint?: string | null
    exifHintOrientation?: number | null
    limits?: SourceJpegLimits
    readBytes?: RawByteReader
    adapter?: ImageRasterAdapter | null
    signal?: AbortSignal
  } = {},
): Promise<SourceJpegNormalizationResult | { ok: false; code: 'READ_ERROR'; message: string }> {
  if (options.signal?.aborted) {
    return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
  }
  const readBytes = options.readBytes ?? defaultReadUriBytes
  let rawBytes: Uint8Array
  try {
    rawBytes = await readBytes(uri)
  } catch {
    if (options.signal?.aborted) {
      return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
    }
    return { ok: false, code: 'READ_ERROR', message: '선택한 사진 파일을 읽지 못했습니다. 다시 선택해 주세요.' }
  }
  if (options.signal?.aborted) {
    return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
  }
  let resolvedAdapter = options.adapter
  if (resolvedAdapter === undefined) {
    // Web uses HTML Canvas; Native (Android/iOS) uses expo-image-manipulator.
    const webAdapter = createWebCanvasRasterAdapter()
    resolvedAdapter = webAdapter ?? createExpoImageManipulatorAdapter(uri, { readBytes })
  }
  return normalizePickedImageToJpeg(rawBytes, {
    mimeHint: options.mimeHint,
    exifHintOrientation: options.exifHintOrientation,
    limits: options.limits,
    adapter: resolvedAdapter,
    signal: options.signal,
  })
}

export interface PreparedJpegUploadAttempt {
  readonly storeId: string
  readonly idempotencyKey: string
  readonly byteLength: number
  readonly width: number
  readonly height: number
  readonly tempFileUri: string | null
  readonly hasPreservedBytes: boolean
  /** Authoritative asset returned by the Backend (including server-computed sha256). */
  readonly completedAsset: OwnerSourceAsset | null
  upload(
    accessToken: string,
    options?: { signal?: AbortSignal },
    requester?: AuthenticatedRequester,
  ): Promise<OwnerResourceCreation<OwnerSourceAsset>>
  retry(
    accessToken: string,
    options?: { signal?: AbortSignal },
    requester?: AuthenticatedRequester,
  ): Promise<OwnerResourceCreation<OwnerSourceAsset>>
  /**
   * For `409 SOURCE_UPLOAD_EXPIRED`: rotates ONLY the Idempotency-Key while keeping
   * the EXACT SAME preserved converted JPEG bytes without re-converting.
   */
  rotateKeyForExpiredReservation(nextIdempotencyKey: string): void
  dispose(): void
}

/**
 * Preserves the exact converted JPEG byte buffer & temp file until upload completes:
 * - Never re-encodes or mutates bytes across retries or idempotent re-submissions.
 * - Deduplicates concurrent in-flight uploads.
 * - Releases preserved bytes AND cleans up temp file upon server completion or explicit dispose().
 * - Stores ONLY the server-computed SHA-256 returned in OwnerSourceAsset; never trusts any client hash.
 */
export function createPreparedJpegUploadAttempt(
  storeId: string,
  prepared: PreparedSourceJpeg,
  initialIdempotencyKey: string,
): PreparedJpegUploadAttempt {
  // Defensive immutable copy so callers cannot mutate preserved upload bytes externally.
  let preservedBytes: Uint8Array | null = new Uint8Array(prepared.bytes)
  let currentTempFileUri: string | null = prepared.tempFileUri ?? null
  let currentKey = initialIdempotencyKey
  let pending: Promise<OwnerResourceCreation<OwnerSourceAsset>> | null = null
  let completedResult: OwnerResourceCreation<OwnerSourceAsset> | null = null
  let disposed = false

  const releaseLocalResources = () => {
    preservedBytes = null
    currentTempFileUri = null
    if (prepared.cleanupTempFile) {
      void Promise.resolve(prepared.cleanupTempFile()).catch(() => undefined)
    }
  }

  const runUpload = (
    accessToken: string,
    options: { signal?: AbortSignal } = {},
    requester?: AuthenticatedRequester,
  ): Promise<OwnerResourceCreation<OwnerSourceAsset>> => {
    if (completedResult) return Promise.resolve(completedResult)
    if (pending) return pending
    if (disposed || !preservedBytes) {
      return Promise.reject(new Error('보존된 변환 JPEG 바이트가 해제되었습니다. 사진을 다시 선택해 주세요.'))
    }
    const bytesToSend = preservedBytes
    const keyToSend = currentKey
    const request = uploadOwnerSourceJpeg(
      storeId,
      bytesToSend,
      keyToSend,
      accessToken,
      { mimeHint: 'image/jpeg', signal: options.signal },
      requester,
    ).then((result) => {
      // Server response is the sole authority for sha256; release memory + temp file on completion.
      releaseLocalResources()
      if (!disposed) {
        completedResult = result
      }
      return result
    })
    let wrapped: Promise<OwnerResourceCreation<OwnerSourceAsset>>
    wrapped = request.finally(() => {
      if (pending === wrapped) pending = null
    })
    pending = wrapped
    return wrapped
  }

  return {
    storeId,
    get idempotencyKey() {
      return currentKey
    },
    byteLength: prepared.byteLength,
    width: prepared.width,
    height: prepared.height,
    get tempFileUri() {
      return currentTempFileUri
    },
    get hasPreservedBytes() {
      return preservedBytes !== null
    },
    get completedAsset() {
      return completedResult?.item ?? null
    },
    upload: runUpload,
    retry: runUpload,
    rotateKeyForExpiredReservation(nextIdempotencyKey: string) {
      if (completedResult || disposed) return
      if (!preservedBytes) {
        throw new Error('보존된 변환 JPEG 바이트가 없습니다.')
      }
      currentKey = nextIdempotencyKey
    },
    dispose() {
      disposed = true
      releaseLocalResources()
    },
  }
}

export interface ManagedPreviewController {
  readonly uri: string | null
  readonly source: OwnerSourceAssetImageSource | null
  load(storeId: string, assetId: string, accessToken: string): Promise<OwnerSourceAssetImageSource | null>
  clear(): void
}

/**
 * Tracks Bearer-authenticated source-asset JPEG previews:
 * - On Web (`useBlobFetch: true`), fetches Blob via Bearer auth and creates/revokes an Object URL.
 * - On Native (`useBlobFetch: false`, Android/iOS), builds a React Native Image source with
 *   `Authorization: Bearer` + `Cache-Control: no-store` headers directly WITHOUT downloading a Blob.
 * Guarantees deterministic revocation/clearing on replacement, store/account switch, or unmount.
 */
export function createSourceAssetPreviewController(
  useBlobFetch: boolean,
  blobFetcher = fetchOwnerSourceAssetBlob,
  nativeSourceBuilder = ownerSourceAssetImageSource,
): ManagedPreviewController {
  let controller: AbortController | null = null
  let currentUrl: string | null = null
  let currentSource: OwnerSourceAssetImageSource | null = null
  let seq = 0

  const revokeCurrent = () => {
    if (currentUrl && useBlobFetch && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(currentUrl)
    }
    currentUrl = null
    currentSource = null
  }

  return {
    get uri() {
      return currentUrl
    },
    get source() {
      return currentSource
    },
    clear() {
      seq += 1
      controller?.abort()
      controller = null
      revokeCurrent()
    },
    async load(storeId: string, assetId: string, accessToken: string) {
      const runSeq = ++seq
      controller?.abort()
      controller = null

      if (!useBlobFetch) {
        try {
          const nativeSource = nativeSourceBuilder(storeId, assetId, accessToken)
          if (runSeq !== seq) return null
          revokeCurrent()
          currentUrl = nativeSource.uri
          currentSource = nativeSource
          return nativeSource
        } catch {
          if (runSeq === seq) {
            revokeCurrent()
          }
          return null
        }
      }

      const nextController = new AbortController()
      controller = nextController
      try {
        const blob = await blobFetcher(storeId, assetId, accessToken, nextController.signal)
        if (nextController.signal.aborted || runSeq !== seq) return null
        const url = typeof URL.createObjectURL === 'function' ? URL.createObjectURL(blob) : null
        if (nextController.signal.aborted || runSeq !== seq) {
          if (url && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
          return null
        }
        revokeCurrent()
        if (!url) return null
        const webSource: OwnerSourceAssetImageSource = { uri: url }
        currentUrl = url
        currentSource = webSource
        return webSource
      } catch {
        if (runSeq === seq) {
          revokeCurrent()
        }
        return null
      }
    },
  }
}
