import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { Image, ImageBackground, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import type { FoodTruck } from '../../api/models'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { trukuAssets } from '../../assets/truku'
import { useAppState } from '../../hooks/useAppState'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../../styles/theme'

// Customer home: deliberately bright editorial design; no changes to data providers,
// navigation contracts, owner/admin screens, or production/backend readiness.
const C = {
  canvas: '#FFF8F1',
  cream: '#FFEDDB',
  hero: '#FFDBAD',
  heroLight: '#FFF2DF',
  ink: '#322014',
  muted: '#7B6150',
  orange: premiumColors.accent,
  paper: premiumColors.paper,
  green: premiumColors.sage,
  line: '#F0DFD0',
} as const

const categories = [
  { title: '전체', icon: 'silverware-fork-knife' },
  { title: '한식', icon: 'food' },
  { title: '분식', icon: 'noodles' },
  { title: '디저트', icon: 'cupcake' },
  { title: '음료', icon: 'coffee-outline' },
] as const

type IconName = keyof typeof MaterialCommunityIcons.glyphMap

function CategoryRail({ onSelect, compact }: { onSelect: (category: string) => void; compact: boolean }) {
  return <View style={styles.categories}>
    {categories.map((category) => <Pressable
      accessibilityRole="button"
      accessibilityLabel={category.title + ' 카테고리 검색'}
      key={category.title}
      onPress={() => onSelect(category.title)}
      style={styles.category}
    >
      <View style={[styles.categoryIcon, compact && styles.categoryIconSmall]}>
        <MaterialCommunityIcons name={category.icon as IconName} size={compact ? 19 : 21} color={C.orange} />
      </View>
      <Text style={styles.categoryLabel}>{category.title}</Text>
    </Pressable>)}
  </View>
}

function NearbyCard({ truck, width, onOpen }: { truck: FoodTruck; width: number; onOpen: () => void }) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const saved = favoriteIds.has(truck.id)
  return <View style={[styles.truckCard, { width }]}>
    <Pressable accessibilityRole="button" accessibilityLabel={truck.name + ' 상세 보기'} onPress={onOpen}>
      <ImageBackground
        source={premiumPhotography.truck(truck.id)}
        resizeMode="cover"
        style={styles.truckPhoto}
        imageStyle={styles.truckPhotoRounded}
      >
        <View style={styles.mockPill}><Text style={styles.mockPillText}>MOCK</Text></View>
        <View style={styles.distancePill}><MaterialCommunityIcons name="map-marker" size={12} color={C.paper} /><Text style={styles.distanceText}>{truck.distance}</Text></View>
      </ImageBackground>
      <View style={styles.truckBody}>
        <Text numberOfLines={1} style={styles.truckName}>{truck.name}</Text>
        <Text numberOfLines={1} style={styles.truckArea}>{truck.area}</Text>
        <View style={styles.truckMeta}>
          <Text style={styles.rating}>★ {truck.rating.toFixed(1)} <Text style={styles.reviews}>({truck.reviewCount})</Text></Text>
          <View style={[styles.statusDot, !truck.open && styles.statusDotClosed]} />
          <Text style={[styles.statusText, !truck.open && styles.statusClosed]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
        </View>
      </View>
    </Pressable>
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={truck.name + (saved ? ' 찜 해제' : ' 찜하기')}
      accessibilityState={{ selected: saved }}
      onPress={() => toggleFavorite(truck.id)}
      hitSlop={8}
      style={styles.heart}
    >
      <MaterialCommunityIcons name={saved ? 'heart' : 'heart-outline'} color={saved ? C.orange : C.ink} size={21} />
    </Pressable>
  </View>
}

export function CustomerHomeScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width } = useWindowDimensions()
  const { season, toggleSeason } = useSeasonalTheme()
  const compact = width < 360
  const side = compact ? 14 : 19
  const cardGap = 12
  const cardWidth = (width - side * 2 - cardGap) / 2
  const openSearch = () => navigation.navigate('CustomerSearch')
  const openMap = () => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })
  const openFavorites = () => navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })
  const openGuide = () => navigation.navigate('CustomerInfo', { page: 'guide' })

  return <View style={styles.screen}>
    <StatusBar style="dark" />
    <ScrollView
      showsVerticalScrollIndicator={false}
      contentContainerStyle={styles.scrollContent}
      accessibilityLabel="트럭세권 소비자 홈"
    >
      <SafeAreaView edges={['top', 'left', 'right']} style={styles.safe}>
        <View style={[styles.topline, { paddingHorizontal: side }]}>
          <View style={styles.brand}>
            <View style={styles.brandSymbol}><MaterialCommunityIcons name="truck-fast" color={C.paper} size={22} /></View>
            <View><Text style={styles.brandName}>트럭세권</Text><Text style={styles.brandCaption}>TRUCKSEKWON</Text></View>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={season === 'christmas' ? '기본 디자인으로 전환' : '크리스마스 디자인으로 전환'} onPress={toggleSeason} style={styles.seasonButton}>
            <MaterialCommunityIcons name={season === 'christmas' ? 'pine-tree' : 'gift-outline'} size={21} color={season === 'christmas' ? '#24734F' : C.orange} />
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="알림 확인"
            onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })}
            style={styles.bellButton}
          ><MaterialCommunityIcons name="bell-outline" color={C.ink} size={23} /></Pressable>
        </View>
      </SafeAreaView>

      <View style={[styles.hero, season === 'christmas' && styles.christmasHero, { marginHorizontal: side, height: compact ? 309 : 329 }]}>
        {season === 'christmas' ? <>
          <MaterialCommunityIcons name="snowflake" size={23} color="#DFEFD7" style={[styles.snowflake, { top: 17, right: 18 }]} />
          <MaterialCommunityIcons name="snowflake" size={14} color="#B5D4C6" style={[styles.snowflake, { top: 91, right: 39 }]} />
        </> : null}
        <View style={styles.heroHeader}>
          <Text style={[styles.heroEyebrow, season === 'christmas' && styles.holidayEyebrow]}>{season === 'christmas' ? 'TRUKU HOLIDAY MARKET · MOCK' : 'TRUKU STREET FOOD · MOCK'}</Text>
          <Text style={[styles.heroTitle, compact && styles.heroTitleSmall, season === 'christmas' && styles.holidayTitle]}>{season === 'christmas' ? <>트쿠와 함께하는{'\n'}따뜻한 겨울 맛집</> : <>가까운 곳에,{'\n'}맛있는 즐거움.</>}</Text>
          <Text style={[styles.heroSubtitle, season === 'christmas' && styles.holidaySubtitle]}>{season === 'christmas' ? '산타 트쿠가 안내하는 겨울 푸드트럭' : '트쿠와 함께 동네 푸드트럭을 발견해 봐!'}</Text>
        </View>
        <ImageBackground
          source={require('../../assets/quokka-foodtruck-hero.png')}
          resizeMode="cover"
          accessibilityLabel="가상 푸드트럭 사진 시안"
          style={styles.heroTruckPhoto}
          imageStyle={styles.heroTruckPhotoImage}
        >
          <View style={[styles.heroPhotoShade, season === 'christmas' && styles.christmasPhotoShade]} />
          <View style={styles.heroTruckBadge}><Text style={styles.heroTruckBadgeText}>{season === 'christmas' ? 'WINTER FOOD TRUCK · MOCK' : 'VIRTUAL FOOD TRUCK · MOCK'}</Text></View>
          <Pressable accessibilityRole="button" accessibilityLabel="주변 푸드트럭 지도 열기" onPress={openMap} style={[styles.heroAction, season === 'christmas' && styles.christmasHeroAction]}>
            <Text style={styles.heroActionText}>내 주변 탐색하기</Text>
            <MaterialCommunityIcons name="arrow-top-right" size={18} color="#3D2112" />
          </Pressable>
        </ImageBackground>
        <Image
          accessibilityLabel={season === 'christmas' ? '산타 의상을 입은 공식 트쿠' : '초록 앞치마를 입은 공식 트쿠'}
          source={season === 'christmas' ? trukuAssets.christmas.fullbody : trukuAssets.standard.fullbody}
          resizeMode="contain"
          style={[styles.heroMascot, { width: compact ? 117 : 135, height: compact ? 169 : 187 }]}
        />
      </View>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="음식 메뉴 푸드트럭 검색"
        onPress={openSearch}
        style={[styles.searchBar, { marginHorizontal: side }]}
      >
        <View style={styles.searchIcon}><MaterialCommunityIcons name="magnify" size={24} color={C.orange} /></View>
        <Text style={styles.searchPlaceholder}>어떤 음식이 생각나?</Text>
        <MaterialCommunityIcons name="arrow-right" size={21} color={C.ink} />
      </Pressable>

      <CategoryRail compact={compact} onSelect={(category) => navigation.navigate('CustomerSearch', { initialCategory: category })} />

      <View style={[styles.trukuDiscover, season === 'christmas' && styles.trukuDiscoverHoliday, { marginHorizontal: side }]}>
        <View style={styles.trukuDiscoverHeader}>
          <View>
            <Text style={[styles.trukuDiscoverEyebrow, season === 'christmas' && styles.trukuDiscoverEyebrowHoliday]}>{season === 'christmas' ? 'CHRISTMAS WITH TRUKU' : 'MEET TRUKU'}</Text>
            <Text style={[styles.trukuDiscoverTitle, season === 'christmas' && styles.trukuDiscoverTitleHoliday]}>{season === 'christmas' ? '트쿠의 겨울 선물 가게' : '트쿠랑 골목 탐험할래?'}</Text>
          </View>
          <Text style={[styles.trukuDiscoverNumber, season === 'christmas' && styles.trukuDiscoverTitleHoliday]}>01 — 03</Text>
        </View>
        <View style={styles.trukuDiscoverGrid}>
          {(season === 'christmas'
            ? [trukuAssets.christmas.actions[2]!, trukuAssets.christmas.actions[5]!, trukuAssets.christmas.actions[6]!]
            : [trukuAssets.standard.actions[3]!, trukuAssets.standard.actions[4]!, trukuAssets.standard.actions[5]!]
          ).map((asset, index) => <Pressable accessibilityRole="button" accessibilityLabel={asset.label + ' 트쿠 카드'} key={asset.key} onPress={index === 1 ? openMap : openSearch} style={[styles.trukuDiscoverCard, season === 'christmas' && styles.trukuDiscoverCardHoliday]}>
            <Image source={asset.source} resizeMode="contain" style={styles.trukuDiscoverImage} />
            <Text style={[styles.trukuDiscoverLabel, season === 'christmas' && styles.trukuDiscoverTitleHoliday]}>{season === 'christmas' ? ['선물 찾기', '트리 나들이', '코코아 한 잔'][index] : ['먹거리 검색', '가까운 위치', '오늘의 메뉴'][index]}</Text>
          </Pressable>)}
        </View>
      </View>

      <View style={[styles.section, { paddingHorizontal: side }]}>
        <View style={styles.sectionHeader}>
          <View style={styles.sectionCopy}>
            <Text style={styles.eyebrow}>NEAR YOU · DEMO</Text>
            <Text style={[styles.sectionTitle, compact && styles.sectionTitleSmall]}>지금 가까운 푸드트럭</Text>
            <Text style={styles.sectionSubtitle}>동네에서 발견하는 맛있는 순간</Text>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="지도에서 주변 푸드트럭 보기" onPress={openMap} style={styles.mapLink}>
            <Text style={styles.mapLinkText}>지도 보기</Text>
            <MaterialCommunityIcons name="arrow-top-right" size={15} color={C.orange} />
          </Pressable>
        </View>

        <View style={styles.truckGrid}>
          {foodTrucks.slice(0, 2).map((truck) => <NearbyCard
            key={truck.id}
            truck={truck}
            width={cardWidth}
            onOpen={() => navigation.navigate('TruckDetail', { truckId: truck.id })}
          />)}
        </View>
      </View>

      <View style={[styles.shortcutPanel, { marginHorizontal: side }]}>
        {([
          ['메뉴 찾기', 'silverware-fork-knife', openSearch],
          ['내 주변', 'map-marker-radius-outline', openMap],
          ['찜한 트럭', 'heart-outline', openFavorites],
          ['이용 가이드', 'book-open-page-variant-outline', openGuide],
        ] as const).map(([label, icon, action], index) => <Pressable
          key={label}
          accessibilityRole="button"
          accessibilityLabel={label}
          onPress={action}
          style={[styles.shortcut, index !== 3 && styles.shortcutDivider]}
        >
          <View style={styles.shortcutIcon}><MaterialCommunityIcons name={icon as IconName} size={23} color={C.orange} /></View>
          <Text style={styles.shortcutText}>{label}</Text>
        </Pressable>)}
      </View>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="동네 푸드트럭 이용 가이드 보기"
        onPress={openGuide}
        style={[styles.editorial, { marginHorizontal: side }]}
      >
        <ImageBackground source={premiumPhotography.editorial} resizeMode="cover" style={styles.editorialImage} imageStyle={styles.editorialImageRounded}>
          <View style={styles.editorialOverlay} />
          <Image source={season === 'christmas' ? trukuAssets.christmas.actions[3]!.source : trukuAssets.standard.actions[1]!.source} resizeMode="contain" style={styles.editorialTruku} />
          <Text style={styles.editorialEyebrow}>THE STREET FOOD EDIT</Text>
          <Text style={styles.editorialTitle}>우리 동네 맛있는 길,{'\n'}트럭세권에서 시작해</Text>
          <View style={styles.editorialMore}><Text style={styles.editorialMoreText}>이용 가이드</Text><MaterialCommunityIcons name="arrow-right" size={16} color={C.ink} /></View>
        </ImageBackground>
      </Pressable>

      <Text style={[styles.mockNotice, { marginHorizontal: side }]}>사진·매장·영업 정보는 화면 검수용 Mock이야. 실제 위치와 영업 여부를 의미하지 않아.</Text>
    </ScrollView>
  </View>
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.canvas },
  scrollContent: { paddingBottom: premiumSpacing.xxl, gap: 18 },
  safe: { backgroundColor: C.canvas },
  topline: { minHeight: 57, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingBottom: 4 },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  brandSymbol: { width: 37, height: 37, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: C.orange },
  brandName: { color: C.ink, fontSize: 19, fontWeight: '900', letterSpacing: -0.8 },
  brandCaption: { color: C.orange, fontSize: 7, fontWeight: '800', letterSpacing: 2.1 },
  bellButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 22, backgroundColor: C.paper },
  hero: { position: 'relative', overflow: 'hidden', borderRadius: 28, backgroundColor: '#FFE6C4' },
  heroSun: { position: 'absolute', left: -44, top: -80, width: 265, height: 265, borderRadius: 150, backgroundColor: '#FFECCF' },
  heroCurve: { position: 'absolute', left: -135, bottom: -185, width: 390, height: 305, borderRadius: 200, backgroundColor: '#FFCC95' },
  heroCircle: { position: 'absolute', right: -26, top: -40, width: 120, height: 120, borderRadius: 65, backgroundColor: C.heroLight, opacity: 0.6 },
  heroSparkle: { position: 'absolute', top: 18, left: 20 },
  heroMascot: { position: 'absolute', zIndex: 3, bottom: -2, right: 2 },
  heroCopy: { position: 'absolute', top: 26, bottom: 10, justifyContent: 'flex-start' },
  heroEyebrow: { color: '#BD5419', fontSize: 9, fontWeight: '900', letterSpacing: 1.0 },
  heroEyebrowSmall: { fontSize: 7, letterSpacing: 0.45 },
  heroTitle: { color: C.ink, marginTop: 7, fontSize: 25, lineHeight: 30, fontWeight: '900', letterSpacing: -1.1 },
  heroTitleSmall: { fontSize: 18.5, lineHeight: 25, letterSpacing: -0.8 },
  heroRule: { marginTop: 10, width: 52, height: 4, borderRadius: 3, backgroundColor: C.orange },
  heroSubtitle: { color: '#684B38', marginTop: 7, fontSize: 11, lineHeight: 18, fontWeight: '700' },
  heroSubtitleSmall: { fontSize: 11, lineHeight: 16 },
  heroLink: { alignSelf: 'flex-start', minHeight: 36, marginTop: 10, flexDirection: 'row', gap: 3, alignItems: 'center' },
  heroLinkText: { color: C.ink, fontSize: 11, fontWeight: '900' },
  searchBar: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 9, paddingRight: 18, borderWidth: 1, borderColor: C.line, borderRadius: 20, backgroundColor: C.paper, ...premiumShadow },
  searchIcon: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: '#FFF0E4' },
  searchPlaceholder: { flex: 1, color: C.muted, fontSize: 14, fontWeight: '700' },
  categories: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 17, paddingBottom: 7 },
  category: { width: '19%', alignItems: 'center', gap: 7 },
  categoryIcon: { width: 50, height: 50, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: '#F4E3D7', borderRadius: 17, backgroundColor: C.paper },
  categoryIconSmall: { width: 44, height: 44, borderRadius: 15 },
  categoryLabel: { color: C.ink, fontSize: 11, fontWeight: '800' },
  section: { gap: 14 },
  sectionHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end', gap: 6 },
  sectionCopy: { flex: 1 },
  eyebrow: { color: C.orange, marginBottom: 4, fontSize: 9, letterSpacing: 1.25, fontWeight: '900' },
  sectionTitle: { color: C.ink, fontSize: 21, fontWeight: '900', letterSpacing: -0.8 },
  sectionTitleSmall: { fontSize: 18 },
  sectionSubtitle: { color: C.muted, marginTop: 4, fontSize: 11 },
  mapLink: { flexDirection: 'row', alignItems: 'center', minHeight: 44, gap: 2 },
  mapLinkText: { color: C.orange, fontSize: 11, fontWeight: '900' },
  truckGrid: { flexDirection: 'row', gap: 12 },
  truckCard: { borderRadius: 18, overflow: 'hidden', borderWidth: 1, borderColor: C.line, backgroundColor: C.paper, ...premiumShadow },
  truckPhoto: { height: 142, justifyContent: 'space-between', alignItems: 'flex-start', padding: 10 },
  truckPhotoRounded: { borderTopLeftRadius: 18, borderTopRightRadius: 18 },
  mockPill: { paddingHorizontal: 7, paddingVertical: 4, borderRadius: 6, backgroundColor: 'rgba(42,27,16,0.68)' },
  mockPillText: { color: C.paper, fontSize: 8, fontWeight: '900', letterSpacing: 0.6 },
  distancePill: { flexDirection: 'row', alignItems: 'center', gap: 1, paddingHorizontal: 6, paddingVertical: 4, borderRadius: 7, backgroundColor: 'rgba(42,27,16,0.74)' },
  distanceText: { color: C.paper, fontSize: 10, fontWeight: '900' },
  truckBody: { minHeight: 94, padding: 10, paddingRight: 11, gap: 5 },
  truckName: { color: C.ink, fontSize: 13, fontWeight: '900', letterSpacing: -0.4 },
  truckArea: { color: C.muted, fontSize: 10 },
  truckMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 4, paddingRight: 10 },
  rating: { color: C.orange, fontSize: 10, fontWeight: '900' },
  reviews: { color: C.muted, fontWeight: '600' },
  statusDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: C.green },
  statusDotClosed: { backgroundColor: '#A59E93' },
  statusText: { color: C.green, fontSize: 9, fontWeight: '800' },
  statusClosed: { color: C.muted },
  heart: { position: 'absolute', top: 10, right: 10, width: 38, height: 38, alignItems: 'center', justifyContent: 'center', borderRadius: 19, backgroundColor: 'rgba(255,255,255,0.94)' },
  shortcutPanel: { minHeight: 101, flexDirection: 'row', alignItems: 'stretch', paddingVertical: 15, borderRadius: 21, borderWidth: 1, borderColor: C.line, backgroundColor: C.paper, ...premiumShadow },
  shortcut: { width: '25%', alignItems: 'center', justifyContent: 'center', gap: 9 },
  shortcutDivider: { borderRightWidth: 1, borderRightColor: C.line },
  shortcutIcon: { width: 41, height: 41, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: '#FFF1E6' },
  shortcutText: { color: C.ink, fontSize: 10, fontWeight: '800' },
  editorial: { overflow: 'hidden', borderRadius: 22, backgroundColor: C.ink },
  editorialImage: { height: 205, justifyContent: 'flex-end', padding: 18 },
  editorialImageRounded: { borderRadius: 22 },
  editorialOverlay: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(20,14,10,0.45)' },
  editorialEyebrow: { color: '#FFD0A1', fontSize: 9, fontWeight: '900', letterSpacing: 1.7 },
  editorialTitle: { color: C.paper, marginTop: 8, fontSize: 22, lineHeight: 29, fontWeight: '900', letterSpacing: -0.7 },
  editorialMore: { flexDirection: 'row', alignItems: 'center', gap: 5, alignSelf: 'flex-start', marginTop: 14, paddingVertical: 9, paddingHorizontal: 12, borderRadius: 11, backgroundColor: C.paper },
  editorialMoreText: { color: C.ink, fontSize: 11, fontWeight: '900' },
  mockNotice: { color: C.muted, paddingVertical: 6, fontSize: 10, lineHeight: 16, textAlign: 'center' },
  seasonButton: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', marginRight: 5, borderRadius: 21, borderWidth: 1, borderColor: '#F0DCC6', backgroundColor: '#FFFFFF' },
  christmasHero: { backgroundColor: '#174C3B', borderWidth: 1, borderColor: '#386A55' },
  holidayLabel: { position: 'absolute', top: 12, right: 12, zIndex: 3, paddingHorizontal: 8, paddingVertical: 4, borderRadius: 99, backgroundColor: '#FFFFFFCC' },
  holidayLabelText: { color: '#286348', fontSize: 8, fontWeight: '900', letterSpacing: 0.4 },
  heroHeader: { position: 'absolute', zIndex: 2, top: 18, left: 20, right: 13 },
  heroTruckPhoto: { position: 'absolute', left: 8, right: 8, bottom: 8, height: 176, overflow: 'hidden', justifyContent: 'flex-end', alignItems: 'flex-start', paddingLeft: 12, paddingBottom: 13, borderRadius: 18, backgroundColor: '#CFAC88' },
  heroTruckPhotoImage: { borderRadius: 18 },
  heroPhotoShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(25,20,17,0.20)' },
  christmasPhotoShade: { backgroundColor: 'rgba(13,39,31,0.32)' },
  heroTruckBadge: { position: 'absolute', top: 10, left: 12, paddingHorizontal: 7, paddingVertical: 5, backgroundColor: 'rgba(20,27,24,0.70)', borderRadius: 8 },
  heroTruckBadgeText: { color: '#FFFFFF', fontWeight: '900', fontSize: 8, letterSpacing: 0.8 },
  heroAction: { zIndex: 2, minHeight: 40, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 11, backgroundColor: '#FFFFFF', borderRadius: 11 },
  heroActionText: { color: '#382419', fontWeight: '900', fontSize: 11 },
  christmasHeroAction: { backgroundColor: '#FFF1CC' },
  snowflake: { position: 'absolute', zIndex: 2 },
  holidayEyebrow: { color: '#F9DFA3' },
  holidayTitle: { color: '#FFF4DB' },
  holidaySubtitle: { color: '#D8EBDF' },
  trukuDiscover: { borderRadius: 23, backgroundColor: '#FFE9D1', padding: 15, gap: 13, borderWidth: 1, borderColor: '#F5D7B7' },
  trukuDiscoverHoliday: { backgroundColor: '#184F40', borderColor: '#36715C' },
  trukuDiscoverHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end' },
  trukuDiscoverEyebrow: { color: '#C75F27', fontSize: 8, letterSpacing: 1.6, fontWeight: '900' },
  trukuDiscoverEyebrowHoliday: { color: '#F9DFA3' },
  trukuDiscoverTitle: { marginTop: 4, color: '#352014', fontSize: 18, letterSpacing: -0.5, fontWeight: '900' },
  trukuDiscoverTitleHoliday: { color: '#FFFFFF' },
  trukuDiscoverNumber: { color: '#8E6350', fontSize: 9, fontWeight: '900', letterSpacing: 0.8 },
  trukuDiscoverGrid: { flexDirection: 'row', gap: 8 },
  trukuDiscoverCard: { flex: 1, minWidth: 0, alignItems: 'center', justifyContent: 'center', minHeight: 112, borderRadius: 16, backgroundColor: 'rgba(255,255,255,0.74)', paddingVertical: 7 },
  trukuDiscoverCardHoliday: { backgroundColor: 'rgba(239,249,236,0.15)' },
  trukuDiscoverImage: { width: 77, height: 77 },
  trukuDiscoverLabel: { color: '#452A1B', marginTop: 3, fontSize: 10, fontWeight: '900' },
  editorialTruku: { position: 'absolute', right: 16, bottom: 16, width: 100, height: 113, zIndex: 2 },

})
