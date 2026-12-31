"""Codex CLI transport for detached Cloud threads."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
import uuid

from . import Task


@contextmanager
def login(raw: str):
    """Use an isolated CLI home, excluding refresh tokens from both workers."""
    auth = json.loads(raw)
    tokens = auth["tokens"]
    if auth.get("auth_mode") != "chatgpt" or not tokens.get("access_token"):
        raise ValueError("Missing ChatGPT login")
    previous = os.environ.get("CODEX_HOME")
    with tempfile.TemporaryDirectory() as directory:
        data = dict(auth_mode="chatgpt", last_refresh=auth.get("last_refresh"),
                    tokens={k: tokens.get(k) for k in ("account_id", "id_token", "access_token")})
        data["tokens"]["refresh_token"] = ""
        path = Path(directory, "auth.json")
        path.touch(mode=0o600)
        path.write_text(json.dumps(data))
        os.environ["CODEX_HOME"] = directory
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop("CODEX_HOME", None)
            else:
                os.environ["CODEX_HOME"] = previous


@dataclass(frozen=True)
class CodexCloud:
    environment: str
    model: str
    reasoning: str = "default"
    result_file: str = "/tmp/result.json"
    name = "codex"

    def __post_init__(self):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", self.model):
            raise ValueError("Invalid model")
        if self.reasoning not in ("default", "low", "medium", "high", "xhigh"):
            raise ValueError("Invalid reasoning effort")
        if not self.environment or not re.fullmatch(r"/tmp/[a-zA-Z0-9_-]+[.]json", self.result_file):
            raise ValueError("Invalid environment or result file")

    def start(self, task: Task) -> str:
        effort = [] if self.reasoning == "default" else ["--effort", self.reasoning]
        command = ["codex", "exec", "--cloud", "--env", self.environment, "--model", self.model,
                   *effort, "--skip-git-repo-check", "--json", "--", task.prompt]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              text=True, start_new_session=True) as proc:
            thread = None
            try:
                for line in proc.stdout:
                    event = json.loads(line)
                    if event["type"] == "thread.started":
                        thread = str(uuid.UUID(event["thread_id"]))
                    elif event["type"] == "turn.started" and thread:
                        return thread
                    elif event["type"] in ("turn.failed", "error"):
                        break
                raise RuntimeError("No turn acknowledgement")
            finally:
                # Disconnect only after turn acknowledgement. Ctrl-C cancels remote work.
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)


    def collect(self, handle: str):
        thread = str(uuid.UUID(handle))
        # Resume initiates a second turn. Never include grading data.
        reply = Path(os.environ["CODEX_HOME"]) / f"reply-{thread}"
        command = ["codex", "exec", "resume", "--cloud", "--skip-git-repo-check", "--json",
                   "-o", str(reply), thread, f"Read {self.result_file} and return its exact JSON "
                   "without markdown. If absent return {}. Do not repeat the task or write anything."]
        for attempt in range(300):
            if attempt % 10 == 0:
                print(f"Checking Cloud thread, attempt {attempt+1}", flush=True)
            reply.unlink(missing_ok=True)
            run = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, timeout=600)
            if run.returncode == 0:
                text = reply.read_text().strip()
                if text.startswith("```") and text.endswith("```"):
                    text = text.partition("\n")[2][:-3].strip()
                return json.loads(text)
            if b"remote thread already has an active turn" not in run.stderr:
                code = re.search(rb"RpcStatus \{ code: (\d+)", run.stderr)
                detail = f"gRPC {int(code[1])}" if code else f"CLI exit {run.returncode}"
                print(f"Resume failed ({detail})", flush=True)
                raise RuntimeError("Resume failed")
            time.sleep(15)
        raise RuntimeError("Still busy")
