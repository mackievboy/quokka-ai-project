import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation, useRoute } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import * as Location from 'expo-location'
import { useEffect, useMemo, useRef, useState } from 'react'
import { normalizeCustomerSearch } from '../../features/seasonal/customerSearchText'
import { Image, ImageBackground, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { categories, foodTrucks } from '../../api/mockData'
import type { FoodTruck } from '../../api/models'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { getChristmasPose, trukuAssets } from '../../assets/truku'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { StatusView } from '../../components/StatusView'
import { OfflineBanner } from '../../components/OfflineBanner'
import { SkeletonCard } from '../../components/SkeletonCard'
import { useAppState } from '../../hooks/useAppState'
import { PremiumPublicTruckCard } from '../../components/customer/PremiumPublicTruckCard'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicFavoriteStores, usePublicStoreList } from '../../features/publicRead/usePublicRead'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumShadow } from '../../styles/theme'

const P = {
  ivory: '#FFF8F1',
  orange: premiumColors.accent,
  ink: '#352419',
  secondary: '#765B48',
  border: '#F1E1D3',
  pale: '#FFE8CF',
  paper: '#FFFFFF',
  green: premiumColors.sage,
} as const

function mockDistanceMetres(distance: string) {
  const value = Number.parseFloat(distance)
  return distance.endsWith('km') ? value * 1000 : value
}

function ResultCard({ truck, onOpen }: { truck: FoodTruck; onOpen: () => void }) {
  const premiumPhotography = useMockPhotography()
  const { favoriteIds, toggleFavorite } = useAppState()
  const saved = favoriteIds.has(truck.id)
  const { width: viewportWidth } = useWindowDimensions()
  const compact = viewportWidth < 360
  return <View style={styles.resultCard}>
    <Pressable style={styles.resultMain} accessibilityRole="button" accessibilityLabel={truck.name + ' 상세 보기'} onPress={onOpen}>
      <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={[styles.photo,compact && styles.photoCompact]} imageStyle={styles.photoImage}>

      </ImageBackground>
      <View style={styles.cardCopy}>
        <Text numberOfLines={2} style={styles.truckName}>{truck.name}</Text>
        <Text numberOfLines={1} style={styles.truckArea}><MaterialCommunityIcons name="map-marker-outline" size={12} color={P.secondary} /> {truck.area}</Text>
        <View style={styles.metaRow}>
          <Text style={styles.rating}>★ {truck.rating.toFixed(1)} <Text style={styles.review}>({truck.reviewCount})</Text></Text>
          <Text style={[styles.open, !truck.open && styles.closed]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
        </View>
        <View style={styles.distanceChip}><MaterialCommunityIcons name="map-marker" size={12} color={P.orange} /><Text style={styles.distanceText}>{truck.distance}</Text></View>
      </View>
    </Pressable>
    <Pressable accessibilityRole="button" accessibilityLabel={truck.name + (saved ? ' 찜 해제' : ' 찜하기')} accessibilityState={{ selected: saved }}
      onPress={() => toggleFavorite(truck.id)} style={styles.favorite}>
      <MaterialCommunityIcons name={saved ? 'heart' : 'heart-outline'} size={21} color={saved ? P.orange : P.ink} />
    </Pressable>
  </View>
}

export function CustomerSearchScreen() {
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { season } = useSeasonalTheme()
  const winter = season === 'christmas'
  const route = useRoute()
  const { width } = useWindowDimensions()
  const compact = width < 360
  const params = route.params as RootStackParamList['CustomerSearch']
  const backendMode = isOfficialPublicReadBackendEnabled()
  const initial = backendMode ? '전체' : categories.find((item) => item === params?.initialCategory) ?? '전체'
  const [query, setQuery] = useState(params?.initialQuery ?? '')
  const [appliedQuery, setAppliedQuery] = useState(params?.initialQuery ?? '')
  const [category, setCategory] = useState<(typeof categories)[number]>(initial)
  const [openOnly, setOpenOnly] = useState(false)
  const [distanceSort, setDistanceSort] = useState(false)
  const [distanceOrigin, setDistanceOrigin] = useState<{ latitude: number; longitude: number } | null>(null)
  const [locationChecking, setLocationChecking] = useState(false)
  const [distanceMessage, setDistanceMessage] = useState<string | null>(null)
  const distanceRun = useRef(0)
  useEffect(() => () => { distanceRun.current += 1 }, [])
  const { recentSearches, addRecentSearch, removeRecentSearch, clearRecentSearches, recentViewedTruckIds } = useAppState()
  const publicRecentViewed = usePublicFavoriteStores(backendMode, recentViewedTruckIds)
  const publicStores = usePublicStoreList(backendMode, {
    q: appliedQuery.trim() || undefined,
    openNow: openOnly ? true : undefined,
    sort: distanceSort && distanceOrigin ? 'distance' : undefined,
    latitude: distanceSort ? distanceOrigin?.latitude : undefined,
    longitude: distanceSort ? distanceOrigin?.longitude : undefined,
    limit: 20,
  })
  const wasFocusedRef = useRef(focused)
  useEffect(() => {
    if (focused && !wasFocusedRef.current && backendMode) {
      publicStores.reload()
    }
    wasFocusedRef.current = focused
  }, [backendMode, focused])
  useEffect(() => {
    setQuery(params?.initialQuery ?? '')
    setAppliedQuery(params?.initialQuery ?? '')
    setCategory(initial)
  }, [route.key, params?.initialQuery, initial])
  const filtered = useMemo(
    () => foodTrucks.filter((truck) => (category === '전체' || truck.category === category) && (!openOnly || truck.open) && normalizeCustomerSearch(`${truck.name} ${truck.menus.map((menu) => menu.name).join(' ')}`).includes(normalizeCustomerSearch(query))).sort((a, b) => distanceSort ? mockDistanceMetres(a.distance) - mockDistanceMetres(b.distance) : 0),
    [category, query, openOnly, distanceSort],
  )

  const submitSearch = () => { setAppliedQuery(query); addRecentSearch(query) }
  const enableDistanceSort = async () => {
    if (!backendMode) { setDistanceSort(true); return }
    if (locationChecking) return
    const run = ++distanceRun.current
    setLocationChecking(true)
    setDistanceMessage(null)
    try {
      const permission = await Location.requestForegroundPermissionsAsync()
      if (!permission.granted) throw new Error('permission')
      const position = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced })
      if (run !== distanceRun.current) return
      const { latitude, longitude } = position.coords
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) throw new Error('coordinate')
      setDistanceOrigin({ latitude, longitude })
      setDistanceSort(true)
    } catch { if (run === distanceRun.current) setDistanceMessage('위치를 확인하지 못해 거리순으로 정렬할 수 없습니다. 권한과 GPS를 확인해 주세요.') }
    finally { if (run === distanceRun.current) setLocationChecking(false) }
  }

  return <SafeAreaView style={styles.safe} edges={route.name === 'CustomerSearchTab' ? ['top', 'left', 'right'] : ['top', 'left', 'right', 'bottom']}>
    {focused ? <StatusBar style="dark" /> : null}
    <ScrollView keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false} contentContainerStyle={styles.content} refreshControl={backendMode ? <RefreshControl refreshing={publicStores.loading} onRefresh={publicStores.reload} /> : undefined}>
      <View style={styles.top}>
        {route.name === 'CustomerSearch' && navigation.canGoBack() ? <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.back}><MaterialCommunityIcons name="arrow-left" size={20} color={P.ink} /></Pressable> : null}
        <Text style={styles.topTitle}>푸드트럭 찾기</Text>
        <Pressable accessibilityRole="button" accessibilityLabel="지도에서 푸드트럭 찾기" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })} style={styles.mapIcon}><MaterialCommunityIcons name="map-outline" size={24} color={P.ink} /></Pressable>
      </View>

      {!params?.initialQuery?.trim() ? <View style={[styles.hero, compact && styles.heroCompact, winter && styles.heroWinter]}><ChristmasBackdrop scene="search" shade={0} /><ChristmasHeroTrim />
        <View style={styles.heroCopy}><ChristmasTrim />
          <Text style={[styles.eyebrow, winter && styles.eyebrowWinter]}>{winter ? "❄ WARM WINTER FOOD TOUR" : "FIND YOUR LITTLE JOY"}</Text>
          <Text style={[styles.heroTitle, compact && styles.heroTitleCompact, winter && styles.whiteWinter]}>{winter ? <>오늘은 어디서{'\n'}겨울 간식 먹을까?</> : <>오늘은 어디서{'\n'}뭐 먹을까?</>}</Text>
          <Text style={[styles.heroDescription, winter && styles.descWinter]}>{winter ? <>눈 내리는 골목,{'\n'}산타 트쿠와 찾아봐!</> : <>골목의 맛있는 발견,{'\n'}트쿠와 함께 찾아봐!</>}</Text>
        </View>
        <Image accessibilityLabel="트럭세권 공식 트쿠" source={winter ? getChristmasPose('search') : trukuAssets.standard.fullbody} resizeMode="contain" style={[styles.mascot, compact && styles.mascotCompact]} />
      </View> : null}

      <OfflineBanner onRetry={backendMode ? publicStores.reload : undefined} />
      <View style={styles.searchBox}>
        <MaterialCommunityIcons name="magnify" size={23} color={P.orange} />
        <TextInput accessibilityLabel="푸드트럭과 메뉴 검색어" value={query} onChangeText={setQuery} onSubmitEditing={submitSearch} placeholder="메뉴, 푸드트럭을 검색해 봐" placeholderTextColor={P.secondary} returnKeyType="search" style={styles.input} />
        {query ? <Pressable accessibilityRole="button" accessibilityLabel="검색어 지우기" onPress={() => { setQuery(''); setAppliedQuery('') }}><MaterialCommunityIcons name="close-circle" size={19} color={P.secondary} /></Pressable> : null}
      </View>
      <Pressable accessibilityRole="button" onPress={submitSearch} style={styles.searchSubmit}><Text style={styles.searchSubmitText}>검색</Text></Pressable>
      {!query && recentSearches.length ? <View><View style={styles.recentHeader}><Text style={styles.recentTitle}>최근 검색어 · 이 기기</Text><Pressable accessibilityRole="button" onPress={clearRecentSearches}><Text style={styles.recentClear}>전체 삭제</Text></Pressable></View><View style={styles.recentItems}>{recentSearches.map((item) => <View key={item} style={styles.recentChip}><Pressable accessibilityRole="button" accessibilityLabel={`${item} 다시 검색`} onPress={() => { setQuery(item); setAppliedQuery(item); addRecentSearch(item) }}><Text style={styles.recentChipText}>{item}</Text></Pressable><Pressable accessibilityRole="button" accessibilityLabel={`${item} 검색어 삭제`} hitSlop={6} onPress={() => removeRecentSearch(item)}><MaterialCommunityIcons name="close" size={14} color={P.secondary} /></Pressable></View>)}</View></View> : null}
      {!query && (backendMode ? publicRecentViewed.items.length > 0 : recentViewedTruckIds.length > 0) ? <View><Text style={styles.recentTitle}>최근 본 매장 · 이 기기</Text><View style={styles.recentItems}>{backendMode ? publicRecentViewed.items.map((store) => <Pressable key={store.id} accessibilityRole="button" onPress={() => navigation.navigate('TruckDetail', { truckId: store.id })} style={styles.recentChip}><Text style={styles.recentChipText}>{store.name}</Text></Pressable>) : recentViewedTruckIds.map((id) => foodTrucks.find((truck) => truck.id === id)).filter((truck): truck is FoodTruck => Boolean(truck)).map((truck) => <Pressable key={truck.id} accessibilityRole="button" onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} style={styles.recentChip}><Text style={styles.recentChipText}>{truck.name}</Text></Pressable>)}</View></View> : null}

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filters}>
        {categories.map((item) => <Pressable accessibilityRole="button" key={item} disabled={backendMode && item !== '전체'} accessibilityState={{ selected: category === item, disabled: backendMode && item !== '전체' }} onPress={() => setCategory(item)} style={[styles.filter, category === item && styles.filterSelected, backendMode && item !== '전체' && styles.filterDisabled]}>
          <Text style={[styles.filterText, category === item && styles.filterTextSelected]}>{item}</Text>
        </Pressable>)}
      </ScrollView>
      {backendMode ? <Text style={styles.catalogNotice}>카테고리별 세부 필터는 공개 카테고리 목록 API 연동 후 활성화됩니다.</Text> : null}
      <View style={styles.quickFilters}>
        <Pressable accessibilityRole="button" accessibilityState={{ selected: openOnly }} onPress={() => setOpenOnly((value) => !value)} style={[styles.quickFilter, openOnly && styles.quickFilterActive]}><Text style={styles.quickFilterText}>영업 중만</Text></Pressable>
        <Pressable accessibilityRole="button" accessibilityState={{ selected: distanceSort, disabled: locationChecking }} disabled={locationChecking} onPress={() => distanceSort ? (distanceRun.current += 1, setDistanceSort(false)) : void enableDistanceSort()} style={[styles.quickFilter, distanceSort && styles.quickFilterActive]}><Text style={styles.quickFilterText}>{locationChecking ? '위치 확인 중…' : '거리순'}</Text></Pressable>
      </View>
      {distanceSort ? <Text accessibilityLiveRegion="polite" style={styles.catalogNotice}>{backendMode ? '확인된 현재 위치 기준으로 가까운 푸드트럭부터 정렬했습니다.' : '예시 거리 정보 기준으로 가까운 순 정렬을 적용했습니다.'}</Text> : null}
      {distanceMessage ? <Text accessibilityLiveRegion="polite" style={styles.catalogNotice}>{distanceMessage}</Text> : null}

      <View style={styles.resultHeading}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={styles.resultEyebrow}>NEARBY FOOD TRUCKS</Text>
          <Text style={styles.resultsTitle}>{(backendMode ? appliedQuery : query).trim() ? `'${(backendMode ? appliedQuery : query).trim()}' 검색 결과` : '지금 발견할 푸드트럭'}</Text>
          <Text style={styles.resultSub}>오늘의 맛을 골라봐</Text>
        </View>
        <Text style={styles.count}>{backendMode ? publicStores.items.length : filtered.length}곳</Text>
      </View>

      <View style={styles.list}>
        {backendMode ? <>
          {publicStores.loading ? <View style={styles.list}><Text style={styles.backendNotice}>공개 푸드트럭을 불러오는 중이에요.</Text><SkeletonCard /><SkeletonCard /></View> : null}
          {publicStores.error ? <PublicReadStatus error={publicStores.error} onRetry={publicStores.reload} /> : null}
          {!publicStores.loading && !publicStores.error && publicStores.items.length === 0 ? <StatusView tone="empty" title="검색 결과가 없어요" description="다른 검색어를 입력하거나 영업 중 필터를 해제해 보세요." actionLabel="검색 초기화" onAction={() => { setQuery(''); setAppliedQuery(''); setOpenOnly(false); setDistanceSort(false) }} /> : null}
          {publicStores.items.map((store) => <PremiumPublicTruckCard key={store.id} store={store} onPress={() => navigation.navigate('TruckDetail', { truckId: store.id })} />)}
          {publicStores.nextCursor ? <Pressable accessibilityRole="button" disabled={publicStores.loadingMore} onPress={publicStores.loadMore} style={styles.loadMore}><Text style={styles.loadMoreText}>{publicStores.loadingMore ? '불러오는 중…' : '푸드트럭 더 보기'}</Text></Pressable> : null}
        </> : filtered.length ? filtered.map((truck) => <ResultCard key={truck.id} truck={truck} onOpen={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />) :
          <StatusView tone="empty" title="검색 결과가 없어요" description="다른 메뉴나 푸드트럭 이름을 입력하거나 필터를 바꿔 보세요." actionLabel="검색 초기화" onAction={() => { setQuery(''); setAppliedQuery(''); setCategory('전체'); setOpenOnly(false); setDistanceSort(false) }} />}
      </View>
      {!backendMode ? <Text style={styles.notice}>매장·영업 정보는 예시입니다.</Text> : null}
    </ScrollView>
  </SafeAreaView>
}

const styles = StyleSheet.create({
  safe: { flex:1, backgroundColor:P.ivory },
  content: { width: '100%', maxWidth: 720, alignSelf: 'center', gap:17, paddingHorizontal:18, paddingBottom:24 },
  top: { minHeight:55, flexDirection:'row', alignItems:'center', justifyContent:'space-between', gap:8 },
  back: { width:44,height:44,alignItems:'center',justifyContent:'center',borderRadius:20,backgroundColor:P.paper },
  topTitle: { flex:1,color:P.ink,fontSize:18,fontWeight:'900',letterSpacing:-0.7 },
  mapIcon: { width:44,height:44,alignItems:'center',justifyContent:'center',borderRadius:22,backgroundColor:P.paper },
  hero: { height:184,borderRadius:24,backgroundColor:'#FFDFB8',overflow:'hidden',flexDirection:'row',position:'relative' },
  heroCompact: { height:170 },
  heroWinter: { backgroundColor: '#FFE0BD', borderWidth: 1, borderColor: '#EBC9A4' },
  eyebrowWinter: { color: '#AB5136' },
  whiteWinter: { color: P.ink },
  descWinter: { color: P.secondary },
  // Intentionally no large decorative hero circle: food and Truku are the focal points.
  heroCopy: { minWidth: 0, width:'67%',zIndex:2,paddingTop:23,paddingLeft:19 },
  eyebrow: { color:'#B85B21',fontSize:8,letterSpacing:1.1,fontWeight:'900' },
  heroTitle: { color:P.ink,fontSize:25,lineHeight:31,letterSpacing:-1.1,marginTop:8,fontWeight:'900' },
  heroTitleCompact: { fontSize:21,lineHeight:27 },
  heroDescription: { color:'#75523B',fontSize:11,lineHeight:16,fontWeight:'700',marginTop:10 },
  mascot: { position:'absolute',right:-6,bottom:-11,width:155,height:175,zIndex:1 },
  mascotCompact: { width:138,height:158 },
  searchBox: { height:58,flexDirection:'row',alignItems:'center',gap:12,paddingHorizontal:17,borderRadius:18,backgroundColor:P.paper,borderWidth:1,borderColor:P.border,...premiumShadow },
  input: { flex:1,minWidth:0,color:P.ink,fontSize:14,fontWeight:'700' },
  filters: { gap:8,paddingVertical:2 },
  searchSubmit: { alignSelf: 'flex-end', minHeight: 40, justifyContent: 'center', paddingHorizontal: 18, borderRadius: 14, backgroundColor: P.orange },
  searchSubmitText: { color: P.paper, fontSize: 12, fontWeight: '900' },
  recentHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  recentTitle: { color: P.ink, fontSize: 12, fontWeight: '900' },
  recentClear: { color: P.secondary, fontSize: 11 },
  recentItems: { flexDirection: 'row', flexWrap: 'wrap', gap: 7, marginTop: 8 },
  recentChip: { flexDirection: 'row', alignItems: 'center', gap: 6, borderRadius: 16, borderWidth: 1, borderColor: P.border, backgroundColor: P.paper, paddingHorizontal: 12, paddingVertical: 8 },
  recentChipText: { color: P.ink, fontSize: 11 },
  quickFilters: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  quickFilter: { minHeight: 40, justifyContent: 'center', paddingHorizontal: 13, borderRadius: 14, borderWidth: 1, borderColor: P.border, backgroundColor: P.paper },
  quickFilterActive: { backgroundColor: P.pale, borderColor: P.orange },
  quickFilterText: { color: P.ink, fontSize: 11, fontWeight: '800' },
  filter: { minHeight:41,justifyContent:'center',paddingHorizontal:18,borderRadius:24,backgroundColor:P.paper,borderWidth:1,borderColor:P.border },
  filterSelected: { backgroundColor:P.orange,borderColor:P.orange },
  filterText: { color:P.secondary,fontSize:12,fontWeight:'800' },
  filterTextSelected: { color:P.paper },
  filterDisabled: { opacity: 0.42 },
  resultHeading: { flexDirection:'row',alignItems:'flex-end',justifyContent:'space-between',gap:10,paddingTop:5 },
  resultEyebrow: { color:P.orange,fontSize:8,letterSpacing:1.3,fontWeight:'900' },
  resultsTitle: { color:P.ink,fontSize:20,fontWeight:'900',letterSpacing:-0.8,marginTop:5 },
  resultSub: { color:P.secondary,fontSize:11,marginTop:3 },
  count: { color:P.secondary,fontSize:10,fontWeight:'800',paddingBottom:5 },
  list: { gap:12 },
  catalogNotice: { color:P.secondary,fontSize:10,lineHeight:15,paddingHorizontal:3 },
  backendNotice: { color:P.secondary,fontSize:12,lineHeight:18,textAlign:'center',paddingVertical:20 },
  loadMore: { minHeight:48,alignItems:'center',justifyContent:'center',borderRadius:16,borderWidth:1,borderColor:P.border,backgroundColor:P.paper },
  loadMoreText: { color:P.orange,fontSize:12,fontWeight:'900' },
  resultCard: { borderRadius:20,backgroundColor:P.paper,borderWidth:1,borderColor:P.border,overflow:'hidden',...premiumShadow },
  resultMain: { minHeight:136,flexDirection:'row' },
  photo: { width:132,minHeight:136,justifyContent:'flex-start',alignItems:'flex-start',padding:9,backgroundColor:P.pale },
  photoCompact: { width:112 },
  photoImage: { borderTopLeftRadius:20,borderBottomLeftRadius:20 },
  photoMock: { overflow:'hidden',color:P.paper,fontSize:8,fontWeight:'900',paddingHorizontal:7,paddingVertical:4,borderRadius:7,backgroundColor:'rgba(46,30,18,0.73)' },
  cardCopy: { flex:1,justifyContent:'center',gap:6,paddingLeft:13,paddingRight:12,paddingVertical:12 },
  truckName: { color:P.ink,fontSize:14,fontWeight:'900',letterSpacing:-0.5,lineHeight:18 },
  truckArea: { color:P.secondary,fontSize:10,fontWeight:'700' },
  metaRow: { flexDirection:'row',flexWrap:'wrap',alignItems:'center',gap:8 },
  rating: { color:P.orange,fontSize:11,fontWeight:'900' },
  review: { color:P.secondary,fontSize:10,fontWeight:'600' },
  open: { color:P.green,fontSize:10,fontWeight:'800' },
  closed: { color:P.secondary },
  distanceChip: { alignSelf:'flex-start',flexDirection:'row',alignItems:'center',gap:2,paddingHorizontal:8,paddingVertical:4,borderRadius:10,backgroundColor:'#FFF0E3' },
  distanceText: { color:P.ink,fontSize:10,fontWeight:'900' },
  favorite: { position:'absolute',bottom:10,right:9,width:38,height:38,alignItems:'center',justifyContent:'center',borderRadius:19,backgroundColor:'#FFF4E9' },
  notice: { color:P.secondary,fontSize:10,textAlign:'center',lineHeight:15,marginTop:2 },
})
