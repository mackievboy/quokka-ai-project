/* Isolated browser smoke test of actual PublicReadPreviewScreen + PublicThumbnail component.
 * PR #53 itself is unchanged. URLs/data are overridden only on this validation branch.
 */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('playwright')

const goodId = '10000000-0000-4000-8000-000000000001'
const badId = '10000000-0000-4000-8000-000000000002'
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLzzAAAAABJRU5ErkJggg==', 'base64')

async function main() {
  fs.mkdirSync('artifacts', { recursive: true })
  const browser = await chromium.launch({ headless: true })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 })
  const pageErrors = []
  const imageRequests = []
  page.on('pageerror', e => pageErrors.push(String(e)))
  await page.route('https://images.example.test/**', async route => {
    const url = route.request().url()
    if (url.includes('/stores/' + goodId + '/')) {
      imageRequests.push({ store: 'good', status: 200 })
      await route.fulfill({ status: 200, contentType: 'image/png', headers: { 'cache-control': 'no-store' }, body: png })
    } else if (url.includes('/stores/' + badId + '/')) {
      imageRequests.push({ store: 'bad', status: 404 })
      await route.fulfill({ status: 404, contentType: 'text/plain', headers: { 'cache-control': 'no-store' }, body: 'NOT_FOUND' })
    } else {
      throw new Error('Unexpected thumbnail URL: ' + url)
    }
  })
  try {
    await page.goto('http://127.0.0.1:19006', { waitUntil: 'domcontentloaded', timeout: 90000 })
    await page.getByText('공개 매장 조회 미리보기').waitFor({ timeout: 60000 })
    await page.getByRole('button', {name: '미리보기 붕어빵 트럭 상세 보기'}).waitFor({timeout: 30000})
    await page.getByRole('button', {name: '미리보기 식사 트럭 상세 보기'}).waitFor({timeout: 30000})
    await page.waitForFunction(() => document.querySelectorAll('img[src*="images.example.test"]').length > 0, { timeout: 15000 })
    await page.waitForTimeout(1200)
    assert(imageRequests.some(x => x.store === 'good' && x.status === 200), 'valid image never requested')
    assert(imageRequests.some(x => x.store === 'bad' && x.status === 404), '404 image never requested')
    const goodCard = page.getByRole('button', {name: '미리보기 붕어빵 트럭 상세 보기'})
    const badCard = page.getByRole('button', {name: '미리보기 식사 트럭 상세 보기'})
    assert((await goodCard.locator('img').count()) >= 1, '200 image missing from first card')
    assert((await badCard.locator('[aria-label="등록된 대표 이미지 없음"]').count()) >= 1, '404 fallback missing from second card')
    await page.screenshot({ path: 'artifacts/01-list-200-and-404-fallback.png', fullPage: true })
    await badCard.click()
    await page.getByText('공개 매장 상세 · 가상 응답').waitFor({ timeout: 20000 })
    await page.waitForTimeout(800)
    assert(await page.getByText('미리보기 식사 트럭').count() >= 2, '404 image caused store detail to disappear')
    assert(await page.locator('[aria-label="등록된 대표 이미지 없음"]').count() >= 2, '404 detail fallback missing')
    await page.screenshot({ path: 'artifacts/02-detail-404-fallback.png', fullPage: true })
    await page.getByRole('button', {name: '다음 페이지 불러오기'}).click()
    await page.getByRole('button', {name: '미리보기 정보 대기 트럭 상세 보기'}).waitFor({timeout: 20000})
    const nullCard = page.getByRole('button', {name: '미리보기 정보 대기 트럭 상세 보기'})
    assert(await nullCard.locator('[aria-label="등록된 대표 이미지 없음"]').count() === 1, 'null placeholder missing')
    await page.screenshot({ path: 'artifacts/03-null-placeholder.png', fullPage: true })
    assert.deepEqual(pageErrors, [], 'uncaught page error')
    console.log('WEB_SMOKE_PASS ' + JSON.stringify({
      viewport: '390x844',
      actualReactNativeWeb: true,
      fixtureOnly: true,
      imageRequests,
      checks: ['list_200_img', 'list_404_fallback', 'detail_404_preserves_JSON', 'detail_404_fallback', 'null_fallback', 'no_page_errors'],
      screenshots: ['01-list-200-and-404-fallback.png','02-detail-404-fallback.png','03-null-placeholder.png']
    }))
  } catch (error) {
    await page.screenshot({ path: 'artifacts/FAIL-web-smoke.png', fullPage: true }).catch(() => {})
    console.error('WEB_SMOKE_FAIL', error)
    console.error('PAGE_ERRORS', pageErrors)
    console.error('IMAGE_REQUESTS', imageRequests)
    const body = await page.locator('body').innerText().catch(()=> '')
    console.error('VISIBLE_TEXT', body.slice(0,4000))
    process.exitCode = 1
  } finally {
    await browser.close()
  }
}
main().catch(err => { console.error(err); process.exitCode = 1 })
