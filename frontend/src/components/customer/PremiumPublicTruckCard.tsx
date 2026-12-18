import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useEffect, useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import type { PublicStoreListItem } from '../../api/publicReadModels.ts'
import { publicDistance, publicOpenStatus } from '../../features/publicReadPreview/state.ts'
import { useAppState } from '../../hooks/useAppState.tsx'
import { premiumColors, premiumRadius, premiumShadow, premiumSpacing } from '../../styles/theme.ts'

const FALLBACK_TRUCK = require('../../assets/christmas/approved-pack/trucks/red_truck.png')

function locationText(store: PublicStoreListItem) {
  return store.displayLocation?.placeName ?? store.displayLocation?.region?.name ?? null
}

export function PremiumPublicTruckCard({ compact = true, onPress, store }: { compact?: boolean; onPress(): void; store: PublicStoreListItem }) {
  const { favoriteIds, toggleFavorite } = useAppState()
  const [imageFailed, setImageFailed] = useState(false)
  const liked = favoriteIds.has(store.id)
  const distance = publicDistance(store.distanceM)
  const location = locationText(store)
  useEffect(() => setImageFailed(false), [store.imageUrl])

  return <View style={[styles.shell, compact ? styles.compactShell : styles.featureShell]}>
    <Pressable accessibilityRole="button" accessibilityLabel={`${store.name} 상세 보기`} onPress={onPress} style={compact && styles.compactContent}>
      <Image
        key={store.imageUrl ?? 'fallback'}
        accessibilityLabel={store.imageUrl && !imageFailed ? '푸드트럭 대표 이미지' : '기본 푸드트럭 이미지'}
        source={store.imageUrl && !imageFailed ? { uri: store.imageUrl, cache: 'reload' } : FALLBACK_TRUCK}
        resizeMode={store.imageUrl && !imageFailed ? 'cover' : 'contain'}
        onError={() => setImageFailed(true)}
        style={[styles.media, compact && styles.compactMedia]}
      />
      <View style={[styles.body, compact && styles.compactBody]}>
        <Text numberOfLines={1} style={styles.name}>{store.name}</Text>
        <Text numberOfLines={1} style={styles.category}>{store.category.name}</Text>
        <View style={styles.metaLine}>
          <Text style={[styles.status, store.isOpen === false && styles.closed]}>{publicOpenStatus(store.isOpen)}</Text>
          {distance ? <Text style={styles.meta}>{distance}</Text> : null}
        </View>
        {location ? <Text numberOfLines={1} style={styles.meta}>{location}</Text> : null}
      </View>
    </Pressable>
    <Pressable accessibilityRole="button" accessibilityLabel={liked ? `${store.name} 찜 해제` : `${store.name} 찜하기`} accessibilityState={{ selected: liked }} hitSlop={8} onPress={() => toggleFavorite(store.id)} style={[styles.favorite, compact && styles.compactFavorite]}>
      <MaterialCommunityIcons name={liked ? 'heart' : 'heart-outline'} size={22} color={liked ? premiumColors.accent : premiumColors.ink} />
    </Pressable>
  </View>
}

const styles = StyleSheet.create({
  shell: { overflow: 'hidden', borderWidth: 1, borderColor: premiumColors.borderSoft, borderRadius: premiumRadius.card, backgroundColor: premiumColors.paper, ...premiumShadow },
  featureShell: { width: 184 },
  compactShell: { width: '100%', minHeight: 104 },
  compactContent: { flexDirection: 'row', minHeight: 104 },
  media: { width: '100%', height: 152, backgroundColor: '#FFF0DF' },
  compactMedia: { width: 104, height: 104 },
  body: { padding: premiumSpacing.md, gap: premiumSpacing.xs },
  compactBody: { flex: 1, justifyContent: 'center', paddingHorizontal: premiumSpacing.md, paddingRight: 46 },
  name: { color: premiumColors.ink, fontSize: 15, fontWeight: '900', letterSpacing: -0.35 },
  category: { color: premiumColors.accentDark, fontSize: 10, fontWeight: '800' },
  metaLine: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 7 },
  status: { color: premiumColors.sage, fontSize: 11, fontWeight: '800' },
  closed: { color: premiumColors.inkMuted },
  meta: { color: premiumColors.inkMuted, fontSize: 11 },
  favorite: { position: 'absolute', right: 10, top: 10, width: 36, height: 36, alignItems: 'center', justifyContent: 'center', borderRadius: 18, backgroundColor: 'rgba(255,255,255,0.92)' },
  compactFavorite: { top: 34, minWidth: 44, minHeight: 44, backgroundColor: 'transparent' },
})
