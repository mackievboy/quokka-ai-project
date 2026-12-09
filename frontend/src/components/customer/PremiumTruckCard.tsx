import { MaterialCommunityIcons } from '@expo/vector-icons'
import { ImageBackground, Pressable, StyleSheet, Text, View } from 'react-native'

import type { FoodTruck } from '../../api/models'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { useAppState } from '../../hooks/useAppState'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../../styles/theme'

interface PremiumTruckCardProps {
  compact?: boolean
  onPress: () => void
  truck: FoodTruck
}

export function PremiumTruckCard({ compact = false, onPress, truck }: PremiumTruckCardProps) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const liked = favoriteIds.has(truck.id)

  return (
    <View style={[styles.shell, compact ? styles.compactShell : styles.featureShell]}>
      <Pressable accessibilityRole="button" accessibilityLabel={`${truck.name} 상세 보기`} onPress={onPress} style={compact && styles.compactContent}>
        <ImageBackground source={premiumPhotography.truck(truck.id)} resizeMode="cover" style={[styles.media, compact && styles.compactMedia]} imageStyle={styles.photo}>
          <View style={styles.photoShade} />
          <View style={styles.mockBadge}><Text style={styles.mockBadgeText}>MOCK</Text></View>
          {!compact ? <Text style={styles.distanceOverlay}>{truck.distance}</Text> : null}
        </ImageBackground>
        <View style={[styles.body, compact && styles.compactBody]}>
          <Text numberOfLines={1} style={styles.name}>{truck.name}</Text>
          <View style={styles.metaLine}>
            <Text style={styles.rating}>★ {truck.rating} <Text style={styles.review}>({truck.reviewCount})</Text></Text>
            <Text style={styles.dot}>·</Text>
            <Text style={[styles.status, !truck.open && styles.closed]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
            {compact ? <Text style={styles.distance}>{truck.distance}</Text> : null}
          </View>
          {compact ? <Text numberOfLines={1} style={styles.area}>{truck.area}</Text> : null}
        </View>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={liked ? `${truck.name} 찜 해제` : `${truck.name} 찜하기`}
        hitSlop={8}
        onPress={() => toggleFavorite(truck.id)}
        style={[styles.favorite, compact && styles.compactFavorite]}
      >
        <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={22} color={liked ? premiumColors.accent : premiumColors.ink} />
      </Pressable>
    </View>
  )
}

const styles = StyleSheet.create({
  shell: { overflow: 'hidden', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.card, backgroundColor: premiumColors.paper, ...premiumShadow },
  featureShell: { width: 184 },
  compactShell: { width: '100%', minHeight: 104 },
  compactContent: { flexDirection: 'row', minHeight: 104 },
  media: { height: 152, overflow: 'hidden', backgroundColor: premiumColors.borderSoft },
  compactMedia: { width: 104, height: 104 },
  photo: { width: '100%', height: '100%', borderTopLeftRadius: premiumRadius.card, borderTopRightRadius: premiumRadius.card },
  photoShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(18, 17, 15, 0.02)' },
  mockBadge: { position: 'absolute', top: 10, left: 10, paddingHorizontal: 7, paddingVertical: 4, borderRadius: premiumRadius.pill, backgroundColor: 'rgba(25, 23, 20, 0.72)' },
  mockBadgeText: { color: premiumColors.white, fontSize: 8, fontWeight: '900', letterSpacing: 1 },
  distanceOverlay: { position: 'absolute', left: 12, bottom: 10, color: premiumColors.white, fontSize: 11, fontWeight: '800', textShadowColor: '#000', textShadowRadius: 8 },
  body: { padding: premiumSpacing.md, gap: premiumSpacing.xs },
  compactBody: { flex: 1, justifyContent: 'center', paddingHorizontal: premiumSpacing.md, paddingRight: 46 },
  name: { color: premiumColors.ink, fontSize: 15, fontWeight: '900', letterSpacing: -0.35 },
  metaLine: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 4 },
  rating: { color: premiumColors.accent, fontSize: 12, fontWeight: '900' },
  review: { color: premiumColors.inkMuted, fontWeight: '600' },
  dot: { color: premiumColors.border },
  status: { color: premiumColors.sage, fontSize: 11, fontWeight: '800' },
  closed: { color: premiumColors.inkMuted },
  distance: { color: premiumColors.inkMuted, marginLeft: 2, fontSize: 11 },
  area: { color: premiumColors.inkMuted, fontSize: 11 },
  favorite: { position: 'absolute', right: 10, top: 10, width: 36, height: 36, alignItems: 'center', justifyContent: 'center', borderRadius: 18, backgroundColor: 'rgba(255,255,255,0.92)' },
  compactFavorite: { top: 34, minWidth: 44, minHeight: 44, backgroundColor: 'transparent' },
})
