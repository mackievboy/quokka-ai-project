import type { PublicReadErrorKind } from '../../api/publicRead.ts'
import { StatusView } from '../StatusView.tsx'

const messages: Record<PublicReadErrorKind, { title: string; description: string }> = {
  'invalid-query': { title: '검색 조건을 확인해 주세요', description: '입력한 검색 조건으로 조회할 수 없습니다.' },
  'invalid-cursor': { title: '목록을 새로 불러와야 해요', description: '페이지 정보가 만료되었습니다. 첫 페이지부터 다시 시도해 주세요.' },
  'not-found': { title: '푸드트럭을 찾을 수 없어요', description: '비공개로 전환되었거나 삭제된 매장일 수 있습니다.' },
  unavailable: { title: '서비스를 잠시 이용할 수 없어요', description: '잠시 뒤 다시 시도해 주세요.' },
  internal: { title: '서버 오류가 발생했어요', description: '잠시 뒤 다시 시도해 주세요.' },
  timeout: { title: '요청 시간이 초과됐어요', description: '네트워크 상태가 불안정합니다. 잠시 후 다시 시도해 주세요.' },
  cancelled: { title: '요청이 취소됐어요', description: '필요하면 다시 조회해 주세요.' },
  network: { title: '오프라인 또는 네트워크 오류예요', description: '인터넷 연결(Wi-Fi·모바일 데이터)을 확인한 뒤 다시 시도해 주세요.' },
  'invalid-response': { title: '응답 데이터를 확인할 수 없어요', description: '안전하지 않은 응답은 화면에 표시하지 않았습니다.' },
  configuration: { title: 'Backend 연결 설정이 필요해요', description: '공개 API 주소와 실행 모드를 확인해 주세요.' },
  unknown: { title: '목록을 불러오지 못했어요', description: '잠시 뒤 다시 시도해 주세요.' },
}

export function PublicReadStatus({ error, onRetry }: { error: PublicReadErrorKind; onRetry(): void }) {
  const message = messages[error]
  return <StatusView tone="error" title={message.title} description={message.description} actionLabel={error === 'configuration' ? undefined : '다시 시도'} onAction={error === 'configuration' ? undefined : onRetry} />
}
