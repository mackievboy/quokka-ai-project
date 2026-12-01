const assert = require('node:assert/strict')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const {
  LLM_AD_LIMITS,
  LLM_INPUT_COMPLEXITY_LIMITS,
  countGraphemes,
  countGraphemesWithFallback,
  countInputGraphemesWithinRawLimit,
  hasDisplayEmoji,
  validateAdGenerationInput,
  validateEditableAdOutput,
} = require('../src/features/advertising/validation.ts')

const combiningGrapheme = (codepoints) => `가${'\u0301'.repeat(codepoints - 1)}`
const rawBoundaryValue = (visibleLimit, finalGraphemeCodepoints = 10) =>
  combiningGrapheme(10).repeat(visibleLimit - 1) + combiningGrapheme(finalGraphemeCodepoints)
const hasIssue = (issues, field, code) => issues.some((issue) => issue.field === field && issue.code === code)

const validInput = {
  featuredName: '팥 붕어빵',
  description: '가'.repeat(LLM_AD_LIMITS.menuDescription),
  tone: '따뜻하고 맛있게',
  promotion: '오후 다섯 시 방문 시 한 개 추가',
}

assert.equal(countGraphemes('한 글'), 3)
assert.equal(countGraphemes('e\u0301'), 1)
assert.equal(countGraphemes('👨‍👩‍👧‍👦'), 1)
assert.equal(countGraphemes('🇰🇷'), 1)
assert.equal(countGraphemes('👍🏽'), 1)
assert.equal(countGraphemesWithFallback('한 글'), 3)
assert.equal(countGraphemesWithFallback('e\u0301'), 1)
assert.equal(countGraphemesWithFallback('👨‍👩‍👧‍👦'), 1)
assert.equal(countGraphemes('👩🏽‍❤️‍💋‍👨🏻'), 1)
assert.equal(countGraphemesWithFallback('👩🏽‍❤️‍💋‍👨🏻'), 1)
assert.equal(countGraphemesWithFallback('🇰🇷'), 1)

assert.equal(hasDisplayEmoji('© ™ ★ ❤'), false)
assert.equal(hasDisplayEmoji('©️'), true)
assert.equal(hasDisplayEmoji('붕어빵 👨‍👩‍👧‍👦'), true)
assert.equal(hasDisplayEmoji('새 이모지 🫠'), true)

assert.deepEqual(validateAdGenerationInput(validInput), [])
assert.deepEqual(validateAdGenerationInput({ ...validInput, featuredName: '가'.repeat(20) }), [])
assert.equal(validateAdGenerationInput({ ...validInput, featuredName: '가'.repeat(21) }).some((issue) => issue.field === 'today.featured.name' && issue.code === 'too_long'), true)
assert.deepEqual(validateAdGenerationInput({ ...validInput, description: '👨‍👩‍👧‍👦'.repeat(100) }), [])
assert.equal(validateAdGenerationInput({ ...validInput, description: '👨‍👩‍👧‍👦'.repeat(101) }).some((issue) => issue.field === 'today.featured.description' && issue.code === 'too_long'), true)

const description101 = validateAdGenerationInput({ ...validInput, description: '가'.repeat(101) })
assert.equal(description101.some((issue) => issue.field === 'today.featured.description' && issue.code === 'too_long'), true)
assert.equal(description101.find((issue) => issue.field === 'today.featured.description')?.message, '메뉴 설명은 최대 100자입니다. 현재 101자입니다.')

const existingDescription200 = validateAdGenerationInput({ ...validInput, description: '가'.repeat(200) })
assert.equal(existingDescription200.some((issue) => issue.field === 'today.featured.description' && issue.code === 'too_long'), true)

const emojiName = validateAdGenerationInput({ ...validInput, featuredName: '붕어빵 🐟' })
assert.equal(emojiName.some((issue) => issue.field === 'today.featured.name' && issue.code === 'emoji_not_allowed'), true)

const promotion101 = validateAdGenerationInput({ ...validInput, promotion: '가'.repeat(101) })
assert.equal(promotion101.some((issue) => issue.field === 'today.promotion' && issue.code === 'too_long'), true)
assert.deepEqual(validateAdGenerationInput({ ...validInput, promotion: '가'.repeat(100) }), [])

assert.deepEqual(validateAdGenerationInput({ ...validInput, tone: '가'.repeat(20) }), [])
assert.equal(validateAdGenerationInput({ ...validInput, tone: '가'.repeat(21) }).some((issue) => issue.field === 'today.mood' && issue.code === 'too_long'), true)

// LLM _chars()와 같은 원문 코드포인트·grapheme 복잡도 경계입니다.
assert.equal(LLM_INPUT_COMPLEXITY_LIMITS.rawCodepointsPerVisibleCharacter, 10)
assert.equal(LLM_INPUT_COMPLEXITY_LIMITS.codepointsPerGrapheme, 10)

const tenCodepointGrapheme = combiningGrapheme(10)
const elevenCodepointGrapheme = combiningGrapheme(11)
assert.deepEqual(validateAdGenerationInput({
  featuredName: tenCodepointGrapheme,
  description: tenCodepointGrapheme,
  tone: tenCodepointGrapheme,
  promotion: tenCodepointGrapheme,
}), [])

for (const [field, input] of [
  ['today.featured.name', { ...validInput, featuredName: elevenCodepointGrapheme }],
  ['today.featured.description', { ...validInput, description: elevenCodepointGrapheme }],
  ['today.mood', { ...validInput, tone: elevenCodepointGrapheme }],
  ['today.promotion', { ...validInput, promotion: elevenCodepointGrapheme }],
]) {
  assert.equal(hasIssue(validateAdGenerationInput(input), field, 'frontend_grapheme_too_complex'), true, field)
}

for (const [field, key, visibleLimit] of [
  ['today.featured.name', 'featuredName', LLM_AD_LIMITS.menuName],
  ['today.featured.description', 'description', LLM_AD_LIMITS.menuDescription],
  ['today.mood', 'tone', LLM_AD_LIMITS.mood],
  ['today.promotion', 'promotion', LLM_AD_LIMITS.promotion],
]) {
  const exactBoundary = rawBoundaryValue(visibleLimit)
  const overBoundary = rawBoundaryValue(visibleLimit, 11)
  assert.equal([...exactBoundary].length, visibleLimit * 10, `${field} raw boundary`)
  assert.equal(validateAdGenerationInput({ ...validInput, [key]: exactBoundary }).length, 0, `${field} exact boundary`)
  assert.equal([...overBoundary].length, visibleLimit * 10 + 1, `${field} raw overflow`)
  assert.equal(hasIssue(validateAdGenerationInput({ ...validInput, [key]: overBoundary }), field, 'frontend_raw_input_too_long'), true, field)
}

const excessiveRawInput = combiningGrapheme(10_001)
const excessiveRawIssues = validateAdGenerationInput({ ...validInput, promotion: excessiveRawInput })
assert.equal(hasIssue(excessiveRawIssues, 'today.promotion', 'frontend_raw_input_too_long'), true)
assert.equal(excessiveRawIssues.some((issue) => issue.code === 'frontend_grapheme_too_complex'), false)
assert.equal(countInputGraphemesWithinRawLimit(excessiveRawInput, LLM_AD_LIMITS.promotion), null)
assert.equal(countInputGraphemesWithinRawLimit(`  ${tenCodepointGrapheme}  `, LLM_AD_LIMITS.promotion), 1)

// 설명·분위기·프로모션은 정상 조합 이모지를 허용하고 한 grapheme으로 계산합니다.
for (const value of ['👨‍👩‍👧‍👦', '👩🏽‍❤️‍💋‍👨🏻', '🇰🇷']) {
  assert.deepEqual(validateAdGenerationInput({ ...validInput, description: value, tone: value, promotion: value }), [])
}

// Intl.Segmenter가 없는 런타임을 별도 프로세스로 만들어 fallback 검증을 강제합니다.
const fallbackProbe = spawnSync(process.execPath, ['-e', `
  Object.defineProperty(globalThis.Intl, 'Segmenter', { value: undefined, configurable: true })
  const assert = require('node:assert/strict')
  const { graphemeCounterSource, validateAdGenerationInput } = require('./src/features/advertising/validation.ts')
  const combining = (count) => '가' + '\\u0301'.repeat(count - 1)
  const valid = { featuredName: '붕어빵', description: '', tone: '따뜻하게', promotion: '' }
  assert.equal(graphemeCounterSource(), 'graphemer')
  assert.deepEqual(validateAdGenerationInput({ ...valid, description: combining(10) }), [])
  assert.equal(validateAdGenerationInput({ ...valid, description: combining(11) })[0]?.code, 'frontend_grapheme_too_complex')
  for (const value of ['👨‍👩‍👧‍👦', '👩🏽‍❤️‍💋‍👨🏻', '🇰🇷']) {
    assert.deepEqual(validateAdGenerationInput({ ...valid, description: value, tone: value, promotion: value }), [])
  }
  console.log('fallback validation: passed')
`], {
  cwd: path.resolve(__dirname, '..'),
  encoding: 'utf8',
})
assert.equal(fallbackProbe.status, 0, fallbackProbe.stderr)
assert.match(fallbackProbe.stdout, /fallback validation: passed/)

assert.deepEqual(validateEditableAdOutput({ title: '가'.repeat(12), promoCopy: '나'.repeat(20) }), [])
assert.equal(validateEditableAdOutput({ title: '가'.repeat(13), promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ title: '광고\n제목', promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'not_one_line'), true)
assert.equal(validateEditableAdOutput({ title: '오늘의 메뉴 🐟', promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'emoji_not_allowed'), true)
assert.equal(validateEditableAdOutput({ title: '정상 제목', promoCopy: '가'.repeat(21) }).some((issue) => issue.field === 'promo_copy' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ title: '정상 제목', promoCopy: '한 줄\n두 줄' }).some((issue) => issue.field === 'promo_copy' && issue.code === 'not_one_line'), true)

console.log('ad input validation: passed')
