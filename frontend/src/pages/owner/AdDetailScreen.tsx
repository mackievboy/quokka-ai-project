import * as Clipboard from 'expo-clipboard'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Alert, Image, Share, StyleSheet, Text, View } from 'react-native'
import { useState } from 'react'

import { AppButton } from '../../components/AppButton'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdDetail'>
export function AdDetailScreen({ navigation, route }: Props) {
  const { advertisements, deleteAdvertisement } = useAppState()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const ad = advertisements.find((item) => item.id === route.params.adId)
  if (!ad) return <AppScreen title="광고 상세"><StatusView tone="error" title="광고를 찾을 수 없어요" description="삭제됐거나 잘못된 광고 ID입니다. 다른 광고로 대체하지 않습니다." actionLabel="광고 목록" onAction={() => navigation.replace('OwnerTabs', { screen: 'OwnerAds' })} /></AppScreen>
  const shareText = `${ad.title}\n${ad.instagramCaption}\n${ad.hashtags.join(' ')}`
  return <AppScreen eyebrow="SAVED MOCK AD" title={ad.title} subtitle="로컬 상태에 저장된 데모 광고입니다.">
    <View style={styles.preview}><Image source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} /><View style={styles.overlay}><Text style={styles.title}>{ad.title}</Text><Text style={styles.promo}>{ad.promoCopy}</Text></View></View>
    <AppCard><Text style={styles.section}>게시글</Text><Text style={styles.body}>{ad.instagramCaption}</Text><Text style={styles.tags}>{ad.hashtags.join(' ')}</Text></AppCard>
    <AppButton label="광고 문구 수정" variant="secondary" onPress={() => navigation.navigate('OwnerAdResult', { existingAdId: ad.id, draft: { featuredName: ad.featuredName, price: ad.price, description: ad.description, imageUri: ad.imageUri, tone: ad.tone, promotion: ad.promotion } })} />
    <View style={styles.row}><AppButton style={styles.button} label="링크 복사" variant="secondary" onPress={() => { void Clipboard.setStringAsync(`quokkafoodtruck://ads/${ad.id}`); Alert.alert('복사 완료', '데모 딥링크를 복사했습니다.') }} /><AppButton style={styles.button} label="Android 공유" onPress={() => void Share.share({ message: shareText })} /></View>
    <AppButton label="광고 이미지 다운로드 데모" variant="ghost" onPress={() => Alert.alert('다운로드 준비 중', '실제 이미지 파일 생성·저장은 Backend 이미지 API와 파일 권한 계약 후 연결합니다.')} />
    <AppButton label="광고 삭제" variant="ghost" onPress={() => setConfirmDelete(true)} />
    <ConfirmModal visible={confirmDelete} danger title="광고를 삭제할까요?" description="로컬 Mock 목록에서 삭제하며 복구할 수 없습니다." confirmLabel="삭제" onCancel={() => setConfirmDelete(false)} onConfirm={() => { deleteAdvertisement(ad.id); setConfirmDelete(false); navigation.replace('OwnerTabs', { screen: 'OwnerAds' }) }} />
  </AppScreen>
}
const styles = StyleSheet.create({ preview: { height: 405, overflow: 'hidden', borderRadius: 24, backgroundColor: '#FFE6C7' }, image: { width: '100%', height: '100%', resizeMode: 'cover' }, placeholder: { flex: 1, alignItems: 'center', justifyContent: 'center' }, emoji: { fontSize: 100 }, overlay: { position: 'absolute', left: 15, right: 15, bottom: 15, padding: 18, borderRadius: 18, backgroundColor: 'rgba(50,27,16,0.88)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.15)' }, title: { color: '#FFFFFF', fontSize: 23, lineHeight: 29, fontWeight: '900' }, promo: { color: colors.orangeSoft, marginTop: 5, fontSize: 12 }, section: { color: '#35241B', fontSize: 17, fontWeight: '900' }, body: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20 }, tags: { color: colors.orange, marginTop: spacing.md, fontSize: 12, fontWeight: '800' }, row: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 } })
