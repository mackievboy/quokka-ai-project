const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const { ApiClientError } = require('../src/api/client.ts')
const { parseBackendError } = require('../src/api/errors.ts')
const {
  adaptPublicMenuPage,
  adaptPublicStoreDetail,
  adaptPublicStorePage,
  parsePublicMenuPage,
  parsePublicStoreDetail,
  parsePublicStorePage,
} = require('../src/api/adapters/publicReadAdapter.ts')
const {
  buildPublicMenuListPath,
  buildPublicStoreDetailPath,
  buildPublicStoreListPath,
  classifyPublicReadError,
  createPublicReadDataSource,
  fetchPublicMenuPage,
  fetchPublicMenuPageWithCursorRecovery,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
  restartPublicStoreSearch,
} = require('../src/api/publicRead.ts')

const fixturePath = path.resolve(__dirname, 'fixtures/public-read.json')
const fixtures = JSON.parse(fs.readFileSync(fixturePath, 'utf8'))
const clone = (value) => structuredClone(value)

async function main() {

// 빈 목록은 오류나 가짜 항목으로 바꾸지 않습니다.
const emptyPage = adaptPublicStorePage(parsePublicStorePage(clone(fixtures.emptyStores)))
assert.deepEqual(emptyPage, { items: [], nextCursor: null })

// null, false, true 및 null, 0 거리를 서로 구분합니다.
const storePage = adaptPublicStorePage(parsePublicStorePage(clone(fixtures.stores)))
assert.deepEqual(storePage.items.map((item) => item.isOpen), [null, false, true])
assert.deepEqual(storePage.items.map((item) => item.distanceM), [null, 0, 125])
assert.deepEqual(storePage.items.map((item) => item.imageUrl), [null, null, null])
assert.equal(storePage.items[2].displayLocation.latitude, 0)
assert.equal(storePage.items[2].displayLocation.longitude, 0)
assert.equal(storePage.nextCursor, 'stores-cursor+/=')
assert.equal('rating' in storePage.items[0], false)
assert.equal('reviewCount' in storePage.items[0], false)

// #52 opt-in: 버전이 있는 HTTPS 썸네일 URL을 목록·상세로 전달하되 위험 URL은 거부합니다.
const withThumbnail = clone(fixtures.stores)
const thumbnailStoreId = withThumbnail.items[0].id
const thumbnailAssetId = '20000000-0000-4000-8000-000000000101'
const validThumbnailUrl = `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`
withThumbnail.items[0].thumbnail_url = validThumbnailUrl
const parsedThumbnailPage = parsePublicStorePage(withThumbnail)
assert.equal(parsedThumbnailPage.items[0].thumbnail_url, validThumbnailUrl)
assert.equal(adaptPublicStorePage(parsedThumbnailPage).items[0].imageUrl, validThumbnailUrl)
assert.equal(adaptPublicStorePage(parsedThumbnailPage).items[1].imageUrl, null)

// Backend public_origin()이 허용하는 origin 표기 차이를 보존합니다.
// URL 파서는 대문자 host를 소문자로, 명시적 HTTPS 기본 포트는 생략해도 원문은 안전한 공개 URL입니다.
const withExplicitDefaultPort = clone(fixtures.stores)
const explicitDefaultPortUrl = `https://images.example.test:443/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`
withExplicitDefaultPort.items[0].thumbnail_url = explicitDefaultPortUrl
assert.equal(adaptPublicStorePage(parsePublicStorePage(withExplicitDefaultPort)).items[0].imageUrl,
  explicitDefaultPortUrl)

const withDetailThumbnail = clone(fixtures.detail)
withDetailThumbnail.item.thumbnail_url =
  `https://IMAGES.example.test/stores/${withDetailThumbnail.item.id}/thumbnails/${thumbnailAssetId}`
assert.equal(adaptPublicStoreDetail(parsePublicStoreDetail(withDetailThumbnail)).imageUrl,
  withDetailThumbnail.item.thumbnail_url)

for (const invalidThumbnailUrl of [
  `http://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https:images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https:/images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https:///images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https:\\\\images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https://images.example.test/stores/00000000-0000-4000-8000-000000000999/thumbnails/${thumbnailAssetId}`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}?`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}#`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}?#`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}?token=leak`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}#fragment`,
  `https://images.example.test/other/../stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https://user:pass@images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  ` https://images.example.test/stores/${thumbnailStoreId}/thumbnails/${thumbnailAssetId}`,
  `https://images.example.test/stores/${thumbnailStoreId}/thumbnails/bad-id`,
]) {
  const invalidThumbnail = clone(fixtures.stores)
  invalidThumbnail.items[0].thumbnail_url = invalidThumbnailUrl
  assert.throws(() => parsePublicStorePage(invalidThumbnail), /공개 조회 응답 형식/)
}

// 상세와 회차는 UUID 관계와 nullable 설명을 보존합니다.
const detail = adaptPublicStoreDetail(parsePublicStoreDetail(clone(fixtures.detail)))
assert.equal(detail.id, '10000000-0000-4000-8000-000000000003')
assert.equal(detail.description, null)
assert.equal(detail.distanceM, 0)
assert.equal(detail.currentSession.storeId, detail.id)
assert.equal(detail.nextSession, null)

// 메뉴 가격 null과 0, 품절 false/true 및 다음 cursor를 구분합니다.
const menuPage = adaptPublicMenuPage(parsePublicMenuPage(clone(fixtures.menus)))
assert.deepEqual(menuPage.items.map((item) => item.price), [null, 0])
assert.deepEqual(menuPage.items.map((item) => item.isSoldOut), [false, true])
assert.equal(menuPage.nextCursor, 'menus-cursor+/=')

// 명시되지 않은 비공개 필드는 화면 모델로 누락시키지 않고 응답 전체를 거부합니다.
const leaked = clone(fixtures.stores)
leaked.items[0].owner_id = 'private-owner'
assert.throws(() => parsePublicStorePage(leaked), /공개 조회 응답 형식/)

for (const mutate of [
  (value) => { value.items = {} },
  (value) => { value.items[0].is_open = 'false' },
  (value) => { value.items[0].thumbnail_url = 'https://example.invalid/image.jpg' },
  (value) => { value.items[1].distance_m = -1 },
  (value) => { value.items[0].name = ' 앞뒤 공백 ' },
  (value) => { value.items = Array.from({ length: 101 }, () => value.items[0]) },
  (value) => { value.items[1].id = value.items[0].id },
]) {
  const invalid = clone(fixtures.stores)
  mutate(invalid)
  assert.throws(() => parsePublicStorePage(invalid), /공개 조회 응답 형식/)
}

const oversizedText = clone(fixtures.stores)
oversizedText.items[0].name = '가'.repeat(100_000)
assert.throws(() => parsePublicStorePage(oversizedText), /공개 조회 응답 형식/)

const duplicateMenus = clone(fixtures.menus)
duplicateMenus.items[1].id = duplicateMenus.items[0].id
assert.throws(() => parsePublicMenuPage(duplicateMenus), /공개 조회 응답 형식/)

// 검색어·필터·cursor는 URLSearchParams로 인코딩하며 false와 0을 생략하지 않습니다.
const encodedPath = buildPublicStoreListPath({
  q: '  붕어 빵  ', category: 'dessert/snack', region: '서울 성동', openNow: false,
  sort: 'distance', latitude: 0, longitude: 0, limit: 20, cursor: 'cursor+/=',
})
assert.match(encodedPath, /^\/stores\?/)
const encodedUrl = new URL(`https://example.test${encodedPath}`)
assert.equal(encodedUrl.searchParams.get('q'), '붕어 빵')
assert.equal(encodedUrl.searchParams.get('category'), 'dessert/snack')
assert.equal(encodedUrl.searchParams.get('region'), '서울 성동')
assert.equal(encodedUrl.searchParams.get('open_now'), 'false')
assert.equal(encodedUrl.searchParams.get('latitude'), '0')
assert.equal(encodedUrl.searchParams.get('longitude'), '0')
assert.equal(encodedUrl.searchParams.get('cursor'), 'cursor+/=')
assert.throws(() => buildPublicStoreListPath({ cursor: 'x'.repeat(2049) }), /cursor length/)
assert.throws(() => buildPublicStoreListPath({ q: '가'.repeat(101) }), /q length/)
assert.throws(() => buildPublicStoreListPath({ category: 'x'.repeat(65) }), /category length/)
assert.throws(() => buildPublicStoreListPath({ latitude: 37.5 }), /supplied together/)
assert.throws(() => buildPublicStoreListPath({ latitude: 91, longitude: 127 }), /latitude/)
assert.throws(() => buildPublicStoreListPath({ sort: 'distance' }), /requires latitude/)
assert.throws(() => buildPublicStoreDetailPath('not-a-uuid'), /hyphenated UUID/)
assert.throws(() => buildPublicMenuListPath('x'.repeat(100_000)), /hyphenated UUID/)

// 검색 조건 변경 시 이전 cursor를 버리고 첫 페이지 경로를 만듭니다.
const restartedQuery = restartPublicStoreSearch({ q: '이전', category: 'meal', cursor: 'old-cursor' }, { q: '새 검색' })
assert.deepEqual(restartedQuery, { q: '새 검색', category: 'meal' })
assert.equal(new URL(`https://example.test${buildPublicStoreListPath(restartedQuery)}`).searchParams.has('cursor'), false)

// HTTP 400/404/500/503와 네트워크 계열을 안전한 화면 분류로 바꿉니다.
const responseErrors = [
  [fixtures.errors.invalidQuery, 400, 'invalid-query', false],
  [fixtures.errors.invalidCursor, 400, 'invalid-cursor', true],
  [fixtures.errors.notFound, 404, 'not-found', false],
  [fixtures.errors.unavailable, 503, 'unavailable', false],
]
for (const [fixture, status, kind, restartable] of responseErrors) {
  const parsed = parseBackendError(fixture)
  assert.notEqual(parsed, null)
  const classified = classifyPublicReadError(new ApiClientError('safe', 'http', status, parsed.code, parsed.fields))
  assert.equal(classified.kind, kind)
  assert.equal(classified.canRestartFromFirstPage, restartable)
}

const localErrors = [
  [new ApiClientError('safe', 'http', 500, 'INTERNAL_ERROR'), 'internal', false],
  [new ApiClientError('safe', 'timeout'), 'timeout', false],
  [new ApiClientError('safe', 'cancelled'), 'cancelled', false],
  [new ApiClientError('safe', 'network'), 'network', false],
  [new ApiClientError('safe', 'invalid-response'), 'invalid-response', false],
]
for (const [error, kind, restartable] of localErrors) {
  const classified = classifyPublicReadError(error)
  assert.equal(classified.kind, kind)
  assert.equal(classified.canRestartFromFirstPage, restartable)
}

const untrustedFields = Array.from({ length: 50 }, (_, index) => index === 0 ? 'cursor' : `field_${index}`)
untrustedFields.push('private value', 'x'.repeat(65))
const sanitizedError = classifyPublicReadError(new ApiClientError('safe', 'http', 400, 'INVALID_CURSOR', untrustedFields))
assert.equal(sanitizedError.fields.length, 20)
assert.equal(sanitizedError.fields.includes('private value'), false)

// 잘못된 성공 응답은 invalid-response로 변환합니다.
await assert.rejects(
  () => fetchPublicStorePage({}, async () => ({ items: 'wrong', next_cursor: null })),
  (error) => error instanceof ApiClientError && error.kind === 'invalid-response',
)

const wrongDetailId = clone(fixtures.detail)
wrongDetailId.item.id = '10000000-0000-4000-8000-000000000002'
wrongDetailId.item.current_session = null
await assert.rejects(
  () => fetchPublicStoreDetail('10000000-0000-4000-8000-000000000003', {}, async () => wrongDetailId),
  (error) => error instanceof ApiClientError && error.kind === 'invalid-response',
)

const wrongMenuStore = clone(fixtures.menus)
wrongMenuStore.items[0].store_id = '10000000-0000-4000-8000-000000000002'
await assert.rejects(
  () => fetchPublicMenuPage('10000000-0000-4000-8000-000000000003', {}, async () => wrongMenuStore),
  (error) => error instanceof ApiClientError && error.kind === 'invalid-response',
)

// 만료·변조 cursor는 동일 조건의 첫 페이지로 한 번만 복구합니다.
const requestedPaths = []
const recoveringRequester = async (requestPath) => {
  requestedPaths.push(requestPath)
  if (requestedPaths.length === 1) throw new ApiClientError('safe', 'http', 400, 'INVALID_CURSOR', ['cursor'])
  return clone(fixtures.emptyStores)
}
const recovery = await fetchPublicStorePageWithCursorRecovery({ q: '붕어빵', cursor: 'expired+/=' }, recoveringRequester)
assert.equal(recovery.restartedFromFirstPage, true)
assert.equal(recovery.page.items.length, 0)
assert.equal(new URL(`https://example.test${requestedPaths[0]}`).searchParams.get('cursor'), 'expired+/=')
assert.equal(new URL(`https://example.test${requestedPaths[1]}`).searchParams.has('cursor'), false)
assert.equal(requestedPaths.length, 2)

const repeatedlyInvalidPaths = []
await assert.rejects(
  () => fetchPublicStorePageWithCursorRecovery({ cursor: 'always-invalid' }, async (requestPath) => {
    repeatedlyInvalidPaths.push(requestPath)
    throw new ApiClientError('safe', 'http', 400, 'INVALID_CURSOR', ['cursor'])
  }),
  (error) => error instanceof ApiClientError && error.backendCode === 'INVALID_CURSOR',
)
assert.equal(repeatedlyInvalidPaths.length, 2)
assert.equal(new URL(`https://example.test${repeatedlyInvalidPaths[1]}`).searchParams.has('cursor'), false)

const requestedMenuPaths = []
const menuRecovery = await fetchPublicMenuPageWithCursorRecovery(
  '10000000-0000-4000-8000-000000000003',
  { limit: 2, cursor: 'expired-menu-cursor' },
  async (requestPath) => {
    requestedMenuPaths.push(requestPath)
    if (requestedMenuPaths.length === 1) throw new ApiClientError('safe', 'http', 400, 'INVALID_CURSOR', ['cursor'])
    return clone(fixtures.menus)
  },
)
assert.equal(menuRecovery.restartedFromFirstPage, true)
assert.equal(menuRecovery.page.items.length, 2)
assert.equal(new URL(`https://example.test${requestedMenuPaths[0]}`).searchParams.get('cursor'), 'expired-menu-cursor')
assert.equal(new URL(`https://example.test${requestedMenuPaths[1]}`).searchParams.has('cursor'), false)

// 일반 400은 cursor 복구 대상으로 오인하지 않습니다.
await assert.rejects(
  () => fetchPublicStorePageWithCursorRecovery({ cursor: 'not-retried' }, async () => {
    throw new ApiClientError('safe', 'http', 400, 'INVALID_QUERY', ['q'])
  }),
  (error) => error instanceof ApiClientError && error.backendCode === 'INVALID_QUERY',
)

// 선택적으로 생성하는 데이터 소스는 주입된 fixture requester만 사용합니다.
const source = createPublicReadDataSource(async (requestPath) => {
  if (requestPath.includes('/menus')) return clone(fixtures.menus)
  if (/^\/stores\/[^/?]+(?:\?|$)/.test(requestPath)) return clone(fixtures.detail)
  return clone(fixtures.stores)
})
assert.equal(source.kind, 'backend-candidate')
assert.equal((await source.listStores()).items.length, 3)
assert.equal((await source.getStore('10000000-0000-4000-8000-000000000003')).id, '10000000-0000-4000-8000-000000000003')
assert.equal((await source.listMenus('10000000-0000-4000-8000-000000000003')).items.length, 2)

console.log('public read adapter validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
