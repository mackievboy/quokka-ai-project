import { ChristmasTrim } from '../../components/ChristmasTrim'
import { useIsFocused } from '@react-navigation/native'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useState } from 'react'
import { Alert, Image, ImageBackground, Linking, Pressable, ScrollView, Share, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { foodTrucks } from '../../api/mockData'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'TruckDetail'>
type DetailTab = 'menu' | 'info'

export function TruckDetailScreen({ navigation, route }: Props) {
  const focused = useIsFocused()
  const premiumPhotography = useMockPhotography()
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
    <SafeAreaView style={styles.screen} edges={['bottom', 'left', 'right']}>
      {focused ? <StatusBar style="light" /> : null}
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.scrollContent}>
        <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={styles.hero} imageStyle={styles.heroPhoto}>
          <View style={styles.heroShade} />
          <SafeAreaView edges={['top']} style={styles.heroHeader}>
            <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.heroButton}><MaterialCommunityIcons name="chevron-left" size={20} color={premiumColors.white} /></Pressable>
            <View style={styles.heroActions}>
              <Pressable accessibilityRole="button" accessibilityLabel={liked ? '찜 해제' : '찜하기'} onPress={() => toggleFavorite(truck.id)} style={styles.heroButton}><MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={23} color={liked ? '#F29B78' : premiumColors.white} /></Pressable>
              <Pressable accessibilityRole="button" accessibilityLabel="푸드트럭 공유" onPress={() => void Share.share({ message: `${truck.name}\nquokkafoodtruck://trucks/${truck.id}` })} style={styles.heroButton}><MaterialCommunityIcons name="share-variant-outline" size={22} color={premiumColors.white} /></Pressable>
            </View>
          </SafeAreaView>
          <View style={styles.photoMeta}><View><Text style={styles.heroLabel}>TRUCKSEKWON · FOOD STORY</Text></View><Text style={styles.photoCount}>1 / 1</Text></View>
        </ImageBackground>

        <View style={styles.sheet}>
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
            <Pressable accessibilityRole="button" onPress={() => void openDirections()} style={styles.secondaryButton}><MaterialCommunityIcons name="navigation-variant-outline" size={18} color={premiumColors.ink} /><Text style={styles.secondaryButtonText}>길찾기</Text></Pressable>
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
  scrollContent: { paddingBottom: premiumSpacing.xxl },
  hero: { height: 398, justifyContent: 'space-between', backgroundColor: '#42291B' },
  heroPhoto: { width: '100%', height: '100%' },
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
  textButton: { minHeight: 48, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 5, marginTop: premiumSpacing.sm },
  textButtonText: { color: premiumColors.inkMuted, fontSize: 11, fontWeight: '800' },
  mockNotice: { color: premiumColors.inkMuted, marginTop: premiumSpacing.sm, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
