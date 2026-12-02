import { MaterialCommunityIcons } from '@expo/vector-icons'
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native'

import { useBackendHealth } from '../hooks/useBackendHealth'
import { colors, radius, spacing } from '../styles/theme'
import { AppCard } from './AppCard'

const copy = {
  checking: { label: '확인 중', description: 'Backend /health 응답을 확인하고 있습니다.' },
  'not-configured': { label: '주소 미설정', description: 'EXPO_PUBLIC_API_BASE_URL을 설정하면 /health만 확인합니다.' },
  'invalid-configuration': { label: '주소 형식 오류', description: 'Backend 주소는 http 또는 https URL이어야 합니다.' },
  reachable: { label: 'Backend 응답 확인', description: '/health만 성공했습니다. 로그인·DB 권한·업무 API 검증은 아닙니다.' },
  unreachable: { label: '연결 실패', description: '기존 Mock UI는 계속 사용할 수 있습니다. 서버 주소와 실행 상태를 확인해 주세요.' },
} as const

export function DeveloperConnectionStatus() {
  const { connection, check } = useBackendHealth()
  if (!__DEV__) return null

  const content = copy[connection.state]
  const connected = connection.state === 'reachable'

  return (
    <AppCard style={styles.card} accessibilityLabel={`개발자 Backend 연결 상태: ${content.label}`}>
      <View style={[styles.icon, connected && styles.connectedIcon]}>
        {connection.state === 'checking'
          ? <ActivityIndicator size="small" color={colors.orange} />
          : <MaterialCommunityIcons name={connected ? 'check-network-outline' : 'server-network-off'} size={23} color={connected ? colors.green : colors.orange} />}
      </View>
      <View style={styles.copy}>
        <Text style={styles.eyebrow}>DEVELOPMENT · GET /health</Text>
        <Text style={styles.title}>{content.label}</Text>
        <Text style={styles.description}>{content.description}</Text>
      </View>
      {connection.state !== 'checking' && connection.state !== 'not-configured' && (
        <Pressable accessibilityRole="button" accessibilityLabel="Backend 연결 다시 확인" onPress={() => void check()} style={styles.retry}>
          <MaterialCommunityIcons name="refresh" size={20} color={colors.brown} />
        </Pressable>
      )}
    </AppCard>
  )
}

const styles = StyleSheet.create({
  card: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, backgroundColor: colors.blueSoft },
  icon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 22, backgroundColor: colors.orangeSoft },
  connectedIcon: { backgroundColor: colors.greenSoft },
  copy: { flex: 1 },
  eyebrow: { color: colors.brownSoft, fontSize: 9, fontWeight: '900', letterSpacing: 0.6 },
  title: { color: colors.brown, marginTop: 3, fontSize: 13, fontWeight: '900' },
  description: { color: colors.brownSoft, marginTop: 4, fontSize: 11, lineHeight: 16 },
  retry: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, borderRadius: radius.pill, backgroundColor: colors.white },
})
