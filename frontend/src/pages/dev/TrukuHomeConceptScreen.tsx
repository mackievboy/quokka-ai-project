import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useState } from 'react'
import { Image, ImageBackground, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import type { ImageSourcePropType } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { trukuAssets } from '../../assets/truku'
import type { RootStackParamList } from '../../navigation/types'

const palette = {
  canvas: '#FFF9F1',
  paper: '#FFFFFF',
  ink: '#2B160D',
  muted: '#775C4C',
  accent: '#FF670A',
  accentDeep: '#C64B0A',
  sage: '#51685A',
  line: '#EFD9C5',
  softSage: '#E8EEE8',
  white: '#FFFFFF',
} as const

const conceptTruckPhotos: Record<string, ImageSourcePropType> = {
  'happy-bungeo': require('../../assets/premium/concept-bungeoppang-daylight.png'),
  takoyaki: require('../../assets/premium/concept-takoyaki-daylight.png'),
}

type Point = { x: number; y: number }

const sampleCubic = (start: Point, controlA: Point, controlB: Point, end: Point, count: number) =>
  Array.from({ length: count }, (_, index) => {
    const t = count === 1 ? 1 : index / (count - 1)
    const inverse = 1 - t
    return {
      x: inverse ** 3 * start.x + 3 * inverse ** 2 * t * controlA.x + 3 * inverse * t ** 2 * controlB.x + t ** 3 * end.x,
      y: inverse ** 3 * start.y + 3 * inverse ** 2 * t * controlA.y + 3 * inverse * t ** 2 * controlB.y + t ** 3 * end.y,
    }
  })

const routeDots = [
  ...sampleCubic({ x: 0, y: 12 }, { x: 20, y: 13 }, { x: 25, y: 1 }, { x: 38, y: 4 }, 8),
  ...sampleCubic({ x: 38, y: 4 }, { x: 55, y: 7 }, { x: 52, y: 20 }, { x: 42, y: 14 }, 7).slice(1),
  ...sampleCubic({ x: 42, y: 14 }, { x: 54, y: 11 }, { x: 61, y: 17 }, { x: 72, y: 13 }, 7).slice(1),
]

function CurvedDottedRoute({ scale }: { scale: number }) {
  const dotSize = 2.6 * scale
  return (
    <View pointerEvents="none" style={{ width: 74 * scale, height: 24 * scale }}>
      {routeDots.map((point, index) => (
        <View
          key={`${point.x}-${point.y}-${index}`}
          style={[
            styles.routeDot,
            {
              left: point.x * scale,
              top: point.y * scale,
              width: dotSize,
              height: dotSize,
              borderRadius: dotSize / 2,
            },
          ]}
        />
      ))}
    </View>
  )
}

function ResponsiveTrukuHero({ width }: { width: number }) {
  const scale = Math.min(1.1, Math.max(0.82, width / 390))
  const height = Math.max(170, width * (334 / 625))
  const copyLeft = width * 0.46
  const copyRight = 10 * scale
  const copyWidth = width - copyLeft - copyRight
  const curveWidth = width * 1.51
  const curveHeight = height * 2.26

  return (
    <View style={[styles.hero, { height }]}>
      <View
        pointerEvents="none"
        style={[
          styles.heroIvoryCurve,
          {
            left: -width * 0.256,
            top: -height * 1.25,
            width: curveWidth,
            height: curveHeight,
            borderRadius: curveWidth / 2,
          },
        ]}
      />
      <View pointerEvents="none" style={[styles.heroRule, { top: 23 * scale, right: 10 * scale, width: 34 * scale }]} />

      <View style={[styles.heroCopy, { top: 21 * scale, left: copyLeft, width: copyWidth }]}>
        <Text maxFontSizeMultiplier={1.2} style={[styles.eyebrow, { fontSize: 7.5 * scale, letterSpacing: 1.55 * scale }]}>NEARBY FOOD DISCOVERY</Text>
        <View style={{ marginTop: 8 * scale }}>
          <Text maxFontSizeMultiplier={1.2} style={[styles.heroTitle, { fontSize: 29 * scale, lineHeight: 32 * scale }]}>가까운 곳에,</Text>
          <View style={styles.heroTitleAccentRow}>
            <Text maxFontSizeMultiplier={1.2} style={[styles.heroTitle, { fontSize: 29 * scale, lineHeight: 32 * scale }]}>맛있는 즐거움.</Text>
            <View pointerEvents="none" style={[styles.titleUnderline, { width: 66 * scale, height: 5 * scale, bottom: -scale }]} />
          </View>
        </View>
        <Text maxFontSizeMultiplier={1.2} style={[styles.heroDescription, { marginTop: 7 * scale, fontSize: 13 * scale, lineHeight: 17 * scale }]}>지금 내 주변 푸드트럭을{`\n`}발견해 보세요.</Text>
        <View pointerEvents="none" style={[styles.heroJourney, { marginTop: 5 * scale, paddingLeft: copyWidth * 0.37 }]}>
          <MaterialCommunityIcons color={palette.accent} name="map-marker" size={24 * scale} />
          <CurvedDottedRoute scale={scale} />
          <MaterialCommunityIcons color={palette.accent} name="truck-outline" size={27 * scale} />
        </View>
      </View>

      <View pointerEvents="none" style={[styles.trukuBurst, { left: 13 * scale, top: 66 * scale, width: 24 * scale, height: 40 * scale }]}>
        <View style={[styles.burstRay, styles.burstRayTop, { width: 13 * scale, height: 5 * scale }]} />
        <View style={[styles.burstRay, styles.burstRayMiddle, { width: 13 * scale, height: 5 * scale }]} />
        <View style={[styles.burstRay, styles.burstRayBottom, { width: 13 * scale, height: 5 * scale }]} />
      </View>
      <Image
        accessibilityLabel="초록 앞치마를 입고 엄지손가락을 든 공식 트쿠"
        resizeMode="contain"
        source={trukuAssets.standard.fullbody}
        style={[styles.truku, { left: 3 * scale, bottom: 0, width: 185 * scale, height: 218 * scale }]}
      />
    </View>
  )
}

export function TrukuHomeConceptScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width } = useWindowDimensions()
  const [favorites, setFavorites] = useState(() => new Set(['happy-bungeo']))

  const toggleFavorite = (truckId: string) => {
    setFavorites((current) => {
      const next = new Set(current)
      if (next.has(truckId)) next.delete(truckId)
      else next.add(truckId)
      return next
    })
  }

  return (
    <View style={styles.screen}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={styles.scrollContent} showsVerticalScrollIndicator={false}>
        <ResponsiveTrukuHero width={width} />

        <View style={styles.searchSection}>
          <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 검색 화면 열기" onPress={() => navigation.navigate('CustomerSearch')} style={styles.searchBar}>
            <MaterialCommunityIcons color={palette.ink} name="magnify" size={22} />
            <Text style={styles.searchText}>푸드트럭, 메뉴를 검색해 보세요</Text>
            <View style={styles.searchAction}><MaterialCommunityIcons color={palette.ink} name="arrow-right" size={19} /></View>
          </Pressable>
        </View>

        <View style={styles.content}>
          <View style={styles.contextRow}>
            <View><Text style={styles.contextEyebrow}>NEAR 성수동 · MOCK</Text><Text style={styles.sectionTitle}>지금 가까운 푸드트럭</Text></View>
            <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })} style={styles.mapLink}>
              <Text style={styles.mapLinkText}>지도 보기</Text><MaterialCommunityIcons color={palette.accent} name="arrow-top-right" size={15} />
            </Pressable>
          </View>

          <View style={styles.truckGrid}>
            {foodTrucks.slice(0, 2).map((truck) => {
              const liked = favorites.has(truck.id)
              return (
                <View key={truck.id} style={styles.truckCard}>
                  <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 시안 카드`} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })}>
                    <ImageBackground resizeMode="cover" source={conceptTruckPhotos[truck.id] ?? premiumPhotography.truck(truck.id)} style={styles.truckPhoto} imageStyle={styles.truckPhotoImage}>
                      <View style={styles.photoShade} />
                      <Text style={styles.mockLabel}>CONCEPT · MOCK</Text>
                      <Text style={styles.distance}>{truck.distance}</Text>
                    </ImageBackground>
                    <View style={styles.truckBody}>
                      <Text numberOfLines={1} style={styles.truckName}>{truck.name}</Text>
                      <Text numberOfLines={1} style={styles.truckArea}>{truck.area}</Text>
                      <View style={styles.truckMeta}>
                        <Text style={styles.rating}>★ {truck.rating} <Text style={styles.review}>({truck.reviewCount})</Text></Text>
                        <View style={[styles.openDot, !truck.open && styles.closedDot]} />
                        <Text style={[styles.openText, !truck.open && styles.closedText]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
                      </View>
                    </View>
                  </Pressable>
                  <Pressable accessibilityRole="button" accessibilityLabel={liked ? `${truck.name} 시안 찜 해제` : `${truck.name} 시안 찜하기`} onPress={() => toggleFavorite(truck.id)} style={styles.favoriteButton}>
                    <MaterialCommunityIcons color={liked ? palette.accent : palette.ink} name={liked ? 'heart' : 'heart-outline'} size={21} />
                  </Pressable>
                </View>
              )
            })}
          </View>

          <View style={styles.shortcutPanel}>
            <Pressable accessibilityRole="button" accessibilityLabel="메뉴 둘러보기" onPress={() => navigation.navigate('CustomerSearch')} style={styles.shortcutItem}>
              <View style={styles.shortcutIcon}><MaterialCommunityIcons color={palette.accent} name="silverware-fork-knife" size={25} /></View>
              <Text style={styles.shortcutLabel}>메뉴 둘러보기</Text>
            </Pressable>
            <View style={styles.shortcutDivider} />
            <Pressable accessibilityRole="button" accessibilityLabel="내 주변 푸드트럭 찾기" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })} style={styles.shortcutItem}>
              <View style={styles.shortcutIcon}><MaterialCommunityIcons color={palette.accent} name="map-marker" size={28} /></View>
              <Text style={styles.shortcutLabel}>내 주변 찾기</Text>
            </Pressable>
            <View style={styles.shortcutDivider} />
            <Pressable accessibilityRole="button" accessibilityLabel="찜한 푸드트럭 열기" onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })} style={styles.shortcutItem}>
              <View style={styles.shortcutIcon}><MaterialCommunityIcons color={palette.accent} name="heart" size={27} /></View>
              <Text style={styles.shortcutLabel}>찜한 푸드트럭</Text>
            </Pressable>
            <View style={styles.shortcutDivider} />
            <Pressable accessibilityRole="button" accessibilityLabel="추천 메뉴 시안" onPress={() => navigation.navigate('CustomerSearch')} style={styles.shortcutItem}>
              <View style={styles.shortcutIcon}><MaterialCommunityIcons color={palette.accent} name="chart-bar" size={27} /></View>
              <Text style={styles.shortcutLabel}>추천 메뉴</Text>
              <Text style={styles.shortcutMock}>MOCK</Text>
            </Pressable>
          </View>

          <Text style={styles.mockNotice}>이 화면의 매장·사진·추천 정보는 디자인 검수용 Mock이며 실제 연동 상태를 의미하지 않습니다.</Text>
        </View>
      </ScrollView>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: palette.canvas },
  scrollContent: { paddingBottom: 24 },
  hero: { position: 'relative', width: '100%', overflow: 'hidden', backgroundColor: '#FFE1B4' },
  heroIvoryCurve: { position: 'absolute', backgroundColor: '#FFF8EE', transform: [{ rotate: '2deg' }] },
  heroRule: { position: 'absolute', height: 2, backgroundColor: palette.accent },
  heroCopy: { position: 'absolute', zIndex: 3 },
  eyebrow: { color: palette.accent, fontWeight: '900' },
  heroTitleAccentRow: { position: 'relative', alignSelf: 'flex-start' },
  heroTitle: { color: palette.ink, fontWeight: '900', letterSpacing: -1.4 },
  titleUnderline: { position: 'absolute', left: 1, borderRadius: 999, backgroundColor: palette.accent, transform: [{ rotate: '-4deg' }], zIndex: -1 },
  heroDescription: { color: palette.muted, fontWeight: '700' },
  heroJourney: { flexDirection: 'row', alignItems: 'center' },
  routeDot: { position: 'absolute', backgroundColor: palette.accent },
  trukuBurst: { position: 'absolute', zIndex: 3 },
  burstRay: { position: 'absolute', borderRadius: 999, backgroundColor: palette.accent },
  burstRayTop: { left: 8, top: 1, transform: [{ rotate: '56deg' }] },
  burstRayMiddle: { left: 0, top: 15, transform: [{ rotate: '18deg' }] },
  burstRayBottom: { left: 6, top: 29, transform: [{ rotate: '-24deg' }] },
  truku: { position: 'absolute', zIndex: 2 },
  topline: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 9 },
  brandIcon: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 13, backgroundColor: palette.accent },
  brandName: { color: palette.ink, fontSize: 19, fontWeight: '900', letterSpacing: -0.7 },
  brandCaption: { color: palette.muted, marginTop: 1, fontSize: 7, fontWeight: '900', letterSpacing: 1.8 },
  conceptBadge: { paddingHorizontal: 12, paddingVertical: 7, borderWidth: 1.5, borderColor: '#D9BFA8', borderRadius: 999, backgroundColor: 'rgba(255,255,255,0.36)' },
  conceptBadgeText: { color: palette.ink, fontSize: 7, fontWeight: '900', letterSpacing: 1.4 },
  searchSection: { paddingHorizontal: 18, paddingTop: 12, backgroundColor: palette.canvas },
  searchBar: { minHeight: 58, flexDirection: 'row', alignItems: 'center', gap: 11, paddingLeft: 18, paddingRight: 7, borderWidth: 1, borderColor: '#F3E2D3', borderRadius: 22, backgroundColor: palette.white, shadowColor: '#A36A3D', shadowOffset: { width: 0, height: 7 }, shadowOpacity: 0.14, shadowRadius: 17, elevation: 5 },
  searchText: { flex: 1, color: palette.muted, fontSize: 13, fontWeight: '700' },
  searchAction: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 16, backgroundColor: '#FFE2C8' },
  content: { gap: 17, paddingTop: 20 },
  contextRow: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', paddingHorizontal: 18, gap: 12 },
  contextEyebrow: { color: palette.accent, marginBottom: 5, fontSize: 8, fontWeight: '900', letterSpacing: 1.35 },
  sectionTitle: { color: palette.ink, fontSize: 22, fontWeight: '900', letterSpacing: -0.9 },
  mapLink: { minHeight: 40, flexDirection: 'row', alignItems: 'center', gap: 3 },
  mapLinkText: { color: palette.accent, fontSize: 11, fontWeight: '900' },
  truckGrid: { flexDirection: 'row', gap: 11, paddingHorizontal: 14 },
  truckCard: { flex: 1, minWidth: 0, overflow: 'hidden', borderRadius: 19, backgroundColor: palette.paper, shadowColor: '#6C3A1E', shadowOffset: { width: 0, height: 8 }, shadowOpacity: 0.10, shadowRadius: 16, elevation: 3 },
  truckPhoto: { height: 142, overflow: 'hidden', backgroundColor: '#F6E4CF' },
  truckPhotoImage: { width: '100%', height: '100%' },
  photoShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(255,248,236,0.02)' },
  mockLabel: { position: 'absolute', top: 10, left: 10, color: palette.ink, paddingHorizontal: 7, paddingVertical: 4, borderRadius: 999, backgroundColor: 'rgba(255,250,242,0.88)', fontSize: 7, fontWeight: '900', letterSpacing: 0.7, overflow: 'hidden' },
  distance: { position: 'absolute', left: 13, bottom: 11, color: palette.white, fontSize: 11, fontWeight: '900', textShadowColor: '#000', textShadowRadius: 8 },
  truckBody: { gap: 5, minHeight: 100, padding: 12 },
  truckName: { color: palette.ink, fontSize: 14, fontWeight: '900', letterSpacing: -0.45 },
  truckArea: { color: palette.muted, paddingRight: 32, fontSize: 10 },
  truckMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 4, paddingRight: 32 },
  rating: { color: palette.accent, fontSize: 10, fontWeight: '900' },
  review: { color: palette.muted, fontWeight: '600' },
  openDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: palette.sage },
  closedDot: { backgroundColor: '#A7A29C' },
  openText: { color: palette.sage, fontSize: 10, fontWeight: '800' },
  closedText: { color: palette.muted },
  favoriteButton: { position: 'absolute', right: 9, bottom: 46, width: 36, height: 36, alignItems: 'center', justifyContent: 'center', borderRadius: 18, backgroundColor: '#FFF3E7' },
  shortcutPanel: { minHeight: 126, flexDirection: 'row', alignItems: 'stretch', marginHorizontal: 14, marginTop: 3, paddingVertical: 15, paddingHorizontal: 5, borderRadius: 24, backgroundColor: 'rgba(255,255,255,0.94)', shadowColor: '#7A492D', shadowOffset: { width: 0, height: 8 }, shadowOpacity: 0.09, shadowRadius: 18, elevation: 3 },
  shortcutItem: { flex: 1, minWidth: 0, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 3 },
  shortcutIcon: { width: 45, height: 45, alignItems: 'center', justifyContent: 'center', borderRadius: 15, backgroundColor: '#FFF0E1' },
  shortcutLabel: { color: palette.ink, marginTop: 8, fontSize: 10, lineHeight: 14, fontWeight: '900', textAlign: 'center' },
  shortcutMock: { color: palette.accent, marginTop: 2, fontSize: 6, fontWeight: '900', letterSpacing: 0.8 },
  shortcutDivider: { width: 1, height: 64, alignSelf: 'center', backgroundColor: '#EAD9CA' },
  mockNotice: { color: palette.muted, marginHorizontal: 24, fontSize: 9, lineHeight: 14, textAlign: 'center' },
  editorialHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', paddingHorizontal: 20 },
  editorialIndex: { color: palette.muted, fontSize: 9, fontWeight: '800', letterSpacing: 0.8 },
  menuFeature: { marginHorizontal: 20, overflow: 'hidden', borderRadius: 22, backgroundColor: palette.ink },
  menuPhoto: { height: 224, justifyContent: 'flex-end', padding: 16 },
  menuPhotoImage: { width: '100%', height: '100%' },
  menuPhotoShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(12,9,7,0.1)' },
  menuPhotoLabel: { alignSelf: 'flex-start', color: palette.white, paddingHorizontal: 8, paddingVertical: 5, borderRadius: 999, backgroundColor: 'rgba(19,16,13,0.7)', fontSize: 7, fontWeight: '900', letterSpacing: 1 },
  menuCopy: { padding: 18, backgroundColor: palette.paper },
  menuCategory: { alignSelf: 'flex-start', paddingHorizontal: 8, paddingVertical: 5, borderRadius: 999, backgroundColor: '#F0E6DC' },
  menuCategoryText: { color: palette.accentDeep, fontSize: 9, fontWeight: '900' },
  menuName: { color: palette.ink, marginTop: 10, fontSize: 21, fontWeight: '900', letterSpacing: -0.7 },
  menuDescription: { color: palette.muted, marginTop: 7, fontSize: 11, lineHeight: 17 },
  menuFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 17 },
  menuPrice: { color: palette.ink, fontSize: 18, fontWeight: '900' },
  detailButton: { minHeight: 42, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 14, borderRadius: 14, backgroundColor: palette.ink },
  detailButtonText: { color: palette.white, fontSize: 11, fontWeight: '900' },
  boundaryNotice: { flexDirection: 'row', gap: 11, marginHorizontal: 20, padding: 16, borderRadius: 18, backgroundColor: '#E4EAE4' },
  boundaryCopy: { flex: 1 },
  boundaryTitle: { color: palette.sage, fontSize: 12, fontWeight: '900' },
  boundaryText: { color: palette.muted, marginTop: 4, fontSize: 10, lineHeight: 16 },
})
