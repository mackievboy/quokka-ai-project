"""서비스 토큰 확인 (Backend만 LLM 서비스를 부르게 한다).

- 환경변수 LLM_SERVICE_TOKEN(32자 이상)과 요청 헤더 `Authorization: Bearer <토큰>`을 같은 시간이 걸리는 비교로 맞춘다.
- 쓰는 곳: /instagram/* (app/publishing/api.py), /brief·/post·/generate (app/main.py).
  경로마다 오류 모양이 달라서 여기서는 결과만 알려 주고, 응답은 각 경로 묶음이 만든다.
- 토큰 값은 응답·로그에 넣지 않는다.
"""

import hmac
import os
from typing import Literal

SERVICE_TOKEN_ENV = "LLM_SERVICE_TOKEN"
SERVICE_TOKEN_MIN_LENGTH = 32

TokenStatus = Literal["ok", "not_configured", "unauthorized"]


def service_token_status(authorization: str | None) -> TokenStatus:
    """not_configured: 서버에 토큰이 없거나 32자보다 짧다. unauthorized: 헤더가 없거나 토큰이 틀리다."""
    expected = os.environ.get(SERVICE_TOKEN_ENV, "").strip()
    if len(expected) < SERVICE_TOKEN_MIN_LENGTH:
        return "not_configured"
    scheme, _, given = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), expected.encode()):
        return "unauthorized"
    return "ok"
