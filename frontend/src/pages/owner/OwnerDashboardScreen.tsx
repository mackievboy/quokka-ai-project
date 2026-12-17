import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, Platform, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions } from 'react-native'

import {
  getOwnerManagedStore,
  type ManagedStore,
  type OwnerSourceAssetImageSource,
} from '../../api/ownerManagement'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { isDevRc2ResultReviewEnabled } from '../../features/ownerApi/rc2ResultReviewTarget'
import {
  createSourceAssetPreviewController,
  type ManagedPreviewController,
} from '../../features/ownerApi/sourceJpegPicker'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

const shortcuts = [
  { label: '매장 정보', subtitle: '대표 사진 · 소개', icon: 'store-outline', tint: '#FFF1E5', iconColor: colors.orange },
  { label: '메뉴 관리', subtitle: '메뉴 · 가격 · 품절', icon: 'food-outline', tint: '#EEF6E6', iconColor: colors.green },
  { label: '영업 일정', subtitle: '위치 · 운영 시간', icon: 'calendar-outline', tint: '#EEF3FF', iconColor: '#3B6FD8' },
  { label: '광고 제작', subtitle: '홍보 문구 · 이미지', icon: 'bullhorn-outline', tint: '#FDECF1', iconColor: '#D64B7A' },
] as const

export function OwnerDashboardScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const { width } = useWindowDimensions()
  const heroHeight = Math.max(150, Math.min(260, Math.round((width - 40) / 2.1)))
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const {
    account,
    authPhase,
    getAccessToken,
    ownerApiMode,
    backendOwnerStores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    hasOwnerAccess,
    refreshBackendOwnerStores,
    ownerApplication,
    profileAlias,
  } = useAppState()

  const isBackendMode = ownerApiMode === 'backend'
  const accountId = authPhase === 'authenticated' && account ? account.id : null
  const activeStore = isBackendMode
    ? (backendOwnerStores.find(store => store.id === selectedBackendStoreId) ?? backendOwnerStores[0] ?? null)
    : null
  const activeStoreId = activeStore?.id ?? ''
  const hasStoreAccess = Boolean(isBackendMode && focused && accountId && hasOwnerAccess && activeStoreId)
  const contextKey = JSON.stringify([accountId, activeStoreId, hasStoreAccess, focused])
  const contextRef = useRef(contextKey)
  contextRef.current = contextKey

  const abortRef = useRef<AbortController | null>(null)
  const seqRef = useRef(0)
  const previewRef = useRef<ManagedPreviewController | null>(null)

  const [storeDetail, setStoreDetail] = useState<ManagedStore | null>(null)
  const [storeDetailContext, setStoreDetailContext] = useState('')
  const [photoPreview, setPhotoPreview] = useState<OwnerSourceAssetImageSource | null>(null)
  const [photoError, setPhotoError] = useState(false)
  const [previewRevision, setPreviewRevision] = useState(0)

  const clearSpotlightState = () => {
    previewRef.current?.clear()
    setPhotoPreview(null)
    setPhotoError(false)
    setPreviewRevision(prev => prev + 1)
    setStoreDetail(null)
    setStoreDetailContext('')
  }

  useEffect(() => {
    abortRef.current?.abort()
    abortRef.current = null
    seqRef.current += 1
    clearSpotlightState()

    if (!hasStoreAccess || !activeStoreId) {
      return () => {
        abortRef.current?.abort()
        abortRef.current = null
        seqRef.current += 1
        previewRef.current?.clear()
      }
    }

    const capturedContext = contextRef.current
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++seqRef.current

    void (async () => {
      try {
        const token = await getAccessToken()
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        if (!token || authPhase !== 'authenticated') {
          clearSpotlightState()
          return
        }
        const detail = await getOwnerManagedStore(activeStoreId, token, undefined, controller.signal)
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        setStoreDetail(detail)
        setStoreDetailContext(capturedContext)
        if (!detail.photoAssetId) return
        if (!previewRef.current) previewRef.current = createSourceAssetPreviewController(Platform.OS === 'web')
        const preview = await previewRef.current.load(activeStoreId, detail.photoAssetId, token)
        if (controller.signal.aborted || seq !== seqRef.current || contextRef.current !== capturedContext) return
        setPhotoPreview(preview)
        setPhotoError(preview === null)
        setPreviewRevision(prev => prev + 1)
      } catch {
        if (seq === seqRef.current && contextRef.current === capturedContext) {
          clearSpotlightState()
        }
      } finally {
        if (seq === seqRef.current && abortRef.current === controller) {
          abortRef.current = null
        }
      }
    })()

    return () => {
      abortRef.current?.abort()
      abortRef.current = null
      seqRef.current += 1
      previewRef.current?.clear()
    }
  }, [accountId, activeStoreId, hasStoreAccess, focused])

  const visibleDetail = storeDetailContext === contextKey ? storeDetail : null
  const visiblePhoto = storeDetailContext === contextKey ? photoPreview : null

  const greetingName = isBackendMode
    ? (activeStore?.name || profileAlias || '트럭세권 점주')
    : (ownerApplication?.truckName || profileAlias || '트럭세권 점주')

  const openProfileSettings = () => {
    navigation.navigate(isBackendMode ? 'AccountSettings' : 'OwnerProfileSettings')
  }

  const openSchedule = () => {
    if (isBackendMode) {
      navigation.navigate('BackendScheduleManagement', activeStore ? { initialStoreId: activeStore.id } : undefined)
      return
    }
    navigation.navigate('OwnerSchedule')
  }

  const handleShortcut = (index: number) => {
    if (index === 0) {
      navigation.navigate('OwnerTabs', { screen: 'OwnerTruck' })
      return
    }
    if (index === 1) {
      navigation.navigate('OwnerTabs', { screen: 'OwnerMenu' })
      return
    }
    if (index === 2) {
      openSchedule()
      return
    }
    navigation.navigate('OwnerAdCreator')
  }

  return (
    <AppScreen hideWinterAccent>
      <View style={[styles.header, winter && styles.winterHero, winter && { height: heroHeight }]}>
        {winter ? <Image source={require('../../assets/owner-winter-hero-card.jpg')} resizeMode="cover" accessible={false} style={styles.heroArtwork} /> : null}
        {winter ? <ChristmasHeroTrim /> : null}
        <View style={styles.heroTop}>
          <View style={styles.heading}>
            <Text style={[styles.eyebrow, winter && styles.winterEyebrow]}>OWNER STUDIO</Text>
            <Text accessibilityRole="header" numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.7} style={[styles.title, winter && styles.winterTitle]}>
              안녕하세요, {greetingName} 님
            </Text>
            <Text numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75} style={[styles.subtitle, winter && styles.winterSub]}>
              오늘도 매장 운영을 간편하게 관리해 보세요.
            </Text>
          </View>
          <View style={styles.headerActions}>
            {!winter ? <TrukuIllustration mood="hello" size={48} /> : null}
            <Pressable
              accessibilityLabel={isBackendMode ? '계정 설정' : '점주 프로필 및 설정'}
              accessibilityRole="button"
              hitSlop={8}
              onPress={openProfileSettings}
              style={({ pressed }) => [styles.settingsButton, winter && styles.winterSettings, pressed && styles.pressed]}
            >
              <MaterialCommunityIcons name="cog-outline" size={22} color={winter ? '#FFFDF8' : colors.brown} />
            </Pressable>
          </View>
        </View>
      </View>

      {isBackendMode && backendOwnerStores.length > 1 ? (
        <View style={styles.switcherSection}>
          <View style={styles.sectionHeaderRow}>
            <Text style={styles.sectionTitle}>내 매장 ({backendOwnerStores.length})</Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="관리 매장 새로고침"
              hitSlop={8}
              onPress={refreshBackendOwnerStores}
              style={({ pressed }) => [styles.refreshPill, pressed && styles.pressed]}
            >
              <MaterialCommunityIcons name="refresh" size={14} color={colors.orangeDark} />
              <Text style={styles.refreshText}>새로고침</Text>
            </Pressable>
          </View>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.switcherTrack}>
            {backendOwnerStores.map((store) => {
              const selected = activeStore?.id === store.id
              return (
                <Pressable
                  key={store.id}
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  onPress={() => setSelectedBackendStoreId(store.id)}
                  style={({ pressed }) => [styles.storePill, selected && styles.storePillActive, pressed && styles.pressed]}
                >
                  <View style={[styles.storeDot, selected ? styles.storeDotActive : styles.storeDotIdle]} />
                  <Text numberOfLines={1} style={[styles.storePillText, selected && styles.storePillTextActive]}>
                    {store.name}
                  </Text>
                </Pressable>
              )
            })}
          </ScrollView>
        </View>
      ) : null}

      {isBackendMode && activeStore ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${activeStore.name} 매장 정보 관리`}
          onPress={() => navigation.navigate('OwnerTabs', { screen: 'OwnerTruck' })}
          style={({ pressed }) => [styles.spotlightCard, pressed && styles.pressedSoft]}
        >
          <View style={styles.spotlightMedia}>
            {visiblePhoto && !photoError ? (
              <Image
                key={`${activeStore.id}:${visibleDetail?.photoAssetId ?? 'none'}:${previewRevision}`}
                source={visiblePhoto}
                style={styles.spotlightImage}
                onError={() => {
                  previewRef.current?.clear()
                  setPhotoPreview(null)
                  setPhotoError(true)
                }}
              />
            ) : (
              <View style={styles.spotlightPlaceholder}>
                <Image source={require('../../assets/christmas/approved-pack/trucks/red_truck.png')} style={styles.spotlightFallbackTruck} />
              </View>
            )}
            <View style={styles.spotlightScrim} />
            <View style={styles.spotlightTopRow}>
              <View style={[styles.statusPill, visibleDetail?.isPublic ? styles.statusPillPublic : styles.statusPillPrivate]}>
                <View style={[styles.statusDot, visibleDetail?.isPublic ? styles.statusDotPublic : styles.statusDotPrivate]} />
                <Text style={[styles.statusPillText, visibleDetail?.isPublic ? styles.statusPillTextPublic : styles.statusPillTextPrivate]}>
                  {visibleDetail ? (visibleDetail.isPublic ? '공개 운영 중' : '비공개 매장') : '매장 확인 중'}
                </Text>
              </View>
              {backendOwnerStores.length <= 1 ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="관리 매장 새로고침"
                  hitSlop={8}
                  onPress={refreshBackendOwnerStores}
                  style={styles.mediaRefreshBtn}
                >
                  <MaterialCommunityIcons name="refresh" size={16} color="#FFFFFF" />
                </Pressable>
              ) : null}
            </View>
            <View style={styles.spotlightOverlayCopy}>
              <Text numberOfLines={1} style={styles.spotlightName}>{visibleDetail?.name ?? activeStore.name}</Text>
              <Text numberOfLines={1} style={styles.spotlightDesc}>
                {visibleDetail?.description?.trim() || '대표 사진과 매장 소개를 등록해 손님에게 매장을 알려보세요.'}
              </Text>
            </View>
          </View>
          <View style={styles.spotlightFooter}>
            <View style={styles.spotlightMetaRow}>
              <MaterialCommunityIcons
                name={visibleDetail?.photoAssetId ? 'check-circle-outline' : 'camera-plus-outline'}
                size={15}
                color={visibleDetail?.photoAssetId ? colors.green : colors.orangeDark}
              />
              <Text style={styles.spotlightMetaText}>
                {visibleDetail?.photoAssetId ? '대표 사진 등록됨' : '대표 사진을 등록해 보세요'}
              </Text>
            </View>
            <View style={styles.spotlightAction}>
              <Text style={styles.spotlightActionText}>매장 편집</Text>
              <MaterialCommunityIcons name="chevron-right" size={16} color={colors.orangeDark} />
            </View>
          </View>
        </Pressable>
      ) : null}

      {!isBackendMode ? (
        <View style={styles.metrics}>
          <AppCard style={[styles.metric, styles.metricGreen]}><Text style={styles.metricLabel}>오늘 방문 수</Text><Text style={styles.metricValue}>–</Text><Text style={styles.metricUnit}>집계 미연동</Text></AppCard>
          <AppCard style={[styles.metric, styles.metricPink]}><Text style={styles.metricLabel}>찜한 수</Text><Text style={styles.metricValue}>–</Text><Text style={styles.metricUnit}>집계 미연동</Text></AppCard>
        </View>
      ) : null}

      <View style={styles.sectionBlock}>
        <Text style={styles.sectionTitle}>빠른 관리</Text>
        <View style={styles.shortcutsGrid}>
          {[0, 2].map((rowStart) => (
            <View key={rowStart} style={styles.shortcutsRow}>
              {shortcuts.slice(rowStart, rowStart + 2).map((item, offset) => {
                const index = rowStart + offset
                return (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={item.label}
                    key={item.label}
                    style={({ pressed }) => [styles.shortcut, pressed && styles.pressedSoft]}
                    onPress={() => handleShortcut(index)}
                  >
                    <View style={[styles.shortcutIcon, { backgroundColor: item.tint }]}>
                      <MaterialCommunityIcons name={item.icon} size={23} color={item.iconColor} />
                    </View>
                    <View style={styles.shortcutCopy}>
                      <Text numberOfLines={1} style={styles.shortcutText}>{item.label}</Text>
                      <Text numberOfLines={1} style={styles.shortcutSub}>{item.subtitle}</Text>
                    </View>
                  </Pressable>
                )
              })}
            </View>
          ))}
        </View>
      </View>

      <Pressable accessibilityRole="button" onPress={openSchedule} style={({ pressed }) => [pressed && styles.pressedSoft]}>
        <View style={styles.scheduleBanner}>
          <View style={styles.scheduleIcon}><MaterialCommunityIcons name="calendar-clock-outline" size={24} color={colors.green} /></View>
          <View style={styles.scheduleCopy}>
            <Text style={styles.scheduleTitle}>{isBackendMode ? '오늘의 영업 일정 확인하기' : '영업 일정 확인'}</Text>
            <Text style={styles.scheduleText}>{isBackendMode ? '등록된 영업 위치와 운영 시간을 바로 관리할 수 있어요.' : '일정 화면의 개발용 미리보기를 확인해 주세요.'}</Text>
          </View>
          <MaterialCommunityIcons name="chevron-right" size={20} color={colors.brownSoft} />
        </View>
      </Pressable>

      <View style={styles.utilityCard}>
        <Pressable accessibilityRole="button" onPress={openProfileSettings} style={({ pressed }) => [styles.utilityRow, pressed && styles.pressedSoft]}>
          <View style={styles.utilityLeft}>
            <MaterialCommunityIcons name="account-cog-outline" size={20} color={colors.brownSoft} />
            <Text style={styles.utilityLabel}>{isBackendMode ? '계정 설정' : '점주 프로필·설정'}</Text>
          </View>
          <MaterialCommunityIcons name="chevron-right" size={18} color={colors.brownSoft} />
        </Pressable>
        {isBackendMode ? (
          <>
            <View style={styles.utilityDivider} />
            <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerTabs')} style={({ pressed }) => [styles.utilityRow, pressed && styles.pressedSoft]}>
              <View style={styles.utilityLeft}>
                <MaterialCommunityIcons name="map-search-outline" size={20} color={colors.brownSoft} />
                <Text style={styles.utilityLabel}>소비자 화면으로 돌아가기</Text>
              </View>
              <MaterialCommunityIcons name="chevron-right" size={18} color={colors.brownSoft} />
            </Pressable>
          </>
        ) : null}
      </View>

      {isBackendMode && isDevRc2ResultReviewEnabled() ? (
        <AppButton variant="secondary" label="RC2 결과 조회 (읽기 전용)" onPress={() => navigation.navigate('OwnerRc2ResultReview')} />
      ) : null}

      {(!isBackendMode && __DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? (
        <AppCard style={styles.admin}>
          <Text style={styles.adminTitle}>운영 관리</Text>
          <Text style={styles.adminText}>관리자 신청 검토 화면도 함께 확인할 수 있어요.</Text>
          <Pressable onPress={() => navigation.navigate('AdminDashboard')}><Text style={styles.adminLink}>관리자 화면 열기 →</Text></Pressable>
        </AppCard>
      ) : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  winterHero: { backgroundColor: '#142418', borderColor: '#D4AD69', borderWidth: 1, flexShrink: 0, width: '100%', justifyContent: 'space-between' },
  heroArtwork: { ...StyleSheet.absoluteFill, width: '100%', height: '100%' },
  winterTitle: { color: '#FFFDF8', textShadowColor: '#101D13', textShadowOffset: { width: 0, height: 1 }, textShadowRadius: 5 },
  winterSub: { color: '#FFF8EE', textShadowColor: '#101D13', textShadowOffset: { width: 0, height: 1 }, textShadowRadius: 4 },
  winterEyebrow: { color: '#F3D49A' },
  header: { padding: 18, overflow: 'hidden', borderRadius: 24, backgroundColor: '#FFEAD3' },
  heroTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm, zIndex: 1 },
  heading: { flex: 1, minWidth: 0 },
  headerActions: { flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  eyebrow: { color: colors.orangeDark, marginBottom: 4, fontSize: 11, fontWeight: '800', letterSpacing: 1 },
  title: { color: colors.brown, fontSize: 21, fontWeight: '900', letterSpacing: -0.6, lineHeight: 27 },
  subtitle: { color: colors.brownSoft, marginTop: 4, fontSize: 13, lineHeight: 19 },
  settingsButton: { width: 42, height: 42, flexShrink: 0, alignItems: 'center', justifyContent: 'center', borderRadius: 21, backgroundColor: 'rgba(255,255,255,0.88)' },
  winterSettings: { backgroundColor: '#14241899', borderColor: '#FFFFFF66', borderWidth: 1 },
  pressed: { opacity: 0.78, transform: [{ scale: 0.98 }] },
  pressedSoft: { opacity: 0.9, transform: [{ scale: 0.99 }] },

  switcherSection: { gap: spacing.sm },
  sectionHeaderRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  sectionTitle: { color: colors.brown, fontSize: 15, fontWeight: '900', letterSpacing: -0.3 },
  refreshPill: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 5, borderRadius: radius.pill, backgroundColor: '#FFF0E2' },
  refreshText: { color: colors.orangeDark, fontSize: 11, fontWeight: '800' },
  switcherTrack: { gap: 8, paddingVertical: 2 },
  storePill: { flexDirection: 'row', alignItems: 'center', gap: 7, maxWidth: 210, paddingHorizontal: 14, paddingVertical: 10, borderRadius: radius.pill, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 8, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  storePillActive: { backgroundColor: colors.brown },
  storeDot: { width: 7, height: 7, borderRadius: 4 },
  storeDotIdle: { backgroundColor: '#D8C7B8' },
  storeDotActive: { backgroundColor: colors.orange },
  storePillText: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  storePillTextActive: { color: colors.white },

  spotlightCard: { overflow: 'hidden', borderRadius: 24, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.08, shadowRadius: 16, shadowOffset: { width: 0, height: 6 }, elevation: 3 },
  spotlightMedia: { height: 196, backgroundColor: '#F6E5D4', justifyContent: 'space-between' },
  spotlightImage: { ...StyleSheet.absoluteFill, width: '100%', height: '100%', resizeMode: 'cover' },
  spotlightPlaceholder: { ...StyleSheet.absoluteFill, alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFEAD3' },
  spotlightFallbackTruck: { width: '100%', height: '100%', resizeMode: 'cover', opacity: 0.85 },
  spotlightScrim: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(28, 18, 12, 0.36)' },
  spotlightTopRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', padding: 14 },
  statusPill: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 11, paddingVertical: 6, borderRadius: radius.pill },
  statusPillPublic: { backgroundColor: 'rgba(235, 247, 226, 0.95)' },
  statusPillPrivate: { backgroundColor: 'rgba(255, 248, 241, 0.92)' },
  statusDot: { width: 7, height: 7, borderRadius: 4 },
  statusDotPublic: { backgroundColor: colors.green },
  statusDotPrivate: { backgroundColor: colors.brownSoft },
  statusPillText: { fontSize: 11, fontWeight: '900' },
  statusPillTextPublic: { color: '#3E6B1E' },
  statusPillTextPrivate: { color: colors.brownSoft },
  mediaRefreshBtn: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(28, 18, 12, 0.45)' },
  spotlightOverlayCopy: { paddingHorizontal: 16, paddingBottom: 15, gap: 3 },
  spotlightName: { color: '#FFFFFF', fontSize: 20, fontWeight: '900', letterSpacing: -0.4, textShadowColor: 'rgba(0,0,0,0.35)', textShadowOffset: { width: 0, height: 1 }, textShadowRadius: 4 },
  spotlightDesc: { color: 'rgba(255,255,255,0.9)', fontSize: 12, lineHeight: 17 },
  spotlightFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 13, backgroundColor: colors.white },
  spotlightMetaRow: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  spotlightMetaText: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  spotlightAction: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  spotlightActionText: { color: colors.orangeDark, fontSize: 12, fontWeight: '900' },

  sectionBlock: { gap: spacing.sm },
  shortcutsGrid: { gap: 10 },
  shortcutsRow: { flexDirection: 'row', gap: 10 },
  shortcut: { flex: 1, minWidth: 0, minHeight: 112, justifyContent: 'space-between', padding: 15, gap: 10, borderRadius: 20, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.05, shadowRadius: 10, shadowOffset: { width: 0, height: 3 }, elevation: 2 },
  shortcutIcon: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 14 },
  shortcutCopy: { gap: 2 },
  shortcutText: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  shortcutSub: { color: colors.brownSoft, fontSize: 11, fontWeight: '600' },

  scheduleBanner: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 16, borderRadius: 20, backgroundColor: '#F3F9EE' },
  scheduleIcon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: colors.white },
  scheduleCopy: { flex: 1, gap: 2 },
  scheduleTitle: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  scheduleText: { color: colors.brownSoft, fontSize: 12, lineHeight: 17 },

  utilityCard: { overflow: 'hidden', borderRadius: 18, backgroundColor: colors.white, shadowColor: '#35241B', shadowOpacity: 0.04, shadowRadius: 8, shadowOffset: { width: 0, height: 2 }, elevation: 1 },
  utilityRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 16, paddingVertical: 14 },
  utilityLeft: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  utilityLabel: { color: colors.brown, fontSize: 13, fontWeight: '800' },
  utilityDivider: { height: 1, marginHorizontal: 16, backgroundColor: '#F3E9DF' },

  metrics: { flexDirection: 'row', gap: spacing.md },
  metric: { flex: 1, minHeight: 120 },
  metricGreen: { backgroundColor: colors.greenSoft },
  metricPink: { backgroundColor: colors.pinkSoft },
  metricLabel: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  metricValue: { color: colors.brown, marginTop: spacing.sm, fontSize: 32, fontWeight: '900' },
  metricUnit: { color: colors.brownSoft, fontSize: 11 },
  admin: { backgroundColor: colors.orangeSoft },
  adminTitle: { color: colors.brown, fontWeight: '900' },
  adminText: { color: colors.brownSoft, marginVertical: 5, fontSize: 12 },
  adminLink: { color: colors.orange, fontSize: 13, fontWeight: '900' },
})
