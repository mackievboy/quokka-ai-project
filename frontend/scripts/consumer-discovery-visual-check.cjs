const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('playwright')
fs.mkdirSync('artifacts', { recursive: true })

async function verify(page, errors, stage, width) {
  await page.waitForTimeout(500)
  const result = await page.evaluate(() => {
    const broken = [...document.querySelectorAll('img')].filter(el => el.complete && el.src && el.naturalWidth === 0)
    return {
      scrollWidth: document.documentElement.scrollWidth,
      viewportWidth: innerWidth,
      broken: broken.map(x => x.src.slice(0, 100)),
    }
  })
  assert(result.scrollWidth <= result.viewportWidth + 2, stage + ': horizontal overflow ' + JSON.stringify(result))
  assert.deepEqual(result.broken, [], stage + ': broken image')
  assert.deepEqual(errors, [], stage + ': runtime error')
  const filename = 'artifacts/' + stage + '-' + width + 'x844.png'
  await page.screenshot({ path: filename, fullPage: true })
  return { stage, width, result, filename }
}

async function main() {
  const browser = await chromium.launch({ headless: true })
  const outcomes = []
  try {
    for (const width of [320, 390, 430]) {
      const page = await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
      const errors = []
      page.on('pageerror', e => errors.push(String(e)))
      try {
        await page.goto('http://127.0.0.1:19006', {waitUntil:'domcontentloaded',timeout:90000})
        await page.getByText('오늘은 어떤').waitFor({timeout:50000})
        await page.getByRole('button',{name:'행복 붕어빵 트럭 상세 보기'}).waitFor({timeout:15000})
        outcomes.push(await verify(page, errors, 'search', width))
        await page.getByRole('button',{name:'디저트 카테고리'}).click()
        await page.getByRole('button',{name:'달밤 타코야키 상세 보기'}).waitFor({state:'detached',timeout:15000})
        await page.getByRole('button',{name:'전체 카테고리'}).click()
        await page.getByRole('button',{name:'행복 붕어빵 트럭 상세 보기'}).click()
        await page.getByText('길 위에서 만나는,').waitFor({timeout:15000})
        await page.getByText('붕어빵 (팥)').waitFor({timeout:15000})
        outcomes.push(await verify(page, errors, 'detail-menu', width))
        await page.getByRole('tab',{name:'매장 정보 보기'}).click()
        await page.getByText('영업 일정',{exact:true}).waitFor({timeout:15000})
        outcomes.push(await verify(page, errors, 'detail-info', width))
        await page.getByRole('button',{name:'찜 해제'}).last().click()
        await page.getByRole('button',{name:'찜하기'}).last().waitFor({timeout:15000})
      } catch(e) {
        await page.screenshot({path:'artifacts/FAIL-'+width+'.png',fullPage:true}).catch(()=>{})
        const txt = await page.locator('body').innerText().catch(()=> '')
        console.error('FAIL at '+width, e, 'PAGE_ERRORS',errors,'VISIBLE',txt.slice(0,3000))
        throw e
      } finally {await page.close()}
    }
    const page = await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1})
    const errors = []
    page.on('pageerror',e=>errors.push(String(e)))
    await page.goto('http://127.0.0.1:19006/?screen=favorites',{waitUntil:'domcontentloaded',timeout:90000})
    await page.getByText('찜한 푸드트럭').waitFor({timeout:45000})
    await page.getByRole('button',{name:'행복 붕어빵 트럭 찜 해제'}).waitFor({timeout:15000})
    outcomes.push(await verify(page,errors,'favorites-saved',390))
    await page.getByRole('button',{name:'행복 붕어빵 트럭 찜 해제'}).click()
    await page.getByText('아직 찜한 푸드트럭이 없네!').waitFor({timeout:15000})
    outcomes.push(await verify(page,errors,'favorites-empty',390))
    await page.getByRole('button',{name:'푸드트럭 찾기'}).count()
    await page.close()
    console.log('DISCOVERY_VISUAL_PASS '+JSON.stringify(outcomes))
  } finally { await browser.close() }
}
main().catch(e => {console.error('DISCOVERY_VISUAL_FAIL',e);process.exitCode=1})
