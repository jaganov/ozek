"""Background jobs (download / convert / load) with progress, logs, cancel."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .logbuf import log
from .models import dir_size

ACTIVE = ("queued", "running")


@dataclass
class Job:
    kind: str
    title: str
    params: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: str = "queued"  # queued | running | done | error | cancelled
    stage: str = ""
    progress: Optional[float] = None  # 0..1, None = indeterminate
    bytes_done: int = 0
    bytes_total: int = 0
    speed_bps: float = 0.0
    eta_s: Optional[float] = None
    created: float = field(default_factory=time.time)
    started: Optional[float] = None
    finished: Optional[float] = None
    error: Optional[str] = None
    result: dict[str, Any] = field(default_factory=dict)
    parent: Optional[str] = None
    _log: deque = field(default_factory=lambda: deque(maxlen=1500), repr=False)
    _seq: int = 0
    _proc: Optional[subprocess.Popen] = field(default=None, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def add_log(self, line: str) -> None:
        self._seq += 1
        self._log.append({"id": self._seq, "ts": time.time(), "msg": line.rstrip("\n")})

    def as_dict(self, *, log_after: Optional[int] = None) -> dict[str, Any]:
        d = {
            k: v for k, v in self.__dict__.items() if not k.startswith("_")
        }
        if log_after is not None:
            d["log"] = [x for x in self._log if x["id"] > log_after]
        else:
            d["log_tail"] = [x["msg"] for x in list(self._log)[-3:]]
        return d


ProgressFn = Callable[[Job], None]


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._mu = threading.Lock()

    # ----- registry -------------------------------------------------------
    def list(self) -> list[dict[str, Any]]:
        with self._mu:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)
        return [j.as_dict() for j in jobs]

    def get(self, job_id: str) -> Job:
        with self._mu:
            if job_id not in self._jobs:
                raise KeyError(f"unknown job {job_id}")
            return self._jobs[job_id]

    def active(self) -> list[Job]:
        with self._mu:
            return [j for j in self._jobs.values() if j.status in ACTIVE]

    def clear_finished(self) -> int:
        with self._mu:
            done = [k for k, j in self._jobs.items() if j.status not in ACTIVE]
            for k in done:
                del self._jobs[k]
            return len(done)

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        job._cancel.set()
        proc = job._proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                proc.terminate()
        return job

    # ----- runners --------------------------------------------------------
    def submit(
        self,
        job: Job,
        target: Callable[[Job], None],
        *,
        on_done: Optional[Callable[[Job], None]] = None,
    ) -> Job:
        with self._mu:
            self._jobs[job.id] = job

        def run() -> None:
            job.status = "running"
            job.started = time.time()
            log(f"[job {job.id}] start {job.kind}: {job.title}", source="jobs")
            try:
                target(job)
                if job._cancel.is_set():
                    job.status = "cancelled"
                else:
                    job.status = "done"
                    job.progress = 1.0
            except Exception as e:  # noqa: BLE001
                job.status = "cancelled" if job._cancel.is_set() else "error"
                job.error = None if job.status == "cancelled" else str(e)
                job.add_log(f"ERROR: {e}" if job.error else "cancelled")
            finally:
                job.finished = time.time()
                job.eta_s = None
                log(
                    f"[job {job.id}] {job.status} {job.kind}: {job.title}"
                    + (f" — {job.error}" if job.error else ""),
                    level="error" if job.status == "error" else "info",
                    source="jobs",
                )
            if on_done is not None and job.status == "done":
                try:
                    on_done(job)
                except Exception as e:  # noqa: BLE001
                    job.add_log(f"post-step failed: {e}")
                    log(f"[job {job.id}] post-step failed: {e}", level="error", source="jobs")

        threading.Thread(target=run, name=f"ozek-job-{job.id}", daemon=True).start()
        return job

    def run_process(
        self,
        job: Job,
        cmd: list[str],
        *,
        watch_dir: Optional[Path] = None,
        on_line: Optional[Callable[[Job, str], None]] = None,
        on_tick: Optional[ProgressFn] = None,
    ) -> None:
        """Run ``cmd``; stream its output into the job log; poll ``watch_dir`` size."""
        env = dict(os.environ)
        pkg_parent = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = pkg_parent + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONUNBUFFERED"] = "1"
        job.add_log("$ " + " ".join(cmd))
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        job._proc = proc
        stop = threading.Event()

        def poll() -> None:
            last_bytes, last_t = 0, time.time()
            while not stop.wait(0.7):
                if watch_dir is not None and watch_dir.exists():
                    now = time.time()
                    b = dir_size(watch_dir)
                    dt = now - last_t
                    if dt > 0 and b >= last_bytes:
                        inst = (b - last_bytes) / dt
                        job.speed_bps = inst if job.speed_bps == 0 else 0.7 * job.speed_bps + 0.3 * inst
                    last_bytes, last_t = b, now
                    job.bytes_done = b
                    if job.bytes_total:
                        job.progress = min(0.99, b / job.bytes_total)
                        remaining = max(0, job.bytes_total - b)
                        job.eta_s = remaining / job.speed_bps if job.speed_bps > 1 else None
                if on_tick is not None:
                    on_tick(job)

        poller = threading.Thread(target=poll, daemon=True)
        poller.start()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                # tqdm-style carriage-return updates: keep the last segment.
                if "\r" in line:
                    line = line.rsplit("\r", 1)[-1]
                if not line.strip():
                    continue
                job.add_log(line)
                if on_line is not None:
                    on_line(job, line)
            code = proc.wait()
        finally:
            stop.set()
            poller.join(timeout=2)
            job._proc = None
        if job._cancel.is_set():
            raise RuntimeError("cancelled")
        if code != 0:
            tail = [x["msg"] for x in list(job._log)[-5:]]
            raise RuntimeError(f"exit code {code}: " + " | ".join(tail))


def worker_cmd(command: str, args: dict[str, Any]) -> list[str]:
    return [sys.executable, "-m", "ozek.admin.worker", command, json.dumps(args)]


def convert_cmd(params: dict[str, Any]) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "mlx_lm",
        "convert",
        "--hf-path",
        str(params["source"]),
        "--mlx-path",
        str(params["dest"]),
    ]
    if params.get("quantize", True):
        cmd += ["-q"]
        if params.get("q_bits"):
            cmd += ["--q-bits", str(int(params["q_bits"]))]
        if params.get("q_group_size"):
            cmd += ["--q-group-size", str(int(params["q_group_size"]))]
        if params.get("q_mode") and params["q_mode"] != "affine":
            cmd += ["--q-mode", str(params["q_mode"])]
        if params.get("recipe"):
            cmd += ["--quant-predicate", str(params["recipe"])]
    if params.get("dtype"):
        cmd += ["--dtype", str(params["dtype"])]
    if params.get("trust_remote_code"):
        cmd += ["--trust-remote-code"]
    return cmd


jobs = JobManager()
