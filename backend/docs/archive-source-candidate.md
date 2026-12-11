# Archive 입력의 영속 등록·조회 후보

## 목적과 범위

#69의 합의된 비공개 원본·원접수자 인가·fixture 해시 연결을 Backend/Supabase 내부 구현으로 제공한다. 생산자는 Backend 등록 프로세스, 소비자는 기존 `ExecutionProducer`와 Image/Infra 입력 사전 점검이다. Backend 보안, Image의 실제 디코더·릴리스 매핑, Infra의 비공개 파일 전달·제한 LOGIN, Frontend의 기존 공개 데이터 비노출 회귀가 리뷰 대상이다.

변경은 신규 서비스·테스트·Migration·이 문서와 권한 검토 문서뿐이다. 기존 owner/executor의 grants, 운영 worker, 공통 계약, 다른 pipeline을 수정하지 않는다. 신규 역할만을 대상으로 기존 public 테이블에 SELECT 정책을 추가한다. Migration 후보는 아직 공유 환경에 적용하지 않았다. 공유 ERD/SECURITY의 정식 반영은 별도 공동 검토이며 이 문서가 공통 계약을 확정하지 않는다.

## 저장 및 인가

- `archive_source.assets`: JPEG의 매장·등록자·opaque blob UUID·실제 SHA/길이/치수·승인 릴리스 UUID·철회 시각. 공개 대표 이미지와 분리한다. 파일이나 Base64는 DB에 저장하지 않는다.
- `archive_source.bindings`: 실제 #66 작업·revision 1·원본·원접수자·고정 Image ID/revision 1·엔진 pin·명시적인 담당자 Auth UUID·릴리스/요청 SHA·동결 스냅샷/제출 SHA·fixture job 및 검토된 사실 매핑·철회 시각. 이 스키마 전체가 Archive 전용이다. `brief_applied=false`, `publish_eligible=false`, `generation_calls=0`인 입력 사전 점검으로만 해석한다. 실제 접수·생성·저장 성공 영수증이 아니다.
- 최초 등록은 별도 `quokka_archive_registrar_login`, 조회는 별도 `quokka_archive_reader_login`을 사용한다. NOLOGIN 그룹과 NULL 비밀번호 LOGIN을 분리하며 자격증명 공급·TLS pool 구성은 Infra와 별도 진행한다.
- 매 트랜잭션 역할·상속·우회 권한·소유권·컬럼 grants·RLS/FORCE RLS를 감사한다. 내부 프로세스가 검증한 actor UUID를 transaction-local 문맥으로 지정한다. HTTP 본문·GitHub ID를 인증 정보로 사용하지 않는다. registrar는 신뢰하는 관리 조립에만 주입하며 점주 요청에 노출하지 않는다.
- 등록·조회는 원접수자이면서 현재 활성 membership인 사용자만 가능하다. 공동 관리자의 이 입력 조회는 이번 Archive 원본 handoff에 제공하지 않는다. 일반 실행 DTO 조회 정책과 혼동하지 않는다.
- 같은 등록은 멱등하게 대조하고 변경된 Image ID·원본·담당자·fixture·지문은 충돌로 거부한다. 새 ID로 기존 Image ID를 재사용할 수 없다. 원본/바인딩은 불변이며 철회는 되돌릴 수 없다. 기존 public 업무 테이블에는 trigger를 추가하지 않는다.

## 조립

`ArchiveSources(pool, read_blob=..., verify_bytes=..., approved_engines=..., registrar=...)`를 생성한다.

`approved_engines`는 서버가 독립적으로 승인한 `{store_uuid: EnginePin}` 사전이며 필수다. 등록 요청의 engine에서 이 목록을 만들면 안 된다. 승인된 Archive ImageRoute와 같은 운영 설정에서 공급하고, 생성 시 사본을 고정한다. 초기 원본 조회 전 및 등록 트랜잭션 안에서 실제 작업의 store_id에 대한 version/SHA를 대조한다. 읽기에도 적용하므로 현재 승인 목록에서 빠진 pin의 기존 바인딩은 차단된다. 새 설정 적용·pin 변경은 별도 승인된 서버 구성으로 진행한다. 이번 변경은 공통 엔진 레지스트리나 운영 DB 설정을 추가하지 않는다.

1. 실제 #66 접수 경로로 생성된 작업이 필요하다. 이 서비스는 메뉴·영업·Auth 계정·membership·작업을 자동 생성하지 않는다. 시험 매장 식별자나 담당자를 하드코딩하지 않는다.
2. `ApprovedFixture`에는 인증 다운로드·외부 체크섬 확인을 마친 릴리스 request 원문 bytes, 신뢰하는 release UUID/요청 SHA/사진 SHA, `FixtureFacts`를 제공한다. 생성자에 임의 해시를 넣는 것은 승인 절차가 아니다. 서비스 인증·권한이 없는 클라이언트에게 생성자를 노출하지 않는다.
3. `FixtureFacts`는 해당 릴리스에서 검토한 대표 메뉴명·KRW 가격·시간대 포함 시작/종료·장소의 명시적 매핑이다. 고정 X-024의 `product`, `year`, `business.price/date/time/place`와 검토된 매핑을 먼저 대조한다. 지원 형식은 원 단위 정수/쉼표 가격, `12월 12일(토)` 형식 날짜, `17:00–21:00` 또는 하이픈 시간 범위, 한국 시간의 같은 날짜다. 다른 형식·익일 영업·요일/금액/장소 불일치는 추정하거나 보정하지 않고 거부한다. 전체 Image 스키마를 복제하지 않으며 릴리스의 사실 필드만 소비한다. 등록 시 기존 작업의 단일 선택 메뉴·대표 메뉴·동결 회차와도 정확히 대조한다. 고정 릴리스 request의 전체 job은 원문과 비교·저장하고 Brief는 그 `job.design_brief`를 사용한다.
4. `read_blob(blob_id, remaining=...)`는 서버 승인 저장소의 불변 객체를 UUID로 읽는 async 함수다. 제공된 `PrivateJPEGFiles(approved_private_root)`는 서버 전용 디렉터리의 `<blob UUID>.jpg`를 최대 10MiB까지만 읽고 경로 이탈·심볼릭 링크·비정규 파일·읽기 중 교체/크기 변경을 거부한다. 파일 I/O는 thread로 이동하며 event loop를 막지 않는다. 디렉터리는 클라이언트가 쓸 수 없는 권한이어야 한다. 원본을 해당 비공개 위치에 전달하고 UUID 이름으로 보존하는 실제 절차는 Infra와 별도 실행한다. URL·파일 경로를 사용자에게 받지 않으며 다운로드·복사·R2 쓰기 fallback은 없다. 다른 저장소를 사용하면 동일한 제한을 갖춘 읽기 함수를 명시적으로 주입한다.
5. `verify_bytes(asset, bytes, content_type=..., content_length=...)`에는 Image 소유 실제 디코딩 검증 함수를 동기 주입한다. MIME/JPEG 전체 디코딩·길이·SHA·치수 검증을 수행해야 한다. 이 서비스의 JPEG magic 검사는 디코딩을 대신하지 않는다. 서비스 자체에서 Pillow를 설치하거나 Image 코드를 복제하지 않는다.
6. `registrar.register(actor, job_id=..., asset_id=..., blob_id=..., image_job_id=..., handler_id=..., engine=..., fixture=..., byte_length=..., width=..., height=..., remaining=...)`를 호출한다. 실제 바이트 I/O 전과 저장 시 권한을 확인한다. 외부 I/O 동안 DB 트랜잭션을 유지하지 않는다.
7. 조회용 pool로 만든 `reader.resolver(verified_actor)`를 기존 Archive `ExecutionProducer`의 source resolver로 주입한다. 반환값은 기존 `PreparedExecution`이며 `can_generate=False`다. `purpose='generate'`는 거부한다. 원본을 읽기 전/후 DB의 현재 권한·철회·불변 바인딩을 다시 대조하고 해시와 fixture facts를 확인한다. 같은 고정 Image ID와 SNS/landing attempt 1만 제공한다.

   revision 단위 Producer.preflight는 `RevisionBinding`을 전달하므로 resolver는 이를 직접 받는다. 채널별 `Binding`도 허용하되 attempt 1만 받으며 receipt의 채널 attempt 검증은 그대로 유지한다. revision 조회에서 존재하지 않는 attempt를 읽지 않는다.
8. 운영 `ExecutionWorker`의 Archive 차단을 유지한다. 이번 입력 연결로 Image POST·LLM 호출·R2 PUT·confirmed revision·SNS 게시를 활성화하지 않는다.

`reader.preflight(actor, binding, remaining=...)`는 읽기 전용 대조 후 요청된 `record`, `photo_asset`, `validated_brief`, 고정 Image ID, 담당자 UUID 및 출처/Archive 플래그를 반환한다. 자동 출력·파일 저장·외부 전송은 하지 않는다. 비공개 인계 채널과 전달 여부는 별도로 확인한다.

실제 접수 자료가 필요한 별도 승인 경로에는 `reader.authorized_submission(actor, binding, handler_id=..., authorize=..., remaining=...)`를 사용한다. 서버의 필수 async authorize callback이 실제 접수 승인을 엄격한 True로 확인해야 하며, handler_id가 저장된 단일 담당자와 같고 현재 매장 인가·승인 엔진·고정 Image ID·제출 지문이 계속 일치해야 한다. 승인 뒤 원본 상태를 다시 검사하고 `PreparedExecution.submission`의 사본과 저장된 fingerprint/ID를 반환한다. 읽기 전용 preflight에는 submission을 추가하지 않는다. 이 함수도 POST/R2 쓰기나 접수권 소비를 수행하지 않는다. 실제 호출자는 아래 영속 단일 dispatch 승인 경로를 거쳐야 하며, 저장된 담당자 UUID만으로 권한을 얻지 않는다. 응답 유실 후 같은 ID 조회 원칙을 유지한다.

## 영속 단일 접수권 후보

생산자는 별도 승인된 Backend 시험 접수 조립이며, 소비자는 단일 접수 담당자의 제출/동일 ID 조회 분기다. 신규 [Migration](../../supabase/migrations/202612110003_archive_dispatch.sql)은 기존 Archive 입력 Migration 다음에 적용한다. 실제 환경에는 아직 적용하지 않았다. 기존 worker나 Image wire 계약을 바꾸지 않는다.

- 승인 발급은 `ArchiveDispatch(approver_pool, reader, approver=True).approve(actor, binding, handler_id=..., expires_at=..., authorize=..., remaining=...)`로 수행한다. 서버의 명시적인 실제 접수 승인 정책을 거쳐야 하며 만료 시각도 신뢰하는 서버가 정한다. `archive_dispatch.approvals`에는 실제 작업·원접수자·고정 Image ID·담당자·제출 지문·승인 기한을 불변 저장한다. 동일 승인 재확인은 멱등하지만 ID/기한을 바꾼 재발급은 허용하지 않는다. 원본 등록이나 preflight가 자동으로 승인 행을 만들지 않는다.
- 소비는 별도 `ArchiveDispatch(dispatcher_pool, reader).claim(...)`로 수행한다. 매번 현재 승인 엔진·원본 bytes·스냅샷/제출 해시를 검사하고, SQL 안에서 원접수자·활성 membership·매장·원본/바인딩 철회를 다시 확인한다. 관련 행의 SHARE lock을 커밋까지 유지하므로 먼저 잠근 권한 철회가 커밋되면 오래된 인가로 소비하지 못한다. 외부 I/O 동안 DB lock을 잡지 않는다.
- 고정 Image ID당 `consumptions` PK 하나와 승인 행의 잠금으로 한 호출만 소비한다. **소비 COMMIT 응답까지 성공한 호출만** `action=submit`과 비공개 submission을 받는다. 재호출·동시 패자·프로세스 재시작은 `action=lookup_only`와 같은 Image ID만 받고 submission을 받지 않는다. 수신한 submit 자료는 해당 호출에서 최대 한 번만 사용하며 새 권한으로 보관/재생하지 않는다.
- 커밋 응답 유실은 `ARCHIVE_DISPATCH_UNCONFIRMED`다. 승인 여부를 추측하거나 submission을 반환하지 않는다. 실제 커밋 전 실패는 롤백되고, 실제 커밋 후 유실은 다음 호출에서도 조회만 허용한다. 소비 직후 중단되어 실제 POST가 0건일 수도 있다. 이 경우에도 소비를 회수하거나 다른 Image ID로 바꾸지 않는다. 같은 ID의 404·응답 유실도 재제출 근거가 아니다. 정확히 한 번의 원격 전달을 보장하는 기능이 아니다.
- `lookup_only`는 Image 조회 결과가 아닌 Backend의 다음 동작 제한이다. 실제 상태 대조는 별도 승인된 호출자가 같은 ID로 `ImageClient.status`를 호출한다. 조회 실패나 PUBLISHED만으로 생성·저장 성공을 추측하지 않는다. 이번 구현은 Image POST/GET·R2 쓰기·HTTP Router를 조립하지 않았다.
- approver와 dispatcher는 별도 제한 LOGIN이다. 승인 역할은 소비할 수 없고 소비 역할은 승인할 수 없다. 양쪽 모두 업무/Archive 테이블 직접 접근·UPDATE/DELETE가 없다. 신규 스키마 함수만 실행한다. 사용자 인증은 이 시스템 SQL 역할과 별개로 신뢰하는 조립에서 검증한다. `actor`와 `handler_id`를 HTTP body나 GitHub ID에서 인증 근거로 가져오면 안 된다.
- SQL 함수는 postgres 소유 `SECURITY DEFINER`, 고정 `search_path=pg_catalog`, 정적 qualified SQL, 고정 입력 바인딩 검사를 사용한다. 신규 테이블은 FORCE RLS이고 직접 접근 정책이 없다. 이 함수 경로는 의도된 제한 시스템 권한 상승이며 일반 사용자 RLS 통과로 보고하지 않는다. 원본 조립과 달리 접수권 SQL 감사는 직접 테이블 권한이 전혀 없는지와 두 역할의 함수 실행 권한 분리를 검사한다. 관련 리뷰는 Backend(인가·원자성·비밀 비노출), Infra(별도 TLS pool/Secret), Image(고정 ID 조회·접수 경계)다.

승인 철회가 필요하면 기존 원본/바인딩 철회 또는 승인 기한으로 소비를 차단한다. 소비 이력 삭제·접수권 초기화·자동 lease 회수는 없다. 소비 커밋 후 권한 철회가 이미 시작된 원격 요청을 취소한다고 보장하지 않는다. 실제 공유 환경 승인 등록·고정 ID/담당자 합의·Image 접수/R2 쓰기 허가는 이번 구현에 포함되지 않는다.

원본 파일의 실제 private 저장소 준비, 메뉴/회차의 비공개 등록, 실제 사용자·담당자 및 고정 Image ID 확정, 공유 DB 적용은 여전히 실행 시 필요한 준비 항목이다. 후보 코드 완료와 실제 …5202 데이터 준비 완료를 구분한다. registry 조회 이후 원격 호출 중 권한이 바뀌는 것을 취소할 수 있다는 보장은 없다.

## 검증 명령

Python 3.12, #69 clone 루트에서:

```text
python -B backend/scripts/check.py
python -B backend/scripts/test_archive_source_postgres.py --bin-dir <existing-postgresql-bin>
```

단위 테스트와 localhost TLS PostgreSQL은 합성 JPEG bytes·가짜 디코더·합성 release를 사용한다. 실제 Image wheel 디코딩이나 실제 릴리스 일치를 검증했다고 보고하지 않는다. PostgreSQL 스크립트는 기존 공개/대표 이미지/점주 회귀, 신규 역할과 RLS, Migration rollback, 등록 충돌, 원접수자 제한, 재시작, 철회, 권한 증가의 fail-closed를 확인한다. 실제 서비스·공유 DB·사진·JWT·모델·R2를 사용하지 않는다.

2026-12-11 리뷰 수정 검증: Backend 488개(Archive 11개·HTTP 어댑터 42개 포함), ComfyUI Mock 7개, pip check 통과. localhost TLS PostgreSQL에서 실제 DB resolver→기존 ExecutionProducer.preflight의 RevisionBinding 직접 연결, 모의 readyz GET 1건, 미승인 pin의 등록 전/트랜잭션 내 차단·원본/바인딩 INSERT 0건, 승인 목록 변경 후 기존 조회 차단, 명시 승인/담당자 검사를 거친 읽기 전용 submission 인계를 확인했다. 기존 공개/이미지/점주 회귀 및 임시 서버 종료도 확인했다. 실제 Image 접수·R2 쓰기·LLM 호출은 0건이다. 실제 wheel/JPEG 검증은 이번 합성 테스트의 결과로 주장하지 않는다.

영속 접수권 보완 검증: Backend 493개(신규 접수권 단위 5개)·Mock 7개·pip check 통과. 새 localhost TLS PostgreSQL에서 Migration 원자 rollback, 미승인 소비 거절, 동일 승인 멱등 확인/기한 변경 충돌, 동시 소비 1건, 재시작 후 lookup_only, 소비 커밋 전 rollback과 커밋 후 응답 유실, DB 시각 기준 만료, 소비와 동시 membership 철회 직렬화, 역할 분리·직접 조회/삭제 금지·과권한 fail-closed를 확인했다. 기존 공개/이미지/점주/Archive 회귀도 통과했고 임시 서버를 종료했다. 실제 Image 접수·R2 쓰기·LLM 호출·공유 DB 적용은 수행하지 않았다.
