import { useSeasonalTheme } from '../../features/seasonal/SeasonalTheme'
import { ChristmasBackdrop, ChristmasHeroTrim } from '../../components/ChristmasBackdrop'
import { ChristmasTrim } from '../../components/ChristmasTrim'
import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useRef, useState } from 'react'
import { PanResponder, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native'
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context'
import { AppButton } from '../../components/AppButton'
import { TrukuIllustration, type TrukuMood } from '../../components/TrukuIllustration'
import type { ChristmasPose } from '../../assets/truku'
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
  const lastMove = useRef(0)
  const body = useRef<import('react').ComponentRef<typeof ScrollView>>(null)
  const { width, height, fontScale } = useWindowDimensions()
  const insets = useSafeAreaInsets()
  const usableHeight = Math.max(0, height - insets.top - insets.bottom)
  const cardWidth = Math.min(480, Math.max(1, width - insets.left - insets.right - 36))
  const visualHeight = Math.min(300, Math.max(128, Math.round(usableHeight * (fontScale > 1.2 ? 0.29 : 0.36))), cardWidth * 0.83)
  const slide = slides[page]!
  const last = page === slides.length - 1

  const finish = () => {
    if (finished.current || !navigation.isFocused()) return
    finished.current = true
    completeOnboarding()
    navigation.replace('CustomerTabs')
  }
  const move = (delta: number) => {
    const now = Date.now()
    if (finished.current || !navigation.isFocused() || now - lastMove.current < 300) return
    const target = pageRef.current + delta
    if (target < 0 || target >= slides.length) return
    lastMove.current = now
    pageRef.current = target
    setPage(target)
    body.current?.scrollTo({ y: 0, animated: false })
  }
  const next = () => {
    if (Date.now() - lastMove.current < 300) return
    if (pageRef.current === slides.length - 1) finish()
    else move(1)
  }

  const swipe = PanResponder.create({
    onMoveShouldSetPanResponderCapture: (_, g) =>
      g.numberActiveTouches === 1 &&
      Math.abs(g.dx) > 12 &&
      Math.abs(g.dx) > Math.abs(g.dy) * 1.5,
    onPanResponderRelease: (_, g) => {
      if (Math.abs(g.dx) > 55 &&
          Math.abs(g.dx) > Math.abs(g.dy) * 1.5) {
        move(g.dx < 0 ? 1 : -1)
      }
    },
  })

  return <SafeAreaView style={styles.screen} edges={['top', 'bottom', 'left', 'right']}>
    {focused ? <StatusBar style="dark" /> : null}
    <View style={styles.frame}>
      <View style={styles.top}>
        <View style={styles.brand}><Text style={styles.brandName}>트럭세권</Text><Text style={styles.brandCaption}>{winter ? 'WINTER 2026' : 'TRUCKSEKWON'}</Text></View>
        <Pressable accessibilityRole="button" accessibilityLabel="온보딩 건너뛰기" onPress={finish} style={styles.skipButton}><Text style={styles.skip}>건너뛰기</Text></Pressable>
      </View>
      <View style={{ flex: 1, minHeight: 0, ...(Platform.OS === 'web' ? { touchAction: 'pan-y' as const } : {}) }} {...swipe.panHandlers}>
      <ScrollView ref={body} style={styles.body} contentContainerStyle={styles.bodyContent} showsVerticalScrollIndicator={false}>
        <View style={[styles.visual, { height: visualHeight }]}>
          <ChristmasBackdrop scene="onboarding" /><ChristmasHeroTrim /><ChristmasTrim corner />
          <View style={styles.mascotLabel}><Text style={styles.mascotText}>tuku</Text></View>
          <TrukuIllustration mood={slide.mood} christmasPose={slide.pose} size={Math.max(1, Math.min(210, visualHeight - 18, cardWidth - 20))} />
        </View>
        <View style={styles.copy} accessibilityLiveRegion="polite">
          <Text style={styles.eyebrow}>{slide.eyebrow}</Text>
          <Text accessibilityRole="header" style={[styles.title, width < 360 && styles.compactTitle]}>{slide.title}</Text>
          <Text style={styles.description}>{slide.description}</Text>
        </View>
      </ScrollView>
      </View>
      <View style={styles.footer}>
        <View style={styles.progress} accessibilityLabel={`${page + 1} / ${slides.length} 단계`}>
          {slides.map((_, index) => <View key={index} style={[styles.dot, index === page && styles.activeDot]} />)}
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
  body: { flex: 1, minHeight: 0 }, bodyContent: { gap: 20, paddingBottom: 12 },
  visual: { position: 'relative', alignItems: 'center', justifyContent: 'flex-end', paddingBottom: 6, overflow: 'hidden', borderRadius: 22, borderWidth: 1, borderColor: '#E8D0AE', backgroundColor: '#FFEAD1' },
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
