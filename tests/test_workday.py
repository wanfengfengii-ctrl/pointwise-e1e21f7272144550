from unittest import TestCase

from examples.day import run_workday


class WorkdayTests(TestCase):
    def test_workday_over_http(self):
        report = run_workday()
        self.assertEqual(report['gap'], 'gap [1000,1001)')
        self.assertEqual(report['selected_sources'], ['T2'])
        self.assertEqual(report['current_after_replay'], 'E2')
        self.assertEqual(report['fixed_sources'], ['T1', 'T2'])
        self.assertEqual(report['fixed_text'], '石阶通着老码头。\n跑船人等潮水。')
        self.assertEqual(report['release_conflict'], 409)
