export function createMockEditableAdOutput(featuredName: string) {
  // LLM은 게시글 본문의 #을 해시태그로 판단합니다. 입력 단계에서 허용되는
  // 메뉴 이름의 #만 Mock 문구에서 제거해 기본 결과가 저장 불가 상태가 되지 않게 합니다.
  const menuName = featuredName.replace(/#/g, '').trim() || '오늘의 메뉴'

  return {
    title: '오늘의 추천 메뉴',
    promoCopy: '오늘만 특별한 한입',
    instagramCaption: `${menuName} 광고 결과를 확인해 주세요. 이 게시글은 실제 게시물이 아닌 화면 검수용 Mock 콘텐츠입니다. 메뉴 이름과 소개 문구가 정확한지 살펴보고, 고객에게 알리고 싶은 내용을 직접 다듬어 주세요. 실제 매장 정보와 영업 장소, 시작 및 종료 시간은 아직 연결되지 않았으므로 게시 전에 점주가 반드시 확인해야 합니다. 저장한 광고는 앱 안의 광고 목록에서 다시 확인할 수 있으며, 외부 게시 기능은 현재 제공하지 않습니다.`,
    hashtags: ['#쿼카푸드트럭', '#오늘의메뉴', '#광고시안', '#메뉴소개', '#푸드트럭광고'],
  }
}
