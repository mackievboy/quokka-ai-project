import { ActivityIndicator, Pressable, StyleSheet, Text, type PressableProps } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'

interface AppButtonProps extends PressableProps {
  label: string
  loading?: boolean
  variant?: 'primary' | 'secondary' | 'ghost' | 'green'
}

export function AppButton({ label, loading, style, variant = 'primary', ...props }: AppButtonProps) {
  return (
    <Pressable
      accessibilityRole="button"
      style={({ pressed }) => [
        styles.base,
        styles[variant],
        pressed && styles.pressed,
        props.disabled && styles.disabled,
        typeof style === 'function' ? style({ pressed }) : style,
      ]}
      {...props}
    >
      {loading ? (
        <ActivityIndicator color={variant === 'primary' ? colors.white : colors.brown} />
      ) : (
        <Text style={[styles.label, variant !== 'primary' && styles.darkLabel]}>{label}</Text>
      )}
    </Pressable>
  )
}

const styles = StyleSheet.create({
  base: {
    minHeight: 54,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    alignItems: 'center',
    borderRadius: 16,
  },
  primary: { backgroundColor: colors.orange },
  secondary: { backgroundColor: '#FFF0E2', borderWidth: 1, borderColor: '#FFD5B3' },
  ghost: { backgroundColor: '#FFFEFB', borderWidth: 1, borderColor: '#EBD8C7' },
  green: { backgroundColor: colors.greenSoft },
  pressed: { opacity: 0.82, transform: [{ scale: 0.99 }] },
  disabled: { opacity: 0.45 },
  label: { color: colors.white, fontSize: 14, fontWeight: '900', letterSpacing: -0.35 },
  darkLabel: { color: colors.brown },
})
