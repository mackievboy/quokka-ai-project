import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation, useRoute } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useMemo, useState } from 'react'
import { Image, Pressable, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { categories, foodTrucks } from '../../api/mockData'
import { trukuAssets } from '../../assets/truku'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { StatusView } from '../../components/StatusView'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumShadow } from '../../styles/theme'

// Warm editorial discovery experience. Filtering remains strictly local/mock.
const P = {
  canvas: '#FFF8F1',
  paper: '#FFFFFF',
  ink: '#322014',
  muted: '#806456',
  orange: premiumColors.accent,
  cream: '#FFDFB7',
  creamLight: '#FFF1DF',
  border: '#F0E0D2',
  sage: premiumColors.sage,
} as const

const categoryIcons: Record<(typeof categories)[number], keyof typeof MaterialCommunityIcons.glyphMap> = {
  전체: 'silverware-fork-knife',
  한식: 'food',
  분식: 'noodles',
  디저트: 'cupcake',
  음료: 'coffee-outline',
}

export function CustomerSearchScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const route = useRoute()
  const { width } = useWindowDimensions()
  const compact = width < 360
  const params = route.params as RootStackParamList['CustomerSearch']
  const initial = categories.find((item) => item === params?.initialCategory) ?? '전체'
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<(typeof categories)[number]>(initial)
  const filtered = useMemo(
    () => foodTrucks.filter((truck) =>
      (category === '전체' || truck.category === category) &&
      [truck.name, truck.category, truck.area, ...truck.menus.map((menu) => menu.name)]
        .join(' ').toLocaleLowerCase('ko-KR').includes(query.trim().toLocaleLowerCase('ko-KR'))
    ),
    [category, query],
  )
  const reset = () => { setQuery(''); setCategory('전체') }
  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      <StatusBar style="dark" />
      <ScrollView keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false} contentContainerStyle={styles.content}>
        <View style={styles.topline}>
          {route.name === 'CustomerSearch' && navigation.canGoBack() ? (
            <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.backButton}>
              <MaterialCommunityIcons name="arrow-left" size={23} color={P.ink} />
            </Pressable>
          ) : null}
          <View style={styles.toplineCopy}><Text style={styles.toplineBrand}>트럭세권</Text><Text style={styles.toplineMini}>DISCOVER YOUR NEXT BITE</Text></View>
          <View style={styles.toplineStamp}><MaterialCommunityIcons name="map-marker-radius" size={19} color={P.orange} /></View>
        </View>

        <View style={[styles.hero, compact && styles.heroCompact]}>
          <View pointerEvents="none" style={styles.heroHalo} />
          <View style={styles.heroWords}>
            <Text style={styles.heroEyebrow}>FIND YOUR TASTE</Text>
            <Text style={[styles.heroTitle, compact && styles.heroTitleCompact]}>오늘은 어떤{'\n'}맛을 만날까?</Text>
            <Text style={[styles.heroDescription, compact && styles.heroDescriptionCompact]}>길 위에서 만나는 작은 행복,{ '\n' }트쿠가 함께 찾아줄게.</Text>
          </View>
          <Image source={trukuAssets.standard.actions.find((asset) => asset.key === 'search')?.source ?? trukuAssets.standard.fullbody} resizeMode="contain" accessibilityLabel="음식을 찾는 공식 트쿠" style={[styles.truku, compact && styles.trukuCompact]} />
          <MaterialCommunityIcons name="star-four-points" size={17} color={P.orange} style={styles.sparkle} />
        </View>

        <View style={styles.searchBox}>
          <View style={styles.searchIcon}><MaterialCommunityIcons name="magnify" size={22} color={P.orange} /></View>
          <TextInput
            accessibilityLabel="푸드트럭과 메뉴 검색어"
            value={query}
            onChangeText={setQuery}
            placeholder="붕어빵, 타코야키, 커피..."
            placeholderTextColor={P.muted}
            returnKeyType="search"
            style={styles.input}
          />
          {query.length ? <Pressable accessibilityRole="button" accessibilityLabel="검색어 지우기" onPress={() => setQuery('')} style={styles.clearButton}><MaterialCommunityIcons name="close-circle" size={19} color={P.muted} /></Pressable> : null}
        </View>

        <View style={styles.filterHead}><Text style={styles.filterTitle}>카테고리</Text><Text style={styles.mockCaption}>DEMO CATALOG</Text></View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filters}>
          {categories.map((item) => (
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ selected: category === item }}
              accessibilityLabel={item + ' 카테고리'}
              key={item}
              onPress={() => setCategory(item)}
              style={[styles.filter, category === item && styles.filterSelected]}
            >
              <MaterialCommunityIcons name={categoryIcons[item]} size={16} color={category === item ? P.paper : P.orange} />
              <Text style={[styles.filterText, category === item && styles.filterTextSelected]}>{item}</Text>
            </Pressable>
          ))}
        </ScrollView>

        <View style={styles.results}>
          <View style={styles.resultHeader}>
            <View style={styles.resultHeadLeft}>
              <Text style={styles.resultEyebrow}>NEAR YOU · MOCK</Text>
              <Text numberOfLines={2} style={[styles.resultTitle, compact && styles.resultTitleCompact]}>{query.trim() ? '찾고 있는 푸드트럭' : '지금 만나볼 푸드트럭'}</Text>
            </View>
            <View style={styles.countPill}><Text style={styles.countText}>{filtered.length}곳</Text></View>
          </View>
          {query.trim() ? <Text style={styles.keyword}>검색어  ·  {query.trim()}</Text> : null}
          <View style={styles.list}>
            {filtered.length ? filtered.map((truck) => (
              <PremiumTruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />
            )) : (
              <StatusView tone="empty" illustration="search" title="검색 결과가 없어요" description="다른 메뉴나 푸드트럭 이름을 입력하거나 카테고리를 바꿔 보세요." actionLabel="전체 다시 보기" onAction={reset} />
            )}
          </View>
        </View>

        <Pressable accessibilityRole="button" accessibilityLabel="지도에서 푸드트럭 찾기" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })} style={styles.mapBanner}>
          <View style={styles.mapBannerIcon}><MaterialCommunityIcons name="map-marker-radius-outline" color={P.orange} size={27} /></View>
          <View style={styles.mapBannerCopy}><Text style={styles.mapBannerTitle}>걸어서 만나는 동네의 맛</Text><Text style={styles.mapBannerDetail}>지도에서 가까운 푸드트럭 둘러보기</Text></View>
          <MaterialCommunityIcons name="arrow-top-right" color={P.ink} size={20} />
        </Pressable>
        <Text style={styles.notice}>매장·메뉴·거리와 영업 정보는 UI 확인을 위한 Mock 데이터예요. 실제 현재 위치나 운영 상태가 아니에요.</Text>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: P.canvas },
  content: { paddingHorizontal: 18, paddingBottom: 40, gap: 17 },
  topline: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: 10 },
  backButton: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: P.paper },
  toplineCopy: { flex: 1 },
  toplineBrand: { color: P.ink, fontSize: 17, fontWeight: '900', letterSpacing: -0.5 },
  toplineMini: { color: P.orange, marginTop: 2, letterSpacing: 1.3, fontSize: 7, fontWeight: '900' },
  toplineStamp: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 14, backgroundColor: '#FFF0E2' },
  hero: { height: 200, borderRadius: 24, overflow: 'hidden', backgroundColor: P.cream, position: 'relative' },
  heroCompact: { height: 184 },
  heroHalo: { position: 'absolute', right: -60, top: -110, width: 330, height: 330, borderRadius: 180, backgroundColor: P.creamLight },
  heroWords: { position: 'absolute', left: 21, top: 23, zIndex: 2, width: '65%' },
  heroEyebrow: { color: '#B65B1B', fontSize: 8, fontWeight: '900', letterSpacing: 1.45 },
  heroTitle: { color: P.ink, marginTop: 10, fontSize: 27, lineHeight: 34, letterSpacing: -1, fontWeight: '900' },
  heroTitleCompact: { fontSize: 23, lineHeight: 29 },
  heroDescription: { color: '#6E4D37', marginTop: 9, fontSize: 11, lineHeight: 17, fontWeight: '700' },
  heroDescriptionCompact: { fontSize: 10, lineHeight: 15 },
  truku: { position: 'absolute', right: -10, bottom: -10, width: 158, height: 184, zIndex: 1 },
  trukuCompact: { width: 126, height: 156, right: -18 },
  sparkle: { position: 'absolute', right: 14, top: 15 },
  searchBox: { minHeight: 62, flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 10, paddingRight: 15, borderWidth: 1, borderColor: P.border, borderRadius: 20, backgroundColor: P.paper, ...premiumShadow },
  searchIcon: { width: 44, height: 44, justifyContent: 'center', alignItems: 'center', borderRadius: 14, backgroundColor: '#FFF1E5' },
  input: { flex: 1, minWidth: 0, fontSize: 14, color: P.ink, fontWeight: '700' },
  clearButton: { width: 36, height: 42, alignItems: 'center', justifyContent: 'center' },
  filterHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  filterTitle: { color: P.ink, fontSize: 14, fontWeight: '900' },
  mockCaption: { color: P.muted, fontSize: 8, fontWeight: '900', letterSpacing: 1 },
  filters: { gap: 7, paddingVertical: 1, paddingRight: 10 },
  filter: { minHeight: 43, flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 13, borderWidth: 1, borderColor: P.border, borderRadius: 22, backgroundColor: P.paper },
  filterSelected: { borderColor: P.ink, backgroundColor: P.ink },
  filterText: { color: P.ink, fontSize: 12, fontWeight: '800' },
  filterTextSelected: { color: P.paper },
  results: { gap: 13, marginTop: 5 },
  resultHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: 8 },
  resultHeadLeft: { flex: 1 },
  resultEyebrow: { color: P.orange, fontSize: 8, fontWeight: '900', letterSpacing: 1.3, marginBottom: 5 },
  resultTitle: { color: P.ink, fontSize: 21, fontWeight: '900', letterSpacing: -0.7 },
  resultTitleCompact: { fontSize: 19 },
  countPill: { paddingHorizontal: 11, paddingVertical: 8, borderRadius: 999, backgroundColor: '#FFE9D7' },
  countText: { color: '#B9570A', fontSize: 11, fontWeight: '900' },
  keyword: { color: P.muted, fontSize: 11 },
  list: { gap: 13 },
  mapBanner: { minHeight: 93, flexDirection: 'row', alignItems: 'center', gap: 12, padding: 15, borderRadius: 21, backgroundColor: '#F8EBDD' },
  mapBannerIcon: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center', borderRadius: 17, backgroundColor: P.paper },
  mapBannerCopy: { minWidth: 0, flex: 1, gap: 5 },
  mapBannerTitle: { color: P.ink, fontSize: 13, fontWeight: '900' },
  mapBannerDetail: { color: P.muted, fontSize: 10 },
  notice: { color: P.muted, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
