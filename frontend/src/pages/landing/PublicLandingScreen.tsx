import * as Clipboard from 'expo-clipboard'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Image, Share, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'PublicLanding'>

export function PublicLandingScreen({ navigation, route }: Props) {
  const premiumPhotography = useMockPhotography()
  const truck = foodTrucks.find((item) => item.id === route.params?.truckId)
  if (route.params?.invalid || !truck) return <AppScreen title="공유 링크"><StatusView tone="error" title="유효하지 않은 링크입니다" description="링크가 잘못됐거나 공개 기간이 끝났을 수 있습니다. " actionLabel="푸드트럭 둘러보기" onAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
  const url = `https://example.invalid/trucks/${truck.id}`
  return <AppScreen eyebrow="PUBLIC LANDING" title={truck.name} subtitle="푸드트럭의 메뉴와 영업 정보를 확인하세요."><View style={styles.hero}><Image source={premiumPhotography.truck(truck.id)} style={styles.heroImage} resizeMode="cover" /><View style={styles.heroCopy}><Text style={styles.heroEyebrow}>STREET FOOD</Text><Text style={styles.heroTitle}>{truck.description}</Text></View></View><AppCard><Text style={styles.sectionTitle}>오늘의 메뉴</Text>{truck.menus.map((menu) => <View key={menu.id} style={styles.menu}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.price}>{menu.price.toLocaleString()}원</Text></View>)}</AppCard><AppCard style={styles.hours}><Text style={styles.sectionTitle}>오늘 영업</Text><Text style={styles.text}>{truck.area} · 11:00–17:00</Text></AppCard><AppButton label="앱에서 상세 보기" variant="secondary" onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} /><AppButton label="링크 복사" variant="secondary" onPress={() => void Clipboard.setStringAsync(url)} /><AppButton label="Android 공유" variant="ghost" onPress={() => void Share.share({ message: `${truck.name}\n${url}` })} /><Text style={styles.notice}>매장 정보는 예시입니다.</Text></AppScreen>
}

const styles = StyleSheet.create({
  hero: { minHeight: 310, overflow: 'hidden', borderRadius: 26, backgroundColor: '#35241B' },
  heroImage: { width: '100%', height: 310, resizeMode: 'cover' },
  heroCopy: { position: 'absolute', bottom: 0, left: 0, right: 0, paddingHorizontal: 21, paddingVertical: 20, backgroundColor: '#24170FD9' },
  heroEyebrow: { color: '#FFC789', fontSize: 9, fontWeight: '900', letterSpacing: 1 },
  heroTitle: { color: '#FFFFFF', marginTop: 8, fontSize: 20, lineHeight: 29, fontWeight: '900' },
  sectionTitle: { color: colors.brown, fontSize: 17, fontWeight: '900' },
  menu: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.line },
  menuName: { color: colors.brown, fontSize: 13 },
  price: { color: colors.brown, fontWeight: '900' },
  hours: { backgroundColor: colors.greenSoft },
  text: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13 },
  notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
