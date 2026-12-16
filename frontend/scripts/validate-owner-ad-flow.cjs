const assert = require('node:assert/strict')
const { ApiClientError } = require('../src/api/client.ts')
const { createOwnerAdFlow, loadPublicStoreAdSelection, ownerAdFailure, ownerAdStateLabel, validatedAdSelection } = require('../src/features/ownerApi/adFlow.ts')
const { getOwnerAdResult, ownerResultImageSource, parseOwnerAdResult } = require('../src/api/ownerAdResults.ts')

const storeId = '10000000-0000-4000-8000-000000000001'
const menuId = '20000000-0000-4000-8000-000000000001'
const sessionId = '30000000-0000-4000-8000-000000000001'
const jobId = '40000000-0000-4000-8000-000000000001'
const key = 'frontend:ad:submission:0001'
const input = validatedAdSelection(storeId, ` ${menuId} `, menuId, sessionId, '', '')
const snapshot = {
  schema_version: 1,
  store: { id: storeId, name: 'Mock 매장', category_code: 'snack', category_name: '분식' },
  menus: [{ id: menuId, name: '붕어빵', price: 0, currency: 'KRW', is_sold_out: false }],
  session: { id: sessionId, start_at: '2026-12-10T09:00:00+09:00', end_at: '2026-12-10T18:00:00+09:00', region_code: null, place_name: null, latitude: null, longitude: null },
  featured_menu_id: menuId, mood: null, promotion: null,
}
const job = { id: jobId, store_id: storeId, state: 'accepted', version: 0, input_snapshot: snapshot, created_at: '2026-12-10T00:00:00Z', updated_at: '2026-12-10T00:00:00Z' }

async function main() {
  assert.deepEqual(input.menuIds, [menuId])
  for (const bad of ['', 'not-a-uuid']) assert.throws(() => validatedAdSelection(storeId, bad, menuId, sessionId, '', ''))
  assert.throws(() => validatedAdSelection(storeId, menuId, sessionId, sessionId, '', ''))

  const calls = []
  const requester = async (path, options) => {
    calls.push({ path, options })
    assert.equal(options.accessToken, 'test-token')
    if (options.method === 'POST') {
      assert.equal(options.headers['Idempotency-Key'], key)
      assert.deepEqual(JSON.parse(options.body).menu_ids, [menuId])
      return { status: 202, data: { item: job, replayed: false } }
    }
    if (path.includes('/events?')) {
      if (path.includes('after_version=1')) return { status: 200, data: { items: [{ version: 2, previous_state: 'processing', state: 'needs_reconciliation', happened_at: '2026-12-10T00:02:00Z' }], next_after_version: null } }
      return { status: 200, data: { items: [{ version: 1, previous_state: 'accepted', state: 'processing', happened_at: '2026-12-10T00:01:00Z' }], next_after_version: 1 } }
    }
    return { status: 200, data: { item: { ...job, state: 'processing', version: 1 } } }
  }
  const flow = createOwnerAdFlow(storeId, input, key, requester)
  const first = flow.submit('test-token')
  assert.strictEqual(flow.submit('test-token'), first)
  const admission = await first
  assert.equal(admission.status, 202)
  assert.equal(flow.job.state, 'accepted')
  const updated = await flow.refresh('test-token')
  assert.equal(updated.job.state, 'processing')
  assert.equal(updated.events[0].state, 'processing')
  assert.equal(updated.nextAfterVersion, 1)
  const nextPage = await flow.refresh('test-token')
  assert.deepEqual(nextPage.events.map(event => event.version), [1, 2])
  assert.equal(nextPage.nextAfterVersion, null)
  assert.match(calls.at(-1).path, /after_version=1/)
  assert.deepEqual(calls.map(call => call.options.method), ['POST', 'GET', 'GET', 'GET', 'GET'])

  let release
  const delayed = createOwnerAdFlow(storeId, input, key, async () => {
    await new Promise(resolve => { release = resolve })
    return { status: 202, data: { item: job, replayed: false } }
  })
  const stale = delayed.submit('test-token')
  await new Promise(resolve => setImmediate(resolve))
  delayed.cancel()
  release()
  assert.equal(await stale, null)
  assert.equal(delayed.job, null)

  let retryCount = 0
  const retryPaths = []
  const retry = createOwnerAdFlow(storeId, input, key, async (path, options) => {
    retryPaths.push([path, options.headers['Idempotency-Key'], options.body])
    if (retryCount++ === 0) throw new ApiClientError('request timed out', 'timeout')
    return { status: 200, data: { item: job, replayed: true } }
  })
  await assert.rejects(() => retry.submit('test-token'), error => error.kind === 'timeout')
  assert.equal((await retry.submit('test-token')).replayed, true)
  assert.deepEqual(retryPaths[0], retryPaths[1])

  let releaseRefresh
  const slowRefresh = createOwnerAdFlow(storeId, input, key, async (path, options) => {
    if (options.method === 'POST') return { status: 202, data: { item: job, replayed: false } }
    if (path.includes('/events?')) return { status: 200, data: { items: [], next_after_version: null } }
    await new Promise(resolve => { releaseRefresh = resolve })
    return { status: 200, data: { item: { ...job, state: 'processing', version: 1 } } }
  })
  await slowRefresh.submit('test-token')
  const staleRefresh = slowRefresh.refresh('test-token')
  await new Promise(resolve => setImmediate(resolve))
  slowRefresh.cancel()
  releaseRefresh()
  assert.equal(await staleRefresh, null)
  assert.equal(slowRefresh.job.state, 'accepted')

  const failed = createOwnerAdFlow(storeId, input, key, async () => { throw new ApiClientError('secret server text', 'http', 503) })
  await assert.rejects(() => failed.submit('test-token'), error => error.status === 503)
  assert.equal(ownerAdFailure(new ApiClientError('secret server text', 'http', 503)).includes('secret'), false)
  assert.match(ownerAdFailure(new ApiClientError('secret', 'http', 401)), /세션/)
  assert.match(ownerAdFailure(new ApiClientError('secret', 'http', 404)), /권한/)
  assert.match(ownerAdFailure(new ApiClientError('secret', 'http', 403)), /권한/)
  assert.match(ownerAdFailure(new ApiClientError('secret', 'timeout')), /응답을 확인하지 못/)
  assert.equal(ownerAdStateLabel.needs_reconciliation, '결과 확인 중')

  const resultPath = `/owner/stores/${storeId}/ad-jobs/${jobId}/result`
  const pendingResult = { item: { store_id: storeId, job_id: jobId, state: null, stage: null, admission_state: 'accepted', admission_version: 0, current_revision: null, confirmed_revision: null, channels: [], confirmed_result: null } }
  const resultCalls = []
  const waiting = await getOwnerAdResult(storeId, jobId, 'test-token', async (path, options) => {
    resultCalls.push([path, options.method, options.accessToken])
    return { status: 200, data: pendingResult }
  })
  assert.equal(waiting.confirmedResult, null)
  assert.deepEqual(resultCalls, [[resultPath, 'GET', 'test-token']])
  const confirmed = structuredClone(pendingResult)
  confirmed.item.state = 'stored'
  confirmed.item.stage = 'post'
  confirmed.item.current_revision = 1
  confirmed.item.confirmed_revision = 1
  confirmed.item.confirmed_result = { revision: 1, instagram_caption: '확정 문구', landing_intro: '확정 소개', hashtags: ['#붕어빵'], assets: { app_thumbnail: { uri: `${resultPath}/assets/app_thumbnail`, content_type: 'image/jpeg' } } }
  assert.equal(parseOwnerAdResult(confirmed, storeId, jobId).confirmedResult.caption, '확정 문구')
  assert.throws(() => parseOwnerAdResult({ item: { ...confirmed.item, mode: 'archive' } }, storeId, jobId), /응답 형식/)
  assert.throws(() => parseOwnerAdResult({ item: { ...confirmed.item, confirmed_result: { ...confirmed.item.confirmed_result, assets: { app_thumbnail: { uri: 'https://untrusted.example/img.jpg', content_type: 'image/jpeg' } } } } }, storeId, jobId), /응답 형식/)
  const previousBase = process.env.EXPO_PUBLIC_API_BASE_URL
  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = 'https://gateway.example.test:443'
    const image = ownerResultImageSource(parseOwnerAdResult(confirmed, storeId, jobId).confirmedResult.assets.app_thumbnail, 'test-token')
    assert.equal(image.uri, `https://gateway.example.test${resultPath}/assets/app_thumbnail`)
    assert.equal(image.headers.Authorization, 'Bearer test-token')
  } finally {
    if (previousBase === undefined) delete process.env.EXPO_PUBLIC_API_BASE_URL
    else process.env.EXPO_PUBLIC_API_BASE_URL = previousBase
  }
  // Public store ad selection helper (existing GET /stores/{id} + GET /stores/{id}/menus contract)
  const soldOutMenuId = '20000000-0000-4000-8000-000000000002'
  const nextSessionId = '30000000-0000-4000-8000-000000000002'
  const publicSelection = await loadPublicStoreAdSelection(storeId, undefined, async (path) => {
    if (path === `/stores/${storeId}`) {
      return {
        item: {
          id: storeId,
          name: '한빛 빈대떡',
          category: { code: 'korean', name: '한식' },
          thumbnail_url: null,
          is_open: true,
          display_location: { source: 'current_session', region: { code: 'seoul', name: '서울' }, place_name: '한빛공원 입구', latitude: 37.5, longitude: 127.0 },
          distance_m: null,
          description: null,
          current_session: { id: sessionId, store_id: storeId, start_at: '2026-12-16T11:00:00Z', end_at: '2026-12-16T14:59:00Z', region: null, place_name: '한빛공원 입구', latitude: 37.5, longitude: 127.0 },
          next_session: { id: nextSessionId, store_id: storeId, start_at: '2026-12-17T11:00:00Z', end_at: '2026-12-17T14:59:00Z', region: null, place_name: '한빛공원 입구', latitude: 37.5, longitude: 127.0 },
        },
      }
    }
    if (path === `/stores/${storeId}/menus?limit=100`) {
      return {
        items: [
          { id: menuId, store_id: storeId, name: '빈대떡', price: 5000, currency: 'KRW', is_sold_out: false },
          { id: soldOutMenuId, store_id: storeId, name: '품절 메뉴', price: 4000, currency: 'KRW', is_sold_out: true },
        ],
        next_cursor: null,
      }
    }
    throw new Error(`unexpected path: ${path}`)
  })
  assert.equal(publicSelection.status, 'ready')
  assert.equal(publicSelection.menus.length, 2)
  assert.equal(publicSelection.menus[0].isSoldOut, false)
  assert.equal(publicSelection.menus[1].isSoldOut, true)
  assert.deepEqual(publicSelection.sessions.map(s => [s.id, s.kind]), [[sessionId, 'current'], [nextSessionId, 'next']])
  const selectedInput = validatedAdSelection(storeId, publicSelection.menus[0].id, publicSelection.menus[0].id, publicSelection.sessions[0].id, '따뜻한 겨울 감성의 고급 길거리 음식', '')
  assert.equal(selectedInput.mood, '따뜻한 겨울 감성의 고급 길거리 음식')

  // Private/unlisted store (404) must NOT fabricate mock items
  const privateSelection = await loadPublicStoreAdSelection(storeId, undefined, async () => {
    throw new ApiClientError('not found', 'http', 404, 'STORE_NOT_FOUND')
  })
  assert.deepEqual(privateSelection, { status: 'private-store' })

  // Network/503 returns retryable error without fallback
  const failedSelection = await loadPublicStoreAdSelection(storeId, undefined, async () => {
    throw new ApiClientError('unavailable', 'http', 503, 'SERVICE_UNAVAILABLE')
  })
  assert.equal(failedSelection.status, 'error')
  assert.match(failedSelection.message, /지연/)

  console.log('owner ad flow mock E2E: passed')
}

main().catch(error => { console.error(error); process.exitCode = 1 })
