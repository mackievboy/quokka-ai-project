import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { BrandHero } from '../../components/BrandHero'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminAdReviews'>

const statusCopy = {
  pending: { label: '심사 대기', tone: 'orange' as const },
  approved: { label: '승인 완료', tone: 'green' as const },
  rejected: { label: '반려 완료', tone: 'red' as const },
}

export function AdminAdReviewsScreen({ navigation }: Props) {
  const { adminAdReviews } = useAppState()
  return <AppScreen eyebrow="ADMIN AD REVIEW · DEVELOPMENT ONLY" title="광고 심사 목록" subtitle="실제 관리자 인증·광고 승인 API가 연결되지 않은 개발용 화면입니다.">
    <BrandHero eyebrow="ADMIN · CAMPAIGN REVIEW" title={'좋은 광고를\n함께 완성해요.'} description="검토가 필요한 광고를 확인해요. (Mock)" variant="violet" mood="resting" />
    {!adminAdReviews.length ? <StatusView tone="empty" title="심사할 광고가 없어요" description="점주가 데모 광고를 저장하면 검토 항목이 생성됩니다." /> : <View style={styles.list}>{adminAdReviews.map((item) => <Pressable accessibilityRole="button" key={item.id} onPress={() => navigation.navigate('AdminAdReviewDetail', { reviewId: item.id })}>
      <AppCard style={styles.card}>
        <View style={styles.top}><Text style={styles.store}>{item.storeName}</Text><StatusBadge {...statusCopy[item.status]} /></View>
        <Text style={styles.title}>{item.title}</Text>
        <Text style={styles.copy}>{item.promoCopy}</Text>
        <Text style={styles.link}>광고 미리보기와 처리 상태 확인 →</Text>
      </AppCard>
    </Pressable>)}</View>}
    <Text style={styles.notice}>Frontend 상태 변경은 실제 Backend 관리자 권한이나 게시 승인을 부여하지 않습니다.</Text>
  </AppScreen>
}

const styles = StyleSheet.create({
  list: { gap: spacing.md },
  card: { gap: spacing.sm },
  top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: spacing.md },
  store: { flex: 1, color: colors.brownSoft, fontSize: 11, fontWeight: '800' },
  title: { color: colors.brown, fontSize: 18, fontWeight: '900' },
  copy: { color: colors.brownSoft, fontSize: 13 },
  link: { color: colors.orange, marginTop: spacing.sm, fontSize: 12, fontWeight: '900', textAlign: 'right' },
  notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
