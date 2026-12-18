export type AdLibraryFilter = 'all' | 'active' | 'archived'
export type AdLibrarySort = 'newest' | 'oldest'

export interface AdLibraryItem {
  id: string
  featuredName: string
  title: string
  promoCopy: string
  instagramCaption: string
  hashtags: string[]
  createdAt: string
  status: 'draft' | 'saved'
  archived?: boolean
}

export function buildDuplicatedAdTitle(title: string, maxLength = 12): string {
  const clean = title.trim() || '광고 초안'
  const suffix = ' 복제'
  const chars = Array.from(clean)
  const suffixChars = Array.from(suffix)
  if (chars.length + suffixChars.length <= maxLength) return `${clean}${suffix}`
  const keep = Math.max(1, maxLength - suffixChars.length)
  return `${chars.slice(0, keep).join('').trimEnd()}${suffix}`
}

export function createDuplicatedAdRecord<T extends AdLibraryItem>(
  source: T,
  id: string,
  createdAt: string,
): T {
  return {
    ...source,
    id,
    title: buildDuplicatedAdTitle(source.title),
    hashtags: [...source.hashtags],
    createdAt,
    status: 'draft',
    archived: false,
  }
}

export function filterAndSortAds<T extends AdLibraryItem>(
  items: readonly T[],
  options: { query: string; filter: AdLibraryFilter; sort: AdLibrarySort },
): T[] {
  const needle = options.query.trim().toLocaleLowerCase()
  return items
    .filter((item) => {
      const isArchived = item.archived === true
      if (options.filter === 'active' && isArchived) return false
      if (options.filter === 'archived' && !isArchived) return false
      if (!needle) return true
      const haystack = `${item.title} ${item.featuredName} ${item.promoCopy} ${item.instagramCaption} ${item.hashtags.join(' ')}`.toLocaleLowerCase()
      return haystack.includes(needle)
    })
    .sort((a, b) => {
      const comparison = a.createdAt.localeCompare(b.createdAt)
      if (comparison !== 0) return options.sort === 'newest' ? -comparison : comparison
      return options.sort === 'newest' ? b.id.localeCompare(a.id) : a.id.localeCompare(b.id)
    })
}
