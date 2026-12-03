import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Alert, Linking, Pressable, Share, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'TruckDetail'>

export function TruckDetailScreen({ navigation, route }: Props) {
  const truck = foodTrucks.find((item) => item.id === route.params.truckId)
  const { favoriteIds, toggleFavorite } = useAppState()
  if (!truck) return <AppScreen title="푸드트럭 상세"><StatusView tone="error" title="푸드트럭을 찾을 수 없어요" description="잘못된 링크이거나 삭제된 푸드트럭입니다. 다른 푸드트럭으로 대신 표시하지 않습니다." actionLabel="목록으로" onAction={() => navigation.replace('CustomerSearch')} /></AppScreen>
  const liked = favoriteIds.has(truck.id)
  const openDirections = async () => { const url = `geo:0,0?q=${encodeURIComponent(truck.area)}`; if (await Linking.canOpenURL(url)) await Linking.openURL(url); else Alert.alert('지도 앱을 열 수 없어요', '주소를 복사해 외부 지도에서 검색해 주세요.') }

  return (
    <AppScreen contentContainerStyle={styles.content}>
      <View style={styles.hero}>
        <View style={[styles.heroImage, { backgroundColor: truck.heroColor }]}><Text style={styles.heroEmoji}>{truck.heroEmoji}</Text><MaterialCommunityIcons name="truck" size={56} color={colors.orange} /></View>
        <Pressable accessibilityLabel={liked ? '찜 해제' : '찜하기'} style={styles.favorite} onPress={() => toggleFavorite(truck.id)}>
          <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={24} color={liked ? colors.orange : colors.brown} />
        </Pressable>
      </View>
      <View style={styles.titleRow}>
        <View style={styles.titleCopy}><Text style={styles.title}>{truck.name}</Text><Text style={styles.rating}>★ {truck.rating} ({truck.reviewCount})</Text></View>
        <View style={styles.openBadge}><Text style={styles.openText}>{truck.open ? '영업 중' : '영업 종료'}</Text></View>
      </View>
      <View style={styles.infoRow}><MaterialCommunityIcons name="map-marker" size={18} color={colors.orange} /><Text style={styles.info}>{truck.area} · {truck.distance}</Text></View>
      <Text style={styles.description}>{truck.description}</Text>
      <Text style={styles.sectionTitle}>메뉴</Text>
      <View style={styles.menuList}>
        {truck.menus.map((menu) => (
          <AppCard key={menu.id} style={styles.menuCard}>
            <Text style={styles.menuEmoji}>{menu.emoji}</Text>
            <Text style={styles.menuName}>{menu.name}</Text>
            <Text style={styles.menuPrice}>{menu.price.toLocaleString()}원</Text>
          </AppCard>
        ))}
      </View>
      <AppCard style={styles.hours}>
        <View><Text style={styles.hoursTitle}>오늘 영업 정보</Text><Text style={styles.hoursText}>11:00 – 17:00 · 재료 소진 시 종료</Text></View>
        <MaterialCommunityIcons name="clock-outline" size={25} color={colors.orange} />
      </AppCard>
      <AppCard><Text style={styles.hoursTitle}>향후 영업 일정</Text><Text style={styles.hoursText}>11월 28일 11:00–17:00 · 서울숲 가족마당</Text><Text style={styles.hoursText}>11월 30일 12:00–18:00 · 뚝섬역 광장</Text></AppCard>
      <View style={styles.actions}><AppButton label="외부 지도 길찾기" variant="secondary" style={styles.action} onPress={() => void openDirections()} /><AppButton label={liked ? '찜 해제' : '찜하기'} style={styles.action} onPress={() => toggleFavorite(truck.id)} /></View>
      <AppButton label="푸드트럭 공유" variant="ghost" onPress={() => void Share.share({ message: `${truck.name}\nquokkafoodtruck://trucks/${truck.id}` })} />
      <AppButton label="공개 랜딩 데모" variant="ghost" onPress={() => navigation.navigate('PublicLanding', { truckId: truck.id })} />
      <AppButton label="픽업 예약 데모" variant="secondary" onPress={() => navigation.navigate('PickupReservation', { truckId: truck.id })} />
      <Text style={styles.mockNotice}>표시된 위치·영업 정보는 UI 확인을 위한 Mock 데이터입니다.</Text>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  content: { paddingTop: 0 },
  hero: { height: 255, marginHorizontal: -16, overflow: 'hidden', borderBottomLeftRadius: radius.lg, borderBottomRightRadius: radius.lg },
  heroImage: { width: '100%', height: '100%', alignItems: 'center', justifyContent: 'center' },
  heroEmoji: { fontSize: 92 },
  favorite: { position: 'absolute', right: 18, top: 18, width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 22, backgroundColor: colors.white },
  titleRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.md },
  titleCopy: { flex: 1 },
  title: { color: colors.brown, fontSize: 26, fontWeight: '900' },
  rating: { color: colors.orange, marginTop: 5, fontWeight: '900' },
  openBadge: { paddingHorizontal: 12, paddingVertical: 7, borderRadius: radius.pill, backgroundColor: colors.greenSoft },
  openText: { color: colors.green, fontSize: 12, fontWeight: '900' },
  infoRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  info: { color: colors.brownSoft, fontSize: 13 },
  description: { color: colors.brownSoft, fontSize: 14, lineHeight: 22 },
  sectionTitle: { color: colors.brown, fontSize: 18, fontWeight: '900' },
  menuList: { gap: spacing.sm },
  menuCard: { flexDirection: 'row', alignItems: 'center', padding: spacing.md, borderRadius: radius.md },
  menuEmoji: { width: 46, fontSize: 28 },
  menuName: { flex: 1, color: colors.brown, fontSize: 14, fontWeight: '800' },
  menuPrice: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  hours: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', backgroundColor: colors.orangeSoft },
  hoursTitle: { color: colors.brown, fontWeight: '900' },
  hoursText: { color: colors.brownSoft, marginTop: 5, fontSize: 12 },
  actions: { flexDirection: 'row', gap: spacing.sm },
  action: { flex: 1 },
  mockNotice: { color: colors.brownSoft, fontSize: 11, textAlign: 'center' },
})
