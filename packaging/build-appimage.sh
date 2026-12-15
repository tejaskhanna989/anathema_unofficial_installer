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

TOOL=/tmp/opencode/appimagetool-x86_64.AppImage
if [ ! -x "$TOOL" ]; then
  echo "downloading appimagetool…"
  curl -fL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$APP" "$OUT.tmp.$$"
mv -f "$OUT.tmp.$$" "$OUT"
ls -lh "$OUT"
