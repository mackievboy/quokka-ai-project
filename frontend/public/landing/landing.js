const fixture = {
  id: 'happy-bungeo',
  name: '행복 붕어빵 트럭',
  description: '매일 따끈하게 굽는 팥·슈크림 붕어빵과 달콤한 계절 메뉴를 만나요.',
  area: '성수동 서울숲길',
  isOpen: true,
  hours: '11:00–17:00 · 재료 소진 시 종료',
  heroEmoji: '🚚',
  menus: [
    { name: '붕어빵 (팥)', price: 2000, emoji: '🐟' },
    { name: '붕어빵 (슈크림)', price: 2000, emoji: '🥐' },
    { name: '미니 붕어빵 (5개)', price: 4000, emoji: '🧇' },
  ],
  advertisement: {
    title: '오늘의 붕어빵',
    caption: '퇴근길, 따뜻한 붕어빵 한입으로 하루를 마무리해 보세요.',
  },
}

const params = new URLSearchParams(window.location.search)
// 공개 배포 URL/DTO가 확정되기 전에는 Fixture만 표시합니다.
const data = params.has('storeId') || params.get('empty') === '1' ? null : { ...fixture, isOpen: params.get('closed') === '1' ? false : fixture.isOpen }
const page = document.querySelector('#content')
const emptyState = document.querySelector('#empty-state')

function text(selector, value) {
  const element = document.querySelector(selector)
  if (element) element.textContent = value ?? ''
}

if (!data) {
  emptyState.hidden = false
} else {
  page.hidden = false
  text('#store-name', data.name)
  text('#store-description', data.description)
  text('#open-status', data.isOpen ? '영업 중' : '영업 종료')
  text('#store-area', data.area)
  text('#ad-title', data.advertisement?.title || '광고 정보 준비 중')
  text('#ad-caption', data.advertisement?.caption || '홍보 문구가 아직 없습니다.')
  text('#business-hours', data.hours || '영업 정보가 아직 없습니다.')
  text('#location-copy', data.area || '위치 정보가 아직 없습니다.')

  const list = document.querySelector('#menu-list')
  if (data.menus?.length) {
    for (const menu of data.menus) {
      const card = document.createElement('article')
      card.className = 'menu-card'
      const emoji = document.createElement('span')
      emoji.className = 'menu-emoji'
      emoji.setAttribute('aria-hidden', 'true')
      emoji.textContent = menu.emoji || '🍽️'
      const name = document.createElement('p')
      name.className = 'menu-name'
      name.textContent = menu.name
      const price = document.createElement('p')
      price.className = 'menu-price'
      price.textContent = menu.price === 0 ? '무료' : `${menu.price.toLocaleString('ko-KR')}원`
      card.append(emoji, name, price)
      list.append(card)
    }
  } else {
    const message = document.createElement('p')
    message.textContent = '등록된 공개 메뉴가 없습니다.'
    list.append(message)
  }

  document.querySelector('#map-button').addEventListener('click', () => {
    if (!data.area) { text('#action-message', '검색할 위치 정보가 없습니다.'); return }
    window.open(`https://map.kakao.com/link/search/${encodeURIComponent(data.area)}`, '_blank', 'noopener,noreferrer')
  })

  document.querySelector('#share-button').addEventListener('click', async () => {
    const message = document.querySelector('#action-message')
    try {
      if (navigator.share) await navigator.share({ title: data.name, text: data.description, url: window.location.href })
      else {
        await navigator.clipboard.writeText(window.location.href)
        message.textContent = '공유 링크를 복사했습니다.'
      }
    } catch (error) {
      if (error?.name !== 'AbortError') message.textContent = '공유하지 못했습니다. 브라우저 주소를 복사해 주세요.'
    }
  })
}
