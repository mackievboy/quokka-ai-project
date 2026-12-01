"""모든 테스트에 자동으로 적용되는 설정.

실제 OpenAI 키·모델 환경변수를 테스트마다 지운다.
그래서 테스트가 실수로 진짜 OpenAI를 부를 수 없다 (키가 필요한 테스트는 가짜 키를 직접 넣는다).
"""

import pytest


@pytest.fixture(autouse=True)
def _no_real_openai_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
