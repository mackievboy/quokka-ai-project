import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Alert, Linking, Pressable, StyleSheet, Switch, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'CustomerInfo'>

const titles = { notifications: '알림', 'notification-settings': '알림 설정', guide: '이용 가이드', support: '고객센터', 'app-info': '앱 정보', privacy: '개인정보처리방침', terms: '이용약관' } as const

export function CustomerInfoScreen({ navigation, route }: Props) {
  const page = route.params.page
  const [demoNotifications, setDemoNotifications] = useState(true)
  const [marketing, setMarketing] = useState(false)
  const [operations, setOperations] = useState(true)
  const [expanded, setExpanded] = useState<number | null>(0)
  const notifications = [{ id: 'n1', title: '내일 영업 예정', body: '행복 붕어빵 트럭이 내일 서울숲에서 영업할 예정이에요.', time: '방금 전' }, { id: 'n2', title: '찜한 푸드트럭 소식', body: '달밤 타코야키의 영업 위치가 업데이트됐어요.', time: '어제' }]
  const faqs = [['소비자는 로그인해야 하나요?', '아니요. 푸드트럭 탐색과 공개 정보 확인은 로그인 없이 사용할 수 있습니다.'], ['점주 기능은 언제 사용할 수 있나요?', '소셜 로그인 후 점주 등록을 신청하고 관리자 승인을 받아야 합니다.'], ['광고가 실제로 생성되나요?', '현재 앱은 UI 검증용 Mock 결과만 제공하며 실제 AI API를 호출하지 않습니다.']]

  const openSupport = async () => {
    const url = 'mailto:support@example.invalid?subject=Quokka%20Foodtruck%20문의'
    if (await Linking.canOpenURL(url)) await Linking.openURL(url)
    else Alert.alert('연결할 수 없습니다', '메일 앱을 열 수 없어 문의 화면 데모만 표시합니다.')
  }

  return (
    <AppScreen eyebrow="CUSTOMER GUIDE" title={titles[page]}>
      {page === 'notifications' ? <>{__DEV__ ? <Pressable accessibilityRole="button" onPress={() => setDemoNotifications((value) => !value)}><Text style={styles.demoToggle}>개발 모드: {demoNotifications ? '빈 알림 상태 보기' : '데모 알림 보기'}</Text></Pressable> : null}{demoNotifications ? notifications.map((item) => <AppCard key={item.id} style={styles.notification}><View style={styles.notificationIcon}><MaterialCommunityIcons name="bell-ring-outline" size={22} color={colors.orange} /></View><View style={styles.flex}><Text style={styles.cardTitle}>{item.title}</Text><Text style={styles.cardText}>{item.body}</Text><Text style={styles.meta}>{item.time}</Text></View></AppCard>) : <StatusView tone="empty" title="새로운 알림이 없어요" description="찜한 푸드트럭의 영업 소식이 생기면 이곳에서 확인할 수 있어요." />}</> : null}
      {page === 'notification-settings' ? <AppCard style={styles.settings}><SettingRow label="영업 일정 알림" description="찜한 푸드트럭의 영업 예정 소식" value={operations} onValueChange={setOperations} /><SettingRow label="서비스·이벤트 알림" description="새 기능과 혜택 안내" value={marketing} onValueChange={setMarketing} /><Text style={styles.mockText}>시스템 알림 권한과 실제 Push 서비스는 연결되지 않았습니다.</Text></AppCard> : null}
      {page === 'guide' ? faqs.map(([question, answer], index) => <Pressable accessibilityRole="button" key={question} onPress={() => setExpanded(expanded === index ? null : index)}><AppCard><View style={styles.faqTop}><Text style={styles.cardTitle}>{question}</Text><MaterialCommunityIcons name={expanded === index ? 'chevron-up' : 'chevron-down'} size={22} color={colors.brownSoft} /></View>{expanded === index ? <Text style={styles.cardText}>{answer}</Text> : null}</AppCard></Pressable>) : null}
      {page === 'support' ? <><StatusView title="도움이 필요하신가요?" description="현재 고객센터는 UI 데모입니다. 실제 문의 주소와 운영 시간은 정책 확정 후 연결합니다." actionLabel="메일 앱 열기 데모" onAction={() => void openSupport()} /><AppCard><Text style={styles.cardTitle}>문의 전 확인</Text><Text style={styles.cardText}>앱 버전, 발생 화면, 재현 방법을 함께 적으면 문제 확인에 도움이 됩니다. 실제 개인정보와 인증정보는 보내지 마세요.</Text></AppCard></> : null}
      {page === 'app-info' ? <><AppCard style={styles.brand}><TrukuIllustration mood="hello" size={110} /><Text style={styles.brandTitle}>트럭세권</Text><Text style={styles.meta}>Android UI Demo · 0.1.0</Text></AppCard><Pressable onPress={() => navigation.push('CustomerInfo', { page: 'privacy' })}><AppCard style={styles.linkRow}><Text style={styles.cardTitle}>개인정보처리방침</Text><MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} /></AppCard></Pressable><Pressable onPress={() => navigation.push('CustomerInfo', { page: 'terms' })}><AppCard style={styles.linkRow}><Text style={styles.cardTitle}>이용약관</Text><MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} /></AppCard></Pressable></> : null}
      {page === 'privacy' ? <Policy title="개인정보처리방침 화면 구조" /> : null}
      {page === 'terms' ? <Policy title="이용약관 화면 구조" /> : null}
    </AppScreen>
  )
}

function SettingRow({ description, label, onValueChange, value }: { description: string; label: string; onValueChange: (value: boolean) => void; value: boolean }) { return <View style={styles.settingRow}><View style={styles.flex}><Text style={styles.cardTitle}>{label}</Text><Text style={styles.cardText}>{description}</Text></View><Switch accessibilityLabel={label} value={value} onValueChange={onValueChange} trackColor={{ false: colors.line, true: colors.orangeSoft }} thumbColor={value ? colors.orange : colors.brownSoft} /></View> }
function Policy({ title }: { title: string }) { return <><AppCard><Text style={styles.cardTitle}>{title}</Text><Text style={styles.cardText}>실제 법률 문서는 팀 검토와 승인 후 이 화면에 표시합니다. 현재는 수집 항목, 이용 목적, 보관 기간, 제3자 제공, 이용자 권리와 문의처가 들어갈 UI 구조만 준비했습니다.</Text></AppCard><AppCard><Text style={styles.cardTitle}>현재 Mock 앱이 저장하는 값</Text><Text style={styles.cardText}>첫 실행 완료 여부, Mock 일반 계정, Mock 점주 신청 상태만 기기 로컬 저장소에 보관합니다. 실제 인증 토큰이나 사업자 증빙은 서버로 전송하지 않습니다.</Text></AppCard></> }

const styles = StyleSheet.create({
  notification: { flexDirection: 'row', gap: spacing.md }, notificationIcon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 22, backgroundColor: colors.orangeSoft }, flex: { flex: 1 }, cardTitle: { color: colors.brown, fontSize: 14, fontWeight: '900' }, cardText: { color: colors.brownSoft, marginTop: 5, fontSize: 12, lineHeight: 19 }, meta: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10 }, demoToggle: { color: colors.orange, fontSize: 11, fontWeight: '900', textAlign: 'right' }, settings: { gap: spacing.lg }, settingRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingBottom: spacing.md, borderBottomWidth: 1, borderBottomColor: colors.line }, mockText: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 }, faqTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.md }, brand: { alignItems: 'center', backgroundColor: colors.orangeSoft }, brandTitle: { color: colors.brown, marginTop: spacing.sm, fontSize: 22, fontWeight: '900' }, linkRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
})
