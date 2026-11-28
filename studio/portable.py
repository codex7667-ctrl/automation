"""Install the pinned Linux x86-64 CPU renderer without compiling on a Codespace."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

from .project import ROOT

ASSETS = ROOT / "memory" / "illustrator"
ARCHIVES = {
    "sd.zip": (
        "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1147-3b0426f/sd-master-3b0426f-bin-Linux-Ubuntu-26.04-x86_64.zip",
        "2033b96b8e227d95c6f7e4cfdef4a1160670ac5fbe467f3539cff57681037c05",
    ),
    "base.tgz": (
        "https://cdimage.ubuntu.com/ubuntu-base/releases/26.04/release/ubuntu-base-26.04-base-amd64.tar.gz",
        "046fcabb7f16f45a80ae11824664f2a07e01386c6fb1ed9dc1e225a66a6553a2",
    ),
    "gomp.deb": (
        "https://deb.debian.org/debian/pool/main/g/gcc-12/libgomp1_12.2.0-14+deb12u1_amd64.deb",
        "48fec46bda7f5b1638b9e959889bfbc20491247d402d120bb152687eb48143d7",
    ),
}
WRAPPER = """#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export OMP_NUM_THREADS=2
cd "$base/sd"
exec "$base/lib/ld-linux-x86-64.so.2" --library-path "$base/lib:$base/sd" "$base/sd/sd-cli" "$@"
"""


def install():
    ASSETS.mkdir(parents=True, exist_ok=True)
    target = ASSETS / "portable"
    if (target / "sd-cli").is_file():
        return
    with tempfile.TemporaryDirectory(dir=ASSETS) as tmp:
        working = Path(tmp)
        bundle = working / "portable"
        sd = bundle / "sd"
        lib = bundle / "lib"
        sd.mkdir(parents=True)
        lib.mkdir()
        for name, (url, expected) in ARCHIVES.items():
            f = working / name
            subprocess.run(
                [
                    "curl",
                    "-fLsS",
                    "--retry",
                    "2",
                    "--connect-timeout",
                    "20",
                    "--max-time",
                    "300",
                    "-o",
                    str(f),
                    url,
                ],
                check=True,
            )
            with f.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError("Unexpected checksum for " + name)
        with zipfile.ZipFile(working / "sd.zip") as archive:
            for item in archive.infolist():
                name = Path(item.filename).name
                if name == "sd-cli" or ".so" in name or name.endswith(".txt"):
                    with archive.open(item) as src, (sd / name).open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        (sd / "sd-cli").chmod(0o755)
        with tarfile.open(working / "base.tgz") as base:
            for name in [
                "ld-linux-x86-64.so.2",
                "libc.so.6",
                "libm.so.6",
                "libgcc_s.so.1",
                "libstdc++.so.6",
            ]:
                source = base.extractfile("usr/lib/x86_64-linux-gnu/" + name)
                with source, (lib / name).open("wb") as dst:
                    shutil.copyfileobj(source, dst)
        (lib / "ld-linux-x86-64.so.2").chmod(0o755)
        compressed = working / "gomp.tar.xz"
        with compressed.open("wb") as dest:
            subprocess.run(
                ["ar", "p", str(working / "gomp.deb"), "data.tar.xz"],
                stdout=dest,
                check=True,
            )
        with tarfile.open(compressed) as gomp:
            member = next(
                m
                for m in gomp.getmembers()
                if m.isfile() and "/libgomp.so.1." in m.name
            )
            with (
                gomp.extractfile(member) as src,
                (lib / "libgomp.so.1").open("wb") as dst,
            ):
                shutil.copyfileobj(src, dst)
        (bundle / "sd-cli").write_text(WRAPPER)
        (bundle / "sd-cli").chmod(0o755)
        subprocess.run(
            [str(bundle / "sd-cli"), "--help"], stdout=subprocess.DEVNULL, check=True
        )
        os.replace(bundle, target)


if __name__ == "__main__":
    install()
