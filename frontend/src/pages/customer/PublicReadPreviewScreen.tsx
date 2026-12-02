import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useEffect, useRef, useState } from 'react'
import { StyleSheet, Text, TextInput, View } from 'react-native'

import {
  classifyPublicReadError,
  fetchPublicMenuPage,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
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
  createPublicReadPreviewRequester,
  publicReadPreviewCategories,
  type PublicReadPreviewScenario,
} from '../../features/publicReadPreview/mockPublicRead'
import {
  appendUniquePublicStores,
  createPublicReadDetailRequestCoordinator,
  createPublicReadRequestCoordinator,
  reconcileRecoveredSelection,
} from '../../features/publicReadPreview/state'
import { colors, radius, spacing } from '../../styles/theme'

type PreviewState = 'loading' | 'success' | 'empty' | 'network' | 'timeout' | 'invalid-response' | 'not-found' | 'unavailable'
type ScenarioChoice = PreviewState | 'cursor-expired' | 'stale-response'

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

const errorCopy: Record<Exclude<PreviewState, 'loading' | 'success' | 'empty'>, { title: string; description: string }> = {
  network: { title: '가상 네트워크 오류', description: '실제 네트워크를 사용하지 않고 연결 실패 상태만 재현했습니다.' },
  timeout: { title: '가상 요청 시간 초과', description: '응답 제한 시간을 넘긴 상태를 개발용으로 재현했습니다.' },
  'invalid-response': { title: '응답 형식을 확인할 수 없어요', description: 'Adapter가 잘못된 가상 응답 구조를 차단했습니다.' },
  'not-found': { title: '푸드트럭을 찾을 수 없어요', description: '404 STORE_NOT_FOUND 상태의 개발용 미리보기입니다.' },
  unavailable: { title: '공개 조회를 잠시 이용할 수 없어요', description: '503 SERVICE_UNAVAILABLE 상태의 개발용 미리보기입니다.' },
}

function previewState(error: unknown): PreviewState {
  const kind = classifyPublicReadError(error).kind
  if (kind === 'network' || kind === 'timeout' || kind === 'invalid-response' || kind === 'not-found' || kind === 'unavailable') return kind
  return 'invalid-response'
}

function scenarioFor(choice: ScenarioChoice): PublicReadPreviewScenario {
  if (choice === 'loading' || choice === 'stale-response') return 'success'
  return choice
}

export function PublicReadPreviewScreen() {
  const coordinator = useRef(createPublicReadRequestCoordinator()).current
  const detailCoordinator = useRef(createPublicReadDetailRequestCoordinator()).current
  const selectedIdRef = useRef<string | null>(null)
  const [choice, setChoice] = useState<ScenarioChoice>('success')
  const [state, setState] = useState<PreviewState>('loading')
  const [draftQuery, setDraftQuery] = useState('')
  const [category, setCategory] = useState('')
  const [stores, setStores] = useState<readonly PublicStoreListItem[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<PublicStoreDetail | null>(null)
  const [menus, setMenus] = useState<readonly PublicMenuItem[]>([])
  const [detailLoading, setDetailLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  async function loadDetail(storeId: string, requester: PublicReadRequester) {
    const request = detailCoordinator.begin(storeId)
    selectedIdRef.current = storeId
    setSelectedId(storeId)
    setDetailLoading(true)
    try {
      const [nextDetail, nextMenus] = await Promise.all([
        fetchPublicStoreDetail(storeId, {}, requester),
        fetchPublicMenuPage(storeId, {}, requester),
      ])
      if (!detailCoordinator.isCurrent(request.token)) return
      setDetail(nextDetail)
      setMenus(nextMenus.items)
    } catch {
      if (!detailCoordinator.isCurrent(request.token)) return
      setDetail(null)
      setMenus([])
      setNotice('상세 가상 응답을 표시하지 못했습니다.')
    } finally {
      if (detailCoordinator.isCurrent(request.token)) setDetailLoading(false)
    }
  }

  async function runSearch(nextChoice: ScenarioChoice, nextQuery: PublicStoreSearchQuery) {
    const request = coordinator.beginSearch(nextQuery)
    detailCoordinator.invalidate()
    selectedIdRef.current = null
    setState('loading')
    setStores([])
    setNextCursor(null)
    setSelectedId(null)
    setDetail(null)
    setMenus([])
    setDetailLoading(false)
    setLoadingMore(false)
    setNotice(null)

    if (nextChoice === 'loading') return
    const requester = createPublicReadPreviewRequester(scenarioFor(nextChoice))
    try {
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
      void loadDetail(firstStore.id, requester)
    } catch (error) {
      if (!coordinator.isCurrent(request.token)) return
      setState(previewState(error))
    }
  }

  useEffect(() => {
    void runSearch('success', { limit: 2 })
    return () => {
      coordinator.invalidate()
      detailCoordinator.invalidate()
    }
    // 최초 개발용 fixture 로드만 수행합니다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (!__DEV__) {
    return <AppScreen title="개발용 공개 조회"><StatusView tone="locked" title="개발 모드에서만 열 수 있어요" description="실제 서비스 화면과 API 연결에는 포함되지 않습니다." /></AppScreen>
  }

  function submittedQuery(overrides: Partial<PublicStoreSearchQuery> = {}): PublicStoreSearchQuery {
    return { q: draftQuery || undefined, category: category || undefined, limit: 2, ...overrides }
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
    void runSearch(nextChoice, coordinator.currentQuery())
  }

  function selectCategory(nextCategory: string) {
    setCategory(nextCategory)
    void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery({ category: nextCategory || undefined }))
  }

  async function loadMore() {
    const request = coordinator.beginNextPage()
    if (request === null) return
    setLoadingMore(true)
    const requester = createPublicReadPreviewRequester(scenarioFor(choice))
    try {
      const result = await fetchPublicStorePageWithCursorRecovery(request.query, requester)
      if (!coordinator.acceptPage(request.token, result.page.nextCursor)) return
      if (result.restartedFromFirstPage) {
        setStores(result.page.items)
        setNotice('가상 cursor가 만료되어 동일한 검색 조건의 첫 페이지를 한 번만 다시 불러왔습니다.')
        const recovered = reconcileRecoveredSelection(selectedIdRef.current, result.page.items)
        if (recovered.shouldClearDetail) {
          detailCoordinator.invalidate()
          selectedIdRef.current = null
          setSelectedId(null)
          setDetail(null)
          setMenus([])
          setDetailLoading(false)
          if (recovered.shouldReloadDetail && recovered.selectedId !== null) void loadDetail(recovered.selectedId, requester)
        }
      } else {
        setStores((current) => appendUniquePublicStores(current, result.page.items))
      }
      setNextCursor(result.page.nextCursor)
    } catch (error) {
      if (coordinator.isCurrent(request.token)) setNotice(`다음 페이지를 불러오지 못했습니다: ${previewState(error)}`)
    } finally {
      coordinator.finishNextPage(request.token)
      if (coordinator.isCurrent(request.token)) setLoadingMore(false)
    }
  }

  return (
    <AppScreen eyebrow="DEVELOPMENT ONLY · FIXTURE" title="공개 매장 조회 미리보기" subtitle="PR #29 후보 DTO를 기존 Adapter로 변환합니다. 실제 Backend·DB·지도·이미지 API는 호출하지 않습니다.">
      <AppCard style={styles.warning}><Text style={styles.warningTitle}>가상 응답 전용</Text><Text style={styles.warningText}>매장·메뉴·카테고리·지역은 UI 상태 확인용이며 운영 정보나 공식 catalog가 아닙니다.</Text></AppCard>

      <View style={styles.scenarios}>{scenarioChoices.map((item) => <Chip key={item.id} label={item.label} selected={choice === item.id} onPress={() => selectScenario(item.id)} />)}</View>

      <View style={styles.search}>
        <MaterialCommunityIcons name="magnify" size={21} color={colors.brownSoft} />
        <TextInput accessibilityLabel="가상 공개 매장 검색어" maxLength={100} value={draftQuery} onChangeText={setDraftQuery} onSubmitEditing={() => void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery())} placeholder="가상 매장 이름 검색" placeholderTextColor={colors.brownSoft} style={styles.input} />
        <AppButton style={styles.searchButton} label="검색" onPress={() => void runSearch(choice === 'stale-response' ? 'success' : choice, submittedQuery())} />
      </View>
      <Text style={styles.helper}>카테고리는 가상 응답에서만 파생하며 공식 운영 선택지가 아닙니다.</Text>
      <View style={styles.filters}>{publicReadPreviewCategories.map((item) => <Chip key={item.code || 'all'} label={item.name} selected={category === item.code} onPress={() => selectCategory(item.code)} />)}</View>

      {notice ? <View style={styles.notice}><Text style={styles.noticeText}>{notice}</Text></View> : null}

      {state === 'loading' ? <View style={styles.list}><SkeletonCard /><SkeletonCard /></View> : null}
      {state === 'empty' ? <StatusView tone="empty" title="가상 검색 결과가 없어요" description="다른 검색어 또는 가상 카테고리로 확인해 보세요." actionLabel="필터 초기화" onAction={() => { setDraftQuery(''); setCategory(''); void runSearch('success', { limit: 2 }) }} /> : null}
      {state !== 'loading' && state !== 'success' && state !== 'empty' ? <StatusView tone="error" {...errorCopy[state]} actionLabel="가상 응답 다시 보기" onAction={() => void runSearch(choice, coordinator.currentQuery())} /> : null}

      {state === 'success' ? <>
        <View style={styles.list}>{stores.map((store) => <PublicStoreCard key={store.id} store={store} selected={selectedId === store.id} onPress={() => void loadDetail(store.id, createPublicReadPreviewRequester('success'))} />)}</View>
        {nextCursor ? <AppButton loading={loadingMore} disabled={loadingMore} label="다음 페이지 불러오기" variant="secondary" onPress={() => void loadMore()} /> : <Text style={styles.end}>가상 응답의 마지막 페이지입니다.</Text>}
        {detailLoading ? <SkeletonCard /> : detail ? <><PublicStoreDetailView detail={detail} /><PublicMenuList items={menus} /></> : null}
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
