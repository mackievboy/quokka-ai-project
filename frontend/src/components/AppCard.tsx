import type { PropsWithChildren } from 'react'
import { StyleSheet, View, type ViewProps } from 'react-native'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../styles/theme'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

export function AppCard({ children, style, ...props }: PropsWithChildren<ViewProps>) {
  const { season } = useSeasonalTheme()
  return <View style={[styles.card, season === 'christmas' && styles.christmasCard, style]} {...props}>{children}</View>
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
  christmasCard: { borderColor: '#E7D1B7', backgroundColor: '#FFFCF7', shadowColor: '#65452F', shadowOpacity: 0.09 },
})
