/**
 * Contract-independent Frontend state machine & guardrails for the separated
 * Instagram publication flow:
 * - Strictly separates Original Input JPEG (owner_source_assets, <= 10MiB) from
 *   derived Instagram Publish JPEG (confirmed sns_final PNG -> <= 8,000,000B, 4:5 ~ 1.91:1).
 * - Contains ZERO hardcoded unconfirmed HTTP URLs or unconfirmed wire DTO parsers.
 * - Enforces Fail-Closed ratio/size validation (NO auto-crop, NO padding),
 *   server-authoritative prepare-slot status (no client-side guessing),
 *   integrity drift detection (including publishContentSha256 covering caption,
 *   hashtags, and store/place/session metadata), explicit published_id_unknown &
 *   uncertain-outcome locking, platform-separated Web/Native preview lifecycles,
 *   and first-frame account/store/job context isolation.
 */

export const INSTAGRAM_PUBLISH_JPEG_MAX_BYTES = 8_000_000
/** Exact integer ratio bounds matching llm/app/publishing/checks.py (4:5 <= w:h <= 1.91:1). */
export const INSTAGRAM_RATIO_MIN = Object.freeze({ width: 4, height: 5 })
export const INSTAGRAM_RATIO_MAX = Object.freeze({ width: 191, height: 100 })

const SHA256_PATTERN = /^[0-9a-f]{64}$/u
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u
const BASE64_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

export type InstagramPublishAssetKind = 'instagram_publish_jpeg'

/**
 * Server-authoritative status of whether `(account_id, job_id, revision, sns_attempt)`
 * has already consumed a Meta prepare slot (`sns_publish.requests` / `sns_publish.preparations`).
 * Frontend MUST keep this `'unknown'` until confirmed by Backend status response;
 * `'unknown'` fails closed and blocks approval/prepare/revocation actions.
 */
export type ServerPrepareSlotState = 'available' | 'consumed' | 'unknown'

export interface InstagramPublishAssetPreview {
  readonly kind: InstagramPublishAssetKind
  readonly id: string
  readonly storeId: string
  readonly jobId: string
  readonly revision: number
  readonly snsAttempt: number
  readonly sourcePngSha256: string
  readonly assetSha256: string
  readonly contentType: 'image/jpeg'
  readonly byteLength: number
  readonly width: number
  readonly height: number
  /**
   * Server-computed SHA-256 fingerprint of the pre-prepare publish content
   * (`instagram_caption`, `hashtags`, store name, place, and operating time —
   * matching `sns_owner.py` `spec.content_hash`). The final assembled Meta caption
   * (`plan.caption`, adding formatted store/place/time lines and region hashtags)
   * is separately locked at Meta `/approve` via `If-Match: "<plan_hash>"`.
   */
  readonly publishContentSha256: string
  readonly storedAt: string
}

export interface InstagramApprovalRecord {
  readonly approvalId: string
  readonly storeId: string
  readonly jobId: string
  readonly revision: number
  readonly snsAttempt: number
  readonly publishAssetId: string
  readonly publishAssetSha256: string
  readonly sourcePngSha256: string
  /** Matches `InstagramPublishAssetPreview.publishContentSha256` (caption + hashtags + business metadata). */
  readonly publishContentSha256: string
  readonly approvedAt: string
  readonly validUntil: string
  readonly revokedAt: string | null
}

export type MetaPublicationStage =
  | 'none'
  | 'prepared'
  | 'sending'
  | 'unknown'
  | 'published_id_unknown'
  | 'published'
  | 'blocked'
  | 'not_sent'
  | 'rejected'

export interface InstagramPublishIntegrityTuple {
  readonly revision: number
  readonly snsAttempt: number
  readonly sourcePngSha256: string
  readonly publishAssetId: string
  readonly publishAssetSha256: string
  readonly publishContentSha256: string
}

export type InstagramImageCheckResult =
  | { ok: true }
  | { ok: false; code: 'PUBLISH_IMAGE_UNSUPPORTED'; reason: 'RATIO' | 'SIZE' | 'FORMAT' | 'DIMENSIONS'; message: string }

/**
 * Exact integer ratio & 8,000,000-byte Fail-Closed check (matching llm/app/publishing/checks.py).
 * Never crops or adds padding.
 */
export function validateInstagramPublishImageSpec(spec: {
  width: number
  height: number
  byteLength: number
  contentType: string
}): InstagramImageCheckResult {
  if (spec.contentType !== 'image/jpeg') {
    return {
      ok: false,
      code: 'PUBLISH_IMAGE_UNSUPPORTED',
      reason: 'FORMAT',
      message: 'Instagram 게시용 이미지는 서버가 변환한 JPEG(image/jpeg) 형식만 허용됩니다.',
    }
  }
  if (!Number.isInteger(spec.width) || spec.width <= 0 || !Number.isInteger(spec.height) || spec.height <= 0) {
    return {
      ok: false,
      code: 'PUBLISH_IMAGE_UNSUPPORTED',
      reason: 'DIMENSIONS',
      message: '게시용 JPEG의 해상도 정보를 확인할 수 없습니다.',
    }
  }
  if (!Number.isInteger(spec.byteLength) || spec.byteLength <= 0 || spec.byteLength > INSTAGRAM_PUBLISH_JPEG_MAX_BYTES) {
    return {
      ok: false,
      code: 'PUBLISH_IMAGE_UNSUPPORTED',
      reason: 'SIZE',
      message: 'Instagram 게시용 JPEG는 8,000,000바이트(8MB) 이하만 허용됩니다. 자동 크롭이나 임의 변형은 수행하지 않습니다.',
    }
  }
  // Exact integer cross-multiplication: 4/5 <= width/height <= 191/100
  const tooTall = spec.width * INSTAGRAM_RATIO_MIN.height < spec.height * INSTAGRAM_RATIO_MIN.width
  const tooWide = spec.width * INSTAGRAM_RATIO_MAX.height > spec.height * INSTAGRAM_RATIO_MAX.width
  if (tooTall || tooWide) {
    return {
      ok: false,
      code: 'PUBLISH_IMAGE_UNSUPPORTED',
      reason: 'RATIO',
      message: `Instagram 허용 비율(4:5 ~ 1.91:1)을 벗어난 이미지입니다 (${spec.width}×${spec.height}). 자동 크롭이나 여백 추가 없이 게시를 차단합니다.`,
    }
  }
  return { ok: true }
}

/**
 * Strict guard preventing an original owner_source_assets upload from being passed
 * into the Instagram publication approval pipeline.
 */
export function isValidInstagramPublishAssetPreview(value: unknown): value is InstagramPublishAssetPreview {
  if (!value || typeof value !== 'object') return false
  const asset = value as Record<string, unknown>
  if (asset.kind !== 'instagram_publish_jpeg') return false
  if (typeof asset.id !== 'string' || !UUID_PATTERN.test(asset.id)) return false
  if (typeof asset.storeId !== 'string' || !UUID_PATTERN.test(asset.storeId)) return false
  if (typeof asset.jobId !== 'string' || !UUID_PATTERN.test(asset.jobId)) return false
  if (typeof asset.revision !== 'number' || !Number.isInteger(asset.revision) || asset.revision < 1) return false
  if (typeof asset.snsAttempt !== 'number' || !Number.isInteger(asset.snsAttempt) || asset.snsAttempt < 1) return false
  if (typeof asset.sourcePngSha256 !== 'string' || !SHA256_PATTERN.test(asset.sourcePngSha256)) return false
  if (typeof asset.assetSha256 !== 'string' || !SHA256_PATTERN.test(asset.assetSha256)) return false
  if (typeof asset.publishContentSha256 !== 'string' || !SHA256_PATTERN.test(asset.publishContentSha256)) return false
  if (typeof asset.contentType !== 'string' || typeof asset.width !== 'number' || typeof asset.height !== 'number' || typeof asset.byteLength !== 'number') return false
  const check = validateInstagramPublishImageSpec({
    width: asset.width,
    height: asset.height,
    byteLength: asset.byteLength,
    contentType: asset.contentType,
  })
  return check.ok
}

export function extractIntegrityTuple(asset: InstagramPublishAssetPreview): InstagramPublishIntegrityTuple {
  return {
    revision: asset.revision,
    snsAttempt: asset.snsAttempt,
    sourcePngSha256: asset.sourcePngSha256,
    publishAssetId: asset.id,
    publishAssetSha256: asset.assetSha256,
    publishContentSha256: asset.publishContentSha256,
  }
}

export function approvalMatchesCurrentPublishAsset(
  approval: InstagramApprovalRecord | null,
  asset: InstagramPublishAssetPreview | null,
  nowMs: number = Date.now(),
): { valid: boolean; reason: 'NO_APPROVAL' | 'NO_ASSET' | 'REVOKED' | 'EXPIRED' | 'INPUT_CHANGED' | null } {
  if (!asset) return { valid: false, reason: 'NO_ASSET' }
  if (!approval) return { valid: false, reason: 'NO_APPROVAL' }
  if (approval.revokedAt !== null) return { valid: false, reason: 'REVOKED' }
  const validUntilMs = Date.parse(approval.validUntil)
  if (!Number.isFinite(validUntilMs) || validUntilMs <= nowMs) {
    return { valid: false, reason: 'EXPIRED' }
  }
  if (
    approval.storeId !== asset.storeId
    || approval.jobId !== asset.jobId
    || approval.revision !== asset.revision
    || approval.snsAttempt !== asset.snsAttempt
    || approval.publishAssetId !== asset.id
    || approval.publishAssetSha256 !== asset.assetSha256
    || approval.sourcePngSha256 !== asset.sourcePngSha256
    || approval.publishContentSha256 !== asset.publishContentSha256
  ) {
    return { valid: false, reason: 'INPUT_CHANGED' }
  }
  return { valid: true, reason: null }
}

export type InstagramPublishWorkflowPhase =
  | 'server_status_unconfirmed'
  | 'job_not_ready'
  | 'meta_published_id_unknown'
  | 'locked_duplicate_or_unknown'
  | 'unsupported_image_422'
  | 'needs_publish_asset'
  | 'ready_for_approval'
  | 'reapproval_required'
  | 'approved_ready_for_prepare'
  | 'meta_prepared_ready_for_send'
  | 'meta_published'

export interface InstagramPublishWorkflowInput {
  readonly contextKey: string
  readonly boundContextKey: string
  readonly isJobUnknown: boolean
  /** True on 409 PUBLICATION_CONFIRMATION_PENDING or network-uncertain /approve·/prepare outcome. */
  readonly hasUncertainPublishOutcome?: boolean
  readonly hasConfirmedResult: boolean
  readonly confirmedRevision: number | null
  readonly publishAsset: InstagramPublishAssetPreview | null
  readonly approval: InstagramApprovalRecord | null
  readonly metaStage: MetaPublicationStage
  readonly preparedPlanHash: string | null
  /**
   * Server-authoritative slot status returned by Backend status/publication API.
   * Must be `'unknown'` before Backend confirms state; Frontend NEVER estimates this locally.
   */
  readonly serverPrepareSlotState: ServerPrepareSlotState
  readonly unsupportedImageMessage: string | null
  readonly nowMs?: number
}

export interface InstagramPublishWorkflowView {
  readonly phase: InstagramPublishWorkflowPhase
  readonly label: string
  readonly description: string
  readonly tone: 'gray' | 'orange' | 'green' | 'red'
  readonly canRequestPublishAsset: boolean
  readonly canIssueApproval: boolean
  readonly canRevokeApproval: boolean
  readonly canPrepareMeta: boolean
  readonly canExecuteMetaApprove: boolean
  readonly requiresNewRevisionForReprepare: boolean
  readonly duplicatePublishBlocked: boolean
  readonly visiblePublishAsset: InstagramPublishAssetPreview | null
  readonly visibleApproval: InstagramApprovalRecord | null
}

const DUPLICATE_LOCKED_META_STAGES: ReadonlySet<MetaPublicationStage> = new Set([
  'sending',
  'unknown',
  'published_id_unknown',
  'published',
  'not_sent',
  'rejected',
])

/**
 * Pure deterministic workflow resolver with first-frame context isolation.
 * - Immediately hides prior account/store/job asset & approval on the first render frame
 *   when `boundContextKey !== contextKey`.
 * - Strictly blocks duplicate publish and revocation in published_id_unknown, sending,
 *   unknown, published, not_sent, rejected, job-unknown, and network-uncertain states.
 * - Fails closed (`server_status_unconfirmed`) whenever `serverPrepareSlotState === 'unknown'`
 *   so Frontend never guesses re-approval eligibility without Backend confirmation.
 * - Blocks Meta prepare/approve on any revision/PNG/JPEG/publish-content drift (INPUT_CHANGED).
 */
export function resolveInstagramPublishWorkflow(input: InstagramPublishWorkflowInput): InstagramPublishWorkflowView {
  const contextMatches = input.boundContextKey === input.contextKey && input.contextKey !== ''
  const visiblePublishAsset = contextMatches ? input.publishAsset : null
  const visibleApproval = contextMatches ? input.approval : null
  const metaStage: MetaPublicationStage = contextMatches ? input.metaStage : 'none'
  const preparedPlanHash = contextMatches ? input.preparedPlanHash : null
  const unsupportedMsg = contextMatches ? input.unsupportedImageMessage : null
  const serverPrepareSlotState: ServerPrepareSlotState = contextMatches ? input.serverPrepareSlotState : 'unknown'
  const hasUncertainPublishOutcome = contextMatches ? Boolean(input.hasUncertainPublishOutcome) : false
  const nowMs = input.nowMs ?? Date.now()

  if (input.isJobUnknown || hasUncertainPublishOutcome || DUPLICATE_LOCKED_META_STAGES.has(metaStage)) {
    if (metaStage === 'published') {
      return {
        phase: 'meta_published',
        label: '게시 완료 (중복 게시 차단)',
        description: '이미 Instagram 게시가 완료되었습니다. 동일 작업은 재승인·철회·중복 게시할 수 없습니다.',
        tone: 'green',
        canRequestPublishAsset: false,
        canIssueApproval: false,
        canRevokeApproval: false,
        canPrepareMeta: false,
        canExecuteMetaApprove: false,
        requiresNewRevisionForReprepare: false,
        duplicatePublishBlocked: true,
        visiblePublishAsset,
        visibleApproval,
      }
    }
    if (metaStage === 'published_id_unknown') {
      return {
        phase: 'meta_published_id_unknown',
        label: '게시 결과 확인 중 · 외부 ID 미확정',
        description: 'Meta 게시는 진행되었을 수 있으나 외부 게시물 ID가 확정되지 않았습니다(published_id_unknown). 중복 게시와 승인 철회를 모두 차단하며, 서버 상태 재확인 전까지 어떤 재시도도 허용하지 않습니다.',
        tone: 'red',
        canRequestPublishAsset: false,
        canIssueApproval: false,
        canRevokeApproval: false,
        canPrepareMeta: false,
        canExecuteMetaApprove: false,
        requiresNewRevisionForReprepare: false,
        duplicatePublishBlocked: true,
        visiblePublishAsset,
        visibleApproval,
      }
    }
    return {
      phase: 'locked_duplicate_or_unknown',
      label: '결과 불명·전송 중 (중복 게시·철회 차단)',
      description: '전송 중이거나 외부 결과를 확인 중인 상태입니다. 중복 승인·승인 철회·자동 재게시를 모두 차단합니다.',
      tone: 'red',
      canRequestPublishAsset: false,
      canIssueApproval: false,
      canRevokeApproval: false,
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: true,
      visiblePublishAsset,
      visibleApproval,
    }
  }

  if (!contextMatches || serverPrepareSlotState === 'unknown') {
    return {
      phase: 'server_status_unconfirmed',
      label: '서버 게시 상태 확인 필요',
      description: '서버에서 현재 리비전의 승인·Meta 준비 이력 상태를 아직 확인하지 못했습니다. 클라이언트 추정으로 재승인 가능 여부를 결정하지 않으며, 서버 상태 조회 후 진행할 수 있습니다.',
      tone: 'gray',
      canRequestPublishAsset: false,
      canIssueApproval: false,
      canRevokeApproval: false,
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: false,
      visiblePublishAsset,
      visibleApproval,
    }
  }

  if (!input.hasConfirmedResult || input.confirmedRevision === null) {
    return {
      phase: 'job_not_ready',
      label: '확정 결과 대기',
      description: '확정된 광고 결과(confirmed_result)와 sns_final PNG가 저장된 뒤에 게시용 JPEG 준비를 진행할 수 있습니다.',
      tone: 'gray',
      canRequestPublishAsset: false,
      canIssueApproval: false,
      canRevokeApproval: false,
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: false,
      visiblePublishAsset: null,
      visibleApproval: null,
    }
  }

  if (unsupportedMsg) {
    return {
      phase: 'unsupported_image_422',
      label: 'Instagram 규격 미충족 (422)',
      description: unsupportedMsg,
      tone: 'red',
      canRequestPublishAsset: true,
      canIssueApproval: false,
      canRevokeApproval: false,
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: false,
      visiblePublishAsset: null,
      visibleApproval: null,
    }
  }

  const slotConsumedByServer = serverPrepareSlotState === 'consumed'

  if (!visiblePublishAsset || visiblePublishAsset.revision !== input.confirmedRevision) {
    const drifted = Boolean(visiblePublishAsset && visiblePublishAsset.revision !== input.confirmedRevision)
    return {
      phase: drifted ? 'reapproval_required' : 'needs_publish_asset',
      label: drifted ? '결과 변경 감지 · 재변환·재승인 필요' : '게시용 JPEG 준비 전',
      description: drifted
        ? '확정된 광고 리비전이 변경되었습니다. 기존 승인은 무효화되며 새 게시용 JPEG를 생성·미리보기한 뒤 다시 승인해야 합니다.'
        : '확정된 sns_final PNG를 서버에서 Instagram 게시용 JPEG(≤8MB, 4:5~1.91:1)로 변환해 미리보기를 확인해 주세요.',
      tone: drifted ? 'orange' : 'gray',
      canRequestPublishAsset: true,
      canIssueApproval: false,
      canRevokeApproval: Boolean(visibleApproval && visibleApproval.revokedAt === null && metaStage === 'none' && !slotConsumedByServer),
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: false,
      visiblePublishAsset: drifted ? null : visiblePublishAsset,
      visibleApproval: drifted ? null : visibleApproval,
    }
  }

  const approvalCheck = approvalMatchesCurrentPublishAsset(visibleApproval, visiblePublishAsset, nowMs)
  if (!approvalCheck.valid) {
    const needsReapproval = approvalCheck.reason === 'INPUT_CHANGED'
      || approvalCheck.reason === 'EXPIRED'
      || approvalCheck.reason === 'REVOKED'
    return {
      phase: needsReapproval ? 'reapproval_required' : 'ready_for_approval',
      label: needsReapproval ? '재승인 필요' : '미리보기 확인 · 승인 대기',
      description: slotConsumedByServer
        ? '서버 확인 결과 이 리비전은 이미 Meta 준비 이력이 존재합니다(중복 게시 방지 제약). 새 리비전으로 재생성한 뒤 다시 승인해 주세요.'
        : approvalCheck.reason === 'INPUT_CHANGED'
          ? '확정 문구(해시태그·영업 정보 포함) 또는 게시용 JPEG가 변경되어 기존 승인이 차단되었습니다. 미리보기를 다시 확인한 뒤 재승인해 주세요.'
          : approvalCheck.reason === 'EXPIRED'
            ? '기존 승인 유효기간이 만료되었습니다. 미리보기를 확인한 뒤 다시 승인해 주세요.'
            : approvalCheck.reason === 'REVOKED'
              ? '기존 승인이 철회되었습니다. 서버 확인 기준 Meta 준비 전 단계이므로 확인 후 재승인할 수 있습니다.'
              : '확정 문구(해시태그·영업 정보 포함)와 서버 변환 게시용 JPEG 미리보기를 확인한 뒤 명시적으로 승인 기록을 발급해 주세요.',
      tone: needsReapproval ? 'orange' : 'gray',
      canRequestPublishAsset: true,
      canIssueApproval: !slotConsumedByServer,
      canRevokeApproval: false,
      canPrepareMeta: false,
      canExecuteMetaApprove: false,
      requiresNewRevisionForReprepare: slotConsumedByServer,
      duplicatePublishBlocked: slotConsumedByServer,
      visiblePublishAsset,
      visibleApproval,
    }
  }

  if (metaStage === 'prepared' && preparedPlanHash && SHA256_PATTERN.test(preparedPlanHash)) {
    return {
      phase: 'meta_prepared_ready_for_send',
      label: 'Meta 준비 완료 · 최종 게시 승인 대기',
      description: '서버가 확정된 승인 기록으로 Meta 컨테이너와 최종 조립 캡션(plan.caption)을 준비했습니다. 자동 게시하지 않으며, 점주가 If-Match 확인 후 최종 승인을 눌러야 게시됩니다.',
      tone: 'orange',
      canRequestPublishAsset: false,
      canIssueApproval: false,
      canRevokeApproval: true,
      canPrepareMeta: false,
      canExecuteMetaApprove: true,
      requiresNewRevisionForReprepare: false,
      duplicatePublishBlocked: false,
      visiblePublishAsset,
      visibleApproval,
    }
  }

  return {
    phase: 'approved_ready_for_prepare',
    label: '점주 승인 완료 · Meta 준비 가능',
    description: '확정 문구(해시태그·영업 정보 지문)·게시용 JPEG·원본 PNG SHA-256에 결합된 점주 승인 기록이 저장되었습니다. 이제 Meta 준비를 실행할 수 있습니다.',
    tone: 'green',
    canRequestPublishAsset: false,
    canIssueApproval: false,
    canRevokeApproval: !slotConsumedByServer,
    canPrepareMeta: !slotConsumedByServer,
    canExecuteMetaApprove: false,
    requiresNewRevisionForReprepare: slotConsumedByServer,
    duplicatePublishBlocked: false,
    visiblePublishAsset,
    visibleApproval,
  }
}

export type InstagramPreviewPlatform = 'web' | 'native'
export type InstagramPreviewStorageMode = 'none' | 'web-blob' | 'native-memory'

export interface InstagramPreviewLifecycleOptions {
  readonly platform?: InstagramPreviewPlatform
  readonly urlApi?: Pick<typeof URL, 'createObjectURL' | 'revokeObjectURL'>
  /** Optional cleanup callback for any native temporary file URI registered via `registerNativeTempFile`. */
  readonly tempFileCleaner?: (fileUri: string) => void
}

export interface InstagramPreviewLifecycle {
  readonly platform: InstagramPreviewPlatform
  readonly mode: InstagramPreviewStorageMode
  readonly uri: string | null
  readonly contextKey: string
  /** Web-only: binds an authenticated JPEG Blob via `URL.createObjectURL` with deterministic single-revoke cleanup. */
  replaceWithBlob(blob: Blob, contextKey: string): string | null
  /**
   * Cross-platform:
   * - Web: wraps bytes as `image/jpeg` Blob Object URL (`web-blob`).
   * - Native (Android/iOS): validates JPEG magic + <= 8,000,000B and binds an in-memory
   *   `data:image/jpeg;base64,...` URI (`native-memory`) so private `no-store` images never
   *   enter Fresco/Glide/NSURLCache disk caches or pass `Authorization` headers into `<Image>`.
   */
  replaceWithBytes(bytes: Uint8Array, contentType: string, contextKey: string): string | null
  /** Tracks a native temporary file URI (if ever staged) so `clear()` deletes it deterministically. */
  registerNativeTempFile(fileUri: string): void
  clear(): void
}

function encodeBase64(bytes: Uint8Array): string {
  let out = ''
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i] ?? 0
    const has1 = i + 1 < bytes.length
    const has2 = i + 2 < bytes.length
    const b1 = has1 ? (bytes[i + 1] ?? 0) : 0
    const b2 = has2 ? (bytes[i + 2] ?? 0) : 0
    const triple = (b0 << 16) | (b1 << 8) | b2
    out += BASE64_ALPHABET[(triple >> 18) & 0x3f]
    out += BASE64_ALPHABET[(triple >> 12) & 0x3f]
    out += has1 ? BASE64_ALPHABET[(triple >> 6) & 0x3f] : '='
    out += has2 ? BASE64_ALPHABET[triple & 0x3f] : '='
  }
  return out
}

function hasValidJpegMarkers(bytes: Uint8Array): boolean {
  return bytes.byteLength >= 4
    && bytes[0] === 0xff
    && bytes[1] === 0xd8
    && bytes[bytes.byteLength - 2] === 0xff
    && bytes[bytes.byteLength - 1] === 0xd9
}

/**
 * Platform-separated lifecycle helper for authenticated Instagram publish-JPEG previews.
 * - Web (`platform: 'web'`): uses `URL.createObjectURL` / single-revoke `URL.revokeObjectURL`.
 * - Android/iOS (`platform: 'native'`): avoids native `<Image>` HTTP/disk cache persistence
 *   and `Authorization` header leakage by keeping verified JPEG bytes in an ephemeral
 *   in-memory `data:image/jpeg;base64,...` URI that is synchronously wiped on replacement,
 *   account/store/job switch, 401/403/404, 409 drift, or unmount.
 */
export function createInstagramPreviewLifecycle(
  optionsOrUrlApi: InstagramPreviewLifecycleOptions | Pick<typeof URL, 'createObjectURL' | 'revokeObjectURL'> = {},
): InstagramPreviewLifecycle {
  const isLegacyUrlApi = typeof (optionsOrUrlApi as Pick<typeof URL, 'createObjectURL'>).createObjectURL === 'function'
  const options: InstagramPreviewLifecycleOptions = isLegacyUrlApi
    ? { platform: 'web', urlApi: optionsOrUrlApi as Pick<typeof URL, 'createObjectURL' | 'revokeObjectURL'> }
    : (optionsOrUrlApi as InstagramPreviewLifecycleOptions)

  const platform: InstagramPreviewPlatform = options.platform ?? 'web'
  const urlApi = options.urlApi ?? URL
  const tempFileCleaner = options.tempFileCleaner

  let currentUri: string | null = null
  let currentMode: InstagramPreviewStorageMode = 'none'
  let boundContext = ''
  const trackedTempFiles = new Set<string>()

  const cleanupTempFiles = () => {
    if (trackedTempFiles.size === 0) return
    const files = Array.from(trackedTempFiles)
    trackedTempFiles.clear()
    if (!tempFileCleaner) return
    for (const fileUri of files) {
      try {
        tempFileCleaner(fileUri)
      } catch {
        // Never throw during unmount/context-switch cleanup.
      }
    }
  }

  const clear = () => {
    if (currentUri && currentMode === 'web-blob') {
      const toRevoke = currentUri
      currentUri = null
      currentMode = 'none'
      urlApi.revokeObjectURL(toRevoke)
    } else {
      currentUri = null
      currentMode = 'none'
    }
    boundContext = ''
    cleanupTempFiles()
  }

  return {
    get platform() {
      return platform
    },
    get mode() {
      return currentMode
    },
    get uri() {
      return currentUri
    },
    get contextKey() {
      return boundContext
    },
    replaceWithBlob(blob: Blob, contextKey: string) {
      if (platform !== 'web' || !contextKey || blob.size <= 0 || blob.size > INSTAGRAM_PUBLISH_JPEG_MAX_BYTES) {
        clear()
        return null
      }
      const nextUrl = urlApi.createObjectURL(blob)
      if (currentUri && currentMode === 'web-blob') {
        urlApi.revokeObjectURL(currentUri)
      }
      currentUri = nextUrl
      currentMode = 'web-blob'
      boundContext = contextKey
      return nextUrl
    },
    replaceWithBytes(bytes: Uint8Array, contentType: string, contextKey: string) {
      if (
        !contextKey
        || contentType !== 'image/jpeg'
        || bytes.byteLength <= 0
        || bytes.byteLength > INSTAGRAM_PUBLISH_JPEG_MAX_BYTES
        || !hasValidJpegMarkers(bytes)
      ) {
        clear()
        return null
      }
      if (platform === 'web') {
        const copy = new Uint8Array(bytes.byteLength)
        copy.set(bytes)
        const blob = new Blob([copy], { type: 'image/jpeg' })
        return this.replaceWithBlob(blob, contextKey)
      }
      // Native Android/iOS: in-memory data URI with zero persistent HTTP/disk image cache retention.
      cleanupTempFiles()
      currentUri = `data:image/jpeg;base64,${encodeBase64(bytes)}`
      currentMode = 'native-memory'
      boundContext = contextKey
      return currentUri
    },
    registerNativeTempFile(fileUri: string) {
      if (platform === 'native' && fileUri) {
        trackedTempFiles.add(fileUri)
      }
    },
    clear,
  }
}
