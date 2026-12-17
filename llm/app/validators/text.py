"""글자 세기 도구: 화면에 보이는 글자 수와 이모지.

세는 법은 검증 패키지(llm/contracts/quokka_llm_contracts/text.py, #91)로 옮겼다.
LLM 서버와 Backend가 같은 코드로 세도록 하려는 것이다. 여기서는 그대로 다시 내보낸다.
"""

from quokka_llm_contracts.text import char_count, emoji_count, graphemes, has_emoji, head

__all__ = ["char_count", "emoji_count", "graphemes", "has_emoji", "head"]
