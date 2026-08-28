import unittest

from app.state import beijing_now_iso, beijing_time_label


class StateTimeTests(unittest.TestCase):
    def test_beijing_time_helpers_work_without_external_tzdata(self):
        now_value = beijing_now_iso()
        self.assertIn("+08:00", now_value)
        self.assertRegex(beijing_time_label(now_value), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


if __name__ == "__main__":
    unittest.main()

