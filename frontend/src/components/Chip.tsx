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
      style={({ pressed }) => [styles.chip, selected && styles.selected, pressed && styles.pressed]}
    >
      <Text style={[styles.label, selected && styles.selectedLabel]}>{label}</Text>
    </Pressable>
  )
}

const styles = StyleSheet.create({
  chip: { minHeight: 39, justifyContent: 'center', paddingHorizontal: 15, paddingVertical: 8, borderRadius: radius.pill, backgroundColor: '#FFFBF6', borderWidth: 1, borderColor: '#E9D9CA' },
  selected: { backgroundColor: colors.orange, borderColor: colors.orange },
  pressed: { opacity: 0.8 },
  label: { color: colors.brownSoft, fontSize: 13, fontWeight: '800' },
  selectedLabel: { color: colors.white },
})
