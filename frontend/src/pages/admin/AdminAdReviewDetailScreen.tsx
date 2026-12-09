import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useRef, useState } from 'react'
import { ImageBackground, StyleSheet, Text, View } from 'react-native'

import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { FormField } from '../../components/FormField'
import { StatusBadge } from '../../components/StatusBadge'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminAdReviewDetail'>
type Decision = 'approve' | 'reject' | null

export function AdminAdReviewDetailScreen({ navigation, route }: Props) {
  const { adminAdReviews, decideAdminAdReview } = useAppState()
  const [decision, setDecision] = useState<Decision>(null)
  const [reason, setReason] = useState('광고 문구와 이미지 정보를 다시 확인해 주세요.')
  const [processState, setProcessState] = useState<'idle' | 'processing' | 'failed'>('idle')
  const [failNext, setFailNext] = useState(false)
  const processingRef = useRef(false)
  const review = adminAdReviews.find((item) => item.id === route.params.reviewId)
  if (!review) return <AppScreen title="광고 심사"><StatusView tone="error" title="심사 항목을 찾을 수 없어요" description="잘못된 링크이거나 이미 삭제된 광고입니다." actionLabel="목록으로" onAction={() => navigation.replace('AdminAdReviews')} /></AppScreen>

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

  if (processState === 'processing') return <AppScreen title="광고 심사"><StatusView tone="loading" title="처리 중입니다" description="중복 승인을 방지하기 위해 잠시 기다려 주세요." /></AppScreen>

  return <AppScreen eyebrow="ADMIN AD REVIEW · MOCK" title={review.title} subtitle="광고 이미지와 문구 배치를 확인하는 개발용 미리보기입니다.">
    <View style={styles.preview}><ImageBackground source={premiumPhotography.editorial} resizeMode="cover" style={styles.reviewPhoto} imageStyle={styles.reviewPhotoImage}><View style={styles.photoShade} /><Text style={styles.demo}>MOCK PHOTO · 디자인 검수용</Text></ImageBackground><View style={styles.previewCopyPanel}><Text style={styles.previewTitle}>{review.title}</Text><Text style={styles.previewCopy}>{review.promoCopy}</Text></View></View>
    <AppCard><Text style={styles.section}>신청 정보</Text><Text style={styles.label}>매장</Text><Text style={styles.value}>{review.storeName}</Text><Text style={styles.label}>광고 ID</Text><Text style={styles.value}>{review.advertisementId}</Text></AppCard>
    {review.status === 'pending' ? <>
      {processState === 'failed' ? <StatusView tone="error" title="처리하지 못했어요" description="개발용 실패 상태입니다. 신청 상태는 변경되지 않았습니다." actionLabel="다시 검토" onAction={() => setProcessState('idle')} /> : null}
      <FormField label="반려 사유" multiline value={reason} onChangeText={setReason} error={decision === 'reject' && !reason.trim() ? '반려 사유를 입력해 주세요.' : undefined} />
      <View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="반려" onPress={() => setDecision('reject')} /><AppButton style={styles.button} label="승인" onPress={() => setDecision('approve')} /></View>
      {__DEV__ ? <AppButton variant="ghost" label={failNext ? '다음 처리: 실패 Fixture' : '개발 모드: 다음 처리 실패'} onPress={() => setFailNext((value) => !value)} /> : null}
    </> : <StatusView tone={review.status === 'approved' ? 'success' : 'error'} title={review.status === 'approved' ? '승인 처리된 데모 광고입니다' : '반려 처리된 데모 광고입니다'} description={review.reason ?? '실제 게시나 Backend 상태는 변경되지 않았습니다.'} actionLabel="심사 목록" onAction={() => navigation.navigate('AdminAdReviews')} />}
    <AppCard style={styles.notice}><StatusBadge label="개발용 권한" tone="orange" /><Text style={styles.noticeText}>운영 환경에서는 Backend role 검증·감사 로그·멱등성 키가 필요합니다. 이 화면 상태를 권한 근거로 사용하지 않습니다.</Text></AppCard>
    <ConfirmModal visible={decision === 'approve'} title="광고를 승인할까요?" description="로컬 개발 상태만 변경되며 실제 게시 요청은 전송하지 않습니다." confirmLabel="승인" onCancel={() => setDecision(null)} onConfirm={() => void finish('approve')} />
    <ConfirmModal visible={decision === 'reject'} danger title="광고를 반려할까요?" description={reason.trim() || '반려 사유를 먼저 입력해 주세요.'} confirmLabel="반려" onCancel={() => setDecision(null)} onConfirm={() => void finish('reject')} />
  </AppScreen>
}

const styles = StyleSheet.create({
  preview: { overflow: 'hidden', borderRadius: 24, backgroundColor: '#FFFEFB', borderWidth: 1, borderColor: '#EFDCC9' },
  reviewPhoto: { height: 236, padding: 15, justifyContent: 'flex-start' },
  reviewPhotoImage: { borderTopLeftRadius: 23, borderTopRightRadius: 23 },
  photoShade: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(25,15,7,0.17)' },
  previewCopyPanel: { paddingHorizontal: 19, paddingVertical: 21 },
  demo: { alignSelf: 'flex-start', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999, color: '#FFFFFF', backgroundColor: 'rgba(45,29,18,0.78)', fontSize: 9, fontWeight: '900' },
  previewTitle: { color: '#35241B', fontSize: 22, lineHeight: 29, fontWeight: '900' },
  previewCopy: { color: '#795A46', marginTop: 7, fontSize: 13, lineHeight: 19 },
  section: { color: colors.brown, marginBottom: spacing.md, fontSize: 16, fontWeight: '900' },
  label: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 11 },
  value: { color: colors.brown, marginTop: 3, fontSize: 13, fontWeight: '800' },
  actions: { flexDirection: 'row', gap: spacing.sm },
  button: { flex: 1 },
  notice: { gap: spacing.sm, backgroundColor: colors.orangeSoft },
  noticeText: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
})
