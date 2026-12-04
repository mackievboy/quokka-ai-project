import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useState } from 'react'
import { Alert, Image, ImageBackground, Linking, Pressable, ScrollView, Share, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'TruckDetail'>
type DetailTab = 'menu' | 'info'

export function TruckDetailScreen({ navigation, route }: Props) {
  const truck = foodTrucks.find((item) => item.id === route.params.truckId)
  const { favoriteIds, toggleFavorite } = useAppState()
  const [tab, setTab] = useState<DetailTab>('menu')

  if (!truck) {
    return <AppScreen title="푸드트럭 상세"><StatusView tone="error" title="푸드트럭을 찾을 수 없어요" description="잘못된 링크이거나 삭제된 푸드트럭입니다. 다른 푸드트럭으로 대신 표시하지 않습니다." actionLabel="목록으로" onAction={() => navigation.replace('CustomerSearch')} /></AppScreen>
  }

  const liked = favoriteIds.has(truck.id)
  const openDirections = async () => {
    const url = `geo:0,0?q=${encodeURIComponent(truck.area)}`
    if (await Linking.canOpenURL(url)) await Linking.openURL(url)
    else Alert.alert('지도 앱을 열 수 없어요', '주소를 복사해 외부 지도에서 검색해 주세요.')
  }

  return (
    <View style={styles.screen}>
      <StatusBar style="light" />
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
        <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={styles.hero} imageStyle={styles.heroPhoto}>
          <View style={styles.heroShade} />
          <SafeAreaView edges={['top', 'left', 'right']} style={styles.heroHeader}>
            <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.heroButton}><MaterialCommunityIcons name="chevron-left" size={29} color={premiumColors.white} /></Pressable>
            <View style={styles.heroActions}>
              <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(truck.id)} style={styles.heroButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={23} color={liked ? '#F29B78' : premiumColors.white} /></Pressable>
              <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 공유" onPress={() => void Share.share({ message: `${truck.name}\nquokkafoodtruck://trucks/${truck.id}` })} style={styles.heroButton}><MaterialCommunityIcons name="share-variant-outline" size={22} color={premiumColors.white} /></Pressable>
            </View>
          </SafeAreaView>
          <View style={styles.photoMeta}><Text style={styles.mockPhoto}>MOCK PHOTO</Text><Text style={styles.photoCount}>1 / 1</Text></View>
        </ImageBackground>

        <View style={styles.sheet}>
          <View style={styles.titleRow}>
            <View style={styles.titleCopy}>
              <Text style={styles.category}>{truck.category.toUpperCase()}</Text>
              <Text style={styles.title}>{truck.name}</Text>
              <View style={styles.ratingRow}><Text style={styles.rating}>★ {truck.rating}</Text><Text style={styles.review}>({truck.reviewCount}) · MOCK</Text></View>
            </View>
            <View style={[styles.statusBadge, !truck.open && styles.statusBadgeClosed]}><Text style={[styles.statusText, !truck.open && styles.statusTextClosed]}>{truck.open ? '영업 중' : '영업 종료'}</Text></View>
          </View>
          <Text style={styles.description}>{truck.description}</Text>
          <View style={styles.quickFacts}>
            <View style={styles.fact}><MaterialCommunityIcons name="map-marker-outline" size={18} color={premiumColors.ink} /><Text style={styles.factText}>{truck.distance}</Text></View>
            <View style={styles.fact}><MaterialCommunityIcons name="map-outline" size={18} color={premiumColors.ink} /><Text numberOfLines={1} style={styles.factText}>{truck.area}</Text></View>
          </View>

          <View style={styles.tabs}>
            <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'menu' }} onPress={() => setTab('menu')} style={[styles.tab, tab === 'menu' && styles.tabActive]}><Text style={[styles.tabText, tab === 'menu' && styles.tabTextActive]}>메뉴</Text></Pressable>
            <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'info' }} onPress={() => setTab('info')} style={[styles.tab, tab === 'info' && styles.tabActive]}><Text style={[styles.tabText, tab === 'info' && styles.tabTextActive]}>매장 정보</Text></Pressable>
          </View>

          {tab === 'menu' ? (
            <View style={styles.menuList}>
              {truck.menus.map((menu) => (
                <View key={menu.id} style={styles.menuRow}>
                  <Image source={premiumPhotography.menu(menu.id)} resizeMode="cover" style={styles.menuImage} />
                  <View style={styles.menuCopy}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.menuCaption}>UI 확인용 Mock 참고 이미지</Text></View>
                  <Text style={styles.menuPrice}>{menu.price.toLocaleString()}원</Text>
                </View>
              ))}
            </View>
          ) : (
            <View style={styles.infoPanel}>
              <View style={styles.infoRow}><MaterialCommunityIcons name="map-marker-outline" size={20} color={premiumColors.accent} /><View style={styles.infoCopy}><Text style={styles.infoLabel}>위치</Text><Text style={styles.infoValue}>{truck.area}</Text></View></View>
              <View style={styles.infoRow}><MaterialCommunityIcons name="clock-outline" size={20} color={premiumColors.accent} /><View style={styles.infoCopy}><Text style={styles.infoLabel}>영업 일정</Text><Text style={styles.infoValue}>Backend 연동 후 실제 일정이 표시됩니다.</Text></View></View>
            </View>
          )}

          <View style={styles.actions}>
            <Pressable accessibilityRole="button" onPress={() => void openDirections()} style={styles.secondaryButton}><MaterialCommunityIcons name="navigation-variant-outline" size={18} color={premiumColors.ink} /><Text style={styles.secondaryButtonText}>길찾기</Text></Pressable>
            <Pressable accessibilityRole="button" onPress={() => toggleFavorite(truck.id)} style={styles.primaryButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={18} color={premiumColors.white} /><Text style={styles.primaryButtonText}>{liked ? '찜 해제' : '찜하기'}</Text></Pressable>
          </View>
          <Pressable accessibilityRole="button" onPress={() => navigation.navigate('PublicLanding', { truckId: truck.id })} style={styles.textButton}><Text style={styles.textButtonText}>공개 랜딩 데모 보기</Text><MaterialCommunityIcons name="arrow-right" size={17} color={premiumColors.inkMuted} /></Pressable>
          <Text style={styles.mockNotice}>표시된 매장·메뉴·위치 정보는 UI 확인을 위한 Mock 데이터입니다.</Text>
        </View>
      </ScrollView>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: premiumColors.canvas },
  scrollContent: { paddingBottom: premiumSpacing.xxl },
  hero: { height: 350, justifyContent: 'space-between', backgroundColor: premiumColors.night },
  heroPhoto: { width: '100%', height: '100%' },
  heroShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(12,11,10,0.08)' },
  heroHeader: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', paddingHorizontal: premiumSpacing.lg },
  heroActions: { flexDirection: 'row', gap: premiumSpacing.sm },
  heroButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 22, backgroundColor: 'rgba(16,15,14,0.46)' },
  photoMeta: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', padding: premiumSpacing.lg },
  mockPhoto: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  photoCount: { color: premiumColors.white, paddingHorizontal: 9, paddingVertical: 5, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(15,14,13,0.58)', fontSize: 10, fontWeight: '800' },
  sheet: { marginTop: -24, paddingHorizontal: premiumSpacing.lg, paddingTop: premiumSpacing.xl, paddingBottom: premiumSpacing.xxl, borderTopLeftRadius: premiumRadius.sheet, borderTopRightRadius: premiumRadius.sheet, backgroundColor: premiumColors.canvas },
  titleRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: premiumSpacing.md },
  titleCopy: { flex: 1 },
  category: { color: premiumColors.accent, fontSize: 9, fontWeight: '900', letterSpacing: 1.3 },
  title: { color: premiumColors.ink, marginTop: 5, fontSize: 28, lineHeight: 35, fontWeight: '900', letterSpacing: -1.1 },
  ratingRow: { flexDirection: 'row', alignItems: 'center', gap: 5, marginTop: premiumSpacing.xs },
  rating: { color: premiumColors.accent, fontSize: 13, fontWeight: '900' },
  review: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '600' },
  statusBadge: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: premiumRadius.pill, backgroundColor: premiumColors.sageSoft },
  statusBadgeClosed: { backgroundColor: premiumColors.borderSoft },
  statusText: { color: premiumColors.sage, fontSize: 11, fontWeight: '900' },
  statusTextClosed: { color: premiumColors.inkMuted },
  description: { color: premiumColors.inkMuted, marginTop: premiumSpacing.lg, fontSize: 14, lineHeight: 22 },
  quickFacts: { flexDirection: 'row', gap: premiumSpacing.lg, marginTop: premiumSpacing.lg, paddingVertical: premiumSpacing.md, borderTopWidth: 1, borderBottomWidth: 1, borderColor: premiumColors.borderSoft },
  fact: { minWidth: 70, flexDirection: 'row', alignItems: 'center', gap: 5 },
  factText: { flexShrink: 1, color: premiumColors.ink, fontSize: 11, fontWeight: '700' },
  tabs: { flexDirection: 'row', marginTop: premiumSpacing.xl, borderBottomWidth: 1, borderBottomColor: premiumColors.border },
  tab: { flex: 1, alignItems: 'center', paddingVertical: premiumSpacing.md },
  tabActive: { borderBottomWidth: 2, borderBottomColor: premiumColors.accent },
  tabText: { color: premiumColors.inkMuted, fontSize: 13, fontWeight: '700' },
  tabTextActive: { color: premiumColors.ink, fontWeight: '900' },
  menuList: { marginTop: premiumSpacing.sm },
  menuRow: { minHeight: 94, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.md, paddingVertical: premiumSpacing.md, borderBottomWidth: 1, borderBottomColor: premiumColors.borderSoft },
  menuImage: { width: 72, height: 72, borderRadius: premiumRadius.media, backgroundColor: premiumColors.borderSoft },
  menuCopy: { flex: 1, gap: 4 },
  menuName: { color: premiumColors.ink, fontSize: 14, fontWeight: '900' },
  menuCaption: { color: premiumColors.inkMuted, fontSize: 10, lineHeight: 15 },
  menuPrice: { color: premiumColors.ink, fontSize: 14, fontWeight: '900' },
  infoPanel: { gap: premiumSpacing.lg, paddingVertical: premiumSpacing.xl },
  infoRow: { flexDirection: 'row', alignItems: 'flex-start', gap: premiumSpacing.md },
  infoCopy: { flex: 1, gap: 4 },
  infoLabel: { color: premiumColors.ink, fontSize: 12, fontWeight: '900' },
  infoValue: { color: premiumColors.inkMuted, fontSize: 12, lineHeight: 18 },
  actions: { flexDirection: 'row', gap: premiumSpacing.sm, marginTop: premiumSpacing.xl },
  primaryButton: { flex: 1, minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: premiumSpacing.xs, borderRadius: premiumRadius.control, backgroundColor: premiumColors.ink },
  primaryButtonText: { color: premiumColors.white, fontSize: 13, fontWeight: '900' },
  secondaryButton: { flex: 1, minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: premiumSpacing.xs, borderWidth: 1, borderColor: premiumColors.border, borderRadius: premiumRadius.control, backgroundColor: premiumColors.paper },
  secondaryButtonText: { color: premiumColors.ink, fontSize: 13, fontWeight: '900' },
  textButton: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 5, marginTop: premiumSpacing.sm },
  textButtonText: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '800' },
  mockNotice: { color: premiumColors.inkMuted, marginTop: premiumSpacing.sm, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
