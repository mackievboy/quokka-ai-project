import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { ImageBackground, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import type { FoodTruck } from '../../api/models'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumShadow, premiumSpacing } from '../../styles/theme'

const categories = [['전체', 'silverware-fork-knife'], ['한식', 'hamburger'], ['분식', 'noodles'], ['디저트', 'cupcake'], ['음료', 'coffee-outline']] as const
const quickActions = [['메뉴 둘러보기', 'silverware-fork-knife', 'search'], ['내 주변 찾기', 'map-marker-radius-outline', 'map'], ['찜한 푸드트럭', 'heart-outline', 'favorite'], ['이용 가이드', 'book-open-page-variant-outline', 'guide']] as const

function HomeFeaturedCard({ compact, onPress, truck }: { compact: boolean; onPress: () => void; truck: FoodTruck }) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const liked = favoriteIds.has(truck.id)
  return <View style={[styles.featureCard, compact && styles.featureCardCompact]}>
    <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 상세 보기`} onPress={onPress}>
      <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={[styles.featureMedia, compact && styles.featureMediaCompact]} imageStyle={styles.featurePhoto}>
        <View style={styles.mockBadge}><Text style={styles.mockBadgeText}>MOCK</Text></View><Text style={styles.distanceOverlay}>{truck.distance}</Text>
      </ImageBackground>
      <View style={styles.featureBody}><Text numberOfLines={1} style={styles.featureName}>{truck.name}</Text><View style={styles.featureMeta}><Text style={styles.featureRating}>★ {truck.rating} <Text style={styles.featureReview}>({truck.reviewCount})</Text></Text><Text style={styles.featureStatus}>{truck.open ? '영업 중' : '영업 종료'}</Text></View></View>
    </Pressable>
    <Pressable accessibilityRole="button" accessibilityLabel={liked ? `${truck.name} 찜 해제` : `${truck.name} 찜하기`} hitSlop={8} onPress={() => toggleFavorite(truck.id)} style={styles.featureFavorite}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={21} color={liked ? premiumColors.accent : premiumColors.ink} /></Pressable>
  </View>
}

export function CustomerHomeScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width } = useWindowDimensions()
  const compact = width < 360
  const heroHeight = compact ? 366 : width >= 430 ? 400 : 382
  const trukuSize = compact ? 108 : width >= 430 ? 132 : 124
  const openQuickAction = (action: string) => {
    if (action === 'map') navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })
    else if (action === 'favorite') navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })
    else if (action === 'guide') navigation.navigate('CustomerInfo', { page: 'guide' })
    else navigation.navigate('CustomerSearch')
  }
  return <View style={styles.screen}>
    <StatusBar style="light" />
    <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
      <ImageBackground source={premiumPhotography.hero} resizeMode="cover" style={[styles.hero, { height: heroHeight }]} imageStyle={styles.heroImage}>
        <View style={styles.heroShade} />
        <SafeAreaView edges={['top', 'left', 'right']} style={styles.heroSafe}>
          <View style={styles.topline}><View style={styles.brand}><MaterialCommunityIcons name="truck" size={26} color={premiumColors.accent} /><Text style={styles.brandText}>트럭세권</Text></View><Pressable accessibilityRole="button" accessibilityLabel="알림" style={styles.heroIconButton} onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })}><MaterialCommunityIcons name="bell-outline" size={23} color={premiumColors.white} /></Pressable></View>
          <View style={[styles.heroCopy, compact && styles.heroCopyCompact]}><Text style={[styles.heroTitle, compact && styles.heroTitleCompact]}>지금, 우리 동네{`\n`}푸드트럭을 만나보세요!</Text><Text style={styles.heroSubtitle}>거리에서 만나는 특별한 맛</Text></View>
          <TrukuIllustration mood="hello" size={trukuSize} style={[styles.heroTruku, compact && styles.heroTrukuCompact]} />
          <View style={styles.photoBadge}><Text style={styles.photoBadgeText}>PHOTO · MOCK CONTENT</Text></View>
          <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭과 메뉴 검색" style={styles.searchBar} onPress={() => navigation.navigate('CustomerSearch')}><MaterialCommunityIcons name="magnify" size={22} color={premiumColors.ink} /><Text style={styles.searchText}>음식, 메뉴, 매장 검색</Text><MaterialCommunityIcons name="arrow-right" size={20} color={premiumColors.ink} /></Pressable>
        </SafeAreaView>
      </ImageBackground>
      <View style={[styles.categoryPanel, compact && styles.categoryPanelCompact]}>{categories.map(([label, icon]) => <Pressable accessibilityRole="button" accessibilityLabel={`${label} 카테고리 검색`} key={label} onPress={() => navigation.navigate('CustomerSearch', { initialCategory: label })} style={[styles.category, compact && styles.categoryCompact]}><View style={[styles.categoryIcon, compact && styles.categoryIconCompact]}><MaterialCommunityIcons name={icon} size={compact ? 19 : 21} color={premiumColors.accent} /></View><Text style={styles.categoryText}>{label}</Text></Pressable>)}</View>
      <View style={styles.content}>
        <View style={styles.sectionHeader}><View style={styles.sectionTitleLine}><Text style={styles.sectionTitle}>지금 가장 인기 있는 푸드트럭</Text><MaterialCommunityIcons name="fire" size={17} color={premiumColors.accent} /></View><Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerSearch')}><Text style={styles.more}>전체 보기 ›</Text></Pressable></View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.truckRow}>{foodTrucks.map((truck) => <HomeFeaturedCard compact={compact} key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />)}</ScrollView>
        <View style={styles.quickPanel}>{quickActions.map(([label, icon, action], index) => <Pressable accessibilityRole="button" key={label} onPress={() => openQuickAction(action)} style={[styles.quickAction, index < quickActions.length - 1 && styles.quickDivider]}><View style={styles.quickIcon}><MaterialCommunityIcons name={icon} size={24} color={premiumColors.accent} /></View><Text style={styles.quickLabel}>{label}</Text></Pressable>)}</View>
        <Text style={styles.mockNotice}>매장·메뉴·영업 정보와 사진은 UI 검증용 Mock입니다.</Text>
      </View>
    </ScrollView>
  </View>
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: premiumColors.canvas }, scrollContent: { paddingBottom: premiumSpacing.xxl }, hero: { backgroundColor: '#2A160D' }, heroImage: { width: '100%', height: '100%' }, heroShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(26,17,12,0.12)' }, heroSafe: { flex: 1, paddingHorizontal: premiumSpacing.lg },
  topline: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }, brand: { flexDirection: 'row', alignItems: 'center', gap: 8 }, brandText: { color: premiumColors.white, fontSize: 20, fontWeight: '900', letterSpacing: -0.6 }, heroIconButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' }, heroCopy: { position: 'absolute', top: 118, left: premiumSpacing.lg, width: 238 }, heroCopyCompact: { top: 114, width: 188 }, heroTitle: { color: premiumColors.white, fontSize: 27, lineHeight: 34, fontWeight: '900', letterSpacing: -1.15, textShadowColor: 'rgba(0,0,0,0.72)', textShadowOffset: { width: 0, height: 2 }, textShadowRadius: 8 }, heroTitleCompact: { fontSize: 22, lineHeight: 28, letterSpacing: -0.8 }, heroSubtitle: { color: 'rgba(255,255,255,0.96)', marginTop: 7, fontSize: 12, fontWeight: '700', textShadowColor: 'rgba(0,0,0,0.68)', textShadowRadius: 5 }, heroTruku: { position: 'absolute', right: -2, bottom: 72 }, heroTrukuCompact: { right: -7, bottom: 68 }, photoBadge: { position: 'absolute', left: premiumSpacing.lg, bottom: 112, paddingHorizontal: 8, paddingVertical: 4, borderRadius: 999, backgroundColor: 'rgba(53,36,27,0.68)' }, photoBadgeText: { color: premiumColors.white, fontSize: 7, fontWeight: '900', letterSpacing: 1 }, searchBar: { position: 'absolute', left: premiumSpacing.lg, right: premiumSpacing.lg, bottom: 20, minHeight: 54, flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 17, borderRadius: 16, backgroundColor: 'rgba(255,255,255,0.98)', ...premiumShadow }, searchText: { flex: 1, color: premiumColors.inkMuted, fontSize: 14, fontWeight: '700' },
  categoryPanel: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: premiumSpacing.lg, paddingTop: 14, paddingBottom: 16, borderBottomLeftRadius: 24, borderBottomRightRadius: 24, backgroundColor: premiumColors.paper, ...premiumShadow }, categoryPanelCompact: { paddingHorizontal: 10 }, category: { width: 58, alignItems: 'center', gap: 6 }, categoryCompact: { width: 52 }, categoryIcon: { width: 46, height: 46, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 15, backgroundColor: '#FFF9F3' }, categoryIconCompact: { width: 42, height: 42, borderRadius: 14 }, categoryText: { color: premiumColors.ink, fontSize: 10, fontWeight: '800' }, content: { paddingTop: premiumSpacing.lg, gap: premiumSpacing.lg }, sectionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: premiumSpacing.lg, gap: premiumSpacing.md }, sectionTitleLine: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 5 }, sectionTitle: { flexShrink: 1, color: premiumColors.ink, fontSize: 18, fontWeight: '900', letterSpacing: -0.65 }, more: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '800' }, truckRow: { paddingHorizontal: premiumSpacing.lg, paddingBottom: 4, gap: 10 },
  featureCard: { width: 168, overflow: 'hidden', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 17, backgroundColor: premiumColors.paper, ...premiumShadow }, featureCardCompact: { width: 154 }, featureMedia: { height: 142, overflow: 'hidden', backgroundColor: premiumColors.borderSoft }, featureMediaCompact: { height: 130 }, featurePhoto: { width: '100%', height: '100%', borderTopLeftRadius: 17, borderTopRightRadius: 17 }, mockBadge: { position: 'absolute', top: 9, left: 9, paddingHorizontal: 7, paddingVertical: 4, borderRadius: 999, backgroundColor: 'rgba(53,36,27,0.74)' }, mockBadgeText: { color: premiumColors.white, fontSize: 7, fontWeight: '900', letterSpacing: 0.9 }, distanceOverlay: { position: 'absolute', left: 11, bottom: 9, color: premiumColors.white, fontSize: 11, fontWeight: '900', textShadowColor: '#000', textShadowOffset: { width: 0, height: 1 }, textShadowRadius: 7 }, featureBody: { minHeight: 76, justifyContent: 'center', gap: 7, paddingHorizontal: 12, paddingVertical: 10, paddingRight: 38 }, featureName: { color: premiumColors.ink, fontSize: 14, fontWeight: '900', letterSpacing: -0.45 }, featureMeta: { flexDirection: 'row', alignItems: 'center', gap: 6 }, featureRating: { color: premiumColors.accent, fontSize: 11, fontWeight: '900' }, featureReview: { color: premiumColors.inkMuted, fontWeight: '600' }, featureStatus: { color: premiumColors.sage, fontSize: 10, fontWeight: '900' }, featureFavorite: { position: 'absolute', right: 7, bottom: 18, width: 36, height: 36, alignItems: 'center', justifyContent: 'center', borderRadius: 18, backgroundColor: '#FFF3E7' },
  quickPanel: { flexDirection: 'row', marginHorizontal: premiumSpacing.lg, paddingVertical: 16, borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 20, backgroundColor: premiumColors.paper, ...premiumShadow }, quickAction: { flex: 1, alignItems: 'center', gap: 8, paddingHorizontal: 5 }, quickDivider: { borderRightWidth: 1, borderRightColor: premiumColors.borderSoft }, quickIcon: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: '#FFF0E2' }, quickLabel: { color: premiumColors.ink, fontSize: 10, lineHeight: 14, fontWeight: '800', textAlign: 'center' }, mockNotice: { color: premiumColors.inkMuted, paddingHorizontal: premiumSpacing.lg, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
