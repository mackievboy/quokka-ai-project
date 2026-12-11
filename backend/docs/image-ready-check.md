# RC2 읽기 전용 사전 점검

`scripts/check_image_ready.py`는 운영자가 명시한 프로필과 검증된 Image 인계 패키지로
인증 `GET /readyz` 한 번만 수행한다. .env, DB, executor, ImageClient, 작업 ID,
runtime pin 저장소, 생성/접수/재시도/회수 경로를 사용하지 않는다.
서버 기동·라우팅 변경·DB 적용을 수행하지 않는다.

## 인계와 담당

Backend 수신·연결 담당은 유찬혁(jins091125-gif), Infra는 seolwoom,
Image 패키지·콜백 담당은 hwangsiiii다. 실제 Mac 기동 담당과 준비 시점은 Infra/Image가 확정한다.
Image가 제공한 ZIP/SHA-256과 내부 40개 파일·CRC·RC2 release.json pin은 수신 확인했다.
실제 시험 매장 UUID↔scope·HTTPS origin/CA·Secret 참조의 인계 위치와 값은 아직 미확정이다.
fixture에 있는 매장 UUID나 개인 로컬 경로를 실제 공동 시험 승인 설정으로 채택하지 않는다.

코드/검증기는 기존 비공개 Release로 수신한다. 환경 설정·서비스 인증 참조는 기존
비공개 팀 채널 또는 Infra가 승인한 Secret 저장소로 Backend/Infra가 동일하게 전달받는다.
실제 값이나 인증정보를 PR, 명령줄 인자, 실행 출력에 올리지 않는다.
PR에는 담당자·인계 여부·검증 가능 시점·안전한 검사 결과만 기록한다.

## 실행 조건

1. 승인 호스트 운영자가 실제 Mac readiness와 시작 시 부작용을 확인하고 서버를 기동한다.
   RC2 admission 파일이 closed이며 상태 경로는 RC1과 분리되어 있어야 한다.
   호스트의 Python/Swift/Docker·모델 접근 요구사항은 Image 인계 문서에 따른다.
   이 점검 도구는 Backend Python 3.12에서 실행한다. 호스트 환경을 변경하지 않는다.
2. ZIP의 승인 SHA-256, GitHub 첨부 digest와 체크섬 파일을 먼저 대조한다. 전체 인계 패키지는
   관리자가 통제하는 별도 비공개 디렉터리에 안전하게 풀고 Image 의존성을 격리 준비한다.
   도구는 내부 manifest를 대조한 후 실제 ReadbackValidation을 import한다.
   체크섬은 게시자가 승인됐음을 대신하지 않는다. 신뢰하지 않는 패키지는 실행하지 않는다.
   import와 모든 전이 의존성은 Image가 검토한 코드여야 하며 라이브 패키지 import는 아직 미검증이다.
3. 아래 항목만 가진 JSON 프로필을 저장소 밖의 제한된 파일로 만든다. 모든 값은 Infra/Backend가
   명시적으로 승인한 값이며 샘플 fixture나 응답에서 학습하지 않는다.

| 키 | 값/책임 |
|---|---|
| origin | Infra 승인 HTTPS 기본주소. query/userinfo 금지 |
| ca_file | 승인 CA 파일의 절대 경로. 인증서/hostname 검증 비활성화 금지 |
| token_file | 서비스 Bearer 토큰만 든 제한 파일의 절대 경로. 점주 JWT 사용 금지 |
| token_expires_at | 서버가 승인한 timezone-aware 만료 시각. CLI 시각이 토큰을 발급/연장하지 않음 |
| store_id, scope | 승인된 UUID↔Image scope 매핑 |
| engine_version, engine_sha256 | 사전에 승인한 엔진 pin |
| runtime_revision, runtime_sha256 | 사전에 승인한 RC2 release.json pin |
| timeout_seconds, connect_seconds | Infra와 맞춘 양수 예산. connect는 전체 이하 |
| max_response_bytes | Infra와 맞춘 JSON 응답 상한 |

프로필은 추가 키·중복 키를 거부하고 키/파일 오류를 원문 없이 실패 처리한다.
입력 파일과 인계 디렉터리는 관리자가 변경을 통제하고 실행 중 교체하지 않아야 한다.
도구는 키 발급·Secret 다운로드·환경 탐색·의존성 설치를 하지 않는다.

```text
python -B backend/scripts/check_image_ready.py --profile <private-profile.json> --verified-handoff-root <verified-complete-handoff>
```

서비스 자격증명·네 요청/응답 bind pin 및 두 런타임 응답 pin, 단일 HTTP 200을 검사한다.
본문은 status=ready, mode=personal-live, engine_version 일치,
new_generation_admission이 정확히 false, simulated_transport가 정확히 false여야 한다.
실제 Image ReadbackValidation은 store/engine 확인에 필요한 route를 두 검증 문맥으로 받는다.
가상 job/revision binding을 만들지 않는다. 콜백은 동기식 strict True를 반환해야 한다.

성공 출력은 검사별 boolean만 포함한다. private 응답·origin·scope·token·내부 오류를 출력하지 않는다.
redirect·환경 proxy·cookie·HTTP 자동 재시도는 기존 ServiceHTTP에서 차단한다.
실패 시 설정을 임의 변경하거나 생성/접수 POST로 우회하지 않는다.

## 검증 범위

Backend Mock 검증은 단일 GET·인증 헤더, 네 bind/두 runtime pin 누락·중복, 만료 토큰 HTTP 0건,
접수 열림·simulation·잘못된 mode/engine/boolean 거부, 콜백 실패·redirect 차단을 포함한다.
Mock 통과는 실제 ReadbackValidation import나 공동 환경 TLS/인증/readyz 통과를 의미하지 않는다.
실제 프로필과 기동이 준비되기 전 CLI를 실서비스에 실행하지 않는다.
