import * as Clipboard from 'expo-clipboard'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { ImageBackground, Share, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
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
  return <AppScreen eyebrow="PUBLIC LANDING DEMO" title={truck.name} subtitle="앱 내부 공유 화면이며, 별도의 반응형 웹 템플릿은 frontend/public/landing에 준비되어 있습니다."><ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={styles.hero} imageStyle={styles.heroPhoto}><View style={styles.heroShade} /><Text style={styles.photoTag}>TRUCKSEKWON · MOCK PHOTO</Text><Text style={styles.heroTitle}>{truck.description}</Text></ImageBackground><AppCard><Text style={styles.sectionTitle}>오늘의 메뉴</Text>{truck.menus.map((menu) => <View key={menu.id} style={styles.menu}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.price}>{menu.price.toLocaleString()}원</Text></View>)}</AppCard><AppCard style={styles.hours}><Text style={styles.sectionTitle}>오늘 영업</Text><Text style={styles.text}>{truck.area} · 11:00–17:00</Text></AppCard><AppButton label="앱에서 상세 보기" variant="secondary" onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} /><AppButton label="링크 복사" variant="secondary" onPress={() => void Clipboard.setStringAsync(url)} /><AppButton label="Android 공유" variant="ghost" onPress={() => void Share.share({ message: `${truck.name}\n${url}` })} /><Text style={styles.notice}>표시된 URL과 데이터는 공유 흐름 확인용 Mock입니다.</Text></AppScreen>
}

const styles = StyleSheet.create({ hero: { minHeight: 310, justifyContent: 'space-between', padding: 20, overflow: 'hidden', borderRadius: 24, backgroundColor: '#5E341F' }, heroPhoto: { borderRadius: 24 }, heroShade: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(30,15,7,0.28)' }, photoTag: { alignSelf: 'flex-start', color: '#FFFFFF', backgroundColor: 'rgba(30,15,7,0.63)', fontSize: 9, fontWeight: '900', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999 }, heroTitle: { color: '#FFFFFF', marginTop: spacing.lg, fontSize: 22, lineHeight: 30, fontWeight: '900', textShadowColor: 'rgba(0,0,0,0.4)', textShadowRadius: 6 }, sectionTitle: { color: colors.brown, fontSize: 16, fontWeight: '900' }, menu: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.line }, menuName: { color: colors.brown, fontSize: 13 }, price: { color: colors.orangeDark, fontWeight: '900' }, hours: { backgroundColor: '#EDF4E8' }, text: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13 }, notice: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' } })
