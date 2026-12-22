"""Validate local package caches. The offline test runner never downloads inputs."""

import concurrent.futures
import hashlib
import lzma
import os
import re
import sys
from pathlib import Path

from cross import CACHE, ROOT

here = CACHE / "emulation"
sys.path.insert(0, str(ROOT.parents[1] / "system/kernel/tools"))
from kernel_inputs import JAMMY, BASE as DEFAULT_BASE

BASE = Path(os.getenv("PINEA_QEMU_CACHE", DEFAULT_BASE)).resolve()


def check(b, sha, n):
    return len(b) == int(n) and hashlib.sha256(b).hexdigest() == sha


def cached(name, sha, n):
    dst = here / name
    if not check(dst.read_bytes(), sha, n):
        raise ValueError("Unexpected package hash: " + name)
    return dst


def index(section, arch):
    rel = (BASE / 'InRelease').read_bytes()
    if hashlib.sha256(rel).hexdigest() != JAMMY:
        raise ValueError('release')
    path = section + '/binary-' + arch + '/Packages.xz'
    sha, n = re.search(
        r'^ ([a-f0-9]{64}) +(\d+) ' + re.escape(path) + r'$', rel.decode(), re.M
    ).groups()
    if arch == 'arm64':
        p = BASE.parent / 'kernel27/hostdeps-index/jammy/Packages.xz'
    elif section == 'main':
        p = BASE / 'main.xz'
    else:
        p = cached('universe.xz', sha, n)
    b = p.read_bytes()
    if not check(b, sha, n):
        raise ValueError(path)
    return lzma.decompress(b)


def package(ix, arch, name):
    off = ix.find(('Package: ' + name + '\n').encode())
    if off < 0:
        raise RuntimeError(name)
    inf = dict(
        s.split(': ', 1)
        for s in ix[off : ix.find(b'\n\n', off)].decode().splitlines()
        if not s.startswith(' ') and ': ' in s
    )
    if inf['Architecture'] not in (arch, 'all') or inf['Package'] != name:
        raise ValueError(name)
    target = here / (name + '.deb')
    if arch == 'amd64' and (BASE / 'debs' / target.name).exists():
        src = BASE / 'debs' / target.name
        if not check(src.read_bytes(), inf['SHA256'], inf['Size']):
            raise ValueError(src)
        return src
    return cached(target.name, inf['SHA256'], inf['Size'])


libs = 'libc6 libnghttp2-14 libidn2-0 librtmp1 libssh-4 libpsl5 libssl3 libgssapi-krb5-2 libzstd1 libbrotli1 zlib1g libunistring2 libgnutls30 libhogweed6 libnettle8 libgmp10 libkrb5-3 libk5crypto3 libcom-err2 libkrb5support0 libkeyutils1 libp11-kit0 libtasn1-6 libffi8 libldap-2.5-0 libsasl2-2'.split()


def arm():
    ix = index('main', 'arm64')
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda n: package(ix, 'arm64', n), libs))


def emulator():
    return package(index('universe', 'amd64'), 'amd64', 'qemu-user-static')
