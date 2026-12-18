import { Image, StyleSheet, View, type ImageStyle, type StyleProp, type ViewStyle } from 'react-native'

import { getChristmasPose, trukuAssets, type ChristmasPose } from '../assets/truku'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

export type TrukuMood = 'fullbody' | 'hello' | 'excited' | 'favorite' | 'search' | 'location' | 'delicious' | 'cooking' | 'resting' | 'gift' | 'tree' | 'warm-cocoa'

interface TrukuIllustrationProps {
  mood?: TrukuMood
  christmasPose?: ChristmasPose
  size?: number
  style?: StyleProp<ViewStyle>
  imageStyle?: StyleProp<ImageStyle>
}

export function TrukuIllustration({ imageStyle, mood = 'hello', christmasPose, size = 180, style }: TrukuIllustrationProps) {
  const { season } = useSeasonalTheme()
  const source = season === 'christmas'
    ? getChristmasPose(christmasPose ?? mood)
    : mood === 'fullbody'
      ? trukuAssets.standard.fullbody
      : trukuAssets.standard.actions.find((asset) => asset.key === mood)?.source ?? trukuAssets.standard.fullbody

  return <View style={[styles.frame, { width: size, height: size }, style]}>
    <Image accessibilityIgnoresInvertColors source={source} resizeMode="contain" style={[styles.image, imageStyle]} />
  </View>
}

const styles = StyleSheet.create({
  frame: { alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
})
