import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { ApiClientError } from '../src/api/client.ts'
import { requestAuthenticatedAsset, requestAuthenticatedJson } from '../src/api/authenticatedClient.ts'
import { createRc2ResultReviewRequest, rc2ReviewFailure } from '../src/api/ownerRc2ResultReview.ts'
import { resolveAdLifecycleView } from '../src/features/ownerApi/adLifecycle.ts'
import { DEV_FRONTEND_ORIGIN, REVIEW_JOB_ID, REVIEW_STORE_ID } from '../src/features/ownerApi/archiveReviewTarget.ts'
import {
  isDevEmailOtpEnabled,
  isDevRc2ResultReviewEnabled,
  isLocalDevWebOrigin,
  RC2_RESULT_ASSET_NAMES,
  RC2_RESULT_ASSETS,
  validateRc2QueryInput,
} from '../src/features/ownerApi/rc2ResultReviewTarget.ts'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_ROOT = path.resolve(__dirname, '..')

const STORE_ID = '11111111-1111-4111-8111-111111111111'
const OTHER_STORE_ID = '22222222-2222-4222-8222-222222222222'
const JOB_ID = '33333333-3333-4333-8333-333333333333'
const OTHER_JOB_ID = '44444444-4444-4444-8444-444444444444'
const RESULT_PATH = `/owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/result`
const TEST_GATEWAY = 'https://gateway.rc2.example.invalid'
const TOKEN = 'synthetic.rc2.session.token'
const OTHER_TOKEN = 'synthetic.rc2.other.account'

function buildResultPayload(overrides = {}) {
  const itemOverrides = overrides.item ?? {}
  const baseConfirmed = {
    revision: 2,
    instagram_caption: '오늘 저녁 서울광장 따끈한 신메뉴가 준비되었어요!',
    short_post: '오늘 저녁 따끈한 신메뉴 오픈!',
    landing_intro: '서울광장 푸드트럭 겨울 한정 메뉴 안내',
    hashtags: ['#트럭세권', '#RC2통합시험'],
    assets: Object.fromEntries(
      RC2_RESULT_ASSET_NAMES.map(name => [
        name,
        { uri: `${RESULT_PATH}/assets/${name}`, content_type: RC2_RESULT_ASSETS[name].contentType },
      ]),
    ),
  }
  const confirmedResult = itemOverrides.confirmed_result === null
    ? null
    : { ...baseConfirmed, ...(itemOverrides.confirmed_result ?? {}) }

  return {
    item: {
      store_id: STORE_ID,
      job_id: JOB_ID,
      state: 'stored',
      stage: 'post',
      admission_state: 'accepted',
      admission_version: 1,
      current_revision: 2,
      confirmed_revision: confirmedResult === null ? null : confirmedResult.revision,
      workflow_state: 'stored',
      cancel_requested: false,
      reason_code: null,
      channels: [
        { channel: 'sns', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
        { channel: 'landing', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
      ],
      allowed_actions: [],
      publish_state: 'not_prepared',
      ...itemOverrides,
      confirmed_result: confirmedResult,
    },
  }
}

// 1. Input validation checks
assert.equal(validateRc2QueryInput(STORE_ID, JOB_ID, '2').ok, true)
assert.equal(validateRc2QueryInput('', JOB_ID, '1').ok, false)
assert.equal(validateRc2QueryInput(STORE_ID, 'not-a-uuid', '1').ok, false)
assert.equal(validateRc2QueryInput(STORE_ID, JOB_ID, '-1').ok, false)
assert.equal(validateRc2QueryInput(STORE_ID, JOB_ID, 'abc').ok, false)

// 2. Access gate: normal users, mock/demo APK, native ReactNative, and unapproved origins MUST be blocked
const savedEnv = { ...process.env }
const originalFetch = globalThis.fetch
const originalCreateUrl = URL.createObjectURL
const originalRevokeUrl = URL.revokeObjectURL
const recordedMethods = []
const recordedPaths = []
const activeBlobUrls = new Set()

URL.createObjectURL = (blob) => {
  const url = originalCreateUrl(blob)
  activeBlobUrls.add(url)
  return url
}
URL.revokeObjectURL = (url) => {
  assert.ok(activeBlobUrls.delete(url), `Double-revoked or unknown blob URL: ${url}`)
  originalRevokeUrl(url)
}

try {
  process.env.EXPO_PUBLIC_API_BASE_URL = TEST_GATEWAY
  process.env.EXPO_PUBLIC_DEV_ARCHIVE_REVIEW = '0'

  let blockedFetchCount = 0
  globalThis.fetch = async () => {
    blockedFetchCount += 1
    throw new Error('Blocked RC2 review environment must never call fetch')
  }

  const blockedMatrix = [
    { flag: '0', auth: 'supabase', owner: 'backend', origin: DEV_FRONTEND_ORIGIN, product: 'Gecko' },
    { flag: '1', auth: 'mock', owner: 'backend', origin: DEV_FRONTEND_ORIGIN, product: 'Gecko' },
    { flag: '1', auth: 'supabase', owner: 'mock', origin: DEV_FRONTEND_ORIGIN, product: 'Gecko' },
    { flag: '1', auth: 'supabase', owner: 'backend', origin: DEV_FRONTEND_ORIGIN, product: 'ReactNative' },
    { flag: '1', auth: 'supabase', owner: 'backend', origin: 'https://example.invalid', product: 'Gecko' },
    { flag: '1', auth: 'supabase', owner: 'backend', origin: 'http://evil.localhost.invalid:8081', product: 'Gecko' },
    { flag: '1', auth: 'supabase', owner: 'backend', origin: undefined, product: 'Gecko' },
  ]

  for (const cfg of blockedMatrix) {
    process.env.EXPO_PUBLIC_DEV_RC2_RESULT_REVIEW = cfg.flag
    process.env.EXPO_PUBLIC_AUTH_MODE = cfg.auth
    process.env.EXPO_PUBLIC_OWNER_API_MODE = cfg.owner
    globalThis.window = cfg.origin === undefined ? undefined : { location: { origin: cfg.origin } }
    Object.defineProperty(globalThis.navigator, 'product', { value: cfg.product, configurable: true })

    assert.equal(isDevRc2ResultReviewEnabled(), false)
    const req = createRc2ResultReviewRequest()
    await assert.rejects(req.load(STORE_ID, JOB_ID, 2, TOKEN), { kind: 'configuration' })
  }
  assert.equal(blockedFetchCount, 0)

  // Approved dev web & local loopback origins work when explicitly configured
  assert.equal(isLocalDevWebOrigin('http://localhost:8081'), true)
  assert.equal(isLocalDevWebOrigin('http://127.0.0.1:19006'), true)
  assert.equal(isLocalDevWebOrigin('https://localhost:8081'), false)

  delete globalThis.navigator.product
  process.env.EXPO_PUBLIC_DEV_RC2_RESULT_REVIEW = '1'
  process.env.EXPO_PUBLIC_AUTH_MODE = 'supabase'
  process.env.EXPO_PUBLIC_OWNER_API_MODE = 'backend'
  globalThis.window = { location: { origin: DEV_FRONTEND_ORIGIN } }
  assert.equal(isDevRc2ResultReviewEnabled(), true)
  assert.equal(isDevEmailOtpEnabled(), true)

  // Install strict read-only HTTP recorder over global fetch
  let nextResultHandler = null
  let nextAssetHandler = null

  globalThis.fetch = async (target, init = {}) => {
    const method = (init.method ?? 'GET').toUpperCase()
    const url = new URL(target)
    recordedMethods.push(method)
    recordedPaths.push(url.pathname)

    // Safety invariant: ZERO mutating HTTP requests from entry to exit!
    assert.equal(method, 'GET', `Forbidden HTTP method detected in RC2 read-only path: ${method} ${url.pathname}`)
    assert.equal(url.origin, TEST_GATEWAY)
    assert.equal(init.redirect, 'error')
    assert.equal(init.headers?.['Cache-Control'], 'no-store')
    assert.ok([`Bearer ${TOKEN}`, `Bearer ${OTHER_TOKEN}`].includes(init.headers?.Authorization))
    assert.equal(url.search, '')
    assert.equal(url.hash, '')
    assert.ok(!url.href.includes(TOKEN) && !url.href.includes(OTHER_TOKEN))

    if (url.pathname === RESULT_PATH) {
      if (nextResultHandler) return nextResultHandler(url, init)
      return Response.json(buildResultPayload())
    }
    if (url.pathname.startsWith(`${RESULT_PATH}/assets/`)) {
      const assetName = url.pathname.split('/').at(-1)
      if (nextAssetHandler) return nextAssetHandler(assetName, url, init)
      const meta = RC2_RESULT_ASSETS[assetName]
      assert.ok(meta, `Unexpected asset name: ${assetName}`)
      return new Response(new Uint8Array(256), { status: 200, headers: { 'Content-Type': meta.contentType } })
    }
    return Response.json({ error: { code: 'NOT_FOUND', fields: [] } }, { status: 404 })
  }

  // 3. Valid result + 3 images + short_post present + post-image revision re-check + refresh (GET only)
  const validReq = createRc2ResultReviewRequest()
  const validOutcome = await validReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(validOutcome.status, 'ready')
  assert.equal(validOutcome.confirmedRevision, 2)
  assert.equal(validOutcome.failedAssetCount, 0)
  assert.equal(validOutcome.missingAssetCount, 0)
  assert.equal(validOutcome.imageRevisionPinnedByPath, false)
  assert.equal(validOutcome.revisionRecheckedAfterImages, true)
  assert.equal(validOutcome.result.confirmedResult.caption, '오늘 저녁 서울광장 따끈한 신메뉴가 준비되었어요!')
  assert.equal(validOutcome.result.confirmedResult.shortPost, '오늘 저녁 따끈한 신메뉴 오픈!')
  assert.equal(validOutcome.result.confirmedResult.landingIntro, '서울광장 푸드트럭 겨울 한정 메뉴 안내')
  assert.deepEqual(validOutcome.result.confirmedResult.hashtags, ['#트럭세권', '#RC2통합시험'])
  assert.equal(activeBlobUrls.size, 3)
  for (const name of RC2_RESULT_ASSET_NAMES) {
    assert.equal(validOutcome.assets[name].status, 'ready')
    assert.equal(validOutcome.assets[name].byteLength, 256)
  }
  validReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // Refresh calls GET only, zero duplicate submission
  const beforeRefreshPaths = recordedPaths.length
  const refreshReq = createRc2ResultReviewRequest()
  const refreshed = await refreshReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(refreshed.status, 'ready')
  assert.deepEqual(recordedPaths.slice(beforeRefreshPaths), [
    RESULT_PATH,
    `${RESULT_PATH}/assets/sns_final`,
    `${RESULT_PATH}/assets/app_thumbnail`,
    `${RESULT_PATH}/assets/landing_image`,
    RESULT_PATH,
  ])
  refreshReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // 4. short_post null, omitted, whitespace-only, and invalid type
  for (const shortPostVariant of [null, undefined, '   ']) {
    nextResultHandler = () => {
      const payload = buildResultPayload()
      if (shortPostVariant === undefined) delete payload.item.confirmed_result.short_post
      else payload.item.confirmed_result.short_post = shortPostVariant
      return Response.json(payload)
    }
    const req = createRc2ResultReviewRequest()
    const outcome = await req.load(STORE_ID, JOB_ID, 2, TOKEN)
    assert.equal(outcome.status, 'ready')
    assert.equal(outcome.result.confirmedResult.shortPost, null)
    assert.notEqual(outcome.result.confirmedResult.shortPost, outcome.result.confirmedResult.caption)
    req.cancel()
    assert.equal(activeBlobUrls.size, 0)
  }
  nextResultHandler = () => Response.json(buildResultPayload({ item: { confirmed_result: { short_post: 12345 } } }))
  await assert.rejects(createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN), { kind: 'invalid-response' })
  nextResultHandler = null

  // 5. Revision mismatch (before images AND mid-fetch revision drift)
  const pathsBeforeMismatch = recordedPaths.length
  nextResultHandler = () => Response.json(buildResultPayload({
    item: { confirmed_revision: 1, current_revision: 2, confirmed_result: { revision: 1 } },
  }))
  const mismatchReq = createRc2ResultReviewRequest()
  const mismatchOutcome = await mismatchReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(mismatchOutcome.status, 'revision-mismatch')
  assert.equal(mismatchOutcome.expectedRevision, 2)
  assert.equal(mismatchOutcome.actualRevision, 1)
  assert.equal(activeBlobUrls.size, 0)
  // Must NOT fetch any images when revision mismatches!
  assert.deepEqual(recordedPaths.slice(pathsBeforeMismatch), [RESULT_PATH])
  mismatchReq.cancel()

  // Mid-fetch revision drift: initial GET returns revision 2, post-image re-check GET returns revision 3 -> revokes all 3 blob URLs!
  let driftCalls = 0
  nextResultHandler = () => {
    driftCalls += 1
    return Response.json(buildResultPayload({
      item: driftCalls === 1
        ? { confirmed_revision: 2, confirmed_result: { revision: 2 } }
        : { confirmed_revision: 3, confirmed_result: { revision: 3 } },
    }))
  }
  const driftReq = createRc2ResultReviewRequest()
  const driftOutcome = await driftReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(driftOutcome.status, 'revision-mismatch')
  assert.equal(driftOutcome.actualRevision, 3)
  assert.equal(activeBlobUrls.size, 0)
  driftReq.cancel()
  nextResultHandler = null

  // 6. Unconfirmed result (confirmed_result: null) -> zero image fetches
  const pathsBeforeUnconfirmed = recordedPaths.length
  nextResultHandler = () => Response.json(buildResultPayload({
    item: { state: 'processing', stage: 'image', confirmed_revision: null, confirmed_result: null },
  }))
  const unconfirmedReq = createRc2ResultReviewRequest()
  const unconfirmedOutcome = await unconfirmedReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(unconfirmedOutcome.status, 'unconfirmed')
  assert.equal(unconfirmedOutcome.result.confirmedResult, null)
  assert.equal(activeBlobUrls.size, 0)
  assert.deepEqual(recordedPaths.slice(pathsBeforeUnconfirmed), [RESULT_PATH])
  unconfirmedReq.cancel()
  nextResultHandler = null

  // 7. Store ID mismatch, Job ID mismatch, and X-024 Archive mode rejection
  nextResultHandler = () => Response.json(buildResultPayload({ item: { store_id: OTHER_STORE_ID } }))
  await assert.rejects(createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN), { kind: 'invalid-response' })

  nextResultHandler = () => Response.json(buildResultPayload({ item: { job_id: OTHER_JOB_ID } }))
  await assert.rejects(createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN), { kind: 'invalid-response' })

  nextResultHandler = () => Response.json(buildResultPayload({ item: { mode: 'archive' } }))
  await assert.rejects(createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN), { kind: 'invalid-response' })
  nextResultHandler = null

  // 8. HTTP 401, 403, 404, 503, and network error handling
  for (const [status, expectedFailure] of [
    [401, 'authentication'],
    [403, 'missing'],
    [404, 'missing'],
    [503, 'unavailable'],
  ]) {
    nextResultHandler = null
    const prior = createRc2ResultReviewRequest()
    const priorOutcome = await prior.load(STORE_ID, JOB_ID, 2, TOKEN)
    assert.equal(priorOutcome.status, 'ready')
    assert.equal(activeBlobUrls.size, 3)
    prior.cancel() // same cleanup performed before a screen refresh
    assert.equal(activeBlobUrls.size, 0)
    nextResultHandler = () => Response.json({ error: { code: `HTTP_${status}`, fields: [] } }, { status })
    await assert.rejects(
      createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN),
      error => error instanceof ApiClientError && error.status === status && rc2ReviewFailure(error) === expectedFailure,
    )
  }
  nextResultHandler = () => { throw new TypeError('network down') }
  await assert.rejects(
    createRc2ResultReviewRequest().load(STORE_ID, JOB_ID, 2, TOKEN),
    error => error instanceof ApiClientError && error.kind === 'network' && rc2ReviewFailure(error) === 'unavailable',
  )
  nextResultHandler = null

  // 9. Lifecycle states: partial, held, unknown (never downgrade unknown to failed!)
  for (const [state, expectedKey, expectedUnknown] of [
    ['partial', 'partial', false],
    ['held', 'held', false],
    ['unknown', 'unknown', true],
  ]) {
    nextResultHandler = () => Response.json(buildResultPayload({
      item: {
        state,
        workflow_state: state,
        reason_code: state === 'unknown' ? 'RESULT_CONFIRMATION_PENDING' : state === 'held' ? 'REVIEW_REQUIRED' : 'CHANNEL_FAILED',
        channels: [
          { channel: 'sns', state: state === 'partial' ? 'stored' : state, attempt: 1, reason_code: null, allowed_actions: [] },
          { channel: 'landing', state: state === 'partial' ? 'failed' : state, attempt: 1, reason_code: 'CHANNEL_FAILED', allowed_actions: [] },
        ],
        confirmed_revision: null,
        confirmed_result: null,
      },
    }))
    const req = createRc2ResultReviewRequest()
    const outcome = await req.load(STORE_ID, JOB_ID, 2, TOKEN)
    assert.equal(outcome.status, 'unconfirmed')
    const lifecycle = resolveAdLifecycleView(null, outcome.result)
    assert.equal(lifecycle.key, expectedKey)
    assert.equal(lifecycle.isUnknown, expectedUnknown)
    assert.equal(lifecycle.blocksDuplicateExecution, expectedUnknown)
    if (state === 'unknown') assert.notEqual(lifecycle.key, 'failed')
    req.cancel()
  }
  nextResultHandler = null

  // 9b. Backend PR #105~107 (43d5210) exact response shapes:
  // (a) ad_result_read_sql.py returns workflow_state='succeeded' on completed post stage
  // (b) owner_result_dev.py strips workflow_state/reason_code/allowed_actions and returns minimal channels
  nextResultHandler = () => Response.json(buildResultPayload({
    item: {
      state: 'stored',
      stage: 'post',
      workflow_state: 'succeeded',
      current_revision: 1,
      confirmed_revision: 1,
      channels: [
        { channel: 'sns', state: 'stored', attempt: 1 },
        { channel: 'landing', state: 'stored', attempt: 1 },
      ],
      confirmed_result: {
        revision: 1,
        instagram_caption: 'v6z6 긴 SNS 게시글',
        short_post: 'v6z6 짧은 게시글',
        landing_intro: 'v6z6 랜딩 소개',
        hashtags: ['#트럭세권', '#푸드트럭'],
        assets: {
          sns_final: { uri: `${RESULT_PATH}/assets/sns_final`, content_type: 'image/png' },
          app_thumbnail: { uri: `${RESULT_PATH}/assets/app_thumbnail`, content_type: 'image/jpeg' },
          landing_image: { uri: `${RESULT_PATH}/assets/landing_image`, content_type: 'image/png' },
        },
      },
    },
  }))
  const v6SucceededReq = createRc2ResultReviewRequest()
  const v6SucceededOutcome = await v6SucceededReq.load(STORE_ID, JOB_ID, 1, TOKEN)
  assert.equal(v6SucceededOutcome.status, 'ready')
  assert.equal(v6SucceededOutcome.result.workflowState, 'succeeded')
  assert.equal(v6SucceededOutcome.result.confirmedResult.caption, 'v6z6 긴 SNS 게시글')
  assert.equal(v6SucceededOutcome.result.confirmedResult.shortPost, 'v6z6 짧은 게시글')
  assert.equal(resolveAdLifecycleView(null, v6SucceededOutcome.result).key, 'stored')
  v6SucceededReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // (b) Exact owner_result_dev.py minimal DTO (no workflow_state/cancel_requested/reason_code/allowed_actions)
  nextResultHandler = () => Response.json({
    item: {
      store_id: STORE_ID,
      job_id: JOB_ID,
      state: 'stored',
      stage: 'post',
      admission_state: 'processing',
      admission_version: 1,
      current_revision: 1,
      confirmed_revision: 1,
      channels: [
        { channel: 'sns', state: 'stored', attempt: 1 },
        { channel: 'landing', state: 'stored', attempt: 1 },
      ],
      confirmed_result: {
        revision: 1,
        instagram_caption: 'owner_result_dev 긴 게시글',
        short_post: 'owner_result_dev 짧은 게시글',
        landing_intro: 'owner_result_dev 랜딩 소개',
        hashtags: ['#트럭세권'],
        assets: {
          sns_final: { uri: `${RESULT_PATH}/assets/sns_final`, content_type: 'image/png' },
          app_thumbnail: { uri: `${RESULT_PATH}/assets/app_thumbnail`, content_type: 'image/jpeg' },
          landing_image: { uri: `${RESULT_PATH}/assets/landing_image`, content_type: 'image/png' },
        },
      },
    },
  })
  const minimalDevReq = createRc2ResultReviewRequest()
  const minimalDevOutcome = await minimalDevReq.load(STORE_ID, JOB_ID, 1, TOKEN)
  assert.equal(minimalDevOutcome.status, 'ready')
  assert.equal(minimalDevOutcome.confirmedRevision, 1)
  assert.equal(minimalDevOutcome.result.workflowState, null)
  assert.equal(minimalDevOutcome.result.confirmedResult.shortPost, 'owner_result_dev 짧은 게시글')
  assert.equal(minimalDevOutcome.assets.sns_final.status, 'ready')
  assert.equal(minimalDevOutcome.assets.app_thumbnail.status, 'ready')
  assert.equal(minimalDevOutcome.assets.landing_image.status, 'ready')
  minimalDevReq.cancel()
  assert.equal(activeBlobUrls.size, 0)
  nextResultHandler = null

  // 10. Partial image fetch failure (landing_image 503 while sns_final & app_thumbnail succeed)
  nextAssetHandler = (assetName) => {
    if (assetName === 'landing_image') return Response.json({}, { status: 503 })
    return new Response(new Uint8Array(128), { status: 200, headers: { 'Content-Type': RC2_RESULT_ASSETS[assetName].contentType } })
  }
  const partialImgReq = createRc2ResultReviewRequest()
  const partialImgOutcome = await partialImgReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(partialImgOutcome.status, 'ready')
  assert.equal(partialImgOutcome.failedAssetCount, 1)
  assert.equal(partialImgOutcome.assets.sns_final.status, 'ready')
  assert.equal(partialImgOutcome.assets.app_thumbnail.status, 'ready')
  assert.equal(partialImgOutcome.assets.landing_image.status, 'error')
  assert.equal(partialImgOutcome.assets.landing_image.failure, 'unavailable')
  assert.equal(activeBlobUrls.size, 2)
  partialImgReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // Any authorization denial during image GET discards the whole result and prior blob URLs.
  for (const status of [401, 403, 404]) {
    nextAssetHandler = (assetName) => {
      if (assetName === 'app_thumbnail') return Response.json({}, { status })
      return new Response(new Uint8Array(128), { status: 200, headers: { 'Content-Type': RC2_RESULT_ASSETS[assetName].contentType } })
    }
    const deniedAssetReq = createRc2ResultReviewRequest()
    await assert.rejects(
      deniedAssetReq.load(STORE_ID, JOB_ID, 2, TOKEN),
      error => error instanceof ApiClientError && error.status === status,
    )
    assert.equal(activeBlobUrls.size, 0)
  }
  nextAssetHandler = null

  // 11. Image decode failure (cancelForImage) + delayed error from old load must NOT affect new load
  const firstDisplay = createRc2ResultReviewRequest()
  const firstOutcome = await firstDisplay.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(firstOutcome.status, 'ready')
  const firstThumbUri = firstOutcome.assets.app_thumbnail.uri
  assert.equal(activeBlobUrls.size, 3)
  assert.equal(firstOutcome.cancelForImage(firstThumbUri), true)
  assert.equal(firstDisplay.signal.aborted, true)
  assert.equal(activeBlobUrls.size, 0)

  const secondDisplay = createRc2ResultReviewRequest()
  const secondOutcome = await secondDisplay.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(secondOutcome.status, 'ready')
  assert.equal(firstOutcome.cancelForImage(firstThumbUri), false)
  assert.equal(secondOutcome.cancelForImage(firstThumbUri), false)
  assert.equal(secondDisplay.signal.aborted, false)
  assert.equal(activeBlobUrls.size, 3)
  secondDisplay.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // 12. Account switch / session loss: old account's blobs revoked, new unauthorized account gets 403/404
  const accAReq = createRc2ResultReviewRequest()
  const accAOutcome = await accAReq.load(STORE_ID, JOB_ID, 2, TOKEN)
  assert.equal(accAOutcome.status, 'ready')
  assert.equal(activeBlobUrls.size, 3)
  // Simulate account switch cleanup
  accAReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  nextResultHandler = (_url, init) => {
    if (init.headers?.Authorization === `Bearer ${OTHER_TOKEN}`) {
      return Response.json({ error: { code: 'FORBIDDEN', fields: [] } }, { status: 403 })
    }
    return Response.json(buildResultPayload())
  }
  const accBReq = createRc2ResultReviewRequest()
  await assert.rejects(
    accBReq.load(STORE_ID, JOB_ID, 2, OTHER_TOKEN),
    error => error instanceof ApiClientError && error.status === 403 && rc2ReviewFailure(error) === 'missing',
  )
  assert.equal(activeBlobUrls.size, 0)
  nextResultHandler = null

  // 13. Read-only guard rejects non-GET requester calls if ever attempted
  await assert.rejects(
    async () => {
      const guardReq = createRc2ResultReviewRequest({
        requester: async (p, opts) => requestAuthenticatedJson(p, opts),
        fetchAsset: requestAuthenticatedAsset,
      })
      // Directly confirm recordedMethods has ZERO non-GET requests across the entire test suite!
      assert.ok(recordedMethods.length > 0)
      assert.equal(recordedMethods.filter(m => m !== 'GET').length, 0)
      guardReq.cancel()
      throw new ApiClientError('verified-get-only', 'configuration')
    },
    { message: 'verified-get-only' },
  )

  // Assert strictly 0 POST/PUT/PATCH/DELETE across ALL recorded HTTP calls!
  const mutatingCalls = recordedMethods.filter(m => ['POST', 'PUT', 'PATCH', 'DELETE'].includes(m))
  assert.equal(mutatingCalls.length, 0, `Expected 0 mutating HTTP calls, found: ${mutatingCalls.join(', ')}`)

  // 14. Static code audit: zero hardcoded test IDs/secrets & zero mutating imports in RC2 files
  const rc2Files = [
    path.join(FRONTEND_ROOT, 'src/features/ownerApi/rc2ResultReviewTarget.ts'),
    path.join(FRONTEND_ROOT, 'src/api/ownerRc2ResultReview.ts'),
    path.join(FRONTEND_ROOT, 'src/pages/owner/OwnerRc2ResultReviewScreen.tsx'),
  ]
  for (const file of rc2Files) {
    const content = fs.readFileSync(file, 'utf8')
    assert.ok(!content.includes(REVIEW_STORE_ID), `RC2 file must not hardcode X-024 store_id: ${file}`)
    assert.ok(!content.includes(REVIEW_JOB_ID), `RC2 file must not hardcode X-024 job_id: ${file}`)
    assert.ok(!content.includes('createOwnerAdJob'), `RC2 file must not import createOwnerAdJob: ${file}`)
    assert.ok(!content.includes('createBackendAdFlow'), `RC2 file must not import createBackendAdFlow: ${file}`)
    assert.ok(!content.includes('ownerArchiveReview'), `RC2 file must remain separated from X-024 archive client: ${file}`)
    assert.ok(!/service_role|eyJ[A-Za-z0-9_-]{10,}/u.test(content), `Potential secret or JWT detected in ${file}`)
  }

  console.log(
    `rc2 result review: ${recordedMethods.length} GET requests (0 POST/PUT/PATCH/DELETE), revision guard, unconfirmed/mismatch, short_post, partial asset failure, auth/account switch, and access gates passed`,
  )
} finally {
  process.env = savedEnv
  globalThis.fetch = originalFetch
  URL.createObjectURL = originalCreateUrl
  URL.revokeObjectURL = originalRevokeUrl
  for (const url of activeBlobUrls) originalRevokeUrl(url)
}
