import * as Clipboard from 'expo-clipboard'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useState } from 'react'
import { Image, Modal, Pressable, StyleSheet, Text, View } from 'react-native'
import { archiveReviewFailure, createArchiveReviewRequest, type ArchiveReview } from '../../api/ownerArchiveReview'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAuthState } from '../../features/auth/AuthState'
import { REVIEW_IMAGE_NAMES, REVIEW_IMAGES, type ReviewImageName } from '../../features/ownerApi/archiveReviewTarget'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerArchiveReview'>
type ReviewRequest = { accountId: string; attempt: number; signal: AbortSignal }
type ReviewState = ReviewRequest & (
  | { phase: 'empty' }
  | { phase: 'error'; failure: ReturnType<typeof archiveReviewFailure> }
  | { phase: 'ready'; review: ArchiveReview; images: Record<ReviewImageName, string>; cancelForImage: (uri: string) => boolean }
)

export function OwnerArchiveReviewScreen({ navigation }: Props) {
  const { account, authPhase, getAccessToken } = useAuthState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account?.provider === 'email' ? account.id : null
  const [state, setState] = useState<ReviewState | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [zoomUri, setZoomUri] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [copyFeedback, setCopyFeedback] = useState('')

  const retry = () => { setZoomUri(null); setCopyFeedback(''); setState(null); setAttempt(value => value + 1) }
  const signIn = () => { setZoomUri(null); setCopyFeedback(''); navigation.replace('OwnerLogin') }

  const copyField = async (label: string, text: string | null) => {
    if (!text) return
    try {
      await Clipboard.setStringAsync(text)
      setCopyFeedback(`${label}을(를) 클립보드에 복사했습니다.`)
    } catch {
      setCopyFeedback(`${label} 복사에 실패했습니다.`)
    }
  }

  useEffect(() => {
    setZoomUri(null)
    setCopyFeedback('')
    setState(null)
    if (!focused || !accountId) return
    const { signal, load, cancel, cancelForImage } = createArchiveReviewRequest()
    const request = { accountId, attempt, signal }
    void (async () => {
      const token = await getAccessToken()
      if (signal.aborted) return
      if (!token) {
        setState({ ...request, phase: 'error', failure: 'authentication' })
        return
      }
      const result = await load(token)
      if (signal.aborted) return
      setState(result ? { ...request, phase: 'ready', ...result, cancelForImage } : { ...request, phase: 'empty' })
    })().catch(error => {
      if (!signal.aborted) setState({ ...request, phase: 'error', failure: archiveReviewFailure(error) })
    })
    return cancel
  }, [accountId, attempt, focused, getAccessToken])

  const view = focused && state?.accountId === accountId && state.attempt === attempt
    && (state.phase === 'error' || !state.signal.aborted) ? state : null

  return <AppScreen title="X-024 비게시 결과" subtitle="검토용 Archive 저장 결과 · 리비전 1 (일반 광고 결과와 분리)">
    {authPhase === 'restoring' || authPhase === 'signing-in' ? <StatusView tone="loading" title="로그인 확인 중" description="테스트 점주 세션을 확인하고 있어요." />
      : !accountId || (view?.phase === 'error' && view.failure === 'authentication') ? <StatusView tone="locked" title="테스트 점주 로그인이 필요해요" description="이메일과 일회용 코드로 로그인해 주세요." actionLabel="테스트 점주 로그인" onAction={signIn} />
      : !view ? <StatusView tone="loading" title="광고 결과 불러오는 중" description="등록된 문구와 이미지 세 개를 확인하고 있어요." />
      : view.phase === 'empty' ? <StatusView tone="empty" title="등록된 결과가 없어요" description="결과 등록이 끝난 뒤 다시 조회해 주세요." actionLabel="다시 조회" onAction={retry} />
      : view.phase === 'error' && view.failure === 'missing' ? <StatusView tone="locked" title="이 광고 결과를 조회할 수 없어요" description="테스트 매장에 접근할 수 있는 점주 계정인지 확인해 주세요." />
      : view.phase === 'error' ? <StatusView tone="error" title={view.failure === 'unavailable' ? '결과 조회가 잠시 지연되고 있어요' : '결과를 불러오지 못했어요'} description="다시 시도하면 등록된 결과와 이미지부터 다시 불러와요." actionLabel="다시 시도" onAction={retry} />
      : <>
        <AppCard style={styles.content}>
          <View style={styles.sectionHeader}>
            <Text accessibilityRole="header" style={styles.heading}>긴 SNS 게시글 (SNS 캡션)</Text>
            <AppButton label="긴 게시글 복사" variant="secondary" style={styles.copyBtn} onPress={() => void copyField('긴 SNS 게시글', view.review.caption)} />
          </View>
          <Text selectable style={styles.text}>{view.review.caption}</Text>
        </AppCard>
        <AppCard style={styles.content}>
          <View style={styles.sectionHeader}>
            <Text accessibilityRole="header" style={styles.heading}>짧은 SNS 게시글</Text>
            <AppButton label="짧은 게시글 복사" variant="secondary" disabled={!view.review.shortPost} style={styles.copyBtn} onPress={() => void copyField('짧은 SNS 게시글', view.review.shortPost)} />
          </View>
          {view.review.shortPost ? (
            <Text selectable style={styles.text}>{view.review.shortPost}</Text>
          ) : (
            <Text style={styles.unready}>미준비 · X-024 저장 결과에는 짧은 게시글이 포함되지 않았습니다. 긴 게시글로 임의 대체하지 않습니다.</Text>
          )}
        </AppCard>
        <AppCard style={styles.content}>
          <View style={styles.sectionHeader}>
            <Text accessibilityRole="header" style={styles.heading}>해시태그</Text>
            <AppButton label="해시태그 복사" variant="ghost" style={styles.copyBtn} onPress={() => void copyField('해시태그', view.review.hashtags.join(' '))} />
          </View>
          <Text selectable style={styles.text}>{view.review.hashtags.join(' ')}</Text>
          <View style={styles.sectionHeader}>
            <Text accessibilityRole="header" style={styles.heading}>랜딩 소개</Text>
            <AppButton label="랜딩 소개 복사" variant="ghost" style={styles.copyBtn} onPress={() => void copyField('랜딩 소개', view.review.landingIntro)} />
          </View>
          <Text selectable style={styles.text}>{view.review.landingIntro}</Text>
          {copyFeedback ? <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.feedback}>{copyFeedback}</Text> : null}
          <Text style={styles.meta}>확정 revision {view.review.revision} 기준 문구·이미지 3종 연결 · 비게시 Archive 전용</Text>
        </AppCard>
        {REVIEW_IMAGE_NAMES.map(name => {
          const image = REVIEW_IMAGES[name]
          const uri = view.images[name]
          return <AppCard key={name} style={styles.content}>
            <Text accessibilityRole="header" style={styles.heading}>{image.label}</Text>
            <Pressable accessibilityRole="button" accessibilityLabel={`${image.label} 확대 보기`} onPress={() => { setZoomUri(uri); setZoom(1) }} style={styles.imageFrame}>
              <Image accessibilityLabel={image.label} accessible source={{ uri }} resizeMode="contain"
                style={[styles.image, { aspectRatio: image.width / image.height }]} onError={() => {
                  if (!view.cancelForImage(uri)) return
                  setZoomUri(null)
                  setState(current => current?.phase === 'ready' && current.signal === view.signal
                    ? { accountId: current.accountId, attempt: current.attempt, signal: current.signal, phase: 'error', failure: 'failed' }
                    : current)
                }} />
            </Pressable>
          </AppCard>
        })}
        <AppButton label="결과 새로고침" variant="secondary" onPress={retry} />
        <Modal visible={Boolean(zoomUri)} animationType="fade" onRequestClose={() => setZoomUri(null)}><View style={styles.fullscreen}><View style={styles.zoomActions}><AppButton label="닫기" variant="ghost" onPress={() => setZoomUri(null)} /><AppButton label="축소" variant="secondary" disabled={zoom <= 1} onPress={() => setZoom(v => Math.max(1, v - 0.5))} /><AppButton label={`${Math.round(zoom * 100)}%`} variant="ghost" onPress={() => setZoom(1)} /><AppButton label="확대" variant="secondary" disabled={zoom >= 3} onPress={() => setZoom(v => Math.min(3, v + 0.5))} /></View>{zoomUri ? <Image accessibilityLabel="X-024 검토 이미지 확대 보기" source={{ uri: zoomUri }} style={[styles.fullImage, { transform: [{ scale: zoom }] }]} resizeMode="contain" onError={() => {
          const failedUri = zoomUri
          setZoomUri(null)
          if (!view.cancelForImage(failedUri)) return
          setState(current => current?.phase === 'ready' && current.signal === view.signal
            ? { accountId: current.accountId, attempt: current.attempt, signal: current.signal, phase: 'error', failure: 'failed' }
            : current)
        }} /> : null}</View></Modal>
      </>}
  </AppScreen>
}

const styles = StyleSheet.create({
  content: { gap: spacing.sm },
  sectionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: spacing.xs },
  copyBtn: { minHeight: 34, paddingHorizontal: 10, paddingVertical: 6 },
  heading: { color: colors.brown, fontSize: 15, fontWeight: '800' },
  text: { color: colors.brown, lineHeight: 22 },
  unready: { color: colors.brownSoft, fontSize: 12, lineHeight: 19, backgroundColor: colors.surface, padding: spacing.sm, borderRadius: radius.sm },
  feedback: { color: colors.green, fontSize: 12, fontWeight: '800' },
  meta: { color: colors.brownSoft, fontSize: 11, lineHeight: 17 },
  imageFrame: { width: '100%', maxWidth: 540, alignSelf: 'center', overflow: 'hidden', borderRadius: radius.md, backgroundColor: colors.surface },
  image: { width: '100%' },
  fullscreen: { flex: 1, justifyContent: 'center', backgroundColor: colors.brown, overflow: 'hidden' },
  fullImage: { width: '100%', height: '75%' },
  zoomActions: { position: 'absolute', zIndex: 2, top: 56, left: spacing.md, right: spacing.md, flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
})
