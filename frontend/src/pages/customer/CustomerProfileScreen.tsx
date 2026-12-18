import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused, useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { OfflineBanner } from '../../components/OfflineBanner'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { isOwnerApproved } from '../../features/ownerApplication/model'
import { ownerStatusPresentation } from '../../features/ownerApplication/statusPresentation'
import { isDevArchiveReviewEnabled } from '../../features/ownerApi/archiveReviewTarget'
import { isDevRc2ResultReviewEnabled } from '../../features/ownerApi/rc2ResultReviewTarget'
import { AppButton } from '../../components/AppButton'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

const items = [
  ['heart-outline', '내가 찜한 푸드트럭'],
  ['bell-ring-outline', '알림 센터'],
  ['bell-outline', '알림 설정'],
  ['book-open-page-variant-outline', '이용 가이드'],
  ['headset', '고객센터'],
  ['information-outline', '앱 정보'],
] as const

export function CustomerProfileScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const {
    account,
    profileAlias,
    ownerApplicationStatus,
    ownerApiMode,
    hasOwnerAccess,
    backendOwnerLoading,
    backendOwnerError,
    backendOwnerStores,
    refreshBackendOwnerStores,
  } = useAppState()

  const openOwnerFlow = () => {
    if (!account) { navigation.navigate('OwnerLogin', { intent: 'owner-application' }); return }
    if (ownerApiMode === 'backend') {
      if (backendOwnerLoading) return
      if (hasOwnerAccess) { navigation.navigate('OwnerTabs'); return }
      if (backendOwnerError === 'authentication') { navigation.navigate('OwnerLogin', { intent: 'owner-application' }); return }
      if (backendOwnerError) { refreshBackendOwnerStores(); return }
      navigation.navigate('OwnerRegistration')
      return
    }
    if (ownerApplicationStatus === 'not-applied' || ownerApplicationStatus === 'resubmittable' || ownerApplicationStatus === 'supplement-requested' || ownerApplicationStatus === 'verification-failed') { navigation.navigate('OwnerRegistration'); return }
    if (isOwnerApproved(ownerApplicationStatus)) { navigation.navigate('OwnerTabs'); return }
    navigation.navigate('OwnerApplicationStatus')
  }

  const openItem = (label: string) => {
    if (label === '내가 찜한 푸드트럭') navigation.navigate('CustomerTabs', { screen: 'CustomerFavorites' })
    else if (label === '알림 센터') navigation.navigate('CustomerInfo', { page: 'notifications' })
    else if (label === '알림 설정') navigation.navigate('CustomerInfo', { page: 'notification-settings' })
    else if (label === '이용 가이드') navigation.navigate('CustomerInfo', { page: 'guide' })
    else if (label === '고객센터') navigation.navigate('CustomerInfo', { page: 'support' })
    else navigation.navigate('CustomerInfo', { page: 'app-info' })
  }

  const ownerButtonLabel = ownerApiMode === 'backend'
    ? backendOwnerLoading
      ? '점주 권한 확인 중…'
      : hasOwnerAccess
        ? '점주 스튜디오 열기'
        : backendOwnerError === 'authentication'
          ? '다시 로그인'
          : backendOwnerError
            ? '매장 권한 다시 조회'
            : '사업자 확인·점주 등록'
    : ownerApplicationStatus === 'not-applied'
      ? '점주 등록 신청'
      : isOwnerApproved(ownerApplicationStatus)
        ? '점주 대시보드 열기'
        : ownerApplicationStatus === 'resubmittable' || ownerApplicationStatus === 'supplement-requested' || ownerApplicationStatus === 'verification-failed'
          ? '정보 수정·재신청'
          : '신청 상태 확인'

  const ownerSectionTitle = !account
    ? '푸드트럭을 운영하고 계신가요?'
    : ownerApiMode === 'backend'
      ? backendOwnerLoading
        ? '매장 관리 권한을 확인하고 있어요'
        : hasOwnerAccess
          ? `관리 매장 ${backendOwnerStores.length}곳 권한 확인됨`
          : backendOwnerError
            ? '매장 권한을 확인하지 못했어요'
            : '등록된 관리 매장이 아직 없어요'
      : ownerStatusPresentation[ownerApplicationStatus].label

  const ownerSectionDescription = !account
    ? '점주 등록을 시작하고 신청 절차를 확인해 보세요.'
    : ownerApiMode === 'backend'
      ? backendOwnerLoading
        ? '서버에서 현재 계정의 매장 관리 권한을 조회하고 있습니다.'
        : hasOwnerAccess
          ? '이미 점주 권한이 확인되어 사업자 등록을 반복하지 않고 바로 점주 화면으로 이동할 수 있어요.'
          : backendOwnerError
            ? '네트워크 또는 세션 상태를 확인한 뒤 권한을 다시 조회해 주세요.'
            : '사업자 진위확인 후 별도 매장 관리 권한 부여가 완료되면 점주 화면이 열립니다.'
      : ownerStatusPresentation[ownerApplicationStatus].description

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      {focused ? <StatusBar style="dark" /> : null}
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.content}>
        <View style={[styles.header, winter && styles.winterHeader]}>
          <View style={styles.headerCopy}><Text style={[styles.eyebrow, winter && styles.winterEyebrow]}>{winter ? '❄ WINTER · MY TRUCKSEKWON' : 'MY TRUCKSEKWON'}</Text><Text style={[styles.title, winter && styles.winterTitle]}>내 정보</Text></View>{winter ? <TrukuIllustration mood="excited" christmasPose="thumbs-up" size={48} /> : <TrukuIllustration mood="excited" size={48} />}
          <Pressable accessibilityRole="button" accessibilityLabel="계정 설정" onPress={() => account ? navigation.navigate('AccountSettings') : navigation.navigate('CustomerInfo', { page: 'app-info' })} style={styles.settingsButton}>
            <MaterialCommunityIcons name="cog-outline" size={23} color={premiumColors.ink} />
          </Pressable>
        </View>

        <OfflineBanner />
        <View style={styles.profile}>
          <View style={styles.avatar}><MaterialCommunityIcons name="account-outline" size={42} color={premiumColors.inkMuted} /></View>
          <Text style={styles.name}>{profileAlias || account?.displayName.replace('테스트 사용자', '예시 사용자') || '소비자 님'}</Text>
          <Text style={styles.caption}>{account?.provider === 'email' ? '테스트 점주 이메일 계정으로 이용 중' : account ? `${account.provider === 'kakao' ? '카카오' : '네이버'} 계정으로 이용 중` : '로그인 없이 둘러보는 중이에요'}</Text>
        </View>
        {isDevArchiveReviewEnabled() && account?.provider === 'email' ? <AppButton label="X-024 비게시 결과 보기" onPress={() => navigation.navigate('OwnerArchiveReview')} /> : null}
        {isDevRc2ResultReviewEnabled() ? <AppButton variant="secondary" label="RC2 결과 조회 (읽기 전용)" onPress={() => navigation.navigate('OwnerRc2ResultReview')} /> : null}

        <View style={styles.menu}>
          {items.map(([icon, label], index) => (
            <Pressable accessibilityRole="button" onPress={() => openItem(label)} key={label} style={[styles.item, index < items.length - 1 && styles.itemLine]}>
              <MaterialCommunityIcons name={icon} size={20} color={premiumColors.ink} />
              <Text style={styles.itemText}>{label}</Text>
              <MaterialCommunityIcons name="chevron-right" size={21} color={premiumColors.inkMuted} />
            </Pressable>
          ))}
        </View>

        <View style={styles.guide}><ChristmasBackdrop scene="profile" style={{opacity: 0.22}} /><ChristmasHeroTrim />
          <View style={styles.guideCopy}>
            <Text style={styles.guideEyebrow}>{winter ? 'WINTER STREET FOOD GUIDE' : 'STREET FOOD GUIDE'}</Text>
            <Text style={styles.guideTitle}>푸드트럭을{`\n`}더 가깝게 즐기는 방법</Text>
          </View>
          <TrukuIllustration mood="hello" christmasPose="star" size={128} style={styles.guideTruku} />
          <Pressable accessibilityRole="button" accessibilityLabel="이용 가이드 열기" onPress={() => navigation.navigate('CustomerInfo', { page: 'guide' })} style={styles.guideButton}><MaterialCommunityIcons name="arrow-right" size={20} color={premiumColors.ink} /></Pressable>
        </View>

        <View style={styles.ownerBox}>
          <Text style={styles.ownerEyebrow}>OWNER ACCESS</Text>
          <Text style={styles.ownerTitle}>{ownerSectionTitle}</Text>
          <Text style={styles.ownerText}>{ownerSectionDescription}</Text>
          <Pressable accessibilityRole="button" disabled={ownerApiMode === 'backend' && backendOwnerLoading} onPress={openOwnerFlow} style={styles.ownerButton}><Text style={styles.ownerButtonText}>{account ? ownerButtonLabel : '카카오 로그인 후 시작'}</Text><MaterialCommunityIcons name="arrow-right" size={18} color={premiumColors.white} /></Pressable>
          {account && ownerApiMode === 'backend' && !hasOwnerAccess && !backendOwnerLoading ? <Pressable accessibilityRole="button" onPress={refreshBackendOwnerStores}><Text style={styles.accountLink}>매장 관리 권한 다시 조회</Text></Pressable> : null}
          {account ? <Pressable accessibilityRole="button" onPress={() => navigation.navigate('AccountSettings')}><Text style={styles.accountLink}>계정 설정·로그아웃</Text></Pressable> : null}
        </View>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  winterHeader: { gap: 8, paddingTop: 8, paddingBottom: 12, flexGrow: 0, flexShrink: 0, borderBottomWidth: 1, borderBottomColor: '#DCC39A' },
  winterTitle: { color: '#244C3B' },
  winterEyebrow: { color: '#8A5337' },

  safeArea: { flex: 1, backgroundColor: premiumColors.canvas },
  content: { width: '100%', maxWidth: 720, alignSelf: 'center', paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.xxl, gap: premiumSpacing.xl },
  headerCopy: { flex: 1, minWidth: 0 },
  header: { minHeight: 58, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  eyebrow: { color: premiumColors.accent, fontSize: 9, fontWeight: '900', letterSpacing: 1.4 },
  title: { color: premiumColors.ink, marginTop: 2, fontSize: 28, fontWeight: '900', letterSpacing: -1 },
  settingsButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.border, borderRadius: 22, backgroundColor: premiumColors.paper },
  profile: { alignItems: 'center', paddingVertical: premiumSpacing.sm },
  avatar: { width: 78, height: 78, alignItems: 'center', justifyContent: 'center', borderRadius: 39, backgroundColor: '#E9DDD4' },
  name: { color: premiumColors.ink, marginTop: premiumSpacing.md, fontSize: 20, fontWeight: '900', letterSpacing: -0.5 },
  caption: { color: premiumColors.inkMuted, marginTop: 4, fontSize: 11 },
  menu: { paddingHorizontal: premiumSpacing.md, borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.control, backgroundColor: premiumColors.paper },
  item: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.md },
  itemLine: { borderBottomWidth: 1, borderBottomColor: premiumColors.borderSoft },
  itemText: { flex: 1, color: premiumColors.ink, fontSize: 13, fontWeight: '700' },
  guide: { minHeight: 176, justifyContent: 'center', overflow: 'hidden', padding: premiumSpacing.lg, borderWidth: 1, borderColor: '#F1D8BF', borderRadius: premiumRadius.card, backgroundColor: '#FFF0DE' },
  guideCopy: { zIndex: 1, width: '62%' },
  guideEyebrow: { color: premiumColors.accentDark, fontSize: 8, fontWeight: '900', letterSpacing: 1.3 },
  guideTitle: { color: premiumColors.ink, marginTop: premiumSpacing.xs, fontSize: 21, lineHeight: 28, fontWeight: '900', letterSpacing: -0.7 },
  guideTruku: { position: 'absolute', right: 22, bottom: -6 },
  guideButton: { position: 'absolute', right: premiumSpacing.md, bottom: premiumSpacing.md, width: 40, height: 40, zIndex: 2, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: 20, backgroundColor: premiumColors.paper },
  ownerBox: { gap: premiumSpacing.sm, padding: premiumSpacing.lg, borderLeftWidth: 3, borderLeftColor: premiumColors.sage, backgroundColor: premiumColors.sageSoft },
  ownerEyebrow: { color: premiumColors.sage, fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  ownerTitle: { color: premiumColors.ink, fontSize: 17, fontWeight: '900', letterSpacing: -0.45 },
  ownerText: { color: premiumColors.inkMuted, fontSize: 12, lineHeight: 19 },
  ownerButton: { minHeight: 50, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: premiumSpacing.xs, marginTop: premiumSpacing.xs, borderRadius: premiumRadius.control, backgroundColor: premiumColors.ink },
  ownerButtonText: { color: premiumColors.white, fontSize: 12, fontWeight: '900' },
  accountLink: { color: premiumColors.inkMuted, paddingVertical: premiumSpacing.xs, fontSize: 11, fontWeight: '700', textAlign: 'center', textDecorationLine: 'underline' },
})
