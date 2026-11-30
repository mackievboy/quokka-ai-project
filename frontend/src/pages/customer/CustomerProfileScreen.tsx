import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { isOwnerApproved } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

const items = [
  ['heart-outline', '내가 찜한 푸드트럭'], ['bell-outline', '알림 설정'], ['book-open-outline', '이용 가이드'], ['headset', '고객센터'], ['information-outline', '앱 정보'],
] as const

export function CustomerProfileScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { account, ownerApplicationStatus } = useAppState()

  const openOwnerFlow = () => {
    if (!account) {
      navigation.navigate('OwnerLogin', { intent: 'owner-application' })
      return
    }
    if (ownerApplicationStatus === 'not-applied' || ownerApplicationStatus === 'resubmittable' || ownerApplicationStatus === 'supplement-requested' || ownerApplicationStatus === 'verification-failed') {
      navigation.navigate('OwnerRegistration')
      return
    }
    if (isOwnerApproved(ownerApplicationStatus)) {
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

  const ownerButtonLabel = ownerApplicationStatus === 'not-applied'
    ? '점주 등록 신청'
    : isOwnerApproved(ownerApplicationStatus)
      ? '점주 대시보드 열기'
      : ownerApplicationStatus === 'resubmittable' || ownerApplicationStatus === 'supplement-requested' || ownerApplicationStatus === 'verification-failed'
        ? '정보 수정·재신청'
        : '신청 상태 확인'

  return (
    <AppScreen title="내 정보">
      <View style={styles.profile}><View style={styles.avatar}><MaterialCommunityIcons name="account" size={42} color={colors.brownSoft} /></View><Text style={styles.name}>{account?.displayName ?? '소비자 님'}</Text><Text style={styles.caption}>{account ? `${account.provider === 'kakao' ? '카카오' : '네이버'} Mock 계정으로 로그인됨` : '로그인 없이 둘러보는 중이에요'}</Text></View>
      <AppCard style={styles.menu}>
        {items.map(([icon, label], index) => <Pressable accessibilityRole="button" onPress={() => openItem(label)} key={label} style={[styles.item, index < items.length - 1 && styles.itemLine]}><MaterialCommunityIcons name={icon} size={21} color={colors.brown} /><Text style={styles.itemText}>{label}</Text><MaterialCommunityIcons name="chevron-right" size={21} color={colors.brownSoft} /></Pressable>)}
      </AppCard>
      {account ? (
        <View style={styles.ownerBox}>
          <Text style={styles.ownerEyebrow}>점주 권한 상태</Text>
          <Text style={styles.ownerTitle}>{ownerStatusPresentation[ownerApplicationStatus].label}</Text>
          <Text style={styles.ownerText}>{ownerStatusPresentation[ownerApplicationStatus].description}</Text>
          <AppButton label={ownerButtonLabel} variant="green" onPress={openOwnerFlow} />
          <Pressable accessibilityRole="button" onPress={() => navigation.navigate('AccountSettings')}><Text style={styles.logout}>계정 설정·로그아웃</Text></Pressable>
        </View>
      ) : (
        <View style={styles.ownerBox}>
          <Text style={styles.ownerTitle}>계정으로 더 편리하게 이용하세요</Text>
          <Text style={styles.ownerText}>1차 지원 대상인 카카오 Mock 계정으로 로그인할 수 있습니다. 소비자 공개 조회는 로그인 없이 계속 이용할 수 있습니다.</Text>
          <AppButton label="카카오 로그인" variant="green" onPress={() => navigation.navigate('OwnerLogin', { intent: 'profile' })} />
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
