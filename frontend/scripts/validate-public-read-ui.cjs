const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const { ApiClientError } = require('../src/api/client.ts')
const {
  classifyPublicReadError,
  fetchPublicMenuPage,
  fetchPublicMenuPageWithCursorRecovery,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
} = require('../src/api/publicRead.ts')
const { createPublicReadPreviewModeRequester } = require('../src/features/publicReadPreview/dataSource.ts')
const { isOfficialPublicReadBackendEnabled, readOfficialPublicReadMode } = require('../src/features/publicRead/runtime.ts')
const { hasMappablePublicLocation } = require('../src/features/publicRead/mapLocation.ts')
const { createPublicReadPreviewRequester } = require('../src/features/publicReadPreview/mockPublicRead.ts')
const {
  appendUniquePublicStores,
  createPublicReadDetailRequestCoordinator,
  createPublicReadMenuRequestCoordinator,
  createPublicReadRequestCoordinator,
  publicDistance,
  publicOpenStatus,
  publicPrice,
  publicSessionTime,
  reconcileRecoveredSelection,
  resetPublicReadSelectionAfterCursorRecovery,
} = require('../src/features/publicReadPreview/state.ts')

const STORE_ID = '10000000-0000-4000-8000-000000000001'

async function main() {
  const locationStore = (displayLocation) => ({ id: '10000000-0000-4000-8000-000000000001', displayLocation })
  assert.equal(hasMappablePublicLocation(locationStore(null)), false)
  assert.equal(hasMappablePublicLocation(locationStore({ latitude: null, longitude: 127 })), false)
  assert.equal(hasMappablePublicLocation(locationStore({ latitude: 37.5, longitude: null })), false)
  assert.equal(hasMappablePublicLocation(locationStore({ latitude: 37.5, longitude: 127 })), true)
  assert.equal(hasMappablePublicLocation(locationStore({ latitude: 0, longitude: 0 })), true)
  const originalMode = process.env.EXPO_PUBLIC_PUBLIC_READ_MODE
  delete process.env.EXPO_PUBLIC_PUBLIC_READ_MODE
  assert.equal(readOfficialPublicReadMode(), 'fixture')
  assert.equal(isOfficialPublicReadBackendEnabled(), false)
  process.env.EXPO_PUBLIC_PUBLIC_READ_MODE = 'backend'
  assert.equal(readOfficialPublicReadMode(), 'backend')
  assert.equal(isOfficialPublicReadBackendEnabled(), true)
  process.env.EXPO_PUBLIC_PUBLIC_READ_MODE = 'unexpected'
  assert.throws(() => readOfficialPublicReadMode(), (error) => error instanceof ApiClientError && error.kind === 'configuration')
  if (originalMode === undefined) delete process.env.EXPO_PUBLIC_PUBLIC_READ_MODE
  else process.env.EXPO_PUBLIC_PUBLIC_READ_MODE = originalMode

  const readSource = (relativePath) => fs.readFileSync(path.resolve(__dirname, '..', relativePath), 'utf8')
  for (const screen of [
    'src/pages/customer/CustomerHomeScreen.tsx',
    'src/pages/customer/CustomerSearchScreen.tsx',
    'src/pages/customer/CustomerMapScreen.tsx',
    'src/pages/customer/CustomerFavoritesScreen.tsx',
    'src/pages/customer/TruckDetailScreen.tsx',
  ]) {
    assert.match(readSource(screen), /isOfficialPublicReadBackendEnabled/, `${screen} should preserve explicit Fixture/Backend mode selection`)
  }
  const runtimeHook = readSource('src/features/publicRead/usePublicRead.ts')
  assert.doesNotMatch(runtimeHook, /createPublicReadPreviewRequester/, 'official Backend failures must not fall back to Fixture data')
  assert.match(runtimeHook, /AbortController/, 'official requests should be cancelled on query or screen changes')
  const publicCard = readSource('src/components/customer/PremiumPublicTruckCard.tsx')
  assert.match(publicCard, /onError=\{\(\) => setImageFailed\(true\)\}/, 'thumbnail failures should stay isolated from store data')
  assert.match(publicCard, /approved-pack\/trucks\/red_truck\.png/, 'missing thumbnails should use the approved neutral truck placeholder')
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
  assert.deepEqual(menuPage.items.map((item) => item.price), [null, 0])
  assert.equal(menuPage.nextCursor, 'preview-menu-page-2')
  const nextMenuPage = await fetchPublicMenuPage(STORE_ID, { cursor: menuPage.nextCursor }, successRequester)
  assert.deepEqual(nextMenuPage.items.map((item) => item.price), [4_000])
  assert.equal(nextMenuPage.nextCursor, null)

  // Fixture가 기본이며 Backend 모드는 개발 환경에서 명시적으로 선택해야 합니다.
  const defaultModeRequester = createPublicReadPreviewModeRequester({ development: false })
  assert.equal((await fetchPublicStorePage({}, defaultModeRequester)).items.length, 2)
  assert.throws(
    () => createPublicReadPreviewModeRequester({ mode: 'backend', development: false }),
    (error) => error instanceof ApiClientError && error.kind === 'configuration',
  )

  // Fixture 요청도 화면 전환 AbortSignal을 따르며 가짜 결과로 재시도하지 않습니다.
  const fixtureAbort = new AbortController()
  const cancelledFixtureRequest = fetchPublicStorePage(
    { q: '느린 검색' },
    createPublicReadPreviewModeRequester({ signal: fixtureAbort.signal, development: false }),
  )
  fixtureAbort.abort()
  await assert.rejects(
    () => cancelledFixtureRequest,
    (error) => error instanceof ApiClientError && error.kind === 'cancelled',
  )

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
  const recoveredSelectionMenus = await fetchPublicMenuPage(missingSelection.selectedId, {}, recoveryRequester)
  assert.equal(recoveredDetail.id, missingSelection.selectedId)
  assert.equal(recoveredSelectionMenus.items.length, 2)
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

  // 메뉴 cursor·중복 요청·매장 전환도 목록과 독립된 generation으로 관리합니다.
  const menuCoordinator = createPublicReadMenuRequestCoordinator()
  const firstMenusRequest = menuCoordinator.beginStore(STORE_ID)
  const firstMenus = await fetchPublicMenuPage(STORE_ID, { limit: 2 }, createPublicReadPreviewRequester('success'))
  assert.equal(menuCoordinator.acceptPage(firstMenusRequest.token, STORE_ID, firstMenus.nextCursor), true)
  assert.equal(menuCoordinator.currentCursor(), 'preview-menu-page-2')
  const moreMenusRequest = menuCoordinator.beginNextPage()
  assert.equal(menuCoordinator.beginNextPage(), null)
  const moreMenus = await fetchPublicMenuPageWithCursorRecovery(
    moreMenusRequest.storeId,
    { limit: 2, cursor: moreMenusRequest.cursor },
    createPublicReadPreviewRequester('success'),
  )
  assert.equal(moreMenus.restartedFromFirstPage, false)
  assert.equal(menuCoordinator.acceptPage(moreMenusRequest.token, moreMenusRequest.storeId, moreMenus.page.nextCursor), true)
  menuCoordinator.finishNextPage(moreMenusRequest.token)
  assert.deepEqual(appendUniquePublicStores(firstMenus.items, moreMenus.page.items).map((item) => item.price), [null, 0, 4_000])

  // 이전 매장의 늦은 메뉴 응답은 새 매장 메뉴를 덮어쓰지 못합니다.
  const staleMenuRequest = menuCoordinator.beginStore(STORE_ID)
  const staleMenuResponse = fetchPublicMenuPage(STORE_ID, {}, createPublicReadPreviewRequester('success'))
  const nextStoreId = '10000000-0000-4000-8000-000000000002'
  const latestMenuRequest = menuCoordinator.beginStore(nextStoreId)
  const latestMenus = await fetchPublicMenuPage(nextStoreId, {}, createPublicReadPreviewRequester('success'))
  assert.equal(menuCoordinator.acceptPage(latestMenuRequest.token, nextStoreId, latestMenus.nextCursor), true)
  const staleMenus = await staleMenuResponse
  assert.equal(menuCoordinator.acceptPage(staleMenuRequest.token, STORE_ID, staleMenus.nextCursor), false)

  // 만료된 메뉴 cursor는 동일 매장의 첫 페이지로 한 번만 복구합니다.
  const expiringMenuRequester = createPublicReadPreviewRequester('cursor-expired')
  const expiringFirstMenus = await fetchPublicMenuPage(STORE_ID, {}, expiringMenuRequester)
  let menuRecoveryStarted = 0
  const recoveredMenus = await fetchPublicMenuPageWithCursorRecovery(
    STORE_ID,
    { limit: 2, cursor: expiringFirstMenus.nextCursor },
    expiringMenuRequester,
    { onRecoveryStart: () => { menuRecoveryStarted += 1 } },
  )
  assert.equal(menuRecoveryStarted, 1)
  assert.equal(recoveredMenus.restartedFromFirstPage, true)
  assert.equal(recoveredMenus.page.items.length, 2)

  // 복구 첫 페이지도 실패하면 반복하지 않고 오류를 그대로 전달합니다.
  let failedMenuRecoveryStarted = 0
  let failedMenuRecoveryRequests = 0
  await assert.rejects(
    () => fetchPublicMenuPageWithCursorRecovery(
      STORE_ID,
      { cursor: 'always-invalid-menu-cursor' },
      async () => {
        failedMenuRecoveryRequests += 1
        throw new ApiClientError('safe', 'http', 400, 'INVALID_CURSOR', ['cursor'])
      },
      { onRecoveryStart: () => { failedMenuRecoveryStarted += 1 } },
    ),
    (error) => error instanceof ApiClientError && error.backendCode === 'INVALID_CURSOR',
  )
  assert.equal(failedMenuRecoveryStarted, 1)
  assert.equal(failedMenuRecoveryRequests, 2)
  menuCoordinator.invalidate()
  assert.equal(menuCoordinator.currentStoreId(), null)

  // 실제 cursor 복구 handler와 같은 순서로 첫 메뉴 요청을 취소·무효화·정리합니다.
  const initialResetMenuCoordinator = createPublicReadMenuRequestCoordinator()
  const initialResetDetailCoordinator = createPublicReadDetailRequestCoordinator()
  const initialMenuController = new AbortController()
  const initialDetailController = new AbortController()
  const initialMenuRequest = initialResetMenuCoordinator.beginStore(STORE_ID)
  const initialDetailRequest = initialResetDetailCoordinator.begin(STORE_ID)
  let initialMenuWasAborted = false
  let initialDetailWasAborted = false
  let initialMenuState = {
    selectedId: STORE_ID,
    detail: { id: STORE_ID },
    menus: [{ id: 'stale-initial' }],
    menuNextCursor: 'stale-cursor',
    detailError: 'stale-error',
    menuError: 'stale-error',
    detailLoading: true,
    menusLoading: true,
    menusLoadingMore: false,
  }
  const lateInitialMenu = fetchPublicMenuPage(
    STORE_ID,
    { limit: 2 },
    createPublicReadPreviewRequester('success', initialMenuController.signal),
  ).then((page) => {
    if (initialResetMenuCoordinator.acceptPage(initialMenuRequest.token, initialMenuRequest.storeId, page.nextCursor)) {
      initialMenuState = { ...initialMenuState, menus: page.items, menuNextCursor: page.nextCursor }
    }
  }).catch((error) => {
    initialMenuWasAborted = error instanceof ApiClientError && error.kind === 'cancelled'
    if (initialResetMenuCoordinator.isCurrent(initialMenuRequest.token, initialMenuRequest.storeId)) {
      initialMenuState = { ...initialMenuState, menuError: classifyPublicReadError(error).kind }
    }
  })
  const lateInitialDetail = fetchPublicStoreDetail(
    STORE_ID,
    {},
    createPublicReadPreviewRequester('success', initialDetailController.signal),
  ).then((nextDetail) => {
    if (initialResetDetailCoordinator.isCurrent(initialDetailRequest.token)) {
      initialMenuState = { ...initialMenuState, detail: nextDetail }
    }
  }).catch((error) => {
    initialDetailWasAborted = error instanceof ApiClientError && error.kind === 'cancelled'
    if (initialResetDetailCoordinator.isCurrent(initialDetailRequest.token)) {
      initialMenuState = { ...initialMenuState, detailError: classifyPublicReadError(error).kind }
    }
  })
  const emptyRecovery = reconcileRecoveredSelection(STORE_ID, [])
  assert.equal(emptyRecovery.shouldClearDetail, true)
  resetPublicReadSelectionAfterCursorRecovery({
    abortRequests: () => {
      initialDetailController.abort()
      initialMenuController.abort()
    },
    detailCoordinator: initialResetDetailCoordinator,
    menuCoordinator: initialResetMenuCoordinator,
    clearState: () => {
      initialMenuState = {
        selectedId: null,
        detail: null,
        menus: [],
        menuNextCursor: null,
        detailError: null,
        menuError: null,
        detailLoading: false,
        menusLoading: false,
        menusLoadingMore: false,
      }
    },
  })
  await Promise.all([lateInitialDetail, lateInitialMenu])
  assert.equal(initialDetailWasAborted, true)
  assert.equal(initialMenuWasAborted, true)
  assert.deepEqual(initialMenuState, {
    selectedId: null,
    detail: null,
    menus: [],
    menuNextCursor: null,
    detailError: null,
    menuError: null,
    detailLoading: false,
    menusLoading: false,
    menusLoadingMore: false,
  })

  // 같은 handler가 진행 중인 '메뉴 더 보기'도 취소해 늦은 page가 다시 붙지 않게 합니다.
  const moreResetMenuCoordinator = createPublicReadMenuRequestCoordinator()
  const moreResetDetailCoordinator = createPublicReadDetailRequestCoordinator()
  const loadedMenuRequest = moreResetMenuCoordinator.beginStore(STORE_ID)
  const loadedMenuPage = await fetchPublicMenuPage(STORE_ID, { limit: 2 }, createPublicReadPreviewRequester('success'))
  moreResetMenuCoordinator.acceptPage(loadedMenuRequest.token, loadedMenuRequest.storeId, loadedMenuPage.nextCursor)
  let moreMenuState = {
    selectedId: STORE_ID,
    detail: { id: STORE_ID },
    menus: loadedMenuPage.items,
    menuNextCursor: loadedMenuPage.nextCursor,
    detailError: null,
    menuError: null,
    detailLoading: false,
    menusLoading: false,
    menusLoadingMore: true,
  }
  const moreMenuController = new AbortController()
  const pendingMoreRequest = moreResetMenuCoordinator.beginNextPage()
  let moreMenuWasAborted = false
  const lateMoreMenu = fetchPublicMenuPageWithCursorRecovery(
    pendingMoreRequest.storeId,
    { limit: 2, cursor: pendingMoreRequest.cursor },
    createPublicReadPreviewRequester('success', moreMenuController.signal),
  ).then((result) => {
    if (moreResetMenuCoordinator.acceptPage(pendingMoreRequest.token, pendingMoreRequest.storeId, result.page.nextCursor)) {
      moreMenuState = {
        ...moreMenuState,
        menus: appendUniquePublicStores(moreMenuState.menus, result.page.items),
        menuNextCursor: result.page.nextCursor,
      }
    }
  }).catch((error) => {
    moreMenuWasAborted = error instanceof ApiClientError && error.kind === 'cancelled'
    if (moreResetMenuCoordinator.isCurrent(pendingMoreRequest.token, pendingMoreRequest.storeId)) {
      moreMenuState = { ...moreMenuState, menuError: classifyPublicReadError(error).kind }
    }
  }).finally(() => {
    moreResetMenuCoordinator.finishNextPage(pendingMoreRequest.token)
  })
  resetPublicReadSelectionAfterCursorRecovery({
    abortRequests: () => moreMenuController.abort(),
    detailCoordinator: moreResetDetailCoordinator,
    menuCoordinator: moreResetMenuCoordinator,
    clearState: () => {
      moreMenuState = {
        selectedId: null,
        detail: null,
        menus: [],
        menuNextCursor: null,
        detailError: null,
        menuError: null,
        detailLoading: false,
        menusLoading: false,
        menusLoadingMore: false,
      }
    },
  })
  await lateMoreMenu
  assert.equal(moreMenuWasAborted, true)
  assert.deepEqual(moreMenuState.menus, [])
  assert.equal(moreMenuState.menuNextCursor, null)
  assert.equal(moreMenuState.menusLoadingMore, false)

  // 복구 page에 새 매장이 있으면 기존 요청을 정리한 뒤 새 generation만 반영합니다.
  const replacementStore = firstPage.items[1]
  const replacementSelection = reconcileRecoveredSelection(STORE_ID, [replacementStore])
  assert.equal(replacementSelection.shouldClearDetail, true)
  assert.equal(replacementSelection.shouldReloadDetail, true)
  assert.equal(replacementSelection.selectedId, replacementStore.id)
  const replacementController = new AbortController()
  const replacementDetailController = new AbortController()
  const replacementRequest = moreResetMenuCoordinator.beginStore(replacementSelection.selectedId)
  const replacementDetailRequest = moreResetDetailCoordinator.begin(replacementSelection.selectedId)
  const replacementDetail = await fetchPublicStoreDetail(
    replacementSelection.selectedId,
    {},
    createPublicReadPreviewRequester('success', replacementDetailController.signal),
  )
  const replacementMenus = await fetchPublicMenuPage(
    replacementSelection.selectedId,
    { limit: 2 },
    createPublicReadPreviewRequester('success', replacementController.signal),
  )
  assert.equal(moreResetDetailCoordinator.isCurrent(replacementDetailRequest.token), true)
  assert.equal(replacementDetail.id, replacementSelection.selectedId)
  assert.equal(moreResetMenuCoordinator.acceptPage(replacementRequest.token, replacementRequest.storeId, replacementMenus.nextCursor), true)
  assert.deepEqual(replacementMenus.items.map((item) => item.storeId), [replacementSelection.selectedId])

  coordinator.invalidate()
  assert.equal(coordinator.isCurrent(latestSearch.token), false)

  console.log('public read UI preview validation: passed')
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
