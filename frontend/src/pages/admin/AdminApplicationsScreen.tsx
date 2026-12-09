import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { isAdminReviewVisible } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminApplications'>

export function AdminApplicationsScreen({ navigation }: Props) {
  const { adminApplicationStates } = useAppState()
  const applications = adminApplicationStates.filter(isAdminReviewVisible)

  return <AppScreen eyebrow="DEVELOPMENT ONLY" title="예외 신청 목록" subtitle="자동 승인되지 않은 추가 확인 건과 관리자 처리 결과만 표시합니다.">
    <BrandHero eyebrow="ADMIN · EXCEPTION QUEUE" title={'확인이 필요한 신청을\n꼼꼼히 살펴봐요.'} description="개발용 예외 심사 목록입니다." variant="violet" mood="search" />
    {!applications.length ? <StatusView tone="empty" title="확인할 예외 신청이 없어요" description="정상 신청은 사업자·운영 권한 확인 후 자동 승인되며 이 목록에 표시되지 않습니다." actionLabel="점주 등록 흐름 보기" onAction={() => navigation.navigate('OwnerLogin', { intent: 'owner-application' })} /> : <View style={styles.list}>{applications.map((state) => {
      const application = state.application!
      const presentation = ownerStatusPresentation[state.status]
      return <Pressable accessibilityRole="button" key={application.id} onPress={() => navigation.navigate('AdminApplicationDetail', { applicationId: application.id })}>
        <AppCard style={styles.card}>
          <View style={styles.top}><View style={styles.flex}><Text style={styles.store}>{application.businessName}</Text><Text style={styles.owner}>{application.truckName} · {application.operatingArea}</Text></View><StatusBadge label={presentation.label} tone={presentation.tone} /></View>
          <Text style={styles.detail}>가상 사업자번호 · {application.businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')}</Text>
          <Text style={styles.link}>검증 상태·처리 이력 확인 →</Text>
        </AppCard>
      </Pressable>
    })}</View>}
    <Text style={styles.notice}>개발용 Mock 관리자 화면입니다. 실제 관리자 인증·서버 권한·감사 로그는 연결되지 않았습니다.</Text>
  </AppScreen>
}

const styles = StyleSheet.create({
  list: { gap: spacing.md },
  card: { gap: spacing.md },
  top: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md },
  flex: { flex: 1 },
  store: { color: colors.brown, fontSize: 17, fontWeight: '900' },
  owner: { color: colors.brownSoft, marginTop: 4, fontSize: 12 },
  detail: { color: colors.brownSoft, fontSize: 12 },
  link: { color: colors.orange, fontSize: 13, fontWeight: '900', textAlign: 'right' },
  notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
