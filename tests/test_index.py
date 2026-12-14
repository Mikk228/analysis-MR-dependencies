import unittest
from unittest.mock import Mock

from core.index import analyze_file, module_matches


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.mr = {"source_project_id": 42, "sha": "abc"}

    def analyze(self, path, source, diff):
        self.client.raw_file.return_value = source
        change = dict(new_path=path, diff=diff, new_file=False,
                      renamed_file=False, deleted_file=False)
        return analyze_file(self.client, self.mr, change)

    def test_only_changed_block_and_added_call(self):
        entries = self.analyze(
            "app.py",
            "def old(): pass\ndef run():\n    existing()\n    added()\n",
            "@@ -2,2 +2,3 @@\n def run():\n     existing()\n+    added()",
        )
        self.assertEqual(entries, [
            ("block", "run", "app.py", 2),
            ("call", "added", "app.py", 4),
        ])

    def test_deletion_inside_function(self):
        entries = self.analyze(
            "app.py", "def run():\n    return 1\n",
            "@@ -1,3 +1,2 @@\n def run():\n-    old()\n     return 1",
        )
        self.assertEqual(entries, [("block", "run", "app.py", 1)])

    def test_javascript_alias(self):
        source = "import {total as sum} from './billing';"
        entries = self.analyze("app.js", source, "@@ -0,0 +1 @@\n+" + source)
        self.assertIn(("import", "total", "app.js", 1), entries)
        self.assertIn(("module", "./billing", "app.js", 1), entries)
        self.assertTrue(module_matches("./billing", "src/billing/index.js"))
        self.assertFalse(module_matches("./billing", "src/rebilling.js"))
