import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { useState } from 'react'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { AppButton } from '../../components/AppButton'
import { StatusView } from '../../components/StatusView'
import { canAdminProcess } from '../../features/ownerApplication/model'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'AdminDashboard'>

export function AdminDashboardScreen({ navigation }: Props) {
  const [allowed, setAllowed] = useState(true)
  const { adminApplicationStates } = useAppState()
  const pendingCount = adminApplicationStates.filter((state) => canAdminProcess(state.status)).length
  const approvedCount = adminApplicationStates.filter((state) => state.status === 'approved' && state.approvalSource === 'administrator').length
  if (!allowed) return <AppScreen eyebrow="ADMIN DEMO" title="관리자 접근"><StatusView tone="locked" title="관리자 권한이 없습니다" description="UI 상태만으로 관리자 권한을 신뢰하지 않습니다. 실제 서비스에서는 Backend 역할 검사가 필요합니다." actionLabel="개발 데모로 돌아가기" onAction={() => setAllowed(true)} /></AppScreen>
  return (
    <AppScreen eyebrow="ADMIN DEMO" title="관리자 대시보드" subtitle="실제 관리자 권한이나 API가 연결되지 않은 화면입니다.">
      <View style={styles.metrics}><AppCard style={styles.metric}><Text style={styles.label}>예외 확인 대기</Text><Text style={styles.value}>{pendingCount}</Text></AppCard><AppCard style={styles.metric}><Text style={styles.label}>관리자 승인 완료</Text><Text style={styles.value}>{approvedCount}</Text></AppCard></View>
      <Pressable onPress={() => navigation.navigate('AdminApplications')}><AppCard style={styles.row}><View style={styles.icon}><MaterialCommunityIcons name="clipboard-account-outline" size={27} color={colors.orange} /></View><View style={styles.copy}><Text style={styles.title}>예외 신청 목록</Text><Text style={styles.text}>자동 승인 불가·추가 확인·보완 요청 건만 검토합니다.</Text></View><MaterialCommunityIcons name="chevron-right" size={23} color={colors.brownSoft} /></AppCard></Pressable>
      <Pressable onPress={() => navigation.navigate('AdminAdReviews')}><AppCard style={styles.row}><View style={styles.icon}><MaterialCommunityIcons name="advertisements" size={27} color={colors.orange} /></View><View style={styles.copy}><Text style={styles.title}>광고 승인 데모</Text><Text style={styles.text}>광고 미리보기와 승인·반려 상태를 확인합니다.</Text></View><MaterialCommunityIcons name="chevron-right" size={23} color={colors.brownSoft} /></AppCard></Pressable>
      <AppCard style={styles.notice}><Text style={styles.noticeTitle}>관리자 보안 안내</Text><Text style={styles.noticeText}>실서비스에서는 관리자 역할 확인, 감사 로그, 재인증과 최소 권한 정책이 필요합니다.</Text></AppCard>
      {__DEV__ ? <AppButton variant="ghost" label="개발 모드: 권한 없음 화면" onPress={() => setAllowed(false)} /> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  metrics: { flexDirection: 'row', gap: spacing.md },
  metric: { flex: 1, backgroundColor: colors.orangeSoft },
  label: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  value: { color: colors.brown, marginTop: spacing.sm, fontSize: 34, fontWeight: '900' },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  icon: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderRadius: 24, backgroundColor: colors.orangeSoft },
  copy: { flex: 1 },
  title: { color: colors.brown, fontWeight: '900' },
  text: { color: colors.brownSoft, marginTop: 4, fontSize: 12 },
  notice: { backgroundColor: colors.greenSoft },
  noticeTitle: { color: colors.brown, fontWeight: '900' },
  noticeText: { color: colors.brownSoft, marginTop: 6, fontSize: 12, lineHeight: 19 },
})
