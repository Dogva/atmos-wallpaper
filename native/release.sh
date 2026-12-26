#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $# -gt 1 || $# == 1 && ${1:-} != --msi ]]; then
    echo "Usage: $0 [--msi]" >&2
    exit 2
fi
root="$PWD"
target=x86_64-pc-windows-gnu
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
out="$stage/app"
version=$(python3 -c 'import tomllib; print(tomllib.load(open("Cargo.toml", "rb"))["package"]["version"])')
test -s atmos.manifest || { echo "Missing or empty Windows manifest" >&2; exit 1; }
mkdir -p "$out/assets"/{wallpapers,fonts} ../dist
convert -background none -density 640 ../assets/atmos.svg -define icon:auto-resize=256,128,64,48,40,32,24,20,16 "$stage/atmos.ico"
cp "$stage/atmos.ico" "$out/assets/atmos.ico"
cp launch.rc atmos.manifest "$stage/"
(cd "$stage"; x86_64-w64-mingw32-windres -i launch.rc -o atmos.res.o -O coff)
export ATMOS_RES="$stage/atmos.res.o"
# Remap both dependencies and generated bindings, even for checkouts
# outside the home directory. Cargo's encoded flags allow spaces in paths.
flags=${RUSTFLAGS:-}
flags=${CARGO_ENCODED_RUSTFLAGS:-${flags// /$'\x1f'}}
export CARGO_ENCODED_RUSTFLAGS="${flags:+$flags$'\x1f'}--remap-path-prefix=$HOME=/builder"$'\x1f'"--remap-path-prefix=$root=/builder/atmos"
cargo build --locked --release --target "$target"
cp "target/$target/release/atmos.exe" "$out/Atmos.exe"
rustc -O --target "$target" --remap-path-prefix="$HOME=/builder" -C strip=symbols -C link-arg="$ATMOS_RES" cli.rs -o "$out/atmos-cli.exe"
# Wine can start a binary even when its Windows activation context is invalid.
# Read the linked resources back from both binaries before packaging.
for exe in "$out/Atmos.exe" "$out/atmos-cli.exe"; do
    x86_64-w64-mingw32-windres -J coff -O res "$exe" "$stage/linked.res"
    python3 verify_manifest.py "$stage/linked.res" "$version"
done
cp ../assets/wallpapers/{beacon,orbit,platform}.jpg ../assets/wallpapers/ART.md "$out/assets/wallpapers/"
cp ../assets/fonts/OFL.txt "$out/assets/fonts/"
cp "START HERE.txt" AGENTS.md "$out/"
printf '[[actions]]\nname = "play"\npath = "Atmos.exe"\nplatform = "windows"\n' > "$out/.itch.toml"
archive="$root/../dist/Atmos-$version-rust-preview-windows-x64.zip"
(cd "$out"; zip -q -9 -r "$stage/atmos.zip" .)
unzip -tq "$stage/atmos.zip"
mv "$stage/atmos.zip" "$archive"
ls -lh "$archive"
if [[ ${1:-} == --msi ]]; then
    cp installer.wxs "$out/"
    (cd "$out"; wixl -a x64 -D Version="$version" -o "$stage/Atmos.msi" installer.wxs)
    installer="$root/../dist/Atmos-$version-windows-x64.msi"
    mv "$stage/Atmos.msi" "$installer"
    ls -lh "$installer"
fi
