# Anathema Unofficial Linux Installer

Unofficial Linux app that prepares an Anathema macOS 27 (Golden Gate) boot USB.

**What is Anathema?** An early-stage research project that boots macOS 27 on ordinary x86_64 PCs using its own UEFI loader (no OpenCore), its own kernel collection built from Apple's pinned KDK, and recompiled x86_64 userspace programs. It is mostly tested in QEMU so far — treat it as research software, not a finished product.

**Target macOS build: 27.3 beta 3 (26C5056a)** — pinned everywhere (KDK download, loader patch addresses, pipeline verification). Other builds (e.g. 26C62 RC) are **untested**; the loader’s patches are build-specific, so a mismatched build may not boot.

**Download the app:** grab `Anathema-Unofficial-Linux-Installer-x86_64.AppImage` from [Releases](../../releases) — no git clone needed.

```bash
chmod +x Anathema-Unofficial-Linux-Installer-x86_64.AppImage
./Anathema-Unofficial-Linux-Installer-x86_64.AppImage
```

Then just follow the one-button flow in the app:

1. It works only in `~/linux-anathema` (fixed folder, shown in the app).
2. Optionally select your `InstallAssistant.pkg` or `SharedSupport.dmg`, or let the app download the pkg for you (18,036,135,133 B ≈ 16.8 GiB / ~18 GB; extracted `SharedSupport.dmg` is 18,021,366,445 B ≈ 16.8 GiB).
3. Build the loader locally, choose your USB, type the disk name twice to confirm.
4. It builds the userland locally, flashes the pendrive, cleans up, and sanity-checks the result in QEMU.

## Requirements

- **RAM: 8 GB minimum** (low-memory extractor; verified end-to-end on a 7.7 GB machine)**, 16 GB+ recommended**
- Linux x86_64 (or arm64) via the AppImage releases (Electron bundled); host needs Python 3, git, Rust/Cargo, clang, zstd, make, **full QEMU** (`qemu-system-x86_64` + OVMF — `qemu-img` alone is not enough for the check): Arch `qemu-full edk2-ovmf`, Debian/Ubuntu `qemu-system-x86 ovmf qemu-utils`
- Internet for the Apple downloads (pkg ~18 GB, KDK ~1.3 GB)
- **≥40 GB free to start; 50–55 GB minimum to finish with Low Storage Mode on** (default; stages cryptexes/AOT/payload on the USB and streams the root tar), **80 GB+ recommended** disk in `~/linux-anathema` (stock pipeline peak ~75 GB)
- **USB drive: 16 GB minimum, 32 GB+ recommended** (a full installer with the ~28 GB APFS container will not fit on a 16 GB stick) — it will be erased

## Hardware status

- **Works:** QEMU sanity check (the app’s optional final step — launches the image in a VM; a pass only proves it starts in QEMU)
- **Untested:** booting on real PCs — a QEMU pass is **not** proof it will boot on physical hardware; always test-boot on the target machine

## Build from source

```bash
git clone https://github.com/tejaskhanna989/anathema_unofficial_installer.git
cd anathema_unofficial_installer
python3 tools/anathema-linux-installer-gui.py
bash packaging/build-appimage.sh   # rebuilds out/*.AppImage
```

## Notes & license

- This is an **unofficial** installer GUI for the Anathema project (`summythq/anathema`). It fetches Apple files directly from Apple’s CDN — Apple’s terms apply to those files.
- Bundled pipeline scripts live in `tools/m27/r273/pipeline/`; see `docs/linux-installer-gui.md`.
- Project license: **MIT** (see `LICENSE`).
