import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { DeveloperConnectionStatus } from '../../components/DeveloperConnectionStatus'
import { TrukuIllustration } from '../../components/TrukuIllustration'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

const shortcuts = [
  { label: '매장 관리', icon: 'store-outline', route: 'OwnerTabs' },
  { label: '메뉴 관리', icon: 'food-outline', route: 'OwnerTabs' },
  { label: '영업 일정', icon: 'calendar-outline', route: 'OwnerSchedule' },
  { label: '광고 제작', icon: 'bullhorn-outline', route: 'OwnerAdCreator' },
] as const

export function OwnerDashboardScreen() {
  const winter = useSeasonalTheme().season === 'christmas'
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()

  return (
    <AppScreen>
      <View style={[styles.header, winter && styles.winterHero]}><ChristmasBackdrop scene="ownerWorkspace" shade={0.63} /><ChristmasHeroTrim />
        <View style={styles.heading}>
          <Text style={[styles.eyebrow, winter && styles.winterEyebrow]}>OWNER STUDIO</Text>
          <Text accessibilityRole="header" style={[styles.title, winter && styles.winterTitle]} textBreakStrategy="highQuality">
            안녕하세요,{`\n`}쿼카 푸드트럭 님
          </Text>
          <Text style={[styles.subtitle, winter && styles.winterSub]}>운영 현황을 한눈에 확인해 보세요.</Text>
        </View>
        <View style={styles.headerActions}>
          <TrukuIllustration mood="hello" size={54} />
          <Pressable
            accessibilityHint="점주 프로필과 계정 설정 화면으로 이동합니다."
            accessibilityLabel="점주 프로필 및 설정"
            accessibilityRole="button"
            hitSlop={8}
            onPress={() => navigation.navigate('OwnerProfileSettings')}
            style={({ pressed }) => [styles.settingsButton, pressed && styles.settingsButtonPressed]}
          >
            <MaterialCommunityIcons name="cog-outline" size={23} color={colors.brown} />
          </Pressable>
        </View>
      </View>
      <View style={styles.metrics}>
        <AppCard style={[styles.metric, styles.metricGreen]}><Text style={styles.metricLabel}>오늘 방문 수</Text><Text style={styles.metricValue}>128</Text><Text style={styles.metricUnit}>명</Text></AppCard>
        <AppCard style={[styles.metric, styles.metricPink]}><Text style={styles.metricLabel}>찜한 수</Text><Text style={styles.metricValue}>42</Text><Text style={styles.metricUnit}>회</Text></AppCard>
      </View>
      <Pressable accessibilityRole="button" onPress={() => navigation.navigate('OwnerProfileSettings')}><AppCard style={styles.profileRow}><Text style={styles.adminTitle}>점주 프로필·설정</Text><MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} /></AppCard></Pressable>
      <View style={styles.shortcuts}>
        {shortcuts.map((item, index) => (
          <Pressable key={item.label} style={styles.shortcut} onPress={() => index === 0 ? navigation.navigate('OwnerTabs', { screen: 'OwnerTruck' }) : index === 1 ? navigation.navigate('OwnerTabs', { screen: 'OwnerMenu' }) : navigation.navigate(item.route)}>
            <View style={styles.shortcutIcon}><MaterialCommunityIcons name={item.icon} size={25} color={colors.orange} /></View>
            <Text style={styles.shortcutText}>{item.label}</Text>
          </Pressable>
        ))}
      </View>
      <Pressable accessibilityRole="button" onPress={() => navigation.navigate('OwnerSchedule')}><AppCard style={styles.notice}>
        <View style={styles.noticeIcon}><MaterialCommunityIcons name="calendar-check" size={25} color={colors.green} /></View>
        <View style={styles.noticeCopy}><Text style={styles.noticeTitle}>내일 영업 일정이 등록되어 있습니다.</Text><Text style={styles.noticeText}>서울숲 가족마당 · 11:00–17:00</Text></View>
        <MaterialCommunityIcons name="chevron-right" size={22} color={colors.brownSoft} />
      </AppCard></Pressable>
      {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <DeveloperConnectionStatus /> : null}
      {__DEV__ ? <AppCard style={styles.admin}><Text style={styles.adminTitle}>운영 관리</Text><Text style={styles.adminText}>관리자 신청 검토 화면도 함께 확인할 수 있어요.</Text><Pressable onPress={() => navigation.navigate('AdminDashboard')}><Text style={styles.adminLink}>관리자 화면 열기 →</Text></Pressable></AppCard> : null}
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  winterHero: { backgroundColor: '#1F4D3A', borderColor: '#D4AD69', borderWidth: 1, minHeight: 180 },
  winterTitle: { color: '#FFFDF8' },
  winterSub: { color: '#F4E9D6' },
  winterEyebrow: { color: '#F3D49A' },
  header: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md, padding: 19, overflow: 'hidden', borderRadius: 26, borderWidth: 1, borderColor: '#F1D8BE', backgroundColor: '#FFEAD3' },
  heading: { flex: 1, minWidth: 0 },
  headerActions: { flexShrink: 0, flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  eyebrow: { color: colors.orange, marginBottom: spacing.xs, fontSize: 12, fontWeight: '800' },
  title: { flexShrink: 1, color: colors.brown, fontSize: 24, fontWeight: '900', letterSpacing: -0.9, lineHeight: 31 },
  subtitle: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 14, lineHeight: 21 },
  settingsButton: { width: 46, height: 46, flexShrink: 0, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, borderRadius: 23, backgroundColor: colors.white },
  settingsButtonPressed: { opacity: 0.78, transform: [{ scale: 0.97 }] },
  metrics: { flexDirection: 'row', gap: spacing.md },
  metric: { flex: 1, minHeight: 120 },
  metricGreen: { backgroundColor: colors.greenSoft },
  metricPink: { backgroundColor: colors.pinkSoft },
  metricLabel: { color: colors.brownSoft, fontSize: 12, fontWeight: '700' },
  metricValue: { color: colors.brown, marginTop: spacing.sm, fontSize: 32, fontWeight: '900' },
  metricUnit: { color: colors.brownSoft, fontSize: 11 },
  shortcuts: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  shortcut: { width: '48%', minHeight: 112, alignItems: 'center', justifyContent: 'center', gap: spacing.sm, borderWidth: 1, borderColor: '#E9D9CA', borderRadius: 20, backgroundColor: colors.white },
  shortcutIcon: { width: 46, height: 46, alignItems: 'center', justifyContent: 'center', borderRadius: 23, backgroundColor: colors.orangeSoft },
  shortcutText: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  notice: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  noticeIcon: { width: 46, height: 46, alignItems: 'center', justifyContent: 'center', borderRadius: 23, backgroundColor: colors.greenSoft },
  noticeCopy: { flex: 1 },
  noticeTitle: { color: colors.brown, fontSize: 13, fontWeight: '900' },
  noticeText: { color: colors.brownSoft, marginTop: 4, fontSize: 11 },
  admin: { backgroundColor: colors.orangeSoft },
  adminTitle: { color: colors.brown, fontWeight: '900' },
  adminText: { color: colors.brownSoft, marginVertical: 5, fontSize: 12 },
  adminLink: { color: colors.orange, fontSize: 13, fontWeight: '900' },
  profileRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
})
