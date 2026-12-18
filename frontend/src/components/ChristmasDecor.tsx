import { MaterialCommunityIcons } from '@expo/vector-icons'
import { StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native'

import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { christmasColors } from '../styles/theme'

const bulbs = ['#FFD16A', '#FF9C55', '#F6E2A5', '#D84A3B', '#FFD16A', '#FF9C55'] as const

export function ChristmasLights({ style }: { style?: StyleProp<ViewStyle> }) {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return (
    <View pointerEvents="none" accessible={false} style={[styles.lights, style]}>
      <View style={styles.cord} />
      {bulbs.map((color, index) => (
        <View key={`${color}-${index}`} style={styles.bulbSlot}>
          <View style={styles.socket} />
          <View style={[styles.bulb, { backgroundColor: color, shadowColor: color }]} />
        </View>
      ))}
    </View>
  )
}

export function ChristmasSnowEdge({ style }: { style?: StyleProp<ViewStyle> }) {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return (
    <View pointerEvents="none" accessible={false} style={[styles.snowEdge, style]}>
      <View style={styles.goldRule} />
      <MaterialCommunityIcons name="snowflake" size={12} color={christmasColors.gold} />
      <View style={styles.goldRule} />
    </View>
  )
}

export function ChristmasCorner({ side = 'right', style }: { side?: 'left' | 'right'; style?: StyleProp<ViewStyle> }) {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  const mirrored = side === 'left'
  return (
    <View pointerEvents="none" accessible={false} style={[styles.corner, mirrored && styles.cornerLeft, style]}>
      <View style={[styles.sprig, styles.sprigBack]} />
      <View style={[styles.sprig, styles.sprigFront]} />
      <View style={styles.hollyLeaf} />
      <View style={[styles.hollyLeaf, styles.hollyLeafSecond]} />
      <View style={[styles.berry, styles.berryOne]} />
      <View style={[styles.berry, styles.berryTwo]} />
      <View style={[styles.berry, styles.berryThree]} />
      <MaterialCommunityIcons name="snowflake" size={13} color={christmasColors.gold} style={styles.snowflake} />
    </View>
  )
}

export function ChristmasScreenDecor() {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return (
    <View pointerEvents="none" accessible={false} style={styles.screenDecor}>
      <ChristmasLights style={styles.screenLights} />
      <ChristmasCorner side="left" style={styles.screenCornerLeft} />
      <ChristmasCorner style={styles.screenCornerRight} />
    </View>
  )
}

const styles = StyleSheet.create({
  lights: { height: 24, flexDirection: 'row', justifyContent: 'space-around', alignItems: 'flex-start', overflow: 'visible' },
  cord: { position: 'absolute', top: 3, left: 0, right: 0, height: 1.5, backgroundColor: christmasColors.deepGreen, opacity: 0.68 },
  bulbSlot: { width: 20, alignItems: 'center' },
  socket: { width: 4, height: 6, borderRadius: 2, backgroundColor: christmasColors.deepGreen },
  bulb: { width: 7, height: 9, borderRadius: 5, shadowOpacity: 0.7, shadowRadius: 5, elevation: 2 },
  snowEdge: { height: 14, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, overflow: 'hidden' },
  goldRule: { flex: 1, height: 1, backgroundColor: christmasColors.gold, opacity: 0.55 },
  corner: { width: 76, height: 48, position: 'relative', transform: [{ rotate: '-5deg' }] },
  cornerLeft: { transform: [{ scaleX: -1 }, { rotate: '-5deg' }] },
  sprig: { position: 'absolute', right: 0, height: 9, borderRadius: 6, backgroundColor: christmasColors.deepGreen },
  sprigBack: { top: 8, width: 70, transform: [{ rotate: '-18deg' }] },
  sprigFront: { top: 22, width: 62, backgroundColor: christmasColors.fir, transform: [{ rotate: '12deg' }] },
  hollyLeaf: { position: 'absolute', right: 23, top: 11, width: 22, height: 11, borderTopLeftRadius: 12, borderBottomRightRadius: 12, backgroundColor: '#2E714F', transform: [{ rotate: '28deg' }] },
  hollyLeafSecond: { right: 8, top: 17, transform: [{ rotate: '-22deg' }] },
  berry: { position: 'absolute', width: 8, height: 8, borderRadius: 4, backgroundColor: christmasColors.berry },
  berryOne: { right: 21, top: 24 }, berryTwo: { right: 14, top: 29 }, berryThree: { right: 28, top: 31 },
  snowflake: { position: 'absolute', right: 48, top: 24 },
  screenDecor: { position: 'absolute', top: 0, left: 0, right: 0, height: 72, zIndex: 4, overflow: 'hidden' },
  screenLights: { position: 'absolute', top: 0, left: 82, right: 82, opacity: 0.88 },
  screenCornerLeft: { position: 'absolute', left: -18, top: -4, opacity: 0.94 },
  screenCornerRight: { position: 'absolute', right: -18, top: -4, opacity: 0.94 },
})
