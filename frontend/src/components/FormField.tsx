import { StyleSheet, Text, TextInput, View, type TextInputProps } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'

interface FormFieldProps extends TextInputProps {
  error?: string
  helper?: string
  label: string
  optional?: boolean
}

export function FormField({ error, helper, label, optional, style, ...props }: FormFieldProps) {
  return (
    <View style={styles.group}>
      <Text style={styles.label}>
        {label} {optional ? <Text style={styles.optional}>선택</Text> : null}
      </Text>
      <TextInput
        accessibilityLabel={props.accessibilityLabel ?? label}
        accessibilityState={{ disabled: props.editable === false }}
        accessibilityHint={error || helper}
        placeholderTextColor={colors.brownSoft}
        style={[styles.input, props.multiline && styles.multiline, error && styles.inputError, style]}
        {...props}
      />
      {error ? <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text> : null}
      {!error && helper ? <Text style={styles.helper}>{helper}</Text> : null}
    </View>
  )
}

const styles = StyleSheet.create({
  group: { gap: spacing.sm },
  label: { color: colors.brown, fontSize: 12, fontWeight: '900', letterSpacing: -0.2 },
  optional: { color: colors.brownSoft, fontSize: 10, fontWeight: '700' },
  input: { minHeight: 54, paddingHorizontal: 16, borderWidth: 1, borderColor: '#E9D9CA', borderRadius: 16, color: colors.brown, backgroundColor: '#FFFFFF', fontSize: 14 },
  inputError: { borderColor: colors.danger },
  multiline: { minHeight: 96, paddingTop: 14, textAlignVertical: 'top' },
  error: { color: colors.danger, fontSize: 11, lineHeight: 16 },
  helper: { color: colors.brownSoft, fontSize: 11, lineHeight: 16 },
})
