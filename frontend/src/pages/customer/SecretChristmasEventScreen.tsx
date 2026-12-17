import { MaterialCommunityIcons } from '@expo/vector-icons'
import { useIsFocused } from '@react-navigation/native'
import type { NativeStackScreenProps } from '@react-navigation/native-stack'
import { StatusBar } from 'expo-status-bar'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import {
  Animated,
  Easing,
  Image,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from 'react-native'
import { SafeAreaView } from 'react-native-safe-area-context'

import { useCarolAudio } from '../../features/demo/useCarolAudio'
import { ChristmasCorner } from '../../components/ChristmasDecor'
import type { RootStackParamList } from '../../navigation/types'
import { radius, spacing } from '../../styles/theme'

type Props = NativeStackScreenProps<RootStackParamList, 'SecretChristmasEvent'>

export const SECRET_EVENT_COPY = {
  eyebrow: 'SECRET CHRISTMAS EVENT',
  headline: '우연히 발견한 당신에게,\n달콤한 크리스마스를.',
  body: '수많은 화면 중 여기까지 찾아와 주셨네요.\n트쿠가 당신을 위해 작은 선물을 준비했어요.',
  greeting: 'Merry Sweet Christmas!',
  reward: '츄파춥스 교환권 증정!',
  instruction: '이 화면을 채윤휘빈센트에게 보내주세요!',
  footer: '2026 Christmas Special · 1인 1회',
} as const

const CANDY_TRUKU = require('../../assets/truku/christmas-approved/truku_christmas_candy_secret.png')
const WINTER_MARKET_BG = require('../../assets/christmas/backgrounds/home-hero-winter-market.webp')
const DECORATED_TREE_IMG = require('../../assets/christmas/approved-pack/decorations/decorated_tree.png')
const GIFTS_IMG = require('../../assets/christmas/approved-pack/decorations/gifts.png')
const SNOWFLAKE_IMG = require('../../assets/christmas/approved-pack/decorations/snowflake.png')
const STAR_IMG = require('../../assets/christmas/approved-pack/decorations/star.png')
const WREATH_IMG = require('../../assets/christmas/approved-pack/decorations/wreath.png')
const ORNAMENT_IMG = require('../../assets/christmas/approved-pack/decorations/ornament.png')
const BELL_IMG = require('../../assets/christmas/approved-pack/decorations/bell.png')

const USE_NATIVE_DRIVER = Platform.OS !== 'web'

const SNOW_SPECS = [
  { leftPct: 6, size: 7, duration: 6400, delay: 0, drift: 12 },
  { leftPct: 16, size: 12, duration: 7600, delay: 900, drift: -14 },
  { leftPct: 28, size: 6, duration: 5800, delay: 1800, drift: 10 },
  { leftPct: 39, size: 14, duration: 8200, delay: 400, drift: -12 },
  { leftPct: 51, size: 8, duration: 6800, delay: 2200, drift: 14 },
  { leftPct: 63, size: 11, duration: 7300, delay: 1200, drift: -10 },
  { leftPct: 74, size: 7, duration: 6100, delay: 2700, drift: 12 },
  { leftPct: 84, size: 13, duration: 7900, delay: 600, drift: -15 },
  { leftPct: 92, size: 6, duration: 6500, delay: 1600, drift: 9 },
  { leftPct: 22, size: 9, duration: 7100, delay: 3200, drift: 11 },
  { leftPct: 68, size: 10, duration: 8500, delay: 3600, drift: -11 },
] as const

const BULB_COLORS = ['#FFE082', '#FFCC5C', '#FFF2B2', '#F46A5B', '#FFE082', '#FFCC5C', '#FFF2B2', '#F46A5B', '#FFE082'] as const

export function SecretChristmasEventScreen({ navigation }: Props) {
  const focused = useIsFocused()
  const enabled = true
  const { width, height } = useWindowDimensions()
  const compact = width <= 340
  const wide = width >= 680

  const { muted, toggleMute, stop } = useCarolAudio(enabled && focused)

  // Gift box opening & Truku reveal animations
  const boxWobble = useRef(new Animated.Value(0)).current
  const lidOpen = useRef(new Animated.Value(0)).current
  const trukuRise = useRef(new Animated.Value(0)).current
  const trukuFloat = useRef(new Animated.Value(0)).current
  const glowPulse = useRef(new Animated.Value(0)).current
  const twinkle = useRef(new Animated.Value(0)).current
  const cardReveal = useRef(new Animated.Value(0)).current
  const snowAnims = useMemo(() => SNOW_SPECS.map(() => new Animated.Value(0)), [])

  const runGiftReveal = useCallback(() => {
    boxWobble.setValue(0)
    lidOpen.setValue(0)
    trukuRise.setValue(0)
    cardReveal.setValue(0)

    Animated.sequence([
      Animated.timing(boxWobble, { toValue: 1, duration: 90, useNativeDriver: USE_NATIVE_DRIVER }),
      Animated.timing(boxWobble, { toValue: -1, duration: 90, useNativeDriver: USE_NATIVE_DRIVER }),
      Animated.timing(boxWobble, { toValue: 0.7, duration: 80, useNativeDriver: USE_NATIVE_DRIVER }),
      Animated.timing(boxWobble, { toValue: 0, duration: 80, useNativeDriver: USE_NATIVE_DRIVER }),
      Animated.parallel([
        Animated.spring(lidOpen, {
          toValue: 1,
          tension: 48,
          friction: 7,
          useNativeDriver: USE_NATIVE_DRIVER,
        }),
        Animated.sequence([
          Animated.delay(140),
          Animated.spring(trukuRise, {
            toValue: 1,
            tension: 44,
            friction: 6.5,
            useNativeDriver: USE_NATIVE_DRIVER,
          }),
        ]),
        Animated.sequence([
          Animated.delay(340),
          Animated.timing(cardReveal, {
            toValue: 1,
            duration: 520,
            easing: Easing.out(Easing.cubic),
            useNativeDriver: USE_NATIVE_DRIVER,
          }),
        ]),
      ]),
    ]).start()
  }, [boxWobble, cardReveal, lidOpen, trukuRise])

  useEffect(() => {
    if (!enabled) return
    runGiftReveal()

    const floatLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(trukuFloat, { toValue: 1, duration: 1900, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
        Animated.timing(trukuFloat, { toValue: 0, duration: 1900, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
      ]),
    )
    const glowLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(glowPulse, { toValue: 1, duration: 1600, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
        Animated.timing(glowPulse, { toValue: 0, duration: 1600, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
      ]),
    )
    const twinkleLoop = Animated.loop(
      Animated.sequence([
        Animated.timing(twinkle, { toValue: 1, duration: 1100, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
        Animated.timing(twinkle, { toValue: 0, duration: 1100, easing: Easing.inOut(Easing.sin), useNativeDriver: USE_NATIVE_DRIVER }),
      ]),
    )

    const snowLoops = SNOW_SPECS.map((spec, idx) => {
      const anim = snowAnims[idx]!
      anim.setValue(0)
      return Animated.loop(
        Animated.sequence([
          Animated.delay(spec.delay),
          Animated.timing(anim, {
            toValue: 1,
            duration: spec.duration,
            easing: Easing.linear,
            useNativeDriver: USE_NATIVE_DRIVER,
          }),
        ]),
      )
    })

    floatLoop.start()
    glowLoop.start()
    twinkleLoop.start()
    snowLoops.forEach(loop => loop.start())

    return () => {
      floatLoop.stop()
      glowLoop.stop()
      twinkleLoop.stop()
      snowLoops.forEach(loop => loop.stop())
    }
  }, [enabled, glowPulse, runGiftReveal, snowAnims, trukuFloat, twinkle])

  const handleClose = () => {
    stop()
    if (navigation.canGoBack()) navigation.goBack()
    else navigation.navigate('CustomerTabs')
  }

  if (!enabled) {
    return null
  }

  const boxRotate = boxWobble.interpolate({ inputRange: [-1, 0, 1], outputRange: ['-4deg', '0deg', '4deg'] })
  const lidTranslateY = lidOpen.interpolate({ inputRange: [0, 1], outputRange: [0, -68] })
  const lidTranslateX = lidOpen.interpolate({ inputRange: [0, 1], outputRange: [0, 74] })
  const lidRotate = lidOpen.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '38deg'] })
  const lidOpacity = lidOpen.interpolate({ inputRange: [0, 0.55, 1], outputRange: [1, 0.75, 0] })
  const trukuTranslateY = trukuRise.interpolate({ inputRange: [0, 1], outputRange: [64, 0] })
  const trukuScale = trukuRise.interpolate({ inputRange: [0, 0.65, 1], outputRange: [0.32, 1.06, 1] })
  const trukuOpacity = trukuRise.interpolate({ inputRange: [0, 0.25, 1], outputRange: [0, 1, 1] })
  const trukuIdleY = trukuFloat.interpolate({ inputRange: [0, 1], outputRange: [0, -7] })
  const haloScale = glowPulse.interpolate({ inputRange: [0, 1], outputRange: [0.94, 1.08] })
  const haloOpacity = glowPulse.interpolate({ inputRange: [0, 1], outputRange: [0.42, 0.78] })
  const bulbEvenOpacity = twinkle.interpolate({ inputRange: [0, 1], outputRange: [0.45, 1] })
  const bulbOddOpacity = twinkle.interpolate({ inputRange: [0, 1], outputRange: [1, 0.45] })
  const cardTranslateY = cardReveal.interpolate({ inputRange: [0, 1], outputRange: [18, 0] })

  const trukuSize = compact ? 156 : wide ? 210 : 186
  const fallDistance = Math.max(height, 740)

  return (
    <SafeAreaView style={styles.safeArea} edges={['top', 'bottom', 'left', 'right']}>
      {focused ? <StatusBar style="light" /> : null}

      {/* Atmospheric layered luxury winter night backdrop */}
      <Image source={WINTER_MARKET_BG} resizeMode="cover" accessible={false} style={styles.backdropImage} />
      <View pointerEvents="none" style={styles.backdropScrim} />

      {/* Top golden fairy light cord & twinkling bulbs */}
      <View pointerEvents="none" style={styles.topDecorWrap}>
        <View style={styles.topCord} />
        <View style={styles.twinkleRow}>
          {BULB_COLORS.map((color, idx) => (
            <Animated.View
              key={`${color}-${idx}`}
              style={[
                styles.twinkleBulbWrap,
                { opacity: idx % 2 === 0 ? bulbEvenOpacity : bulbOddOpacity },
              ]}
            >
              <View style={[styles.twinkleGlow, { backgroundColor: color }]} />
              <View style={[styles.twinkleBulb, { backgroundColor: color }]} />
            </Animated.View>
          ))}
        </View>
      </View>

      {/* Gently falling snow particles */}
      <View pointerEvents="none" style={styles.snowLayer}>
        {SNOW_SPECS.map((spec, idx) => {
          const anim = snowAnims[idx]!
          const translateY = anim.interpolate({ inputRange: [0, 1], outputRange: [-24, fallDistance + 24] })
          const translateX = anim.interpolate({ inputRange: [0, 0.5, 1], outputRange: [0, spec.drift, -spec.drift * 0.4] })
          const opacity = anim.interpolate({ inputRange: [0, 0.1, 0.85, 1], outputRange: [0, 0.85, 0.72, 0] })
          return (
            <Animated.View
              key={idx}
              style={[
                styles.snowParticle,
                {
                  left: `${spec.leftPct}%`,
                  opacity,
                  transform: [{ translateY }, { translateX }],
                },
              ]}
            >
              {spec.size >= 11 ? (
                <Image source={SNOWFLAKE_IMG} accessible={false} style={{ width: spec.size + 4, height: spec.size + 4, opacity: 0.9 }} />
              ) : (
                <View style={[styles.snowDot, { width: spec.size, height: spec.size, borderRadius: spec.size / 2 }]} />
              )}
            </Animated.View>
          )
        })}
      </View>

      {/* Top navigation bar: Back button (left) & Mute button (right) */}
      <View style={styles.topBar}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="뒤로 가기"
          onPress={handleClose}
          style={({ pressed }) => [styles.topCircleBtn, pressed && styles.btnPressed]}
        >
          <MaterialCommunityIcons name="arrow-left" size={21} color="#FFF8EC" />
        </Pressable>

        <View style={styles.topCenterBadge}>
          <Image source={STAR_IMG} accessible={false} style={styles.badgeStar} />
          <Text style={styles.topBadgeText}>TRUKU SECRET</Text>
          <Image source={STAR_IMG} accessible={false} style={styles.badgeStar} />
        </View>

        <Pressable
          accessibilityRole="button"
          accessibilityLabel={muted ? '캐럴 소리 켜기' : '캐럴 음소거'}
          onPress={toggleMute}
          style={({ pressed }) => [styles.muteBtn, muted && styles.muteBtnActive, pressed && styles.btnPressed]}
        >
          <MaterialCommunityIcons name={muted ? 'volume-off' : 'volume-high'} size={19} color={muted ? '#F6D68E' : '#FFF8EC'} />
          <Text style={styles.muteBtnText}>{muted ? '소리 켜기' : '음소거'}</Text>
        </Pressable>
      </View>

      <ScrollView
        showsVerticalScrollIndicator={false}
        contentContainerStyle={[styles.scrollContent, compact && styles.scrollContentCompact]}
      >
        <View style={[styles.cardFrame, wide && styles.cardFrameWide]}>
          {/* Seamless transparent pine corners & golden bell crest */}
          <ChristmasCorner side="left" style={styles.cornerPineLeft} />
          <ChristmasCorner side="right" style={styles.cornerPineRight} />
          <Image source={BELL_IMG} resizeMode="contain" accessible={false} style={styles.topBellCrest} />

          {/* Header copy */}
          <View style={styles.eyebrowPill}>
            <MaterialCommunityIcons name="star-four-points" size={13} color="#F6D68E" />
            <Text style={styles.eyebrowText}>{SECRET_EVENT_COPY.eyebrow}</Text>
          </View>

          <Text accessibilityRole="header" style={[styles.headline, compact && styles.headlineCompact]}>
            {SECRET_EVENT_COPY.headline}
          </Text>

          <Text style={[styles.bodyCopy, compact && styles.bodyCopyCompact]}>
            {SECRET_EVENT_COPY.body}
          </Text>

          {/* Animated Gift Box + Candy-Holding Truku Stage */}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="선물 상자 애니메이션 다시 보기"
            onPress={runGiftReveal}
            style={styles.stage}
          >
            {/* Background festive Christmas tree & gifts silhouettes */}
            <Image source={DECORATED_TREE_IMG} resizeMode="contain" accessible={false} style={[styles.stageTreeLeft, compact && styles.stageDecorCompact]} />
            <Image source={GIFTS_IMG} resizeMode="contain" accessible={false} style={[styles.stageGiftsRight, compact && styles.stageDecorCompact]} />
            <Image source={WREATH_IMG} resizeMode="contain" accessible={false} style={styles.stageWreath} />
            <Image source={ORNAMENT_IMG} resizeMode="contain" accessible={false} style={styles.stageOrnament} />

            {/* Warm golden halo */}
            <Animated.View
              pointerEvents="none"
              style={[
                styles.goldenHalo,
                {
                  width: trukuSize + 52,
                  height: trukuSize + 52,
                  borderRadius: (trukuSize + 52) / 2,
                  opacity: haloOpacity,
                  transform: [{ scale: haloScale }],
                },
              ]}
            />

            {/* Floating sparkles */}
            <Animated.Image
              source={STAR_IMG}
              accessible={false}
              style={[styles.sparkleTopLeft, { opacity: bulbEvenOpacity }]}
            />
            <Animated.Image
              source={STAR_IMG}
              accessible={false}
              style={[styles.sparkleTopRight, { opacity: bulbOddOpacity }]}
            />

            {/* Candy-holding Christmas Truku emerging from gift box */}
            <Animated.View
              style={[
                styles.trukuWrap,
                {
                  opacity: trukuOpacity,
                  transform: [{ translateY: trukuTranslateY }, { translateY: trukuIdleY }, { scale: trukuScale }],
                },
              ]}
            >
              <Image
                source={CANDY_TRUKU}
                accessibilityLabel="사탕을 들고 웃고 있는 크리스마스 트쿠"
                accessible
                resizeMode="contain"
                style={{ width: trukuSize, height: trukuSize }}
              />
            </Animated.View>

            {/* Ornate Christmas Gift Box (Lid opens & tilts away) */}
            <Animated.View style={[styles.giftBoxAssembly, { transform: [{ rotate: boxRotate }] }]}>
              <Animated.View
                style={[
                  styles.giftLidWrap,
                  {
                    opacity: lidOpacity,
                    transform: [{ translateY: lidTranslateY }, { translateX: lidTranslateX }, { rotate: lidRotate }],
                  },
                ]}
              >
                <View style={styles.ribbonBowWrap}>
                  <View style={[styles.ribbonLoop, styles.ribbonLoopLeft]} />
                  <View style={[styles.ribbonLoop, styles.ribbonLoopRight]} />
                  <View style={styles.ribbonKnot} />
                </View>
                <View style={styles.giftLid}>
                  <View style={styles.giftLidRibbon} />
                </View>
              </Animated.View>

              <View style={styles.giftBody}>
                <View style={styles.giftBodyRibbonVertical} />
                <View style={styles.giftBodyRibbonHorizontal} />
                <View style={styles.giftBodyGoldTrim} />
              </View>
            </Animated.View>
          </Pressable>

          {/* Festive Greeting & Reward Ticket Card */}
          <Animated.View style={[styles.rewardSection, { opacity: cardReveal, transform: [{ translateY: cardTranslateY }] }]}>
            <Text style={[styles.merryText, compact && styles.merryTextCompact]}>
              {SECRET_EVENT_COPY.greeting}
            </Text>

            <View style={styles.goldDivider}>
              <View style={styles.goldLine} />
              <MaterialCommunityIcons name="snowflake" size={14} color="#F2CE82" />
              <View style={styles.goldLine} />
            </View>

            <View style={styles.voucherCard}>
              <View style={styles.voucherInnerBorder}>
                <View style={styles.voucherRibbonTag}>
                  <MaterialCommunityIcons name="gift-outline" size={15} color="#7A1820" />
                  <Text style={styles.voucherTagText}>SWEET GIFT VOUCHER</Text>
                </View>
                <Text style={[styles.rewardTitle, compact && styles.rewardTitleCompact]}>
                  {SECRET_EVENT_COPY.reward}
                </Text>
                <Text style={[styles.instructionText, compact && styles.instructionTextCompact]}>
                  {SECRET_EVENT_COPY.instruction}
                </Text>
              </View>
            </View>

            <Text style={styles.footerSpecial}>{SECRET_EVENT_COPY.footer}</Text>
          </Animated.View>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel="비밀 이벤트 닫기"
            onPress={handleClose}
            style={({ pressed }) => [styles.closeButton, pressed && styles.btnPressed]}
          >
            <Text style={styles.closeButtonText}>닫기</Text>
          </Pressable>
        </View>
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: '#0A1E16',
  },
  backdropImage: {
    ...StyleSheet.absoluteFill,
    width: '100%',
    height: '100%',
    opacity: 0.24,
  },
  backdropScrim: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'rgba(10, 30, 22, 0.78)',
  },
  topDecorWrap: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 44,
    zIndex: 1,
    overflow: 'hidden',
  },
  topCord: {
    position: 'absolute',
    top: 14,
    left: 12,
    right: 12,
    height: 2,
    borderRadius: 1,
    backgroundColor: 'rgba(242, 206, 130, 0.5)',
  },
  twinkleRow: {
    position: 'absolute',
    top: 12,
    left: 16,
    right: 16,
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  twinkleBulbWrap: {
    width: 18,
    height: 18,
    alignItems: 'center',
    justifyContent: 'center',
  },
  twinkleGlow: {
    position: 'absolute',
    width: 18,
    height: 18,
    borderRadius: 9,
    opacity: 0.32,
  },
  twinkleBulb: {
    width: 7,
    height: 9,
    borderRadius: 4,
  },
  snowLayer: {
    ...StyleSheet.absoluteFill,
    zIndex: 2,
    overflow: 'hidden',
  },
  snowParticle: {
    position: 'absolute',
    top: 0,
  },
  snowDot: {
    backgroundColor: '#FFFDF7',
    opacity: 0.82,
  },
  topBar: {
    zIndex: 5,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.xs,
  },
  topCircleBtn: {
    width: 42,
    height: 42,
    borderRadius: 21,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: 'rgba(242, 206, 130, 0.45)',
    backgroundColor: 'rgba(18, 49, 36, 0.82)',
  },
  topCenterBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: 'rgba(242, 206, 130, 0.35)',
    backgroundColor: 'rgba(18, 49, 36, 0.72)',
  },
  badgeStar: {
    width: 13,
    height: 13,
  },
  topBadgeText: {
    color: '#F6D68E',
    fontSize: 10,
    fontWeight: '900',
    letterSpacing: 1.4,
  },
  muteBtn: {
    minHeight: 40,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: 'rgba(242, 206, 130, 0.5)',
    backgroundColor: 'rgba(18, 49, 36, 0.86)',
  },
  muteBtnActive: {
    borderColor: '#F2CE82',
    backgroundColor: 'rgba(122, 24, 32, 0.82)',
  },
  muteBtnText: {
    color: '#FFF8EC',
    fontSize: 11,
    fontWeight: '800',
  },
  btnPressed: {
    opacity: 0.82,
    transform: [{ scale: 0.97 }],
  },
  scrollContent: {
    flexGrow: 1,
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.xs,
    paddingBottom: spacing.xxl,
    zIndex: 4,
  },
  scrollContentCompact: {
    paddingHorizontal: spacing.sm,
  },
  cardFrame: {
    width: '100%',
    maxWidth: 520,
    alignItems: 'center',
    paddingHorizontal: spacing.lg,
    paddingTop: 34,
    paddingBottom: spacing.xl,
    borderRadius: 28,
    borderWidth: 1.5,
    borderColor: 'rgba(242, 206, 130, 0.65)',
    backgroundColor: 'rgba(16, 44, 33, 0.92)',
    overflow: 'hidden',
  },
  cardFrameWide: {
    maxWidth: 580,
    paddingHorizontal: 32,
  },
  topBellCrest: {
    position: 'absolute',
    top: 6,
    width: 34,
    height: 34,
    opacity: 0.94,
  },
  cornerPineLeft: {
    position: 'absolute',
    top: -4,
    left: -10,
    opacity: 0.96,
  },
  cornerPineRight: {
    position: 'absolute',
    top: -4,
    right: -10,
    opacity: 0.96,
  },
  eyebrowPill: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 13,
    paddingVertical: 5,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: 'rgba(242, 206, 130, 0.6)',
    backgroundColor: 'rgba(154, 34, 42, 0.55)',
    marginTop: spacing.xs,
  },
  eyebrowText: {
    color: '#FBE4A8',
    fontSize: 10,
    fontWeight: '900',
    letterSpacing: 1.8,
  },
  headline: {
    marginTop: spacing.md,
    color: '#FFFDF7',
    fontSize: 25,
    lineHeight: 34,
    fontWeight: '900',
    textAlign: 'center',
    letterSpacing: -0.6,
  },
  headlineCompact: {
    fontSize: 21,
    lineHeight: 29,
  },
  bodyCopy: {
    marginTop: spacing.sm,
    color: '#E5EFE8',
    fontSize: 13,
    lineHeight: 21,
    fontWeight: '600',
    textAlign: 'center',
  },
  bodyCopyCompact: {
    fontSize: 12,
    lineHeight: 19,
  },
  stage: {
    width: '100%',
    minHeight: 268,
    marginTop: spacing.md,
    alignItems: 'center',
    justifyContent: 'flex-end',
    paddingBottom: 6,
  },
  stageTreeLeft: {
    position: 'absolute',
    left: -6,
    bottom: 8,
    width: 96,
    height: 124,
    opacity: 0.88,
  },
  stageGiftsRight: {
    position: 'absolute',
    right: -4,
    bottom: 6,
    width: 88,
    height: 92,
    opacity: 0.9,
  },
  stageDecorCompact: {
    width: 68,
    height: 82,
    opacity: 0.72,
  },
  stageWreath: {
    position: 'absolute',
    top: 6,
    left: 14,
    width: 34,
    height: 34,
    opacity: 0.8,
  },
  stageOrnament: {
    position: 'absolute',
    top: 8,
    right: 16,
    width: 30,
    height: 30,
    opacity: 0.85,
  },
  goldenHalo: {
    position: 'absolute',
    top: 6,
    backgroundColor: 'rgba(246, 208, 122, 0.22)',
    borderWidth: 1,
    borderColor: 'rgba(255, 232, 168, 0.45)',
  },
  sparkleTopLeft: {
    position: 'absolute',
    top: 22,
    left: '21%',
    width: 24,
    height: 24,
  },
  sparkleTopRight: {
    position: 'absolute',
    top: 14,
    right: '20%',
    width: 20,
    height: 20,
  },
  trukuWrap: {
    zIndex: 5,
    marginBottom: -26,
  },
  giftBoxAssembly: {
    zIndex: 4,
    alignItems: 'center',
  },
  giftLidWrap: {
    alignItems: 'center',
    zIndex: 3,
    marginBottom: -2,
  },
  ribbonBowWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: -3,
  },
  ribbonLoop: {
    width: 24,
    height: 15,
    borderRadius: 10,
    borderWidth: 3,
    borderColor: '#F6D68E',
    backgroundColor: 'rgba(246, 214, 142, 0.28)',
  },
  ribbonLoopLeft: {
    transform: [{ rotate: '-18deg' }],
    marginRight: -3,
  },
  ribbonLoopRight: {
    transform: [{ rotate: '18deg' }],
    marginLeft: -3,
  },
  ribbonKnot: {
    position: 'absolute',
    width: 11,
    height: 11,
    borderRadius: 6,
    backgroundColor: '#F6D68E',
  },
  giftLid: {
    width: 158,
    height: 22,
    borderRadius: 7,
    backgroundColor: '#C52E37',
    borderWidth: 1.5,
    borderColor: '#F6D68E',
    alignItems: 'center',
    justifyContent: 'center',
  },
  giftLidRibbon: {
    width: 24,
    height: '100%',
    backgroundColor: '#F2C96B',
  },
  giftBody: {
    width: 144,
    height: 64,
    borderBottomLeftRadius: 12,
    borderBottomRightRadius: 12,
    backgroundColor: '#A6212A',
    borderWidth: 1.5,
    borderColor: '#E5BC68',
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  giftBodyRibbonVertical: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    width: 24,
    backgroundColor: '#F2C96B',
  },
  giftBodyRibbonHorizontal: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 12,
    backgroundColor: '#E8B955',
  },
  giftBodyGoldTrim: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 4,
    backgroundColor: 'rgba(255, 244, 210, 0.35)',
  },
  rewardSection: {
    width: '100%',
    alignItems: 'center',
    marginTop: spacing.md,
  },
  merryText: {
    color: '#FBE09B',
    fontSize: 22,
    fontWeight: '900',
    letterSpacing: 0.4,
    textAlign: 'center',
  },
  merryTextCompact: {
    fontSize: 19,
  },
  goldDivider: {
    width: '72%',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    marginVertical: spacing.sm,
  },
  goldLine: {
    flex: 1,
    height: 1,
    backgroundColor: 'rgba(242, 206, 130, 0.5)',
  },
  voucherCard: {
    width: '100%',
    padding: 5,
    borderRadius: 20,
    backgroundColor: '#F6DFB0',
    borderWidth: 1.5,
    borderColor: '#FFF2CC',
  },
  voucherInnerBorder: {
    alignItems: 'center',
    paddingVertical: spacing.md,
    paddingHorizontal: spacing.md,
    borderRadius: 15,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: '#B52E37',
    backgroundColor: '#FFF9EE',
    gap: 6,
  },
  voucherRibbonTag: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 3,
    borderRadius: radius.pill,
    backgroundColor: '#FCE3DF',
  },
  voucherTagText: {
    color: '#7A1820',
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 1.2,
  },
  rewardTitle: {
    color: '#981E27',
    fontSize: 22,
    fontWeight: '900',
    textAlign: 'center',
    letterSpacing: -0.5,
    marginTop: 2,
  },
  rewardTitleCompact: {
    fontSize: 19,
  },
  instructionText: {
    color: '#2B1B12',
    fontSize: 14,
    fontWeight: '800',
    textAlign: 'center',
    lineHeight: 21,
  },
  instructionTextCompact: {
    fontSize: 13,
  },
  footerSpecial: {
    marginTop: spacing.md,
    color: '#D5E5DC',
    fontSize: 12,
    fontWeight: '700',
    letterSpacing: 0.4,
    textAlign: 'center',
  },
  closeButton: {
    marginTop: spacing.lg,
    width: '100%',
    minHeight: 48,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderColor: 'rgba(242, 206, 130, 0.72)',
    backgroundColor: 'rgba(255, 248, 236, 0.14)',
  },
  closeButtonText: {
    color: '#FFFDF7',
    fontSize: 14,
    fontWeight: '900',
  },
})
