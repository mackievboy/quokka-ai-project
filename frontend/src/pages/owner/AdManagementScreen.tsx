import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { Chip } from '../../components/Chip'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import { filterAndSortAds, type AdLibraryFilter } from '../../features/advertising/library'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

export function AdManagementScreen() {
  const premiumPhotography = useMockPhotography()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { advertisements, adminAdReviews } = useAppState()
  const [showEmpty, setShowEmpty] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<AdLibraryFilter>('active')
  const [newestFirst, setNewestFirst] = useState(true)
  const activeCount = advertisements.filter((ad) => !ad.archived).length
  const archivedCount = advertisements.filter((ad) => ad.archived).length
  const visibleAds = filterAndSortAds(advertisements, {
    query,
    filter,
    sort: newestFirst ? 'newest' : 'oldest',
  })
  const reviewLabelFor = (adId: string) => {
    const review = adminAdReviews.find((item) => item.advertisementId === adId)
    if (!review) return null
    return review.status === 'approved' ? '검토 승인' : review.status === 'rejected' ? '검토 반려' : '검토 대기'
  }
  const hasFilter = Boolean(query.trim()) || filter !== 'all'
  return <AppScreen eyebrow="OWNER / AD LIBRARY" title="광고 관리" subtitle="저장한 광고 초안을 검색·필터·정렬하고 보관함을 관리할 수 있습니다.">
    <AppCard>
      <FormField label="저장한 광고 검색" value={query} onChangeText={setQuery} placeholder="광고명, 메뉴명 또는 해시태그" />
      <View style={styles.filters}>
        <Chip label={`전체 (${advertisements.length})`} selected={filter === 'all'} onPress={() => setFilter('all')} />
        <Chip label={`초안 (${activeCount})`} selected={filter === 'active'} onPress={() => setFilter('active')} />
        <Chip label={`보관함 (${archivedCount})`} selected={filter === 'archived'} onPress={() => setFilter('archived')} />
      </View>
      <View style={styles.filters}>
        <Chip label="최신순" selected={newestFirst} onPress={() => setNewestFirst(true)} />
        <Chip label="오래된순" selected={!newestFirst} onPress={() => setNewestFirst(false)} />
      </View>
      <Text style={styles.notice}>이 목록은 이 기기의 광고 초안입니다. 제작·게시 상태는 Backend 연결 후 확인할 수 있습니다.</Text>
    </AppCard>
    {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label={showEmpty ? '개발 모드: 광고 목록 보기' : '개발 모드: 빈 목록 보기'} onPress={() => setShowEmpty((value) => !value)} /> : null}
    {showEmpty || visibleAds.length === 0 ? <StatusView tone="empty" title={filter === 'archived' && !query ? '보관함에 저장된 광고가 없어요' : hasFilter ? '일치하는 광고가 없어요' : '저장한 광고가 없어요'} description={filter === 'archived' && !query ? '광고 상세에서 보관함으로 이동한 초안이 이곳에 표시됩니다.' : hasFilter ? '검색어 또는 보관함 필터를 바꿔 다시 찾아보세요.' : '첫 광고를 만들면 이 기기의 초안 목록에 표시됩니다.'} actionLabel={hasFilter ? '필터 초기화' : '광고 만들기'} onAction={() => hasFilter ? (setQuery(''), setFilter('all')) : navigation.navigate('OwnerAdCreator')} /> : <View style={styles.list}>{visibleAds.map((ad) => {
      const reviewLabel = reviewLabelFor(ad.id)
      return <Pressable accessibilityRole="button" accessibilityLabel={`${ad.title} 광고 상세 보기`} key={ad.id} onPress={() => navigation.navigate('OwnerAdDetail', { adId: ad.id })}><AppCard style={styles.card}><Image source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} /><View style={styles.copy}><View style={styles.badges}><View style={[styles.badge, ad.archived && styles.archivedBadge]}><Text style={[styles.badgeText, ad.archived && styles.archivedBadgeText]}>{ad.archived ? '보관함' : '로컬 초안'}</Text></View>{reviewLabel ? <View style={styles.reviewBadge}><Text style={styles.reviewBadgeText}>{reviewLabel} · 개발용</Text></View> : null}</View><Text style={styles.title}>{ad.title}</Text><Text style={styles.meta}>{ad.createdAt} · {ad.featuredName}</Text><Text style={styles.caption} numberOfLines={2}>{ad.instagramCaption}</Text></View></AppCard></Pressable>
    })}</View>}
    <AppButton label="새 광고 만들기" onPress={() => navigation.navigate('OwnerAdCreator')} />

  </AppScreen>
}
const styles = StyleSheet.create({ filters: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginTop: spacing.sm }, list: { gap: spacing.md }, card: { padding: 0, overflow: 'hidden' }, image: { width: '100%', height: 215, resizeMode: 'cover' }, placeholder: { height: 215, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.orangeSoft }, emoji: { fontSize: 70 }, copy: { padding: spacing.lg }, badges: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs }, badge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.greenSoft }, archivedBadge: { backgroundColor: colors.orangeSoft }, badgeText: { color: colors.green, fontSize: 10, fontWeight: '900' }, archivedBadgeText: { color: colors.orangeDark }, reviewBadge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.surfaceStrong }, reviewBadgeText: { color: colors.brownSoft, fontSize: 10, fontWeight: '800' }, title: { color: colors.brown, marginTop: spacing.sm, fontSize: 18, fontWeight: '900' }, meta: { color: colors.brownSoft, marginTop: 5, fontSize: 11 }, caption: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12, lineHeight: 18 }, notice: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10, textAlign: 'center' } })
