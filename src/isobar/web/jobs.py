"""Background jobs for work that takes more than a moment: batches, verification, benchmarks."""

from __future__ import annotations

import secrets
import tempfile
import threading
import time
import traceback
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

MAX_JOBS = 12


@dataclass
class Job:
    """State of one background job. `result` may be filled in gradually while the job runs."""

    id: str
    kind: str
    status: str = "queued"  # queued, running, done, error
    done: int = 0
    total: int = 0
    message: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    created: float = field(default_factory=time.time)
    started: float = 0.0
    finished: float = 0.0
    workdir: tempfile.TemporaryDirectory[str] | None = None
    rows: list[dict[str, Any]] = field(default_factory=list)
    input_path: Path | None = None
    output_path: Path | None = None

    def public(self) -> dict[str, Any]:
        """The fields the dashboard polls."""
        now = time.time()
        end = self.finished or now
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "done": self.done,
            "total": self.total,
            "message": self.message,
            "error": self.error,
            "seconds": round(end - self.started, 2) if self.started else 0.0,
            "result": self.result,
        }


class JobManager:
    """Runs jobs on threads and keeps the most recent ones."""

    def __init__(self) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, kind: str) -> Job:
        job = Job(id=secrets.token_hex(8), kind=kind)
        job.workdir = tempfile.TemporaryDirectory(prefix="isobar_job_")
        with self._lock:
            self._jobs[job.id] = job
            while len(self._jobs) > MAX_JOBS:
                _, old = self._jobs.popitem(last=False)
                if old.workdir is not None:
                    old.workdir.cleanup()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def run(self, job: Job, fn: Callable[[Job], None], log: TextIO | None = None) -> None:
        """Start `fn(job)` on a daemon thread. Exceptions become a job error with a message."""

        def target() -> None:
            job.status = "running"
            job.started = time.time()
            try:
                fn(job)
                job.status = "done"
            except Exception as exc:
                job.status = "error"
                job.error = str(exc) or exc.__class__.__name__
                if log is not None:
                    log.write(traceback.format_exc())
            finally:
                job.finished = time.time()

        threading.Thread(target=target, daemon=True, name=f"job-{job.id}").start()
