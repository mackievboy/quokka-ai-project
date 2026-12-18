import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'

import type { OwnerAdJob, OwnerAdJobState } from '../../api/ownerAdJobs'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { filterAndSortAds, type AdLibraryFilter } from '../../features/advertising/library'
import {
  formatKstDateTime,
  formatKstSessionRange,
  loadOwnerAdJobPage,
  ownerAdStateLabel,
  type OwnerListErrorKind,
} from '../../features/ownerApi/adFlow'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

const PAGE_LIMIT = 20

function mergeById<T extends { id: string }>(prev: readonly T[], incoming: readonly T[]): T[] {
  const seen = new Set(prev.map(item => item.id))
  const next = [...prev]
  for (const item of incoming) {
    if (!seen.has(item.id)) {
      seen.add(item.id)
      next.push(item)
    }
  }
  return next
}

function isRevocationErrorKind(kind: OwnerListErrorKind): boolean {
  return kind === 'auth' || kind === 'forbidden' || kind === 'not-found'
}

function admissionBadgeTone(state: OwnerAdJobState): 'orange' | 'red' {
  return state === 'failed' ? 'red' : 'orange'
}

function summarizeJobMenus(job: OwnerAdJob): string {
  const featured = job.inputSnapshot.menus.find(menu => menu.id === job.inputSnapshot.featured_menu_id) ?? job.inputSnapshot.menus[0]
  const baseName = featured?.name ?? '메뉴 정보'
  const extra = job.inputSnapshot.menus.length - 1
  return extra > 0 ? `${baseName} 외 ${extra}개` : baseName
}

function BackendAdManagementScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const {
    account,
    authPhase,
    getAccessToken,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
  } = useAppState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const storeId = selectedBackendStoreId || (backendOwnerStores[0]?.id ?? '')
  const selectedStore = backendOwnerStores.find(store => store.id === storeId)
  const hasStoreAccess = Boolean(focused && accountId && hasOwnerAccess && selectedStore)
  const activeContext = JSON.stringify([accountId, storeId, hasStoreAccess, focused])
  const activeContextRef = useRef(activeContext)
  activeContextRef.current = activeContext

  const [jobs, setJobs] = useState<OwnerAdJob[]>([])
  const [jobsContext, setJobsContext] = useState('')
  const [nextAfter, setNextAfter] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<{ kind: OwnerListErrorKind; message: string } | null>(null)

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)

  const fetchJobPage = async (targetStoreId: string, after?: string) => {
    const capturedContext = activeContextRef.current
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current
    const isAppend = after !== undefined
    if (isAppend) {
      setLoadingMore(true)
    } else {
      setLoading(true)
      setError(null)
    }
    try {
      const token = await getAccessToken()
      if (controller.signal.aborted || seq !== seqRef.current || activeContextRef.current !== capturedContext) return
      if (!token || authPhase !== 'authenticated') {
        setJobs([])
        setJobsContext('')
        setNextAfter(null)
        setLoaded(false)
        setError({ kind: 'auth', message: '세션이 만료되었습니다. 다시 로그인해 주세요.' })
        return
      }
      const result = await loadOwnerAdJobPage(
        targetStoreId,
        token,
        { limit: PAGE_LIMIT, after, signal: controller.signal },
      )
      if (controller.signal.aborted || seq !== seqRef.current || activeContextRef.current !== capturedContext || result.status === 'cancelled') return
      if (result.status === 'error') {
        if (isRevocationErrorKind(result.kind)) {
          setJobs([])
          setJobsContext('')
          setNextAfter(null)
          setLoaded(false)
        }
        setError({ kind: result.kind, message: result.message })
        return
      }
      setError(null)
      setLoaded(true)
      setJobsContext(capturedContext)
      setNextAfter(result.nextAfter)
      setJobs(prev => (isAppend ? mergeById(prev, result.items) : [...result.items]))
    } finally {
      if (seq === seqRef.current) {
        if (abortRef.current === controller) abortRef.current = null
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    setJobs([])
    setJobsContext('')
    setNextAfter(null)
    setLoading(false)
    setLoadingMore(false)
    setLoaded(false)
    setError(null)

    if (hasStoreAccess && storeId) {
      void fetchJobPage(storeId)
    }

    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
    }
  }, [accountId, storeId, hasStoreAccess, focused])

  const visibleJobs = jobsContext === activeContext ? jobs : []
  const visibleLoaded = jobsContext === activeContext && loaded
  const visibleNextAfter = jobsContext === activeContext ? nextAfter : null

  return (
    <AppScreen eyebrow="AD STUDIO" title="광고 관리" subtitle="홍보 문구와 이미지를 만들고 진행 상태를 한곳에서 확인하세요.">
      {backendOwnerStores.length > 1 ? (
        <View style={styles.switcherWrap}>
          <Text style={styles.sectionHeading}>내 매장 ({backendOwnerStores.length})</Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.switcherTrack}>
            {backendOwnerStores.map((store) => {
              const selected = storeId === store.id
              return (
                <Pressable
                  key={store.id}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  onPress={() => setSelectedBackendStoreId(store.id)}
                  style={[styles.storePill, selected && styles.storePillActive]}
                >
                  <View style={[styles.storeDot, selected ? styles.storeDotActive : styles.storeDotIdle]} />
                  <Text numberOfLines={1} style={[styles.storePillText, selected && styles.storePillTextActive]}>{store.name}</Text>
                </Pressable>
              )
            })}
          </ScrollView>
        </View>
      ) : null}

      <View style={[styles.createHero, winter && styles.createHeroWinter]}>
        {winter ? <ChristmasTrim corner /> : null}
        <View style={styles.createHeroTop}>
          <View style={styles.createHeroIcon}>
            <MaterialCommunityIcons name="creation" size={22} color={colors.orangeDark} />
          </View>
          <View style={styles.createHeroCopy}>
            <Text style={styles.createHeroTitle}>오늘의 홍보 콘텐츠 만들기</Text>
            <Text style={styles.createHeroSub}>영업 일정과 메뉴, 사진만 고르면 SNS 문구와 이미지를 준비해 드려요.</Text>
          </View>
        </View>
        <AppButton label="새 광고 만들기" disabled={!hasStoreAccess} onPress={() => navigation.navigate('OwnerAdCreator')} />
      </View>

      <View style={styles.historyHeader}>
        <View style={styles.historyTitleRow}>
          <Text style={styles.sectionHeading}>광고 이력</Text>
          {visibleJobs.length > 0 ? <View style={styles.countBadge}><Text style={styles.countBadgeText}>{visibleJobs.length}</Text></View> : null}
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="광고 이력 새로고침"
          disabled={!hasStoreAccess || loading || loadingMore}
          onPress={() => { if (storeId) void fetchJobPage(storeId) }}
          style={styles.refreshPill}
        >
          <MaterialCommunityIcons name="refresh" size={14} color={colors.orangeDark} />
          <Text style={styles.refreshText}>새로고침</Text>
        </Pressable>
      </View>

      {loading ? (
        <StatusView tone="loading" title="광고 이력을 불러오는 중이에요" description="접수된 광고 작업 목록을 확인하고 있습니다." />
      ) : null}

      {error ? (
        <StatusView
          tone={isRevocationErrorKind(error.kind) ? 'locked' : 'error'}
          title={
            error.kind === 'auth'
              ? '로그인이 만료되었어요'
              : error.kind === 'unavailable'
                ? '이력 조회가 잠시 지연되고 있어요'
                : error.kind === 'invalid-query'
                  ? '목록을 처음부터 다시 불러와 주세요'
                  : '광고 이력을 불러오지 못했어요'
          }
          description={error.message}
          actionLabel={
            error.kind === 'auth'
              ? '다시 로그인'
              : error.kind === 'invalid-query'
                ? '처음부터 다시 불러오기'
                : '다시 조회'
          }
          onAction={
            error.kind === 'auth'
              ? () => navigation.replace('OwnerLogin', { intent: 'profile' })
              : () => { if (storeId) void fetchJobPage(storeId) }
          }
        />
      ) : null}

      {!loading && visibleLoaded && !error && visibleJobs.length === 0 ? (
        <StatusView
          tone="empty"
          title="아직 만든 광고가 없어요"
          description="첫 광고를 만들면 이곳에서 진행 상태와 완성된 결과를 바로 확인할 수 있어요."
          actionLabel="새 광고 만들기"
          onAction={() => navigation.navigate('OwnerAdCreator')}
        />
      ) : null}

      {visibleJobs.length > 0 ? (
        <View style={styles.list}>
          {visibleJobs.map((job) => (
            <Pressable
              key={job.id}
              accessibilityRole="button"
              accessibilityLabel={`광고 작업 상세 보기 · ${summarizeJobMenus(job)} · ${ownerAdStateLabel[job.state]}`}
              style={({ pressed }) => [styles.jobCard, pressed && styles.jobCardPressed]}
              onPress={() => {
                if (!selectedStore) return
                navigation.navigate('BackendAdJob', {
                  storeId: selectedStore.id,
                  storeName: selectedStore.name,
                  existingJob: job,
                })
              }}
            >
              <View style={styles.rowBetween}>
                <Text numberOfLines={1} style={styles.jobTitle}>{summarizeJobMenus(job)}</Text>
                <StatusBadge tone={admissionBadgeTone(job.state)} label={ownerAdStateLabel[job.state]} />
              </View>
              <View style={styles.metaLine}>
                <MaterialCommunityIcons name="calendar-clock-outline" size={14} color={colors.brownSoft} />
                <Text numberOfLines={1} style={styles.metaInline}>
                  {formatKstSessionRange(job.inputSnapshot.session.start_at, job.inputSnapshot.session.end_at)}
                  {job.inputSnapshot.session.place_name ? ` · ${job.inputSnapshot.session.place_name}` : ''}
                </Text>
              </View>
              {job.inputSnapshot.mood || job.inputSnapshot.promotion ? (
                <View style={styles.tagRow}>
                  {job.inputSnapshot.mood ? <View style={styles.tagChip}><Text style={styles.tagText}>{job.inputSnapshot.mood}</Text></View> : null}
                  {job.inputSnapshot.promotion ? <Text style={styles.promoSnippet} numberOfLines={1}>{job.inputSnapshot.promotion}</Text> : null}
                </View>
              ) : null}
              <View style={styles.jobFooter}>
                <Text style={styles.createdMeta}>접수 {formatKstDateTime(job.createdAt)}</Text>
                <View style={styles.jobFooterAction}>
                  <Text style={styles.jobFooterActionText}>상세 · 결과 보기</Text>
                  <MaterialCommunityIcons name="chevron-right" size={15} color={colors.orangeDark} />
                </View>
              </View>
            </Pressable>
          ))}
        </View>
      ) : null}

      {visibleNextAfter !== null ? (
        <AppButton
          variant="secondary"
          label="이전 광고 더 보기"
          loading={loadingMore}
          disabled={!hasStoreAccess || loading || loadingMore}
          onPress={() => { if (storeId && visibleNextAfter) void fetchJobPage(storeId, visibleNextAfter) }}
        />
      ) : null}

      <Text style={styles.futureFootnote}>완성된 광고의 상세·결과 화면에서 Instagram 게시를 준비하고 승인할 수 있습니다.</Text>
    </AppScreen>
  )
}

function MockAdManagementScreen() {
  const premiumPhotography = useMockPhotography()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { advertisements, adminAdReviews } = useAppState()
  const [showEmpty, setShowEmpty] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<AdLibraryFilter>('active')
  const [newestFirst, setNewestFirst] = useState(true)
  const activeCount = advertisements.filter((ad) => !ad.archived).length
  const archivedCount = advertisements.filter((ad) => ad.archived).length
  const visibleAds = filterAndSortAds(advertisements, {
    query,
    filter,
    sort: newestFirst ? 'newest' : 'oldest',
  })
  const reviewLabelFor = (adId: string) => {
    const review = adminAdReviews.find((item) => item.advertisementId === adId)
    if (!review) return null
    return review.status === 'approved' ? '검토 승인' : review.status === 'rejected' ? '검토 반려' : '검토 대기'
  }
  const hasFilter = Boolean(query.trim()) || filter !== 'all'
  return <AppScreen eyebrow="OWNER / AD LIBRARY" title="광고 관리" subtitle="저장한 광고 초안을 검색·필터·정렬하고 보관함을 관리할 수 있습니다.">
    <AppCard>
      <FormField label="저장한 광고 검색" value={query} onChangeText={setQuery} placeholder="광고명, 메뉴명 또는 해시태그" />
      <View style={styles.filters}>
        <Chip label={`전체 (${advertisements.length})`} selected={filter === 'all'} onPress={() => setFilter('all')} />
        <Chip label={`초안 (${activeCount})`} selected={filter === 'active'} onPress={() => setFilter('active')} />
        <Chip label={`보관함 (${archivedCount})`} selected={filter === 'archived'} onPress={() => setFilter('archived')} />
      </View>
      <View style={styles.filters}>
        <Chip label="최신순" selected={newestFirst} onPress={() => setNewestFirst(true)} />
        <Chip label="오래된순" selected={!newestFirst} onPress={() => setNewestFirst(false)} />
      </View>
      <Text style={styles.notice}>이 목록은 이 기기의 광고 초안입니다. 제작·게시 상태는 Backend 연결 후 확인할 수 있습니다.</Text>
    </AppCard>
    {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label={showEmpty ? '개발 모드: 광고 목록 보기' : '개발 모드: 빈 목록 보기'} onPress={() => setShowEmpty((value) => !value)} /> : null}
    {showEmpty || visibleAds.length === 0 ? <StatusView tone="empty" title={filter === 'archived' && !query ? '보관함에 저장된 광고가 없어요' : hasFilter ? '일치하는 광고가 없어요' : '저장한 광고가 없어요'} description={filter === 'archived' && !query ? '광고 상세에서 보관함으로 이동한 초안이 이곳에 표시됩니다.' : hasFilter ? '검색어 또는 보관함 필터를 바꿔 다시 찾아보세요.' : '첫 광고를 만들면 이 기기의 초안 목록에 표시됩니다.'} actionLabel={hasFilter ? '필터 초기화' : '광고 만들기'} onAction={() => hasFilter ? (setQuery(''), setFilter('all')) : navigation.navigate('OwnerAdCreator')} /> : <View style={styles.list}>{visibleAds.map((ad) => {
      const reviewLabel = reviewLabelFor(ad.id)
      return <Pressable accessibilityRole="button" accessibilityLabel={`${ad.title} 광고 상세 보기`} key={ad.id} onPress={() => navigation.navigate('OwnerAdDetail', { adId: ad.id })}><AppCard style={styles.card}><Image source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} /><View style={styles.copy}><View style={styles.badges}><View style={[styles.badge, ad.archived && styles.archivedBadge]}><Text style={[styles.badgeText, ad.archived && styles.archivedBadgeText]}>{ad.archived ? '보관함' : '로컬 초안'}</Text></View>{reviewLabel ? <View style={styles.reviewBadge}><Text style={styles.reviewBadgeText}>{reviewLabel} · 개발용</Text></View> : null}</View><Text style={styles.title}>{ad.title}</Text><Text style={styles.meta}>{ad.createdAt} · {ad.featuredName}</Text><Text style={styles.caption} numberOfLines={2}>{ad.instagramCaption}</Text></View></AppCard></Pressable>
    })}</View>}
    <AppButton label="새 광고 만들기" onPress={() => navigation.navigate('OwnerAdCreator')} />

  </AppScreen>
}

export function AdManagementScreen() {
  const { ownerApiMode } = useAppState()
  return ownerApiMode === 'backend' ? <BackendAdManagementScreen /> : <MockAdManagementScreen />
}

const styles = StyleSheet.create({
  switcherWrap: { gap: spacing.sm },
  switcherTrack: { gap: 8, paddingVertical: 2 },
  storePill: { flexDirection: 'row', alignItems: 'center', gap: 7, maxWidth: 210, paddingHorizontal: 14, paddingVertical: 10, borderRadius: radius.pill, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 8, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  storePillActive: { backgroundColor: colors.brown },
  storeDot: { width: 7, height: 7, borderRadius: 4 },
  storeDotIdle: { backgroundColor: '#D8C7B8' },
  storeDotActive: { backgroundColor: colors.orange },
  storePillText: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  storePillTextActive: { color: colors.white },

  createHero: { gap: spacing.md, padding: 18, borderRadius: 24, backgroundColor: '#FFF0E2', overflow: 'hidden' },
  createHeroWinter: { backgroundColor: '#FFF4E6', borderWidth: 1, borderColor: '#E2C59B' },
  createHeroTop: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  createHeroIcon: { width: 44, height: 44, borderRadius: 15, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.white },
  createHeroCopy: { flex: 1, gap: 4 },
  createHeroTitle: { color: colors.brown, fontSize: 16, fontWeight: '900', letterSpacing: -0.3 },
  createHeroSub: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },

  historyHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 4 },
  historyTitleRow: { flexDirection: 'row', alignItems: 'center', gap: 7 },
  countBadge: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: radius.pill, backgroundColor: '#F3E6D8' },
  countBadgeText: { color: colors.brown, fontSize: 11, fontWeight: '900' },
  refreshPill: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 5, borderRadius: radius.pill, backgroundColor: '#FFF0E2' },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.xs },
  sectionHeading: { color: colors.brown, fontSize: 15, fontWeight: '900' },
  refreshText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },

  jobCard: { gap: 9, padding: 16, borderRadius: 20, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 12, shadowOffset: { width: 0, height: 4 }, elevation: 2 },
  jobCardPressed: { opacity: 0.9, transform: [{ scale: 0.99 }] },
  jobTitle: { flex: 1, color: colors.brown, fontSize: 16, fontWeight: '900', letterSpacing: -0.3 },
  metaLine: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  metaInline: { flex: 1, color: colors.brownSoft, fontSize: 12, fontWeight: '600' },
  tagRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tagChip: { paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: '#FFF4EA' },
  tagText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },
  promoSnippet: { flex: 1, color: colors.brownSoft, fontSize: 12 },
  jobFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingTop: 10, borderTopWidth: 1, borderTopColor: '#F3E9DF' },
  createdMeta: { color: colors.brownSoft, fontSize: 11, fontWeight: '600' },
  jobFooterAction: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  jobFooterActionText: { color: colors.orangeDark, fontSize: 12, fontWeight: '800' },
  futureFootnote: { color: colors.brownSoft, fontSize: 11, textAlign: 'center', paddingVertical: 4 },

  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.sm },
  list: { gap: spacing.md },
  card: { padding: 0, overflow: 'hidden' },
  image: { width: '100%', height: 215, resizeMode: 'cover' },
  placeholder: { height: 215, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.orangeSoft },
  emoji: { fontSize: 70 },
  copy: { padding: spacing.lg },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  badge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.greenSoft },
  archivedBadge: { backgroundColor: colors.orangeSoft },
  badgeText: { color: colors.green, fontSize: 10, fontWeight: '900' },
  archivedBadgeText: { color: colors.orangeDark },
  reviewBadge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.surfaceStrong },
  reviewBadgeText: { color: colors.brownSoft, fontSize: 10, fontWeight: '800' },
  title: { color: colors.brown, marginTop: spacing.sm, fontSize: 18, fontWeight: '900' },
  meta: { color: colors.brownSoft, marginTop: 5, fontSize: 11 },
  caption: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12, lineHeight: 18 },
  notice: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10, textAlign: 'center' },
})
