import type { PropsWithChildren, ReactNode } from 'react'
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View, type ScrollViewProps } from 'react-native'
import { SafeAreaView, type Edge } from 'react-native-safe-area-context'
import { useIsFocused, useRoute } from '@react-navigation/native'
import { StatusBar } from 'expo-status-bar'

import { useSeasonalTheme } from '../features/seasonal/SeasonalTheme'
import { colors, premiumColors, premiumRadius, premiumSpacing, spacing } from '../styles/theme'
import { WinterAccent } from './WinterAccent'
import { resolveChristmasScreenPose } from '../features/seasonal/christmasPose'
import { ChristmasTrim } from './ChristmasTrim'
import { OfflineBanner } from './OfflineBanner'

// Tab bars own the bottom inset. Native stack headers own the top inset.
const tabRoutes = new Set(['CustomerHome', 'CustomerMap', 'CustomerSearchTab', 'CustomerFavorites', 'CustomerProfile', 'OwnerDashboard', 'OwnerTruck', 'OwnerMenu', 'OwnerAds'])
const headerlessRoutes = new Set(['CustomerTabs', 'OwnerTabs', 'CustomerSearch', 'TruckDetail', 'OwnerLogin', 'Onboarding', 'Splash', 'SessionBootstrap', 'TrukuGallery', 'TrukuHomeConcept', 'ChristmasAssetGallery'])

interface AppScreenProps extends PropsWithChildren {
  eyebrow?: string
  right?: ReactNode
  scroll?: boolean
  hideWinterAccent?: boolean
  subtitle?: string
  title?: string
  refreshControl?: ScrollViewProps['refreshControl']
  contentContainerStyle?: ScrollViewProps['contentContainerStyle']
}

export function AppScreen({
  children, eyebrow, right, scroll = true, subtitle, title, refreshControl, contentContainerStyle, hideWinterAccent = false,
}: AppScreenProps) {
  const { season } = useSeasonalTheme()
  const route = useRoute()
  const focused = useIsFocused()
  const inTab = tabRoutes.has(route.name)
  const edges: Edge[] = ['left', 'right']
  if (inTab || headerlessRoutes.has(route.name)) edges.push('top')
  if (!inTab) edges.push('bottom')
  const holiday = season === 'christmas'
  const content = (
    <>
      {holiday && !hideWinterAccent && !(title || eyebrow || right) ? <WinterAccent compact christmasPose={resolveChristmasScreenPose(title, eyebrow)} /> : null}
      {(title || eyebrow || right) ? (
        <View style={[styles.header, holiday && styles.holidayHeader]}>


          <View style={styles.heading}>
            <Text style={[styles.eyebrow, holiday && styles.holidayEyebrow]}>{holiday ? 'WINTER  ·  ' : 'TRUCKSEKWON  /  '}{eyebrow ?? 'PREMIUM EXPERIENCE'}</Text>
            {title ? <Text accessibilityRole="header" style={[styles.title, holiday && styles.holidayTitle]}>{title}</Text> : null}
            {subtitle ? <Text style={[styles.subtitle, holiday && styles.holidaySubtitle]}>{subtitle}</Text> : null}
          </View>
          {right ? <View style={[styles.right, holiday && styles.holidayRight]}>{right}</View> : null}
          {holiday ? <ChristmasTrim /> : <Text accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={styles.star}>✦</Text>}
        </View>
      ) : null}
      <OfflineBanner />
      {children}
    </>
  )
  return (
    <SafeAreaView style={[styles.safeArea, holiday && styles.holidaySafeArea]} edges={edges}>
      {focused ? <StatusBar style="dark" /> : null}
      <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : 'height'} keyboardVerticalOffset={inTab || headerlessRoutes.has(route.name) ? 0 : 48}>
        {scroll ? (
          <ScrollView
            contentContainerStyle={[styles.content, contentContainerStyle]}
            keyboardShouldPersistTaps="handled"
            refreshControl={refreshControl}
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
  holidaySafeArea: { backgroundColor: '#FFF8F1' },
  fill: { flex: 1, minHeight: 0 },
  content: { width: '100%', maxWidth: 720, alignSelf: 'center', paddingHorizontal: premiumSpacing.lg, paddingTop: 4, paddingBottom: 20, gap: premiumSpacing.lg },
  header: { position: 'relative', flexDirection: 'row', minHeight: 144, alignItems: 'center', overflow: 'hidden', paddingHorizontal: premiumSpacing.lg, paddingVertical: premiumSpacing.lg, backgroundColor: '#FFEAD2', borderWidth: 1, borderColor: '#F3DBC3', borderRadius: premiumRadius.sheet },
  holidayHeader: { minHeight: 0, flexGrow: 0, flexShrink: 0, paddingHorizontal: 0, paddingTop: 4, paddingBottom: 12, backgroundColor: 'transparent', borderWidth: 0, borderBottomWidth: 1, borderBottomColor: '#DCC39A', borderRadius: 0, gap: 8 },
  halo: { position: 'absolute', width: 210, height: 210, borderRadius: 105, backgroundColor: '#FFDBB5', right: -85, top: -75 },
  holidayHalo: { backgroundColor: '#C8E1D0' },
  decorativeDot: { position: 'absolute', width: 72, height: 72, borderRadius: 36, right: 8, bottom: -30, backgroundColor: '#FFFFFF66' },
  heading: { flex: 1, minWidth: 0, zIndex: 1 },
  right: { flexShrink: 0, marginLeft: spacing.sm, zIndex: 2 },
  holidayRight: { padding: 0 },
  eyebrow: { color: colors.orangeDark, fontSize: 9, fontWeight: '900', letterSpacing: 1.1, marginBottom: premiumSpacing.xs },
  holidayEyebrow: { color: '#8A5337' },
  holidayTitle: { color: '#244C3B' },
  holidaySubtitle: { color: premiumColors.inkMuted },
  title: { color: premiumColors.ink, fontSize: 25, lineHeight: 32, fontWeight: '900', letterSpacing: -0.9 },
  subtitle: { maxWidth: 290, color: premiumColors.inkMuted, fontSize: 12, lineHeight: 19, marginTop: premiumSpacing.sm },
  star: { position: 'absolute', right: 22, top: 14, fontSize: 23, color: '#E3A560', opacity: 0.83 },
})
