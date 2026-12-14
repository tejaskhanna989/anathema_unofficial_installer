# Anathema Unofficial Linux Installer (GTK4/Libadwaita GUI)

`tools/anathema-linux-installer-gui.py` - a step-by-step Linux GUI (Welcome → Options → USB disk → Install → Done).

Run:

```bash
python3 tools/anathema-linux-installer-gui.py
```

Layout language: a small logo lives in the header on every page; Welcome and Install also show a contained in-page logo above the heading, so headings, the progress bar and the live log are never pushed off-screen.

What it does:

- Boot files: downloads the pinned Apple KDK and builds xkernel/xkc (or use manual files).
- Checks: free space is route-dependent — **40 GB safety gate for boot-files-only**, **100 GB gate for the full macOS userland path**; USB must be ≥ 16 GB when you choose to write.
- USB safety: system/mounted disks are refused; real writes require root + typing the disk name; dry run is the default.
- GitHub setup helper: shown once, on the **Welcome/start page** (there are no duplicate GitHub buttons in Options). **Choose GitHub repository** defaults to the detected `origin` fork (`OWNER/REPO`) and can be edited. The single GitHub button auto-checks the GitHub CLI (`gh`) and login state on open; **Set up GitHub** opens a terminal that installs `gh` when missing (apt/dnf/pacman/zypper when available), then runs `gh auth login` and `gh auth status`, so a first-time user can get set up without knowing commands. and the same button then becomes **Run installer CI**: it starts the `linux-installer.yml` workflow on the chosen repository, waits for CI to finish, downloads the `linux-installer` artifact into `<cache>/github-installer`, and points the Loader EFI path at the downloaded `anathema-xboot.efi` (the CLI places it as `EFI/BOOT/BOOTX64.EFI` inside the image) — after that you only choose the USB and flash locally. Apple macOS files are always downloaded locally (cache folder via **Get files**), never by CI.
- macOS userland/APFS: Apple ships no standalone userland download. Free online source for the macOS 27.3 IPSW: https://ipsw.dev/macos/27 (files hosted on Apple's CDN, e.g. `https://updates.cdn-apple.com/2026FallSeed/f235859d-6f2c-4aed-91df-c5e8e15602fd/UniversalMac_27.3_26C5056a_Restore.ipsw`). The GUI has a "Download macOS 27.3 IPSW (26C5056a)" row that fetches it into the cache folder, and an "Extract macOS userland" row that extracts the root files from the IPSW or from a `SharedSupport.dmg` (via `fetch_apple.py 26C5056a`, AGREE required).

Honest limits: this creates the Anathema boot image (loader/kernel stage). A full macOS 27.3 userland/root/installer image still needs the Apple installer inputs, license acceptance, and the pipeline steps (see `docs/m27-linux.md`).

## For anyone: set up GitHub, run the CI, download the installer, flash locally

You do not need to know `gh` commands. On the Welcome/start page:

1. Open the app — it automatically checks `gh` and your login state, and fills in your fork from the `origin` remote (you can edit OWNER/REPO in **Choose GitHub repository**).
2. Click the single GitHub button. If `gh` is missing or you are logged out, a terminal opens, installs GitHub CLI if needed, and starts GitHub login (`gh auth login`). Follow the prompts (browser login is fine).
3. After login, the same button automatically becomes **Run installer CI**. Click it once; the app starts `.github/workflows/linux-installer.yml` on `main` for the chosen repository, **waits for CI to finish on GitHub, downloads the `linux-installer` artifact into `<cache>/github-installer`, and switches the Loader EFI path to the downloaded `anathema-xboot.efi`**.
4. Then choose your USB in the app and flash (dry-run is the default; a real write still needs dry-run off, the typed disk name, and root).

Where does macOS itself come from? **Locally, never from CI.** The **Get files** button downloads the macOS 27.3 IPSW (~27 GB, Apple CDN) into your local cache folder and extracts it there when you ask for the full userland. CI never downloads Apple files and never builds the Apple APFS root image; it only builds/tests the installer bundle (GUI + CLI + UEFI loader) and uploads it as an artifact.

Your fork must contain `.github/workflows/linux-installer.yml` (it does in this repo). If the app cannot detect `origin`, run the same workflow manually:

```bash
gh workflow run linux-installer.yml --ref main --repo <OWNER>/<REPO>
gh run watch --repo <OWNER>/<REPO>
```

Manual install/login equivalents (the GUI automates these):

```bash
sudo apt-get update && sudo apt-get install -y gh   # Debian/Ubuntu; dnf/pacman/zypper equivalents are offered in the terminal guide
gh auth login
gh auth status
```

## Disk space (be honest about the numbers)

- Boot-files-only route: **40 GB safety gate** in the cache/download location (KDK ~1.3 GB + extraction + image; the gate is deliberately conservative).
- Full macOS 27.3 userland/root path: the GUI enforces a **100 GB gate**. The pipeline peak is ~75 GiB (root27 ~39 GiB + step-30 inputs ~36 GiB coexisting); the pipeline driver deletes intermediates (and can use `TREE=/dev/shm/tree273` when `/dev/shm` has ~32 GB), but the app does not start the full path below 100 GB free.
- On a machine with less than the route needs, the GUI blocks the build with a clear error instead of failing halfway through downloads/extraction.

## min50gb driver

`tools/m27/r273/pipeline/min50gb.sh [no-tahoe|tahoe]` (default: no-tahoe) builds the macOS 27.3 APFS container (step 81 output) with aggressive deletions; it requires 100 GB free to start, deletes intermediates, and skips step 82 (the qcow2 target). Caveats: unverified; the no-tahoe mode is a best-effort bypass of the preflight Tahoe check (the root may still contain a few Tahoe stand-ins; a fully Tahoe-free root needs the Mac-side m27aot conversions in `tools/m27/r273/NO_TAHOE.md`).
