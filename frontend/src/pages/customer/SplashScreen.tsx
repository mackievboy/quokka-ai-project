import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect } from 'react'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'

import type { RootStackParamList } from '../../navigation/types'
import { useAppState } from '../../hooks/useAppState'
import { TrukuIllustration } from '../../components/TrukuIllustration'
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
      <TrukuIllustration mood="hello" size={210} />
      <View style={styles.brandRow}><MaterialCommunityIcons name="truck" size={32} color={colors.orange} /><Text style={styles.brand}>트럭세권</Text></View>
      <Text style={styles.brandAccent}>TRUCKSEKWON</Text>
      <Text style={styles.tagline}>동네 어디서나, 맛있는 푸드트럭을 만나요!</Text>
      <View style={styles.loader}><View style={styles.loaderFill} /></View>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, backgroundColor: '#FFF0DD' },
  brandRow: { flexDirection: 'row', alignItems: 'center', gap: 9, marginTop: 6 },
  brand: { color: '#35241B', fontSize: 33, lineHeight: 41, fontWeight: '900', letterSpacing: -1.5 },
  brandAccent: { color: colors.orange, marginTop: 2, fontSize: 12, lineHeight: 18, fontWeight: '900', letterSpacing: 3.2 },
  tagline: { color: '#755840', marginTop: 14, fontSize: 13, fontWeight: '700', textAlign: 'center' },
  loader: { width: 92, height: 6, marginTop: 42, overflow: 'hidden', borderRadius: 99, backgroundColor: colors.orangeSoft },
  loaderFill: { width: '72%', height: '100%', borderRadius: 99, backgroundColor: colors.orange },
})
