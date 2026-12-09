import type { PropsWithChildren } from 'react'
import { StyleSheet, View, type ViewProps } from 'react-native'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../styles/theme'

export function AppCard({ children, style, ...props }: PropsWithChildren<ViewProps>) {
  return <View style={[styles.card, style]} {...props}>{children}</View>
}

const styles = StyleSheet.create({
  card: {
    padding: premiumSpacing.lg,
    borderWidth: 1,
    borderColor: premiumColors.borderSoft,
    borderRadius: premiumRadius.card,
    backgroundColor: premiumColors.paper,
    ...premiumShadow,
  },
})
