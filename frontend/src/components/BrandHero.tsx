import { Image, StyleSheet, Text, useWindowDimensions, View, type StyleProp, type ViewStyle } from 'react-native'
import { trukuAssets } from '../assets/truku'
import type { TrukuMood } from './TrukuIllustration'

/**
 * Brand identity component for non-transactional introduction areas.
 * Static visual only: never suggests that a Mock operation succeeded.
 * No seasonal art here — Christmas is an independent skin.
 */
type BrandHeroProps = {
  eyebrow: string
  title: string
  description?: string
  variant?: 'peach' | 'sage' | 'violet'
  mood?: TrukuMood
  style?: StyleProp<ViewStyle>
}

const backgrounds = {
  peach: '#FFE2BC',
  sage: '#E6EFE0',
  violet: '#F0EAF8',
} as const

export function BrandHero({ eyebrow, title, description, variant = 'peach', mood = 'fullbody', style }: BrandHeroProps) {
  const mascotSource = mood === 'fullbody' ? trukuAssets.standard.fullbody : trukuAssets.standard.actions.find((asset) => asset.key === mood)?.source ?? trukuAssets.standard.fullbody
  const { width } = useWindowDimensions()
  const compact = width < 360
  return (
    <View style={[styles.frame, { backgroundColor: backgrounds[variant] }, compact && styles.compactFrame, style]}>
      <View pointerEvents="none" style={styles.orb} />
      <View pointerEvents="none" style={styles.swoosh} />
      <View style={[styles.copy, compact && styles.compactCopy]}>
        <Text style={styles.eyebrow}>{eyebrow}</Text>
        <Text style={[styles.title, compact && styles.compactTitle]}>{title}</Text>
        {description ? <Text style={[styles.description, compact && styles.compactDescription]}>{description}</Text> : null}
      </View>
      <Image
        source={mascotSource}
        accessibilityIgnoresInvertColors
        accessibilityLabel="초록색 스카프와 앞치마를 입은 공식 트쿠 캐릭터"
        resizeMode="contain"
        style={[styles.mascot, compact && styles.compactMascot]}
      />
    </View>
  )
}

const styles = StyleSheet.create({
  frame: { minHeight: 180, position: 'relative', overflow: 'hidden', borderRadius: 26 },
  compactFrame: { minHeight: 174 },
  orb: { position: 'absolute', top: -107, left: -86, width: 282, height: 282, borderRadius: 142, backgroundColor: 'rgba(255,255,255,0.33)' },
  swoosh: { position: 'absolute', right: -75, bottom: -105, width: 205, height: 205, borderRadius: 110, backgroundColor: 'rgba(255,255,255,0.18)' },
  copy: { width: '62%', paddingLeft: 19, paddingTop: 23, paddingBottom: 19, zIndex: 2 },
  compactCopy: { width: '60%', paddingLeft: 15, paddingTop: 19 },
  eyebrow: { color: '#BB5918', fontSize: 8, fontWeight: '900', letterSpacing: 1.2 },
  title: { color: '#35241B', marginTop: 10, fontSize: 21, lineHeight: 28, letterSpacing: -0.75, fontWeight: '900' },
  compactTitle: { fontSize: 18, lineHeight: 24 },
  description: { color: '#755841', marginTop: 9, fontSize: 11, lineHeight: 16, fontWeight: '700' },
  compactDescription: { fontSize: 10, lineHeight: 15 },
  mascot: { position: 'absolute', right: -7, bottom: -13, width: 154, height: 171 },
  compactMascot: { width: 132, height: 154, right: -12 },
})
