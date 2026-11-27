import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusBadge } from '../../components/StatusBadge'
import { useAppState, type OwnerApplicationStatus } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerApplicationStatus'>

const statusCopy: Record<OwnerApplicationStatus, { title: string; description: string; badge: string; tone: 'orange' | 'green' | 'red' | 'gray'; icon: keyof typeof MaterialCommunityIcons.glyphMap }> = {
  'not-applied': { title: '점주 등록을 시작해 주세요', description: '일반 계정 로그인 후 사업자·푸드트럭 정보를 제출하면 심사가 시작됩니다.', badge: '미신청', tone: 'gray', icon: 'file-document-edit-outline' },
  pending: { title: '관리자 심사를 기다리고 있어요', description: '제출한 사업자 정보와 증빙 자료를 검토 중입니다. 승인 전에는 점주 기능이 활성화되지 않습니다.', badge: '심사 대기', tone: 'orange', icon: 'clock-outline' },
  approved: { title: '점주 등록이 승인됐어요', description: 'Mock 승인 상태입니다. 실제 서비스에서는 Backend 권한 응답을 확인한 뒤 대시보드를 활성화합니다.', badge: '승인', tone: 'green', icon: 'check-decagram-outline' },
  rejected: { title: '점주 신청이 반려됐어요', description: '반려 사유를 확인하고 정보를 수정한 뒤 재신청할 수 있습니다.', badge: '반려', tone: 'red', icon: 'alert-circle-outline' },
  resubmittable: { title: '정보를 수정해 재신청할 수 있어요', description: '사업자 정보와 증빙 자료를 보완한 뒤 신청서를 다시 제출해 주세요.', badge: '재신청 가능', tone: 'orange', icon: 'file-refresh-outline' },
}

export function OwnerApplicationStatusScreen({ navigation }: Props) {
  const { acknowledgeOwnerRejection, ownerApplication, ownerApplicationStatus, ownerRejectionReason, setMockOwnerApplicationStatus } = useAppState()
  const current = statusCopy[ownerApplicationStatus]

  const primary = () => {
    if (ownerApplicationStatus === 'not-applied' || ownerApplicationStatus === 'resubmittable') navigation.navigate('OwnerRegistration')
    else if (ownerApplicationStatus === 'approved') navigation.replace('OwnerTabs')
    else if (ownerApplicationStatus === 'rejected') acknowledgeOwnerRejection()
    else navigation.replace('CustomerTabs', { screen: 'CustomerProfile' })
  }

  const primaryLabel = ownerApplicationStatus === 'not-applied' ? '점주 등록 신청' : ownerApplicationStatus === 'approved' ? '점주 대시보드 열기' : ownerApplicationStatus === 'rejected' ? '반려 사유 확인 완료' : ownerApplicationStatus === 'resubmittable' ? '정보 수정·재신청' : '소비자 화면 계속 둘러보기'

  return (
    <AppScreen eyebrow="OWNER APPLICATION" title="점주 신청 상태">
      <AppCard style={styles.statusCard}>
        <View style={[styles.icon, ownerApplicationStatus === 'approved' && styles.successIcon, ownerApplicationStatus === 'rejected' && styles.rejectIcon]}><MaterialCommunityIcons name={current.icon} size={36} color={ownerApplicationStatus === 'approved' ? colors.green : ownerApplicationStatus === 'rejected' ? colors.danger : colors.orange} /></View>
        <StatusBadge label={current.badge} tone={current.tone} />
        <Text style={styles.title}>{current.title}</Text>
        <Text style={styles.description}>{current.description}</Text>
      </AppCard>
      {ownerApplicationStatus === 'rejected' && ownerRejectionReason ? <AppCard style={styles.rejectBox}><Text style={styles.rejectTitle}>반려 사유</Text><Text style={styles.rejectText}>{ownerRejectionReason}</Text><Text style={styles.rejectHint}>이 사유는 상태 흐름 확인용 Mock 예시입니다.</Text></AppCard> : null}
      {ownerApplication ? <AppCard style={styles.summary}><Text style={styles.summaryTitle}>제출한 신청 정보</Text><Text style={styles.summaryText}>{ownerApplication.truckName} · {ownerApplication.category}</Text><Text style={styles.summaryMeta}>{ownerApplication.operatingArea}</Text><Text style={styles.summaryMeta}>사업자번호 끝 4자리 · {ownerApplication.businessNumber.slice(-4)}</Text></AppCard> : null}
      <AppButton label={primaryLabel} onPress={primary} />
      {ownerApplicationStatus === 'resubmittable' ? <AppButton label="반려 사유 다시 보기" variant="ghost" onPress={() => setMockOwnerApplicationStatus('rejected')} /> : null}
      {__DEV__ ? <AppCard style={styles.dev}><Text style={styles.devTitle}>개발 모드 · 심사 상태 시나리오</Text><Text style={styles.devText}>아래 버튼은 화면 테스트용이며 실제 권한을 부여하지 않습니다. 실서비스 권한은 Backend 응답만 신뢰해야 합니다.</Text><View style={styles.devActions}>{(['not-applied', 'pending', 'approved', 'rejected', 'resubmittable'] as OwnerApplicationStatus[]).map((status) => <Pressable accessibilityRole="button" key={status} onPress={() => setMockOwnerApplicationStatus(status)} style={[styles.devButton, status === ownerApplicationStatus && styles.devButtonActive]}><Text style={styles.devButtonText}>{statusCopy[status].badge}</Text></Pressable>)}</View></AppCard> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  statusCard: { alignItems: 'center' }, icon: { width: 76, height: 76, alignItems: 'center', justifyContent: 'center', marginBottom: spacing.md, borderRadius: 38, backgroundColor: colors.orangeSoft }, successIcon: { backgroundColor: colors.greenSoft }, rejectIcon: { backgroundColor: '#FCE8E5' }, title: { color: colors.brown, marginTop: spacing.md, fontSize: 21, fontWeight: '900', textAlign: 'center' }, description: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20, textAlign: 'center' }, rejectBox: { backgroundColor: '#FFF1EF' }, rejectTitle: { color: colors.danger, fontWeight: '900' }, rejectText: { color: colors.brown, marginTop: spacing.sm, fontSize: 14, lineHeight: 21 }, rejectHint: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10 }, summary: { backgroundColor: colors.greenSoft }, summaryTitle: { color: colors.brown, fontWeight: '900' }, summaryText: { color: colors.brown, marginTop: spacing.sm, fontSize: 14, fontWeight: '800' }, summaryMeta: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, dev: { backgroundColor: colors.blueSoft }, devTitle: { color: colors.brown, fontWeight: '900' }, devText: { color: colors.brownSoft, marginTop: 5, fontSize: 11, lineHeight: 16 }, devActions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.md }, devButton: { paddingHorizontal: 10, paddingVertical: 8, borderWidth: 1, borderColor: colors.line, borderRadius: radius.pill, backgroundColor: colors.white }, devButtonActive: { borderColor: colors.orange, backgroundColor: colors.orangeSoft }, devButtonText: { color: colors.brown, fontSize: 10, fontWeight: '800' },
})
