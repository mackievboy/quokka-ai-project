import type { ImageSourcePropType } from 'react-native'

// Approved Christmas board, 36 individually separated, transparent PNG assets.
export const approvedChristmasPoses = {
  'hello': require('./christmas-approved/truku_christmas_01_hello.png') as ImageSourcePropType,
  'jump': require('./christmas-approved/truku_christmas_02_jump.png') as ImageSourcePropType,
  'thumbs-up': require('./christmas-approved/truku_christmas_03_thumbs-up.png') as ImageSourcePropType,
  'cheer': require('./christmas-approved/truku_christmas_04_cheer.png') as ImageSourcePropType,
  'delicious': require('./christmas-approved/truku_christmas_05_delicious.png') as ImageSourcePropType,
  'star': require('./christmas-approved/truku_christmas_06_star.png') as ImageSourcePropType,
  'question': require('./christmas-approved/truku_christmas_07_question.png') as ImageSourcePropType,
  'search': require('./christmas-approved/truku_christmas_08_search.png') as ImageSourcePropType,
  'gift': require('./christmas-approved/truku_christmas_09_gift.png') as ImageSourcePropType,
  'network': require('./christmas-approved/truku_christmas_10_network.png') as ImageSourcePropType,
  'not-found': require('./christmas-approved/truku_christmas_11_not-found.png') as ImageSourcePropType,
  'service-unavailable': require('./christmas-approved/truku_christmas_12_service-unavailable.png') as ImageSourcePropType,
  'locked': require('./christmas-approved/truku_christmas_13_locked.png') as ImageSourcePropType,
  'camera': require('./christmas-approved/truku_christmas_14_camera.png') as ImageSourcePropType,
  'loading': require('./christmas-approved/truku_christmas_15_loading.png') as ImageSourcePropType,
  'verify': require('./christmas-approved/truku_christmas_16_verify.png') as ImageSourcePropType,
  'no-results': require('./christmas-approved/truku_christmas_17_no-results.png') as ImageSourcePropType,
  'map': require('./christmas-approved/truku_christmas_18_map.png') as ImageSourcePropType,
  'favorite': require('./christmas-approved/truku_christmas_19_favorite.png') as ImageSourcePropType,
  'menu': require('./christmas-approved/truku_christmas_20_menu.png') as ImageSourcePropType,
  'location': require('./christmas-approved/truku_christmas_21_location.png') as ImageSourcePropType,
  'cooking': require('./christmas-approved/truku_christmas_22_cooking.png') as ImageSourcePropType,
  'identity': require('./christmas-approved/truku_christmas_23_identity.png') as ImageSourcePropType,
  'form-success': require('./christmas-approved/truku_christmas_24_form-success.png') as ImageSourcePropType,
  'success': require('./christmas-approved/truku_christmas_25_success.png') as ImageSourcePropType,
  'rejected': require('./christmas-approved/truku_christmas_26_rejected.png') as ImageSourcePropType,
  'truck': require('./christmas-approved/truku_christmas_27_truck.png') as ImageSourcePropType,
  'announcement': require('./christmas-approved/truku_christmas_28_announcement.png') as ImageSourcePropType,
  'pending': require('./christmas-approved/truku_christmas_29_pending.png') as ImageSourcePropType,
  'form-error': require('./christmas-approved/truku_christmas_30_form-error.png') as ImageSourcePropType,
  'admin': require('./christmas-approved/truku_christmas_31_admin.png') as ImageSourcePropType,
  'admin-approve': require('./christmas-approved/truku_christmas_32_admin-approve.png') as ImageSourcePropType,
  'admin-reject': require('./christmas-approved/truku_christmas_33_admin-reject.png') as ImageSourcePropType,
  'maintenance': require('./christmas-approved/truku_christmas_34_maintenance.png') as ImageSourcePropType,
  'notification': require('./christmas-approved/truku_christmas_35_notification.png') as ImageSourcePropType,
  'save-error': require('./christmas-approved/truku_christmas_36_save-error.png') as ImageSourcePropType,
} as const

export type ChristmasPose = keyof typeof approvedChristmasPoses

export const approvedChristmasActions = [
  { key: 'hello', label: '인사', source: approvedChristmasPoses['hello'] },
  { key: 'jump', label: '점프', source: approvedChristmasPoses['jump'] },
  { key: 'thumbs-up', label: '엄지 척', source: approvedChristmasPoses['thumbs-up'] },
  { key: 'cheer', label: '응원', source: approvedChristmasPoses['cheer'] },
  { key: 'delicious', label: '맛있는 간식', source: approvedChristmasPoses['delicious'] },
  { key: 'star', label: '별', source: approvedChristmasPoses['star'] },
  { key: 'question', label: '궁금해요', source: approvedChristmasPoses['question'] },
  { key: 'search', label: '검색', source: approvedChristmasPoses['search'] },
  { key: 'gift', label: '선물', source: approvedChristmasPoses['gift'] },
  { key: 'network', label: '네트워크 오류', source: approvedChristmasPoses['network'] },
  { key: 'not-found', label: '페이지 없음', source: approvedChristmasPoses['not-found'] },
  { key: 'service-unavailable', label: '서비스 점검', source: approvedChristmasPoses['service-unavailable'] },
  { key: 'locked', label: '잠금', source: approvedChristmasPoses['locked'] },
  { key: 'camera', label: '카메라', source: approvedChristmasPoses['camera'] },
  { key: 'loading', label: '처리 중', source: approvedChristmasPoses['loading'] },
  { key: 'verify', label: '확인', source: approvedChristmasPoses['verify'] },
  { key: 'no-results', label: '검색 결과 없음', source: approvedChristmasPoses['no-results'] },
  { key: 'map', label: '지도', source: approvedChristmasPoses['map'] },
  { key: 'favorite', label: '찜', source: approvedChristmasPoses['favorite'] },
  { key: 'menu', label: '메뉴 관리', source: approvedChristmasPoses['menu'] },
  { key: 'location', label: '위치', source: approvedChristmasPoses['location'] },
  { key: 'cooking', label: '요리', source: approvedChristmasPoses['cooking'] },
  { key: 'identity', label: '사업자 인증', source: approvedChristmasPoses['identity'] },
  { key: 'form-success', label: '서류 확인', source: approvedChristmasPoses['form-success'] },
  { key: 'success', label: '완료', source: approvedChristmasPoses['success'] },
  { key: 'rejected', label: '반려', source: approvedChristmasPoses['rejected'] },
  { key: 'truck', label: '푸드트럭', source: approvedChristmasPoses['truck'] },
  { key: 'announcement', label: '광고', source: approvedChristmasPoses['announcement'] },
  { key: 'pending', label: '심사 대기', source: approvedChristmasPoses['pending'] },
  { key: 'form-error', label: '서류 오류', source: approvedChristmasPoses['form-error'] },
  { key: 'admin', label: '관리자', source: approvedChristmasPoses['admin'] },
  { key: 'admin-approve', label: '관리자 승인', source: approvedChristmasPoses['admin-approve'] },
  { key: 'admin-reject', label: '관리자 반려', source: approvedChristmasPoses['admin-reject'] },
  { key: 'maintenance', label: '운영 점검', source: approvedChristmasPoses['maintenance'] },
  { key: 'notification', label: '알림', source: approvedChristmasPoses['notification'] },
  { key: 'save-error', label: '저장 실패', source: approvedChristmasPoses['save-error'] },
] as const

const legacyPose: Record<string, ChristmasPose> = {
  fullbody: 'hello', excited: 'jump', together: 'cheer', event: 'announcement', tree: 'location', 'warm-cocoa': 'delicious', resting: 'question',
}

export function getChristmasPose(key: string): ImageSourcePropType {
  const pose = legacyPose[key] ?? key
  return Object.prototype.hasOwnProperty.call(approvedChristmasPoses, pose)
    ? approvedChristmasPoses[pose as ChristmasPose]
    : approvedChristmasPoses.hello
}
