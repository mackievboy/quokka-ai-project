import { Image, StyleSheet, View, type ImageStyle, type StyleProp, type ViewStyle } from 'react-native'

import { trukuAssets, type TrukuVariant } from '../assets/truku'

export type TrukuMood = 'fullbody' | 'hello' | 'excited' | 'favorite' | 'search' | 'location' | 'delicious' | 'cooking' | 'resting'

interface TrukuIllustrationProps {
  mood?: TrukuMood
  variant?: TrukuVariant
  size?: number
  style?: StyleProp<ViewStyle>
  imageStyle?: StyleProp<ImageStyle>
}

export function TrukuIllustration({ imageStyle, mood = 'hello', size = 180, style, variant = 'standard' }: TrukuIllustrationProps) {
  const collection = trukuAssets[variant]
  // Seasonal poses differ: map common states to a relevant holiday expression.
  const seasonalMood = variant === 'christmas'
    ? ({ favorite: 'gift', search: 'event', location: 'together', delicious: 'warm-cocoa', cooking: 'warm-cocoa' } as Record<string, string>)[mood] ?? mood
    : mood
  const source = mood === 'fullbody'
    ? collection.fullbody
    : collection.actions.find((asset) => asset.key === seasonalMood)?.source ?? collection.fullbody

  return (
    <View style={[styles.frame, { width: size, height: size }, style]}>
      <Image accessibilityIgnoresInvertColors source={source} resizeMode="contain" style={[styles.image, imageStyle]} />
    </View>
  )
}

const styles = StyleSheet.create({
  frame: { alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
})
