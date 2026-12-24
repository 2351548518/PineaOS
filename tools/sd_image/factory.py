"""Copy the reviewed, immutable parts of one supported PineaCAM layout in the VM."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

SRC = Path("/src")
DEST = Path("/dst")
FAT = Path("/fat")
BOOT = Path("/boot")
PKG = "PineaOS-0.3.0-pineacam-arm64.pyz"
SYS = "etc/systemd/system"
BOOT_FILES = """dtb.img kernel.img uboot.bin boot.bin atf.img test.bin ver board boards/README.txt
boards/board.maixcam2 logo_1g.bmp logo_2g.bmp logo_4g.bmp logo_512m.bmp logo.bmp logo_upgrade.bmp""".split()
DIRECTORIES = """boot dev etc home media mnt opt param proc root run soc srv sys tmp usr var
maixapp/share/picture maixapp/share/video maixapp/share/audio maixapp/tmp
maixapp/modelbest/outbox maixapp/modelbest/run maixapp/modelbest/staging
opt/data/AXSyslog var/cache/apt/archives/partial var/cache/debconf var/cache/fontconfig
var/lib/apt/lists/partial var/lib/alsa var/lib/dbus var/lib/dhcp var/lib/misc var/lib/nginx
var/lib/systemd var/lib/bluetooth var/lib/sudo var/log var/backups var/local var/mail var/opt
var/spool/cron/crontabs var/spool/rsyslog var/tmp etc/ssl/private etc/ssh/sshd_config.d
etc/network/interfaces.d etc/systemd/system/multi-user.target.wants""".split()
TREES = """usr soc param root/models etc opt/bin opt/data opt/e2fs-static opt/etc opt/firmware
opt/lib opt/scripts opt/swupdate opt/usr maixapp/apps maixapp/share/font maixapp/share/icon
maixapp/modelbest/releases/1.1.12 maixapp/modelbest/updater var/lib/dpkg var/lib/ieee-data
var/lib/locales var/lib/pam var/lib/python var/lib/ucf""".split()
SINGLES = """bin lib sbin maixapp/maixcam_lib.version maixapp/modelbest/boot.py maixapp/modelbest/current""".split()
DENY = """etc/ssh/sshd_config etc/ssh/sshd_config.d etc/machine-id etc/hostname etc/hosts
etc/pinea-test-card etc/ssl/private etc/ssl/certs/ssl-cert-snakeoil.pem etc/.pwd.lock
etc/passwd etc/shadow etc/group etc/gshadow etc/security/opasswd etc/subuid etc/subgid
etc/wpa_supplicant.conf etc/hostapd.conf etc/apt/auth.conf etc/apt/auth.conf.d etc/netplan
etc/NetworkManager/system-connections etc/network/interfaces etc/network/interfaces.d
etc/systemd/network etc/systemd/system/launcher.service.d etc/udev/rules.d/70-persistent-net.rules
etc/ld.so.cache etc/resolv.conf etc/localtime etc/timezone etc/fstab etc/random-seed
etc/securetty etc/motd.dynamic etc/dropbear usr/local/libexec usr/local/etc
opt/data/AXSyslog opt/data/audio maixapp/apps/pinea_desk maixapp/apps/minicpm_go
maixapp/apps/app.info maixapp/apps/classifier/build
var/lib/dpkg/status-old var/lib/dpkg/updates var/lib/dpkg/lock var/lib/dpkg/lock-frontend""".split()
OFF = {
    "maixvision-server.service",
    "ttyd.service",
    "ssh.service",
    "sshd.service",
    "ssh.socket",
    "nginx.service",
    "tailscaled.service",
    "pineacam-boot.service",
}
CONFIG = """maix_system_console=0
maix_camera_nt=0
maix_camera_nt_stream_port=6000
maix_camera_nt_ctrl_port=8082
maix_language_locale=zh
maix_wifi_mode=sta
maix_wifi_ssid=
maix_wifi_passwd=
maix_backlight_value=50
maix_light_freq=10000
maix_light_duty=50
maix_comm_method=uart
maix_comm_uart_port=default
maix_npu_ai_isp=1
maix_memory_cmm=320
maix_usb_mode=device
maix_usb_ncm=1
maix_usb_rndis=1
maix_usb_mass_storage=0
maix_usb_uvc=0
maix_usb_hid_mouse=0
maix_usb_hid_keyboard=0
maix_usb_hid_touchpad=0
maix_usb_hid_adb=0
maix_audio_input_volume_scale=1
maix_audio_output_volume_scale=0.3
maix_audio_input_volume=100
maix_audio_output_volume=2
"""
FSTAB = """/dev/root / ext4 rw,noatime,nodiratime,errors=remount-ro 0 1
proc /proc proc defaults 0 0
devpts /dev/pts devpts defaults,gid=5,mode=620,ptmxmode=0666 0 0
tmpfs /dev/shm tmpfs mode=1777,nosuid,nodev 0 0
tmpfs /tmp tmpfs mode=1777,nosuid,nodev 0 0
tmpfs /run tmpfs mode=0755,nosuid,nodev 0 0
sysfs /sys sysfs defaults 0 0
/dev/mmcblk1p1 /boot vfat defaults,umask=000,utf8=true 0 0
"""
UNIT = """[Unit]
Description=Install the verified PineaOS bundle once from this SD card
After=local-fs.target launcher.service pinea-grow-root.service
Requires=pinea-grow-root.service
Wants=launcher.service
RequiresMountsFor=/boot
ConditionPathExists=!/var/lib/pinea-sd/attempted

[Service]
Type=simple
Environment=LD_LIBRARY_PATH=/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib
ExecStart=/usr/local/bin/python3 -IBu /opt/pinea-sd/first_boot.py
Restart=no
UMask=0077

[Install]
WantedBy=multi-user.target
"""
SSH = """Port 22
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers root
UsePAM yes
Subsystem sftp internal-sftp
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def allowed(name):
    components = name.split("/")
    if any(
        k in ("", ".", "..", ".git", ".ssh", ".gnupg", ".cache", "__pycache__", "lost+found")
        for k in components
    ):
        return False
    if any(name == d or name.startswith(d + "/") for d in DENY):
        return False
    leaf = components[-1]
    if leaf.startswith(("ssh_host_", "api_key.", "wifi.")) or leaf in {
        "map.key",
        "device_key",
        "authorized_keys",
        ".uuid",
        "machine-id",
        ".env",
        "random-seed",
    }:
        return False
    if leaf.endswith(
        (
            "~",
            "-old",
            ".old",
            ".bak",
            ".key",
            ".log",
            ".pyc",
            ".pyo",
            ".token",
            ".sqlite",
            ".sqlite3",
            ".history",
            ".p12",
            ".pfx",
            ".db",
        )
    ):
        return False
    if leaf in {"shadow-", "passwd-", "subuid-", "subgid-", "group-", "gshadow-"}:
        return False
    if name.startswith(("maixapp/apps/", "maixapp/modelbest/")) and (
        "data" in components or "history" in components
    ):
        return False
    if name.startswith("etc/") and (
        leaf.startswith(
            ("pinea-", "minicpm-", "80-pineadesk-", "opt-pineacam-", "pineacam-board-status")
        )
        or leaf in {"20-pinea-bluealsa.conf", "95-pinea-speaker.conf", "98-pinea-bt.conf"}
    ):
        return False
    if name.startswith(SYS + "/") and leaf in OFF and (".wants/" in name or leaf == "sshd.service"):
        return False
    return True


def tree(path):
    # Walk relative to physically checked parents, never following links in an input tree.
    if not allowed(path):
        return
    p = SRC / path
    st = p.lstat()
    if stat.S_ISDIR(st.st_mode):
        yield path, p, st
        for child in sorted(os.listdir(p)):
            yield from tree(path + "/" + child)
    elif stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        yield path, p, st
    else:
        raise ValueError("unexpected special file in firmware inputs")


def sources():
    for base in TREES + SINGLES:
        p = SRC / base
        require(
            p.parent.resolve() == p.parent
            and (base not in TREES or (not p.is_symlink() and p.is_dir())),
            "firmware layout differs: " + base,
        )
        yield from tree(base)


def normal_accounts():
    output = {}
    for filename in ("passwd", "group"):
        path = SRC / "etc" / filename
        require(path.resolve() == path and path.stat().st_size < 65536, "account file")
        rows = []
        for row in path.read_text().splitlines():
            fields = row.split(":")
            require(len(fields) == (7 if filename == "passwd" else 4), "invalid account")
            acct, _, uid = fields[:3]
            if acct in {"minicpm-go", "minicpm-shell"}:
                continue
            require(int(uid) < 1000 or int(uid) == 65534, "non-factory account")
            fields[1] = "x"
            if filename == "group":
                fields[3] = ",".join(
                    v for v in fields[3].split(",") if v not in ("minicpm-go", "minicpm-shell")
                )
            else:
                fields[4] = ""
            rows.append(":".join(fields))
        output[filename] = "\n".join(rows) + "\n"
    return output


def stream(src, dst):
    digest = hashlib.sha256()
    with src.open("rb") as reader:
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
            if dst:
                dst.write(chunk)
    return digest.hexdigest()


def inventory(dest=None):
    groups = {}

    def record(group, name, kind, value):
        h = groups.setdefault(group, hashlib.sha256())
        h.update(json.dumps([name, kind, value], separators=(",", ":")).encode() + b"\n")

    for n in BOOT_FILES:
        p = FAT / n
        require(p.resolve() == p and p.is_file(), "missing boot asset")
        digest = stream(p, None)
        record("boot", n, "file", digest)
    for filename, text in normal_accounts().items():
        record("accounts", filename, "generated", hashlib.sha256(text.encode()).hexdigest())
    info = SRC / "var/lib/pineaos-installer/app.info"
    if not info.exists():
        info = SRC / "maixapp/apps/app.info"
    require(
        info.resolve() == info and info.is_file() and info.stat().st_size < 1048576,
        "missing app index",
    )
    record("index", "app.info", "file", stream(info, None))
    if dest:
        write("maixapp/apps/app.info", info.read_bytes())
    total = 0
    for name, src, st in sources():
        group = name.split("/")[0]
        if group in ("usr", "maixapp", "var") and "/" in name:
            group = "/".join(name.split("/")[:2])
        kind = stat.S_IFMT(st.st_mode)
        mode = stat.S_IMODE(st.st_mode)
        path = dest / name if dest else None
        cap = None
        if path:
            require(path.parent.resolve() == path.parent, "unexpected output link")
            path.parent.mkdir(parents=True, exist_ok=True)
        if kind == stat.S_IFLNK:
            content = os.readlink(src)
            if path:
                path.symlink_to(content)
        elif kind == stat.S_IFDIR:
            content = ""
            if path:
                path.mkdir(exist_ok=True)
        else:
            if path:
                with path.open("xb") as out:
                    content = stream(src, out)
            else:
                content = stream(src, None)
            if "security.capability" in os.listxattr(src):
                cap = os.getxattr(src, "security.capability")
        record(group, name, [st.st_mode, st.st_uid, st.st_gid, cap.hex() if cap else ""], content)
        if path:
            os.chown(path, st.st_uid, st.st_gid, follow_symlinks=False)
            if kind != stat.S_IFLNK:
                os.chmod(path, mode)
            if cap:
                os.setxattr(path, "security.capability", cap)
        total += 1
    print("PINEA source entries", total)
    return {k: h.hexdigest() for k, h in groups.items()}


def write(rel, data, mode=0o644):
    path = DEST / rel
    require(path.parent.resolve() == path.parent, "non-directory in image")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    path.chmod(mode)


def link(name, target):
    p = DEST / name
    require(p.parent.resolve() == p.parent, "bad link destination")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.symlink_to(target)


def setup_login():
    accounts = normal_accounts()
    shadow = ""
    for row in accounts["passwd"].splitlines():
        name = row.split(":")[0]
        shadow += name + ":*:::::::\n"
    gshadow = ""
    for row in accounts["group"].splitlines():
        name, _, _, members = row.split(":")
        gshadow += name + ":!::" + members + "\n"
    write("etc/passwd", accounts["passwd"])
    write("etc/group", accounts["group"])
    write("etc/shadow", shadow, 0o600)
    write("etc/gshadow", gshadow, 0o600)
    for n in ("subuid", "subgid"):
        write("etc/" + n, "", 0o644)
    write("etc/ssh/sshd_config", SSH, 0o600)
    if Path("/public.key").exists():
        key = Path("/public.key").read_bytes()
        require(key.startswith(b"ssh-ed25519 ") and key.count(b"\n") == 1, "invalid key")
        write("root/.ssh/authorized_keys", key, 0o600)
        (DEST / "root/.ssh").chmod(0o700)
        # Host keys must be present before the packaged SSH config test.
        write(
            SYS + "/pinea-host-keys.service",
            """[Unit]
Description=Create unique host keys
Before=ssh.service
[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-keygen -A
RemainAfterExit=yes
""",
        )
        write(
            SYS + "/ssh.service.d/host.conf",
            "[Unit]\nRequires=pinea-host-keys.service\nAfter=pinea-host-keys.service\n",
        )
        link(SYS + "/multi-user.target.wants/ssh.service", "/lib/systemd/system/ssh.service")


def setup():
    for n in BOOT_FILES:
        out = BOOT / n
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as f:
            stream(FAT / n, f)
    (BOOT / "configs").write_text(CONFIG)
    (BOOT / "wifi.sta").touch()
    for n in DIRECTORIES:
        p = DEST / n
        require(p.resolve() == p, "unexpected directory alias")
        p.mkdir(parents=True, exist_ok=True)
    for name, mode in (
        ("root", 0o700),
        ("tmp", 0o1777),
        ("var/tmp", 0o1777),
        ("etc/ssl/private", 0o700),
    ):
        (DEST / name).chmod(mode)
    setup_login()
    link("var/run", "/run")
    link("var/lock", "/run/lock")
    link("var/lib/dbus/machine-id", "/etc/machine-id")
    link("etc/resolv.conf", "../run/resolvconf/resolv.conf")
    link("etc/localtime", "/usr/share/zoneinfo/Asia/Shanghai")
    write("etc/timezone", "Asia/Shanghai\n")
    write("etc/machine-id", "")
    write("etc/hostname", "pineacam\n")
    write(
        "etc/hosts",
        "127.0.0.1 localhost\n127.0.1.1 pineacam\n::1 localhost ip6-localhost ip6-loopback\n",
    )
    write("etc/fstab", FSTAB)
    write(
        "etc/wpa_supplicant.conf",
        "ctrl_interface=/var/run/wpa_supplicant\nupdate_config=1\n",
        0o600,
    )
    write(
        "etc/network/interfaces",
        "source /etc/network/interfaces.d/*\nauto lo\niface lo inet loopback\niface eth0 inet dhcp\n",
    )
    write(
        SYS + "/pinea-ldconfig.service",
        """[Unit]
Description=Build local shared library cache before setup
After=local-fs.target
Before=launcher.service pinea-first-boot.service
ConditionPathExists=!/etc/ld.so.cache
[Service]
Type=oneshot
ExecStart=/sbin/ldconfig
""",
    )
    link(SYS + "/multi-user.target.wants/pinea-ldconfig.service", "../pinea-ldconfig.service")
    write(SYS + "/pinea-grow-root.service", Path("/pinea-grow-root.service").read_bytes())
    link(SYS + "/multi-user.target.wants/pinea-grow-root.service", "../pinea-grow-root.service")
    write("opt/pinea-sd/grow_root.py", Path("/grow_root.py").read_bytes())
    write(SYS + "/pinea-first-boot.service", UNIT)
    link(SYS + "/multi-user.target.wants/pinea-first-boot.service", "../pinea-first-boot.service")
    write("opt/pinea-sd/first_boot.py", Path("/first_boot.py").read_bytes())
    write("opt/pinea-sd/" + PKG, Path("/installer.pyz").read_bytes())
    for name in (
        "device_key",
        "root/o5_config.json",
        "var/lib/minicpm-go",
        "etc/pinea-test-card",
        "opt/pineacam",
        "maixapp/apps/pinea_desk",
        "maixapp/apps/minicpm_go",
        "etc/ssh/ssh_host_ed25519_key",
    ):
        require(not os.path.lexists(DEST / name), "unexpected private state")
    require(not (DEST / "etc/machine-id").stat().st_size, "machine ID")
    require(shutil.disk_usage(DEST).free > 850 * 1024**2, "insufficient first-boot space")


def main():
    if sys.argv[1:] == ["--self-test"]:
        for path in (
            "etc/machine-id",
            "etc/shadow",
            "etc/ssh/ssh_host_rsa_key",
            "etc/wpa_supplicant.conf",
            "maixapp/apps/example/data/file",
            "opt/data/AXSyslog/test",
            "var/example/.ssh/id",
            "tmp/../file",
        ):
            require(not allowed(path), "privacy rule failed")
        print("PINEA policy self-test passed")
        return
    reference = json.loads(Path("/inventory.json").read_bytes())
    require(reference and "boot" in reference and "root" in reference, "missing reference")
    actual = inventory(DEST)
    diff = sorted(k for k in reference if actual.get(k) != reference[k])
    require(not diff and actual == reference, "incompatible firmware groups: " + ", ".join(diff))
    setup()
    print("PINEA clean tree created")


if __name__ == "__main__":
    main()
