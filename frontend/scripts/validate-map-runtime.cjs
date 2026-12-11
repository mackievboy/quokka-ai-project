const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const { hasMappablePublicLocation } = require('../src/features/publicRead/mapLocation.ts')

const base = {
  id: '00000000-0000-4000-8000-000000000001',
  name: '테스트 매장',
  category: { code: 'snack', name: '분식' },
  imageUrl: null,
  isOpen: null,
  distanceM: null,
}

assert.equal(hasMappablePublicLocation({ ...base, displayLocation: null }), false)
assert.equal(hasMappablePublicLocation({ ...base, displayLocation: { source: 'base-region', region: null, placeName: null, latitude: null, longitude: null } }), false)
assert.equal(hasMappablePublicLocation({ ...base, displayLocation: { source: 'current-session', region: null, placeName: null, latitude: 37.5, longitude: null } }), false)
assert.equal(hasMappablePublicLocation({ ...base, displayLocation: { source: 'current-session', region: null, placeName: null, latitude: 0, longitude: 0 } }), true)
assert.equal(hasMappablePublicLocation({ ...base, displayLocation: { source: 'current-session', region: null, placeName: null, latitude: 37.5, longitude: 127.0 } }), true)

const stores = [
  { ...base, id: 'missing', displayLocation: null },
  { ...base, id: 'zero', displayLocation: { source: 'current-session', region: null, placeName: null, latitude: 0, longitude: 0 } },
]
assert.deepEqual(stores.filter(hasMappablePublicLocation).map((store) => store.id), ['zero'])

const source = fs.readFileSync(path.join(__dirname, '..', 'src', 'pages', 'customer', 'CustomerMapScreen.tsx'), 'utf8')
assert.match(source, /selectedPublicStore = useMemo\(\(\) => mappableStores\.find/)
assert.match(source, /지도에 표시 가능한 푸드트럭/)
assert.match(source, /locationSource === 'last-known'/)
assert.match(source, /cameraRequestIdRef/)
assert.match(source, /setCameraTarget\(\{ source: 'store'/)
assert.match(source, /setRegionSearchMessage\('입력한 지역명은 검색 조건으로 적용되지 않았습니다\./)

console.log('map runtime validation: passed')
