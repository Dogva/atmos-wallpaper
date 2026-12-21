#!/usr/bin/env bash
# Build the GTK edition from a Git checkout on Ubuntu 24.04.
set -euo pipefail
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
version=$(/usr/bin/python3 -c 'from atmos_app import __version__; print(__version__)')-1
arch=$(dpkg --print-architecture)
prefix=/usr/lib/atmos-wallpaper
app="$stage$prefix"
mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$app/dist" dist

# Exclude local files, caches and build outputs from the distribution.
git ls-files -z -- atmos AGENTS.md README.md atmos_app assets examples/koi-pond.py \
    packaging/atmosphere.c packaging/bluehour.c | xargs -0 cp --parents -t "$app"
for name in atmosphere bluehour; do
    cc -std=c11 -O3 -shared -fPIC "$app/packaging/$name.c" -o "$app/dist/libatmos-$name.so" -lm
done
ln -s ../lib/atmos-wallpaper/atmos "$stage/usr/bin/atmos"
XDG_DATA_HOME="$stage/usr/share" ./install-launcher --app-dir "$prefix"
desktop-file-validate "$stage/usr/share/applications/atmos-wallpaper.desktop"
chmod -R u=rwX,go=rX "$stage"

cat > "$stage/DEBIAN/control" <<EOF
Package: atmos-wallpaper
Version: $version
Architecture: $arch
Maintainer: Dogva <86862189+Dogva@users.noreply.github.com>
Section: graphics
Priority: optional
Homepage: https://github.com/Dogva/atmos-wallpaper
Installed-Size: $(du -sk "$stage/usr" | cut -f1)
Depends: python3 (>= 3.11), python3-gi, python3-gi-cairo, python3-cairo, python3-pil, python3-numpy, python3-jsonschema, gir1.2-gtk-3.0, gir1.2-wnck-3.0, librsvg2-common, libfontconfig1, libegl1, libc6, bubblewrap, ca-certificates, pkexec, apt
Description: Live wallpaper editor and player for X11
 Edit local photos and 3D scenes with procedural wind, light and weather.
 Live desktop playback requires an X11 session and OpenGL 3.3.
EOF
dpkg-deb --build --root-owner-group "$stage" "dist/atmos-wallpaper_${version}_${arch}.deb"
