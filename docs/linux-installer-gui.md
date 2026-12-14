# Anathema Unofficial Linux Installer (GTK4/Libadwaita GUI)

`tools/anathema-linux-installer-gui.py` - a step-by-step Linux GUI (Welcome → Options → USB disk → Install → Done).

Run:

```bash
python3 tools/anathema-linux-installer-gui.py
```

Layout language: the logo is huge on Welcome, shrinks to a small top-left mark on the Options/USB pages, and comes back huge (700×700) on the Install page where the progress bar and live log are.

What it does:

- Boot files: downloads the pinned Apple KDK and builds xkernel/xkc (or use manual files).
- Checks: **≥ 100 GB free space is mandatory before setup starts**; USB must be ≥ 16 GB when you choose to write.
- USB safety: system/mounted disks are refused; real writes require root + typing the disk name; dry run is the default.
- GitHub setup helper (Options page): **Check** detects the GitHub CLI (`gh`) and login state. **Set up** opens a terminal that installs `gh` when missing (apt/dnf/pacman/zypper when available), then runs `gh auth login` and `gh auth status`, so a first-time user can get set up without knowing commands. **Run CI** starts the `linux-installer.yml` workflow on the detected `origin` fork and logs the GitHub Actions URL.
- macOS userland/APFS: Apple ships no standalone userland download. Free online source for the macOS 27.3 IPSW: https://ipsw.dev/macos/27 (files hosted on Apple's CDN, e.g. `https://updates.cdn-apple.com/2026FallSeed/f235859d-6f2c-4aed-91df-c5e8e15602fd/UniversalMac_27.3_26C5056a_Restore.ipsw`). The GUI has a "Download macOS 27.3 IPSW (26C5056a)" row that fetches it into the cache folder, and an "Extract macOS userland" row that extracts the root files from the IPSW or from a `SharedSupport.dmg` (via `fetch_apple.py 26C5056a`, AGREE required).

Honest limits: this creates the Anathema boot image (loader/kernel stage). A full macOS 27.3 userland/root/installer image still needs the Apple installer inputs, license acceptance, and the pipeline steps (see `docs/m27-linux.md`).

## For anyone: set up GitHub and run the CI yourself

You do not need to know `gh` commands. In the GUI Options page:

1. Click **Check**. The app tells you whether `gh` is installed and whether you are logged in.
2. If it is missing or you are logged out, click **Set up**. A terminal opens, installs GitHub CLI if needed, and starts GitHub login (`gh auth login`). Follow the prompts (browser login is fine).
3. Back in the app, click **Check** again, then **Run CI**. The app detects your fork from the `origin` remote and starts `.github/workflows/linux-installer.yml` on `main`, logging the Actions URL.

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

- Every route in the GUI now requires **≥ 100 GB free** in the cache/download location before building. This is a deliberate safety gate: older 40/50/58 GB estimates were too tight once downloads, extracted trees, intermediate images, and the final USB image are counted.
- Full macOS 27.3 userland/root path: the GUI enforces the same **≥ 100 GB** gate. The pipeline driver deletes intermediates (and can use `TREE=/dev/shm/tree273` when `/dev/shm` has ~32 GB), but the app does not start setup below 100 GB free.
- On a machine with less than 100 GB free, the GUI blocks the build with a clear error instead of failing halfway through downloads/extraction.

## min50gb driver

`tools/m27/r273/pipeline/min50gb.sh [no-tahoe|tahoe]` (default: no-tahoe) builds the macOS 27.3 APFS container (step 81 output) with aggressive deletions; it requires 100 GB free to start, deletes intermediates, and skips step 82 (the qcow2 target). Caveats: unverified; the no-tahoe mode is a best-effort bypass of the preflight Tahoe check (the root may still contain a few Tahoe stand-ins; a fully Tahoe-free root needs the Mac-side m27aot conversions in `tools/m27/r273/NO_TAHOE.md`).
