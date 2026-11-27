import type { PropsWithChildren } from 'react'
import { StyleSheet, View, type ViewProps } from 'react-native'

import { colors, radius, shadow, spacing } from '../styles/theme'

export function AppCard({ children, style, ...props }: PropsWithChildren<ViewProps>) {
  return (
    <View style={[styles.card, style]} {...props}>
      {children}
    </View>
  )
}

const styles = StyleSheet.create({
  card: {
    padding: spacing.lg,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.lg,
    backgroundColor: colors.surfaceStrong,
    ...shadow,
  },
})
