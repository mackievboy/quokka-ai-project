import { MaterialCommunityIcons } from '@expo/vector-icons'
import { StyleSheet, View } from 'react-native'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

/** Tiny decorative holly and gold snowflake; no layout or business-state semantics. */
export function ChristmasTrim({ corner = false }: { corner?: boolean }) {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return <View pointerEvents="none" accessible={false} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={[styles.trim, corner && styles.corner]}>
    <View style={styles.holly}>
      <View style={[styles.leaf, styles.leafLeft]} />
      <View style={[styles.leaf, styles.leafRight]} />
      <View style={[styles.berry, styles.berryOne]} />
      <View style={[styles.berry, styles.berryTwo]} />
    </View>
    <MaterialCommunityIcons name="snowflake" size={12} color="#BF8A49" />
  </View>
}

const styles = StyleSheet.create({
  trim: { width: 39, height: 22, flexShrink: 0, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 3 },
  corner: { position: 'absolute', top: 7, right: 7, zIndex: 0, opacity: 0.82 },
  holly: { width: 22, height: 19, position: 'relative' },
  leaf: { position: 'absolute', width: 12, height: 6, borderTopLeftRadius: 9, borderBottomRightRadius: 9, backgroundColor: '#477454' },
  leafLeft: { left: 1, top: 4, transform: [{ rotate: '32deg' }] },
  leafRight: { left: 9, top: 4, transform: [{ rotate: '-36deg' }], backgroundColor: '#315C45' },
  berry: { position: 'absolute', width: 5, height: 5, borderRadius: 3, backgroundColor: '#A74335' },
  berryOne: { left: 8, top: 9 },
  berryTwo: { left: 13, top: 12 },
})
