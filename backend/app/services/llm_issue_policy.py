"""Backend-only #69/#80 issue decisions; never rewrites producer issues."""
from dataclasses import dataclass

from app.services.ad_execution import ExecutionError


WARNING_PAIRS = frozenset({
    ('post', 'LENGTH'), ('post', 'PARAGRAPHS'), ('post', 'NO_FRIEND_LINE'),
    ('post', 'EMOJI_COUNT'), ('post', 'SPELLING'), ('post', 'HANIP_REPEAT'),
    ('post', 'COPY_REPEAT'), ('landing_intro', 'SENTENCE_COUNT'),
    ('hashtags', 'STORE_TAG_MISSING'), ('hashtags', 'PLACE_TAG_MISSING'),
    ('hashtags', 'HASHTAG_TOO_FEW'),
})


@dataclass(frozen=True, repr=False)
class IssueDecision:
    warnings: tuple[tuple[str, str], ...]
    holds: tuple[tuple[str, str], ...]
    required_checks_passed: bool

    @property
    def held(self):
        return not self.required_checks_passed or bool(self.holds)


def classify_issues(stage, response, *, required_checks_passed):
    """Producer-supplied hard checks are mandatory even when issues is empty.

    False hard checks hold a well-shaped result without inventing a wire issue.
    This decision never grants owner approval or publication eligibility.
    """
    if (stage not in ('brief', 'post') or type(response) is not dict
            or type(required_checks_passed) is not bool or type(response.get('issues')) is not list):
        raise ExecutionError('INVALID_LLM_RESULT')
    warnings, holds = [], []
    for issue in response['issues']:
        if (type(issue) is not dict or any(type(issue.get(k)) is not str
                for k in ('field', 'code', 'message'))):
            raise ExecutionError('INVALID_LLM_RESULT')
        pair = issue['field'], issue['code']
        (warnings if stage == 'post' and pair in WARNING_PAIRS else holds).append(pair)
    passed = required_checks_passed
    if stage == 'post':
        if (any(type(response.get(k)) is not str for k in ('post', 'short_post', 'landing_intro'))
                or type(response.get('hashtags')) is not list
                or any(type(v) is not str for v in response['hashtags'])):
            raise ExecutionError('INVALID_LLM_RESULT')
        # Independent of model-reported issues and of stylistic minimums.
        tags = response['hashtags']
        passed = (passed and all(response[k].strip() for k in ('post', 'short_post', 'landing_intro'))
                  and len(tags) <= 5 and len(set(tags)) == len(tags)
                  and all(tag.strip() for tag in tags))
    return IssueDecision(tuple(warnings), tuple(holds), bool(passed))
