import Graphemer from 'graphemer'
import { countGraphemes } from '../advertising/validation.ts'

export const STORE_DESCRIPTION_MAX_LENGTH = 50

const GraphemerConstructor = (Graphemer as unknown as { default?: typeof Graphemer }).default ?? Graphemer
const fallbackSplitter = new GraphemerConstructor()

export function normalizeStoreDescription(value: string) {
  return value.trim()
}

export function countStoreDescriptionCharacters(value: string) {
  return countGraphemes(normalizeStoreDescription(value))
}

export function truncateStoreDescription(value: string) {
  return fallbackSplitter.splitGraphemes(value).slice(0, STORE_DESCRIPTION_MAX_LENGTH).join('')
}

export function validateStoreDescription(value: string) {
  const length = countStoreDescriptionCharacters(value)
  return length > STORE_DESCRIPTION_MAX_LENGTH
    ? `가게 한 줄 소개는 최대 ${STORE_DESCRIPTION_MAX_LENGTH}자입니다.`
    : null
}
