import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { OWNER_API_TIMEOUT_MS } from '../src/api/authenticatedClient.ts'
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
  OWNER_SOURCE_JPEG_UPLOAD_TIMEOUT_MS,
  ownerSourceAssetImageSource,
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
  createPreparedJpegUploadAttempt,
  createSourceAssetPreviewController,
  createSourceAssetPreviewMapController,
  readAndNormalizePickedPhoto,
  readAndValidatePickedJpeg,
  registerAndPersistStorePhoto,
  saveStoreAndReloadDetail,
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

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const STORE_ID = '10000000-0000-4000-8000-000000000001'
const OTHER_STORE_ID = '10000000-0000-4000-8000-000000000002'
const MENU_ID = '20000000-0000-4000-8000-000000000001'
const SESSION_ID = '30000000-0000-4000-8000-000000000001'
const JOB_ID = '40000000-0000-4000-8000-000000000001'
const ASSET_ID = '50000000-0000-4000-8000-0000000000ab'
const ASSET_ID_2 = '50000000-0000-4000-8000-0000000000cd'
const IMAGE_SHA = 'b'.repeat(64)
const IDEMPOTENCY_KEY = 'frontend:pr115:test:0001'
const GATEWAY = 'https://gateway.pr115-rc.example.invalid'
const TOKEN = 'synthetic.owner.token.pr115.rc'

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

async function runApiAndTimeoutTests() {
  // P1 Fix 2: global OWNER_API_TIMEOUT_MS must stay 12_000, dedicated upload timeout is 60_000
  assert.equal(OWNER_API_TIMEOUT_MS, 12_000, 'Global OWNER_API_TIMEOUT_MS must remain 12_000ms')
  assert.equal(OWNER_SOURCE_JPEG_UPLOAD_TIMEOUT_MS, 60_000, 'Dedicated raw JPEG upload timeout must be 60_000ms')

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

  // Verify view=management, expected_updated_at, Idempotency-Key, 204 DELETE, and upload-only 60s timeout
  const recorded = []
  const jsonRequester = async (reqPath, opts) => {
    recorded.push({ path: reqPath, method: opts.method, headers: opts.headers, body: opts.body, timeoutMs: opts.timeoutMs })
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
    deleteCalls.push({ path: reqPath, method: opts.method, timeoutMs: opts.timeoutMs })
    return { status: 204, data: undefined }
  }

  await getOwnerManagedStore(STORE_ID, TOKEN, jsonRequester)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'Non-upload store GET must use global default timeout')
  await patchOwnerManagedStore(STORE_ID, { name: '수정 트럭', expectedUpdatedAt: SAMPLE_STORE.updated_at }, TOKEN, jsonRequester)
  assert.equal(JSON.parse(recorded.at(-1).body).expected_updated_at, SAMPLE_STORE.updated_at)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'Non-upload store PATCH must use global default timeout')
  await deleteOwnerManagedStore(STORE_ID, TOKEN, noContentRequester)

  await listOwnerManagedMenus(STORE_ID, TOKEN, { limit: 20 }, jsonRequester)
  assert.match(recorded.at(-1).path, /view=management/)
  const createdMenu = await createOwnerManagedMenu(STORE_ID, { name: '녹두 빈대떡', price: 6000, isFeatured: true, imageAssetId: ASSET_ID }, IDEMPOTENCY_KEY, TOKEN, jsonRequester)
  assert.equal(createdMenu.status, 201)
  assert.equal(recorded.at(-1).headers['Idempotency-Key'], IDEMPOTENCY_KEY)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'Non-upload menu POST must use global default timeout')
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
  assert.equal(validateRawJpegBytes(PNG_BYTES, 'image/jpeg').code, 'PNG_UNSUPPORTED')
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
  assert.equal(recorded.at(-1).timeoutMs, 60_000, 'uploadOwnerSourceJpeg must pass dedicated 60s timeout')

  // 3. source_asset_id connected into POST /owner/stores/{store_id}/ad-jobs
  const normalizedWithoutAsset = normalizeOwnerAdJobInput({
    menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, mood: '따뜻한 겨울', promotion: null,
  })
  assert.equal('source_asset_id' in normalizedWithoutAsset, false)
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
      assert.equal(opts.timeoutMs, undefined, 'Ad job submit must keep global default timeout')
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
}

async function runPreviewControllerTests() {
  const savedEnv = { ...process.env }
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

    // P1 Fix 1A: Android/Native preview source uses { uri, headers: { Authorization } } with ZERO Blob downloads
    let nativeBlobCalls = 0
    const nativePreview = createSourceAssetPreviewController(false, async () => {
      nativeBlobCalls += 1
      throw new Error('Native preview must NEVER download up to 10MiB Blob')
    })
    const src1 = await nativePreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.equal(nativeBlobCalls, 0, 'Android Native preview must not invoke blobFetcher')
    assert.deepEqual(src1, {
      uri: `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID}/content`,
      headers: { Authorization: `Bearer ${TOKEN}`, 'Cache-Control': 'no-store' },
      cache: 'reload',
    })
    assert.deepEqual(nativePreview.source, src1)
    assert.equal(nativePreview.uri, src1.uri)
    assert.equal(activeBlobUrls.size, 0)

    // Asset replacement updates preview cleanly
    const src2 = await nativePreview.load(STORE_ID, ASSET_ID_2, TOKEN)
    assert.equal(nativeBlobCalls, 0)
    assert.equal(src2?.uri, `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID_2}/content`)
    assert.equal(nativePreview.uri, src2?.uri)

    // clear() on unmount / logout / source removal leaves no stale preview state
    nativePreview.clear()
    assert.equal(nativePreview.source, null)
    assert.equal(nativePreview.uri, null)

    // Invalid token or missing/insecure base URL fails closed and clears previous preview
    const loadedAgain = await nativePreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.ok(loadedAgain)
    const invalidTokenRes = await nativePreview.load(STORE_ID, ASSET_ID, '')
    assert.equal(invalidTokenRes, null)
    assert.equal(nativePreview.source, null, 'Failed preview load must clear previous preview state')

    process.env.EXPO_PUBLIC_API_BASE_URL = 'http://insecure.example.invalid'
    assert.throws(() => ownerSourceAssetImageSource(STORE_ID, ASSET_ID, TOKEN), { kind: 'configuration' })
    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY

    // P1 Fix 1B: Web Blob URL lifecycle regression (create, replace->revoke old, clear->revoke active)
    let webBlobCalls = 0
    const webPreview = createSourceAssetPreviewController(true, async () => {
      webBlobCalls += 1
      return new Blob([VALID_JPEG], { type: 'image/jpeg' })
    })
    const webSrc1 = await webPreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.equal(webBlobCalls, 1)
    assert.ok(webSrc1 && webSrc1.uri.startsWith('blob:'))
    assert.equal('headers' in webSrc1, false)
    assert.equal(activeBlobUrls.size, 1)

    const webSrc2 = await webPreview.load(STORE_ID, ASSET_ID_2, TOKEN)
    assert.equal(webBlobCalls, 2)
    assert.ok(webSrc2 && webSrc2.uri.startsWith('blob:') && webSrc2.uri !== webSrc1.uri)
    assert.equal(activeBlobUrls.size, 1, 'Replacing Web preview must revoke previous Object URL')

    webPreview.clear()
    assert.equal(webPreview.source, null)
    assert.equal(webPreview.uri, null)
    assert.equal(activeBlobUrls.size, 0, 'clear() must revoke active Web Object URL')
  } finally {
    process.env = savedEnv
    URL.createObjectURL = originalCreateUrl
    URL.revokeObjectURL = originalRevokeUrl
    for (const url of activeBlobUrls) originalRevokeUrl(url)
  }
}

function buildSyntheticJpeg(width, height, orientation = 1, padBytes = 0, littleEndian = true) {
  const chunks = []
  chunks.push(new Uint8Array([0xFF, 0xD8]))
  if (orientation !== null) {
    const app1 = new Uint8Array(2 + 2 + 6 + 8 + 2 + 12 + 4)
    const v = new DataView(app1.buffer)
    app1[0] = 0xFF; app1[1] = 0xE1
    v.setUint16(2, app1.byteLength - 2, false)
    app1.set([0x45, 0x78, 0x69, 0x66, 0x00, 0x00], 4)
    const tiff = 10
    v.setUint16(tiff, littleEndian ? 0x4949 : 0x4D4D, false)
    v.setUint16(tiff + 2, 42, littleEndian)
    v.setUint32(tiff + 4, 8, littleEndian)
    v.setUint16(tiff + 8, 1, littleEndian)
    v.setUint16(tiff + 10, 0x0112, littleEndian)
    v.setUint16(tiff + 12, 3, littleEndian)
    v.setUint32(tiff + 14, 1, littleEndian)
    v.setUint16(tiff + 18, orientation, littleEndian)
    v.setUint32(tiff + 22, 0, littleEndian)
    chunks.push(app1)
  }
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
  chunks.push(new Uint8Array([0xFF, 0xD9]))
  const total = chunks.reduce((acc, c) => acc + c.byteLength, 0)
  const out = new Uint8Array(total)
  let off = 0
  for (const c of chunks) { out.set(c, off); off += c.byteLength }
  return out
}

async function runNormalizationAndRetryReuseTests() {
  const leRot6 = buildSyntheticJpeg(4032, 3024, 6, 0, true)
  const beRot8 = buildSyntheticJpeg(1600, 1200, 8, 0, false)
  assert.equal(parseJpegExifOrientation(leRot6), 6)
  assert.equal(parseJpegExifOrientation(beRot8), 8)
  assert.deepEqual(parseJpegDimensions(leRot6), { width: 4032, height: 3024 })
  assert.deepEqual(parseJpegDimensions(beRot8), { width: 1600, height: 1200 })

  const small = computeNormalizedJpegDimensions(800, 600, 1)
  assert.equal(small.targetWidth, 800)
  assert.equal(small.targetHeight, 600)
  assert.equal(small.wasResized, false)

  const pano = computeNormalizedJpegDimensions(6000, 1500, 1)
  assert.equal(pano.targetWidth, SOURCE_JPEG_MAX_EDGE)
  assert.equal(pano.targetHeight, 1024)
  assert.ok(pano.targetWidth * pano.targetHeight <= SOURCE_JPEG_MAX_PIXELS)

  const encodeCalls = []
  const ladderAdapter = {
    async inspect(bytes) {
      const dims = parseJpegDimensions(bytes)
      return { width: dims.width, height: dims.height, orientation: parseJpegExifOrientation(bytes) }
    },
    async encodeJpeg(input) {
      encodeCalls.push(input)
      const pad = input.quality > 0.8 ? SOURCE_JPEG_MAX_BYTES + 1024 : 512
      return buildSyntheticJpeg(input.targetWidth, input.targetHeight, 1, pad)
    },
  }
  const normalized = await normalizePickedImageToJpeg(leRot6, { mimeHint: 'image/jpeg', adapter: ladderAdapter })
  assert.equal(normalized.ok, true)
  assert.equal(normalized.prepared.appliedOrientation, 6)
  assert.equal(parseJpegExifOrientation(normalized.prepared.bytes), 1)
  const encodeCallsAfterNormalization = encodeCalls.length

  // P1 Fix 2: Timeout -> manual retry reuses EXACT same bytes + EXACT same Idempotency-Key + 60s timeout
  // with ZERO duplicate conversion and ZERO automatic infinite retries; SOURCE_UPLOAD_EXPIRED rotates key only.
  const originalSnapshot = new Uint8Array(normalized.prepared.bytes)
  const attempt = createPreparedJpegUploadAttempt(STORE_ID, normalized.prepared, IDEMPOTENCY_KEY)
  normalized.prepared.bytes[0] = 0x00

  const sentPayloads = []
  let callIndex = 0
  const serverComputedSha = 'f'.repeat(64)
  const retryRequester = async (_reqPath, opts) => {
    const bodyCopy = new Uint8Array(opts.body)
    sentPayloads.push({
      key: opts.headers['Idempotency-Key'],
      contentType: opts.headers['Content-Type'],
      timeoutMs: opts.timeoutMs,
      headerKeys: Object.keys(opts.headers).map(k => k.toLowerCase()),
      bytes: bodyCopy,
    })
    callIndex += 1
    if (callIndex === 1) throw new ApiClientError('Backend 연결 시간이 초과되었습니다.', 'timeout')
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

  await assert.rejects(() => attempt.upload(TOKEN, {}, retryRequester), err => err.kind === 'timeout')
  assert.equal(sentPayloads.length, 1, 'Timeout must NOT trigger automatic infinite retry')
  assert.equal(attempt.hasPreservedBytes, true)

  await assert.rejects(() => attempt.retry(TOKEN, {}, retryRequester), err => err.status === 503)
  assert.equal(sentPayloads.length, 2)
  assert.equal(sentPayloads[0].key, sentPayloads[1].key, 'Timeout retry must reuse exact same Idempotency-Key')
  assert.deepEqual(sentPayloads[0].bytes, sentPayloads[1].bytes, 'Timeout retry must reuse exact same normalized JPEG bytes')

  await assert.rejects(() => attempt.retry(TOKEN, {}, retryRequester), err => err.backendCode === 'SOURCE_UPLOAD_EXPIRED')
  const rotatedKey = 'frontend:pr115:test:0002'
  attempt.rotateKeyForExpiredReservation(rotatedKey)

  const done = await attempt.retry(TOKEN, {}, retryRequester)
  assert.equal(done.item.sha256, serverComputedSha)
  assert.equal(attempt.hasPreservedBytes, false)
  assert.equal(encodeCalls.length, encodeCallsAfterNormalization, 'Retries must NEVER re-run JPEG conversion')

  assert.equal(sentPayloads.length, 4)
  for (const payload of sentPayloads) {
    assert.equal(payload.contentType, 'image/jpeg')
    assert.equal(payload.timeoutMs, 60_000, 'Every raw JPEG upload attempt must use dedicated 60s timeout')
    assert.deepEqual(payload.bytes, originalSnapshot)
    assert.equal(payload.headerKeys.some(k => k.includes('sha') || k.includes('hash')), false)
  }
  assert.equal(sentPayloads[0].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[1].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[2].key, IDEMPOTENCY_KEY)
  assert.equal(sentPayloads[3].key, rotatedKey)

  // Native expo-image-manipulator actions check
  assert.deepEqual(exifOrientationToManipulatorActions(1), [])
  assert.deepEqual(exifOrientationToManipulatorActions(6), [{ rotate: 90 }])
  assert.deepEqual(exifOrientationToManipulatorActions(8), [{ rotate: 270 }])

  // Compliant upright pass-through without adapter
  const compliantUpright = buildSyntheticJpeg(1200, 900, 1)
  const passThrough = await readAndNormalizePickedPhoto('file://ok.jpg', {
    mimeHint: 'image/jpeg',
    readBytes: async () => compliantUpright,
    adapter: null,
  })
  assert.equal(passThrough.ok, true)

  // Adapter temp file cleanup check
  const tempFiles = new Map()
  const cleanedTempUris = []
  const nativeAdapter = createExpoImageManipulatorAdapter('file:///picked/rot6.jpg', {
    module: {
      SaveFormat: { JPEG: 'jpeg' },
      ImageManipulator: {
        manipulate() {
          let curW = 1200
          let curH = 900
          const ctx = {
            rotate() { return ctx },
            flip() { return ctx },
            resize({ width, height }) { curW = width ?? curW; curH = height ?? curH; return ctx },
            release() {},
            async renderAsync() {
              return {
                width: curW,
                height: curH,
                release() {},
                async saveAsync() {
                  const uri = 'file:///cache/ImageManipulator/rc-out.jpg'
                  tempFiles.set(uri, buildSyntheticJpeg(curW, curH, 1, 128))
                  return { uri, width: curW, height: curH }
                },
              }
            },
          }
          return ctx
        },
      },
    },
    readBytes: async u => tempFiles.get(u),
    cleanupTempFile: async u => { cleanedTempUris.push(u); tempFiles.delete(u) },
    decoderOrientationPolicy: 'native-auto',
  })
  const nativeRes = await normalizePickedImageToJpeg(buildSyntheticJpeg(1200, 900, 1), { adapter: nativeAdapter })
  assert.equal(nativeRes.ok, true)
  const disposeAttempt = createPreparedJpegUploadAttempt(STORE_ID, nativeRes.prepared, 'native:rc:key:0001')
  disposeAttempt.dispose()
  assert.deepEqual(cleanedTempUris, ['file:///cache/ImageManipulator/rc-out.jpg'])
}

function collectFiles(dir, exts) {
  const results = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      results.push(...collectFiles(full, exts))
    } else if (exts.some(ext => entry.name.endsWith(ext))) {
      results.push(full)
    }
  }
  return results
}

function resolveRcValidationProfile() {
  const cliArg = process.argv.find(arg => arg.startsWith('--profile=') || arg.startsWith('--mode='))
  const explicit = (cliArg ? cliArg.split('=')[1] : process.env.PR115_RC_PROFILE)?.trim()
  if (explicit) {
    if (explicit !== 'no-ig' && explicit !== 'integrated-ig') {
      throw new Error(`Unsupported PR #115 RC validation profile: ${explicit} (expected "no-ig" or "integrated-ig")`)
    }
    return explicit
  }
  return fs.existsSync(path.join(rootDir, 'src/api/ownerInstagram.ts')) ? 'integrated-ig' : 'no-ig'
}

const LEGACY_PR114_FORBIDDEN_FILES = [
  'src/components/owner/OwnerInstagramPublishSection.tsx',
  'src/api/ownerSnsPublish.ts',
  'scripts/validate-pr114-pr115-integration.mjs',
  'scripts/validate-instagram-publish-prep.mjs',
  'src/components/owner/InstagramPublishApprovalPreviewCard.tsx',
  'src/features/ownerApi/instagramPublishState.ts',
]

const LEGACY_PR114_FORBIDDEN_PATTERNS = [
  /OwnerInstagramPublishSection/,
  /ownerSnsPublish/,
  /InstagramPublishApprovalPreviewCard/,
  /instagramPublishState/,
  /\/sns\/(?:publish|instagram)/,
]

const INSTAGRAM_API_PATTERNS = [
  /\/instagram(?:\/prepare|\/approve|\/reconcile)?['"`]/,
  /prepareOwnerInstagram|approveOwnerInstagram|getOwnerInstagramStatus/,
]

const INTEGRATED_IG_ALLOWED_FILES = new Set([
  'src/api/ownerInstagram.ts',
  'src/pages/owner/BackendAdFlowScreens.tsx',
  'scripts/validate-owner-instagram.mjs',
  'scripts/validate-ad-result-lifecycle.mjs',
  'scripts/validate-general-ad-result-security.mjs',
])

function runNoIgRcInstagramBlockChecks(scanFiles, selfPath) {
  // No-IG RC contract: block ALL Instagram files (legacy PR #114 + official ownerInstagram) and references
  const noIgForbiddenFiles = [
    ...LEGACY_PR114_FORBIDDEN_FILES,
    'src/api/ownerInstagram.ts',
    'scripts/validate-owner-instagram.mjs',
  ]
  for (const rel of noIgForbiddenFiles) {
    assert.equal(fs.existsSync(path.join(rootDir, rel)), false, `[no-ig RC] Excluded Instagram file must not exist: ${rel}`)
  }

  const allForbiddenPatterns = [...LEGACY_PR114_FORBIDDEN_PATTERNS, ...INSTAGRAM_API_PATTERNS]
  for (const file of scanFiles) {
    if (path.resolve(file) === path.resolve(selfPath)) continue
    const content = fs.readFileSync(file, 'utf8')
    for (const pat of allForbiddenPatterns) {
      assert.equal(pat.test(content), false, `[no-ig RC] Forbidden Instagram reference (${pat}) found in ${path.relative(rootDir, file)}`)
    }
  }
}

async function runIntegratedIgRcContractChecks(scanFiles, selfPath, read) {
  // 1. Legacy PR #114 split artifacts remain strictly forbidden even in integrated-ig RC
  for (const rel of LEGACY_PR114_FORBIDDEN_FILES) {
    assert.equal(fs.existsSync(path.join(rootDir, rel)), false, `[integrated-ig RC] Legacy PR #114 file must not exist: ${rel}`)
  }

  // 2. Strict module containment: legacy patterns forbidden everywhere; official IG APIs only in allowlisted files
  for (const file of scanFiles) {
    if (path.resolve(file) === path.resolve(selfPath)) continue
    const rel = path.relative(rootDir, file).split(path.sep).join('/')
    const content = fs.readFileSync(file, 'utf8')
    for (const pat of LEGACY_PR114_FORBIDDEN_PATTERNS) {
      assert.equal(pat.test(content), false, `[integrated-ig RC] Forbidden legacy PR #114 reference (${pat}) found in ${rel}`)
    }
    if (!INTEGRATED_IG_ALLOWED_FILES.has(rel)) {
      for (const pat of INSTAGRAM_API_PATTERNS) {
        assert.equal(pat.test(content), false, `[integrated-ig RC] Unallowlisted Instagram API reference (${pat}) found in ${rel}`)
      }
    }
  }

  // 3. Static contract checks on official Instagram API & UI approval/safety boundaries
  const ownerIgApi = read('src/api/ownerInstagram.ts')
  const backendAdFlow = read('src/pages/owner/BackendAdFlowScreens.tsx')
  assert.ok(ownerIgApi.includes("'If-Match': ifMatch"), '[integrated-ig RC] approveOwnerInstagramPublish must send If-Match header')
  assert.ok(ownerIgApi.includes('Authorization: `Bearer ${accessToken}`'), '[integrated-ig RC] publish-asset image source must send Bearer Authorization')
  assert.ok(ownerIgApi.includes("'Cache-Control': 'no-store'"), '[integrated-ig RC] publish-asset image source must enforce Cache-Control: no-store')
  assert.ok(ownerIgApi.includes('isValidInstagramPlanHash'), '[integrated-ig RC] plan_hash validation must remain active')
  assert.ok(ownerIgApi.includes('blocksRetry'), '[integrated-ig RC] uncertain approve outcome must block duplicate retry')

  assert.ok(backendAdFlow.includes('visible={igConfirmApproveOpen && canApproveIg}'), '[integrated-ig RC] Instagram approve must require explicit ConfirmModal approval')
  assert.ok(backendAdFlow.includes('isValidInstagramPlanHash(igStatus.planHash)'), '[integrated-ig RC] UI must validate plan_hash before enabling approve')
  assert.ok(backendAdFlow.includes('!lifecycle.blocksDuplicateExecution'), '[integrated-ig RC] UI must honor duplicate-execution block')
  assert.ok(backendAdFlow.includes('igBlockedByUncertainOutcome'), '[integrated-ig RC] UI must block re-approve after uncertain publish outcome')
  assert.ok(backendAdFlow.includes("igStatus?.state !== 'published'"), '[integrated-ig RC] UI must prevent duplicate publish once published')
  assert.ok(backendAdFlow.includes('clearInstagramState()'), '[integrated-ig RC] 401/session revocation must clear Instagram state')

  // 4. Runtime contract checks: If-Match validation, auth header enforcement, and duplicate-publish safety
  const igMod = await import('../src/api/ownerInstagram.ts')
  const validPlanHash = 'a'.repeat(64)
  assert.equal(igMod.isValidInstagramPlanHash(validPlanHash), true)
  assert.equal(igMod.isValidInstagramPlanHash('short'), false)
  assert.equal(igMod.isValidInstagramPlanHash('A'.repeat(64)), false)
  assert.throws(() => igMod.formatInstagramIfMatchHeader('bad-hash'))
  assert.equal(igMod.formatInstagramIfMatchHeader(validPlanHash), `"${validPlanHash}"`)

  let approveNetworkCalled = false
  await assert.rejects(
    igMod.approveOwnerInstagramPublish(STORE_ID, JOB_ID, 'invalid-hash', TOKEN, async () => {
      approveNetworkCalled = true
      throw new Error('must not call network with invalid plan_hash')
    }),
  )
  assert.equal(approveNetworkCalled, false, '[integrated-ig RC] invalid plan_hash must fail before network')

  let capturedApproveHeaders = null
  const approved = await igMod.approveOwnerInstagramPublish(
    STORE_ID,
    JOB_ID,
    validPlanHash,
    TOKEN,
    async (reqPath, opts) => {
      assert.equal(reqPath, `/owner/stores/${STORE_ID}/ad-jobs/${JOB_ID}/instagram/approve`)
      assert.equal(opts.method, 'POST')
      assert.equal(opts.accessToken, TOKEN)
      capturedApproveHeaders = opts.headers
      return {
        status: 200,
        data: {
          state: 'published',
          caption: '오늘 서울광장에서 따뜻한 빈대떡으로 만나요!',
          revision: 1,
          plan_hash: validPlanHash,
          image_sha256: IMAGE_SHA,
          media_id: 'ig_media_001',
        },
      }
    },
  )
  assert.equal(capturedApproveHeaders?.['If-Match'], `"${validPlanHash}"`)
  assert.equal(approved.state, 'published')

  const savedEnv = { ...process.env }
  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY
    const imgSrc = igMod.ownerInstagramPublishAssetImageSource(STORE_ID, JOB_ID, TOKEN)
    assert.equal(imgSrc.headers.Authorization, `Bearer ${TOKEN}`)
    assert.equal(imgSrc.headers['Cache-Control'], 'no-store')
    assert.throws(() => igMod.ownerInstagramPublishAssetImageSource(STORE_ID, JOB_ID, ''), { kind: 'configuration' })
    process.env.EXPO_PUBLIC_API_BASE_URL = 'http://insecure.example.invalid'
    assert.throws(() => igMod.ownerInstagramPublishAssetImageSource(STORE_ID, JOB_ID, TOKEN), { kind: 'configuration' })
  } finally {
    process.env = savedEnv
  }

  const uncertainApproveErr = igMod.classifyOwnerInstagramError(new ApiClientError('timeout', 'timeout'), 'approve')
  assert.equal(uncertainApproveErr.blocksRetry, true, '[integrated-ig RC] approve timeout must block automatic/manual re-approve')
  assert.equal(igMod.toOwnerPublishContractState(null, uncertainApproveErr), 'unknown')
}

async function runSeparationAndInstagramResidualChecks() {
  const profile = resolveRcValidationProfile()
  const scanFiles = [
    path.join(rootDir, 'App.tsx'),
    ...collectFiles(path.join(rootDir, 'src'), ['.ts', '.tsx']),
    ...collectFiles(path.join(rootDir, 'scripts'), ['.js', '.cjs', '.mjs']),
  ]
  const selfPath = fileURLToPath(import.meta.url)
  const read = rel => fs.readFileSync(path.join(rootDir, rel), 'utf8')

  if (profile === 'no-ig') {
    runNoIgRcInstagramBlockChecks(scanFiles, selfPath)
  } else {
    await runIntegratedIgRcContractChecks(scanFiles, selfPath, read)
  }

  // 3. Common PR #115 boundaries & profile-specific Instagram UI contract
  const appTsx = read('App.tsx')
  const backendAdFlow = read('src/pages/owner/BackendAdFlowScreens.tsx')
  const backendMgmt = read('src/pages/owner/BackendOwnerManagementScreens.tsx')
  const ownerDashboard = read('src/pages/owner/OwnerDashboardScreen.tsx')
  const truckScreen = read('src/pages/owner/TruckManagementScreen.tsx')
  const menuScreen = read('src/pages/owner/MenuManagementScreen.tsx')
  const adScreen = read('src/pages/owner/AdManagementScreen.tsx')

  assert.equal(appTsx.includes('PR #114'), false, 'App.tsx must not reference PR #114')
  assert.equal(appTsx.includes("if (ownerApiMode === 'backend') return"), false, 'App.tsx must not short-circuit OwnerTabNavigator in backend mode')
  assert.ok(appTsx.includes('if (!hasOwnerAccess) return <OwnerAccessRequiredScreen />'), 'OwnerTabNavigator must gate access on hasOwnerAccess')
  assert.ok(appTsx.includes('<OwnerTabs.Navigator'))
  assert.ok(appTsx.includes('OwnerDashboard'))
  assert.ok(appTsx.includes('OwnerTruck'))
  assert.ok(appTsx.includes('OwnerMenu'))
  assert.ok(appTsx.includes('OwnerAds'))
  assert.ok(appTsx.includes('onReady={() => setNavReady(true)}'), 'RootNavigationShell must wait for NavigationContainer onReady before restoring snapshot')
  assert.ok(appTsx.includes('snapshotLoaded'), 'RootNavigationShell must track snapshotLoaded state to avoid missing async restore')
  const ownerApiStateTsx = read('src/features/ownerApi/OwnerApiState.tsx')
  assert.ok(ownerApiStateTsx.includes('isPendingStoreFetch'), 'OwnerApiState must stay loading until initial store lookup settles for authenticated account')
  assert.ok(appTsx.includes('BackendStoreManagement'))
  assert.ok(appTsx.includes('BackendMenuManagement'))
  assert.ok(appTsx.includes('BackendScheduleManagement'))
  assert.ok(ownerDashboard.includes("navigation.navigate('OwnerAdCreator')"), 'OwnerDashboardScreen must navigate to OwnerAdCreator')
  assert.ok(adScreen.includes("navigation.navigate('OwnerAdCreator')"), 'AdManagementScreen must navigate to OwnerAdCreator')
  if (profile === 'no-ig') {
    assert.ok(backendAdFlow.includes('Instagram 게시 기능은 추후 지원 예정'))
    assert.ok(adScreen.includes('Instagram 게시 기능은 추후 지원 예정'))
  } else {
    assert.ok(backendAdFlow.includes('Instagram 게시'))
    assert.ok(backendAdFlow.includes('게시 승인 및 실행 (If-Match)'))
    assert.ok(backendAdFlow.includes('ConfirmModal'))
    assert.ok(adScreen.includes('Instagram 게시를 준비하고 승인할 수 있습니다'))
  }
  assert.ok(backendAdFlow.includes('createPreparedJpegUploadAttempt'))
  assert.ok(backendAdFlow.includes('readAndNormalizePickedPhoto'))
  assert.ok(backendAdFlow.includes('source={visibleSourcePreview}'))
  assert.ok(backendAdFlow.includes('clearUploadedSourceState'))
  assert.ok(backendAdFlow.includes('sourcePreviewRevision'))
  assert.ok(backendMgmt.includes('source={visiblePhotoPreview}'))
  assert.ok(backendMgmt.includes('registerAndPersistStorePhoto'))
  assert.ok(backendMgmt.includes('saveStoreAndReloadDetail'))
  assert.ok(backendMgmt.includes('createSourceAssetPreviewMapController'))
  assert.ok(backendMgmt.includes('clearStoreSessionState'))
  assert.ok(backendMgmt.includes('clearMenuSessionState'))
  assert.ok(backendMgmt.includes('expectedUpdatedAt'))
  assert.ok(truckScreen.includes('registerAndPersistStorePhoto'))
  assert.ok(truckScreen.includes('saveStoreAndReloadDetail'))
  assert.ok(truckScreen.includes('createSourceAssetPreviewController'))
  assert.ok(truckScreen.includes('clearStoreSessionState'))
  assert.ok(menuScreen.includes('createSourceAssetPreviewMapController'))
  assert.ok(menuScreen.includes('createSourceAssetPreviewController'))
  assert.ok(menuScreen.includes('clearMenuSessionState'))
  assert.ok(adScreen.includes('loadOwnerAdJobPage'))
  assert.ok(ownerDashboard.includes('selectedBackendStoreId'))
  for (const [label, content] of [
    ['OwnerDashboardScreen.tsx', ownerDashboard],
    ['TruckManagementScreen.tsx', truckScreen],
    ['MenuManagementScreen.tsx', menuScreen],
    ['AdManagementScreen.tsx', adScreen],
    ['BackendOwnerManagementScreens.tsx', backendMgmt],
  ]) {
    for (const jargon of ['실제 Backend', '실제 API', 'raw JPEG', 'PR #115']) {
      assert.equal(content.includes(jargon), false, `Developer jargon (${jargon}) must not appear in ${label}`)
    }
  }

  // All 4 copy fields remain intact
  for (const label of ['긴 SNS 게시글', '짧은 SNS 게시글', '해시태그', '랜딩 페이지 소개', '긴 게시글 복사', '짧은 게시글 복사', '해시태그 복사', '랜딩 소개 복사']) {
    assert.ok(backendAdFlow.includes(label), `Missing copy section/control: ${label}`)
  }

  // Verify package.json has expo-image-manipulator and no test:pr114-pr115-integration
  const pkgJson = JSON.parse(read('package.json'))
  assert.ok(typeof pkgJson.dependencies['expo-image-manipulator'] === 'string')
  assert.equal('test:pr114-pr115-integration' in pkgJson.scripts, false)
  assert.ok('test:pr115-rc' in pkgJson.scripts)
  return profile
}

async function runStoreRepresentativePhotoRegressionTests() {
  const savedEnv = { ...process.env }
  process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY
  try {
    // 1. Full flow: normalize -> POST /source-assets -> PATCH /owner/stores/{id} (photo_asset_id) -> GET /owner/stores/{id} -> authenticated image source
    const uprightJpeg = buildSyntheticJpeg(1200, 900, 1)
    const norm = await readAndNormalizePickedPhoto('file://store-cover.jpg', {
      mimeHint: 'image/jpeg',
      readBytes: async () => uprightJpeg,
      adapter: null,
    })
    assert.equal(norm.ok, true)
    const attempt = createPreparedJpegUploadAttempt(STORE_ID, norm.prepared, 'store-photo:full:1')

    const calls = []
    const fullFlowRequester = async (reqPath, opts) => {
      calls.push({ method: opts.method, path: reqPath, body: opts.body, headers: opts.headers })
      if (opts.method === 'POST' && reqPath === `/owner/stores/${STORE_ID}/source-assets`) {
        return { status: 201, data: { replayed: false, item: { ...SAMPLE_ASSET, id: ASSET_ID_2, byte_length: uprightJpeg.byteLength, width: 1200, height: 900 } } }
      }
      if (opts.method === 'PATCH' && reqPath === `/owner/stores/${STORE_ID}`) {
        const parsed = JSON.parse(opts.body)
        assert.equal(parsed.photo_asset_id, ASSET_ID_2, 'Store PATCH must send photo_asset_id')
        assert.equal('image_asset_id' in parsed, false, 'Store PATCH must NEVER send menu image_asset_id')
        assert.equal(parsed.expected_updated_at, SAMPLE_STORE.updated_at)
        return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: ASSET_ID_2, updated_at: '2026-12-17T03:00:00Z' } } }
      }
      if (opts.method === 'GET' && reqPath === `/owner/stores/${STORE_ID}`) {
        return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: ASSET_ID_2, updated_at: '2026-12-17T03:00:00Z' } } }
      }
      throw new Error(`Unexpected request: ${opts.method} ${reqPath}`)
    }

    const res = await registerAndPersistStorePhoto(
      STORE_ID,
      attempt,
      SAMPLE_STORE.updated_at,
      TOKEN,
      { requester: fullFlowRequester },
    )
    assert.equal(res.status, 'completed')
    assert.equal(res.uploadedAsset.id, ASSET_ID_2)
    assert.equal(res.reloadedStore.photoAssetId, ASSET_ID_2)
    assert.deepEqual(calls.map(c => `${c.method} ${c.path}`), [
      `POST /owner/stores/${STORE_ID}/source-assets`,
      `PATCH /owner/stores/${STORE_ID}`,
      `GET /owner/stores/${STORE_ID}`,
    ])
    const storePreviewSource = ownerSourceAssetImageSource(STORE_ID, res.reloadedStore.photoAssetId, TOKEN)
    assert.deepEqual(storePreviewSource, {
      uri: `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID_2}/content`,
      headers: { Authorization: `Bearer ${TOKEN}`, 'Cache-Control': 'no-store' },
      cache: 'reload',
    })

    // 2. Upload succeeds (201) but store PATCH fails -> MUST NOT report overall success
    const norm2 = await readAndNormalizePickedPhoto('file://store-cover-2.jpg', {
      mimeHint: 'image/jpeg',
      readBytes: async () => uprightJpeg,
      adapter: null,
    })
    assert.equal(norm2.ok, true)
    const attempt2 = createPreparedJpegUploadAttempt(STORE_ID, norm2.prepared, 'store-photo:patch-fail:1')
    const failPatchRequester = async (reqPath, opts) => {
      if (opts.method === 'POST' && reqPath === `/owner/stores/${STORE_ID}/source-assets`) {
        return { status: 201, data: { replayed: false, item: { ...SAMPLE_ASSET, id: ASSET_ID_2 } } }
      }
      if (opts.method === 'PATCH' && reqPath === `/owner/stores/${STORE_ID}`) {
        throw new ApiClientError('conflict', 'http', 409, 'VERSION_CONFLICT')
      }
      throw new Error(`Unexpected request: ${opts.method} ${reqPath}`)
    }
    const patchFailed = await registerAndPersistStorePhoto(
      STORE_ID,
      attempt2,
      SAMPLE_STORE.updated_at,
      TOKEN,
      { requester: failPatchRequester },
    )
    assert.equal(patchFailed.status, 'store-save-failed')
    assert.equal(patchFailed.uploadedAsset.id, ASSET_ID_2)
    assert.equal(patchFailed.error instanceof ApiClientError && patchFailed.error.status, 409)

    // 3. Upload succeeds + PATCH returns 200 but backend detail still has photo_asset_id NULL -> store-save-mismatch
    const norm3 = await readAndNormalizePickedPhoto('file://store-cover-3.jpg', {
      mimeHint: 'image/jpeg',
      readBytes: async () => uprightJpeg,
      adapter: null,
    })
    assert.equal(norm3.ok, true)
    const attempt3 = createPreparedJpegUploadAttempt(STORE_ID, norm3.prepared, 'store-photo:mismatch:1')
    const mismatchRequester = async (reqPath, opts) => {
      if (opts.method === 'POST') return { status: 201, data: { replayed: false, item: { ...SAMPLE_ASSET, id: ASSET_ID_2 } } }
      if (opts.method === 'PATCH') return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: null } } }
      if (opts.method === 'GET') return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: null } } }
      throw new Error(`Unexpected request: ${opts.method} ${reqPath}`)
    }
    const mismatchRes = await registerAndPersistStorePhoto(STORE_ID, attempt3, SAMPLE_STORE.updated_at, TOKEN, { requester: mismatchRequester })
    assert.equal(mismatchRes.status, 'store-save-mismatch')

    // 4. Upload succeeds + PATCH succeeds + detail GET fails -> detail-reload-failed
    const norm4 = await readAndNormalizePickedPhoto('file://store-cover-4.jpg', {
      mimeHint: 'image/jpeg',
      readBytes: async () => uprightJpeg,
      adapter: null,
    })
    assert.equal(norm4.ok, true)
    const attempt4 = createPreparedJpegUploadAttempt(STORE_ID, norm4.prepared, 'store-photo:reload-fail:1')
    const reloadFailRequester = async (reqPath, opts) => {
      if (opts.method === 'POST') return { status: 201, data: { replayed: false, item: { ...SAMPLE_ASSET, id: ASSET_ID_2 } } }
      if (opts.method === 'PATCH') return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: ASSET_ID_2 } } }
      if (opts.method === 'GET') throw new ApiClientError('unavailable', 'http', 503)
      throw new Error(`Unexpected request: ${opts.method} ${reqPath}`)
    }
    const reloadFailRes = await registerAndPersistStorePhoto(STORE_ID, attempt4, SAMPLE_STORE.updated_at, TOKEN, { requester: reloadFailRequester })
    assert.equal(reloadFailRes.status, 'detail-reload-failed')
    assert.equal(reloadFailRes.savedStore.photoAssetId, ASSET_ID_2)

    // 5. saveStoreAndReloadDetail unlinks photo_asset_id=null and reloads detail
    const unlinkCalls = []
    const unlinkRes = await saveStoreAndReloadDetail(
      STORE_ID,
      { name: SAMPLE_STORE.name, photoAssetId: null, expectedUpdatedAt: SAMPLE_STORE.updated_at },
      TOKEN,
      {
        requester: async (reqPath, opts) => {
          unlinkCalls.push(`${opts.method} ${reqPath}`)
          if (opts.method === 'PATCH') {
            const body = JSON.parse(opts.body)
            assert.equal(body.photo_asset_id, null)
            assert.equal('image_asset_id' in body, false)
            return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: null, updated_at: '2026-12-17T04:00:00Z' } } }
          }
          if (opts.method === 'GET') {
            return { status: 200, data: { item: { ...SAMPLE_STORE, photo_asset_id: null, updated_at: '2026-12-17T04:00:00Z' } } }
          }
          throw new Error(`Unexpected: ${opts.method} ${reqPath}`)
        },
      },
    )
    assert.equal(unlinkRes.status, 'completed')
    assert.equal(unlinkRes.reloadedStore.photoAssetId, null)
    assert.deepEqual(unlinkCalls, [`PATCH /owner/stores/${STORE_ID}`, `GET /owner/stores/${STORE_ID}`])
  } finally {
    process.env = savedEnv
  }
}

async function runMenuPhotoRegressionTests() {
  const savedEnv = { ...process.env }
  const originalCreateUrl = URL.createObjectURL
  const originalRevokeUrl = URL.revokeObjectURL
  const activeBlobUrls = new Set()

  URL.createObjectURL = (blob) => {
    const url = originalCreateUrl(blob)
    activeBlobUrls.add(url)
    return url
  }
  URL.revokeObjectURL = (url) => {
    assert.ok(activeBlobUrls.delete(url), `Double-revoked menu blob URL: ${url}`)
    originalRevokeUrl(url)
  }

  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY

    // 1. Menu POST / PATCH DTO sends image_asset_id and NEVER photo_asset_id
    const menuPayloads = []
    const menuRequester = async (reqPath, opts) => {
      menuPayloads.push({ method: opts.method, path: reqPath, body: JSON.parse(opts.body) })
      if (opts.method === 'POST') return { status: 201, data: { replayed: false, item: { ...SAMPLE_MENU, image_asset_id: ASSET_ID } } }
      return { status: 200, data: { item: { ...SAMPLE_MENU, image_asset_id: JSON.parse(opts.body).image_asset_id ?? null } } }
    }
    await createOwnerManagedMenu(STORE_ID, { name: '녹두 빈대떡', price: 6000, imageAssetId: ASSET_ID }, 'menu:photo:create', TOKEN, menuRequester)
    assert.equal(menuPayloads[0].body.image_asset_id, ASSET_ID)
    assert.equal('photo_asset_id' in menuPayloads[0].body, false)

    await patchOwnerManagedMenu(STORE_ID, MENU_ID, { imageAssetId: ASSET_ID_2, expectedUpdatedAt: SAMPLE_MENU.updated_at }, TOKEN, menuRequester)
    assert.equal(menuPayloads[1].body.image_asset_id, ASSET_ID_2)
    assert.equal('photo_asset_id' in menuPayloads[1].body, false)

    await patchOwnerManagedMenu(STORE_ID, MENU_ID, { imageAssetId: null, expectedUpdatedAt: SAMPLE_MENU.updated_at }, TOKEN, menuRequester)
    assert.equal(menuPayloads[2].body.image_asset_id, null)

    // 2. Android Native menu preview map controller (0 Blob fetches, cache reload + Authorization)
    let nativeBlobCalls = 0
    const nativeMap = createSourceAssetPreviewMapController(false, async () => {
      nativeBlobCalls += 1
      throw new Error('Native menu preview map must not use blobFetcher')
    })
    const nativeSources = await nativeMap.sync(STORE_ID, [
      { key: MENU_ID, assetId: ASSET_ID },
      { key: 'menu-no-photo', assetId: null },
    ], TOKEN)
    assert.equal(nativeBlobCalls, 0)
    assert.deepEqual(nativeSources[MENU_ID], {
      uri: `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID}/content`,
      headers: { Authorization: `Bearer ${TOKEN}`, 'Cache-Control': 'no-store' },
      cache: 'reload',
    })
    assert.equal('menu-no-photo' in nativeSources, false)

    // Replacing menu photo updates URI; clearing on store switch/logout removes all
    const nativeReplaced = await nativeMap.sync(STORE_ID, [{ key: MENU_ID, assetId: ASSET_ID_2 }], TOKEN)
    assert.equal(nativeReplaced[MENU_ID]?.uri, `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID_2}/content`)
    nativeMap.clear()
    assert.deepEqual(nativeMap.sources, {})

    // 3. Web menu preview map controller Blob URL lifecycle (create, replace->revoke, remove->revoke, clear->revoke, stale abort)
    let webCalls = 0
    const webMap = createSourceAssetPreviewMapController(true, async (_storeId, _assetId, _token, signal) => {
      webCalls += 1
      if (signal?.aborted) throw new Error('aborted')
      return new Blob([VALID_JPEG], { type: 'image/jpeg' })
    })
    const web1 = await webMap.sync(STORE_ID, [{ key: MENU_ID, assetId: ASSET_ID }], TOKEN)
    assert.equal(webCalls, 1)
    assert.ok(web1[MENU_ID]?.uri.startsWith('blob:'))
    assert.equal(activeBlobUrls.size, 1)

    const web2 = await webMap.sync(STORE_ID, [{ key: MENU_ID, assetId: ASSET_ID_2 }], TOKEN)
    assert.equal(webCalls, 2)
    assert.ok(web2[MENU_ID]?.uri.startsWith('blob:') && web2[MENU_ID].uri !== web1[MENU_ID].uri)
    assert.equal(activeBlobUrls.size, 1, 'Menu photo replacement must revoke previous Web Blob URL')

    // Unlink photo -> revokes Blob URL
    const webUnlinked = await webMap.sync(STORE_ID, [{ key: MENU_ID, assetId: null }], TOKEN)
    assert.deepEqual(webUnlinked, {})
    assert.equal(activeBlobUrls.size, 0)

    // Store switch / logout / empty token clears all
    await webMap.sync(STORE_ID, [{ key: MENU_ID, assetId: ASSET_ID }], TOKEN)
    assert.equal(activeBlobUrls.size, 1)
    const afterLogout = await webMap.sync(STORE_ID, [{ key: MENU_ID, assetId: ASSET_ID }], '')
    assert.deepEqual(afterLogout, {})
    assert.equal(activeBlobUrls.size, 0, 'Empty token / logout must revoke all menu Blob URLs')
  } finally {
    process.env = savedEnv
    URL.createObjectURL = originalCreateUrl
    URL.revokeObjectURL = originalRevokeUrl
    for (const url of activeBlobUrls) originalRevokeUrl(url)
  }
}

async function runOriginalJpegPreviewRegressionTests() {
  const savedEnv = { ...process.env }
  const originalCreateUrl = URL.createObjectURL
  const originalRevokeUrl = URL.revokeObjectURL
  const activeBlobUrls = new Set()

  URL.createObjectURL = (blob) => {
    const url = originalCreateUrl(blob)
    activeBlobUrls.add(url)
    return url
  }
  URL.revokeObjectURL = (url) => {
    assert.ok(activeBlobUrls.delete(url), `Double-revoked original preview blob URL: ${url}`)
    originalRevokeUrl(url)
  }

  try {
    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY

    // Stale in-flight Web preview fetch must be aborted and never leak Blob URL after logout / store switch / permission denial
    let resolveSlowFetch = null
    let observedAborted = false
    const webPreview = createSourceAssetPreviewController(true, (_storeId, _assetId, _token, signal) => new Promise((resolve) => {
      signal?.addEventListener('abort', () => { observedAborted = true })
      resolveSlowFetch = () => resolve(new Blob([VALID_JPEG], { type: 'image/jpeg' }))
    }))

    const inFlight = webPreview.load(STORE_ID, ASSET_ID, TOKEN)
    // Simulate logout or store switch before fetch settles
    webPreview.clear()
    assert.equal(observedAborted, true, 'clear() must abort in-flight original JPEG preview fetch')
    resolveSlowFetch()
    const settled = await inFlight
    assert.equal(settled, null, 'Stale in-flight preview load must resolve to null after clear()')
    assert.equal(webPreview.source, null)
    assert.equal(activeBlobUrls.size, 0, 'Stale in-flight preview must never leak Blob URLs')
  } finally {
    process.env = savedEnv
    URL.createObjectURL = originalCreateUrl
    URL.revokeObjectURL = originalRevokeUrl
    for (const url of activeBlobUrls) originalRevokeUrl(url)
  }
}

async function main() {
  await runApiAndTimeoutTests()
  await runPreviewControllerTests()
  await runStoreRepresentativePhotoRegressionTests()
  await runMenuPhotoRegressionTests()
  await runOriginalJpegPreviewRegressionTests()
  await runNormalizationAndRetryReuseTests()
  const rcProfile = await runSeparationAndInstagramResidualChecks()
  console.log(`PR #115 RC validation [profile=${rcProfile}]: separation, Instagram contract (${rcProfile}), store photo registration/detail reload, menu photo preview map, original JPEG preview lifecycle, 60s upload-only timeout & retry byte/key reuse passed`)
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
