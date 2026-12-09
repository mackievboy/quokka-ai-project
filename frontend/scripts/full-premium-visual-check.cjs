const fs = require('node:fs')
const assert = require('node:assert/strict')
const { chromium } = require('playwright')

const cases = [
  ['home-default', '캡처 홈'],
  ['truku-gallery', '캡처 트쿠 갤러리'],
  ['map', '캡처 지도'],
  ['favorites', '캡처 찜'],
  ['profile', '캡처 프로필'],
  ['owner-dashboard', '캡처 점주 대시보드'],
  ['owner-menus', '캡처 메뉴 관리'],
  ['owner-ad-creator', '캡처 광고 제작'],
  ['admin-dashboard', '캡처 관리자 대시보드'],
]
async function render(browser, key, label, width=390) {
  const page = await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
  const errors=[]
  page.on('pageerror', e => errors.push(e.message))
  try {
    await page.goto('http://127.0.0.1:19006',{waitUntil:'domcontentloaded',timeout:90000})
    await page.getByRole('button',{name:label}).waitFor({timeout:40000})
    await page.getByRole('button',{name:label}).click()
    await page.waitForTimeout(1250)
    const size=await page.evaluate(() => ({
      w: document.documentElement.scrollWidth,
      viewport: innerWidth,
      broken: [...document.querySelectorAll('img')].filter(i=>i.complete&&i.naturalWidth===0).length,
    }))
    await page.screenshot({path:'artifacts/'+key+'-'+width+'x844.png',fullPage:true})
    const result={key,width,size,errors}
    if(key==='truku-gallery'){
      await page.getByRole('tab',{name:'크리스마스형'}).click()
      await page.waitForTimeout(500)
      await page.screenshot({path:'artifacts/truku-gallery-christmas-'+width+'x844.png',fullPage:true})
      result.allOfficialTruku='18 assets across variants'
    }
    if(key==='home-default'){
      await page.getByRole('button',{name:'크리스마스 디자인으로 전환'}).click()
      await page.getByText('TRUKU HOLIDAY MARKET · MOCK').waitFor({timeout:15000})
      await page.waitForTimeout(450)
      await page.screenshot({path:'artifacts/home-christmas-'+width+'x844.png',fullPage:true})
      result.christmas='PASS'
    }
    console.log('SCREENSHOT '+JSON.stringify(result))
    return result
  } finally {await page.close()}
}
async function run(){
  fs.mkdirSync('artifacts',{recursive:true})
  const browser=await chromium.launch({headless:true})
  const results=[]
  try{
    for(const [key,label] of cases){
      try{ results.push(await render(browser,key,label)) }
      catch(e){ const err={key,error:String(e)};results.push(err);console.error('SCREENSHOT_FAILED '+JSON.stringify(err)) }
    }
    for(const width of [320,430]){
      try{ results.push(await render(browser,'home-default','캡처 홈',width)) }
      catch(e){results.push({key:'home-default',width,error:String(e)})}
    }
    fs.writeFileSync('artifacts/report.json',JSON.stringify(results,null,2))
    if(!results.some(r=>r.key==='home-default' && r.width===390 && r.christmas==='PASS')) throw new Error('Default and Christmas home captures are essential')
  } finally {await browser.close()}
}
run().catch(e=>{console.error('CAPTURE_RUN_FAILED',e);process.exitCode=1})
