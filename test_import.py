import unittest
from ops.import_notes import chunks


class ImportTests(unittest.TestCase):
    def test_split(self):
        self.assertEqual(len(chunks("obsidian.md", ("я" * 1900).encode())), 2)

    def test_reject(self):
        for name, content in [(".env", b"data"), ("a.txt", b"api_key=example"), ("a.md", b"x"*24001)]:
            with self.assertRaises(ValueError):
                chunks(name, content)
