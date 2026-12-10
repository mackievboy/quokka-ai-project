import { useNavigation } from '@react-navigation/native'
import type { NativeStackNavigationProp } from '@react-navigation/native-stack'
import { useState } from 'react'
import { Image, Pressable, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

export function AdManagementScreen() {
  const premiumPhotography = useMockPhotography()
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>()
  const { advertisements } = useAppState()
  const [showEmpty, setShowEmpty] = useState(false)
  return <AppScreen eyebrow="OWNER / AD LIBRARY" title="광고 관리" subtitle="저장한 광고 초안을 확인하고 공유할 수 있습니다.">
    {(__DEV__ && process.env.EXPO_PUBLIC_SHOW_DEV_TOOLS === '1') ? <AppButton variant="ghost" label={showEmpty ? '개발 모드: 광고 목록 보기' : '개발 모드: 빈 목록 보기'} onPress={() => setShowEmpty((value) => !value)} /> : null}
    {showEmpty || advertisements.length === 0 ? <StatusView tone="empty" title="저장한 광고가 없어요" description="첫 광고를 만들어 결과를 승인하면 이곳에 표시됩니다." actionLabel="광고 만들기" onAction={() => navigation.navigate('OwnerAdCreator')} /> : <View style={styles.list}>{advertisements.map((ad) => <Pressable accessibilityRole="button" key={ad.id} onPress={() => navigation.navigate('OwnerAdDetail', { adId: ad.id })}><AppCard style={styles.card}><Image source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} /><View style={styles.copy}><View style={styles.badge}><Text style={styles.badgeText}>저장됨</Text></View><Text style={styles.title}>{ad.title}</Text><Text style={styles.meta}>{ad.createdAt} · {ad.featuredName}</Text><Text style={styles.caption} numberOfLines={2}>{ad.instagramCaption}</Text></View></AppCard></Pressable>)}</View>}
    <AppButton label="새 광고 만들기" onPress={() => navigation.navigate('OwnerAdCreator')} />
    <Text style={styles.notice}>통계·SNS 자동 게시·실제 이미지 다운로드는 연결되지 않았습니다.</Text>
  </AppScreen>
}
const styles = StyleSheet.create({ list: { gap: spacing.md }, card: { padding: 0, overflow: 'hidden' }, image: { width: '100%', height: 215, resizeMode: 'cover' }, placeholder: { height: 215, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.orangeSoft }, emoji: { fontSize: 70 }, copy: { padding: spacing.lg }, badge: { alignSelf: 'flex-start', paddingHorizontal: 9, paddingVertical: 4, borderRadius: radius.pill, backgroundColor: colors.greenSoft }, badgeText: { color: colors.green, fontSize: 10, fontWeight: '900' }, title: { color: colors.brown, marginTop: spacing.sm, fontSize: 18, fontWeight: '900' }, meta: { color: colors.brownSoft, marginTop: 5, fontSize: 11 }, caption: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 12, lineHeight: 18 }, notice: { color: colors.brownSoft, fontSize: 10, textAlign: 'center' } })
