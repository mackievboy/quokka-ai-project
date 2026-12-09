import { StyleSheet, Text, View } from 'react-native'

import { colors, radius } from '../styles/theme'

interface StatusBadgeProps {
  label: string
  tone?: 'orange' | 'green' | 'red' | 'gray'
}

export function StatusBadge({ label, tone = 'orange' }: StatusBadgeProps) {
  return <View style={[styles.badge, styles[tone]]}><Text style={[styles.label, tone === 'red' && styles.redLabel]}>{label}</Text></View>
}

const styles = StyleSheet.create({
  badge: { alignSelf: 'flex-start', paddingHorizontal: 11, paddingVertical: 6, borderRadius: radius.pill, borderWidth: 1, borderColor: '#FFFFFFB0' },
  orange: { backgroundColor: colors.orangeSoft },
  green: { backgroundColor: colors.greenSoft },
  red: { backgroundColor: '#FCE8E5' },
  gray: { backgroundColor: colors.line },
  label: { color: colors.brown, fontSize: 10, fontWeight: '900' },
  redLabel: { color: colors.danger },
})
