#!/usr/bin/env python3
"""Anathema Unofficial Linux Installer - GTK4/Libadwaita step-by-step installer GUI.

Pages: Welcome -> Options -> USB disk -> Install -> Done.

Layout language: a small logo lives in the header on every page; the Welcome
and Install pages also show a contained in-page logo above the heading, so the
heading, progress bar and live log are never pushed off-screen.
"""
import gi, os, subprocess, sys, threading, queue, shutil, signal, re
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
MIN_FREE_GB = 40   # boot-files-only safety gate (KDK download + extraction + image)
MIN_FULL_GB = 100   # full macOS userland path gate used by this app (pipeline peak ~75 GiB)
MIN_USB_GB = 16
APP_ID = 'org.anathema.Installer'
PAGES = ['Welcome', 'Options', 'USB disk', 'Install', 'Done']
IPSW_URL = ('https://updates.cdn-apple.com/2026FallSeed/f235859d-6f2c-4aed-91df-c5e8e15602fd/'
               'UniversalMac_27.3_26C5056a_Restore.ipsw')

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

def logo_picture(width=120, height=120):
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

def svg_picture(svg, width=-1, height=-1):
    try:
        data = GLib.Bytes.new(svg.encode('utf-8'))
        tex = Gdk.Texture.new_from_bytes(data)
        pic = Gtk.Picture.new_for_paintable(tex)
        pic.set_can_shrink(True)
        if width > 0:
            pic.set_size_request(width, height)
        return pic
    except Exception:
        img = Gtk.Image.new_from_icon_name('system-software-install-symbolic')
        img.set_pixel_size(96)
        return img

HERO_SVG = r'''<svg width="420" height="280" viewBox="0 0 420 280" xmlns="http://www.w3.org/2000/svg">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#7aa2ff"/><stop offset="100%" stop-color="#8ef0d0"/></linearGradient>
</defs>
<rect x="20" y="20" rx="28" ry="28" width="380" height="240" fill="url(#bg)" opacity="0.18"/>
<circle cx="320" cy="90" r="70" fill="#7aa2ff" opacity="0.18"/>
<circle cx="110" cy="200" r="90" fill="#8ef0d0" opacity="0.18"/>
<rect x="90" y="58" rx="18" width="240" height="150" fill="#ffffff" opacity="0.95" stroke="#9ab4ff" stroke-width="2"/>
<rect x="90" y="58" rx="18" width="240" height="34" fill="#eef3ff"/>
<circle cx="112" cy="75" r="5" fill="#ff7a7a"/><circle cx="128" cy="75" r="5" fill="#ffd36e"/><circle cx="144" cy="75" r="5" fill="#7ee28c"/>
<rect x="120" y="115" rx="8" width="180" height="12" fill="#d6e2ff"/>
<rect x="120" y="138" rx="8" width="140" height="12" fill="#d6e2ff"/>
<rect x="120" y="168" rx="10" width="92" height="26" fill="#4f7cff"/>
<text x="166" y="185" font-family="Sans" font-size="12" fill="white" text-anchor="middle">Install</text>
<rect x="258" y="150" rx="12" width="84" height="96" fill="#ffffff" stroke="#8cb0ff" stroke-width="2"/>
<rect x="274" y="160" rx="4" width="52" height="18" fill="#dbe8ff"/>
<rect x="290" y="236" rx="3" width="20" height="8" fill="#8cb0ff"/>
<path d="M300 190 l0 28 m-10 -10 l10 10 l10 -10" stroke="#4f7cff" stroke-width="3" fill="none" stroke-linecap="round"/>
</svg>'''

USB_SVG = r'''<svg width="320" height="220" viewBox="0 0 320 220" xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="u" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#dce8ff"/></linearGradient></defs>
<rect x="120" y="28" rx="10" width="80" height="42" fill="#eef4ff" stroke="#99b6ff" stroke-width="2"/>
<rect x="138" y="38" width="12" height="12" rx="2" fill="#7fa2ff"/><rect x="170" y="38" width="12" height="12" rx="2" fill="#7fa2ff"/>
<rect x="92" y="66" rx="18" width="136" height="126" fill="url(#u)" stroke="#8eaef8" stroke-width="2"/>
<circle cx="160" cy="120" r="24" fill="#eaf1ff" stroke="#7ea5ff" stroke-width="2"/>
<path d="M160 108 l0 24 m-9 -9 l9 9 l9 -9" stroke="#4f7cff" stroke-width="3" fill="none" stroke-linecap="round"/>
<text x="160" y="172" font-family="Sans" font-size="13" fill="#47639b" text-anchor="middle">Anathema USB</text>
</svg>'''


class InstallerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title('Anathema Unofficial Linux Installer')
        self.set_default_size(1020, 800)
        self.proc = None
        self.queue = queue.Queue()
        self.disks = []
        self.selected_disk = None
        self.step = 0
        self.image_path = str(Path.home() / 'anathema-macos27-installer.img')
        self.animate_id = None
        self.github_status = 'unknown'  # unknown | checking | missing | logged_out | logged_in
        self.building = False
        self.pending_source = None  # None | 'github' | 'local' (set by the source popup)
        self.source_dialog = None
        self._setup_github_started = False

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
        title_box.append(Gtk.Label(label='Anathema Unofficial Linux Installer'))
        hb.set_title_widget(title_box)
        hb.add_css_class('flat')
        tv.add_top_bar(hb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        tv.set_content(root)

        # step dots
        self.progress_dots = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER, margin_top=8, margin_bottom=8)
        root.append(self.progress_dots)
        self.dot_labels = []
        for i, name in enumerate(PAGES):
            b = Gtk.Button(label=name)
            b.add_css_class('flat')
            b.connect('clicked', lambda button, idx=i: self.go_to(idx))
            self.dot_labels.append(b)
            self.progress_dots.append(b)

        # The logo is in-page (Welcome/Install) plus a small header mark on
        # every page. There is intentionally no global logo block above the
        # stack: it pushed page headings off-screen at large sizes.
        self.hero_logo = None
        self.install_logo = None
        self.logo_size = 180

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(300)
        self.stack.set_vexpand(True)
        root.append(self.stack)

        nav = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, margin_start=18, margin_end=18, margin_bottom=16, margin_top=8)
        self.nav_box = nav
        root.append(nav)
        self.back = Gtk.Button(label='Back')
        self.back.add_css_class('flat')
        self.back.connect('clicked', lambda *_: self.go(-1))
        self.next = Gtk.Button(label='Continue')
        self.next.add_css_class('suggested-action')
        self.next.connect('clicked', lambda *_: self.go(1))
        nav.append(self.back)
        nav.append(Gtk.Box(hexpand=True))
        nav.append(self.next)

        self.build_pages()
        self.refresh_disks()
        self.update_ui()
        self.check_github()  # automatic: no manual “Check” click needed
        GLib.timeout_add(300, lambda: (self.show_source_dialog(), False)[1])
        GLib.timeout_add(200, self.poll)
        GLib.timeout_add(200, self.logo_tick)

    # ---------- pages ----------

    def page(self):
        sc = Gtk.ScrolledWindow(vexpand=True)
        clamp = Adw.Clamp(maximum_size=760)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_top=32, margin_bottom=24, margin_start=18, margin_end=18,
                       valign=Gtk.Align.START)
        clamp.set_child(box)
        sc.set_child(clamp)
        return sc, box

    def heading(self, box, text):
        h = Gtk.Label(label=text)
        h.add_css_class('title-1')
        h.set_halign(Gtk.Align.CENTER)
        h.set_justify(Gtk.Justification.CENTER)
        box.append(h)

    def build_pages(self):
        # s0 Welcome (OOBE style: contained logo, heading, requirements, Continue)
        sc, box = self.page()
        box.set_spacing(10)
        self.hero_logo = logo_picture(144, 144)
        self.hero_logo.set_halign(Gtk.Align.CENTER)
        box.append(self.hero_logo)
        self.heading(box, 'Welcome to Anathema')
        sub = Gtk.Label(label='Create a macOS 27 Golden Gate USB installer.', wrap=True, justify=Gtk.Justification.CENTER)
        sub.add_css_class('dim-label')
        sub.set_halign(Gtk.Align.CENTER)
        box.append(sub)
        create = Gtk.Button(label='Create USB installer')
        create.add_css_class('suggested-action')
        create.add_css_class('pill')
        create.set_halign(Gtk.Align.CENTER)
        create.connect('clicked', lambda *_: self.show_source_dialog())
        box.append(create)
        g = Adw.PreferencesGroup(title='Before you start')
        for icon, title, desc in [
            ('drive-harddisk-usb-symbolic', '16 GB+ USB drive', 'Only needed when you write the installer to USB.'),
            ('folder-download-symbolic', 'Free space depends on the way', 'Boot files: 40 GB safety check. Full macOS userland: 100 GB required by this app.'),
            ('network-symbolic', 'Internet connection', 'Needed for the first Apple KDK download and optional GitHub setup.'),
        ]:
            row = Adw.ActionRow(title=title, subtitle=desc)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon))
            g.add(row)
        box.append(g)
        ghg = Adw.PreferencesGroup(title='GitHub way (optional)')
        self.repo_row = Adw.EntryRow(title='Choose GitHub repository (OWNER/REPO)')
        detected = self.detect_github_repo()
        self.repo_row.set_text(detected or 'OWNER/REPO')
        ghg.add(self.repo_row)
        self.github_row = Adw.ActionRow(title='GitHub', subtitle='Checking GitHub login…')
        self.github_button = Gtk.Button(label='Set up GitHub', valign=Gtk.Align.CENTER)
        self.github_button.add_css_class('suggested-action')
        self.github_button.connect('clicked', lambda *_: self.github_primary())
        self.github_row.add_suffix(self.github_button)
        self.github_row.set_activatable_widget(self.github_button)
        ghg.add(self.github_row)
        # aliases kept for existing callers/tests
        self.github_start_row = self.github_row
        self.github_ci_button = self.github_button
        self.github_start_ci_button = self.github_button
        box.append(ghg)
        self.stack.add_named(sc, 's0')

        # s1 Options
        sc, box = self.page()
        self.heading(box, 'Options')
        g = Adw.PreferencesGroup(title='Boot files')
        self.auto_row = Adw.SwitchRow(title='Download and build boot files automatically', subtitle='Recommended. Downloads pinned Apple KDK and builds xkernel + xkc.bin.')
        self.auto_row.set_active(True)
        g.add(self.auto_row)
        self.efi_row = Adw.EntryRow(title='Loader EFI path')
        self.efi_row.set_text(str(REPO / 'target/x86_64-unknown-uefi/release/anathema-xboot.efi'))
        g.add(self.efi_row)
        self.cache_row = Adw.EntryRow(title='Download/cache folder')
        self.cache_row.set_text(str(Path.home() / '.cache/anathema'))
        g.add(self.cache_row)
        b = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: self.pick_path(self.efi_row, 'Select EFI loader'))
        self.efi_row.add_suffix(b)
        b = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: self.pick_path(self.cache_row, 'Select cache folder'))
        self.cache_row.add_suffix(b)
        self.man_k_row = Adw.EntryRow(title='xkernel path (manual mode)')
        self.man_k_row.set_text('')
        self.man_k_row.set_sensitive(False)
        g.add(self.man_k_row)
        b = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: self.pick_path(self.man_k_row, 'Select xkernel'))
        self.man_k_row.add_suffix(b)
        self.man_x_row = Adw.EntryRow(title='xkc.bin path (manual mode)')
        self.man_x_row.set_text('')
        self.man_x_row.set_sensitive(False)
        g.add(self.man_x_row)
        b = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: self.pick_path(self.man_x_row, 'Select xkc.bin'))
        self.man_x_row.add_suffix(b)
        self.auto_row.connect('notify::active', lambda *_: (self.man_k_row.set_sensitive(not self.auto_row.get_active()), self.man_x_row.set_sensitive(not self.auto_row.get_active())))
        g2 = Adw.PreferencesGroup(title='macOS Userland / APFS (full installer)')
        self.userland_row = Adw.SwitchRow(title='Include macOS 27.3 APFS root image (full userland installer)', subtitle='Agree/provide: creates a full GPT installer image. Deny/skip: boot-loader stage only.')
        self.userland_row.set_active(False)
        g2.add(self.userland_row)
        self.apfs_row = Adw.EntryRow(title='macOS 27.3 APFS root image path')
        self.apfs_row.set_sensitive(False)
        g2.add(self.apfs_row)
        self.userland_row.connect('notify::active', lambda *_: self.apfs_row.set_sensitive(self.userland_row.get_active()))
        bapfs = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER)
        bapfs.connect('clicked', lambda *_: self.pick_path(self.apfs_row, 'Select APFS root image'))
        self.apfs_row.add_suffix(bapfs)
        r = Adw.ActionRow(title='Get macOS 27.3 files automatically', subtitle='One button: downloads the IPSW if needed, then extracts the macOS userland files. Building a bootable APFS root image still needs the pipeline; select that image above.')
        b = Gtk.Button(label='Get files', valign=Gtk.Align.CENTER)
        b.add_css_class('suggested-action')
        b.connect('clicked', lambda *_: self.get_macos_files_auto())
        r.add_suffix(b)
        r.set_activatable_widget(b)
        g2.add(r)
        box.append(g2)
        g3 = Adw.PreferencesGroup(title='Installer image')
        self.out_row = Adw.EntryRow(title='Output image')
        self.out_row.set_text(str(Path.home() / 'anathema-macos27-installer.img'))
        g3.add(self.out_row)
        self.full_row = Adw.SwitchRow(title='Create full GPT installer image', subtitle='Recommended. Includes EFI and optional APFS system partition.')
        self.full_row.set_active(True)
        g3.add(self.full_row)
        box.append(g3)
        self.stack.add_named(sc, 's1')

        # s2 USB disk
        sc, box = self.page()
        self.heading(box, 'Choose USB drive')
        pic = svg_picture(USB_SVG, 320, 220)
        pic.set_halign(Gtk.Align.CENTER)
        box.append(pic)
        g = Adw.PreferencesGroup(title='USB')
        self.write_row = Adw.SwitchRow(title='Write installer to USB after creating image', subtitle='This will erase the selected USB drive.')
        self.write_row.set_active(True)
        g.add(self.write_row)
        self.dry_row = Adw.SwitchRow(title='Dry run (do not erase yet)', subtitle='Turn this off only when you are ready to write for real.')
        self.dry_row.set_active(True)
        g.add(self.dry_row)
        box.append(g)
        g2 = Adw.PreferencesGroup(title='Available USB drives')
        self.disk_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.disk_list.add_css_class('boxed-list')
        g2.add(self.disk_list)
        box.append(g2)
        ref = Gtk.Button(label='Refresh drives', halign=Gtk.Align.START)
        ref.connect('clicked', lambda *_: self.refresh_disks())
        box.append(ref)
        g3 = Adw.PreferencesGroup(title='Confirmation')
        self.confirm_row = Adw.EntryRow(title='Type USB disk name to confirm (example: sdb)')
        g3.add(self.confirm_row)
        box.append(g3)
        self.stack.add_named(sc, 's2')

        # s3 Install
        sc, box = self.page()
        self.install_logo = logo_picture(144, 144)
        self.install_logo.set_halign(Gtk.Align.CENTER)
        box.append(self.install_logo)
        self.heading(box, 'Install macOS 27 Golden Gate')
        self.status = Gtk.Label(label='Ready to create your USB installer.', wrap=True)
        self.status.add_css_class('dim-label')
        box.append(self.status)
        self.prog = Gtk.ProgressBar(show_text=True)
        self.prog.set_text('Waiting')
        box.append(self.prog)
        row = Gtk.Box(spacing=8)
        self.start = Gtk.Button(label='Create USB installer')
        self.start.add_css_class('suggested-action')
        self.start.add_css_class('pill')
        self.start.connect('clicked', lambda *_: self.start_build())
        self.stop = Gtk.Button(label='Stop')
        self.stop.connect('clicked', lambda *_: self.stop_build())
        row.append(self.start)
        row.append(self.stop)
        box.append(row)
        g = Adw.PreferencesGroup(title='Details')
        self.logbuf = Gtk.TextBuffer()
        tvw = Gtk.TextView(buffer=self.logbuf, editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        sw = Gtk.ScrolledWindow(min_content_height=260)
        sw.set_child(tvw)
        g.add(sw)
        box.append(g)
        self.stack.add_named(sc, 's3')

        # s4 Done
        sc, box = self.page()
        done_logo = logo_picture(96, 96)
        done_logo.set_halign(Gtk.Align.CENTER)
        box.append(done_logo)
        self.done = Adw.StatusPage(title='Not started yet', description='Start setup to create your USB installer.')
        self.done.set_icon_name('emblem-synchronizing-symbolic')
        box.append(self.done)
        self.done_text = Gtk.Label(label='', wrap=True, xalign=0, selectable=True)
        self.done_text.add_css_class('dim-label')
        box.append(self.done_text)
        self.stack.add_named(sc, 's4')

    # ---------- helpers ----------

    def pick_path(self, entry, title):
        dlg = Gtk.FileDialog()
        def done(d, res):
            try:
                f = d.open_finish(res)
                if f and f.get_path():
                    entry.set_text(f.get_path())
            except Exception:
                pass
        dlg.open(self, None, done)

    def log(self, msg):
        end = self.logbuf.get_end_iter()
        self.logbuf.insert(end, str(msg) + '\n')

    def toastm(self, msg):
        self.toast.add_toast(Adw.Toast.new(str(msg)))

    def open_terminal(self):
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        lines = []
        lines.append("cd " + shlex_quote(str(REPO)) + " && echo " + shlex_quote("1) macOS 27.3 installer (SharedSupport.dmg):") + " && echo " + shlex_quote("python3 tools/m27/r273/pipeline/fetch_apple.py 26C5056a --dest " + cache))
        lines.append("echo " + shlex_quote("2) macOS 27.3 userland/APFS tools (paste Apple URL):") + " && echo " + shlex_quote("python3 tools/anathema-apfs-userland.py --url <APPLE_URL> --out " + cache + "/apfs-userland"))
        lines.append("echo " + shlex_quote("3) If SharedSupport.dmg is in the cache folder, extract macOS userland:") + " && echo " + shlex_quote("python3 tools/anathema-apfs-userland.py --dmg " + str(Path(cache) / 'SharedSupport.dmg') + " --out " + str(Path(cache) / 'macos-userland')))
        cmd = " && ".join(lines) + " && bash"
        self.log('Open terminal with commands:')
        self.log(cmd)
        term = shutil.which('x-terminal-emulator') or shutil.which('gnome-terminal') or shutil.which('konsole') or shutil.which('xfce4-terminal') or shutil.which('xterm')
        if not term:
            self.toastm('No terminal found. Run the commands manually.')
            return
        if 'gnome-terminal' in term:
            subprocess.Popen([term, '--', 'bash', '-lc', cmd])
        elif 'konsole' in term:
            subprocess.Popen([term, '-e', 'bash', '-lc', cmd])
        else:
            subprocess.Popen([term, '-e', 'bash', '-lc', cmd])

    def open_terminal2(self):
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        cmd = ("cd " + shlex_quote(str(REPO)) + " && echo 'Download macOS 27.3 installer (AGREE required):' && "
               "echo 'python3 tools/m27/r273/pipeline/fetch_apple.py 26C5056a --dest " + shlex_quote(cache) + "' && bash")
        self.log('Open terminal with command:')
        self.log(cmd)
        term = shutil.which('x-terminal-emulator') or shutil.which('gnome-terminal') or shutil.which('konsole') or shutil.which('xfce4-terminal') or shutil.which('xterm')
        if not term:
            self.toastm('No terminal found. Run the command manually.')
            return
        if 'gnome-terminal' in term:
            subprocess.Popen([term, '--', 'bash', '-lc', cmd])
        else:
            subprocess.Popen([term, '-e', 'bash', '-lc', cmd])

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

    def update_github_ui(self, detail=''):
        if self.github_status == 'checking':
            text = 'Checking GitHub CLI…'
        elif self.github_status == 'missing':
            text = 'GitHub CLI is not installed. Click “Set up GitHub” and follow the terminal.'
        elif self.github_status == 'logged_out':
            text = 'GitHub CLI is installed, but you are not logged in. Click “Set up GitHub”.'
        elif self.github_status == 'logged_in':
            text = 'GitHub is logged in. You can run the Linux installer CI.'
        else:
            text = 'Not checked yet. Use this to run the installer CI on your own GitHub fork.'
        if detail:
            text = text + ' ' + detail
        self.github_row.set_subtitle(text)
        if self.github_status == 'checking':
            self.github_button.set_label('Checking…')
            self.github_button.set_sensitive(False)
        elif self.github_status == 'logged_in':
            self.github_button.set_label('Run installer CI')
            self.github_button.set_sensitive(True)
        else:
            self.github_button.set_label('Set up GitHub')
            self.github_button.set_sensitive(True)

    def github_primary(self):
        # One button for the whole GitHub way: check is automatic on open.
        if self.github_status == 'checking':
            return
        if self.github_status == 'logged_in':
            self.run_github_ci()
        elif self.github_status in ('missing', 'logged_out'):
            self.setup_github()
        else:
            self.check_github()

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
                out = (r.stdout or '').strip()
                detail = ''
                for line in out.splitlines():
                    if 'Logged in to' in line or 'account' in line.lower():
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
            self.log('After login finishes, return here — the button becomes “Run installer CI” automatically.')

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

    def run_github_ci(self):
        if self.github_status != 'logged_in':
            self.toastm('GitHub is not logged in yet. Click “Set up GitHub”.')
            self.check_github()
            return
        repo = None
        repo_text = ''
        if getattr(self, 'repo_row', None) is not None:
            repo_text = self.repo_row.get_text().strip()
        if repo_text and repo_text != 'OWNER/REPO' and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo_text):
            repo = repo_text
        if not repo:
            repo = self.detect_github_repo()
        # Already downloaded from a previous CI run? Reuse it instead of
        # starting another ~7 minute CI run.
        cache0 = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        existing = []
        if (Path(cache0) / 'github-installer').exists():
            existing = sorted((Path(cache0) / 'github-installer').rglob('BOOTX64.EFI')) or sorted((Path(cache0) / 'github-installer').rglob('anathema-xboot.efi'))
        if existing:
            self.efi_row.set_text(str(existing[0]))
            self.log(f'Installer already downloaded from GitHub CI: {existing[0]}')
            self.queue.put(('github_efi', str(existing[0])))
            self.toastm('CI installer already downloaded. Now choose USB and flash.')
            return
        if not repo:
            self.toastm('Could not detect your GitHub fork from git remote “origin”.')
            self.log('Run this from your fork clone: gh workflow run linux-installer.yml --ref main')
            self.log('Then watch it at: https://github.com/<OWNER>/<REPO>/actions/workflows/linux-installer.yml')
            return
        gh = shutil.which('gh') or 'gh'
        cmd = [gh, 'workflow', 'run', 'linux-installer.yml', '--ref', 'main', '--repo', repo]
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        self.log('Starting Linux installer CI on GitHub: ' + ' '.join(cmd))
        self.toastm('Starting CI on GitHub…')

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
                self.queue.put(('log', f'GitHub Actions: https://github.com/{repo}/actions/workflows/linux-installer.yml'))
                if rc != 0:
                    self.queue.put(('toast', f'CI command failed (exit {rc}). See the Install page log.'))
                    return
                m = re.search(r'actions/runs/(\d+)', out)
                run_id = m.group(1) if m else None
                if not run_id:
                    import json as _json
                    r = subprocess.run([gh, 'run', 'list', '--workflow', 'linux-installer.yml', '--repo', repo, '--limit', '1', '--json', 'databaseId'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
                    try:
                        run_id = str(_json.loads(r.stdout or '[]')[0]['databaseId'])
                    except Exception:
                        run_id = None
                if not run_id:
                    self.queue.put(('toast', 'CI started. Open GitHub Actions to watch it, then download the artifact.'))
                    return
                self.queue.put(('log', f'CI run {run_id} started on GitHub — waiting for it to finish…'))
                rc2, _ = stream([gh, 'run', 'watch', run_id, '--repo', repo, '--exit-status'])
                if rc2 != 0:
                    self.queue.put(('log', f'CI run {run_id} did not succeed (exit {rc2}).'))
                    self.queue.put(('toast', 'CI did not succeed. See GitHub Actions.'))
                    return
                dest = Path(cache) / 'github-installer'
                dest.mkdir(parents=True, exist_ok=True)
                self.queue.put(('log', f'CI succeeded — downloading installer artifact to {dest}…'))
                rc3, _ = stream([gh, 'run', 'download', run_id, '--repo', repo, '--name', 'linux-installer', '--dir', str(dest)])
                if rc3 != 0:
                    self.queue.put(('log', f'Artifact download failed (exit {rc3}).'))
                    self.queue.put(('toast', 'CI passed, but artifact download failed. See log.'))
                    return
                efis = sorted(dest.rglob('BOOTX64.EFI')) or sorted(dest.rglob('anathema-xboot.efi'))
                if efis:
                    self.queue.put(('github_efi', str(efis[0])))
                    self.queue.put(('log', f'Installer downloaded from GitHub. EFI loader: {efis[0]}'))
                    self.queue.put(('toast', 'CI installer downloaded from GitHub. Now choose USB and flash.'))
                else:
                    self.queue.put(('log', f'Downloaded artifact to {dest}, but no BOOTX64.EFI was found under it.'))
                    self.queue.put(('toast', 'Artifact downloaded, but EFI loader not found. See log.'))
            except Exception as e:
                self.queue.put(('log', f'Error running/downloading CI: {e}'))
                self.queue.put(('toast', f'CI flow failed: {e}'))

        threading.Thread(target=work, daemon=True).start()

    def show_source_dialog(self):
        # Unclosable chooser popup: the user must pick GitHub or This PC.
        # This is the single entry to the unified setup flow (2-in-1).
        if getattr(self, 'source_dialog', None) is not None:
            return
        win = Gtk.Window(title='Choose installer source', modal=True, transient_for=self, resizable=False, deletable=False)
        win.set_default_size(540, 320)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=28, margin_bottom=28, margin_start=28, margin_end=28)
        h = Gtk.Label(label='Where should the installer come from?')
        h.add_css_class('title-2')
        h.set_justify(Gtk.Justification.CENTER)
        h.set_wrap(True)
        box.append(h)
        sub = Gtk.Label(label='GitHub makes a new installer for you and downloads it here. This PC uses the files already on this computer. Choose one to continue.')
        sub.add_css_class('dim-label')
        sub.set_wrap(True)
        sub.set_justify(Gtk.Justification.CENTER)
        box.append(sub)
        bgh = Gtk.Button(label='GitHub — make & download a new installer')
        bgh.add_css_class('suggested-action')
        bgh.add_css_class('pill')
        bgh.set_halign(Gtk.Align.CENTER)
        bgh.connect('clicked', lambda *_: self.choose_github_setup())
        box.append(bgh)
        bloc = Gtk.Button(label='This PC — use local files')
        bloc.add_css_class('pill')
        bloc.set_halign(Gtk.Align.CENTER)
        bloc.connect('clicked', lambda *_: self.choose_local_setup())
        box.append(bloc)
        win.set_child(box)
        self.source_dialog = win
        win.present()

    def close_source_dialog(self):
        if getattr(self, 'source_dialog', None) is not None:
            self.source_dialog.close()
            self.source_dialog = None

    def start_setup_page(self):
        # Hidden setup screen: steps bar + bottom nav hide, live log shows.
        self.building = True
        self.step = 3
        self.update_ui()
        if hasattr(self, 'status'):
            self.status.set_text('Setting up…')

    def prepare_usb(self):
        self.refresh_disks()
        usable = [d for d in self.disks if not d['mounts']]
        if len(usable) == 1:
            row = self.disk_list.get_row_at_index(self.disks.index(usable[0]))
            if row is not None:
                self.disk_list.select_row(row)
            self.log(f'USB ready: {usable[0]["path"]} ({usable[0]["name"]})')
            return True
        self.building = False
        if not usable:
            self.toastm('Plug in a USB drive (16 GB+), then click Create installer.')
            self.log('No usable USB found — plug one in, then click “Create installer”.')
        else:
            self.toastm('More than one USB found — choose yours.')
            self.log('Multiple USB drives found — choose yours, then click “Create installer”.')
        self.go_to(2)
        return False

    def choose_github_setup(self):
        self.close_source_dialog()
        self.pending_source = 'github'
        self._setup_github_started = False
        self.start_setup_page()
        self.log('Source: GitHub — making a new installer on GitHub CI, then downloading it here…')
        if self.github_status == 'logged_in':
            self._setup_github_started = True
            self.run_github_ci()
        elif self.github_status == 'checking':
            self.log('Waiting for the automatic GitHub login check…')
        else:
            self.log('GitHub login needed — follow the terminal, then setup continues automatically.')
            self.setup_github()

    def choose_local_setup(self):
        self.close_source_dialog()
        self.pending_source = 'local'
        self.start_setup_page()
        self.log('Source: This PC — using local files…')
        efi = self.efi_row.get_text().strip()
        if efi and Path(efi).exists():
            if self.prepare_usb():
                self.start_build()
            return
        self.log('Local EFI loader not found — building it first (cargo, UEFI target)…')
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

    # ---------- navigation / logo animation ----------

    def go(self, delta):
        # From the USB page, the bottom button creates the installer directly.
        if self.step == 2 and delta > 0:
            self.start_build()
            return
        ns = max(0, min(len(PAGES) - 1, self.step + delta))
        self.step = ns
        self.update_ui()

    def go_to(self, idx):
        # step buttons: jump freely, but never past the USB page without a USB
        if idx > self.step:
            if idx >= 2 and self.selected_usb() is None:
                self.toastm('Select a USB drive first (step 3 of 5).')
                idx = 2
            if self.step >= 2 and idx > 2 and self.selected_usb() is None:
                self.toastm('Select a USB drive first (step 3 of 5).')
                idx = 2
        self.step = max(0, min(len(PAGES) - 1, idx))
        self.update_ui()

    def animate_logo(self, target):
        # Kept for compatibility; sizing is now fixed in-page (Welcome 180,
        # Install 144), so this only resizes the Welcome logo if called.
        if getattr(self, 'hero_logo', None) is None:
            return
        self.hero_logo.set_size_request(target, target)

    def update_ui(self):
        self.stack.set_visible_child_name(f's{self.step}')
        setup_mode = self.step == 3 and getattr(self, 'building', False)
        self.progress_dots.set_visible(not setup_mode)
        if hasattr(self, 'nav_box'):
            self.nav_box.set_visible(not setup_mode)
        self.back.set_sensitive(self.step > 0)
        self.next.set_visible(self.step < len(PAGES) - 1)
        self.next.set_label('Create installer' if self.step == 2 else 'Continue')
        for i, l in enumerate(self.dot_labels):
            try:
                l.remove_css_class('accent')
            except Exception:
                pass
            if i == self.step:
                try:
                    l.add_css_class('accent')
                except Exception:
                    pass
        # Logos are in-page (Welcome/Install/Done) plus the small header mark;
        # no global animated logo block to push headings off-screen.
        if self.step == 2:
            self.refresh_disks()
            # no continue without a USB selection
            self.next.set_sensitive(self.selected_usb() is not None)

    def logo_tick(self):
        return False

    def refresh_disks(self):
        while True:
            row = self.disk_list.get_row_at_index(0)
            if row is None:
                break
            self.disk_list.remove(row)
        self.disks = list_disks()
        if not self.disks:
            row = Adw.ActionRow(title='No USB drive detected', subtitle='Plug in a 16 GB+ USB drive, then refresh.')
            row.add_prefix(Gtk.Image.new_from_icon_name('media-removable-symbolic'))
            self.disk_list.append(row)
            if self.step == 2:
                self.next.set_sensitive(False)
            return
        for d in self.disks:
            sub = f"{d['path']} • {human(d['size'])} • {d['model']}"
            if d['mounts']:
                sub += f" • mounted: {', '.join(d['mounts'])}"
            row = Adw.ActionRow(title=f"USB drive ({d['name']})", subtitle=sub)
            row.add_prefix(Gtk.Image.new_from_icon_name('media-removable-symbolic'))
            self.disk_list.append(row)
        if self.disks:
            self.disk_list.select_row(self.disk_list.get_row_at_index(0))
        if self.step == 2:
            self.next.set_sensitive(self.selected_usb() is not None)

    def selected_usb(self):
        row = self.disk_list.get_selected_row()
        if not row:
            return None
        idx = row.get_index()
        if idx < 0 or idx >= len(self.disks):
            return None
        return self.disks[idx]

    def find_ipsw(self, cache):
        cands = []
        p = Path(cache) / 'UniversalMac_27.3_26C5056a_Restore.ipsw'
        if p.exists():
            cands.append(p)
        p2 = Path(cache) / 'apple' / p.name
        if p2.exists():
            cands.append(p2)
        p3 = Path.home() / '.cache' / 'anathema' / p.name
        if p3.exists():
            cands.append(p3)
        p4 = REPO / p.name
        if p4.exists():
            cands.append(p4)
        return cands

    def find_dmg(self, cache):
        cands = []
        for d in [Path(cache), Path(cache) / 'apple', Path.home() / '.cache' / 'anathema', REPO]:
            p = d / 'SharedSupport.dmg'
            if p.exists():
                cands.append(p)
        return cands

    def download_ipsw(self, on_downloaded=False):
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        dest = Path(cache) / IPSW_URL.rstrip('/').split('/')[-1]
        self.log(f'Downloading macOS 27.3 IPSW (~27 GB) to {dest}')
        if dest.exists():
            self.log(f'Already downloaded: {dest}')
            if on_downloaded:
                self.queue.put(('auto_extract',))
            return
        import urllib.request
        self.log('Downloading (this can take a while)...')
        def dl():
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(IPSW_URL, dest)
                self.queue.put(('log', f'IPSW downloaded: {dest}'))
                if on_downloaded:
                    self.queue.put(('auto_extract',))
            except Exception as e:
                self.queue.put(('log', f'Download failed: {e}'))
        threading.Thread(target=dl, daemon=True).start()

    def get_macos_files_auto(self):
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        if not self.userland_row.get_active():
            self.userland_row.set_active(True)
            self.log('Full macOS userland selected automatically.')
        if self.find_ipsw(cache) or self.find_dmg(cache):
            self.log('macOS files already downloaded — extracting…')
            self.extract_userland()
            self.toastm('Extracting macOS files…')
            return
        self.toastm('Downloading macOS 27.3 IPSW (~27 GB)…')
        self.download_ipsw(on_downloaded=True)

    def extract_userland(self):
        cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
        ipsws = self.find_ipsw(cache)
        dmgs = self.find_dmg(cache)
        if ipsws:
            src = ipsws[0]
            out = Path(cache) / 'macos-userland'
            self.log(f'Extracting macOS userland from IPSW: {src} -> {out}')
            cmd = [sys.executable, str(REPO / 'tools' / 'anathema-apfs-userland.py'), '--dmg', str(src), '--out', str(out)]
            threading.Thread(target=self.run_capture, args=(cmd,), daemon=True).start()
            return
        if dmgs:
            src = dmgs[0]
            out = Path(cache) / 'macos-userland'
            self.log(f'Extracting macOS userland from SharedSupport.dmg: {src} -> {out}')
            cmd = [sys.executable, str(REPO / 'tools' / 'anathema-apfs-userland.py'), '--dmg', str(src), '--out', str(out)]
            threading.Thread(target=self.run_capture, args=(cmd,), daemon=True).start()
            return
        self.log('No IPSW or SharedSupport.dmg found in the cache folder. Download the IPSW (row above) or fetch_apple.py first.')
        self.toastm('No IPSW or SharedSupport.dmg found')

    def run_capture(self, cmd):
        import sys as _s
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in p.stdout:
                self.queue.put(('log', line.rstrip('\n')))
            p.wait()
        except Exception as e:
            self.queue.put(('log', f'Error: {e}'))

    def one_click_install(self):
        # Beginner path: defaults are already set (automatic boot files, GPT
        # image, dry-run write). Auto-select a single usable USB; otherwise
        # take the user to the USB page to choose.
        self.refresh_disks()
        usable = [d for d in self.disks if not d['mounts']]
        if len(usable) == 1:
            idx = self.disks.index(usable[0])
            row = self.disk_list.get_row_at_index(idx)
            if row is not None:
                self.disk_list.select_row(row)
            self.toastm('One USB found — creating your installer image…')
            self.start_build()
            return
        if not usable:
            self.toastm('Plug in a USB drive (16 GB+), then click Create again.')
            self.go_to(2)
            return
        self.toastm('More than one USB found — choose yours.')
        self.go_to(2)

    # ---------- build ----------

    def installer_bin(self):
        p = REPO / 'target/release/anathema-linux-install'
        if p.exists():
            return str(p)
        p = REPO / 'target/debug/anathema-linux-install'
        if p.exists():
            return str(p)
        return None

    def start_build(self):
        if self.proc:
            return
        self.logbuf.set_text("")
        try:
            efi = self.efi_row.get_text().strip()
            cache = self.cache_row.get_text().strip() or str(Path.home() / '.cache/anathema')
            out = self.out_row.get_text().strip()
            apfs = self.apfs_row.get_text().strip()
            want_userland = self.userland_row.get_active()
            if not want_userland:
                apfs = ''
            if want_userland and not apfs:
                raise RuntimeError('You chose to include macOS userland/APFS but did not select an APFS root image. Select a file or turn the option off.')
            if not efi or not Path(efi).exists():
                raise RuntimeError('Loader EFI not found. Build it first (cargo build --release -p anathema-xboot --target x86_64-unknown-uefi).')
            free = disk_free(cache)
            need_gb = MIN_FULL_GB if (want_userland and apfs) else MIN_FREE_GB
            if free < need_gb * 1024 ** 3:
                raise RuntimeError(f'Setup is blocked: this installer requires {need_gb} GB free space in the cache/download location (have {human(free)}). Free at least {need_gb} GB or choose a larger disk for the cache folder.')
            if want_userland and apfs:
                self.log('Note: the full macOS userland path requires 100 GB free in this app (pipeline peak ~75 GiB; deletions/tmpfs can lower the peak, but the app gate stays).')
            exe = self.installer_bin() or shutil.which('anathema-linux-install')
            base = [exe] if exe else ['cargo', 'run', '-q', '-p', 'anathema-setup', '--bin', 'anathema-linux-install', '--']
            cmd = base + ['--efi', efi, '--out', out, '--cache', cache]
            if self.auto_row.get_active():
                cmd += ['--setup-boot']
            else:
                k = self.man_k_row.get_text().strip()
                x = self.man_x_row.get_text().strip()
                if not k or not Path(k).exists():
                    raise RuntimeError('Manual mode needs the xkernel path (xkernel).')
                if not x or not Path(x).exists():
                    raise RuntimeError('Manual mode needs the xkc.bin path.')
                cmd += ['--kernel', k, '--xkc', x]
            if self.full_row.get_active() or apfs:
                cmd += ['--mode', 'gpt']
            if apfs:
                if not Path(apfs).exists():
                    raise RuntimeError('APFS root image path does not exist.')
                cmd += ['--apfs', apfs]
            write_cmd = None
            if self.write_row.get_active():
                d = self.selected_usb()
                if not d:
                    raise RuntimeError('Select a USB drive first.')
                if d['mounts']:
                    raise RuntimeError('Unmount the USB drive first.')
                if d['size'] < MIN_USB_GB * 1024 ** 3:
                    self.log(f'Warning: {d["path"]} is smaller than {MIN_USB_GB} GB.')
                if not self.dry_row.get_active():
                    conf = self.confirm_row.get_text().strip()
                    if conf != d['name']:
                        raise RuntimeError(f"Type {d['name']} to confirm real USB write.")
                    if os.geteuid() != 0:
                        raise RuntimeError('Writing USB requires root. Run with sudo for a real write.')
                write_cmd = ([exe] if exe else ['cargo', 'run', '-q', '-p', 'anathema-setup', '--bin', 'anathema-linux-install', '--']) + ['--image', out, '--device', d['path'], '--yes-i-know', d['name']]
                if self.dry_row.get_active():
                    write_cmd.append('--dry-run')
        except Exception as e:
            msg = str(e)
            self.log(f'Error: {msg}')
            self.toastm(msg)
            return
        out = self.out_row.get_text().strip()
        self.image_path = out
        self.building = True
        self.step = 3
        self.update_ui()
        self.start.set_sensitive(False)
        self.prog.set_fraction(0.05)
        self.prog.set_text('Starting')
        self.log('> ' + ' '.join(shlex_quote(x) for x in cmd))
        if write_cmd:
            self.log('> ' + ' '.join(shlex_quote(x) for x in write_cmd))
        threading.Thread(target=self.run_all, args=(cmd, write_cmd, out), daemon=True).start()

    def stop_build(self):
        p = self.proc
        if not p:
            return
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        except Exception:
            try:
                p.terminate()
            except Exception:
                pass
        self.log('Stop requested.')

    def run_one(self, cmd):
        p = subprocess.Popen(cmd, cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, preexec_fn=os.setsid)
        self.proc = p
        for line in p.stdout:
            self.queue.put(('log', line.rstrip('\n')))
        return p.wait()

    def run_all(self, cmd, write_cmd, out):
        try:
            rc = self.run_one(cmd)
            if rc == 0 and write_cmd:
                self.queue.put(('log', '--- Image ready. Writing USB ---'))
                rc = self.run_one(write_cmd)
            self.queue.put(('done', rc, out))
        except Exception as e:
            self.queue.put(('log', f'Error: {e}'))
            self.queue.put(('done', 1, out))

    def poll(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == 'log':
                    msg = item[1]
                    self.log(msg)
                    if getattr(self, 'building', False) and hasattr(self, 'status'):
                        self.status.set_text(msg[:140])
                    low = msg.lower()
                    if hasattr(self, 'github_row') and any(k in low for k in ('ci run', 'ci succeeded', 'downloading installer artifact', 'github actions:', 'not found', '404', 'installer downloaded')):
                        self.github_row.set_subtitle(msg)
                    m = re.search(r'(\d+(?:\.\d+)?)%', msg)
                    if m:
                        frac = max(0.05, min(0.99, float(m.group(1)) / 100.0))
                        self.prog.set_fraction(frac)
                        self.prog.set_text(f"{float(m.group(1)):.0f}%")
                    if msg.lower().startswith('wrote ') or msg.lower().startswith('write complete') or 'ready' in msg.lower():
                        self.prog.set_fraction(0.98)
                        self.prog.set_text(msg[:90])
                elif item[0] == 'auto_extract':
                    self.log('Download finished — extracting macOS userland files…')
                    self.toastm('Extracting macOS files…')
                    self.extract_userland()
                elif item[0] == 'github_efi':
                    self.efi_row.set_text(item[1])
                    self.log(f'Using EFI loader downloaded from GitHub CI: {item[1]}')
                    self.toastm('Installer downloaded from GitHub. Now choose USB and flash.')
                    if getattr(self, 'pending_source', None) == 'github' and self.step == 3:
                        self.log('Download done — preparing USB…')
                        if self.prepare_usb():
                            self.start_build()
                elif item[0] == 'local_efi_ready':
                    if getattr(self, 'pending_source', None) == 'local' and self.step == 3:
                        self.log('Local EFI ready — preparing USB…')
                        if self.prepare_usb():
                            self.start_build()
                elif item[0] == 'github':
                    self.github_status = item[1]
                    self.update_github_ui(item[2] if len(item) > 2 else '')
                    if self.github_status == 'logged_in':
                        self.toastm('GitHub is logged in. You can run CI.')
                    elif self.github_status == 'missing':
                        self.toastm('GitHub CLI is not installed. Click “Set up GitHub”.')
                    elif self.github_status == 'logged_out':
                        self.toastm('GitHub is not logged in. Click “Set up GitHub”.')
                    if getattr(self, 'pending_source', None) == 'github' and self.github_status == 'logged_in' and self.step == 3 and not getattr(self, '_setup_github_started', False):
                        self._setup_github_started = True
                        self.log('GitHub login confirmed — starting CI automatically…')
                        self.run_github_ci()
                elif item[0] == 'toast':
                    self.toastm(item[1])
                elif item[0] == 'done':
                    rc, out = item[1], item[2]
                    self.proc = None
                    if rc == 0:
                        self.prog.set_fraction(1.0)
                        self.prog.set_text('Completed')
                        self.done.set_title('USB installer is ready')
                        self.done.set_description('Your Anathema macOS 27 Golden Gate installer image was created.')
                        self.done.set_icon_name('emblem-ok-symbolic')
                        self.done_text.set_text(
                            f"Image: {out}\n\n"
                            'What to do next:\n'
                            '1. Safely eject the USB.\n'
                            '2. Boot the target PC from USB (UEFI, Secure Boot off).\n'
                            '3. If you included a macOS 27.3 APFS root image, continue with macOS installation.\n'
                            '4. If not, this USB boots the Anathema loader/kernel stage only; add an APFS root image for full macOS userspace.\n'
                            '\n'
                            'For errors, use the log on the Install page.'
                        )
                        self.building = False
                        self.step = 4
                        self.update_ui()
                    else:
                        self.prog.set_text(f'Failed (exit {rc})')
                        self.done.set_title('Setup failed')
                        self.done.set_description('The installer could not complete.')
                        self.done.set_icon_name('dialog-error-symbolic')
                        self.done_text.set_text(
                            f'Exit code: {rc}\n\n'
                            'Common issues: no internet for KDK download, not enough free space (boot-only: 40 GB; full userland: 100 GB), '
                            'USB not selected/unmounted, or missing sudo for real write. Check the log on the Install page.'
                        )
                        self.building = False
                        self.step = 4
                        self.update_ui()
        except queue.Empty:
            pass
        return True

    def poll_gl(self):
        return False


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
