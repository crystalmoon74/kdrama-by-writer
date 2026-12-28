"""하루 한도. 300번 물어야 해서 오래 걸리므로 다른 화면 테스트와 나눠 동시에 돌린다."""
from tests.test_app import AppCase


class DailyLimit(AppCase):
    def test_daily_limit_is_shared_by_visitors(self):
        for v in range(15):
            at = self.visitor()
            for i in range(20):
                self.ask(f"v{v} q{i}", at)
        self.assertEqual(len(self.fake.calls), 300)
        self.assertIn("limit for today", self.ask("one more", self.visitor()))
        self.assertEqual(len(self.fake.calls), 300)
