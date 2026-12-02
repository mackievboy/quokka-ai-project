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
  createPublicReadDetailRequestCoordinator,
  createPublicReadRequestCoordinator,
  publicDistance,
  publicOpenStatus,
  publicPrice,
  publicSessionTime,
  reconcileRecoveredSelection,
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

  // 화면에서 사용하는 coordinator가 적용된 query와 cursor를 한 generation으로 보존합니다.
  const coordinator = createPublicReadRequestCoordinator()
  const initialRequest = coordinator.beginSearch({ limit: 2 })
  assert.equal(coordinator.isCurrent(initialRequest.token), true)
  const coordinatedFirstPage = await fetchPublicStorePage(initialRequest.query, createPublicReadPreviewRequester('success'))
  assert.equal(coordinator.acceptPage(initialRequest.token, coordinatedFirstPage.nextCursor), true)
  assert.equal(coordinator.currentCursor(), 'preview-page-2')

  // 검색어를 입력만 한 상태는 적용된 query를 바꾸지 않으며 pagination은 기존 조건을 사용합니다.
  const draftQuery = '식사'
  assert.equal(draftQuery, '식사')
  const nextPageRequest = coordinator.beginNextPage()
  assert.equal(nextPageRequest.token, initialRequest.token)
  assert.equal(nextPageRequest.query.q, undefined)
  assert.equal(nextPageRequest.query.cursor, 'preview-page-2')
  assert.equal(coordinator.beginNextPage(), null)
  const coordinatedSecondPage = await fetchPublicStorePage(nextPageRequest.query, createPublicReadPreviewRequester('success'))
  assert.deepEqual(coordinatedSecondPage.items.map((item) => item.name), ['미리보기 정보 대기 트럭'])
  assert.equal(coordinator.acceptPage(nextPageRequest.token, coordinatedSecondPage.nextCursor), true)
  coordinator.finishNextPage(nextPageRequest.token)

  // 검색 제출은 cursor를 버리고 새 조건의 첫 페이지를 요청합니다.
  const submittedSearch = coordinator.beginSearch({ q: draftQuery, limit: 2 })
  assert.equal(submittedSearch.query.q, '식사')
  assert.equal(submittedSearch.query.cursor, undefined)
  assert.equal(coordinator.currentCursor(), null)
  const submittedPage = await fetchPublicStorePage(submittedSearch.query, createPublicReadPreviewRequester('success'))
  assert.deepEqual(submittedPage.items.map((item) => item.name), ['미리보기 식사 트럭'])
  assert.equal(coordinator.acceptPage(submittedSearch.token, submittedPage.nextCursor), true)

  // 카테고리 변경은 이전 cursor와 진행 중 pagination을 같은 generation에서 폐기합니다.
  const categoryCoordinator = createPublicReadRequestCoordinator()
  const categoryInitial = categoryCoordinator.beginSearch({ limit: 2 })
  const categoryInitialPage = await fetchPublicStorePage(categoryInitial.query, createPublicReadPreviewRequester('success'))
  categoryCoordinator.acceptPage(categoryInitial.token, categoryInitialPage.nextCursor)
  const stalePagination = categoryCoordinator.beginNextPage()
  const stalePaginationResponse = fetchPublicStorePage(stalePagination.query, createPublicReadPreviewRequester('success'))
  const categorySearch = categoryCoordinator.beginSearch({ category: 'preview-dessert', limit: 2 })
  assert.equal(categorySearch.query.cursor, undefined)
  assert.equal(categorySearch.query.category, 'preview-dessert')
  assert.equal(categoryCoordinator.currentCursor(), null)
  const [stalePage, categoryPage] = await Promise.all([
    stalePaginationResponse,
    fetchPublicStorePage(categorySearch.query, createPublicReadPreviewRequester('success')),
  ])
  assert.equal(categoryCoordinator.acceptPage(stalePagination.token, stalePage.nextCursor), false)
  assert.equal(categoryCoordinator.acceptPage(categorySearch.token, categoryPage.nextCursor), true)
  assert.equal(categoryPage.items.every((item) => item.category.code === 'preview-dessert'), true)

  // 검색 제출 중 이전 pagination 응답이 도착해도 새 검색 목록·cursor를 덮어쓰지 않습니다.
  const searchCoordinator = createPublicReadRequestCoordinator()
  const searchInitial = searchCoordinator.beginSearch({ limit: 2 })
  const searchInitialPage = await fetchPublicStorePage(searchInitial.query, createPublicReadPreviewRequester('success'))
  searchCoordinator.acceptPage(searchInitial.token, searchInitialPage.nextCursor)
  const searchStalePagination = searchCoordinator.beginNextPage()
  const searchStaleResponse = fetchPublicStorePage(searchStalePagination.query, createPublicReadPreviewRequester('success'))
  const replacementSearch = searchCoordinator.beginSearch({ q: '최신 검색', limit: 2 })
  const replacementResponse = fetchPublicStorePage(replacementSearch.query, createPublicReadPreviewRequester('success'))
  const [latePaginationPage, replacementPage] = await Promise.all([searchStaleResponse, replacementResponse])
  assert.equal(searchCoordinator.acceptPage(searchStalePagination.token, latePaginationPage.nextCursor), false)
  assert.equal(searchCoordinator.acceptPage(replacementSearch.token, replacementPage.nextCursor), true)
  assert.deepEqual(searchCoordinator.currentQuery(), { q: '최신 검색', limit: 2 })

  // 연속 검색에서 느린 이전 응답은 최신 검색 state를 덮어쓰지 않습니다.
  const applied = []
  const slowSearch = coordinator.beginSearch({ q: '느린 검색' })
  const slowRequest = fetchPublicStorePage(slowSearch.query, createPublicReadPreviewRequester('success')).then((page) => {
    if (coordinator.acceptPage(slowSearch.token, page.nextCursor)) applied.push('slow')
  })
  const latestSearch = coordinator.beginSearch({ q: '최신 검색' })
  const latestRequest = fetchPublicStorePage(latestSearch.query, createPublicReadPreviewRequester('success')).then((page) => {
    if (coordinator.acceptPage(latestSearch.token, page.nextCursor)) applied.push('latest')
  })
  await Promise.all([slowRequest, latestRequest])
  assert.deepEqual(applied, ['latest'])

  // Cursor 만료 복구도 coordinator에 저장된 동일 조건으로 첫 페이지를 한 번만 다시 받습니다.
  const recoveryCoordinator = createPublicReadRequestCoordinator()
  const recoveryRequester = createPublicReadPreviewRequester('cursor-expired')
  const recoverySearch = recoveryCoordinator.beginSearch({ limit: 2 })
  const recoveryFirstPage = await fetchPublicStorePage(recoverySearch.query, recoveryRequester)
  recoveryCoordinator.acceptPage(recoverySearch.token, recoveryFirstPage.nextCursor)
  const recoveryNextPage = recoveryCoordinator.beginNextPage()
  const recoveryResult = await fetchPublicStorePageWithCursorRecovery(recoveryNextPage.query, recoveryRequester)
  assert.equal(recoveryResult.restartedFromFirstPage, true)
  assert.deepEqual(recoveryCoordinator.currentQuery(), { limit: 2 })
  assert.equal(recoveryCoordinator.acceptPage(recoveryNextPage.token, recoveryResult.page.nextCursor), true)

  // 복구된 첫 페이지에서 선택 매장이 사라지면 상세·메뉴를 비우고 새 첫 매장을 조회합니다.
  const missingSelection = reconcileRecoveredSelection('10000000-0000-4000-8000-000000000003', recoveryResult.page.items)
  assert.equal(missingSelection.shouldClearDetail, true)
  assert.equal(missingSelection.shouldReloadDetail, true)
  assert.equal(missingSelection.selectedId, recoveryResult.page.items[0].id)
  const recoveredDetail = await fetchPublicStoreDetail(missingSelection.selectedId, {}, recoveryRequester)
  const recoveredMenus = await fetchPublicMenuPage(missingSelection.selectedId, {}, recoveryRequester)
  assert.equal(recoveredDetail.id, missingSelection.selectedId)
  assert.equal(recoveredMenus.items.length, 3)
  const preservedSelection = reconcileRecoveredSelection(recoveryResult.page.items[0].id, recoveryResult.page.items)
  assert.deepEqual(preservedSelection, { selectedId: recoveryResult.page.items[0].id, shouldClearDetail: false, shouldReloadDetail: false })
  assert.deepEqual(reconcileRecoveredSelection(STORE_ID, []), { selectedId: null, shouldClearDetail: true, shouldReloadDetail: false })

  // 빠른 상세 선택 변경 중 느린 이전 응답은 최신 선택을 덮어쓰지 못합니다.
  const detailCoordinator = createPublicReadDetailRequestCoordinator()
  const detailApplied = []
  const slowDetail = detailCoordinator.begin('10000000-0000-4000-8000-000000000001')
  const slowDetailRequest = Promise.resolve().then(() => {
    if (detailCoordinator.isCurrent(slowDetail.token)) detailApplied.push(slowDetail.storeId)
  })
  const latestDetail = detailCoordinator.begin('10000000-0000-4000-8000-000000000002')
  const latestDetailRequest = Promise.resolve().then(() => {
    if (detailCoordinator.isCurrent(latestDetail.token)) detailApplied.push(latestDetail.storeId)
  })
  await Promise.all([slowDetailRequest, latestDetailRequest])
  assert.deepEqual(detailApplied, [latestDetail.storeId])
  detailCoordinator.invalidate()
  assert.equal(detailCoordinator.isCurrent(latestDetail.token), false)

  coordinator.invalidate()
  assert.equal(coordinator.isCurrent(latestSearch.token), false)

  console.log('public read UI preview validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
