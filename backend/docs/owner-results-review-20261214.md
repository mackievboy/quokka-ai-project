# 점주 결과 조회·SNS 준비 호출 통합 검증 (2026-12-14)

#78의 [리허설 증빙 보충](https://github.com/mackievboy/quokka-ai-project/pull/78#issuecomment-7684313543)에 이어,
Backend가 보존 가능한 새 래퍼로 독립 검증한 기록이다. #73의 신규 준비 호출 Migration도 포함한다.
삭제된 Infra 래퍼의 실행이나 공유 DB 보관본 복원 결과를 재현했다고 해석하지 않는다.

## 고정 소스와 결과

| 대상 | 검증 커밋 |
|---|---|
| #69 실행·Archive | `20784bd344d46006bcb9ae10705a7fec22dda477` |
| #73 SNS | `bee583818d85f98b797f25ac251560b66de83238` |
| #78 결과 조회 | `8b122d2aecdb21ca97ce6c002c1945ec789254eb` |

Python 3.12.10·PostgreSQL 17.12·Windows에서 아래 검증을 통과했다.

- Backend **590개**, ComfyUI Mock **7개**, pip check.
- 최신 SNS의 localhost TLS DB 회귀: 동시 예약, COMMIT 응답 유실·재시작 복구, 불변/RLS,
  승인·원본 변경 차단, 응답 유실 후 자동 재게시 차단. 게시 호출은 Mock이다.
- 통합 래퍼의 주요 검사 **15건**. 선행 public/thumbnail/owner DB 회귀도 실행한다.
- 공개 CLI의 도움말·AST, 기존 출력/허용 경로 밖 출력 거절, `-O` 실행 거절.
- 임시 DB 종료, 임시 비밀파일 제거, 실행 래퍼·실행 SQL·전체 시험 사본의 지문 일치.

Linux 실행은 이번에 수행하지 않았다. POSIX용 비밀파일 권한은 `0600`으로 생성한다.

## 검증한 경계

기존 환경을 나타내는 합성 DB는 선행 public/thumbnail/owner 뒤에 다음 6개가 적용된 상태다.
실제 공유 DB의 최신 상태를 조회하거나 덤프를 복원한 것은 아니다.

`202612100001 → 202612100002 → 202612100003 → 202612100004 → 202612110001 → 202612110002`

미적용 6개는 한 transaction에서 다음 순서로 추가했다.

`202612110000 → 202612110003 → 202612110004 → 202612110005 → 202612110006 → 202612140001`

1. 원본 SQL은 보존하고 실행 사본의 정확히 한 개씩인 최상위 `BEGIN;`·`COMMIT;`만 제거한다.
   `psql -X --single-transaction --set=ON_ERROR_STOP=1 --file ...`로 실행한다.
   원본/변환 SQL/합친 배치 해시는 구분한다.
2. dispatch/Archive, SNS 후속/기본, 신규 calls/SNS 선후를 뒤집은 세 경우가 모두 실패·롤백됐다.
   모든 파일과 카탈로그 검사 직후, 바깥 COMMIT 전 `SELECT 1/0`을 주입한 경우도 전체 롤백됐다.
3. 각 실패 뒤 스키마·관계·컬럼/default·함수·제약·인덱스·트리거·정책·ACL·역할/상속/설정·
   sequence 값·전체 합성 테이블 데이터의 지문이 적용 전과 같다. 비밀번호·통계·OID 할당 카운터는 제외한다.
4. 기존 6개 상태, 롤백 후, 정상 업그레이드 후 모두 실제 제한 reader LOGIN으로 결과/이미지
   HTTP 200/no-store. 내부 객체 키·저장 영수증은 결과 JSON에 노출되지 않는다.
5. 가짜 JWKS를 이용한 실제 JWT 서명 검증을 연결했다. 무인증은 두 GET 모두 401/no-store,
   서명된 합성 비회원은 404/no-store이며 R2 GET 추가 0건이다.
6. 가짜 R2 handler에서 실제 DB metadata 변경을 commit하면 현재 이미지 요청 503/no-store,
   본문 차단. 정상 metadata 복원 후 재조회된다. R2 503 이후에도 정상 재조회된다.
7. 다운로드 중 실제 DB membership 철회 commit 시 현재 이미지부터 404/no-store,
   이후 결과/이미지도 404이며 추가 R2 읽기와 비공개 본문 반환이 없다.
8. 호환 executor/publisher 및 Archive reader/registrar/approver/dispatcher의 실제 LOGIN과
   정상 Repository transaction에서 exact privilege 감사를 통과한다.
9. Archive의 일반 admission worker 진입·execution heads INSERT와 결과 reader의 raw receipts
   SELECT를 거절한다. 최신 SNS 예약은 동시 3건이 같은 ID 한 행으로 커밋되며, owner/result 역할은 읽지 못한다.
10. 업그레이드 후 실제 SQL/JWT 접수 HTTP 202/no-store, 공개 조회 HTTP 200,
    SNS/Archive FORCE RLS 유지를 확인한다. 공개 조회 시험은 기존 thumbnail 스키마에 맞춰 조립한다.

## 재실행

Git·Python 3.12·기존 PostgreSQL 17의 `initdb/pg_ctl/psql`이 필요하다. 새 DB를 만들 수 있는
로컬 일반 사용자로 실행한다. 도구는 PostgreSQL이나 패키지를 내려받거나 설치하지 않는다.
검증 디렉터리는 이 checkout의 `backend/.venv/` 아래에 새로 지정하며 기존 증빙은 덮어쓰지 않는다.

저장소 루트에서 다음 Git 객체를 먼저 가져온다. 이 fetch만 GitHub 네트워크를 사용한다.
builder와 DB 검증기는 네트워크 fetch를 수행하지 않는다.

```text
git fetch origin 20784bd344d46006bcb9ae10705a7fec22dda477 bee583818d85f98b797f25ac251560b66de83238 8b122d2aecdb21ca97ce6c002c1945ec789254eb
```

PowerShell 예시다. `$python`은 필요한 패키지가 설치된 Python 3.12이고 `$pgbin`은 기존 바이너리 경로다.

```powershell
$python = 'python'
$pgbin = 'C:/path/to/postgresql17/bin'
$review = Join-Path (Get-Location) 'backend/.venv/owner-results-review-new'
& $python -B backend/scripts/build_owner_results_review.py --output $review
# 현재 검증 Python 환경이 없다면 별도 venv에 다음 requirements를 설치한다.
# & $python -m pip install -r "$review/snapshot/backend/requirements.txt"
& $python -B "$review/snapshot/backend/scripts/check.py"
& $python -B "$review/snapshot/backend/scripts/test_sns_publication_postgres.py" --bin-dir $pgbin
& $python -B backend/scripts/verify_owner_results_review.py --review-root $review --bin-dir $pgbin
```

각 명령의 exit code가 0인지 확인하고 실패 시 다음 단계로 넘어가지 않는다. CI나 공유 환경 실행을
자동 등록한 명령이 아니다. PostgreSQL 바이너리 경로를 주는 인자는 외부 DB 연결 문자열이 아니다.
연결 좌표는 래퍼가 만든 localhost 임시 cluster에서만 정해지고 상속된 PG 연결 환경변수를 제거한다.

[builder](../scripts/build_owner_results_review.py)는 고정 Git 객체에서 backend/supabase만 추출한다.
`ad_execution_sql.py` 한 파일은 LF 정규화 후 `git merge-file`로 자동 조합되며 수동 충돌 해결은 없다.
PR 병합을 수행하지 않고 공용 파일/다른 pipeline을 복사하거나 수정하지 않는다.
[검증기](../scripts/verify_owner_results_review.py)는 사본 전체 지문을 먼저 확인하고 별도 새 DB를 띄운다.
도움말이나 import만으로는 DB를 시작하지 않으며 `-O` 실행은 거절한다.

## 공유 증빙

아래 JSON은 이번에 게시한 CLI로 다시 실행한 결과다. 초기 로컬 래퍼의 경로 의존성을 제거하고
새 출력 디렉터리에서 재검증했다. 초기 로컬 시험의 종료된 일정·thumbnail 조립 실수와 그 실패 기록은
로컬에 별도 보존했으며 통과 결과에 포함하지 않았다.
공유 CLI의 첫 시험에서도 이식 중 지역 변수 충돌이 발견돼 수정했고, 그 실패 증빙을 보존한 채
별도 새 디렉터리에서 최종 통합 검증을 통과했다. 단위/SNS 시험 사본과 최종 사본의 `snapshot_files` 지문은 동일하다.

- [소스·원본 SQL 지문](owner-results-review-20261214/source-proof.json): 세 PR 커밋, 파일명과 원본 SQL SHA-256,
  전체 사본 지문, 자동 병합 근거, builder 해시.
- [실행·롤백 증빙](owner-results-review-20261214/integration-proof.json): 실행 래퍼·source manifest 해시,
  원본/변환 SQL·배치 해시, psql exit code, 실패 전후 지문과 15개 검사.
- [종료·불변성 확인](owner-results-review-20261214/cleanup-proof.json): 임시 cluster 종료,
  TLS private key/password 제거, 사본·래퍼·실행 배치 지문 확인.
- [검증 요약](owner-results-review-20261214/validation-summary.json): 명령별 결과와 로컬 로그 지문.

실제 합친 `.sql`·전체 로그·DB 파일은 새 `$review`에 생성되며 Git에 넣지 않았다. 고정 소스와
변환 래퍼로 다시 생성할 수 있고, 공유 JSON의 배치 해시로 실행 SQL을 대조할 수 있다.
실행 proof의 래퍼 해시는 실행 당시 작업 파일 바이트 기준이다. Git blob(LF) 및 CRLF checkout을 구분한다.
데이터 지문은 합성 UUID·시각에 따라 실행마다 달라지며 같은 실행의 rollback 전후를 비교한다.

## 남은 범위

- 삭제된 Infra 원본 래퍼/변환 SQL의 해시는 복구하지 못했다. 이번 것은 별도 보존된 독립 검증이다.
- 공유 DB의 현재 적용 이력·카탈로그, 배포 binary·실계정·실제 R2 HTTP는 미검증이다.
- 봉인 X-024 이미지 3개/Post의 전체 등록·부분 업로드 복구는 이번 추가 시험 대상이 아니다.
  읽기 인가 시험은 direct synthetic fixture이며 실제 봉인 등록 검증으로 확대하지 않는다.
- 실제 executor/publisher 중단·전환, 대상 이미지·일정·백업/복귀 절차는 별도 조율한다.
  신규 Migration/호환 publisher 동시 전환과 기존 executor 전환 조건을 완화하지 않는다.
- 실제 공유 DB 적용·서비스 배포·SNS 게시·병합 승인이 아니다. 기존 사용자 변경은 보존했다.
