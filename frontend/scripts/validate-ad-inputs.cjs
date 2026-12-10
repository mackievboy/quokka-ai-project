const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const {
  LLM_AD_LIMITS,
  LLM_INPUT_COMPLEXITY_LIMITS,
  countGraphemes,
  countGraphemesWithFallback,
  countInputGraphemesWithinRawLimit,
  countDisplayEmojis,
  hasDisplayEmoji,
  parseHashtagInput,
  validateAdGenerationInput,
  validateEditableAdOutput,
  validateHashtagList,
} = require('../src/features/advertising/validation.ts')
const { createMockEditableAdOutput } = require('../src/features/advertising/mockOutput.ts')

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
  const { countDisplayEmojis, graphemeCounterSource, validateAdGenerationInput, validateEditableAdOutput } = require('./src/features/advertising/validation.ts')
  const combining = (count) => '가' + '\\u0301'.repeat(count - 1)
  const valid = { featuredName: '붕어빵', description: '', tone: '따뜻하게', promotion: '' }
  const validOutput = { title: '정상 제목', promoCopy: '정상 문구', instagramCaption: '가'.repeat(150), hashtags: ['#하나', '#둘', '#셋', '#넷', '#다섯'] }
  assert.equal(graphemeCounterSource(), 'graphemer')
  assert.deepEqual(validateAdGenerationInput({ ...valid, description: combining(10) }), [])
  assert.equal(validateAdGenerationInput({ ...valid, description: combining(11) })[0]?.code, 'frontend_grapheme_too_complex')
  for (const value of ['👨‍👩‍👧‍👦', '👩🏽‍❤️‍💋‍👨🏻', '🇰🇷']) {
    assert.deepEqual(validateAdGenerationInput({ ...valid, description: value, tone: value, promotion: value }), [])
  }
  const complexEmojiCaption = '가'.repeat(147) + '👨‍👩‍👧‍👦👩🏽‍❤️‍💋‍👨🏻🇰🇷'
  assert.equal(countDisplayEmojis(complexEmojiCaption), 3)
  assert.deepEqual(validateEditableAdOutput({ ...validOutput, instagramCaption: complexEmojiCaption }), [])
  console.log('fallback validation: passed')
`], {
  cwd: path.resolve(__dirname, '..'),
  encoding: 'utf8',
})
assert.equal(fallbackProbe.status, 0, fallbackProbe.stderr)
assert.match(fallbackProbe.stdout, /fallback validation: passed/)

// Unicode property escape가 없는 Hermes에서도 모듈이 로드되고 비라틴 태그를 오판하지 않습니다.
const regexFallbackProbe = spawnSync(process.execPath, ['-e', `
  const NativeRegExp = globalThis.RegExp
  function SafeRegExp(pattern, flags) {
    if (String(pattern).includes('\\\\p{')) throw new SyntaxError('Unicode property escapes disabled for test')
    return new NativeRegExp(pattern, flags)
  }
  SafeRegExp.prototype = NativeRegExp.prototype
  globalThis.RegExp = SafeRegExp
  const assert = require('node:assert/strict')
  const { validateHashtagList } = require('./src/features/advertising/validation.ts')
  const uniqueTags = ['#東京', '#大阪', '#하나', '#둘', '#셋']
  assert.equal(validateHashtagList(uniqueTags).some((issue) => issue.code === 'duplicate_tag'), false)
  const duplicates = ['#오늘메뉴', '#오늘-메뉴', '#하나', '#둘', '#셋']
  assert.equal(validateHashtagList(duplicates).some((issue) => issue.code === 'duplicate_tag'), true)
  console.log('regex fallback validation: passed')
`], {
  cwd: path.resolve(__dirname, '..'),
  encoding: 'utf8',
})
assert.equal(regexFallbackProbe.status, 0, regexFallbackProbe.stderr)
assert.match(regexFallbackProbe.stdout, /regex fallback validation: passed/)

const validHashtags = ['#쿼카푸드트럭', '#오늘의메뉴', '#광고시안', '#메뉴소개', '#푸드트럭광고']
const validOutput = {
  title: '가'.repeat(12),
  promoCopy: '나'.repeat(20),
  instagramCaption: '다'.repeat(LLM_AD_LIMITS.instagramCaptionMin),
  hashtags: validHashtags,
}

assert.deepEqual(validateEditableAdOutput(validOutput), [])
assert.equal(validateEditableAdOutput({ ...validOutput, title: '가'.repeat(13) }).some((issue) => issue.field === 'ad_title' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ ...validOutput, title: '광고\n제목' }).some((issue) => issue.field === 'ad_title' && issue.code === 'not_one_line'), true)
assert.equal(validateEditableAdOutput({ ...validOutput, title: '오늘의 메뉴 🐟' }).some((issue) => issue.field === 'ad_title' && issue.code === 'emoji_not_allowed'), true)
assert.equal(validateEditableAdOutput({ ...validOutput, promoCopy: '가'.repeat(21) }).some((issue) => issue.field === 'promo_copy' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ ...validOutput, promoCopy: '한 줄\n두 줄' }).some((issue) => issue.field === 'promo_copy' && issue.code === 'not_one_line'), true)

// 인스타그램 게시글: 150~500 grapheme, 이모지 최대 3개, 본문 해시태그 금지.
for (const [length, expectedCode] of [[149, 'too_short'], [150, null], [500, null], [501, 'too_long']]) {
  const issues = validateEditableAdOutput({ ...validOutput, instagramCaption: '가'.repeat(length) })
  assert.equal(issues.some((issue) => issue.field === 'instagram_caption' && issue.code === expectedCode), expectedCode !== null, `caption ${length}`)
}
assert.equal(hasIssue(validateEditableAdOutput({ ...validOutput, instagramCaption: ' \n\t ' }), 'instagram_caption', 'required'), true)

const captionWithThreeEmoji = `${'가'.repeat(147)}👨‍👩‍👧‍👦👩🏽‍❤️‍💋‍👨🏻🇰🇷`
const captionWithFourEmoji = `${captionWithThreeEmoji}👍🏽`
assert.equal(countGraphemes(captionWithThreeEmoji), 150)
assert.equal(countDisplayEmojis(captionWithThreeEmoji), 3)
assert.equal(countDisplayEmojis(captionWithFourEmoji), 4)
assert.equal(hasIssue(validateEditableAdOutput({ ...validOutput, instagramCaption: captionWithThreeEmoji }), 'instagram_caption', 'too_many_emoji'), false)
assert.equal(hasIssue(validateEditableAdOutput({ ...validOutput, instagramCaption: captionWithFourEmoji }), 'instagram_caption', 'too_many_emoji'), true)
assert.equal(hasIssue(validateEditableAdOutput({ ...validOutput, instagramCaption: `${'가'.repeat(150)} #오늘메뉴` }), 'instagram_caption', 'hashtag_in_caption'), true)

const veryLongCaptionIssues = validateEditableAdOutput({ ...validOutput, instagramCaption: '가'.repeat(100_000) })
assert.equal(hasIssue(veryLongCaptionIssues, 'instagram_caption', 'frontend_raw_input_too_long'), true)
const excessiveCombiningCaption = `${combiningGrapheme(10_001)}${'가'.repeat(149)}`
assert.equal(countGraphemes(excessiveCombiningCaption), 150)
assert.equal(hasIssue(validateEditableAdOutput({ ...validOutput, instagramCaption: excessiveCombiningCaption }), 'instagram_caption', 'frontend_raw_input_too_long'), true)

// 공백 구분 UI는 모든 비어 있지 않은 토큰을 보존하고, 같은 배열을 검증·저장에 사용합니다.
assert.deepEqual(parseHashtagInput('#하나  잘못된태그\n#둘'), ['#하나', '잘못된태그', '#둘'])
assert.equal(hasIssue(validateHashtagList(parseHashtagInput('#하나 잘못된태그 #둘 #셋 #넷')), 'hashtags[1]', 'bad_tag_format'), true)

for (const [count, valid] of [[4, false], [5, true], [10, true], [11, false]]) {
  const tags = Array.from({ length: count }, (_, index) => `#태그${index}`)
  assert.equal(hasIssue(validateHashtagList(tags), 'hashtags', 'tag_count'), !valid, `hashtag count ${count}`)
}

const twentyCharacterTag = `#${'가'.repeat(19)}`
const twentyOneCharacterTag = `#${'가'.repeat(20)}`
assert.equal(countGraphemes(twentyCharacterTag), 20)
assert.equal(countGraphemes(twentyOneCharacterTag), 21)
assert.equal(validateHashtagList([twentyCharacterTag, '#둘', '#셋', '#넷', '#다섯']).some((issue) => issue.field === 'hashtags[0]' && issue.code === 'too_long'), false)
assert.equal(validateHashtagList([twentyOneCharacterTag, '#둘', '#셋', '#넷', '#다섯']).some((issue) => issue.field === 'hashtags[0]' && issue.code === 'too_long'), true)

assert.equal(hasIssue(validateHashtagList(['#오늘메뉴', '#오늘-메뉴', '#셋', '#넷', '#다섯']), 'hashtags', 'duplicate_tag'), true)
assert.equal(hasIssue(validateHashtagList(['오늘메뉴', '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'bad_tag_format'), true)
assert.equal(hasIssue(validateHashtagList(['##오늘메뉴', '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'bad_tag_format'), true)
assert.equal(hasIssue(validateHashtagList(['#', '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'bad_tag_format'), true)
assert.equal(hasIssue(validateHashtagList(['#오늘 메뉴', '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'space_in_tag'), true)
assert.equal(hasIssue(validateHashtagList(['#오늘🐟', '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'emoji_not_allowed'), true)
assert.equal(hasIssue(validateHashtagList([`#${combiningGrapheme(11)}`, '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'frontend_grapheme_too_complex'), true)
assert.equal(hasIssue(validateHashtagList([`#${'가'.repeat(201)}`, '#둘', '#셋', '#넷', '#다섯']), 'hashtags[0]', 'frontend_raw_input_too_long'), true)

// 화면의 Mock 기본값은 새 출력 검증을 모두 통과해야 합니다.
const mockOutput = createMockEditableAdOutput('팥 붕어빵')
assert.deepEqual(validateEditableAdOutput(mockOutput), [])
assert.equal(countGraphemes(mockOutput.instagramCaption) >= LLM_AD_LIMITS.instagramCaptionMin, true)
assert.equal(countGraphemes(mockOutput.instagramCaption) <= LLM_AD_LIMITS.instagramCaptionMax, true)
const hashMenuMockOutput = createMockEditableAdOutput('#팥#붕어빵')
assert.equal(hashMenuMockOutput.instagramCaption.includes('#'), false)
assert.deepEqual(validateEditableAdOutput(hashMenuMockOutput), [])

// QA: 메뉴 이름 반영, 긴 이름/결합 문자에서도 저장 검증 유지.
const hotteokMock = createMockEditableAdOutput('호떡')
assert.equal(hotteokMock.title, '호떡')
assert.match(hotteokMock.promoCopy, /호떡/)
for (const menu of ['가'.repeat(12), '가'.repeat(20), combiningGrapheme(10).repeat(20), '#팥#붕어빵']) {
  assert.deepEqual(validateEditableAdOutput(createMockEditableAdOutput(menu)), [])
}
const creatorSource = fs.readFileSync(path.resolve(__dirname, '../src/pages/owner/AdCreatorScreen.tsx'), 'utf8')
assert.doesNotMatch(creatorSource, /const menus =|setSelectedMenu|chooseMenu/)
assert.match(creatorSource, /const \[name, setName\] = useState\(''\)/)
assert.match(creatorSource, /const \[price, setPrice\] = useState\(''\)/)
assert.match(creatorSource, /const \[description, setDescription\] = useState\(''\)/)
assert.match(creatorSource, /version !== photoSelectionVersion.current/)

// 결과 화면은 검증 실패 시 저장을 즉시 중단하고, 검증한 배열을 그대로 저장합니다.
const resultScreenSource = fs.readFileSync(path.resolve(__dirname, '../src/pages/owner/AdResultScreen.tsx'), 'utf8')
assert.match(resultScreenSource, /if \(outputIssues\.length(?: \|\| saveLockRef\.current)?\) return/)
assert.match(resultScreenSource, /saveLockRef\.current = true/)
assert.match(resultScreenSource, /hashtags: parsedHashtags/)
assert.match(resultScreenSource, /disabled=\{saveState === 'saving' \|\| outputIssues\.length > 0\}/)

console.log('ad input validation: passed')
