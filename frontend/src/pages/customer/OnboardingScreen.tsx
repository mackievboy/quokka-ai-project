import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  PanResponder,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
} from 'react-native'
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context'
import { AppButton } from '../../components/AppButton'
import { TrukuIllustration, type TrukuMood } from '../../components/TrukuIllustration'
import type { ChristmasPose } from '../../assets/truku'
import {
  clampOnboardingPage,
  resolveHorizontalSwipeDelta,
  resolveNextOnboardingAction,
  resolveOnboardingPageFromOffset,
  shouldSyncScrollOffset,
} from '../../features/onboarding/pager'
import { useAppState } from '../../hooks/useAppState'
import type { RootStackParamList } from '../../navigation/types'
import { colors } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'Onboarding'>
const slides: { eyebrow: string; title: string; description: string; mood: TrukuMood; pose: ChristmasPose }[] = [
  { eyebrow: '내 주변 푸드트럭', title: '우리 동네에서 만나는 맛있는 순간', description: '가까운 푸드트럭의 위치와 영업 정보를 찾아보세요.', mood: 'location', pose: 'map' },
  { eyebrow: '메뉴와 일정', title: '먹고 싶은 메뉴를 미리 찾아봐요', description: '방문하기 전에 메뉴와 가격, 영업 일정을 확인해요.', mood: 'delicious', pose: 'menu' },
  { eyebrow: '점주를 위한 공간', title: '매장 운영부터 광고 제작까지', description: '점주 승인을 받은 뒤 메뉴·일정·광고 초안 제작을 관리할 수 있어요.', mood: 'cooking', pose: 'announcement' },
]

export function OnboardingScreen({ navigation }: Props) {
  const winter = useSeasonalTheme().season === 'christmas'
  const focused = useIsFocused()
  const { completeOnboarding } = useAppState()
  const [page, setPage] = useState(0)
  const pageRef = useRef(0)
  const finished = useRef(false)
  const programmaticTargetRef = useRef<number | null>(null)
  const programmaticTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const pagerRef = useRef<import('react').ComponentRef<typeof ScrollView>>(null)
  const slideScrollRefs = useRef<(import('react').ComponentRef<typeof ScrollView> | null)[]>([])
  const { width, height, fontScale } = useWindowDimensions()
  const insets = useSafeAreaInsets()
  const usableHeight = Math.max(0, height - insets.top - insets.bottom)
  const fallbackCardWidth = Math.min(480, Math.max(1, width - insets.left - insets.right - 36))
  const [pagerSize, setPagerSize] = useState<{ width: number; height: number }>({ width: fallbackCardWidth, height: 0 })
  const pagerWidth = pagerSize.width > 0 ? pagerSize.width : fallbackCardWidth
  const pagerHeight = pagerSize.height
  const pagerWidthRef = useRef(pagerWidth)
  pagerWidthRef.current = pagerWidth
  const visualHeight = Math.min(300, Math.max(128, Math.round(usableHeight * (fontScale > 1.2 ? 0.29 : 0.36))), pagerWidth * 0.83)
  const last = page === slides.length - 1

  const clearProgrammaticLock = useCallback(() => {
    programmaticTargetRef.current = null
    if (programmaticTimerRef.current) {
      clearTimeout(programmaticTimerRef.current)
      programmaticTimerRef.current = null
    }
  }, [])

  useEffect(() => () => {
    clearProgrammaticLock()
  }, [clearProgrammaticLock])

  // Re-align active slide cleanly when smartphone/foldable screen width changes (fold/unfold/rotation).
  useEffect(() => {
    if (pagerWidth <= 0) return
    clearProgrammaticLock()
    pagerRef.current?.scrollTo({ x: pageRef.current * pagerWidth, y: 0, animated: false })
  }, [pagerWidth, clearProgrammaticLock])

  const finish = useCallback(() => {
    if (finished.current || !navigation.isFocused()) return
    finished.current = true
    clearProgrammaticLock()
    completeOnboarding()
    navigation.replace('CustomerTabs')
  }, [clearProgrammaticLock, completeOnboarding, navigation])

  const goToPage = useCallback((rawTarget: number, animated = true) => {
    if (finished.current || !navigation.isFocused()) return
    const target = clampOnboardingPage(rawTarget, slides.length)
    if (target === pageRef.current) {
      pagerRef.current?.scrollTo({ x: target * pagerWidthRef.current, y: 0, animated })
      return
    }
    clearProgrammaticLock()
    programmaticTargetRef.current = target
    programmaticTimerRef.current = setTimeout(() => {
      programmaticTargetRef.current = null
      programmaticTimerRef.current = null
    }, 450)
    pageRef.current = target
    setPage(target)
    pagerRef.current?.scrollTo({ x: target * pagerWidthRef.current, y: 0, animated })
    slideScrollRefs.current[target]?.scrollTo({ y: 0, animated: false })
  }, [clearProgrammaticLock, navigation])

  const move = useCallback((delta: number) => {
    goToPage(pageRef.current + delta, true)
  }, [goToPage])

  const next = useCallback(() => {
    const action = resolveNextOnboardingAction(pageRef.current, slides.length)
    if (action.kind === 'finish') finish()
    else goToPage(action.target, true)
  }, [finish, goToPage])

  const syncFromOffset = useCallback((offsetX: number, settle: boolean) => {
    const offsetPage = resolveOnboardingPageFromOffset(offsetX, pagerWidthRef.current, slides.length)
    if (settle) {
      clearProgrammaticLock()
      if (offsetPage !== pageRef.current) {
        pageRef.current = offsetPage
        setPage(offsetPage)
      }
      return
    }
    const { nextPage, clearProgrammaticTarget } = shouldSyncScrollOffset(
      offsetPage,
      pageRef.current,
      programmaticTargetRef.current,
      slides.length,
    )
    if (clearProgrammaticTarget) clearProgrammaticLock()
    if (nextPage !== pageRef.current) {
      pageRef.current = nextPage
      setPage(nextPage)
    }
  }, [clearProgrammaticLock])

  const handleScroll = useCallback((event: NativeSyntheticEvent<NativeScrollEvent>) => {
    syncFromOffset(event.nativeEvent.contentOffset.x, false)
  }, [syncFromOffset])

  const handleScrollEnd = useCallback((event: NativeSyntheticEvent<NativeScrollEvent>) => {
    syncFromOffset(event.nativeEvent.contentOffset.x, true)
  }, [syncFromOffset])

  // Web-only pointer/touch drag fallback so desktop mouse swipe also transitions slides;
  // Android/iOS native uses pure HorizontalScrollView paging with zero JS PanResponder contention.
  const webSwipeResponder = useMemo(() => {
    if (Platform.OS !== 'web') return null
    return PanResponder.create({
      onMoveShouldSetPanResponder: (_event, gesture) =>
        Math.abs(gesture.dx) > 14 && Math.abs(gesture.dx) > Math.abs(gesture.dy) * 1.2,
      onPanResponderRelease: (_event, gesture) => {
        const delta = resolveHorizontalSwipeDelta(gesture.dx, gesture.dy, gesture.vx, pagerWidthRef.current)
        if (delta !== 0) goToPage(pageRef.current + delta, true)
      },
    })
  }, [goToPage])

  return <SafeAreaView style={styles.screen} edges={['top', 'bottom', 'left', 'right']}>
    {focused ? <StatusBar style="dark" /> : null}
    <View style={styles.frame}>
      <View style={styles.top}>
        <View style={styles.brand}><Text style={styles.brandName}>트럭세권</Text><Text style={styles.brandCaption}>{winter ? 'WINTER 2026' : 'TRUCKSEKWON'}</Text></View>
        <Pressable accessibilityRole="button" accessibilityLabel="온보딩 건너뛰기" onPress={finish} style={styles.skipButton}><Text style={styles.skip}>건너뛰기</Text></Pressable>
      </View>
      <View
        style={styles.pagerViewport}
        onLayout={({ nativeEvent: { layout } }) => {
          const nextWidth = Math.round(layout.width)
          const nextHeight = Math.round(layout.height)
          if (nextWidth > 0 && (nextWidth !== pagerSize.width || nextHeight !== pagerSize.height)) {
            setPagerSize({ width: nextWidth, height: nextHeight })
          }
        }}
        {...(webSwipeResponder ? webSwipeResponder.panHandlers : {})}
      >
        <ScrollView
          ref={pagerRef}
          horizontal
          pagingEnabled
          bounces={false}
          overScrollMode="never"
          directionalLockEnabled
          nestedScrollEnabled
          decelerationRate="fast"
          showsHorizontalScrollIndicator={false}
          scrollEventThrottle={16}
          onScrollBeginDrag={clearProgrammaticLock}
          onScroll={handleScroll}
          onMomentumScrollEnd={handleScrollEnd}
          onScrollEndDrag={handleScrollEnd}
          style={styles.pager}
          contentContainerStyle={styles.pagerContent}
        >
          {slides.map((item, index) => (
            <View key={item.eyebrow} style={[styles.slidePage, { width: pagerWidth }, pagerHeight > 0 ? { height: pagerHeight } : null]}>
              <ScrollView
                ref={(node) => { slideScrollRefs.current[index] = node }}
                style={styles.body}
                contentContainerStyle={styles.bodyContent}
                nestedScrollEnabled
                directionalLockEnabled
                showsVerticalScrollIndicator={false}
              >
                <View style={[styles.visual, { height: visualHeight }]}>
                  <ChristmasHeroTrim /><ChristmasTrim corner />
                  <View style={styles.mascotLabel}><Text style={styles.mascotText}>트쿠</Text></View>
                  <TrukuIllustration mood={item.mood} christmasPose={item.pose} size={Math.max(1, Math.min(210, visualHeight - 18, pagerWidth - 20))} />
                </View>
                <View style={styles.copy} accessibilityLiveRegion={index === page ? 'polite' : 'none'}>
                  <Text style={styles.eyebrow}>{item.eyebrow}</Text>
                  <Text accessibilityRole="header" style={[styles.title, width < 360 && styles.compactTitle]}>{item.title}</Text>
                  <Text style={styles.description}>{item.description}</Text>
                </View>
              </ScrollView>
            </View>
          ))}
        </ScrollView>
      </View>
      <View style={styles.footer}>
        <View style={styles.progress} accessibilityLabel={`${page + 1} / ${slides.length} 단계`}>
          {slides.map((_, index) => (
            <Pressable
              key={index}
              accessibilityRole="button"
              accessibilityLabel={`${index + 1}단계로 이동`}
              accessibilityState={{ selected: index === page }}
              hitSlop={8}
              onPress={() => goToPage(index, true)}
              style={[styles.dot, index === page && styles.activeDot]}
            />
          ))}
          <Text style={styles.step}>{page + 1} / {slides.length}</Text>
        </View>
        <View style={styles.controls}>
          {page > 0 ? <Pressable accessibilityRole="button" accessibilityLabel="이전 페이지" onPress={() => move(-1)} style={styles.previous}><MaterialCommunityIcons name="chevron-left" size={20} color={colors.brown} /></Pressable> : null}
          <AppButton label={last ? '시작하기' : '다음'} onPress={next} style={styles.next} />
        </View>
      </View>
    </View>
  </SafeAreaView>
}
const styles = StyleSheet.create({
  screen: { flex: 1, minHeight: 0, backgroundColor: colors.background },
  frame: { flex: 1, minHeight: 0, width: '100%', maxWidth: 516, alignSelf: 'center', paddingHorizontal: 18 },
  top: { minHeight: 54, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingBottom: 5 },
  brand: { flex: 1, minWidth: 0 }, brandName: { color: '#244C3B', fontSize: 19, fontWeight: '900' },
  brandCaption: { color: '#A45B39', fontSize: 9, fontWeight: '800', letterSpacing: 1.2, marginTop: 2 },
  skipButton: { minHeight: 44, paddingHorizontal: 8, justifyContent: 'center' }, skip: { color: colors.brownSoft, fontSize: 13, fontWeight: '700' },
  pagerViewport: { flex: 1, minHeight: 0, width: '100%', overflow: 'hidden' },
  pager: { flex: 1, minHeight: 0 },
  pagerContent: { flexGrow: 1 },
  slidePage: { flex: 1, minHeight: 0 },
  body: { flex: 1, minHeight: 0 }, bodyContent: { gap: 20, paddingBottom: 12 },
  visual: { position: 'relative', alignItems: 'center', justifyContent: 'flex-end', paddingBottom: 6, overflow: 'hidden', borderRadius: 22, borderWidth: 1, borderColor: '#E8D0AE', backgroundColor: '#FFF8F1' },
  mascotLabel: { position: 'absolute', left: 12, top: 16, borderRadius: 12, backgroundColor: '#FFF8EEDD', paddingHorizontal: 9, paddingVertical: 4 }, mascotText: { color: '#244C3B', fontSize: 11, fontWeight: '800' },
  copy: { gap: 9, paddingHorizontal: 2 }, eyebrow: { color: colors.orangeDark, fontSize: 12, fontWeight: '900' },
  title: { color: colors.brown, fontSize: 26, lineHeight: 34, fontWeight: '900', letterSpacing: -0.8 }, compactTitle: { fontSize: 23, lineHeight: 30 },
  description: { color: colors.brownSoft, fontSize: 14, lineHeight: 22 },
  footer: { flexShrink: 0, paddingTop: 8, paddingBottom: 10, gap: 12 },
  progress: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6 },
  dot: { width: 7, height: 7, borderRadius: 7, backgroundColor: colors.line }, activeDot: { width: 22, backgroundColor: colors.orange },
  step: { color: colors.brownSoft, fontSize: 11, marginLeft: 6 }, controls: { flexDirection: 'row', gap: 10 },
  previous: { minHeight: 54, width: 48, borderRadius: 16, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.line, backgroundColor: colors.white }, next: { flex: 1, minWidth: 0 },
})
