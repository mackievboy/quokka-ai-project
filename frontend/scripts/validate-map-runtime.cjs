const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const { hasMappablePublicLocation } = require('../src/features/publicRead/mapLocation.ts')
const {
  clampMapSheetHeight,
  cycleMapSheetStage,
  floatingControlBottom,
  resolveMapSheetHeights,
  resolveNextSheetStage,
  stageOnMarkerSelect,
} = require('../src/features/map/bottomSheet.ts')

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
assert.match(source, /selectedPublicStore = useMemo\(\(\) => displayedStores\.find/)
assert.match(source, /지도에 표시 가능한 푸드트럭/)
assert.match(source, /locationSource === 'last-known'/)
assert.match(source, /cameraRequestIdRef/)
assert.match(source, /setCameraTarget\(\{ source: 'store'/)
assert.match(source, /onSubmitEditing={submitSearch}/)
assert.match(source, /const submitSearch = \(\) => \{ addRecentSearch\(search\.draft\); search\.submit\(\) \}/)
assert.match(source, /accessibilityLabel="지역 검색 실행"/)
assert.match(source, /setCameraTarget\(\{ source: 'search'/)
assert.match(source, /gpsRequestIdRef\.current !== requestId/)
assert.match(source, /예시 검색 결과 · 실제 위치 정보가 아닙니다/)
assert.match(source, /지역 검색 API가 준비 중입니다/)
assert.match(source, /PanResponder\.create/)
assert.match(source, /sheetPanResponder\.panHandlers/)
assert.match(source, /nestedScrollEnabled/)
assert.match(source, /stageOnMarkerSelect/)

// Bottom sheet 3-stage math & responsive checks (small phone 560px, standard 720px, foldable 900px)
for (const containerHeight of [480, 560, 720, 900]) {
  const heights = resolveMapSheetHeights(containerHeight)
  assert.ok(heights.minimized >= 82 && heights.minimized <= 104, `minimized height in bounds for ${containerHeight}`)
  assert.ok(heights.minimized < heights.default && heights.default < heights.expanded, `strict 3-stage ordering for ${containerHeight}`)
  assert.equal(clampMapSheetHeight(0, heights), heights.minimized)
  assert.equal(clampMapSheetHeight(2000, heights), heights.expanded)
  assert.equal(resolveNextSheetStage('default', heights.default, 80, 0.2, heights), 'minimized')
  assert.equal(resolveNextSheetStage('default', heights.default, -80, -0.2, heights), 'expanded')
  assert.equal(resolveNextSheetStage('minimized', heights.minimized, -60, -0.6, heights), 'default')
  assert.equal(resolveNextSheetStage('expanded', heights.expanded, 70, 0.7, heights), 'default')
  const floatingDefault = floatingControlBottom(heights.default, containerHeight)
  assert.ok(floatingDefault <= containerHeight - 235 || floatingDefault === 108, 'floating buttons avoid top header overlap')
}
assert.equal(cycleMapSheetStage('minimized'), 'default')
assert.equal(cycleMapSheetStage('default'), 'expanded')
assert.equal(cycleMapSheetStage('expanded'), 'minimized')
assert.equal(stageOnMarkerSelect('minimized'), 'default')
assert.equal(stageOnMarkerSelect('default'), 'default')
assert.equal(stageOnMarkerSelect('expanded'), 'expanded')

console.log('map runtime validation: passed')
