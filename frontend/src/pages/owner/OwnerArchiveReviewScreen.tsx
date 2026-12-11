import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { useEffect, useState } from 'react'
import { Image, StyleSheet, Text, View } from 'react-native'
import { archiveReviewFailure, getArchiveImage, getArchiveReview, type ArchiveReview } from '../../api/ownerArchiveReview'
import { AppButton } from '../../components/AppButton'
import { AppCard } from '../../components/AppCard'
import { AppScreen } from '../../components/AppScreen'
import { StatusView } from '../../components/StatusView'
import { useAuthState } from '../../features/auth/AuthState'
import { REVIEW_IMAGE_NAMES, REVIEW_IMAGES, type ReviewImageName } from '../../features/ownerApi/archiveReviewTarget'
import type { RootStackParamList } from '../../navigation/types'
import { colors, radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'OwnerArchiveReview'>
type ReviewState = { accountId: string } & (
  | { phase: 'empty' }
  | { phase: 'error'; failure: ReturnType<typeof archiveReviewFailure> }
  | { phase: 'ready'; review: ArchiveReview; images: Record<ReviewImageName, string> }
)

export function OwnerArchiveReviewScreen({ navigation }: Props) {
  const { account, authPhase, getAccessToken } = useAuthState()
  const focused = useIsFocused()
  const accountId = authPhase === 'authenticated' && account?.provider === 'email' ? account.id : null
  const [state, setState] = useState<ReviewState | null>(null)
  const [attempt, setAttempt] = useState(0)

  const retry = () => { setState(null); setAttempt(value => value + 1) }
  const signIn = () => navigation.replace('OwnerLogin')

  useEffect(() => {
    setState(null)
    if (!focused || !accountId) return
    const controller = new AbortController()
    const { signal } = controller
    const urls: string[] = []
    void (async () => {
      const token = await getAccessToken()
      if (signal.aborted) return
      if (!token) { setState({ accountId, phase: 'error', failure: 'authentication' }); return }
      const review = await getArchiveReview(token, signal)
      if (signal.aborted) return
      if (!review) { setState({ accountId, phase: 'empty' }); return }
      const images = {} as Record<ReviewImageName, string>
      for (const name of REVIEW_IMAGE_NAMES) {
        const image = await getArchiveImage(name, token, signal)
        if (signal.aborted) return
        const url = URL.createObjectURL(image)
        urls.push(url)
        images[name] = url
      }
      setState({ accountId, phase: 'ready', review, images })
    })().catch(error => {
      for (const url of urls.splice(0)) URL.revokeObjectURL(url)
      if (!signal.aborted) setState({ accountId, phase: 'error', failure: archiveReviewFailure(error) })
    })
    return () => {
      controller.abort()
      for (const url of urls.splice(0)) URL.revokeObjectURL(url)
    }
  }, [accountId, attempt, focused, getAccessToken])

  const view = state?.accountId === accountId && focused ? state : null

  return <AppScreen title="X-024 비게시 결과" subtitle="검토용으로 등록된 광고 · 리비전 1">
    {authPhase === 'restoring' || authPhase === 'signing-in' ? <StatusView tone="loading" title="로그인 확인 중" description="테스트 점주 세션을 확인하고 있어요." />
      : !accountId || (view?.phase === 'error' && view.failure === 'authentication') ? <StatusView tone="locked" title="테스트 점주 로그인이 필요해요" description="이메일과 일회용 코드로 로그인해 주세요." actionLabel="테스트 점주 로그인" onAction={signIn} />
      : !view ? <StatusView tone="loading" title="광고 결과 불러오는 중" description="등록된 문구와 이미지 세 개를 확인하고 있어요." />
      : view.phase === 'empty' ? <StatusView tone="empty" title="등록된 결과가 없어요" description="결과 등록이 끝난 뒤 다시 조회해 주세요." actionLabel="다시 조회" onAction={retry} />
      : view.phase === 'error' && view.failure === 'missing' ? <StatusView tone="locked" title="이 광고 결과를 조회할 수 없어요" description="테스트 매장에 접근할 수 있는 점주 계정인지 확인해 주세요." />
      : view.phase === 'error' ? <StatusView tone="error" title={view.failure === 'unavailable' ? '결과 조회가 잠시 지연되고 있어요' : '결과를 불러오지 못했어요'} description="다시 시도하면 등록된 결과와 이미지부터 다시 불러와요." actionLabel="다시 시도" onAction={retry} />
      : <>
        <AppCard style={styles.content}>
          <Text accessibilityRole="header" style={styles.heading}>SNS 캡션</Text>
          <Text selectable style={styles.text}>{view.review.caption}</Text>
          <Text accessibilityRole="header" style={styles.heading}>해시태그</Text>
          <Text selectable style={styles.text}>{view.review.hashtags.join(' ')}</Text>
          <Text accessibilityRole="header" style={styles.heading}>랜딩 소개</Text>
          <Text selectable style={styles.text}>{view.review.landingIntro}</Text>
        </AppCard>
        {REVIEW_IMAGE_NAMES.map(name => {
          const image = REVIEW_IMAGES[name]
          return <AppCard key={name} style={styles.content}>
            <Text accessibilityRole="header" style={styles.heading}>{image.label}</Text>
            <View style={styles.imageFrame}>
              <Image accessibilityLabel={image.label} accessible source={{ uri: view.images[name] }} resizeMode="contain"
                style={[styles.image, { aspectRatio: image.width / image.height }]} onError={() => setState({ accountId, phase: 'error', failure: 'failed' })} />
            </View>
          </AppCard>
        })}
        <AppButton label="결과 새로고침" variant="secondary" onPress={retry} />
      </>}
  </AppScreen>
}

const styles = StyleSheet.create({
  content: { gap: spacing.sm },
  heading: { color: colors.brown, fontSize: 16, fontWeight: '800' },
  text: { color: colors.brown, lineHeight: 22 },
  imageFrame: { width: '100%', maxWidth: 540, alignSelf: 'center', overflow: 'hidden', borderRadius: radius.md, backgroundColor: colors.surface },
  image: { width: '100%' },
})
