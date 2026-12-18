# Local judgment worker

The operator-only execution path in `evaluation/judgment/runtime.py` accepts
a short-lived authorized view, a trusted host specification and a run identifier.
There is no online route. Never pass a model or real inputs to the old synchronous
`run_judge` test adapter. Its shared lock protects cooperating tests, not process
isolation. Real documents remain out of scope without individual approval.

## Execution contract

The operator pins the model bytes, Python runner bytes and instruction text
outside the worker. Their SHA-256 digests, the rubric, model identifier and limits
bind the configuration. Model files are data only. Use reviewed worker code,
never arbitrary pickles or model-provided Python. The host, Python installation,
system libraries, permission writer, clock and expected digests are trusted.
Fingerprints detect changes relative to a trusted value. They cannot authenticate
an operator or make a malicious host safe.

The input is one newline-terminated UTF-8 JSON object over a pipe containing only `protocol`,
`rubric`, `instruction`, `query`, and the granted `document` projection.
The only accepted output is one bounded judge-proposal-1 object. The worker
reads one line and does not wait for EOF. After a successful return the trusted
bootstrap waits for acknowledgement while the host checks resource counters.
Only semantic abstentions (insufficient or conflict) are accepted from the
worker. It does not set the model identity, execution status or grant. Keep exception text,
stderr, payloads and generated reasons out of ordinary logs. A supervised
timeout, cancellation, revocation, resource error or crash has a host code and
no usable proposal. A completed malformed response remains explicitly invalid.
Count these failures on the first attempt. Never convert one to grade zero.

One admission slot per supervisor process, zero waiting queue. Contention is
reported as `busy`; the operator must run one supervisor per pilot. All worker
processes are fresh. A warm measurement means a warmed host file cache.
The elapsed budget starts at request entry. A grant must cover the entire
configured execution and cleanup allowance. Expiry, scheduled revocation and
the start of a second matching authorization all limit validity. Revoked or
expired historical grants do not prevent a later unique valid grant.
Every proposal binds its specific grant ID, including an instantaneous
transition between grants in a single revision. Subsecond check times are
retained. An observed wall-clock rollback invalidates the active job.
Supervised grants must use a small, separately approved ledger (32 KiB
maximum in this profile). Larger ledgers are rejected before parsing; the
ordinary offline ledger contract is unchanged.

The permission writer atomically replaces the ledger under an exclusive lock.
A shared, nonblocking lock covers each nonblocking write to the worker. No
lock is retained across inference or pipe waits. A committed ledger replacement
invalidates every old task. The host polls ledger identity, cancellation and
the clock while supervising. On change it closes the execution, discards the
response and reaps the group. On success it reconstructs the exact authorized
projection and checks the grant again before returning. Append and export
must perform their own checks. This does not retract bytes already delivered.

## Required local facilities

The measured backend is CPU-only Linux with a uv-managed CPython 3.12,
Bubblewrap user, mount, process and network namespaces, prlimit and a delegated
systemd user scope with cgroup v2. No elevated service installation, user home,
credential variables, network interfaces other than private loopback, GPU
device, source cache or event store is provided to a worker. Runtime mounts
are read-only. The worker gets an empty temporary filesystem and anonymous
read-only copies of its runner and model. While the generic specification has
a 64 MiB allocation guard, this tested profile enforces a stricter 1 MiB file
limit during setup. The pilot uses compressed artifacts below that ceiling,
standard-library workers and no persistent model server.

The host verifies live memory, swap, process-count and CPU limits before any
task bytes are sent. It samples CPU consumption and peak memory from the
live scope before acknowledging the worker. It rejects observed task-limit
and memory-limit events even when a worker catches the error and returns.
It bounds stdin, stdout and stderr, uses a monotonic clock,
kills the whole dedicated cgroup when needed, and checks that it is empty.
Unconfirmed cleanup quarantines the supervisor. Investigate the affected scope
before restarting. Failures do not fall back to direct execution. This backend
assumes working local filesystems and a responsive kernel, and provides no
hard real-time guarantees during machine suspension or kernel stalls.

## Synthetic preflight

Run from a clean checkout with the locked evaluation dependencies. Use a
private output path outside the repository. The script only uses synthetic
fixtures, changes the test clock, and kills its own disposable processes.
Run each case 20 times before model use, then pin the output digest and the
matching runtime revision in the experiment plan.

```sh
uv run --locked --extra eval python tests/pilot_faults.py --repeats 20
```

The fixture settings are frozen in the script. The wall limit is 400 ms with
500 ms for cleanup, 10 ms polling and a maximum measured 200 ms from controller
intervention to termination. No output, privacy, resource or cleanup failures
are allowed. The test includes cancellation under contention, blocked input,
output floods, blocked and late responses, revocation, expiry, new sessions
in descendant processes, terminating the host itself, memory and task ceilings,
and a fresh successful request after failure. Startup, cleanup, input and
resource limits in other configurations must be separately validated. The
portable test suite never substitutes a successful mock for this live check.

See the [Bubblewrap isolation model](https://github.com/containers/bubblewrap),
[systemd-run scopes](https://man7.org/linux/man-pages/man1/systemd-run.1.html)
and [kernel cgroup v2 documentation](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html)
for the boundaries used here.
