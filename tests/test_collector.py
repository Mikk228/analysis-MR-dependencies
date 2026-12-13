import unittest
from unittest.mock import Mock, patch

from core.gitlab import GitLabClient, GitLabError


class GitLabTests(unittest.TestCase):
    def setUp(self):
        self.client = GitLabClient(token="read", max_retries=0)
        self.addCleanup(self.client.session.close)

    def test_pagination_and_raw(self):
        with patch.object(self.client.session, "get") as get:
            get.side_effect = [
                Mock(status_code=200, headers={"X-Next-Page": "2"}, **{"json.return_value": [{"iid": 2}]}),
                Mock(status_code=200, headers={}, **{"json.return_value": [{"iid": 1}]}),
                Mock(status_code=200, content=b"source"),
            ]
            self.assertEqual(self.client.list_open_mrs(42), [{"iid": 2}, {"iid": 1}])
            self.assertEqual(get.call_args.kwargs["params"]["page"], 2)
            self.assertEqual(self.client.raw_file(73, "a/b c.py", "sha"), "source")
            self.assertTrue(get.call_args.args[0].endswith("/73/repository/files/a%2Fb%20c.py/raw"))
            self.assertEqual(get.call_args.kwargs["params"], {"ref": "sha"})

    def test_redirect_rejected(self):
        with patch.object(self.client.session, "get", return_value=Mock(status_code=302, text="")) as get:
            with self.assertRaises(GitLabError):
                self.client.get_mr(42, 1)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_retry_only_guard(self):
        self.client.list_open_mrs = Mock(return_value=[{"iid": 3}])
        self.client.get_mr = Mock(return_value={
            "head_pipeline": {"project_id": 42, "status": "failed", "id": 17}})
        self.client.paginate = Mock(return_value=[
            dict(name="build", status="failed", id=7),
            dict(name="mr-dependency-check", status="failed", id=8)])
        with patch.object(self.client.session, "post", return_value=Mock(status_code=201)) as post:
            self.client.retry_failed_checks(42)
            post.assert_called_once()
            self.assertTrue(post.call_args.args[0].endswith("/projects/42/jobs/8/retry"))
