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
assert.match(home, /trukuAssets\.standard\.fullbody/, 'home should use the official Truku hero')
assert.match(home, /premiumPhotography\.truck\(/, 'home should show approved food photography in truck cards')
assert.match(home, /MOCK/, 'home must label fixture media and data')
assert.match(home, /실제 위치와 영업 여부를 의미하지 않아/, 'home must distinguish demo location and opening status')

const detail = read(screens[3])
assert.match(detail, /Backend 연동 후 실제 일정이 표시됩니다/, 'detail must not invent operating schedules')
assert.match(detail, /MOCK PHOTO/, 'detail must label the photo fixture')

const navigation = read('App.tsx')
for (const route of ['CustomerHome', 'CustomerMap', 'CustomerSearchTab', 'CustomerFavorites', 'CustomerProfile']) {
  assert.match(navigation, new RegExp(`name="${route}"`), `consumer navigation should include ${route}`)
}

for (const asset of ['night-food-truck.jpg', 'night-food-truck-hero.jpg', 'night-street-food.jpg', 'night-street-food-crop.jpg', 'pastry-dark.jpg', 'coffee-pastry.jpg', 'pastry-closeup.jpg', 'takoyaki.jpg', 'coffee-closeup.jpg', 'ATTRIBUTION.md']) {
  assert.ok(fs.existsSync(path.join(root, 'src/assets/premium', asset)), `missing premium asset: ${asset}`)
}

console.log('Premium consumer UI regression checks passed.')
