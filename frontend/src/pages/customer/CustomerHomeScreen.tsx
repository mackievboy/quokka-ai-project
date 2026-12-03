import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { Image, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { AppScreen } from '../../components/AppScreen'
import { EditorialTruckCard } from '../../components/EditorialTruckCard'
import type { RootStackParamList } from '../../navigation/types'
import { colors, layout, radius, spacing, typography } from '../../styles/theme'

const categories = [
  { label: '전체', icon: 'view-grid-outline' },
  { label: '한식', icon: 'bowl-mix-outline' },
  { label: '분식', icon: 'noodles' },
  { label: '디저트', icon: 'food-croissant' },
  { label: '음료', icon: 'coffee-outline' },
] as const

export function CustomerHomeScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { width } = useWindowDimensions()
  const compact = width < 360

  return (
    <AppScreen contentContainerStyle={styles.screenContent}>
      <View style={styles.header}>
        <View>
          <Text style={styles.wordmark}>트럭세권</Text>
          <Text style={styles.wordmarkSub}>LOCAL FOOD DISCOVERY</Text>
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="알림"
          hitSlop={8}
          style={({ pressed }) => [styles.iconButton, pressed && styles.pressed]}
          onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })}
        >
          <MaterialCommunityIcons name="bell-outline" size={22} color={colors.brown} />
        </Pressable>
      </View>

      <View style={styles.heroCopy}>
        <Text style={styles.eyebrow}>NEARBY EDIT · TODAY</Text>
        <Text style={[styles.headline, compact && styles.compactHeadline]}>동네의 맛을{`\n`}가까이 발견하세요.</Text>
        <Text style={styles.intro}>오늘 문을 연 푸드트럭과 메뉴를 한눈에 둘러보세요.</Text>
      </View>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="푸드트럭과 메뉴 검색"
        style={({ pressed }) => [styles.search, pressed && styles.pressed]}
        onPress={() => navigation.navigate('CustomerSearch')}
      >
        <MaterialCommunityIcons name="magnify" size={22} color={colors.brown} />
        <Text style={styles.searchText}>푸드트럭, 메뉴 또는 동네 검색</Text>
        <MaterialCommunityIcons name="arrow-right" size={20} color={colors.brownSoft} />
      </Pressable>

      <View style={styles.dataNotice}>
        <Text style={styles.dataNoticeLabel}>DEMO</Text>
        <Text style={styles.dataNoticeText}>현재 화면의 매장·메뉴·영업 정보는 가상 데이터입니다.</Text>
      </View>

      <View style={styles.categorySection}>
        <Text style={styles.smallSectionTitle}>카테고리</Text>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.categories}>
          {categories.map(({ label, icon }, index) => (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${label} 카테고리 보기`}
              key={label}
              onPress={() => navigation.navigate('CustomerSearch', { initialCategory: label })}
              style={({ pressed }) => [styles.category, index === 0 && styles.categoryActive, pressed && styles.pressed]}
            >
              <MaterialCommunityIcons name={icon} size={18} color={index === 0 ? colors.white : colors.brown} />
              <Text style={[styles.categoryText, index === 0 && styles.categoryTextActive]}>{label}</Text>
            </Pressable>
          ))}
        </ScrollView>
      </View>

      <View style={styles.sectionHeader}>
        <View style={styles.sectionCopy}>
          <Text style={styles.sectionKicker}>NEAR YOU</Text>
          <Text style={styles.sectionTitle}>지금 만날 수 있는 곳</Text>
        </View>
        <Pressable accessibilityRole="button" hitSlop={10} onPress={() => navigation.navigate('CustomerSearch')} style={styles.textAction}>
          <Text style={styles.textActionLabel}>전체 보기</Text>
          <MaterialCommunityIcons name="arrow-right" size={17} color={colors.brown} />
        </Pressable>
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.truckRow} snapToInterval={296} decelerationRate="fast">
        {foodTrucks.map((truck) => (
          <EditorialTruckCard key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />
        ))}
      </ScrollView>

      <Pressable
        accessibilityRole="button"
        accessibilityLabel="지도에서 주변 푸드트럭 보기"
        onPress={() => navigation.navigate('CustomerTabs', { screen: 'CustomerMap' })}
        style={({ pressed }) => [styles.editorialBanner, pressed && styles.pressed]}
      >
        <View style={[styles.bannerCopy, compact && styles.compactBannerCopy]}>
          <Text style={styles.bannerKicker}>WEEKEND ROUTE · MOCK</Text>
          <Text style={[styles.bannerTitle, compact && styles.compactBannerTitle]}>산책길에 만나는{`\n`}오늘의 푸드트럭</Text>
          <View style={styles.bannerAction}>
            <Text style={styles.bannerActionText}>지도에서 둘러보기</Text>
            <MaterialCommunityIcons name="arrow-top-right" size={18} color={colors.white} />
          </View>
        </View>
        <Image accessible={false} source={require('../../assets/quokka-foodtruck-hero.png')} style={[styles.bannerImage, compact && styles.compactBannerImage]} />
      </Pressable>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  screenContent: {
    width: '100%',
    maxWidth: layout.contentMaxWidth,
    alignSelf: 'center',
    paddingHorizontal: layout.screenGutter,
    paddingTop: spacing.md,
    paddingBottom: spacing.xxxl,
    gap: spacing.xl,
  },
  pressed: { opacity: 0.82 },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  wordmark: { color: colors.brown, fontSize: 21, lineHeight: 24, fontWeight: '900', letterSpacing: -0.7 },
  wordmarkSub: { ...typography.overline, marginTop: 2, color: colors.inkMuted, fontSize: 8 },
  iconButton: {
    width: layout.minimumTouchTarget,
    height: layout.minimumTouchTarget,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.pill,
    backgroundColor: colors.paper,
  },
  heroCopy: { paddingTop: spacing.md, paddingBottom: spacing.sm },
  eyebrow: { ...typography.overline, color: colors.orange },
  headline: { ...typography.display, marginTop: spacing.md, color: colors.brown },
  compactHeadline: { fontSize: 32, lineHeight: 39 },
  intro: { ...typography.body, maxWidth: 330, marginTop: spacing.md, color: colors.brownSoft },
  search: {
    minHeight: 58,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    borderWidth: 1,
    borderColor: colors.brown,
    borderRadius: radius.md,
    backgroundColor: colors.paper,
  },
  searchText: { ...typography.body, flex: 1, color: colors.brownSoft },
  dataNotice: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginTop: -spacing.md },
  dataNoticeLabel: { ...typography.overline, color: colors.orange },
  dataNoticeText: { ...typography.caption, flex: 1, color: colors.inkMuted },
  categorySection: { gap: spacing.md },
  smallSectionTitle: { ...typography.label, color: colors.brown },
  categories: { gap: spacing.sm, paddingRight: layout.screenGutter },
  category: {
    minHeight: layout.minimumTouchTarget,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 7,
    paddingHorizontal: 14,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.pill,
    backgroundColor: colors.paper,
  },
  categoryActive: { borderColor: colors.charcoal, backgroundColor: colors.charcoal },
  categoryText: { ...typography.label, color: colors.brown },
  categoryTextActive: { color: colors.white },
  sectionHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', gap: spacing.md },
  sectionCopy: { flex: 1, gap: 3 },
  sectionKicker: { ...typography.overline, color: colors.green },
  sectionTitle: { ...typography.section, color: colors.brown },
  textAction: { minHeight: layout.minimumTouchTarget, flexDirection: 'row', alignItems: 'center', gap: 4 },
  textActionLabel: { ...typography.label, color: colors.brown },
  truckRow: { gap: spacing.md, paddingRight: layout.screenGutter, paddingBottom: spacing.sm },
  editorialBanner: {
    minHeight: 196,
    overflow: 'hidden',
    flexDirection: 'row',
    borderRadius: radius.md,
    backgroundColor: colors.green,
  },
  bannerCopy: { zIndex: 1, flex: 1, padding: spacing.xl, justifyContent: 'center' },
  compactBannerCopy: { padding: spacing.lg },
  bannerKicker: { ...typography.overline, color: '#DBE4D9' },
  bannerTitle: { ...typography.title, marginTop: spacing.md, color: colors.white },
  compactBannerTitle: { fontSize: 21, lineHeight: 27 },
  bannerAction: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, marginTop: spacing.xl },
  bannerActionText: { ...typography.label, color: colors.white },
  bannerImage: { width: 150, height: '100%', opacity: 0.82, resizeMode: 'cover' },
  compactBannerImage: { width: 104 },
})
