import { MaterialCommunityIcons } from '@expo/vector-icons'
import { ImageBackground, Pressable, StyleSheet, Text, View } from 'react-native'

import type { FoodTruck } from '../../api/models'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { useAppState } from '../../hooks/useAppState'
import { premiumColors, premiumShadow } from '../../styles/theme'

// Shared search/favorites card. One unified media/editorial pattern, independent
// image and favorite actions, and no synthetic backend success or map availability.
interface PremiumTruckCardProps {
  compact?: boolean
  onPress: () => void
  truck: FoodTruck
}

const P = {
  ink: '#322014',
  muted: '#81685A',
  cream: '#FFF8F1',
  line: '#F0E1D4',
  orange: premiumColors.accent,
  sage: premiumColors.sage,
} as const

export function PremiumTruckCard({ compact = false, onPress, truck }: PremiumTruckCardProps) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const liked = favoriteIds.has(truck.id)
  return <View style={[styles.card, compact && styles.compactCard]}>
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={truck.name + ' 상세 보기'}
      style={styles.mainHit}
      onPress={onPress}
    >
      <ImageBackground
        source={premiumPhotography.truck(truck.id)}
        resizeMode="cover"
        style={[styles.photo, compact && styles.compactPhoto]}
        imageStyle={styles.photoCorners}
      >
        <View style={styles.mockTag}><Text style={styles.mockText}>MOCK</Text></View>
        {!compact ? <View style={styles.photoDistance}><MaterialCommunityIcons name="map-marker" size={11} color="#fff" /><Text style={styles.photoDistanceText}>{truck.distance}</Text></View> : null}
      </ImageBackground>
      <View style={styles.body}>
        <Text numberOfLines={1} style={styles.category}>{truck.category}  ·  STREET FOOD</Text>
        <Text numberOfLines={1} style={styles.name}>{truck.name}</Text>
        <View style={styles.locationRow}><MaterialCommunityIcons name="map-marker-outline" size={14} color={P.muted} /><Text numberOfLines={1} style={styles.location}>{truck.area} · {truck.distance}</Text></View>
        <View style={styles.meta}>
          <MaterialCommunityIcons name="star" size={13} color={P.orange} />
          <Text style={styles.rating}>{truck.rating.toFixed(1)}</Text>
          <Text style={styles.review}>({truck.reviewCount})</Text>
          <View style={styles.metaDot} />
          <Text style={[styles.open, !truck.open && styles.closed]}>{truck.open ? '영업 중' : '영업 종료'}</Text>
        </View>
      </View>
    </Pressable>
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={truck.name + (liked ? ' 찜 해제' : ' 찜하기')}
      accessibilityState={{ selected: liked }}
      hitSlop={8}
      onPress={() => toggleFavorite(truck.id)}
      style={styles.favorite}
    >
      <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={21} color={liked ? P.orange : P.ink} />
    </Pressable>
  </View>
}

const styles = StyleSheet.create({
  card: { overflow: 'hidden', borderRadius: 22, borderWidth: 1, borderColor: P.line, backgroundColor: '#FFFFFF', ...premiumShadow },
  compactCard: { minHeight: 150 },
  mainHit: { minHeight: 150, flexDirection: 'row' },
  photo: { width: 142, minHeight: 150, justifyContent: 'flex-start', padding: 9, backgroundColor: '#FFE7CF' },
  compactPhoto: { width: 132 },
  photoCorners: { borderTopLeftRadius: 21, borderBottomLeftRadius: 21 },
  mockTag: { alignSelf: 'flex-start', borderRadius: 7, paddingVertical: 5, paddingHorizontal: 7, backgroundColor: 'rgba(40,23,14,0.76)' },
  mockText: { color: '#FFFFFF', letterSpacing: 0.8, fontSize: 8, fontWeight: '900' },
  photoDistance: { position: 'absolute', left: 10, bottom: 10, flexDirection: 'row', gap: 2, padding: 5, borderRadius: 7, backgroundColor: 'rgba(40,23,14,0.76)' },
  photoDistanceText: { color: '#FFFFFF', fontSize: 10, fontWeight: '800' },
  body: { minWidth: 0, flex: 1, justifyContent: 'center', paddingLeft: 14, paddingRight: 43, paddingVertical: 10, gap: 6 },
  category: { color: '#C36020', fontSize: 8, fontWeight: '900', letterSpacing: 0.7 },
  name: { color: P.ink, fontSize: 17, fontWeight: '900', letterSpacing: -0.65 },
  locationRow: { flexDirection: 'row', alignItems: 'center', gap: 2 },
  location: { flexShrink: 1, color: P.muted, fontSize: 10, lineHeight: 14 },
  meta: { flexDirection: 'row', alignItems: 'center', gap: 3, flexWrap: 'wrap', marginTop: 4 },
  rating: { color: P.ink, fontSize: 11, fontWeight: '900' },
  review: { color: P.muted, fontSize: 10 },
  metaDot: { width: 4, height: 4, borderRadius: 2, marginHorizontal: 3, backgroundColor: P.line },
  open: { color: P.sage, fontSize: 10, fontWeight: '900' },
  closed: { color: P.muted },
  favorite: { position: 'absolute', right: 9, top: 10, width: 38, height: 38, justifyContent: 'center', alignItems: 'center', borderRadius: 19, backgroundColor: '#FFF3E9' },
})
