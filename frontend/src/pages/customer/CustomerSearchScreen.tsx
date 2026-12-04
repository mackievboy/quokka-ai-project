import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useNavigation, useRoute } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useMemo, useState } from 'react'
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { categories, foodTrucks } from '../../api/mockData'
import { PremiumTruckCard } from '../../components/customer/PremiumTruckCard'
import { StatusView } from '../../components/StatusView'
import type { RootStackParamList } from '../../navigation/types'
import { premiumColors, premiumRadius, premiumSpacing } from '../../styles/theme'

export function CustomerSearchScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const route = useRoute()
  const params = route.params as RootStackParamList['CustomerSearch']
  const initial = categories.find((item) => item === params?.initialCategory) ?? '전체'
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<(typeof categories)[number]>(initial)
  const filtered = useMemo(
    () => foodTrucks.filter((truck) => (category === '전체' || truck.category === category) && `${truck.name} ${truck.menus.map((menu) => menu.name).join(' ')}`.includes(query.trim())),
    [category, query],
  )

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'left', 'right']}>
      <StatusBar style="dark" />
      <ScrollView keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false} contentContainerStyle={styles.content}>
        <View style={styles.headingRow}>
          {route.name === 'CustomerSearch' && navigation.canGoBack() ? (
            <Pressable accessibilityRole="button" accessibilityLabel="뒤로 가기" onPress={() => navigation.goBack()} style={styles.backButton}>
              <MaterialCommunityIcons name="chevron-left" size={28} color={premiumColors.ink} />
            </Pressable>
          ) : null}
          <View style={styles.headingCopy}><Text style={styles.eyebrow}>FIND YOUR TASTE</Text><Text style={styles.title}>푸드트럭 검색</Text></View>
        </View>
        <View style={styles.searchBox}>
          <MaterialCommunityIcons name="magnify" size={22} color={premiumColors.ink} />
          <TextInput
            accessibilityLabel="푸드트럭과 메뉴 검색어"
            value={query}
            onChangeText={setQuery}
            placeholder="붕어빵, 타코야키, 커피"
            placeholderTextColor={premiumColors.inkMuted}
            returnKeyType="search"
            style={styles.input}
          />
          {query ? <Pressable accessibilityRole="button" accessibilityLabel="검색어 지우기" onPress={() => setQuery('')}><MaterialCommunityIcons name="close-circle" size={19} color={premiumColors.border} /></Pressable> : null}
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filters}>
          {categories.map((item) => (
            <Pressable accessibilityRole="button" key={item} onPress={() => setCategory(item)} style={[styles.filter, category === item && styles.filterSelected]}>
              <Text style={[styles.filterText, category === item && styles.filterTextSelected]}>{item}</Text>
            </Pressable>
          ))}
        </ScrollView>
        <View style={styles.resultHeader}>
          <Text style={styles.resultTitle}>{query.trim() ? `'${query.trim()}' ` : ''}검색 결과</Text>
          <Text style={styles.resultCount}>{filtered.length}곳 · MOCK</Text>
        </View>
        <View style={styles.list}>
          {filtered.length ? filtered.map((truck) => (
            <PremiumTruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />
          )) : (
            <StatusView tone="empty" title="검색 결과가 없어요" description="다른 메뉴나 푸드트럭 이름을 입력하거나 카테고리를 바꿔 보세요." actionLabel="검색 초기화" onAction={() => { setQuery(''); setCategory('전체') }} />
          )}
        </View>
        <Text style={styles.demoNotice}>현재 결과는 Backend 미연동 상태의 데모 데이터이며 실제 영업 정보가 아닙니다.</Text>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: premiumColors.canvas },
  content: { paddingHorizontal: premiumSpacing.lg, paddingBottom: premiumSpacing.xxl, gap: premiumSpacing.lg },
  headingRow: { minHeight: 62, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm },
  backButton: { width: 42, height: 42, alignItems: 'center', justifyContent: 'center', marginLeft: -8 },
  headingCopy: { flex: 1 },
  eyebrow: { color: premiumColors.accent, marginBottom: 2, fontSize: 9, fontWeight: '900', letterSpacing: 1.4 },
  title: { color: premiumColors.ink, fontSize: 27, fontWeight: '900', letterSpacing: -0.9 },
  searchBox: { minHeight: 54, flexDirection: 'row', alignItems: 'center', gap: premiumSpacing.sm, paddingHorizontal: premiumSpacing.md, borderWidth: 1, borderColor: premiumColors.border, borderRadius: premiumRadius.control, backgroundColor: premiumColors.paper },
  input: { flex: 1, color: premiumColors.ink, fontSize: 15, fontWeight: '600' },
  filters: { gap: premiumSpacing.sm },
  filter: { paddingHorizontal: premiumSpacing.lg, paddingVertical: 10, borderWidth: 1, borderColor: premiumColors.border, borderRadius: premiumRadius.pill, backgroundColor: 'transparent' },
  filterSelected: { borderColor: premiumColors.ink, backgroundColor: premiumColors.ink },
  filterText: { color: premiumColors.inkMuted, fontSize: 12, fontWeight: '700' },
  filterTextSelected: { color: premiumColors.white },
  resultHeader: { flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-between', marginTop: premiumSpacing.xs },
  resultTitle: { flex: 1, color: premiumColors.ink, fontSize: 17, fontWeight: '900', letterSpacing: -0.5 },
  resultCount: { color: premiumColors.inkMuted, fontSize: 10, fontWeight: '700' },
  list: { gap: premiumSpacing.md },
  demoNotice: { color: premiumColors.inkMuted, fontSize: 10, lineHeight: 15, textAlign: 'center' },
})
