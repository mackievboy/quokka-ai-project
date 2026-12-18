import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInThisContext } from 'node:vm'

import { ApiClientError } from '../src/api/client.ts'
import { normalizeOwnerAdJobInput, submitOwnerAdJob } from '../src/api/ownerAdJobs.ts'
import {
  classifyOwnerManagementError,
  createOwnerManagedMenu,
  createOwnerManagedSession,
  deleteOwnerManagedMenu,
  deleteOwnerManagedSession,
  deleteOwnerManagedStore,
  getOwnerManagedStore,
  listOwnerManagedMenus,
  listOwnerManagedSessions,
  listPublicCategories,
  listPublicRegions,
  OWNER_SOURCE_JPEG_MAX_BYTES,
  parseManagedMenuPage,
  parseManagedSessionPage,
  parseManagedStore,
  parseOwnerSourceAsset,
  patchOwnerManagedMenu,
  patchOwnerManagedSession,
  patchOwnerManagedStore,
  uploadOwnerSourceJpeg,
  validateRawJpegBytes,
} from '../src/api/ownerManagement.ts'
import {
  approveOwnerInstagram,
  canExplicitlyApproveInstagram,
  classifyOwnerInstagramError,
  formatInstagramIfMatchHeader,
  getOwnerInstagramStatus,
  parseOwnerInstagramPublication,
  prepareOwnerInstagram,
} from '../src/api/ownerSnsPublish.ts'
import {
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  readAndNormalizePickedPhoto,
  readAndValidatePickedJpeg,
} from '../src/features/ownerApi/sourceJpegPicker.ts'
import {
  computeNormalizedJpegDimensions,
  normalizePickedImageToJpeg,
  parseJpegDimensions,
  parseJpegExifOrientation,
  SOURCE_JPEG_MAX_BYTES,
  SOURCE_JPEG_MAX_EDGE,
  SOURCE_JPEG_MAX_PIXELS,
} from '../src/features/ownerApi/sourceJpegNormalizer.ts'
import {
  createExpoImageManipulatorAdapter,
  exifOrientationToManipulatorActions,
} from '../src/features/ownerApi/expoImageManipulatorAdapter.ts'

const require = createRequire(import.meta.url)
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const STORE_ID = '10000000-0000-4000-8000-000000000001'
const OTHER_STORE_ID = '10000000-0000-4000-8000-000000000002'
const MENU_ID = '20000000-0000-4000-8000-000000000001'
const SESSION_ID = '30000000-0000-4000-8000-000000000001'
const JOB_ID = '40000000-0000-4000-8000-000000000001'
const ASSET_ID = '50000000-0000-4000-8000-0000000000ab'
const PLAN_HASH = 'a'.repeat(64)
const IMAGE_SHA = 'b'.repeat(64)
const IDEMPOTENCY_KEY = 'frontend:pr115:test:0001'
const GATEWAY = 'https://gateway.pr114-115.example.invalid'
const TOKEN = 'synthetic.owner.token.pr114.pr115'

const VALID_JPEG = new Uint8Array([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0xFF, 0xD9])
const PNG_BYTES = new Uint8Array([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00])
const NON_IMAGE_BYTES = new Uint8Array([0x50, 0x4B, 0x03, 0x04, 0x14, 0x00])

const SAMPLE_STORE = {
  id: STORE_ID,
  name: '겨울 빈대떡 트럭',
  description: '따뜻한 겨울 감성 푸드트럭',
  category_code: 'korean',
  base_region_code: 'seoul-jung',
  thumbnail_asset_id: null,
  photo_asset_id: ASSET_ID,
  is_public: true,
  is_public_eligible: true,
  created_at: '2026-12-17T01:00:00Z',
  updated_at: '2026-12-17T02:00:00Z',
}

const SAMPLE_MENU = {
  id: MENU_ID,
  store_id: STORE_ID,
  name: '녹두 빈대떡',
  price: 6000,
  currency: 'KRW',
  is_selling: true,
  is_sold_out: false,
  is_public: true,
  display_order: 1,
  description: '겉바속촉 수제 빈대떡',
  is_featured: true,
  image_asset_id: ASSET_ID,
  ad_selectable: true,
  created_at: '2026-12-17T01:00:00Z',
  updated_at: '2026-12-17T02:00:00Z',
}

const SAMPLE_SESSION = {
  id: SESSION_ID,
  store_id: STORE_ID,
  start_at: '2026-12-18T02:00:00Z',
  end_at: '2026-12-18T09:00:00Z',
  early_end_at: null,
  status: 'confirmed',
  is_closed_all: false,
  is_public: true,
  region_code: 'seoul-jung',
  place_name: '서울광장 북측',
  latitude: 37.5665,
  longitude: 126.978,
  ad_selectable: true,
  created_at: '2026-12-17T01:00:00Z',
  updated_at: '2026-12-17T02:00:00Z',
}

const SAMPLE_ASSET = {
  id: ASSET_ID,
  store_id: STORE_ID,
  state: 'completed',
  content_type: 'image/jpeg',
  byte_length: VALID_JPEG.byteLength,
  width: 1024,
  height: 1024,
  sha256: IMAGE_SHA,
  created_at: '2026-12-17T01:00:00Z',
  updated_at: '2026-12-17T01:00:00Z',
}

const SAMPLE_PUBLICATION = (overrides = {}) => ({
  state: 'prepared',
  caption: '서버가 확정한 Instagram 게시 문구입니다.',
  plan_hash: PLAN_HASH,
  revision: 2,
  image_sha256: IMAGE_SHA,
  media_id: null,
  ...overrides,
})

async function flushMicrotasks(turns = 10) {
  for (let i = 0; i < turns; i += 1) {
    await new Promise(resolve => setImmediate(resolve))
  }
}

async function runApiLayerTests() {
  // 1. PR #115 Store / Menu / Session strict exactKeys parsers & HTTP verbs
  const parsedStore = parseManagedStore(SAMPLE_STORE, STORE_ID)
  assert.equal(parsedStore.id, STORE_ID)
  assert.equal(parsedStore.photoAssetId, ASSET_ID)
  assert.throws(() => parseManagedStore({ ...SAMPLE_STORE, extra: 1 }, STORE_ID), { kind: 'invalid-response' })
  assert.throws(() => parseManagedStore(SAMPLE_STORE, OTHER_STORE_ID), { kind: 'invalid-response' })

  const parsedMenus = parseManagedMenuPage({ items: [SAMPLE_MENU], next_after: null }, STORE_ID)
  assert.equal(parsedMenus.items[0].description, '겉바속촉 수제 빈대떡')
  assert.equal(parsedMenus.items[0].isFeatured, true)
  assert.equal(parsedMenus.items[0].imageAssetId, ASSET_ID)
  assert.throws(() => parseManagedMenuPage({ items: [{ ...SAMPLE_MENU, extra: true }], next_after: null }, STORE_ID), { kind: 'invalid-response' })
  assert.throws(() => parseManagedMenuPage({ items: [SAMPLE_MENU], next_after: null }, OTHER_STORE_ID), { kind: 'invalid-response' })

  const parsedSessions = parseManagedSessionPage({ items: [SAMPLE_SESSION], next_after: null }, STORE_ID)
  assert.equal(parsedSessions.items[0].regionCode, 'seoul-jung')
  assert.equal(parsedSessions.items[0].latitude, 37.5665)
  assert.throws(() => parseManagedSessionPage({ items: [{ ...SAMPLE_SESSION, latitude: 37.5, longitude: null }], next_after: null }, STORE_ID), { kind: 'invalid-response' })
  assert.throws(() => parseManagedSessionPage({ items: [{ ...SAMPLE_SESSION, extra: 1 }], next_after: null }, STORE_ID), { kind: 'invalid-response' })

  const parsedAsset = parseOwnerSourceAsset(SAMPLE_ASSET, STORE_ID)
  assert.equal(parsedAsset.sha256, IMAGE_SHA)
  assert.throws(() => parseOwnerSourceAsset({ ...SAMPLE_ASSET, content_type: 'image/png' }, STORE_ID), { kind: 'invalid-response' })
  assert.throws(() => parseOwnerSourceAsset({ ...SAMPLE_ASSET, sha256: 'bad' }, STORE_ID), { kind: 'invalid-response' })

  // Verify view=management, expected_updated_at, Idempotency-Key, and 204 DELETE
  const recorded = []
  const jsonRequester = async (reqPath, opts) => {
    recorded.push({ path: reqPath, method: opts.method, headers: opts.headers, body: opts.body })
    if (reqPath === `/owner/stores/${STORE_ID}` && opts.method === 'GET') return { status: 200, data: { item: SAMPLE_STORE } }
    if (reqPath === `/owner/stores/${STORE_ID}` && opts.method === 'PATCH') return { status: 200, data: { item: { ...SAMPLE_STORE, name: '수정 트럭' } } }
    if (reqPath.startsWith(`/owner/stores/${STORE_ID}/menus?view=management`)) return { status: 200, data: { items: [SAMPLE_MENU], next_after: null } }
    if (reqPath === `/owner/stores/${STORE_ID}/menus` && opts.method === 'POST') return { status: 201, data: { item: SAMPLE_MENU, replayed: false } }
    if (reqPath === `/owner/stores/${STORE_ID}/menus/${MENU_ID}` && opts.method === 'PATCH') return { status: 200, data: { item: SAMPLE_MENU } }
    if (reqPath.startsWith(`/owner/stores/${STORE_ID}/business-sessions?view=management`)) return { status: 200, data: { items: [SAMPLE_SESSION], next_after: null } }
    if (reqPath === `/owner/stores/${STORE_ID}/business-sessions` && opts.method === 'POST') return { status: 201, data: { item: SAMPLE_SESSION, replayed: false } }
    if (reqPath === `/owner/stores/${STORE_ID}/business-sessions/${SESSION_ID}` && opts.method === 'PATCH') return { status: 200, data: { item: SAMPLE_SESSION } }
    if (reqPath === `/owner/stores/${STORE_ID}/source-assets` && opts.method === 'POST') return { status: 201, data: { item: SAMPLE_ASSET, replayed: false } }
    throw new Error(`Unexpected json request: ${opts.method} ${reqPath}`)
  }
  const deleteCalls = []
  const noContentRequester = async (reqPath, opts) => {
    deleteCalls.push({ path: reqPath, method: opts.method })
    return { status: 204, data: undefined }
  }

  await getOwnerManagedStore(STORE_ID, TOKEN, jsonRequester)
  await patchOwnerManagedStore(STORE_ID, { name: '수정 트럭', expectedUpdatedAt: SAMPLE_STORE.updated_at }, TOKEN, jsonRequester)
  assert.equal(JSON.parse(recorded.at(-1).body).expected_updated_at, SAMPLE_STORE.updated_at)
  await deleteOwnerManagedStore(STORE_ID, TOKEN, noContentRequester)

  await listOwnerManagedMenus(STORE_ID, TOKEN, { limit: 20 }, jsonRequester)
  assert.match(recorded.at(-1).path, /view=management/)
  const createdMenu = await createOwnerManagedMenu(STORE_ID, { name: '녹두 빈대떡', price: 6000, isFeatured: true, imageAssetId: ASSET_ID }, IDEMPOTENCY_KEY, TOKEN, jsonRequester)
  assert.equal(createdMenu.status, 201)
  assert.equal(recorded.at(-1).headers['Idempotency-Key'], IDEMPOTENCY_KEY)
  await patchOwnerManagedMenu(STORE_ID, MENU_ID, { isSoldOut: true, expectedUpdatedAt: SAMPLE_MENU.updated_at }, TOKEN, jsonRequester)
  assert.equal('currency' in JSON.parse(recorded.at(-1).body), false)
  await deleteOwnerManagedMenu(STORE_ID, MENU_ID, TOKEN, noContentRequester)

  await listOwnerManagedSessions(STORE_ID, TOKEN, { limit: 20 }, jsonRequester)
  assert.match(recorded.at(-1).path, /view=management/)
  await createOwnerManagedSession(STORE_ID, { startAt: '2026-12-18T11:00:00+09:00', endAt: '2026-12-18T18:00:00+09:00', placeName: '서울광장 북측' }, IDEMPOTENCY_KEY, TOKEN, jsonRequester)
  await patchOwnerManagedSession(STORE_ID, SESSION_ID, { earlyEndAt: '2026-12-18T16:00:00+09:00', expectedUpdatedAt: SAMPLE_SESSION.updated_at }, TOKEN, jsonRequester)
  await deleteOwnerManagedSession(STORE_ID, SESSION_ID, TOKEN, noContentRequester)
  assert.equal(deleteCalls.length, 3)

  // Public categories & regions
  const cats = await listPublicCategories({ limit: 10 }, async (p) => {
    assert.equal(p, '/categories?limit=10')
    return { items: [{ code: 'korean', name: '한식' }], next_after: null }
  })
  assert.equal(cats.items[0].code, 'korean')
  const regs = await listPublicRegions({ limit: 10 }, async (p) => {
    assert.equal(p, '/regions?limit=10')
    return { items: [{ code: 'seoul-jung', name: '서울 중구', level: 'sigungu', parent_code: 'seoul' }], next_after: null }
  })
  assert.equal(regs.items[0].level, 'sigungu')

  // 2. Raw JPEG validation (rejects PNG, >10MiB, empty, non-JPEG BEFORE network!)
  assert.equal(validateRawJpegBytes(VALID_JPEG, 'image/jpeg').ok, true)
  const pngCheck = validateRawJpegBytes(PNG_BYTES, 'image/png')
  assert.equal(pngCheck.ok, false)
  assert.equal(pngCheck.code, 'PNG_UNSUPPORTED')
  assert.equal(validateRawJpegBytes(PNG_BYTES, 'image/jpeg').code, 'PNG_UNSUPPORTED') // magic bytes catch spoofed mime!
  assert.equal(validateRawJpegBytes(NON_IMAGE_BYTES, 'image/jpeg').code, 'NOT_JPEG')
  assert.equal(validateRawJpegBytes(new Uint8Array(0)).code, 'EMPTY')
  assert.equal(validateRawJpegBytes(new Uint8Array(OWNER_SOURCE_JPEG_MAX_BYTES + 1)).code, 'TOO_LARGE')

  let networkCalledForBadUpload = false
  await assert.rejects(
    uploadOwnerSourceJpeg(STORE_ID, PNG_BYTES, IDEMPOTENCY_KEY, TOKEN, { mimeHint: 'image/png' }, async () => {
      networkCalledForBadUpload = true
      throw new Error('should not call network')
    }),
    err => err instanceof ApiClientError && err.status === 415 && err.backendCode === 'PNG_UNSUPPORTED',
  )
  assert.equal(networkCalledForBadUpload, false, 'PNG must be blocked locally before network')

  const pickedPng = await readAndValidatePickedJpeg('file://test.png', 'image/png', async () => PNG_BYTES)
  assert.equal(pickedPng.ok, false)
  assert.equal(pickedPng.code, 'PNG_UNSUPPORTED')

  const uploaded = await uploadOwnerSourceJpeg(STORE_ID, VALID_JPEG, IDEMPOTENCY_KEY, TOKEN, { mimeHint: 'image/jpeg' }, jsonRequester)
  assert.equal(uploaded.status, 201)
  assert.equal(uploaded.item.id, ASSET_ID)
  assert.equal(recorded.at(-1).headers['Content-Type'], 'image/jpeg')
  assert.equal(recorded.at(-1).headers['Idempotency-Key'], IDEMPOTENCY_KEY)

  // 3. source_asset_id connected into POST /owner/stores/{store_id}/ad-jobs
  const normalizedWithoutAsset = normalizeOwnerAdJobInput({
    menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, mood: '따뜻한 겨울', promotion: null,
  })
  assert.equal('source_asset_id' in normalizedWithoutAsset, false, 'omitted sourceAssetId stays omitted for backward compatibility')
  const normalizedWithAsset = normalizeOwnerAdJobInput({
    menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, sourceAssetId: ASSET_ID, mood: '따뜻한 겨울', promotion: null,
  })
  assert.equal(normalizedWithAsset.source_asset_id, ASSET_ID)
  assert.throws(() => normalizeOwnerAdJobInput({
    menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, sourceAssetId: ASSET_ID.toUpperCase(), mood: null, promotion: null,
  }), TypeError)

  let capturedAdSubmitBody = null
  await submitOwnerAdJob(
    STORE_ID,
    { menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, sourceAssetId: ASSET_ID, mood: '따뜻한 겨울', promotion: '할인' },
    IDEMPOTENCY_KEY,
    TOKEN,
    async (_p, opts) => {
      capturedAdSubmitBody = JSON.parse(opts.body)
      return {
        status: 202,
        data: {
          replayed: false,
          item: {
            id: JOB_ID,
            store_id: STORE_ID,
            source_asset_id: ASSET_ID,
            state: 'accepted',
            version: 0,
            input_snapshot: {
              schema_version: 1,
              store: { id: STORE_ID, name: '겨울 빈대떡 트럭', category_code: 'korean', category_name: '한식' },
              menus: [{ id: MENU_ID, name: '녹두 빈대떡', price: 6000, currency: 'KRW', is_sold_out: false }],
              session: { id: SESSION_ID, start_at: SAMPLE_SESSION.start_at, end_at: SAMPLE_SESSION.end_at, region_code: 'seoul-jung', place_name: '서울광장 북측', latitude: 37.5665, longitude: 126.978 },
              featured_menu_id: MENU_ID,
              mood: '따뜻한 겨울',
              promotion: '할인',
            },
            created_at: '2026-12-17T01:00:00Z',
            updated_at: '2026-12-17T01:00:00Z',
          },
        },
      }
    },
  )
  assert.equal(capturedAdSubmitBody.source_asset_id, ASSET_ID)

  // 4. Error classification: 401/403/404/409/503 strictly separated
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 401), '매장').kind, 'auth')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 403), '매장').kind, 'forbidden')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 404), '매장').kind, 'not-found')
  const conflictVer = classifyOwnerManagementError(new ApiClientError('x', 'http', 409, 'VERSION_CONFLICT'), '매장')
  assert.equal(conflictVer.kind, 'conflict')
  assert.match(conflictVer.message, /먼저 변경/)
  const conflictOverlap = classifyOwnerManagementError(new ApiClientError('x', 'http', 409, 'SESSION_OVERLAP'), '일정')
  assert.equal(conflictOverlap.kind, 'conflict')
  assert.match(conflictOverlap.message, /겹칩니다/)
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 503), '매장').kind, 'unavailable')

  // 5. PR #114 Instagram API: strict If-Match: "<64-hex>" & parser & error classification
  assert.equal(formatInstagramIfMatchHeader(PLAN_HASH), `"${PLAN_HASH}"`)
  for (const badHash of ['', 'abc', PLAN_HASH.toUpperCase(), `"${PLAN_HASH}"`, 'g'.repeat(64)]) {
    assert.throws(() => formatInstagramIfMatchHeader(badHash), TypeError)
  }

  let approveNetworkCalled = false
  await assert.rejects(
    approveOwnerInstagram(STORE_ID, JOB_ID, 'not-a-64-hex', TOKEN, async () => {
      approveNetworkCalled = true
      throw new Error('should not call')
    }),
    TypeError,
  )
  assert.equal(approveNetworkCalled, false)

  const parsedPub = parseOwnerInstagramPublication(SAMPLE_PUBLICATION())
  assert.equal(parsedPub.state, 'prepared')
  assert.equal(canExplicitlyApproveInstagram(parsedPub), true)
  assert.equal(canExplicitlyApproveInstagram(parseOwnerInstagramPublication(SAMPLE_PUBLICATION({ state: 'unknown' }))), false)
  assert.equal(canExplicitlyApproveInstagram(parseOwnerInstagramPublication(SAMPLE_PUBLICATION({ state: 'sending' }))), false)
  assert.equal(canExplicitlyApproveInstagram(parseOwnerInstagramPublication(SAMPLE_PUBLICATION({ state: 'published', media_id: '123456' }))), false)
  assert.throws(() => parseOwnerInstagramPublication({ ...SAMPLE_PUBLICATION(), extra: 1 }), { kind: 'invalid-response' })
  assert.throws(() => parseOwnerInstagramPublication(SAMPLE_PUBLICATION({ plan_hash: 'bad' })), { kind: 'invalid-response' })
  assert.throws(() => parseOwnerInstagramPublication(SAMPLE_PUBLICATION({ media_id: 'not-digits' })), { kind: 'invalid-response' })

  const igCalls = []
  const igRequester = async (reqPath, opts) => {
    igCalls.push({ path: reqPath, method: opts.method, headers: opts.headers, body: opts.body })
    if (reqPath.endsWith('/instagram/prepare')) return { status: 200, data: SAMPLE_PUBLICATION() }
    if (reqPath.endsWith('/instagram/approve')) {
      assert.equal(opts.headers?.['If-Match'], `"${PLAN_HASH}"`)
      assert.equal(opts.body, undefined, 'approve must NEVER send client caption/account/image body')
      return { status: 200, data: SAMPLE_PUBLICATION({ state: 'published', media_id: '987654321' }) }
    }
    if (reqPath.endsWith('/instagram')) return { status: 200, data: SAMPLE_PUBLICATION() }
    throw new Error(`Unexpected IG path: ${reqPath}`)
  }
  await prepareOwnerInstagram(STORE_ID, JOB_ID, TOKEN, igRequester)
  await getOwnerInstagramStatus(STORE_ID, JOB_ID, TOKEN, igRequester)
  const approved = await approveOwnerInstagram(STORE_ID, JOB_ID, PLAN_HASH, TOKEN, igRequester)
  assert.equal(approved.state, 'published')
  assert.equal(approved.mediaId, '987654321')
  assert.deepEqual(igCalls.map(c => `${c.method} ${c.path}`), [
    `POST /owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/instagram/prepare`,
    `GET /owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/instagram`,
    `POST /owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/instagram/approve`,
  ])

  assert.equal(classifyOwnerInstagramError(new ApiClientError('x', 'http', 401)).kind, 'auth')
  assert.equal(classifyOwnerInstagramError(new ApiClientError('x', 'http', 403)).kind, 'forbidden')
  assert.equal(classifyOwnerInstagramError(new ApiClientError('x', 'http', 404, 'PUBLICATION_NOT_FOUND')).kind, 'not-found')
  const pending409 = classifyOwnerInstagramError(new ApiClientError('x', 'http', 409, 'PUBLICATION_CONFIRMATION_PENDING'))
  assert.equal(pending409.kind, 'confirmation-pending')
  assert.equal(pending409.blocksRepublish, true)
  assert.equal(classifyOwnerInstagramError(new ApiClientError('x', 'http', 409, 'INPUT_CHANGED')).kind, 'input-changed')
  assert.equal(classifyOwnerInstagramError(new ApiClientError('x', 'http', 503, 'PUBLICATION_UNAVAILABLE')).kind, 'unavailable')
}

async function runInstagramComponentE2E() {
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
    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY

    // Preview controller cleanup test
    const preview = createSourceAssetPreviewController(true, async () => new Blob([VALID_JPEG], { type: 'image/jpeg' }))
    const u1 = await preview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.ok(u1 && u1.startsWith('blob:'))
    assert.equal(activeBlobUrls.size, 1)
    const u2 = await preview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.ok(u2 && u2 !== u1)
    assert.equal(activeBlobUrls.size, 1, 'Replacing preview must revoke previous Object URL')
    preview.clear()
    assert.equal(activeBlobUrls.size, 0, 'clear() must revoke active Object URL')

    // Stateful OwnerInstagramPublishSection E2E
    const states = []
    const refs = []
    const effects = []
    let hookIndex = 0
    let refIndex = 0
    let effectIndex = 0
    let capturedButtons = []
    let capturedModal = null
    let authExpiredCount = 0

    const propsState = {
      storeId: STORE_ID,
      jobId: JOB_ID,
      accountId: 'owner-a',
      hasStoreAccess: true,
      focused: true,
      confirmedRevision: 2,
      isJobUnknown: false,
      token: TOKEN,
    }

    const mockedReact = {
      ...React,
      useState(initial) {
        const idx = hookIndex++
        if (idx >= states.length) states.push(typeof initial === 'function' ? initial() : initial)
        const setState = (next) => { states[idx] = typeof next === 'function' ? next(states[idx]) : next }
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
      'react-native': { StyleSheet: { create: s => s }, Text: el('span'), View: el('div') },
      '../../api/ownerSnsPublish': require('../src/api/ownerSnsPublish.ts'),
      '../AppButton': {
        AppButton: (p) => {
          capturedButtons.push({ label: p.label, disabled: Boolean(p.disabled), onPress: p.onPress })
          return React.createElement('button', { disabled: Boolean(p.disabled) }, p.label)
        },
      },
      '../AppCard': { AppCard: el('section') },
      '../ConfirmModal': {
        ConfirmModal: (p) => {
          if (p.visible) capturedModal = { title: p.title, description: p.description, onConfirm: p.onConfirm, onCancel: p.onCancel }
          return p.visible ? React.createElement('div', { 'data-confirm-modal': 'open' }, p.title, ' ', p.description) : null
        },
      },
      '../StatusBadge': { StatusBadge: (p) => React.createElement('span', { 'data-badge': p.tone }, p.label) },
      '../StatusView': {
        StatusView: (p) => {
          if (p.actionLabel && p.onAction) capturedButtons.push({ label: p.actionLabel, disabled: false, onPress: p.onAction })
          return React.createElement('div', { 'data-status': p.tone }, p.title, ' ', p.description)
        },
      },
      '../../styles/theme': {
        colors: { brown: '#000', brownSoft: '#666', danger: '#f00', green: '#090', surface: '#eee', line: '#ddd' },
        radius: { sm: 4 },
        spacing: { xs: 4, sm: 8, md: 12 },
      },
    }

    const filename = path.join(rootDir, 'src/components/owner/OwnerInstagramPublishSection.tsx')
    const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
    }).outputText
    const exportsObj = {}
    runInThisContext(`(function(require, exports) {${compiled}\n})`, { filename })((spec) => {
      if (Object.hasOwn(stubs, spec)) return stubs[spec]
      throw new Error(`Unexpected require in OwnerInstagramPublishSection: ${spec}`)
    }, exportsObj)

    const fetchLog = []
    let statusResponse = () => Response.json({ error: { code: 'PUBLICATION_NOT_FOUND' } }, { status: 404 })
    let prepareResponse = () => Response.json(SAMPLE_PUBLICATION())
    let approveResponse = (_url, init) => {
      assert.equal(init.headers?.['If-Match'], `"${PLAN_HASH}"`, 'Approve request must send exact If-Match: "<64-hex>"')
      return Response.json(SAMPLE_PUBLICATION({ state: 'published', media_id: '777888999' }))
    }

    globalThis.fetch = async (target, init = {}) => {
      const url = new URL(target)
      const method = (init.method ?? 'GET').toUpperCase()
      fetchLog.push({ method, path: url.pathname, ifMatch: init.headers?.['If-Match'], signal: init.signal })
      if (url.pathname.endsWith('/instagram/prepare') && method === 'POST') return prepareResponse(url, init)
      if (url.pathname.endsWith('/instagram/approve') && method === 'POST') return approveResponse(url, init)
      if (url.pathname.endsWith('/instagram') && method === 'GET') return statusResponse(url, init)
      throw new Error(`Unexpected fetch: ${method} ${url.pathname}`)
    }

    const render = () => {
      hookIndex = 0; refIndex = 0; effectIndex = 0; capturedButtons = []; capturedModal = null
      const html = renderToStaticMarkup(React.createElement(exportsObj.OwnerInstagramPublishSection, {
        ...propsState,
        getAccessToken: async () => propsState.token,
        onAuthExpired: () => { authExpiredCount += 1 },
      }))
      for (const eff of effects) {
        if (eff.pending) {
          eff.pending = false
          if (typeof eff.cleanup === 'function') eff.cleanup()
          eff.cleanup = eff.fn()
        }
      }
      return { html, buttons: [...capturedButtons], modal: capturedModal }
    }

    // A. Mount issues ZERO automatic prepare or approve calls!
    const initial = render()
    await flushMicrotasks()
    assert.equal(fetchLog.length, 0, 'Mount must NEVER auto-prepare or auto-approve Instagram')
    assert.ok(initial.html.includes('정상 초기 상태'))
    assert.equal(initial.buttons.find(b => b.label === 'Instagram 게시 명시적 승인')?.disabled, true)

    // B. Status lookup returns 404 PUBLICATION_NOT_FOUND (distinct from 401/403/409/503)
    initial.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks()
    const after404 = render()
    assert.ok(after404.html.includes('404'))
    assert.equal(after404.buttons.find(b => b.label === 'Instagram 게시 준비')?.disabled, false)
    assert.equal(after404.buttons.find(b => b.label === 'Instagram 게시 명시적 승인')?.disabled, true)

    // C. Explicit prepare -> prepared state -> still NO auto-approve!
    after404.buttons.find(b => b.label === 'Instagram 게시 준비').onPress()
    await flushMicrotasks()
    const afterPrepare = render()
    assert.equal(fetchLog.filter(f => f.path.endsWith('/approve')).length, 0, 'Prepare must NEVER auto-approve!')
    assert.ok(afterPrepare.html.includes('서버가 확정한 Instagram 게시 문구입니다.'))
    const approveBtn = afterPrepare.buttons.find(b => b.label === 'Instagram 게시 명시적 승인')
    assert.ok(approveBtn && !approveBtn.disabled)

    // D. Clicking approve opens ConfirmModal first (still 0 approve HTTP requests!)
    approveBtn.onPress()
    const withModal = render()
    assert.ok(withModal.modal, 'Explicit approval must require ConfirmModal confirmation')
    assert.equal(fetchLog.filter(f => f.path.endsWith('/approve')).length, 0)

    // E. Confirming modal sends POST /approve with exact If-Match: "<64-hex>" -> published -> blocks re-publish!
    withModal.modal.onConfirm()
    await flushMicrotasks()
    const afterPublish = render()
    const approveCalls = fetchLog.filter(f => f.path.endsWith('/approve'))
    assert.equal(approveCalls.length, 1)
    assert.equal(approveCalls[0].ifMatch, `"${PLAN_HASH}"`)
    assert.ok(afterPublish.html.includes('777888999'))
    assert.equal(afterPublish.buttons.find(b => b.label === 'Instagram 게시 준비')?.disabled, true)
    assert.equal(afterPublish.buttons.find(b => b.label === '게시 완료 (중복 게시 차단)')?.disabled, true)

    // F. 409 PUBLICATION_CONFIRMATION_PENDING blocks approve & prepare (NO auto-republish!)
    propsState.jobId = '40000000-0000-4000-8000-000000000009'
    const resetSnap = render()
    assert.equal(resetSnap.html.includes('777888999'), false, 'Job switch must immediately clear previous media_id')
    statusResponse = () => Response.json({ error: { code: 'PUBLICATION_CONFIRMATION_PENDING' } }, { status: 409 })
    resetSnap.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks()
    const after409 = render()
    assert.ok(after409.html.includes('409'))
    assert.equal(after409.buttons.find(b => b.label === 'Instagram 게시 준비')?.disabled, true)
    assert.equal(after409.buttons.find(b => b.label === '자동 재게시·승인 차단됨')?.disabled, true)

    // G. Account switch aborts in-flight Instagram request, drops late response, and clears state!
    const delayed = Promise.withResolvers()
    let capturedSignal = null
    statusResponse = (_u, init) => { capturedSignal = init.signal; return delayed.promise }
    after409.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks(2)
    assert.ok(capturedSignal && capturedSignal.aborted === false)
    propsState.accountId = 'owner-b'
    render()
    assert.equal(capturedSignal.aborted, true, 'Account switch must abort in-flight Instagram request')
    delayed.resolve(Response.json(SAMPLE_PUBLICATION({ caption: '이전 계정 비밀 문구' })))
    await flushMicrotasks()
    const afterLate = render()
    assert.equal(afterLate.html.includes('이전 계정 비밀 문구'), false, 'Late response from previous account must be dropped')

    // H. 401/403/503 distinction
    statusResponse = () => Response.json({ error: { code: 'AUTHENTICATION_REQUIRED' } }, { status: 401 })
    afterLate.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks()
    const after401 = render()
    assert.ok(after401.html.includes('401'))

    statusResponse = () => Response.json({ error: { code: 'FORBIDDEN' } }, { status: 403 })
    after401.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks()
    const after403 = render()
    assert.ok(after403.html.includes('403'))

    statusResponse = () => Response.json({ error: { code: 'PUBLICATION_UNAVAILABLE' } }, { status: 503 })
    after403.buttons.find(b => b.label === 'Instagram 상태 조회').onPress()
    await flushMicrotasks()
    const after503 = render()
    assert.ok(after503.html.includes('503'))
    assert.equal(authExpiredCount, 0) // 401 from server shows re-login CTA without unrequested redirect
  } finally {
    process.env = savedEnv
    globalThis.fetch = originalFetch
    URL.createObjectURL = originalCreateUrl
    URL.revokeObjectURL = originalRevokeUrl
    for (const url of activeBlobUrls) originalRevokeUrl(url)
  }
}

function runSourceBoundaryChecks() {
  const read = (rel) => fs.readFileSync(path.join(rootDir, rel), 'utf8')
  // Real API screens vs Mock preview screens distinction
  const backendMgmt = read('src/pages/owner/BackendOwnerManagementScreens.tsx')
  const appTsx = read('App.tsx')
  const igSection = read('src/components/owner/OwnerInstagramPublishSection.tsx')
  const backendAdFlow = read('src/pages/owner/BackendAdFlowScreens.tsx')

  assert.ok(backendMgmt.includes('실제 Backend API 연동'))
  assert.ok(backendMgmt.includes('expectedUpdatedAt'))
  assert.ok(appTsx.includes('BackendStoreManagement'))
  assert.ok(appTsx.includes('BackendMenuManagement'))
  assert.ok(appTsx.includes('BackendScheduleManagement'))
  assert.ok(appTsx.includes('실제 Backend API 연동 모드 (Mock 미리보기와 분리)'))
  assert.ok(igSection.includes('If-Match'))
  assert.ok(igSection.includes('Instagram 게시 명시적 승인'))
  assert.ok(backendAdFlow.includes('createPreparedJpegUploadAttempt'))
  assert.ok(backendAdFlow.includes('readAndNormalizePickedPhoto'))
  assert.ok(backendAdFlow.includes('OwnerInstagramPublishSection'))
  // All 4 copy fields present with individual copy controls
  for (const label of ['긴 SNS 게시글', '짧은 SNS 게시글', '해시태그', '랜딩 페이지 소개', '긴 게시글 복사', '짧은 게시글 복사', '해시태그 복사', '랜딩 소개 복사']) {
    assert.ok(backendAdFlow.includes(label), `Missing copy section/control: ${label}`)
  }

  // Mock preview screens remain clearly marked as preview (never pretending to be real API)
  assert.ok(read('src/pages/owner/TruckManagementScreen.tsx').includes('개발용 매장 미리보기입니다'))
  assert.ok(read('src/pages/owner/MenuManagementScreen.tsx').includes('개발용 메뉴 미리보기입니다'))
  assert.ok(read('src/pages/owner/ScheduleManagementScreen.tsx').includes('개발용 일정 미리보기입니다'))
}

function buildSyntheticJpeg(width, height, orientation = 1, padBytes = 0, littleEndian = true) {
  const chunks = []
  chunks.push(new Uint8Array([0xFF, 0xD8])) // SOI
  if (orientation !== null) {
    // APP1 EXIF with 1 IFD0 entry for tag 0x0112 (Orientation)
    const app1 = new Uint8Array(2 + 2 + 6 + 8 + 2 + 12 + 4)
    const v = new DataView(app1.buffer)
    app1[0] = 0xFF; app1[1] = 0xE1
    v.setUint16(2, app1.byteLength - 2, false)
    // "Exif\0\0"
    app1.set([0x45, 0x78, 0x69, 0x66, 0x00, 0x00], 4)
    const tiff = 10
    v.setUint16(tiff, littleEndian ? 0x4949 : 0x4D4D, false)
    v.setUint16(tiff + 2, 42, littleEndian)
    v.setUint32(tiff + 4, 8, littleEndian)
    v.setUint16(tiff + 8, 1, littleEndian)
    v.setUint16(tiff + 10, 0x0112, littleEndian)
    v.setUint16(tiff + 12, 3, littleEndian) // SHORT
    v.setUint32(tiff + 14, 1, littleEndian)
    v.setUint16(tiff + 18, orientation, littleEndian)
    v.setUint32(tiff + 22, 0, littleEndian)
    chunks.push(app1)
  }
  // SOF0 marker with exact width & height
  const sof0 = new Uint8Array(2 + 2 + 1 + 2 + 2 + 1 + 3)
  const sv = new DataView(sof0.buffer)
  sof0[0] = 0xFF; sof0[1] = 0xC0
  sv.setUint16(2, sof0.byteLength - 2, false)
  sof0[4] = 8
  sv.setUint16(5, height, false)
  sv.setUint16(7, width, false)
  sof0[9] = 1; sof0[10] = 1; sof0[11] = 0x11; sof0[12] = 0
  chunks.push(sof0)
  if (padBytes > 0) {
    // COM marker padding to test byte-budget boundaries
    let rem = padBytes
    while (rem > 0) {
      const segData = Math.min(rem, 60000)
      const com = new Uint8Array(4 + segData)
      const cv = new DataView(com.buffer)
      com[0] = 0xFF; com[1] = 0xFE
      cv.setUint16(2, segData + 2, false)
      chunks.push(com)
      rem -= segData
    }
  }
  chunks.push(new Uint8Array([0xFF, 0xD9])) // EOI
  const total = chunks.reduce((acc, c) => acc + c.byteLength, 0)
  const out = new Uint8Array(total)
  let off = 0
  for (const c of chunks) { out.set(c, off); off += c.byteLength }
  return out
}

async function runNormalizationAndRetryReuseTests() {
  // 1. EXIF Orientation parser (LE & BE) + SOF0 dimension parser
  const leRot6 = buildSyntheticJpeg(4032, 3024, 6, 0, true)
  const beRot8 = buildSyntheticJpeg(1600, 1200, 8, 0, false)
  assert.equal(parseJpegExifOrientation(leRot6), 6)
  assert.equal(parseJpegExifOrientation(beRot8), 8)
  assert.deepEqual(parseJpegDimensions(leRot6), { width: 4032, height: 3024 })
  assert.deepEqual(parseJpegDimensions(beRot8), { width: 1600, height: 1200 })

  // 2. Aspect ratio, NO UPSCALE, <= 4096px max edge, <= 12MP total pixels
  const small = computeNormalizedJpegDimensions(800, 600, 1)
  assert.equal(small.targetWidth, 800)
  assert.equal(small.targetHeight, 600)
  assert.equal(small.wasResized, false, 'Small image must NEVER upscale')

  const smallRot6 = computeNormalizedJpegDimensions(600, 800, 6)
  assert.equal(smallRot6.orientedWidth, 800)
  assert.equal(smallRot6.orientedHeight, 600)
  assert.equal(smallRot6.targetWidth, 800)
  assert.equal(smallRot6.targetHeight, 600)
  assert.equal(smallRot6.wasResized, false)

  const pano = computeNormalizedJpegDimensions(6000, 1500, 1)
  assert.equal(pano.targetWidth, SOURCE_JPEG_MAX_EDGE)
  assert.equal(pano.targetHeight, 1024)
  assert.ok(pano.targetWidth * pano.targetHeight <= SOURCE_JPEG_MAX_PIXELS)

  const bigSquare = computeNormalizedJpegDimensions(4000, 4000, 1)
  assert.ok(bigSquare.targetWidth <= SOURCE_JPEG_MAX_EDGE && bigSquare.targetHeight <= SOURCE_JPEG_MAX_EDGE)
  assert.ok(bigSquare.targetWidth * bigSquare.targetHeight <= SOURCE_JPEG_MAX_PIXELS)
  assert.equal(bigSquare.targetWidth, bigSquare.targetHeight, 'Aspect ratio must be preserved')

  const bigRot6 = computeNormalizedJpegDimensions(6000, 4000, 6)
  assert.equal(bigRot6.orientedWidth, 4000)
  assert.equal(bigRot6.orientedHeight, 6000)
  assert.equal(bigRot6.targetHeight, SOURCE_JPEG_MAX_EDGE)
  assert.ok(bigRot6.targetWidth <= SOURCE_JPEG_MAX_EDGE)
  assert.ok(bigRot6.targetWidth * bigRot6.targetHeight <= SOURCE_JPEG_MAX_PIXELS)
  assert.ok(Math.abs((bigRot6.targetWidth / bigRot6.targetHeight) - (4000 / 6000)) < 0.002)

  // 3. Quality ladder enforces <= 10MiB & EXIF orientation baked upright (orientation=1)
  const encodeCalls = []
  const ladderAdapter = {
    async inspect(bytes) {
      const dims = parseJpegDimensions(bytes)
      return { width: dims.width, height: dims.height, orientation: parseJpegExifOrientation(bytes) }
    },
    async encodeJpeg(input) {
      encodeCalls.push(input)
      // Simulate >10MiB at high quality, <=10MiB at quality <= 0.78
      const pad = input.quality > 0.8 ? SOURCE_JPEG_MAX_BYTES + 1024 : 512
      return buildSyntheticJpeg(input.targetWidth, input.targetHeight, 1, pad)
    },
  }
  const normalized = await normalizePickedImageToJpeg(leRot6, { mimeHint: 'image/jpeg', adapter: ladderAdapter })
  assert.equal(normalized.ok, true)
  assert.equal(normalized.prepared.appliedOrientation, 6)
  assert.ok(normalized.prepared.width <= SOURCE_JPEG_MAX_EDGE)
  assert.ok(normalized.prepared.height <= SOURCE_JPEG_MAX_EDGE)
  assert.ok(normalized.prepared.width * normalized.prepared.height <= SOURCE_JPEG_MAX_PIXELS)
  assert.ok(normalized.prepared.byteLength <= SOURCE_JPEG_MAX_BYTES)
  assert.equal(parseJpegExifOrientation(normalized.prepared.bytes), 1, 'Converted JPEG must be upright')
  assert.equal(encodeCalls.length, 3, 'Must step down quality ladder until <= 10MiB')
  assert.equal('sha256' in normalized.prepared, false, 'Prepared JPEG must NOT carry an untrusted client sha256')

  // Reject upscaled or un-rotated adapter output (fail closed)
  const brokenUpscaleAdapter = {
    async inspect() { return { width: 600, height: 400, orientation: 1 } },
    async encodeJpeg() { return buildSyntheticJpeg(1200, 800, 1) },
  }
  const rejectedUpscale = await normalizePickedImageToJpeg(VALID_JPEG, { adapter: brokenUpscaleAdapter })
  assert.equal(rejectedUpscale.ok, false)

  // No-adapter fallback: compliant upright JPEG passes; rotated/PNG fails closed
  const compliantUpright = buildSyntheticJpeg(1200, 900, 1)
  const passThrough = await readAndNormalizePickedPhoto('file://ok.jpg', {
    mimeHint: 'image/jpeg',
    readBytes: async () => compliantUpright,
    adapter: null,
  })
  assert.equal(passThrough.ok, true)
  assert.equal(passThrough.prepared.width, 1200)
  assert.equal(passThrough.prepared.height, 900)

  const failClosedRotated = await readAndNormalizePickedPhoto('file://rot6.jpg', {
    mimeHint: 'image/jpeg',
    readBytes: async () => leRot6,
    adapter: null,
  })
  assert.equal(failClosedRotated.ok, false)
  assert.equal(failClosedRotated.code, 'CONVERTER_UNAVAILABLE')

  const failClosedPng = await readAndNormalizePickedPhoto('file://pic.png', {
    mimeHint: 'image/png',
    readBytes: async () => PNG_BYTES,
    adapter: null,
  })
  assert.equal(failClosedPng.ok, false)
  assert.equal(failClosedPng.code, 'CONVERTER_UNAVAILABLE')

  // 4. Preserved bytes reused IDENTICALLY on retry & idempotent replay, key-only rotation on 409 EXPIRED,
  //    server-computed SHA-256 stored as sole authority, bytes released upon completion!
  const originalSnapshot = new Uint8Array(normalized.prepared.bytes)
  const attempt = createPreparedJpegUploadAttempt(STORE_ID, normalized.prepared, IDEMPOTENCY_KEY)
  // Mutating caller's buffer externally must NOT alter preserved bytes
  normalized.prepared.bytes[0] = 0x00
  assert.equal(attempt.hasPreservedBytes, true)
  assert.equal(attempt.completedAsset, null)

  const sentPayloads = []
  let callIndex = 0
  const serverComputedSha = 'f'.repeat(64)
  const retryRequester = async (_reqPath, opts) => {
    const bodyCopy = new Uint8Array(opts.body)
    sentPayloads.push({
      key: opts.headers['Idempotency-Key'],
      contentType: opts.headers['Content-Type'],
      headerKeys: Object.keys(opts.headers).map(k => k.toLowerCase()),
      bytes: bodyCopy,
    })
    callIndex += 1
    if (callIndex === 1) throw new ApiClientError('timed out', 'timeout')
    if (callIndex === 2) throw new ApiClientError('busy', 'http', 503, 'SERVICE_UNAVAILABLE')
    if (callIndex === 3) throw new ApiClientError('expired', 'http', 409, 'SOURCE_UPLOAD_EXPIRED')
    return {
      status: 201,
      data: {
        replayed: false,
        item: {
          ...SAMPLE_ASSET,
          byte_length: bodyCopy.byteLength,
          width: attempt.width,
          height: attempt.height,
          sha256: serverComputedSha,
        },
      },
    }
  }

  // Attempt 1: timeout -> bytes remain preserved
  await assert.rejects(() => attempt.upload(TOKEN, {}, retryRequester), err => err.kind === 'timeout')
  assert.equal(attempt.hasPreservedBytes, true)
  assert.equal(attempt.completedAsset, null)

  // Attempt 2: 503 -> EXACT same bytes & EXACT same Idempotency-Key
  await assert.rejects(() => attempt.retry(TOKEN, {}, retryRequester), err => err.status === 503)
  assert.equal(attempt.hasPreservedBytes, true)

  // Attempt 3: 409 SOURCE_UPLOAD_EXPIRED -> rotate ONLY Idempotency-Key, keep EXACT same bytes!
  await assert.rejects(() => attempt.retry(TOKEN, {}, retryRequester), err => err.backendCode === 'SOURCE_UPLOAD_EXPIRED')
  const rotatedKey = 'frontend:pr115:test:0002'
  attempt.rotateKeyForExpiredReservation(rotatedKey)
  assert.equal(attempt.idempotencyKey, rotatedKey)
  assert.equal(attempt.hasPreservedBytes, true)

  // Attempt 4: 201 success -> stores server-computed sha256 & releases preserved bytes!
  const done = await attempt.retry(TOKEN, {}, retryRequester)
  assert.equal(done.item.sha256, serverComputedSha)
  assert.equal(attempt.completedAsset?.sha256, serverComputedSha)
  assert.equal(attempt.hasPreservedBytes, false, 'Preserved bytes must be released after upload completes')

  // Verify ALL 4 attempts sent the EXACT same converted JPEG bytes and ZERO client hash headers!
  assert.equal(sentPayloads.length, 4)
  for (const payload of sentPayloads) {
    assert.equal(payload.contentType, 'image/jpeg')
    assert.deepEqual(payload.bytes, originalSnapshot, 'Every retry must reuse identical converted JPEG bytes')
    assert.equal(payload.headerKeys.some(k => k.includes('sha') || k.includes('hash')), false, 'Client must never send arbitrary client hash header')
  }
  assert.equal(sentPayloads[0].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[1].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[2].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[3].key, rotatedKey)

  // Subsequent upload() returns cached server completion without issuing a 5th HTTP call!
  const cached = await attempt.upload(TOKEN, {}, retryRequester)
  assert.equal(cached.item.sha256, serverComputedSha)
  assert.equal(sentPayloads.length, 4)

  // 5. Native expo-image-manipulator ImageRasterAdapter: EXIF 1..8, no double-rotate,
  //    no upscale, post-conversion Fail-Closed, and temp-file + memory cleanup!
  assert.deepEqual(exifOrientationToManipulatorActions(1), [])
  assert.deepEqual(exifOrientationToManipulatorActions(2), [{ flip: 'horizontal' }])
  assert.deepEqual(exifOrientationToManipulatorActions(3), [{ rotate: 180 }])
  assert.deepEqual(exifOrientationToManipulatorActions(4), [{ flip: 'vertical' }])
  assert.deepEqual(exifOrientationToManipulatorActions(5), [{ rotate: 90 }, { flip: 'horizontal' }])
  assert.deepEqual(exifOrientationToManipulatorActions(6), [{ rotate: 90 }])
  assert.deepEqual(exifOrientationToManipulatorActions(7), [{ rotate: 270 }, { flip: 'horizontal' }])
  assert.deepEqual(exifOrientationToManipulatorActions(8), [{ rotate: 270 }])

  // 5A. Auto-oriented native decoder (iOS/Android Glide) on EXIF 6: NO double-rotate,
  //     intermediate >10MiB temp file cleaned immediately, final temp file preserved across
  //     retries (0 extra manipulate() calls) and cleaned on success!
  const tempFiles = new Map()
  const cleanedTempUris = []
  let manipulateInvocations = 0
  let releasedContexts = 0
  let releasedRefs = 0
  const recordedOps = []

  const buildNativeMock = ({ loadedWidth, loadedHeight, forceOutputBytes }) => ({
    SaveFormat: { JPEG: 'jpeg' },
    ImageManipulator: {
      manipulate(uri) {
        manipulateInvocations += 1
        const ops = []
        let curW = loadedWidth
        let curH = loadedHeight
        const ctx = {
          rotate(deg) {
            ops.push({ rotate: deg })
            if (deg === 90 || deg === 270) [curW, curH] = [curH, curW]
            return ctx
          },
          flip(dir) {
            ops.push({ flip: dir })
            return ctx
          },
          resize({ width, height }) {
            ops.push({ resize: { width, height } })
            curW = width ?? curW
            curH = height ?? curH
            return ctx
          },
          release() { releasedContexts += 1 },
          async renderAsync() {
            const ref = {
              width: curW,
              height: curH,
              release() { releasedRefs += 1 },
              async saveAsync({ compress }) {
                recordedOps.push({ uri, ops: [...ops], compress, outW: curW, outH: curH })
                const outUri = `file:///cache/ImageManipulator/out-${recordedOps.length}.jpg`
                const outBytes = forceOutputBytes
                  ? forceOutputBytes({ compress, curW, curH })
                  : buildSyntheticJpeg(curW, curH, 1, compress > 0.88 ? SOURCE_JPEG_MAX_BYTES + 2048 : 256)
                tempFiles.set(outUri, outBytes)
                return { uri: outUri, width: curW, height: curH }
              },
            }
            return ref
          },
        }
        return ctx
      },
    },
  })

  // EXIF 6 raw 6000x4000 -> auto-oriented native loader yields 4000x6000 -> target 2730x4096
  const hugeRot6 = buildSyntheticJpeg(6000, 4000, 6)
  const nativeAdapterAuto = createExpoImageManipulatorAdapter('file:///picked/huge-rot6.jpg', {
    module: buildNativeMock({ loadedWidth: 4000, loadedHeight: 6000 }),
    readBytes: async (u) => tempFiles.get(u),
    cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
    decoderAutoOrientsExif: true,
  })
  const nativeRes = await normalizePickedImageToJpeg(hugeRot6, {
    mimeHint: 'image/jpeg',
    adapter: nativeAdapterAuto,
  })
  assert.equal(nativeRes.ok, true)
  assert.equal(nativeRes.prepared.width, 2730)
  assert.equal(nativeRes.prepared.height, 4096)
  assert.ok(nativeRes.prepared.width * nativeRes.prepared.height <= SOURCE_JPEG_MAX_PIXELS)
  assert.ok(nativeRes.prepared.byteLength <= SOURCE_JPEG_MAX_BYTES)
  assert.equal(recordedOps.length, 2, 'Step 1 (>10MiB) rejected, Step 2 (<=10MiB) accepted')
  assert.equal(recordedOps[0].ops.some(o => 'rotate' in o || 'flip' in o), false, 'Already-oriented native loader must not double-rotate')
  assert.deepEqual(cleanedTempUris, ['file:///cache/ImageManipulator/out-1.jpg'], 'Rejected >10MiB ladder temp file must be deleted immediately')
  assert.equal(nativeRes.prepared.tempFileUri, 'file:///cache/ImageManipulator/out-2.jpg')
  assert.ok(releasedContexts >= 3 && releasedRefs >= 3, 'Native SharedObject handles must be released')

  // Retry preserves exact temp file & bytes with ZERO extra manipulate() calls; cleans up temp file + memory on completion!
  const manipCountBeforeUpload = manipulateInvocations
  const nativeAttempt = createPreparedJpegUploadAttempt(STORE_ID, nativeRes.prepared, 'native:upload:key:0001')
  assert.equal(nativeAttempt.tempFileUri, 'file:///cache/ImageManipulator/out-2.jpg')
  let nativeUploads = 0
  const nativeUploadedPayloads = []
  const nativeRequester = async (_p, opts) => {
    nativeUploads += 1
    nativeUploadedPayloads.push({ key: opts.headers['Idempotency-Key'], bytes: new Uint8Array(opts.body) })
    if (nativeUploads === 1) throw new ApiClientError('offline', 'network')
    return {
      status: 201,
      data: {
        replayed: false,
        item: { ...SAMPLE_ASSET, byte_length: opts.body.byteLength, width: 2730, height: 4096, sha256: 'e'.repeat(64) },
      },
    }
  }
  await assert.rejects(() => nativeAttempt.upload(TOKEN, {}, nativeRequester), err => err.kind === 'network')
  assert.equal(nativeAttempt.hasPreservedBytes, true)
  assert.equal(nativeAttempt.tempFileUri, 'file:///cache/ImageManipulator/out-2.jpg')
  const nativeDone = await nativeAttempt.retry(TOKEN, {}, nativeRequester)
  assert.equal(nativeDone.item.sha256, 'e'.repeat(64))
  assert.equal(manipulateInvocations, manipCountBeforeUpload, 'Retry must NEVER re-run ImageManipulator conversion')
  assert.deepEqual(nativeUploadedPayloads[0].bytes, nativeUploadedPayloads[1].bytes)
  assert.equal(nativeUploadedPayloads[0].key, nativeUploadedPayloads[1].key)
  assert.equal(nativeAttempt.hasPreservedBytes, false)
  assert.equal(nativeAttempt.tempFileUri, null)
  assert.ok(cleanedTempUris.includes('file:///cache/ImageManipulator/out-2.jpg'), 'Winning temp file must be deleted on upload completion')

  // 5B. Un-oriented EXIF 5 (transpose) detection + explicit rotate(90)+flip(horizontal) + NO upscale on small 800x600 + dispose() cleanup!
  recordedOps.length = 0
  cleanedTempUris.length = 0
  const smallExif5 = buildSyntheticJpeg(600, 800, 5)
  const nativeAdapterExif5 = createExpoImageManipulatorAdapter('file:///picked/small-rot5.jpg', {
    module: buildNativeMock({
      loadedWidth: 600,
      loadedHeight: 800,
      forceOutputBytes: ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 1, 128),
    }),
    readBytes: async (u) => tempFiles.get(u),
    cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
    decoderAutoOrientsExif: true, // Even when true, SOF vs loaded mismatch detects un-oriented EXIF 5!
  })
  const exif5Res = await normalizePickedImageToJpeg(smallExif5, { adapter: nativeAdapterExif5 })
  assert.equal(exif5Res.ok, true)
  assert.equal(exif5Res.prepared.width, 800)
  assert.equal(exif5Res.prepared.height, 600)
  assert.deepEqual(recordedOps[0].ops, [{ rotate: 90 }, { flip: 'horizontal' }], 'EXIF 5 must apply rotate 90 + flip horizontal and NO resize (no upscale)')
  const disposeAttempt = createPreparedJpegUploadAttempt(STORE_ID, exif5Res.prepared, 'native:upload:key:0002')
  const disposeUri = disposeAttempt.tempFileUri
  assert.ok(disposeUri)
  disposeAttempt.dispose()
  assert.equal(disposeAttempt.hasPreservedBytes, false)
  assert.equal(disposeAttempt.tempFileUri, null)
  assert.ok(cleanedTempUris.includes(disposeUri), 'dispose() on account switch/unmount must delete temp file and release memory')

  // 5C. Post-conversion Fail-Closed: non-JPEG / bad header / retained EXIF 6 / upscaled output -> deleted & rejected!
  for (const [label, badFactory] of [
    ['PNG output', () => PNG_BYTES],
    ['Retained EXIF 6 output', ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 6, 64)],
    ['Upscaled output', () => buildSyntheticJpeg(2000, 1500, 1, 64)],
    ['Missing SOF header', () => new Uint8Array([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x04, 0x00, 0x00, 0xFF, 0xD9])],
  ]) {
    cleanedTempUris.length = 0
    const badAdapter = createExpoImageManipulatorAdapter(`file:///picked/${label}.jpg`, {
      module: buildNativeMock({ loadedWidth: 800, loadedHeight: 600, forceOutputBytes: badFactory }),
      readBytes: async (u) => tempFiles.get(u),
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
    })
    const badRes = await normalizePickedImageToJpeg(buildSyntheticJpeg(800, 600, 1), { adapter: badAdapter })
    assert.equal(badRes.ok, false, `Post-conversion verification must Fail-Closed for: ${label}`)
    assert.ok(cleanedTempUris.length > 0, `Temp files must be cleaned up on Fail-Closed for: ${label}`)
  }

  // 5D. EXIF 2, 3, 4 & square (1000x1000) EXIF 5..8 policy verification:
  //     - 'native-auto': 0 duplicate rotate/flip actions (prevents double-flip/double-rotate!)
  //     - 'manual': exact EXIF 2..8 transform actions applied
  //     - 'unknown': Fail-Closed (AMBIGUOUS_EXIF_ORIENTATION) because aspect cannot prove orientation!
  for (const [label, w, h, ori] of [
    ['EXIF 2 non-square', 1200, 900, 2],
    ['EXIF 3 non-square', 1200, 900, 3],
    ['EXIF 4 non-square', 1200, 900, 4],
    ['EXIF 5 square', 1000, 1000, 5],
    ['EXIF 6 square', 1000, 1000, 6],
    ['EXIF 7 square', 1000, 1000, 7],
    ['EXIF 8 square', 1000, 1000, 8],
  ]) {
    const sample = buildSyntheticJpeg(w, h, ori)

    // native-auto -> 0 extra rotate/flip (no double-rotation or double-flip!)
    recordedOps.length = 0
    const autoAdapter = createExpoImageManipulatorAdapter(`file:///picked/${label}-auto.jpg`, {
      module: buildNativeMock({ loadedWidth: w, loadedHeight: h, forceOutputBytes: ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 1, 64) }),
      readBytes: async (u) => tempFiles.get(u),
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
      decoderOrientationPolicy: 'native-auto',
    })
    const autoRes = await normalizePickedImageToJpeg(sample, { adapter: autoAdapter })
    assert.equal(autoRes.ok, true, `${label} native-auto must succeed`)
    assert.deepEqual(recordedOps[0].ops, [], `${label} native-auto must apply 0 duplicate rotate/flip actions`)
    await autoRes.prepared.cleanupTempFile?.()

    // manual -> exact EXIF 2..8 transform actions applied
    recordedOps.length = 0
    const manualAdapter = createExpoImageManipulatorAdapter(`file:///picked/${label}-manual.jpg`, {
      module: buildNativeMock({ loadedWidth: w, loadedHeight: h, forceOutputBytes: ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 1, 64) }),
      readBytes: async (u) => tempFiles.get(u),
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
      decoderOrientationPolicy: 'manual',
    })
    const manualRes = await normalizePickedImageToJpeg(sample, { adapter: manualAdapter })
    assert.equal(manualRes.ok, true, `${label} manual must succeed`)
    assert.deepEqual(recordedOps[0].ops, exifOrientationToManipulatorActions(ori), `${label} manual must apply exact EXIF actions`)
    await manualRes.prepared.cleanupTempFile?.()

    // unknown -> Fail-Closed (AMBIGUOUS_EXIF_ORIENTATION)
    const unknownAdapter = createExpoImageManipulatorAdapter(`file:///picked/${label}-unknown.jpg`, {
      module: buildNativeMock({ loadedWidth: w, loadedHeight: h, forceOutputBytes: ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 1, 64) }),
      readBytes: async (u) => tempFiles.get(u),
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
      decoderOrientationPolicy: 'unknown',
    })
    const unknownRes = await normalizePickedImageToJpeg(sample, { adapter: unknownAdapter })
    assert.equal(unknownRes.ok, false, `${label} unknown decoder must Fail-Closed`)
    assert.equal(unknownRes.code, 'AMBIGUOUS_EXIF_ORIENTATION')
  }

  // 5E. Mid-conversion AbortSignal cancellation & readBytes error -> 0 leaked temp files & 0 leaked native handles!
  {
    cleanedTempUris.length = 0
    const beforeCtx = releasedContexts
    const beforeRef = releasedRefs
    const beforeManip = manipulateInvocations
    const cancelCtrl = new AbortController()
    const abortingModule = {
      SaveFormat: { JPEG: 'jpeg' },
      ImageManipulator: {
        manipulate() {
          manipulateInvocations += 1
          const ctx = {
            rotate() { return ctx },
            flip() { return ctx },
            resize() { return ctx },
            release() { releasedContexts += 1 },
            async renderAsync() {
              return {
                width: 1200,
                height: 900,
                release() { releasedRefs += 1 },
                async saveAsync() {
                  const uri = 'file:///cache/ImageManipulator/aborted-mid-save.jpg'
                  tempFiles.set(uri, buildSyntheticJpeg(1200, 900, 1, 64))
                  // Abort right after saveAsync writes the temp file!
                  cancelCtrl.abort()
                  return { uri, width: 1200, height: 900 }
                },
              }
            },
          }
          return ctx
        },
      },
    }
    const cancelAdapter = createExpoImageManipulatorAdapter('file:///picked/cancel.jpg', {
      module: abortingModule,
      readBytes: async (u) => tempFiles.get(u),
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
    })
    const cancelRes = await normalizePickedImageToJpeg(buildSyntheticJpeg(1200, 900, 1), {
      adapter: cancelAdapter,
      signal: cancelCtrl.signal,
    })
    assert.equal(cancelRes.ok, false)
    assert.equal(cancelRes.code, 'CANCELLED')
    assert.deepEqual(cleanedTempUris, ['file:///cache/ImageManipulator/aborted-mid-save.jpg'], 'Mid-conversion cancel must delete temp file immediately')
    assert.equal(tempFiles.has('file:///cache/ImageManipulator/aborted-mid-save.jpg'), false)
    const createdHandles = manipulateInvocations - beforeManip
    assert.equal(releasedContexts - beforeCtx, createdHandles, 'Every native Context must be released on cancel')
    assert.equal(releasedRefs - beforeRef, createdHandles, 'Every native ImageRef must be released on cancel')
  }

  // 5F. readBytes failure after saveAsync -> temp file deleted immediately & 0 handle leaks!
  {
    cleanedTempUris.length = 0
    const beforeCtx = releasedContexts
    const beforeRef = releasedRefs
    const beforeManip = manipulateInvocations
    const failReadAdapter = createExpoImageManipulatorAdapter('file:///picked/readfail.jpg', {
      module: buildNativeMock({ loadedWidth: 1000, loadedHeight: 800, forceOutputBytes: ({ curW, curH }) => buildSyntheticJpeg(curW, curH, 1, 64) }),
      readBytes: async () => { throw new Error('disk read error') },
      cleanupTempFile: async (u) => { cleanedTempUris.push(u); tempFiles.delete(u) },
    })
    const failReadRes = await normalizePickedImageToJpeg(buildSyntheticJpeg(1000, 800, 1), { adapter: failReadAdapter })
    assert.equal(failReadRes.ok, false)
    assert.equal(failReadRes.code, 'INVALID_CONVERTED_JPEG')
    assert.equal(cleanedTempUris.length, 1, 'Temp file must be deleted immediately when readBytes fails')
    const createdHandles = manipulateInvocations - beforeManip
    assert.equal(releasedContexts - beforeCtx, createdHandles)
    assert.equal(releasedRefs - beforeRef, createdHandles)
  }

  // 5G. dispose() while upload is in-flight -> late server response does NOT retain bytes/tempFile/completedAsset!
  {
    const disposedCleanups = []
    const preparedForCancel = {
      bytes: buildSyntheticJpeg(800, 600, 1, 64),
      byteLength: 0,
      width: 800,
      height: 600,
      appliedOrientation: 1,
      tempFileUri: 'file:///cache/ImageManipulator/in-flight-dispose.jpg',
      cleanupTempFile: async () => { disposedCleanups.push('file:///cache/ImageManipulator/in-flight-dispose.jpg') },
    }
    preparedForCancel.byteLength = preparedForCancel.bytes.byteLength
    const inFlightAttempt = createPreparedJpegUploadAttempt(STORE_ID, preparedForCancel, 'native:upload:inflight:01')
    const deferred = Promise.withResolvers()
    const uploadPromise = inFlightAttempt.upload(TOKEN, {}, () => deferred.promise)
    inFlightAttempt.dispose()
    assert.equal(inFlightAttempt.hasPreservedBytes, false)
    assert.equal(inFlightAttempt.tempFileUri, null)
    assert.deepEqual(disposedCleanups, ['file:///cache/ImageManipulator/in-flight-dispose.jpg'])
    deferred.resolve({ status: 201, data: { replayed: false, item: SAMPLE_ASSET } })
    await uploadPromise
    assert.equal(inFlightAttempt.completedAsset, null, 'Disposed attempt must not cache late server response')
    assert.equal(inFlightAttempt.hasPreservedBytes, false)
  }

  // Verify package.json has SDK-resolved expo-image-manipulator
  const pkgJson = JSON.parse(fs.readFileSync(path.join(rootDir, 'package.json'), 'utf8'))
  assert.ok(typeof pkgJson.dependencies['expo-image-manipulator'] === 'string', 'expo-image-manipulator must be installed in package.json')
}

async function main() {
  await runApiLayerTests()
  await runNormalizationAndRetryReuseTests()
  await runInstagramComponentE2E()
  runSourceBoundaryChecks()
  console.log('PR #114 & PR #115 integration validation: management APIs, EXIF/4096px/12MP/10MiB JPEG normalization, preserved-bytes retry, server-SHA authority, source_asset_id ad submit, 4 copy fields, Instagram If-Match explicit approval & isolation passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
