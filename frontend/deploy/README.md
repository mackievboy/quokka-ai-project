# X-024 개발 웹 시연

[개발 결과 화면](https://quokka-foodtruck-dev.soulflight.workers.dev/dev/owner/archive-review)에서 **테스트 점주 로그인**을 선택한다. 기존 테스트 점주 이메일과 별도로 발급받은 일회용 코드를 입력하면, 검수된 SNS 캡션·해시태그·랜딩 소개와 SNS 최종 이미지·앱 썸네일·랜딩 이미지가 표시된다. 결과 조회가 지연되면 **다시 시도**를 눌러 결과와 이미지 조회를 다시 실행한다.

시연 기능은 `EXPO_PUBLIC_DEV_ARCHIVE_REVIEW=1`, `EXPO_PUBLIC_AUTH_MODE=supabase` 및 지정된 개발 웹 출처가 모두 일치할 때 활성화된다. 이메일 코드는 Supabase의 `verifyOtp`로 확인하며, 매장 접근 권한은 결과 API가 JWT와 RLS로 검증한다.

`wrangler.x024-dev.json`은 `quokka-foodtruck-dev`를 대상으로 한다. 웹 중계는 같은 출처의 `/dev-owner-review`에서 X-024 결과 GET과 이미지 GET 세 개만 전달한다. 다른 페이지는 기존 정적 앱에 넘긴다. 결과 응답은 캐시를 막고, upstream 리다이렉트와 예상 외의 응답은 503으로 처리한다.

- 결과 API와 이미지 계약은 [Backend #78](https://github.com/mackievboy/quokka-ai-project/pull/78)을 참고한다.
- 일회용 코드 발급과 승인된 재배포·복구 절차는 [Infra #77](https://github.com/mackievboy/quokka-ai-project/pull/77)을 참고한다.

로컬 검증은 `frontend`에서 아래 명령으로 실행한다.

```bash
npm run typecheck
npm run test:auth-integration
npm run test:owner-api-integration
node --disable-warning=MODULE_TYPELESS_PACKAGE_JSON scripts/validate-archive-review.mjs
```
