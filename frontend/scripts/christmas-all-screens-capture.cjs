const fs=require('node:fs')
const {chromium}=require('playwright')
const cases=[
  ['customer-home','고객 홈'],['customer-map','고객 지도'],['customer-search','고객 검색'],
  ['customer-favorites','고객 찜'],['customer-profile','고객 프로필'],['customer-info','고객 정보'],
  ['onboarding','온보딩'],['splash','시작 화면'],
  ['owner-login','사업자 로그인'],['owner-register','사업자 등록'],
  ['owner-application','사업자 신청 상태'],['account-settings','계정 설정'],
  ['owner-dashboard','사업자 대시보드'],['owner-truck','사업자 매장'],
  ['owner-menu','사업자 메뉴'],['owner-schedule','사업자 일정'],
  ['owner-ads','사업자 광고 관리'],['owner-ad-create','사업자 광고 제작'],
  ['owner-profile','사업자 프로필'],['owner-access','사업자 권한 없음'],
  ['admin-dashboard','관리자 대시보드'],['admin-applications','관리자 신청 목록'],
  ['admin-ad-reviews','관리자 광고 심사'],['public-landing','공유 랜딩'],
  ['public-landing-invalid','공유 랜딩 오류'],
  ['customer-notifications','가이드·알림'],['customer-notifications-settings','가이드·알림 설정'],
  ['customer-support','가이드·고객센터'],['customer-about','가이드·앱 정보'],
  ['customer-privacy','가이드·개인정보'],['customer-terms','가이드·이용약관'],
  ['truck-detail','상세 푸드트럭'],['public-read','개발 공개 조회'],
  ['session-bootstrap','초기 세션 로딩'],['truku-gallery','트쿠 원본 갤러리'],
  ['truku-concept','트쿠 홈 개념'],['owner-ad-review','광고 검토'],
  ['owner-ad-generating','광고 생성 중'],['owner-ad-result','광고 생성 결과'],
  ['owner-ad-failed','광고 생성 실패'],['owner-ad-detail','광고 상세'],
  ['state-gallery','공통 상태 갤러리'],['admin-application-detail','관리자 신청 상세'],
  ['admin-ad-detail','관리자 광고 상세'],
  ['state-loading','로딩 중'],['state-empty','검색 결과 없음'],
  ['state-network','네트워크 오류'],['state-timeout','시간 초과'],
  ['state-server','서버 오류'],['state-503','서비스 점검'],
  ['state-404','페이지 없음'],['state-permission','접근 권한 없음'],
  ['state-success','저장 완료'],['state-failed','저장 실패']
]
async function capture(browser, key, label, width=390){
  const page=await browser.newPage({viewport:{width,height:844},deviceScaleFactor:1})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  try {
    await page.goto('http://127.0.0.1:19006',{waitUntil:'domcontentloaded',timeout:90000})
    await page.getByRole('button',{name:'캡처 '+label,exact:true}).click({timeout:30000})
    await page.waitForTimeout(900)
    const result=await page.evaluate(()=>({
      overflow:document.documentElement.scrollWidth>innerWidth+2,
      brokenImages:[...document.querySelectorAll('img')].filter(x=>x.complete&&x.naturalWidth===0).length,
      textLength:document.body.innerText.length
    }))
    const path='artifacts/christmas-'+key+'-'+width+'.png'
    await page.screenshot({path,fullPage:true})
    return {key,width,path,...result,errors,ok:!errors.length&&!result.overflow&&!result.brokenImages&&result.textLength>0}
  }catch(e){
    const path='artifacts/christmas-'+key+'-'+width+'-FAILED.png'
    try{await page.screenshot({path,fullPage:true})}catch{}
    return {key,width,path,ok:false,error:String(e),errors}
  }finally{await page.close()}
}
async function main(){
  fs.mkdirSync('artifacts',{recursive:true})
  const browser=await chromium.launch({headless:true,args:['--no-sandbox']})
  let results=[]
  try {
    for(const [key,label] of cases) results.push(await capture(browser,key,label))
    for(const w of [320,430])results.push(await capture(browser,'customer-home','고객 홈',w))
  }finally{await browser.close()}
  fs.writeFileSync('artifacts/christmas-all-screens-report.json',JSON.stringify({total:results.length,passed:results.filter(x=>x.ok).length,failed:results.filter(x=>!x.ok).length,results},null,2))
  console.log('CHRISTMAS_ALL_SCREENS',JSON.stringify({total:results.length,passed:results.filter(x=>x.ok).length,failed:results.filter(x=>!x.ok).length}))
  if(results.some(x=>!x.ok))process.exitCode=1
}
main().catch(e=>{console.error(e);process.exitCode=1})
