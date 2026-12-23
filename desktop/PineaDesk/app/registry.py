"""Read the MaixCAM app registry without importing or starting any apps."""

import hashlib
import os
import stat
from pathlib import Path


_PRIORITY = {"minicpm_go": 0, "benchmark": 1, "settings": 2, "camera": 3}
_SKIP = {"basic", "launcher", "pinea_desk"}
_OMNI = "map_omni_cam2"
_HARNESS = "o5_harness"
_O5_BINARY = Path("/maixapp/modelbest/current/apps/map_omni_cam2/o5-harness-rs")


def _valid_id(value):
    return (
        0 < len(value) <= 255
        and value.isascii()
        and value[0] != "-"
        and value.lower() not in _SKIP
        and all(c.isalnum() or c in "_-" for c in value)
    )


def _sections(stream):
    # Read one section at a time. A malformed section must not change the
    # preceding app's metadata or prevent later installed apps from loading.
    app_id = ""
    fields = None
    for line in stream:
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            if fields is not None:
                yield app_id, fields
            fields = None
            app_id, close, tail = line[1:].partition("]")
            tail = tail.strip()
            if close and (not tail or tail.startswith(("#", ";"))) and _valid_id(app_id):
                fields = {}
        elif fields is not None:
            key, sep, value = line.partition("=")
            key = key.strip().lower()
            if sep and key in ("name", "name[zh]", "name[zh-cn]", "icon", "exec"):
                fields[key] = value.strip()
    if fields is not None:
        yield app_id, fields


def _regular(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except (OSError, ValueError):
        return False


def _has_entry(directory, app_id, entry):
    choices = ("main.sh", "main.py", app_id)
    if entry:
        # switch_app uses the declared exec, even if other files exist.
        return entry in choices and _regular(os.path.join(directory, entry))
    return any(_regular(os.path.join(directory, name)) for name in choices)


def _icon(directory, value):
    # The desktop only renders static images. Lottie packages sometimes
    # include a PNG of the same name alongside the JSON animation.
    stem, ext = os.path.splitext(value)
    if ext.lower() == ".json":
        value = stem + ".png"
    elif ext.lower() != ".png":
        value = ""
    for name in (value, "icon.png"):
        if not name or "\x00" in name or "\\" in name or ":" in name:
            continue
        if os.path.isabs(name) or ".." in name.split("/"):
            continue
        try:
            path = os.path.realpath(os.path.join(directory, name))
            if os.path.commonpath((directory, path)) == directory and _regular(path):
                return path
        except (OSError, ValueError):
            continue
    return ""


def _has_both_clients(root):
    # A managed replacement alone is not an original firmware entry. Only
    # expose the shortcut while the pinned ModelBest wrapper is still installed.
    if root != "/maixapp/apps":
        return False
    try:
        from session import SDK_SERVICES, sdk_ready, verified

        wrapper = Path(root, _OMNI, "main.py")
        return (
            _O5_BINARY.is_file()
            and os.access(_O5_BINARY, os.X_OK)
            and sdk_ready(_OMNI)
            and verified(_OMNI)
            and hashlib.sha256(wrapper.read_bytes()).hexdigest() == SDK_SERVICES[_OMNI]
        )
    except (ImportError, KeyError, OSError):
        return False


def list_apps(root="/maixapp/apps"):
    """Return launchable installed apps in stable desktop order."""
    apps = []
    seen = set()
    root = os.path.realpath(root)
    info = os.path.join(root, "app.info")
    if not _regular(info):
        return []
    original = None
    try:
        with open(info, encoding="utf-8-sig", errors="replace") as stream:
            for app_id, fields in _sections(stream):
                if app_id in seen:
                    continue
                seen.add(app_id)
                directory = os.path.join(root, app_id)
                if os.path.realpath(directory) != directory:
                    continue
                if not _has_entry(directory, app_id, fields.get("exec")):
                    continue
                name = (
                    fields.get("name[zh]")
                    or fields.get("name[zh-cn]")
                    or fields.get("name")
                    or app_id
                )
                apps.append(
                    {
                        "id": app_id,
                        "name": name.replace("\x00", "") or app_id,
                        "icon": _icon(directory, fields.get("icon", "")),
                        "managed": app_id in ("minicpm_go", "benchmark", "imu_ahrs"),
                    }
                )
                if app_id == _OMNI and fields.get("exec") == "main.py":
                    original = apps[-1]
    except OSError:
        return []
    apps.sort(key=lambda item: _PRIORITY.get(item["id"], len(_PRIORITY)))
    if original and _HARNESS not in seen and _has_both_clients(root):
        # Keep the physical registry and OTA ownership unchanged. The only
        # virtual target is constructed here, never parsed from app.info.
        official = dict(original, id=_HARNESS, name="O5 Harness", firmware_id=_OMNI)
        original.update(name="实时对话", icon="")
        apps.remove(original)
        start = sum(item["id"] in _PRIORITY for item in apps)
        apps[start:start] = [official, original]
    return apps
