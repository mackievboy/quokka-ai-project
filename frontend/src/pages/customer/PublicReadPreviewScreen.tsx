import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useEffect, useRef, useState } from 'react'
import { StyleSheet, Text, TextInput, View } from 'react-native'

import {
  classifyPublicReadError,
  fetchPublicMenuPage,
  fetchPublicMenuPageWithCursorRecovery,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
  type PublicReadErrorKind,
  type PublicReadRequester,
  type PublicStoreSearchQuery,
} from '../../api/publicRead'
import type { PublicMenuItem, PublicStoreDetail, PublicStoreListItem } from '../../api/publicReadModels'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { PublicMenuList, PublicStoreCard, PublicStoreDetailView } from '../../components/publicRead/PublicReadViews'
import { SkeletonCard } from '../../components/SkeletonCard'
import { StatusView } from '../../components/StatusView'
import {
  publicReadPreviewCategories,
  type PublicReadPreviewScenario,
} from '../../features/publicReadPreview/mockPublicRead'
import { createPublicReadPreviewModeRequester, type PublicReadPreviewMode } from '../../features/publicReadPreview/dataSource'
import {
  appendUniquePublicStores,
  createPublicReadDetailRequestCoordinator,
  createPublicReadMenuRequestCoordinator,
  createPublicReadRequestCoordinator,
  reconcileRecoveredSelection,
  resetPublicReadSelectionAfterCursorRecovery,
} from '../../features/publicReadPreview/state'
import { colors, radius, spacing } from '../../styles/theme'

type PreviewFailure = Exclude<PublicReadErrorKind, 'cancelled'> | 'cursor-recovery-failed'
type PreviewState = 'loading' | 'success' | 'empty' | PreviewFailure
type ScenarioChoice = 'loading' | 'success' | 'empty' | 'network' | 'timeout' | 'invalid-response' | 'not-found' | 'unavailable' | 'cursor-expired' | 'stale-response'

const scenarioChoices: readonly { id: ScenarioChoice; label: string }[] = [
  { id: 'loading', label: 'Loading' },
  { id: 'success', label: 'Success' },
  { id: 'empty', label: 'Empty' },
  { id: 'network', label: 'Network' },
  { id: 'timeout', label: 'Timeout' },
  { id: 'invalid-response', label: 'Invalid' },
  { id: 'not-found', label: '404' },
  { id: 'unavailable', label: '503' },
  { id: 'cursor-expired', label: 'Cursor 만료' },
  { id: 'stale-response', label: '오래된 응답' },
]

const errorCopy: Record<PreviewFailure, { title: string; description: string }> = {
  'invalid-query': { title: '검색 조건을 확인해 주세요', description: '지원하지 않는 검색 조건이 포함되어 있습니다. 입력값을 바꾼 뒤 다시 시도해 주세요.' },
  'invalid-cursor': { title: '페이지 정보를 다시 받을 수 없어요', description: '검색 조건을 다시 적용해 첫 페이지부터 확인해 주세요.' },
  'cursor-recovery-failed': { title: '첫 페이지 복구에 실패했어요', description: '만료된 페이지 정보를 제거했지만 첫 페이지를 다시 불러오지 못했습니다.' },
  configuration: { title: 'Backend 주소를 확인해 주세요', description: '개발용 Backend 주소가 없거나 올바르지 않습니다. Fixture 모드는 계속 사용할 수 있습니다.' },
  network: { title: '네트워크에 연결할 수 없어요', description: '연결 상태를 확인한 뒤 다시 시도해 주세요.' },
  timeout: { title: '요청 시간이 초과됐어요', description: '응답이 지연되고 있습니다. 잠시 후 다시 시도해 주세요.' },
  'invalid-response': { title: '응답 형식을 확인할 수 없어요', description: 'Adapter가 예상하지 않은 응답 구조를 안전하게 차단했습니다.' },
  'not-found': { title: '푸드트럭을 찾을 수 없어요', description: '삭제됐거나 공개되지 않은 매장일 수 있습니다.' },
  internal: { title: 'Backend에서 처리하지 못했어요', description: '안전한 일반 오류로 표시했습니다. 서버 원문은 화면에 노출하지 않습니다.' },
  unavailable: { title: '공개 조회를 잠시 이용할 수 없어요', description: '서비스 준비 상태를 확인한 뒤 잠시 후 다시 시도해 주세요.' },
  unknown: { title: '요청 결과를 확인할 수 없어요', description: '화면 상태를 유지한 채 다시 시도해 주세요.' },
}

function previewState(error: unknown): PreviewFailure {
  const kind = classifyPublicReadError(error).kind
  return kind === 'cancelled' ? 'unknown' : kind
}

function scenarioFor(choice: ScenarioChoice): PublicReadPreviewScenario {
  if (choice === 'loading' || choice === 'stale-response') return 'success'
  return choice
}

export function PublicReadPreviewScreen() {
  const coordinator = useRef(createPublicReadRequestCoordinator()).current
  const detailCoordinator = useRef(createPublicReadDetailRequestCoordinator()).current
  const menuCoordinator = useRef(createPublicReadMenuRequestCoordinator()).current
  const selectedIdRef = useRef<string | null>(null)
  const listAbortRef = useRef<AbortController | null>(null)
  const detailAbortRef = useRef<AbortController | null>(null)
  const menuAbortRef = useRef<AbortController | null>(null)
  const [mode, setMode] = useState<PublicReadPreviewMode>('fixture')
  const [choice, setChoice] = useState<ScenarioChoice>('success')
  const [state, setState] = useState<PreviewState>('loading')
  const [draftQuery, setDraftQuery] = useState('')
  const [category, setCategory] = useState('')
  const [stores, setStores] = useState<readonly PublicStoreListItem[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<PublicStoreDetail | null>(null)
  const [detailError, setDetailError] = useState<PreviewFailure | null>(null)
  const [menus, setMenus] = useState<readonly PublicMenuItem[]>([])
  const [detailLoading, setDetailLoading] = useState(false)
  const [menusLoading, setMenusLoading] = useState(false)
  const [menuNextCursor, setMenuNextCursor] = useState<string | null>(null)
  const [menuError, setMenuError] = useState<PreviewFailure | null>(null)
  const [menusLoadingMore, setMenusLoadingMore] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  function abortSelectionRequests() {
    detailAbortRef.current?.abort()
    menuAbortRef.current?.abort()
    detailAbortRef.current = null
    menuAbortRef.current = null
  }

  function requesterFor(nextMode: PublicReadPreviewMode, nextScenario: PublicReadPreviewScenario, signal: AbortSignal): PublicReadRequester {
    return createPublicReadPreviewModeRequester({ mode: nextMode, scenario: nextScenario, signal })
  }

  function pageLimit(nextMode: PublicReadPreviewMode) {
    return nextMode === 'fixture' ? 2 : 20
  }

  async function loadInitialMenus(storeId: string, nextMode: PublicReadPreviewMode, nextScenario: PublicReadPreviewScenario) {
    menuAbortRef.current?.abort()
    const controller = new AbortController()
    menuAbortRef.current = controller
    const request = menuCoordinator.beginStore(storeId)
    setMenus([])
    setMenuNextCursor(null)
    setMenuError(null)
    setMenusLoading(true)
    setMenusLoadingMore(false)
    try {
      const page = await fetchPublicMenuPage(storeId, { limit: pageLimit(nextMode) }, requesterFor(nextMode, nextScenario, controller.signal))
      if (!menuCoordinator.acceptPage(request.token, request.storeId, page.nextCursor)) return
      setMenus(page.items)
      setMenuNextCursor(page.nextCursor)
    } catch (error) {
      if (!menuCoordinator.isCurrent(request.token, request.storeId)) return
      if (classifyPublicReadError(error).kind !== 'cancelled') setMenuError(previewState(error))
    } finally {
      if (menuCoordinator.isCurrent(request.token, request.storeId)) setMenusLoading(false)
      if (menuAbortRef.current === controller) menuAbortRef.current = null
    }
  }

  async function loadDetail(storeId: string, nextMode: PublicReadPreviewMode, nextScenario: PublicReadPreviewScenario) {
    abortSelectionRequests()
    const request = detailCoordinator.begin(storeId)
    selectedIdRef.current = storeId
    setSelectedId(storeId)
    setDetail(null)
    setDetailError(null)
    setDetailLoading(true)
    void loadInitialMenus(storeId, nextMode, nextScenario)
    const controller = new AbortController()
    detailAbortRef.current = controller
    try {
      const nextDetail = await fetchPublicStoreDetail(storeId, {}, requesterFor(nextMode, nextScenario, controller.signal))
      if (!detailCoordinator.isCurrent(request.token)) return
      setDetail(nextDetail)
    } catch (error) {
      if (!detailCoordinator.isCurrent(request.token)) return
      if (classifyPublicReadError(error).kind !== 'cancelled') setDetailError(previewState(error))
    } finally {
      if (detailCoordinator.isCurrent(request.token)) setDetailLoading(false)
      if (detailAbortRef.current === controller) detailAbortRef.current = null
    }
  }

  async function runSearch(nextChoice: ScenarioChoice, nextQuery: PublicStoreSearchQuery, nextMode: PublicReadPreviewMode = mode) {
    listAbortRef.current?.abort()
    abortSelectionRequests()
    const request = coordinator.beginSearch(nextQuery)
    detailCoordinator.invalidate()
    menuCoordinator.invalidate()
    selectedIdRef.current = null
    setState('loading')
    setStores([])
    setNextCursor(null)
    setSelectedId(null)
    setDetail(null)
    setMenus([])
    setDetailError(null)
    setMenuError(null)
    setMenuNextCursor(null)
    setDetailLoading(false)
    setMenusLoading(false)
    setMenusLoadingMore(false)
    setLoadingMore(false)
    setNotice(null)

    if (nextMode === 'fixture' && nextChoice === 'loading') return
    const controller = new AbortController()
    listAbortRef.current = controller
    const nextScenario = scenarioFor(nextChoice)
    try {
      const requester = requesterFor(nextMode, nextScenario, controller.signal)
      const page = await fetchPublicStorePage(request.query, requester)
      if (!coordinator.acceptPage(request.token, page.nextCursor)) return
      setStores(page.items)
      setNextCursor(page.nextCursor)
      const firstStore = page.items[0]
      if (!firstStore) {
        setState('empty')
        return
      }
      setState('success')
      void loadDetail(firstStore.id, nextMode, nextScenario)
    } catch (error) {
      if (!coordinator.isCurrent(request.token)) return
      if (classifyPublicReadError(error).kind !== 'cancelled') setState(previewState(error))
    } finally {
      if (listAbortRef.current === controller) listAbortRef.current = null
    }
  }

  useEffect(() => {
    void runSearch('success', { limit: 2 })
    return () => {
      listAbortRef.current?.abort()
      abortSelectionRequests()
      coordinator.invalidate()
      detailCoordinator.invalidate()
      menuCoordinator.invalidate()
    }
    // 최초 개발용 fixture 로드만 수행합니다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (!__DEV__) {
    return <AppScreen title="개발용 공개 조회"><StatusView tone="locked" title="개발 모드에서만 열 수 있어요" description="실제 서비스 화면과 API 연결에는 포함되지 않습니다." /></AppScreen>
  }

  function submittedQuery(nextMode: PublicReadPreviewMode = mode, overrides: Partial<PublicStoreSearchQuery> = {}): PublicStoreSearchQuery {
    return {
      q: draftQuery || undefined,
      category: nextMode === 'fixture' ? category || undefined : undefined,
      limit: pageLimit(nextMode),
      ...overrides,
    }
  }

  function selectMode(nextMode: PublicReadPreviewMode) {
    if (nextMode === mode) return
    setMode(nextMode)
    setChoice('success')
    setCategory('')
    void runSearch('success', submittedQuery(nextMode, { category: undefined }), nextMode)
  }

  function selectScenario(nextChoice: ScenarioChoice) {
    setChoice(nextChoice)
    if (nextChoice === 'stale-response') {
      setDraftQuery('최신 검색')
      setCategory('')
      void runSearch('success', { q: '느린 검색', limit: 2 })
      void runSearch('success', { q: '최신 검색', limit: 2 })
      setNotice('느린 이전 요청 뒤에 최신 요청을 시작했습니다. 이전 응답은 화면에 반영되지 않습니다.')
      return
    }
    void runSearch(nextChoice, coordinator.currentQuery(), 'fixture')
  }

  function selectCategory(nextCategory: string) {
    setCategory(nextCategory)
    void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery('fixture', { category: nextCategory || undefined }), 'fixture')
  }

  async function loadMore() {
    const request = coordinator.beginNextPage()
    if (request === null) return
    setLoadingMore(true)
    const controller = new AbortController()
    listAbortRef.current?.abort()
    listAbortRef.current = controller
    const nextScenario = scenarioFor(choice)
    let recoveryStarted = false
    try {
      const result = await fetchPublicStorePageWithCursorRecovery(
        request.query,
        requesterFor(mode, nextScenario, controller.signal),
        { onRecoveryStart: () => { recoveryStarted = true } },
      )
      if (!coordinator.acceptPage(request.token, result.page.nextCursor)) return
      if (result.restartedFromFirstPage) {
        setStores(result.page.items)
        setState(result.page.items.length === 0 ? 'empty' : 'success')
        setNotice(`${mode === 'fixture' ? 'Fixture cursor' : '페이지 정보'}가 만료되어 동일한 검색 조건의 첫 페이지를 한 번만 다시 불러왔습니다.`)
        const recovered = reconcileRecoveredSelection(selectedIdRef.current, result.page.items)
        if (recovered.shouldClearDetail) {
          resetPublicReadSelectionAfterCursorRecovery({
            abortRequests: abortSelectionRequests,
            detailCoordinator,
            menuCoordinator,
            clearState: () => {
              selectedIdRef.current = null
              setSelectedId(null)
              setDetail(null)
              setMenus([])
              setDetailError(null)
              setMenuError(null)
              setMenuNextCursor(null)
              setDetailLoading(false)
              setMenusLoading(false)
              setMenusLoadingMore(false)
            },
          })
          if (recovered.shouldReloadDetail && recovered.selectedId !== null) void loadDetail(recovered.selectedId, mode, nextScenario)
        }
      } else {
        setStores((current) => appendUniquePublicStores(current, result.page.items))
      }
      setNextCursor(result.page.nextCursor)
    } catch (error) {
      if (coordinator.isCurrent(request.token) && classifyPublicReadError(error).kind !== 'cancelled') {
        const failure = recoveryStarted ? 'cursor-recovery-failed' : previewState(error)
        if (recoveryStarted) setState(failure)
        else setNotice(`다음 페이지를 불러오지 못했습니다. ${errorCopy[failure].title}`)
      }
    } finally {
      coordinator.finishNextPage(request.token)
      if (coordinator.isCurrent(request.token)) setLoadingMore(false)
      if (listAbortRef.current === controller) listAbortRef.current = null
    }
  }

  async function loadMoreMenus() {
    const request = menuCoordinator.beginNextPage()
    if (request === null) return
    menuAbortRef.current?.abort()
    const controller = new AbortController()
    menuAbortRef.current = controller
    setMenusLoadingMore(true)
    setMenuError(null)
    let recoveryStarted = false
    try {
      const result = await fetchPublicMenuPageWithCursorRecovery(
        request.storeId,
        { limit: pageLimit(mode), cursor: request.cursor },
        requesterFor(mode, scenarioFor(choice), controller.signal),
        { onRecoveryStart: () => { recoveryStarted = true } },
      )
      if (!menuCoordinator.acceptPage(request.token, request.storeId, result.page.nextCursor)) return
      setMenus((current) => result.restartedFromFirstPage ? result.page.items : appendUniquePublicStores(current, result.page.items))
      setMenuNextCursor(result.page.nextCursor)
    } catch (error) {
      if (menuCoordinator.isCurrent(request.token, request.storeId) && classifyPublicReadError(error).kind !== 'cancelled') {
        setMenuError(recoveryStarted ? 'cursor-recovery-failed' : previewState(error))
      }
    } finally {
      menuCoordinator.finishNextPage(request.token)
      if (menuCoordinator.isCurrent(request.token, request.storeId)) setMenusLoadingMore(false)
      if (menuAbortRef.current === controller) menuAbortRef.current = null
    }
  }

  return (
    <AppScreen eyebrow="DEVELOPMENT ONLY" title="공개 매장 조회 미리보기" subtitle={mode === 'fixture' ? 'Fixture 응답을 기존 Adapter로 변환합니다. 실제 Backend를 호출하지 않습니다.' : '명시적으로 설정한 개발 Backend를 호출합니다. 실패해도 Fixture로 자동 전환하지 않습니다.'}>
      <View style={styles.scenarios}><Chip label="Fixture" selected={mode === 'fixture'} onPress={() => selectMode('fixture')} /><Chip label="Backend development" selected={mode === 'backend'} onPress={() => selectMode('backend')} /></View>
      <AppCard style={styles.warning}><Text style={styles.warningTitle}>{mode === 'fixture' ? '가상 응답 전용' : '개발 Backend 전용'}</Text><Text style={styles.warningText}>{mode === 'fixture' ? '매장·메뉴·카테고리·지역은 UI 상태 확인용이며 실제 서비스 데이터가 아닙니다.' : '외부 공개 Router는 아직 비활성입니다. EXPO_PUBLIC_API_BASE_URL에 비밀정보를 넣지 마세요.'}</Text></AppCard>

      {mode === 'fixture' ? <View style={styles.scenarios}>{scenarioChoices.map((item) => <Chip key={item.id} label={item.label} selected={choice === item.id} onPress={() => selectScenario(item.id)} />)}</View> : null}

      <View style={styles.search}>
        <MaterialCommunityIcons name="magnify" size={21} color={colors.brownSoft} />
        <TextInput accessibilityLabel="공개 매장 검색어" maxLength={100} value={draftQuery} onChangeText={setDraftQuery} onSubmitEditing={() => void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery())} placeholder="매장 또는 메뉴 이름 검색" placeholderTextColor={colors.brownSoft} style={styles.input} />
        <AppButton style={styles.searchButton} label="검색" onPress={() => void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery())} />
      </View>
      {mode === 'fixture' ? <><Text style={styles.helper}>카테고리는 Fixture에서만 파생하며 공식 운영 선택지가 아닙니다.</Text><View style={styles.filters}>{publicReadPreviewCategories.map((item) => <Chip key={item.code || 'all'} label={item.name} selected={category === item.code} onPress={() => selectCategory(item.code)} />)}</View></> : <Text style={styles.helper}>공식 category/region catalog가 없어 개발 Backend 모드에서는 검색어만 적용합니다.</Text>}

      {notice ? <View style={styles.notice}><Text style={styles.noticeText}>{notice}</Text></View> : null}

      {state === 'loading' ? <View style={styles.list}><SkeletonCard /><SkeletonCard /></View> : null}
      {state === 'empty' ? <StatusView tone="empty" title="검색 결과가 없어요" description="다른 검색어로 확인해 보세요." actionLabel="검색 초기화" onAction={() => { setDraftQuery(''); setCategory(''); void runSearch('success', { limit: pageLimit(mode) }) }} /> : null}
      {state !== 'loading' && state !== 'success' && state !== 'empty' ? <StatusView tone="error" {...errorCopy[state]} actionLabel="다시 시도" onAction={() => void runSearch(choice, coordinator.currentQuery())} /> : null}

      {state === 'success' ? <>
        <View style={styles.list}>{stores.map((store) => <PublicStoreCard key={store.id} store={store} selected={selectedId === store.id} onPress={() => void loadDetail(store.id, mode, scenarioFor(choice))} />)}</View>
        {nextCursor ? <AppButton loading={loadingMore} disabled={loadingMore} label="다음 페이지 불러오기" variant="secondary" onPress={() => void loadMore()} /> : <Text style={styles.end}>{mode === 'fixture' ? 'Fixture의 마지막 페이지입니다.' : '마지막 페이지입니다.'}</Text>}
        {detailLoading ? <SkeletonCard /> : detailError ? <StatusView tone="error" {...errorCopy[detailError]} actionLabel="상세 다시 불러오기" onAction={() => selectedId && void loadDetail(selectedId, mode, scenarioFor(choice))} /> : detail ? <PublicStoreDetailView detail={detail} /> : null}
        {menusLoading ? <SkeletonCard /> : menuError ? <StatusView tone="error" title="메뉴를 불러오지 못했어요" description={errorCopy[menuError].description} actionLabel="메뉴 다시 불러오기" onAction={() => selectedId && void loadInitialMenus(selectedId, mode, scenarioFor(choice))} /> : <><PublicMenuList items={menus} />{menuNextCursor ? <AppButton loading={menusLoadingMore} disabled={menusLoadingMore} label="메뉴 더 보기" variant="secondary" onPress={() => void loadMoreMenus()} /> : null}</>}
      </> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  warning: { gap: spacing.xs, backgroundColor: colors.orangeSoft },
  warningTitle: { color: colors.orangeDark, fontWeight: '900' },
  warningText: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },
  scenarios: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  search: { minHeight: 54, flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingLeft: spacing.md, borderWidth: 1, borderColor: colors.line, borderRadius: radius.md, backgroundColor: colors.white },
  input: { flex: 1, minWidth: 90, color: colors.brown, fontSize: 14 },
  searchButton: { minHeight: 52, paddingHorizontal: spacing.md, borderRadius: radius.md },
  helper: { color: colors.brownSoft, fontSize: 11 },
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  notice: { padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.greenSoft },
  noticeText: { color: colors.brown, fontSize: 12, lineHeight: 18, fontWeight: '700' },
  list: { gap: spacing.md },
  end: { color: colors.brownSoft, fontSize: 12, textAlign: 'center' },
})
