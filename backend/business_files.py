"""Share a single OS lock and atomic replacement across dashboard and CLI readers."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile


class RefreshError(Exception):
    """Only fixed, non-sensitive messages may reach the scheduler."""


@contextmanager
def report_lock(path):
    # Do not remove the lock file. Closing the handle (including after a crash)
    # releases the OS lock without allowing two processes to lock different files.
    with path.with_suffix(".lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RefreshError("Không khóa được báo cáo. Kiểm tra tác vụ đang chạy.") from None
        yield


def save(path, content, *, replace=True):
    path.parent.mkdir(exist_ok=True, parents=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp")
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            os.replace(tmp, path)
        else:
            # Publish a fully written, immutable file. Never replace a name
            # created by a competing writer, even across process boundaries.
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
