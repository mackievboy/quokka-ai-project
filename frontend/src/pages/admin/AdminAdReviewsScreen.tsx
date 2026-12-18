import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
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
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<'all' | 'pending' | 'approved' | 'rejected'>('all')
  const [newestFirst, setNewestFirst] = useState(true)
  const filtered = adminAdReviews.filter((item) => (status === 'all' || item.status === status) && `${item.storeName} ${item.title} ${item.promoCopy}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  if (!newestFirst) filtered.reverse()
  return <AppScreen eyebrow="ADMIN AD REVIEW" title="광고 심사 목록" subtitle="광고 초안을 검토합니다. 실제 승인 연동은 준비 중입니다.">
    <AppCard><FormField label="매장·광고 검색" value={query} onChangeText={setQuery} placeholder="매장명 또는 광고명" /><View style={styles.filters}>{(['all', 'pending', 'approved', 'rejected'] as const).map((value) => <Chip key={value} label={{ all: '전체', pending: '대기', approved: '승인', rejected: '반려' }[value]} selected={status === value} onPress={() => setStatus(value)} />)}</View><View style={styles.filters}><Chip label="최신순" selected={newestFirst} onPress={() => setNewestFirst(true)} /><Chip label="오래된순" selected={!newestFirst} onPress={() => setNewestFirst(false)} /></View><Text style={styles.notice}>대기 {adminAdReviews.filter((item) => item.status === 'pending').length}건 · 승인 {adminAdReviews.filter((item) => item.status === 'approved').length}건 · 반려 {adminAdReviews.filter((item) => item.status === 'rejected').length}건 (개발용 상태)</Text></AppCard>
    {!filtered.length ? <StatusView tone="empty" title="조건에 맞는 심사 항목이 없어요" description="검색어 또는 상태 필터를 바꿔 보세요." /> : <View style={styles.list}>{filtered.map((item) => <Pressable accessibilityRole="button" key={item.id} onPress={() => navigation.navigate('AdminAdReviewDetail', { reviewId: item.id })}>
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
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.sm },
  list: { gap: spacing.md },
  card: { gap: spacing.sm },
  top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: spacing.md },
  store: { flex: 1, color: colors.brownSoft, fontSize: 11, fontWeight: '800' },
  title: { color: colors.brown, fontSize: 18, fontWeight: '900' },
  copy: { color: colors.brownSoft, fontSize: 13 },
  link: { color: colors.orange, marginTop: spacing.sm, fontSize: 12, fontWeight: '900', textAlign: 'right' },
  notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 16, textAlign: 'center' },
})
