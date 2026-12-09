import type { PropsWithChildren, ReactNode } from 'react'
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View, type ScrollViewProps } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { colors, premiumColors, premiumRadius, premiumSpacing, spacing } from '../styles/theme'
import { WinterAccent } from './WinterAccent'
import { resolveChristmasScreenPose } from '../features/seasonal/christmasPose'
import { ChristmasTrim } from './ChristmasTrim'

interface AppScreenProps extends PropsWithChildren {
  eyebrow?: string
  right?: ReactNode
  scroll?: boolean
  subtitle?: string
  title?: string
  contentContainerStyle?: ScrollViewProps['contentContainerStyle']
}

export function AppScreen({
  children, eyebrow, right, scroll = true, subtitle, title, contentContainerStyle,
}: AppScreenProps) {
  const { season } = useSeasonalTheme()
  const holiday = season === 'christmas'
  const content = (
    <>
      {holiday ? <WinterAccent compact christmasPose={resolveChristmasScreenPose(title, eyebrow)} /> : null}
      {(title || eyebrow || right) ? (
        <View style={[styles.header, holiday && styles.holidayHeader]}>


          <View style={styles.heading}>
            <Text style={[styles.eyebrow, holiday && styles.holidayEyebrow]}>{holiday ? 'TRUCKSEKWON  /  ❄ WINTER  ·  ' : 'TRUCKSEKWON  /  '}{eyebrow ?? 'PREMIUM EXPERIENCE'}</Text>
            {title ? <Text accessibilityRole="header" style={styles.title}>{title}</Text> : null}
            {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
          </View>
          {right ? <View style={styles.right}>{right}</View> : null}
          {holiday ? <ChristmasTrim corner /> : <Text accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={styles.star}>✦</Text>}
        </View>
      ) : null}
      {children}
    </>
  )
  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : 'height'} keyboardVerticalOffset={72}>
        {scroll ? (
          <ScrollView
            contentContainerStyle={[styles.content, contentContainerStyle]}
            keyboardShouldPersistTaps="handled"
            showsVerticalScrollIndicator={false}
          >{content}</ScrollView>
        ) : (
          <View style={[styles.content, styles.fill]}>{content}</View>
        )}
      </KeyboardAvoidingView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: premiumColors.canvas },
  fill: { flex: 1 },
  content: { paddingHorizontal: premiumSpacing.lg, paddingTop: premiumSpacing.sm, paddingBottom: 42, gap: premiumSpacing.lg },
  header: { position: 'relative', flexDirection: 'row', minHeight: 144, alignItems: 'center', overflow: 'hidden', paddingHorizontal: premiumSpacing.lg, paddingVertical: premiumSpacing.lg, backgroundColor: '#FFEAD2', borderWidth: 1, borderColor: '#F3DBC3', borderRadius: premiumRadius.sheet },
  holidayHeader: { backgroundColor: '#FFEEDC', borderColor: '#ECD6BD', borderLeftWidth: 3, borderLeftColor: '#D47B4B' },
  halo: { position: 'absolute', width: 210, height: 210, borderRadius: 105, backgroundColor: '#FFDBB5', right: -85, top: -75 },
  holidayHalo: { backgroundColor: '#C8E1D0' },
  decorativeDot: { position: 'absolute', width: 72, height: 72, borderRadius: 36, right: 8, bottom: -30, backgroundColor: '#FFFFFF66' },
  heading: { flex: 1, minWidth: 0, zIndex: 1 },
  right: { flexShrink: 0, marginLeft: spacing.sm, zIndex: 2 },
  eyebrow: { color: colors.orangeDark, fontSize: 9, fontWeight: '900', letterSpacing: 1.1, marginBottom: premiumSpacing.xs },
  holidayEyebrow: { color: '#A94938' },
  title: { color: premiumColors.ink, fontSize: 25, lineHeight: 32, fontWeight: '900', letterSpacing: -0.9 },
  subtitle: { maxWidth: 290, color: premiumColors.inkMuted, fontSize: 12, lineHeight: 19, marginTop: premiumSpacing.sm },
  star: { position: 'absolute', right: 22, top: 14, fontSize: 23, color: '#E3A560', opacity: 0.83 },
})
