import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusBadge } from '../../components/StatusBadge'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerProfileSettings'>

export function OwnerProfileSettingsScreen({ navigation }: Props) {
  const { account, ownerApplication, ownerApplicationStatus } = useAppState()
  const rows = [
    ['점주 신청 상태', 'OwnerApplicationStatus'],
    ['일반 계정 설정', 'AccountSettings'],
    ['공통 상태 UI 확인', 'UIStateGallery'],
  ] as const
  return <AppScreen title="점주 프로필·설정" subtitle="계정과 점주 신청 상태를 확인합니다.">
    <AppCard style={styles.profile}><View style={styles.avatar}><Text style={styles.avatarText}>🦫</Text></View><View style={styles.flex}><Text style={styles.name}>{account?.displayName ?? '로그인 정보 없음'}</Text><Text style={styles.meta}>{ownerApplication?.truckName ?? '등록된 푸드트럭 없음'}</Text></View><StatusBadge tone={ownerApplicationStatus === 'approved' ? 'green' : 'orange'} label={ownerApplicationStatus === 'approved' ? '승인 데모' : '승인 필요'} /></AppCard>
    {rows.map(([label, route]) => <Pressable accessibilityRole="button" key={label} onPress={() => navigation.navigate(route)}><AppCard style={styles.row}><Text style={styles.rowLabel}>{label}</Text><MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} /></AppCard></Pressable>)}
    <AppCard style={styles.notice}><Text style={styles.noticeTitle}>권한 안내</Text><Text style={styles.noticeText}>이 화면의 승인 표시는 Mock UI 상태입니다. 실제 점주 권한은 추후 Backend의 인증된 응답으로만 판단해야 합니다.</Text></AppCard>
  </AppScreen>
}

const styles = StyleSheet.create({ profile: { flexDirection: 'row', alignItems: 'center', gap: spacing.md }, avatar: { width: 54, height: 54, alignItems: 'center', justifyContent: 'center', borderRadius: 27, backgroundColor: colors.orangeSoft }, avatarText: { fontSize: 28 }, flex: { flex: 1 }, name: { color: colors.brown, fontSize: 16, fontWeight: '900' }, meta: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }, rowLabel: { color: colors.brown, fontSize: 14, fontWeight: '800' }, notice: { backgroundColor: colors.greenSoft }, noticeTitle: { color: colors.brown, fontWeight: '900' }, noticeText: { color: colors.brownSoft, marginTop: 6, fontSize: 12, lineHeight: 19 } })
