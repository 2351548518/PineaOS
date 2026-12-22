"""Checks a real isolated console without executing model or user content."""

from pathlib import Path
import time, sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from console import Console


def test():
    sh = Console()

    def wait(marker):
        end = time.monotonic() + 6
        while time.monotonic() < end:
            sh.drain()
            if marker in sh.buf:
                return
            if sh.fd is None:
                break
            time.sleep(0.05)
        raise RuntimeError(sh.buf[-380:])

    try:
        wait("$ ")
        sh.write(
            "if [ $(id -u) != 0 ] && test -t 0 && [ ! -r /var/lib/minicpm-go/map.key ] && [ ! -r /var/lib/minicpm-go-ui/pet.json ]; then echo OK-$(expr 2 + 5); fi\n"
        )
        wait("OK-7")
        sh.write("X=137; cd /tmp; printf 'DIR-%s\\n' $PWD\n")
        wait("DIR-/tmp")
        sh.write("echo VAR-$X; sleep 8\n")
        wait("VAR-137")
        sh.write("\x03")
        time.sleep(0.2)
        sh.write("printf 'ANSWER-%s\\n' $(seq 1 8 | wc -l)\n")
        wait("ANSWER-8")
        print("PASS non-root PTY, secrets inaccessible, variable, cwd, Ctrl+C, pipeline")
    finally:
        sh.close()


if __name__ == "__main__":
    test()
