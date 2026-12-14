import sqlite3
import unittest
from unittest.mock import Mock, call

from core.sync import snapshot, sync


def request(iid, sha):
    return dict(id=100 + iid, iid=iid, created_at=f"2026-01-{iid:02d}", state="opened",
                source_project_id=42, target_branch="main", sha=sha, changes_count="1",
                diff_refs={"head_sha": sha, "base_sha": "base"})


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.client = Mock(api_url="https://gitlab.test/api/v4")
        self.open = {2: request(2, "b"), 1: request(1, "a")}
        self.client.list_open_mrs.side_effect = lambda project: list(self.open.values())
        self.client.get_mr.side_effect = lambda project, iid: self.open[iid]
        self.client.mr_diffs.return_value = [
            dict(new_path="lib.py", new_file=True, renamed_file=False, deleted_file=False,
                 diff="@@ -0,0 +1 @@\n+def run(): pass")
        ]
        self.client.raw_file.return_value = "def run(): pass"

    def refresh(self):
        return sync(self.db, self.client, 42, snapshot(self.client, 42))

    def test_bootstrap_then_reuse_and_refresh_one(self):
        index = self.refresh()
        self.assertEqual(list(index), [1, 2])
        self.assertIn(["block", "run", "lib.py", 1], index[1])
        self.assertEqual(self.refresh(), index)
        self.open[2] = request(2, "updated")
        self.refresh()
        self.assertEqual(self.client.mr_diffs.call_args_list, [call(42, 1), call(42, 2), call(42, 2)])
        self.assertEqual(self.client.raw_file.call_count, 3)

    def test_remove_all_closed_requests(self):
        self.refresh()
        self.open.clear()
        self.assertEqual(self.refresh(), {})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM guard_index").fetchone(), (0,))

    def test_incomplete_diff_preserves_previous_index(self):
        self.refresh()
        query = "SELECT * FROM guard_index ORDER BY iid"
        before = self.db.execute(query).fetchall()
        del self.open[1]
        self.open[2] = request(2, "updated")
        self.client.mr_diffs.return_value = []
        with self.assertRaisesRegex(ValueError, "!2"):
            self.refresh()
        self.assertEqual(self.db.execute(query).fetchall(), before)

    def test_closed_during_download(self):
        mrs = snapshot(self.client, 42)
        self.open[1] = dict(self.open[1], state="closed")
        with self.assertRaisesRegex(ValueError, "!1"):
            sync(self.db, self.client, 42, mrs)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM guard_index").fetchone(), (0,))

    def test_unavailable_diff(self):
        self.open[1]["diff_refs"] = None
        with self.assertRaisesRegex(ValueError, "!1"):
            self.refresh()
        self.client.mr_diffs.assert_not_called()
