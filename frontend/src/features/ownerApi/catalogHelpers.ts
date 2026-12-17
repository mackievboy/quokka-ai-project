import {
  listPublicCategories,
  listPublicRegions,
  type PublicCategoryItem,
  type PublicRegionItem,
} from '../../api/ownerManagement'

const MAX_CATALOG_PAGES = 10
const CATALOG_PAGE_LIMIT = 100

/**
 * Standard app category display order aligned with CustomerHomeScreen / CustomerSearchScreen.
 * Only used for ordering real Backend categories; never fabricates codes.
 */
const PREFERRED_CATEGORY_ORDER = ['한식', '분식', '디저트', '음료'] as const

/**
 * Filters out development fixture rows (e.g. supabase/seed.sql `fixture-*` / `가상 *`)
 * so internal test placeholders are never presented as real user choices.
 */
export function isFixtureCatalogItem(item: { code: string; name: string }): boolean {
  const code = item.code.trim().toLowerCase()
  const name = item.name.trim()
  return code.startsWith('fixture-') || code.startsWith('virtual-') || name.startsWith('가상')
}

export function filterRealCategories(items: readonly PublicCategoryItem[]): PublicCategoryItem[] {
  const real = items.filter(item => !isFixtureCatalogItem(item))
  return [...real].sort((a, b) => {
    const idxA = PREFERRED_CATEGORY_ORDER.indexOf(a.name as (typeof PREFERRED_CATEGORY_ORDER)[number])
    const idxB = PREFERRED_CATEGORY_ORDER.indexOf(b.name as (typeof PREFERRED_CATEGORY_ORDER)[number])
    if (idxA !== -1 && idxB !== -1) return idxA - idxB
    if (idxA !== -1) return -1
    if (idxB !== -1) return 1
    return a.name.localeCompare(b.name, 'ko-KR')
  })
}

export function filterRealRegions(items: readonly PublicRegionItem[]): PublicRegionItem[] {
  return items.filter(item => !isFixtureCatalogItem(item))
}

export interface ResolvedRegionSelection {
  sidoCode: string
  sigunguCode: string
  sidoName: string | null
  sigunguName: string | null
  displayLabel: string | null
  isFixture: boolean
}

export function resolveRegionSelection(
  allRegions: readonly PublicRegionItem[],
  regionCode: string | null | undefined,
): ResolvedRegionSelection {
  if (!regionCode) {
    return { sidoCode: '', sigunguCode: '', sidoName: null, sigunguName: null, displayLabel: null, isFixture: false }
  }
  const found = allRegions.find(r => r.code === regionCode)
  if (!found) {
    return { sidoCode: '', sigunguCode: '', sidoName: null, sigunguName: null, displayLabel: null, isFixture: false }
  }
  if (isFixtureCatalogItem(found)) {
    return { sidoCode: '', sigunguCode: '', sidoName: null, sigunguName: null, displayLabel: null, isFixture: true }
  }
  if (found.level === 'sido') {
    return {
      sidoCode: found.code,
      sigunguCode: '',
      sidoName: found.name,
      sigunguName: null,
      displayLabel: found.name,
      isFixture: false,
    }
  }
  const parent = found.parentCode ? allRegions.find(r => r.code === found.parentCode) : null
  const parentName = parent && !isFixtureCatalogItem(parent) ? parent.name : null
  const displayLabel = parentName && !found.name.startsWith(parentName)
    ? `${parentName} ${found.name}`
    : found.name
  return {
    sidoCode: parent && !isFixtureCatalogItem(parent) ? parent.code : '',
    sigunguCode: found.code,
    sidoName: parentName,
    sigunguName: found.name,
    displayLabel,
    isFixture: false,
  }
}

export async function fetchAllPublicCategories(signal?: AbortSignal): Promise<PublicCategoryItem[]> {
  const items: PublicCategoryItem[] = []
  const seen = new Set<string>()
  let after: string | undefined
  for (let pageIndex = 0; pageIndex < MAX_CATALOG_PAGES; pageIndex += 1) {
    const page = await listPublicCategories({ limit: CATALOG_PAGE_LIMIT, after, signal })
    for (const item of page.items) {
      if (!seen.has(item.code)) {
        seen.add(item.code)
        items.push(item)
      }
    }
    if (!page.nextAfter) break
    after = page.nextAfter
  }
  return items
}

export async function fetchAllPublicRegions(signal?: AbortSignal): Promise<PublicRegionItem[]> {
  const items: PublicRegionItem[] = []
  const seen = new Set<string>()
  let after: string | undefined
  for (let pageIndex = 0; pageIndex < MAX_CATALOG_PAGES; pageIndex += 1) {
    const page = await listPublicRegions({ limit: CATALOG_PAGE_LIMIT, after, signal })
    for (const item of page.items) {
      if (!seen.has(item.code)) {
        seen.add(item.code)
        items.push(item)
      }
    }
    if (!page.nextAfter) break
    after = page.nextAfter
  }
  return items
}
