# Anathema Unofficial Linux Installer (local automatic setup GUI)

`tools/anathema-linux-installer-gui.py` — a single-page GTK4/Libadwaita app. No CI, no GitHub: everything downloads and builds **locally** on your PC, then flashes your USB.

Run:

```bash
python3 tools/anathema-linux-installer-gui.py
```

## Automatic flow (the big Start button runs all of it)

1. **Working folder** — fixed at `~/linux-anathema` (shown in the Files section; there is no folder picker).
2. **Permission to fetch** the Apple `InstallAssistant.pkg` (macOS 27.3 beta 3, 26C5056a, ~19 GB) from Apple's CDN.
3. **Unpack only what's needed** (`SharedSupport.dmg`), then **delete the .pkg**.
4. **Permission to make the loader locally** — builds the EFI loader with cargo (via `pkexec` if needed).
5. **Delete leftover cache**, then ask **which USB** (auto-selects a single usable drive; unmount if mounted).
6. **Type the disk name twice** to confirm the flash.
7. **Free-storage check** — needs more than **40 GB** in the working folder (40 GB baseline).
8. **Build the ~39 GB userland locally** (pipeline `min50gb.sh no-tahoe`: runtime objects → KDK → steps 05–81, deleting intermediates as it goes).
9. **Flash** the pendrive (16 GB+).
10. **Clean junk** on local disk and USB, then an **optional QEMU sanity check** (25 s VM boot attempt; skippable via its switch, skipped cleanly if QEMU/OVMF is missing). A QEMU pass only means the image starts in a VM — it is **not** proof it boots on a real PC.
11. **Done popup** — or, on any failure, a popup with **Cancel / Retry** (Retry re-runs the failed stage).

## Requirements

- Linux x86_64; Python 3 with GTK4 + Libadwaita; git, cargo/rustup (UEFI target), clang, python3, zstd, make, qemu-img, mkfs.vfat, mtools; `pkexec` for privileged loader/flash steps; QEMU + OVMF only for the final check
- **Working folder (fixed)** — `~/linux-anathema` (shown in the app, never selectable): holds downloads, KDK cache, pipeline workdir and the built image — needs **> 40 GB free** (full build peak is higher; see `docs/m27-linux.md`)
- **16 GB+ USB** for flashing (erased on a real write)
- Internet for the ~19 GB pkg and ~1.3 GB KDK downloads; typing `AGREE` is handled by the pipeline's Apple fetch path when used

## Honest limits

- The app flashes the Anathema installer image (UEFI loader + macOS 27 kernel collection + downloaded APFS container when the pipeline produced one). Booting full macOS userspace still depends on the pipeline root it builds — see `docs/m27-linux.md`.
- The >40 GB check is the flow's gate; the pipeline's own peak (root27 + step-30 outputs coexisting) is ~75 GiB logical unless deletions/compression/tmpfs bring the on-disk peak down.
