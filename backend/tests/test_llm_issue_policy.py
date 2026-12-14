"""Backend decisions only; no models, producer schema copies or shared contract."""
from copy import deepcopy
import unittest

from app.services.ad_execution import ExecutionError
from app.services.llm_issue_policy import WARNING_PAIRS, classify_issues


def post(issues=()):
    return dict(post='Synthetic caption', short_post='Synthetic short',
        landing_intro='Synthetic landing', hashtags=['#synthetic'], issues=list(issues))


def issue(field, code):
    return dict(field=field, code=code, message='Original producer message')


class IssuePolicyTests(unittest.TestCase):
    def test_only_agreed_field_code_pairs_warn_and_brief_always_holds(self):
        for field, code in WARNING_PAIRS:
            with self.subTest(field=field, code=code):
                data=post([issue(field,code)])
                result=classify_issues('post',data,required_checks_passed=True)
                self.assertFalse(result.held)
                self.assertEqual(result.warnings,((field,code),))
                self.assertTrue(classify_issues('brief',data,required_checks_passed=True).held)

    def test_unknown_misplaced_old_and_fact_codes_hold(self):
        for field, code in [('short_post','EMOJI_COUNT'),('post','EMOJI_MAX'),
                ('hashtags','HASHTAG_COUNT'),('hashtags','HASHTAG_TOO_MANY'),
                ('hashtags','HASHTAG_DUPLICATE'),('post','FACT_CHECK_FAILED'),
                ('short_post','FACT_UNCHECKED'),('image','IMAGE_UNSUPPORTED_CLAIM'),
                ('post','NEW_CODE'),('new_field','LENGTH'),('post','length'),('post','EMPTY')]:
            with self.subTest(field=field,code=code):
                result=classify_issues('post',post([issue(field,code)]),required_checks_passed=True)
                self.assertTrue(result.held)
                self.assertEqual(result.holds,((field,code),))

    def test_mixed_issues_preserve_warnings_and_holds_without_mutation(self):
        data=post([issue('post','LENGTH'),issue('post','FACT_CHECK_FAILED')])
        original=deepcopy(data)
        result=classify_issues('post',data,required_checks_passed=True)
        self.assertTrue(result.held)
        self.assertEqual(result.warnings,(('post','LENGTH'),))
        self.assertEqual(result.holds,(('post','FACT_CHECK_FAILED'),))
        self.assertEqual(data,original)

    def test_empty_text_duplicate_and_excess_tags_hold_even_without_reported_issues(self):
        for change in [dict(post='  '),dict(short_post=''),dict(landing_intro='\n'),
                       dict(hashtags=['#same','#same']),dict(hashtags=['#a']*6),dict(hashtags=[''])]:
            with self.subTest(change=change):
                result=classify_issues('post',{**post(),**change},required_checks_passed=True)
                self.assertTrue(result.held)
                self.assertFalse(result.required_checks_passed)

    def test_failed_hard_limits_hold_without_fabricating_a_producer_issue(self):
        data=post([issue('post','LENGTH')])
        result=classify_issues('post',data,required_checks_passed=False)
        self.assertTrue(result.held)
        self.assertEqual(result.holds,())
        self.assertEqual(data['issues'],[issue('post','LENGTH')])

    def test_malformed_results_and_nonboolean_checks_are_rejected(self):
        for data in [{**post(),'issues':None},{**post(),'issues':[{}]},
                     {**post(),'issues':[issue(None,'LENGTH')]},{**post(),'hashtags':[1]},
                     {**post(),'post':None}]:
            with self.subTest(data=data),self.assertRaises(ExecutionError):
                classify_issues('post',data,required_checks_passed=True)
        with self.assertRaises(ExecutionError):
            classify_issues('post',post(),required_checks_passed=1)
