const assert = require('node:assert/strict')

const { ApiClientError } = require('../src/api/client.ts')
const { OWNER_API_TIMEOUT_MS, readAuthenticatedApiBaseUrl, requestAuthenticatedJson } = require('../src/api/authenticatedClient.ts')
const { normalizeBusinessVerificationInput, parseBusinessVerificationResponse, validateBusiness } = require('../src/api/businessVerification.ts')
const {
  OWNER_AD_CREATE_LIMITS,
  createOwnerAdJobSubmissionAttempt,
  getOwnerAdJob,
  listOwnerAdJobEvents,
  listOwnerStores,
  normalizeOwnerAdJobInput,
  parseOwnerAdJobAdmission,
  parseOwnerAdJobPage,
  parseOwnerAdJobResponse,
  submitOwnerAdJob,
} = require('../src/api/ownerAdJobs.ts')

const ids = {
  store: '10000000-0000-4000-8000-000000000001',
  menu: '20000000-0000-4000-8000-000000000001',
  session: '30000000-0000-4000-8000-000000000001',
  job: '40000000-0000-4000-8000-000000000001',
  asset: '50000000-0000-4000-8000-0000000000ab',
}
const input = { menuIds: [ids.menu], featuredMenuId: ids.menu, sessionId: ids.session, mood: null, promotion: '' }
const snapshot = {
  schema_version: 1,
  store: { id: ids.store, name: '트루 푸드트럭', category_code: 'snack', category_name: '분식' },
  menus: [{ id: ids.menu, name: '붕어빵', price: 0, currency: 'KRW', is_sold_out: false }],
  session: { id: ids.session, start_at: '2026-12-10T09:00:00+09:00', end_at: '2026-12-10T18:00:00+09:00', region_code: null, place_name: null, latitude: 0, longitude: 0 },
  featured_menu_id: ids.menu, mood: null, promotion: null,
}
const job = { id: ids.job, store_id: ids.store, state: 'accepted', version: 0, input_snapshot: snapshot, created_at: '2026-12-10T00:00:00Z', updated_at: '2026-12-10T00:00:00Z' }

async function main() {
  assert.deepEqual(normalizeBusinessVerificationInput({ businessNumber: '123-45-67890', openingDate: '2026.12.10', representativeName: ' 김트루 ' }), { business_number: '1234567890', opening_date: '20261210', representative_name: '김트루' })
  assert.deepEqual(parseBusinessVerificationResponse({ item: { matched: false, business_state: null } }), { matched: false, businessState: null })
  assert.deepEqual(parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active' } }), { matched: true, businessState: 'active' })
  const validVerificationRef = 'vref_0123456789abcdef0123456789abcdef'
  assert.deepEqual(
    parseBusinessVerificationResponse({
      item: {
        matched: true,
        business_state: 'active',
        verification_ref: validVerificationRef,
        expires_at: '2026-12-17T09:15:00Z',
      },
    }),
    {
      matched: true,
      businessState: 'active',
      verificationRef: validVerificationRef,
      expiresAt: '2026-12-17T09:15:00Z',
    },
  )
  assert.deepEqual(
    parseBusinessVerificationResponse({
      item: { matched: false, business_state: null, verification_ref: null, expires_at: null },
    }),
    { matched: false, businessState: null, verificationRef: null, expiresAt: null },
  )
  assert.deepEqual(
    parseBusinessVerificationResponse({
      item: { matched: true, business_state: 'active', verification_ref: validVerificationRef },
    }),
    { matched: true, businessState: 'active', verificationRef: validVerificationRef },
  )
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active', verification_ref: 'short-ref' } }), /응답 형식/)
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active', verification_ref: `${validVerificationRef} bad` } }), /응답 형식/)
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active', verification_ref: 12345 } }), /응답 형식/)
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active', expires_at: '2026-12-17T09:15:00' } }), /응답 형식/)
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'active', extra_field: true } }), /응답 형식/)
  assert.throws(() => parseBusinessVerificationResponse({ item: { matched: true, business_state: 'unknown' } }), /응답 형식/)
  let verificationRequest
  const verified = await validateBusiness({ businessNumber: '1234567890', openingDate: '20261210', representativeName: '김트루' }, 'token', async (path, options) => {
    verificationRequest = { path, options }
    return { status: 200, data: { item: { matched: true, business_state: 'active' } } }
  })
  assert.equal(verified.matched, true)
  assert.equal(verificationRequest.path, '/verification/business/validate')
  assert.deepEqual(JSON.parse(verificationRequest.options.body), { business_number: '1234567890', opening_date: '20261210', representative_name: '김트루' })

  assert.equal(OWNER_AD_CREATE_LIMITS.mood, 20)
  assert.equal(OWNER_AD_CREATE_LIMITS.promotion, 100)
  assert.deepEqual(normalizeOwnerAdJobInput(input), { menu_ids: [ids.menu], featured_menu_id: ids.menu, session_id: ids.session, mood: null, promotion: null })
  const maxMood = '가'.repeat(20)
  const maxPromotion = '나'.repeat(100)
  assert.deepEqual(
    normalizeOwnerAdJobInput({ ...input, mood: ` ${maxMood} `, promotion: ` ${maxPromotion} ` }),
    { menu_ids: [ids.menu], featured_menu_id: ids.menu, session_id: ids.session, mood: maxMood, promotion: maxPromotion },
  )
  assert.throws(() => normalizeOwnerAdJobInput({ ...input, mood: '가'.repeat(21) }), TypeError)
  assert.throws(() => normalizeOwnerAdJobInput({ ...input, promotion: '나'.repeat(101) }), TypeError)

  const legacyLongSnapshot = { ...snapshot, mood: '다'.repeat(80), promotion: '라'.repeat(500) }
  const parsedLegacyJob = parseOwnerAdJobResponse({ item: { ...job, input_snapshot: legacyLongSnapshot } })
  assert.equal(parsedLegacyJob.inputSnapshot.mood, '다'.repeat(80))
  assert.equal(parsedLegacyJob.inputSnapshot.promotion, '라'.repeat(500))
  assert.equal(parsedLegacyJob.sourceAssetId, undefined)

  const parsedWithAsset = parseOwnerAdJobResponse({ item: { ...job, source_asset_id: ids.asset } })
  assert.equal(parsedWithAsset.sourceAssetId, ids.asset)
  const parsedWithNullAsset = parseOwnerAdJobAdmission({ item: { ...job, source_asset_id: null }, replayed: false }, 202)
  assert.equal(parsedWithNullAsset.item.sourceAssetId, null)
  const parsedPage = parseOwnerAdJobPage({
    items: [
      { ...job, source_asset_id: ids.asset, input_snapshot: legacyLongSnapshot },
      { ...job, id: '40000000-0000-4000-8000-000000000002', source_asset_id: null },
      { ...job, id: '40000000-0000-4000-8000-000000000003' },
    ],
    next_after: null,
  })
  assert.equal(parsedPage.items[0].sourceAssetId, ids.asset)
  assert.equal(parsedPage.items[0].inputSnapshot.mood, '다'.repeat(80))
  assert.equal(parsedPage.items[1].sourceAssetId, null)
  assert.equal(parsedPage.items[2].sourceAssetId, undefined)
  assert.throws(() => parseOwnerAdJobResponse({ item: { ...job, source_asset_id: ids.asset.toUpperCase() } }), /응답 형식/)
  assert.throws(() => parseOwnerAdJobResponse({ item: { ...job, source_asset_id: 'not-a-uuid' } }), /응답 형식/)
  assert.throws(() => parseOwnerAdJobResponse({ item: { ...job, source_asset_id: 123 } }), /응답 형식/)
  assert.throws(() => parseOwnerAdJobResponse({ item: { ...job, unexpected_key: 'bad' } }), /응답 형식/)
  const stores = await listOwnerStores('token', { limit: 1, after: ids.store }, async (path) => {
    assert.equal(new URL(`https://test${path}`).searchParams.get('after'), ids.store)
    return { status: 200, data: { items: [{ id: ids.store, name: '트루 푸드트럭', category_code: 'snack' }], next_after: null } }
  })
  assert.equal(stores.items[0].id, ids.store)
  assert.equal(stores.nextAfter, null)

  const key = 'frontend:test:key:0001'
  const admitted = await submitOwnerAdJob(ids.store, input, key, 'token', async (_path, options) => {
    assert.equal(options.headers['Idempotency-Key'], key)
    return { status: 202, data: { item: job, replayed: false } }
  })
  assert.equal(admitted.status, 202)
  assert.equal(admitted.item.inputSnapshot.menus[0].price, 0)
  assert.equal(admitted.item.inputSnapshot.menus[0].is_sold_out, false)
  assert.equal(admitted.item.inputSnapshot.session.latitude, 0)
  assert.equal(parseOwnerAdJobAdmission({ item: { ...job, state: 'needs_reconciliation' }, replayed: true }, 200).item.state, 'needs_reconciliation')
  assert.throws(() => parseOwnerAdJobAdmission({ item: job, replayed: true }, 202), /응답 형식/)

  await assert.rejects(() => submitOwnerAdJob(ids.store, input, key, 'token', async () => ({ status: 202, data: { item: { ...job, store_id: ids.menu }, replayed: false } })), /응답 형식/)
  await assert.rejects(() => getOwnerAdJob(ids.store, ids.job, 'token', async () => ({ status: 200, data: { item: { ...job, id: ids.menu } } })), /응답 형식/)
  let calls = 0
  let release
  const attempt = createOwnerAdJobSubmissionAttempt(ids.store, input, key)
  const requester = async () => { calls += 1; await new Promise((resolve) => { release = resolve }); return { status: 202, data: { item: job, replayed: false } } }
  const first = attempt.submit('token', requester)
  const duplicate = attempt.submit('token', requester)
  assert.strictEqual(first, duplicate)
  await new Promise((resolve) => setImmediate(resolve)); assert.equal(calls, 1); release(); await first
  let retryBody
  await attempt.retry('token', async (_path, options) => { retryBody = options.body; return { status: 200, data: { item: job, replayed: true } } })
  assert.deepEqual(JSON.parse(retryBody), normalizeOwnerAdJobInput(input))

  assert.equal((await getOwnerAdJob(ids.store, ids.job, 'token', async () => ({ status: 200, data: { item: { ...job, state: 'processing' } } }))).state, 'processing')
  const events = await listOwnerAdJobEvents(ids.store, ids.job, 'token', { limit: 2, afterVersion: 0 }, async (path) => {
    assert.equal(new URL(`https://test${path}`).searchParams.get('after_version'), '0')
    return { status: 200, data: { items: [{ version: 1, previous_state: 'accepted', state: 'processing', happened_at: '2026-12-10T00:01:00Z' }], next_after_version: null } }
  })
  assert.equal(events.items[0].previousState, 'accepted')

  for (const [status, code] of [[401, 'AUTHENTICATION_REQUIRED'], [404, 'OWNER_STORE_NOT_FOUND'], [422, 'VALIDATION_ERROR'], [503, 'OWNER_ADMISSION_UNAVAILABLE']]) {
    await assert.rejects(() => submitOwnerAdJob(ids.store, input, key, 'token', async () => { throw new ApiClientError('safe', 'http', status, code) }), (error) => error.status === status && error.backendCode === code)
  }

  const previousUrl = process.env.EXPO_PUBLIC_API_BASE_URL
  const previousFetch = global.fetch
  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = 'http://unsafe.example.test'
    assert.equal(readAuthenticatedApiBaseUrl(), null)
    await assert.rejects(() => requestAuthenticatedJson('/owner/stores', { accessToken: 'token' }), (error) => error.kind === 'configuration')
    process.env.EXPO_PUBLIC_API_BASE_URL = 'https://Gateway.EXAMPLE.test:443/'
    assert.equal(readAuthenticatedApiBaseUrl(), 'https://gateway.example.test')
    let captured
    global.fetch = async (_url, options) => { captured = options; return new Response(JSON.stringify({ items: [], next_after: null }), { status: 200, headers: { 'Content-Type': 'application/json' } }) }
    const response = await requestAuthenticatedJson('/owner/stores', { accessToken: 'secret-token' })
    assert.equal(response.status, 200)
    assert.equal(captured.headers.Authorization, 'Bearer secret-token')
    assert.equal(captured.redirect, 'error')
    await assert.rejects(() => requestAuthenticatedJson('/owner/stores', { accessToken: 'token', headers: { authorization: 'other' } }), (error) => error.kind === 'configuration')
    assert.equal(OWNER_API_TIMEOUT_MS, 12_000)

    global.fetch = (_url, options) => new Promise((_resolve, reject) => options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true }))
    await assert.rejects(() => requestAuthenticatedJson('/owner/stores', { accessToken: 'token', timeoutMs: 10 }), (error) => error.kind === 'timeout')
  } finally {
    global.fetch = previousFetch
    if (previousUrl === undefined) delete process.env.EXPO_PUBLIC_API_BASE_URL
    else process.env.EXPO_PUBLIC_API_BASE_URL = previousUrl
  }
  console.log('owner API integration validation: passed')
}

main().catch((error) => { console.error(error); process.exitCode = 1 })
