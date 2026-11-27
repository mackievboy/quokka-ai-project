import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminApplications'>
export function AdminApplicationsScreen({ navigation }: Props) {
  const { ownerApplication, ownerApplicationStatus } = useAppState()
  const visible = ownerApplication && ownerApplicationStatus !== 'not-applied'
  return <AppScreen eyebrow="DEVELOPMENT ONLY" title="점주 신청 목록" subtitle="점주 화면과 동일한 로컬 Mock 신청 상태를 사용합니다.">
    {!visible ? <StatusView tone="empty" title="검토할 신청이 없어요" description="일반 계정에서 점주 등록 신청서를 제출하면 이곳에 표시됩니다." actionLabel="점주 등록 흐름 보기" onAction={() => navigation.navigate('OwnerLogin', { intent: 'owner-application' })} /> : <Pressable accessibilityRole="button" onPress={() => navigation.navigate('AdminApplicationDetail', { applicationId: 'current' })}><AppCard style={styles.card}><View style={styles.top}><View style={styles.flex}><Text style={styles.store}>{ownerApplication.truckName}</Text><Text style={styles.owner}>{ownerApplication.representativeName} · {ownerApplication.businessNumber}</Text></View><StatusBadge label={ownerApplicationStatus === 'pending' ? '대기' : ownerApplicationStatus === 'approved' ? '승인' : '반려'} tone={ownerApplicationStatus === 'approved' ? 'green' : ownerApplicationStatus === 'rejected' ? 'red' : 'orange'} /></View><Text style={styles.detail}>사업자 정보 · 푸드트럭 정보 · 증빙 자료 확인</Text><Text style={styles.link}>신청 상세 검토 →</Text></AppCard></Pressable>}
    <Text style={styles.notice}>실제 관리자 권한 검사·감사 로그·서버 승인 처리는 연결되지 않았습니다.</Text>
  </AppScreen>
}
const styles = StyleSheet.create({ card: { gap: spacing.md }, top: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md }, flex: { flex: 1 }, store: { color: colors.brown, fontSize: 17, fontWeight: '900' }, owner: { color: colors.brownSoft, marginTop: 4, fontSize: 12 }, detail: { color: colors.brownSoft, fontSize: 12 }, link: { color: colors.orange, fontSize: 13, fontWeight: '900', textAlign: 'right' }, notice: { color: colors.brownSoft, fontSize: 10, lineHeight: 16, textAlign: 'center' } })
