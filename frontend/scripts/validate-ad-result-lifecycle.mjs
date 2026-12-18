import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInThisContext } from 'node:vm'

import { parseOwnerAdResult, parseOptionalShortPost } from '../src/api/ownerAdResults.ts'
import { parseArchiveReview } from '../src/api/ownerArchiveReview.ts'
import { resolveAdLifecycleView } from '../src/features/ownerApi/adLifecycle.ts'
import { REVIEW_IMAGE_NAMES, REVIEW_IMAGES, REVIEW_JOB_ID, REVIEW_RESULT_PATH, REVIEW_STORE_ID } from '../src/features/ownerApi/archiveReviewTarget.ts'

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const storeId = '10000000-0000-4000-8000-000000000001'
const jobId = '40000000-0000-4000-8000-000000000001'
const menuId = '20000000-0000-4000-8000-000000000001'
const sessionId = '30000000-0000-4000-8000-000000000001'
const resultPath = `/owner/stores/${storeId}/ad-jobs/${jobId}/result`

const baseJob = (state = 'accepted') => ({
  id: jobId,
  storeId,
  state,
  version: 1,
  inputSnapshot: {
    schema_version: 1,
    store: { id: storeId, name: '시험 트럭', category_code: 'snack', category_name: '분식' },
    menus: [{ id: menuId, name: '붕어빵', price: 2000, currency: 'KRW', is_sold_out: false }],
    session: { id: sessionId, start_at: '2026-12-15T10:00:00+09:00', end_at: '2026-12-15T18:00:00+09:00', region_code: null, place_name: '서울광장', latitude: 37.5658, longitude: 126.978 },
    featured_menu_id: menuId,
    mood: null,
    promotion: null,
  },
  createdAt: '2026-12-15T01:00:00Z',
  updatedAt: '2026-12-15T01:01:00Z',
})

const baseAssets = {
  sns_final: { uri: `${resultPath}/assets/sns_final`, content_type: 'image/png' },
  app_thumbnail: { uri: `${resultPath}/assets/app_thumbnail`, content_type: 'image/jpeg' },
  landing_image: { uri: `${resultPath}/assets/landing_image`, content_type: 'image/png' },
}

const baseResultPayload = (overrides = {}) => ({
  item: {
    store_id: storeId,
    job_id: jobId,
    state: 'stored',
    stage: 'post',
    admission_state: 'processing',
    admission_version: 1,
    current_revision: 2,
    confirmed_revision: 2,
    workflow_state: 'stored',
    cancel_requested: false,
    reason_code: null,
    channels: [
      { channel: 'sns', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
      { channel: 'landing', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
    ],
    allowed_actions: [],
    confirmed_result: {
      revision: 2,
      instagram_caption: '긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.',
      short_post: '서울광장 바삭한 붕어빵, 오늘 저녁까지 운영해요!',
      landing_intro: '겨울밤 따뜻한 붕어빵 푸드트럭',
      hashtags: ['#트럭세권', '#서울광장', '#붕어빵'],
      assets: baseAssets,
    },
    ...overrides,
  },
})

// 1. short_post valid / null / omitted / blank / invalid types
assert.equal(parseOptionalShortPost('짧은 홍보 문구'), '짧은 홍보 문구')
assert.equal(parseOptionalShortPost(null), null)
assert.equal(parseOptionalShortPost(undefined), null)
assert.equal(parseOptionalShortPost(''), null)
assert.equal(parseOptionalShortPost('   \n\t  '), null)
for (const bad of [123, true, false, {}, ['text']]) {
  assert.throws(() => parseOptionalShortPost(bad), { kind: 'invalid-response' })
}

const withShort = parseOwnerAdResult(baseResultPayload(), storeId, jobId)
assert.equal(withShort.confirmedResult?.revision, 2)
assert.equal(withShort.confirmedResult?.caption, '긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.')
assert.equal(withShort.confirmedResult?.shortPost, '서울광장 바삭한 붕어빵, 오늘 저녁까지 운영해요!')
assert.notEqual(withShort.confirmedResult?.shortPost, withShort.confirmedResult?.caption)

// short_post: null => null (never copies instagram_caption)
const withNullShort = parseOwnerAdResult(baseResultPayload({
  confirmed_result: { ...baseResultPayload().item.confirmed_result, short_post: null },
}), storeId, jobId)
assert.equal(withNullShort.confirmedResult?.shortPost, null)
assert.equal(withNullShort.confirmedResult?.caption, '긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.')

// short_post omitted (transition payload) => null
const omittedConfirmed = { ...baseResultPayload().item.confirmed_result }
delete omittedConfirmed.short_post
const withOmittedShort = parseOwnerAdResult(baseResultPayload({ confirmed_result: omittedConfirmed }), storeId, jobId)
assert.equal(withOmittedShort.confirmedResult?.shortPost, null)

// short_post blank string => null
const withBlankShort = parseOwnerAdResult(baseResultPayload({
  confirmed_result: { ...baseResultPayload().item.confirmed_result, short_post: '   ' },
}), storeId, jobId)
assert.equal(withBlankShort.confirmedResult?.shortPost, null)

// short_post wrong types => invalid-response
for (const badShort of [42, true, { text: 'x' }, ['x']]) {
  assert.throws(() => parseOwnerAdResult(baseResultPayload({
    confirmed_result: { ...baseResultPayload().item.confirmed_result, short_post: badShort },
  }), storeId, jobId), { kind: 'invalid-response' })
}

// confirmed_result: null with confirmed_revision: null => OK; mismatched confirmed_revision => throws
const noConfirmed = parseOwnerAdResult(baseResultPayload({
  state: 'processing',
  stage: 'brief',
  confirmed_revision: null,
  confirmed_result: null,
}), storeId, jobId)
assert.equal(noConfirmed.confirmedResult, null)
assert.throws(() => parseOwnerAdResult(baseResultPayload({ confirmed_revision: 1, confirmed_result: null }), storeId, jobId), { kind: 'invalid-response' })
assert.throws(() => parseOwnerAdResult(baseResultPayload({
  confirmed_revision: 3,
  confirmed_result: { ...baseResultPayload().item.confirmed_result, revision: 2 },
}), storeId, jobId), { kind: 'invalid-response' })

// 2. Archive vs General result parser separation
assert.throws(() => parseOwnerAdResult(baseResultPayload({ mode: 'archive' }), storeId, jobId), { kind: 'invalid-response' })

const archivePayload = (extraConfirmed = {}) => ({
  item: {
    store_id: REVIEW_STORE_ID,
    job_id: REVIEW_JOB_ID,
    mode: 'archive',
    fixture_id: 'x024-bindae-pair',
    state: 'stored',
    publish_eligible: false,
    confirmed_revision: 1,
    confirmed_result: {
      revision: 1,
      instagram_caption: 'X-024 긴 게시글',
      short_post: null,
      landing_intro: 'X-024 랜딩 소개',
      hashtags: ['#X024'],
      assets: Object.fromEntries(REVIEW_IMAGE_NAMES.map(name => [name, {
        uri: `${REVIEW_RESULT_PATH}/assets/${name}`,
        content_type: REVIEW_IMAGES[name].contentType,
      }])),
      ...extraConfirmed,
    },
  },
})

const parsedArchive = parseArchiveReview(archivePayload())
assert.equal(parsedArchive?.revision, 1)
assert.equal(parsedArchive?.shortPost, null)
assert.throws(() => parseArchiveReview(archivePayload({ short_post: 999 })), { kind: 'invalid-response' })
assert.throws(() => parseArchiveReview({ item: { ...archivePayload().item, mode: 'live' } }), { kind: 'invalid-response' })

// 3. All 11 lifecycle states & allowed_actions button gating
// (a) 접수 대기
const waiting = resolveAdLifecycleView(baseJob('accepted'), parseOwnerAdResult(baseResultPayload({
  state: null, stage: null, admission_state: 'accepted', current_revision: null, confirmed_revision: null, confirmed_result: null, workflow_state: null, channels: [], allowed_actions: [],
}), storeId, jobId))
assert.equal(waiting.key, 'waiting')
assert.equal(waiting.label, '접수 대기')

// (b) 광고 생성 진행 (brief/post)
const generating = resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
  state: 'processing', stage: 'brief', workflow_state: 'running', confirmed_revision: null, confirmed_result: null, channels: [], allowed_actions: ['cancel'],
}), storeId, jobId))
assert.equal(generating.key, 'generating')
assert.equal(generating.actions.cancel.allowedByBackend, true)
assert.equal(generating.actions.cancel.endpointReady, false)
assert.equal(generating.actions.cancel.enabled, false)

// (c) 채널별 이미지 생성 및 저장 진행
const imaging = resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
  state: 'processing', stage: 'image', workflow_state: 'running', confirmed_revision: null, confirmed_result: null,
  channels: [
    { channel: 'sns', state: 'running', attempt: 1, reason_code: null, allowed_actions: [] },
    { channel: 'landing', state: 'queued', attempt: 1, reason_code: null, allowed_actions: [] },
  ],
  allowed_actions: ['cancel'],
}), storeId, jobId))
assert.equal(imaging.key, 'imaging')
assert.equal(imaging.channels.length, 2)
assert.equal(imaging.channels[0]?.stateLabel, '이미지 생성·저장 중')

// (d) 검수 보류
const held = resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
  state: 'held', stage: 'post', workflow_state: 'held', reason_code: 'REVIEW_REQUIRED', confirmed_revision: null, confirmed_result: null, channels: [], allowed_actions: [],
}), storeId, jobId))
assert.equal(held.key, 'held')
assert.equal(held.label, '검수 보류')
assert.match(held.reasonLabel ?? '', /검수/)

// (e) 부분 성공 + channel allowed_actions: ['retry']
const partial = resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
  state: 'partial', stage: 'image', workflow_state: 'partial', confirmed_revision: null, confirmed_result: null,
  channels: [
    { channel: 'sns', state: 'stored', attempt: 1, reason_code: null, allowed_actions: [] },
    { channel: 'landing', state: 'failed', attempt: 1, reason_code: 'CHANNEL_FAILED', allowed_actions: ['retry'] },
  ],
  allowed_actions: [],
}), storeId, jobId))
assert.equal(partial.key, 'partial')
assert.equal(partial.channels[0]?.retryControl.allowedByBackend, false)
assert.equal(partial.channels[1]?.retryControl.allowedByBackend, true)
assert.equal(partial.channels[1]?.retryControl.enabled, false) // endpoint not live yet

// (f) 생성 완료
const stored = resolveAdLifecycleView(baseJob('processing'), withShort)
assert.equal(stored.key, 'stored')
assert.equal(stored.label, '생성 완료')
assert.equal(stored.publish.key, 'not_prepared')
assert.equal(stored.publish.publishControl.enabled, false)

// (g) 실패
const failed = resolveAdLifecycleView(baseJob('failed'), parseOwnerAdResult(baseResultPayload({
  state: 'failed', stage: 'brief', admission_state: 'failed', workflow_state: 'failed', confirmed_revision: null, confirmed_result: null, channels: [], allowed_actions: ['regenerate'],
}), storeId, jobId))
assert.equal(failed.key, 'failed')
assert.equal(failed.isUnknown, false)
assert.equal(failed.actions.regenerate.allowedByBackend, true)
assert.equal(failed.actions.regenerate.enabled, false)

// (h) 취소
const cancelled = resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
  state: 'cancelled', stage: 'image', workflow_state: 'cancelled', cancel_requested: true, confirmed_revision: null, confirmed_result: null,
  channels: [{ channel: 'sns', state: 'cancelled', attempt: 1, reason_code: null, allowed_actions: [] }],
  allowed_actions: [],
}), storeId, jobId))
assert.equal(cancelled.key, 'cancelled')

// (i) 게시 준비 / 게시 완료 / 게시 결과 불명 (PR #88/#94 v1 boundary)
const preparedPublish = resolveAdLifecycleView(baseJob('processing'), withShort, 'prepared')
assert.equal(preparedPublish.publish.key, 'prepared')
assert.equal(preparedPublish.publish.label, '게시 준비')
assert.equal(preparedPublish.publish.publishControl.enabled, false)

const completedPublish = resolveAdLifecycleView(baseJob('processing'), withShort, 'published')
assert.equal(completedPublish.publish.key, 'published')
assert.equal(completedPublish.publish.label, '게시 완료')
assert.equal(completedPublish.publish.publishControl.allowedByBackend, false)

// 4. unknown state NEVER converted to failed & blocks duplicate submission, regeneration, retry, and SNS publish!
const unknownCases = [
  resolveAdLifecycleView(baseJob('needs_reconciliation'), null),
  resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
    state: 'unknown', stage: 'image', workflow_state: 'unknown', reason_code: 'RESULT_CONFIRMATION_PENDING',
    confirmed_revision: null, confirmed_result: null,
    channels: [{ channel: 'sns', state: 'unknown', attempt: 1, reason_code: 'RESULT_CONFIRMATION_PENDING', allowed_actions: ['retry'] }],
    allowed_actions: ['cancel', 'regenerate', 'publish'],
  }), storeId, jobId)),
  resolveAdLifecycleView(baseJob('processing'), parseOwnerAdResult(baseResultPayload({
    state: 'processing', stage: 'image', workflow_state: 'running', confirmed_revision: null, confirmed_result: null,
    channels: [
      { channel: 'sns', state: 'unknown', attempt: 1, reason_code: 'RESULT_CONFIRMATION_PENDING', allowed_actions: ['retry'] },
      { channel: 'landing', state: 'failed', attempt: 1, reason_code: 'CHANNEL_FAILED', allowed_actions: ['retry'] },
    ],
    allowed_actions: ['regenerate', 'publish'],
  }), storeId, jobId)),
  resolveAdLifecycleView(baseJob('processing'), withShort, 'unknown'),
]

for (const view of unknownCases) {
  assert.equal(view.isUnknown, true)
  assert.equal(view.blocksDuplicateExecution, true)
  assert.notEqual(view.key, 'failed', 'unknown must NEVER be downgraded to generic failed')
  assert.equal(view.actions.submitNew.allowedByBackend, false)
  assert.equal(view.actions.regenerate.allowedByBackend, false)
  assert.equal(view.publish.publishControl.allowedByBackend, false)
  assert.equal(view.publish.publishControl.enabled, false)
  for (const ch of view.channels) {
    assert.equal(ch.retryControl.allowedByBackend, false)
    assert.equal(ch.retryControl.enabled, false)
  }
}

// 5. Security boundary: zero LLM_SERVICE_TOKEN or server-to-server secrets in frontend/src
function walk(dir) {
  const out = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walk(full))
    else if (/\.(ts|tsx|js|cjs|mjs)$/.test(entry.name)) out.push(full)
  }
  return out
}
for (const file of walk(path.join(rootDir, 'src'))) {
  const content = fs.readFileSync(file, 'utf8')
  assert.equal(content.includes('LLM_SERVICE_TOKEN'), false, `Server token must never appear in frontend: ${file}`)
  assert.equal(content.includes('SUPABASE_SERVICE_ROLE'), false, `Service role key must never appear in frontend: ${file}`)
}

// Verify UI screens keep long & short post separate without copying caption into shortPost
const backendFlowUi = fs.readFileSync(path.join(rootDir, 'src/pages/owner/BackendAdFlowScreens.tsx'), 'utf8')
const archiveUi = fs.readFileSync(path.join(rootDir, 'src/pages/owner/OwnerArchiveReviewScreen.tsx'), 'utf8')
assert.ok(backendFlowUi.includes('긴 SNS 게시글'))
assert.ok(backendFlowUi.includes('짧은 SNS 게시글'))
assert.ok(backendFlowUi.includes('긴 게시글 복사'))
assert.ok(backendFlowUi.includes('짧은 게시글 복사'))
assert.ok(backendFlowUi.includes('disabled={!confirmed.shortPost}'))
assert.ok(archiveUi.includes('긴 SNS 게시글'))
assert.ok(archiveUi.includes('짧은 SNS 게시글'))
assert.ok(archiveUi.includes('disabled={!view.review.shortPost}'))

// 6. Synthetic BackendAdJobScreen rendering verification for PR #78 short_post (present, null, omitted)
const require = createRequire(import.meta.url)
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')
const clientMod = require('../src/api/client.ts')
const adFlowMod = require('../src/features/ownerApi/adFlow.ts')
const adLifecycleMod = require('../src/features/ownerApi/adLifecycle.ts')
const ownerAdResultsMod = require('../src/api/ownerAdResults.ts')
const ownerResultAssetsMod = require('../src/api/ownerResultAssets.ts')

function renderBackendAdJobWithSyntheticResult(syntheticResult) {
  let stateIndex = 0
  let refIndex = 0
  const copied = []
  const capturedButtons = []
  const origUseState = React.useState
  const mockedReact = {
    ...React,
    useState(initial) {
      const idx = stateIndex++
      if (idx === 3) return [syntheticResult, () => {}]
      if (idx === 9) return [syntheticResult?.confirmedResult?.revision ?? null, () => {}]
      return origUseState(initial)
    },
    useEffect() {},
    useRef(initial) {
      const idx = refIndex++
      if (idx === 8) return { current: 'frontend:ad:test:0001' }
      if (idx === 9) return { current: syntheticResult }
      return React.useRef(initial)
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
    '@react-navigation/native': { useIsFocused: () => true },
    'react-native': {
      Image: (p) => React.createElement('img', { alt: p.accessibilityLabel || '' }),
      Keyboard: { dismiss() {} },
      Modal: (p) => (p.visible ? React.createElement('div', null, p.children) : null),
      Platform: { OS: 'web' },
      Pressable: (p) => React.createElement('button', { 'aria-label': p.accessibilityLabel }, p.children),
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
    '../../api/client': clientMod,
    '../../api/ownerManagement': require('../src/api/ownerManagement.ts'),
    '../../components/AppCard': { AppCard: el('section') },
    '../../components/AppScreen': { AppScreen: (p) => React.createElement('main', null, p.title, p.children) },
    '../../components/Chip': { Chip: (p) => React.createElement('span', null, p.label) },
    '../../components/ConfirmModal': { ConfirmModal: (p) => (p.visible ? React.createElement('div', { 'data-confirm-modal': 'open' }, p.title, p.description ?? p.message) : null) },
    '../../components/FormField': { FormField: () => null },
    '../../components/StatusBadge': { StatusBadge: (p) => React.createElement('span', null, p.label) },
    '../../components/StatusView': { StatusView: (p) => React.createElement('div', null, p.title, p.description) },
    '../../features/ownerApi/adFlow': adFlowMod,
    '../../features/ownerApi/adLifecycle': adLifecycleMod,
    '../../features/ownerApi/sourceJpegPicker': require('../src/features/ownerApi/sourceJpegPicker.ts'),
    '../../api/ownerAdResults': ownerAdResultsMod,
    '../../api/ownerInstagram': require('../src/api/ownerInstagram.ts'),
    '../../api/ownerResultAssets': ownerResultAssetsMod,
    '../../hooks/useAppState': {
      useAppState: () => ({
        account: { id: 'synthetic-owner' },
        authPhase: 'authenticated',
        getAccessToken: async () => 'token',
        backendOwnerStores: [{ id: storeId, name: '시험 트럭', categoryCode: 'snack' }],
        hasOwnerAccess: true,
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
    throw new Error(`Unexpected require in BackendAdFlowScreens: ${spec}`)
  }, exportsObj)

  const html = renderToStaticMarkup(React.createElement(exportsObj.BackendAdJobScreen, {
    navigation: { navigate() {}, replace() {}, goBack() {} },
    route: { params: { backendSelection: { storeId, storeName: '시험 트럭', key: 'frontend:ad:test:0001', input: { menuIds: [menuId], featuredMenuId: menuId, sessionId, mood: null, promotion: null } } } },
  }))
  return { html, capturedButtons, copied }
}

const renderedPresent = renderBackendAdJobWithSyntheticResult(withShort)
assert.ok(renderedPresent.html.includes('긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.'))
assert.ok(renderedPresent.html.includes('서울광장 바삭한 붕어빵, 오늘 저녁까지 운영해요!'))
const longCopyBtn = renderedPresent.capturedButtons.find(b => b.label === '긴 게시글 복사')
const shortCopyBtn = renderedPresent.capturedButtons.find(b => b.label === '짧은 게시글 복사')
assert.equal(longCopyBtn?.disabled, false)
assert.equal(shortCopyBtn?.disabled, false)
await longCopyBtn.onPress()
await shortCopyBtn.onPress()
assert.deepEqual(renderedPresent.copied, [
  '긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.',
  '서울광장 바삭한 붕어빵, 오늘 저녁까지 운영해요!',
])

const renderedNull = renderBackendAdJobWithSyntheticResult(withNullShort)
assert.equal(renderedNull.html.split('긴 SNS 게시글 본문입니다. 오늘 서울광장에서 만나요.').length - 1, 1)
assert.ok(renderedNull.html.includes('미준비'))
assert.equal(renderedNull.capturedButtons.find(b => b.label === '긴 게시글 복사')?.disabled, false)
assert.equal(renderedNull.capturedButtons.find(b => b.label === '짧은 게시글 복사')?.disabled, true)

const renderedOmitted = renderBackendAdJobWithSyntheticResult(withOmittedShort)
assert.ok(renderedOmitted.html.includes('미준비'))
assert.equal(renderedOmitted.capturedButtons.find(b => b.label === '짧은 게시글 복사')?.disabled, true)

console.log('ad result & lifecycle validation: short_post DTO, synthetic screen rendering, Archive boundary, 11 lifecycle states, allowed_actions & unknown guard passed')
