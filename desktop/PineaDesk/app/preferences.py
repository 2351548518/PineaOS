"""Two desktop options. Atomic saves on user changes only, never on redraw."""

import json, os, stat, tempfile
from pathlib import Path

OPTIONS = Path("/var/lib/pineadesk/options.json")


def valid(data):
    return (
        isinstance(data, dict)
        and set(data) == {"theme", "mode"}
        and (data["theme"] is None or type(data["theme"]) is int and 0 <= data["theme"] <= 3)
        and data["mode"] in ("cold", "light", "full")
    )


def read(path=OPTIONS):
    try:
        if path.resolve() != path:
            return None
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 100
            or info.st_nlink != 1
            or (os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077))
        ):
            return None
        data = json.loads(path.read_bytes())
        if valid(data):
            return data
    except (OSError, ValueError, TypeError, RuntimeError):
        pass
    return None


def save(theme, mode, path=OPTIONS):
    data = dict(theme=theme, mode=mode)
    if not valid(data):
        return False
    try:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        info = path.parent.stat()
        if path.resolve() != path or (
            os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o022)
        ):
            return False
        fd, name = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(json.dumps(data, separators=(",", ":")).encode())
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, path)
            if os.name == "posix":
                fd = os.open(path.parent, os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            return True
        finally:
            Path(name).unlink(missing_ok=True)
    except (RuntimeError, OSError):
        return False
