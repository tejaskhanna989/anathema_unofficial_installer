#!/bin/bash
# Build Anathema-Unofficial-Linux-Installer-x86_64.AppImage
# No git clone needed by the end user: they download this one file, run it,
# and the app fetches loader sources from summythq/anathema into
# ~/linux-anathema. Host GTK4/python-gi are used (not bundled).
set -euo pipefail
cd "$(dirname "$0")/.."
APP=packaging/AppDir
OUT=out/Anathema-Unofficial-Linux-Installer-x86_64.AppImage

rm -rf "$APP"
mkdir -p "$APP/tools/assets" "$APP/tools/m27/r273" "$APP/usr/bin" out
cp tools/anathema-linux-installer-gui.py "$APP/tools/"
cp tools/anathema-apfs-userland.py "$APP/tools/"
cp tools/assets/anathema-logo.png "$APP/tools/assets/"
cp tools/assets/anathema-logo.png "$APP/anathema-unofficial-linux-installer.png"
cp -r tools/m27/r273/pipeline "$APP/tools/m27/r273/pipeline"
cp packaging/AppRun "$APP/AppRun"
mkdir -p "$APP/target/release" "$APP/target/x86_64-unknown-uefi/release"
cargo build --locked --release -p anathema-xboot --target x86_64-unknown-uefi
cargo build --locked --release -p anathema-setup --bin anathema-linux-install
cp target/release/anathema-linux-install "$APP/target/release/anathema-linux-install"
cp target/x86_64-unknown-uefi/release/anathema-xboot.efi "$APP/target/x86_64-unknown-uefi/release/anathema-xboot.efi"
chmod +x "$APP/target/release/anathema-linux-install"
cp packaging/anathema-unofficial-linux-installer.desktop "$APP/"
chmod +x "$APP/AppRun" "$APP/tools/anathema-linux-installer-gui.py"

# Bundle the small host tools the pipeline needs (mtools/dosfstools/zstd)
# plus their shared libs, so the AppImage works on a fresh PC. Bigger
# tools (cargo/clang/qemu) stay host-side; the app installs missing ones
# on first use.
mkdir -p "$APP/usr/bin" "$APP/usr/lib"
bundle_tool() {
  src=$(command -v "$1" 2>/dev/null || true)
  [ -n "$src" ] || return 0
  cp "$src" "$APP/usr/bin/$1"
  ldd "$src" 2>/dev/null | awk '/=> \//{print $3}' | while read -r lib; do cp "$lib" "$APP/usr/lib/" 2>/dev/null || true; done
}
bundle_tool mkfs.vfat
bundle_tool zstd
if command -v mmd >/dev/null; then
  bundle_tool mmd; bundle_tool mcopy; bundle_tool mdir
else
  pkgname=$(curl -fsSL https://geo.mirror.pkgbuild.com/extra/os/x86_64/ 2>/dev/null | grep -oE 'mtools-[^"]+-x86_64.pkg.tar.zst' | head -1 || true)
  if [ -n "$pkgname" ]; then
    curl -fL -o /tmp/mtools.pkg.tar.zst "https://geo.mirror.pkgbuild.com/extra/os/x86_64/$pkgname" || true
    rm -rf /tmp/mtools-extract; mkdir -p /tmp/mtools-extract
    tar --zstd -xf /tmp/mtools.pkg.tar.zst -C /tmp/mtools-extract 2>/dev/null || true
    for t in mmd mcopy mdir; do [ -x "/tmp/mtools-extract/usr/bin/$t" ] && cp "/tmp/mtools-extract/usr/bin/$t" "$APP/usr/bin/"; done
    for lib in /tmp/mtools-extract/usr/lib/*.so*; do cp "$lib" "$APP/usr/lib/" 2>/dev/null || true; done
  fi
fi
chmod +x "$APP/usr/bin/"* 2>/dev/null || true

TOOL=/tmp/opencode/appimagetool-x86_64.AppImage
if [ ! -x "$TOOL" ]; then
  echo "downloading appimagetool…"
  curl -fL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$APP" "$OUT.tmp.$$"
mv -f "$OUT.tmp.$$" "$OUT"
ls -lh "$OUT"
