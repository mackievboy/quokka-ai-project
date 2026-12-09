const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('playwright')

async function snapshot(page, name) {
  await page.waitForTimeout(600)
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    windowWidth: window.innerWidth,
    brokenImages: [...document.querySelectorAll('img')].filter(x => x.src && x.complete && !x.naturalWidth).map(x=>x.src.slice(0,80)),
  }))
  assert(metrics.scrollWidth <= metrics.windowWidth + 2, 'horizontal overscroll: '+JSON.stringify(metrics))
  assert.deepEqual(metrics.brokenImages, [], 'broken image: '+JSON.stringify(metrics))
  await page.screenshot({path:'artifacts/'+name+'.png',fullPage:true})
  return metrics
}
async function run() {
  fs.mkdirSync('artifacts',{recursive:true})
  const browser = await chromium.launch({headless:true})
  const results = []
  try {
    for(const width of [320,390,430]) {
      const page = await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
      const errors = []
      page.on('pageerror',err=>errors.push(err.message))
      try {
        await page.goto('http://127.0.0.1:19006',{waitUntil:'domcontentloaded',timeout:90000})
        await page.getByText('푸드트럭 찾기').first().waitFor({timeout:60000})
        const cards = page.getByRole('button',{name:/상세 보기/})
        await cards.first().waitFor({timeout:30000})
        assert.equal(await cards.count(),3,'expected 3 fixture trucks')
        const searchMetric = await snapshot(page,'search-'+width+'x844')
        const input = page.getByRole('textbox',{name:'푸드트럭과 메뉴 검색어'})
        await input.fill('아메리카노')
        assert.equal(await cards.count(),1,'text search filter broken')
        await input.fill('')
        await page.getByRole('button',{name:'디저트'}).click()
        assert.equal(await cards.count(),1,'category filter broken')
        await page.getByRole('button',{name:'전체'}).click()
        assert.equal(await cards.count(),3,'all filter reset broken')
        await page.getByRole('button',{name:'행복 붕어빵 트럭 상세 보기'}).click()
        await page.getByText('디저트 · 푸드트럭').waitFor({timeout:25000})
        await page.getByRole('tab',{name:'매장 정보'}).click()
        await page.getByText('Backend 연동 후 실제 일정이 표시됩니다.').waitFor({timeout:15000})
        await page.getByRole('tab',{name:'메뉴'}).click()
        await page.getByText('붕어빵 (팥)').waitFor({timeout:15000})
        const detailMetric = await snapshot(page,'detail-'+width+'x844')
        await page.getByRole('button',{name:'찜 해제',exact:true}).first().click()
        await page.getByRole('button',{name:'찜하기',exact:true}).first().waitFor({timeout:12000})
        assert.deepEqual(errors,[], 'browser errors')
        results.push({width,searchMetric,detailMetric,actions:['search','category','detail navigation','info/menu tabs','favorite'],pageErrors:errors.length})
      } catch(e) {
        await page.screenshot({path:'artifacts/FAIL-'+width+'.png',fullPage:true}).catch(()=>{})
        console.error('CURRENT_BODY', (await page.locator('body').innerText().catch(()=>'' )).slice(0,3500))
        throw e
      } finally {await page.close()}
    }
    console.log('DISCOVERY_VISUAL_PASS '+JSON.stringify(results))
  } finally {await browser.close()}
}
run().catch(e=>{console.error('DISCOVERY_VISUAL_FAIL',e);process.exitCode=1})
