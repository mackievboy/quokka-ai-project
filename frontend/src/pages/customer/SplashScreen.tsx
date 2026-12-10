import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect } from 'react'
import { useIsFocused } from '@react-navigation/native'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'

import type { RootStackParamList } from '../../navigation/types'
import { useAppState } from '../../hooks/useAppState'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import { colors } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'Splash'>

export function SplashScreen({ navigation }: Props) {
  const focused = useIsFocused()
  const { startupReady, hasCompletedOnboarding } = useAppState()
  useEffect(() => {
    if (!startupReady || !focused) return
    const timer = setTimeout(() => {
      if (navigation.isFocused()) navigation.replace(hasCompletedOnboarding && !(__DEV__ && process.env.EXPO_PUBLIC_FORCE_ONBOARDING === '1') ? 'CustomerTabs' : 'Onboarding')
    }, 1100)
    return () => clearTimeout(timer)
  }, [startupReady, focused, hasCompletedOnboarding, navigation])
  return <SplashVisual />
}

export function SplashVisual() {
  const focused = useIsFocused()
  const winter = useSeasonalTheme().season === 'christmas'

  return (
    <View style={styles.screen}>
      {focused ? <StatusBar style="dark" /> : null}
      <ChristmasHeroTrim />
      <ChristmasTrim /><TrukuIllustration mood="hello" size={210} />
      <View style={styles.brandRow}><MaterialCommunityIcons name="truck" size={32} color={colors.orange} /><Text style={[styles.brand, winter && styles.winterText]}>트럭세권</Text></View>
      <Text style={[styles.brandAccent, winter && styles.winterGold]}>{winter ? 'TRUCKSEKWON · CHRISTMAS 2026' : 'TRUCKSEKWON'}</Text>
      <Text style={[styles.tagline, winter && styles.winterText]}>{winter ? '겨울에도 동네 어디서나, 맛있는 푸드트럭을 만나요!' : '동네 어디서나, 맛있는 푸드트럭을 만나요!'}</Text>
      <View style={styles.loader}><View style={styles.loaderFill} /></View>
    </View>
  )
}

const styles = StyleSheet.create({
  winterText: { color: '#244C3B', textAlign: 'center' },
  winterGold: { color: '#A45B39' },
  screen: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, backgroundColor: '#FFF7ED' },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: 9, marginTop: 6 },
  brand: { color: colors.brown, fontSize: 31, lineHeight: 38, fontWeight: '900', letterSpacing: -1.2 },
  brandAccent: { color: colors.orange, marginTop: 2, fontSize: 12, lineHeight: 18, fontWeight: '900', letterSpacing: 3.2 },
  tagline: { color: colors.brownSoft, marginTop: 16, fontSize: 14, fontWeight: '700' },
  loader: { width: 118, height: 6, marginTop: 42, overflow: 'hidden', borderRadius: 99, backgroundColor: '#FAD9B8' },
  loaderFill: { width: '72%', height: '100%', borderRadius: 99, backgroundColor: colors.orange },
})
