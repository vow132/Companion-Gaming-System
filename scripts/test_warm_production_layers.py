"""Private repository ref authentication without live GitHub or Docker calls."""

import base64
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location("warm_layers", Path(__file__).with_name("warm-production-layers.py"))
warm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(warm)


class PrivateRepositoryAuthTest(unittest.TestCase):
    def test_ref_uses_stream_token_as_bearer_and_registry_keeps_basic(self):
        token, actor, sha = "short-lived-test-token", "deploy-user", "a" * 40
        basic = "Basic " + base64.b64encode(f"{actor}:{token}".encode()).decode()
        connection = Mock()
        connection.getresponse.return_value = SimpleNamespace(
            status=200, read=lambda limit: json.dumps({
                "ref": "refs/heads/main", "object": {"type": "commit", "sha": sha},
            }).encode(),
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(warm.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(f"{token}\n".encode()))),
            patch.object(warm.http.client, "HTTPSConnection", return_value=connection) as https,
            patch.object(warm, "cached_content", return_value=set()),
            patch.object(warm, "release_layers", return_value=[]) as layers,
            redirect_stdout(stdout), redirect_stderr(stderr),
        ):
            warm.main(sha, "backend-digest", "frontend-digest", actor)

        https.assert_called_once_with("api.github.com", timeout=40)
        args, kwargs = connection.request.call_args
        self.assertEqual(args, ("GET", "/repos/vow132/Companion-Gaming-System/git/ref/heads/main"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer " + token)
        self.assertEqual([call.args[-1] for call in layers.call_args_list], [basic, basic])
        self.assertEqual(stdout.getvalue(), "READY\n")
        self.assertNotIn(token, stdout.getvalue() + stderr.getvalue())
        self.assertNotIn(basic, stdout.getvalue() + stderr.getvalue())

    def test_failed_ref_diagnostic_does_not_expose_authorization(self):
        token = "short-lived-test-token"
        connection = Mock()
        connection.getresponse.return_value.status = 404
        with patch.object(warm.http.client, "HTTPSConnection", return_value=connection):
            with self.assertRaises(warm.WarmError) as raised:
                warm.fetch("api.github.com", "/private-ref", {"Authorization": "Bearer " + token})
        self.assertEqual(str(raised.exception), "api.github.com returned HTTP 404")
        self.assertNotIn(token, str(raised.exception))
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
