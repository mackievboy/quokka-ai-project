const assert = require('node:assert/strict')

const {
  LLM_AD_LIMITS,
  countGraphemes,
  countGraphemesWithFallback,
  hasDisplayEmoji,
  validateAdGenerationInput,
  validateEditableAdOutput,
} = require('../src/features/advertising/validation.ts')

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

assert.deepEqual(validateEditableAdOutput({ title: '가'.repeat(12), promoCopy: '나'.repeat(20) }), [])
assert.equal(validateEditableAdOutput({ title: '가'.repeat(13), promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ title: '광고\n제목', promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'not_one_line'), true)
assert.equal(validateEditableAdOutput({ title: '오늘의 메뉴 🐟', promoCopy: '정상 문구' }).some((issue) => issue.field === 'ad_title' && issue.code === 'emoji_not_allowed'), true)
assert.equal(validateEditableAdOutput({ title: '정상 제목', promoCopy: '가'.repeat(21) }).some((issue) => issue.field === 'promo_copy' && issue.code === 'too_long'), true)
assert.equal(validateEditableAdOutput({ title: '정상 제목', promoCopy: '한 줄\n두 줄' }).some((issue) => issue.field === 'promo_copy' && issue.code === 'not_one_line'), true)

console.log('ad input validation: passed')
