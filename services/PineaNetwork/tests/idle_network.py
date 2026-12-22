"""Exercise the production shell on a fake filesystem without system access."""

from pathlib import Path
import os, subprocess, tempfile, shutil


def check(path):
    script = path.read_text()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def put(name, content):
            item = root / name.lstrip("/")
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_text(content)
            return item

        def exe(name, cmd):
            item = put("bin/" + name, "#!/bin/sh\n" + cmd + "\n")
            item.chmod(0o755)

        # Only the following programs are in the fixture's PATH.
        (root / "bin").mkdir(exist_ok=True)
        for tool in ("cat", "tr", "touch"):
            (root / "bin" / tool).symlink_to(shutil.which(tool))
        exe(
            "readlink",
            'case "$1" in */110/exe) echo /usr/sbin/ifplugd;; */111/exe) echo /usr/sbin/dhclient;; *) exit 1;; esac',
        )
        exe(
            "ip", 'case "$*" in *address*) echo "$ADDR";; *route*) echo "$ROUTE";; *) exit 1;; esac'
        )
        exe("systemctl", 'case "$1" in is-active) exit "$INACTIVE";; *) echo "$*" >>changes;; esac')
        exe("systemd-run", 'echo restore >>changes')
        exe("pgrep", 'exit 1')
        exe("sleep", 'if [ -n "$PLUG_IN" ]; then echo 1 >sys/class/net/eth0/carrier; fi')
        exe("sha256sum", 'exit "$MISMATCH"')
        script = script.replace("PATH=/usr/sbin:/usr/bin:/sbin:/bin", "PATH=" + tmp + "/bin")
        # Translate absolute file reads and writes. The DHCP argv comparison
        # must keep the original /run paths, which are data, not filenames.
        for prefix in ("/sys/", "/proc/", "/run/", "/etc/"):
            script = script.replace(prefix, tmp + prefix)
        script = script.replace("-pf " + tmp + "/run/", "-pf /run/")
        assert "PATH=" + tmp + "/bin" in script
        subject = put("idle.sh", script)
        version = "ADC02F8E17F3A96F6E3EDFD"
        ver = put("sys/module/aic8800_fdrv/srcversion", version)
        level = put("sys/module/aic8800_fdrv/parameters/aicwf_dbg_level", "1039")
        link = put("sys/class/net/eth0/carrier", "0")
        (root / "run/pinea-idle").mkdir(parents=True)
        put("run/ifplugd.eth0.pid", "110\n")
        put("run/dhclient.eth0.pid", "111\n")
        put("sys/fs/cgroup/system.slice/ifplugd.service/cgroup.procs", "110\n")
        group = put("sys/fs/cgroup/system.slice/ifup@eth0.service/cgroup.procs", "111\n")
        put("proc/110/cmdline", "/usr/sbin/ifplugd -i eth0 -q -f -u0 -d0 -w -I ".replace(" ", "\0"))
        cmd = "/sbin/dhclient -1 -4 -v -i -pf /run/dhclient.eth0.pid -lf /var/lib/dhcp/dhclient.eth0.leases -I -df /var/lib/dhcp/dhclient6.eth0.leases eth0 ".replace(
            " ", "\0"
        )
        proc = put("proc/111/cmdline", cmd)
        log = put("changes", "")

        def run(mode="--apply", **env):
            log.write_text("")
            args = dict(INACTIVE="0", MISMATCH="0", ADDR="", ROUTE="", PLUG_IN="")
            args.update(env)
            subprocess.run(
                ["/bin/sh", subject, mode],
                cwd=root,
                env=args,
                check=True,
                timeout=4,
                stdout=subprocess.DEVNULL,
            )
            return log.read_text().strip()

        assert run("--check") == "" and level.read_text() == "1039"
        assert run() == "kill --signal=TERM ifup@eth0.service"
        assert level.read_text().strip() == "1027"
        assert run("--restore") == "restore" and level.read_text().strip() == "1039"
        ver.write_text("unknown")
        assert run(ADDR="already-addressed") == "" and level.read_text().strip() == "1039"
        ver.write_text(version)
        level.write_text("55")
        assert run(ROUTE="has-route") == "" and level.read_text() == "55"
        assert run(INACTIVE="1") == "" and run(MISMATCH="1") == ""
        assert run(PLUG_IN="yes") == "" and run() == ""
        link.write_text("0")
        group.write_text("111\n112\n")
        assert run() == ""
        group.write_text("111\n")
        proc.write_text(cmd.replace("eth0", "wlan0"))
        assert run() == ""
        proc.write_text(cmd.replace("eth0", "usb0"))
        assert run() == ""
        print(
            "Idle fixture passed: dry-run, apply, restore, custom mask, module, hotplug, route, IP, handler, cgroup, wlan0 and usb0"
        )


if __name__ == "__main__":
    assert __debug__ and os.geteuid() != 0
    check(Path(__file__).resolve().parents[1] / "system" / "pinea-idle")
