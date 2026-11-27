import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { useAppState, type OwnerApplicationStatus } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

const items = [
  ['heart-outline', '내가 찜한 푸드트럭'], ['bell-outline', '알림 설정'], ['book-open-outline', '이용 가이드'], ['headset', '고객센터'], ['information-outline', '앱 정보'],
] as const

export function CustomerProfileScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { account, ownerApplicationStatus } = useAppState()

  const ownerStatus: Record<OwnerApplicationStatus, { label: string; description: string; button: string }> = {
    'not-applied': { label: '점주 미신청', description: '사업자·푸드트럭 정보를 제출하면 점주 심사가 시작됩니다.', button: '점주 등록 신청' },
    pending: { label: '점주 심사 대기', description: '신청 정보를 검토하고 있습니다. 승인 전에는 점주 관리 화면을 사용할 수 없습니다.', button: '신청 상태 확인' },
    approved: { label: '점주 승인', description: '점주 관리 기능을 사용할 수 있습니다.', button: '점주 대시보드 열기' },
    rejected: { label: '점주 신청 반려', description: '반려 사유를 확인하고 정보를 수정할 수 있습니다.', button: '반려 사유 확인' },
    resubmittable: { label: '재신청 가능', description: '정보와 증빙 자료를 수정한 뒤 다시 신청해 주세요.', button: '정보 수정·재신청' },
  }

  const openOwnerFlow = () => {
    if (!account) {
      navigation.navigate('OwnerLogin', { intent: 'owner-application' })
      return
    }
    if (ownerApplicationStatus === 'not-applied' || ownerApplicationStatus === 'resubmittable') {
      navigation.navigate('OwnerRegistration')
      return
    }
    if (ownerApplicationStatus === 'approved') {
      navigation.navigate('OwnerTabs')
      return
    }
    navigation.navigate('OwnerApplicationStatus')
  }

  const openItem = (label: string) => {
    if (label === '내가 찜한 푸드트럭') navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })
    else if (label === '알림 설정') navigation.navigate('CustomerInfo', { page: 'notification-settings' })
    else if (label === '이용 가이드') navigation.navigate('CustomerInfo', { page: 'guide' })
    else if (label === '고객센터') navigation.navigate('CustomerInfo', { page: 'support' })
    else navigation.navigate('CustomerInfo', { page: 'app-info' })
  }

  return (
    <AppScreen title="내 정보">
      <View style={styles.profile}><View style={styles.avatar}><MaterialCommunityIcons name="account" size={42} color={colors.brownSoft} /></View><Text style={styles.name}>{account?.displayName ?? '소비자 님'}</Text><Text style={styles.caption}>{account ? `${account.provider === 'kakao' ? '카카오' : '네이버'} Mock 계정으로 로그인됨` : '로그인 없이 둘러보는 중이에요'}</Text></View>
      <AppCard style={styles.menu}>
        {items.map(([icon, label], index) => <Pressable accessibilityRole="button" onPress={() => openItem(label)} key={label} style={[styles.item, index < items.length - 1 && styles.itemLine]}><MaterialCommunityIcons name={icon} size={21} color={colors.brown} /><Text style={styles.itemText}>{label}</Text><MaterialCommunityIcons name="chevron-right" size={21} color={colors.brownSoft} /></Pressable>)}
      </AppCard>
      {account ? (
        <View style={styles.ownerBox}>
          <Text style={styles.ownerEyebrow}>점주 권한 상태</Text>
          <Text style={styles.ownerTitle}>{ownerStatus[ownerApplicationStatus].label}</Text>
          <Text style={styles.ownerText}>{ownerStatus[ownerApplicationStatus].description}</Text>
          <AppButton label={ownerStatus[ownerApplicationStatus].button} variant="green" onPress={openOwnerFlow} />
          <Pressable accessibilityRole="button" onPress={() => navigation.navigate('AccountSettings')}><Text style={styles.logout}>계정 설정·로그아웃</Text></Pressable>
        </View>
      ) : (
        <View style={styles.ownerBox}>
          <Text style={styles.ownerTitle}>계정으로 더 편리하게 이용하세요</Text>
          <Text style={styles.ownerText}>카카오 또는 네이버로 일반 계정을 만들 수 있습니다. 푸드트럭 운영은 로그인 후 별도로 신청합니다.</Text>
          <AppButton label="카카오·네이버 로그인" variant="green" onPress={() => navigation.navigate('OwnerLogin', { intent: 'profile' })} />
          <Pressable accessibilityRole="button" onPress={openOwnerFlow}><Text style={styles.ownerApply}>로그인하고 점주 등록 신청 →</Text></Pressable>
        </View>
      )}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  profile: { alignItems: 'center', paddingVertical: spacing.lg },
  avatar: { width: 82, height: 82, alignItems: 'center', justifyContent: 'center', borderRadius: 41, backgroundColor: colors.orangeSoft },
  name: { color: colors.brown, marginTop: spacing.md, fontSize: 20, fontWeight: '900' },
  caption: { color: colors.brownSoft, marginTop: 4, fontSize: 12 },
  menu: { paddingVertical: 4 },
  item: { minHeight: 54, flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  itemLine: { borderBottomWidth: 1, borderBottomColor: colors.line },
  itemText: { flex: 1, color: colors.brown, fontSize: 14, fontWeight: '700' },
  ownerBox: { gap: spacing.sm, padding: spacing.lg, borderRadius: 20, backgroundColor: colors.greenSoft },
  ownerEyebrow: { color: colors.green, fontSize: 11, fontWeight: '900' },
  ownerTitle: { color: colors.brown, fontSize: 17, fontWeight: '900' },
  ownerText: { color: colors.brownSoft, marginBottom: spacing.sm, fontSize: 13, lineHeight: 20 },
  ownerApply: { color: colors.orange, marginTop: spacing.xs, fontSize: 12, fontWeight: '900', textAlign: 'center' },
  logout: { color: colors.brownSoft, marginTop: spacing.xs, fontSize: 12, fontWeight: '800', textAlign: 'center', textDecorationLine: 'underline' },
})
