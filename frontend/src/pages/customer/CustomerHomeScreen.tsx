import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { christmasFoodGallery } from '../../assets/christmas/food'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useEffect, useRef, useState } from 'react'
import { Animated, Easing, Image, ImageBackground, Keyboard, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import type { FoodTruck } from '../../api/models'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { getChristmasPose, trukuAssets } from '../../assets/truku'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { useAppState } from '../../hooks/useAppState'
import { PremiumPublicTruckCard } from '../../components/customer/PremiumPublicTruckCard'
import { OfflineBanner } from '../../components/OfflineBanner'
import { PublicReadStatus } from '../../components/publicRead/PublicReadStatus'
import { SkeletonCard } from '../../components/SkeletonCard'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
import { usePublicStoreList } from '../../features/publicRead/usePublicRead'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumShadow } from '../../styles/theme'

const P = {
  canvas: '#FFF9F3',
  paper: '#FFFFFF',
  ink: '#312119',
  muted: '#826858',
  orange: premiumColors.accent,
  coral: '#FFCE9D',
  cream: '#FFF0DD',
  border: '#F0DDC9',
  forest: '#173E34',
  winterText: '#FFF8E9',
  sage: '#427A5A',
  gold: '#C99C4D',
} as const

const categories = [
  { title: '전체', icon: 'silverware-fork-knife' },
  { title: '한식', icon: 'food' },
  { title: '분식', icon: 'noodles' },
  { title: '디저트', icon: 'cupcake' },
  { title: '음료', icon: 'coffee-outline' },
] as const

type IconName = keyof typeof MaterialCommunityIcons.glyphMap
type TrukuCollection = typeof trukuAssets.standard
const getPose = (collection: TrukuCollection, key: string) =>
  collection === trukuAssets.christmas ? getChristmasPose(key) : collection.actions.find((item) => item.key === key)?.source ?? collection.fullbody

function Snowfall() {
  const progress = useRef(new Animated.Value(0)).current
  useEffect(() => {
    const animation = Animated.loop(Animated.timing(progress, { toValue: 1, duration: 6800, easing: Easing.linear, useNativeDriver: true }))
    animation.start()
    return () => animation.stop()
  }, [progress])
  const flakes = [
    [4, -14, 16, 0], [17, 26, 10, 1], [29, -9, 12, 2], [42, 72, 15, 3],
    [55, 12, 9, 4], [67, -16, 16, 5], [78, 35, 11, 6], [88, 3, 13, 7],
    [9, 124, 10, 8], [35, 145, 13, 9], [60, 115, 11, 10], [96, 118, 12, 11],
  ] as const
  return (
    <View pointerEvents="none" style={styles.snowLayer}>
      {flakes.map(([left, top, size, index]) => (
        <Animated.Text key={index} style={{
          position: 'absolute', left: left + '%', top, color: '#FFFFFF', opacity: 0.67,
          fontSize: size, textShadowColor: '#FFFFFF88', textShadowRadius: 4,
          transform: [{ translateY: progress.interpolate({ inputRange: [0, 1], outputRange: [0, 125 + (index % 4) * 27] }) }],
        }}>❄</Animated.Text>
      ))}
    </View>
  )
}

function CategoryRail({ onSelect, compact, winter }: { onSelect: (category: string) => void; compact: boolean; winter: boolean }) {
  return <View style={[styles.categories, winter && styles.winterCategories]}>
    {categories.map((category, index) => <Pressable
      accessibilityRole="button"
      accessibilityLabel={category.title + ' 카테고리 검색'}
      key={category.title}
      onPress={() => onSelect(category.title)}
      style={styles.category}
    >
      
      <View style={[styles.categoryIcon, compact && styles.categoryIconSmall, winter && styles.categoryWinter]}>
        
        <MaterialCommunityIcons name={category.icon as IconName} size={compact ? 19 : 21} color={P.orange} />
      </View>
      <Text style={[styles.categoryLabel, winter && styles.categoryLabelWinter]}>{category.title}</Text>
    </Pressable>)}
  </View>
}

function NearbyCard({ truck, width, onOpen }: { truck: FoodTruck; width: number; onOpen: () => void }) {
  const premiumPhotography = useMockPhotography()
  const { favoriteIds, toggleFavorite } = useAppState()
  const saved = favoriteIds.has(truck.id)
  return <View style={[styles.truckCard, { width }]}>
    <Pressable accessibilityRole="button" accessibilityLabel={truck.name + ' 상세 보기'} onPress={onOpen}>
      <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={styles.truckPhoto} imageStyle={styles.truckPhotoRounded}>
        <View style={styles.distancePill}><MaterialCommunityIcons name="map-marker" size={12} color={P.paper} /><Text style={styles.distanceText}>{truck.distance}</Text></View>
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
    <Pressable accessibilityRole="button" accessibilityLabel={truck.name + (saved ? ' 찜 해제' : ' 찜하기')} accessibilityState={{ selected: saved }}
      onPress={() => toggleFavorite(truck.id)} hitSlop={8} style={styles.heart}>
      <MaterialCommunityIcons name={saved ? 'heart' : 'heart-outline'} color={saved ? P.orange : P.ink} size={21} />
    </Pressable>
  </View>
}

export function CustomerHomeScreen() {
  const premiumPhotography = useMockPhotography()
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width: windowWidth } = useWindowDimensions()
  const [layoutWidth, setLayoutWidth] = useState(0)
  const width = layoutWidth || windowWidth
  const contentWidth = Math.min(width, 720)
  const { season } = useSeasonalTheme()
  const winter = season === 'christmas'
  const truku = winter ? trukuAssets.christmas : trukuAssets.standard
  const compact = width < 360
  const side = compact ? 14 : 19
  const cardWidth = Math.max(1, (contentWidth - side * 2 - 12) / 2)
  const [query, setQuery] = useState('')
  const { addRecentSearch } = useAppState()
  const backendMode = isOfficialPublicReadBackendEnabled()
  const publicStores = usePublicStoreList(backendMode, { limit: 2 })
  const openSearch = () => navigation.navigate('CustomerSearch')
  const submitSearch = (value: string) => {
    Keyboard.dismiss()
    addRecentSearch(value)
    navigation.push('CustomerSearch', { initialQuery: value.trim(), initialCategory: '전체' })
  }
  const openMap = () => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })
  const openFavorites = () => navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })
  const openGuide = () => navigation.navigate('CustomerInfo', { page: 'guide' })

  return <View onLayout={({ nativeEvent: { layout } }) => setLayoutWidth(previous => previous === layout.width ? previous : layout.width)} style={[styles.screen, winter && styles.winterScreen]}>
    {focused ? <StatusBar style="dark" /> : null}
    <ScrollView keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent} refreshControl={backendMode ? <RefreshControl refreshing={publicStores.loading} onRefresh={publicStores.reload} /> : undefined} accessibilityLabel="트럭세권 소비자 홈">
      <SafeAreaView edges={['top', 'left', 'right']} style={winter ? styles.winterSafe : styles.safe}>
        <View style={[styles.topline, { paddingHorizontal: side }]}>
          <View style={styles.brand}>
            <Image source={require('../../assets/brand/trucksekwon-logo.png')} accessibilityLabel="트럭세권 공식 로고" resizeMode="contain" style={styles.brandLogo} />
            <View><Text style={[styles.brandName, winter && styles.winterWhite]}>트럭세권</Text><Text style={[styles.brandCaption, winter && styles.winterCaption]}>TRUCKSEKWON</Text></View>
          </View>
          {winter ? <View style={[styles.seasonButton, compact && styles.seasonButtonCompact]} accessibilityLabel="2026 겨울 에디션"><MaterialCommunityIcons name="snowflake" color="#B65A43" size={16} />{!compact ? <Text style={styles.seasonText}>WINTER 2026</Text> : null}</View> : null}
          <Pressable accessibilityRole="button" accessibilityLabel="알림 확인" onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })} style={[styles.bellButton, winter && styles.winterBell]}>
            <MaterialCommunityIcons name="bell-outline" color={P.ink} size={23} />
          </Pressable>
        </View>
      </SafeAreaView>

      {winter ? <View style={styles.winterRibbon}><ChristmasTrim /><Text style={styles.winterRibbonText}>트럭세권 · 트쿠와 함께하는 크리스마스 · 2026</Text><MaterialCommunityIcons name="snowflake" size={16} color={P.gold} /></View> : null}
      <View style={{ paddingHorizontal: side }}><OfflineBanner onRetry={backendMode ? publicStores.reload : undefined} /></View>

      {/* Archive-approved concept: full-bleed food-truck hero, large official Truku and real UI controls. */}
      {winter ? <View style={[styles.winterHeroCard, { marginHorizontal: side }]}>
        <ImageBackground source={premiumPhotography.hero} resizeMode="cover" style={styles.winterHeroPhoto}>
          <View pointerEvents="none" style={styles.winterHeroShade} />
          <ChristmasHeroTrim />
          <View style={styles.winterHeroCopy}>
            <Text style={styles.approvedEyebrow}>STREET FOOD · CHRISTMAS</Text>
            <Text style={[styles.winterHeroTitle, compact && styles.winterHeroTitleCompact]}>지금, 우리 동네{'\n'}푸드트럭을{'\n'}만나보세요.</Text>
          </View>
        </ImageBackground>
        <View style={styles.winterWelcome}>
          <View style={styles.winterWelcomeCopy}><Text style={styles.winterWelcomeTitle}>트쿠와 따뜻한 겨울 한 입</Text><Text style={styles.winterWelcomeSub}>오늘 먹고 싶은 메뉴를 찾아봐!</Text></View>
          <Image accessibilityLabel="반갑게 인사하는 공식 크리스마스 트쿠" source={getChristmasPose('hello')} resizeMode="contain" style={styles.winterWelcomeMascot} />
        </View>
        <View style={styles.homeSearchRow}>
          <MaterialCommunityIcons name="magnify" size={22} color={P.ink} />
          <TextInput accessibilityLabel="음식, 메뉴, 매장 검색" value={query} onChangeText={setQuery} placeholder="음식, 메뉴, 매장 검색" placeholderTextColor={P.muted} returnKeyType="search" onSubmitEditing={() => submitSearch(query)} style={styles.approvedSearchText} />
          <Pressable accessibilityRole="button" accessibilityLabel="검색 실행" onPress={() => submitSearch(query)} hitSlop={6} style={styles.homeSearchAction}><MaterialCommunityIcons name="arrow-right" size={21} color={P.paper} /></Pressable>
        </View>
      </View> : <View style={[styles.approvedHeroFrame, { marginHorizontal: side }]}>
        <ImageBackground
          source={premiumPhotography.hero}
          resizeMode="cover"
          style={[styles.approvedHeroImage, compact && styles.approvedHeroCompact]}
          imageStyle={styles.approvedHeroPhoto}
        >
          <View pointerEvents="none" style={[styles.approvedHeroShade, winter && styles.approvedWinterShade]} />
          {winter ? <><Snowfall /><ChristmasHeroTrim /></> : null}
          <View style={styles.approvedTop}>
            <View style={styles.approvedEyebrowRow}>
              <MaterialCommunityIcons name={winter ? 'snowflake' : 'truck-fast'} size={17} color={winter ? '#E6BC73' : '#FF9B33'} />
              <Text style={styles.approvedEyebrow}>{winter ? 'STREET FOOD · CHRISTMAS' : 'STREET FOOD DISCOVERY'}</Text>
            </View>
            {winter ? null : <Text style={styles.approvedEdition}>TRUCKSEKWON ORIGINAL</Text>}
          </View>
          <View style={styles.approvedHeroCopy}>
            <Text style={[styles.approvedTitle, compact && styles.approvedTitleCompact]}>
              {<>지금, 우리 동네{'\n'}푸드트럭을{'\n'}만나보세요.</>}
            </Text>
            <View style={[styles.approvedAccentLine, winter && styles.approvedAccentWinter]} />
            <Text style={styles.approvedSubtitle}>{winter ? '❄ 거리에서 만나는 특별한 겨울의 맛' : '거리에서 만나는 특별한 맛, 트럭세권!'}</Text>
          </View>
          <Image
            accessibilityLabel={winter ? '산타 모자와 크리스마스 옷을 입은 공식 트쿠' : '초록색 앞치마를 입고 인사하는 공식 트쿠'}
            source={winter ? getChristmasPose('hello') : truku.fullbody}
            resizeMode="contain"
            style={[styles.approvedHeroTruku, compact && styles.approvedHeroTrukuCompact]}
          />
          <View style={styles.approvedSearch}>
            <MaterialCommunityIcons name="magnify" size={23} color={P.ink} />
            <TextInput accessibilityLabel="음식, 메뉴, 매장 검색" value={query} onChangeText={setQuery} placeholder="음식, 메뉴, 매장 검색" placeholderTextColor={P.muted} returnKeyType="search" onSubmitEditing={() => submitSearch(query)} style={styles.approvedSearchText} />
            <Pressable accessibilityRole="button" accessibilityLabel="검색 실행" onPress={() => submitSearch(query)} hitSlop={6}><MaterialCommunityIcons name="arrow-right" size={21} color={P.ink} /></Pressable>
          </View>
        </ImageBackground>
      </View>}

      <CategoryRail compact={compact} winter={winter} onSelect={(category) => navigation.navigate('CustomerSearch', { initialCategory: category })} />

      <View style={[styles.section, { paddingHorizontal: side }]}>
        <View style={styles.sectionHeader}>
          <View style={styles.sectionCopy}><Text style={[styles.eyebrow, winter && styles.winterEyebrow]}>NEAR YOU</Text>
            <Text style={[styles.sectionTitle, compact && styles.sectionTitleSmall, winter && styles.winterWhite]}>{backendMode ? '공개 푸드트럭' : winter ? '따뜻한 겨울 푸드트럭' : '지금 가까운 푸드트럭'}</Text>
            {!backendMode ? <Text style={[styles.sectionSubtitle, winter && styles.winterSubtitle]}>{winter ? '오늘의 겨울 간식, 트쿠가 골라줄게' : '동네에서 발견하는 맛있는 순간'}</Text> : null}
          </View>
          <Image accessibilityLabel={winter ? '겨울 축제를 좋아하는 트쿠' : '신이 난 트쿠'} source={getPose(truku, winter ? 'excited' : 'excited')} resizeMode="contain" style={styles.sectionMascot} />
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="지도에서 주변 푸드트럭 보기" onPress={openMap} style={styles.sectionMapLink}>
          <MaterialCommunityIcons name="map-marker-radius-outline" size={17} color={P.orange} />
          <Text style={[styles.sectionMapLinkText, winter && styles.sectionMapWinter]}>트럭 지도로 둘러보기</Text><MaterialCommunityIcons name="arrow-right" size={16} color={P.orange} />
        </Pressable>
        {backendMode ? <View style={styles.publicTruckList}>
          {publicStores.loading ? <View style={styles.publicTruckList}><Text style={styles.backendNotice}>공개 푸드트럭을 불러오는 중이에요.</Text><SkeletonCard /><SkeletonCard /></View> : null}
          {publicStores.error ? <PublicReadStatus error={publicStores.error} onRetry={publicStores.reload} /> : null}
          {!publicStores.loading && !publicStores.error && publicStores.items.length === 0 ? <Text style={styles.backendNotice}>현재 공개된 푸드트럭이 없어요.</Text> : null}
          {publicStores.items.map((store) => <PremiumPublicTruckCard key={store.id} store={store} onPress={() => navigation.navigate('TruckDetail', { truckId: store.id })} />)}
        </View> : <View style={styles.truckGrid}>
          {foodTrucks.slice(0, 2).map((truck) => <NearbyCard key={truck.id} truck={truck} width={cardWidth} onOpen={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}
        </View>}
      </View>

      {winter ? <View style={[styles.seasonFoodPanel, { marginHorizontal: side }]}>
        <Text style={styles.seasonFoodEyebrow}>CHRISTMAS MARKET</Text>
        <Text style={styles.seasonFoodTitle}>겨울 골목의 열일곱 가지 맛</Text>
        <Text style={styles.seasonFoodCaption}>먹고 싶은 메뉴를 눌러 푸드트럭을 찾아봐. · 예시 사진</Text>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.seasonFoodRail}>
          {christmasFoodGallery.map((food) => <Pressable key={food.key} accessibilityRole="button" accessibilityLabel={food.label + ' 검색'} onPress={() => submitSearch(food.label)} style={styles.seasonFoodCard}><Image source={food.source} accessibilityLabel={food.label + ' 예시 사진'} resizeMode="cover" style={styles.seasonFoodImage} /><View style={styles.foodCardLabel}><Text style={styles.seasonFoodName}>{food.label}</Text><MaterialCommunityIcons name="chevron-right" size={17} color={P.orange} /></View></Pressable>)}
        </ScrollView>
      </View> : null}
      {!winter ? <>
      <View style={[styles.mission, winter && styles.missionWinter, { marginHorizontal: side }]}>
        <View style={styles.missionHeader}><View><Text style={[styles.missionEyebrow, winter && styles.missionEyebrowWinter]}>{winter ? '트쿠의 겨울 가이드' : '트쿠의 골목 가이드'}</Text><Text style={[styles.missionTitle, winter && styles.winterWhite]}>{winter ? '트쿠의 겨울 즐기기' : '트쿠와 골목 즐기기'}</Text></View><MaterialCommunityIcons name={winter ? 'star-four-points' : 'star-outline'} size={23} color={winter ? P.gold : P.orange} /></View>
        <View style={styles.missionItems}>
          {([
            [winter ? 'gift' : 'hello', winter ? '선물 같은 맛' : '처음 만나는 맛', openSearch],
            [winter ? 'tree' : 'location', winter ? '반짝이는 거리' : '내 주변 탐색', openMap],
            [winter ? 'warm-cocoa' : 'delicious', winter ? '따뜻한 한입' : '다시 찾을 맛', openFavorites],
          ] as const).map(([mood, label, action]) => <Pressable key={label} accessibilityRole="button" accessibilityLabel={label} onPress={action} style={[styles.missionItem, winter && styles.missionItemWinter]}>
            <Image source={getPose(truku, mood)} resizeMode="contain" style={styles.missionSprite} /><Text style={[styles.missionItemText, winter && styles.winterWhite]}>{label}</Text>
          </Pressable>)}
        </View>
      </View>

      <Pressable accessibilityRole="button" accessibilityLabel="트쿠와 함께 푸드트럭 찾기" onPress={openSearch} style={[styles.trukuTip, winter && styles.trukuTipWinter, { marginHorizontal: side }]}>
        <Image source={getPose(truku, winter ? 'warm-cocoa' : 'search')} resizeMode="contain" style={styles.tipMascot} />
        <View style={styles.tipCopy}><Text style={[styles.tipLabel, winter && styles.tipLabelWinter]}>{winter ? '트쿠의 코코아 한 잔' : '트쿠의 작은 추천'}</Text><Text style={[styles.tipTitle, winter && styles.winterWhite]}>{winter ? '따끈한 코코아 한 잔 어때?' : '뭐 먹을지 고민이라면?'}</Text><Text style={[styles.tipSubtitle, winter && styles.tipSubtitleWinter]}>{winter ? '트쿠와 함께 겨울 간식을 찾아봐!' : '트쿠가 골목의 맛있는 선택을 도와줄게.'}</Text></View>
        <MaterialCommunityIcons name="arrow-top-right" size={18} color={P.orange} />
      </Pressable>

      <View style={[styles.shortcutPanel, winter && styles.shortcutPanelWinter, { marginHorizontal: side }]}>
        {([
          ['메뉴 찾기', 'silverware-fork-knife', openSearch],
          ['내 주변', 'map-marker-radius-outline', openMap],
          ['찜한 트럭', 'heart-outline', openFavorites],
          ['이용 가이드', 'book-open-page-variant-outline', openGuide],
        ] as const).map(([label, icon, action], index) => <Pressable key={label} accessibilityRole="button" accessibilityLabel={label} onPress={action} style={[styles.shortcut, index !== 3 && styles.shortcutDivider]}>
          <View style={[styles.shortcutIcon, winter && styles.shortcutIconWinter]}><MaterialCommunityIcons name={icon as IconName} size={23} color={P.orange} /></View><Text style={styles.shortcutText}>{label}</Text>
        </Pressable>)}
      </View>

      <Pressable accessibilityRole="button" accessibilityLabel="동네 푸드트럭 이용 가이드 보기" onPress={openGuide} style={[styles.editorial, { marginHorizontal: side }]}>
        <ImageBackground source={premiumPhotography.editorial} resizeMode="cover" style={styles.editorialImage} imageStyle={styles.editorialImageRounded}>
          <View style={styles.editorialOverlay} />
          <Text style={styles.editorialEyebrow}>{winter ? '트쿠와 함께하는 크리스마스' : 'THE STREET FOOD EDIT'}</Text>
          <Text style={styles.editorialTitle}>{winter ? <>트쿠와 걷는 겨울밤,{'\n'}골목이 반짝인다</> : <>우리 동네 맛있는 길,{'\n'}트럭세권에서 시작해</>}</Text>
          <View style={styles.editorialMore}><Text style={styles.editorialMoreText}>이용 가이드</Text><MaterialCommunityIcons name="arrow-right" size={16} color={P.ink} /></View>
          <Image source={getPose(truku, winter ? 'truck' : 'cooking')} resizeMode="contain" style={styles.editorialTruku} />
        </ImageBackground>
      </Pressable>
      </> : null}
      {!backendMode ? <Text style={[styles.mockNotice, winter && styles.winterSubtitle, { marginHorizontal: side }]}>매장·영업 정보는 예시이며 실제 영업 정보와 다를 수 있어요.</Text> : null}
    </ScrollView>
  </View>
}

const styles = StyleSheet.create({
  winterHeroCard: { borderRadius: 24, overflow: 'hidden', backgroundColor: '#FFF5E8', borderWidth: 1, borderColor: '#E7C49E', ...premiumShadow },
  winterHeroPhoto: { height: 216, position: 'relative', backgroundColor: P.forest, overflow: 'hidden' },
  winterHeroShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(10,29,21,0.35)' },
  winterHeroCopy: { paddingHorizontal: 19, paddingTop: 19, gap: 10, alignSelf: 'flex-start' },
  winterHeroTitle: { fontSize: 25, lineHeight: 31, letterSpacing: -0.9, fontWeight: '900', color: '#FFFDF6', textShadowColor: '#15281D', textShadowRadius: 6 },
  winterHeroTitleCompact: { fontSize: 23, lineHeight: 29 },
  winterWelcome: { paddingLeft: 15, paddingRight: 10, paddingTop: 7, minHeight: 84, flexDirection: 'row', alignItems: 'center', gap: 7 },
  winterWelcomeCopy: { flex: 1, minWidth: 0, gap: 4 },
  winterWelcomeTitle: { color: P.forest, fontSize: 15, fontWeight: '900' },
  winterWelcomeSub: { color: P.muted, fontSize: 11, lineHeight: 16 },
  winterWelcomeMascot: { width: 77, height: 76, flexShrink: 0 },
  homeSearchRow: { minHeight: 53, marginHorizontal: 12, marginBottom: 12, paddingHorizontal: 12, flexDirection: 'row', alignItems: 'center', gap: 8, borderRadius: 16, backgroundColor: P.paper, borderWidth: 1, borderColor: P.border },
  homeSearchAction: { backgroundColor: P.orange, borderRadius: 11, width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  foodCardLabel: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingRight: 7 },
  seasonFoodPanel: { backgroundColor: '#FFF8F1', borderRadius: 22, borderColor: '#D4AD69', borderWidth: 1, padding: 15, gap: 7 },
  seasonFoodEyebrow: { color: '#A52F30', fontSize: 10, fontWeight: '900', letterSpacing: 0.8 },
  seasonFoodTitle: { color: '#1F4D3A', fontSize: 19, fontWeight: '900' },
  seasonFoodCaption: { color: '#76665C', fontSize: 11, lineHeight: 17 },
  seasonFoodRail: { gap: 10, paddingVertical: 5 },
  seasonFoodCard: { width: 132, borderRadius: 13, overflow: 'hidden', backgroundColor: '#FFFDF9', borderColor: '#E7D8CB', borderWidth: 1 },
  seasonFoodImage: { width: '100%', height: 110 },
  seasonFoodName: { color: '#35241B', padding: 9, fontSize: 12, fontWeight: '800' },
  approvedHeroFrame: { borderRadius: 24, overflow: 'hidden', backgroundColor: '#402115', borderWidth: 1, borderColor: '#EFC5A3', ...premiumShadow },
  approvedWinterFrame: { borderColor: '#E7C49E', backgroundColor: '#43271C' },
  approvedHeroImage: { height: 365, position: 'relative', padding: 16 },
  approvedHeroCompact: { height: 342, padding: 14 },
  approvedHeroPhoto: { borderRadius: 23 },
  approvedHeroShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(32,12,4,0.49)' },
  approvedWinterShade: { backgroundColor: 'rgba(31,16,8,0.48)' },
  approvedTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', zIndex: 5 },
  approvedEyebrowRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  approvedEyebrow: { color: '#FFE6C8', fontSize: 8, fontWeight: '900', letterSpacing: 1.25 },
  approvedEdition: { color: '#F9D8B3', fontSize: 8, fontWeight: '900', letterSpacing: 0.5 },
  approvedHeroCopy: { position: 'absolute', top: 86, left: 19, zIndex: 3, width: 222 },
  approvedTitle: { color: '#FFFCF6', fontSize: 28, fontWeight: '900', lineHeight: 36, letterSpacing: -1.4, textShadowColor: 'rgba(18,9,3,0.75)', textShadowRadius: 8 },
  approvedTitleCompact: { fontSize: 24, lineHeight: 31, width: 190 },
  approvedAccentLine: { width: 79, height: 4, marginTop: 12, borderRadius: 3, backgroundColor: '#FF922F' },
  approvedAccentWinter: { backgroundColor: '#E9BD72' },
  approvedSubtitle: { marginTop: 9, maxWidth: 201, color: '#FFF2E1', fontSize: 11, lineHeight: 17, fontWeight: '800', textShadowColor: 'rgba(15,10,6,0.8)', textShadowRadius: 4 },
  approvedHeroTruku: { position: 'absolute', bottom: 61, right: -8, width: 188, height: 221, zIndex: 2 },
  approvedHeroTrukuCompact: { width: 153, height: 190, right: -7, bottom: 58 },
  approvedPhotoNotice: { position: 'absolute', bottom: 78, left: 18, zIndex: 3 },
  approvedPhotoNoticeText: { color: '#FFE6C7', fontSize: 8, fontWeight: '900', letterSpacing: 0.8 },
  approvedSearch: { position: 'absolute', bottom: 14, left: 12, right: 12, height: 53, zIndex: 8, paddingHorizontal: 16, flexDirection: 'row', alignItems: 'center', gap: 12, borderRadius: 17, backgroundColor: '#FFFCF8', ...premiumShadow },
  approvedSearchText: { color: P.ink, flex: 1, minWidth: 0, paddingVertical: 7, fontSize: 13, fontWeight: '700' },
  screen: { flex: 1, backgroundColor: P.canvas },
  winterScreen: { backgroundColor: P.canvas },
  scrollContent: { width: '100%', maxWidth: 720, alignSelf: 'center', paddingBottom: 36, gap: 16 },
  safe: { backgroundColor: P.canvas },
  winterSafe: { backgroundColor: P.canvas },
  topline: { minHeight: 59, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingBottom: 5 },
  brand: { flexShrink: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', gap: 9 },
  brandLogo: { width: 42, height: 42, borderRadius: 21, flexShrink: 0 },
  brandName: { color: P.ink, fontSize: 19, fontWeight: '900', letterSpacing: -0.8 },
  brandCaption: { color: P.orange, fontSize: 7, fontWeight: '900', letterSpacing: 2.0 },
  winterCaption: { color: P.orange },
  winterWhite: { color: P.ink },
  seasonButton: { marginLeft: 'auto', flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 38, paddingHorizontal: 11, borderRadius: 18, borderWidth: 1, borderColor: '#EEDAC6', backgroundColor: P.paper },
  seasonButtonCompact: { paddingHorizontal: 9 },
  seasonButtonWinter: { borderColor: '#A1815D', backgroundColor: '#32584B' },
  seasonText: { color: P.orange, fontWeight: '900', fontSize: 10 },
  bellButton: { width: 41, height: 41, flexShrink: 0, marginLeft: 9, alignItems: 'center', justifyContent: 'center', borderRadius: 15, backgroundColor: P.paper },
  winterBell: { backgroundColor: P.paper },
  winterRibbon: { marginHorizontal: 19, flexDirection: 'row', gap: 8, justifyContent: 'center', alignItems: 'center', paddingTop: 3 },
  winterRibbonText: { flexShrink: 1, textAlign: 'center', color: '#B65A43', fontSize: 9, fontWeight: '900', letterSpacing: 1.2 },
  hero: { overflow: 'hidden', borderRadius: 25, padding: 13, borderWidth: 1, borderColor: '#EED4B9', backgroundColor: '#FFE7C7', ...premiumShadow },
  christmasHero: { borderColor: '#9A7855', backgroundColor: '#285749' },
  snowLayer: { ...StyleSheet.absoluteFill, zIndex: 4, overflow: 'hidden' },
  heroTop: { height: 157, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', position: 'relative' },
  heroCopy: { flex: 1, minWidth: 0, paddingLeft: 4, zIndex: 2 },
  heroEyebrow: { color: '#B95320', fontSize: 8, fontWeight: '900', letterSpacing: 1.3 },
  heroEyebrowWinter: { color: '#F1D3A0' },
  heroTitle: { color: P.ink, fontSize: 23, lineHeight: 30, letterSpacing: -1.05, fontWeight: '900', marginTop: 9 },
  heroTitleCompact: { fontSize: 20, lineHeight: 27 },
  heroTitleWinter: { color: '#FFF6E5' },
  heroRule: { marginTop: 8, width: 34, height: 3, backgroundColor: P.orange },
  heroRuleWinter: { backgroundColor: '#E9B87C' },
  heroSubtitle: { color: '#76533E', marginTop: 7, lineHeight: 17, fontSize: 11, fontWeight: '700' },
  heroSubtitleWinter: { color: '#E9DDCC' },
  heroMascot: { width: 145, height: 153, marginRight: 0, alignSelf: 'flex-end', zIndex: 2 },
  heroMascotCompact: { width: 119, height: 145 },
  truckStage: { height: 135, borderRadius: 17, overflow: 'hidden', zIndex: 2, backgroundColor: '#442D22' },
  heroTruckImage: { flex: 1, justifyContent: 'space-between', padding: 13 },
  heroTruckImageRadius: { borderRadius: 17 },
  heroTruckTint: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(19,16,12,0.29)' },
  heroTruckTintWinter: { backgroundColor: 'rgba(6,29,24,0.48)' },
  truckPhotoFlag: { flexDirection: 'row', gap: 6, alignItems: 'center', alignSelf: 'flex-start', backgroundColor: 'rgba(24,23,22,0.77)', borderRadius: 8, paddingHorizontal: 8, paddingVertical: 5 },
  truckPhotoFlagText: { color: '#FFF8E9', fontSize: 8, letterSpacing: 0.8, fontWeight: '900' },
  truckPhotoBottom: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between' },
  truckPhotoEyebrow: { color: '#FFDBAB', fontSize: 8, letterSpacing: 0.8, fontWeight: '900' },
  truckPhotoTitle: { color: P.paper, marginTop: 5, fontSize: 14, fontWeight: '900', textShadowColor: '#1E160E', textShadowRadius: 7 },
  truckPhotoArrow: { width: 34, height: 34, borderRadius: 11, alignItems: 'center', justifyContent: 'center', backgroundColor: P.paper },
  searchBar: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 9, paddingRight: 18, borderWidth: 1, borderColor: P.border, borderRadius: 19, backgroundColor: P.paper, ...premiumShadow },
  searchBarWinter: { borderColor: '#D2B78F' },
  searchIcon: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 13, backgroundColor: '#FFF0E3' },
  searchIconWinter: { backgroundColor: '#E5ECDC' },
  searchPlaceholder: { flex: 1, color: P.muted, fontSize: 14, fontWeight: '700' },
  categories: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 17, paddingBottom: 4 },
  winterCategories: { paddingTop: 4 },
  category: { width: '19%', alignItems: 'center', gap: 7 },
  categoryIcon: { width: 48, height: 48, borderRadius: 15, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: '#F1DCCB', backgroundColor: P.paper },
  categoryIconSmall: { width: 43, height: 43, borderRadius: 14 },
  categoryWinter: { borderColor: '#EED6BE', backgroundColor: '#FFF3E5' },
  ornament: { borderRadius: 26, borderWidth: 2, borderColor: '#DAB87A', ...premiumShadow },
  ornamentHanger: { alignItems: 'center', height: 20, width: 14, marginBottom: -8 },
  ornamentLoop: { height: 5, width: 10, borderWidth: 1, borderBottomWidth: 0, borderColor: P.gold, borderTopLeftRadius: 6, borderTopRightRadius: 6 },
  ornamentString: { height: 15, width: 1, backgroundColor: P.gold },
  ornamentGlint: { position: 'absolute', top: 2, right: 6, color: '#FFECC6', fontSize: 10 },
  categoryLabel: { color: P.ink, fontSize: 11, fontWeight: '800' },
  categoryLabelWinter: { color: P.ink },
  trukuTip: { minHeight: 103, flexDirection: 'row', alignItems: 'center', paddingRight: 17, paddingLeft: 2, paddingVertical: 8, gap: 5, borderRadius: 20, backgroundColor: '#FFF0DD', borderWidth: 1, borderColor: '#F0D1AF' },
  trukuTipWinter: { backgroundColor: '#FFF0DD', borderColor: '#EACFAE' },
  tipMascot: { height: 86, width: 89 },
  tipCopy: { flex: 1, gap: 5 },
  tipLabel: { color: '#BD572C', fontSize: 8, letterSpacing: 0.8, fontWeight: '900' },
  tipLabelWinter: { color: '#B65A43' },
  tipTitle: { color: P.ink, fontSize: 15, letterSpacing: -0.4, fontWeight: '900' },
  tipSubtitle: { color: P.muted, fontSize: 10, lineHeight: 14 },
  tipSubtitleWinter: { color: P.muted },
  section: { gap: 12 },
  sectionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 3 },
  sectionCopy: { flex: 1 },
  eyebrow: { color: P.orange, fontSize: 9, fontWeight: '900', letterSpacing: 1.0, marginBottom: 5 },
  winterEyebrow: { color: '#B65A43' },
  sectionTitle: { color: P.ink, fontSize: 21, fontWeight: '900', letterSpacing: -0.75 },
  sectionTitleSmall: { fontSize: 18 },
  sectionSubtitle: { color: P.muted, fontSize: 11, marginTop: 4 },
  winterSubtitle: { color: P.muted },
  sectionMascot: { width: 67, height: 71 },
  sectionMapLink: { alignSelf: 'stretch', minHeight: 37, flexDirection: 'row', alignItems: 'center', gap: 7, paddingHorizontal: 12, borderRadius: 11, backgroundColor: P.cream },
  sectionMapLinkText: { color: P.orange, fontWeight: '900', fontSize: 11, flex: 1 },
  sectionMapWinter: { color: P.forest },
  truckGrid: { flexDirection: 'row', gap: 12 },
  publicTruckList: { gap: 12 },
  backendNotice: { color: P.muted, paddingVertical: 18, fontSize: 12, lineHeight: 18, textAlign: 'center' },
  truckCard: { borderRadius: 18, overflow: 'hidden', borderWidth: 1, borderColor: P.border, backgroundColor: P.paper, ...premiumShadow },
  truckPhoto: { height: 142, justifyContent: 'space-between', alignItems: 'flex-start', padding: 10 },
  truckPhotoRounded: { borderTopLeftRadius: 18, borderTopRightRadius: 18 },
  mockPill: { paddingHorizontal: 7, paddingVertical: 4, borderRadius: 6, backgroundColor: 'rgba(42,27,16,0.68)' },
  mockPillText: { color: P.paper, fontSize: 8, fontWeight: '900' },
  distancePill: { flexDirection: 'row', alignItems: 'center', gap: 1, paddingHorizontal: 6, paddingVertical: 4, borderRadius: 7, backgroundColor: 'rgba(42,27,16,0.74)' },
  distanceText: { color: P.paper, fontSize: 10, fontWeight: '900' },
  truckBody: { minHeight: 94, padding: 10, paddingRight: 11, gap: 5 },
  truckName: { color: P.ink, fontSize: 13, fontWeight: '900' },
  truckArea: { color: P.muted, fontSize: 10 },
  truckMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 4 },
  rating: { color: P.orange, fontSize: 10, fontWeight: '900' },
  reviews: { color: P.muted, fontWeight: '600' },
  statusDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: P.sage },
  statusDotClosed: { backgroundColor: '#A59E93' },
  statusText: { color: P.sage, fontSize: 9, fontWeight: '800' },
  statusClosed: { color: P.muted },
  heart: { position: 'absolute', top: 10, right: 10, width: 38, height: 38, alignItems: 'center', justifyContent: 'center', borderRadius: 19, backgroundColor: 'rgba(255,255,255,0.94)' },
  mission: { gap: 12, padding: 16, borderRadius: 22, backgroundColor: '#FFF0DE', borderWidth: 1, borderColor: '#F2D7B6' },
  missionWinter: { backgroundColor: '#FFF0DE', borderColor: '#E6C9A7' },
  missionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  missionEyebrow: { color: '#BF6438', fontSize: 8, letterSpacing: 1, fontWeight: '900' },
  missionEyebrowWinter: { color: '#AF4F36' },
  missionTitle: { color: P.ink, fontSize: 17, fontWeight: '900', marginTop: 4 },
  missionItems: { flexDirection: 'row', gap: 8 },
  missionItem: { flex: 1, alignItems: 'center', paddingVertical: 9, paddingHorizontal: 1, gap: 6, borderRadius: 14, backgroundColor: P.paper },
  missionItemWinter: { backgroundColor: P.paper },
  missionSprite: { width: 69, height: 62 },
  missionItemText: { color: P.ink, fontSize: 9, fontWeight: '900', textAlign: 'center' },
  shortcutPanel: { minHeight: 99, flexDirection: 'row', paddingVertical: 12, borderRadius: 20, borderWidth: 1, borderColor: P.border, backgroundColor: P.paper },
  shortcutPanelWinter: { borderColor: '#C1AA89' },
  shortcut: { width: '25%', alignItems: 'center', justifyContent: 'center', gap: 9 },
  shortcutDivider: { borderRightWidth: 1, borderRightColor: P.border },
  shortcutIcon: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderRadius: 13, backgroundColor: '#FFF1E6' },
  shortcutIconWinter: { backgroundColor: '#FFF1E6' },
  shortcutText: { color: P.ink, fontSize: 10, fontWeight: '800' },
  editorial: { overflow: 'hidden', borderRadius: 22, backgroundColor: P.ink },
  editorialImage: { height: 202, justifyContent: 'flex-end', padding: 18 },
  editorialImageRounded: { borderRadius: 22 },
  editorialOverlay: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(20,14,10,0.51)' },
  editorialEyebrow: { color: '#FFD0A1', fontSize: 9, fontWeight: '900', letterSpacing: 1.7 },
  editorialTitle: { color: P.paper, marginTop: 8, fontSize: 21, lineHeight: 28, fontWeight: '900', letterSpacing: -0.5 },
  editorialMore: { flexDirection: 'row', alignItems: 'center', gap: 5, alignSelf: 'flex-start', marginTop: 13, paddingVertical: 8, paddingHorizontal: 12, borderRadius: 11, backgroundColor: P.paper },
  editorialMoreText: { color: P.ink, fontSize: 11, fontWeight: '900' },
  editorialTruku: { position: 'absolute', right: -5, bottom: -6, width: 113, height: 115 },
  mockNotice: { color: P.muted, paddingVertical: 6, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
