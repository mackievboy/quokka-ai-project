import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  ONBOARDING_SLIDE_COUNT,
  clampOnboardingPage,
  resolveHorizontalSwipeDelta,
  resolveNextOnboardingAction,
  resolveOnboardingPageFromOffset,
  shouldSyncScrollOffset,
} from '../src/features/onboarding/pager.ts'

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const onboardingSource = fs.readFileSync(path.join(rootDir, 'src/pages/customer/OnboardingScreen.tsx'), 'utf8')

// 1. Page clamping & bounds
assert.equal(ONBOARDING_SLIDE_COUNT, 3)
assert.equal(clampOnboardingPage(-5), 0)
assert.equal(clampOnboardingPage(0), 0)
assert.equal(clampOnboardingPage(1), 1)
assert.equal(clampOnboardingPage(2), 2)
assert.equal(clampOnboardingPage(9), 2)
assert.equal(clampOnboardingPage(Number.NaN), 0)

// 2. Offset -> page synchronization across compact smartphone (284px), standard (324px), and foldable (480px) widths
for (const pageWidth of [284, 324, 376, 480]) {
  assert.equal(resolveOnboardingPageFromOffset(0, pageWidth), 0)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth * 0.45, pageWidth), 0)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth * 0.55, pageWidth), 1)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth, pageWidth), 1)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth * 1.6, pageWidth), 2)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth * 2, pageWidth), 2)
  assert.equal(resolveOnboardingPageFromOffset(pageWidth * 3.5, pageWidth), 2)
  assert.equal(resolveOnboardingPageFromOffset(-40, pageWidth), 0)
}
assert.equal(resolveOnboardingPageFromOffset(100, 0), 0)
assert.equal(resolveOnboardingPageFromOffset(Number.NaN, 360), 0)

// 3. Horizontal swipe gesture vs vertical scroll conflict guard
// Left swipe advances (+1), right swipe goes back (-1)
assert.equal(resolveHorizontalSwipeDelta(-72, 8, -0.2, 360), 1)
assert.equal(resolveHorizontalSwipeDelta(72, -6, 0.2, 360), -1)
// Quick fling with smaller distance triggers swipe
assert.equal(resolveHorizontalSwipeDelta(-24, 4, -0.5, 360), 1)
assert.equal(resolveHorizontalSwipeDelta(24, 3, 0.5, 360), -1)
// Vertical scroll or diagonal gesture MUST NOT trigger horizontal page flip
assert.equal(resolveHorizontalSwipeDelta(-30, 80, -0.4, 360), 0)
assert.equal(resolveHorizontalSwipeDelta(-40, 38, -0.6, 360), 0)
assert.equal(resolveHorizontalSwipeDelta(10, 0, 0.1, 360), 0)

// 4. Programmatic scroll indicator sync (no mid-animation flicker; clears on target arrival)
assert.deepEqual(shouldSyncScrollOffset(1, 2, 2), { nextPage: 2, clearProgrammaticTarget: false })
assert.deepEqual(shouldSyncScrollOffset(2, 2, 2), { nextPage: 2, clearProgrammaticTarget: true })
assert.deepEqual(shouldSyncScrollOffset(1, 0, null), { nextPage: 1, clearProgrammaticTarget: false })
assert.deepEqual(shouldSyncScrollOffset(0, 1, null), { nextPage: 0, clearProgrammaticTarget: false })

// 5. Next / Start progression from first slide through last slide -> Home (finish)
assert.deepEqual(resolveNextOnboardingAction(0), { kind: 'move', target: 1 })
assert.deepEqual(resolveNextOnboardingAction(1), { kind: 'move', target: 2 })
assert.deepEqual(resolveNextOnboardingAction(2), { kind: 'finish' })

// 6. Android native horizontal paging & gesture non-conflict static contract checks
assert.ok(onboardingSource.includes('horizontal'), 'Onboarding pager must be horizontal ScrollView')
assert.ok(onboardingSource.includes('pagingEnabled'), 'Onboarding pager must enable native pagingEnabled')
assert.ok(onboardingSource.includes('nestedScrollEnabled'), 'Onboarding pager & inner slide ScrollView must set nestedScrollEnabled for Android')
assert.ok(onboardingSource.includes('overScrollMode="never"'), 'Android horizontal pager should suppress overscroll glow conflict')
assert.ok(onboardingSource.includes('directionalLockEnabled'), 'Directional lock should keep vertical/horizontal scrolling separated')
assert.ok(onboardingSource.includes('onMomentumScrollEnd={handleScrollEnd}'), 'Must sync indicator on Android momentum scroll end')
assert.ok(onboardingSource.includes('onScrollEndDrag={handleScrollEnd}'), 'Must sync indicator on slow drag release')
assert.ok(onboardingSource.includes('onScrollBeginDrag={clearProgrammaticLock}'), 'User drag must cancel programmatic scroll lock immediately')
assert.ok(onboardingSource.includes("if (Platform.OS !== 'web') return null"), 'JS PanResponder must NOT compete with Android native HorizontalScrollView touch events')
assert.ok(onboardingSource.includes('onLayout='), 'Must measure exact pager width for smartphone & foldable alignment')
assert.ok(onboardingSource.includes('ChristmasHeroTrim') && onboardingSource.includes('TrukuIllustration'), 'Must preserve Christmas design and official Truku character')
assert.ok(onboardingSource.includes("navigation.replace('CustomerTabs')"), 'Last page / skip must navigate cleanly to CustomerTabs')

console.log('onboarding swipe validation: horizontal paging, Android touch isolation, foldable width sync & navigation passed')
