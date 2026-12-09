import { Image, StyleSheet, View, type ImageStyle, type StyleProp, type ViewStyle } from 'react-native'

import { trukuAssets, type TrukuVariant } from '../assets/truku'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

export type TrukuMood = 'fullbody' | 'hello' | 'excited' | 'favorite' | 'search' | 'location' | 'delicious' | 'cooking' | 'resting' | 'gift' | 'together' | 'event' | 'tree' | 'warm-cocoa'

interface TrukuIllustrationProps {
  mood?: TrukuMood
  size?: number
  variant?: TrukuVariant
  style?: StyleProp<ViewStyle>
  imageStyle?: StyleProp<ImageStyle>
}

const holidayMoods: Partial<Record<TrukuMood, string>> = {
  favorite: 'gift', search: 'hello', location: 'tree', delicious: 'warm-cocoa', cooking: 'event',
}

/** Official repository images, not generated placeholders or emoji. */
export function TrukuIllustration({ imageStyle, mood = 'hello', size = 180, variant, style }: TrukuIllustrationProps) {
  const { season } = useSeasonalTheme()
  const visualVariant: TrukuVariant = variant ?? (season === 'christmas' ? 'christmas' : 'standard')
  const collection = trukuAssets[visualVariant]
  const key = visualVariant === 'christmas' ? (holidayMoods[mood] ?? mood) : mood
  const source = mood === 'fullbody'
    ? collection.fullbody
    : collection.actions.find((asset) => asset.key === key)?.source ?? collection.fullbody

  return (
    <View style={[styles.frame, { width: size, height: size }, style]}>
      <Image accessibilityLabel={visualVariant === 'christmas' ? '크리스마스 의상을 입은 공식 트쿠' : '공식 트쿠'} accessibilityIgnoresInvertColors source={source} resizeMode="contain" style={[styles.image, imageStyle]} />
    </View>
  )
}

const styles = StyleSheet.create({
  frame: { alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
})
