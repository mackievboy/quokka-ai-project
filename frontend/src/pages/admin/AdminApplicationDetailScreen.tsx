import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useRef, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { canAdminProcess, type AdminOwnerDecision } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminApplicationDetail'>

export function AdminApplicationDetailScreen({ navigation, route }: Props) {
  const { adminApplicationStates, adminDecideOwnerApplication } = useAppState()
  const [action, setAction] = useState<AdminOwnerDecision | null>(null)
  const [reason, setReason] = useState('운영 권한 확인을 위해 상호·영업 정보를 보완해 주세요.')
  const [processing, setProcessing] = useState(false)
  const [failed, setFailed] = useState(false)
  const processingRef = useRef(false)
  const target = adminApplicationStates.find((state) => state.application?.id === route.params.applicationId)

  if (!target?.application) return <AppScreen eyebrow="ADMIN / REVIEW DETAIL" title="신청 상세"><StatusView tone="error" title="신청서를 찾을 수 없어요" description="잘못된 신청 ID이거나 이 계정에 저장된 예외 신청 정보가 없습니다." actionLabel="신청 목록" onAction={() => navigation.replace('AdminApplications')} /></AppScreen>

  const application = target.application
  const presentation = ownerStatusPresentation[target.status]
  const reviewable = canAdminProcess(target.status)

  const finish = async (decision: AdminOwnerDecision) => {
    if (processingRef.current || !reviewable || ((decision === 'reject' || decision === 'request-supplement') && !reason.trim())) return
    processingRef.current = true
    setAction(null)
    setProcessing(true)
    setFailed(false)
    try {
      await new Promise((resolve) => setTimeout(resolve, 600))
      await adminDecideOwnerApplication(application.id, decision, decision === 'approve' ? '관리자 예외 심사 승인' : reason.trim())
    } finally {
      processingRef.current = false
      setProcessing(false)
    }
  }

  if (processing) return <AppScreen eyebrow="ADMIN / REVIEW DETAIL" title="심사 처리"><StatusView tone="loading" title="심사 결과를 반영하고 있어요" description="중복 처리를 막기 위해 버튼을 잠시 비활성화했습니다." /></AppScreen>
  if (failed) return <AppScreen eyebrow="ADMIN / REVIEW DETAIL" title="심사 처리 실패"><StatusView tone="error" title="심사 결과를 반영하지 못했어요" description="신청 상태는 변경되지 않았습니다." actionLabel="다시 검토" onAction={() => setFailed(false)} /></AppScreen>

  return <AppScreen eyebrow="ADMIN EXCEPTION REVIEW" title={application.businessName} subtitle="추가 확인이 필요한 신청을 검토합니다.">
    <AppCard style={styles.top}><StatusBadge label={presentation.label} tone={presentation.tone} /><Text style={styles.id}>신청 ID · {application.id.slice(-12)}</Text></AppCard>

    <AppCard><Text style={styles.section}>사업자·매장 정보</Text>{[
      ['가상 사업자등록번호', application.businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')],
      ['상호명', application.businessName],
      ['푸드트럭', application.truckName],
      ['카테고리', application.category],
      ['영업 지역', application.operatingArea],
    ].map(([label, value]) => <View key={label} style={styles.row}><Text style={styles.label}>{label}</Text><Text style={styles.value}>{value}</Text></View>)}<Text style={styles.security}>대표자명과 실제 사업자 증빙은 저장하지 않습니다.</Text></AppCard>

    <AppCard><Text style={styles.section}>검증 상태</Text><View style={styles.row}><Text style={styles.label}>현재 상태</Text><Text style={styles.value}>{presentation.label}</Text></View><Text style={styles.security}>실제 운영 권한 확인 조건과 자동 승인 기준은 Backend 계약 후 적용합니다.</Text></AppCard>

    <AppCard><Text style={styles.section}>처리 이력</Text>{target.history.slice().reverse().map((item, index) => <View key={`${item.status}-${item.at}-${index}`} style={styles.history}><View style={styles.historyTop}><Text style={styles.historyStatus}>{ownerStatusPresentation[item.status].label}</Text><Text style={styles.historyTime}>{new Date(item.at).toLocaleString('ko-KR')}</Text></View>{item.reason ? <Text style={styles.historyReason}>{item.reason}</Text> : null}</View>)}</AppCard>

    {reviewable ? <>
      <AppCard style={styles.form}><Text style={styles.section}>관리자 처리 사유</Text><FormField label="보완·반려 사유" multiline value={reason} onChangeText={setReason} error={(action === 'reject' || action === 'request-supplement') && !reason.trim() ? '사유를 입력해 주세요.' : undefined} /></AppCard>
      <View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="보완 요청" onPress={() => setAction('request-supplement')} /><AppButton style={styles.button} variant="ghost" label="반려" onPress={() => setAction('reject')} /><AppButton style={styles.button} label="승인" onPress={() => setAction('approve')} /></View>
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label="개발 모드: 처리 실패 화면" onPress={() => setFailed(true)} /> : null}
    </> : <StatusView tone={target.status === 'approved' ? 'success' : target.status === 'rejected' ? 'error' : 'info'} title={presentation.title} description={target.status === 'supplement-requested' ? '점주가 정보를 보완해 재신청할 때까지 추가 처리를 잠급니다.' : '처리가 완료되어 승인·반려 버튼을 다시 표시하지 않습니다.'} actionLabel="예외 신청 목록" onAction={() => navigation.navigate('AdminApplications')} />}

    <ConfirmModal visible={action === 'approve'} title="이 예외 신청을 승인할까요?" description="예시 신청 상태만 변경됩니다. 실제 운영 권한은 부여되지 않습니다." confirmLabel="승인" onCancel={() => setAction(null)} onConfirm={() => void finish('approve')} />
    <ConfirmModal visible={action === 'request-supplement'} title="정보 보완을 요청할까요?" description={reason.trim() ? `보완 내용: ${reason}` : '보완 내용을 먼저 입력해 주세요.'} confirmLabel="보완 요청" onCancel={() => setAction(null)} onConfirm={() => void finish('request-supplement')} />
    <ConfirmModal visible={action === 'reject'} danger title="이 신청을 반려할까요?" description={reason.trim() ? `반려 사유: ${reason}` : '반려 사유를 먼저 입력해 주세요.'} confirmLabel="반려" onCancel={() => setAction(null)} onConfirm={() => void finish('reject')} />
  </AppScreen>
}

const styles = StyleSheet.create({
  top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  id: { color: colors.brownSoft, fontSize: 10 },
  section: { color: colors.brown, marginBottom: spacing.md, fontSize: 16, fontWeight: '900' },
  row: { flexDirection: 'row', gap: spacing.md, justifyContent: 'space-between', paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line },
  label: { color: colors.brownSoft, fontSize: 12 },
  value: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' },
  security: { color: colors.green, marginTop: spacing.md, fontSize: 10, lineHeight: 16 },
  history: { paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line },
  historyTop: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md },
  historyStatus: { color: colors.brown, fontSize: 12, fontWeight: '900' },
  historyTime: { color: colors.brownSoft, fontSize: 10 },
  historyReason: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 16 },
  form: { gap: spacing.sm },
  actions: { flexDirection: 'row', gap: spacing.sm },
  button: { flex: 1 },
})
