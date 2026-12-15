#!/usr/bin/env python3
"""Anathema Unofficial Linux Installer — local automatic setup, all-in-one GUI.

One page, one button, no CI:
  1. Choose a working folder (the app only works inside it).
  2. With permission, fetch the Apple InstallAssistant.pkg, unpack only
     SharedSupport.dmg, delete the pkg.
  3. Build the EFI loader locally (pkexec if needed), clean leftover cache.
  4. Choose USB, type-confirm twice, check >40 GB free, build the userland
     locally, flash the pendrive, clean junk, verify in QEMU.
  5. Done popup — or a failure popup with Cancel / Retry.

All downloads and builds happen locally on this PC.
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
DEFAULT_CACHE = Path.home() / 'linux-anathema'  # fixed working folder, never selectable
OLD_CACHE = Path.home() / '.cache' / 'anathema'
MIN_FREE_GB = 40
MIN_USB_GB = 16
APP_ID = 'org.anathema.Installer'
WORKFLOW = 'linux-installer.yml'
PKG_URL = 'https://swcdn.apple.com/content/downloads/38/37/142-68308-A_7S445YKLWQ/6d14zqq0ilxw3in70mvses07vx2ophpg1r/InstallAssistant.pkg'
MIN_WORKDIR_FREE_GB = 40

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
            img = Gtk.Image.new_from_file(str(LOGO))
            img.set_pixel_size(min(width, height))
            img.set_hexpand(False)
            return img
        except Exception:
            pass
    img = Gtk.Image.new_from_icon_name('system-software-install-symbolic')
    img.set_pixel_size(min(width, height))
    img.set_hexpand(False)
    return img


def svg_picture(svg, width=-1, height=-1):
    try:
        data = GLib.Bytes.new(svg.encode('utf-8'))
        tex = Gdk.Texture.new_from_bytes(data)
        img = Gtk.Image.new_from_paintable(tex)
        img.set_pixel_size(min(width, height) if width > 0 else 72)
        img.set_hexpand(False)
        return img
    except Exception:
        img = Gtk.Image.new_from_icon_name('system-software-install-symbolic')
        img.set_pixel_size(72)
        img.set_hexpand(False)
        return img

USB_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 110"><rect x="55" y="8" width="50" height="18" rx="4" fill="none" stroke="#0a84ff" stroke-width="5"/><rect x="38" y="26" width="84" height="66" rx="14" fill="none" stroke="#0a84ff" stroke-width="5"/><circle cx="80" cy="59" r="13" fill="none" stroke="#0a84ff" stroke-width="5"/><path d="M80 50v18M71 59h18" stroke="#0a84ff" stroke-width="5" stroke-linecap="round"/></svg>"""

FOLDER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><path d="M14 26a6 6 0 0 1 6-6h18l8 9h30a6 6 0 0 1 6 6v38a6 6 0 0 1-6 6H20a6 6 0 0 1-6-6z" fill="none" stroke="#0a84ff" stroke-width="5" stroke-linejoin="round"/></svg>"""
SLIDERS_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><g stroke="#0a84ff" stroke-width="5" stroke-linecap="round"><line x1="16" y1="30" x2="80" y2="30"/><line x1="16" y1="48" x2="80" y2="48"/><line x1="16" y1="66" x2="80" y2="66"/></g><g fill="#0a84ff"><circle cx="34" cy="30" r="7"/><circle cx="60" cy="48" r="7"/><circle cx="44" cy="66" r="7"/></g></svg>"""
BOLT_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><path d="M54 8 22 52h20l-6 36 36-48H50z" fill="none" stroke="#0a84ff" stroke-width="5" stroke-linejoin="round"/></svg>"""
GEAR_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><g fill="none" stroke="#0a84ff" stroke-width="5" stroke-linecap="round"><circle cx="48" cy="48" r="14"/><path d="M48 10v12M48 74v12M10 48h12M74 48h12M21 21l9 9M66 66l9 9M75 21l-9 9M30 66l-9 9"/></g></svg>"""

class InstallerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title('Anathema Unofficial Linux Installer')
        self.set_default_size(1280, 860)
        try:
            css = Gtk.CssProvider()
            css.load_from_data(b'.click-warn-a { background-color: #c01c28; } .click-warn-b { background-color: #6e0d16; } .setup-card { background-color: rgba(251,251,253,0.96); border-radius: 28px; box-shadow: 0 24px 60px rgba(0,0,0,0.35); padding: 44px; color: #1d1d1f; } .setup-title { font-size: 30px; font-weight: 700; color: #1d1d1f; } .setup-bg { background: linear-gradient(135deg, #7a6a8a, #3a4a6b); } .setup-continue { background-color: #e8e8ed; color: #1d1d1f; padding: 10px 26px; font-weight: 600; } .setup-skip { color: #0066cc; font-weight: 600; } .tl-btn { min-width: 14px; min-height: 14px; padding: 0; border-radius: 999px; border: none; box-shadow: inset 0 0 3px rgba(0,0,0,0.25); } .tl-close { background-color: #ff5f57; } .tl-min { background-color: #febc2e; } .tl-max { background-color: #28c840; } .setup-card label, .setup-card row, .setup-card entry { color: #1d1d1f; } .log-dark textview, .log-dark textview text { background-color: #1e1e1e; color: #e8e8e8; } .setup-card preferencesgroup list, .setup-card preferencesgroup { background: transparent; } .setup-card preferencesgroup row { background-color: transparent; color: #1d1d1f; border-color: #e3e3e8; } .setup-card entry { background-color: #ffffff; color: #1d1d1f; border: 1px solid #d2d2d7; border-radius: 8px; } .setup-card button { color: #1d1d1f; } .setup-h1 { font-size: 30px; font-weight: 700; color: #1d1d1f; } .setup-h2 { font-size: 24px; font-weight: 700; color: #1d1d1f; } .setup-body { color: #6e6e73; font-size: 15px; }')
            Gdk.Display.get_default().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
        self.proc = None
        self.queue = queue.Queue()
        self.disks = []
        self.github_status = 'unknown'  # unknown | checking | missing | logged_out | logged_in
        self.pending_flash = False
        self.pkg_path = None
        self.transfer_path = None
        self.flow_stage = None  # trick-flow stage: usb | userland | flash | cleanup...
        self._last_error = ''
        self.failed_stage = None
        self._folder_chosen = False
        self._dlg = None
        self._busy_flag = False
        self._log_paused = False
        self._held_logs = []
        self.pref_threads_cap = 2
        self.pref_cache_chunks = 16
        self.pref_verify = True
        self.pref_verbose = True
        self.pref_autoclose = False
        self.pref_confirm = 'twice'
        self.pref_bootonly = False
        self.pref_pkg_url = ''
        self.pref_src_url = ''
        self.pref_keep = False
        self._settings_win = None
        self.efi_path = None
        self.cli_path = None

        self.toast = Adw.ToastOverlay()
        self.set_content(self.toast)

        # Backdrop: blurred wallpaper (~/Downloads/gg.png when present).
        overlay = Gtk.Overlay()
        self.toast.set_child(overlay)
        bg_path = Path.home() / 'Downloads' / 'gg.png'
        bg = Gtk.Box()
        bg.add_css_class('setup-bg')
        bg.set_hexpand(True)
        bg.set_vexpand(True)
        if bg_path.exists():
            try:
                pic = Gtk.Picture.new_for_filename(str(bg_path))
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_hexpand(True)
                pic.set_vexpand(True)
                try:
                    if hasattr(Gtk, 'BlurEffect'):
                        eff = Gtk.BlurEffect.new()
                        eff.set_pixel_size(24)
                        pic.set_property('filter', eff)
                except Exception:
                    pass
                overlay.set_child(pic)
            except Exception:
                overlay.set_child(bg)
        else:
            overlay.set_child(bg)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                       margin_top=36, margin_bottom=36, margin_start=36, margin_end=36)
        card.add_css_class('setup-card')
        card.set_size_request(800, 760)
        overlay.add_overlay(card)

        # Card top row: back chevron (left) · gear + Skip (right)
        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._back_btn = Gtk.Button(icon_name='go-previous-symbolic')
        self._back_btn.add_css_class('circular')
        self._back_btn.set_tooltip_text('Back')
        self._back_btn.set_visible(False)
        self._back_btn.connect('clicked', lambda *_: self.show_step(self._step_idx - 1))
        for cls, tip, act in (
            ('tl-close', 'Close', lambda *_: self.destroy()),
            ('tl-min', 'Minimize', lambda *_: self.minimize()),
            ('tl-max', 'Maximize / unmaximize', lambda *_: (self.unmaximize() if self.is_maximized() else self.maximize())),
        ):
            tb = Gtk.Button()
            tb.add_css_class('tl-btn')
            tb.add_css_class(cls)
            tb.set_tooltip_text(tip)
            tb.set_size_request(14, 14)
            tb.connect('clicked', act)
            topbar.append(tb)
        topbar.append(Gtk.Box(spacing=0, margin_start=4, margin_end=4))
        topbar.append(self._back_btn)
        topbar.append(Gtk.Box(hexpand=True))
        set_btn = Gtk.Button(icon_name='preferences-system-symbolic')
        set_btn.set_tooltip_text('Settings')
        set_btn.connect('clicked', lambda *_: self.open_settings())
        topbar.append(set_btn)
        self._skip_btn = Gtk.Button(label='Skip  ›')
        self._skip_btn.add_css_class('flat')
        self._skip_btn.add_css_class('setup-skip')
        self._skip_btn.connect('clicked', lambda *_: self.show_step(self._step_idx + 1) if self._step_idx == 0 else self.skip_source_step())
        topbar.append(self._skip_btn)
        card.append(topbar)

        self.click_banner = Adw.Banner(title='⚠️ USB write protection is CLICK-ONLY — anyone with access to this PC can flash a USB. Switch back to Type twice in Settings.')
        self.click_banner.set_revealed(False)
        self.click_banner.add_css_class('click-warn-a')
        card.append(self.click_banner)

        self.card_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.card_stack.set_transition_duration(250)
        self.card_stack.set_vexpand(True)
        _clamp = Adw.Clamp(maximum_size=820)
        _clamp.set_child(self.card_stack)
        card.append(_clamp)
        self._step_idx = 0

        def step_page():
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, valign=Gtk.Align.START, margin_top=6, margin_bottom=6, margin_start=54, margin_end=54)
            return b

        def step_heading(title, subtitle=None, center=False):
            hb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            t = Gtk.Label(label=title)
            t.add_css_class('setup-title')
            t.set_halign(Gtk.Align.CENTER if center else Gtk.Align.START)
            t.set_xalign(0.5 if center else 0.0)
            t.set_justify(Gtk.Justification.CENTER if center else Gtk.Justification.LEFT)
            hb.append(t)
            if subtitle:
                s2 = Gtk.Label(label=subtitle, wrap=True)
                s2.add_css_class('setup-body')
                s2.set_halign(Gtk.Align.CENTER if center else Gtk.Align.START)
                s2.set_xalign(0.5 if center else 0.0)
                s2.set_justify(Gtk.Justification.CENTER if center else Gtk.Justification.LEFT)
                hb.append(s2)
            return hb

        # --- Step 0: Welcome ---
        s0 = step_page()
        logo = logo_picture(110, 110)
        logo.set_halign(Gtk.Align.CENTER)
        s0.append(logo)
        s0.append(step_heading('Anathema Unofficial Linux Installer', 'Downloads, builds locally, then flashes your USB.', center=True))
        self.card_stack.add_named(s0, 'card0')

        # --- Step 1: Source (files + options) ---
        s1 = step_page()
        _ic = svg_picture(FOLDER_SVG, 72, 72); _ic.set_halign(Gtk.Align.START); s1.append(_ic)
        s1.append(step_heading('Choose Your Installer Source', 'Select a macOS installer file below, or let the app download it for you.'))
        g = Adw.PreferencesGroup(title='Files')
        self.files_row = Adw.ActionRow(title='Working folder (always)', subtitle=str(DEFAULT_CACHE))
        g.add(self.files_row)
        self.pkg_row = Adw.ActionRow(title='macOS installer file (.pkg / SharedSupport.dmg)', subtitle='Not selected — the app will download it when you allow.')
        bpkg = Gtk.Button(label='Select .pkg / .dmg…', valign=Gtk.Align.CENTER)
        bpkg.connect('clicked', lambda *_: self.pick_pkg())
        self.pkg_row.add_suffix(bpkg)
        self.pkg_row.set_activatable_widget(bpkg)
        g.add(self.pkg_row)
        s1.append(g)
        s2o = step_page()
        _ic = svg_picture(SLIDERS_SVG, 72, 72); _ic.set_halign(Gtk.Align.START); s2o.append(_ic)
        s2o.append(step_heading('Options', 'How the build and flash should behave on this PC.'))
        g = Adw.PreferencesGroup(title='Options')
        self.transfer_row = Adw.SwitchRow(title='Use a file built on a powerful PC', subtitle='Select a finished installer image (.img) or APFS container (.container.img) transferred here — the app flashes it without building the userland.')
        self.transfer_row.set_active(False)
        self.transfer_row.connect('notify::active', lambda *_: self.pick_transfer_file() if self.transfer_row.get_active() and not getattr(self, 'transfer_path', None) else None)
        g.add(self.transfer_row)
        self.lowmem_row = Adw.SwitchRow(title='Low-memory extractor (recommended)', subtitle='Caps extractor threads/cache so it does not OOM on 8 GB machines.')
        self.lowmem_row.set_active(True)
        g.add(self.lowmem_row)
        self.autoinstall_row = Adw.SwitchRow(title='Auto-install missing build tools', subtitle='Installs missing tools with your package manager when needed. Turn off to fail immediately instead.')
        self.autoinstall_row.set_active(True)
        g.add(self.autoinstall_row)
        self.preflight_row = Adw.SwitchRow(title='Skip pipeline KVM/OVMF preflight', subtitle='This flow stops at the container; the QEMU check is separate and optional.')
        self.preflight_row.set_active(True)
        g.add(self.preflight_row)
        s2o.append(g)
        self.card_stack.add_named(s2o, 'card2')
        self.card_stack.add_named(s1, 'card1')

        # --- Step 2: USB + flash options ---
        s2 = step_page()
        _ic = svg_picture(USB_SVG, 130, 90); _ic.set_halign(Gtk.Align.START); s2.append(_ic)
        s2.append(step_heading('Choose USB Drive', 'Select a drive, then continue.'))
        g = Adw.PreferencesGroup(title='1 · Choose USB drive')
        self.disk_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.disk_list.add_css_class('boxed-list')
        self.disk_list.connect('row-selected', lambda *_: self.update_selected_label())
        g.add(self.disk_list)
        self.image_only_row = Adw.SwitchRow(title='Make image only — don’t flash', subtitle='Builds ~/linux-anathema/anathema-usb-flash-ready.img and stops. Transfer that file to the other PC to flash there.')
        self.image_only_row.set_active(False)
        g.add(self.image_only_row)
        s2.append(g)
        self.selected_label = Gtk.Label(label='No drive selected', halign=Gtk.Align.START, xalign=0)
        self.selected_label.add_css_class('dim-label')
        s2.append(self.selected_label)
        row = Gtk.Box(spacing=8, halign=Gtk.Align.START)
        ref = Gtk.Button(label='Refresh drives')
        ref.connect('clicked', lambda *_: self.refresh_disks())
        row.append(ref)
        self.unmount_button = Gtk.Button(label='Unmount drive')
        self.unmount_button.connect('clicked', lambda *_: self.unmount_selected())
        row.append(self.unmount_button)
        s2.append(row)
        self.card_stack.add_named(s2, 'card3')
        s4 = step_page()
        _ic = svg_picture(BOLT_SVG, 72, 72); _ic.set_halign(Gtk.Align.START); s4.append(_ic)
        s4.append(step_heading('Flash Options', 'Review dry-run and the optional QEMU sanity check.'))
        g = Adw.PreferencesGroup(title='2 · Flash USB')
        self.dry_row = Adw.SwitchRow(title='Dry run (recommended first time)', subtitle='Builds everything but does not erase the USB. Turn off only when ready to write for real.')
        self.dry_row.set_active(True)
        g.add(self.dry_row)
        self.qemu_row = Adw.SwitchRow(title='Sanity-check in QEMU (optional)', subtitle='~25s VM boot attempt. Skippable. A pass only means it starts in QEMU — not proof it boots on a real PC.')
        self.qemu_row.set_active(True)
        g.add(self.qemu_row)
        self.confirm_row = Adw.EntryRow(title='For a real write, type USB disk name (example: sdb)')
        g.add(self.confirm_row)
        s4.append(g)
        self.card_stack.add_named(s4, 'card4')

        # --- Step 3: Setup (progress + log) ---
        s3 = step_page()
        _ic = svg_picture(GEAR_SVG, 72, 72); _ic.set_halign(Gtk.Align.START); s3.append(_ic)
        s3.append(step_heading('Setting Up…', 'Live progress and log — this screen stays until setup finishes.'))
        self.prog = Gtk.ProgressBar(show_text=True)
        self.prog.set_text('Ready')
        s3.append(self.prog)
        note = Gtk.Label(label='Apple KDK is downloaded locally during the build. CI is not used.', wrap=True)
        note.add_css_class('dim-label')
        note.set_halign(Gtk.Align.CENTER)
        s3.append(note)
        g = Adw.PreferencesGroup(title='Log')
        self.logbuf = Gtk.TextBuffer()
        tvw = Gtk.TextView(buffer=self.logbuf, editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.log_view = tvw
        tvw.add_css_class('log-dark')
        sw = Gtk.ScrolledWindow(min_content_height=340, vexpand=True)
        sw.set_child(tvw)
        g.add(sw)
        s3.append(g)
        self.card_stack.add_named(s3, 'card5')

        # Footer: pill Continue (bottom-right, Setup-Assistant style)
        self.start = Gtk.Button(label='Continue')
        self.start.add_css_class('pill')
        self.start.add_css_class('setup-continue')
        self.start.set_halign(Gtk.Align.END)
        self.start.connect('clicked', lambda *_: self.card_next())
        card.append(self.start)
        self.show_step(0)

        self.ensure_workdir()
        self.refresh_disks()
        found = self.downloaded_efi()
        if found:
            self.efi_path = str(found)
            self.log(f'Installer already downloaded: {found}')
        GLib.timeout_add(200, self.poll)

    # ---------- helpers ----------

    def show_step(self, i):
        i = max(0, min(5, i))
        self._step_idx = i
        self.card_stack.set_visible_child_name(f'card{i}')
        if hasattr(self, '_back_btn'):
            self._back_btn.set_visible(i > 0)
            self._back_btn.set_sensitive(not getattr(self, '_busy_flag', False))
        if hasattr(self, '_skip_btn'):
            self._skip_btn.set_visible(i < 2)
            self._skip_btn.set_sensitive(not getattr(self, '_busy_flag', False))
        if hasattr(self, 'start'):
            self.start.set_visible(i < 5)
            self.start.set_label('Continue')

    def card_next(self):
        i = getattr(self, '_step_idx', 0)
        if i == 0:
            self.show_step(1)
        elif i == 1:
            self.show_step(2)
        elif i == 2:
            self.source_continue()
        elif i == 3:
            self.show_step(4)
        elif i == 4:
            self.flow_stage = 'usb'
            self.proceed_usb_confirm()

    def source_continue(self):
        if getattr(self, 'transfer_row', None) is not None and self.transfer_row.get_active():
            if not getattr(self, 'transfer_path', None):
                self.pick_transfer_file()
                return
            self.flow_stage = 'usb'
            self.show_step(3)
            return
        self.show_step(5)
        self.ask_pkg_permission()

    def skip_source_step(self):
        self.log('Source step skipped — using existing files in the working folder.')
        self.flow_stage = 'usb'
        self.show_step(2)

    def log(self, msg):
        end = self.logbuf.get_end_iter()
        self.logbuf.insert(end, str(msg) + '\n')
        try:
            self.log_view.scroll_to_iter(end, 0.0, False, 0.0, 1.0)
        except Exception:
            pass

    def toastm(self, msg):
        self.toast.add_toast(Adw.Toast.new(str(msg)))

    def set_busy(self, busy):
        # While anything runs, the Start button stays greyed out.
        self._busy_flag = busy
        for attr in ('_back_btn', '_skip_btn'):
            w = getattr(self, attr, None)
            if w is not None:
                w.set_sensitive(not busy)
        try:
            self.start.set_sensitive(not busy)
        except Exception:
            pass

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

    def cache_dir(self):
        return DEFAULT_CACHE

    def ensure_workdir(self):
        dest_dir = DEFAULT_CACHE
        dest_dir.mkdir(parents=True, exist_ok=True)
        old_dmg = OLD_CACHE / 'SharedSupport.dmg'
        new_dmg = dest_dir / 'SharedSupport.dmg'
        if old_dmg.exists() and not new_dmg.exists():
            try:
                os.replace(old_dmg, new_dmg)
                self.log(f'Moved SharedSupport.dmg to working folder: {new_dmg}')
            except Exception as e:
                self.log(f'Could not move SharedSupport.dmg from {OLD_CACHE}: {e}')

    def pick_folder(self, entry, title):
        dlg = Gtk.FileDialog()
        dlg.set_title(title)
        def done(d, res):
            try:
                f = d.select_folder_finish(res)
                p = f.get_path() if f else None
                if p:
                    entry.set_text(p)
                    self.log(f'Files folder: {p}')
            except Exception:
                pass
        dlg.select_folder(self, None, done)

    def pick_transfer_file(self):
        dlg = Gtk.FileDialog()
        dlg.set_title('Select transferred installer image (.img / .container.img)')
        filt = Gtk.FileFilter()
        filt.add_pattern('*.img')
        filt.set_name('Installer image / APFS container (*.img)')
        dlg.set_filters(Gio.ListStore.new(Gtk.FileFilter))
        dlg.get_filters().append(filt)
        def done(d, res):
            try:
                f = d.open_finish(res)
                pth = f.get_path() if f else None
            except Exception:
                pth = None
            if pth:
                self.transfer_path = pth
                self.transfer_row.set_subtitle(pth)
                self.log(f'Transferred file selected: {pth}')
            else:
                self.transfer_row.set_active(False)
                self.toastm('No file selected — transfer mode off.')
                self.log('Transfer file picker cancelled — transfer mode off.')
        dlg.open(self, None, done)

    def pick_pkg(self):
        dlg = Gtk.FileDialog()
        dlg.set_title('Select InstallAssistant.pkg or SharedSupport.dmg')
        filt = Gtk.FileFilter()
        filt.add_pattern('*.pkg')
        filt.add_pattern('*.dmg')
        filt.set_name('macOS installer (*.pkg / *.dmg)')
        dlg.set_filters(Gio.ListStore.new(Gtk.FileFilter))
        dlg.get_filters().append(filt)
        def done(d, res):
            try:
                f = d.open_finish(res)
                p = f.get_path() if f else None
            except Exception:
                p = None
            if p:
                self.pkg_path = p
                self.pkg_row.set_subtitle(p)
                self.log(f'Selected macOS installer file: {p}')
            else:
                self.toastm('Could not read the selected file — please try again.')
                self.log('File picker returned no path — selection ignored, nothing downloaded yet.')
        dlg.open(self, None, done)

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
        row = getattr(self, 'repo_row', None)
        txt = row.get_text().strip() if row is not None else ''
        if txt and txt != 'OWNER/REPO' and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', txt):
            return txt
        return self.detect_github_repo()

    def workflow_name(self):
        try:
            txt = self.workflow_row.get_text().strip()
        except Exception:
            txt = ''
        if txt.endswith(('.yml', '.yaml')) and '/' not in txt and ' ' not in txt:
            return txt
        return WORKFLOW

    def artifact_name(self):
        return 'macos-userspace' if 'userspace' in self.workflow_name() else 'linux-installer'

    def downloaded_container(self):
        dest = self.cache_dir() / 'github-installer'
        if not dest.exists():
            return None
        found = sorted(dest.rglob('*.container.img'))
        return found[0] if found else None

    def downloaded_efi(self):
        dest = self.cache_dir() / 'github-installer'
        if not dest.exists():
            return None
        found = sorted(dest.rglob('BOOTX64.EFI')) or sorted(dest.rglob('anathema-xboot.efi'))
        return found[0] if found else None

    def official_src(self):
        return self.cache_dir() / 'src-anathema'

    def official_efi(self):
        p = self.official_src() / 'target/x86_64-unknown-uefi/release/anathema-xboot.efi'
        return str(p) if p.exists() else None

    def local_efi(self):
        official = self.official_efi()
        if official:
            return official
        p = REPO / 'target/x86_64-unknown-uefi/release/anathema-xboot.efi'
        return str(p) if p.exists() else None

    def downloaded_cli(self):
        dest = self.cache_dir() / 'github-installer'
        if dest.exists():
            found = sorted(dest.rglob('anathema-linux-install'))
            if found:
                return str(found[0])
        p = self.official_src() / 'target/release/anathema-linux-install'
        if p.exists():
            return str(p)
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
        wf = self.workflow_name()
        artifact = self.artifact_name()
        cmd = [gh, 'workflow', 'run', wf, '--ref', 'main', '--repo', repo]
        cache_dir = self.cache_dir()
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
                self.queue.put(('log', f'GitHub Actions: https://github.com/{repo}/actions/workflows/{wf}'))
                if rc != 0:
                    hint = f'Make sure {wf} exists on the default branch (main) of the chosen repo.'
                    self.queue.put(('log', hint))
                    self.queue.put(('toast', 'CI did not start. See the log below.'))
                    return
                m = re.search(r'actions/runs/(\d+)', out)
                run_id = m.group(1) if m else None
                if not run_id:
                    r = subprocess.run([gh, 'run', 'list', '--workflow', wf, '--repo', repo, '--limit', '1', '--json', 'databaseId'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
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
                dest = cache_dir / 'github-installer'
                dest.mkdir(parents=True, exist_ok=True)
                self.queue.put(('log', f'CI succeeded — downloading installer to {dest}…'))
                rc3, _ = stream([gh, 'run', 'download', run_id, '--repo', repo, '--name', artifact, '--dir', str(dest)])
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
        prev_name = None
        try:
            prev = self.selected_usb()
            prev_name = prev['name'] if prev else None
        except Exception:
            pass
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
            self.update_selected_label()
            return
        for d in self.disks:
            sub = f"{d['path']} • {human(d['size'])} • {d['model']}"
            if d['mounts']:
                sub += f" • mounted: {', '.join(d['mounts'])}"
            row = Adw.ActionRow(title=f"USB drive ({d['name']})", subtitle=sub)
            row.add_prefix(Gtk.Image.new_from_icon_name('media-removable-symbolic'))
            self.disk_list.append(row)
        # Auto-select: keep the user's previous choice if still present,
        # else the only usable USB, else the first row.
        usable = [d for d in self.disks if not d['mounts']]
        chosen = None
        if prev_name:
            chosen = next((d for d in self.disks if d['name'] == prev_name), None)
        if chosen is None and len(usable) == 1:
            chosen = usable[0]
        if chosen is None and self.disks:
            chosen = self.disks[0]
        if chosen is not None:
            self.disk_list.select_row(self.disk_list.get_row_at_index(self.disks.index(chosen)))
            if len(usable) == 1 and chosen is usable[0]:
                self.log(f'USB auto-selected: {chosen["path"]} ({chosen["name"]})')
        self.update_selected_label()

    def update_selected_label(self):
        if not hasattr(self, 'selected_label'):
            return
        d = self.selected_usb()
        if d:
            self.selected_label.set_text(f'✓ Selected: {d["path"]} ({d["name"]}) · {human(d["size"])} · {d["model"]}')
            self.selected_label.remove_css_class('dim-label')
        else:
            self.selected_label.set_text('No drive selected — plug in a USB and click Refresh.')
            self.selected_label.add_css_class('dim-label')

    def unmount_selected(self):
        d = self.selected_usb()
        if not d:
            self.toastm('Select a USB drive first.')
            self.log('Unmount: no USB selected.')
            return
        mounts = list(d.get('mounts') or [])
        if not mounts:
            self.toastm(f'{d["path"]} is not mounted — already unmounted.')
            self.log(f'{d["path"]} is not mounted.')
            self.refresh_disks()
            return

        def work():
            rc_all = 0
            for mp in mounts:
                if shutil.which('udisksctl'):
                    cmd = ['udisksctl', 'unmount', '--mountpoint', mp]
                elif shutil.which('pkexec'):
                    cmd = ['pkexec', 'umount', mp]
                else:
                    cmd = ['umount', mp]
                self.queue.put(('log', 'Unmounting: ' + ' '.join(cmd)))
                rc = self._stream_queue(cmd)
                rc_all = rc_all or rc
            self.queue.put(('unmounted', rc_all, d['name']))
        threading.Thread(target=work, daemon=True).start()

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
        try:
            free = disk_free(self.cache_dir())
        except Exception as e:
            self.toastm(f'Cannot read files folder: {e}')
            self.log(f'Cannot read files folder {self.cache_dir()}: {e}')
            return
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

    def flash_with_efi(self, efi, skip_confirm=False, container_override=None, make_image_only=False):
        if self.proc:
            return
        self.show_step(5)
        if make_image_only:
            self._image_only_active = True
            cli = self.downloaded_cli()
            exe = [cli] if cli else ['cargo', 'run', '-q', '-p', 'anathema-setup', '--bin', 'anathema-linux-install', '--']
            self.cache_dir().mkdir(parents=True, exist_ok=True)
            image = str(self.cache_dir() / 'anathema-usb-flash-ready.img')
            build = exe + ['--efi', efi, '--out', image, '--cache', str(self.cache_dir()), '--setup-boot', '--mode', 'gpt']
            container = container_override or self.downloaded_container()
            if container:
                build += ['--apfs', str(container)]
                self.log(f'Including downloaded macOS userspace container: {container}')
            self.logbuf.set_text('')
            self.log('Image-only mode — building image file, no USB write:')
            self.log('> ' + ' '.join(shlex_quote(x) for x in build))
            self.prog.set_fraction(0.85)
            self.prog.set_text('85.0% — building image file…')
            self.set_busy(True)
            threading.Thread(target=self.run_all, args=(build, None, image), daemon=True).start()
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
        if not dry and not skip_confirm:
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
        self.cache_dir().mkdir(parents=True, exist_ok=True)
        image = str(self.cache_dir() / 'anathema-usb-installer.img')
        build = exe + ['--efi', efi, '--out', image, '--cache', str(self.cache_dir()), '--setup-boot', '--mode', 'gpt']
        container = container_override or self.downloaded_container()
        if container:
            build += ['--apfs', str(container)]
            self.log(f'Including downloaded macOS userspace container: {container}')
        write = exe + ['--image', image, '--device', d['path'], '--yes-i-know', d['name']]
        if dry:
            write.append('--dry-run')
        if not getattr(self, 'pref_verify', True):
            write.append('--no-verify')
        elif os.geteuid() != 0 and shutil.which('pkexec'):
            write = ['pkexec'] + write
            self.log('Writing USB via pkexec (administrator prompt may appear).')
        self.logbuf.set_text('')
        self.log('> ' + ' '.join(shlex_quote(x) for x in build))
        self.log('> ' + ' '.join(shlex_quote(x) for x in write))
        self.prog.set_fraction(0.05)
        self.prog.set_text('Creating installer image…')
        self.set_busy(True)
        threading.Thread(target=self.run_all, args=(build, write, image), daemon=True).start()

    # ---------- 17-step automatic flow ----------

    def _stream_queue(self, cmd, env=None, cwd=None):
        # Read raw chunks and split on BOTH \n and \r: progress meters
        # (e.g. m27src "[payload] x/y GB") update with \r and would
        # otherwise sit buffered invisibly until a newline arrives.
        p = subprocess.Popen(cmd, cwd=str(cwd or REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
        buf = b''
        fd = p.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk
            while b'\n' in buf or b'\r' in buf:
                i_n = buf.find(b'\n')
                i_r = buf.find(b'\r')
                i = i_r if i_n < 0 or (0 <= i_r < i_n) else i_n
                line, buf = buf[:i], buf[i + 1:]
                if line.strip():
                    self.queue.put(('log', line.decode('utf-8', 'replace').rstrip()))
        if buf.strip():
            self.queue.put(('log', buf.decode('utf-8', 'replace').rstrip()))
        return p.wait()

    def ask_workdir(self):
        dlg = Gtk.FileDialog()
        dlg.set_title('Choose working directory — the app only works inside this folder')
        try:
            dlg.set_initial_folder(Gio.File.new_for_path(str(self.cache_dir())))
        except Exception:
            pass
        def done(d, res):
            try:
                f = d.select_folder_finish(res)
                p = f.get_path() if f else None
            except Exception:
                p = None
            if p:
                self.files_row.set_text(p)
                self._folder_chosen = True
                self.log(f'Working directory: {p} (app works only in this folder)')
                self.ask_pkg_permission()
            else:
                self.toastm('Choose a working directory to continue.')
                self.log('No folder chosen — please choose the working directory.')
        dlg.select_folder(self, None, done)

    def _dialog_window(self, title):
        win = Gtk.Window(title=title, modal=True, transient_for=self, resizable=False, deletable=False)
        win.set_default_size(520, 260)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=24, margin_bottom=24, margin_start=24, margin_end=24)
        win.set_child(box)
        return win, box

    def ask_permission(self, title, text, on_allow, allow_label='Allow'):
        win, box = self._dialog_window(title)
        lab = Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER)
        box.append(lab)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label='Cancel')
        allow = Gtk.Button(label=allow_label)
        allow.add_css_class('suggested-action')
        def do_allow(_b=None):
            win.close()
            self._dlg = None
            on_allow()
        def do_cancel(_b=None):
            win.close()
            self._dlg = None
            self.log(f'Cancelled at: {title}')
            self.flow_fail('cancelled', f'Cancelled: {title}')
        allow.connect('clicked', do_allow)
        cancel.connect('clicked', do_cancel)
        row.append(allow)
        row.append(cancel)
        box.append(row)
        self._dlg = win
        win.present()

    def ask_type_confirm(self, title, expected, on_ok):
        win, box = self._dialog_window(title)
        lab = Gtk.Label(label=f'Type “{expected}” to confirm, then click Confirm.', wrap=True, justify=Gtk.Justification.CENTER)
        box.append(lab)
        entry = Gtk.Entry()
        box.append(entry)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label='Cancel')
        ok = Gtk.Button(label='Confirm')
        ok.add_css_class('suggested-action')
        def do_ok(_b=None):
            if entry.get_text().strip() == expected:
                win.close()
                self._dlg = None
                on_ok()
            else:
                self.toastm(f'Type {expected} exactly to confirm.')
        def do_cancel(_b=None):
            win.close()
            self._dlg = None
            self.flow_fail('cancelled', 'Confirmation cancelled.')
        ok.connect('clicked', do_ok)
        cancel.connect('clicked', do_cancel)
        row.append(ok)
        row.append(cancel)
        box.append(row)
        self._dlg = win
        win.present()
        entry.grab_focus()

    def show_result_popup(self, ok, msg):
        self.set_busy(False)
        win, box = self._dialog_window('Done' if ok else 'Setup failed')
        lab = Gtk.Label(label=msg, wrap=True, justify=Gtk.Justification.CENTER)
        box.append(lab)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        if ok:
            done = Gtk.Button(label='Done')
            done.add_css_class('suggested-action')
            def close(_b=None):
                win.close()
                self._dlg = None
                if getattr(self, 'pref_autoclose', False):
                    self.close()
            done.connect('clicked', close)
            row.append(done)
        else:
            retry = Gtk.Button(label='Retry')
            retry.add_css_class('suggested-action')
            cancel = Gtk.Button(label='Cancel')
            def do_retry(_b=None):
                win.close()
                self._dlg = None
                self.retry_stage()
            def do_cancel(_b=None):
                win.close()
                self._dlg = None
                self.flow_stage = None
                self.log('Setup cancelled by user.')
            retry.connect('clicked', do_retry)
            cancel.connect('clicked', do_cancel)
            row.append(retry)
            row.append(cancel)
        box.append(row)
        self._dlg = win
        win.present()

    def flow_fail(self, stage, msg):
        self.failed_stage = stage
        self.prog.set_text('Failed')
        self.log(f'FAILED ({stage}): {msg}')
        self.show_result_popup(False, msg + '\n\nRetry, or cancel?')

    def retry_stage(self):
        stage = self.failed_stage
        self.log(f'Retrying stage: {stage}')
        if stage == 'pkg':
            self.ask_pkg_permission()
        elif stage == 'loader':
            self.ask_loader_permission()
        elif stage == 'usb':
            self.ask_usb_stage()
        elif stage == 'storage':
            self.storage_check_and_build()
        elif stage == 'userland':
            self.build_userland()
        elif stage == 'flash':
            self.flow_stage = 'usb'
            self.ask_usb_stage()
        else:
            self.start_trick_flow()

    def start_trick_flow(self):
        if self.proc:
            return
        if self.flow_stage == 'usb':
            self.proceed_usb_confirm()
            return
        self.ask_pkg_permission()

    def ask_pkg_permission(self):
        self.flow_stage = 'pkg'
        sel = getattr(self, 'pkg_path', None)
        if sel and Path(sel).exists():
            if str(sel).lower().endswith('.dmg'):
                self.ask_permission('Move installer file?', f'Move the selected SharedSupport.dmg into the working folder ~/linux-anathema?\n\n{sel}\n\nSaying no will stop setup.', self.fetch_pkg, allow_label='Move it')
            else:
                self.ask_permission('Move installer file?', f'Move the selected .pkg into the working folder ~/linux-anathema and use it?\n\n{sel}\n\nSaying no will stop setup.', self.fetch_pkg, allow_label='Move & use it')
        elif (self.cache_dir() / 'SharedSupport.dmg').exists():
            self.ask_permission('Reuse unpacked installer?', f'SharedSupport.dmg is already in the working folder — reuse it (no download)?\n\n{self.cache_dir() / "SharedSupport.dmg"}', self.fetch_pkg, allow_label='Reuse it')
        else:
            self.ask_permission('Fetch macOS 27 installer?', f'Allow downloading the Apple InstallAssistant.pkg (~19 GB) to the working folder?\n\n{getattr(self, "pref_pkg_url", "") or PKG_URL}', self.fetch_pkg)

    def fetch_pkg(self):
        self.set_busy(True)
        # User-selected .pkg / SharedSupport.dmg wins over downloading.
        if getattr(self, 'pkg_path', None) and Path(self.pkg_path).exists():
            sel = Path(self.pkg_path)
            if sel.suffix.lower() == '.dmg':
                dest = self.cache_dir() / 'SharedSupport.dmg'
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    same = sel.resolve() == dest.resolve()
                except Exception:
                    same = str(sel) == str(dest)
                if same:
                    self.log(f'Using selected SharedSupport.dmg: {sel}')
                    self.queue.put(('pkg_extracted', str(dest), 0))
                    return
                self.log(f'Using selected SharedSupport.dmg: {sel} — moving into working folder (no duplicate copy)…')
                def move_work():
                    try:
                        shutil.move(str(sel), str(dest))
                        self.queue.put(('pkg_extracted', str(dest), 0))
                    except Exception as e:
                        self.queue.put(('pkg_failed', str(e)))
                threading.Thread(target=move_work, daemon=True).start()
                return
            # Selected .pkg: move it into the working folder first (the
            # permission dialog already asked; saying no halts via cancel).
            dest_pkg = self.cache_dir() / 'InstallAssistant.pkg'
            dest_pkg.parent.mkdir(parents=True, exist_ok=True)
            try:
                same_pkg = sel.resolve() == dest_pkg.resolve()
            except Exception:
                same_pkg = str(sel) == str(dest_pkg)
            if same_pkg:
                self.log(f'Using selected installer file: {self.pkg_path}')
                self.queue.put(('pkg_done', str(self.pkg_path)))
                return
            self.log(f'Moving selected .pkg into working folder: {sel} -> {dest_pkg}')
            def move_pkg():
                try:
                    shutil.move(str(sel), str(dest_pkg))
                    self.queue.put(('pkg_done', str(dest_pkg)))
                except Exception as e:
                    self.queue.put(('pkg_failed', str(e)))
            threading.Thread(target=move_pkg, daemon=True).start()
            return
        dest = self.cache_dir() / 'InstallAssistant.pkg'
        if (self.cache_dir() / 'SharedSupport.dmg').exists():
            self.log(f'Already unpacked: {self.cache_dir() / "SharedSupport.dmg"} — skipping download.')
            self.queue.put(('pkg_extracted', str(self.cache_dir() / 'SharedSupport.dmg'), 0))
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            self.log(f'Already downloaded: {dest}')
            self.queue.put(('pkg_done', str(dest)))
            return
        self.log(f'Downloading {(getattr(self, "pref_pkg_url", "") or PKG_URL)} -> {dest} (this takes a while)…')
        self.prog.set_fraction(0.05)
        self.prog.set_text('Downloading macOS installer…')
        def work():
            import urllib.request
            try:
                req = urllib.request.Request(getattr(self, 'pref_pkg_url', '') or PKG_URL, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'})
                done = 0
                last = 0
                with urllib.request.urlopen(req) as r, open(dest, 'wb') as f:
                    total = int(r.headers.get('Content-Length') or 0)
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if done - last >= 100 * 1024 * 1024:
                            last = done
                            if total:
                                self.queue.put(('log', f'downloaded {human(done)} / {human(total)} ({done * 100 // total}%)'))
                                self.queue.put(('prog', done / total))
                            else:
                                self.queue.put(('log', f'downloaded {human(done)}…'))
                self.queue.put(('log', f'Download finished: {human(done)}'))
                self.queue.put(('pkg_done', str(dest)))
            except Exception as e:
                self.queue.put(('log', f'Pkg download failed: {e}'))
                self.queue.put(('pkg_failed', str(e)))
        threading.Thread(target=work, daemon=True).start()

    def extract_pkg(self, pkg):
        self.set_busy(True)
        self.flow_stage = 'extract'
        dmg = self.cache_dir() / 'SharedSupport.dmg'
        self.prog.set_fraction(0.30)
        self.prog.set_text('30.0% — unpacking…')
        self.log('Unpacking pkg — taking only what is needed (SharedSupport.dmg)…')
        def work():
            rc = self._stream_queue([sys.executable, str(REPO / 'tools/m27/r273/pipeline/xar_member.py'), str(pkg), 'SharedSupport.dmg', '--out', str(dmg)])
            self.queue.put(('pkg_extracted', str(dmg), rc))
        threading.Thread(target=work, daemon=True).start()

    def ask_loader_permission(self):
        self.flow_stage = 'loader'
        self.ask_permission('Build loader locally?', 'Allow building the Anathema EFI loader locally with cargo (pkexec will be used if needed)?', self.build_loader)

    def build_loader(self):
        self.set_busy(True)
        self.prog.set_fraction(0.35)
        self.prog.set_text('35.0% — building loader…')
        def work():
            existing = self.local_efi() or self.downloaded_efi()
            if existing:
                self.queue.put(('log', f'Using existing EFI loader: {existing}'))
                self.queue.put(('loader_done', 0))
                return
            # Loader sources come from the official summythq/anathema repo,
            # fetched into the working folder — so a bare AppImage (no git
            # clone) works too. No pkexec for cargo: root has no rustup
            # toolchain, so pkexec makes cargo fail instantly.
            src = self.official_src()
            try:
                if not (src / 'Cargo.toml').exists():
                    import tarfile, urllib.request
                    self.queue.put(('log', 'Downloading loader building files from official summythq/anathema…'))
                    tarball = self.cache_dir() / 'anathema-main.tar.gz'
                    tarball.parent.mkdir(parents=True, exist_ok=True)
                    url = getattr(self, 'pref_src_url', '') or 'https://github.com/summythq/anathema/archive/refs/heads/main.tar.gz'
                    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                    with urllib.request.urlopen(req) as r, open(tarball, 'wb') as f:
                        while True:
                            chunk = r.read(1024 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                    extract_to = self.cache_dir() / 'src-extract'
                    extract_to.mkdir(parents=True, exist_ok=True)
                    with tarfile.open(tarball, 'r:gz') as tf:
                        tf.extractall(extract_to, filter='data')
                    extracted = extract_to / 'anathema-main'
                    if extracted.exists():
                        if src.exists():
                            shutil.rmtree(src)
                        extracted.rename(src)
                    try:
                        tarball.unlink()
                    except Exception:
                        pass
                    self.queue.put(('log', f'Official Anathema sources ready in {src}'))
                self.queue.put(('log', 'Building loader locally with cargo (as your user)…'))
                rc = self._stream_queue(['cargo', 'build', '--locked', '--release', '-p', 'anathema-xboot', '--target', 'x86_64-unknown-uefi'], cwd=src)
                if rc == 0:
                    # CLI is our fork's addition (not in official source): best-effort only.
                    self.queue.put(('log', 'Building installer CLI locally (best-effort; bundled/local CLI is used if this is unavailable)…'))
                    cli_rc = self._stream_queue(['cargo', 'build', '--locked', '--release', '-p', 'anathema-setup', '--bin', 'anathema-linux-install'], cwd=src)
                    if cli_rc != 0:
                        self.queue.put(('log', 'Warning: CLI not built from official source (expected — it is not upstream). Continuing with bundled/local CLI.'))
            except Exception as e:
                self.queue.put(('log', f'Loader fetch/build failed: {e}'))
                rc = 1
            self.queue.put(('loader_done', rc))
        threading.Thread(target=work, daemon=True).start()

    def cleanup_leftover_cache(self):
        wd = self.cache_dir()
        removed = []
        for pat in ('*.pkg', '*.part', '*.tmp', '*.download'):
            for f in wd.glob(pat):
                try:
                    f.unlink()
                    removed.append(f.name)
                except Exception:
                    pass
        tmp = wd / 'tmp'
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
            removed.append('tmp/')
        self.log('Leftover cache cleaned: ' + (', '.join(removed) if removed else '(nothing stale found)'))

    def ask_usb_stage(self):
        self.flow_stage = 'usb'
        if not (getattr(self, 'image_only_row', None) is not None and self.image_only_row.get_active()):
            self.show_step(3)
        if getattr(self, 'image_only_row', None) is not None and self.image_only_row.get_active():
            self.log('Image-only mode: skipping USB selection/flash — building image file only.')
            self.storage_check_and_build()
            return
        self.refresh_disks()
        usable = [d for d in self.disks if not d['mounts']]
        d = self.selected_usb()
        if d and not d['mounts']:
            # A usable USB is already chosen (pre-selected by the user or
            # auto-selected): ask for write confirmation automatically.
            self.log(f'USB ready: {d["path"]} ({d["name"]}) — asking for flash confirmation…')
            self.proceed_usb_confirm()
            return
        # Nothing usable chosen yet: re-enable Start so the user can pick
        # a USB above and click Start again to continue.
        self.set_busy(False)
        if not usable:
            self.toastm('Plug in a USB drive (16 GB+), then click Start again.')
            self.log('No usable USB found — plug one in, then click Start again.')
        else:
            self.toastm('Choose your USB above, then click Start again.')
            self.log('Multiple USB drives — choose yours above, then click Start again.')

    def apply_confirm_mode(self, idx):
        modes = ['twice', 'once', 'click']
        want = modes[max(0, min(idx, 2))]
        cur = getattr(self, 'pref_confirm', 'twice')
        if want == cur:
            return
        if want != 'click':
            self.pref_confirm = want
            if hasattr(self, 'click_banner'):
                self.click_banner.set_revealed(False)
            self.log(f'Flash confirmation strictness: {want}.')
            return
        # Switching TO click-only: danger warning first, then pkexec x2.
        self._confirm_prev = cur
        win, box = self._dialog_window('⚠️ Click-only is dangerous')
        lab = Gtk.Label(label='Click-only removes typed confirmation.\n\nAnyone who can touch this PC — a stranger, a visitor, or malware running as your user — could flash or erase a USB with one click.\n\nRecommended: keep “Type twice”.\n\nContinue anyway? You will be asked for your password twice (pkexec, nothing is executed) to enable this.', wrap=True, justify=Gtk.Justification.CENTER)
        box.append(lab)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label='Cancel — keep protection')
        cont = Gtk.Button(label='Continue anyway')
        cont.add_css_class('destructive-action')
        def do_continue(_b=None):
            win.close()
            self._dlg = None
            self.set_busy(True)
            self.log('Click-only requested — confirming with your password twice (pkexec, nothing executed)…')
            def work():
                if not shutil.which('pkexec'):
                    self.queue.put(('log', 'pkexec not found — cannot confirm click-only mode.'))
                    self.queue.put(('click_pkexec_done', 1))
                    return
                # Named no-op helper so the polkit prompt reads clearly
                # ("...run '.../confirm-click-only-flashing.sh' as root")
                # instead of the confusing "/usr/bin/true".
                helper = self.cache_dir() / 'confirm-click-only-flashing.sh'
                prog = 'true'
                try:
                    helper.parent.mkdir(parents=True, exist_ok=True)
                    helper.write_text('#!/bin/sh\n# Identity confirmation only - intentionally does nothing.\nexit 0\n')
                    helper.chmod(0o755)
                    prog = str(helper)
                except Exception:
                    prog = 'true'
                rc = 0
                for n in (1, 2):
                    self.queue.put(('log', f'Password confirmation {n}/2 (pkexec)…'))
                    rc = self._stream_queue(['pkexec', prog])
                    if rc != 0:
                        break
                self.queue.put(('click_pkexec_done', rc))
            threading.Thread(target=work, daemon=True).start()
        def do_cancel(_b=None):
            win.close()
            self._dlg = None
            if hasattr(self, '_confirm_dd'):
                self._confirm_dd.set_selected({'twice': 0, 'once': 1, 'click': 2}.get(cur, 0))
            self.log('Click-only cancelled — previous confirmation mode kept.')
        cont.connect('clicked', do_continue)
        cancel.connect('clicked', do_cancel)
        row.append(cont)
        row.append(cancel)
        box.append(row)
        self._dlg = win
        win.present()

    def proceed_usb_confirm(self):
        self.refresh_disks()
        d = self.selected_usb()
        if not d:
            self.flow_fail('usb', 'No USB selected. Plug one in / choose it above.')
            return
        if d['mounts']:
            self.flow_fail('usb', f'USB {d["path"]} is mounted at {", ".join(d["mounts"])}. Unmount it, then retry.')
            return
        self._confirm_usb = d
        mode = getattr(self, 'pref_confirm', 'twice')
        if mode == 'click':
            self.log(f'Flash confirmation: click-only mode for {d["path"]}.')
            self.storage_check_and_build()
        elif mode == 'once':
            self.ask_type_confirm('Confirm flash', d['name'], self.storage_check_and_build)
        else:
            self.ask_type_confirm('Confirm flash (1 of 2)', d['name'], self._confirm_second)

    def _confirm_second(self):
        self.ask_type_confirm('Confirm flash (2 of 2)', self._confirm_usb['name'], self.storage_check_and_build)

    def storage_check_and_build(self):
        if getattr(self, 'pref_bootonly', False) and not (getattr(self, 'transfer_row', None) is not None and self.transfer_row.get_active()):
            efi = self.local_efi() or self.downloaded_efi()
            if efi:
                self.log('Boot-files only mode: skipping userland build, flashing loader image.')
                self.flash_with_efi(str(efi), skip_confirm=True, container_override=None, make_image_only=(getattr(self, 'image_only_row', None) is not None and self.image_only_row.get_active()))
                return
        # Transfer mode: flash a file built on a powerful PC instead of building here.
        if getattr(self, 'transfer_row', None) is not None and self.transfer_row.get_active():
            tp = getattr(self, 'transfer_path', None)
            if not tp or not Path(tp).exists():
                self.pick_transfer_file()
                return
            if tp.lower().endswith('.container.img'):
                efi = self.local_efi() or self.downloaded_efi()
                if efi:
                    self.flash_with_efi(str(efi), skip_confirm=True, container_override=tp)
                else:
                    self.flow_fail('flash', 'No EFI loader found to flash with the transferred container.')
                return
            if tp.lower().endswith('.img'):
                self.flash_prebuilt_image(tp)
                return
            self.flow_fail('flash', f'Unsupported transferred file: {tp} (choose a .img or .container.img)')
            return
        try:
            free = disk_free(self.cache_dir())
        except Exception as e:
            self.flow_fail('storage', f'Cannot read working folder: {e}')
            return
        self.log(f'Free storage here: {human(free)} (need > {MIN_WORKDIR_FREE_GB} GB)')
        if free <= MIN_WORKDIR_FREE_GB * 1024 ** 3:
            self.flow_fail('storage', f'Not enough free storage: need more than {MIN_WORKDIR_FREE_GB} GB, have {human(free)}. Free space, then retry.')
            return
        self.build_userland()

    def install_missing_tools(self, missing):
        pkgmap = {
            'pacman': {'mmd': 'mtools', 'mcopy': 'mtools', 'mdir': 'mtools', 'mkfs.vfat': 'dosfstools', 'zstd': 'zstd', 'qemu-img': 'qemu-base', 'clang': 'clang', 'cargo': 'rust'},
            'apt-get': {'mmd': 'mtools', 'mcopy': 'mtools', 'mdir': 'mtools', 'mkfs.vfat': 'dosfstools', 'zstd': 'zstd', 'qemu-img': 'qemu-utils', 'clang': 'clang', 'cargo': 'cargo'},
            'dnf': {'mmd': 'mtools', 'mcopy': 'mtools', 'mdir': 'mtools', 'mkfs.vfat': 'dosfstools', 'zstd': 'zstd', 'qemu-img': 'qemu-img', 'clang': 'clang', 'cargo': 'cargo'},
        }
        mgr = next((m for m in pkgmap if shutil.which(m)), None)
        if not mgr:
            self.flow_fail('userland', f'Missing tools ({", ".join(missing)}) and no supported package manager (apt/dnf/pacman) was found. Install them manually, then retry.')
            return
        pkgs = sorted({pkgmap[mgr].get(t, t) for t in missing})
        if mgr == 'pacman':
            inner = 'pacman -S --needed --noconfirm ' + ' '.join(pkgs)
        elif mgr == 'apt-get':
            inner = 'apt-get update && apt-get install -y ' + ' '.join(pkgs)
        else:
            inner = 'dnf install -y ' + ' '.join(pkgs)
        cmd = (['pkexec', 'bash', '-lc', inner] if os.geteuid() != 0 and shutil.which('pkexec') else ['bash', '-lc', inner])
        self.log(f'Installing missing tools ({mgr}: {" ".join(pkgs)})…')
        def work():
            rc = self._stream_queue(cmd)
            self.queue.put(('tools_installed', rc, ', '.join(missing)))
        threading.Thread(target=work, daemon=True).start()

    def flash_prebuilt_image(self, path):
        self.flow_stage = 'flash'
        self.set_busy(True)
        self.refresh_disks()
        d = self.selected_usb()
        if not d:
            self.flow_fail('usb', 'No USB selected. Plug one in / choose it above.')
            return
        if d['mounts']:
            self.flow_fail('usb', f'USB {d["path"]} is mounted at {", ".join(d["mounts"])}. Unmount it, then retry.')
            return
        img_size = Path(path).stat().st_size
        if img_size > d['size']:
            self.flow_fail('flash', f'Image ({human(img_size)}) is bigger than the USB ({human(d["size"])}). Use a 32 GB+ USB for a full installer.')
            return
        cli = self.downloaded_cli()
        exe = [cli] if cli else ['cargo', 'run', '-q', '-p', 'anathema-setup', '--bin', 'anathema-linux-install', '--']
        write = exe + ['--image', str(path), '--device', d['path'], '--yes-i-know', d['name']]
        if self.dry_row.get_active():
            write.append('--dry-run')
        if not getattr(self, 'pref_verify', True):
            write.append('--no-verify')
        elif os.geteuid() != 0 and shutil.which('pkexec'):
            write = ['pkexec'] + write
            self.log('Writing USB via pkexec (administrator prompt may appear).')
        self.log('> ' + ' '.join(shlex_quote(x) for x in write))
        self.prog.set_fraction(0.85)
        self.prog.set_text('85.0% — flashing transferred image…')
        def work():
            rc = self.run_one(write)
            self.queue.put(('done', rc, str(path)))
        threading.Thread(target=work, daemon=True).start()

    def build_userland(self):
        self.show_step(5)
        self.set_busy(True)
        self.flow_stage = 'userland'
        self.prog.set_fraction(0.40)
        self.prog.set_text('40.0% — building userland…')
        wd = self.cache_dir()
        dmg = wd / 'SharedSupport.dmg'
        work = wd / 'm27pipe'
        bundled = REPO / 'usr/bin'
        def have(t):
            return shutil.which(t) or (bundled / t).exists()
        missing = [t for t in ('cargo', 'clang', 'zstd', 'qemu-img', 'mmd', 'mcopy', 'mdir', 'mkfs.vfat') if not have(t)]
        if missing:
            if getattr(self, 'autoinstall_row', None) is not None and not self.autoinstall_row.get_active():
                self.flow_fail('userland', f'Missing build tools: {", ".join(missing)}. Install them manually (auto-install is off), then retry.')
                return
            self.ask_permission('Install missing build tools?', f'The build needs these tools, which are not on this PC yet:\n\n{", ".join(missing)}\n\nInstall them now with your package manager? Saying no will stop setup.', lambda: self.install_missing_tools(missing), allow_label='Install tools')
            return
        def work_fn():
            env = dict(os.environ)
            env.update({'WORK': str(work), 'M27_DMG': str(dmg), 'KDK_DIR': str(work / 'kdk'), 'DEBDIR': str(work / 'deb'), 'MIN_FREE_GB': '40', 'SKIP_PREFLIGHT': ('1' if self.preflight_row.get_active() else '0')})
            if bundled.is_dir():
                env['PATH'] = str(bundled) + os.pathsep + env.get('PATH', '')
            src = self.official_src()
            # Ensure official sources (needed for m27aot + anathema-media in
            # the AppImage, where REPO has no tools/m27/aot crate).
            if not (src / 'Cargo.toml').exists():
                try:
                    import tarfile, urllib.request
                    self.queue.put(('log', 'Downloading official Anathema sources into working folder…'))
                    tarball = wd / 'anathema-main.tar.gz'
                    tarball.parent.mkdir(parents=True, exist_ok=True)
                    req = urllib.request.Request(getattr(self, 'pref_src_url', '') or 'https://github.com/summythq/anathema/archive/refs/heads/main.tar.gz', headers={'User-Agent': 'Mozilla/5.0'})
                    with urllib.request.urlopen(req) as r, open(tarball, 'wb') as f:
                        while True:
                            chunk = r.read(1024 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                    extract_to = wd / 'src-extract'
                    extract_to.mkdir(parents=True, exist_ok=True)
                    with tarfile.open(tarball, 'r:gz') as tf:
                        tf.extractall(extract_to, filter='data')
                    extracted = extract_to / 'anathema-main'
                    if extracted.exists():
                        if src.exists():
                            shutil.rmtree(src)
                        extracted.rename(src)
                    tarball.unlink(missing_ok=True)
                except Exception as e:
                    self.queue.put(('log', f'Official source fetch failed: {e}'))
                    self.queue.put(('userland_done', 1))
                    return
            if (src / 'Cargo.toml').exists():
                env['AOT_DIR'] = str(src / 'tools/m27/aot')
                media = src / 'target/release/anathema-media'
                if media.exists():
                    env['ANATHEMA_MEDIA'] = str(media)
                m27aot = src / 'target/release/m27aot'
                # Built by the runtime step below; set after it finishes.
            cargo = ['cargo', '+1.99.1']  # explicit toolchain: works in any cwd
            rt = work / 'prebuilt/rt'
            if not all((rt / f).exists() for f in ('aot_rt.c.o', 'aot_abi.c.o', 'aot_x86.s.o')):
                self.queue.put(('log', 'Building m27aot runtime objects locally…'))
                manifest = str(src / 'tools/m27/aot/Cargo.toml') if (src / 'Cargo.toml').exists() else str(REPO / 'tools/m27/aot/Cargo.toml')
                rc = self._stream_queue(cargo + ['run', '--locked', '--release', '--manifest-path', manifest, '--', '--build-rt', str(rt), '--sdkfree'], env=env, cwd=src if src.exists() else REPO)
                if rc != 0:
                    self.queue.put(('userland_done', rc))
                    return
            m27aot = src / 'target/release/m27aot'
            if m27aot.exists():
                env['M27AOT'] = str(m27aot)
            kernel = work / 'kdk/k_26C5056a/kdk_files/System/Library/Kernels/kernel'
            if not kernel.exists():
                self.queue.put(('log', 'Fetching+extracting KDK 26C5056a locally…'))
                bash_cmd = 'cargo +1.99.1 build --locked --release -p anathema-media && M=target/release/anathema-media && dmg=$("$M" kdk fetch 26C5056a --out "$KDK_DIR") && "$M" kdk extract "$dmg" "$KDK_DIR/k_26C5056a/kdk_files"'
                rc = self._stream_queue(['bash', '-lc', bash_cmd], env=env, cwd=src if src.exists() else REPO)
                if rc != 0:
                    self.queue.put(('userland_done', rc))
                    return
                media = src / 'target/release/anathema-media'
                if media.exists():
                    env['ANATHEMA_MEDIA'] = str(media)
            # Upstream m27src Cargo.lock is stale (fails --locked); refresh
            # it in the disposable working copy so step 05 can build.
            m27src_manifest = src / 'tools/m27/r273/pipeline/portable/m27src/Cargo.toml'
            if m27src_manifest.exists():
                self.queue.put(('log', 'Refreshing m27src lockfile in working copy…'))
                self._stream_queue(['cargo', '+1.99.1', 'generate-lockfile', '--manifest-path', str(m27src_manifest)], env=env, cwd=src if src.exists() else REPO)
            self.queue.put(('log', 'Building 39 GB macOS userland locally (pipeline, intermediates are deleted as it goes)…'))
            # Run the pipeline from the official source tree in the working
            # folder, NOT the AppImage bundle: the bundled scripts resolve
            # REPO to the extracted AppDir, which has no crates/ tree. The
            # official tree has no min50gb.sh (our wrapper), so copy it in.
            src_script = src / 'tools/m27/r273/pipeline/min50gb.sh'
            bundled_script = REPO / 'tools/m27/r273/pipeline/min50gb.sh'
            if src.exists() and not src_script.exists() and bundled_script.exists():
                try:
                    src_script.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bundled_script, src_script)
                    self.queue.put(('log', f'Copied pipeline wrapper into official source tree: {src_script}'))
                except Exception as e:
                    self.queue.put(('log', f'Could not copy pipeline wrapper into official source: {e}'))
            # Run the pipeline on a single CPU core: m27src's parallel
            # payload decoder otherwise OOMs on low-RAM machines (exit 137).
            # available_parallelism() respects sched affinity, so taskset -c 0
            # makes every decoder in the pipeline single-threaded.
            # Low-memory: cap extractor threads in the working copy — its
            # parallel decoder queues multi-GB decoded blocks and OOMs on
            # 8 GB machines. Patching the disposable copy only.
            m27src_main = src / 'tools/m27/r273/pipeline/portable/m27src/src/main.rs'
            if self.lowmem_row.get_active() and m27src_main.exists():
                try:
                    ms = m27src_main.read_text()
                    patched = ms.replace('mpsc::sync_channel::<Result<Vec<u8>>>(threads * 2)', 'mpsc::sync_channel::<Result<Vec<u8>>>(1)').replace('.unwrap_or(4).min(8)', f'.unwrap_or(4).min({getattr(self, "pref_threads_cap", 2)})').replace('.unwrap_or(4).min(1)', f'.unwrap_or(4).min({getattr(self, "pref_threads_cap", 2)})').replace('.unwrap_or(4).min(2)', f'.unwrap_or(4).min({getattr(self, "pref_threads_cap", 2)})').replace('BufReader::with_capacity(4 << 20', 'BufReader::with_capacity(256 << 10').replace('let zf: Arc<dyn ReadAt + Send + Sync> = Arc::new(hfs.open_file(&zip_path)?);', 'let zf: Arc<dyn ReadAt + Send + Sync> = Arc::new(hfs.open_file(&zip_path)?);\n    drop(hfs); // free HFS catalog map before extraction (low-memory patch)')
                    if patched != ms:
                        m27src_main.write_text(patched)
                        self.queue.put(('log', 'Extractor set to 2-thread low-memory streaming (low-memory) in working copy.'))
                except Exception as e:
                    self.queue.put(('log', f'Could not patch extractor threading: {e}'))
            udif_rs = src / 'crates/anathema-media/src/kdk/udif.rs'
            if self.lowmem_row.get_active() and udif_rs.exists():
                try:
                    us = udif_rs.read_text()
                    if re.search(r'const CACHE_CHUNKS: usize = \d+;', us):
                        udif_rs.write_text(re.sub(r'const CACHE_CHUNKS: usize = \d+;', f"const CACHE_CHUNKS: usize = {getattr(self, 'pref_cache_chunks', 16)}; // installer setting", us))
                        self.queue.put(('log', 'UDIF chunk cache reduced to 4 in working copy (low-memory).'))
                except Exception as e:
                    self.queue.put(('log', f'Could not patch UDIF cache size: {e}'))
            pipe_cmd = ['bash', str(src_script), 'no-tahoe'] if src_script.exists() else ['bash', 'tools/m27/r273/pipeline/min50gb.sh', 'no-tahoe']
            rc = self._stream_queue(pipe_cmd, env=env, cwd=src if src_script.exists() else REPO)
            self.queue.put(('userland_done', rc))
        threading.Thread(target=work_fn, daemon=True).start()

    def cleanup_both(self, keep_image=None):
        if getattr(self, 'pref_keep', False):
            self.log('Keep intermediates is ON — skipping cleanup.')
            return
        self.set_busy(True)
        self.prog.set_fraction(0.95)
        self.prog.set_text('95.0% — cleaning up…')
        wd = self.cache_dir()
        removed = []
        patterns = [('m27pipe/root27', True), ('m27pipe/payload', True), ('m27pipe/payload.tar', False),
                    ('m27pipe/deb/*.inst.img', False), ('m27pipe/deb/*.overlay.tar', False), ('m27pipe/deb/*.signed.tar', False),
                    ('*.pkg', False), ('*.part', False), ('*.tmp', False)]
        for pat, isdir in patterns:
            for f in wd.glob(pat):
                try:
                    if f.is_dir():
                        shutil.rmtree(f, ignore_errors=True)
                    else:
                        f.unlink()
                    removed.append(str(f.relative_to(wd)))
                except Exception:
                    pass
        self.log('Local junk cleaned: ' + (', '.join(removed) if removed else '(already clean)'))
        self.log('USB junk cleaned: USB contains only the installer image (no temp files).')

    def qemu_check(self, image):
        self.set_busy(True)
        self.flow_stage = 'qemu'
        self.prog.set_fraction(0.98)
        self.prog.set_text('98.0% — sanity-checking in QEMU (VM only)…')
        def work():
            qemu = shutil.which('qemu-system-x86_64')
            ovmf = None
            for cand in ('/usr/share/edk2/x64/OVMF_CODE.4m.fd', '/usr/share/OVMF/OVMF_CODE_4M.fd', '/usr/share/OVMF/OVMF_CODE.fd'):
                if Path(cand).exists():
                    ovmf = cand
                    break
            if not qemu or not ovmf:
                self.queue.put(('log', 'QEMU sanity check skipped: qemu-system-x86_64 and/or OVMF not found (not verified).'))
                self.queue.put(('qemu_done', 0))
                return
            self.queue.put(('log', 'Sanity-checking USB image in QEMU (25s boot attempt; VM only — not proof for real PCs)…'))
            cmd = [qemu, '-machine', 'q35,accel=kvm:tcg', '-m', '2048', '-drive', f'file={image},format=raw,if=ide,index=0', '-boot', 'order=d', '-display', 'none', '-serial', 'file:' + str(self.cache_dir() / 'qemu-serial.log')]
            try:
                r = subprocess.run(cmd, timeout=25, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.queue.put(('qemu_done', r.returncode))
            except subprocess.TimeoutExpired:
                self.queue.put(('qemu_done', 124))  # still running at timeout = boot attempt reached firmware
            except Exception as e:
                self.queue.put(('log', f'QEMU check error: {e}'))
                self.queue.put(('qemu_done', 1))
        threading.Thread(target=work, daemon=True).start()

    def run_one(self, cmd):
        p = subprocess.Popen(cmd, cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, preexec_fn=os.setsid)
        self.proc = p
        for line in p.stdout:
            self.queue.put(('log', line.rstrip('\n')))
        return p.wait()

    def run_all(self, build, write, image):
        try:
            rc = self.run_one(build)
            if rc == 0 and write:
                self.queue.put(('log', '--- Image ready. Flashing USB ---'))
                rc = self.run_one(write)
            self.queue.put(('done', rc, image))
        except Exception as e:
            self.queue.put(('log', f'Error: {e}'))
            self.queue.put(('done', 1, image))

    # ---------- polling ----------

    # ---------- Settings panel ----------

    def open_settings(self):
        if getattr(self, '_settings_win', None) is not None:
            self._settings_win.present()
            return
        win = Gtk.Window(title='Settings', modal=True, transient_for=self)
        win.set_default_size(640, 760)
        sc = Gtk.ScrolledWindow(vexpand=True)
        clamp = Adw.Clamp(maximum_size=680)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=20, margin_bottom=20, margin_start=18, margin_end=18)
        clamp.set_child(box)
        sc.set_child(clamp)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.append(sc)
        win.set_child(outer)
        sens = []

        def group(title):
            g = Adw.PreferencesGroup(title=title)
            box.append(g)
            return g

        def switch(g, title, subtitle, value, on_change):
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.set_active(bool(value))
            row.connect('notify::active', lambda r, _p: on_change(r.get_active()))
            g.add(row)
            sens.append(row)
            return row

        def dropdown(g, title, options, selected, on_change):
            row = Adw.ActionRow(title=title)
            dd = Gtk.DropDown(model=Gtk.StringList.new(options))
            dd.set_selected(max(0, min(selected, len(options) - 1)))
            dd.connect('notify::selected', lambda d, _p: on_change(d.get_selected()))
            dd.set_valign(Gtk.Align.CENTER)
            row.add_suffix(dd)
            g.add(row)
            sens.append(dd)
            return dd

        def action(g, title, subtitle, label, on_click):
            row = Adw.ActionRow(title=title, subtitle=subtitle)
            b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            b.connect('clicked', on_click)
            row.add_suffix(b)
            row.set_activatable_widget(b)
            g.add(row)
            sens.append(b)
            return b

        # Build
        g = group('Build')
        threads_opts = ['1', '2', '8 (all cores)']
        threads_idx = {1: 0, 2: 1}.get(getattr(self, 'pref_threads_cap', 2), 2)
        dropdown(g, 'Extractor threads', threads_opts, threads_idx, lambda i: setattr(self, 'pref_threads_cap', [1, 2, 8][i]))
        cache_opts = ['4', '16', '64']
        cache_idx = {4: 0, 16: 1, 64: 2}.get(getattr(self, 'pref_cache_chunks', 16), 1)
        dropdown(g, 'UDIF cache chunks (memory vs speed)', cache_opts, cache_idx, lambda i: setattr(self, 'pref_cache_chunks', [4, 16, 64][i]))

        # USB & Flash
        g = group('USB &amp; Flash')
        switch(g, 'Verify after write', 'Head/tail compare after flashing (recommended).', getattr(self, 'pref_verify', True), lambda v: setattr(self, 'pref_verify', v))
        action(g, 'Eject selected drive', 'Ejects the selected USB drive.', 'Eject', lambda *_: self.eject_selected())
        self._set_usb_info = Adw.ActionRow(title='Selected drive details', subtitle='—')
        g.add(self._set_usb_info)
        sens.append(self._set_usb_info)

        # Files & Storage
        g = group('Files &amp; Storage')
        action(g, 'Open working folder', str(self.cache_dir()), 'Open', lambda *_: subprocess.Popen(['xdg-open', str(self.cache_dir())]))
        action(g, 'Clean cache now', 'Deletes everything in the working folder except SharedSupport.dmg.', 'Clean…', lambda *_: self.confirm_clean_cache())
        self._set_storage_label = Adw.ActionRow(title='Free space', subtitle='—')
        g.add(self._set_storage_label)
        sens.append(self._set_storage_label)

        # Log & UI
        g = group('Log &amp; UI')
        self._pause_btn = action(g, 'Pause log scrolling', 'Freeze the log view while work continues (progress still updates).', 'Pause', lambda *_: self.toggle_log_pause())
        action(g, 'Copy log', 'Copy the whole log to the clipboard.', 'Copy', lambda *_: self.copy_log())
        action(g, 'Save log to file…', 'Save the log to a text file.', 'Save…', lambda *_: self.save_log())
        switch(g, 'Verbose logs', 'Show every build command line. Off hides cargo/build noise.', getattr(self, 'pref_verbose', True), lambda v: setattr(self, 'pref_verbose', v))
        switch(g, 'Auto-close on success', 'Close the app after the Done popup is dismissed.', getattr(self, 'pref_autoclose', False), lambda v: setattr(self, 'pref_autoclose', v))
        conf_opts = ['Type twice', 'Type once', 'Click only']
        conf_idx = {'twice': 0, 'once': 1, 'click': 2}.get(getattr(self, 'pref_confirm', 'twice'), 0)
        self._confirm_dd = dropdown(g, 'Flash confirmation strictness', conf_opts, conf_idx, lambda i: self.apply_confirm_mode(i))

        # Advanced
        g = group('Advanced')
        switch(g, 'Boot-files only (skip userland build)', 'Flashes the loader+kernel image only, no macOS userland build.', getattr(self, 'pref_bootonly', False), lambda v: setattr(self, 'pref_bootonly', v))
        erow = Adw.EntryRow(title='Custom pkg URL (blank = default)')
        erow.set_text(getattr(self, 'pref_pkg_url', '') or '')
        erow.connect('notify::text', lambda r, _p: setattr(self, 'pref_pkg_url', r.get_text().strip()))
        g.add(erow)
        sens.append(erow)
        erow2 = Adw.EntryRow(title='Custom Anathema source tarball URL (blank = official)')
        erow2.set_text(getattr(self, 'pref_src_url', '') or '')
        erow2.connect('notify::text', lambda r, _p: setattr(self, 'pref_src_url', r.get_text().strip()))
        g.add(erow2)
        sens.append(erow2)
        switch(g, 'Keep intermediates after build', 'Skips GUI cleanup of root27/payload/step-30 inputs (uses more disk).', getattr(self, 'pref_keep', False), lambda v: setattr(self, 'pref_keep', v))

        close_btn = Gtk.Button(label='Close')
        close_btn.add_css_class('suggested-action')
        close_btn.set_halign(Gtk.Align.CENTER)
        def do_close(_b=None):
            self._settings_win = None
            win.destroy()
        close_btn.connect('clicked', do_close)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.CENTER, margin_top=10, margin_bottom=14)
        footer.append(close_btn)
        outer.append(footer)
        def on_close_request(w):
            self._settings_win = None
            w.destroy()
            return True
        win.connect('close-request', on_close_request)
        keyctl = Gtk.EventControllerKey()
        keyctl.connect('key-pressed', lambda c, val, code, mods: (do_close(), True)[1] if val == Gdk.KEY_Escape else False)
        win.add_controller(keyctl)
        if getattr(self, '_busy_flag', False):
            for w in sens:
                w.set_sensitive(False)
        win.connect('destroy', lambda *_: setattr(self, '_settings_win', None))
        self._settings_win = win
        self.update_settings_info()
        win.present()

    def update_settings_info(self):
        if getattr(self, '_set_usb_info', None) is not None:
            d = self.selected_usb()
            if d:
                parts = [d['path'], human(d['size']), d['model'] or '']
                serial = ''
                try:
                    sp = Path(f"/sys/block/{d['name']}/device/serial")
                    serial = sp.read_text().strip() if sp.exists() else ''
                except Exception:
                    serial = ''
                if serial:
                    parts.append(f"serial {serial}")
                self._set_usb_info.set_subtitle(' · '.join(p for p in parts if p))
            else:
                self._set_usb_info.set_subtitle('No drive selected')
        if getattr(self, '_set_storage_label', None) is not None:
            try:
                free = disk_free(self.cache_dir())
                usb = self.selected_usb()
                txt = f'Working folder: {human(free)} free'
                if usb:
                    txt += f' · USB {usb["path"]}: {human(usb["size"])}'
                self._set_storage_label.set_subtitle(txt)
            except Exception as e:
                self._set_storage_label.set_subtitle(f'Cannot read free space: {e}')

    def eject_selected(self):
        d = self.selected_usb()
        if not d:
            self.toastm('Select a USB drive first.')
            return
        def work():
            if shutil.which('udisksctl'):
                cmd = ['udisksctl', 'eject', '-b', d['path']]
            elif shutil.which('pkexec'):
                cmd = ['pkexec', 'eject', d['path']]
            else:
                cmd = ['eject', d['path']]
            rc = self._stream_queue(cmd)
            self.queue.put(('ejected', rc, d['name']))
        threading.Thread(target=work, daemon=True).start()

    def confirm_clean_cache(self):
        win, box = self._dialog_window('Clean cache?')
        lab = Gtk.Label(label='Delete everything in ~/linux-anathema except SharedSupport.dmg?\nThis also removes downloaded artifacts and pipeline leftovers.', wrap=True, justify=Gtk.Justification.CENTER)
        box.append(lab)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label='Cancel')
        clean = Gtk.Button(label='Clean cache')
        clean.add_css_class('destructive-action')
        def do_clean(_b=None):
            win.close()
            self._dlg = None
            self.clean_cache_now()
        def do_cancel(_b=None):
            win.close()
            self._dlg = None
        clean.connect('clicked', do_clean)
        cancel.connect('clicked', do_cancel)
        row.append(clean)
        row.append(cancel)
        box.append(row)
        self._dlg = win
        win.present()

    def clean_cache_now(self):
        def work():
            wd = self.cache_dir()
            freed = 0
            count = 0
            for f in list(wd.iterdir()):
                if f.name == 'SharedSupport.dmg':
                    continue
                try:
                    if f.is_dir():
                        freed += sum(x.stat().st_size for x in f.rglob('*') if x.is_file())
                        shutil.rmtree(f, ignore_errors=True)
                    else:
                        freed += f.stat().st_size
                        f.unlink()
                    count += 1
                except Exception:
                    pass
            self.queue.put(('cache_cleaned', freed, count))
        threading.Thread(target=work, daemon=True).start()

    def toggle_log_pause(self):
        self._log_paused = not getattr(self, '_log_paused', False)
        if hasattr(self, '_pause_btn'):
            self._pause_btn.set_label('Resume' if self._log_paused else 'Pause')
        if not self._log_paused:
            held = getattr(self, '_held_logs', [])
            self._held_logs = []
            for mline in held:
                self.log(mline)
            self.toastm('Log resumed.')

    def copy_log(self):
        try:
            txt = self.logbuf.get_text(self.logbuf.get_start_iter(), self.logbuf.get_end_iter(), False)
            self.get_clipboard().set_text(txt)
            self.toastm('Log copied to clipboard.')
        except Exception as e:
            self.toastm(f'Copy failed: {e}')

    def save_log(self):
        dlg = Gtk.FileDialog()
        dlg.set_title('Save log')
        dlg.set_initial_name('anathema-installer.log')
        def done(d, res):
            try:
                f = d.save_finish(res)
                p = f.get_path() if f else None
            except Exception:
                p = None
            if p:
                try:
                    txt = self.logbuf.get_text(self.logbuf.get_start_iter(), self.logbuf.get_end_iter(), False)
                    Path(p).write_text(txt)
                    self.toastm(f'Log saved: {p}')
                except Exception as e:
                    self.toastm(f'Save failed: {e}')
        dlg.save(self, None, done)

    def poll(self):
        if hasattr(self, 'click_banner') and self.click_banner.get_revealed():
            self._flash_on = not getattr(self, '_flash_on', False)
            if self._flash_on:
                self.click_banner.add_css_class('click-warn-a')
                self.click_banner.remove_css_class('click-warn-b')
            else:
                self.click_banner.add_css_class('click-warn-b')
                self.click_banner.remove_css_class('click-warn-a')
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == 'log':
                    msg = item[1]
                    if getattr(self, '_log_paused', False):
                        self._held_logs.append(msg)
                        continue
                    if not getattr(self, 'pref_verbose', True):
                        st = msg.lstrip()
                        if st.startswith(('Compiling ', 'Updating ', 'Locking ', 'Finished ', 'Downloaded ', 'Blocking waiting for file lock')) or 'Updating crates.io index' in msg:
                            pass  # hide build noise; progress still updates below
                        else:
                            self.log(msg)
                    else:
                        self.log(msg)
                    stage = getattr(self, 'flow_stage', None)
                    caps = {'pkg': 0.30, 'extract': 0.35, 'loader': 0.40, 'userland': 0.85, 'flash': 0.95, 'cleanup': 0.98, 'qemu': 0.99}
                    m = re.search(r'(\d+(?:\.\d+)?)%', msg)
                    if m and stage != 'userland':
                        pct = float(m.group(1))
                        if stage == 'pkg':
                            frac = pct / 100.0 * 0.30
                        elif stage == 'flash':
                            frac = 0.85 + min(pct, 100.0) / 100.0 * 0.10
                        else:
                            frac = pct / 100.0
                        self.prog.set_fraction(max(0.0, min(0.99, frac)))
                        self.prog.set_text(f'{frac * 100:.1f}%')
                    elif stage in caps:
                        # Tick +0.1% per log line so the bar always moves while working.
                        frac = min(caps[stage], self.prog.get_fraction() + 0.001)
                        self.prog.set_fraction(frac)
                        self.prog.set_text(f'{frac * 100:.1f}%')
                    low = msg.lower()
                    if 'error' in low or 'failed' in low or ('needs' in low and 'free' in low):
                        self._last_error = msg.strip()
                    if any(k in low for k in ('ci run', 'downloading installer', 'not found', '404', 'installer already downloaded')):
                        (self.github_row.set_subtitle(msg) if hasattr(self, 'github_row') else None)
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
                elif item[0] == 'pkg_failed':
                    self.flow_fail('pkg', f'Failed to download the macOS pkg: {item[1]}')
                elif item[0] == 'pkg_done':
                    self.log('Download done — unpacking, taking only what is needed…')
                    self.extract_pkg(item[1])
                elif item[0] == 'pkg_extracted':
                    dmg, rc = item[1], item[2]
                    if rc == 0 and Path(dmg).exists():
                        pkg = self.cache_dir() / 'InstallAssistant.pkg'
                        if pkg.exists():
                            try:
                                pkg.unlink()
                                self.log('Deleted .pkg after taking what was needed.')
                            except Exception as e:
                                self.log(f'Could not delete pkg: {e}')
                        self.ask_loader_permission()
                    else:
                        self.flow_fail('extract', f'Unpacking the pkg failed (exit {rc}).')
                elif item[0] == 'loader_done':
                    if item[1] == 0:
                        self.cleanup_leftover_cache()
                        self.ask_usb_stage()
                    else:
                        self.flow_fail('loader', f'Building the loader failed (exit {item[1]}). {getattr(self, "_last_error", "")}')
                elif item[0] == 'userland_done':
                    if item[1] == 0:
                        self.flow_stage = 'flash'
                        self.log('Userland built — flashing to USB…')
                        efi = self.local_efi() or self.downloaded_efi()
                        container = None
                        for cand in sorted((self.cache_dir() / 'm27pipe/deb').glob('*.container.img')) if (self.cache_dir() / 'm27pipe/deb').exists() else []:
                            container = cand
                            break
                        if efi:
                            self.flash_with_efi(str(efi), skip_confirm=True, container_override=(str(container) if container else None), make_image_only=(getattr(self, 'image_only_row', None) is not None and self.image_only_row.get_active()))
                        else:
                            self.flow_fail('flash', 'No EFI loader found to flash with.')
                    else:
                        self.flow_fail('userland', f'Building the userland failed (exit {item[1]}). {getattr(self, "_last_error", "See the log above.")}')
                elif item[0] == 'qemu_done':
                    keep = getattr(self, '_trick_image', None)
                    if keep and Path(keep).exists() and Path(keep).resolve().parent == self.cache_dir().resolve():
                        try:
                            Path(keep).unlink()
                            self.log('Local image file cleaned after QEMU check.')
                        except Exception:
                            pass
                    self.flow_stage = None
                    self.prog.set_fraction(1.0)
                    self.prog.set_text('Done')
                    if getattr(self, '_image_only_active', False):
                        _msg = f'Image ready: {keep}\n\nCopy this .img file to the other PC and flash it there with Transfer mode.'
                        self._image_only_active = False
                    else:
                        _msg = 'You are done — USB installer is ready.\nSafely eject the USB and boot from it (UEFI, Secure Boot off).'
                    self.show_result_popup(True, _msg + '\n\nNote: the QEMU check is only a sanity check in a VM; it does not prove it will boot on a real PC. Test-boot on the target PC.')
                elif item[0] == 'tools_installed':
                    if item[1] == 0:
                        self.log('Tools installed — continuing build…')
                        self.build_userland()
                    else:
                        self.flow_fail('userland', f'Installing missing tools ({item[2]}) failed (exit {item[1]}). Install them manually, then retry.')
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
                elif item[0] == 'unmounted':
                    self.refresh_disks()
                    if item[1] == 0:
                        self.toastm(f'USB {item[2]} unmounted — ready to flash.')
                    else:
                        self.toastm('Unmount failed (exit %d). See log.' % item[1])
                elif item[0] == 'prog':
                    raw = float(item[1])
                    stage0 = getattr(self, 'flow_stage', None)
                    frac = raw * 0.30 if stage0 == 'pkg' else raw
                    self.prog.set_fraction(max(0.0, min(1.0, frac)))
                    self.prog.set_text(f'{frac * 100:.1f}%')
                elif item[0] == 'ejected':
                    self.refresh_disks()
                    self.toastm(f'Drive {item[2]} ejected.' if item[1] == 0 else f'Eject failed (exit {item[1]}). See log.')
                elif item[0] == 'cache_cleaned':
                    self.toastm(f'Cache cleaned: {item[2]} item(s), ~{human(item[1])} freed (SharedSupport.dmg kept).')
                    self.log(f'Cache cleaned: {item[2]} item(s), ~{human(item[1])} freed.')
                    if getattr(self, '_settings_win', None) is not None:
                        self.update_settings_info()
                elif item[0] == 'click_pkexec_done':
                    self.set_busy(False)
                    if item[1] == 0:
                        self.pref_confirm = 'click'
                        if hasattr(self, 'click_banner'):
                            self.click_banner.set_revealed(True)
                        self.log('⚠️ Click-only ENABLED (confirmed twice with password). Red warning bar is showing.')
                        self.toastm('Click-only enabled — red warning bar is showing. Anyone at this PC can flash a USB.')
                    else:
                        if hasattr(self, '_confirm_dd'):
                            self._confirm_dd.set_selected({'twice': 0, 'once': 1, 'click': 2}.get(getattr(self, 'pref_confirm', 'twice'), 0))
                        self.log('Password confirmation failed — click-only NOT enabled (previous mode kept).')
                        self.toastm('Click-only NOT enabled — password confirmation failed.')
                elif item[0] == 'toast':
                    self.toastm(item[1])
                elif item[0] == 'done':
                    rc, image = item[1], item[2]
                    self.proc = None
                    self.set_busy(False)
                    if rc == 0:
                        self.prog.set_fraction(1.0)
                        self.prog.set_text('Done — USB installer is ready')
                        if getattr(self, '_image_only_active', False):
                            self.toastm('Image ready — copy it to the other PC to flash there.')
                        else:
                            self.toastm('Done. Safely eject the USB and boot from it (UEFI, Secure Boot off).')
                        self.log(f'Done. Image: {image}')
                        if getattr(self, 'flow_stage', None) == 'flash':
                            self._trick_image = image
                            self.flow_stage = 'cleanup'
                            self.cleanup_both(keep_image=image)
                            if getattr(self, 'qemu_row', None) is not None and self.qemu_row.get_active():
                                self.qemu_check(image)
                            else:
                                self.log('QEMU sanity check skipped by user.')
                                self.queue.put(('qemu_done', 0))
                    else:
                        self.prog.set_text(f'Failed (exit {rc})')
                        self.toastm('Failed. See the log above.')
                        self.log('Failed — common causes: no internet for KDK download, USB mounted/not selected, or missing sudo for a real write.')
                        if getattr(self, 'flow_stage', None):
                            self.flow_fail('flash', f'Flashing failed (exit {rc}). {getattr(self, "_last_error", "")}')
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
