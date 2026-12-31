import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from cloud_delegation import Receipt, Task, collect, launch, matrix
from cloud_delegation.command import CommandProvider
from cloud_delegation.codex import CodexCloud, login


class Contract(unittest.TestCase):
    def test_separate_workers_and_partial_failure(self):
        program = """
import json, sys
payload = json.load(sys.stdin)
if sys.argv[1] == "start":
    if payload["key"] == "failed":
        sys.exit(1)
    print(json.dumps({"handle": "job/" + payload["prompt"][-1]}))
else:
    print(json.dumps({"completed": payload["handle"]}))
"""
        args = (sys.executable, "-c", program)
        tasks = [Task(k, "secret " + k[-1]) for k in ["a", "failed", "also-a", "b"]]
        handoff = json.dumps(matrix(launch(CommandProvider("example", args), tasks)))
        self.assertNotIn("secret", handoff)
        rows = [Receipt(**r) for r in json.loads(handoff)["include"]]
        self.assertEqual([r.handle for r in rows], ["job/a", None, None, "job/b"])
        self.assertEqual(collect(CommandProvider("example", args), rows[-1]), {"completed": "job/b"})
        with self.assertRaises(ValueError):
            collect(CommandProvider("other", args), rows[0])
        with self.assertRaises(ValueError):
            collect(CommandProvider("example", args), rows[1])

    def test_preflight(self):
        with patch("subprocess.run") as run:
            for keys in ([], ["a", "a"], ["a", "bad\nkey"]):
                with self.assertRaises(ValueError):
                    launch(CommandProvider("example", ("unused",)), [Task(k, "test") for k in keys])
            run.assert_not_called()

    def test_login_cleanup(self):
        raw = json.dumps(dict(auth_mode="chatgpt", tokens=dict(access_token="test", refresh_token="never")))
        with patch.dict(os.environ, CODEX_HOME="previous"):
            with login(raw):
                path = Path(os.environ["CODEX_HOME"], "auth.json")
                self.assertNotIn("never", path.read_text())
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse(path.exists())
            self.assertEqual(os.environ["CODEX_HOME"], "previous")

    def test_codex_detach_and_collect(self):
        thread = "12345678-1234-1234-1234-123456789abc"
        adapter = CodexCloud("target", "gpt-test", "low")
        with patch("subprocess.Popen") as popen:
            proc = popen.return_value.__enter__.return_value
            proc.stdout = [json.dumps(dict(type="thread.started", thread_id=thread)),
                           json.dumps(dict(type="turn.started"))]
            row, = launch(adapter, [Task("one", "work")])
            self.assertEqual(row.handle, thread)
            args = popen.call_args.args[0]
            self.assertEqual(args[args.index("--effort")+1], "low")
            proc.stdout = [json.dumps(dict(type="thread.started", thread_id=thread))]
            self.assertIsNone(launch(adapter, [Task("two", "work")])[0].handle)

        def resume(command, **kwargs):
            self.assertIn(thread, command)
            if run.call_count == 1:
                return subprocess.CompletedProcess(command, 1, stderr=b"remote thread already has an active turn")
            Path(command[command.index("-o")+1]).write_text('```json\n{"ok":true}\n```')
            return subprocess.CompletedProcess(command, 0)

        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, CODEX_HOME=home), \
                patch("subprocess.run", side_effect=resume) as run, patch("time.sleep"):
            self.assertEqual(collect(adapter, row), {"ok": True})
