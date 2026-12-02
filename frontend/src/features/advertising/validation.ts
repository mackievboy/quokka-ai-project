import emojiRegex from 'emoji-regex'
import Graphemer from 'graphemer'

export const LLM_AD_LIMITS = {
  menuName: 20,
  menuDescription: 100,
  mood: 20,
  promotion: 100,
  adTitle: 12,
  promoCopy: 20,
} as const

export const LLM_INPUT_COMPLEXITY_LIMITS = {
  rawCodepointsPerVisibleCharacter: 10,
  codepointsPerGrapheme: 10,
} as const

export interface ValidationIssue {
  field: string
  code: string
  message: string
}

export interface AdGenerationInput {
  featuredName: string
  description: string
  tone: string
  promotion: string
}

export interface EditableAdOutput {
  title: string
  promoCopy: string
}

interface GraphemeSegmenter {
  segment: (input: string) => Iterable<{ segment: string }>
}

interface GraphemeSegmenterConstructor {
  new (locales?: string | string[], options?: { granularity: 'grapheme' }): GraphemeSegmenter
}

// Metro와 Node 24의 CommonJS default import 해석 차이를 모두 처리합니다.
const GraphemerConstructor = (Graphemer as unknown as { default?: typeof Graphemer }).default ?? Graphemer
const createEmojiRegex = (emojiRegex as unknown as { default?: typeof emojiRegex }).default ?? emojiRegex
const fallbackSplitter = new GraphemerConstructor()

function createDisplayEmojiPattern(): RegExp | null {
  try {
    return new RegExp('\\p{Emoji_Presentation}|\\p{Extended_Pictographic}\\uFE0F|\\p{Regional_Indicator}|\\u20E3', 'u')
  } catch {
    return null
  }
}

const displayEmojiPattern = createDisplayEmojiPattern()

function createNativeSegmenter(): GraphemeSegmenter | null {
  try {
    const intl = globalThis.Intl as typeof Intl & { Segmenter?: GraphemeSegmenterConstructor }
    return intl?.Segmenter ? new intl.Segmenter('ko', { granularity: 'grapheme' }) : null
  } catch {
    return null
  }
}

const nativeSegmenter = createNativeSegmenter()

function* iterateGraphemes(value: string): Iterable<string> {
  if (nativeSegmenter) {
    for (const item of nativeSegmenter.segment(value)) yield item.segment
    return
  }
  yield* fallbackSplitter.iterateGraphemes(value)
}

function hasMoreThanCodepoints(value: string, limit: number) {
  let count = 0
  for (const _codepoint of value) {
    count += 1
    if (count > limit) return true
  }
  return false
}

export function countGraphemesWithFallback(value: string) {
  return fallbackSplitter.countGraphemes(value)
}

export function countGraphemes(value: string) {
  let count = 0
  for (const _grapheme of iterateGraphemes(value)) count += 1
  return count
}

export function countInputGraphemesWithinRawLimit(value: string, visibleLimit: number) {
  const normalized = value.trim()
  const rawLimit = visibleLimit * LLM_INPUT_COMPLEXITY_LIMITS.rawCodepointsPerVisibleCharacter
  return hasMoreThanCodepoints(normalized, rawLimit) ? null : countGraphemes(normalized)
}

export function graphemeCounterSource() {
  return nativeSegmenter ? 'intl-segmenter' : 'graphemer'
}

/**
 * LLM의 Emoji_Presentation / Extended_Pictographic+VS16 / 국기 / 키캡 규칙과
 * 동일한 사용자 체감을 유지합니다. 텍스트형 ©, ™, ★, ❤는 허용합니다.
 */
export function hasDisplayEmoji(value: string) {
  return displayEmojiPattern?.test(value) ?? createEmojiRegex().test(value)
}

function lengthIssue(field: string, label: string, value: string, limit: number): ValidationIssue | null {
  const count = countGraphemes(value)
  return count > limit
    ? { field, code: 'too_long', message: `${label}은 최대 ${limit}자입니다. 현재 ${count}자입니다.` }
    : null
}

/**
 * PR #14 LLM 입력 방어 규칙과 맞춘 프론트 로컬 검증입니다.
 * 아래 code 값은 Backend Issue.code 공식 계약이 아니라 클라이언트 내부 식별자입니다.
 */
function inputComplexityIssue(field: string, label: string, value: string, visibleLimit: number): ValidationIssue | null {
  const rawLimit = visibleLimit * LLM_INPUT_COMPLEXITY_LIMITS.rawCodepointsPerVisibleCharacter
  // 전체 grapheme 분할 전에 최대치+1까지만 순회하여 과도하게 긴 원문을 빠르게 거부합니다.
  if (hasMoreThanCodepoints(value, rawLimit)) {
    return {
      field,
      code: 'frontend_raw_input_too_long',
      message: `${label}의 원문이 너무 깁니다. 최대 ${rawLimit}코드포인트까지 입력해 주세요.`,
    }
  }
  for (const grapheme of iterateGraphemes(value)) {
    if (hasMoreThanCodepoints(grapheme, LLM_INPUT_COMPLEXITY_LIMITS.codepointsPerGrapheme)) {
      return {
        field,
        code: 'frontend_grapheme_too_complex',
        message: `${label}의 한 글자를 구성하는 문자가 너무 많습니다. 화면 글자 하나당 최대 ${LLM_INPUT_COMPLEXITY_LIMITS.codepointsPerGrapheme}코드포인트까지 허용합니다.`,
      }
    }
  }
  return null
}

function pushInputTextIssues(
  issues: ValidationIssue[],
  field: string,
  label: string,
  value: string,
  limit: number,
  emojiAllowed = true,
) {
  const complexity = inputComplexityIssue(field, label, value, limit)
  if (complexity) {
    issues.push(complexity)
    return
  }
  pushIfPresent(issues, lengthIssue(field, label, value, limit))
  if (!emojiAllowed) pushIfPresent(issues, emojiIssue(field, label, value))
}

function emojiIssue(field: string, label: string, value: string): ValidationIssue | null {
  return hasDisplayEmoji(value)
    ? { field, code: 'emoji_not_allowed', message: `${label}에는 이모지를 사용할 수 없습니다.` }
    : null
}

function oneLineIssue(field: string, label: string, value: string): ValidationIssue | null {
  return /[\r\n\u2028\u2029]/u.test(value)
    ? { field, code: 'not_one_line', message: `${label}는 한 줄로 입력해 주세요.` }
    : null
}

function pushIfPresent(issues: ValidationIssue[], issue: ValidationIssue | null) {
  if (issue) issues.push(issue)
}

export function validateAdGenerationInput(input: AdGenerationInput): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  const featuredName = input.featuredName.trim()
  const description = input.description.trim()
  const tone = input.tone.trim()
  const promotion = input.promotion.trim()

  if (!featuredName) {
    issues.push({ field: 'today.featured.name', code: 'required', message: '광고할 메뉴 이름을 입력해 주세요.' })
  } else {
    pushInputTextIssues(issues, 'today.featured.name', '메뉴 이름', featuredName, LLM_AD_LIMITS.menuName, false)
  }

  if (description) pushInputTextIssues(issues, 'today.featured.description', '메뉴 설명', description, LLM_AD_LIMITS.menuDescription)

  if (!tone) {
    issues.push({ field: 'today.mood', code: 'required', message: '광고 분위기를 선택해 주세요.' })
  } else {
    pushInputTextIssues(issues, 'today.mood', '광고 분위기', tone, LLM_AD_LIMITS.mood)
  }

  if (promotion) pushInputTextIssues(issues, 'today.promotion', '프로모션', promotion, LLM_AD_LIMITS.promotion)

  return issues
}

export function validateEditableAdOutput(output: EditableAdOutput): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  const title = output.title.trim()
  const promoCopy = output.promoCopy.trim()

  if (!title) {
    issues.push({ field: 'ad_title', code: 'required', message: '광고 제목을 입력해 주세요.' })
  } else {
    pushIfPresent(issues, lengthIssue('ad_title', '광고 제목', title, LLM_AD_LIMITS.adTitle))
    pushIfPresent(issues, oneLineIssue('ad_title', '광고 제목', title))
    pushIfPresent(issues, emojiIssue('ad_title', '광고 제목', title))
  }

  if (!promoCopy) {
    issues.push({ field: 'promo_copy', code: 'required', message: '홍보 문구를 입력해 주세요.' })
  } else {
    pushIfPresent(issues, lengthIssue('promo_copy', '홍보 문구', promoCopy, LLM_AD_LIMITS.promoCopy))
    pushIfPresent(issues, oneLineIssue('promo_copy', '홍보 문구', promoCopy))
    pushIfPresent(issues, emojiIssue('promo_copy', '홍보 문구', promoCopy))
  }

  return issues
}
