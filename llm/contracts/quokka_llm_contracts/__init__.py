"""LLM 검증 패키지: /brief·/post 요청·응답 모델과 Backend가 쓰는 검증 함수.

협의안: llm/docs/validation-package-proposal.md (#91)
- LLM 서버(llm/app)와 Backend가 같은 버전을 설치해 같은 규칙으로 검사한다.
- 모델 호출·파일·네트워크·환경 변수를 쓰지 않는다. 같은 입력이면 늘 같은 결과다.
"""

from quokka_llm_contracts.api import (
    explain_post_limits,
    explain_request,
    explain_response,
    post_limits,
    validate_request,
    validate_response,
)
from quokka_llm_contracts.codes import EXPLAIN_CODES, KNOWN_ISSUE_CODES
from quokka_llm_contracts.schemas import BRIEF_VERSION

# 패키지 버전. 0.x 동안: 검사가 엄격해지거나 칸·code가 바뀌면 두 번째 자리, 느슨해지면 세 번째 자리 (협의안 4절).
# 한 번 낸 버전의 wheel은 바꾸지 않는다.
VERSION = "0.1.0"

__all__ = [
    "BRIEF_VERSION",
    "EXPLAIN_CODES",
    "KNOWN_ISSUE_CODES",
    "VERSION",
    "explain_post_limits",
    "explain_request",
    "explain_response",
    "post_limits",
    "validate_request",
    "validate_response",
]
