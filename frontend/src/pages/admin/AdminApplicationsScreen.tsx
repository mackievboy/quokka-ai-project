import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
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
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<'all' | 'pending' | 'approved' | 'rejected'>('all')
  const [newestFirst, setNewestFirst] = useState(true)
  const filtered = applications.filter((state) => {
    const statusGroup = state.status === 'approved' ? 'approved' : state.status === 'rejected' || state.status === 'supplement-requested' ? 'rejected' : 'pending'
    const application = state.application
    return (filter === 'all' || filter === statusGroup) && `${application?.businessName ?? ''} ${application?.truckName ?? ''} ${application?.operatingArea ?? ''}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())
  })
  if (!newestFirst) filtered.reverse()

  const pendingCount = applications.filter((state) => state.status !== 'approved' && state.status !== 'rejected' && state.status !== 'supplement-requested').length
  const approvedCount = applications.filter((state) => state.status === 'approved').length
  const rejectedCount = applications.filter((state) => state.status === 'rejected' || state.status === 'supplement-requested').length

  return <AppScreen eyebrow="ADMIN" title="예외 신청 목록" subtitle="자동 승인되지 않은 추가 확인 건과 관리자 처리 결과만 표시합니다.">
    <AppCard><FormField label="신청 매장 검색" value={query} onChangeText={setQuery} placeholder="상호명·트럭명·지역" /><View style={styles.filters}>{(['all', 'pending', 'approved', 'rejected'] as const).map((value) => <Chip key={value} label={{ all: '전체', pending: '대기', approved: '승인', rejected: '반려' }[value]} selected={filter === value} onPress={() => setFilter(value)} />)}</View><View style={styles.filters}><Chip label="최신순" selected={newestFirst} onPress={() => setNewestFirst(true)} /><Chip label="오래된순" selected={!newestFirst} onPress={() => setNewestFirst(false)} /></View><Text style={styles.notice}>대기 {pendingCount}건 · 승인 {approvedCount}건 · 반려/보완 {rejectedCount}건 (개발용 상태)</Text></AppCard>
    {!filtered.length ? <StatusView tone="empty" title="조건에 맞는 예외 신청이 없어요" description="검색어 또는 상태 필터를 바꿔 보세요." actionLabel="필터 초기화" onAction={() => { setQuery(''); setFilter('all') }} /> : <View style={styles.list}>{filtered.map((state) => {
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
    <Text style={styles.notice}>실제 관리자 인증과 권한 연결은 준비 중입니다.</Text>
  </AppScreen>
}

const styles = StyleSheet.create({
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.sm },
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
