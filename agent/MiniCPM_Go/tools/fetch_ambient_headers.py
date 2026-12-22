"""Prepare pinned header dependencies on the build PC, outside the application."""

import argparse, hashlib, shutil, subprocess, sys, tempfile, urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/sipeed/MaixCDK/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/"
HEADERS = """7db6f427541228ec36244405a3e88074fc98e7e3a16de7f4baad532fc8fcc753 components/vision/include/maix_camera.hpp
ce2e6ef3cda5b7a8d13415c83a2da6754a6a13a9c9beef35f95bef766a5f0ad7 components/basic/include/maix_err.hpp
410790ec8fae49796120fd9389d3b7953626c2ffa6af8aa4e2160040f52aa627 components/basic/include/maix_fs.hpp
83e5933902c87d639bb4ef05fdcc268a9035334218b4cdad31d75be723f5ef91 components/vision/include/maix_image.hpp
47258b80866015210f8afb8050788aec3cba9200564c27710c3f702595caa8f5 components/vision/include/maix_image_color.hpp
7bc2f7ed53bbb864a275db641f640a7d0eb9ae1267e1876e1bd635051e10dfa9 components/vision/include/maix_image_def.hpp
dd8a5a93dae835b43123554560eafb2b4fac81ad25fa6909f0656920596c3f0d components/vision/include/maix_image_obj.hpp
acdbb1690b3bead62adda7cd71e21ed78089a0bcb1e1c65df7f9dde882bd97e2 components/basic/include/maix_log.hpp
3a2bfff7eb01fd351a1d0a95dd08cad11890cc8c4e99b7a72a3f7d92230f881a components/vision/include/maix_pipeline.hpp
c6f332b1a22abdd6b441b0aaf5259eae3a01c709a020cff2a0f7339d04735990 components/basic/include/maix_tensor.hpp
94f2eabfca1fd99743a5665721b9843fa66d4b15c7477f211dad78c90e9ed1bd components/basic/include/maix_type.hpp
5f559e662d4873bdc926a0588d6eca0ad68d20ce07e1c25ab21bb370572873f0 components/basic/include/maix_type_vector3.hpp
1ade71f0acfdbaf7e8856479c272a5fc4aa747c61b6c0bc23c127c3da238ed2c components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_base_type.h
db16ab50282544aa8e4c5e7c55bd6713b0c4dc1921f8ff3d5aeaca85abce2488 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_global_type.h
b401f1095ce1dc788070f4ab6cd03540f753995606ac22e7952675c6be6330a8 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_3a_struct.h
47c2dd3680b517faf3a47a4b43687428f0c4c8284d06d6c203c5002944df17d1 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_api.h
d605af1f278fc9e66cf452b19062744e25b2fe39f11b99b753853c60d8183b86 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_common.h
96e99f26b150c8b51ce1ad8dc150b7c5893808a0b5c7beccde7eb298c5b0c804 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_iq_api.h
021af38665718d08ed1573eb1114b2dd92299324608da96bf9773f8cc5b2e0ff components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_version.h
403b07612b116f633a79ee3718c54478213cf1aa9621305e33a22ae080b97795 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_pool_type.h
105dc72193675b6b95db25ec18441454136763b6e0877c364452edf7073680a0 components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_sensor_struct.h
7f8537110dab2f840c561db361217e9d11be976ac123cd1f7b87bc63f6dc30bc components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_sys_api.h"""


def populate(dst):
    if dst.exists() and (dst.is_symlink() or any(dst.iterdir())):
        raise SystemExit("Please specify an empty build directory")
    dst.mkdir(parents=True, exist_ok=True)
    for item in HEADERS.splitlines():
        digest, path = item.split()
        with urllib.request.urlopen(BASE + path, timeout=30) as stream:
            payload = stream.read(2**20)
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError("Header changed: " + path)
        (dst / Path(path).name).write_bytes(payload)
    # No component in this header closure needs firmware Kconfig options.
    (dst / "global_config.h").write_text("#pragma once\n", encoding="ascii")
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "install",
                "--no-deps",
                "--only-binary=:all:",
                "--target",
                folder,
                "pybind11==2.13.6",
            ],
            check=True,
        )
        shutil.copytree(Path(folder) / "pybind11" / "include" / "pybind11", dst / "pybind11")
    print("Headers ready in", dst)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("destination", type=Path)
    populate(ap.parse_args().destination)
