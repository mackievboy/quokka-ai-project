import { Pressable, StyleSheet, Text, View } from 'react-native'

import { colors, spacing } from '../styles/theme'

interface SectionTitleProps {
  action?: string
  onAction?: () => void
  subtitle?: string
  title: string
}

export function SectionTitle({ action, onAction, subtitle, title }: SectionTitleProps) {
  return (
    <View style={styles.row}>
      <View style={styles.copy}>
        <Text style={styles.title}>{title}</Text>
        {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
      </View>
      {action ? (
        <Pressable accessibilityRole="button" onPress={onAction} hitSlop={10}>
          <Text style={styles.action}>{action}</Text>
        </Pressable>
      ) : null}
    </View>
  )
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: spacing.md },
  copy: { flex: 1 },
  title: { color: colors.brown, fontSize: 20, fontWeight: '900', letterSpacing: -0.55 },
  subtitle: { color: colors.brownSoft, fontSize: 12, marginTop: 3 },
  action: { color: colors.orange, fontSize: 13, fontWeight: '800' },
})
