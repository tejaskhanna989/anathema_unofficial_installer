# Anathema Unofficial Linux Installer (GTK4/Libadwaita GUI)

`tools/anathema-linux-installer-gui.py` - a step-by-step Linux GUI (Welcome → Options → USB disk → Install → Done).

Run:

```bash
python3 tools/anathema-linux-installer-gui.py
```

Layout language: the logo is huge on Welcome, shrinks to a small top-left mark on the Options/USB pages, and comes back huge (700×700) on the Install page where the progress bar and live log are.

What it does:

- Boot files: downloads the pinned Apple KDK and builds xkernel/xkc (or use manual files).
- Checks: ≥ 40 GB free space; USB must be ≥ 16 GB when you choose to write.
- USB safety: system/mounted disks are refused; real writes require root + typing the disk name; dry run is the default.
- macOS userland/APFS: Apple ships no standalone userland download. Free online source for the macOS 27.3 IPSW: https://ipsw.dev/macos/27 (files hosted on Apple's CDN, e.g. `https://updates.cdn-apple.com/2026FallSeed/f235859d-6f2c-4aed-91df-c5e8e15602fd/UniversalMac_27.3_26C5056a_Restore.ipsw`). The GUI has a "Download macOS 27.3 IPSW (26C5056a)" row that fetches it into the cache folder, and an "Extract macOS userland" row that extracts the root files from the IPSW or from a `SharedSupport.dmg` (via `fetch_apple.py 26C5056a`, AGREE required).

Honest limits: this creates the Anathema boot image (loader/kernel stage). A full macOS 27.3 userland/root/installer image still needs the Apple installer inputs, license acceptance, and the pipeline steps (see `docs/m27-linux.md`).

## Disk space (be honest about the numbers)

- Boot-files-only installer: **≥ 40 GB** free (KDK ~1.3 GB + boot image).
- Full macOS 27.3 userland/root path: with the step-81 tree put in tmpfs (`TREE=/dev/shm/tree273`, needs ~32 GB `/dev/shm`) and btrfs/zstd, the peak is ~50 GB (inputs ~36 GB + container ~13 GB on disk); the qcow2 target route peaks at ~57 GB (container + qcow2). The GUI enforces ≥ 40 GB normally and ≥ 58 GB when you select the APFS root image.
- This machine (~46 GB free) can only do the boot-files image.

## min50gb driver

`tools/m27/r273/pipeline/min50gb.sh [no-tahoe|tahoe]` (default: no-tahoe) builds the macOS 27.3 APFS container (step 81 output) with aggressive deletions to fit ~50 GB, skipping step 82 (the qcow2 target). Caveats: unverified; the no-tahoe mode is a best-effort bypass of the preflight Tahoe check (the root may still contain a few Tahoe stand-ins; a fully Tahoe-free root needs the Mac-side m27aot conversions in `tools/m27/r273/NO_TAHOE.md`).
