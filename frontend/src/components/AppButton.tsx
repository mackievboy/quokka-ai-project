import { ActivityIndicator, Pressable, StyleSheet, Text, type PressableProps } from 'react-native'

import { colors, premiumColors, premiumRadius, premiumSpacing } from '../styles/theme'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

interface AppButtonProps extends PressableProps {
  label: string
  loading?: boolean
  variant?: 'primary' | 'secondary' | 'ghost' | 'green'
}

export function AppButton({ label, loading, style, variant = 'primary', ...props }: AppButtonProps) {
  const { season } = useSeasonalTheme()
  const holiday = season === 'christmas'
  return (
    <Pressable
      {...props}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!props.disabled || !!loading }}
      disabled={!!props.disabled || !!loading}
      style={({ pressed }) => [
        styles.base, styles[variant], holiday && variant === 'primary' && styles.christmasPrimary, pressed && styles.pressed,
        (props.disabled || loading) && styles.disabled,
        typeof style === 'function' ? style({ pressed }) : style,
      ]}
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
  base: { minHeight: 54, paddingHorizontal: premiumSpacing.lg, justifyContent: 'center', alignItems: 'center', borderRadius: premiumRadius.control },
  primary: { backgroundColor: premiumColors.accent },
  christmasPrimary: { borderWidth: 1, borderColor: '#E66200', shadowColor: '#D87420', shadowOpacity: 0.18, shadowRadius: 8, elevation: 2 },
  secondary: { backgroundColor: '#FFE7CE', borderWidth: 1, borderColor: '#F4D2AF' },
  ghost: { backgroundColor: premiumColors.paper, borderWidth: 1, borderColor: premiumColors.border },
  green: { backgroundColor: premiumColors.sageSoft, borderWidth: 1, borderColor: '#CEE4C1' },
  pressed: { opacity: 0.84, transform: [{ scale: 0.992 }] },
  disabled: { opacity: 0.46 },
  label: { color: premiumColors.white, fontSize: 14, fontWeight: '900', letterSpacing: -0.2 },
  darkLabel: { color: premiumColors.ink },
})
