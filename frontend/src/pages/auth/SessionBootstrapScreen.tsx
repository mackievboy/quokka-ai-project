import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'

import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'SessionBootstrap'>

export function SessionBootstrapScreen({ navigation }: Props) {
  const { startupReady } = useAppState()

  useEffect(() => {
    if (!startupReady) return
    const timer = setTimeout(() => navigation.replace('Splash'), 350)
    return () => clearTimeout(timer)
  }, [navigation, startupReady])

  return (
    <View style={styles.screen}>
      <Image source={require('../../assets/quokka-foodtruck-hero.png')} style={styles.image} />
      <Text style={styles.title}>Quokka Foodtruck</Text>
      <Text style={styles.description}>저장된 계정과 앱 설정을 확인하고 있어요.</Text>
      <View style={styles.track}><View style={styles.fill} /></View>
    </View>
  )
}

const styles = StyleSheet.create({
  screen: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: spacing.xl, backgroundColor: colors.background },
  image: { width: 112, height: 112, borderRadius: 56 },
  title: { color: colors.brown, marginTop: spacing.lg, fontSize: 24, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, textAlign: 'center' },
  track: { width: 120, height: 6, marginTop: spacing.xl, overflow: 'hidden', borderRadius: 99, backgroundColor: colors.orangeSoft },
  fill: { width: '64%', height: '100%', borderRadius: 99, backgroundColor: colors.orange },
})
