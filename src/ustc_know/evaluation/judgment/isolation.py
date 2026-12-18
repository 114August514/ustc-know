"""One-shot, CPU-only Linux workers. No in-process or unsandboxed fallback."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import errno
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid


@dataclass(frozen=True)
class Limits:
    wall_ms: int = 400
    cleanup_ms: int = 500
    poll_ms: int = 10
    input_bytes: int = 280 * 1024
    output_bytes: int = 64 * 1024
    error_bytes: int = 4096
    memory_mib: int = 256
    tasks: int = 12
    cpu_seconds: int = 2
    ledger_bytes: int = 32 * 1024

    def __post_init__(self):
        ranges = dict(wall_ms=(50, 60000), cleanup_ms=(100, 2000), poll_ms=(1, 50),
                      input_bytes=(1, 512 * 1024), output_bytes=(1, 64 * 1024),
                      error_bytes=(0, 16384), memory_mib=(64, 4096), tasks=(4, 32),
                      cpu_seconds=(1, 60), ledger_bytes=(1024, 32 * 1024))
        for key, (lo, hi) in ranges.items():
            value = getattr(self, key)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f"invalid worker limit: {key}")


@dataclass
class Metrics:
    elapsed_ms: float = 0
    startup_ms: float | None = None
    cpu_ms: float | None = None
    scope_cpu_ms: float | None = None
    scope_peak_bytes: int | None = None
    max_rss_kib: int | None = None
    input_bytes: int = 0
    written_bytes: int = 0
    output_bytes: int = 0
    error_bytes: int = 0
    dispatched: bool = False
    reaped: bool = False


class PilotFailure(Exception):
    """Only host-defined codes and measurements may cross the logging boundary."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code
        self.metrics = None


# The bootstrap performs no model import before the host checks cgroup limits
# and sends the first byte. The worker sees only the remaining JSON input.
_BOOT = """import os, runpy, sys
os.write(1, b'R')
if os.read(0, 1) != b'G':
    raise SystemExit(64)
runpy.run_path('/worker.py', run_name='__main__')
sys.stdout.buffer.flush()
os.write(2, bytes([0]))
if os.read(0, 1) != b'A':
    raise SystemExit(65)
"""
_BLOCKED = threading.Event()
_SLOT = threading.BoundedSemaphore(1)


def _args(unit, worker_fd, model_fd, limits):
    size = limits.memory_mib * 1024 ** 2
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    prefix = Path(sys.base_prefix)
    # A dedicated uv interpreter, not a bind of a home or the project environment.
    if sys.platform != "linux" or (prefix / "bin" / version).resolve() != Path(sys.executable).resolve():
        raise PilotFailure("unsupported_runtime")
    return [
        "/usr/bin/systemd-run", "--user", "--scope", "--slice=app.slice", "--quiet", "--collect",
        "--unit=" + unit, "-p", f"MemoryMax={size}", "-p", "MemorySwapMax=0",
        "-p", "CPUQuota=100%", "-p", f"TasksMax={limits.tasks}",
        "-p", f"RuntimeMaxSec={math.ceil((limits.wall_ms + limits.cleanup_ms) / 1000) + 1}s",
        "/usr/bin/prlimit", f"--as={size * 2}", f"--cpu={limits.cpu_seconds}",
        "--core=0", "--nofile=64", "--fsize=1048576", "--",
        "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--disable-userns",
        "--new-session", "--die-with-parent", "--cap-drop", "ALL", "--clearenv",
        "--dev", "/dev", "--size", "8388608", "--tmpfs", "/tmp",
        "--ro-bind", str(prefix / "bin" / version), "/py/bin/" + version,
        "--ro-bind", str(prefix / "lib" / version), "/py/lib/" + version,
        "--tmpfs", "/py/lib/" + version + "/site-packages",
        "--ro-bind", "/usr/lib", "/usr/lib", "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib", "/lib64",
        "--ro-bind-data", str(worker_fd), "/worker.py",
        "--ro-bind-data", str(model_fd), "/model",
        "--remount-ro", "/", "--chdir", "/tmp", "--",
        "/py/bin/" + version, "-I", "-B", "-S", "-c", _BOOT,
    ]


def _expected_scope(unit):
    uid = os.getuid()
    return Path(f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice") / unit


def _scope(pid, unit):
    try:
        relative = Path(f"/proc/{pid}/cgroup").read_text().strip().removeprefix("0::/")
    except FileNotFoundError:
        return None
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or path.name != unit:
        return None
    return Path("/sys/fs/cgroup") / path


def _check_limits(path, limits):
    if path is None or not os.access(path / "cgroup.kill", os.W_OK):
        raise PilotFailure("scope_missing")
    expected = {"memory.max": limits.memory_mib * 1024 ** 2,
                "memory.swap.max": 0, "pids.max": limits.tasks}
    for key, value in expected.items():
        if (path / key).read_text().strip() != str(value):
            raise PilotFailure("scope_limits")
    quota, period = (path / "cpu.max").read_text().split()
    if quota == "max" or int(quota) > int(period):
        raise PilotFailure("scope_limits")


def _account(group, stats):
    """Read mandatory counters while the worker is waiting for the final ACK."""
    def counters(name):
        return {k: int(v) for k, v in (row.split() for row in (group / name).read_text().splitlines())}

    stats.scope_peak_bytes = int((group / "memory.peak").read_text())
    stats.scope_cpu_ms = counters("cpu.stat")["usage_usec"] / 1000
    memory = counters("memory.events")
    if counters("pids.events")["max"] or any(memory[k] for k in ("max", "oom", "oom_kill")):
        raise PilotFailure("resource_limit")


def _reap(proc, stats):
    if proc.returncode is None:
        pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
        if pid:
            proc.returncode = os.waitstatus_to_exitcode(status)
            stats.cpu_ms = round((usage.ru_utime + usage.ru_stime) * 1000, 3)
            stats.max_rss_kib = usage.ru_maxrss
    return proc.returncode is not None


def _empty(scope):
    if scope is None:
        return True
    try:
        return "populated 0" in (scope / "cgroup.events").read_text().splitlines()
    except OSError as exc:
        # A transient scope can disappear after open but before read.
        if exc.errno in (errno.ENOENT, errno.ENODEV):
            return True
        raise


def _cleanup(proc, group, stats, grace):
    until = time.monotonic() + grace
    # A process can exit after forking a descendant in another session.
    # cgroup.kill addresses the whole one-shot scope, not just the leader.
    try:
        if group is not None and not _empty(group):
            try:
                (group / "cgroup.kill").write_text("1")
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.ENODEV) or not _empty(group):
                    raise
        if not _reap(proc, stats):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                proc.kill()
        while not _reap(proc, stats) or not _empty(group):
            if time.monotonic() >= until:
                raise PilotFailure("cleanup_failed")
            time.sleep(.002)
        if time.monotonic() > until:
            raise PilotFailure("cleanup_failed")
        stats.reaped = True
    except (OSError, PilotFailure):
        _BLOCKED.set()
        raise PilotFailure("cleanup_failed") from None
    finally:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()


def _exchange(proc, unit, data, limits, stats, start, check, authorize_write):
    """All pipe operations are non-blocking. Never buffer or echo stderr."""
    group = _expected_scope(unit)
    accounted = False
    try:
        with selectors.DefaultSelector() as selector:
            for stream in (proc.stdout, proc.stderr, proc.stdin):
                os.set_blocking(stream.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ)
            selector.register(proc.stderr, selectors.EVENT_READ)
            pending = memoryview(b"G" + data)
            response = bytearray()
            while True:
                check()
                if not selector.get_map() and _reap(proc, stats):
                    break
                for key, _ in selector.select(limits.poll_ms / 1000):
                    check()
                    stream = key.fileobj
                    if stream is proc.stdin:
                        with authorize_write():
                            check()
                            try:
                                sent = os.write(stream.fileno(), pending[:16384])
                            except BlockingIOError:
                                continue
                        pending = pending[sent:]
                        stats.written_bytes = stats.input_bytes - len(pending)
                        if not pending:
                            stats.dispatched = True
                            selector.unregister(stream)
                        continue
                    chunk = os.read(stream.fileno(), 8192)
                    if not chunk:
                        selector.unregister(stream)
                    elif stream is proc.stderr and chunk == bytes([0]) and stats.dispatched and not accounted:
                        _account(group, stats)
                        check()
                        os.write(proc.stdin.fileno(), b"A")
                        proc.stdin.close()
                        accounted = True
                    elif stream is proc.stderr:
                        stats.error_bytes += len(chunk)
                        if stats.error_bytes > limits.error_bytes:
                            raise PilotFailure("stderr_limit")
                    elif stats.startup_ms is None:
                        if chunk != b"R":
                            raise PilotFailure("startup_failed")
                        if _scope(proc.pid, unit) != group:
                            raise PilotFailure("unexpected_scope")
                        _check_limits(group, limits)
                        stats.startup_ms = round(1000 * (time.monotonic() - start), 3)
                        selector.register(proc.stdin, selectors.EVENT_WRITE)
                    else:
                        stats.output_bytes += len(chunk)
                        if stats.output_bytes > limits.output_bytes:
                            raise PilotFailure("stdout_limit")
                        response.extend(chunk)
            if proc.returncode or pending or stats.startup_ms is None or not accounted:
                raise PilotFailure("worker_failed")
            if stats.error_bytes:
                raise PilotFailure("worker_stderr")
            check()
            return bytes(response)
    finally:
        _cleanup(proc, group, stats, limits.cleanup_ms / 1000)


def supervise(worker, model, data, limits, stats, start, check, authorize_write):
    """Run a pinned one-shot worker. Admission is serialized per host process."""
    stats.input_bytes = len(data)
    if len(data) > limits.input_bytes:
        raise PilotFailure("input_limit")
    if not _SLOT.acquire(blocking=False):
        raise PilotFailure("busy")
    try:
        if _BLOCKED.is_set():
            raise PilotFailure("quarantined")
        check()
        unit = "know-pilot-" + uuid.uuid4().hex + ".scope"
        if not _expected_scope(unit).parent.is_dir() or _expected_scope(unit).exists():
            raise PilotFailure("scope_missing")
        with ExitStack() as stack:
            files = []
            for raw in (worker, model):
                f = stack.enter_context(tempfile.TemporaryFile())
                f.write(raw)
                f.seek(0)
                files.append(f.fileno())
            args = _args(unit, *files, limits)
            env = {k:os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
                   if k in os.environ}
            check()
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, bufsize=0, close_fds=True,
                                    pass_fds=tuple(files), start_new_session=True, env=env, cwd="/")
            return _exchange(proc, unit, data, limits, stats, start, check, authorize_write)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise PilotFailure("isolation_failed") from None
    finally:
        _SLOT.release()
