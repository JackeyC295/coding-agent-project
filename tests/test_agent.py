import unittest
import tempfile
from pathlib import Path

from app.agent import MAX_IMAGE_DATA_URL_BYTES, image_data_url, parse_model_json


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

    def test_image_data_url_compresses_large_images(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")

        with tempfile.TemporaryDirectory() as root:
            image_path = Path(root) / "large.png"
            image = Image.effect_noise((2400, 1800), 100).convert("RGB")
            image.save(image_path, "PNG")

            data_url = image_data_url(str(image_path))

        self.assertIsNotNone(data_url)
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        self.assertLessEqual(len(data_url.encode("utf-8")), MAX_IMAGE_DATA_URL_BYTES)


if __name__ == "__main__":
    unittest.main()
