import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusBadge } from '../../components/StatusBadge'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import type { OwnerApplicationStatus } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerApplicationStatus'>

const statusIcons: Record<OwnerApplicationStatus, keyof typeof MaterialCommunityIcons.glyphMap> = {
  'not-applied': 'file-document-edit-outline',
  'business-verifying': 'database-search-outline',
  'ownership-verifying': 'shield-account-outline',
  approved: 'check-decagram-outline',
  'verification-failed': 'alert-circle-outline',
  'verification-unavailable': 'cloud-alert-outline',
  'needs-review': 'account-search-outline',
  'pending-review': 'clock-outline',
  'supplement-requested': 'file-edit-outline',
  rejected: 'close-circle-outline',
  resubmittable: 'file-refresh-outline',
}

const devStatuses = Object.keys(ownerStatusPresentation) as OwnerApplicationStatus[]
const editableStatuses: OwnerApplicationStatus[] = ['not-applied', 'verification-failed', 'supplement-requested', 'resubmittable']

export function OwnerApplicationStatusScreen({ navigation }: Props) {
  const {
    acknowledgeOwnerRejection,
    ownerApplication,
    ownerApplicationHistory,
    ownerApplicationStatus,
    ownerApprovalSource,
    ownerRejectionReason,
    ownerSupplementReason,
    ownerVerificationReason,
    requestAdminReview,
    retryOwnerVerification,
    setMockOwnerApplicationStatus,
  } = useAppState()
  const current = ownerStatusPresentation[ownerApplicationStatus]
  const isError = current.tone === 'red'
  const isSuccess = current.tone === 'green'
  const reason = ownerApplicationStatus === 'rejected'
    ? ownerRejectionReason
    : ownerApplicationStatus === 'supplement-requested'
      ? ownerSupplementReason
      : ownerApplicationStatus === 'verification-failed' || ownerApplicationStatus === 'verification-unavailable'
        ? ownerVerificationReason
        : null

  const primary = () => {
    if (editableStatuses.includes(ownerApplicationStatus)) navigation.navigate('OwnerRegistration')
    else if (ownerApplicationStatus === 'approved') navigation.replace('OwnerTabs')
    else if (ownerApplicationStatus === 'rejected') acknowledgeOwnerRejection()
    else if (ownerApplicationStatus === 'verification-unavailable') retryOwnerVerification()
    else if (ownerApplicationStatus === 'needs-review') requestAdminReview()
    else navigation.replace('CustomerTabs', { screen: 'CustomerProfile' })
  }

  const primaryLabel = ownerApplicationStatus === 'verification-unavailable'
    ? '검증 다시 시도'
    : current.actionLabel

  return (
    <AppScreen eyebrow="OWNER APPLICATION" title="점주 신청 상태">
      <AppCard style={styles.statusCard}>
        <TrukuIllustration mood={isSuccess ? 'excited' : isError ? 'resting' : 'hello'} christmasPose={current.christmasPose} size={164} />
        <View style={[styles.icon, isSuccess && styles.successIcon, isError && styles.rejectIcon]}><MaterialCommunityIcons name={statusIcons[ownerApplicationStatus]} size={24} color={isSuccess ? colors.green : isError ? colors.danger : colors.orange} /></View>
        <StatusBadge label={ownerApplicationStatus === 'approved' ? '미리보기 승인 완료' : current.label} tone={current.tone} />
        <Text style={styles.title}>{ownerApplicationStatus === 'approved' ? '점주 화면 미리보기' : current.title}</Text>
        <Text style={styles.description}>{ownerApplicationStatus === 'approved' ? '점주 화면을 미리 볼 수 있어요. 실제 운영 권한은 별도로 필요합니다.' : current.description}</Text>
        {ownerApplicationStatus === 'approved' ? <Text style={styles.approvalSource}>{ownerApprovalSource === 'administrator' ? '미리보기 승인' : '미리보기 승인'}</Text> : null}
      </AppCard>

      {reason ? <AppCard style={styles.reasonBox}><Text style={styles.reasonTitle}>{ownerApplicationStatus === 'supplement-requested' ? '보완 요청 내용' : ownerApplicationStatus === 'rejected' ? '반려 사유' : '검증 안내'}</Text><Text style={styles.reasonText}>{reason}</Text><Text style={styles.reasonHint}>미리보기 결과입니다.</Text></AppCard> : null}

      {ownerApplication ? <AppCard style={styles.summary}>
        <Text style={styles.summaryTitle}>등록 사업자 정보</Text>
        <Text style={styles.summaryText}>{ownerApplication.businessName}</Text>
        <Text style={styles.summaryMeta}>사업자등록번호 · {ownerApplication.businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')}</Text>
        <Text style={styles.summaryMeta}>푸드트럭 · {ownerApplication.truckName} / {ownerApplication.category}</Text>
        <Text style={styles.summaryMeta}>영업 지역 · {ownerApplication.operatingArea}</Text>
        <Text style={styles.storageHint}>미리보기 정보이며 실제 등록 내역이 아닙니다.</Text>
      </AppCard> : null}

      {ownerApplicationHistory.length ? <AppCard><Text style={styles.summaryTitle}>처리 이력</Text>{ownerApplicationHistory.slice(-6).reverse().map((item, index) => <View key={`${item.status}-${item.at}-${index}`} style={styles.historyRow}><Text style={styles.historyStatus}>{ownerStatusPresentation[item.status].label}</Text><Text style={styles.historyTime}>{new Date(item.at).toLocaleString('ko-KR')}</Text></View>)}</AppCard> : null}

      <AppButton label={primaryLabel} onPress={primary} />
      {ownerApplicationStatus === 'resubmittable' && ownerRejectionReason ? <AppButton label="반려 사유 다시 보기" variant="ghost" onPress={() => setMockOwnerApplicationStatus('rejected', ownerRejectionReason)} /> : null}

      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppCard style={styles.dev}><Text style={styles.devTitle}>개발 모드 · 상태 UI 바로 보기</Text><Text style={styles.devText}>아래 버튼은 화면 테스트용이며 실제 권한을 부여하지 않습니다. 정상 제출 흐름은 등록 화면의 시나리오로 확인하세요.</Text><View style={styles.devActions}>{devStatuses.map((status) => <Pressable accessibilityRole="button" key={status} onPress={() => setMockOwnerApplicationStatus(status)} style={[styles.devButton, status === ownerApplicationStatus && styles.devButtonActive]}><Text style={styles.devButtonText}>{ownerStatusPresentation[status].label}</Text></Pressable>)}</View></AppCard> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  statusCard: { alignItems: 'center' },
  icon: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', marginTop: -12, marginBottom: spacing.md, borderRadius: 24, backgroundColor: colors.orangeSoft },
  successIcon: { backgroundColor: colors.greenSoft },
  rejectIcon: { backgroundColor: '#FCE8E5' },
  title: { color: colors.brown, marginTop: spacing.md, fontSize: 21, fontWeight: '900', textAlign: 'center' },
  description: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20, textAlign: 'center' },
  approvalSource: { color: colors.green, marginTop: spacing.md, fontSize: 11, fontWeight: '900' },
  reasonBox: { backgroundColor: '#FFF1EF' },
  reasonTitle: { color: colors.danger, fontWeight: '900' },
  reasonText: { color: colors.brown, marginTop: spacing.sm, fontSize: 14, lineHeight: 21 },
  reasonHint: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10 },
  summary: { backgroundColor: colors.greenSoft },
  summaryTitle: { color: colors.brown, fontWeight: '900' },
  summaryText: { color: colors.brown, marginTop: spacing.sm, fontSize: 14, fontWeight: '800' },
  summaryMeta: { color: colors.brownSoft, marginTop: 4, fontSize: 11 },
  storageHint: { color: colors.green, marginTop: spacing.md, fontSize: 10, lineHeight: 15 },
  historyRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md, paddingTop: spacing.sm },
  historyStatus: { color: colors.brown, fontSize: 11, fontWeight: '800' },
  historyTime: { color: colors.brownSoft, fontSize: 10 },
  dev: { backgroundColor: colors.blueSoft },
  devTitle: { color: colors.brown, fontWeight: '900' },
  devText: { color: colors.brownSoft, marginTop: 5, fontSize: 11, lineHeight: 16 },
  devActions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.md },
  devButton: { paddingHorizontal: 10, paddingVertical: 8, borderWidth: 1, borderColor: colors.line, borderRadius: radius.pill, backgroundColor: colors.white },
  devButtonActive: { borderColor: colors.orange, backgroundColor: colors.orangeSoft },
  devButtonText: { color: colors.brown, fontSize: 10, fontWeight: '800' },
})
