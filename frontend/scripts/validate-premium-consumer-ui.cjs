const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.resolve(__dirname, '..')
const read = (relativePath) => fs.readFileSync(path.join(root, relativePath), 'utf8')

const screens = [
  'src/pages/customer/CustomerHomeScreen.tsx',
  'src/pages/customer/CustomerSearchScreen.tsx',
  'src/pages/customer/CustomerMapScreen.tsx',
  'src/pages/customer/TruckDetailScreen.tsx',
  'src/pages/customer/CustomerFavoritesScreen.tsx',
  'src/pages/customer/CustomerProfileScreen.tsx',
]

for (const screen of screens) {
  const source = read(screen)
  assert.match(source, /premiumColors/, `${screen} should use the premium token set`)
  assert.doesNotMatch(source, /heroEmoji|bannerEmoji|menuEmoji/, `${screen} should not use decorative emoji imagery`)
}

const home = read(screens[0])
assert.match(home, /trukuAssets\.standard\.fullbody/, 'home should render official normal Truku')
assert.match(home, /trukuAssets\.christmas\.fullbody/, 'Christmas needs the actual Santa Truku')
assert.match(home, /quokka-foodtruck-hero\.png/, 'home should show the virtual food truck image')
assert.match(home, /trukuDiscoverGrid/, 'Truku should animate the middle of the home')
const visibleHero = home.slice(home.indexOf('      <View style={[styles.hero'), home.indexOf('      <Pressable\n        accessibilityRole="button"\n        accessibilityLabel="음식 메뉴 푸드트럭 검색"'))
assert.doesNotMatch(visibleHero, /heroCircle|heroSun|heroCurve/, 'the rejected hero circles must stay removed')
assert.match(home, /premiumPhotography\.truck/, 'home should retain photo-led virtual food-truck cards')
assert.match(home, /MOCK/, 'home must label the demo data boundary')
assert.match(home, /useSeasonalTheme/, 'home should support the optional holiday visual mode')
assert.match(home, /toggleSeason/, 'home should expose an explicit season toggle')

const seasonal = read('src/features/seasonal/SeasonalTheme.tsx')
assert.match(seasonal, /useState<Season>\('default'\)/, 'the default appearance must remain the nonseasonal brand')
const appScreen = read('src/components/AppScreen.tsx')
assert.match(appScreen, /HOLIDAY EDITION/, 'shared screens should react to the seasonal treatment')

const detail = read(screens[3])
assert.match(detail, /Backend 연동 후 실제 일정이 표시됩니다/, 'detail must not invent operating schedules')
assert.match(detail, /사진은 Mock 시안입니다/, 'detail must label the photo fixture')

const navigation = read('App.tsx')
for (const route of ['CustomerHome', 'CustomerMap', 'CustomerSearchTab', 'CustomerFavorites', 'CustomerProfile']) {
  assert.match(navigation, new RegExp(`name="${route}"`), `consumer navigation should include ${route}`)
}

for (const asset of ['night-food-truck.jpg', 'night-food-truck-hero.jpg', 'night-street-food.jpg', 'night-street-food-crop.jpg', 'pastry-dark.jpg', 'coffee-pastry.jpg', 'pastry-closeup.jpg', 'takoyaki.jpg', 'coffee-closeup.jpg', 'ATTRIBUTION.md']) {
  assert.ok(fs.existsSync(path.join(root, 'src/assets/premium', asset)), `missing premium asset: ${asset}`)
}

console.log('Premium consumer UI regression checks passed.')
