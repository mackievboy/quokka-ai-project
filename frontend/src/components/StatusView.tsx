import { ActivityIndicator, StyleSheet, Text, View } from 'react-native'

import { colors, radius, spacing } from '../styles/theme'
import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { resolveChristmasStatusPose } from '../features/seasonal/christmasPose'
import { ChristmasBackdrop } from './ChristmasBackdrop'
import { ChristmasTrim } from './ChristmasTrim'
import { AppButton } from './AppButton'
import { TrukuIllustration, type TrukuMood } from './TrukuIllustration'

type StatusTone = 'loading' | 'empty' | 'error' | 'success' | 'locked' | 'info'

interface StatusViewProps {
  actionLabel?: string
  description: string
  onAction?: () => void
  secondaryActionLabel?: string
  onSecondaryAction?: () => void
  title: string
  tone?: StatusTone
  illustration?: TrukuMood
}

function resolveMood(tone: StatusTone, title: string): TrukuMood {
  if (title.includes('검색')) return 'search'
  if (title.includes('주변') || title.includes('위치')) return 'location'
  if (title.includes('찜')) return 'favorite'
  if (title.includes('메뉴')) return 'cooking'
  if (tone === 'success') return 'excited'
  if (tone === 'loading') return 'delicious'
  if (tone === 'error' || tone === 'locked') return 'resting'
  return 'hello'
}

export function StatusView({ actionLabel, description, illustration, onAction, onSecondaryAction, secondaryActionLabel, title, tone = 'info' }: StatusViewProps) {
  const { season } = useSeasonalTheme()
  const christmas = season === 'christmas'
  return (
    <View style={[styles.container, christmas && styles.christmasContainer]} accessibilityRole="summary">
      {christmas ? <ChristmasBackdrop scene="status" /> : null}
      <Text style={[styles.eyebrow, christmas && styles.christmasEyebrow]}>{christmas ? "트럭세권 · 트쿠의 겨울 안내 · ❄" : "TRUCKSEKWON · EXPERIENCE"}</Text>
      <ChristmasTrim corner />
      <TrukuIllustration mood={illustration ?? resolveMood(tone, title)} christmasPose={resolveChristmasStatusPose(tone, title)} size={christmas ? 174 : 150} />
      {tone === 'loading' ? <ActivityIndicator color={colors.orange} style={styles.spinner} /> : null}
      <Text style={styles.title}>{title}</Text>
      <Text style={styles.description}>{description}</Text>
      {actionLabel && onAction ? <AppButton label={actionLabel} onPress={onAction} style={styles.button} /> : null}
      {secondaryActionLabel && onSecondaryAction ? <AppButton label={secondaryActionLabel} variant="ghost" onPress={onSecondaryAction} style={styles.button} /> : null}
    </View>
  )
}

const styles = StyleSheet.create({
  christmasContainer: { borderColor: '#D4AD69', backgroundColor: '#FFF5E7', overflow: 'hidden', paddingBottom: 38 },
  christmasEyebrow: { color: '#B7533F' },
  container: { position: 'relative', minHeight: 350, alignItems: 'center', justifyContent: 'center', padding: spacing.xl, borderWidth: 1, borderColor: '#F0DCC6', borderRadius: 24, backgroundColor: '#FFF9F1' },
  eyebrow: { color: colors.orangeDark, fontSize: 9, fontWeight: '900', letterSpacing: 1.2, marginBottom: spacing.sm },
  spinner: { marginTop: -8, marginBottom: 4 },
  title: { color: colors.brown, marginTop: spacing.sm, fontSize: 21, fontWeight: '900', letterSpacing: -0.6, textAlign: 'center' },
  description: { maxWidth: 310, color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20, textAlign: 'center' },
  button: { alignSelf: 'stretch', marginTop: spacing.lg },
})
