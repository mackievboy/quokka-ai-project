import { Pressable, StyleSheet, Text } from 'react-native'

import { colors, radius } from '../styles/theme'

interface ChipProps {
  label: string
  selected?: boolean
  onPress?: () => void
}

export function Chip({ label, onPress, selected }: ChipProps) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected }}
      onPress={onPress}
      style={[styles.chip, selected && styles.selected]}
    >
      <Text style={[styles.label, selected && styles.selectedLabel]}>{label}</Text>
    </Pressable>
  )
}

const styles = StyleSheet.create({
  chip: { minHeight: 39, justifyContent: 'center', paddingHorizontal: 16, paddingVertical: 9, borderRadius: radius.pill, backgroundColor: '#FFFEFB', borderWidth: 1, borderColor: '#ECDCCD' },
  selected: { backgroundColor: colors.orange, borderColor: colors.orange },
  label: { color: '#7B604F', fontSize: 12, fontWeight: '800' },
  selectedLabel: { color: colors.white },
})
