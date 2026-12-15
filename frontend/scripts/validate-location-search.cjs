const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createLocationSearchGuard, hasValidLocationCoordinates, parseLocationSearchPage, searchMockLocations, validateLocationSearchQuery, LOCATION_SEARCH_PAGE_SIZE } = require('../src/features/map/locationSearch.ts')

async function main() {
  const first = await searchMockLocations('서울', 'keyword', 1, new AbortController().signal)
  assert.equal(LOCATION_SEARCH_PAGE_SIZE, 10)
  assert.equal(first.items.length, 10)
  assert.equal(first.next_page, 2)
  const second = await searchMockLocations('서울', 'address', first.next_page, new AbortController().signal)
  assert.equal(second.items.length, 2)
  assert.equal(second.next_page, null)
  const empty = await searchMockLocations('없는동네', 'keyword', 1, new AbortController().signal)
  assert.deepEqual(empty, { items: [], next_page: null })
  assert.equal((await searchMockLocations('서울숲', 'keyword', 1, new AbortController().signal)).items.length, 1)
  assert.equal((await searchMockLocations('서울숲', 'address', 1, new AbortController().signal)).items.length, 0)
  assert.equal(hasValidLocationCoordinates({ latitude: 91, longitude: 127 }), false)
  assert.equal(hasValidLocationCoordinates({ latitude: 37, longitude: Infinity }), false)
  assert.equal(hasValidLocationCoordinates({ name: '성수', address: '서울 성동구', latitude: 37, longitude: 127 }), true)
  assert.equal(validateLocationSearchQuery('  성수동  ').query, '성수동')
  assert.equal(validateLocationSearchQuery('  성수동  ').error, null)
  assert.ok(validateLocationSearchQuery('  ').error)
  assert.equal(validateLocationSearchQuery('😀'.repeat(100)).error, null)
  assert.ok(validateLocationSearchQuery('😀'.repeat(101)).error)
  assert.ok(validateLocationSearchQuery('가'.repeat(101)).error)
  assert.ok(validateLocationSearchQuery('성수\n동').error)
  assert.ok(validateLocationSearchQuery('\ud800').error)
  assert.deepEqual(parseLocationSearchPage({ items: [], next_page: null }, 1), { items: [], next_page: null })
  assert.equal(parseLocationSearchPage(first, 1).items.length, 10)
  const validItem = first.items[0]
  for (const invalid of [
    { items: [validItem], next_page: undefined },
    { items: [validItem], next_page: 1 },
    { items: [], next_page: 2 },
    { items: Array(11).fill(validItem), next_page: null },
    { items: [{ ...validItem, latitude: '37.5' }], next_page: null },
    { items: [{ ...validItem, longitude: 181 }], next_page: null },
    { items: [{ ...validItem, name: '가'.repeat(201) }], next_page: null },
    { items: [{ ...validItem, name: '가\u202e' }], next_page: null },
    { items: [{ ...validItem, address: '가\n나' }], next_page: null },
  ]) assert.throws(() => parseLocationSearchPage(invalid, 1), /invalid-location-page/)

  const guard = createLocationSearchGuard()
  const oldRequest = guard.start()
  const nextRequest = guard.start()
  assert.equal(oldRequest.signal.aborted, true)
  assert.equal(oldRequest.isCurrent(), false)
  assert.equal(nextRequest.isCurrent(), true)
  guard.cancel()
  assert.equal(nextRequest.signal.aborted, true)
  assert.equal(nextRequest.isCurrent(), false)
  const cancelled = new AbortController()
  const pending = searchMockLocations('성수', 'keyword', 1, cancelled.signal)
  cancelled.abort()
  await assert.rejects(pending, /cancelled/)

  const hook = fs.readFileSync(path.join(__dirname, '..', 'src/features/map/useLocationSearch.ts'), 'utf8')
  assert.match(hook, /if \(error\) \{ setStatus\('invalid'\); return \}/)
  assert.match(hook, /if \(backendMode\) \{ setStatus\('unavailable'\); return \}/)
  assert.match(hook, /if \(!request\.isCurrent\(\)\) return/)
  assert.match(hook, /setFailedPage\(page\)/)
  const screen = fs.readFileSync(path.join(__dirname, '..', 'src/pages/customer/CustomerMapScreen.tsx'), 'utf8')
  assert.match(screen, /gpsRequestIdRef\.current \+= 1/)
  assert.match(screen, /cameraRequestIdRef\.current \+= 1/)
  assert.match(screen, /if \(gpsRequestIdRef\.current !== requestId\) return/)
  console.log('location search validation: passed')
}
main().catch((error) => { console.error(error); process.exitCode = 1 })
