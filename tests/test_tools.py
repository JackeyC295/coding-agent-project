import tempfile
import unittest
from pathlib import Path

from app.tools import LocalTools, ToolError


class LocalToolsTests(unittest.TestCase):
    def test_write_read_and_search(self):
        with tempfile.TemporaryDirectory() as root:
            tools = LocalTools(root)
            tools.write_file("src/example.txt", "hello\nworld\n")
            self.assertEqual(tools.read_file("src/example.txt"), "hello\nworld\n")
            self.assertIn("src", tools.list_dir())
            self.assertIn("example.txt:1", tools.search_text("hello"))

    def test_reject_path_escape(self):
        with tempfile.TemporaryDirectory() as root:
            tools = LocalTools(root)
            with self.assertRaises(ToolError):
                tools.read_file("../outside.txt")

    def test_run_command_hides_api_key(self):
        with tempfile.TemporaryDirectory() as root:
            tools = LocalTools(root)
            result = tools.run_command("python -c \"import os; print(os.environ.get('CODING_AGENT_API_KEY'))\"")
            self.assertIn("None", result)


if __name__ == "__main__":
    unittest.main()

