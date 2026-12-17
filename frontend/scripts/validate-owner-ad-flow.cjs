const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { runInThisContext } = require('node:vm')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

const { ApiClientError } = require('../src/api/client.ts')
const {
  listOwnerAdJobs,
  listOwnerBusinessSessions,
  listOwnerMenus,
  parseOwnerAdJobPage,
  parseOwnerBusinessSessionPage,
  parseOwnerMenuPage,
} = require('../src/api/ownerAdJobs.ts')
const {
  classifyOwnerAdSubmissionFailure,
  createOwnerAdFlow,
  createOwnerExistingAdJobFlow,
  describeMenuUnavailability,
  describeSessionUnavailability,
  formatKstDateTime,
  formatKstSessionRange,
  isAdSessionDurationWithinLimit,
  isAdSessionSelectable,
  loadOwnerAdJobPage,
  loadOwnerBusinessSessionPage,
  loadOwnerMenuPage,
  ownerAdFailure,
  ownerAdStateLabel,
  validatedAdSelection,
} = require('../src/features/ownerApi/adFlow.ts')
const { getOwnerAdResult, ownerResultImageSource, parseOwnerAdResult } = require('../src/api/ownerAdResults.ts')
const { OWNER_RESULT_ASSET_NAMES } = require('../src/api/ownerResultAssets.ts')

const rootDir = path.resolve(__dirname, '..')
const storeId = '10000000-0000-4000-8000-000000000001'
const otherStoreId = '10000000-0000-4000-8000-000000000002'
const menuId = '20000000-0000-4000-8000-000000000001'
const menuId2 = '20000000-0000-4000-8000-000000000002'
const menuId3 = '20000000-0000-4000-8000-000000000003'
const menuId4 = '20000000-0000-4000-8000-000000000004'
const sessionId = '30000000-0000-4000-8000-000000000001'
const sessionId2 = '30000000-0000-4000-8000-000000000002'
const sessionId3 = '30000000-0000-4000-8000-000000000003'
const jobId = '40000000-0000-4000-8000-000000000001'
const jobId2 = '40000000-0000-4000-8000-000000000002'
const key = 'frontend:ad:submission:0001'
const input = validatedAdSelection(storeId, ` ${menuId} `, menuId, sessionId, '', '')
const snapshot = {
  schema_version: 1,
  store: { id: storeId, name: '비공개 한빛 트럭', category_code: 'snack', category_name: '분식' },
  menus: [{ id: menuId, name: '붕어빵', price: 0, currency: 'KRW', is_sold_out: false }],
  session: { id: sessionId, start_at: '2026-12-10T09:00:00+09:00', end_at: '2026-12-10T18:00:00+09:00', region_code: null, place_name: '한빛광장', latitude: null, longitude: null },
  featured_menu_id: menuId, mood: null, promotion: null,
}
const job = { id: jobId, store_id: storeId, state: 'accepted', version: 0, input_snapshot: snapshot, created_at: '2026-12-10T00:00:00Z', updated_at: '2026-12-10T00:00:00Z' }
const job2 = { id: jobId2, store_id: storeId, state: 'processing', version: 2, input_snapshot: snapshot, created_at: '2026-12-09T15:00:00Z', updated_at: '2026-12-09T15:30:00Z' }

async function flushMicrotasks(turns = 8) {
  for (let i = 0; i < turns; i += 1) {
    await new Promise(resolve => setImmediate(resolve))
  }
}

function createStatefulBackendScreensHarness(screenName, initialRouteParams) {
  const states = []
  const refs = []
  const effects = []
  let hookIndex = 0
  let refIndex = 0
  let effectIndex = 0
  let capturedButtons = []
  let capturedPressables = []
  let capturedImages = []
  const navCalls = []
  const copied = []

  const envState = {
    focused: true,
    account: { id: 'owner-account-1', provider: 'kakao', displayName: '점주 A' },
    authPhase: 'authenticated',
    token: 'synthetic-pr113-token',
    hasOwnerAccess: true,
    backendOwnerStores: [
      { id: storeId, name: '비공개 한빛 트럭', categoryCode: 'snack' },
      { id: otherStoreId, name: '두번째 트럭', categoryCode: 'korean' },
    ],
  }

  const mockedReact = {
    ...React,
    useState(initial) {
      const idx = hookIndex++
      if (idx >= states.length) {
        states.push(typeof initial === 'function' ? initial() : initial)
      }
      const setState = (next) => {
        states[idx] = typeof next === 'function' ? next(states[idx]) : next
      }
      return [states[idx], setState]
    },
    useRef(initial) {
      const idx = refIndex++
      if (idx >= refs.length) refs.push({ current: initial })
      return refs[idx]
    },
    useEffect(fn, deps) {
      const idx = effectIndex++
      const prev = effects[idx]
      const changed = !prev || !deps || !prev.deps
        || deps.length !== prev.deps.length
        || deps.some((d, i) => !Object.is(d, prev.deps[i]))
      effects[idx] = { fn, deps, cleanup: prev?.cleanup, pending: changed || prev?.pending }
    },
  }

  const el = (tag) => (props) => React.createElement(tag, null, props?.children)
  const stubs = {
    react: mockedReact,
    'react/jsx-runtime': require('react/jsx-runtime'),
    'expo-clipboard': { setStringAsync: async (v) => { copied.push(v) } },
    'expo-crypto': { randomUUID: () => '55555555-5555-4555-8555-555555555555' },
    'expo-image-picker': {
      requestMediaLibraryPermissionsAsync: async () => ({ granted: true }),
      launchImageLibraryAsync: async () => ({ canceled: true, assets: [] }),
    },
    '@react-navigation/native': { useIsFocused: () => envState.focused },
    'react-native': {
      Image: (p) => {
        capturedImages.push({ source: p.source, onError: p.onError })
        return React.createElement('img', { src: p.source?.uri ?? '', alt: p.accessibilityLabel || '' })
      },
      Keyboard: { dismiss() {} },
      Modal: (p) => (p.visible ? React.createElement('div', { 'data-modal': 'open' }, p.children) : null),
      Platform: { OS: 'web' },
      Pressable: (p) => {
        capturedPressables.push({
          label: p.accessibilityLabel ?? '',
          disabled: Boolean(p.disabled),
          selected: Boolean(p.accessibilityState?.selected),
          onPress: p.onPress,
        })
        return React.createElement('button', { 'aria-label': p.accessibilityLabel, disabled: Boolean(p.disabled) }, p.children)
      },
      Share: { share: async () => {} },
      StyleSheet: { create: (s) => s },
      Text: el('span'),
      View: el('div'),
    },
    '../../components/AppButton': {
      AppButton: (p) => {
        capturedButtons.push({ label: p.label, disabled: Boolean(p.disabled), onPress: p.onPress })
        return React.createElement('button', { disabled: Boolean(p.disabled) }, p.label)
      },
    },
    '../../api/client': require('../src/api/client.ts'),
    '../../api/ownerManagement': require('../src/api/ownerManagement.ts'),
    '../../components/AppCard': { AppCard: el('section') },
    '../../components/AppScreen': { AppScreen: (p) => React.createElement('main', null, p.title, p.children) },
    '../../components/Chip': { Chip: (p) => React.createElement('span', null, p.label) },
    '../../components/ConfirmModal': { ConfirmModal: (p) => (p.visible ? React.createElement('div', { 'data-confirm-modal': 'open' }, p.title, p.message) : null) },
    '../../components/FormField': { FormField: () => null },
    '../../components/StatusBadge': { StatusBadge: (p) => React.createElement('span', { 'data-badge': p.tone }, p.label) },
    '../../components/StatusView': {
      StatusView: (p) => {
        if (p.actionLabel && p.onAction) {
          capturedButtons.push({ label: p.actionLabel, disabled: false, onPress: p.onAction })
        }
        return React.createElement('div', { 'data-status': p.tone }, p.title, ' ', p.description)
      },
    },
    '../../features/ownerApi/adFlow': require('../src/features/ownerApi/adFlow.ts'),
    '../../features/ownerApi/adLifecycle': require('../src/features/ownerApi/adLifecycle.ts'),
    '../../features/ownerApi/sourceJpegPicker': require('../src/features/ownerApi/sourceJpegPicker.ts'),
    '../../api/ownerAdResults': require('../src/api/ownerAdResults.ts'),
    '../../api/ownerInstagram': require('../src/api/ownerInstagram.ts'),
    '../../api/ownerResultAssets': require('../src/api/ownerResultAssets.ts'),
    '../../hooks/useAppState': {
      useAppState: () => ({
        account: envState.account,
        authPhase: envState.authPhase,
        getAccessToken: async () => envState.token,
        backendOwnerStores: envState.backendOwnerStores,
        selectedBackendStoreId: null,
        setSelectedBackendStoreId: () => {},
        hasOwnerAccess: envState.hasOwnerAccess,
      }),
    },
    '../../styles/theme': {
      colors: { brown: '#000', brownSoft: '#666', orange: '#f60', orangeSoft: '#fed', orangeDark: '#c40', danger: '#f00', green: '#090', surface: '#eee', line: '#ddd' },
      radius: { sm: 4 },
      spacing: { xs: 4, sm: 8, md: 12 },
    },
  }

  const filename = path.join(rootDir, 'src/pages/owner/BackendAdFlowScreens.tsx')
  const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exportsObj = {}
  runInThisContext(`(function(require, exports) {${compiled}\n})`, { filename })((spec) => {
    if (Object.hasOwn(stubs, spec)) return stubs[spec]
    throw new Error(`Unexpected require: ${spec}`)
  }, exportsObj)

  const Component = exportsObj[screenName]
  assert.ok(Component, `Missing exported screen: ${screenName}`)

  function render(runEffects = true) {
    hookIndex = 0
    refIndex = 0
    effectIndex = 0
    capturedButtons = []
    capturedPressables = []
    capturedImages = []
    const html = renderToStaticMarkup(React.createElement(Component, {
      navigation: {
        navigate: (name, params) => navCalls.push({ type: 'navigate', name, params }),
        replace: (name, params) => navCalls.push({ type: 'replace', name, params }),
        goBack: () => navCalls.push({ type: 'goBack' }),
      },
      route: { params: initialRouteParams },
    }))
    if (runEffects) {
      for (const eff of effects) {
        if (eff.pending) {
          eff.pending = false
          if (typeof eff.cleanup === 'function') eff.cleanup()
          eff.cleanup = eff.fn()
        }
      }
    }
    return {
      html,
      buttons: [...capturedButtons],
      pressables: [...capturedPressables],
      images: [...capturedImages],
    }
  }

  function unmount() {
    for (const eff of effects) {
      if (typeof eff.cleanup === 'function') {
        eff.cleanup()
        eff.cleanup = undefined
      }
    }
  }

  return { envState, render, unmount, navCalls, copied }
}

async function main() {
  // 1. Existing ad submission & refresh flow
  assert.deepEqual(input.menuIds, [menuId])
  for (const bad of ['', 'not-a-uuid']) assert.throws(() => validatedAdSelection(storeId, bad, menuId, sessionId, '', ''))
  assert.throws(() => validatedAdSelection(storeId, menuId, sessionId, sessionId, '', ''))

  const calls = []
  const requester = async (reqPath, options) => {
    calls.push({ path: reqPath, options })
    assert.equal(options.accessToken, 'test-token')
    if (options.method === 'POST') {
      assert.equal(options.headers['Idempotency-Key'], key)
      assert.deepEqual(JSON.parse(options.body).menu_ids, [menuId])
      return { status: 202, data: { item: job, replayed: false } }
    }
    if (reqPath.includes('/events?')) {
      if (reqPath.includes('after_version=1')) return { status: 200, data: { items: [{ version: 2, previous_state: 'processing', state: 'needs_reconciliation', happened_at: '2026-12-10T00:02:00Z' }], next_after_version: null } }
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
  const retry = createOwnerAdFlow(storeId, input, key, async (reqPath, options) => {
    retryPaths.push([reqPath, options.headers['Idempotency-Key'], options.body])
    if (retryCount++ === 0) throw new ApiClientError('request timed out', 'timeout')
    return { status: 200, data: { item: job, replayed: true } }
  })
  await assert.rejects(() => retry.submit('test-token'), error => error.kind === 'timeout')
  assert.equal((await retry.submit('test-token')).replayed, true)
  assert.deepEqual(retryPaths[0], retryPaths[1])

  let releaseRefresh
  const slowRefresh = createOwnerAdFlow(storeId, input, key, async (reqPath, options) => {
    if (options.method === 'POST') return { status: 202, data: { item: job, replayed: false } }
    if (reqPath.includes('/events?')) return { status: 200, data: { items: [], next_after_version: null } }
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

  // 1B. 422 INVALID_SELECTION (24h session limit) vs indeterminate failure classification
  const sessionRejected = classifyOwnerAdSubmissionFailure(new ApiClientError('invalid session', 'http', 422, 'INVALID_SELECTION', ['session_id']))
  assert.equal(sessionRejected.kind, 'rejected')
  assert.equal(sessionRejected.isDefinitiveRejection, true)
  assert.equal(sessionRejected.httpStatus, 422)
  assert.equal(sessionRejected.backendCode, 'INVALID_SELECTION')
  assert.deepEqual(sessionRejected.fields, ['session_id'])
  assert.match(sessionRejected.message, /24시간 이내/)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('bad source', 'http', 422, 'INVALID_SELECTION', ['source_asset_id'])).isDefinitiveRejection, true)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('bad menu', 'http', 422, 'INVALID_SELECTION', ['menu_ids'])).isDefinitiveRejection, true)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('conflict', 'http', 409, 'IDEMPOTENCY_CONFLICT')).isDefinitiveRejection, true)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('unauth', 'http', 401)).isDefinitiveRejection, true)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('forbidden', 'http', 403)).isDefinitiveRejection, true)
  assert.equal(classifyOwnerAdSubmissionFailure(new ApiClientError('not found', 'http', 404)).isDefinitiveRejection, true)
  for (const indeterminateErr of [
    new ApiClientError('timed out', 'timeout'),
    new ApiClientError('offline', 'network'),
    new ApiClientError('server err', 'http', 500),
    new ApiClientError('unavailable', 'http', 503),
    new ApiClientError('bad body', 'invalid-response'),
  ]) {
    const classified = classifyOwnerAdSubmissionFailure(indeterminateErr)
    assert.equal(classified.kind, 'indeterminate')
    assert.equal(classified.isDefinitiveRejection, false)
  }

  // 1C. 24-hour session duration pre-submission guard (including 103h real-device case)
  const over24hSession = {
    id: sessionId3,
    startAt: '2026-12-18T00:00:00Z',
    endAt: '2026-12-22T07:00:00Z',
    earlyEndAt: null,
    placeName: '논현동 103시간 회차',
    status: 'confirmed',
    isClosedAll: false,
    adSelectable: true,
  }
  assert.equal(isAdSessionDurationWithinLimit(over24hSession), false)
  assert.equal(isAdSessionSelectable(over24hSession), false)
  assert.equal(describeSessionUnavailability(over24hSession, Date.parse('2026-12-17T00:00:00Z')), '24시간 초과')
  const exact24hSession = {
    ...over24hSession,
    startAt: '2026-12-20T02:00:00Z',
    endAt: '2026-12-21T02:00:00Z',
  }
  assert.equal(isAdSessionDurationWithinLimit(exact24hSession), true)
  assert.equal(isAdSessionSelectable(exact24hSession), true)
  assert.equal(describeSessionUnavailability(exact24hSession, Date.parse('2026-12-18T00:00:00Z')), null)

  // 2. Result DTO & image source checks
  const resultPath = `/owner/stores/${storeId}/ad-jobs/${jobId}/result`
  const pendingResult = { item: { store_id: storeId, job_id: jobId, state: null, stage: null, admission_state: 'accepted', admission_version: 0, current_revision: null, confirmed_revision: null, channels: [], confirmed_result: null } }
  const resultCalls = []
  const waiting = await getOwnerAdResult(storeId, jobId, 'test-token', async (reqPath, options) => {
    resultCalls.push([reqPath, options.method, options.accessToken])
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

  // 3. PR #113 strict parsers: menus, business-sessions, ad-jobs
  const validMenuPayload = {
    items: [
      { id: menuId, name: '빈대떡', price: 5000, currency: 'KRW', is_selling: true, is_sold_out: false, ad_selectable: true },
      { id: menuId2, name: '품절 전', price: 4000, currency: 'KRW', is_selling: true, is_sold_out: true, ad_selectable: false },
      { id: menuId3, name: '판매중단 메뉴', price: null, currency: 'KRW', is_selling: false, is_sold_out: false, ad_selectable: false },
    ],
    next_after: menuId3,
  }
  const parsedMenus = parseOwnerMenuPage(validMenuPayload)
  assert.equal(parsedMenus.items.length, 3)
  assert.equal(parsedMenus.nextAfter, menuId3)
  assert.equal(parsedMenus.items[0].adSelectable, true)
  assert.equal(parsedMenus.items[1].adSelectable, false)
  assert.equal(parsedMenus.items[2].price, null)
  assert.equal(describeMenuUnavailability(parsedMenus.items[0]), null)
  assert.equal(describeMenuUnavailability(parsedMenus.items[1]), '품절')
  assert.equal(describeMenuUnavailability(parsedMenus.items[2]), '판매 중단 · 가격 미입력')
  assert.equal(describeMenuUnavailability({ id: menuId4, name: '기타', price: 1000, currency: 'KRW', isSelling: true, isSoldOut: false, adSelectable: false }), '선택 불가')

  // Reject extra keys, missing keys, non-KRW, bad price, uppercase UUID, duplicate id, bad limit/after
  assert.throws(() => parseOwnerMenuPage({ ...validMenuPayload, extra: 1 }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], extra: true }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], currency: 'USD' }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], price: -1 }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], price: 100_000_001 }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], price: 12.5 }], next_after: null }), /응답 형식/)
  const uppercaseUuid = '20000000-0000-4000-8000-0000000000A1'
  assert.throws(() => parseOwnerMenuPage({ items: [{ ...validMenuPayload.items[0], id: uppercaseUuid }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [validMenuPayload.items[0], validMenuPayload.items[0]], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerMenuPage({ items: [], next_after: uppercaseUuid }), /응답 형식/)
  await assert.rejects(() => listOwnerMenus(storeId, 'tok', { limit: 0 }), TypeError)
  await assert.rejects(() => listOwnerMenus(storeId, 'tok', { limit: 101 }), TypeError)
  await assert.rejects(() => listOwnerMenus(storeId, 'tok', { after: uppercaseUuid }), TypeError)
  await assert.rejects(() => listOwnerMenus(storeId, 'tok', { after: '' }), TypeError)

  const validSessionPayload = {
    items: [
      { id: sessionId, start_at: '2026-12-20T02:00:00Z', end_at: '2026-12-20T06:00:00+00:00', early_end_at: null, place_name: '서울숲 입구', status: 'confirmed', is_closed_all: false, ad_selectable: true },
      { id: sessionId2, start_at: '2026-12-19T02:00:00Z', end_at: '2026-12-19T06:00:00Z', early_end_at: '2026-12-19T04:30:00Z', place_name: null, status: 'confirmed', is_closed_all: false, ad_selectable: false },
      { id: sessionId3, start_at: '2026-12-10T02:00:00Z', end_at: '2026-12-10T06:00:00Z', early_end_at: null, place_name: '휴무 장소', status: 'cancelled', is_closed_all: true, ad_selectable: false },
    ],
    next_after: null,
  }
  const parsedSessions = parseOwnerBusinessSessionPage(validSessionPayload)
  assert.equal(parsedSessions.items.length, 3)
  assert.equal(describeSessionUnavailability(parsedSessions.items[0], Date.parse('2026-12-18T00:00:00Z')), null)
  assert.equal(describeSessionUnavailability(parsedSessions.items[1], Date.parse('2026-12-18T00:00:00Z')), '조기 종료')
  assert.equal(describeSessionUnavailability(parsedSessions.items[2], Date.parse('2026-12-18T00:00:00Z')), '임시 휴무 · 취소됨 · 영업 종료')
  assert.equal(
    describeSessionUnavailability(
      { id: sessionId3, startAt: '2026-12-20T02:00:00Z', endAt: '2026-12-20T06:00:00Z', earlyEndAt: null, placeName: null, status: 'draft', isClosedAll: false, adSelectable: false },
      Date.parse('2026-12-18T00:00:00Z'),
    ),
    '미확정',
  )

  // Session strict key / UTC / range validation
  assert.throws(() => parseOwnerBusinessSessionPage({ items: [{ ...validSessionPayload.items[0], extra: 1 }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerBusinessSessionPage({ items: [{ ...validSessionPayload.items[0], start_at: '2026-12-20T11:00:00+09:00' }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerBusinessSessionPage({ items: [{ ...validSessionPayload.items[0], start_at: '2026-12-20T02:00:00' }], next_after: null }), /응답 형식/)
  assert.throws(() => parseOwnerBusinessSessionPage({ items: [{ ...validSessionPayload.items[0], end_at: '2026-12-20T02:00:00Z' }], next_after: null }), /응답 형식/)
  await assert.rejects(() => listOwnerBusinessSessions(storeId, 'tok', { limit: 101 }), TypeError)
  await assert.rejects(() => listOwnerBusinessSessions(storeId, 'tok', { after: 'not-uuid' }), TypeError)

  // UTC -> KST formatting (including UTC 15:00 -> next-day KST 00:00, never 24:00)
  assert.equal(formatKstDateTime('2026-12-17T02:00:00Z'), '2026.12.17 11:00 KST')
  assert.equal(formatKstDateTime('2026-12-17T15:00:00Z'), '2026.12.18 00:00 KST')
  assert.match(formatKstSessionRange('2026-12-20T02:00:00Z', '2026-12-20T06:00:00Z'), /12월 20일 .* 11:00–15:00 KST/)
  assert.match(formatKstSessionRange('2026-12-19T02:00:00Z', '2026-12-19T06:00:00Z', '2026-12-19T04:30:00Z'), /\(조기 종료 13:30\)/)
  assert.match(formatKstSessionRange('2026-12-17T13:00:00Z', '2026-12-17T17:00:00Z'), /12월 17일 .* 22:00 – 12월 18일 .* 02:00 KST/)

  // Ad jobs list parser: admission states only, cross-store isolation, exact keys
  const parsedJobs = parseOwnerAdJobPage({ items: [job, job2], next_after: jobId2 }, storeId)
  assert.equal(parsedJobs.items.length, 2)
  assert.equal(parsedJobs.nextAfter, jobId2)
  assert.throws(() => parseOwnerAdJobPage({ items: [{ ...job, state: 'completed' }], next_after: null }, storeId), /응답 형식/)
  assert.throws(() => parseOwnerAdJobPage({ items: [{ ...job, extra: 1 }], next_after: null }, storeId), /응답 형식/)
  assert.throws(() => parseOwnerAdJobPage({ items: [job], next_after: null }, otherStoreId), /응답 형식/)
  assert.throws(() => parseOwnerAdJobPage({ items: [job, job], next_after: null }, storeId), /응답 형식/)
  await assert.rejects(() => listOwnerAdJobs(storeId, 'tok', { limit: 0 }), TypeError)

  // 4. Error vs empty list distinction across 401/403/404/400/503/network
  const emptyMenus = await loadOwnerMenuPage(storeId, 'tok', {}, async () => ({ status: 200, data: { items: [], next_after: null } }))
  assert.deepEqual(emptyMenus, { status: 'ok', items: [], nextAfter: null })
  const statusKindCases = [
    [401, 'auth'],
    [403, 'forbidden'],
    [404, 'not-found'],
    [400, 'invalid-query'],
    [503, 'unavailable'],
  ]
  for (const [statusCode, expectedKind] of statusKindCases) {
    const errRes = await loadOwnerBusinessSessionPage(storeId, 'tok', {}, async () => {
      throw new ApiClientError('internal detail', 'http', statusCode, 'ERR')
    })
    assert.equal(errRes.status, 'error')
    assert.equal(errRes.kind, expectedKind)
    assert.equal(errRes.message.includes('internal detail'), false)
  }
  const netErr = await loadOwnerAdJobPage(storeId, 'tok', {}, async () => {
    throw new ApiClientError('offline', 'network')
  })
  assert.equal(netErr.status, 'error')
  assert.equal(netErr.kind, 'network')

  // 5. Read-only existing ad job flow: ZERO POST capability
  assert.throws(() => createOwnerExistingAdJobFlow(otherStoreId, parseOwnerAdJobPage({ items: [job], next_after: null }, storeId).items[0]), TypeError)
  const parsedJob = parseOwnerAdJobPage({ items: [job], next_after: null }, storeId).items[0]
  const readOnlyCalls = []
  const existingFlow = createOwnerExistingAdJobFlow(storeId, parsedJob, async (reqPath, options) => {
    readOnlyCalls.push([options.method, reqPath])
    if (reqPath.includes('/events?')) return { status: 200, data: { items: [{ version: 1, previous_state: 'accepted', state: 'processing', happened_at: '2026-12-10T00:01:00Z' }], next_after_version: null } }
    return { status: 200, data: { item: { ...job, state: 'processing', version: 1 } } }
  })
  assert.equal(existingFlow.readOnly, true)
  assert.equal(existingFlow.submit, undefined)
  const refreshed = await existingFlow.refresh('tok')
  assert.equal(refreshed.job.state, 'processing')
  assert.equal(readOnlyCalls.every(([method]) => method === 'GET'), true)
  assert.equal(readOnlyCalls.length, 2)

  // 6. Full stateful UI E2E: BackendAdCreatorScreen + BackendAdHistoryScreen + BackendAdJobScreen (read-only existingJob)
  const savedEnv = { ...process.env }
  const originalFetch = globalThis.fetch
  const originalCreateUrl = URL.createObjectURL
  const originalRevokeUrl = URL.revokeObjectURL
  const activeBlobUrls = new Set()
  URL.createObjectURL = (blob) => {
    const url = originalCreateUrl(blob)
    activeBlobUrls.add(url)
    return url
  }
  URL.revokeObjectURL = (url) => {
    assert.ok(activeBlobUrls.delete(url), `Double-revoked blob URL: ${url}`)
    originalRevokeUrl(url)
  }

  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = 'https://gateway.pr113.example.invalid'
    const fetchLog = []
    let sessionsReturn503 = false
    let resultDeniedStatus = null

    globalThis.fetch = async (target, init = {}) => {
      const url = new URL(target)
      const method = (init.method ?? 'GET').toUpperCase()
      fetchLog.push({ method, path: url.pathname + url.search, auth: init.headers?.Authorization, cacheControl: init.headers?.['Cache-Control'] })
      assert.equal(init.headers?.['Cache-Control'], 'no-store')
      assert.equal(init.headers?.Authorization, 'Bearer synthetic-pr113-token')

      // Never hit public /stores/{id} for owner selection!
      assert.equal(url.pathname.startsWith('/stores/'), false, `Owner screens must not call public endpoint: ${url.pathname}`)

      if (url.pathname === `/owner/stores/${storeId}/menus` && method === 'GET') {
        const after = url.searchParams.get('after')
        if (after === menuId2) {
          return Response.json({
            items: [{ id: menuId3, name: '추가 메뉴', price: 6000, currency: 'KRW', is_selling: true, is_sold_out: false, ad_selectable: true }],
            next_after: null,
          })
        }
        return Response.json({
          items: [
            { id: menuId, name: '빈대떡', price: 5000, currency: 'KRW', is_selling: true, is_sold_out: false, ad_selectable: true },
            { id: menuId2, name: '품절 메뉴', price: 4000, currency: 'KRW', is_selling: true, is_sold_out: true, ad_selectable: false },
          ],
          next_after: menuId2,
        })
      }

      if (url.pathname === `/owner/stores/${storeId}/business-sessions` && method === 'GET') {
        if (sessionsReturn503) {
          return Response.json({ error: { code: 'SERVICE_UNAVAILABLE', fields: [] } }, { status: 503 })
        }
        const after = url.searchParams.get('after')
        if (after === sessionId2) {
          return Response.json({
            items: [{ id: sessionId3, start_at: '2026-12-21T02:00:00Z', end_at: '2026-12-21T06:00:00Z', early_end_at: null, place_name: '성수광장', status: 'confirmed', is_closed_all: false, ad_selectable: true }],
            next_after: null,
          })
        }
        return Response.json({
          items: [
            { id: sessionId, start_at: '2026-12-20T02:00:00Z', end_at: '2026-12-20T06:00:00Z', early_end_at: null, place_name: '서울숲 입구', status: 'confirmed', is_closed_all: false, ad_selectable: true },
            { id: sessionId2, start_at: '2026-12-19T02:00:00Z', end_at: '2026-12-19T06:00:00Z', early_end_at: '2026-12-19T04:00:00Z', place_name: '조기종료 장소', status: 'confirmed', is_closed_all: false, ad_selectable: false },
          ],
          next_after: sessionId2,
        })
      }

      if (url.pathname === `/owner/stores/${storeId}/ad-jobs` && method === 'GET') {
        const after = url.searchParams.get('after')
        if (after === jobId) {
          return Response.json({ items: [job2], next_after: null })
        }
        return Response.json({ items: [job], next_after: jobId })
      }

      if (url.pathname === `/owner/stores/${storeId}/ad-jobs/${jobId}` && method === 'GET') {
        return Response.json({ item: { ...job, state: 'processing', version: 1 } })
      }
      if (url.pathname === `/owner/stores/${storeId}/ad-jobs/${jobId}/events` && method === 'GET') {
        return Response.json({ items: [{ version: 1, previous_state: 'accepted', state: 'processing', happened_at: '2026-12-10T00:01:00Z' }], next_after_version: null })
      }
      if (url.pathname === resultPath && method === 'GET') {
        if (resultDeniedStatus !== null) {
          return Response.json({ error: { code: `HTTP_${resultDeniedStatus}`, fields: [] } }, { status: resultDeniedStatus })
        }
        return Response.json({
          item: {
            store_id: storeId,
            job_id: jobId,
            state: 'stored',
            stage: 'post',
            admission_state: 'processing',
            admission_version: 1,
            current_revision: 1,
            confirmed_revision: 1,
            workflow_state: 'stored',
            cancel_requested: false,
            reason_code: null,
            channels: [],
            allowed_actions: [],
            publish_state: 'not_prepared',
            confirmed_result: {
              revision: 1,
              instagram_caption: '이력 상세 긴 게시글 본문',
              short_post: '이력 상세 짧은 게시글',
              landing_intro: '이력 상세 랜딩 소개',
              hashtags: ['#한빛트럭'],
              assets: Object.fromEntries(OWNER_RESULT_ASSET_NAMES.map(name => [
                name,
                { uri: `${resultPath}/assets/${name}`, content_type: name === 'app_thumbnail' ? 'image/jpeg' : 'image/png' },
              ])),
            },
          },
        })
      }
      if (url.pathname.startsWith(`${resultPath}/assets/`) && method === 'GET') {
        const name = url.pathname.split('/').at(-1)
        return new Response(new Uint8Array(128), { status: 200, headers: { 'Content-Type': name === 'app_thumbnail' ? 'image/jpeg' : 'image/png' } })
      }
      throw new Error(`Unexpected fetch: ${method} ${url.pathname}`)
    }

    // 6A. BackendAdCreatorScreen: private store + 503 on business-sessions preserves menus!
    sessionsReturn503 = true
    {
      const creator = createStatefulBackendScreensHarness('BackendAdCreatorScreen', undefined)
      creator.render()
      await flushMicrotasks()
      const snap503 = creator.render()
      assert.ok(snap503.html.includes('빈대떡'), 'Menus must remain visible when business-sessions returns 503')
      assert.ok(snap503.html.includes('품절 메뉴'), 'Unavailable menus must also be rendered with disabled reason')
      assert.ok(snap503.html.includes('품절'), 'Menu unavailability reason must be displayed')
      assert.ok(snap503.html.includes('503'), 'Sessions 503 error must be clearly displayed')

      // Load more menus via next_after pagination
      const moreMenusBtn = snap503.buttons.find(b => b.label === '메뉴 더 불러오기')
      assert.ok(moreMenusBtn && !moreMenusBtn.disabled)
      moreMenusBtn.onPress()
      await flushMicrotasks()
      const afterMoreMenus = creator.render()
      assert.ok(afterMoreMenus.html.includes('추가 메뉴'), 'Paginated menu item must appear')
      assert.equal(afterMoreMenus.buttons.some(b => b.label === '메뉴 더 불러오기'), false, 'Button hides when next_after is null')

      // Retry sessions once backend grant is applied (200 OK)
      sessionsReturn503 = false
      const retrySessionsBtn = afterMoreMenus.buttons.find(b => b.label === '영업 회차 다시 조회')
      assert.ok(retrySessionsBtn)
      retrySessionsBtn.onPress()
      await flushMicrotasks()
      const snapReady = creator.render()
      assert.ok(snapReady.html.includes('서울숲 입구'))
      assert.ok(snapReady.html.includes('11:00–15:00 KST'), 'Session UTC timestamps must be formatted in KST')
      assert.ok(snapReady.html.includes('조기 종료'), 'Unavailable session reason must be displayed')

      // Unavailable menu & session pressables are disabled AND code-level onPress guards prevent selection
      const disabledPressables = snapReady.pressables.filter(p => p.disabled)
      assert.equal(disabledPressables.length, 2, 'Both unavailable menu and unavailable session must be disabled')
      for (const p of disabledPressables) p.onPress?.()
      const afterDisabledTap = creator.render()
      const submitBtn = afterDisabledTap.buttons.find(b => b.label === '접수 내용 확인')
      assert.ok(submitBtn && !submitBtn.disabled)
      submitBtn.onPress()
      assert.equal(creator.navCalls.length, 1)
      assert.equal(creator.navCalls[0].name, 'BackendAdReview')
      assert.deepEqual(creator.navCalls[0].params.backendSelection.input.menuIds, [menuId], 'Unavailable menu must never enter menu_ids')
      assert.equal(creator.navCalls[0].params.backendSelection.input.featuredMenuId, menuId)
      assert.equal(creator.navCalls[0].params.backendSelection.input.sessionId, sessionId, 'Unavailable session must never enter session_id')

      // Load more sessions via next_after pagination
      const moreSessionsBtn = snapReady.buttons.find(b => b.label === '영업 회차 더 불러오기')
      assert.ok(moreSessionsBtn && !moreSessionsBtn.disabled)
      moreSessionsBtn.onPress()
      await flushMicrotasks()
      const afterMoreSessions = creator.render()
      assert.ok(afterMoreSessions.html.includes('성수광장'), 'Paginated session item must appear')

      creator.unmount()
    }

    // 6B. BackendAdHistoryScreen: pagination + KST + admission state + read-only navigation to BackendAdJob
    let navigatedExistingParams = null
    {
      const history = createStatefulBackendScreensHarness('BackendAdHistoryScreen', undefined)
      history.render()
      await flushMicrotasks()
      const snap1 = history.render()
      assert.ok(snap1.html.includes('접수 · 접수 완료'))
      assert.ok(snap1.html.includes('2026.12.10 09:00 KST'), 'History created_at must be formatted in KST')
      const moreBtn = snap1.buttons.find(b => b.label === '이전 광고 이력 더 보기')
      assert.ok(moreBtn && !moreBtn.disabled)
      moreBtn.onPress()
      await flushMicrotasks()
      const snap2 = history.render()
      assert.ok(snap2.html.includes('접수 · 처리 중'))
      assert.ok(snap2.html.includes('2026.12.10 00:00 KST'), 'UTC 15:00 must render as next-day 00:00 KST')
      assert.equal(snap2.buttons.some(b => b.label === '이전 광고 이력 더 보기'), false)

      const jobCard = snap2.pressables.find(p => p.label.includes('광고 작업 상세 보기'))
      assert.ok(jobCard)
      jobCard.onPress()
      assert.equal(history.navCalls.length, 1)
      assert.equal(history.navCalls[0].name, 'BackendAdJob')
      navigatedExistingParams = history.navCalls[0].params
      assert.equal(navigatedExistingParams.storeId, storeId)
      assert.equal(navigatedExistingParams.existingJob.id, jobId)
      history.unmount()
    }

    // 6C. BackendAdJobScreen with { storeId, storeName, existingJob }: 0 POST calls, immediate GET job+events+result+3 images, 401 wipe & blob cleanup!
    {
      const logStart = fetchLog.length
      const detail = createStatefulBackendScreensHarness('BackendAdJobScreen', navigatedExistingParams)
      detail.render()
      await flushMicrotasks()
      const snap = detail.render()
      const detailRequests = fetchLog.slice(logStart)
      assert.equal(detailRequests.some(r => r.method === 'POST'), false, 'existingJob entry must NEVER issue POST /ad-jobs')
      assert.ok(detailRequests.some(r => r.path === `/owner/stores/${storeId}/ad-jobs/${jobId}`), 'Must fetch GET job')
      assert.ok(detailRequests.some(r => r.path.startsWith(`/owner/stores/${storeId}/ad-jobs/${jobId}/events?`)), 'Must fetch GET events')
      assert.ok(detailRequests.some(r => r.path === resultPath), 'Must fetch GET result')
      assert.equal(detailRequests.filter(r => r.path.startsWith(`${resultPath}/assets/`)).length, 3, 'Must fetch 3 authenticated assets')
      assert.ok(snap.html.includes('이력 상세 긴 게시글 본문'))
      assert.ok(snap.html.includes('이력 상세 짧은 게시글'))
      assert.ok(snap.html.includes('blob:'), 'Web assets must render via Blob Object URLs')
      assert.equal(activeBlobUrls.size, 3)

      // 401 on re-query must immediately wipe copy, images & blob URLs
      resultDeniedStatus = 401
      const requeryBtn = snap.buttons.find(b => b.label === '확정 결과 조회')
      assert.ok(requeryBtn)
      requeryBtn.onPress()
      await flushMicrotasks()
      const wiped = detail.render()
      assert.equal(wiped.html.includes('이력 상세 긴 게시글 본문'), false)
      assert.equal(wiped.html.includes('blob:'), false)
      assert.equal(activeBlobUrls.size, 0, '401 wipe must revoke all Blob Object URLs')
      detail.unmount()

      // Account switch in existingJob mode must immediately wipe & revoke all Blob URLs with 0 POST calls
      resultDeniedStatus = null
      const switchLogStart = fetchLog.length
      const detailSwitch = createStatefulBackendScreensHarness('BackendAdJobScreen', navigatedExistingParams)
      detailSwitch.render()
      await flushMicrotasks()
      const loadedBeforeSwitch = detailSwitch.render()
      assert.ok(loadedBeforeSwitch.html.includes('이력 상세 긴 게시글 본문'))
      assert.equal(activeBlobUrls.size, 3)
      detailSwitch.envState.account = { id: 'owner-account-2', provider: 'kakao', displayName: '점주 B' }
      const afterSwitch = detailSwitch.render()
      assert.equal(afterSwitch.html.includes('이력 상세 긴 게시글 본문'), false)
      assert.equal(afterSwitch.html.includes('blob:'), false)
      assert.equal(activeBlobUrls.size, 0, 'Account switch must revoke all Blob Object URLs')
      assert.equal(fetchLog.slice(switchLogStart).some(r => r.method === 'POST'), false, 'Account switch must never issue POST')
      detailSwitch.unmount()
    }

    // 6D. BackendAdCreatorScreen blocks >24h (103h) session even if server marks ad_selectable=true
    {
      const prevFetch = globalThis.fetch
      globalThis.fetch = async (target, init = {}) => {
        const url = new URL(target)
        const method = (init.method ?? 'GET').toUpperCase()
        if (url.pathname === `/owner/stores/${storeId}/menus` && method === 'GET') {
          return Response.json({
            items: [{ id: menuId, name: '츄러스', price: 4500, currency: 'KRW', is_selling: true, is_sold_out: false, ad_selectable: true }],
            next_after: null,
          })
        }
        if (url.pathname === `/owner/stores/${storeId}/business-sessions` && method === 'GET') {
          return Response.json({
            items: [{
              id: sessionId,
              start_at: '2026-12-18T00:00:00Z',
              end_at: '2026-12-22T07:00:00Z',
              early_end_at: null,
              place_name: '논현동 103시간 회차',
              status: 'confirmed',
              is_closed_all: false,
              ad_selectable: true,
            }],
            next_after: null,
          })
        }
        throw new Error(`Unexpected fetch in 6D: ${method} ${url.pathname}`)
      }
      try {
        const creator24h = createStatefulBackendScreensHarness('BackendAdCreatorScreen', undefined)
        creator24h.render()
        await flushMicrotasks()
        const snap24h = creator24h.render()
        assert.ok(snap24h.html.includes('논현동 103시간 회차'))
        assert.ok(snap24h.html.includes('24시간 초과'), 'Over-24h session must show 24시간 초과 badge')
        const disabledSession = snap24h.pressables.filter(p => p.disabled)
        assert.equal(disabledSession.length, 1, '103h session must be disabled')
        disabledSession[0].onPress?.()
        const afterTap = creator24h.render()
        const submitBtn = afterTap.buttons.find(b => b.label === '접수 내용 확인')
        assert.ok(submitBtn && submitBtn.disabled, 'Submit button must remain disabled when only >24h session exists')
        assert.equal(creator24h.navCalls.length, 0)
        creator24h.unmount()
      } finally {
        globalThis.fetch = prevFetch
      }
    }

    // 6E. BackendAdJobScreen: 422 INVALID_SELECTION (fields: ['session_id']) shows definitive rejection, NEVER '접수 대기' or '작업 상태를 확인하지 못했어요'
    {
      const prevFetch = globalThis.fetch
      const postKeys = []
      globalThis.fetch = async (target, init = {}) => {
        const url = new URL(target)
        const method = (init.method ?? 'GET').toUpperCase()
        if (url.pathname === `/owner/stores/${storeId}/ad-jobs` && method === 'POST') {
          postKeys.push(init.headers?.['Idempotency-Key'])
          return Response.json({ error: { code: 'INVALID_SELECTION', fields: ['session_id'] } }, { status: 422 })
        }
        throw new Error(`Unexpected fetch in 6E: ${method} ${url.pathname}`)
      }
      try {
        const rejectedJob = createStatefulBackendScreensHarness('BackendAdJobScreen', {
          backendSelection: { storeId, storeName: '쿼카 닭강정', input, key: 'rejection-key-422' },
        })
        rejectedJob.render()
        await flushMicrotasks()
        const snap422 = rejectedJob.render()
        assert.deepEqual(postKeys, ['rejection-key-422'])
        assert.ok(snap422.html.includes('접수 거절'), '422 must render 접수 거절 badge')
        assert.ok(snap422.html.includes('광고 접수가 거절되었어요'), '422 must render definitive rejection error title')
        assert.ok(snap422.html.includes('24시간 이내'), '422 INVALID_SELECTION session_id must explain 24h limit')
        assert.equal(snap422.html.includes('접수 대기'), false, 'Definitive 422 rejection must NEVER render 접수 대기')
        assert.equal(snap422.html.includes('작업 상태를 확인하지 못했어요'), false, 'Definitive 422 rejection must NEVER render status-check failure')
        assert.equal(snap422.html.includes('광고 작업이 서버에 접수되었습니다'), false, 'Definitive 422 rejection must NEVER claim server admission')
        assert.equal(snap422.html.includes('확정된 광고 결과가 아직 없어요'), false, 'Definitive 422 rejection must NOT render empty result card')
        assert.equal(snap422.buttons.some(b => b.label === '같은 접수 키로 다시 확인'), false, 'Definitive 422 rejection must not offer indeterminate same-key retry')
        assert.ok(snap422.buttons.some(b => b.label === '광고 입력 다시 선택'), 'Definitive 422 rejection must direct user back to input')
        rejectedJob.unmount()
      } finally {
        globalThis.fetch = prevFetch
      }
    }

    // 6F. BackendAdJobScreen: indeterminate 503 preserves same-key retry without auto key regeneration, then replays cleanly
    {
      const prevFetch = globalThis.fetch
      const postKeys = []
      let attemptCount = 0
      globalThis.fetch = async (target, init = {}) => {
        const url = new URL(target)
        const method = (init.method ?? 'GET').toUpperCase()
        if (url.pathname === `/owner/stores/${storeId}/ad-jobs` && method === 'POST') {
          postKeys.push(init.headers?.['Idempotency-Key'])
          attemptCount += 1
          if (attemptCount === 1) {
            return Response.json({ error: { code: 'SERVICE_UNAVAILABLE', fields: [] } }, { status: 503 })
          }
          return Response.json({ item: job, replayed: true }, { status: 200 })
        }
        throw new Error(`Unexpected fetch in 6F: ${method} ${url.pathname}`)
      }
      try {
        const indeterminateJob = createStatefulBackendScreensHarness('BackendAdJobScreen', {
          backendSelection: { storeId, storeName: '쿼카 닭강정', input, key: 'indeterminate-key-503' },
        })
        indeterminateJob.render()
        await flushMicrotasks()
        const snap503 = indeterminateJob.render()
        assert.ok(snap503.html.includes('접수 결과 미확인'), 'Indeterminate 503 must render 접수 결과 미확인')
        assert.ok(snap503.html.includes('광고 접수 응답을 확인하지 못했어요'))
        assert.equal(snap503.html.includes('접수 대기'), false, 'Indeterminate 503 must NEVER claim 접수 대기')
        const sameKeyBtn = snap503.buttons.find(b => b.label === '같은 접수 키로 다시 확인')
        assert.ok(sameKeyBtn && !sameKeyBtn.disabled, 'Indeterminate 503 must preserve same-key retry button')
        sameKeyBtn.onPress()
        await flushMicrotasks()
        const snapReplayed = indeterminateJob.render()
        assert.deepEqual(postKeys, ['indeterminate-key-503', 'indeterminate-key-503'], 'Retry must reuse exact same Idempotency-Key')
        assert.ok(snapReplayed.html.includes('접수 완료'), 'Replayed 200 admission must transition to admitted state')
        indeterminateJob.unmount()
      } finally {
        globalThis.fetch = prevFetch
      }
    }
  } finally {
    process.env = savedEnv
    globalThis.fetch = originalFetch
    URL.createObjectURL = originalCreateUrl
    URL.revokeObjectURL = originalRevokeUrl
    for (const url of activeBlobUrls) originalRevokeUrl(url)
  }

  console.log('owner ad flow & PR #113 integration E2E: passed')
}

main().catch(error => { console.error(error); process.exitCode = 1 })
