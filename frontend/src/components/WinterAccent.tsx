import { StyleSheet, Text, View } from 'react-native'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { TrukuIllustration, type TrukuMood } from './TrukuIllustration'
import type { ChristmasPose } from '../assets/truku'
import { ChristmasTrim } from './ChristmasTrim'

/** Presentation-only Christmas identity; all imagery comes from official Truku assets. */
export function WinterAccent({ compact = false, mood = 'hello', christmasPose }: { compact?: boolean; mood?: TrukuMood; christmasPose?: ChristmasPose }) {
  const { season } = useSeasonalTheme()
  if (season !== 'christmas') return null
  return <View style={[styles.card, compact && styles.compact]}>
    <ChristmasTrim />
    <View style={styles.copy}>
      <Text style={styles.eyebrow}>TRUKU'S CHRISTMAS STREET</Text>
      {!compact ? <Text style={styles.title}>골목마다 따뜻한 겨울 한 입</Text> : null}
    </View>
    <TrukuIllustration mood={mood} christmasPose={christmasPose} size={compact ? 39 : 62} />
  </View>
}

const styles = StyleSheet.create({
  card: { minHeight: 70, paddingLeft: 16, paddingRight: 8, paddingVertical: 5, borderWidth: 1, borderColor: '#F0D6B9', borderRadius: 17, backgroundColor: '#FFF0DF', flexDirection: 'row', alignItems: 'center', gap: 10 },
  compact: { minHeight: 42, paddingLeft: 11, paddingRight: 7, paddingVertical: 0, borderRadius: 12, backgroundColor: '#FFF7ED', borderColor: '#F3E2CF' },
  copy: { flex: 1, minWidth: 0 },
  eyebrow: { color: '#B55032', fontSize: 9, fontWeight: '900', letterSpacing: 0.7 },
  title: { color: '#42271D', fontSize: 13, fontWeight: '800', marginTop: 4 },
})
