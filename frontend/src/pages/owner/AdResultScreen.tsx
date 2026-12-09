import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useRef, useState } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'

import { AppButton } from '../../components/AppButton'
import { premiumPhotography } from '../../assets/premium/mockPhotography'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { FormField } from '../../components/FormField'
import { StatusView } from '../../components/StatusView'
import { createMockEditableAdOutput } from '../../features/advertising/mockOutput'
import {
  LLM_AD_LIMITS,
  countDisplayEmojis,
  countGraphemes,
  countInputGraphemesWithinRawLimit,
  parseHashtagInput,
  validateEditableAdOutput,
} from '../../features/advertising/validation'
import { useAppState, type AdvertisementRecord, type ValidationIssue } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerAdResult'>
const demoIssues: ValidationIssue[] = [{ field: 'instagram_caption', code: 'review_suggestion', message: '영업 장소와 시간은 실제 일정과 일치하는지 확인해 주세요.' }]
export function AdResultScreen({ navigation, route }: Props) {
  const { advertisements, saveAdvertisement, updateAdvertisement } = useAppState()
  const { draft } = route.params
  const existing = route.params.existingAdId ? advertisements.find((item) => item.id === route.params.existingAdId) : undefined
  const mockOutput = createMockEditableAdOutput(draft.featuredName)
  const originals = existing
    ? { title: existing.title, promo: existing.promoCopy, caption: existing.instagramCaption, hashtags: existing.hashtags.join(' ') }
    : { title: mockOutput.title, promo: mockOutput.promoCopy, caption: mockOutput.instagramCaption, hashtags: mockOutput.hashtags.join(' ') }
  const [title, setTitle] = useState(originals.title)
  const [promo, setPromo] = useState(originals.promo)
  const [caption, setCaption] = useState(originals.caption)
  const [hashtags, setHashtags] = useState(originals.hashtags)
  const [compare, setCompare] = useState<'original' | 'edited'>('edited')
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'failed'>('idle')
  const saveLockRef = useRef(false)
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const parsedHashtags = parseHashtagInput(hashtags)
  const captionLength = countInputGraphemesWithinRawLimit(caption, LLM_AD_LIMITS.instagramCaptionMax)
  const captionEmojiCount = captionLength === null ? null : countDisplayEmojis(caption)
  const outputIssues = validateEditableAdOutput({ title, promoCopy: promo, instagramCaption: caption, hashtags: parsedHashtags })
  const issueFor = (field: string) => outputIssues.find((issue) => issue.field === field)?.message
  const hashtagIssue = outputIssues.find((issue) => issue.field === 'hashtags' || issue.field.startsWith('hashtags['))?.message
  useEffect(() => () => {
    saveLockRef.current = false
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
  }, [])
  if (route.params.existingAdId && !existing) return <AppScreen title="광고 수정"><StatusView tone="error" title="수정할 광고를 찾을 수 없어요" description="삭제됐거나 잘못된 광고 ID입니다." actionLabel="광고 목록" onAction={() => navigation.replace('OwnerTabs', { screen: 'OwnerAds' })} /></AppScreen>
  if (route.params.failed) return <AppScreen title="광고 생성 실패"><StatusView tone="error" title="데모 광고를 만들지 못했어요" description="입력값은 유지했습니다. 다시 시도하거나 입력 화면으로 돌아갈 수 있습니다." actionLabel="다시 시도" onAction={() => navigation.replace('OwnerAdGenerating', { draft, attempt: 2 })} secondaryActionLabel="입력 수정" onSecondaryAction={() => navigation.replace('OwnerAdCreator')} /></AppScreen>
  const reset = () => { setTitle(originals.title); setPromo(originals.promo); setCaption(originals.caption); setHashtags(originals.hashtags) }
  const save = () => {
    if (outputIssues.length || saveLockRef.current) return
    saveLockRef.current = true
    setSaveState('saving')
    saveTimerRef.current = setTimeout(() => {
      const ad: AdvertisementRecord = { ...draft, id: existing?.id ?? `ad-${Date.now()}`, title: title.trim(), promoCopy: promo.trim(), instagramCaption: caption.trim(), hashtags: parsedHashtags, createdAt: existing?.createdAt ?? new Date().toLocaleDateString('ko-KR'), status: 'saved', issues: existing?.issues ?? demoIssues }
      if (existing) updateAdvertisement(ad)
      else saveAdvertisement(ad)
      saveLockRef.current = false
      saveTimerRef.current = null
      setSaveState('idle'); navigation.replace('OwnerAdDetail', { adId: ad.id })
    }, 500)
  }
  const showSaveFailure = () => {
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
    saveTimerRef.current = null
    saveLockRef.current = false
    setSaveState('failed')
  }
  return <AppScreen eyebrow={existing ? 'EDIT SAVED MOCK AD' : 'DEMO RESULT'} title={existing ? '저장된 광고를 수정하세요' : '광고 결과를 확인하고 수정하세요'} subtitle="생성 결과는 Mock이며 모든 문구를 직접 고칠 수 있습니다.">
    <View style={styles.tabs}><AppButton style={styles.tab} label="원본 이미지" variant={compare === 'original' ? 'primary' : 'ghost'} onPress={() => setCompare('original')} /><AppButton style={styles.tab} label="광고 결과" variant={compare === 'edited' ? 'primary' : 'ghost'} onPress={() => setCompare('edited')} /></View>
    <View style={styles.preview}><Image source={draft.imageUri ? { uri: draft.imageUri } : premiumPhotography.menu('redbean')} style={styles.image} />{compare === 'edited' ? <View style={styles.overlay}><Text style={styles.demo}>DEMO AD</Text><Text style={styles.previewTitle}>{title}</Text><Text style={styles.previewPromo}>{promo}</Text>{draft.price !== null ? <Text style={styles.price}>{draft.price === 0 ? '무료' : `${draft.price.toLocaleString()}원`}</Text> : null}</View> : null}</View>
    <AppCard style={styles.form}><FormField label="광고 제목" value={title} onChangeText={setTitle} error={issueFor('ad_title')} helper={`${countGraphemes(title)}/${LLM_AD_LIMITS.adTitle}자 · 한 줄, 이모지 사용 불가`} /><FormField label="홍보 문구" value={promo} onChangeText={setPromo} error={issueFor('promo_copy')} helper={`${countGraphemes(promo)}/${LLM_AD_LIMITS.promoCopy}자 · 한 줄, 이모지 사용 불가`} /><FormField label="인스타그램 게시글" multiline value={caption} onChangeText={setCaption} error={issueFor('instagram_caption')} helper={`${captionLength ?? `${LLM_AD_LIMITS.instagramCaptionMax}+`}/${LLM_AD_LIMITS.instagramCaptionMax}자 · 최소 ${LLM_AD_LIMITS.instagramCaptionMin}자 · 이모지 ${captionEmojiCount ?? `${LLM_AD_LIMITS.instagramCaptionEmojiMax}+`}/${LLM_AD_LIMITS.instagramCaptionEmojiMax}개 · SNS 자동 게시 기능은 제공하지 않습니다.`} /><FormField label="해시태그" value={hashtags} onChangeText={setHashtags} error={hashtagIssue} helper={`${parsedHashtags.length}/${LLM_AD_LIMITS.hashtagsMin}~${LLM_AD_LIMITS.hashtagsMax}개 · 공백으로 구분 · 각 태그는 # 포함 ${LLM_AD_LIMITS.hashtagMax}자 이내`} /></AppCard>
    <AppCard style={styles.issue}><Text style={styles.issueTitle}>검수 이슈 예시 · Issue(field, code, message)</Text>{demoIssues.map((issue) => <Text key={issue.code} style={styles.issueText}>• {issue.message}</Text>)}<Text style={styles.issueHint}>LLM 내부 초안을 표현한 UI이며 Backend 공식 계약이 아닙니다.</Text></AppCard>
    <View style={styles.actions}><AppButton style={styles.button} variant="ghost" label="원본 문구 복원" onPress={reset} /><AppButton style={styles.button} variant="secondary" label="이미지 다시 생성 UI" onPress={() => navigation.replace('OwnerAdGenerating', { draft, attempt: 2 })} /></View>
    {saveState === 'failed' ? <StatusView tone="error" title="저장하지 못했어요" description="수정 내용은 화면에 유지됩니다." actionLabel="다시 저장" onAction={save} /> : <AppButton loading={saveState === 'saving'} disabled={saveState === 'saving' || outputIssues.length > 0} label={existing ? '수정 내용 저장' : '최종 승인하고 광고 저장'} onPress={save} />}
    {__DEV__ ? <AppButton variant="ghost" label="개발 모드: 저장 실패 상태" onPress={showSaveFailure} /> : null}
  </AppScreen>
}
const styles = StyleSheet.create({ tabs: { flexDirection: 'row', gap: spacing.sm }, tab: { flex: 1 }, preview: { height: 420, overflow: 'hidden', borderRadius: 24, backgroundColor: '#35241B' }, image: { width: '100%', height: '100%', resizeMode: 'cover' }, placeholder: { flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.orangeSoft }, emoji: { fontSize: 100 }, overlay: { position: 'absolute', left: 16, right: 16, bottom: 16, padding: 20, borderRadius: 19, backgroundColor: 'rgba(45,27,17,0.87)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.15)' }, demo: { color: colors.yellow, fontSize: 10, fontWeight: '900' }, previewTitle: { color: '#FFFFFF', marginTop: 9, fontSize: 23, lineHeight: 30, fontWeight: '900' }, previewPromo: { color: colors.orangeSoft, marginTop: 5, fontSize: 12 }, price: { color: colors.yellow, marginTop: spacing.sm, fontSize: 18, fontWeight: '900' }, form: { gap: spacing.lg, backgroundColor: '#FFFEFB' }, issue: { backgroundColor: '#FFF3ED' }, issueTitle: { color: colors.danger, fontWeight: '900' }, issueText: { color: colors.brown, marginTop: spacing.sm, fontSize: 12 }, issueHint: { color: colors.brownSoft, marginTop: spacing.sm, fontSize: 10 }, actions: { flexDirection: 'row', gap: spacing.sm }, button: { flex: 1 } })
