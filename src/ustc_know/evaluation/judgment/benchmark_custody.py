"""Single-custodian, offline registration and irreversible-by-API batch claims.

The caller authenticates the external credential independently of the run tree.
The host account, its stable state directory and its clock are trusted.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat

from ustc_know.corpus.snapshot import digest, encoded
from . import benchmark


_PROTOCOL = "pilot-custody-1"
_SHA = re.compile(r"[a-f0-9]{64}")
_EXTERNAL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@-]{0,255}")
_DIR_FLAGS = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
_MAX_RECORD = 64 * 1024


def default_directory() -> Path:
    """The trusted operator must keep the same state home for all formal runs."""
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not base.is_absolute() or ".." in base.parts:
        raise ValueError("the custodian state home must be absolute")
    return base / "ustc-know" / "custody"


def _now():
    return datetime.now(timezone.utc)


def _instant(text):
    if not isinstance(text, str) or len(text) > 64:
        raise ValueError("invalid custody timestamp")
    instant = datetime.fromisoformat(text)
    if instant.tzinfo is None:
        raise ValueError("custody timestamps require an explicit offset")
    return instant


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError("invalid custody fingerprint")
    return value


@contextmanager
def _directory(path, *, create=False):
    """Pin each directory component. Only registration may create state."""
    if path.anchor != "/" or ".." in path.parts or len(path.parts) < 2:
        raise ValueError("expected an absolute, non-root directory")
    fd = os.open("/", _DIR_FLAGS)
    try:
        # A user namespace can map the filesystem root and sticky /tmp to an
        # overflow UID. The vault and all record files must still be ours.
        trusted = {0, os.getuid(), os.fstat(fd).st_uid}
        for part in path.parts[1:]:
            try:
                child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    os.fsync(fd)
                child = os.open(part, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if (info.st_uid not in trusted
                    or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)):
                raise PermissionError("custody path has an untrusted ancestor")
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("expected an owner-private directory")
        yield fd
    finally:
        os.close(fd)


def _read(fd, name, *, limit=_MAX_RECORD):
    handle = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(handle)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise PermissionError("expected a private, single-link regular record")
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("missing or oversized custody record")
    record = json.loads(raw)
    if type(record) is not dict or encoded(record) != raw:
        raise ValueError("noncanonical custody record")
    return record, digest(raw)


def _write_once(fd, name, record):
    raw = encoded(record)
    handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    with os.fdopen(handle, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(handle)
    os.fsync(fd)
    return digest(raw)


def _unused(fd, *names):
    for name in names:
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise FileExistsError("registration or custody slot is already occupied")


def describe(root, seal_sha256):
    """Read only the original manifest. No registration, regeneration or dispatch."""
    with _directory(Path(root).absolute() / "seal") as fd:
        manifest, actual = _read(fd, "manifest.json", limit=4 * 1024 * 1024)
    if actual != _sha(seal_sha256):
        raise ValueError("unexpected seal fingerprint")
    if manifest.get("version") != benchmark.VERSION or manifest.get("synthetic_only") is not True:
        raise ValueError("unexpected benchmark version or scope")
    benchmark._validate_plan(manifest.get("plan"))
    _instant(manifest.get("frozen_at"))
    splits = manifest.get("splits")
    batch = splits.get("holdout") if isinstance(splits, dict) else None
    if not isinstance(batch, dict):
        raise ValueError("missing holdout identity")
    # Never key the reservation on an execution plan, timestamp, path or caller ID.
    identity = {"version": manifest["version"], "anchor_sha256": _sha(batch.get("anchor_sha256")),
                "assignment_sha256": _sha(batch.get("assignment_sha256"))}
    return {
        "seal_sha256": actual, "plan_sha256": digest(encoded(manifest["plan"])),
        "frozen_at": manifest["frozen_at"], "holdout_sha256": digest(encoded(identity)),
    }


def _check(root, seal_sha256, credential):
    expected = describe(root, seal_sha256)
    if type(credential) is not dict or set(credential) != {*expected, "registered_at", "registration_id"}:
        raise ValueError("unexpected credential fields")
    if any(credential[key] != value for key, value in expected.items()):
        raise ValueError("external pin does not match this seal and plan")
    identifier = credential["registration_id"]
    if not isinstance(identifier, str) or not _EXTERNAL_ID.fullmatch(identifier):
        raise ValueError("invalid external registration ID")
    registered = _instant(credential["registered_at"])
    if not _instant(expected["frozen_at"]) <= registered <= _now():
        raise ValueError("external registration outside the valid chronology")
    return {**expected, "registered_at": credential["registered_at"], "registration_id": identifier}


@contextmanager
def _vault(root, custody_dir, *, create=False, read_only=False):
    path = default_directory() if custody_dir is None else Path(custody_dir)
    run = Path(root).absolute()
    if path.is_relative_to(run) or run.is_relative_to(path):
        raise ValueError("custodian state and experiment directories must be separate")
    with _directory(path, create=create) as fd:
        fcntl.flock(fd, fcntl.LOCK_SH if read_only else fcntl.LOCK_EX)
        yield fd


def _names(pin):
    key = pin["holdout_sha256"]
    event = digest(encoded(pin["registration_id"]))
    return (f"registration-{key}.json", f"external-{event}.json",
            f"claim-{key}.json", f"consumption-{key}.json")


def _record(fd, name, expected, field, earliest):
    data, fingerprint = _read(fd, name)
    timestamp = data.get(field)
    instant = _instant(timestamp)
    if data != {**expected, field: timestamp} or not earliest <= instant <= _now():
        raise ValueError("custody record or chronology mismatch")
    return fingerprint, instant


def _registration(fd, pin):
    name, external, _, _ = _names(pin)
    sha, when = _record(fd, name, {"protocol": _PROTOCOL, "credential": pin},
                        "recorded_at", _instant(pin["registered_at"]))
    entry, _ = _read(fd, external)
    if entry != {"protocol": _PROTOCOL, "registration_sha256": sha}:
        raise ValueError("external registration does not identify this exact seal")
    return sha, when


def register(root, seal_sha256, credential, *, custody_dir=None) -> str:
    """Pin an independently verified external record, one ID and one plan per batch."""
    pin = _check(root, seal_sha256, credential)
    with _directory(Path(root).absolute() / "seal") as seal:
        _unused(seal, "consumed.json")
    with _vault(root, custody_dir, create=True) as fd:
        name, external, claim, consumption = _names(pin)
        _unused(fd, name, external, claim, consumption)
        sha = _write_once(fd, name, {"protocol": _PROTOCOL, "credential": pin,
                                     "recorded_at": _now().isoformat()})
        _write_once(fd, external, {"protocol": _PROTOCOL, "registration_sha256": sha})
        return sha


def _marker(root, pin, claimed):
    with _directory(Path(root).absolute() / "seal") as seal:
        return _record(seal, "consumed.json", {"manifest_sha256": pin["seal_sha256"]},
                       "consumed_at", claimed)


def _binding(pin, registration_sha256):
    return {"protocol": _PROTOCOL, "registration_sha256": registration_sha256,
            **{key: pin[key] for key in ("holdout_sha256", "seal_sha256", "plan_sha256")}}


def _release_proof(fd, root, pin):
    registration, recorded = _registration(fd, pin)
    _, _, claim, _ = _names(pin)
    binding = _binding(pin, registration)
    claim_sha, claimed = _record(fd, claim, binding, "claimed_at", recorded)
    marker_sha, consumed = _marker(root, pin, claimed)
    return {**binding, "claim_sha256": claim_sha, "marker_sha256": marker_sha}, consumed


def open_registered(root, seal_sha256, credential, *, custody_dir=None):
    """Durably burn the global slot before asking the benchmark to open the local seal."""
    pin = _check(root, seal_sha256, credential)
    directory = Path(root).absolute() / "seal"
    custody_dir = default_directory() if custody_dir is None else custody_dir
    with _vault(root, custody_dir) as fd:
        registration, _ = _registration(fd, pin)
        _, _, claim, consumption = _names(pin)
        _unused(fd, claim, consumption)
        with _directory(directory) as seal:
            _unused(seal, "consumed.json")
        binding = _binding(pin, registration)
        claim_sha = _write_once(fd, claim, {**binding, "claimed_at": _now().isoformat()})
    # The durable claim excludes other processes even while the vault lock is released.
    # No cleanup or retry on any failure from this point, including interruption.
    rows = benchmark.open_holdout(directory, seal_sha256)
    _check(root, seal_sha256, pin)
    with _vault(root, custody_dir) as fd:
        receipt, _ = _release_proof(fd, root, pin)
        if receipt["claim_sha256"] != claim_sha:
            raise ValueError("global claim changed during opening")
        _write_once(fd, consumption, {**receipt, "released_at": _now().isoformat()})
    return rows


def verify_replay(root, seal_sha256, credential, *, custody_dir=None) -> dict:
    """Verify one completed opening. Never create state, claim, regenerate or execute."""
    pin = _check(root, seal_sha256, credential)
    with _vault(root, custody_dir, read_only=True) as fd:
        receipt, consumed = _release_proof(fd, root, pin)
        consumption_sha, _ = _record(fd, _names(pin)[3], receipt, "released_at", consumed)
        return {**receipt, "consumption_sha256": consumption_sha}
