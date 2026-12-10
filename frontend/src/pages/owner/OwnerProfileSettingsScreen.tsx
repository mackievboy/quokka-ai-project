import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusBadge } from '../../components/StatusBadge'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { isOwnerApproved } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerProfileSettings'>

export function OwnerProfileSettingsScreen({ navigation }: Props) {
  const { account, ownerApplication, ownerApplicationStatus, ownerApprovalSource } = useAppState()
  const rows = [
    ['점주 신청 상태', 'OwnerApplicationStatus'],
    ['일반 계정 설정', 'AccountSettings'],
    ['공통 상태 UI 확인', 'UIStateGallery'],
  ] as const
  return <AppScreen eyebrow="OWNER / ACCOUNT" title="점주 프로필·설정" subtitle="계정과 등록 사업자 정보를 확인합니다.">
    <AppCard style={styles.profile}><View style={styles.avatar}><TrukuIllustration mood="hello" size={62} /></View><View style={styles.flex}><Text style={styles.name}>{account?.displayName.replace('테스트 사용자', '예시 사용자') ?? '로그인 정보 없음'}</Text><Text style={styles.meta}>{ownerApplication?.truckName ?? '등록된 푸드트럭 없음'}</Text></View><StatusBadge tone={ownerStatusPresentation[ownerApplicationStatus].tone} label={ownerStatusPresentation[ownerApplicationStatus].label} /></AppCard>
    {ownerApplication ? <AppCard style={styles.business}><Text style={styles.businessTitle}>등록 사업자 정보</Text>{[
      ['상호명', ownerApplication.businessName],
      ['가상 사업자번호', ownerApplication.businessNumber.replace(/(\d{3})(\d{2})(\d{5})/, '$1-$2-$3')],
      ['푸드트럭', ownerApplication.truckName],
      ['영업 지역', ownerApplication.operatingArea],
      ['승인 방식', ownerApprovalSource === 'administrator' ? '관리자 예외 승인' : ownerApprovalSource === 'automatic' ? '자동 승인' : '승인 전'],
    ].map(([label, value]) => <View key={label} style={styles.businessRow}><Text style={styles.businessLabel}>{label}</Text><Text style={styles.businessValue}>{value}</Text></View>)}<Text style={styles.businessHint}>실서비스 정보 조회·문서 출력은 Backend 권한 검사와 암호화 저장 계약 후 연결합니다.</Text></AppCard> : null}
    {rows.filter(([, route]) => route !== 'UIStateGallery' || (__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1')).map(([label, route]) => <Pressable accessibilityRole="button" key={label} onPress={() => navigation.navigate(route)}><AppCard style={styles.row}><Text style={styles.rowLabel}>{label}</Text><MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} /></AppCard></Pressable>)}
    <AppCard style={styles.notice}><Text style={styles.noticeTitle}>권한 안내</Text><Text style={styles.noticeText}>실제 점주 권한 확인은 준비 중입니다.</Text></AppCard>
  </AppScreen>
}

const styles = StyleSheet.create({ profile: { flexDirection: 'row', alignItems: 'center', gap: spacing.md }, avatar: { width: 62, height: 62, alignItems: 'center', justifyContent: 'center', overflow: 'hidden', borderRadius: 31, backgroundColor: colors.orangeSoft }, flex: { flex: 1 }, name: { color: colors.brown, fontSize: 16, fontWeight: '900' }, meta: { color: colors.brownSoft, marginTop: 4, fontSize: 11 }, business: { backgroundColor: colors.orangeSoft }, businessTitle: { color: colors.brown, marginBottom: spacing.sm, fontSize: 15, fontWeight: '900' }, businessRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md, paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line }, businessLabel: { color: colors.brownSoft, fontSize: 11 }, businessValue: { flex: 1, color: colors.brown, fontSize: 12, fontWeight: '800', textAlign: 'right' }, businessHint: { color: colors.brownSoft, marginTop: spacing.md, fontSize: 10, lineHeight: 16 }, row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }, rowLabel: { color: colors.brown, fontSize: 14, fontWeight: '800' }, notice: { backgroundColor: colors.greenSoft }, noticeTitle: { color: colors.brown, fontWeight: '900' }, noticeText: { color: colors.brownSoft, marginTop: 6, fontSize: 12, lineHeight: 19 } })
