import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { ActivityIndicator, Keyboard, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { useEffect, useRef, useState } from 'react'
import { SafeAreaView } from 'react-native-safe-area-context'

import { useAppState } from '../../hooks/useAppState'
import { createMockLoginRunController, type MockLoginRunController } from '../../features/auth/mockLoginRun'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { AppButton } from '../../components/AppButton'
import { FormField } from '../../components/FormField'
import { useAuthState } from '../../features/auth/AuthState'
import { isDevArchiveReviewEnabled } from '../../features/ownerApi/archiveReviewTarget'
import { isDevEmailOtpEnabled, isDevRc2ResultReviewEnabled } from '../../features/ownerApi/rc2ResultReviewTarget'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerLogin'>

export function OwnerLoginScreen({ navigation, route }: Props) {
  const winter = useSeasonalTheme().season === 'christmas'
  const { authError, authPhase, authProviderKind, signIn } = useAppState()
  const { signInWithEmailCode } = useAuthState()
  const showTestSignIn = isDevEmailOtpEnabled()
  const [email, setEmail] = useState('')
  const [emailCode, setEmailCode] = useState('')
  const intent = route.params?.intent ?? 'profile'
  const [phase, setPhase] = useState<'idle' | 'loading' | 'failed' | 'cancelled'>('idle')
  const loginRunRef = useRef<MockLoginRunController | null>(null)
  const loginAbortRef = useRef<AbortController | null>(null)
  if (!loginRunRef.current) loginRunRef.current = createMockLoginRunController()

  const cancelPendingLogin = () => {
    const hadPendingLogin = loginAbortRef.current !== null
    loginRunRef.current?.cancel()
    loginAbortRef.current?.abort()
    loginAbortRef.current = null
    return hadPendingLogin
  }

  useEffect(() => {
    const cancelOnLeave = () => { if (cancelPendingLogin()) setPhase('cancelled') }
    const unsubscribeBlur = navigation.addListener('blur', cancelOnLeave)
    const unsubscribeBeforeRemove = navigation.addListener('beforeRemove', cancelOnLeave)
    return () => {
      unsubscribeBlur()
      unsubscribeBeforeRemove()
      cancelPendingLogin()
    }
  }, [navigation])

  const continueWith = (start: (signal: AbortSignal) => Promise<boolean>, openNext: () => void, useMockDelay = false) => {
    Keyboard.dismiss()
    if (phase === 'loading' || loginAbortRef.current || loginRunRef.current?.isPending()) return
    setPhase('loading')
    const controller = new AbortController()
    loginAbortRef.current = controller
    const execute = () => {
      void start(controller.signal).then((success) => {
        if (controller.signal.aborted || loginAbortRef.current !== controller) return
        loginAbortRef.current = null
        if (!success) {
          setPhase('failed')
          return
        }
        openNext()
      }).catch(() => {
        if (!controller.signal.aborted) { loginAbortRef.current = null; setPhase('failed') }
      })
    }
    if (useMockDelay) loginRunRef.current?.start(execute, 450)
    else execute()
  }

  const continueWithKakao = (testAccount: 'primary' | 'secondary' = 'primary') => continueWith(
    signal => signIn('kakao', testAccount, signal),
    () => {
      if (intent === 'owner-application') navigation.replace('OwnerRegistration')
      else if (intent === 'rc2-review' && isDevRc2ResultReviewEnabled()) navigation.replace('OwnerRc2ResultReview')
      else navigation.replace('CustomerTabs', { screen: 'CustomerProfile' })
    },
    authProviderKind === 'mock',
  )

  const continueWithEmail = () => {
    if (!showTestSignIn || !email.trim() || !/^\d{6,10}$/u.test(emailCode)) return
    const code = emailCode
    setEmailCode('')
    const targetScreen = intent === 'rc2-review' && isDevRc2ResultReviewEnabled()
      ? 'OwnerRc2ResultReview'
      : isDevArchiveReviewEnabled()
        ? 'OwnerArchiveReview'
        : 'OwnerRc2ResultReview'
    continueWith(signal => signInWithEmailCode(email.trim(), code, signal), () => navigation.replace(targetScreen))
  }

  const continueAsGuest = () => {
    Keyboard.dismiss()
    cancelPendingLogin()
    navigation.replace('CustomerTabs')
  }

  return (
    <SafeAreaView style={styles.screen}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
      <View style={styles.visual}><ChristmasBackdrop scene="verification" /><ChristmasHeroTrim /><ChristmasTrim corner /><TrukuIllustration mood="hello" christmasPose="identity" size={210} /></View>
      <View style={styles.copy}>
        <Text style={styles.eyebrow}>{winter ? '❄ WINTER · 간편 로그인' : '간편 로그인'}</Text>
        <Text style={styles.title}>소셜 계정으로{`\n`}가볍게 시작하세요</Text>
        <Text style={styles.description}>로그인 후에도 소비자로 탐색할 수 있고, 푸드트럭 운영을 원하면 별도로 점주 등록을 신청합니다.</Text>
      </View>
      <View style={styles.buttons}>
        <Pressable accessibilityRole="button" accessibilityLabel={authProviderKind === 'mock' ? '미리보기로 계속하기' : '카카오로 계속하기'} accessibilityState={{ disabled: phase === 'loading' }} disabled={phase === 'loading'} style={[styles.provider, styles.kakao, phase === 'loading' && styles.disabledAction]} onPress={() => continueWithKakao()}>
          <MaterialCommunityIcons name="chat" size={21} color={colors.brown} />
          <Text style={styles.providerText}>{authProviderKind === 'mock' ? '미리보기로 계속하기' : '카카오로 계속하기'}</Text>
        </Pressable>
      </View>
      <Pressable accessibilityRole="button" accessibilityState={{ disabled: true }} disabled style={[styles.provider, styles.disabledProvider, styles.naver]}><MaterialCommunityIcons name="alpha-n-box" size={21} color="#FFFFFF" /><Text style={[styles.providerText, styles.naverText]}>네이버 로그인 · 후속 지원 예정</Text></Pressable>
      {showTestSignIn ? <View style={styles.buttons}>
        <Text accessibilityRole="header" style={styles.providerText}>테스트 점주 이메일 로그인</Text>
        <FormField label="테스트 점주 이메일" value={email} autoCapitalize="none" autoCorrect={false} keyboardType="email-address" maxLength={254} onChangeText={setEmail} editable={phase !== 'loading'} />
        <FormField label="일회용 코드" value={emailCode} secureTextEntry keyboardType="number-pad" autoComplete="one-time-code" maxLength={10} onChangeText={setEmailCode} editable={phase !== 'loading'} onSubmitEditing={continueWithEmail} />
        <AppButton label="이메일로 로그인" variant="secondary" disabled={!email.trim() || !/^\d{6,10}$/u.test(emailCode) || phase === 'loading'} onPress={continueWithEmail} />
      </View> : null}
      {phase === 'loading' ? <View style={styles.phase}><ActivityIndicator color={colors.orange} /><Text style={styles.phaseText}>계정 준비 중…</Text></View> : null}
      {phase === 'failed' ? <Text accessibilityLiveRegion="polite" style={styles.error}>{authError ?? '로그인에 실패했습니다. 다시 시도해 주세요.'}</Text> : null}
      {phase === 'cancelled' ? <Text accessibilityLiveRegion="polite" style={styles.error}>로그인이 취소되었습니다. 소비자 탐색은 계속할 수 있습니다.</Text> : null}
      {phase === 'idle' && (authPhase === 'expired' || authPhase === 'error') && authError ? <Text accessibilityLiveRegion="polite" style={styles.error}>{authError}</Text> : null}
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <View style={styles.devActions}><Pressable disabled={phase === 'loading'} onPress={() => continueWithKakao('secondary')}><Text style={styles.devLink}>테스트 계정 B로 로그인</Text></Pressable><Pressable onPress={() => { cancelPendingLogin(); setPhase('failed') }}><Text style={styles.devLink}>실패 상태</Text></Pressable><Pressable onPress={() => { cancelPendingLogin(); setPhase('cancelled') }}><Text style={styles.devLink}>취소 상태</Text></Pressable></View> : null}
      <Pressable accessibilityRole="button" onPress={continueAsGuest}><Text style={styles.customer}>로그인 없이 계속 둘러보기</Text></Pressable>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.background },
  content: { flexGrow: 1, padding: spacing.xl, paddingBottom: 45 },
  visual: { height: 210, alignItems: 'center', justifyContent: 'flex-end', marginTop: spacing.md, overflow: 'hidden', borderRadius: 26, borderWidth: 1, borderColor: '#F2DBBC', backgroundColor: '#FFF0DA' },
  copy: { marginTop: spacing.xl },
  eyebrow: { color: colors.orange, fontSize: 12, fontWeight: '900' },
  title: { color: colors.brown, marginTop: spacing.sm, fontSize: 29, lineHeight: 37, fontWeight: '900', letterSpacing: -0.9 },
  description: { color: colors.brownSoft, marginTop: spacing.md, fontSize: 14 },
  buttons: { gap: spacing.sm, marginTop: spacing.xl },
  provider: { minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm, borderWidth: 1, borderColor: colors.line, borderRadius: radius.md },
  kakao: { backgroundColor: '#FEE500' },
  disabledAction: { opacity: 0.65 },
  providerText: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  disabledProvider: { marginTop: spacing.sm, opacity: 0.65, backgroundColor: colors.surface },
  naver: { backgroundColor: '#03C75A', borderColor: '#03C75A' },
  naverText: { color: '#FFFFFF' },
  phase: { flexDirection: 'row', justifyContent: 'center', gap: spacing.sm, marginTop: spacing.md },
  phaseText: { color: colors.brownSoft, fontSize: 12 },
  error: { color: colors.danger, marginTop: spacing.sm, fontSize: 11, textAlign: 'center' },
  devActions: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: spacing.lg, marginTop: spacing.sm },
  devLink: { color: colors.brownSoft, fontSize: 10, textDecorationLine: 'underline' },
  mockBox: { marginTop: spacing.md, padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.orangeSoft },
  mockTitle: { color: colors.brown, fontSize: 11, fontWeight: '900', textAlign: 'center' },
  mock: { color: colors.brownSoft, marginTop: 4, fontSize: 10, lineHeight: 15, textAlign: 'center' },
  customer: { color: colors.orange, marginTop: spacing.lg, fontSize: 13, fontWeight: '800', textAlign: 'center' },
})
