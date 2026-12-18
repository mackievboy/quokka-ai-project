import * as Clipboard from 'expo-clipboard'
import * as Linking from 'expo-linking'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, Platform, Share, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { kakaoSearchUrl } from '../../features/map/kakaoLinks'
import { isOfficialPublicReadBackendEnabled } from '../../features/publicRead/runtime'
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
  const [feedback, setFeedback] = useState('')
  const truck = foodTrucks.find((item) => item.id === route.params?.truckId)
  if (isOfficialPublicReadBackendEnabled()) return <AppScreen title="공유 페이지"><StatusView tone="empty" title="공개 랜딩 연동 준비 중" description="실제 공개 랜딩 URL과 응답 계약이 확정되기 전에는 예시 매장이나 링크를 표시하지 않습니다." actionLabel="매장 목록" onAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
  if (route.params?.invalid || !truck) return <AppScreen title="공유 링크"><StatusView tone="error" title="유효하지 않은 링크입니다" description="링크가 잘못됐거나 공개 기간이 끝났을 수 있습니다. " actionLabel="푸드트럭 둘러보기" onAction={() => navigation.replace('CustomerTabs')} /></AppScreen>
  const url = Linking.createURL(`share/truck/${encodeURIComponent(truck.id)}`)
  const openMap = async () => {
    const mapUrl = kakaoSearchUrl(truck.area)
    if (!mapUrl) { setFeedback('검색할 위치 정보가 없습니다.'); return }
    try { await Linking.openURL(mapUrl) } catch { setFeedback('카카오맵을 열지 못했습니다. 잠시 후 다시 시도해 주세요.') }
  }
  const copyUrl = async () => {
    await Clipboard.setStringAsync(url).catch(() => undefined)
    setFeedback('앱 미리보기 링크를 복사했습니다.')
  }
  const shareUrl = async () => {
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(`${truck.name} 개발용 미리보기\n${url}`)
        setFeedback('공유 내용을 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message: `${truck.name} 개발용 미리보기\n${url}` })
    } catch { setFeedback('공유를 완료하지 못했습니다.') }
  }
  return <AppScreen eyebrow="PUBLIC LANDING" title={truck.name} subtitle="푸드트럭 미리보기입니다. 실제 영업 정보가 아닙니다."><View style={styles.hero}><Image source={premiumPhotography.truck(truck.id)} style={styles.heroImage} resizeMode="cover" /><View style={styles.heroCopy}><Text style={styles.heroEyebrow}>STREET FOOD</Text><Text style={styles.heroTitle}>{truck.description}</Text></View></View><AppCard><Text style={styles.sectionTitle}>오늘의 메뉴</Text>{truck.menus.map((menu) => <View key={menu.id} style={styles.menu}><Text style={styles.menuName}>{menu.name}</Text><Text style={styles.price}>{menu.price.toLocaleString()}원</Text></View>)}</AppCard><AppCard style={styles.hours}><Text style={styles.sectionTitle}>영업 정보 예시</Text><Text style={styles.text}>{truck.area} · 11:00–17:00 (예시)</Text></AppCard>{feedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{feedback}</Text> : null}<AppButton label="카카오맵에서 위치 보기" variant="secondary" onPress={() => void openMap()} /><AppButton label="앱에서 상세 보기" variant="secondary" onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} /><AppButton label="앱 미리보기 링크 복사" variant="secondary" onPress={() => void copyUrl()} /><AppButton label="앱 미리보기 공유" variant="ghost" onPress={() => void shareUrl()} /><Text style={styles.notice}>실제 공개 웹 주소와 배포 기능은 아직 연결되지 않았습니다.</Text></AppScreen>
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
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
