import { MaterialCommunityIcons } from '@expo/vector-icons'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { useNetworkStatus } from '../hooks/useNetworkStatus'
import { colors, radius, spacing } from '../styles/theme'

export function OfflineBanner({ onRetry }: { onRetry?: () => void }) {
  const { isOffline } = useNetworkStatus()
  if (!isOffline) return null
  return (
    <View accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.banner}>
      <MaterialCommunityIcons name="wifi-off" size={18} color={colors.danger} />
      <Text style={styles.text}>오프라인 상태입니다. 네트워크 연결을 확인한 뒤 다시 시도해 주세요.</Text>
      {onRetry ? (
        <Pressable accessibilityRole="button" accessibilityLabel="연결 다시 시도" onPress={onRetry} style={styles.retry}>
          <Text style={styles.retryText}>다시 시도</Text>
        </Pressable>
      ) : null}
    </View>
  )
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderWidth: 1,
    borderColor: '#F3C7C0',
    borderRadius: radius.md,
    backgroundColor: '#FFF1EF',
  },
  text: {
    flex: 1,
    color: colors.brown,
    fontSize: 11,
    lineHeight: 16,
    fontWeight: '700',
  },
  retry: {
    minHeight: 36,
    justifyContent: 'center',
    paddingHorizontal: 10,
    borderRadius: radius.sm,
    backgroundColor: colors.white,
    borderWidth: 1,
    borderColor: '#F3C7C0',
  },
  retryText: {
    color: colors.danger,
    fontSize: 11,
    fontWeight: '900',
  },
})
