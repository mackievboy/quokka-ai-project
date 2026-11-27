import { MaterialCommunityIcons } from '@expo/vector-icons'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import type { FoodTruck } from '../api/models'
import { useAppState } from '../hooks/useAppState'
import { colors, radius, shadow, spacing } from '../styles/theme'

interface TruckCardProps {
  compact?: boolean
  onPress: () => void
  truck: FoodTruck
}

export function TruckCard({ compact, onPress, truck }: TruckCardProps) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const liked = favoriteIds.has(truck.id)

  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={[styles.card, compact && styles.compactCard]}>
      <View style={[styles.image, { backgroundColor: truck.heroColor }, compact && styles.compactImage]}><Text style={styles.heroEmoji}>{truck.heroEmoji}</Text><MaterialCommunityIcons name="truck" size={compact ? 22 : 30} color={colors.orange} /></View>
      <View style={styles.body}>
        <View style={styles.topline}>
          <Text numberOfLines={1} style={styles.name}>{truck.name}</Text>
          <Pressable
            accessibilityLabel={liked ? '찜 해제' : '찜하기'}
            accessibilityRole="button"
            hitSlop={8}
            onPress={(event) => {
              event.stopPropagation()
              toggleFavorite(truck.id)
            }}
          >
            <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={22} color={liked ? colors.orange : colors.brownSoft} />
          </Pressable>
        </View>
        <Text style={styles.meta}>{truck.open ? '영업 중' : '영업 종료'} · {truck.distance}</Text>
        <Text style={styles.rating}>★ {truck.rating} <Text style={styles.reviews}>({truck.reviewCount})</Text></Text>
      </View>
    </Pressable>
  )
}

const styles = StyleSheet.create({
  card: { width: 246, overflow: 'hidden', borderWidth: 1, borderColor: colors.line, borderRadius: radius.lg, backgroundColor: colors.white, ...shadow },
  compactCard: { width: '100%', flexDirection: 'row' },
  image: { width: '100%', height: 132, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm },
  compactImage: { width: 112, height: 112 },
  heroEmoji: { fontSize: 48 },
  body: { flex: 1, padding: spacing.md, gap: 4 },
  topline: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  name: { flex: 1, color: colors.brown, fontSize: 15, fontWeight: '900' },
  meta: { color: colors.green, fontSize: 12, fontWeight: '800' },
  rating: { color: colors.orange, fontSize: 12, fontWeight: '900' },
  reviews: { color: colors.brownSoft, fontWeight: '600' },
})
