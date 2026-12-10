/** Normalize common spellings without inventing products or store matches. */
export function normalizeCustomerSearch(value: string): string {
  return value.normalize('NFKC').toLowerCase().replace(/\s+/g, '')
    .replace(/다코야끼|다코야키|타코야끼/g, '타코야키')
    .replace(/떡복기|떡뽁이/g, '떡볶이')
    .replace(/오뎅/g, '어묵')
    .replace(/라테/g, '라떼')
    .replace(/핫초코|핫초콜릿/g, '핫코코아')
    .replace(/소세지/g, '소시지')
    .replace(/10원빵/g, '십원빵')
}
