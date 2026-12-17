# v6z6 생산자 검증 wheel

기존 #91·#96·#101 및 #84 인계 합의에 따른 원본 배포물이다. 다른 pipeline의
app 코드를 import하거나 검증 규칙을 복제하지 않는다. 아래 바이트를 재빌드·교체하지 않는다.

| 파일 | SHA-256 | 출처 |
| --- | --- | --- |
| quokka_llm_contracts-0.1.0-py3-none-any.whl | 6f0f6c3caf5ab0c8bf84cbf450d23dfc719a2c215c66c01440af98d28e821449 | 공식 quokka-llm-contracts-v0.1.0 릴리스, 소스 32905ccd5a6fb009bbef9ebd2a4e332965303a64 |
| quokka_image_validation-0.1.0rc1-py3-none-any.whl | d6706d574b1b7a5fe169a9bd35d95541786bde283b88aca156d34881faece206 | #68 비공개 X-024 릴리스의 바이트 검증기 |
| quokka_image_post_validation-0.1.0rc1-py3-none-any.whl | e8761d3553fff72fd29dcc80fbab5bf475ad2b9948c3f5e40dae235e559441e8 | #84 v6z6 intake 인계 ZIP의 dist |

Dockerfile.v6z6는 승인된 의존성을 먼저 설치한 뒤 두 requirements 파일의 해시를
검증해 wheel을 별도 설치한다. BuildKit 읽기 전용 마운트이므로 wheel 원본은 이미지에
남기지 않는다. Python 3.12, Pillow 11.1.0 및 공식 wheel 요구 의존성을 사용한다.

기존 quokka-image-validation의 X-024 엔진/Archive 영수증 정책을 X-050 승인으로
확대하지 않는다. v6z6 원본에는 공통 verify_bytes만 재사용하고, SNS Post에는 별도
quokka-image-post-validation의 confirmed_sns_verifier를 사용한다. 그 전에 실제
Image X-050 영수증 검증과 현재 Backend 권한·binding 확인이 필요하다.

패키지 설치 성공은 Image HTTP 서비스 존재·독립 생성 성공·실행 승인이 아니다.
준비 이미지의 기본 명령은 생성하지 않고 패키지만 확인하며 live_generation_ready=false다.

https://github.com/mackievboy/quokka-ai-project/releases/tag/quokka-llm-contracts-v0.1.0

https://github.com/mackievboy/quokka-ai-project/pull/84#issuecomment-7726775238
