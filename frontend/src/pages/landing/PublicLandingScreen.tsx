import * as Clipboard from 'expo-clipboard'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Share, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'PublicLanding'>

export function PublicLandingScreen({ navigation, route }: Props) {
  const truck = foodTrucks.find((item) => item.id === route.params?.truckId)
  if (route.params?.invalid || !truck) return <AppScreen title="공유 링크"><StatusView tone="error" title="유효하지 않은 링크입니다" description="링크가 잘못됐거나 공개 기간이 끝났을 수 있습니다. 현재는 앱 내부 구조 확인용 데모입니다." actionLabel="푸드트럭 둘러보기" onAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
  const url = `https://example.invalid/trucks/${truck.id}`
  return <AppScreen eyebrow="PUBLIC LANDING DEMO" title={truck.name} subtitle="앱 내부 공유 화면이며, 별도의 반응형 웹 템플릿은 frontend/public/landing에 준비되어 있습니다."><View style={styles.hero}><Text style={styles.emoji}>{truck.category === '음료' ? '☕' : truck.category === '디저트' ? '🐟' : '🚚'}</Text><Text style={styles.heroTitle}>{truck.description}</Text></View><AppCard><Text style={styles.sectionTitle}>오늘의 메뉴</Text>{truck.menus.map((menu) => <View key={menu.id} style={styles.menu}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.price}>{menu.price.toLocaleString()}원</Text></View>)}</AppCard><AppCard style={styles.hours}><Text style={styles.sectionTitle}>오늘 영업</Text><Text style={styles.text}>{truck.area} · 11:00–17:00</Text></AppCard><AppButton label="픽업 예약 데모" onPress={() => navigation.navigate('PickupReservation', { truckId: truck.id })} /><AppButton label="앱에서 상세 보기" variant="secondary" onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} /><AppButton label="링크 복사" variant="secondary" onPress={() => void Clipboard.setStringAsync(url)} /><AppButton label="Android 공유" variant="ghost" onPress={() => void Share.share({ message: `${truck.name}\n${url}` })} /><Text style={styles.notice}>표시된 URL과 데이터는 공유 흐름 확인용 Mock입니다.</Text></AppScreen>
}

const styles = StyleSheet.create({ hero: { minHeight: 240, alignItems: 'center', justifyContent: 'center', padding: spacing.xl, borderRadius: radius.lg, backgroundColor: colors.orangeSoft }, emoji: { fontSize: 90 }, heroTitle: { color: colors.brown, marginTop: spacing.lg, fontSize: 18, lineHeight: 27, fontWeight: '900', textAlign: 'center' }, sectionTitle: { color: colors.brown, fontSize: 16, fontWeight: '900' }, menu: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.line }, menuName: { color: colors.brown, fontSize: 13 }, price: { color: colors.brown, fontWeight: '900' }, hours: { backgroundColor: colors.greenSoft }, text: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13 }, notice: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' } })
