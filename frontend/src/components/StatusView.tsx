import { MaterialCommunityIcons } from '@expo/vector-icons'
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'
import { AppButton } from './AppButton'

type StatusTone = 'loading' | 'empty' | 'error' | 'success' | 'locked' | 'info'

interface StatusViewProps {
  actionLabel?: string
  description: string
  onAction?: () => void
  secondaryActionLabel?: string
  onSecondaryAction?: () => void
  title: string
  tone?: StatusTone
}

const icons: Record<Exclude<StatusTone, 'loading'>, keyof typeof MaterialCommunityIcons.glyphMap> = {
  empty: 'inbox-outline',
  error: 'alert-circle-outline',
  success: 'check-circle-outline',
  locked: 'lock-outline',
  info: 'information-outline',
}

export function StatusView({ actionLabel, description, onAction, onSecondaryAction, secondaryActionLabel, title, tone = 'info' }: StatusViewProps) {
  return (
    <View style={styles.container} accessibilityRole="summary">
      <View style={[styles.icon, tone === 'success' && styles.successIcon, tone === 'error' && styles.errorIcon]}>
        {tone === 'loading'
          ? <ActivityIndicator color={colors.orange} />
          : <MaterialCommunityIcons name={icons[tone]} size={34} color={tone === 'success' ? colors.green : tone === 'error' ? colors.danger : colors.orange} />}
      </View>
      <Text style={styles.title}>{title}</Text>
      <Text style={styles.description}>{description}</Text>
      {actionLabel && onAction ? <AppButton label={actionLabel} onPress={onAction} style={styles.button} /> : null}
      {secondaryActionLabel && onSecondaryAction ? <AppButton label={secondaryActionLabel} variant="ghost" onPress={onSecondaryAction} style={styles.button} /> : null}
    </View>
  )
}

const styles = StyleSheet.create({
  container: { minHeight: 260, alignItems: 'center', justifyContent: 'center', padding: spacing.xl, borderWidth: 1, borderColor: colors.line, borderRadius: radius.lg, backgroundColor: colors.white },
  icon: { width: 70, height: 70, alignItems: 'center', justifyContent: 'center', borderRadius: 35, backgroundColor: colors.orangeSoft },
  successIcon: { backgroundColor: colors.greenSoft },
  errorIcon: { backgroundColor: '#FCE8E5' },
  title: { color: colors.brown, marginTop: spacing.lg, fontSize: 20, fontWeight: '900', textAlign: 'center' },
  description: { maxWidth: 310, color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20, textAlign: 'center' },
  button: { alignSelf: 'stretch', marginTop: spacing.lg },
})
