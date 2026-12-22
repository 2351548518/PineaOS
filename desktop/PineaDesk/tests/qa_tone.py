"""Idle-only low-level 1200 Hz response check. No recordings or external data."""

import sys, time, subprocess as sp, math, array, re, threading, os
from pathlib import Path

sys.path[:0] = ['tools', 'tests']
from verify_buddy import maintenance
from activate import idle
import statistics

sys.path.insert(0, '/maixapp/apps/pinea_desk')
from shade import Speaker

assert sys.argv[1:] in (['--idle-tone'], ['--idle-reopen']) and __debug__ and os.getuid() == 0
reopen_only = sys.argv[1] == '--idle-reopen'


def stop(p):
    if p is not None and p.poll() is None:
        p.kill()
        p.wait()


with maintenance():
    token = idle()
    assert all(
        Path('/proc/asound/card0/pcm' + x + '/sub0/status').read_text().strip() == 'closed'
        for x in ('1p', '0c')
    )
    ctl = Speaker()
    old = ctl.read()
    assert old is not None and 0 <= old <= 100
    # 1200 Hz at -52 dBFS; measure only the correlated band on both slots
    wave = array.array(
        'h', (round(80 * math.sin(2 * math.pi * 1200 * i / 24000)) for i in range(1200))
    ).tobytes()
    ref = [complex(math.cos(math.pi * 0.15 * i), math.sin(math.pi * 0.15 * i)) for i in range(40)]
    amp = []

    def measure():
        while True:
            raw = mic.stdout.read(5120)
            if len(raw) != 5120:
                break
            v = array.array('h', raw)
            amp.append(
                max(abs(sum(v[4 * i + c] * ref[i % 40] for i in range(640))) / 320 for c in (0, 1))
            )

    def tone(play):
        try:
            for _ in range(115):
                play.stdin.write(wave)
                play.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    mic = play = None
    try:
        # The codec emits four slots for every two declared channels. arecord -d
        # budgets bytes for two, so stop here by elapsed time, using -d as a fuse.
        mic = sp.Popen(
            'arecord -q -D hw:0,0 -f S16_LE -c 2 -r 16000 -t raw --period-size=640 --buffer-size=10240 -d 12'.split(),
            stdout=sp.PIPE,
            stderr=sp.DEVNULL,
        )
        threading.Thread(target=measure, daemon=True).start()
        time.sleep(0.28)
        print('noise', [round(v, 1) for v in amp[-3:]])

        def start():
            out = sp.Popen(
                'aplay -q -D plughw:0,1 -f S16_LE -c 1 -r 24000 -t raw --period-size=1200 --buffer-size=4800'.split(),
                stdin=sp.PIPE,
                stderr=sp.DEVNULL,
                bufsize=0,
            )
            threading.Thread(target=tone, args=(out,), daemon=True).start()
            return out

        play = start()
        samples = []
        for level in (0, None, 75, 0) if reopen_only else (100, 75, 50, 0, 100, 0, None):
            assert (
                Path('/run/pineadesk/state').read_text().strip() == str(token[0]) + " home"
                and play.poll() is None
                and mic.poll() is None
            )
            if level is None:
                stop(play)
                time.sleep(0.1)
                play = start()
            else:
                assert ctl.write(level) == level
            stamp = len(amp)
            time.sleep(0.52)
            assert len(amp) > stamp + 4 and play.poll() is None
            samples.append(round(statistics.median(amp[-4:]), 1))
            print(
                'level',
                level if level is not None else 'reopened muted',
                'read',
                ctl.read(),
                'tone',
                samples[-1],
            )
        if reopen_only:
            muted, reopened, active, again = samples
            assert active > 6 * max(muted, reopened, again)
        else:
            a, b, c, d, e, f, g = samples
            assert a > b * 1.6 and b > c * 1.6 and c > max(d, f, g) * 1.5 and e > a * 0.65
    finally:
        stop(play)
        stop(mic)
        assert ctl.write(old) == old
        print('restored', ctl.read())
        ctl.close()
