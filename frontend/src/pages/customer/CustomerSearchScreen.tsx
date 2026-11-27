import { MaterialCommunityIcons } from '@expo/vector-icons'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useMemo, useState } from 'react'
import { ScrollView, StyleSheet, Text, TextInput, View } from 'react-native'

import { categories, foodTrucks } from '../../api/mockData'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { TruckCard } from '../../components/TruckCard'
import { StatusView } from '../../components/StatusView'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'CustomerSearch'>

export function CustomerSearchScreen({ navigation, route }: Props) {
  const [query, setQuery] = useState('')
  const initial = categories.find((item) => item === route.params?.initialCategory) ?? '전체'
  const [category, setCategory] = useState<(typeof categories)[number]>(initial)
  const filtered = useMemo(
    () => foodTrucks.filter((truck) => (category === '전체' || truck.category === category) && `${truck.name} ${truck.menus.map((menu) => menu.name).join(' ')}`.includes(query.trim())),
    [category, query],
  )

  return (
    <AppScreen title="푸드트럭 검색" subtitle="이름이나 먹고 싶은 메뉴로 찾아보세요.">
      <View style={styles.search}>
        <MaterialCommunityIcons name="magnify" size={21} color={colors.brownSoft} />
        <TextInput autoFocus value={query} onChangeText={setQuery} placeholder="붕어빵, 타코야키..." placeholderTextColor={colors.brownSoft} style={styles.input} />
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filters}>
        {categories.map((item) => <Chip key={item} label={item} selected={category === item} onPress={() => setCategory(item)} />)}
      </ScrollView>
      <Text style={styles.demoNotice}>검색 결과는 Backend 미연동 상태의 데모 데이터입니다.</Text>
      <View style={styles.list}>
        {filtered.length ? filtered.map((truck) => <TruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />) : <StatusView tone="empty" title="검색 결과가 없어요" description="다른 메뉴나 푸드트럭 이름을 입력하거나 카테고리를 바꿔 보세요." actionLabel="검색 초기화" onAction={() => { setQuery(''); setCategory('전체') }} />}
      </View>
    </AppScreen>
  )
}

const styles = StyleSheet.create({
  search: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: spacing.sm, paddingHorizontal: spacing.lg, borderWidth: 1, borderColor: colors.line, borderRadius: radius.pill, backgroundColor: colors.white },
  input: { flex: 1, color: colors.brown, fontSize: 15 },
  filters: { gap: spacing.sm },
  demoNotice: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' },
  list: { gap: spacing.md },
})
