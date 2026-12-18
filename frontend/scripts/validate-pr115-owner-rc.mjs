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
  getOwnerSourceAsset,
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

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const STORE_ID = '10000000-0000-4000-8000-000000000001'
const OTHER_STORE_ID = '10000000-0000-4000-8000-000000000002'
const MENU_ID = '20000000-0000-4000-8000-000000000001'
const SESSION_ID = '30000000-0000-4000-8000-000000000001'
const JOB_ID = '40000000-0000-4000-8000-000000000001'
const ASSET_ID = '50000000-0000-4000-8000-0000000000ab'
const IMAGE_SHA = 'b'.repeat(64)
const IDEMPOTENCY_KEY = 'frontend:pr115:rc:0001'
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

async function runApiLayerAndTimeoutTests() {
  // Default API timeout must remain 12,000ms; source JPEG upload timeout must be 60,000ms
  assert.equal(OWNER_API_TIMEOUT_MS, 12_000, 'Default authenticated owner API timeout must remain 12s')
  assert.equal(OWNER_SOURCE_JPEG_UPLOAD_TIMEOUT_MS, 60_000, 'Source JPEG upload timeout must be 60s')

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

  // Verify view=management, expected_updated_at, Idempotency-Key, 204 DELETE, and timeout scoping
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
    if (reqPath === `/owner/stores/${STORE_ID}/source-assets/${ASSET_ID}` && opts.method === 'GET') return { status: 200, data: { item: SAMPLE_ASSET } }
    throw new Error(`Unexpected json request: ${opts.method} ${reqPath}`)
  }
  const deleteCalls = []
  const noContentRequester = async (reqPath, opts) => {
    deleteCalls.push({ path: reqPath, method: opts.method, timeoutMs: opts.timeoutMs })
    return { status: 204, data: undefined }
  }

  await getOwnerManagedStore(STORE_ID, TOKEN, jsonRequester)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'Non-upload store GET must keep default timeout')
  await patchOwnerManagedStore(STORE_ID, { name: '수정 트럭', expectedUpdatedAt: SAMPLE_STORE.updated_at }, TOKEN, jsonRequester)
  assert.equal(JSON.parse(recorded.at(-1).body).expected_updated_at, SAMPLE_STORE.updated_at)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'Non-upload store PATCH must keep default timeout')
  await deleteOwnerManagedStore(STORE_ID, TOKEN, noContentRequester)

  await listOwnerManagedMenus(STORE_ID, TOKEN, { limit: 20 }, jsonRequester)
  assert.match(recorded.at(-1).path, /view=management/)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  const createdMenu = await createOwnerManagedMenu(STORE_ID, { name: '녹두 빈대떡', price: 6000, isFeatured: true, imageAssetId: ASSET_ID }, IDEMPOTENCY_KEY, TOKEN, jsonRequester)
  assert.equal(createdMenu.status, 201)
  assert.equal(recorded.at(-1).headers['Idempotency-Key'], IDEMPOTENCY_KEY)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  await patchOwnerManagedMenu(STORE_ID, MENU_ID, { isSoldOut: true, expectedUpdatedAt: SAMPLE_MENU.updated_at }, TOKEN, jsonRequester)
  assert.equal('currency' in JSON.parse(recorded.at(-1).body), false)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  await deleteOwnerManagedMenu(STORE_ID, MENU_ID, TOKEN, noContentRequester)

  await listOwnerManagedSessions(STORE_ID, TOKEN, { limit: 20 }, jsonRequester)
  assert.match(recorded.at(-1).path, /view=management/)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  await createOwnerManagedSession(STORE_ID, { startAt: '2026-12-18T11:00:00+09:00', endAt: '2026-12-18T18:00:00+09:00', placeName: '서울광장 북측' }, IDEMPOTENCY_KEY, TOKEN, jsonRequester)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  await patchOwnerManagedSession(STORE_ID, SESSION_ID, { earlyEndAt: '2026-12-18T16:00:00+09:00', expectedUpdatedAt: SAMPLE_SESSION.updated_at }, TOKEN, jsonRequester)
  assert.equal(recorded.at(-1).timeoutMs, undefined)
  await deleteOwnerManagedSession(STORE_ID, SESSION_ID, TOKEN, noContentRequester)
  assert.equal(deleteCalls.length, 3)
  assert.ok(deleteCalls.every(c => c.timeoutMs === undefined), 'DELETE requests must keep default timeout')

  await getOwnerSourceAsset(STORE_ID, ASSET_ID, TOKEN, jsonRequester)
  assert.equal(recorded.at(-1).timeoutMs, undefined, 'GET source-asset metadata must keep default timeout')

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

  // P1 #2: ONLY uploadOwnerSourceJpeg applies 60s timeout
  const uploaded = await uploadOwnerSourceJpeg(STORE_ID, VALID_JPEG, IDEMPOTENCY_KEY, TOKEN, { mimeHint: 'image/jpeg' }, jsonRequester)
  assert.equal(uploaded.status, 201)
  assert.equal(uploaded.item.id, ASSET_ID)
  assert.equal(recorded.at(-1).headers['Content-Type'], 'image/jpeg')
  assert.equal(recorded.at(-1).headers['Idempotency-Key'], IDEMPOTENCY_KEY)
  assert.equal(recorded.at(-1).timeoutMs, 60_000, 'Source JPEG upload MUST apply 60s timeout')

  // 3. source_asset_id connected into POST /owner/stores/{store_id}/ad-jobs (keeps default timeout)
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
  let capturedAdSubmitTimeout = 'unset'
  await submitOwnerAdJob(
    STORE_ID,
    { menuIds: [MENU_ID], featuredMenuId: MENU_ID, sessionId: SESSION_ID, sourceAssetId: ASSET_ID, mood: '따뜻한 겨울', promotion: '할인' },
    IDEMPOTENCY_KEY,
    TOKEN,
    async (_p, opts) => {
      capturedAdSubmitBody = JSON.parse(opts.body)
      capturedAdSubmitTimeout = opts.timeoutMs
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
  assert.equal(capturedAdSubmitTimeout, undefined, 'Ad job submit must keep default timeout')

  // 4. Error classification: 401/403/404/409/413/415/422/429/503 strictly separated
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 401), '매장').kind, 'auth')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 403), '매장').kind, 'forbidden')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 404), '매장').kind, 'not-found')
  const conflictVer = classifyOwnerManagementError(new ApiClientError('x', 'http', 409, 'VERSION_CONFLICT'), '매장')
  assert.equal(conflictVer.kind, 'conflict')
  assert.match(conflictVer.message, /먼저 변경/)
  const conflictOverlap = classifyOwnerManagementError(new ApiClientError('x', 'http', 409, 'SESSION_OVERLAP'), '일정')
  assert.equal(conflictOverlap.kind, 'conflict')
  assert.match(conflictOverlap.message, /겹칩니다/)
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 413), '사진').kind, 'validation')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 415), '사진').kind, 'validation')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 429), '사진').kind, 'busy')
  assert.equal(classifyOwnerManagementError(new ApiClientError('x', 'http', 503), '매장').kind, 'unavailable')
}

async function runAndroidAndWebPreviewControllerTests() {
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

    // P1 #1A: Native (Android/iOS, useBlobFetch=false) builds authenticated Image source directly
    // and NEVER downloads a 10MiB Blob!
    let nativeBlobDownloads = 0
    const nativePreview = createSourceAssetPreviewController(false, async () => {
      nativeBlobDownloads += 1
      return new Blob([VALID_JPEG], { type: 'image/jpeg' })
    })
    const nativeSource = await nativePreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.equal(nativeBlobDownloads, 0, 'Android/Native preview must NEVER download Blob')
    assert.deepEqual(nativeSource, {
      uri: `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID}/content`,
      headers: {
        Authorization: `Bearer ${TOKEN}`,
        Accept: 'image/jpeg',
        'Cache-Control': 'no-store',
      },
    })
    assert.equal(nativePreview.uri, `${GATEWAY}/owner/stores/${STORE_ID}/source-assets/${ASSET_ID}/content`)
    assert.deepEqual(nativePreview.source, nativeSource)
    assert.equal(nativeSource.uri.includes(TOKEN), false, 'Access token must NEVER be placed in URL')

    // Clearing releases authenticated source & URI immediately (account/store switch / unmount)
    nativePreview.clear()
    assert.equal(nativePreview.uri, null)
    assert.equal(nativePreview.source, null)

    // Native fails closed on non-HTTPS URL or invalid token/UUID
    process.env.EXPO_PUBLIC_API_BASE_URL = 'http://insecure.example.invalid'
    assert.throws(() => ownerSourceAssetImageSource(STORE_ID, ASSET_ID, TOKEN), { kind: 'configuration' })
    const insecureResult = await nativePreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.equal(insecureResult, null)
    assert.equal(nativeBlobDownloads, 0)

    process.env.EXPO_PUBLIC_API_BASE_URL = GATEWAY
    assert.throws(() => ownerSourceAssetImageSource(STORE_ID, ASSET_ID, 'bad\ntoken'), { kind: 'configuration' })
    assert.throws(() => ownerSourceAssetImageSource('not-uuid', ASSET_ID, TOKEN), { kind: 'configuration' })

    // P1 #1B: Web (useBlobFetch=true) fetches Blob Object URL and revokes cleanly
    let webBlobDownloads = 0
    const webPreview = createSourceAssetPreviewController(true, async () => {
      webBlobDownloads += 1
      return new Blob([VALID_JPEG], { type: 'image/jpeg' })
    })
    const s1 = await webPreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.equal(webBlobDownloads, 1)
    assert.ok(s1 && s1.uri.startsWith('blob:') && !('headers' in s1))
    assert.equal(activeBlobUrls.size, 1)
    const s2 = await webPreview.load(STORE_ID, ASSET_ID, TOKEN)
    assert.ok(s2 && s2.uri !== s1.uri)
    assert.equal(activeBlobUrls.size, 1, 'Replacing Web preview must revoke previous Object URL')
    webPreview.clear()
    assert.equal(activeBlobUrls.size, 0, 'clear() must revoke active Object URL')
    assert.equal(webPreview.source, null)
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

async function runNormalizationAndNativeAdapterTests() {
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

  const bigRot6 = computeNormalizedJpegDimensions(6000, 4000, 6)
  assert.equal(bigRot6.orientedWidth, 4000)
  assert.equal(bigRot6.orientedHeight, 6000)
  assert.equal(bigRot6.targetHeight, SOURCE_JPEG_MAX_EDGE)
  assert.ok(bigRot6.targetWidth * bigRot6.targetHeight <= SOURCE_JPEG_MAX_PIXELS)

  // Preserved bytes + 60s timeout across retries + key-only rotation on 409 EXPIRED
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
  assert.equal(encodeCalls.length, 3)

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
      bytes: bodyCopy,
    })
    callIndex += 1
    if (callIndex === 1) throw new ApiClientError('timed out', 'timeout')
    if (callIndex === 2) throw new ApiClientError('expired', 'http', 409, 'SOURCE_UPLOAD_EXPIRED')
    return {
      status: 201,
      data: {
        replayed: false,
        item: { ...SAMPLE_ASSET, byte_length: bodyCopy.byteLength, width: attempt.width, height: attempt.height, sha256: serverComputedSha },
      },
    }
  }

  await assert.rejects(() => attempt.upload(TOKEN, {}, retryRequester), err => err.kind === 'timeout')
  await assert.rejects(() => attempt.retry(TOKEN, {}, retryRequester), err => err.backendCode === 'SOURCE_UPLOAD_EXPIRED')
  const rotatedKey = 'frontend:pr115:rc:0002'
  attempt.rotateKeyForExpiredReservation(rotatedKey)
  const done = await attempt.retry(TOKEN, {}, retryRequester)
  assert.equal(done.item.sha256, serverComputedSha)
  assert.equal(attempt.hasPreservedBytes, false)
  assert.equal(sentPayloads.length, 3)
  for (const payload of sentPayloads) {
    assert.equal(payload.timeoutMs, 60_000, 'Every source upload retry must use 60s timeout')
    assert.deepEqual(payload.bytes, originalSnapshot)
  }

  // Native expo-image-manipulator adapter EXIF 1..8 & cleanup verification
  assert.deepEqual(exifOrientationToManipulatorActions(1), [])
  assert.deepEqual(exifOrientationToManipulatorActions(5), [{ rotate: 90 }, { flip: 'horizontal' }])
  assert.deepEqual(exifOrientationToManipulatorActions(6), [{ rotate: 90 }])
  assert.deepEqual(exifOrientationToManipulatorActions(8), [{ rotate: 270 }])

  const tempFiles = new Map()
  const cleanedTempUris = []
  let releasedContexts = 0
  let releasedRefs = 0
  const recordedOps = []
  const nativeMock = {
    SaveFormat: { JPEG: 'jpeg' },
    ImageManipulator: {
      manipulate(uri) {
        const ops = []
        let curW = 4000
        let curH = 6000
        const ctx = {
          rotate(deg) { ops.push({ rotate: deg }); return ctx },
          flip(dir) { ops.push({ flip: dir }); return ctx },
          resize({ width, height }) { ops.push({ resize: { width, height } }); curW = width ?? curW; curH = height ?? curH; return ctx },
          release() { releasedContexts += 1 },
          async renderAsync() {
            return {
              width: curW,
              height: curH,
              release() { releasedRefs += 1 },
              async saveAsync({ compress }) {
                recordedOps.push({ uri, ops: [...ops], compress, outW: curW, outH: curH })
                const outUri = `file:///cache/ImageManipulator/out-${recordedOps.length}.jpg`
                const outBytes = buildSyntheticJpeg(curW, curH, 1, compress > 0.88 ? SOURCE_JPEG_MAX_BYTES + 2048 : 256)
                tempFiles.set(outUri, outBytes)
                return { uri: outUri, width: curW, height: curH }
              },
            }
          },
        }
        return ctx
      },
    },
  }
  const nativeAdapter = createExpoImageManipulatorAdapter('file:///picked/huge-rot6.jpg', {
    module: nativeMock,
    readBytes: async u => tempFiles.get(u),
    cleanupTempFile: async u => { cleanedTempUris.push(u); tempFiles.delete(u) },
    decoderOrientationPolicy: 'native-auto',
  })
  const nativeRes = await normalizePickedImageToJpeg(buildSyntheticJpeg(6000, 4000, 6), { mimeHint: 'image/jpeg', adapter: nativeAdapter })
  assert.equal(nativeRes.ok, true)
  assert.equal(nativeRes.prepared.width, 2730)
  assert.equal(nativeRes.prepared.height, 4096)
  assert.deepEqual(cleanedTempUris, ['file:///cache/ImageManipulator/out-1.jpg'])
  assert.ok(releasedContexts >= 3 && releasedRefs >= 3)
  await nativeRes.prepared.cleanupTempFile?.()
  assert.ok(cleanedTempUris.includes('file:///cache/ImageManipulator/out-2.jpg'))

  // No-adapter fallback still fails closed for PNG/rotated
  const failClosedPng = await readAndNormalizePickedPhoto('file://pic.png', {
    mimeHint: 'image/png',
    readBytes: async () => PNG_BYTES,
    adapter: null,
  })
  assert.equal(failClosedPng.ok, false)
  assert.equal(failClosedPng.code, 'CONVERTER_UNAVAILABLE')
}

function runRcBoundaryAndNoInstagramChecks() {
  const read = (rel) => fs.readFileSync(path.join(rootDir, rel), 'utf8')
  const exists = (rel) => fs.existsSync(path.join(rootDir, rel))

  // PR #114 Instagram modules MUST NOT exist in this RC
  assert.equal(exists('src/api/ownerSnsPublish.ts'), false, 'ownerSnsPublish.ts must be excluded from RC')
  assert.equal(exists('src/components/owner/OwnerInstagramPublishSection.tsx'), false, 'OwnerInstagramPublishSection must be excluded from RC')
  assert.equal(exists('scripts/validate-pr114-pr115-integration.mjs'), false, 'PR #114 integration test must be excluded from RC')

  const appTsx = read('App.tsx')
  const backendAdFlow = read('src/pages/owner/BackendAdFlowScreens.tsx')
  const backendMgmt = read('src/pages/owner/BackendOwnerManagementScreens.tsx')
  const ownerMgmtApi = read('src/api/ownerManagement.ts')
  const pickerMod = read('src/features/ownerApi/sourceJpegPicker.ts')

  // No PR #114 / /sns/* / /instagram/prepare|approve calls anywhere in RC files
  for (const [name, content] of [
    ['App.tsx', appTsx],
    ['BackendAdFlowScreens.tsx', backendAdFlow],
    ['BackendOwnerManagementScreens.tsx', backendMgmt],
    ['ownerManagement.ts', ownerMgmtApi],
    ['sourceJpegPicker.ts', pickerMod],
  ]) {
    assert.equal(content.includes('ownerSnsPublish'), false, `${name} must not reference ownerSnsPublish`)
    assert.equal(content.includes('OwnerInstagramPublishSection'), false, `${name} must not reference OwnerInstagramPublishSection`)
    assert.equal(/\/sns\//u.test(content), false, `${name} must not contain /sns/* call`)
    assert.equal(/\/instagram\/(?:prepare|approve)/u.test(content), false, `${name} must not contain /instagram/prepare or /approve`)
    assert.equal(content.includes('PR #114'), false, `${name} must not mention PR #114`)
  }

  // PR #115 features present
  assert.ok(appTsx.includes('BackendStoreManagement'))
  assert.ok(appTsx.includes('BackendMenuManagement'))
  assert.ok(appTsx.includes('BackendScheduleManagement'))
  assert.ok(backendMgmt.includes('expectedUpdatedAt'))
  assert.ok(backendAdFlow.includes('createPreparedJpegUploadAttempt'))
  assert.ok(backendAdFlow.includes('readAndNormalizePickedPhoto'))
  // Disabled Instagram card preserved
  assert.ok(backendAdFlow.includes('SNS 게시 (Backend HTTP 연동 대기)'))
  // Package dependencies
  const pkgJson = JSON.parse(read('package.json'))
  assert.ok(typeof pkgJson.dependencies['expo-image-manipulator'] === 'string')
  assert.equal('test:pr114-pr115-integration' in pkgJson.scripts, false)
}

async function main() {
  await runApiLayerAndTimeoutTests()
  await runAndroidAndWebPreviewControllerTests()
  await runNormalizationAndNativeAdapterTests()
  runRcBoundaryAndNoInstagramChecks()
  console.log('PR #115-only Frontend RC validation: management CRUD, source JPEG normalization & 60s upload timeout, Android auth-header preview without Blob download, source_asset_id, and PR #114/Instagram exclusion passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
