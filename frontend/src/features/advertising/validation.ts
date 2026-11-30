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
  segment: (input: string) => Iterable<unknown>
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

export function countGraphemesWithFallback(value: string) {
  return fallbackSplitter.countGraphemes(value)
}

export function countGraphemes(value: string) {
  if (nativeSegmenter) return Array.from(nativeSegmenter.segment(value)).length
  return countGraphemesWithFallback(value)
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
    pushIfPresent(issues, lengthIssue('today.featured.name', '메뉴 이름', featuredName, LLM_AD_LIMITS.menuName))
    pushIfPresent(issues, emojiIssue('today.featured.name', '메뉴 이름', featuredName))
  }

  if (description) pushIfPresent(issues, lengthIssue('today.featured.description', '메뉴 설명', description, LLM_AD_LIMITS.menuDescription))

  if (!tone) {
    issues.push({ field: 'today.mood', code: 'required', message: '광고 분위기를 선택해 주세요.' })
  } else {
    pushIfPresent(issues, lengthIssue('today.mood', '광고 분위기', tone, LLM_AD_LIMITS.mood))
  }

  if (promotion) pushIfPresent(issues, lengthIssue('today.promotion', '프로모션', promotion, LLM_AD_LIMITS.promotion))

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
