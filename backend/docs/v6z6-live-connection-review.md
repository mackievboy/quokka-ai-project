# v6z6 실제 연결 검토

2026-12-16. #105 `6006353` 기반의 Backend 후속 후보다. 이 문서는 공통 계약을
확정하거나 개발 VM 배포, 공유 DB 변경, 유료 생성, SNS 게시를 승인하지 않는다.

## 기존 합의를 적용하는 범위

- #91·#96·#101: 양쪽 서비스는 공식 `quokka-llm-contracts==0.1.0` wheel을 사용한다.
  SHA-256은 `6f0f6c3caf5ab0c8bf84cbf450d23dfc719a2c215c66c01440af98d28e821449`다.
  생산자 검증 규칙은 복제하지 않는다. 버전 불일치나 누락에서는 신규 경로를 보류한다.
- #84: Image가 인계한 v6z6 intake/worker, 바이트 검증기와 SNS 검증기를 소비한다.
  전체 Brief, 동결 요청, 원본·매장·revision·dispatch/attempt 지문을 보존한다.
  오프라인 검증 성공은 실제 이미지 생성 준비 완료나 새 pin 승인과 다르다.
- #69·#84: Brief/Post는 revision당 각 한 번 호출하고 응답 유실은 unknown으로
  보존한다. 같은 Image ID로 대조하며 자동 재접수·재생성을 하지 않는다.
- #78·#70: 기존 점주 결과 DTO를 사용한다. post는 instagram_caption으로,
  short_post는 별도 nullable 필드로 반환한다. 미확정이면 confirmed_result는 null이다.
  이미지 GET 전후 revision을 재조회한다. 이를 원자적 revision 고정이라고 부르지 않는다.
- 시험은 비공개·비게시다. 실제 SNS 게시, 공개 참조 승격은 포함하지 않는다.

## 담당자 확인이 필요한 사항

| 담당 | 확인할 내용 | 확인 전 처리 |
| --- | --- | --- |
| Image | 누락 없는 동일 CLI 패키지, 실제 호스트 기동·독립 생성 성공 증빙, v6z6 실행 가능 여부와 최종 runtime pin | 기존 인계 후보로 로컬 검증만 진행. 실제 생성 비활성 |
| LLM·Infra | /post 전체 deadline_at·호출 ID·execution_finished_at 및 원격 종료 확인 경계 | 새로운 wire 필드나 종료 증명을 임의 추가하지 않음. 로컬 호출 제한과 unknown 보존 사용 |
| Infra·Backend | #105 Migration 번호·순서, 새 권한 감사와 구 RC2 binary 호환성, 배포 이미지·제한 executor·R2·서비스 인증 | 공유 DB에 적용하지 않음. 격리 DB에서만 검증 |
| 전체 | 새 시험 입력, Backend/Image 작업 ID, 접수 담당, 시험 일정·DB 마감·승인 및 인증 만료 | 후보 준비와 실제 등록·실행을 구분. 소비된 기존 승인 재사용 금지 |

#80의 서버 전체 마감/종료 메타데이터 후속 협의는 완료됐다고 해석하지 않는다.
Backend의 /brief 90초·/post 200초 제한은 원격 실행 종료나 미과금을 증명하지 않는다.
추가 공통 계약 또는 다른 pipeline 변경이 필요하면 구현을 멈추고 사용자에게 보고한다.

## Backend 구현 및 검증 계획

1. 원본 배포물의 SHA-256을 대조하고 Image 생산자가 제공한 wire·검증 코드를 읽는다.
2. 실제 v6z6 전체 Brief 전달, 고정 ID 조회, 영수증·자산 회수와 SNS Post 검증을 연결한다.
3. 현재 매장 권한과 원본, 영업정보를 동결 입력과 대조한다. 변경되면 기존 Brief로 진행하지 않는다.
4. 공식 wheel과 Image 검증기를 포함하는 별도 factory·이미지 후보를 준비한다.
5. Mock HTTP와 실제 격리 PostgreSQL에서 저장·보류·응답 유실·결과 DTO를 검증한다.

완료·미완료와 실행한 검증을 PR에 갱신한다. 실제 Image 생성·개발 R2 쓰기·Frontend
표시 성공은 공동 시험에서 확인하기 전까지 주장하지 않는다.

## 근거

- https://github.com/mackievboy/quokka-ai-project/pull/84#issuecomment-7726775238
- https://github.com/mackievboy/quokka-ai-project/pull/96#issuecomment-7754595656
- https://github.com/mackievboy/quokka-ai-project/pull/78#issuecomment-7723727659
- https://github.com/mackievboy/quokka-ai-project/pull/80#issuecomment-7683977893
- https://github.com/mackievboy/quokka-ai-project/pull/105
