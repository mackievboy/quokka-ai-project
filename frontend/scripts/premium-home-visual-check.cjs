const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('playwright')

async function run() {
  fs.mkdirSync('artifacts', { recursive: true })
  const browser = await chromium.launch({headless:true})
  const observations = []
  for (const width of [320, 390, 430]) {
    const page = await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    try {
      await page.goto('http://127.0.0.1:19006',{waitUntil:'domcontentloaded',timeout:90000})
      await page.getByText('트럭세권').first().waitFor({timeout:45000})
      await page.getByText('가까운 곳에,').waitFor({timeout:25000})
      await page.getByRole('button',{name:'음식 메뉴 푸드트럭 검색'}).waitFor({timeout:15000})
      await page.getByRole('button',{name:'행복 붕어빵 트럭 상세 보기'}).waitFor({timeout:15000})
      await page.getByRole('button',{name:'달밤 타코야키 상세 보기'}).waitFor({timeout:15000})
      await page.waitForTimeout(1100)
      const metrics = await page.evaluate(() => {
        const root = document.documentElement
        const body = document.body
        const over = root.scrollWidth > window.innerWidth + 2 || body.scrollWidth > window.innerWidth + 2
        const images = [...document.querySelectorAll('img')].filter(x => !x.complete || (x.naturalWidth === 0 && x.src))
        return {overscroll:over,scrollWidth:root.scrollWidth,windowWidth:window.innerWidth,brokenImages:images.map(x=>x.src.slice(0,80))}
      })
      assert.equal(metrics.overscroll,false,'horizontal overflow detected')
      assert.deepEqual(metrics.brokenImages,[],'broken image found')
      assert.deepEqual(errors,[],'browser errors')
      const path = 'artifacts/customer-home-'+width+'x844.png'
      await page.screenshot({path,fullPage:true})
      observations.push({width,metrics,screenshot:path,status:'PASS'})
      await page.getByRole('button',{name:'내 주변 푸드트럭 찾기'}).count()
      await page.getByRole('button',{name:'행복 붕어빵 트럭 찜하기'}).click().catch(()=>{})
      const state = await page.getByRole('button',{name:'행복 붕어빵 트럭 찜 해제'}).count()
      assert.equal(state,1,'favorites state button did not update')
    } finally {await page.close()}
  }
  await browser.close()
  console.log('HOME_VISUAL_PASS '+JSON.stringify(observations))
}
run().catch(e=>{console.error('HOME_VISUAL_FAIL',e);process.exitCode=1})
