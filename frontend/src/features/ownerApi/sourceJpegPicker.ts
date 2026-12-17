import {
  fetchOwnerSourceAssetBlob,
  getOwnerManagedStore,
  ownerSourceAssetImageSource,
  patchOwnerManagedStore,
  uploadOwnerSourceJpeg,
  validateRawJpegBytes,
  type ManagedStore,
  type ManagedStorePatchInput,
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
  readonly source: OwnerSourceAssetImageSource | null
  readonly uri: string | null
  load(storeId: string, assetId: string, accessToken: string): Promise<OwnerSourceAssetImageSource | null>
  clear(): void
}

/**
 * Tracks Bearer-authenticated source-asset JPEG previews:
 * - Web (`useBlobFetch: true`): fetches authenticated Blob and manages Object URL creation/revocation.
 * - Native (`useBlobFetch: false`, Android/iOS): returns `{ uri, headers: { Authorization } }` directly
 *   without downloading up to 10 MiB into JS Blob memory.
 * Guarantees cleanup on replacement, store/account switch, logout, or unmount.
 */
export function createSourceAssetPreviewController(
  useBlobFetch: boolean,
  blobFetcher = fetchOwnerSourceAssetBlob,
  nativeSourceBuilder = ownerSourceAssetImageSource,
): ManagedPreviewController {
  let controller: AbortController | null = null
  let currentSource: OwnerSourceAssetImageSource | null = null
  let seq = 0

  const revokeCurrent = () => {
    if (currentSource && useBlobFetch && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(currentSource.uri)
    }
    currentSource = null
  }

  return {
    get source() {
      return currentSource
    },
    get uri() {
      return currentSource?.uri ?? null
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
          const nextSource = nativeSourceBuilder(storeId, assetId, accessToken)
          if (runSeq !== seq) return null
          revokeCurrent()
          currentSource = nextSource
          return nextSource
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
        if (!url || nextController.signal.aborted || runSeq !== seq) {
          if (url && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
          return null
        }
        revokeCurrent()
        currentSource = { uri: url }
        return currentSource
      } catch {
        if (runSeq === seq) {
          revokeCurrent()
        }
        return null
      }
    },
  }
}

export interface ManagedPreviewMapController {
  readonly sources: Readonly<Record<string, OwnerSourceAssetImageSource>>
  sync(
    storeId: string,
    entries: readonly { key: string; assetId: string | null }[],
    accessToken: string,
    options?: { forceReload?: boolean },
  ): Promise<Record<string, OwnerSourceAssetImageSource>>
  clear(): void
}

/**
 * Manages a keyed map of Bearer-authenticated source-asset JPEG previews (e.g. menu list photos).
 * - Native (`useBlobFetch: false`): builds `{ uri, headers: { Authorization, 'Cache-Control': 'no-store' }, cache: 'reload' }`.
 * - Web (`useBlobFetch: true`): fetches authenticated Blobs and revokes replaced/removed/cleared Object URLs.
 * - Guarantees zero stale previews or leaked Blob URLs across store switch, logout, permission denial, or unmount.
 */
export function createSourceAssetPreviewMapController(
  useBlobFetch: boolean,
  blobFetcher = fetchOwnerSourceAssetBlob,
  nativeSourceBuilder = ownerSourceAssetImageSource,
): ManagedPreviewMapController {
  let epoch = 0
  let activeStoreId: string | null = null
  let activeToken: string | null = null
  const controllers = new Map<string, AbortController>()
  const assetIds = new Map<string, string>()
  const sources = new Map<string, OwnerSourceAssetImageSource>()

  const revokeEntry = (key: string) => {
    controllers.get(key)?.abort()
    controllers.delete(key)
    const prev = sources.get(key)
    if (prev && useBlobFetch && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(prev.uri)
    }
    sources.delete(key)
    assetIds.delete(key)
  }

  const snapshot = (): Record<string, OwnerSourceAssetImageSource> => {
    const out: Record<string, OwnerSourceAssetImageSource> = {}
    for (const [k, v] of sources.entries()) out[k] = v
    return out
  }

  const clearAll = () => {
    epoch += 1
    for (const key of [...controllers.keys(), ...sources.keys()]) {
      revokeEntry(key)
    }
    activeStoreId = null
    activeToken = null
  }

  return {
    get sources() {
      return snapshot()
    },
    clear: clearAll,
    async sync(storeId, entries, accessToken, options = {}) {
      const forceReload = Boolean(options.forceReload)
      if (activeStoreId !== storeId || activeToken !== accessToken || forceReload) {
        clearAll()
      }
      const runEpoch = ++epoch
      activeStoreId = storeId
      activeToken = accessToken

      const wanted = new Map<string, string | null>()
      for (const entry of entries) wanted.set(entry.key, entry.assetId)

      for (const existingKey of [...sources.keys(), ...controllers.keys()]) {
        const nextAssetId = wanted.get(existingKey) ?? null
        if (!nextAssetId || assetIds.get(existingKey) !== nextAssetId) {
          revokeEntry(existingKey)
        }
      }

      if (!accessToken) {
        clearAll()
        return {}
      }

      const tasks: Promise<void>[] = []
      for (const [key, assetId] of wanted.entries()) {
        if (!assetId) continue
        if (!forceReload && assetIds.get(key) === assetId && sources.has(key)) continue
        revokeEntry(key)

        if (!useBlobFetch) {
          try {
            const nextSource = nativeSourceBuilder(storeId, assetId, accessToken)
            if (runEpoch !== epoch) return {}
            sources.set(key, nextSource)
            assetIds.set(key, assetId)
          } catch {
            revokeEntry(key)
          }
          continue
        }

        const controller = new AbortController()
        controllers.set(key, controller)
        tasks.push(
          blobFetcher(storeId, assetId, accessToken, controller.signal)
            .then((blob) => {
              if (controller.signal.aborted || runEpoch !== epoch) return
              const url = typeof URL.createObjectURL === 'function' ? URL.createObjectURL(blob) : null
              if (!url || controller.signal.aborted || runEpoch !== epoch) {
                if (url && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
                return
              }
              const prev = sources.get(key)
              if (prev && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(prev.uri)
              sources.set(key, { uri: url })
              assetIds.set(key, assetId)
            })
            .catch(() => {
              if (runEpoch === epoch && controllers.get(key) === controller) {
                revokeEntry(key)
              }
            })
            .finally(() => {
              if (controllers.get(key) === controller) controllers.delete(key)
            }),
        )
      }

      if (tasks.length > 0) {
        await Promise.all(tasks)
      }
      return runEpoch === epoch ? snapshot() : {}
    },
  }
}

export type StorePhotoRegistrationResult =
  | {
      status: 'completed'
      uploadedAsset: OwnerSourceAsset
      savedStore: ManagedStore
      reloadedStore: ManagedStore
    }
  | {
      status: 'store-save-failed'
      uploadedAsset: OwnerSourceAsset
      error: unknown
    }
  | {
      status: 'detail-reload-failed'
      uploadedAsset: OwnerSourceAsset
      savedStore: ManagedStore
      error: unknown
    }
  | {
      status: 'store-save-mismatch'
      uploadedAsset: OwnerSourceAsset
      savedStore: ManagedStore
      reloadedStore: ManagedStore
    }

export type StoreSaveAndReloadResult =
  | {
      status: 'completed'
      savedStore: ManagedStore
      reloadedStore: ManagedStore
    }
  | {
      status: 'detail-reload-failed'
      savedStore: ManagedStore
      error: unknown
    }

/**
 * Executes the full store representative photo registration flow:
 * 1. Upload normalized raw JPEG -> obtain server asset ID
 * 2. PATCH /owner/stores/{storeId} with photo_asset_id + expected_updated_at
 * 3. Re-fetch GET /owner/stores/{storeId} to confirm persisted photo_asset_id
 *
 * Guarantees that upload success + store PATCH failure is NEVER reported as overall success.
 */
export async function registerAndPersistStorePhoto(
  storeId: string,
  attempt: PreparedJpegUploadAttempt,
  expectedUpdatedAt: string,
  accessToken: string,
  options: {
    signal?: AbortSignal
    requester?: AuthenticatedRequester
    patchStore?: typeof patchOwnerManagedStore
    getStore?: typeof getOwnerManagedStore
  } = {},
): Promise<StorePhotoRegistrationResult> {
  const created = await attempt.upload(accessToken, { signal: options.signal }, options.requester)
  const patchStore = options.patchStore ?? patchOwnerManagedStore
  const getStore = options.getStore ?? getOwnerManagedStore

  let savedStore: ManagedStore
  try {
    savedStore = await patchStore(
      storeId,
      {
        photoAssetId: created.item.id,
        expectedUpdatedAt,
      },
      accessToken,
      options.requester,
      options.signal,
    )
  } catch (error) {
    return {
      status: 'store-save-failed',
      uploadedAsset: created.item,
      error,
    }
  }

  let reloadedStore: ManagedStore
  try {
    reloadedStore = await getStore(storeId, accessToken, options.requester, options.signal)
  } catch (error) {
    return {
      status: 'detail-reload-failed',
      uploadedAsset: created.item,
      savedStore,
      error,
    }
  }

  if (reloadedStore.photoAssetId !== created.item.id) {
    return {
      status: 'store-save-mismatch',
      uploadedAsset: created.item,
      savedStore,
      reloadedStore,
    }
  }

  return {
    status: 'completed',
    uploadedAsset: created.item,
    savedStore,
    reloadedStore,
  }
}

/**
 * Saves store edits via PATCH /owner/stores/{storeId} and immediately re-fetches
 * GET /owner/stores/{storeId} so stale detail/photo state never lingers.
 */
export async function saveStoreAndReloadDetail(
  storeId: string,
  patch: ManagedStorePatchInput,
  accessToken: string,
  options: {
    signal?: AbortSignal
    requester?: AuthenticatedRequester
    patchStore?: typeof patchOwnerManagedStore
    getStore?: typeof getOwnerManagedStore
  } = {},
): Promise<StoreSaveAndReloadResult> {
  const patchStore = options.patchStore ?? patchOwnerManagedStore
  const getStore = options.getStore ?? getOwnerManagedStore
  const savedStore = await patchStore(storeId, patch, accessToken, options.requester, options.signal)
  try {
    const reloadedStore = await getStore(storeId, accessToken, options.requester, options.signal)
    return { status: 'completed', savedStore, reloadedStore }
  } catch (error) {
    return { status: 'detail-reload-failed', savedStore, error }
  }
}
