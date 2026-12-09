import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useState } from 'react'
import { Alert, Image, ImageBackground, Linking, Pressable, ScrollView, Share, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumShadow } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'TruckDetail'>
type DetailTab = 'menu' | 'info'
const P = {
  canvas: '#FFF8F1',
  paper: '#FFFFFF',
  ink: '#322014',
  muted: '#806456',
  orange: premiumColors.accent,
  green: premiumColors.sage,
  line: '#F0E0D2',
  paleOrange: '#FFF0E2',
} as const

export function TruckDetailScreen({ navigation, route }: Props) {
  const truck = foodTrucks.find((item) => item.id === route.params.truckId)
  const { favoriteIds, toggleFavorite } = useAppState()
  const [tab, setTab] = useState<DetailTab>('menu')
  const { width } = useWindowDimensions()
  const compact = width < 360

  if (!truck) {
    return <AppScreen title="푸드트럭 상세">
      <StatusView tone="error" title="푸드트럭을 찾을 수 없어요" description="잘못된 링크이거나 삭제된 푸드트럭입니다. 다른 푸드트럭으로 대신 표시하지 않습니다." actionLabel="목록으로" onAction={() => navigation.replace('CustomerSearch')} />
    </AppScreen>
  }

  const liked = favoriteIds.has(truck.id)
  const openDirections = async () => {
    const url = 'geo:0,0?q=' + encodeURIComponent(truck.area)
    if (await Linking.canOpenURL(url)) await Linking.openURL(url)
    else Alert.alert('지도 앱을 열 수 없어요', '주소를 복사해 외부 지도에서 검색해 주세요.')
  }

  return <View style={styles.screen}>
    <StatusBar style="light" />
    <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
      <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={[styles.hero, compact && styles.heroCompact]} imageStyle={styles.heroPhoto}>
        <View pointerEvents="none" style={styles.photoOverlay} />
        <SafeAreaView edges={['top', 'left', 'right']} style={styles.header}>
          <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.photoButton}>
            <MaterialCommunityIcons name="arrow-left" size={23} color={P.paper} />
          </Pressable>
          <View style={styles.headerActions}>
            <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(truck.id)} style={styles.photoButton}>
              <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={22} color={liked ? '#FFD3B0' : P.paper} />
            </Pressable>
            <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 공유" onPress={() => void Share.share({ message: truck.name + '\nquokkafoodtruck://trucks/' + truck.id })} style={styles.photoButton}>
              <MaterialCommunityIcons name="share-variant-outline" size={21} color={P.paper} />
            </Pressable>
          </View>
        </SafeAreaView>

        <View style={styles.photoBottom}>
          <View style={styles.photoEyebrow}><MaterialCommunityIcons name="camera-outline" size={13} color={P.paper} /><Text style={styles.photoEyebrowText}>MENU PHOTO · MOCK</Text></View>
          <Text style={styles.photoBottomTitle}>길 위에서 만나는,{'\n'}맛있는 순간.</Text>
        </View>
      </ImageBackground>

      <View style={styles.sheet}>
        <View style={styles.categoryLine}>
          <View style={styles.categoryPill}><Text style={styles.categoryText}>{truck.category}  ·  FOOD TRUCK</Text></View>
          <Text style={styles.photoCount}>01 / 01</Text>
        </View>
        <View style={styles.titleRow}>
          <View style={styles.titleCopy}>
            <Text style={[styles.title, compact && styles.titleCompact]}>{truck.name}</Text>
            <View style={styles.ratingRow}>
              <MaterialCommunityIcons name="star" size={16} color={P.orange} />
              <Text style={styles.rating}>{truck.rating.toFixed(1)}</Text>
              <Text style={styles.review}>리뷰 {truck.reviewCount} · MOCK</Text>
            </View>
          </View>
          <View style={[styles.statusPill, !truck.open && styles.statusClosedPill]}>
            <View style={[styles.statusDot, !truck.open && styles.statusClosedDot]} />
            <Text style={[styles.statusLabel, !truck.open && styles.statusClosedLabel]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
          </View>
        </View>
        <Text style={styles.description}>{truck.description}</Text>

        <View style={styles.factPanel}>
          <View style={styles.fact}>
            <View style={styles.factIcon}><MaterialCommunityIcons name="map-marker-radius-outline" size={21} color={P.orange} /></View>
            <View style={styles.factCopy}><Text style={styles.factLabel}>푸드트럭 위치 · MOCK</Text><Text style={styles.factValue} numberOfLines={2}>{truck.area}</Text></View>
          </View>
          <View style={styles.factDivider} />
          <View style={styles.fact}>
            <View style={styles.factIcon}><MaterialCommunityIcons name="walk" size={21} color={P.orange} /></View>
            <View style={styles.factCopy}><Text style={styles.factLabel}>표시된 거리 · MOCK</Text><Text style={styles.factValue}>{truck.distance}</Text></View>
          </View>
        </View>

        <View style={styles.tabs}>
          <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'menu' }} accessibilityLabel="메뉴 보기" onPress={() => setTab('menu')} style={[styles.tab, tab === 'menu' && styles.tabActive]}>
            <Text style={[styles.tabText, tab === 'menu' && styles.tabTextActive]}>대표 메뉴</Text>
            {tab === 'menu' ? <View style={styles.tabUnderline} /> : null}
          </Pressable>
          <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'info' }} accessibilityLabel="매장 정보 보기" onPress={() => setTab('info')} style={[styles.tab, tab === 'info' && styles.tabActive]}>
            <Text style={[styles.tabText, tab === 'info' && styles.tabTextActive]}>매장 정보</Text>
            {tab === 'info' ? <View style={styles.tabUnderline} /> : null}
          </Pressable>
        </View>

        {tab === 'menu' ? (
          <View style={styles.menuContent}>
            <View style={styles.menuHead}><Text style={styles.menuEyebrow}>TASTY PICKS</Text><Text style={styles.menuCount}>{truck.menus.length}개 메뉴 · MOCK</Text></View>
            {truck.menus.map((menu) => (
              <View key={menu.id} style={styles.menuCard}>
                <Image source={premiumPhotography.menu(menu.id)} resizeMode="cover" style={styles.menuPhoto} accessibilityLabel={menu.name + ' 예시 사진'} />
                <View style={styles.menuCopy}>
                  <Text numberOfLines={2} style={styles.menuName}>{menu.name}</Text>
                  <Text style={styles.menuSub}>사진은 UI 확인용 예시</Text>
                  <Text style={styles.menuPrice}>{menu.price.toLocaleString()}원</Text>
                </View>
              </View>
            ))}
            {!truck.menus.length ? <Text style={styles.noMenu}>등록된 메뉴가 없어요.</Text> : null}
          </View>
        ) : (
          <View style={styles.infoPanel}>
            <View style={styles.infoRow}><View style={styles.infoIcon}><MaterialCommunityIcons name="map-marker-outline" size={21} color={P.orange} /></View><View style={styles.infoCopy}><Text style={styles.infoLabel}>표시된 위치 · MOCK</Text><Text style={styles.infoValue}>{truck.area}</Text></View></View>
            <View style={styles.infoRow}><View style={styles.infoIcon}><MaterialCommunityIcons name="clock-outline" size={21} color={P.orange} /></View><View style={styles.infoCopy}><Text style={styles.infoLabel}>영업 일정</Text><Text style={styles.infoValue}>현재 실시간 영업 일정이 연결되지 않았어요. 공식 일정은 Backend 연동 후 제공됩니다.</Text></View></View>
          </View>
        )}

        <View style={styles.actionRow}>
          <Pressable accessibilityRole="button" accessibilityLabel="길찾기" onPress={() => void openDirections()} style={styles.ghostButton}><MaterialCommunityIcons name="navigation-variant-outline" size={19} color={P.ink} /><Text style={styles.ghostButtonText}>길찾기</Text></Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(truck.id)} style={styles.primaryButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={19} color={P.paper} /><Text style={styles.primaryButtonText}>{liked ? '찜 해제' : '찜하기'}</Text></Pressable>
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="공개 랜딩 데모 보기" onPress={() => navigation.navigate('PublicLanding', { truckId: truck.id })} style={styles.landingLink}><Text style={styles.landingText}>푸드트럭 소개 페이지 보기</Text><MaterialCommunityIcons name="arrow-top-right" color={P.orange} size={18} /></Pressable>
        <Text style={styles.notice}>사진·영업 상태·위치·메뉴·리뷰는 화면 디자인 검수용 Mock입니다. 실시간 정보가 아닙니다.</Text>
      </View>
    </ScrollView>
  </View>
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: P.canvas },
  scrollContent: { paddingBottom: 40 },
  hero: { height: 328, backgroundColor: '#563220', justifyContent: 'space-between' },
  heroCompact: { height: 290 },
  heroPhoto: { width: '100%', height: '100%' },
  photoOverlay: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(28,17,11,0.27)' },
  header: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 17, alignItems: 'flex-start' },
  headerActions: { flexDirection: 'row', gap: 8 },
  photoButton: { width: 45, height: 45, justifyContent: 'center', alignItems: 'center', borderRadius: 23, backgroundColor: 'rgba(34,24,18,0.55)' },
  photoBottom: { paddingLeft: 22, paddingBottom: 44, gap: 10 },
  photoEyebrow: { alignSelf: 'flex-start', flexDirection: 'row', gap: 5, alignItems: 'center', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 9, backgroundColor: 'rgba(26,18,12,0.67)' },
  photoEyebrowText: { color: P.paper, fontSize: 8, fontWeight: '900', letterSpacing: 0.85 },
  photoBottomTitle: { color: P.paper, fontSize: 27, lineHeight: 35, fontWeight: '900', letterSpacing: -1.0, textShadowColor: 'rgba(0,0,0,0.25)', textShadowRadius: 6 },
  sheet: { marginTop: -22, paddingTop: 24, paddingHorizontal: 18, paddingBottom: 24, borderTopLeftRadius: 27, borderTopRightRadius: 27, backgroundColor: P.canvas, gap: 14 },
  categoryLine: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  categoryPill: { paddingHorizontal: 11, paddingVertical: 8, borderRadius: 999, backgroundColor: P.paleOrange },
  categoryText: { color: '#BB5A11', fontSize: 9, fontWeight: '900', letterSpacing: 0.65 },
  photoCount: { color: P.muted, fontSize: 9, fontWeight: '800', letterSpacing: 1.1 },
  titleRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, justifyContent: 'space-between' },
  titleCopy: { flex: 1, minWidth: 0 },
  title: { color: P.ink, fontSize: 28, lineHeight: 36, fontWeight: '900', letterSpacing: -0.9 },
  titleCompact: { fontSize: 24, lineHeight: 32 },
  ratingRow: { flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: 6 },
  rating: { color: P.ink, fontSize: 13, fontWeight: '900' },
  review: { color: P.muted, fontSize: 10 },
  statusPill: { marginTop: 5, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 10, paddingVertical: 8, borderRadius: 999, backgroundColor: '#E9F5E2' },
  statusClosedPill: { backgroundColor: '#EDE6E1' },
  statusDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: P.green },
  statusClosedDot: { backgroundColor: P.muted },
  statusLabel: { color: P.green, fontSize: 10, fontWeight: '900' },
  statusClosedLabel: { color: P.muted },
  description: { color: P.muted, fontSize: 13, lineHeight: 21 },
  factPanel: { gap: 12, borderWidth: 1, borderColor: P.line, borderRadius: 19, padding: 15, backgroundColor: P.paper, ...premiumShadow },
  fact: { flexDirection: 'row', gap: 11, alignItems: 'center' },
  factIcon: { width: 39, height: 39, alignItems: 'center', justifyContent: 'center', borderRadius: 13, backgroundColor: P.paleOrange },
  factCopy: { flex: 1, gap: 3 },
  factLabel: { color: P.muted, fontSize: 10 },
  factValue: { color: P.ink, fontSize: 12, fontWeight: '900' },
  factDivider: { height: 1, backgroundColor: P.line },
  tabs: { flexDirection: 'row', alignItems: 'center', borderBottomWidth: 1, borderColor: P.line, marginTop: 6 },
  tab: { position: 'relative', minHeight: 49, flex: 1, justifyContent: 'center', alignItems: 'center' },
  tabActive: {},
  tabText: { color: P.muted, fontSize: 13, fontWeight: '700' },
  tabTextActive: { color: P.ink, fontWeight: '900' },
  tabUnderline: { position: 'absolute', left: '25%', right: '25%', bottom: -1, height: 3, borderRadius: 5, backgroundColor: P.orange },
  menuContent: { gap: 11 },
  menuHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 4 },
  menuEyebrow: { color: P.orange, fontSize: 9, fontWeight: '900', letterSpacing: 1.25 },
  menuCount: { color: P.muted, fontSize: 10 },
  menuCard: { minHeight: 117, overflow: 'hidden', flexDirection: 'row', alignItems: 'center', gap: 13, borderWidth: 1, borderColor: P.line, borderRadius: 19, padding: 10, backgroundColor: P.paper },
  menuPhoto: { width: 98, height: 96, borderRadius: 14, backgroundColor: '#F3E3D5' },
  menuCopy: { flex: 1, minWidth: 0, gap: 6 },
  menuName: { color: P.ink, fontSize: 14, fontWeight: '900' },
  menuSub: { color: P.muted, fontSize: 10 },
  menuPrice: { color: P.orange, marginTop: 4, fontSize: 17, fontWeight: '900' },
  noMenu: { color: P.muted, paddingVertical: 20, textAlign: 'center' },
  infoPanel: { gap: 13 },
  infoRow: { flexDirection: 'row', gap: 11, padding: 14, borderWidth: 1, borderColor: P.line, borderRadius: 18, backgroundColor: P.paper },
  infoIcon: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderRadius: 13, backgroundColor: P.paleOrange },
  infoCopy: { flex: 1, gap: 5 },
  infoLabel: { color: P.ink, fontSize: 13, fontWeight: '900' },
  infoValue: { color: P.muted, fontSize: 12, lineHeight: 18 },
  actionRow: { flexDirection: 'row', gap: 10, marginTop: 9 },
  ghostButton: { flex: 1, flexDirection: 'row', gap: 7, alignItems: 'center', justifyContent: 'center', minHeight: 54, borderWidth: 1, borderColor: P.line, borderRadius: 16, backgroundColor: P.paper },
  ghostButtonText: { color: P.ink, fontSize: 13, fontWeight: '900' },
  primaryButton: { flex: 1, flexDirection: 'row', gap: 7, alignItems: 'center', justifyContent: 'center', minHeight: 54, borderRadius: 16, backgroundColor: P.orange },
  primaryButtonText: { color: P.paper, fontSize: 13, fontWeight: '900' },
  landingLink: { minHeight: 46, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6 },
  landingText: { color: P.orange, fontSize: 12, fontWeight: '900' },
  notice: { color: P.muted, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
