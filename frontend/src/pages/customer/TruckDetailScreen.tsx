import * as Clipboard from 'expo-clipboard'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { useIsFocused } from '@react-navigation/native'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useEffect, useRef, useState } from 'react'
import { Alert, Image, ImageBackground, Linking, Platform, Pressable, RefreshControl, ScrollView, Share, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppScreen } from '../../components/AppScreen'
import { OfflineBanner } from '../../components/OfflineBanner'
import { SkeletonCard } from '../../components/SkeletonCard'
import { StatusView } from '../../components/StatusView'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import { kakaoDirectionsUrl, kakaoSearchUrl } from '../../features/map/kakaoLinks'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicStoreDetail } from '../../features/publicRead/usePublicRead'
import { publicDistance, publicOpenStatus, publicPrice, publicSessionTime } from '../../features/publicReadPreview/state'

type Props = NativeStackScreenProps<RootStackParamList, 'TruckDetail'>
type DetailTab = 'menu' | 'info'

const FALLBACK_TRUCK = require('../../assets/christmas/approved-pack/trucks/red_truck.png')

function BackendTruckDetail({ navigation, storeId }: { navigation: Props['navigation']; storeId: string }) {
  const focused = useIsFocused()
  const { favoriteIds, toggleFavorite, recordViewedTruck } = useAppState()
  const [tab, setTab] = useState<DetailTab>('menu')
  const [imageFailed, setImageFailed] = useState(false)
  const [shareFeedback, setShareFeedback] = useState('')
  const state = usePublicStoreDetail(true, storeId)
  const wasFocusedRef = useRef(focused)
  useEffect(() => {
    if (focused && !wasFocusedRef.current) {
      state.reload()
    }
    wasFocusedRef.current = focused
  }, [focused])
  const detail = state.detail
  useEffect(() => setImageFailed(false), [detail?.imageUrl])
  useEffect(() => { if (detail?.id) recordViewedTruck(detail.id) }, [detail?.id])

  if (state.loading && !detail) return <AppScreen title="푸드트럭 상세"><Text style={styles.loadingText}>공개 매장 정보를 불러오는 중이에요.</Text><SkeletonCard /><SkeletonCard /></AppScreen>
  if (state.error || !detail) return <AppScreen title="푸드트럭 상세"><PublicReadStatus error={state.error ?? 'not-found'} onRetry={state.reload} /></AppScreen>

  const liked = favoriteIds.has(detail.id)
  const location = detail.displayLocation?.placeName ?? detail.displayLocation?.region?.name ?? null
  const distance = publicDistance(detail.distanceM)
  const hasCoordinates = detail.displayLocation?.latitude !== null && detail.displayLocation?.latitude !== undefined && detail.displayLocation?.longitude !== null && detail.displayLocation?.longitude !== undefined
  const openDirections = async () => {
    if (!hasCoordinates) return
    const url = kakaoDirectionsUrl(detail.name, { latitude: detail.displayLocation!.latitude!, longitude: detail.displayLocation!.longitude! })
    if (!url) { Alert.alert('위치 정보 없음', '유효한 영업 위치 좌표가 없습니다.'); return }
    try { await Linking.openURL(url) } catch { setShareFeedback('카카오맵을 열 수 없습니다. 잠시 후 다시 시도해 주세요.'); if (Platform.OS !== 'web') Alert.alert('카카오맵을 열 수 없어요', '잠시 후 다시 시도해 주세요.') }
  }
  const shareStore = async () => {
    const message = `${detail.name}\nquokkafoodtruck://trucks/${detail.id}`
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(message)
        setShareFeedback('매장 공유 링크를 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message })
    } catch { setShareFeedback('공유를 완료하지 못했습니다.') }
  }

  return <SafeAreaView style={styles.screen} edges={['bottom', 'left', 'right']}>
    {focused ? <StatusBar style="light" /> : null}
    <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent} refreshControl={<RefreshControl refreshing={state.loading} onRefresh={state.reload} />}>
      <View style={styles.hero}>
        <Image key={detail.imageUrl ?? 'fallback'} source={detail.imageUrl && !imageFailed ? { uri: detail.imageUrl, cache: 'reload' } : FALLBACK_TRUCK} resizeMode={detail.imageUrl && !imageFailed ? 'cover' : 'contain'} onError={() => setImageFailed(true)} style={styles.backendHeroImage} accessibilityLabel={detail.imageUrl && !imageFailed ? '푸드트럭 대표 이미지' : '기본 푸드트럭 이미지'} />
        <View style={styles.heroShade} />
        <SafeAreaView edges={['top']} style={styles.heroHeader}>
          <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.heroButton}><MaterialCommunityIcons name="chevron-left" size={20} color={premiumColors.white} /></Pressable>
          <View style={styles.heroActions}>
            <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(detail.id)} style={styles.heroButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={23} color={liked ? '#F29B78' : premiumColors.white} /></Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 공유" onPress={() => void shareStore()} style={styles.heroButton}><MaterialCommunityIcons name="share-variant-outline" size={22} color={premiumColors.white} /></Pressable>
          </View>
        </SafeAreaView>
      </View>
      <View style={styles.sheet}>
        <OfflineBanner onRetry={state.reload} />
        {shareFeedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.shareFeedback}>{shareFeedback}</Text> : null}
        <View style={styles.titleRow}><View style={styles.titleCopy}><Text style={styles.category}>{detail.category.name}</Text><Text style={styles.title}>{detail.name}</Text></View><View style={[styles.statusBadge, detail.isOpen !== true && styles.statusBadgeClosed]}><Text style={[styles.statusText, detail.isOpen !== true && styles.statusTextClosed]}>{publicOpenStatus(detail.isOpen)}</Text></View></View>
        <Text style={styles.description}>{detail.description ?? '등록된 매장 소개가 없습니다.'}</Text>
        {location || distance ? <View style={styles.quickFacts}>
          {distance ? <View style={styles.fact}><MaterialCommunityIcons name="map-marker-outline" size={18} color={premiumColors.ink} /><Text style={styles.factText}>{distance}</Text></View> : null}
          {location ? <View style={styles.fact}><MaterialCommunityIcons name="map-outline" size={18} color={premiumColors.ink} /><Text numberOfLines={1} style={styles.factText}>{location}</Text></View> : null}
        </View> : null}
        <View style={styles.tabs}><Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'menu' }} onPress={() => setTab('menu')} style={[styles.tab, tab === 'menu' && styles.tabActive]}><Text style={[styles.tabText, tab === 'menu' && styles.tabTextActive]}>메뉴</Text></Pressable><Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'info' }} onPress={() => setTab('info')} style={[styles.tab, tab === 'info' && styles.tabActive]}><Text style={[styles.tabText, tab === 'info' && styles.tabTextActive]}>매장 정보</Text></Pressable></View>
        {tab === 'menu' ? <View style={styles.menuList}>
          <View style={styles.menuHeading}><Text style={styles.menuHeadingTitle}>공개 메뉴</Text><Text style={styles.menuHeadingCount}>{state.menus.length}개</Text></View>
          {state.menuError ? <PublicReadStatus error={state.menuError} onRetry={state.reload} /> : null}
          {!state.menuError && state.menus.length === 0 ? <Text style={styles.infoValue}>공개된 메뉴가 없습니다.</Text> : null}
          {state.menus.map((menu) => <View key={menu.id} style={styles.menuRow}><View style={styles.menuCopy}><Text style={styles.menuName}>{menu.name}</Text>{menu.isSoldOut ? <Text style={styles.soldOut}>품절</Text> : null}</View><Text style={styles.menuPrice}>{publicPrice(menu.price)}</Text></View>)}
          {state.nextMenuCursor ? <Pressable accessibilityRole="button" disabled={state.loadingMore} onPress={state.loadMoreMenus} style={styles.menuMore}><Text style={styles.menuMoreText}>{state.loadingMore ? '불러오는 중…' : '메뉴 더 보기'}</Text></Pressable> : null}
        </View> : <View style={styles.infoPanel}>
          <Text style={styles.menuHeadingTitle}>영업 안내</Text>
          {detail.currentSession ? <Text style={styles.infoValue}>현재 · {publicSessionTime(detail.currentSession.startAt)} – {publicSessionTime(detail.currentSession.endAt)}</Text> : null}
          {detail.nextSession ? <Text style={styles.infoValue}>다음 · {publicSessionTime(detail.nextSession.startAt)} – {publicSessionTime(detail.nextSession.endAt)}</Text> : null}
          {!detail.currentSession && !detail.nextSession ? <Text style={styles.infoValue}>전달된 영업 회차 정보가 없습니다.</Text> : null}
        </View>}
        <View style={styles.actions}>
          <Pressable accessibilityRole="button" disabled={!hasCoordinates} onPress={() => void openDirections()} style={[styles.secondaryButton, !hasCoordinates && styles.disabledButton]}><MaterialCommunityIcons name="navigation-variant-outline" size={18} color={premiumColors.ink} /><Text style={styles.secondaryButtonText}>길찾기</Text></Pressable>
          <Pressable accessibilityRole="button" onPress={() => toggleFavorite(detail.id)} style={styles.primaryButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={18} color={premiumColors.white} /><Text style={styles.primaryButtonText}>{liked ? '찜 해제' : '찜하기'}</Text></Pressable>
        </View>
      </View>
    </ScrollView>
  </SafeAreaView>
}

export function TruckDetailScreen({ navigation, route }: Props) {
  const focused = useIsFocused()
  const backendMode = isOfficialPublicReadBackendEnabled()
  const premiumPhotography = useMockPhotography()
  const truck = foodTrucks.find((item) => item.id === route.params.truckId)
  const { favoriteIds, toggleFavorite, recordViewedTruck } = useAppState()
  const [shareFeedback, setShareFeedback] = useState('')
  useEffect(() => { if (!backendMode && truck?.id) recordViewedTruck(truck.id) }, [backendMode, truck?.id])
  const [tab, setTab] = useState<DetailTab>('menu')

  if (backendMode) return <BackendTruckDetail navigation={navigation} storeId={route.params.truckId} />

  if (!truck) {
    return <AppScreen title="푸드트럭 상세"><StatusView tone="error" title="푸드트럭을 찾을 수 없어요" description="잘못된 링크이거나 삭제된 푸드트럭입니다. 다른 푸드트럭으로 대신 표시하지 않습니다." actionLabel="목록으로" onAction={() => navigation.replace('CustomerSearch')} /></AppScreen>
  }

  const liked = favoriteIds.has(truck.id)
  const openDirections = async () => {
    const url = kakaoSearchUrl(truck.area)
    if (!url) return
    try { await Linking.openURL(url) } catch { setShareFeedback('카카오맵을 열 수 없습니다. 잠시 후 다시 시도해 주세요.'); if (Platform.OS !== 'web') Alert.alert('카카오맵을 열 수 없어요', '잠시 후 다시 시도해 주세요.') }
  }
  const shareMockStore = async () => {
    const message = `${truck.name}\nquokkafoodtruck://trucks/${truck.id}`
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(message)
        setShareFeedback('매장 공유 링크를 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message })
    } catch { setShareFeedback('공유를 완료하지 못했습니다.') }
  }

  return (
    <SafeAreaView style={styles.screen} edges={['bottom', 'left', 'right']}>
      {focused ? <StatusBar style="light" /> : null}
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
        <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={styles.hero} imageStyle={styles.heroPhoto}>
          <View style={styles.heroShade} />
          <SafeAreaView edges={['top']} style={styles.heroHeader}>
            <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.heroButton}><MaterialCommunityIcons name="chevron-left" size={20} color={premiumColors.white} /></Pressable>
            <View style={styles.heroActions}>
              <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(truck.id)} style={styles.heroButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={23} color={liked ? '#F29B78' : premiumColors.white} /></Pressable>
              <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 공유" onPress={() => void shareMockStore()} style={styles.heroButton}><MaterialCommunityIcons name="share-variant-outline" size={22} color={premiumColors.white} /></Pressable>
            </View>
          </SafeAreaView>
          <View style={styles.photoMeta}><View><Text style={styles.heroLabel}>TRUCKSEKWON · FOOD STORY</Text></View><Text style={styles.photoCount}>1 / 1</Text></View>
        </ImageBackground>

        <View style={styles.sheet}>
          <OfflineBanner />
          {shareFeedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.shareFeedback}>{shareFeedback}</Text> : null}
          <View style={styles.titleRow}>
            <View style={styles.titleCopy}>
              <Text style={styles.category}>{truck.category} · 푸드트럭</Text>
              <Text style={styles.title}>{truck.name}</Text>
              <View style={styles.ratingRow}><Text style={styles.rating}>★ {truck.rating}</Text><Text style={styles.review}>({truck.reviewCount})</Text></View>
            </View>
            <View style={[styles.statusBadge, !truck.open && styles.statusBadgeClosed]}><Text style={[styles.statusText, !truck.open && styles.statusTextClosed]}>{truck.open ? '영업 중' : '영업 종료'}</Text></View>
          </View>
          <Text style={styles.description}>{truck.description}</Text><View style={styles.divider} />
          <View style={styles.quickFacts}>
            <View style={styles.fact}><MaterialCommunityIcons name="map-marker-outline" size={18} color={premiumColors.ink} /><Text style={styles.factText}>{truck.distance}</Text></View>
            <View style={styles.fact}><MaterialCommunityIcons name="map-outline" size={18} color={premiumColors.ink} /><Text numberOfLines={1} style={styles.factText}>{truck.area}</Text></View>
          </View>

          <View style={styles.tabs}>
            <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'menu' }} onPress={() => setTab('menu')} style={[styles.tab, tab === 'menu' && styles.tabActive]}><Text style={[styles.tabText, tab === 'menu' && styles.tabTextActive]}>메뉴</Text></Pressable>
            <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'info' }} onPress={() => setTab('info')} style={[styles.tab, tab === 'info' && styles.tabActive]}><Text style={[styles.tabText, tab === 'info' && styles.tabTextActive]}>매장 정보</Text></Pressable>
          </View>

          {tab === 'menu' ? (
            <View style={styles.menuList}><View style={styles.menuHeading}><View style={styles.menuHeadingTitleWithTruku}><TrukuIllustration mood="delicious" christmasPose="cooking" size={47} /><ChristmasTrim /><Text style={styles.menuHeadingTitle}>오늘의 메뉴</Text></View><Text style={styles.menuHeadingCount}>{truck.menus.length}개</Text></View>
              {truck.menus.map((menu) => (
                <View key={menu.id} style={styles.menuRow}>
                  <Image source={premiumPhotography.menu(menu.id)} resizeMode="cover" style={styles.menuImage} />
                  <View style={styles.menuCopy}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.menuCaption}>예시 사진</Text></View>
                  <Text style={styles.menuPrice}>{menu.price.toLocaleString()}원</Text>
                </View>
              ))}
            </View>
          ) : (
            <View style={styles.infoPanel}><Text style={styles.menuHeadingTitle}>매장 안내</Text>
              <View style={styles.infoRow}><MaterialCommunityIcons name="map-marker-outline" size={20} color={premiumColors.accent} /><View style={styles.infoCopy}><Text style={styles.infoLabel}>위치</Text><Text style={styles.infoValue}>{truck.area}</Text></View></View>
              <View style={styles.infoRow}><MaterialCommunityIcons name="clock-outline" size={20} color={premiumColors.accent} /><View style={styles.infoCopy}><Text style={styles.infoLabel}>영업 일정</Text><Text style={styles.infoValue}>Backend 연동 후 실제 일정이 표시됩니다.</Text></View></View>
            </View>
          )}

          <View style={styles.actions}>
            <Pressable accessibilityRole="button" onPress={() => void openDirections()} style={styles.secondaryButton}><MaterialCommunityIcons name="navigation-variant-outline" size={18} color={premiumColors.ink} /><Text style={styles.secondaryButtonText}>카카오맵에서 위치 검색</Text></Pressable>
            <Pressable accessibilityRole="button" onPress={() => toggleFavorite(truck.id)} style={styles.primaryButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={18} color={premiumColors.white} /><Text style={styles.primaryButtonText}>{liked ? '찜 해제' : '찜하기'}</Text></Pressable>
          </View>
          <Pressable accessibilityRole="button" onPress={() => navigation.navigate('PublicLanding', { truckId: truck.id })} style={styles.textButton}><Text style={styles.textButtonText}>매장 공유 화면 보기</Text><MaterialCommunityIcons name="arrow-right" size={17} color={premiumColors.inkMuted} /></Pressable>
          <Text style={styles.mockNotice}>매장·메뉴·위치·사진은 예시입니다.</Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  heroLabel: { color: '#FFFFFF',fontSize:10,fontWeight:'900',letterSpacing:1.4,marginBottom:6 },
  divider: { height:1,backgroundColor:'#F0DFD0',marginTop:22,marginBottom:3 },
  menuHeading: {flexDirection:'row',alignItems:'center',justifyContent:'space-between',paddingVertical:14},
  menuHeadingTitle: {color:'#342219',fontSize:19,fontWeight:'900',letterSpacing:-0.6},
  menuHeadingTitleWithTruku: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  menuHeadingCount: {color:'#8D6F5A',fontSize:10,fontWeight:'800'},
  screen: { flex: 1, backgroundColor: premiumColors.canvas },
  scrollContent: { width: '100%', maxWidth: 720, alignSelf: 'center', paddingBottom: premiumSpacing.xxl },
  shareFeedback: { color: premiumColors.sage, marginBottom: 10, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  hero: { height: 398, justifyContent: 'space-between', backgroundColor: '#42291B' },
  heroPhoto: { width: '100%', height: '100%' },
  backendHeroImage: { position:'absolute',top:0,right:0,bottom:0,left:0,width:'100%',height:'100%',backgroundColor:'#FFF0DF' },
  heroShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(12,11,10,0.14)' },
  heroHeader: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', paddingHorizontal: premiumSpacing.lg },
  heroActions: { flexDirection: 'row', gap: premiumSpacing.sm },
  heroButton: { width: 45, height: 45, alignItems: 'center', justifyContent: 'center', borderRadius: 23, backgroundColor: 'rgba(19,13,10,0.40)', borderWidth: 1,borderColor:'rgba(255,255,255,0.35)' },
  photoMeta: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', paddingHorizontal: 21,paddingBottom: 48 },
  mockPhoto: { color: '#FFECD8', fontSize: 10, fontWeight: '800', letterSpacing: 0.3 },
  photoCount: { color: premiumColors.white, paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(15,14,13,0.58)', fontSize: 10, fontWeight: '800' },
  sheet: { marginTop: -31, paddingHorizontal: 20, paddingTop: 27, paddingBottom: premiumSpacing.xxl, borderTopLeftRadius: 31, borderTopRightRadius: 31, backgroundColor: '#FFFCF8' },
  titleRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: premiumSpacing.md },
  titleCopy: { flex: 1 },
  category: { color: '#F06B0B',fontSize:11,fontWeight:'900',letterSpacing:0.3 },
  title: { color: '#342219', marginTop: 8, fontSize: 28, lineHeight: 35, fontWeight: '900', letterSpacing: -1.1 },
  ratingRow: { flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: premiumSpacing.xs },
  rating: { color: premiumColors.accent, fontSize: 13, fontWeight: '900' },
  review: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '600' },
  statusBadge: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.sageSoft },
  statusBadgeClosed: { backgroundColor: premiumColors.borderSoft },
  statusText: { color: premiumColors.sage, fontSize: 11, fontWeight: '900' },
  statusTextClosed: { color: premiumColors.inkMuted },
  description: { color: '#755D4D', marginTop: 18, fontSize: 13, lineHeight: 21 },
  quickFacts: { flexDirection: 'row',flexWrap:'wrap',gap:12,marginTop:15,paddingVertical:14,paddingHorizontal:13,borderRadius:16,backgroundColor:'#FFF2E5' },
  fact: { minWidth: 70, flexDirection: 'row', alignItems: 'center', gap: 5 },
  factText: { flexShrink: 1, color: premiumColors.ink, fontSize: 11, fontWeight: '700' },
  tabs: { flexDirection: 'row',gap:6,marginTop:24,padding:5,borderRadius:16,backgroundColor:'#F6EBDD' },
  tab: { flex: 1,alignItems:'center',justifyContent:'center',minHeight:43,borderRadius:12 },
  tabActive: { backgroundColor:'#FF7300' },
  tabText: { color:'#705845',fontSize:13,fontWeight:'800' },
  tabTextActive: { color:'#FFFFFF',fontWeight:'900' },
  menuList: { marginTop: premiumSpacing.sm },
  menuRow: { minHeight:116,flexDirection:'row',alignItems:'center',gap:12,paddingVertical:13,borderBottomWidth:1,borderBottomColor:'#F2E5D9' },
  menuImage: { width:87,height:87,borderRadius:16,backgroundColor:'#F5E6D8' },
  menuCopy: { flex: 1, gap: 4 },
  menuName: { color:'#35241B',fontSize:14,fontWeight:'900' },
  menuCaption: { color: premiumColors.inkMuted, fontSize: 10, lineHeight: 15 },
  menuPrice: { color:'#E9620C',fontSize:14,fontWeight:'900' },
  soldOut: { color:'#A84A34',fontSize:10,fontWeight:'900',marginTop:4 },
  menuMore: { minHeight:48,alignItems:'center',justifyContent:'center',marginTop:14,borderWidth:1,borderColor:'#EFDCC9',borderRadius:16,backgroundColor:'#FFFFFF' },
  menuMoreText: { color:'#E9620C',fontSize:12,fontWeight:'900' },
  infoPanel: { gap: premiumSpacing.lg, paddingVertical: premiumSpacing.xl },
  infoRow: { flexDirection: 'row', alignItems: 'flex-start', gap: premiumSpacing.md },
  infoCopy: { flex: 1, gap: 4 },
  infoLabel: { color: premiumColors.ink, fontSize: 12, fontWeight: '900' },
  infoValue: { color: premiumColors.inkMuted, fontSize: 12, lineHeight: 18 },
  actions: { flexDirection: 'row', gap: premiumSpacing.sm, marginTop: premiumSpacing.xl },
  primaryButton: { flex:1,minHeight:55,flexDirection:'row',alignItems:'center',justifyContent:'center',gap:6,borderRadius:16,backgroundColor:'#FF7300' },
  primaryButtonText: { color: premiumColors.white, fontSize: 13, fontWeight: '900' },
  secondaryButton: {flex:1,minHeight:55,flexDirection:'row',alignItems:'center',justifyContent:'center',gap:6,borderWidth:1,borderColor:'#EFDCC9',borderRadius:16,backgroundColor:'#FFFFFF' },
  secondaryButtonText: { color: premiumColors.ink, fontSize: 13, fontWeight: '900' },
  disabledButton: { opacity: 0.45 },
  textButton: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 5, marginTop: premiumSpacing.sm },
  textButtonText: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '800' },
  mockNotice: { color: premiumColors.inkMuted, marginTop: premiumSpacing.sm, fontSize: 10, lineHeight: 15, textAlign: 'center' },
  loadingText: { color: premiumColors.inkMuted, paddingVertical: 30, fontSize: 13, lineHeight: 20, textAlign: 'center' },
})
