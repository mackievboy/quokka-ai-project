import emojiRegex from 'emoji-regex'
import Graphemer from 'graphemer'

export const LLM_AD_LIMITS = {
  storeIntro: 50,
  menuName: 20,
  menuDescription: 100,
  mood: 20,
  promotion: 100,
  adTitle: 12,
  promoCopy: 20,
  instagramCaptionMin: 150,
  instagramCaptionMax: 500,
  instagramCaptionEmojiMax: 3,
  hashtagsMin: 5,
  hashtagsMax: 10,
  hashtagMax: 20,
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
  instagramCaption: string
  hashtags: readonly string[]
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

function createNonWordPattern(): RegExp | null {
  try {
    return new RegExp('[^\\p{L}\\p{N}]+', 'gu')
  } catch {
    return null
  }
}

const nonWordPattern = createNonWordPattern()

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

export function countDisplayEmojis(value: string) {
  let count = 0
  for (const grapheme of iterateGraphemes(value)) {
    if (hasDisplayEmoji(grapheme)) count += 1
  }
  return count
}

/**
 * 화면의 공백 구분 입력을 서버에 저장할 배열로 바꿉니다.
 * 비어 있지 않은 모든 토큰을 그대로 보존하며, 형식 검증은 별도로 수행합니다.
 */
export function parseHashtagInput(value: string): string[] {
  const trimmed = value.trim()
  return trimmed ? trimmed.split(/\s+/u) : []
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
function textComplexityIssue(field: string, label: string, value: string, visibleLimit: number): ValidationIssue | null {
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
  const complexity = textComplexityIssue(field, label, value, limit)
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

function normalizeHashtagForDuplicateCheck(value: string) {
  const normalized = value.normalize('NFC')
  if (nonWordPattern) return normalized.replace(nonWordPattern, '').toLocaleLowerCase('ko-KR')

  // Unicode property escape가 없는 Hermes에서도 비라틴 문자 자체를 지워
  // 서로 다른 태그를 빈 문자열 중복으로 오판하지 않도록 최소 구두점만 제거합니다.
  return normalized.replace(/[#\s\-_.!,?()[\]{}'"`~:;\\/]+/g, '').toLowerCase()
}

export function validateHashtagList(hashtags: readonly string[]): ValidationIssue[] {
  const issues: ValidationIssue[] = []

  if (hashtags.length < LLM_AD_LIMITS.hashtagsMin || hashtags.length > LLM_AD_LIMITS.hashtagsMax) {
    issues.push({
      field: 'hashtags',
      code: 'tag_count',
      message: `해시태그는 ${LLM_AD_LIMITS.hashtagsMin}~${LLM_AD_LIMITS.hashtagsMax}개 입력해 주세요. 현재 ${hashtags.length}개입니다.`,
    })
  }

  const normalizedTags: string[] = []
  hashtags.forEach((tag, index) => {
    const field = `hashtags[${index}]`
    const hashCount = [...tag].filter((character) => character === '#').length
    if (!tag.startsWith('#') || hashCount !== 1 || countGraphemes(tag) < 2) {
      issues.push({
        field,
        code: 'bad_tag_format',
        message: `해시태그는 #으로 시작하는 태그 하나여야 합니다: ${tag || '(빈 태그)'}`,
      })
    }
    if (/\s/u.test(tag)) {
      issues.push({ field, code: 'space_in_tag', message: `해시태그에는 공백을 사용할 수 없습니다: ${tag}` })
    }
    const complexity = textComplexityIssue(field, '해시태그', tag, LLM_AD_LIMITS.hashtagMax)
    if (complexity) {
      issues.push(complexity)
      normalizedTags.push(`__invalid_hashtag_${index}`)
    } else {
      pushIfPresent(issues, lengthIssue(field, '해시태그', tag, LLM_AD_LIMITS.hashtagMax))
      pushIfPresent(issues, emojiIssue(field, '해시태그', tag))
      normalizedTags.push(normalizeHashtagForDuplicateCheck(tag))
    }
  })

  if (new Set(normalizedTags).size !== normalizedTags.length) {
    issues.push({ field: 'hashtags', code: 'duplicate_tag', message: '같은 해시태그가 반복됩니다.' })
  }

  return issues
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
  const instagramCaption = output.instagramCaption.trim()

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

  if (!instagramCaption) {
    issues.push({ field: 'instagram_caption', code: 'required', message: '인스타그램 게시글을 입력해 주세요.' })
  } else {
    const complexity = textComplexityIssue('instagram_caption', '인스타그램 게시글', instagramCaption, LLM_AD_LIMITS.instagramCaptionMax)
    if (complexity) {
      issues.push(complexity)
    } else {
      const captionLength = countGraphemes(instagramCaption)
      if (captionLength < LLM_AD_LIMITS.instagramCaptionMin) {
        issues.push({
          field: 'instagram_caption',
          code: 'too_short',
          message: `인스타그램 게시글은 최소 ${LLM_AD_LIMITS.instagramCaptionMin}자입니다. 현재 ${captionLength}자입니다.`,
        })
      } else if (captionLength > LLM_AD_LIMITS.instagramCaptionMax) {
        issues.push({
          field: 'instagram_caption',
          code: 'too_long',
          message: `인스타그램 게시글은 최대 ${LLM_AD_LIMITS.instagramCaptionMax}자입니다. 현재 ${captionLength}자입니다.`,
        })
      }

      const emojiCount = countDisplayEmojis(instagramCaption)
      if (emojiCount > LLM_AD_LIMITS.instagramCaptionEmojiMax) {
        issues.push({
          field: 'instagram_caption',
          code: 'too_many_emoji',
          message: `인스타그램 게시글의 이모지는 최대 ${LLM_AD_LIMITS.instagramCaptionEmojiMax}개입니다. 현재 ${emojiCount}개입니다.`,
        })
      }
    }
    if (instagramCaption.includes('#')) {
      issues.push({
        field: 'instagram_caption',
        code: 'hashtag_in_caption',
        message: '게시글 본문에는 해시태그를 넣지 말고 아래 해시태그 칸에 입력해 주세요.',
      })
    }
  }

  issues.push(...validateHashtagList(output.hashtags))

  return issues
}
