import type { ChristmasPose } from '../../assets/truku/approvedChristmas'
import type { OwnerApplicationStatus } from './model'

export interface OwnerStatusPresentation {
  christmasPose: ChristmasPose
  label: string
  title: string
  description: string
  actionLabel: string
  tone: 'orange' | 'green' | 'red' | 'gray'
}

export const ownerStatusPresentation: Record<OwnerApplicationStatus, OwnerStatusPresentation> = {
  'not-applied': {
    christmasPose: 'question',
    label: '미신청',
    title: '점주 등록을 시작해 주세요',
    description: '카카오 계정으로 로그인한 뒤 사업자와 푸드트럭 정보를 입력해 주세요.',
    actionLabel: '점주 등록 신청',
    tone: 'gray',
  },
  'business-verifying': {
    christmasPose: 'verify',
    label: '사업자 검증 중',
    title: '사업자 정보를 확인하고 있어요',
    description: '사업자 정보 확인 단계입니다. 실제 외부 검증 연결은 준비 중입니다.',
    actionLabel: '소비자 화면 계속 둘러보기',
    tone: 'orange',
  },
  'ownership-verifying': {
    christmasPose: 'locked',
    label: '운영 권한 확인 중',
    title: '실제 운영 권한을 확인하고 있어요',
    description: '실제 운영 권한 확인 연결은 준비 중입니다.',
    actionLabel: '소비자 화면 계속 둘러보기',
    tone: 'orange',
  },
  approved: {
    christmasPose: 'success',
    label: '승인 완료',
    title: '점주 등록이 승인됐어요',
    description: '예시 신청 절차가 완료되었습니다. 실제 점주 권한은 부여되지 않았습니다.',
    actionLabel: '점주 대시보드 열기',
    tone: 'green',
  },
  'verification-failed': {
    christmasPose: 'form-error',
    label: '정보 불일치',
    title: '사업자 정보를 확인하지 못했어요',
    description: '입력한 정보를 수정한 뒤 검증을 다시 시작해 주세요.',
    actionLabel: '정보 수정',
    tone: 'red',
  },
  'verification-unavailable': {
    christmasPose: 'service-unavailable',
    label: '검증 서비스 오류',
    title: '외부 검증 서비스에 연결할 수 없어요',
    description: '입력 정보는 잘못된 것으로 처리하지 않았습니다. 잠시 후 다시 시도해 주세요.',
    actionLabel: '검증 다시 시도',
    tone: 'red',
  },
  'needs-review': {
    christmasPose: 'search',
    label: '추가 확인 필요',
    title: '추가 확인이 필요해요',
    description: '추가 확인이 필요한 신청입니다.',
    actionLabel: '관리자 심사 요청',
    tone: 'orange',
  },
  'pending-review': {
    christmasPose: 'pending',
    label: '관리자 심사 대기',
    title: '관리자 확인을 기다리고 있어요',
    description: '자동 승인 예외 신청만 관리자 검토 대상으로 표시됩니다.',
    actionLabel: '소비자 화면 계속 둘러보기',
    tone: 'orange',
  },
  'supplement-requested': {
    christmasPose: 'save-error',
    label: '보완 요청',
    title: '신청 정보 보완이 필요해요',
    description: '관리자가 요청한 내용을 확인하고 정보를 수정해 다시 제출해 주세요.',
    actionLabel: '정보 수정·재신청',
    tone: 'orange',
  },
  rejected: {
    christmasPose: 'rejected',
    label: '심사 반려',
    title: '점주 신청이 반려됐어요',
    description: '반려 사유를 확인한 뒤 수정·재신청 상태로 전환할 수 있습니다.',
    actionLabel: '반려 사유 확인 완료',
    tone: 'red',
  },
  resubmittable: {
    christmasPose: 'thumbs-up',
    label: '재신청 가능',
    title: '정보를 수정해 재신청할 수 있어요',
    description: '사업자와 푸드트럭 정보를 보완한 뒤 검증을 다시 시작해 주세요.',
    actionLabel: '정보 수정·재신청',
    tone: 'orange',
  },
}
