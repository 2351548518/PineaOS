"""Off-screen 640x480 RGB A/B probe for the MaixCAM2 desktop.

No screen, camera, input device, IVPS group, link, pool or scaler settings.
Pillow by default. Optional MaixPy and AX TDP tests use separate processes.
--tdp compile only builds against the pinned headers. For an idle target,
run --tdp resize --rounds 1 first, checking /proc/ax_proc/ivps separately.
TDP shares silicon and memory bandwidth with the desktop. No benchmark can
guarantee zero scheduling jitter. No pixels are read from or sent to users.
"""

import argparse
import ctypes as ct
import hashlib
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time

from PIL import Image, ImageDraw

# Sipeed MaixCDK 2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e
# components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include
HEADERS = {
    "ax_base_type.h": "1ade71f0acfdbaf7e8856479c272a5fc4aa747c61b6c0bc23c127c3da238ed2c",
    "ax_pool_type.h": "403b07612b116f633a79ee3718c54478213cf1aa9621305e33a22ae080b97795",
    "ax_global_type.h": "db16ab50282544aa8e4c5e7c55bd6713b0c4dc1921f8ff3d5aeaca85abce2488",
    "ax_sys_api.h": "7f8537110dab2f840c561db361217e9d11be976ac123cd1f7b87bc63f6dc30bc",
    "ax_ivps_type.h": "38e39a95287fa5b1e3dfec2f5f5ea2c6160338954a61b2eccc5a28af4746a033",
    "ax_ivps_api.h": "a3d02ff2c1605f015b32c6c534e93c826df74342f60a8c4441017e2a6eb40207",
}
LIBS = {
    "libax_sys.so": "874b7b43ef67f4798ee093a2d925bd066ee8f4576d279d86c9b243b5cc2f09c0",
    "libax_ivps.so": "468a6f5f76322dcef6064a4ee0e4f0e9dd0fb00285606d5d3e83ec523a4b51d4",
}

# Do not hand-code a ctypes representation of AX_VIDEO_FRAME_T. This SDK's
# crop attributes are different from the public AX620E V2 examples.
SOURCE = r"""
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include "ax_ivps_api.h"

typedef struct { AX_VIDEO_FRAME_T f; AX_U64 phy; void *vir; AX_U32 bytes; } Frame;
static Frame src, over, dst;
static int sys_ready, ivps_ready, blend, cached, vpp, nv12;
static AX_IMG_FORMAT_E format;
static AX_IVPS_CROP_RESIZE_ATTR_T attr;
static int alloc_frame(Frame *p, unsigned w, unsigned h) {
    p->bytes = nv12 ? w*h*3/2 : w*h*3;
    int rc = (cached ? AX_SYS_MemAllocCached : AX_SYS_MemAlloc)(
        &p->phy, &p->vir, w*h*4, 4096, (const AX_S8 *)"deskprobe");
    if (rc) return rc;
    p->f.u32Width = w;
    p->f.u32Height = h;
    /* The SDK sample initializes the source crop to the active rectangle.
       The driver may write the resulting rectangle into the destination. */
    if (p != &dst) {
        p->f.s16CropWidth = w;
        p->f.s16CropHeight = h;
    }
    /* On AX little-endian, BGR888 holds R,G,B at increasing addresses. */
    p->f.enImgFormat = format;
    p->f.u32PicStride[0] = w;
    p->f.u64PhyAddr[0] = p->phy;
    p->f.u64VirAddr[0] = (uintptr_t)p->vir;
    if (nv12) {
        p->f.u32PicStride[1] = w;
        p->f.u64PhyAddr[1] = p->phy + w*h;
        p->f.u64VirAddr[1] = (uintptr_t)p->vir + w*h;
    }
    p->f.u32FrameSize = p->bytes;
    memset(p->vir, p==&dst ? 0xa7 : 0, p->bytes);
    return cached ? AX_SYS_MflushCache(p->phy, p->vir, p->bytes) : 0;
}
int probe_open(int mode, int width, int cache, int pixels) {
    if (sys_ready || (width!=320 && width!=512)) return -1;
    blend=mode==1;
    vpp=mode==2;
    nv12=pixels==2;
    format=nv12 ? AX_FORMAT_YUV420_SEMIPLANAR : (pixels==1 ? AX_FORMAT_RGB888 : AX_FORMAT_BGR888);
    cached=cache;
    int rc=AX_SYS_Init();
    if (rc) return rc;
    sys_ready=1;
    rc=AX_IVPS_Init();
    if (rc) return rc;
    ivps_ready=1;
    rc=alloc_frame(&src,640,480);
    if (rc) return rc;
    if (blend && (rc=alloc_frame(&over,640,480))) return rc;
    attr.tAspectRatio.eMode=AX_IVPS_ASPECT_RATIO_STRETCH;
    attr.eSclType=AX_IVPS_SCL_TYPE_AUTO;
    attr.eSclInput=AX_IVPS_SCL_INPUT_SHARE;
    attr.nAlpha=255;
    return alloc_frame(&dst, blend?640:width, blend?480:width*3/4);
}
int probe_upload(int overlay, const void *pixels, int n) {
    Frame *p=overlay?&over:&src;
    if (!p->vir || n!=(int)p->bytes) return -1;
    memcpy(p->vir,pixels,p->bytes);
    return cached ? AX_SYS_MflushCache(p->phy,p->vir,p->bytes) : 0;
}
int probe_sync(void) {
    if (blend) {
        const AX_IVPS_POINT_T offset={0,0};
        return AX_IVPS_AlphaBlendingTdp(&src.f,&over.f,offset,128,&dst.f);
    }
    if (vpp) return AX_IVPS_CropResizeVpp(&src.f,&dst.f,&attr);
    return AX_IVPS_CropResizeTdp(&src.f,&dst.f,&attr);
}
int probe_download(void *out,int n) {
    if (!dst.vir || n!=(int)dst.bytes) return -1;
    int rc=cached ? AX_SYS_MinvalidateCache(dst.phy,dst.vir,dst.bytes) : 0;
    if (!rc) memcpy(out,dst.vir,dst.bytes);
    return rc;
}
int probe_close(void) {
    int rc=0;
    Frame *all[]={&dst,&over,&src};
    for(int i=0;i<3;i++) {
        Frame *p=all[i];
        if (p->vir) rc |= AX_SYS_MemFree(p->phy,p->vir);
    }
    if (ivps_ready) rc |= AX_IVPS_Deinit();
    if (sys_ready) rc |= AX_SYS_Deinit();
    return rc;
}
"""


def build(headers, folder):
    if platform.machine().lower() != "aarch64":
        raise RuntimeError("TDP probe requires AArch64 on MaixCAM2")
    if b"V3.0.0_20250319114413" not in Path("/proc/ax_proc/version").read_bytes():
        raise RuntimeError("Unverified kernel driver build")
    if any(os.getenv(x) for x in ("LD_PRELOAD", "LD_AUDIT", "LD_LIBRARY_PATH")):
        raise RuntimeError("Use a clean loader environment for this probe")
    for root, entries in ((headers, HEADERS), (Path("/opt/lib"), LIBS)):
        for name, digest in entries.items():
            data = (root / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError("Unexpected file digest: " + name)
            if name in HEADERS:
                (folder / name).write_bytes(data)
    path = folder / "probe.so"
    subprocess.run(
        [
            "/usr/bin/gcc",
            "-std=gnu11",
            "-O2",
            "-shared",
            "-fPIC",
            "-Wall",
            "-Werror=implicit-function-declaration",
            "-I",
            str(folder),
            "-x",
            "c",
            "-",
            "-L/opt/lib",
            "-Wl,-rpath,/opt/lib,-rpath-link,/opt/lib,-z,defs",
            "-lax_ivps",
            "-lax_sys",
            "-o",
            str(path),
        ],
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(folder)},
        input=SOURCE.encode(),
        check=True,
        timeout=25,
        cwd=folder,
    )
    print("Verified AX V3.0.0_20250319114413, compiled probe", flush=True)
    return path


def synthetic():
    img = Image.new("RGB", (640, 480))
    draw = ImageDraw.Draw(img)
    for n, color in enumerate(("#d21712", "#0fb732", "#0431e5", "#f0d110")):
        x, y = n % 2 * 320, n // 2 * 240
        draw.rectangle((x, y, x + 319, y + 239), fill=color)
    draw.line((0, 0, 639, 0), fill="white", width=4)
    return img, Image.new("RGB", img.size, "#174e90")


def validate(im, reference):
    if im.size != reference.size or im.mode != "RGB":
        raise RuntimeError("Wrong size or format")
    w, h = im.size
    for x in (w // 4, w // 2 - 11, w * 3 // 4, w - 5):
        for y in (h // 4, 3 * h // 4, h - 5):
            a, b = im.getpixel((x, y)), reference.getpixel((x, y))
            if max(abs(i - j) for i, j in zip(a, b)) > 4:
                raise RuntimeError(f"Bad test patch at {(x, y)}: {a} vs {b}")


def bench(label, op, rounds):
    times, cpus = [], []
    for _ in range(rounds):
        time.sleep(0.015)
        c = time.process_time_ns()
        t = time.perf_counter_ns()
        result = op()
        times.append((time.perf_counter_ns() - t) / 1e6)
        cpus.append((time.process_time_ns() - c) / 1e6)
    print(
        f"{label}: wall p50 {statistics.median(times):.3f} ms "
        f"max {max(times):.3f} ms cpu p50 {statistics.median(cpus):.3f} ms"
        f" n={rounds}",
        flush=True,
    )
    return result


def maix_test(src, size, expected, rounds):
    from maix import comm, key, image

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    fmt = image.Format.FMT_RGB888

    def scale(frame):
        return frame.resize(*size, image.Fit.FIT_FILL, image.ResizeMethod.NEAREST)

    def full():
        raw = src.tobytes()
        frame = image.from_bytes(640, 480, fmt, raw, copy=False)
        return Image.frombytes("RGB", size, bytes(scale(frame).to_bytes()))

    validate(full(), expected)
    raw = src.tobytes()
    frame = image.from_bytes(640, 480, fmt, raw, copy=False)
    bench("MaixPy resize only", lambda: scale(frame), rounds)
    validate(bench("Pillow -> MaixPy -> Pillow", full, rounds), expected)


def tdp_test(path, opts, src, over, expected):
    so = ct.CDLL(str(path))

    def check(rc, func, args):
        if rc:
            raise RuntimeError(f"{func.__name__} failed: 0x{rc & 0xFFFFFFFF:08x}")
        return rc

    for fn, params in (
        (so.probe_open, (ct.c_int, ct.c_int, ct.c_int, ct.c_int)),
        (so.probe_upload, (ct.c_int, ct.c_char_p, ct.c_int)),
        (so.probe_sync, ()),
        (so.probe_download, (ct.c_void_p, ct.c_int)),
        (so.probe_close, ()),
    ):
        fn.argtypes = params
        fn.restype = ct.c_int
        fn.errcheck = check
    blend = opts.tdp == "blend"
    engine = "VPP" if opts.vpp else "TDP"
    label = f"{engine} {opts.tdp or 'resize'} {opts.pixels}"
    nv12 = opts.pixels == "nv12"
    count = expected.width * expected.height
    output = ct.create_string_buffer(count * 3 // 2 if nv12 else count * 3)
    if nv12:
        # Off-screen NV12 diagnostics only. Never claim these timings for RGB.
        # Distinct constant chroma values let us verify both planes.
        src = src.convert("L").tobytes() + bytes((74, 183)) * (640 * 480 // 4)
        expected = expected.convert("L").convert("RGB")

    def checked(result):
        raw = result if nv12 else result.tobytes()
        if raw.count(167) == len(raw):
            raise RuntimeError(f"{engine} left every byte at the destination sentinel 0xa7")
        if nv12:
            y = Image.frombytes("L", expected.size, raw[:count]).convert("RGB")
            validate(y, expected)
            for i in (count + 66, count + expected.width * 8, count + count // 4):
                u, v = raw[i : i + 2]
                if abs(u - 74) > 4 or abs(v - 183) > 4:
                    raise RuntimeError(f"Incorrect NV12 chroma {(u, v)}")
        else:
            validate(result, expected)

    def upload(im, which):
        raw = im if nv12 else im.tobytes()
        so.probe_upload(which, raw, len(raw))

    def download():
        so.probe_download(output, len(output))
        return output.raw if nv12 else Image.frombytes("RGB", expected.size, output.raw)

    def full(trace=False):
        upload(src, 0)
        if blend:
            upload(over, 1)
        if trace:
            start = time.perf_counter_ns()
        so.probe_sync()
        if trace:
            first_sync.append((time.perf_counter_ns() - start) / 1e6)
        return download()

    try:
        t = time.perf_counter_ns()
        mode = 2 if opts.vpp else int(blend)
        pixels = ("bgr888", "rgb888", "nv12").index(opts.pixels)
        so.probe_open(mode, opts.width, not opts.uncached, pixels)
        print(f"{label} setup {(time.perf_counter_ns() - t) / 1e6:.3f} ms", flush=True)
        first_sync = []
        first = bench(f"{label} first round trip", lambda: full(True), 1)
        print(f"{label} first sync call {first_sync[0]:.3f} ms", flush=True)
        checked(first)
        if opts.rounds > 1:
            bench(f"{label} resident buffers", so.probe_sync, opts.rounds)
            checked(download())
            boundary = "NV12 bytes" if nv12 else "Pillow"
            checked(bench(f"{boundary} -> {engine} -> {boundary}", full, opts.rounds))
    finally:
        so.probe_close()
    print(f"{engine} output patches checked, private buffers released", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--maix", action="store_true")
    group.add_argument("--tdp", choices=("compile", "resize", "blend"))
    group.add_argument("--vpp", action="store_true", help="Use AX_IVPS_CropResizeVpp")
    parser.add_argument(
        "--pixels",
        choices=("bgr888", "rgb888", "nv12"),
        default="bgr888",
        help="AX format. RGB and BGR probes preserve the byte sequence",
    )
    parser.add_argument("--include", type=Path, default=Path("include"))
    parser.add_argument("--uncached", action="store_true", help="Use uncached private TDP buffers")
    parser.add_argument("--width", type=int, choices=(320, 512), default=320)
    parser.add_argument("--rounds", type=int, choices=range(1, 31), default=5)
    opts = parser.parse_args()
    if opts.pixels == "nv12" and not (opts.vpp or opts.tdp == "resize"):
        parser.error("NV12 is for --tdp resize or --vpp only")
    if hasattr(os, "nice"):
        os.nice(10)
    size = (opts.width, opts.width * 3 // 4)
    src, over = synthetic()
    if opts.tdp != "compile":

        def scale():
            return src.resize(size, Image.Resampling.NEAREST)

        def blend():
            return Image.blend(src, over, 128 / 255)

        if opts.tdp == "blend":
            expected = bench("Pillow blend", blend, opts.rounds)
        else:
            expected = bench(f"Pillow nearest {size}", scale, opts.rounds)
            bench(
                f"Pillow bilinear {size}",
                lambda: src.resize(size, Image.Resampling.BILINEAR),
                opts.rounds,
            )
    if opts.maix:
        maix_test(src, size, expected, opts.rounds)
    if opts.tdp or opts.vpp:
        with tempfile.TemporaryDirectory(prefix="desk-probe-", dir="/tmp") as d:
            path = build(opts.include, Path(d))
            if opts.tdp != "compile":
                tdp_test(path, opts, src, over, expected)


if __name__ == "__main__":
    main()
