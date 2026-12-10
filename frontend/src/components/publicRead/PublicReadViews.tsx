import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import type { PublicMenuItem, PublicStoreDetail, PublicStoreListItem } from '../../api/publicReadModels'
import { publicDistance, publicOpenStatus, publicPrice, publicSessionTime } from '../../features/publicReadPreview/state'
import { colors, radius, spacing } from '../../styles/theme'
import { AppCard } from '../AppCard'

function transmittedLocation(store: PublicStoreListItem) {
  return store.displayLocation?.placeName ?? store.displayLocation?.region?.name ?? null
}

function PublicThumbnail({ url, detail = false }: { url: string | null; detail?: boolean }) {
  const [failed, setFailed] = useState(false)
  if (!url || failed) {
    return <View style={[styles.placeholder, detail && styles.detailPlaceholder]} accessibilityLabel="등록된 대표 이미지 없음">
      <MaterialCommunityIcons name="truck-outline" size={34} color={colors.orange} />
    </View>
  }
  return <Image source={{ uri: url }} resizeMode="cover"
    style={detail ? styles.detailImage : styles.thumbnailImage}
    accessibilityLabel="푸드트럭 대표 이미지" onError={() => setFailed(true)} />
}

export function PublicStoreCard({ onPress, selected, store }: { onPress: () => void; selected: boolean; store: PublicStoreListItem }) {
  const distance = publicDistance(store.distanceM)
  const location = transmittedLocation(store)
  const status = publicOpenStatus(store.isOpen)

  return (
    <Pressable accessibilityRole="button" accessibilityState={{ selected }} accessibilityLabel={`${store.name} 상세 보기`} onPress={onPress}>
      <AppCard style={[styles.storeCard, selected && styles.selectedCard]}>
        <PublicThumbnail key={store.imageUrl ?? 'no-image'} url={store.imageUrl} />
        <View style={styles.storeCopy}>
          <View style={styles.row}>
            <Text style={styles.storeName}>{store.name}</Text>
            <View style={[styles.statusBadge, store.isOpen === true && styles.openBadge, store.isOpen === false && styles.closedBadge]}>
              <Text style={styles.statusText}>{status}</Text>
            </View>
          </View>
          <Text style={styles.category}>{store.category.name}</Text>
          {location || distance ? <Text style={styles.meta}>{[location, distance].filter(Boolean).join(' · ')}</Text> : null}
        </View>
      </AppCard>
    </Pressable>
  )
}

function SessionRow({ label, session }: { label: string; session: NonNullable<PublicStoreDetail['currentSession']> }) {
  const location = session.placeName ?? session.region?.name
  return (
    <View style={styles.session}>
      <Text style={styles.sessionLabel}>{label}</Text>
      <Text style={styles.sessionTime}>{publicSessionTime(session.startAt)} – {publicSessionTime(session.endAt)}</Text>
      {location ? <Text style={styles.meta}>{location}</Text> : null}
    </View>
  )
}

export function PublicStoreDetailView({ detail }: { detail: PublicStoreDetail }) {
  return (
    <AppCard style={styles.detailCard}>
      {detail.imageUrl ? <PublicThumbnail key={detail.imageUrl} url={detail.imageUrl} detail /> : null}
      <Text style={styles.sectionEyebrow}>공개 매장 상세 · 가상 응답</Text>
      <Text style={styles.detailTitle}>{detail.name}</Text>
      <Text style={styles.category}>{detail.category.name}</Text>
      <Text style={styles.description}>{detail.description ?? '등록된 매장 소개가 없습니다.'}</Text>
      {detail.currentSession ? <SessionRow label="현재 영업 회차" session={detail.currentSession} /> : null}
      {detail.nextSession ? <SessionRow label="다음 영업 회차" session={detail.nextSession} /> : null}
      {!detail.currentSession && !detail.nextSession ? <Text style={styles.missing}>전달된 영업 회차 정보가 없습니다.</Text> : null}
    </AppCard>
  )
}

export function PublicMenuList({ items }: { items: readonly PublicMenuItem[] }) {
  return (
    <AppCard>
      <Text style={styles.sectionTitle}>공개 메뉴</Text>
      {items.length ? <View style={styles.menuList}>{items.map((item) => (
        <View key={item.id} style={styles.menuRow}>
          <View style={styles.menuCopy}>
            <Text style={styles.menuName}>{item.name}</Text>
            {item.isSoldOut ? <Text style={styles.soldOut}>품절</Text> : null}
          </View>
          <Text style={[styles.menuPrice, item.price === null && styles.missing]}>{publicPrice(item.price)}</Text>
        </View>
      ))}</View> : <Text style={styles.missing}>공개된 메뉴가 없습니다.</Text>}
    </AppCard>
  )
}

const styles = StyleSheet.create({
  storeCard: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, padding: spacing.md, borderRadius: radius.md },
  selectedCard: { borderColor: colors.orange, borderWidth: 2 },
  placeholder: { width: 72, height: 72, alignItems: 'center', justifyContent: 'center', borderRadius: radius.md, backgroundColor: colors.orangeSoft },
  thumbnailImage: { width: 72, height: 72, borderRadius: radius.md },
  detailImage: { width: '100%', height: 192, borderRadius: radius.md },
  detailPlaceholder: { width: '100%', height: 192 },
  storeCopy: { flex: 1, gap: spacing.xs },
  row: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm },
  storeName: { flex: 1, color: colors.brown, fontSize: 16, fontWeight: '900' },
  category: { color: colors.orangeDark, fontSize: 12, fontWeight: '800' },
  meta: { color: colors.brownSoft, fontSize: 12, lineHeight: 18 },
  statusBadge: { paddingHorizontal: 8, paddingVertical: 5, borderRadius: radius.pill, backgroundColor: colors.surface },
  openBadge: { backgroundColor: colors.greenSoft },
  closedBadge: { backgroundColor: colors.orangeSoft },
  statusText: { color: colors.brown, fontSize: 10, fontWeight: '900' },
  detailCard: { gap: spacing.sm },
  sectionEyebrow: { color: colors.orange, fontSize: 11, fontWeight: '900' },
  detailTitle: { color: colors.brown, fontSize: 22, fontWeight: '900' },
  description: { color: colors.brownSoft, fontSize: 14, lineHeight: 21 },
  session: { gap: spacing.xs, marginTop: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: colors.greenSoft },
  sessionLabel: { color: colors.green, fontSize: 12, fontWeight: '900' },
  sessionTime: { color: colors.brown, fontSize: 12, fontWeight: '800' },
  sectionTitle: { color: colors.brown, marginBottom: spacing.sm, fontSize: 18, fontWeight: '900' },
  menuList: { gap: spacing.sm },
  menuRow: { minHeight: 54, flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.sm, borderBottomWidth: 1, borderBottomColor: colors.line },
  menuCopy: { flex: 1 },
  menuName: { color: colors.brown, fontSize: 14, fontWeight: '800' },
  menuPrice: { color: colors.brown, fontSize: 14, fontWeight: '900' },
  soldOut: { color: colors.danger, marginTop: 2, fontSize: 11, fontWeight: '800' },
  missing: { color: colors.brownSoft, fontSize: 12 },
})
