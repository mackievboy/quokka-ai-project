import * as Clipboard from 'expo-clipboard'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { Alert, Image, Modal, Platform, Pressable, Share, StyleSheet, Text, View } from 'react-native'
import { useEffect, useState } from 'react'

import { AppButton } from '../../components/AppButton'
import { useMockPhotography } from '../../features/seasonal/christmasMockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { ConfirmModal } from '../../components/ConfirmModal'
import { StatusView } from '../../components/StatusView'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdDetail'>
export function AdDetailScreen({ navigation, route }: Props) {
  const premiumPhotography = useMockPhotography()
  const { advertisements, deleteAdvertisement, duplicateAdvertisement, toggleArchiveAdvertisement } = useAppState()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [imageFailed, setImageFailed] = useState(false)
  const [feedback, setFeedback] = useState('')
  const ad = advertisements.find((item) => item.id === route.params.adId)
  useEffect(() => {
    setImageFailed(false)
    setExpanded(false)
    setZoom(1)
  }, [ad?.id, ad?.imageUri])
  if (!ad) return <AppScreen eyebrow="OWNER / AD DETAIL" title="광고 상세"><StatusView tone="error" title="광고를 찾을 수 없어요" description="삭제됐거나 잘못된 광고 ID입니다. 다른 광고로 대체하지 않습니다." actionLabel="광고 목록" onAction={() => navigation.replace('OwnerTabs', { screen: 'OwnerAds' })} /></AppScreen>
  const shareText = `${ad.title}\n${ad.instagramCaption}\n${ad.hashtags.join(' ')}`
  const copyLink = async () => {
    await Clipboard.setStringAsync(`quokkafoodtruck://ads/${ad.id}`).catch(() => undefined)
    setFeedback('앱 내부 링크를 복사했습니다.')
    if (Platform.OS !== 'web') Alert.alert('복사 완료', '앱 내부 링크를 복사했습니다.')
  }
  const shareAd = async () => {
    try {
      if (Platform.OS === 'web') {
        await Clipboard.setStringAsync(shareText)
        setFeedback('광고 문구를 클립보드에 복사했습니다.')
        return
      }
      await Share.share({ message: shareText })
    } catch {
      setFeedback('공유를 완료하지 못했습니다. 문구를 복사해 사용해 주세요.')
    }
  }
  const requestDownload = () => {
    const message = '광고 이미지 다운로드 URL은 Backend·R2 저장소 연동 후 사용할 수 있습니다.'
    setFeedback(message)
    if (Platform.OS !== 'web') Alert.alert('다운로드 준비 중', message)
  }
  const handleDuplicate = () => {
    const copy = duplicateAdvertisement(ad.id)
    if (!copy) return
    setFeedback(`'${copy.title}' 초안을 복제했습니다.`)
    navigation.replace('OwnerAdDetail', { adId: copy.id })
  }
  const handleArchiveToggle = () => {
    const willArchive = !ad.archived
    toggleArchiveAdvertisement(ad.id)
    setFeedback(willArchive ? '광고를 보관함으로 이동했습니다.' : '광고를 보관함에서 복원했습니다.')
  }
  return <AppScreen eyebrow={ad.archived ? 'ARCHIVED AD' : 'SAVED AD'} title={ad.title} subtitle={ad.archived ? '보관함에 보관 중인 로컬 광고 초안입니다.' : '이 기기에 저장된 광고 초안입니다.'}>
    <Pressable accessibilityRole="button" accessibilityLabel="광고 이미지 전체화면 보기" onPress={() => { setExpanded(true); setZoom(1) }} style={styles.preview}>{!imageFailed ? <Image source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} onError={() => setImageFailed(true)} /> : <Text style={styles.imageError}>이미지를 불러오지 못했습니다.</Text>}<View style={styles.overlay}><Text style={styles.title}>{ad.title}</Text><Text style={styles.promo}>{ad.promoCopy}</Text></View></Pressable>
    <AppCard><Text style={styles.section}>게시글</Text><Text style={styles.body}>{ad.instagramCaption}</Text><Text style={styles.tags}>{ad.hashtags.join(' ')}</Text></AppCard>
    {feedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{feedback}</Text> : null}
    <AppButton label="광고 문구 수정" variant="secondary" onPress={() => navigation.navigate('OwnerAdResult', { existingAdId: ad.id, draft: { featuredName: ad.featuredName, price: ad.price, description: ad.description, imageUri: ad.imageUri, tone: ad.tone, promotion: ad.promotion } })} />
    <View style={styles.row}><AppButton style={styles.button} label="초안 복제" variant="secondary" onPress={handleDuplicate} /><AppButton style={styles.button} label={ad.archived ? '보관함 복원' : '보관함 이동'} variant="secondary" onPress={handleArchiveToggle} /></View>
    <View style={styles.row}><AppButton style={styles.button} label="링크 복사" variant="secondary" onPress={() => void copyLink()} /><AppButton style={styles.button} label="공유" onPress={() => void shareAd()} /></View>
    <AppButton label="광고 이미지 다운로드" variant="ghost" onPress={requestDownload} />
    <AppButton label="광고 삭제" variant="ghost" onPress={() => setConfirmDelete(true)} />
    <ConfirmModal visible={confirmDelete} danger title="광고를 삭제할까요?" description="이 기기의 광고 목록에서 삭제하며 복구할 수 없습니다." confirmLabel="삭제" onCancel={() => setConfirmDelete(false)} onConfirm={() => { deleteAdvertisement(ad.id); setConfirmDelete(false); navigation.replace('OwnerTabs', { screen: 'OwnerAds' }) }} />
    <Modal visible={expanded} animationType="fade" onRequestClose={() => setExpanded(false)}><View style={styles.fullscreen}><View style={styles.zoomActions}><AppButton label="닫기" variant="ghost" onPress={() => setExpanded(false)} /><AppButton label="축소" variant="secondary" disabled={zoom <= 1} onPress={() => setZoom((value) => Math.max(1, value - 0.5))} /><AppButton label={`${Math.round(zoom * 100)}%`} variant="ghost" onPress={() => setZoom(1)} /><AppButton label="확대" variant="secondary" disabled={zoom >= 3} onPress={() => setZoom((value) => Math.min(3, value + 0.5))} /></View>{!imageFailed ? <Image accessibilityLabel="광고 이미지 확대 보기" source={ad.imageUri ? { uri: ad.imageUri } : premiumPhotography.menu('redbean')} style={[styles.fullImage, { transform: [{ scale: zoom }] }]} resizeMode="contain" onError={() => setImageFailed(true)} /> : <Text style={styles.imageError}>이미지를 불러오지 못했습니다.</Text>}</View></Modal>
  </AppScreen>
}
const styles = StyleSheet.create({ preview: { height: 430, overflow: 'hidden', borderRadius: radius.lg, backgroundColor: colors.orangeSoft }, image: { width: '100%', height: '100%', resizeMode: 'cover' }, imageError: { color: colors.brownSoft, textAlign: 'center', margin: spacing.lg }, fullscreen: { flex: 1, justifyContent: 'center', backgroundColor: colors.brown, overflow: 'hidden' }, fullImage: { width: '100%', height: '75%' }, zoomActions: { position: 'absolute', zIndex: 2, top: 56, left: spacing.md, right: spacing.md, flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }, feedback: { color: colors.green, fontSize: 12, fontWeight: '800', textAlign: 'center' }, placeholder: { flex: 1, alignItems: 'center', justifyContent: 'center' }, emoji: { fontSize: 100 }, overlay: { position: 'absolute', left: 16, right: 16, bottom: 16, padding: spacing.lg, borderRadius: radius.md, backgroundColor: '#3A2015E8' }, title: { color: colors.white, fontSize: 22, fontWeight: '900' }, promo: { color: colors.orangeSoft, marginTop: 5, fontSize: 12 }, section: { color: colors.brown, fontWeight: '900' }, body: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 13, lineHeight: 20 }, tags: { color: colors.orange, marginTop: spacing.md, fontSize: 12, fontWeight: '800' }, row: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 } })
