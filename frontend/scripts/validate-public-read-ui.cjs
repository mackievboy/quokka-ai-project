const assert = require('node:assert/strict')

const { ApiClientError } = require('../src/api/client.ts')
const {
  classifyPublicReadError,
  fetchPublicMenuPage,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
} = require('../src/api/publicRead.ts')
const { createPublicReadPreviewRequester } = require('../src/features/publicReadPreview/mockPublicRead.ts')
const {
  appendUniquePublicStores,
  createPublicReadRequestCoordinator,
  publicDistance,
  publicOpenStatus,
  publicPrice,
  publicSessionTime,
} = require('../src/features/publicReadPreview/state.ts')

const STORE_ID = '10000000-0000-4000-8000-000000000001'

async function main() {
  assert.equal(publicOpenStatus(true), '영업 중')
  assert.equal(publicOpenStatus(false), '영업 종료')
  assert.equal(publicOpenStatus(null), '영업 정보 없음')
  assert.equal(publicDistance(null), null)
  assert.equal(publicDistance(0), '0m')
  assert.equal(publicPrice(null), '가격 정보 없음')
  assert.equal(publicPrice(0), '0원')
  assert.equal(publicSessionTime('2026-12-02T03:00:00Z'), '2026-12-02 03:00:00 UTC')
  assert.equal(publicSessionTime('2026-12-05T04:00:00+09:00'), '2026-12-05 04:00:00+09:00')

  const successRequester = createPublicReadPreviewRequester('success')
  const firstPage = await fetchPublicStorePage({ limit: 2 }, successRequester)
  assert.equal(firstPage.items.length, 2)
  assert.equal(firstPage.nextCursor, 'preview-page-2')
  assert.equal(firstPage.items[0].imageUrl, null)
  assert.equal(firstPage.items[0].distanceM, null)
  assert.equal(firstPage.items[1].distanceM, 0)
  assert.equal(firstPage.items[0].isOpen, true)
  assert.equal(firstPage.items[1].isOpen, false)

  const secondPage = await fetchPublicStorePage({ limit: 2, cursor: firstPage.nextCursor }, successRequester)
  assert.equal(secondPage.items.length, 1)
  assert.equal(secondPage.items[0].isOpen, null)
  assert.equal(secondPage.nextCursor, null)

  const detail = await fetchPublicStoreDetail(STORE_ID, {}, successRequester)
  assert.equal(detail.id, STORE_ID)
  assert.equal(detail.currentSession.startAt, '2026-12-02T03:00:00Z')
  assert.equal(detail.nextSession.endAt, '2026-12-05T10:00:00+09:00')
  const menuPage = await fetchPublicMenuPage(STORE_ID, {}, successRequester)
  assert.deepEqual(menuPage.items.map((item) => item.price), [null, 0, 4_000])

  const merged = appendUniquePublicStores(firstPage.items, [firstPage.items[1], ...secondPage.items])
  assert.equal(merged.length, 3)
  assert.equal(new Set(merged.map((item) => item.id)).size, 3)

  const dessertPage = await fetchPublicStorePage({ category: 'preview-dessert', limit: 2 }, createPublicReadPreviewRequester('success'))
  assert.equal(dessertPage.items.every((item) => item.category.code === 'preview-dessert'), true)
  const searchPage = await fetchPublicStorePage({ q: '식사', limit: 2 }, createPublicReadPreviewRequester('success'))
  assert.deepEqual(searchPage.items.map((item) => item.name), ['미리보기 식사 트럭'])

  const emptyPage = await fetchPublicStorePage({}, createPublicReadPreviewRequester('empty'))
  assert.deepEqual(emptyPage, { items: [], nextCursor: null })

  const scenarios = [
    ['network', 'network'],
    ['timeout', 'timeout'],
    ['invalid-response', 'invalid-response'],
    ['not-found', 'not-found'],
    ['unavailable', 'unavailable'],
  ]
  for (const [scenario, expectedKind] of scenarios) {
    await assert.rejects(
      () => fetchPublicStorePage({}, createPublicReadPreviewRequester(scenario)),
      (error) => {
        assert.ok(error instanceof ApiClientError)
        assert.equal(classifyPublicReadError(error).kind, expectedKind)
        return true
      },
    )
  }

  const cursorRequester = createPublicReadPreviewRequester('cursor-expired')
  const cursorFirstPage = await fetchPublicStorePage({}, cursorRequester)
  const recovered = await fetchPublicStorePageWithCursorRecovery({ cursor: cursorFirstPage.nextCursor }, cursorRequester)
  assert.equal(recovered.restartedFromFirstPage, true)
  assert.equal(recovered.page.items.length, 2)
  assert.equal(recovered.page.nextCursor, 'preview-page-2')

  const coordinator = createPublicReadRequestCoordinator()
  const initialToken = coordinator.beginSearch()
  assert.equal(coordinator.isCurrent(initialToken), true)
  const nextPageToken = coordinator.beginNextPage()
  assert.equal(nextPageToken, initialToken)
  assert.equal(coordinator.beginNextPage(), null)
  coordinator.finishNextPage(nextPageToken)
  assert.equal(coordinator.beginNextPage(), initialToken)

  const applied = []
  const slowToken = coordinator.beginSearch()
  const slowRequest = fetchPublicStorePage({ q: '느린 검색' }, createPublicReadPreviewRequester('success')).then(() => {
    if (coordinator.isCurrent(slowToken)) applied.push('slow')
  })
  const latestToken = coordinator.beginSearch()
  const latestRequest = fetchPublicStorePage({ q: '최신 검색' }, createPublicReadPreviewRequester('success')).then(() => {
    if (coordinator.isCurrent(latestToken)) applied.push('latest')
  })
  await Promise.all([slowRequest, latestRequest])
  assert.deepEqual(applied, ['latest'])

  coordinator.invalidate()
  assert.equal(coordinator.isCurrent(latestToken), false)

  console.log('public read UI preview validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
