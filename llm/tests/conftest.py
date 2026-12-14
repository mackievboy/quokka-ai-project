"""모든 테스트에 자동으로 적용되는 설정.

실제 OpenAI 키·모델 환경변수를 테스트마다 지운다.
그래서 테스트가 실수로 진짜 OpenAI를 부를 수 없다 (키가 필요한 테스트는 가짜 키를 직접 넣는다).
"""

import pytest


@pytest.fixture(autouse=True)
def _no_real_openai_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)


@pytest.fixture(autouse=True)
def _no_real_instagram_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """실제 인스타 토큰·계정과 서비스 토큰으로 게시하는 일이 테스트에서 생기지 않게 지운다."""
    for name in ("IG_USER_ID", "IG_API_HOST", "IG_ACCESS_TOKEN", "IG_API_VERSION", "LLM_SERVICE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
