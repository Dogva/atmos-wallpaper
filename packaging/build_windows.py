"""Assemble a Windows x64 release on Linux using pinned MSYS2 packages and Zig."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "packaging"
LOCK = json.loads((SOURCES / "msys2.json").read_text())


def fetch(spec, cache):
    path = cache / spec["FILENAME"]
    if not path.exists():
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                "-o",
                path,
                "https://repo.msys2.org/mingw/ucrt64/" + path.name,
            ],
            check=True,
        )
    if hashlib.sha256(path.read_bytes()).hexdigest() != spec["SHA256SUM"]:
        raise ValueError("Package hash mismatch for " + path.name)
    return path


def runtime(cache, work):
    cache.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(6) as pool:
        for package in pool.map(lambda spec: fetch(spec, cache), LOCK.values()):
            subprocess.run(["tar", "--no-same-owner", "-xf", package, "--exclude=.*"], cwd=work, check=True)
    prefix = work / "ucrt64"
    subprocess.run(["glib-compile-schemas", prefix / "share/glib-2.0/schemas"], check=True)
    return prefix


def launchers(work):
    zig = os.environ.get("ZIG", "zig")
    for name in ("launch.c", "launch.rc", "atmos.manifest"):
        shutil.copy2(SOURCES / name, work)

    def run(*args):
        subprocess.run(args, cwd=work, check=True)

    run(
        "convert",
        "-background",
        "none",
        "-density",
        "640",
        ROOT / "assets/atmos.svg",
        "-define",
        "icon:auto-resize=256,128,64,48,40,32,24,20,16",
        "atmos.ico",
    )
    run(zig, "rc", "/fo", "launch.res", "launch.rc")
    opts = (zig, "cc", "-target", "x86_64-windows-gnu", "-s")
    run(*opts, "-O3", "-shared", SOURCES / "clouds.c", "-o", "atmos-sky.dll")
    run(*opts, "-O3", "-shared", SOURCES / "atmosphere.c", "-o", "atmos-atmosphere.dll")
    run(*opts, "-O3", "-shared", SOURCES / "bluehour.c", "-o", "atmos-bluehour.dll")
    run(
        *opts,
        "-Os",
        "-shared",
        SOURCES / "desktop.c",
        SOURCES / "tray.c",
        "-luser32",
        "-lgdi32",
        "-lshell32",
        "-lole32",
        "-luuid",
        "-ldwmapi",
        "-lwtsapi32",
        "-o",
        "atmos-desktop.dll",
    )
    for gui, name in [(True, "Atmos.exe"), (False, "atmos-cli.exe")]:
        flags = ["-Wl,--subsystem,windows", "-DATMOS_GUI"] if gui else []
        run(*opts, "-municode", "-Os", *flags, "launch.c", "launch.res", "-o", name)


def bundle_runtime(prefix, target):
    def copy(path):
        dest = target / path.relative_to(prefix)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)

    for rel in [
        "lib/python3.14",
        "lib/girepository-1.0",
        "lib/gdk-pixbuf-2.0",
        "share/licenses",
        "share/glib-2.0/schemas",
        "share/icons/Adwaita",
        "share/icons/hicolor",
        "share/mime",
        "etc/fonts",
        "etc/gtk-3.0",
        "share/libthai",
    ]:
        src = prefix / rel
        if not src.is_dir():
            continue
        for path in src.rglob("*"):
            parts = path.relative_to(src).parts
            if not path.is_file() or path.suffix in {".pyc", ".a", ".h"}:
                continue
            if set(parts).intersection(
                {
                    "__pycache__",
                    "tests",
                    "test",
                    "idlelib",
                    "tkinter",
                    "turtledemo",
                    "ensurepip",
                    "venv",
                    "cursors",
                    "config-3.14",
                    "_pyrepl",
                }
            ):
                continue
            if path.name.startswith(("_test", "_tkinter.", "libxml2mod.", "libxml2.py", "drv_libxml2")):
                continue
            copy(path)
    copy(prefix / "bin/python.exe")
    for lib in (prefix / "bin").glob("*.dll"):
        if lib.name.startswith(
            (
                "libasprintf-",
                "libcairo-script",
                "libharfbuzz-subset",
                "libharfbuzz-raster",
                "libharfbuzz-vector",
                "libmpdec++",
                "libopenjpip",
                "libpcre2-16",
                "libpcre2-32",
            )
        ):
            continue
        copy(lib)
    dest = target / "lib/gdk-pixbuf-2.0/2.10.0/loaders.cache"
    shutil.copy2(SOURCES / "loaders.cache", dest)
    (target / "share/licenses/MSYS2-packages.json").write_text(json.dumps(LOCK, indent=2))
    for license in ["LGPL-2.1", "LGPL-3", "GPL-2", "GPL-3"]:
        shutil.copyfile(Path("/usr/share/common-licenses") / license, target / "share/licenses" / license)


def stage(work, target):
    for name in ("assets", "examples", "atmos_app"):
        shutil.copytree(
            ROOT / name, target / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "icon.svg")
        )
    for name in ("AGENTS.md", "README.md", "atmos"):
        shutil.copy2(ROOT / name, target / name)
    for name in ("Atmos.exe", "atmos-cli.exe"):
        shutil.copy2(work / name, target / name)
    shutil.copy2(work / "atmos-sky.dll", target / "runtime/bin")
    shutil.copy2(work / "atmos-atmosphere.dll", target / "runtime/bin")
    shutil.copy2(work / "atmos-bluehour.dll", target / "runtime/bin")
    shutil.copy2(work / "atmos-desktop.dll", target / "runtime/bin")
    shutil.copy2(SOURCES / "WINDOWS.txt", target / "START HERE.txt")
    (target / ".itch.toml").write_text(
        '[[actions]]\nname = "play"\npath = "Atmos.exe"\nplatform = "windows"\n'
    )
    for path in target.rglob("*"):
        if path.name in {"personal", ".git", "__pycache__"} or "sc400" in path.name.lower():
            raise ValueError("Unexpected file: " + str(path))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/drift/windows")
    parser.add_argument("--version", default="0.4.13")
    args = parser.parse_args()
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="atmos-release-") as td:
        work = Path(td)
        launchers(work)
        prefix = runtime(args.cache.resolve(), work)
        target = work / "Atmos"
        bundle_runtime(prefix, target / "runtime")
        stage(work, target)
        archive = dest / f"Atmos-{args.version}-windows-x64.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            for path in sorted(target.rglob("*")):
                if path.is_file():
                    out.write(path, path.relative_to(target))
        print(archive)


if __name__ == "__main__":
    main()
