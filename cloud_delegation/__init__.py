"""Detached execution. Only receipts cross the boundary between workers."""
from dataclasses import asdict, dataclass, field
import re
import subprocess
from typing import Protocol, Sequence


@dataclass(frozen=True)
class Task:
    key: str
    prompt: str = field(repr=False)


@dataclass(frozen=True)
class Receipt:
    key: str
    provider: str
    handle: str | None

    def __post_init__(self):
        if not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", s)
                   for s in (self.key, self.provider)):
            raise ValueError("Invalid task or provider identifier")
        if self.handle is not None and (not isinstance(self.handle, str) or not self.handle
                                        or len(self.handle) > 1024 or not self.handle.isprintable()):
            raise ValueError("Invalid provider handle")


class Provider(Protocol):
    name: str

    def start(self, task: Task) -> str:
        """Return a non-secret identifier after remote acceptance."""
        ...

    def collect(self, handle: str) -> object:
        """Read one result, waiting for completion if necessary."""
        ...


def launch(provider: Provider, tasks: Sequence[Task]) -> list[Receipt]:
    """Preflight the batch, then submit each task once. Never retry uncertain launches."""
    if not tasks or len({t.key for t in tasks}) != len(tasks):
        raise ValueError("Expected distinct tasks")
    rows = [Receipt(t.key, provider.name, None) for t in tasks]
    if any(not isinstance(t.prompt, str) or not t.prompt.strip() for t in tasks):
        raise ValueError("Empty prompt")
    seen = set()
    for i, task in enumerate(tasks):
        try:
            row = Receipt(task.key, provider.name, provider.start(task))
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired):
            continue
        if row.handle is not None and row.handle not in seen:
            seen.add(row.handle)
            rows[i] = row
    return rows


def collect(provider: Provider, receipt: Receipt) -> object:
    if provider.name != receipt.provider or receipt.handle is None:
        raise ValueError("Missing or incompatible receipt")
    return provider.collect(receipt.handle)


def matrix(receipts: Sequence[Receipt]) -> dict:
    """GitHub Actions dynamic matrix, with no prompts, replies or credentials."""
    return {"include": [asdict(r) for r in receipts]}
