import assert from 'node:assert/strict'

import { ApiClientError } from '../src/api/client.ts'
import {
  approveOwnerInstagramPublish,
  classifyOwnerInstagramError,
  formatInstagramIfMatchHeader,
  getOwnerInstagramStatus,
  isValidInstagramPlanHash,
  parseOwnerInstagramPreview,
  prepareOwnerInstagramPublish,
  registerOwnerInstagramPublishAsset,
  toOwnerPublishContractState,
} from '../src/api/ownerInstagram.ts'
import { resolveAdLifecycleView } from '../src/features/ownerApi/adLifecycle.ts'

const STORE_ID = '11111111-1111-1111-1111-111111111111'
const JOB_ID = '22222222-2222-2222-2222-222222222222'
const TOKEN = 'valid-test-token'
const PLAN_HASH = 'a'.repeat(64)
const JPEG_SHA = 'b'.repeat(64)

// 1. plan_hash & If-Match formatting
assert.equal(isValidInstagramPlanHash(PLAN_HASH), true)
assert.equal(isValidInstagramPlanHash(PLAN_HASH.toUpperCase()), false)
assert.equal(isValidInstagramPlanHash('short'), false)
assert.equal(formatInstagramIfMatchHeader(PLAN_HASH), `"${PLAN_HASH}"`)
assert.throws(() => formatInstagramIfMatchHeader('invalid'))

// 2. Preview parsing (fail-closed for unknown state)
const preparedPreview = parseOwnerInstagramPreview({
  state: 'prepared',
  caption: '따뜻한 쿼카 닭강정을 만나보세요!',
  plan_hash: PLAN_HASH,
  revision: 2,
  image_sha256: JPEG_SHA,
  media_id: null,
})
assert.equal(preparedPreview.state, 'prepared')
assert.equal(preparedPreview.planHash, PLAN_HASH)
assert.equal(toOwnerPublishContractState(preparedPreview), 'prepared')

const unrecognized = parseOwnerInstagramPreview({
  state: 'mystery_backend_state',
  caption: '캡션',
  plan_hash: PLAN_HASH,
  revision: 2,
  image_sha256: JPEG_SHA,
  media_id: null,
})
assert.equal(unrecognized.state, 'unknown')
assert.equal(toOwnerPublishContractState(unrecognized), 'unknown')

// 3. Empty-body POST contracts & If-Match header
const calls = []
const mockRequester = async (path, options) => {
  calls.push({ path, method: options.method, headers: options.headers ?? {}, body: options.body })
  if (path.endsWith('/publish-asset')) {
    return { status: 201, data: { item: { id: 'asset-1' } } }
  }
  if (path.endsWith('/prepare')) {
    return {
      status: 200,
      data: { state: 'prepared', caption: '캡션', plan_hash: PLAN_HASH, revision: 1, image_sha256: JPEG_SHA, media_id: null },
    }
  }
  if (path.endsWith('/approve')) {
    return {
      status: 200,
      data: { state: 'published', caption: '캡션', plan_hash: PLAN_HASH, revision: 1, image_sha256: JPEG_SHA, media_id: 'ig-123' },
    }
  }
  return {
    status: 200,
    data: { state: 'prepared', caption: '캡션', plan_hash: PLAN_HASH, revision: 1, image_sha256: JPEG_SHA, media_id: null },
  }
}

const assetRes = await registerOwnerInstagramPublishAsset(STORE_ID, JOB_ID, TOKEN, mockRequester)
assert.equal(assetRes.status, 201)
assert.equal(assetRes.replayed, false)
const prepRes = await prepareOwnerInstagramPublish(STORE_ID, JOB_ID, TOKEN, mockRequester)
assert.equal(prepRes.state, 'prepared')
const statusRes = await getOwnerInstagramStatus(STORE_ID, JOB_ID, TOKEN, mockRequester)
assert.equal(statusRes.state, 'prepared')
const approveRes = await approveOwnerInstagramPublish(STORE_ID, JOB_ID, PLAN_HASH, TOKEN, mockRequester)
assert.equal(approveRes.state, 'published')
assert.equal(approveRes.mediaId, 'ig-123')

assert.equal(calls[0].body, undefined)
assert.equal(calls[1].body, undefined)
assert.equal(calls[3].headers['If-Match'], `"${PLAN_HASH}"`)

// 4. Error classification & fail-closed retry blocking
const pendingErr = classifyOwnerInstagramError(
  new ApiClientError('pending', 'http', 409, 'PUBLICATION_CONFIRMATION_PENDING'),
  'approve',
)
assert.equal(pendingErr.kind, 'confirmation-pending')
assert.equal(pendingErr.blocksRetry, true)
assert.equal(toOwnerPublishContractState(preparedPreview, pendingErr), 'unknown')

const timeoutOnApprove = classifyOwnerInstagramError(new ApiClientError('timeout', 'timeout'), 'approve')
assert.equal(timeoutOnApprove.kind, 'confirmation-pending')
assert.equal(timeoutOnApprove.blocksRetry, true)

const unavailableErr = classifyOwnerInstagramError(new ApiClientError('unavail', 'http', 503, 'PUBLICATION_UNAVAILABLE'), 'prepare')
assert.equal(unavailableErr.kind, 'unavailable')
assert.equal(unavailableErr.blocksRetry, false)

const notFoundErr = classifyOwnerInstagramError(new ApiClientError('missing', 'http', 404), 'status')
assert.equal(notFoundErr.kind, 'not-found')
assert.equal(notFoundErr.blocksRetry, false)

// 5. Lifecycle safety invariants (default false, opt-in true, unknown/published blocked)
const baseResult = {
  state: 'stored',
  stage: 'post',
  admissionState: 'accepted',
  admissionVersion: 1,
  currentRevision: 1,
  confirmedRevision: 1,
  workflowState: 'stored',
  cancelRequested: false,
  reasonCode: null,
  channels: [],
  allowedActions: ['publish'],
  publishState: 'prepared',
  confirmedResult: null,
}
const defaultView = resolveAdLifecycleView(null, baseResult)
assert.equal(defaultView.publish.publishControl.enabled, false)

const enabledView = resolveAdLifecycleView(null, baseResult, 'prepared', { publishEndpointReady: true })
assert.equal(enabledView.publish.publishControl.enabled, true)

const unknownView = resolveAdLifecycleView(null, baseResult, 'unknown', { publishEndpointReady: true })
assert.equal(unknownView.publish.publishControl.enabled, false)
assert.equal(unknownView.blocksDuplicateExecution, true)

const publishedView = resolveAdLifecycleView(null, baseResult, 'published', { publishEndpointReady: true })
assert.equal(publishedView.publish.publishControl.enabled, false)

console.log('owner-instagram-validation: ALL PASSED')
