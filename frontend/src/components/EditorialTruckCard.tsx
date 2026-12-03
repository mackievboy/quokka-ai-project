import { MaterialCommunityIcons } from '@expo/vector-icons'
import { Pressable, StyleSheet, Text, View } from 'react-native'

import type { FoodTruck } from '../api/models'
import { useAppState } from '../hooks/useAppState'
import { colors, layout, radius, spacing, typography } from '../styles/theme'

interface EditorialTruckCardProps {
  onPress: () => void
  truck: FoodTruck
}

const categoryIcons: Record<string, keyof typeof MaterialCommunityIcons.glyphMap> = {
  디저트: 'food-croissant',
  한식: 'bowl-mix-outline',
  분식: 'noodles',
  음료: 'coffee-outline',
}

export function EditorialTruckCard({ onPress, truck }: EditorialTruckCardProps) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const liked = favoriteIds.has(truck.id)
  const icon = categoryIcons[truck.category] ?? 'food-outline'

  return (
    <View style={styles.card}>
      <Pressable
        accessibilityLabel={`${truck.name} 상세 보기`}
        accessibilityRole="button"
        onPress={onPress}
        style={({ pressed }) => [styles.cardContent, pressed && styles.pressed]}
      >
        <View style={[styles.visual, { backgroundColor: truck.heroColor }]}>
          <View style={styles.visualTopline}>
            <Text style={styles.mockLabel}>MOCK PREVIEW</Text>
            <Text style={styles.categoryLabel}>{truck.category}</Text>
          </View>
          <MaterialCommunityIcons name={icon} size={54} color={colors.charcoal} />
          <View style={styles.visualCaption}>
            <Text style={styles.area} numberOfLines={1}>{truck.area}</Text>
            <MaterialCommunityIcons name="arrow-top-right" size={18} color={colors.charcoal} />
          </View>
        </View>

        <View style={styles.body}>
          <Text numberOfLines={1} style={styles.name}>{truck.name}</Text>
          <View style={styles.metaRow}>
            <View style={[styles.statusDot, !truck.open && styles.statusDotClosed]} />
            <Text style={styles.status}>{truck.open ? '영업 중' : '영업 종료'}</Text>
            <View style={styles.divider} />
            <Text style={styles.distance}>{truck.distance}</Text>
          </View>
          <Text style={styles.description} numberOfLines={2}>{truck.description}</Text>
          <View style={styles.ratingRow}>
            <MaterialCommunityIcons name="star" size={15} color={colors.orange} />
            <Text style={styles.rating}>{truck.rating.toFixed(1)}</Text>
            <Text style={styles.reviews}>리뷰 {truck.reviewCount}</Text>
          </View>
        </View>
      </Pressable>
      <Pressable
        accessibilityLabel={liked ? '찜 해제' : '찜하기'}
        accessibilityRole="button"
        hitSlop={8}
        onPress={() => toggleFavorite(truck.id)}
        style={styles.favorite}
      >
        <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={21} color={liked ? colors.orange : colors.brown} />
      </Pressable>
    </View>
  )
}

const styles = StyleSheet.create({
  card: {
    width: 284,
    overflow: 'hidden',
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    backgroundColor: colors.paper,
  },
  cardContent: { flex: 1 },
  pressed: { opacity: 0.9, transform: [{ scale: 0.995 }] },
  visual: { height: 172, padding: spacing.lg, justifyContent: 'space-between' },
  visualTopline: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  mockLabel: { ...typography.overline, color: colors.charcoal },
  categoryLabel: { ...typography.caption, color: colors.charcoal },
  visualCaption: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  area: { ...typography.label, flex: 1, color: colors.charcoal },
  body: { padding: spacing.lg, gap: spacing.sm },
  name: { ...typography.section, minHeight: layout.minimumTouchTarget, paddingRight: layout.minimumTouchTarget, color: colors.brown },
  favorite: {
    position: 'absolute',
    top: 172 + spacing.sm,
    right: spacing.sm,
    width: layout.minimumTouchTarget,
    height: layout.minimumTouchTarget,
    alignItems: 'center',
    justifyContent: 'center',
  },
  metaRow: { flexDirection: 'row', alignItems: 'center', gap: 7 },
  statusDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: colors.green },
  statusDotClosed: { backgroundColor: colors.inkMuted },
  status: { ...typography.label, color: colors.brown },
  divider: { width: 1, height: 11, backgroundColor: colors.line },
  distance: { ...typography.label, color: colors.brownSoft },
  description: { ...typography.body, minHeight: 46, color: colors.brownSoft },
  ratingRow: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  rating: { ...typography.label, color: colors.brown },
  reviews: { ...typography.caption, marginLeft: 4, color: colors.inkMuted },
})
