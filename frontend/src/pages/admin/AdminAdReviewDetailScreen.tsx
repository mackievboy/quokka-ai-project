import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useRef, useState } from 'react'
import { StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminAdReviewDetail'>
type Decision = 'approve' | 'reject' | null
const rejectionPresets = [
  '광고 문구와 이미지 정보를 다시 확인해 주세요.',
  '가격 또는 메뉴 표기가 실제 정보와 일치하는지 확인해 주세요.',
  '과장·오인 소지가 있는 표현을 수정해 주세요.',
] as const
const historyLabel = { pending: '검토 접수', approved: '승인', rejected: '반려' } as const

export function AdminAdReviewDetailScreen({ navigation, route }: Props) {
  const { adminAdReviews, decideAdminAdReview } = useAppState()
  const [decision, setDecision] = useState<Decision>(null)
  const [reason, setReason] = useState('광고 문구와 이미지 정보를 다시 확인해 주세요.')
  const [processState, setProcessState] = useState<'idle' | 'processing' | 'failed'>('idle')
  const [failNext, setFailNext] = useState(false)
  const processingRef = useRef(false)
  const review = adminAdReviews.find((item) => item.id === route.params.reviewId)
  if (!review) return <AppScreen eyebrow="ADMIN / AD DETAIL" title="광고 심사"><StatusView tone="error" title="심사 항목을 찾을 수 없어요" description="잘못된 링크이거나 이미 삭제된 광고입니다." actionLabel="목록으로" onAction={() => navigation.replace('AdminAdReviews')} /></AppScreen>

  const finish = async (next: Exclude<Decision, null>) => {
    if (processingRef.current || review.status !== 'pending' || (next === 'reject' && !reason.trim())) return
    processingRef.current = true
    setDecision(null)
    setProcessState('processing')
    await new Promise((resolve) => setTimeout(resolve, 450))
    if (failNext) {
      processingRef.current = false
      setFailNext(false)
      setProcessState('failed')
      return
    }
    decideAdminAdReview(review.id, next, reason)
    processingRef.current = false
    setProcessState('idle')
  }

  if (processState === 'processing') return <AppScreen eyebrow="ADMIN / AD DETAIL" title="광고 심사"><StatusView tone="loading" title="처리 중입니다" description="중복 승인을 방지하기 위해 잠시 기다려 주세요." /></AppScreen>

  return <AppScreen eyebrow="ADMIN AD REVIEW" title={review.title} subtitle="광고 이미지와 문구 배치를 확인합니다.">
    <View style={styles.preview}><Text style={styles.previewTitle}>{review.title}</Text><Text style={styles.previewCopy}>{review.promoCopy}</Text></View>
    <AppCard><Text style={styles.section}>신청 정보</Text><Text style={styles.label}>매장</Text><Text style={styles.value}>{review.storeName}</Text><Text style={styles.label}>광고 ID</Text><Text style={styles.value}>{review.advertisementId}</Text></AppCard>
    <AppCard><Text style={styles.section}>심사 이력</Text>{(review.history ?? []).slice().reverse().map((entry, index) => <View key={`${entry.status}-${entry.at}-${index}`} style={styles.historyRow}><View style={styles.historyTop}><Text style={styles.historyStatus}>{historyLabel[entry.status]}</Text><Text style={styles.historyTime}>{new Date(entry.at).toLocaleString('ko-KR')}</Text></View>{entry.reason ? <Text style={styles.historyReason}>{entry.reason}</Text> : null}</View>)}</AppCard>
    {review.status === 'pending' ? <>
      {processState === 'failed' ? <StatusView tone="error" title="처리하지 못했어요" description="처리에 실패했습니다. 신청 상태는 변경되지 않았습니다." actionLabel="다시 검토" onAction={() => setProcessState('idle')} /> : null}
      <View style={styles.presets}>{rejectionPresets.map((preset) => <Chip key={preset} label={preset} selected={reason === preset} onPress={() => setReason(preset)} />)}</View>
      <FormField label="반려 사유" multiline value={reason} onChangeText={setReason} error={decision === 'reject' && !reason.trim() ? '반려 사유를 입력해 주세요.' : undefined} />
      <View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="반려" onPress={() => setDecision('reject')} /><AppButton style={styles.button} label="승인" onPress={() => setDecision('approve')} /></View>
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label={failNext ? '다음 처리: 실패 Fixture' : '개발 모드: 다음 처리 실패'} onPress={() => setFailNext((value) => !value)} /> : null}
    </> : <StatusView tone={review.status === 'approved' ? 'success' : 'error'} title={review.status === 'approved' ? '광고 초안 검토가 완료되었습니다' : '광고 초안이 반려되었습니다'} description={review.reason ?? '실제 게시나 Backend 상태는 변경되지 않았습니다.'} actionLabel="심사 목록" onAction={() => navigation.navigate('AdminAdReviews')} />}
    <AppCard style={styles.notice}><StatusBadge label="권한 안내" tone="orange" /><Text style={styles.noticeText}>운영 환경에서는 Backend role 검증·감사 로그·멱등성 키가 필요합니다. 이 화면 상태를 권한 근거로 사용하지 않습니다.</Text></AppCard>
    <ConfirmModal visible={decision === 'approve'} title="광고를 승인할까요?" description="로컬 개발 상태만 변경되며 실제 게시 요청은 전송하지 않습니다." confirmLabel="승인" onCancel={() => setDecision(null)} onConfirm={() => void finish('approve')} />
    <ConfirmModal visible={decision === 'reject'} danger title="광고를 반려할까요?" description={reason.trim() || '반려 사유를 먼저 입력해 주세요.'} confirmLabel="반려" onCancel={() => setDecision(null)} onConfirm={() => void finish('reject')} />
  </AppScreen>
}

const styles = StyleSheet.create({
  preview: { minHeight: 390, justifyContent: 'flex-end', padding: spacing.xl, borderRadius: radius.lg, backgroundColor: colors.brown },
  demo: { color: colors.yellow, fontSize: 11, fontWeight: '900' },
  previewTitle: { color: colors.white, marginTop: spacing.sm, fontSize: 27, fontWeight: '900' },
  previewCopy: { color: colors.orangeSoft, marginTop: spacing.sm, fontSize: 14 },
  section: { color: colors.brown, marginBottom: spacing.md, fontSize: 16, fontWeight: '900' },
  label: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 11 },
  value: { color: colors.brown, marginTop: 3, fontSize: 13, fontWeight: '800' },
  presets: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  historyRow: { paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line },
  historyTop: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  historyStatus: { color: colors.brown, fontSize: 12, fontWeight: '900' },
  historyTime: { color: colors.brownSoft, fontSize: 10 },
  historyReason: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 16 },
  actions: { flexDirection: 'row', gap: spacing.sm },
  button: { flex: 1 },
  notice: { gap: spacing.sm, backgroundColor: colors.orangeSoft },
  noticeText: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
})
