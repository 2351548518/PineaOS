"""Local Wi-Fi settings for MaixCAM2. No shell, logs, scan history or SAVE_CONFIG.

The vendor SDK supplies AP discovery. Its persistent connect() rewrites /boot
and restarts the network service, so this screen uses only a transient STA
profile via the local wpa_supplicant control socket after a separate confirmation.
An optional startup profile uses a second, independently authorized local writer.
"""

from functools import lru_cache
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import socket
import stat
import struct
import subprocess
import time

CTRL = Path("/run/wpa_supplicant/wlan0")
USB = ("usb0", "usb1", "ncm0", "rndis0")
STA_IDLE = ("INACTIVE", "DISCONNECTED", "SCANNING")
STA_JOINING = ("AUTHENTICATING", "ASSOCIATING", "ASSOCIATED", "4WAY_HANDSHAKE", "GROUP_HANDSHAKE")
SELECTABLE = ("ok", "online", "reconnect")


@lru_cache(maxsize=1)
def _keyboard_masks():
    """A fixed alphabet of all 95 keyboard glyphs, independent of user input."""
    from PIL import Image, ImageDraw, ImageFont

    fonts = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    )
    if os.name == "nt":
        fonts = ("consolab.ttf", "consola.ttf")
    for path in fonts:
        try:
            font = ImageFont.truetype(path, 24)
            break
        except OSError:
            pass
    else:
        font = ImageFont.load_default()
    boxes = [font.getbbox(chr(code)) for code in range(32, 127)]
    y = (32 - min(b[1] for b in boxes) - max(b[3] for b in boxes)) // 2
    masks = []
    for code, (left, _, right, _) in enumerate(boxes, 32):
        mask = Image.new("L", (16, 32))
        draw = ImageDraw.Draw(mask)
        if code == 32:
            draw.line([(3, 22), (3, 25), (12, 25), (12, 22)], fill=170, width=2)
        else:
            draw.text(((16 - left - right) // 2, y), chr(code), font=font, fill=255)
        masks.append(mask)
    return tuple(masks)


def _send(command):
    info = CTRL.lstat()
    parent = CTRL.parent.lstat()
    if (
        not stat.S_ISSOCK(info.st_mode)
        or not stat.S_ISDIR(parent.st_mode)
        or info.st_uid
        or parent.st_uid
        or parent.st_mode & 2
        or CTRL.resolve() != CTRL
    ):
        raise OSError
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.22)
        # Linux abstract endpoint. The OS removes it on close.
        sock.bind(b"\0pinea-wlan-" + os.urandom(12))
        sock.connect(os.fsencode(CTRL))
        sock.send(command)
        raw = sock.recv(16384)
    if not raw or len(raw) >= 16384 or raw.startswith((b"FAIL", b"UNKNOWN")):
        raise OSError
    return raw.rstrip(b"\r\n")


def _status():
    data = {}
    for row in _send(b"STATUS").splitlines():
        key, _, val = row.partition(b"=")
        if key in (b"wpa_state", b"mode", b"id", b"ip_address"):
            data[key.decode("ascii")] = val.decode("ascii")
    return data


def _local_address(hex_ip):
    raw = bytes.fromhex(hex_ip)
    # /proc/net/tcp6 writes IPv6 as four little-endian 32-bit words on MaixCAM2.
    addr = ipaddress.ip_address(b"".join(raw[i : i + 4][::-1] for i in range(0, len(raw), 4)))
    return str(getattr(addr, "ipv4_mapped", None) or addr)


def _only_usb_sessions(addresses, proc=Path("/proc/net")):
    usb = {addresses.get(k) for k in USB}
    for table in ("tcp", "tcp6"):
        with (proc / table).open("r", encoding="ascii") as f:
            if "local_address" not in f.readline():
                return False
            for line in f:
                row = line.split()
                if len(row) < 4:
                    return False
                if row[3] not in ("01", "02", "03"):
                    continue
                local, port = row[1].split(":")
                if int(port, 16) == 22 and _local_address(local) not in usb:
                    return False
    return True


def _profiles():
    rows = _send(b"LIST_NETWORKS").splitlines()
    if not rows or not rows[0].startswith(b"network id"):
        raise ValueError
    profiles = {}
    for row in rows[1:]:
        fields = row.split(b"\t")
        if len(fields) != 4 or not re.fullmatch(rb"\d{1,9}", fields[0]) or fields[0] in profiles:
            raise ValueError
        profiles[fields[0]] = (fields[1], fields[3])
    return profiles


def _disabled(flags):
    # LIST_NETWORKS concatenates tags. TEMP-DISABLED is a retry backoff,
    # not a profile that has been disabled by the user.
    return b"[DISABLED]" in flags


def _context(radio, *, switch=False):
    """Return link state and the single profile whose auto-join we can restore."""
    try:
        from maix import sys as sdk

        addr = sdk.ip_address()
        if not isinstance(addr, dict):
            return "unknown", None
        if radio.is_ap_mode():
            return "ap", None
        if switch and not _only_usb_sessions(addr):
            return "ssh", None
        status = _status()
        if status.get("mode", "station").lower() != "station":
            return "busy", None
        profiles = _profiles()
        active = [i for i, (_, flags) in profiles.items() if not _disabled(flags)]
        if len(active) > 1:
            return "multiple", None
        state = status.get("wpa_state")
        current = status.get("id", "").encode("ascii")
        if not active:
            if state in STA_IDLE and not current:
                return "ok", None
            return "busy", None
        ident = active[0]
        name, flags = profiles[ident]
        if not name or (current and current != ident):
            return "busy", None
        if state == "COMPLETED" and current == ident and flags == b"[CURRENT]":
            return "online", (ident, name)
        # wlan0 may keep the previous DHCP address long after a hotspot
        # disappears. Auto-join and a live association have distinct UI states.
        if state in STA_IDLE + STA_JOINING and flags in (
            b"",
            b"[CURRENT]",
            b"[TEMP-DISABLED]",
            b"[CURRENT][TEMP-DISABLED]",
        ):
            return "reconnect", (ident, name)
        return "busy", None
    except Exception:
        return "unknown", None


def _current_name(ident):
    # LIST_NETWORKS can escape UTF-8 octets. Read the SSID alone, never the PSK.
    raw = _send(b"GET_NETWORK " + ident + b" ssid")
    if raw.startswith(b'"') and raw.endswith(b'"'):
        return raw[1:-1].decode("utf8")
    return bytes.fromhex(raw.decode("ascii")).decode("utf8")


def _restart_dhcp():
    # The PineaCam STA client serves wlan0 only. USB and wpa_supplicant stay up.
    subprocess.run(
        ["/usr/bin/systemctl", "--no-block", "try-restart", "udhcpc.service"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=1.0,
    )


class _FreshAddress:
    """Observe a fresh wlan0 IPv4 assignment, even for identical DHCP subnets."""

    def __init__(self):
        self.index = socket.if_nametoindex("wlan0")
        self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE)
        try:
            self.sock.bind((0, 0x10))  # RTMGRP_IPV4_IFADDR
            self.sock.setblocking(False)
            self.address = None
            _restart_dhcp()
        except Exception:
            self.close()
            raise

    def _consume(self, data):
        offset = 0
        while offset + 24 <= len(data):
            length, kind = struct.unpack_from("=IH", data, offset)
            end = offset + length
            if length < 24 or end > len(data):
                return
            family, _, _, _, index = struct.unpack_from("=BBBBI", data, offset + 16)
            if kind in (20, 21) and family == socket.AF_INET and index == self.index:
                pos = offset + 24
                while pos + 4 <= end:
                    size, tag = struct.unpack_from("=HH", data, pos)
                    if size < 4 or pos + size > end:
                        return
                    if tag == 2 and size == 8:  # IFA_LOCAL
                        ip = socket.inet_ntoa(data[pos + 4 : pos + 8])
                        if kind == 20:
                            self.address = ip  # RTM_NEWADDR
                        elif self.address == ip:
                            self.address = None
                    pos += (size + 3) & ~3
            offset += (length + 3) & ~3

    def ready(self, ip):
        for _ in range(32):
            try:
                packet, origin = self.sock.recvfrom(16384)
            except BlockingIOError:
                break
            if origin[0] == 0:
                self._consume(packet)
        return self.address == ip

    def close(self):
        self.sock.close()


def _protocol(flags):
    flags = flags.upper()
    if flags == "[ESS]":
        return "open"
    for akm, cipher in re.findall(r"\[(?:WPA2|RSN)-([A-Z0-9+]+)-([A-Z0-9+]+)\]", flags):
        if "PSK" in akm.split("+") and "CCMP" in cipher.split("+"):
            return "psk"
    return "other"


def _nearby(results):
    best = {}
    for ap in results:
        try:
            data = bytes(ap.ssid)
            if not 1 <= len(data) <= 32:
                continue
            name = data.decode("utf8")
            if not name.isprintable() or not name.strip():
                continue
            kind = _protocol(ap.security)
            rssi = max(-127, min(0, int(ap.rssi)))
            if name in best:
                prev, dbm = best[name]
                if prev != kind:
                    kind = "other"
                rssi = max(dbm, rssi)
            best[name] = (kind, rssi)
        except (ValueError, AttributeError, TypeError, UnicodeError):
            continue
    return sorted(((n, k, r) for n, (k, r) in best.items()), key=lambda v: -v[2])[:64]


def _wifi_code(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf8")
    if not raw.startswith("WIFI:") or len(raw) > 512:
        return None
    token = ""
    escaped = False
    fields = {}
    for c in raw[5:]:
        if escaped:
            token += c
            escaped = False
        elif c == "\\":
            escaped = True
        elif c == ";":
            if not token:
                continue
            k, sep, val = token.partition(":")
            if not sep or k not in ("T", "S", "P", "H") or k in fields:
                return None
            fields[k] = val
            token = ""
        else:
            token += c
    if token or escaped or fields.get("H", "false").lower() not in ("", "false", "0"):
        return None
    name = fields.get("S", "")
    if not name.isprintable() or not name.strip() or len(name.encode("utf8")) > 32:
        return None
    key = fields.get("P", "")
    security = fields.get("T", "nopass").lower()
    if security == "nopass" and not key:
        return name, "open", bytearray()
    if (
        security in ("wpa", "wpa2", "wpa2-psk")
        and key.isascii()
        and key.isprintable()
        and 8 <= len(key) <= 63
    ):
        return name, "psk", bytearray(key, "ascii")
    return None


class Wireless:
    def __init__(self, save=None):
        self._save = save
        self._persist = False
        self._cam = None
        self._preview = None
        self.radio = None
        self.items = []
        self.secret = bytearray()
        self.choice = None
        self.stage = ""
        self.due = 0.0
        self.expiry = 0.0
        self.profile = None
        self.marker = None
        self.origin = None
        self.switching = False
        self.lease = None
        self.scan_retry = None
        self.list_due = 0.0
        self.list_guard = None
        self.from_qr = False
        self.needs_lease = False

    def _check(self, *, switch=False):
        reason, current = _context(self.radio, switch=switch)
        if reason not in SELECTABLE:
            return reason
        return "ok" if current == self.origin else "changed"

    def _clear(self):
        self.secret[:] = b"\0" * len(self.secret)
        self.secret.clear()
        self.choice = None

    def _command(self, verb, args=b""):
        return _send(verb + b" " + self.profile + args)

    def _own(self):
        return self.profile is not None and self._command(b"GET_NETWORK", b" id_str") == self.marker

    def _remove(self):
        if self.profile is None:
            return True
        removed = False
        for _ in range(2):
            try:
                if not self._own():
                    break
                if self._command(b"REMOVE_NETWORK") == b"OK":
                    removed = True
                    break
            except Exception:
                pass
        self.profile = self.marker = None
        return removed

    def _restore(self):
        # SELECT_NETWORK disables the previous profile. Restore just that ID,
        # and only if the name is unchanged and nobody else took over.
        ident, name = self.origin
        for _ in range(2):
            try:
                profiles = _profiles()
                if ident not in profiles or profiles[ident][0] != name:
                    return False
                if any(i != ident and not _disabled(f) for i, (_, f) in profiles.items()):
                    return False
                if _disabled(profiles[ident][1]):
                    if _send(b"ENABLE_NETWORK " + ident) != b"OK":
                        continue
                check = _profiles()
                if (
                    ident not in check
                    or check[ident][0] != name
                    or _disabled(check[ident][1])
                    or any(i != ident and not _disabled(f) for i, (_, f) in check.items())
                ):
                    continue
                if self.lease is not None:
                    _restart_dhcp()
                return True
            except Exception:
                pass
        return False

    def close(self):
        self._camera_off()
        self.scan_retry = None
        self._persist = False
        self._clear()
        removed = self._remove()
        if self.switching and removed:
            removed = self._restore()
        self.switching = False
        self.origin = None
        self.needs_lease = False
        self.from_qr = False
        self.list_guard = None
        if self.lease is not None:
            self.lease.close()
            self.lease = None
        self.items.clear()
        self.stage = ""
        if self.radio is not None:
            try:
                self.radio.stop_scan()
            except Exception:
                pass
            self.radio = None
        return removed

    def _camera_off(self):
        cam, self._cam = self._cam, None
        self._preview = None
        if cam is not None:
            try:
                cam.close()
            except Exception:
                pass
        lease, self._camera_lease = getattr(self, "_camera_lease", None), None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)

    def media(self, path, w, h):
        if path == "@wifi" and (w, h) == (320, 240) and self._preview is not None:
            return w, h, self._preview
        if (
            self.stage != "edit"
            or not time.monotonic() < self.expiry
            or not isinstance(path, str)
            or type(w) is not int
            or type(h) is not int
            or h != 32
            or not 16 <= w <= 16 * 26
            or w % 16
        ):
            return None
        match = re.fullmatch(r"@wifi-edit/(0|[1-9][0-9]?)", path)
        if not match:
            return None
        start = int(match[1])
        stop = start + w // 16
        if not stop <= len(self.secret) <= 63:
            return None
        # Assemble an ephemeral RGB strip without decoding the key into a
        # string, passing it to the SDK's text cache, or storing a preview.
        from PIL import Image

        masks = _keyboard_masks()
        tile = Image.new("RGB", (w, h), "#204557")
        for x, i in enumerate(range(start, stop)):
            code = self.secret[i]
            if not 32 <= code <= 126:
                return None
            tile.paste("#F7FCFF", (16 * x, 0, 16 * x + 16, h), masks[code - 32])
        if time.monotonic() < self.expiry:
            return w, h, tile.tobytes()

    def _start_scan(self, now):
        # Maix can report ERR_RUNTIME for about a second after stop_scan.
        # Retry from poll(), so navigation and the QR preview remain live.
        from maix import err

        try:
            started = self.radio.start_scan() == err.Err.ERR_NONE
        except (RuntimeError, OSError):
            started = False
        self.scan_retry = None if started else now + 0.35
        self._wait = now + 2.0

    def _qr(self):
        self.close()
        from maix import camera, image, network

        self.radio = network.wifi.Wifi()
        if self.radio.is_ap_mode():
            return self._fail("ap")
        self._start_scan(time.monotonic())
        from pinea_hal import device

        self._camera_lease = device.acquire("camera")
        self._cam = camera.Camera(640, 480, image.Format.FMT_RGB888)
        self.stage = "qr"
        self.due = time.monotonic()
        self.scan_deadline = self.due + 4.0
        self.expiry = self.due + 30.0
        return "wifi", "qr"

    def _capture(self, now):
        if now >= self.expiry:
            return self._fail("expired")
        if now < self.due:
            return None
        self.due = now + 0.12
        frame = self._cam.read()
        if frame is None:
            return None
        small = frame.resize(320, 240)
        self._preview = bytes(small.to_bytes())
        if self.scan_retry is not None or now < self._wait:
            return "wifi", "qr"
        codes = small.find_qrcodes()
        for code in codes:
            parsed = _wifi_code(code.payload())
            if not parsed:
                continue
            name, kind, self.secret = parsed
            del small, frame
            self._camera_off()
            matches = [
                item for item in _nearby(self.radio.get_scan_result()) if item[:2] == (name, kind)
            ]
            if len(matches) != 1:
                return self._fail("mismatch")
            guard, self.origin = _context(self.radio, switch=True)
            if guard not in SELECTABLE:
                return self._fail(guard)
            self.from_qr = True
            self.items = matches
            self.choice = 0
            self.stage = "confirm"
            self.expiry = now + 60
            return "wifi", f"found {kind} {name}"
        return "wifi", "qr"

    def _fail(self, reason):
        switching = self.switching
        if not self.close():
            reason = "recover" if switching else "cleanup"
        elif switching:
            reason = "restoring_" + reason if reason in ("timeout", "dhcp", "auth") else "restoring"
        return "wifi", "result " + reason

    def _scan(self):
        self.close()
        from maix import network

        self.radio = network.wifi.Wifi()
        if self.radio.is_ap_mode():
            return self._fail("ap")
        now = time.monotonic()
        self._start_scan(now)
        self.scan_deadline = now + 4.0
        self.stage = "scan"
        return "wifi", "scan"

    def _list(self):
        self.items = _nearby(self.radio.get_scan_result())
        self.stage = "list"
        self.expiry = time.monotonic() + 120.0
        return self._rows()

    def _rows(self, *, changed_only=False):
        # Re-evaluate association on the same rows, never reorder under a finger.
        # Polling here does not start another scan or prolong an idle session.
        self.list_due = time.monotonic() + 2.0
        guard, self.origin = _context(self.radio, switch=True)
        if changed_only and self.list_guard == (guard, self.origin):
            return None
        self.list_guard = guard, self.origin
        current = None
        if guard == "online":
            try:
                current = _current_name(self.origin[0])
            except (ValueError, OSError):
                pass
        rows = ["list " + guard]
        for i, (name, kind, rssi) in enumerate(self.items):
            if current == name:
                kind = "current-" + kind
            rows.append(f"{i} {kind} {rssi} {name}")
        return "wifi", "\n".join(rows)

    def _set(self, field, value):
        if self._command(b"SET_NETWORK", b" " + field + b" " + value) != b"OK":
            raise OSError

    def _connect(self, persist=False):
        self._persist = persist
        name, kind, _ = self.items[self.choice]
        if kind == "psk" and not 8 <= len(self.secret) <= 63:
            return self._fail("invalid")
        if kind == "open" and self.secret:
            return self._fail("invalid")
        if kind not in ("psk", "open"):
            return self._fail("invalid")
        reason = self._check(switch=True)
        if reason != "ok":
            return self._fail(reason)
        ssid = name.encode("utf8")
        marker = b'"pinea-' + os.urandom(8).hex().encode("ascii") + b'"'
        ident = _send(b"ADD_NETWORK")
        if not re.fullmatch(rb"\d{1,9}", ident):
            return self._fail("error")
        self.profile = ident
        self.marker = marker
        # Tag the temporary ID before adding any SSID or key. Never remove a
        # different profile after a service restart or network ID reuse.
        self._set(b"id_str", marker)
        if not self._own():
            return self._fail("error")
        self._set(b"ssid", ssid.hex().encode("ascii"))
        if kind == "psk":
            self._set(b"key_mgmt", b"WPA-PSK")
            self._set(b"proto", b"RSN")
            self._set(b"pairwise", b"CCMP")
            psk = hashlib.pbkdf2_hmac("sha1", self.secret, ssid, 4096, 32)
            self._set(b"psk", psk.hex().encode("ascii"))
        else:
            self._set(b"key_mgmt", b"NONE")
        if not persist:
            self._clear()
        reason = self._check(switch=True)
        if reason != "ok":
            return self._fail(reason)
        if not self._own():
            return self._fail("error")
        self.switching = self.origin is not None
        self.needs_lease = self.switching or _status().get("ip_address") not in (
            None,
            "",
            "0.0.0.0",
        )
        if self._command(b"SELECT_NETWORK" if self.switching else b"ENABLE_NETWORK") != b"OK":
            return self._fail("error")
        self.stage = "connecting"
        self.due = time.monotonic() + 0.5
        self.expiry = time.monotonic() + 25.0
        return "wifi", "connecting"

    def _request(self, value):
        if value == "exit":
            failure = "result recover" if self.switching else "result cleanup"
            return "wifi", "exit" if self.close() else failure
        if value == "scan" and self.stage != "connecting":
            return self._scan()
        if value == "qr" and self.stage != "connecting":
            return self._qr()
        if time.monotonic() >= self.expiry:
            return self._fail("expired")
        if value == "back":
            if self.stage == "save":
                self.stage = "confirm"
                return "wifi", "confirm"
            if self.stage in ("edit", "confirm") and not self.from_qr:
                self.expiry = time.monotonic() + 120.0
                if self.stage == "confirm" and self.items[self.choice][1] == "psk":
                    self.stage = "edit"
                    return "wifi", "resume " + str(len(self.secret))
                self._clear()
                self.stage = "list"
                return self._rows()
            return self._request("exit")
        if value.startswith("select ") and self.stage == "list":
            idx = int(value[7:])
            if not 0 <= idx < len(self.items):
                return self._fail("invalid")
            kind = self.items[idx][1]
            if kind not in ("open", "psk"):
                return self._fail("invalid")
            reason = self._check()
            if reason != "ok":
                return self._fail(reason)
            self._clear()
            self.choice = idx
            self.stage = "edit" if kind == "psk" else "confirm"
            self.expiry = time.monotonic() + 120.0
            return "wifi", self.stage
        if self.stage == "edit":
            if value == "continue" and 8 <= len(self.secret) <= 63:
                self.expiry = time.monotonic() + 120.0
                self.stage = "confirm"
                return "wifi", "confirm"
            if value.startswith(("insert ", "erase ")):
                # A middle edit is one atomic operation. Validate against the
                # acknowledged length, never replay a stale position after a
                # failed edit, and only report counts to the native editor.
                n = len(self.secret)
                match = re.fullmatch(
                    r"(insert|erase) (0|[1-9][0-9]?) (0|[1-9][0-9]?)(?: ([1-9][0-9]{1,2}))?", value
                )
                if not match or int(match[2]) != n:
                    return "wifi", "length " + str(n)
                pos = int(match[3])
                if match[1] == "insert":
                    if n >= 63 or pos > n or not match[4]:
                        return "wifi", "length " + str(n)
                    code = int(match[4])
                    if not 32 <= code <= 126:
                        return "wifi", "length " + str(n)
                    self.secret.insert(pos, code)
                    pos += 1
                else:
                    if pos >= n or match[4]:
                        return "wifi", "length " + str(n)
                    for i in range(pos, n - 1):
                        self.secret[i] = self.secret[i + 1]
                    self.secret[-1] = 0
                    self.secret.pop()
                self.expiry = time.monotonic() + 120.0
                return "wifi", f"edited {len(self.secret)} {pos}"
            if value == "delete" and self.secret:
                self.secret[-1] = 0
                self.secret.pop()
                self.expiry = time.monotonic() + 120.0
            if value.startswith("key ") and len(self.secret) < 63:
                code = int(value[4:])
                if 32 <= code <= 126:
                    self.secret.append(code)
                    self.expiry = time.monotonic() + 120.0
            return "wifi", "length " + str(len(self.secret))
        if self.stage == "confirm" and value == "confirm":
            return self._connect()
        if self.stage == "confirm" and value == "save" and self._save is not None:
            self.stage = "save"
            if not self.from_qr:
                self.expiry = time.monotonic() + 120.0
            return "wifi", "save"
        if self.stage == "save" and value == "save_confirm":
            return self._connect(True)
        return self._fail("invalid")

    def request(self, value):
        try:
            return self._request(value)
        except Exception:
            return self._fail("error")

    def read(self):
        try:
            now = time.monotonic()
            if self.scan_retry is not None:
                if now >= self.scan_deadline:
                    return self._fail("scan")
                if now >= self.scan_retry:
                    self._start_scan(now)
            if self.stage == "qr":
                return self._capture(now)
            if self.stage == "scan":
                return self._list() if self.scan_retry is None and now >= self._wait else None
            if not self.stage:
                return None
            if self.stage != "connecting":
                if now >= self.expiry:
                    return self._fail("expired")
                if self.stage == "list" and now >= self.list_due:
                    return self._rows(changed_only=True)
                return None
            if now < self.due:
                return None
            if now >= self.expiry:
                if self.lease is not None:
                    return self._fail("dhcp")
                try:
                    backoff = b"[TEMP-DISABLED]" in _profiles().get(self.profile, (None, b""))[1]
                except (OSError, ValueError):
                    backoff = False
                return self._fail("auth" if backoff else "timeout")
            self.due = now + 0.5
            state = _status()
            if state.get("wpa_state") != "COMPLETED":
                return None
            if self.switching and state.get("id") == self.origin[0].decode("ascii"):
                return None  # The old link may still be reported during handoff.
            if state.get("id") != self.profile.decode("ascii") or not self._own():
                return self._fail("busy")
            if self.needs_lease and self.lease is None:
                try:
                    self.lease = _FreshAddress()
                except Exception:
                    return self._fail("dhcp")
                return None
            ip = state.get("ip_address", "")
            if not ip or ip == "0.0.0.0":
                return None
            addr = ipaddress.IPv4Address(ip)
            if addr.is_loopback or addr.is_multicast or addr.is_link_local:
                return None
            if self.lease is not None and not self.lease.ready(ip):
                return None
            status = "ok"
            if self._persist:
                name = self.items[self.choice][0]
                expected = name.encode("utf8")

                def connected():
                    state = _status()
                    return (
                        state.get("wpa_state") == "COMPLETED"
                        and state.get("id") == self.profile.decode("ascii")
                        and state.get("ip_address") == ip
                        and self._own()
                        and not self.radio.is_ap_mode()
                        and self._command(b"GET_NETWORK", b" ssid")
                        in (b'"' + expected + b'"', expected.hex().encode("ascii"))
                    )

                try:
                    status = self._save(name, self.secret, connected)
                except Exception:
                    status = "savefail"
                if status not in ("saved", "savefail", "rollback"):
                    status = "savefail"
            self.switching = False  # Commit only after validation, before close().
            if self.origin:
                # Retire only a previous temporary Pinea profile. Never remove
                # the firmware's startup profile or someone else's network.
                try:
                    old, old_name = self.origin
                    profile = _profiles().get(old)
                    if (
                        profile
                        and profile[0] == old_name
                        and _disabled(profile[1])
                        and re.fullmatch(
                            rb'"pinea-[0-9a-f]{16}"', _send(b"GET_NETWORK " + old + b" id_str")
                        )
                    ):
                        _send(b"REMOVE_NETWORK " + old)
                except Exception:
                    pass
            self.profile = self.marker = None
            self.close()
            return "wifi", "result " + status
        except Exception:
            return self._fail("error")
