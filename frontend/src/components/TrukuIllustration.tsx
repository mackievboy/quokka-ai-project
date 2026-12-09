import { Image, StyleSheet, View, type ImageStyle, type StyleProp, type ViewStyle } from 'react-native'

import { trukuAssets } from '../assets/truku'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'

export type TrukuMood = 'fullbody' | 'hello' | 'excited' | 'favorite' | 'search' | 'location' | 'delicious' | 'cooking' | 'resting' | 'gift' | 'tree' | 'warm-cocoa'

interface TrukuIllustrationProps {
  mood?: TrukuMood
  size?: number
  style?: StyleProp<ViewStyle>
  imageStyle?: StyleProp<ImageStyle>
}

const christmasMood: Record<string, string> = {
  favorite: 'gift',
  search: 'together',
  location: 'tree',
  delicious: 'warm-cocoa',
  cooking: 'event',
  resting: 'resting',
  hello: 'hello',
  excited: 'excited',
}

export function TrukuIllustration({ imageStyle, mood = 'hello', size = 180, style }: TrukuIllustrationProps) {
  const { season } = useSeasonalTheme()
  const variant = season === 'christmas' ? trukuAssets.christmas : trukuAssets.standard
  const selectedMood = season === 'christmas' ? (christmasMood[mood] ?? mood) : mood
  const source = mood === 'fullbody'
    ? variant.fullbody
    : variant.actions.find((asset) => asset.key === selectedMood)?.source ?? variant.fullbody

  return <View style={[styles.frame, { width: size, height: size }, style]}>
    <Image accessibilityIgnoresInvertColors source={source} resizeMode="contain" style={[styles.image, imageStyle]} />
  </View>
}

const styles = StyleSheet.create({
  frame: { alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
})
