import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'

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

type Props = NativeStackScreenProps<RootStackParamList, 'AdminApplicationDetail'>
export function AdminApplicationDetailScreen({ navigation, route }: Props) {
  const { ownerApplication, ownerApplicationStatus, setMockOwnerApplicationStatus } = useAppState()
  const [action, setAction] = useState<'approve' | 'reject' | null>(null)
  const [reason, setReason] = useState('제출한 사업자 정보와 상호명을 다시 확인해 주세요.')
  const [processing, setProcessing] = useState(false)
  const [failed, setFailed] = useState(false)
  if (route.params.applicationId !== 'current' || !ownerApplication) return <AppScreen title="신청 상세"><StatusView tone="error" title="신청서를 찾을 수 없어요" description="잘못된 신청 ID이거나 로컬 신청 정보가 없습니다." actionLabel="신청 목록" onAction={() => navigation.replace('AdminApplications')} /></AppScreen>
  const finish = (status: 'approved' | 'rejected') => { setAction(null); setProcessing(true); setFailed(false); setTimeout(() => { setMockOwnerApplicationStatus(status, status === 'rejected' ? reason.trim() : undefined); setProcessing(false) }, 600) }
  if (processing) return <AppScreen title="심사 처리"><StatusView tone="loading" title="심사 결과를 반영하고 있어요" description="중복 처리를 막기 위해 버튼을 잠시 비활성화했습니다." /></AppScreen>
  if (failed) return <AppScreen title="심사 처리 실패"><StatusView tone="error" title="심사 결과를 반영하지 못했어요" description="신청 상태는 변경되지 않았습니다." actionLabel="다시 검토" onAction={() => setFailed(false)} /></AppScreen>
  const done = ownerApplicationStatus === 'approved' || ownerApplicationStatus === 'rejected'
  return <AppScreen eyebrow="ADMIN REVIEW MOCK" title={ownerApplication.truckName} subtitle="실제 관리자 인증·서버 권한 검사가 없는 개발용 화면입니다.">
    <AppCard style={styles.top}><StatusBadge label={ownerApplicationStatus === 'pending' ? '심사 대기' : ownerApplicationStatus === 'approved' ? '승인 완료' : '반려 완료'} tone={ownerApplicationStatus === 'approved' ? 'green' : ownerApplicationStatus === 'rejected' ? 'red' : 'orange'} /><Text style={styles.id}>신청 ID · current</Text></AppCard>
    <AppCard><Text style={styles.section}>제출된 사업자 정보</Text>{[['대표자', ownerApplication.representativeName], ['사업자등록번호', ownerApplication.businessNumber], ['상호명', ownerApplication.truckName], ['카테고리', ownerApplication.category], ['영업 지역', ownerApplication.operatingArea]].map(([label, value]) => <View key={label} style={styles.row}><Text style={styles.label}>{label}</Text><Text style={styles.value}>{value}</Text></View>)}</AppCard>
    <AppCard><Text style={styles.section}>제출 증빙</Text>{ownerApplication.evidenceImageUri ? <Image source={{ uri: ownerApplication.evidenceImageUri }} style={styles.evidence} /> : <StatusView tone="empty" title="증빙 이미지 없음" description="제출된 이미지가 없습니다." />}</AppCard>
    {!done ? <><AppCard style={styles.form}><Text style={styles.section}>반려 사유</Text><FormField label="사유" multiline value={reason} onChangeText={setReason} error={action === 'reject' && !reason.trim() ? '반려 사유를 입력해 주세요.' : undefined} /></AppCard><View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="반려" onPress={() => setAction('reject')} /><AppButton style={styles.button} label="승인" onPress={() => setAction('approve')} /></View>{__DEV__ ? <AppButton variant="ghost" label="개발 모드: 처리 실패 화면" onPress={() => setFailed(true)} /> : null}</> : <StatusView tone="success" title={ownerApplicationStatus === 'approved' ? '승인 처리가 완료됐어요' : '반려 처리가 완료됐어요'} description="같은 Mock 저장소의 점주 신청 상태에도 반영되었습니다. 중복 처리는 차단됩니다." actionLabel="점주 상태 확인" onAction={() => navigation.navigate('OwnerApplicationStatus')} />}
    <ConfirmModal visible={action === 'approve'} title="이 신청을 승인할까요?" description="Mock 점주 신청 상태가 승인으로 변경됩니다. 실제 권한은 부여되지 않습니다." confirmLabel="승인" onCancel={() => setAction(null)} onConfirm={() => finish('approved')} />
    <ConfirmModal visible={action === 'reject'} danger title="이 신청을 반려할까요?" description={reason.trim() ? `반려 사유: ${reason}` : '반려 사유를 먼저 입력해 주세요.'} confirmLabel="반려" onCancel={() => setAction(null)} onConfirm={() => { if (reason.trim()) finish('rejected') }} />
  </AppScreen>
}
const styles = StyleSheet.create({ top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }, id: { color: colors.brownSoft, fontSize: 10 }, section: { color: colors.brown, marginBottom: spacing.md, fontSize: 16, fontWeight: '900' }, row: { flexDirection: 'row', gap: spacing.md, justifyContent: 'space-between', paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line }, label: { color: colors.brownSoft, fontSize: 12 }, value: { flex: 1, color: colors.brown, fontSize: 13, fontWeight: '800', textAlign: 'right' }, evidence: { width: '100%', height: 240, borderRadius: radius.md, resizeMode: 'cover' }, form: { gap: spacing.sm }, actions: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 } })
