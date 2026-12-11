# X-024 개발 시연 재배포와 검증

X-024 비게시 결과 시연을 운영하는 Infra 절차다. 공유 개발 VM의 발급 명령, 읽기 전용 결과 API, Cloudflare의 `quokka-foodtruck-dev` 웹만 다룬다. 시연은 이미 승인한 X-024 접수 한 건과 비공개 저장본을 사용한다.

## 준비와 배포 범위

- 승인된 Backend 이미지와 Frontend 소스 리비전을 먼저 기록한다. Backend 후보는 archive 결과와 이미지 메타데이터 조회를 포함해야 하고, Frontend 후보는 이메일 코드 로그인, 비게시 결과 화면, `frontend/deploy/wrangler.x024-dev.json`을 포함해야 한다. 기존 개발 배포를 검증한 시점의 결과 서비스는 `quokka-owner-result:pr69-84016200-archive-reader1`이었다.
- 필요한 리비전과 배포 정의가 확보되지 않았으면 현재 개발 배포로 시연한다. Backend와 Frontend 소스의 병합은 각 담당 PR에서 진행한다.
- 새 개발 배포 전 VM 컨테이너 이미지 ID, 프록시 구성, Cloudflare 활성 Version ID를 기록해 되돌리기에 사용한다. 테스트 계정의 실제 코드·로그인 토큰·DB DSN·R2 키는 작업 증적에서 제외한다.
- 새 DB Migration, DB 역할·권한, 시험 데이터와 R2 객체는 이 재배포 절차의 적용 대상에서 제외한다. 새 LLM 호출·GPU 생성·SNS 게시·파이프라인 worker 기동도 별도 범위다.

## VM 테스트 점주 코드 발급

개발 VM의 대화형 SSH 터미널에서 일반 사용자로 한 번 실행한다.

```bash
quokka-issue-x024-otp
```

코드는 터미널의 임시 화면에 표시되며 Enter 또는 45초 뒤 화면에서 지워진다. 45초는 표시 시간이며 Supabase에서 적용하는 로그인 코드 유효기간과는 별개다. 한 사람이 로그인한 뒤 다음 사람의 코드를 발급한다. 같은 계정의 새 코드는 이전의 미사용 코드를 교체한다. [Supabase Auth 토큰 교체 구현](https://github.com/supabase/auth/blob/master/internal/models/one_time_token.go)

명령은 루트 소유 설정에 지정한 기존 합성 계정 한 개만 사용한다. 설치 전에 아래 전제 조건을 읽기 전용으로 확인한다.

- `/etc/quokka-owner-result/x024-otp-account.json`은 `root:root`, `0600`이며 `user_id`와 `email`에 승인된 기존 Auth UUID와 합성 이메일을 지정한다. 이 파일의 실제 값은 VM에서 관리한다.
- 기존 개발 VM 프로젝트의 `.env`에는 지정 개발 프로젝트의 `SUPABASE_URL`과 서버 전용 `SUPABASE_SECRET_KEY`가 있어야 한다. 파일 내용이나 키를 터미널에 출력하지 않는다.
- VM에는 Python 3, OpenSSL, 기존 개발 VM 관리자의 sudo가 필요하다. 설치 때문에 sudo 정책이나 인증 관리 권한을 확대하지 않는다.

승인된 소스의 SHA-256과 배포할 파일을 대조한 뒤 개발 VM에서 설치한다.

```bash
sudo -n install -o root -g root -m 0755 \
  infrastructure/x024-archive/issue_owner_otp.py /usr/local/bin/quokka-issue-x024-otp
sudo -n /usr/local/bin/quokka-issue-x024-otp --check-account
```

`--check-account`는 Supabase에서 기존 계정의 ID와 이메일 인증 상태만 확인한다. 실제 발급은 기존 계정용 Admin 코드 응답을 사용하며 메일을 보내지 않는다. 발급 값은 RSA-OAEP 암호문으로 sudo 경계를 지나 호출자의 터미널에서만 복호화한다. 코드를 파일, 명령 인자, stdout, stderr에 쓰지 않는다. 호스트를 다시 설치할 때도 기존 테스트 계정 설정만 사용한다. [Supabase Admin API](https://supabase.com/docs/reference/python/auth-admin-generatelink)

## 개발 VM 결과 조회 API 재배포

1. 적용 승인된 결과 API 이미지와 배포 매니페스트의 해시 또는 Git 리비전을 확인한다. 현재 `quokka-owner-result-dev-archive`의 이미지 ID, 상태, 재시작 정책, 읽기 전용 마운트, 연결 네트워크를 기록한다. 아래 명령은 환경변수 값을 출력하지 않는다.

   ```bash
   sudo -n docker inspect --format '{{.Image}} {{.State.Status}} {{.HostConfig.RestartPolicy.Name}}' \
     quokka-owner-result-dev-archive
   sudo -n docker inspect --format '{{range .Mounts}}{{printf "%s readOnly=%t\n" .Destination (not .RW)}}{{end}}' \
     quokka-owner-result-dev-archive
   ```

2. 승인된 매니페스트로 후보 서비스를 기존 개발 네트워크에 별도로 기동한다. 기존 읽기 전용 DB 설정과 Supabase CA, `OWNER_RESULT_R2_CONFIG_FILE`의 비공개 R2 읽기 설정을 읽기 전용으로 연결한다. 후보 서비스의 헬스, 검증 TLS, 조회 역할과 비공개 이미지 메타데이터 조회를 확인한 뒤 개발 HTTPS의 **결과·이미지 GET**만 후보로 전환한다. 기존 점주 접수·작업·이력과 공개 조회·대표 이미지 upstream은 기존 구성으로 유지한다.
3. 프록시 구성을 사본으로 보관하고 `nginx -t`가 통과한 뒤 설정을 다시 불러온다. 결과 인증이나 기존 경로가 실패하면 보관한 프록시 구성을 복구하고 기존 컨테이너로 라우팅한다. DB와 R2 상태는 그대로 두고 롤백 후 같은 읽기 검증을 반복한다.

## Cloudflare 개발 웹 재배포

Frontend 담당자가 승인한 시연 소스에서만 실행한다. Node 24를 사용하고, 개발 빌드에 `EXPO_PUBLIC_AUTH_MODE=supabase`, `EXPO_PUBLIC_DEV_ARCHIVE_REVIEW=1`, 기존 개발 프로젝트 URL과 공개용 Supabase 키, 기존 개발 웹 콜백을 설정한다. Worker 대상은 `quokka-foodtruck-dev` 한 곳이고 `frontend/deploy/wrangler.x024-dev.json`의 정적 파일 경로는 `frontend/dist/x024-dev`여야 한다.

```bash
cd frontend
npm ci
npm run typecheck
npm run test:auth-integration
npm run test:owner-api-integration
node --disable-warning=MODULE_TYPELESS_PACKAGE_JSON scripts/validate-archive-review.mjs
npx --no-install expo export --platform web --output-dir dist/x024-dev
cd ..
```

승인된 계정의 Worker Scripts 쓰기 권한으로 로그인한다. 버전 상태와 dry-run 출력에서 대상과 정적 파일을 확인한 뒤 배포한다.

```bash
npm exec --package=wrangler@4.173.1 -- wrangler deployments status --config frontend/deploy/wrangler.x024-dev.json
npm exec --package=wrangler@4.173.1 -- wrangler deploy --dry-run --config frontend/deploy/wrangler.x024-dev.json
npm exec --package=wrangler@4.173.1 -- wrangler deploy --config frontend/deploy/wrangler.x024-dev.json
```

배포 후 아래 검증을 수행한다. 회귀가 생기면 앞에서 기록한 정상 Version ID로 `wrangler rollback <VERSION_ID> --config frontend/deploy/wrangler.x024-dev.json`을 실행하고 같은 경로를 다시 확인한다. 배포 작업 후 Wrangler 세션도 로그아웃한다. [Wrangler 배포와 롤백 명령](https://developers.cloudflare.com/workers/wrangler/commands/workers/)

## 배포 후 확인표

| 확인 | 기대 결과 |
| --- | --- |
| 공개 목록·상세·대표 이미지 및 기존 점주 접수 라우팅 | 승인된 개발 스모크 대상에서 배포 전후 응답과 upstream이 동일하다. 접수 경로는 인증 차단으로 점검해 새 행 생성을 피한다. |
| 결과·이미지 GET에 인증 없음 | `401`과 `no-store`가 반환된다. |
| 테스트 점주 이메일 로그인 | [개발 결과 화면](https://quokka-foodtruck-dev.soulflight.workers.dev/dev/owner/archive-review)에서 로그인 후 X-024 비게시 revision 1의 캡션·해시태그·랜딩 소개가 표시된다. |
| SNS 최종·앱 썸네일·랜딩 이미지 | 세 이미지가 `200`으로 표시되고, 파일이 승인 원본과 MIME·바이트 수·SHA-256이 일치한다. |
| 타 매장 경로 또는 권한 없는 사용자 | 기존 테스트 권한 범위에서 결과와 이미지가 `404`다. 별도 테스트 사용자를 확보하지 못한 경우 타 매장 경로와 DB의 비회원 차단을 각각 기록한다. |
| 결과 조회 `503` | 검증 환경의 Mock 또는 자연 발생한 실제 `503`에서 지연 안내와 **다시 시도**가 보인다. 버튼을 눌러 결과와 이미지 조회가 회복되는지 확인한다. 공유 API의 장애를 강제로 만들어 확인하지 않는다. |
| 로그아웃 | 점주와 Wrangler 세션을 각각 로그아웃한다. 결과 화면 재접속 시 로그인 안내가 보인다. |

## 찬혁님과 확인할 Migration 항목

- 공유 개발에 적용한 `202612110001_ad_owner_result_assets.sql`은 점주 이미지 메타데이터 조회용이고, [PR #69의 `202612110001_archive_sources.sql`](https://github.com/mackievboy/quokka-ai-project/blob/2db2e58139926a7d5afd0a6d985d22fcc15f940b/supabase/migrations/202612110001_archive_sources.sql)은 Archive 입력 소스용이다. 서로 다른 SQL에 같은 버전 번호가 있다.
- 공유 개발에 실제 적용한 파일의 해시·순서와 Migration 이력을 확인하고, 빈 DB에서 적용할 순서와 기존 개발 DB의 이력을 대조한다. `202612110002_ad_x024_archive_review.sql` 등 후속 파일의 의존성을 같이 확인한다.
- 이미 적용된 번호의 보존, 새 파일에 부여할 고유 번호, 필요 시 이력 정합성을 맞출 별도 절차를 Backend 담당자와 합의한다. 번호·SQL·DB 이력 변경은 별도 작업으로 남긴다. [Supabase Migration 가이드](https://supabase.com/docs/guides/deployment/database-migrations)
