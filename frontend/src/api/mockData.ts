import type { AdvertisementSummary, FoodTruck } from './models'

// 업무 API가 제공되기 전까지 화면 탐색에만 사용하는 가상 데이터입니다.

export const foodTrucks: FoodTruck[] = [
  {
    id: 'happy-bungeo',
    name: '행복 붕어빵 트럭',
    category: '디저트',
    distance: '200m',
    rating: 4.9,
    reviewCount: 87,
    open: true,
    area: '성수동 서울숲길',
    description: '매일 따끈하게 굽는 팥·슈크림 붕어빵과 달콤한 계절 메뉴를 만나요.',
    heroEmoji: '🐟', heroColor: '#FFE1A8',
    menus: [
      { id: 'redbean', name: '붕어빵 (팥)', price: 2000, emoji: '🐟' },
      { id: 'cream', name: '붕어빵 (슈크림)', price: 2000, emoji: '🥐' },
      { id: 'mini', name: '미니 붕어빵 (5개)', price: 4000, emoji: '🧇' },
    ],
  },
  {
    id: 'takoyaki',
    name: '달밤 타코야키',
    category: '한식',
    distance: '350m',
    rating: 4.8,
    reviewCount: 126,
    open: true,
    area: '뚝섬역 4번 출구',
    description: '겉은 바삭하고 속은 촉촉한 문어 타코야키를 정성껏 구워요.',
    heroEmoji: '🐙', heroColor: '#F9D2B5',
    menus: [
      { id: 'classic', name: '클래식 타코야키', price: 6000, emoji: '🧆' },
      { id: 'cheese', name: '치즈 타코야키', price: 7000, emoji: '🧀' },
    ],
  },
  {
    id: 'coffee',
    name: '초록 커피 트럭',
    category: '음료',
    distance: '1.2km',
    rating: 4.7,
    reviewCount: 54,
    open: false,
    area: '서울숲 가족마당',
    description: '산책하다 쉬어 가기 좋은 고소한 커피와 계절 음료를 준비합니다.',
    heroEmoji: '☕', heroColor: '#DDEAC8',
    menus: [
      { id: 'americano', name: '아메리카노', price: 3500, emoji: '☕' },
      { id: 'latte', name: '카페라떼', price: 4500, emoji: '🥛' },
    ],
  },
]

export const categories = ['전체', '한식', '분식', '디저트', '음료'] as const

export const ownerAds: AdvertisementSummary[] = [
  { id: 'ad-1', title: '오늘은 붕어빵 먹는 날!', status: '진행 중', views: 2026 },
  { id: 'ad-2', title: '퇴근길 따뜻한 행복', status: '보관함', views: 684 },
]
