import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { AppScreen } from '../../components/AppScreen'
import { Brand } from '../../components/Brand'
import { SectionTitle } from '../../components/SectionTitle'
import { TruckCard } from '../../components/TruckCard'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

export function CustomerHomeScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()

  return (
    <AppScreen>
      <View style={styles.topline}>
        <Brand compact />
        <Pressable accessibilityRole="button" accessibilityLabel="알림" style={styles.iconButton} onPress={() => navigation.navigate('CustomerInfo', { page: 'notifications' })}><MaterialCommunityIcons name="bell-outline" size={23} color={colors.brown} /></Pressable>
      </View>
      <View>
        <Text style={styles.greeting}>안녕하세요! 👋</Text>
        <Text style={styles.headline}>오늘은 어떤 푸드트럭을 찾으시나요?</Text>
      </View>
      <Pressable style={styles.search} onPress={() => navigation.navigate('CustomerSearch')}>
        <MaterialCommunityIcons name="magnify" size={21} color={colors.brownSoft} />
        <Text style={styles.searchText}>푸드트럭, 메뉴 검색</Text>
      </Pressable>
      <Text style={styles.demoNotice}>푸드트럭·메뉴·영업 정보는 현재 데모 데이터입니다.</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.categories}>
        {[
          ['전체', 'silverware-fork-knife'],
          ['한식', 'rice'],
          ['분식', 'noodles'],
          ['디저트', 'cupcake'],
          ['음료', 'cup'],
        ].map(([label, icon], index) => (
          <Pressable accessibilityRole="button" onPress={() => navigation.navigate('CustomerSearch', { initialCategory: label })} key={label} style={[styles.category, index === 0 && styles.categoryActive]}>
            <MaterialCommunityIcons name={icon as 'rice'} size={22} color={index === 0 ? colors.white : colors.orange} />
            <Text style={[styles.categoryText, index === 0 && styles.categoryTextActive]}>{label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <SectionTitle title="지금 만날 수 있는 푸드트럭" action="더보기" onAction={() => navigation.navigate('CustomerSearch')} />
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.truckRow}>
        {foodTrucks.map((truck) => (
          <TruckCard key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />
        ))}
      </ScrollView>
      <View style={styles.banner}>
        <View style={styles.bannerCopy}>
          <Text style={styles.bannerEyebrow}>오늘의 추천</Text>
          <Text style={styles.bannerTitle}>퇴근길, 따뜻한{`\n`}붕어빵 어때요?</Text>
        </View>
        <Text style={styles.bannerEmoji}>🐟</Text>
      </View>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  topline: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  iconButton: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', borderRadius: 21, backgroundColor: colors.white },
  greeting: { color: colors.brownSoft, fontSize: 14, fontWeight: '700' },
  headline: { color: colors.brown, marginTop: 5, fontSize: 24, lineHeight: 31, fontWeight: '900', letterSpacing: -0.5 },
  search: { minHeight: 50, flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingHorizontal: spacing.lg, borderWidth: 1, borderColor: colors.line, borderRadius: radius.pill, backgroundColor: colors.white },
  searchText: { color: colors.brownSoft, fontSize: 14 },
  demoNotice: { color: colors.brownSoft, marginTop: -4, fontSize: 10, textAlign: 'center' },
  categories: { gap: spacing.sm },
  category: { width: 66, paddingVertical: 10, alignItems: 'center', gap: 5, borderRadius: radius.md, backgroundColor: colors.white, borderWidth: 1, borderColor: colors.line },
  categoryActive: { backgroundColor: colors.orange, borderColor: colors.orange },
  categoryText: { color: colors.brown, fontSize: 11, fontWeight: '800' },
  categoryTextActive: { color: colors.white },
  truckRow: { gap: spacing.md, paddingBottom: spacing.sm },
  banner: { minHeight: 140, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', padding: spacing.xl, overflow: 'hidden', borderRadius: radius.lg, backgroundColor: colors.orangeSoft },
  bannerCopy: { flex: 1 },
  bannerEyebrow: { color: colors.orange, fontSize: 12, fontWeight: '900' },
  bannerTitle: { color: colors.brown, marginTop: spacing.sm, fontSize: 22, lineHeight: 28, fontWeight: '900' },
  bannerEmoji: { fontSize: 66 },
})
