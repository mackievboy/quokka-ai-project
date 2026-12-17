import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInThisContext } from 'node:vm'

import { ApiClientError } from '../src/api/client.ts'
import {
  createOwnerAdResultRequest,
  OWNER_RESULT_ASSET_NAMES,
} from '../src/api/ownerResultAssets.ts'

const require = createRequire(import.meta.url)
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const STORE_ID = '10000000-0000-4000-8000-000000000001'
const MENU_ID = '20000000-0000-4000-8000-000000000001'
const SESSION_ID = '30000000-0000-4000-8000-000000000001'
const JOB_ID = '40000000-0000-4000-8000-000000000001'
const RESULT_PATH = `/owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/result`
const ADMISSION_PATH = `/owner/stores/${STORE_ID}/ad-jobs`
const JOB_PATH = `/owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}`
const EVENTS_PATH = `/owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/events`
const TEST_GATEWAY = 'https://gateway.general-ad.example.invalid'
const TOKEN_A = 'synthetic.owner.account.a'

const CONTENT_TYPES = {
  sns_final: 'image/png',
  app_thumbnail: 'image/jpeg',
  landing_image: 'image/png',
}

function buildJobItem(state = 'processing') {
  return {
    id: JOB_ID,
    store_id: STORE_ID,
    state,
    version: 1,
    input_snapshot: {
      schema_version: 1,
      store: { id: STORE_ID, name: '시험 트럭', category_code: 'snack', category_name: '분식' },
      menus: [{ id: MENU_ID, name: '붕어빵', price: 2000, currency: 'KRW', is_sold_out: false }],
      session: {
        id: SESSION_ID,
        start_at: '2026-12-15T10:00:00+09:00',
        end_at: '2026-12-15T18:00:00+09:00',
        region_code: null,
        place_name: '서울광장',
        latitude: 37.5658,
        longitude: 126.978,
      },
      featured_menu_id: MENU_ID,
      mood: null,
      promotion: null,
    },
    created_at: '2026-12-15T01:00:00Z',
    updated_at: '2026-12-15T01:01:00Z',
  }
}

function buildResultPayload(revision = 2) {
  return {
    item: {
      store_id: STORE_ID,
      job_id: JOB_ID,
      state: 'stored',
      stage: 'post',
      admission_state: 'processing',
      admission_version: 1,
      current_revision: revision,
      confirmed_revision: revision,
      workflow_state: 'stored',
      cancel_requested: false,
      reason_code: null,
      channels: [
        { channel: 'sns', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
        { channel: 'landing', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
      ],
      allowed_actions: [],
      publish_state: 'not_prepared',
      confirmed_result: {
        revision,
        instagram_caption: '일반 광고 긴 SNS 게시글 본문',
        short_post: '일반 광고 짧은 게시글',
        landing_intro: '일반 광고 랜딩 소개 문구',
        hashtags: ['#트럭세권', '#일반광고보안'],
        assets: Object.fromEntries(
          OWNER_RESULT_ASSET_NAMES.map(name => [
            name,
            { uri: `${RESULT_PATH}/assets/${name}`, content_type: CONTENT_TYPES[name] },
          ]),
        ),
      },
    },
  }
}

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
  assert.ok(activeBlobUrls.delete(url), `Double-revoked or unknown blob URL: ${url}`)
  originalRevokeUrl(url)
}

async function flushMicrotasks(turns = 8) {
  for (let i = 0; i < turns; i += 1) {
    await new Promise(resolve => setImmediate(resolve))
  }
}

try {
  process.env.EXPO_PUBLIC_API_BASE_URL = TEST_GATEWAY

  let resultHandler = () => Response.json(buildResultPayload(2))
  let assetHandler = (name) => new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })
  let jobRefreshHandler = () => Response.json({ item: buildJobItem('processing') })
  const assetFetchHeaders = []
  const resultFetchMethods = []
  let admissionCount = 0

  globalThis.fetch = async (target, init = {}) => {
    const url = new URL(target)
    const method = (init.method ?? 'GET').toUpperCase()
    assert.equal(url.origin, TEST_GATEWAY)
    assert.equal(init.redirect, 'error')
    assert.equal(init.headers?.['Cache-Control'], 'no-store')

    if (url.pathname === ADMISSION_PATH && method === 'POST') {
      admissionCount += 1
      return Response.json({ item: buildJobItem('accepted'), replayed: false }, { status: 202 })
    }
    if (url.pathname === JOB_PATH && method === 'GET') {
      return jobRefreshHandler(url, init)
    }
    if (url.pathname === EVENTS_PATH && method === 'GET') {
      return Response.json({ items: [], next_after_version: null })
    }
    if (url.pathname === RESULT_PATH) {
      resultFetchMethods.push(method)
      return resultHandler(url, init)
    }
    if (url.pathname.startsWith(`${RESULT_PATH}/assets/`)) {
      const name = url.pathname.split('/').at(-1)
      resultFetchMethods.push(method)
      assetFetchHeaders.push({
        name,
        method,
        authorization: init.headers?.Authorization,
        cacheControl: init.headers?.['Cache-Control'],
        accept: init.headers?.Accept,
      })
      return assetHandler(name, url, init)
    }
    return Response.json({ error: { code: 'NOT_FOUND', fields: [] } }, { status: 404 })
  }

  // 1. Direct shared helper tests (Web Blob Object URL + Bearer auth + post-image revision re-check + Native mode)
  const webReq = createOwnerAdResultRequest({ useBlobFetch: true })
  const webLoaded = await webReq.load(STORE_ID, JOB_ID, TOKEN_A)
  assert.equal(webLoaded.confirmedRevision, 2)
  assert.equal(webLoaded.revisionRecheckedAfterImages, true)
  assert.equal(activeBlobUrls.size, 3)
  assert.equal(assetFetchHeaders.length, 3)
  for (const req of assetFetchHeaders) {
    assert.equal(req.method, 'GET')
    assert.equal(req.authorization, `Bearer ${TOKEN_A}`)
    assert.equal(req.cacheControl, 'no-store')
  }
  for (const name of OWNER_RESULT_ASSET_NAMES) {
    const src = webLoaded.imageSources[name]
    assert.ok(src && src.uri.startsWith('blob:'))
    assert.equal('headers' in src, false, 'Web image sources must use Blob Object URLs, not header-based URLs')
  }
  assert.equal(resultFetchMethods.every(m => m === 'GET'), true)
  webReq.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // Mid-fetch revision drift revokes all 3 blob URLs and rejects!
  let driftCount = 0
  resultHandler = () => {
    driftCount += 1
    return Response.json(buildResultPayload(driftCount === 1 ? 2 : 3))
  }
  await assert.rejects(createOwnerAdResultRequest({ useBlobFetch: true }).load(STORE_ID, JOB_ID, TOKEN_A), { kind: 'invalid-response' })
  assert.equal(activeBlobUrls.size, 0)
  resultHandler = () => Response.json(buildResultPayload(2))

  // Asset 401/403/404 aborts immediately and revokes any already-created blob URLs!
  for (const deniedStatus of [401, 403, 404]) {
    assetHandler = (name) => {
      if (name === 'app_thumbnail') return Response.json({}, { status: deniedStatus })
      return new Response(new Uint8Array(128), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })
    }
    await assert.rejects(
      createOwnerAdResultRequest({ useBlobFetch: true }).load(STORE_ID, JOB_ID, TOKEN_A),
      error => error instanceof ApiClientError && error.status === deniedStatus,
    )
    assert.equal(activeBlobUrls.size, 0, `Asset HTTP ${deniedStatus} leaked blob URLs`)
  }
  assetHandler = (name) => new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })

  // A successful HTTP response with the wrong MIME leaves that asset unavailable, without displaying its bytes.
  assetHandler = (name) => new Response(new Uint8Array(128), { status: 200,
    headers: { 'Content-Type': name === 'app_thumbnail' ? 'text/html' : CONTENT_TYPES[name] } })
  const badMimeRequest = createOwnerAdResultRequest({ useBlobFetch: true })
  const badMimeResult = await badMimeRequest.load(STORE_ID, JOB_ID, TOKEN_A)
  assert.equal(badMimeResult.failedAssetCount, 1)
  assert.equal(badMimeResult.assets.app_thumbnail.status, 'error')
  assert.equal(badMimeResult.imageSources.app_thumbnail, undefined)
  assert.equal(activeBlobUrls.size, 2)
  badMimeRequest.cancel()
  assert.equal(activeBlobUrls.size, 0)
  assetHandler = (name) => new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })

  const delayedAsset = Promise.withResolvers()
  assetHandler = (name) => name === 'sns_final'
    ? delayedAsset.promise
    : new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })
  const cancelledAssetRequest = createOwnerAdResultRequest({ useBlobFetch: true })
  const cancelledAssetLoad = cancelledAssetRequest.load(STORE_ID, JOB_ID, TOKEN_A)
  await flushMicrotasks()
  cancelledAssetRequest.cancel()
  delayedAsset.resolve(new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES.sns_final } }))
  await assert.rejects(cancelledAssetLoad)
  assert.equal(activeBlobUrls.size, 0)
  assetHandler = (name) => new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })

  // Decode error isolation (old request's delayed onError does not break newer request)
  const disp1 = createOwnerAdResultRequest({ useBlobFetch: true })
  const res1 = await disp1.load(STORE_ID, JOB_ID, TOKEN_A)
  const oldUri = res1.imageSources.app_thumbnail.uri
  assert.equal(activeBlobUrls.size, 3)
  assert.equal(res1.cancelForImage(oldUri), true)
  assert.equal(disp1.signal.aborted, true)
  assert.equal(activeBlobUrls.size, 0)

  const disp2 = createOwnerAdResultRequest({ useBlobFetch: true })
  const res2 = await disp2.load(STORE_ID, JOB_ID, TOKEN_A)
  assert.equal(res1.cancelForImage(oldUri), false)
  assert.equal(res2.cancelForImage(oldUri), false)
  assert.equal(disp2.signal.aborted, false)
  assert.equal(activeBlobUrls.size, 3)
  disp2.cancel()
  assert.equal(activeBlobUrls.size, 0)

  // Native mode uses Authorization header sources and creates 0 blob URLs
  const nativeReq = createOwnerAdResultRequest({ useBlobFetch: false })
  const nativeLoaded = await nativeReq.load(STORE_ID, JOB_ID, TOKEN_A)
  assert.equal(activeBlobUrls.size, 0)
  assert.equal(nativeLoaded.imageSources.sns_final.headers.Authorization, `Bearer ${TOKEN_A}`)
  nativeReq.cancel()

  // 2. Full stateful BackendAdJobScreen harness testing real component transitions
  function createStatefulScreenHarness() {
    const states = []
    const refs = []
    const effects = []
    let hookIndex = 0
    let refIndex = 0
    let effectIndex = 0
    let capturedButtons = []
    let capturedImages = []
    const copied = []
    const shared = []

    const envState = {
      focused: true,
      account: { id: 'account-a', provider: 'kakao', displayName: '점주 A' },
      authPhase: 'authenticated',
      token: TOKEN_A,
      hasOwnerAccess: true,
      backendOwnerStores: [{ id: STORE_ID, name: '시험 트럭', categoryCode: 'snack' }],
      selectionKey: 'frontend:ad:security:test',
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
      'expo-crypto': { randomUUID: () => '00000000-0000-4000-8000-000000000000' },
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
        Pressable: (p) => React.createElement('button', { 'aria-label': p.accessibilityLabel }, p.children),
        Share: { share: async (payload) => { shared.push(payload) } },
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
      '../../components/StatusBadge': { StatusBadge: (p) => React.createElement('span', null, p.label) },
      '../../components/StatusView': { StatusView: (p) => React.createElement('div', { 'data-status': p.tone }, p.title, ' ', p.description) },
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

    function render(runEffects = true) {
      hookIndex = 0
      refIndex = 0
      effectIndex = 0
      capturedButtons = []
      capturedImages = []
      const html = renderToStaticMarkup(React.createElement(exportsObj.BackendAdJobScreen, {
        navigation: { navigate() {}, replace() {}, goBack() {} },
        route: {
          params: {
            backendSelection: {
              storeId: STORE_ID,
              storeName: '시험 트럭',
              key: envState.selectionKey,
              input: { menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, mood: null, promotion: null },
            },
          },
        },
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
      return { html, buttons: [...capturedButtons], images: [...capturedImages] }
    }

    function unmount() {
      for (const eff of effects) {
        if (typeof eff.cleanup === 'function') {
          eff.cleanup()
          eff.cleanup = undefined
        }
      }
    }

    return { envState, render, unmount, copied, shared }
  }

  function assertConfirmedVisible(snap) {
    assert.ok(snap.html.includes('일반 광고 긴 SNS 게시글 본문'))
    assert.ok(snap.html.includes('일반 광고 짧은 게시글'))
    assert.ok(snap.html.includes('일반 광고 랜딩 소개 문구'))
    assert.ok(snap.html.includes('blob:'), 'Web result image must render a Blob Object URL')
    assert.ok(snap.buttons.some(b => b.label === '긴 게시글 복사'))
    assert.ok(snap.buttons.some(b => b.label === '짧은 게시글 복사'))
    assert.ok(snap.buttons.some(b => b.label === '전체 문구 공유·복사'))
  }

  function assertConfirmedCompletelyRemoved(snap, label) {
    assert.equal(snap.html.includes('일반 광고 긴 SNS 게시글 본문'), false, `${label}: caption must be removed`)
    assert.equal(snap.html.includes('일반 광고 짧은 게시글'), false, `${label}: short_post must be removed`)
    assert.equal(snap.html.includes('일반 광고 랜딩 소개 문구'), false, `${label}: landing_intro must be removed`)
    assert.equal(snap.html.includes('blob:'), false, `${label}: blob image must be removed`)
    assert.equal(snap.buttons.some(b => b.label === '긴 게시글 복사'), false, `${label}: long copy button must be removed`)
    assert.equal(snap.buttons.some(b => b.label === '짧은 게시글 복사'), false, `${label}: short copy button must be removed`)
    assert.equal(snap.buttons.some(b => b.label === '전체 문구 공유·복사'), false, `${label}: share button must be removed`)
    assert.equal(snap.images.length, 0, `${label}: rendered images must be 0`)
    assert.equal(activeBlobUrls.size, 0, `${label}: all Blob Object URLs must be revoked`)
  }

  // 2A. Re-query returning 401, 403, and 404 MUST immediately wipe prior copy, images, copy/share buttons, and revoke all Object URLs!
  for (const status of [401, 403, 404]) {
    resultHandler = () => Response.json(buildResultPayload(2))
    assetHandler = (name) => new Response(new Uint8Array(192), { status: 200, headers: { 'Content-Type': CONTENT_TYPES[name] } })
    const h = createStatefulScreenHarness()
    h.render()
    await flushMicrotasks()
    const afterSubmit = h.render()
    const readBtn = afterSubmit.buttons.find(b => b.label === '확정 결과 조회')
    assert.ok(readBtn && !readBtn.disabled)
    readBtn.onPress()
    await flushMicrotasks()
    const loadedSnap = h.render()
    assertConfirmedVisible(loadedSnap)
    assert.equal(activeBlobUrls.size, 3)

    // Now re-query fails with 401/403/404
    resultHandler = () => Response.json({ error: { code: `HTTP_${status}`, fields: [] } }, { status })
    const requeryBtn = loadedSnap.buttons.find(b => b.label === '확정 결과 조회')
    requeryBtn.onPress()
    await flushMicrotasks()
    const afterDenied = h.render()
    assertConfirmedCompletelyRemoved(afterDenied, `re-query HTTP ${status}`)
    h.unmount()
    assert.equal(activeBlobUrls.size, 0)
  }

  // 2B. Status refresh (`상태·이벤트 다시 조회`) returning 401/403/404 MUST also wipe displayed confirmed results & Object URLs!
  resultHandler = () => Response.json(buildResultPayload(2))
  jobRefreshHandler = () => Response.json({ error: { code: 'FORBIDDEN', fields: [] } }, { status: 403 })
  {
    const h = createStatefulScreenHarness()
    h.render()
    await flushMicrotasks()
    const afterSubmit = h.render()
    afterSubmit.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks()
    const loadedSnap = h.render()
    assertConfirmedVisible(loadedSnap)
    assert.equal(activeBlobUrls.size, 3)

    loadedSnap.buttons.find(b => b.label === '상태·이벤트 다시 조회').onPress()
    await flushMicrotasks()
    const afterJob403 = h.render()
    assertConfirmedCompletelyRemoved(afterJob403, 'job refresh HTTP 403')
    h.unmount()
  }
  jobRefreshHandler = () => Response.json({ item: buildJobItem('processing') })

  // A newer confirmed revision appearing during image fetch removes the previous displayed result.
  {
    resultHandler = () => Response.json(buildResultPayload(2))
    const h = createStatefulScreenHarness()
    h.render()
    await flushMicrotasks()
    const afterSubmit = h.render()
    afterSubmit.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks()
    const loadedSnap = h.render()
    assertConfirmedVisible(loadedSnap)
    let recheckCount = 0
    resultHandler = () => Response.json(buildResultPayload(++recheckCount === 1 ? 2 : 3))
    loadedSnap.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks()
    assertConfirmedCompletelyRemoved(h.render(), 'revision drift')
    h.unmount()
    resultHandler = () => Response.json(buildResultPayload(2))
  }

  // 2C. Account switch, logout, permission revocation, screen blur -> wipe state, abort in-flight request, revoke Object URLs, AND block late response!
  const lifecycleScenarios = [
    { name: 'account switch', mutate: (s) => { s.account = { id: 'account-b', provider: 'kakao', displayName: '점주 B' } } },
    { name: 'logout', mutate: (s) => { s.account = null; s.authPhase = 'signed-out'; s.token = null } },
    { name: 'permission revocation', mutate: (s) => { s.hasOwnerAccess = false; s.backendOwnerStores = [] } },
    { name: 'screen blur', mutate: (s) => { s.focused = false } },
  ]

  for (const scenario of lifecycleScenarios) {
    resultHandler = () => Response.json(buildResultPayload(2))
    const h = createStatefulScreenHarness()
    h.render()
    await flushMicrotasks()
    const afterSubmit = h.render()
    afterSubmit.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks()
    const loadedSnap = h.render()
    assertConfirmedVisible(loadedSnap)
    assert.equal(activeBlobUrls.size, 3)

    // Start a slow in-flight re-query that will resolve LATE after the security transition!
    let capturedSignal = null
    const delayed = Promise.withResolvers()
    resultHandler = (_url, init) => {
      capturedSignal = init.signal
      return delayed.promise
    }
    loadedSnap.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks(2)
    assert.ok(capturedSignal, `${scenario.name}: expected in-flight signal`)
    assert.equal(capturedSignal.aborted, false)

    // Trigger account switch / logout / permission revocation / screen blur
    const admissionsBeforeTransition = admissionCount
    scenario.mutate(h.envState)
    const afterTransition = h.render()
    assert.equal(capturedSignal.aborted, true, `${scenario.name}: in-flight request must be aborted immediately`)
    assertConfirmedCompletelyRemoved(afterTransition, scenario.name)
    assert.equal(admissionCount, admissionsBeforeTransition, `${scenario.name}: security transition must not submit a new ad job`)

    // Now resolve the late response and ensure it is completely blocked and leaks 0 blob URLs!
    delayed.resolve(Response.json(buildResultPayload(2)))
    await flushMicrotasks()
    const afterLateResponse = h.render()
    assertConfirmedCompletelyRemoved(afterLateResponse, `${scenario.name} late response`)
    assert.equal(admissionCount, admissionsBeforeTransition, `${scenario.name}: late response must not submit a new ad job`)
    h.unmount()
    assert.equal(activeBlobUrls.size, 0)
  }

  // First render of a new account happens before passive effects cancel old requests.
  // The old result is hidden in that frame, and a response resolving in the gap starts no asset GET or admission POST.
  {
    resultHandler = () => Response.json(buildResultPayload(2))
    const h = createStatefulScreenHarness()
    h.render()
    await flushMicrotasks()
    const afterSubmit = h.render()
    afterSubmit.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks()
    const loadedSnap = h.render()
    assertConfirmedVisible(loadedSnap)

    const late = Promise.withResolvers()
    resultHandler = () => late.promise
    loadedSnap.buttons.find(b => b.label === '확정 결과 조회').onPress()
    await flushMicrotasks(2)
    const assetsBeforeSwitch = assetFetchHeaders.length
    const admissionsBeforeSwitch = admissionCount
    h.envState.account = { id: 'account-b', provider: 'kakao', displayName: '점주 B' }
    const firstFrame = h.render(false)
    assert.equal(firstFrame.html.includes('일반 광고 긴 SNS 게시글 본문'), false)
    assert.equal(firstFrame.buttons.some(b => b.label === '긴 게시글 복사'), false)
    assert.equal(firstFrame.images.length, 0)
    late.resolve(Response.json(buildResultPayload(2)))
    await flushMicrotasks()
    assert.equal(assetFetchHeaders.length, assetsBeforeSwitch)
    assert.equal(admissionCount, admissionsBeforeSwitch)
    h.render()
    assertConfirmedCompletelyRemoved(h.render(), 'first-frame account switch')
    h.unmount()
  }

  console.log(
    'general ad result security: Bearer Blob assets, MIME guard, revision drift, 401/403/404 wipe, first-frame account isolation, late-response cancellation and URL revocation passed',
  )
} finally {
  process.env = savedEnv
  globalThis.fetch = originalFetch
  URL.createObjectURL = originalCreateUrl
  URL.revokeObjectURL = originalRevokeUrl
  for (const url of activeBlobUrls) originalRevokeUrl(url)
}
