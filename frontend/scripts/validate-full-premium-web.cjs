const assert = require('node:assert/strict')
const fs = require('node:fs')
const { chromium } = require('playwright')
const pages = [
  ['home','지금, 우리 동네'],
  ['favorites','찜한 푸드트럭'],
  ['profile','내 정보'],
  ['map','주변 푸드트럭'],
  ['search','푸드트럭 찾기'],
  ['detail','행복 붕어빵 트럭'],
  ['customer-info','이용 가이드'],
  ['landing','행복 붕어빵 트럭'],
  ['owner-dashboard','오늘도'],
  ['owner-truck','매장·푸드트럭 관리'],
  ['owner-menu','메뉴 관리'],
  ['owner-ads','광고 관리'],
  ['owner-schedule','영업 일정·위치'],
  ['owner-ad-creator','오늘의 광고 만들기'],
  ['owner-profile','점주 프로필·설정'],
  ['owner-login','소셜 계정으로'],
  ['owner-register','카카오 로그인이 필요합니다'],
  ['admin-dashboard','운영 대시보드'],
  ['admin-applications','예외 신청 목록'],
  ['admin-ad-reviews','광고 심사 목록'],
  ['onboarding','가까운 곳에,'],
]
async function run() {
  fs.mkdirSync('artifacts', {recursive:true})
  const browser = await chromium.launch({headless:true})
  const results=[]
  try {
    for (const [mode, expected] of pages) {
      for (const width of (['home','favorites','owner-dashboard','owner-ad-creator','admin-dashboard'].includes(mode) ? [320,390,430] : [390])) {
        const page = await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
        const errors=[]
        page.on('pageerror',e=>errors.push(e.message))
        try {
          await page.goto('http://127.0.0.1:19006/?screen='+mode,{waitUntil:'domcontentloaded',timeout:90000})
          await page.getByText(expected,{exact:false}).first().waitFor({timeout:60000})
          await page.waitForTimeout(550)
          const metrics=await page.evaluate(()=>({
            htmlWidth:document.documentElement.scrollWidth,
            width:window.innerWidth,
            broken:[...document.querySelectorAll('img')].filter(x=>x.src && x.complete && x.naturalWidth===0).map(x=>x.src.slice(0,90)),
            bodyLength:document.body.innerText.length
          }))
          assert(metrics.htmlWidth<=metrics.width+2,mode+' '+width+' horizontal scroll: '+JSON.stringify(metrics))
          assert.deepEqual(metrics.broken,[],mode+' '+width+' broken photos')
          assert.deepEqual(errors,[],mode+' '+width+' runtime exceptions')
          assert(metrics.bodyLength>45,mode+' '+width+' screen not rendered')
          await page.screenshot({path:'artifacts/'+mode+'-'+width+'x844.png',fullPage:true})
          results.push({mode,width,status:'PASS',metrics:{scrollWidth:metrics.htmlWidth,brokenImages:0,pageErrors:errors.length}})
          console.log('SCREEN_PASS '+mode+' '+width)
        } catch(e) {
          await page.screenshot({path:'artifacts/FAIL-'+mode+'-'+width+'.png',fullPage:true}).catch(()=>{})
          console.error('SCREEN_FAIL '+mode+' '+width,String(e))
          console.error('VISIBLE_TEXT', (await page.locator('body').innerText().catch(()=>'')).slice(0,3000))
          throw e
        } finally { await page.close() }
      }
    }
    fs.writeFileSync('artifacts/RESULTS.json',JSON.stringify(results,null,2))
    console.log('FULL_APP_VISUAL_PASS '+JSON.stringify({screens:results.length,results}))
  } finally {await browser.close()}
}
run().catch(e=>{console.error('FULL_APP_VISUAL_FAIL',e);process.exitCode=1})
