import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { StyleSheet, Text, View } from 'react-native'

import { foodTrucks } from '../../api/mockData'
import { AppScreen } from '../../components/AppScreen'
import { TruckCard } from '../../components/TruckCard'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, spacing } from '../../styles/theme'

export function CustomerFavoritesScreen() {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { favoriteIds } = useAppState()
  const favorites = foodTrucks.filter((truck) => favoriteIds.has(truck.id))

  return (
    <AppScreen title="찜한 푸드트럭" subtitle="다시 찾고 싶은 푸드트럭을 모아봤어요.">
      <Text style={styles.demoNotice}>찜 상태는 현재 앱 실행 중에만 유지되는 데모입니다.</Text>
      <View style={styles.list}>
        {favorites.length ? favorites.map((truck) => <TruckCard compact key={truck.id} truck={truck} onPress={() => navigation.navigate('TruckDetail', { truckId: truck.id })} />) : <StatusView tone="empty" title="아직 찜한 푸드트럭이 없어요" description="관심 있는 푸드트럭의 하트를 눌러 모아보세요." actionLabel="푸드트럭 찾기" onAction={() => navigation.navigate('CustomerSearch')} />}
      </View>
    </AppScreen>
  )
}

const styles = StyleSheet.create({ demoNotice: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' }, list: { gap: spacing.md } })
