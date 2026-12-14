import unittest

from core.guard import evaluate


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.mrs = {
            iid: dict(id=100 + iid, sha=f"sha{iid}", description="",
                      web_url=f"https://gitlab.test/team/app/-/merge_requests/{iid}")
            for iid in (1, 2, 3)
        }
        self.index = {iid: [] for iid in self.mrs}

    def test_only_earlier_definitions_block_calls(self):
        self.index[1] = [("call", "total", "first.py", 3)]
        self.index[2] = [("block", "total", "prices.py", 7), ("call", "total", "prices.py", 8)]
        self.index[3] = [("call", "total", "orders.py", 21)]
        first, second, third = evaluate(self.mrs, self.index)
        self.assertFalse(first["blocked"])
        self.assertFalse(second["blocked"])
        self.assertTrue(third["blocked"])
        self.assertEqual(third["reasons"], ["!2 — total (prices.py:7) ← orders.py:21"])

    def test_blocked_mr_still_provides_symbols(self):
        self.index[1] = [("file", "src/lib/api.py", "src/lib/api.py", 1)]
        self.index[2] = [("module", "lib.api", "service.py", 1),
                         ("block", "fetch", "service.py", 8)]
        self.index[3] = [("import", "fetch", "client.py", 2)]
        _, second, third = evaluate(self.mrs, self.index)
        self.assertEqual(second["reasons"], ["!1 — файл src/lib/api.py ← service.py:1 (lib.api)"])
        self.assertEqual(third["reasons"], ["!2 — fetch (service.py:8) ← client.py:2"])

    def test_explicit_links_can_point_forward_and_are_deduplicated(self):
        self.mrs[1]["description"] = f"Depends on (!2), !2 and {self.mrs[3]['web_url']}"
        first = evaluate(self.mrs, self.index)[0]
        self.assertEqual(first["reasons"], ["!2 — ссылка в описании", "!3 — ссылка в описании"])

    def test_ignore_self_issues_external_and_missing_mrs(self):
        self.mrs[1]["description"] = (
            "!1 #2 !999 other/app!2 https://gitlab.test/other/app/-/merge_requests/3"
        )
        self.assertFalse(evaluate(self.mrs, self.index)[0]["blocked"])

    def test_warning_and_off_only_affect_explicit_links(self):
        self.mrs[2]["description"] = "!3"
        warning = evaluate(self.mrs, self.index, "warn")[1]
        self.assertFalse(warning["blocked"])
        self.assertEqual(warning["warnings"], ["!3 — ссылка в описании"])
        self.index[1] = [("block", "load", "lib.py", 1)]
        self.index[2] = [("call", "load", "app.py", 1)]
        result = evaluate(self.mrs, self.index, "off")[1]
        self.assertTrue(result["blocked"])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(result["reasons"]), 1)

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(self.mrs, self.index, "typo")


class LocalDatabaseTests(unittest.TestCase):
    def test_existing_analyzer_and_ci_agree(self):
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from core.Analitic.mr_blocking import analyze
        from core.Analitic.not_explicit_dependencies import save_results

        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.db"
            analysis = Path(tmp) / "analysis.db"
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("CREATE TABLE changed_files (merge_request_id INTEGER, diff TEXT)")
                db.execute("INSERT INTO changed_files VALUES (1, ?)",
                           ("@@ -0,0 +1 @@\n+def total(): pass",))
            save_results(1, [(1, "def", "def total(): pass", 1, 1)], analysis)
            save_results(2, [(2, "def", "def run(): total()", 1, 1)], analysis)
            save_results(3, [(3, "import", "from prices import total", None, None)], analysis)
            expected = [(1, 0), (2, 1), (3, 1)]
            self.assertEqual(analyze(analysis, source), expected)
            with closing(sqlite3.connect(analysis)) as db:
                rows = db.execute("SELECT mr_id, blocked FROM mr_blocking ORDER BY mr_id")
                self.assertEqual(rows.fetchall(), expected)
            mrs = {i: dict(id=i, sha=str(i)) for i in (1, 2, 3)}
            index = {1: [("block", "total", "prices.py", 1)],
                     2: [("call", "total", "app.py", 1)],
                     3: [("import", "total", "api.py", 1)]}
            self.assertEqual([(r["id"], int(r["blocked"])) for r in evaluate(mrs, index)], expected)
