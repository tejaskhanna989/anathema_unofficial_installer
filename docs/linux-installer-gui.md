# Anathema USB Installer (GitHub CI based GUI)

`tools/anathema-linux-installer-gui.py` — a single-page GTK4/Libadwaita app. GitHub CI builds the installer, the app downloads it, then flashes your USB. Everything is driven from this one window.

Run:

```bash
python3 tools/anathema-linux-installer-gui.py
```

## How it works (one button)

1. **GitHub setup (automatic)** — On open the app checks the GitHub CLI (`gh`) and your login. If `gh` is missing or you are logged out, the single GitHub button becomes **Set up GitHub**: it opens a terminal that installs `gh` (apt/dnf/pacman/zypper when available), runs `gh auth login`, and verifies with `gh auth status`. No commands to memorise.
2. **Repo selector** — “Choose GitHub repository (OWNER/REPO)” defaults to your clone’s `origin` fork and can be edited to any fork that contains `.github/workflows/linux-installer.yml`.
3. **Build on GitHub & download** — starts the workflow on the chosen repo, waits for it on GitHub, downloads the `linux-installer` artifact into `~/.cache/anathema/github-installer/`, and uses the downloaded `anathema-xboot.efi` + `anathema-linux-install` CLI.
4. **Flash USB** — pick a USB drive (a single usable drive is auto-selected), keep **Dry run** on for a first test, and click the big button. A real write requires dry-run off, typing the disk name, and root/sudo.

The big button does the rest in one click: it uses an already-downloaded EFI if present, otherwise a locally built EFI (building it with cargo if missing) — GitHub CI is only a way to fetch prebuilt binaries, never the place where the heavy work happens. GitHub-hosted runners have small disks and cannot download Apple files or run the ~75–100 GB pipeline; all heavy work (KDK download, image build, flashing, and the full APFS pipeline) runs locally on your PC.

## Requirements

- Linux x86_64, Python 3 with GTK4 + Libadwaita (`python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` on Debian/Ubuntu, `python-gobject gtk4 libadwaita` on Arch)
- Git + Rust/Cargo only if you want the local-build fallback; the normal path uses the CI-downloaded CLI
- Internet for GitHub login/CI and for the local pinned-KDK download during the build step
- **Files folder setting (top of the app)** — choose where downloads and builds are kept (default `~/.cache/anathema`). The CI artifact (`github-installer/`), the KDK cache, and the built `anathema-usb-installer.img` all live there; the free-space check runs against that folder’s disk.
- **40 GB free** on the files-folder disk for the KDK download/extraction + image
- A **16 GB+ USB drive** for flashing (it will be erased on a real write)

## Honest limits

- CI never downloads Apple files and never builds a macOS APFS root image. The pinned Apple KDK (26C5056a, ~1.3 GB) is downloaded **locally** by the CLI during the build step.
- This app flashes the Anathema boot-files installer (UEFI loader + macOS 27 kernel collection). A full macOS 27 userland/APFS root still needs the pipeline in `tools/m27/r273/pipeline/` and the Apple installer inputs (see `docs/m27-linux.md`).
- The chosen GitHub repo must contain `.github/workflows/linux-installer.yml` on its default branch.

## Automatic 17-step flow (big button)

Clicking **Start automatic setup** runs, in order: 1) choose working directory (app only works inside it) → 2) permission to fetch `InstallAssistant.pkg` (~19 GB) from Apple CDN → 3) unpack only `SharedSupport.dmg` → 4) delete the `.pkg` → 5) permission to build the loader locally (pkexec if needed) → 6) delete leftover cache → 7) USB choice (unmount if mounted; type disk name twice to confirm) → 8) free-space check (> 41 GB) → 9) build the ~39 GB userland locally via the pipeline → 10) flash pendrive → 11) clean junk on USB + local → 12) QEMU boot check → 13) Done popup, or failure popup with **Retry / Cancel**. The GitHub button remains a separate way to fetch a prebuilt installer bundle from CI.
