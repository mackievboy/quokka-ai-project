import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInThisContext } from 'node:vm'

import {
  approvalMatchesCurrentPublishAsset,
  createInstagramPreviewLifecycle,
  extractIntegrityTuple,
  INSTAGRAM_PUBLISH_JPEG_MAX_BYTES,
  isValidInstagramPublishAssetPreview,
  resolveInstagramPublishWorkflow,
  validateInstagramPublishImageSpec,
} from '../src/features/ownerApi/instagramPublishState.ts'

const require = createRequire(import.meta.url)
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const STORE_ID = '10000000-0000-4000-8000-000000000001'
const JOB_ID = '40000000-0000-4000-8000-000000000001'
const ASSET_ID = '50000000-0000-4000-8000-000000000010'
const APPROVAL_ID = '60000000-0000-4000-8000-000000000020'
const PNG_SHA = 'a'.repeat(64)
const JPEG_SHA = 'b'.repeat(64)
const PUBLISH_CONTENT_SHA = 'c'.repeat(64)
const PLAN_HASH = 'd'.repeat(64)
const NOW_MS = Date.parse('2026-12-17T13:00:00Z')

const SAMPLE_PUBLISH_ASSET = {
  kind: 'instagram_publish_jpeg',
  id: ASSET_ID,
  storeId: STORE_ID,
  jobId: JOB_ID,
  revision: 1,
  snsAttempt: 1,
  sourcePngSha256: PNG_SHA,
  assetSha256: JPEG_SHA,
  contentType: 'image/jpeg',
  byteLength: 1_450_000,
  width: 1080,
  height: 1350, // exact 4:5 boundary
  publishContentSha256: PUBLISH_CONTENT_SHA,
  storedAt: '2026-12-17T12:55:00Z',
}

const SAMPLE_APPROVAL = {
  approvalId: APPROVAL_ID,
  storeId: STORE_ID,
  jobId: JOB_ID,
  revision: 1,
  snsAttempt: 1,
  publishAssetId: ASSET_ID,
  publishAssetSha256: JPEG_SHA,
  sourcePngSha256: PNG_SHA,
  publishContentSha256: PUBLISH_CONTENT_SHA,
  approvedAt: '2026-12-17T12:56:00Z',
  validUntil: '2026-12-17T14:00:00Z',
  revokedAt: null,
}

// 1. Exact Instagram 4:5 ~ 1.91:1 integer ratio & 8,000,000-byte Fail-Closed validation (NO auto-crop/padding)
assert.equal(validateInstagramPublishImageSpec({ width: 1080, height: 1080, byteLength: 1_000_000, contentType: 'image/jpeg' }).ok, true)
assert.equal(validateInstagramPublishImageSpec({ width: 1080, height: 1350, byteLength: INSTAGRAM_PUBLISH_JPEG_MAX_BYTES, contentType: 'image/jpeg' }).ok, true) // exact 4:5 & exact 8,000,000B
assert.equal(validateInstagramPublishImageSpec({ width: 1910, height: 1000, byteLength: 500_000, contentType: 'image/jpeg' }).ok, true) // exact 1.91:1

const tooTall = validateInstagramPublishImageSpec({ width: 1079, height: 1350, byteLength: 500_000, contentType: 'image/jpeg' })
assert.equal(tooTall.ok, false)
assert.equal(tooTall.code, 'PUBLISH_IMAGE_UNSUPPORTED')
assert.equal(tooTall.reason, 'RATIO')

const tooWide = validateInstagramPublishImageSpec({ width: 1911, height: 1000, byteLength: 500_000, contentType: 'image/jpeg' })
assert.equal(tooWide.ok, false)
assert.equal(tooWide.code, 'PUBLISH_IMAGE_UNSUPPORTED')
assert.equal(tooWide.reason, 'RATIO')

const tooLarge = validateInstagramPublishImageSpec({ width: 1080, height: 1080, byteLength: INSTAGRAM_PUBLISH_JPEG_MAX_BYTES + 1, contentType: 'image/jpeg' })
assert.equal(tooLarge.ok, false)
assert.equal(tooLarge.code, 'PUBLISH_IMAGE_UNSUPPORTED')
assert.equal(tooLarge.reason, 'SIZE')

const wrongMime = validateInstagramPublishImageSpec({ width: 1080, height: 1080, byteLength: 500_000, contentType: 'image/png' })
assert.equal(wrongMime.ok, false)
assert.equal(wrongMime.reason, 'FORMAT')

// 2. Strict separation: original owner_source_assets object is REJECTED as an InstagramPublishAssetPreview
assert.equal(isValidInstagramPublishAssetPreview(SAMPLE_PUBLISH_ASSET), true)
assert.equal(isValidInstagramPublishAssetPreview({ ...SAMPLE_PUBLISH_ASSET, kind: 'owner_source_asset' }), false)
assert.equal(isValidInstagramPublishAssetPreview({ ...SAMPLE_PUBLISH_ASSET, width: 1000, height: 2000 }), false)
assert.equal(extractIntegrityTuple(SAMPLE_PUBLISH_ASSET).publishAssetSha256, JPEG_SHA)
assert.equal(extractIntegrityTuple(SAMPLE_PUBLISH_ASSET).publishContentSha256, PUBLISH_CONTENT_SHA)

// 3. 4-tuple integrity drift detection (including hashtags/store/time in publishContentSha256) & revocation/expiry checks
assert.deepEqual(approvalMatchesCurrentPublishAsset(SAMPLE_APPROVAL, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: true, reason: null })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, revokedAt: '2026-12-17T12:59:00Z' }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'REVOKED' })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, validUntil: '2026-12-17T12:59:59Z' }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'EXPIRED' })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, publishContentSha256: 'e'.repeat(64) }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'INPUT_CHANGED' })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, publishAssetSha256: 'f'.repeat(64) }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'INPUT_CHANGED' })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, sourcePngSha256: 'f'.repeat(64) }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'INPUT_CHANGED' })
assert.deepEqual(approvalMatchesCurrentPublishAsset({ ...SAMPLE_APPROVAL, revision: 2 }, SAMPLE_PUBLISH_ASSET, NOW_MS), { valid: false, reason: 'INPUT_CHANGED' })

// 4. Full state machine transitions + server-authoritative prepare slot + duplicate/uncertain publish lock
const baseInput = {
  contextKey: 'owner-a:store-1:job-1',
  boundContextKey: 'owner-a:store-1:job-1',
  isJobUnknown: false,
  hasUncertainPublishOutcome: false,
  hasConfirmedResult: true,
  confirmedRevision: 1,
  publishAsset: null,
  approval: null,
  metaStage: 'none',
  preparedPlanHash: null,
  serverPrepareSlotState: 'available',
  unsupportedImageMessage: null,
  nowMs: NOW_MS,
}

// (a0) Server status unconfirmed ('unknown') -> Fail-Closed! Frontend NEVER estimates re-approval eligibility locally.
const unconfirmedServer = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: { ...SAMPLE_APPROVAL, revokedAt: '2026-12-17T12:59:00Z' },
  serverPrepareSlotState: 'unknown',
})
assert.equal(unconfirmedServer.phase, 'server_status_unconfirmed')
assert.equal(unconfirmedServer.canRequestPublishAsset, false)
assert.equal(unconfirmedServer.canIssueApproval, false)
assert.equal(unconfirmedServer.canRevokeApproval, false)
assert.equal(unconfirmedServer.canPrepareMeta, false)
assert.equal(unconfirmedServer.canExecuteMetaApprove, false)

// (a) Initial confirmed job -> needs publish asset (cannot approve or prepare yet)
const step1 = resolveInstagramPublishWorkflow(baseInput)
assert.equal(step1.phase, 'needs_publish_asset')
assert.equal(step1.canRequestPublishAsset, true)
assert.equal(step1.canIssueApproval, false)
assert.equal(step1.canPrepareMeta, false)
assert.equal(step1.canExecuteMetaApprove, false)

// (b) 422 Fail-Closed image unsupported
const step422 = resolveInstagramPublishWorkflow({ ...baseInput, unsupportedImageMessage: tooTall.message })
assert.equal(step422.phase, 'unsupported_image_422')
assert.equal(step422.canIssueApproval, false)
assert.equal(step422.canPrepareMeta, false)

// (c) Publish JPEG ready -> ready for explicit owner approval (NOT auto-approved!)
const step2 = resolveInstagramPublishWorkflow({ ...baseInput, publishAsset: SAMPLE_PUBLISH_ASSET })
assert.equal(step2.phase, 'ready_for_approval')
assert.equal(step2.canIssueApproval, true)
assert.equal(step2.canPrepareMeta, false)
assert.equal(step2.canExecuteMetaApprove, false)

// (d) Approval issued -> ready for Meta /prepare (and revocable before sending)
const step3 = resolveInstagramPublishWorkflow({ ...baseInput, publishAsset: SAMPLE_PUBLISH_ASSET, approval: SAMPLE_APPROVAL })
assert.equal(step3.phase, 'approved_ready_for_prepare')
assert.equal(step3.canPrepareMeta, true)
assert.equal(step3.canRevokeApproval, true)
assert.equal(step3.canExecuteMetaApprove, false)

// (e) Meta prepared -> ready for explicit If-Match /approve (server slot is consumed, revocable before sending)
const step4 = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: SAMPLE_APPROVAL,
  metaStage: 'prepared',
  preparedPlanHash: PLAN_HASH,
  serverPrepareSlotState: 'consumed',
})
assert.equal(step4.phase, 'meta_prepared_ready_for_send')
assert.equal(step4.canExecuteMetaApprove, true)
assert.equal(step4.canRevokeApproval, true)

// (f) Pre-prepare revocation allows same-revision re-approval ONLY when server confirms slot is 'available'
const revokedPrePrepare = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: { ...SAMPLE_APPROVAL, revokedAt: '2026-12-17T12:59:00Z' },
  serverPrepareSlotState: 'available',
})
assert.equal(revokedPrePrepare.phase, 'reapproval_required')
assert.equal(revokedPrePrepare.canIssueApproval, true, 'Server-confirmed available slot allows same-revision re-approval')

const revokedPostPrepare = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: { ...SAMPLE_APPROVAL, revokedAt: '2026-12-17T12:59:00Z' },
  serverPrepareSlotState: 'consumed',
})
assert.equal(revokedPostPrepare.phase, 'reapproval_required')
assert.equal(revokedPostPrepare.canIssueApproval, false, 'Server-confirmed consumed slot requires new revision')
assert.equal(revokedPostPrepare.requiresNewRevisionForReprepare, true)

// (g) published_id_unknown, sending, unknown, published, not_sent, rejected, and uncertain outcome lock ALL controls!
const pubIdUnknown = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: SAMPLE_APPROVAL,
  metaStage: 'published_id_unknown',
  preparedPlanHash: PLAN_HASH,
  serverPrepareSlotState: 'consumed',
})
assert.equal(pubIdUnknown.phase, 'meta_published_id_unknown')
assert.equal(pubIdUnknown.duplicatePublishBlocked, true)
assert.equal(pubIdUnknown.canRequestPublishAsset, false)
assert.equal(pubIdUnknown.canIssueApproval, false)
assert.equal(pubIdUnknown.canRevokeApproval, false)
assert.equal(pubIdUnknown.canPrepareMeta, false)
assert.equal(pubIdUnknown.canExecuteMetaApprove, false)

for (const lockedStage of ['sending', 'unknown', 'published_id_unknown', 'published', 'not_sent', 'rejected']) {
  const locked = resolveInstagramPublishWorkflow({
    ...baseInput,
    publishAsset: SAMPLE_PUBLISH_ASSET,
    approval: SAMPLE_APPROVAL,
    metaStage: lockedStage,
    preparedPlanHash: PLAN_HASH,
    serverPrepareSlotState: 'consumed',
  })
  assert.equal(locked.duplicatePublishBlocked, true, `${lockedStage} must block duplicate publish`)
  assert.equal(locked.canRequestPublishAsset, false)
  assert.equal(locked.canIssueApproval, false)
  assert.equal(locked.canRevokeApproval, false)
  assert.equal(locked.canPrepareMeta, false)
  assert.equal(locked.canExecuteMetaApprove, false)
}

const uncertainHttp = resolveInstagramPublishWorkflow({
  ...baseInput,
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: SAMPLE_APPROVAL,
  metaStage: 'prepared',
  preparedPlanHash: PLAN_HASH,
  serverPrepareSlotState: 'consumed',
  hasUncertainPublishOutcome: true,
})
assert.equal(uncertainHttp.phase, 'locked_duplicate_or_unknown')
assert.equal(uncertainHttp.duplicatePublishBlocked, true)
assert.equal(uncertainHttp.canRevokeApproval, false, 'Uncertain /approve outcome must block revocation')
assert.equal(uncertainHttp.canExecuteMetaApprove, false, 'Uncertain /approve outcome must block retry')

// (h) First-frame context isolation: mismatched boundContextKey hides prior account's asset & approval AND fails closed!
const switchedFrame = resolveInstagramPublishWorkflow({
  ...baseInput,
  contextKey: 'owner-b:store-2:job-2',
  boundContextKey: 'owner-a:store-1:job-1',
  publishAsset: SAMPLE_PUBLISH_ASSET,
  approval: SAMPLE_APPROVAL,
  metaStage: 'prepared',
  preparedPlanHash: PLAN_HASH,
  serverPrepareSlotState: 'available',
})
assert.equal(switchedFrame.phase, 'server_status_unconfirmed')
assert.equal(switchedFrame.visiblePublishAsset, null)
assert.equal(switchedFrame.visibleApproval, null)
assert.equal(switchedFrame.canIssueApproval, false)
assert.equal(switchedFrame.canExecuteMetaApprove, false)

// 5a. Web Blob Object URL preview lifecycle: single-revoke cleanup on replacement & clear + >8MB reject
const active = new Set()
let urlCounter = 0
const webLifecycle = createInstagramPreviewLifecycle({
  platform: 'web',
  urlApi: {
    createObjectURL() {
      const u = `blob:instagram-preview-${++urlCounter}`
      active.add(u)
      return u
    },
    revokeObjectURL(u) {
      assert.ok(active.delete(u), `Double-revoked URL: ${u}`)
    },
  },
})
const u1 = webLifecycle.replaceWithBlob(new Blob([new Uint8Array(64)], { type: 'image/jpeg' }), 'ctx-1')
assert.equal(u1, 'blob:instagram-preview-1')
assert.equal(webLifecycle.mode, 'web-blob')
assert.equal(active.size, 1)
const u2 = webLifecycle.replaceWithBlob(new Blob([new Uint8Array(64)], { type: 'image/jpeg' }), 'ctx-2')
assert.equal(u2, 'blob:instagram-preview-2')
assert.equal(active.size, 1)
const oversizedWeb = webLifecycle.replaceWithBlob(new Blob([new Uint8Array(INSTAGRAM_PUBLISH_JPEG_MAX_BYTES + 1)], { type: 'image/jpeg' }), 'ctx-3')
assert.equal(oversizedWeb, null)
assert.equal(active.size, 0, 'Oversized blob must clear prior URL without leak')
webLifecycle.clear() // idempotent

// 5b. Native (Android/iOS) preview lifecycle: ephemeral in-memory data URI, ZERO createObjectURL, temp file cleanup, >8MB/non-JPEG reject
let nativeObjectUrlCalls = 0
const cleanedTempFiles = []
const nativeLifecycle = createInstagramPreviewLifecycle({
  platform: 'native',
  urlApi: {
    createObjectURL() {
      nativeObjectUrlCalls += 1
      return 'blob:must-not-be-called'
    },
    revokeObjectURL() {
      nativeObjectUrlCalls += 1
    },
  },
  tempFileCleaner(fileUri) {
    cleanedTempFiles.push(fileUri)
  },
})
const validJpegBytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0xff, 0xd9])
const nativeUri = nativeLifecycle.replaceWithBytes(validJpegBytes, 'image/jpeg', 'native-ctx-1')
assert.ok(nativeUri?.startsWith('data:image/jpeg;base64,'))
assert.equal(nativeLifecycle.mode, 'native-memory')
assert.equal(nativeObjectUrlCalls, 0, 'Native preview lifecycle must not depend on Web createObjectURL')
// Rejects non-JPEG bytes (e.g., PNG header) and clears prior memory URI
const badNative = nativeLifecycle.replaceWithBytes(new Uint8Array([0x89, 0x50, 0x4e, 0x47]), 'image/jpeg', 'native-ctx-2')
assert.equal(badNative, null)
assert.equal(nativeLifecycle.uri, null)
assert.equal(nativeLifecycle.mode, 'none')
// Tracks and cleans any registered native temp file once on clear()
nativeLifecycle.replaceWithBytes(validJpegBytes, 'image/jpeg', 'native-ctx-3')
nativeLifecycle.registerNativeTempFile('file:///cache/private-preview-1.jpg')
nativeLifecycle.clear()
assert.equal(nativeLifecycle.uri, null)
assert.deepEqual(cleanedTempFiles, ['file:///cache/private-preview-1.jpg'])
nativeLifecycle.clear() // idempotent, no duplicate delete
assert.deepEqual(cleanedTempFiles, ['file:///cache/private-preview-1.jpg'])

// 6. Presentational InstagramPublishApprovalPreviewCard SSR & modal confirmation check
{
  const el = (tag) => (props) => React.createElement(tag, null, props?.children)
  const capturedButtons = []
  let issuedCount = 0
  const stubs = {
    react: React,
    'react/jsx-runtime': require('react/jsx-runtime'),
    'react-native': {
      Image: (p) => React.createElement('img', { src: p.source?.uri ?? '', alt: p.accessibilityLabel ?? '' }),
      StyleSheet: { create: s => s },
      Text: el('span'),
      View: el('div'),
    },
    '../AppButton': {
      AppButton: (p) => {
        capturedButtons.push({ label: p.label, disabled: Boolean(p.disabled), onPress: p.onPress })
        return React.createElement('button', { disabled: Boolean(p.disabled) }, p.label)
      },
    },
    '../AppCard': { AppCard: el('section') },
    '../ConfirmModal': { ConfirmModal: (p) => (p.visible ? React.createElement('div', null, p.title) : null) },
    '../StatusBadge': { StatusBadge: (p) => React.createElement('span', null, p.label) },
    '../StatusView': { StatusView: (p) => React.createElement('div', null, p.title, ' ', p.description) },
    '../../styles/theme': {
      colors: { brown: '#000', brownSoft: '#666', green: '#090', surface: '#eee', line: '#ddd' },
      radius: { md: 8, sm: 4 },
      spacing: { xs: 4, sm: 8, md: 12 },
    },
  }
  const filename = path.join(rootDir, 'src/components/owner/InstagramPublishApprovalPreviewCard.tsx')
  const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exportsObj = {}
  runInThisContext(`(function(require, exports) {${compiled}\n})`, { filename })((spec) => {
    if (Object.hasOwn(stubs, spec)) return stubs[spec]
    throw new Error(`Unexpected require in InstagramPublishApprovalPreviewCard: ${spec}`)
  }, exportsObj)

  const html = renderToStaticMarkup(React.createElement(exportsObj.InstagramPublishApprovalPreviewCard, {
    workflow: step2,
    previewImageUri: 'blob:preview-1',
    confirmedCaption: '확정된 긴 SNS 게시글입니다.',
    confirmedHashtags: ['#트럭세권'],
    busyAction: 'none',
    onRequestPublishAsset() {},
    onConfirmIssueApproval() { issuedCount += 1 },
    onConfirmRevokeApproval() {},
  }))
  assert.ok(html.includes('확정된 긴 SNS 게시글입니다.'))
  assert.ok(html.includes('1080×1350'))
  assert.ok(html.includes('blob:preview-1'))
  assert.ok(html.includes('plan.caption'))
  assert.equal(issuedCount, 0, 'Rendering card must NEVER auto-issue approval')
  assert.equal(capturedButtons.find(b => b.label === '게시 승인 기록 발급')?.disabled, false)

  const pubIdUnknownHtml = renderToStaticMarkup(React.createElement(exportsObj.InstagramPublishApprovalPreviewCard, {
    workflow: pubIdUnknown,
    previewImageUri: 'blob:preview-1',
    confirmedCaption: '확정된 긴 SNS 게시글입니다.',
    confirmedHashtags: ['#트럭세권'],
    busyAction: 'none',
    onRequestPublishAsset() {},
    onConfirmIssueApproval() {},
    onConfirmRevokeApproval() {},
  }))
  assert.ok(pubIdUnknownHtml.includes('외부 게시물 ID 미확정'))
  assert.equal(pubIdUnknownHtml.includes('게시 승인 철회'), false, 'published_id_unknown must hide revoke button')
}

// 7. Boundary guard: new prep modules contain ZERO unconfirmed Backend HTTP routes or fetch() calls!
for (const rel of [
  'src/features/ownerApi/instagramPublishState.ts',
  'src/components/owner/InstagramPublishApprovalPreviewCard.tsx',
]) {
  const src = fs.readFileSync(path.join(rootDir, rel), 'utf8')
  assert.equal(src.includes('/publish-asset'), false, `${rel} must not hardcode unconfirmed /publish-asset path`)
  assert.equal(src.includes('/instagram/approval'), false, `${rel} must not hardcode unconfirmed /instagram/approval path`)
  assert.equal(src.includes('fetch('), false, `${rel} must remain pure and network-free until Backend contract is finalized`)
}

console.log('instagram publish prep validation: 4:5~1.91:1/8MB Fail-Closed, server-authoritative prepare slot, published_id_unknown & uncertain lock, publishContentSha256 drift, Web/Native preview lifecycle & contract boundary passed')
