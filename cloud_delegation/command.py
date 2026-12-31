"""Bridge to trusted executables that implement the two JSON operations."""
from dataclasses import dataclass
import json
import subprocess

from . import Task


@dataclass(frozen=True)
class CommandProvider:
    name: str
    argv: tuple[str, ...]
    timeout: int = 600

    def _call(self, operation, **fields):
        run = subprocess.run([*self.argv, operation], input=json.dumps(fields), text=True,
                             capture_output=True, timeout=self.timeout)
        if run.returncode:
            raise RuntimeError(f"Provider {operation} failed with exit {run.returncode}")
        return json.loads(run.stdout)

    def start(self, task: Task) -> str:
        result = self._call("start", key=task.key, prompt=task.prompt)
        if not isinstance(result, dict) or not isinstance(result.get("handle"), str):
            raise ValueError("Expected a string handle")
        return result["handle"]

    def collect(self, handle: str):
        return self._call("collect", handle=handle)
