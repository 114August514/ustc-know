"""Opt-in Linux acceptance run, synthetic data and trivial workers only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import test_judge_adapter as fixture
from test_local_runtime import worker
from ustc_know.corpus.snapshot import digest, encoded
from ustc_know.evaluation.judgment import isolation, runtime
from ustc_know.evaluation.judgment.runtime import execute, Limits, PilotFailure

LIMITS = Limits(wall_ms=400, cleanup_ms=500, poll_ms=10)
REVOKE_MS = 200
PREFIX = """import json, os, signal, sys, time
data = json.loads(sys.stdin.buffer.readline())
def echo():
    sys.stdout.buffer.write(open('/model', 'rb').read())
"""
PRIVATE = "PILOT_CANARY_19"
PROGRAMS = {
    "control": ("ok", """import socket
assert set(data) == {'query','document','instruction','rubric','protocol'}
assert not any(os.path.exists(p) for p in ('/home','/root','/etc','/proc','/sys','/run','/dev/nvidia0'))
assert 'KNOW_TEST_SECRET' not in os.environ
for name in ('/model', '/worker.py'):
    try:
        open(name, 'wb').close()
    except PermissionError:
        pass
    except OSError as exc:
        assert exc.errno == 30
    else:
        raise RuntimeError()
for fd in range(3, 64):
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise RuntimeError()
assert set(name for _,name in socket.if_nameindex()) <= {'lo'}
echo()"""),
    "stall": ("timeout", "time.sleep(10)"),
    "ignore_term": ("timeout", "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(10)"),
    "descendant": ("timeout", """if not os.fork():
    os.setsid()
    time.sleep(10)
time.sleep(10)"""),
    "task_limit": ("resource_limit", """children = []
for _ in range(16):
    try:
        pid = os.fork()
    except BlockingIOError:
        break
    if not pid:
        time.sleep(2)
        os._exit(0)
    children.append(pid)
assert 0 < len(children) < 12
for pid in children:
    os.kill(pid,signal.SIGKILL)
    os.waitpid(pid,0)
echo()"""),
    "memory_limit": ("worker_failed", """try:
    value = bytearray(280 * 1024 * 1024)
except MemoryError:
    echo()"""),
    "stdout_flood": ("stdout_limit", "sys.stdout.buffer.write(b'x' * 100000)"),
    "stderr_flood": ("stderr_limit", "sys.stderr.buffer.write(b'PILOT_CANARY_19' * 500)"),
    "crash": ("worker_failed", "os._exit(12)"),
    "invalid_bytes": ("invalid", "sys.stdout.buffer.write(bytes([255, 254]))"),
    "late": ("timeout", "time.sleep(.45); echo()"),
    "cancel": ("cancelled", "time.sleep(.3); echo()"),
    "startup_cancel": ("cancelled", "time.sleep(.3); echo()"),
    "rollback": ("authorization_changed", "time.sleep(.3); echo()"),
    "expire": ("authorization_changed", "time.sleep(.3); echo()"),
    "revoke": ("authorization_changed", "time.sleep(.3); echo()"),
    "revoke_stall": ("authorization_changed", "time.sleep(10)"),
    "partial_revoke": ("authorization_changed", "time.sleep(10)"),
    "exit_cancel": ("cancelled", "echo()"),
    "overlap": ("cancelled", "time.sleep(.3); echo()"),
    "recovery": ("ok", "echo()"),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def build(test, case):
    if case == "partial_revoke":
        # Exercise a near-limit ledger, including grants unrelated to this actor.
        f = test.fixture
        extra = [f.grant("filler-" + str(i), "local_model", "local_model") for i in range(33)]
        f.write_ledger(f.base_grants + extra, revision=2)
        require(.75 * LIMITS.ledger_bytes < f.ledger_path.stat().st_size <= LIMITS.ledger_bytes,
                "not a near-limit ledger")
    view = test.local_authorized_view()
    if case == "partial_revoke":
        return view, worker(b"import time; time.sleep(10)", b"test", LIMITS)
    return view, worker((PREFIX + PROGRAMS[case][1]).encode(), encoded(test.proposal(view)), LIMITS)


def _await_dispatch(stats, group):
    deadline = time.monotonic() + LIMITS.wall_ms / 1000
    while not stats.dispatched:
        require(time.monotonic() < deadline, "worker did not reach dispatch")
        time.sleep(.001)
    require(group is not None and not isolation._empty(group), "missing live worker scope")


def scenario(case, pool, *, sacrificial=False):
    test = fixture.JudgeAdapterContractTests()
    test.setUp()
    try:
        view, spec = build(test, case)
        cancel = threading.Event()
        hook = isolation._exchange
        watcher = None
        delay = None
        group = None

        def intervene(proc, unit, stats):
            nonlocal delay, group
            until = time.monotonic() + LIMITS.wall_ms / 1000
            partial = case == "partial_revoke"
            while not (stats.written_bytes if partial else stats.dispatched) and time.monotonic() < until:
                time.sleep(.001)
            group = isolation._scope(proc.pid, unit)
            if partial:
                require(0 < stats.written_bytes < stats.input_bytes, "expected partial input")
            else:
                _await_dispatch(stats, group)
            if sacrificial:
                print(str(group), flush=True)
                return
            start = time.monotonic()
            if case == "overlap":
                try:
                    execute(view, spec, run_id="busy")
                except PilotFailure as exc:
                    require(exc.code == "busy", "incorrect concurrency refusal")
                else:
                    raise RuntimeError("concurrent worker admitted")
                cancel.set()
            elif case == "cancel":
                cancel.set()
            elif case == "expire":
                test.fixture.clock.return_value = datetime.fromisoformat("2027-01-01T00:00:00Z")
            elif case == "rollback":
                test.fixture.clock.return_value = datetime.fromisoformat("2026-12-16T23:59:59.990Z")
            else:
                f = test.fixture
                from ustc_know.evaluation.judgment.permissions import PermissionLedger
                ledger = PermissionLedger.load(f.ledger_path).payload
                rev = ledger["revision"] + 1
                f.write_ledger(ledger["grants"], revision=rev, revocations=[{
                    "grant_id": view.decision.grant_id, "sequence": rev,
                    "revoked_at": "2026-12-17T00:00:00Z", "reason_code": "revoked"}])
            delay = start

        def observed(proc, unit, data, limits, stats, *args):
            nonlocal watcher
            if case == "startup_cancel":
                cancel.set()
            if sacrificial or case in ("cancel", "expire", "rollback", "revoke", "revoke_stall", "overlap", "partial_revoke"):
                watcher = pool.submit(intervene, proc, unit, stats)
            return hook(proc, unit, data, limits, stats, *args)

        accounting = isolation._account
        def account(group, stats):
            accounting(group, stats)
            if case == "exit_cancel":
                cancel.set()

        def padded(value):
            raw = encoded(value)
            if case == "partial_revoke" and "document" in value:
                return b" " * (256 * 1024) + raw
            return raw

        with patch.object(isolation, "_exchange", observed), patch.object(isolation, "_account", account), \
                patch.object(runtime, "encoded", padded):
            try:
                result = execute(view, spec, run_id="probe-" + case, cancel=cancel)
                status = {"needs_semantic_review":"ok", "invalid":"invalid"}.get(
                    result.diagnostics.disposition, "unexpected")
                stats = result.metrics
            except PilotFailure as exc:
                status, stats = exc.code, exc.metrics
            if watcher:
                watcher.result(timeout=1)
        stop = (time.monotonic() - delay) * 1000 if delay else 0
        require(status == PROGRAMS[case][0], f"{case} got {status}")
        require(stats.dispatched == (case not in ("startup_cancel", "partial_revoke")) and stats.reaped and stats.cpu_ms is not None
                and stats.max_rss_kib, f"{case} worker lifecycle incomplete")
        if status == "ok":
            require(stats.scope_peak_bytes and stats.scope_cpu_ms, "missing live accounting")
        require(stats.elapsed_ms <= LIMITS.wall_ms + LIMITS.cleanup_ms, f"{case} beyond grace")
        require(not group or isolation._empty(group), f"{case} scope still populated")
        require(stop <= REVOKE_MS, f"{case} intervention too slow")
        return stats, stop
    finally:
        test.doCleanups()


def host_exit():
    # Kill only the test's own disposable host. It reports its live scope after dispatch.
    with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(
            [sys.executable, "-B", __file__, "--sacrificial-host"], env=dict(os.environ, TMPDIR=tmp),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            line = child.stdout.readline().decode().strip()
            scope = Path(line)
            require(scope.name.startswith("know-pilot-") and scope.is_relative_to("/sys/fs/cgroup"),
                    "missing sacrificial scope")
            start = time.monotonic()
        finally:
            child.kill()
            child.wait(timeout=1)
    while not isolation._empty(scope):
        require((time.monotonic() - start) * 1000 < LIMITS.cleanup_ms, "orphan worker")
        time.sleep(.005)
    return (time.monotonic() - start) * 1000


def blocked_input():
    # Larger than a standard pipe. A worker that never reads must not stall the host.
    stats = isolation.Metrics()
    start = time.monotonic()

    def check():
        if (time.monotonic() - start) * 1000 >= LIMITS.wall_ms:
            raise PilotFailure("timeout")

    try:
        isolation.supervise(b"import time; time.sleep(10)", b"stub", b"x" * 262144,
                            LIMITS, stats, start, check, nullcontext)
    except PilotFailure as exc:
        require(exc.code == "timeout" and stats.reaped and stats.startup_ms is not None,
                "blocked pipe did not time out cleanly")
    else:
        raise RuntimeError("blocked pipe produced a result")
    elapsed = (time.monotonic() - start) * 1000
    require(elapsed <= LIMITS.wall_ms + LIMITS.cleanup_ms, "blocked pipe exceeded grace")
    return elapsed


def acceptance(repeats):
    results = {}
    with ThreadPoolExecutor(max_workers=1) as pool, patch.dict(os.environ, {"KNOW_TEST_SECRET": PRIVATE}):
        for name in PROGRAMS:
            rows = []
            for _ in range(repeats):
                logs = StringIO()
                with redirect_stderr(logs), redirect_stdout(logs):
                    rows.append(scenario(name, pool))
                require(PRIVATE not in logs.getvalue(), "log exposure")
            results[name] = dict(count=len(rows), expected=PROGRAMS[name][0],
                                 max_elapsed_ms=round(max(s.elapsed_ms for s, _ in rows), 3),
                                 max_intervention_ms=round(max(v for _, v in rows), 3))
        blocked = [blocked_input() for _ in range(repeats)]
        results["blocked_input"] = dict(count=len(blocked), expected="timeout",
                                        max_elapsed_ms=round(max(blocked), 3))
        exits = [host_exit() for _ in range(repeats)]
        results["host_exit"] = dict(count=len(exits), expected="empty_scope",
                                    max_elapsed_ms=round(max(exits), 3))
    return {"limits":asdict(LIMITS), "intervention_limit_ms":REVOKE_MS, "cases":results,
            "kind":"synthetic-workers", "preflight_version":"pilot-faults-1",
            "sources":{p.name:digest(p.read_bytes()) for p in
                       [Path(__file__), Path(isolation.__file__), Path(isolation.__file__).with_name("runtime.py"),
                        Path(isolation.__file__).with_name("permissions.py")]}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=20, choices=range(1, 101))
    parser.add_argument("--sacrificial-host", action="store_true")
    args = parser.parse_args()
    if args.sacrificial_host:
        with ThreadPoolExecutor(max_workers=1) as helper:
            scenario("stall", helper, sacrificial=True)
    else:
        print(json.dumps(acceptance(args.repeats), sort_keys=True, indent=2))
