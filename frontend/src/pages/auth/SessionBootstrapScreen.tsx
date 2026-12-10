import { ChristmasTrim } from '../../components/ChristmasTrim'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect } from 'react'
import { useIsFocused } from '@react-navigation/native'
import { StatusBar } from 'expo-status-bar'
import { StyleSheet, Text, View } from 'react-native'

import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'
import { TrukuIllustration } from '../../components/TrukuIllustration'

type Props = NativeStackScreenProps<RootStackParamList, 'SessionBootstrap'>

export function SessionBootstrapScreen({ navigation }: Props) {
  const focused = useIsFocused()
  const { startupReady } = useAppState()

  useEffect(() => {
    if (!startupReady) return
    const timer = setTimeout(() => { if (navigation.isFocused()) navigation.replace('Splash') }, 350)
    return () => clearTimeout(timer)
  }, [navigation, startupReady])

  return (
    <View style={styles.screen}>
      {focused ? <StatusBar style="dark" /> : null}
      <ChristmasTrim /><TrukuIllustration mood="hello" christmasPose="loading" size={165} />
      <Text style={styles.winter}>❄ WINTER FOOD TRUCK · 2026</Text><Text style={styles.title}>트럭세권</Text>
      <Text style={styles.description}>저장된 계정과 앱 설정을 확인하고 있어요.</Text>
      <View style={styles.track}><View style={styles.fill} /></View>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: spacing.xl, backgroundColor: '#FFF7EE' },
  winter: { color: '#B65A43', fontSize: 10, letterSpacing: 1.5, fontWeight: '900', marginTop: 5 },
  title: { color: colors.brown, marginTop: spacing.lg, fontSize: 24, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, textAlign: 'center' },
  track: { width: 120, height: 6, marginTop: spacing.xl, overflow: 'hidden', borderRadius: 99, backgroundColor: colors.orangeSoft },
  fill: { width: '64%', height: '100%', borderRadius: 99, backgroundColor: colors.orange },
})
