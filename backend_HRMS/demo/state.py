"""Small, bounded review state shared by workers on a single VPS."""
import hashlib
import json
import os
import stat
import tempfile
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from .employee import Employee


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def private_directory(namespace):
    root = Path("/dev/shm")
    if not root.is_dir():
        root = Path(tempfile.gettempdir())
    owner = str(os.geteuid()) if os.name != "nt" else ""
    folder = root / ("hrms-review-" + digest(owner + namespace)[:32])
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name != "nt" and
            (info.st_uid != os.geteuid() or info.st_mode & 0o077)):
        raise PermissionError("Unsafe review directory")
    return folder


@contextmanager
def transaction(folder, seed, email):
    # Lock a stable inode while atomically replacing the separate JSON file.
    # Closing the handle also releases the lock after an exception.
    with (folder / "lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        path = folder / "state.json"
        original = path.read_bytes() if path.exists() else b"{}"
        data = json.loads(original)
        sessions = {key: Employee(seed, email, snapshot)
                    for key, snapshot in data.get("sessions", {}).items()}
        challenges = data.get("challenges", {})
        attempts = deque(data.get("attempts", []))
        yield sessions, challenges, attempts
        updated = json.dumps(dict(
            sessions={key: emp.snapshot() for key, emp in sessions.items()},
            challenges=challenges, attempts=list(attempts)
        ), separators=(",", ":")).encode()
        if updated != original:
            pending = folder / "pending"
            pending.write_bytes(updated)
            pending.replace(path)
