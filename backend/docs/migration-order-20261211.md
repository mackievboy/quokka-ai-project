# 2026-12-11 Migration 번호 정리

사용자 확인에 따라 현재 팀이 사용하는 DB는 공유 DB 한 곳이며 개발·시험 환경을
기준으로 한다. 별도 운영 DB의 미확인 이력을 번호 확정의 추가 선행 조건으로 두지 않는다.
이 문서는 미래 운영 환경이나 확인 범위 밖 적용 이력의 부재를 보증하지 않는다.

Infra가 공유 DB 카탈로그·배포 보관본·SQL 해시를 대조한 결과 Archive 입력은 미적용이며,
이미 적용된 202612110001은 이미지 메타데이터 파일이다.
원격 브랜치/열린 PR 대조 범위에서도 아래 세 용도와 충돌하는 번호 사용은 발견되지 않았다.
이번 조정은 Backend/Supabase 후보 파일의 번호 확정이며 DB 적용·병합·배포 승인이 아니다.

| 소유 PR | 기존 파일 | 확정 파일 |
|---|---|---|
| #69 | 202612110001_archive_sources.sql | 202612110000_archive_sources.sql |
| #73 | 202612100004_sns_publication_candidate.sql | 202612110005_sns_publication_candidate.sql |
| #73 | 202612110002_sns_publication_followup.sql | 202612110006_sns_publication_followup.sql |

세 파일 모두 SQL 본문을 변경하지 않는다. SNS 후속 SQL 첫 주석의 예전 선행 번호는
작성 당시 참조이며 실행 의존성은 새 110005 → 110006이다. 해시 보존을 위해 SQL 주석도
재작성하지 않았다. 하네스·정책·문서 링크의 파일명은 함께 갱신한다.

## 통합 파일 순서

기존 공개 조회·썸네일·점주 접수 Migration 뒤에 다음 파일을 파일명 순서로 적용한다.
이 순서는 새 격리 DB 검증 대상이며 실제 공유 환경을 자동 변경하는 목록이 아니다.

1. 202612100001_ad_execution_candidate.sql
2. 202612100002_ad_revision_workflow.sql
3. 202612100003_ad_execution_hold_reasons.sql
4. 202612100004_ad_owner_result_reader.sql (#78, 기존 공유 적용 파일 보존)
5. 202612110000_archive_sources.sql (#69/#78 동일 SQL)
6. 202612110001_ad_owner_result_assets.sql (#78, 기존 공유 적용 파일 보존)
7. 202612110002_ad_x024_archive_review.sql (#78, 기존 공유 적용 파일 보존)
8. 202612110003_archive_dispatch.sql
9. 202612110004_image_runtime_candidate.sql
10. 202612110005_sns_publication_candidate.sql
11. 202612110006_sns_publication_followup.sql

## 기존 공유 DB와 후속 검증

공유 DB에는 위 1~4와 6~7의 적용 기록이 있다. 새 DB 순서를 그대로 재실행하지 않는다.
Infra는 현재 객체·권한·보관 SQL 해시를 다시 대조하고 미적용 5·8~11만 별도 적용 계획으로
검토한다. 과거 번호(110000)를 추가할 때 사용 도구의 out-of-order 처리와 이력 기록을
확인한다. 이미 적용된 파일의 이력을 삭제하거나 같은 DDL을 재실행하지 않는다.
runtime pin 추가 grants와 exact privilege 감사의 binary 호환 순서도 확인해야 한다.

각 PR의 독립 localhost TLS 회귀와 전체 11개 통합 적용·실제 제한 역할 인가/권한 감사·비회원
404 및 다운로드 중 철회 검증을 구분한다. 일반 worker의 Archive 차단, SNS 단일 전송/성공
증빙 원자 복구와 runtime pin 불변성은 기존 시험 하네스로 별도 검증한다.
실제 공유 DB 적용, RC2 기동/GET, 모델 생성·LLM·R2·게시를 이 번호 정리에서 수행하지 않는다.

근거: [Infra 개발 DB 대조](https://github.com/mackievboy/quokka-ai-project/pull/78#issuecomment-7615380123),
[Backend 번호 제안](https://github.com/mackievboy/quokka-ai-project/pull/78#issuecomment-7616588124).

## 수행한 검증

- 세 SQL의 이름 변경 전후 SHA-256 동일: Archive `168c7201e747d7918da596f82712058567225fb6ee03d296815bb7a93de1c599`,
  SNS 기본 `2ca801da1cfa8d1d161685ddf44298fd4b67e11798de89109049ffbae5536e80`,
  SNS 후속 `7052a1017c8c50a43300ce731e58b4d14e4b3e44590d076a6f5c8ebd451e3828`.
- 새 번호를 참조하는 각 PR의 Archive/SNS localhost TLS PostgreSQL 회귀 통과.
- #69의 504c235 기반과 #73의 3256dfb 기반 번호 수정본, #78의 8b122d2를 별도 시험 사본에
  조합했다. 공유되는 소스 두 파일은 LF 정규화 후 3-way 병합했으며 원래 PR은 변경하지 않았다.
  통합 사본은 Backend 567개·ComfyUI Mock 7개·pip check를 통과했다.
- 새 localhost TLS DB에서 선행 공개/이미지/점주 회귀 및 위 11개 파일명 순서 적용 통과.
  실제 executor/SNS Repository transaction 시작 시 exact privilege 감사,
  실제 결과 reader LOGIN/RLS, 합성 인증 비회원의 결과/이미지 404,
  Mock R2 다운로드 중 membership 철회 시 현재·다음 이미지 요청 404/본문 미반환 확인.
- 직접 감사 호출의 시험 하네스는 LOGIN 기본 읽기 전용 설정과 맞지 않아 실패했다.
  최종 검증은 실제 Repository가 명시적 READ WRITE를 설정하는 경로로 수정해 통과했다.
  서비스 권한·SQL·감사 조건을 완화하지 않았다. 임시 PostgreSQL 서버는 모두 종료했다.

이는 별도 통합 시험 사본의 결과이며 #78을 #69에 실제 병합한 결과가 아니다.
기존 공유 DB 업그레이드 실행과 실제 로그인 계정·R2·RC2 연동 시험은 수행하지 않았다.
