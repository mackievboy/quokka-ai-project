import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'

import type { RootStackParamList } from '../../navigation/types'
import { useAppState } from '../../hooks/useAppState'
import { colors } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'Splash'>

export function SplashScreen({ navigation }: Props) {
  const { hasCompletedOnboarding } = useAppState()
  useEffect(() => {
    const timer = setTimeout(() => navigation.replace(hasCompletedOnboarding ? 'CustomerTabs' : 'Onboarding'), 1100)
    return () => clearTimeout(timer)
  }, [hasCompletedOnboarding, navigation])

  return (
    <View style={styles.screen}>
      <StatusBar style="dark" />
      <Image source={require('../../assets/quokka-foodtruck-hero.png')} style={styles.mascot} />
      <Text style={styles.brand}>Quokka</Text>
      <Text style={styles.brandAccent}>Foodtruck</Text>
      <Text style={styles.tagline}>푸드트럭을 더 가깝게, 운영은 더 쉽게!</Text>
      <View style={styles.loader}><View style={styles.loaderFill} /></View>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, backgroundColor: colors.background },
  mascot: { width: 142, height: 142, marginBottom: 18, borderRadius: 71, resizeMode: 'cover' },
  brand: { color: colors.brown, fontSize: 40, lineHeight: 42, fontWeight: '900', letterSpacing: -1.5 },
  brandAccent: { color: colors.orange, fontSize: 29, lineHeight: 31, fontWeight: '900' },
  tagline: { color: colors.brownSoft, marginTop: 16, fontSize: 14, fontWeight: '700' },
  loader: { width: 92, height: 6, marginTop: 42, overflow: 'hidden', borderRadius: 99, backgroundColor: colors.orangeSoft },
  loaderFill: { width: '72%', height: '100%', borderRadius: 99, backgroundColor: colors.orange },
})
