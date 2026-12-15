# Anathema Unofficial Linux Installer

Unofficial Linux app that prepares an Anathema macOS 27 (Golden Gate) boot USB.

**Download the app:** grab `Anathema-Unofficial-Linux-Installer-x86_64.AppImage` from [Releases](../../releases) — no git clone needed.

```bash
chmod +x Anathema-Unofficial-Linux-Installer-x86_64.AppImage
./Anathema-Unofficial-Linux-Installer-x86_64.AppImage
```

Then just follow the one-button flow in the app:

1. It works only in `~/linux-anathema` (fixed folder, shown in the app).
2. Optionally select your `InstallAssistant.pkg` or `SharedSupport.dmg`, or let the app download the pkg for you (~19 GB).
3. Build the loader locally, choose your USB (16 GB+), type the disk name twice to confirm.
4. It builds the userland locally, flashes the pendrive, cleans up, and checks the result in QEMU.

## Requirements

- Linux x86_64 with Python 3 + GTK4/Libadwaita, git, Rust/Cargo, clang, zstd, qemu-img, mkfs.vfat, mtools (AppImage uses the host Python/GTK)
- More than **41 GB free** in `~/linux-anathema`’s disk
- A **16 GB+ USB drive** for the final installer (it will be erased)

## Build from source

```bash
git clone https://github.com/tejaskhanna989/anathema_unofficial_installer.git
cd anathema_unofficial_installer
python3 tools/anathema-linux-installer-gui.py
bash packaging/build-appimage.sh   # rebuilds out/*.AppImage
```

## Notes

- This is an **unofficial** installer GUI for the Anathema project (`summythq/anathema`). It fetches Apple files directly from Apple’s CDN — Apple’s terms apply to those files.
- Bundled pipeline scripts live in `tools/m27/r273/pipeline/`; see `docs/linux-installer-gui.md`.
- License: see `LICENSE`.
