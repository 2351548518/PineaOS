"""Exercise the deployed UI with only generated data in a mount namespace."""

from pathlib import Path
import os, sys, subprocess, time

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import qa_ui_navigation as ui


def run():
    target = Path('/run/pinea-bt')
    assert os.getuid() == 0 and __debug__
    assert Path('/proc/self/ns/mnt').readlink() != Path('/proc/1/ns/mnt').readlink()
    subprocess.run(
        ['mount', '-t', 'tmpfs', '-o', 'size=64K,mode=0700', 'tmpfs', str(target)], check=True
    )
    assert not list(target.iterdir())
    (target / 'fixture-only').touch()
    with subprocess.Popen([here / 'mock_bt']) as proc:
        try:
            for i in range(100):
                if (target / 'clip').exists():
                    break
                assert proc.poll() is None
                time.sleep(0.01)
            assert (target / 'clip').read_text().isdigit()
            steps = list(ui.STEPS)
            at = next(i for i, item in enumerate(steps) if item[0] == 'word9') + 1
            steps[at:at] = [
                ('before-paste', ui.tap(554, 361), 'keyboard'),
                ('pasted', ui.tap(65, 166), 'word9'),
            ]
            ui.STEPS = tuple(steps)
            ui.main()
            print('PASS GATT mock to keyboard, pasted glyph equals 96 and wo')
        finally:
            proc.terminate()


if __name__ == "__main__":
    run()
