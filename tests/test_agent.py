import unittest

from app.agent import parse_model_json


class ParseModelJsonTests(unittest.TestCase):
    def test_parse_plain_json(self):
        parsed = parse_model_json('{"action":"final","answer":"done"}')
        self.assertEqual(parsed["action"], "final")

    def test_parse_fenced_json(self):
        parsed = parse_model_json('```json\n{"action":"tool","tool":"list_dir","args":{}}\n```')
        self.assertEqual(parsed["tool"], "list_dir")

    def test_reject_non_object(self):
        with self.assertRaises(ValueError):
            parse_model_json("[1, 2, 3]")


if __name__ == "__main__":
    unittest.main()

