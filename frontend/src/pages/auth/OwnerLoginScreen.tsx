import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native'
import { useState } from 'react'
import { SafeAreaView } from 'react-native-safe-area-context'

import { useAppState, type SocialProvider } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerLogin'>

const providers = [
  { id: 'kakao', label: '카카오로 계속하기', icon: 'chat', background: '#FEE500' },
  { id: 'naver', label: '네이버로 계속하기', icon: 'alpha-n-box', background: '#DDF5E4' },
] as const

export function OwnerLoginScreen({ navigation, route }: Props) {
  const { signIn } = useAppState()
  const intent = route.params?.intent ?? 'profile'
  const [phase, setPhase] = useState<'idle' | 'loading' | 'failed' | 'cancelled'>('idle')

  const continueWith = (provider: SocialProvider) => {
    setPhase('loading')
    setTimeout(() => { signIn(provider); if (intent === 'owner-application') navigation.replace('OwnerRegistration'); else navigation.replace('CustomerTabs', { screen: 'CustomerProfile' }) }, 450)
  }

  return (
    <SafeAreaView style={styles.screen}>
      <View style={styles.visual}><Image source={require('../../assets/quokka-foodtruck-hero.png')} style={styles.image} /></View>
      <View style={styles.copy}>
        <Text style={styles.eyebrow}>간편 로그인</Text>
        <Text style={styles.title}>소셜 계정으로{`\n`}가볍게 시작하세요</Text>
        <Text style={styles.description}>로그인 후에도 소비자로 탐색할 수 있고, 푸드트럭 운영을 원하면 별도로 점주 등록을 신청합니다.</Text>
      </View>
      <View style={styles.buttons}>
        {providers.map((provider) => (
          <Pressable accessibilityRole="button" accessibilityLabel={provider.label} key={provider.id} style={[styles.provider, { backgroundColor: provider.background }]} onPress={() => continueWith(provider.id)}>
            <MaterialCommunityIcons name={provider.icon} size={21} color={colors.brown} />
            <Text style={styles.providerText}>{provider.label}</Text>
          </Pressable>
        ))}
      </View>
      <Pressable accessibilityRole="button" accessibilityState={{ disabled: true }} disabled style={[styles.provider, styles.googleDisabled]}><MaterialCommunityIcons name="google" size={21} color={colors.brownSoft} /><Text style={styles.providerText}>Google 로그인 · 정책 확인 중</Text></Pressable>
      {phase === 'loading' ? <View style={styles.phase}><ActivityIndicator color={colors.orange} /><Text style={styles.phaseText}>Mock 로그인 진행 중…</Text></View> : null}
      {phase === 'failed' ? <Text accessibilityLiveRegion="polite" style={styles.error}>로그인에 실패했습니다. 실제 OAuth는 연결되지 않았습니다.</Text> : null}
      {phase === 'cancelled' ? <Text accessibilityLiveRegion="polite" style={styles.error}>로그인이 취소되었습니다. 소비자 탐색은 계속할 수 있습니다.</Text> : null}
      {__DEV__ ? <View style={styles.devActions}><Pressable onPress={() => setPhase('failed')}><Text style={styles.devLink}>실패 상태</Text></Pressable><Pressable onPress={() => setPhase('cancelled')}><Text style={styles.devLink}>취소 상태</Text></Pressable></View> : null}
      <View style={styles.mockBox}>
        <Text style={styles.mockTitle}>소셜 로그인 UI 데모</Text>
        <Text style={styles.mock}>실제 카카오·네이버 인증이나 세션 저장은 연결되지 않았습니다. 버튼을 누르면 Mock 일반 계정으로 진행합니다.</Text>
      </View>
      <Pressable accessibilityRole="button" onPress={() => navigation.replace('CustomerTabs')}><Text style={styles.customer}>로그인 없이 계속 둘러보기</Text></Pressable>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, padding: spacing.xl, backgroundColor: colors.background },
  visual: { height: 210, marginTop: spacing.xl, overflow: 'hidden', borderRadius: radius.lg },
  image: { width: '100%', height: '100%', resizeMode: 'cover' },
  copy: { marginTop: spacing.xl },
  eyebrow: { color: colors.orange, fontSize: 12, fontWeight: '900' },
  title: { color: colors.brown, marginTop: spacing.sm, fontSize: 29, lineHeight: 36, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: spacing.md, fontSize: 14 },
  buttons: { gap: spacing.sm, marginTop: spacing.xl },
  provider: { minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm, borderWidth: 1, borderColor: colors.line, borderRadius: radius.md },
  providerText: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  googleDisabled: { marginTop: spacing.sm, opacity: 0.55, backgroundColor: colors.surface },
  phase: { flexDirection: 'row', justifyContent: 'center', gap: spacing.sm, marginTop: spacing.md },
  phaseText: { color: colors.brownSoft, fontSize: 12 },
  error: { color: colors.danger, marginTop: spacing.sm, fontSize: 11, textAlign: 'center' },
  devActions: { flexDirection: 'row', justifyContent: 'center', gap: spacing.lg, marginTop: spacing.sm },
  devLink: { color: colors.brownSoft, fontSize: 10, textDecorationLine: 'underline' },
  mockBox: { marginTop: spacing.md, padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.orangeSoft },
  mockTitle: { color: colors.brown, fontSize: 11, fontWeight: '900', textAlign: 'center' },
  mock: { color: colors.brownSoft, marginTop: 4, fontSize: 10, lineHeight: 15, textAlign: 'center' },
  customer: { color: colors.orange, marginTop: spacing.lg, fontSize: 13, fontWeight: '800', textAlign: 'center' },
})
