import { useState } from 'react'
import { Image, StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native'
import { christmasBackgrounds, type ChristmasBackgroundKey } from '../assets/christmas'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { ChristmasLights } from './ChristmasDecor'

/** Decorative only: does not take input focus or alter layout. */
export function ChristmasBackdrop({ scene, shade = 0, style }: { scene: ChristmasBackgroundKey; shade?: number; style?: StyleProp<ViewStyle> }) {
  const { season } = useSeasonalTheme()
  const [size, setSize] = useState({ width: 0, height: 0 })
  if (season !== 'christmas') return null
  return <View pointerEvents="none" accessible={false} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={[styles.layer, style]} onLayout={({ nativeEvent: { layout } }) => {
    const { width, height } = layout
    setSize(previous => previous.width === width && previous.height === height ? previous : { width, height })
  }}>
    {size.width > 0 && size.height > 0 ? <Image source={christmasBackgrounds[scene]} resizeMode="cover" style={[styles.image, size]} /> : null}
    {shade > 0 ? <View style={[StyleSheet.absoluteFill, { backgroundColor: `rgba(21,56,42,${shade})` }]} /> : null}
  </View>
}
export function ChristmasHeroTrim() {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return <View pointerEvents="none" accessible={false} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={styles.layer}>
    <ChristmasLights style={styles.lights} />
  </View>
}
const styles = StyleSheet.create({
  layer: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, overflow: 'hidden', borderRadius: 18 },
  image: { position: 'absolute', top: 0, left: 0 },
  lights: { position: 'absolute', top: 2, left: 6, right: 6 },
})
