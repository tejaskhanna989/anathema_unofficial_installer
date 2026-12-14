#!/usr/bin/env python3
"""Anathema USB Installer — GitHub CI based, all-in-one GUI.

One page, one job:
  1. Set up GitHub CLI (gh) if needed (automatic check on open).
  2. Choose the GitHub repository (OWNER/REPO, auto-detected from origin).
  3. GitHub CI builds the installer bundle; the app waits, downloads it,
     and uses the downloaded EFI loader + CLI.
  4. Pick a USB drive, click the one big button, and the app builds the
     boot image (downloading the pinned Apple KDK locally) and flashes
     the selected USB (dry-run by default).

Apple macOS files are never downloaded by CI; the KDK download happens
locally on this PC during the build step.
"""
import gi, os, subprocess, sys, threading, queue, shutil, signal, re, json
from pathlib import Path
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib, Gio, Gdk

try:
    Adw.init()
except Exception:
    pass

REPO = Path(__file__).resolve().parents[1]
LOGO = REPO / 'tools' / 'assets' / 'anathema-logo.png'
CACHE = Path.home() / '.cache' / 'anathema'
MIN_FREE_GB = 40
MIN_USB_GB = 16
APP_ID = 'org.anathema.Installer'
WORKFLOW = 'linux-installer.yml'

def human(n):
    n = float(n)
    for u in ['B', 'KB', 'MB', 'GB', 'TB']:
        if n < 1024 or u == 'TB':
            return f"{n:.1f} {u}"
        n /= 1024

def disk_free(path):
    p = Path(path)
    p = p if p.exists() else p.parent
    st = os.statvfs(p)
    return st.f_bavail * st.f_frsize

def list_disks():
    out = []
    base = Path('/sys/block')
    if not base.exists():
        return out
    for d in sorted(base.iterdir()):
        name = d.name
        ok = (name.startswith('sd') and len(name) == 3) or \
             (name.startswith('mmcblk') and 'p' not in name) or \
             (name.startswith('nvme') and 'p' not in name)
        if not ok:
            continue
        rem = (d / 'removable').read_text().strip() == '1' if (d / 'removable').exists() else False
        tran = (d / 'device' / 'transport').read_text().strip() if (d / 'device' / 'transport').exists() else ('mmc' if name.startswith('mmcblk') else '')
        if not rem and tran not in ('usb', 'mmc'):
            continue
        model = (d / 'device' / 'model').read_text().strip() if (d / 'device' / 'model').exists() else 'USB Disk'
        size = int((d / 'size').read_text().strip()) * 512 if (d / 'size').exists() else 0
        mounts = []
        for line in Path('/proc/mounts').read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].startswith(f'/dev/{name}'):
                mounts.append(parts[1])
        out.append({'name': name, 'path': f'/dev/{name}', 'model': model, 'size': size, 'tran': tran, 'rem': rem, 'mounts': mounts})
    return out

def shlex_quote(s):
    if not s:
        return "''"
    if all(c.isalnum() or c in '._@%+=:,/-' for c in s):
        return s
    return "'" + s.replace("'", "'\"\"'\"'") + "'"

def logo_picture(width=144, height=144):
    if LOGO.exists():
        try:
            pic = Gtk.Picture.new_for_filename(str(LOGO))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_size_request(width, height)
            return pic
        except Exception:
            pass
    img = Gtk.Image.new_from_icon_name('system-software-install-symbolic')
    img.set_pixel_size(min(width, height))
    return img


class InstallerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title('Anathema USB Installer')
        self.set_default_size(980, 860)
        self.proc = None
        self.queue = queue.Queue()
        self.disks = []
        self.github_status = 'unknown'  # unknown | checking | missing | logged_out | logged_in
        self.pending_flash = False
        self.efi_path = None
        self.cli_path = None

        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)
        tv = Adw.ToolbarView()
        self.toast.set_child(tv)
        hb = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        try:
            img = Gtk.Image.new_from_file(str(LOGO))
            img.set_pixel_size(24)
            title_box.append(img)
        except Exception:
            pass
        title_box.append(Gtk.Label(label='Anathema USB Installer'))
        hb.set_title_widget(title_box)
        hb.add_css_class('flat')
        tv.add_top_bar(hb)

        sc = Gtk.ScrolledWindow(vexpand=True)
        clamp = Adw.Clamp(maximum_size=760)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                      margin_top=24, margin_bottom=24, margin_start=18, margin_end=18)
        clamp.set_child(box)
        sc.set_child(clamp)
        tv.set_content(sc)

        logo = logo_picture(144, 144)
        logo.set_halign(Gtk.Align.CENTER)
        box.append(logo)
        h = Gtk.Label(label='Anathema USB Installer')
        h.add_css_class('title-1')
        h.set_halign(Gtk.Align.CENTER)
        box.append(h)
        sub = Gtk.Label(label='One button: gets the installer (local or GitHub), then flashes your USB.', wrap=True, justify=Gtk.Justification.CENTER)
        sub.add_css_class('dim-label')
        sub.set_halign(Gtk.Align.CENTER)
        box.append(sub)

        # --- GitHub ---
        g = Adw.PreferencesGroup(title='1 · GitHub')
        self.repo_row = Adw.EntryRow(title='Choose GitHub repository (OWNER/REPO)')
        detected = self.detect_github_repo()
        self.repo_row.set_text(detected or 'OWNER/REPO')
        g.add(self.repo_row)
        self.github_row = Adw.ActionRow(title='GitHub setup', subtitle='Checking GitHub login…')
        self.github_button = Gtk.Button(label='Set up GitHub', valign=Gtk.Align.CENTER)
        self.github_button.add_css_class('suggested-action')
        self.github_button.connect('clicked', lambda *_: self.github_primary())
        self.github_row.add_suffix(self.github_button)
        self.github_row.set_activatable_widget(self.github_button)
        g.add(self.github_row)
        box.append(g)

        # --- USB ---
        g = Adw.PreferencesGroup(title='2 · Choose USB drive')
        self.disk_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.disk_list.add_css_class('boxed-list')
        g.add(self.disk_list)
        box.append(g)
        ref = Gtk.Button(label='Refresh drives', halign=Gtk.Align.START)
        ref.connect('clicked', lambda *_: self.refresh_disks())
        box.append(ref)

        # --- Flash ---
        g = Adw.PreferencesGroup(title='3 · Flash USB')
        self.dry_row = Adw.SwitchRow(title='Dry run (recommended first time)', subtitle='Builds everything but does not erase the USB. Turn off only when ready to write for real.')
        self.dry_row.set_active(True)
        g.add(self.dry_row)
        self.confirm_row = Adw.EntryRow(title='For a real write, type USB disk name (example: sdb)')
        g.add(self.confirm_row)
        box.append(g)
        self.start = Gtk.Button(label='Build on GitHub, download, and flash USB')
        self.start.add_css_class('suggested-action')
        self.start.add_css_class('pill')
        self.start.set_halign(Gtk.Align.CENTER)
        self.start.connect('clicked', lambda *_: self.start_all())
        box.append(self.start)
        self.prog = Gtk.ProgressBar(show_text=True)
        self.prog.set_text('Ready')
        box.append(self.prog)
        note = Gtk.Label(label='CI never downloads Apple files. The pinned Apple KDK is downloaded locally during the build.', wrap=True)
        note.add_css_class('dim-label')
        note.set_halign(Gtk.Align.CENTER)
        box.append(note)

        # --- Log (always visible) ---
        g = Adw.PreferencesGroup(title='Log')
        self.logbuf = Gtk.TextBuffer()
        tvw = Gtk.TextView(buffer=self.logbuf, editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        sw = Gtk.ScrolledWindow(min_content_height=220)
        sw.set_child(tvw)
        g.add(sw)
        box.append(g)

        self.refresh_disks()
        found = self.downloaded_efi()
        if found:
            self.efi_path = str(found)
            self.log(f'Installer already downloaded from GitHub CI: {found}')
        self.check_github()
        GLib.timeout_add(200, self.poll)

    # ---------- helpers ----------

    def log(self, msg):
        end = self.logbuf.get_end_iter()
        self.logbuf.insert(end, str(msg) + '\n')

    def toastm(self, msg):
        self.toast.add_toast(Adw.Toast.new(str(msg)))

    def open_terminal_command(self, cmd, intro):
        self.log(intro)
        self.log(cmd)
        term = shutil.which('x-terminal-emulator') or shutil.which('gnome-terminal') or shutil.which('konsole') or shutil.which('xfce4-terminal') or shutil.which('xterm')
        if not term:
            self.toastm('No terminal found. Run the commands shown in the log manually.')
            return False
        if 'gnome-terminal' in term:
            subprocess.Popen([term, '--', 'bash', '-lc', cmd])
        else:
            subprocess.Popen([term, '-e', 'bash', '-lc', cmd])
        return True

    def detect_github_repo(self):
        try:
            r = subprocess.run(['git', '-C', str(REPO), 'remote', 'get-url', 'origin'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
            url = (r.stdout or '').strip()
            m = re.search(r'github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?$', url)
            if m:
                return f"{m.group(1)}/{m.group(2)}"
        except Exception:
            pass
        return None

    def chosen_repo(self):
        txt = self.repo_row.get_text().strip()
        if txt and txt != 'OWNER/REPO' and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', txt):
            return txt
        return self.detect_github_repo()

    def downloaded_efi(self):
        dest = CACHE / 'github-installer'
        if not dest.exists():
            return None
        found = sorted(dest.rglob('BOOTX64.EFI')) or sorted(dest.rglob('anathema-xboot.efi'))
        return found[0] if found else None

    def local_efi(self):
        p = REPO / 'target/x86_64-unknown-uefi/release/anathema-xboot.efi'
        return str(p) if p.exists() else None

    def downloaded_cli(self):
        dest = CACHE / 'github-installer'
        if dest.exists():
            found = sorted(dest.rglob('anathema-linux-install'))
            if found:
                return str(found[0])
        p = REPO / 'target/release/anathema-linux-install'
        if p.exists():
            return str(p)
        return shutil.which('anathema-linux-install')

    # ---------- GitHub setup ----------

    def update_github_ui(self, detail=''):
        if self.github_status == 'checking':
            text = 'Checking GitHub login…'
            self.github_button.set_label('Checking…')
            self.github_button.set_sensitive(False)
        elif self.github_status == 'missing':
            text = 'GitHub CLI is not installed. Click the button and follow the terminal.'
            self.github_button.set_label('Set up GitHub')
            self.github_button.set_sensitive(True)
        elif self.github_status == 'logged_out':
            text = 'GitHub CLI is installed, but you are not logged in.'
            self.github_button.set_label('Set up GitHub')
            self.github_button.set_sensitive(True)
        elif self.github_status == 'logged_in':
            text = 'GitHub is logged in.'
            self.github_button.set_label('Build on GitHub & download')
            self.github_button.set_sensitive(True)
        else:
            text = 'Checking GitHub login…'
            self.github_button.set_label('Set up GitHub')
            self.github_button.set_sensitive(True)
        if detail:
            text = text + ' ' + detail
        self.github_row.set_subtitle(text)

    def check_github(self):
        if self.github_status == 'checking':
            return
        self.github_status = 'checking'
        self.update_github_ui()

        def work():
            gh = shutil.which('gh')
            if not gh:
                self.queue.put(('github', 'missing', ''))
                return
            try:
                r = subprocess.run([gh, 'auth', 'status'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15)
                detail = ''
                for line in (r.stdout or '').splitlines():
                    if 'Logged in to' in line:
                        detail = line.strip()
                        break
                status = 'logged_in' if r.returncode == 0 else 'logged_out'
                self.queue.put(('github', status, detail))
            except Exception as e:
                self.queue.put(('github', 'logged_out', f'Check failed: {e}'))

        threading.Thread(target=work, daemon=True).start()

    def setup_github(self):
        gh = shutil.which('gh')
        parts = ["echo 'GitHub setup: follow the prompts in this terminal.'"]
        if not gh:
            if shutil.which('apt-get'):
                parts.append('sudo apt-get update && sudo apt-get install -y gh')
            elif shutil.which('dnf'):
                parts.append('sudo dnf install -y gh')
            elif shutil.which('pacman'):
                parts.append('sudo pacman -S --needed gh')
            elif shutil.which('zypper'):
                parts.append('sudo zypper install -y gh')
            else:
                parts.append("echo 'Install GitHub CLI from https://cli.github.com/ for your distribution, then run: gh auth login'")
        parts.append('gh auth login')
        parts.append('gh auth status')
        parts.append('bash')
        cmd = ' && '.join(parts)
        if self.open_terminal_command(cmd, 'Opening terminal to set up GitHub CLI (gh) and log in:'):
            self.toastm('In the terminal: install if asked, then log in to GitHub.')
            self.log('After login finishes, this app continues automatically if you pressed the big button.')

    def github_primary(self):
        # One GitHub button: set up when needed, otherwise build+download.
        if self.github_status == 'checking':
            return
        if self.github_status == 'logged_in':
            self.run_ci_and_download()
        elif self.github_status in ('missing', 'logged_out'):
            self.setup_github()
        else:
            self.check_github()

    def run_ci_and_download(self):
        if self.github_status != 'logged_in':
            self.pending_flash = True
            self.toastm('GitHub is not logged in yet. Click “Set up GitHub”.')
            self.setup_github()
            return
        repo = self.chosen_repo()
        if not repo:
            self.toastm('Choose a GitHub repository as OWNER/REPO above.')
            self.log('Tip: fork this repo on GitHub first, then clone it — the origin is auto-detected.')
            return
        existing = self.downloaded_efi()
        if existing:
            self.efi_path = str(existing)
            self.log(f'Installer already downloaded from GitHub CI: {existing}')
            self.queue.put(('github_efi', str(existing)))
            return
        gh = shutil.which('gh') or 'gh'
        cmd = [gh, 'workflow', 'run', WORKFLOW, '--ref', 'main', '--repo', repo]
        self.log('Building on GitHub CI: ' + ' '.join(cmd))
        self.prog.set_fraction(0.1)
        self.prog.set_text('Building on GitHub CI…')

        def stream(args):
            p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            out = []
            for line in p.stdout:
                out.append(line.rstrip('\n'))
                self.queue.put(('log', line.rstrip('\n')))
            return p.wait(), '\n'.join(out)

        def work():
            try:
                rc, out = stream(cmd)
                self.queue.put(('log', f'GitHub Actions: https://github.com/{repo}/actions/workflows/{WORKFLOW}'))
                if rc != 0:
                    hint = 'Make sure linux-installer.yml exists on the default branch (main) of the chosen repo.'
                    self.queue.put(('log', hint))
                    self.queue.put(('toast', 'CI did not start. See the log below.'))
                    return
                m = re.search(r'actions/runs/(\d+)', out)
                run_id = m.group(1) if m else None
                if not run_id:
                    r = subprocess.run([gh, 'run', 'list', '--workflow', WORKFLOW, '--repo', repo, '--limit', '1', '--json', 'databaseId'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
                    try:
                        run_id = str(json.loads(r.stdout or '[]')[0]['databaseId'])
                    except Exception:
                        run_id = None
                if not run_id:
                    self.queue.put(('toast', 'CI started. Open GitHub Actions to watch it.'))
                    return
                self.queue.put(('log', f'CI run {run_id} started — waiting for GitHub to finish…'))
                rc2, _ = stream([gh, 'run', 'watch', run_id, '--repo', repo, '--exit-status'])
                if rc2 != 0:
                    self.queue.put(('log', f'CI run {run_id} did not succeed (exit {rc2}).'))
                    self.queue.put(('toast', 'CI did not succeed. See GitHub Actions.'))
                    return
                dest = CACHE / 'github-installer'
                dest.mkdir(parents=True, exist_ok=True)
                self.queue.put(('log', f'CI succeeded — downloading installer to {dest}…'))
                rc3, _ = stream([gh, 'run', 'download', run_id, '--repo', repo, '--name', 'linux-installer', '--dir', str(dest)])
                if rc3 != 0:
                    self.queue.put(('log', f'Artifact download failed (exit {rc3}).'))
                    self.queue.put(('toast', 'CI passed, but download failed. See log.'))
                    return
                efis = sorted(dest.rglob('BOOTX64.EFI')) or sorted(dest.rglob('anathema-xboot.efi'))
                if efis:
                    self.queue.put(('github_efi', str(efis[0])))
                else:
                    self.queue.put(('log', f'Downloaded to {dest}, but no EFI loader was found in it.'))
                    self.queue.put(('toast', 'Downloaded artifact has no EFI loader. See log.'))
            except Exception as e:
                self.queue.put(('log', f'Error in GitHub CI flow: {e}'))
                self.queue.put(('toast', f'GitHub flow failed: {e}'))

        threading.Thread(target=work, daemon=True).start()

    # ---------- USB ----------

    def refresh_disks(self):
        while True:
            row = self.disk_list.get_row_at_index(0)
            if row is None:
                break
            self.disk_list.remove(row)
        self.disks = list_disks()
        if not self.disks:
            row = Adw.ActionRow(title='No USB drive detected', subtitle='Plug in a 16 GB+ USB drive, then click Refresh.')
            row.add_prefix(Gtk.Image.new_from_icon_name('media-removable-symbolic'))
            self.disk_list.append(row)
            return
        for d in self.disks:
            sub = f"{d['path']} • {human(d['size'])} • {d['model']}"
            if d['mounts']:
                sub += f" • mounted: {', '.join(d['mounts'])}"
            row = Adw.ActionRow(title=f"USB drive ({d['name']})", subtitle=sub)
            row.add_prefix(Gtk.Image.new_from_icon_name('media-removable-symbolic'))
            self.disk_list.append(row)
        # Auto-select the only usable USB.
        usable = [d for d in self.disks if not d['mounts']]
        if len(usable) == 1:
            self.disk_list.select_row(self.disk_list.get_row_at_index(self.disks.index(usable[0])))
            self.log(f'USB auto-selected: {usable[0]["path"]} ({usable[0]["name"]})')
        elif self.disks:
            self.disk_list.select_row(self.disk_list.get_row_at_index(0))

    def selected_usb(self):
        row = self.disk_list.get_selected_row()
        if not row:
            return None
        idx = row.get_index()
        if idx < 0 or idx >= len(self.disks):
            return None
        return self.disks[idx]

    # ---------- one-button flow ----------

    def start_all(self):
        if self.proc:
            return
        if self.github_status != 'logged_in':
            self.pending_flash = True
            self.toastm('First set up GitHub (button above), then this continues automatically.')
            if self.github_status in ('missing', 'logged_out'):
                self.setup_github()
            else:
                self.check_github()
            return
        if not self.chosen_repo():
            self.toastm('Choose a GitHub repository as OWNER/REPO above.')
            return
        free = disk_free(CACHE)
        if free < MIN_FREE_GB * 1024 ** 3:
            self.toastm(f'Need {MIN_FREE_GB} GB free space (have {human(free)}).')
            self.log(f'Setup blocked: need {MIN_FREE_GB} GB free, have {human(free)}.')
            return
        efi = self.downloaded_efi() or self.local_efi()
        if efi:
            self.log(f'Using EFI loader: {efi}')
            self.flash_with_efi(str(efi))
            return
        # No EFI anywhere yet: build it locally (fast, no CI wait). CI is
        # only a way to fetch prebuilt binaries on machines without Rust.
        self.pending_flash = True
        self.log('No EFI loader found — building it locally with cargo (no CI wait)…')
        self.prog.set_fraction(0.1)
        self.prog.set_text('Building EFI loader locally…')
        def work():
            try:
                p = subprocess.Popen(['cargo', 'build', '--locked', '--release', '-p', 'anathema-xboot', '--target', 'x86_64-unknown-uefi'], cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                for line in p.stdout:
                    self.queue.put(('log', line.rstrip('\n')))
                rc = p.wait()
                self.queue.put(('log', f'EFI build exit {rc}'))
                self.queue.put(('local_efi_ready',))
            except Exception as e:
                self.queue.put(('log', f'EFI build failed: {e}'))
                self.queue.put(('toast', f'Could not build EFI loader: {e}'))
        threading.Thread(target=work, daemon=True).start()

    def flash_with_efi(self, efi):
        if self.proc:
            return
        self.refresh_disks()
        d = self.selected_usb()
        if not d:
            self.toastm('Plug in a USB drive (16 GB+), then click the big button again.')
            self.log('No USB selected. Plug one in and click the big button again.')
            return
        if d['mounts']:
            self.toastm('Unmount the USB drive first.')
            self.log(f'USB {d["path"]} is mounted at {", ".join(d["mounts"])} — unmount it first.')
            return
        if d['size'] < MIN_USB_GB * 1024 ** 3:
            self.log(f'Warning: {d["path"]} is smaller than {MIN_USB_GB} GB.')
        dry = self.dry_row.get_active()
        if not dry:
            conf = self.confirm_row.get_text().strip()
            if conf != d['name']:
                self.toastm(f'For a real write, type {d["name"]} in the confirm box.')
                return
            if os.geteuid() != 0:
                self.toastm('Writing USB requires root. Run this app with sudo for a real write.')
                self.log('Real write needs root: run with sudo, or keep Dry run on for a test.')
                return
        cli = self.downloaded_cli()
        exe = [cli] if cli else ['cargo', 'run', '-q', '-p', 'anathema-setup', '--bin', 'anathema-linux-install', '--']
        CACHE.mkdir(parents=True, exist_ok=True)
        image = str(CACHE / 'anathema-usb-installer.img')
        build = exe + ['--efi', efi, '--out', image, '--cache', str(CACHE), '--setup-boot', '--mode', 'gpt']
        write = exe + ['--image', image, '--device', d['path'], '--yes-i-know', d['name']]
        if dry:
            write.append('--dry-run')
        self.logbuf.set_text('')
        self.log('> ' + ' '.join(shlex_quote(x) for x in build))
        self.log('> ' + ' '.join(shlex_quote(x) for x in write))
        self.prog.set_fraction(0.05)
        self.prog.set_text('Creating installer image…')
        self.start.set_sensitive(False)
        threading.Thread(target=self.run_all, args=(build, write, image), daemon=True).start()

    def run_one(self, cmd):
        p = subprocess.Popen(cmd, cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, preexec_fn=os.setsid)
        self.proc = p
        for line in p.stdout:
            self.queue.put(('log', line.rstrip('\n')))
        return p.wait()

    def run_all(self, build, write, image):
        try:
            rc = self.run_one(build)
            if rc == 0:
                self.queue.put(('log', '--- Image ready. Flashing USB ---'))
                rc = self.run_one(write)
            self.queue.put(('done', rc, image))
        except Exception as e:
            self.queue.put(('log', f'Error: {e}'))
            self.queue.put(('done', 1, image))

    # ---------- polling ----------

    def poll(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == 'log':
                    msg = item[1]
                    self.log(msg)
                    m = re.search(r'(\d+(?:\.\d+)?)%', msg)
                    if m:
                        frac = max(0.05, min(0.99, float(m.group(1)) / 100.0))
                        self.prog.set_fraction(frac)
                        self.prog.set_text(f"{float(m.group(1)):.0f}%")
                    low = msg.lower()
                    if any(k in low for k in ('ci run', 'downloading installer', 'not found', '404', 'installer already downloaded')):
                        self.github_row.set_subtitle(msg)
                elif item[0] == 'github':
                    self.github_status = item[1]
                    self.update_github_ui(item[2] if len(item) > 2 else '')
                    if self.github_status == 'logged_in':
                        self.toastm('GitHub is logged in.')
                        if self.pending_flash:
                            self.pending_flash = False
                            self.start_all()
                elif item[0] == 'local_efi_ready':
                    efi = self.local_efi()
                    if efi and self.pending_flash:
                        self.pending_flash = False
                        self.flash_with_efi(efi)
                elif item[0] == 'github_efi':
                    self.efi_path = item[1]
                    self.log(f'Using EFI loader downloaded from GitHub CI: {item[1]}')
                    self.prog.set_fraction(0.5)
                    self.prog.set_text('Installer downloaded — preparing USB…')
                    if self.pending_flash:
                        self.pending_flash = False
                        self.flash_with_efi(item[1])
                    else:
                        self.toastm('Installer downloaded from GitHub. Now click the big button to flash.')
                elif item[0] == 'toast':
                    self.toastm(item[1])
                elif item[0] == 'done':
                    rc, image = item[1], item[2]
                    self.proc = None
                    self.start.set_sensitive(True)
                    if rc == 0:
                        self.prog.set_fraction(1.0)
                        self.prog.set_text('Done — USB installer is ready')
                        self.toastm('Done. Safely eject the USB and boot from it (UEFI, Secure Boot off).')
                        self.log(f'Done. Image: {image}')
                    else:
                        self.prog.set_text(f'Failed (exit {rc})')
                        self.toastm('Failed. See the log above.')
                        self.log('Failed — common causes: no internet for KDK download, USB mounted/not selected, or missing sudo for a real write.')
        except queue.Empty:
            pass
        return True


class InstallerApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = InstallerWindow(self)
        win.present()


if __name__ == '__main__':
    raise SystemExit(InstallerApp().run([]))
