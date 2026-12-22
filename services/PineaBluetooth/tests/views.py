"""Offscreen: only save public controls or the synthetic Wi-Fi editor. Never save device lists."""

from pathlib import Path
import sys, time, ctypes, os

wd = Path(__file__).resolve().parent
sys.path[:0] = [str(wd), '/opt/pineacam/apps16/sdk', '/maixapp/apps/pinea_desk']
import pinea_runtime as runtime
from qa_ui_navigation import write_png
from settings_pages import Light, Read, test

out = wd / 'demo'
out.mkdir(exist_ok=True)
if '--candidate' in sys.argv:
    orig = runtime._lib
    runtime._lib = (
        lambda path: orig(wd / 'stage/settings') if path.parent.name == 'settings' else orig(path)
    )


class Check(runtime.Application):
    match = ''
    found = False

    def _paint(self, kind, ptr, n, w, h, dest):
        if not kind and self.match and self.match.encode() in ctypes.string_at(ptr, n):
            self.found = True
        return super()._paint(kind, ptr, n, w, h, dest)

    def expect(self, label, save=''):
        self.match, self.found = label, False
        pixels = self.frame()
        assert not self.errors and self.found, label
        if save:
            write_png(out / (save + '.png'), pixels)


class Fake:
    def request(self, k, v):
        if k == 'settings':
            return 'settings', ''
        if k == 'wifi' and v == 'scan':
            return 'wifi', 'list online\n1 psk -55 PineaLab'
        if k == 'wifi' and v == 'select 1':
            return 'wifi', 'edit'
        raise AssertionError(k)


def check():
    test()
    with Check('settings', Light(), Read()) as p:
        p.expect('蓝牙', 'settings')
        p.event(3, 460, 237, -206, 11)
        p.expect('USB', 'settings2')
        p.event(3, 115, 226, 243, 2)
        p.expect('蓝牙')
        p.event(1, 166, 207)
        for _ in range(24):
            p.poll()
            if p.dirty:
                p.frame()
            time.sleep(0.07)
        p.expect('开始搜索')
        p.event(1, 320, 430)
        p.expect('Nordic UART')
        p.event(4)
        p.expect('开始搜索')
        p.event(4)
        p.expect('蓝牙')
        p.event(1, 505, 122)
        assert p._display_level == '75'
        p.event(4)
        p.expect('蓝牙')
    with Check('settings', Light(), Fake()) as p:
        p.event(1, 165, 122)
        p.event(1, 80, 392)
        p.event(1, 198, 149)
        p.expect('隐藏', 'wifi')
    print(
        'PASS 16 entries, page swipes, BT state + transfer, agent display route, simulated password editor'
    )


if __name__ == '__main__':
    check()
