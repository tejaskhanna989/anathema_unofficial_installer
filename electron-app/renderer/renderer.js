const $ = (id) => document.getElementById(id);
let WORKDIR = '~/Chandramahira';
let step = 0;
let disks = [];
let selectedDisk = null;
let pkgPath = null;
let transferPath = null;
let running = false;
let logPaused = false;
let heldLogs = [];
let verbose = true;
let progressPct = 0;
let stageCap = 100;
let flashTimer = null;
let lastCfg = null;
let selectedMode = 'preinstalled';

function showPage(i) {
  step = Math.max(0, Math.min(6, i));
  document.querySelectorAll('.page').forEach((el) => el.classList.toggle('active', Number(el.dataset.page) === step));
  $('backBtn').style.visibility = step > 0 ? 'visible' : 'hidden';
  $('skipBtn').style.visibility = step < 2 ? 'visible' : 'hidden';
  $('nextBtn').style.visibility = step < 6 ? 'visible' : 'hidden';
}
function setProgress(pct, text) {
  progressPct = Math.max(0, Math.min(100, pct));
  $('progressBar').style.width = progressPct + '%';
  $('progressText').textContent = text || (progressPct.toFixed(1) + '%');
}
function appendLog(line) {
  if (logPaused) { heldLogs.push(line); return; }
  if (!verbose) {
    const st = line.trimStart();
    if (/^(Compiling|Updating|Locking|Finished|Downloaded|Blocking waiting)/.test(st) || line.includes('Updating crates.io index')) return;
  }
  const el = $('logView');
  el.textContent += line + '\n';
  el.scrollTop = el.scrollHeight;
}
function setRunning(on) {
  running = on;
  $('nextBtn').disabled = on;
  $('backBtn').disabled = on;
  $('skipBtn').disabled = on;
}

let modalResolve = null;
let modalInputNeeded = false;
function showModal({ title, text, input = false, okLabel = 'OK', cancelLabel = 'Cancel', okClass = '' }) {
  return new Promise((resolve) => {
    $('modalTitle').textContent = title;
    $('modalText').textContent = text;
    $('modalInput').classList.toggle('hidden', !input);
    $('modalInput').value = '';
    $('modalOk').textContent = okLabel;
    $('modalOk').className = 'pill-btn ' + okClass;
    $('modalCancel').textContent = cancelLabel;
    $('modal').classList.remove('hidden');
    modalResolve = resolve;
    modalInputNeeded = input;
    if (input) setTimeout(() => $('modalInput').focus(), 50);
  });
}
$('modalOk').addEventListener('click', () => {
  const v = $('modalInput').value.trim();
  $('modal').classList.add('hidden');
  const r = modalResolve; modalResolve = null;
  if (r) r(modalInputNeeded ? v : true);
});
$('modalCancel').addEventListener('click', () => {
  $('modal').classList.add('hidden');
  const r = modalResolve; modalResolve = null;
  if (r) r(false);
});
$('modalCopyLog').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(($('logView') ? $('logView').textContent : '') || '');
    $('modalCopyLog').textContent = 'Copied!';
    setTimeout(() => { const b=$('modalCopyLog'); if(b) b.textContent='Copy log'; }, 1200);
  } catch (e) {
    $('modalCopyLog').textContent = 'Copy failed';
    setTimeout(() => { const b=$('modalCopyLog'); if(b) b.textContent='Copy log'; }, 1200);
  }
});
async function askPermission(title, text, okLabel = 'Allow') {
  return showModal({ title, text, okLabel, cancelLabel: 'Cancel' });
}
async function askTypeConfirm(title, expected) {
  let v = await showModal({ title, text: `Type “${expected}” to confirm, then click Confirm.`, input: true, okLabel: 'Confirm' });
  while (v && v !== expected) {
    $('modalInput').value = '';
    v = await showModal({ title, text: `Type “${expected}” exactly to confirm.`, input: true, okLabel: 'Confirm' });
  }
  return !!v;
}

function updateSelectedLabel() {
  const el = $('selectedLabel');
  if ($('imageOnlySw') && $('imageOnlySw').checked) {
    el.textContent = 'Image-only mode: no USB needed — output is ~/Chandramahira/chandramahira-usb-flash-ready.img';
    el.style.color = '';
    el.style.fontWeight = '600';
    const info0 = $('usbInfoLabel');
    if (info0) info0.textContent = 'Image-only mode — no USB will be flashed';
    return;
  }
  if (selectedDisk) {
    el.textContent = `✓ Selected: ${selectedDisk.path} (${selectedDisk.name})`;
    el.style.color = '#1d1d1f';
    el.style.fontWeight = '600';
  } else {
    el.textContent = 'No drive selected — plug in a USB and click Refresh.';
    el.style.color = '';
    el.style.fontWeight = '';
  }
  const info = $('usbInfoLabel');
  if (info) {
    info.textContent = selectedDisk ? `${selectedDisk.path} · ${selectedDisk.model || 'USB Disk'} · ${(selectedDisk.size / 1e9).toFixed(1)} GB` : 'No drive selected';
  }
}

async function refreshDisks() {
  disks = await window.api.listDisks();
  const list = $('diskList');
  list.innerHTML = '';
  if (!disks.length) {
    list.innerHTML = '<div class="row"><div><div class="row-title">No USB drive detected</div><div class="row-sub">Plug in a 32 GB+ USB drive, then click Refresh.</div></div></div>';
    selectedDisk = null;
  } else {
    const usable = disks.filter((d) => !d.mounts.length);
    if (!selectedDisk || !disks.some((d) => d.name === selectedDisk.name)) {
      selectedDisk = usable.length === 1 ? usable[0] : disks[0];
    }
    for (const d of disks) {
      const row = document.createElement('div');
      row.className = 'disk-row' + (selectedDisk && d.name === selectedDisk.name ? ' selected' : '');
      row.innerHTML = `<div class="row-title">USB drive (${d.name})</div><div class="row-sub">${d.path} • ${(d.size / 1e9).toFixed(1)} GB • ${d.model || 'USB Disk'}${d.mounts.length ? ' • mounted: ' + d.mounts.join(', ') : ''}</div>`;
      row.addEventListener('click', () => {
        selectedDisk = d;
        document.querySelectorAll('.disk-row').forEach((r) => r.classList.remove('selected'));
        row.classList.add('selected');
        updateSelectedLabel();
      });
      list.appendChild(row);
    }
  }
  updateSelectedLabel();
  updateStorageLabel();
}

function updateStorageLabel() {
  const el = $('storageLabel');
  if (!el) return;
  el.textContent = `Working folder: ${WORKDIR}`;
}

async function proceedUsb() {
  if ($('imageOnlySw').checked) {
    appendLog('Image-only mode: skipping USB selection/flash confirmation.');
    return true;
  }
  await refreshDisks();
  const d = selectedDisk;
  if (!d) { await showModal({ title: 'No USB selected', text: 'Plug in a USB drive (32 GB+) and select it above.', okLabel: 'OK', cancelLabel: 'Cancel' }); return false; }
  if (d.mounts.length) { await showModal({ title: 'USB is mounted', text: `USB ${d.path} is mounted at ${d.mounts.join(', ')}. Unmount it (button below / drive menu), then retry.`, okLabel: 'OK', cancelLabel: 'Cancel' }); return false; }
  if ($('drySw') && $('drySw').checked) {
    appendLog('Dry run: skipping typed flash confirmation (nothing will be erased).');
    return true;
  }
  const mode = $('confirmSel') ? $('confirmSel').value : 'twice';
  window.__confirmMode = mode;
  if (mode === 'click') {
    appendLog(`Flash confirmation: click-only mode for ${d.path}.`);
    return true;
  }
  if (mode === 'once') {
    return await askTypeConfirm('Confirm flash', d.name);
  }
  const first = await askTypeConfirm('Confirm flash (1 of 2)', d.name);
  if (!first) return false;
  return await askTypeConfirm('Confirm flash (2 of 2)', d.name);
}

function collectCfg() {
  return {
    transferPath: $('transferSw').checked ? transferPath : null,
    pkgPath,
    pkgUrl: $('pkgUrlInput').value.trim(),
    srcUrl: $('srcUrlInput').value.trim(),
    imageOnly: $('imageOnlySw').checked,
    dryRun: $('drySw').checked,
    qemu: $('qemuSw').checked,
    verify: $('verifySw').checked,
    lowmem: $('lowmemSw').checked,
    autoinstall: $('autoinstallSw').checked,
    skipPreflight: $('preflightSw').checked,
    bootOnly: $('bootonlySw').checked,
    slimApps: [...document.querySelectorAll('.remove-app:checked')].map((el) => el.value),
    lowDisk: $('lowDiskSw').checked,
    keepIntermediates: $('keepSw').checked,
    threadsCap: Number($('threadsSel').value),
    cacheChunks: Number($('cacheSel').value),
    usb: selectedDisk ? { name: selectedDisk.name, path: selectedDisk.path } : null,
    mode: selectedMode,
  };
}

async function runFlow() {
  if (running) { appendLog('Already running — ignoring duplicate start.'); return; }
  const cfg = collectCfg();
  lastCfg = cfg;
  setRunning(true);
  showPage(6);
  setProgress(1, 'Setting up…');
  try {
    const res = await window.api.startFlow(cfg);
    if (res.ok) {
      const msg = cfg.imageOnly
        ? `Image ready: ${res.image}\n\nCopy this .img file to the other PC and flash it there with Transfer mode.\n\n${res.qemuNote || ''}`
        : `You are done — USB installer is ready.\n\n${res.qemuNote || ''}\nSafely eject the USB and boot from it (UEFI, Secure Boot off).`;
      await showModal({ title: 'Done', text: msg, okLabel: 'Done', cancelLabel: 'Close' });
      if ($('autocloseSw').checked) window.api.windowClose();
    } else {
      // main.js already logged "FAILED: <error>" for this flow; don't print it twice.
      const retry = await showModal({ title: 'Setup failed', text: `${res.error || 'Unknown error'}\n\nRetry, or cancel?`, okLabel: 'Retry', cancelLabel: 'Cancel' });
      if (retry) { setRunning(false); return runFlow(); }
    }
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    appendLog('FAILED: ' + msg);
    const retry = await showModal({ title: 'Setup failed', text: `${msg}\n\nRetry, or cancel?`, okLabel: 'Retry', cancelLabel: 'Cancel' });
    if (retry) { setRunning(false); return runFlow(); }
  } finally {
    setRunning(false);
  }
}

async function cardNext() {
  if (running) return;
  if (step === 0) { showPage(1); return; }
  if (step === 1) { showPage(2); return; }
  if (step === 2) {
    if ($('transferSw').checked) {
      if (!transferPath) { await pickTransfer(); return; }
      showPage(3);
      return;
    }
    showPage(3);
    return;
  }
  if (step === 3) { showPage(4); return; }
  if (step === 4) { showPage(5); return; }
  if (step === 5) {
    const ok = await proceedUsb();
    if (ok && await ensureSourcePermission()) runFlow();
  }
}

async function ensureSourcePermission() {
  if ($('transferSw').checked) return true;
  const hasDmg = pkgPath ? true : await window.api.hasDmg().catch(() => false);
  if (pkgPath || hasDmg) return true;
  appendLog('No installer file selected and no SharedSupport.dmg in the working folder — asking permission to download.');
  return askPermission('Fetch macOS 27 installer?', `Allow downloading the Apple InstallAssistant.pkg (~19 GB) to the working folder?\n\n${$('pkgUrlInput').value.trim() || 'https://swcdn.apple.com/content/downloads/14/21/142-81311-A_95T7MUXHJI/cs1e1tighchvfvkr9nds7jeljkl08cf1e5/InstallAssistant.pkg'}`, 'Allow');
}

async function pickPkg() {
  const p = await window.api.selectFiles('pkg');
  if (p) { pkgPath = p; $('pkgLabel').textContent = p; appendLog('Selected macOS installer file: ' + p); }
}
async function pickTransfer() {
  const p = await window.api.selectFiles('transfer');
  if (p) { transferPath = p; $('transferSw').previousElementSibling; appendLog('Transferred file selected: ' + p); }
  else { $('transferSw').checked = false; appendLog('Transfer file picker cancelled — transfer mode off.'); }
}

window.api.onLog((line) => {
  appendLog(line);
  if (running && progressPct < stageCap) setProgress(Math.min(stageCap, progressPct + 0.1));
});
window.api.onProgress((p) => {
  stageCap = p.cap != null ? p.cap : 100;
  setProgress(p.pct, p.text);
});

$('nextBtn').addEventListener('click', cardNext);
$('backBtn').addEventListener('click', () => { if (!running) showPage(step - 1); });
$('skipBtn').addEventListener('click', () => {
  if (running) return;
  if (step === 0) showPage(1);
  else if (step === 1) showPage(2);
});
$('selectPkgBtn').addEventListener('click', pickPkg);
$('transferSw').addEventListener('change', (e) => { if (e.target.checked && !transferPath) pickTransfer(); });
$('imageOnlySw').addEventListener('change', () => {
  $('diskList').classList.toggle('usb-dim', $('imageOnlySw').checked);
  updateSelectedLabel();
});
function applyModeVisibility() {
  const row = $('bootonlyRow');
  if (row) row.style.display = ($('modeSetup') && $('modeSetup').checked) ? 'none' : '';
}
function selectMode(mode) {
  selectedMode = mode;
  const pre = $('modePreinstalled');
  const setup = $('modeSetup');
  if (pre) pre.checked = (mode === 'preinstalled');
  if (setup) setup.checked = (mode === 'setup');
  applyModeVisibility();
}
$('modePreinstalled').addEventListener('change', () => selectMode('preinstalled'));
$('modeSetup').addEventListener('change', () => selectMode('setup'));
applyModeVisibility();
$('refreshBtn').addEventListener('click', refreshDisks);
$('unmountBtn').addEventListener('click', async () => {
  if (!selectedDisk) { await showModal({ title: 'No drive selected', text: 'Select a USB drive first.', okLabel: 'OK', cancelLabel: 'Cancel' }); return; }
  const btn = $('unmountBtn');
  btn.disabled = true;
  const oldText = btn.textContent;
  btn.textContent = 'Unmounting…';
  appendLog(`Unmounting ${selectedDisk.path} (re-checking mounts)…`);
  const res = await window.api.unmount(selectedDisk.path).catch((e) => ({ ok: false, lines: [String(e)] }));
  for (const line of (res.lines || [])) appendLog(line);
  await refreshDisks();
  btn.disabled = false;
  btn.textContent = oldText;
  if (res.ok) {
    appendLog(res.already ? `${selectedDisk.path} was already unmounted.` : `${selectedDisk.path} unmounted successfully.`);
  } else {
    await showModal({ title: 'Unmount failed', text: `${selectedDisk.path} is still mounted at ${(res.remaining || []).join(', ') || 'unknown'}:\n\n${(res.lines || []).join('\n')}\n\nClose any file manager/terminal using the drive, then try again.`, okLabel: 'OK', cancelLabel: 'Cancel' });
  }
});
$('tlClose').addEventListener('click', () => window.api.windowClose());
$('tlMin').addEventListener('click', () => window.api.windowMinimize());
$('tlMax').addEventListener('click', () => window.api.windowMaximize());
$('gearBtn').addEventListener('click', () => { $('settings').classList.remove('hidden'); updateStorageLabel(); updateSelectedLabel(); });
$('settingsClose').addEventListener('click', () => $('settings').classList.add('hidden'));
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (!$('settings').classList.contains('hidden')) $('settings').classList.add('hidden');
    else if (!$('modal').classList.contains('hidden')) $('modalCancel').click();
  }
});
$('openFolderBtn').addEventListener('click', () => window.api.openFolder(WORKDIR));
$('ejectBtn').addEventListener('click', async () => {
  if (!selectedDisk) { await showModal({ title: 'No drive selected', text: 'Select a USB drive first.', okLabel: 'OK', cancelLabel: 'Cancel' }); return; }
  const code = await window.api.eject(selectedDisk.path);
  await refreshDisks();
  appendLog(code === 0 ? 'Drive ejected: ' + selectedDisk.path : `Eject failed (exit ${code}) — try Unmount drive on the USB step first.`);
});
$('cleanCacheBtn').addEventListener('click', async () => {
  const ok = await showModal({ title: 'Clean cache?', text: 'Delete everything in ~/Chandramahira except SharedSupport.dmg?', okLabel: 'Clean cache', cancelLabel: 'Cancel', okClass: 'primary' });
  if (!ok) return;
  const r = await window.api.cleanCache(WORKDIR);
  appendLog(`Cache cleaned: ${r.count} item(s), ~${(r.freed / 1e9).toFixed(1)} GB freed (SharedSupport.dmg kept).`);
  updateStorageLabel();
});
$('logPauseBtn').addEventListener('click', () => {
  logPaused = !logPaused;
  $('logPauseBtn').textContent = logPaused ? 'Resume' : 'Pause';
  if (!logPaused) {
    for (const line of heldLogs) appendLog(line);
    heldLogs = [];
  }
});
$('copyLogBtn').addEventListener('click', async () => {
  await navigator.clipboard.writeText($('logView').textContent);
  appendLog('Log copied to clipboard.');
});
$('saveLogBtn').addEventListener('click', async () => {
  const p = await window.api.saveLog($('logView').textContent);
  if (p) appendLog('Log saved: ' + p);
});
$('verboseSw').addEventListener('change', (e) => { verbose = e.target.checked; });
$('confirmSel').addEventListener('change', async (e) => {
  const want = e.target.value;
  const cur = window.__confirmMode || 'twice';
  if (want !== 'click') {
    window.__confirmMode = want;
    if (want !== 'click') { $('banner').classList.add('hidden'); stopFlash(); }
    appendLog('Flash confirmation strictness: ' + want);
    return;
  }
  const ok = await showModal({ title: '⚠️ Click-only is dangerous', text: 'Click-only removes typed confirmation.\n\nAnyone who can touch this PC — a stranger, a visitor, or malware running as your user — could flash or erase a USB with one click.\n\nRecommended: keep “Type twice”.\n\nContinue anyway? You will be asked for your password twice (pkexec, nothing is executed) to enable this.', okLabel: 'Continue anyway', cancelLabel: 'Cancel — keep protection', okClass: 'primary' });
  if (!ok) { e.target.value = cur; appendLog('Click-only cancelled — previous confirmation mode kept.'); return; }
  appendLog('Click-only requested — confirming with your password twice (pkexec, nothing executed)…');
  const r = await window.api.pkexecConfirm();
  if (r && r.ok) {
    window.__confirmMode = 'click';
    $('banner').classList.remove('hidden');
    startFlash();
    appendLog('⚠️ Click-only ENABLED (confirmed twice with password). Red warning bar is showing.');
  } else {
    e.target.value = cur;
    appendLog('Password confirmation failed — click-only NOT enabled (previous mode kept).');
  }
});
function startFlash() {
  stopFlash();
  let on = false;
  flashTimer = setInterval(() => {
    on = !on;
    $('banner').classList.toggle('warn-b', on);
  }, 500);
}
function stopFlash() { if (flashTimer) { clearInterval(flashTimer); flashTimer = null; } $('banner').classList.remove('warn-b'); }
window.__confirmMode = 'twice';
// ---- Personalisation prefs: theme (light/dark/auto), glass/blur sliders, persisted ----
const UI_DEFAULTS = { blurPx: 28, glassPct: 52, glassBlurPx: 30, glassSatPct: 170, subtextDark: 62, textDark: 88, borderPct: 60, panelRadiusPx: 18, inputRadiusPx: 8, cardWidthPx: 800, densityPct: 100, logFsPx: 12, animSpeedPct: 100, cardRadiusPx: 28, btnRadiusPx: 40, shadowPct: 28, brightPct: 96, fontPct: 100, groupPct: null, accent: '#0a84ff', themeMode: 'auto', animations: true, glassMelt: 150 };
let uiPrefs = { ...UI_DEFAULTS };
try { const stored = JSON.parse(localStorage.getItem('anathema.ui.prefs') || '{}'); uiPrefs = { ...UI_DEFAULTS, ...stored }; } catch {}
// migrate old select-based prefs (blur: "28px", glassAlpha: 0.52)
if (uiPrefs.blur) { const n = parseInt(uiPrefs.blur, 10); if (!Number.isNaN(n)) uiPrefs.blurPx = n; delete uiPrefs.blur; }
if (uiPrefs.glassAlpha != null) { uiPrefs.glassPct = Math.round(parseFloat(uiPrefs.glassAlpha) * 100); delete uiPrefs.glassAlpha; }

let systemDark = false;
function effectiveTheme(d) { return (d.themeMode === 'dark' || (d.themeMode === 'auto' && systemDark)) ? 'dark' : 'light'; }
function subtextColor(darkPct) {
  // 0 -> pale grey #9a9aa2, 62 (default) -> #4f4f58, 100 -> near-black #26262c
  const v = Math.round(154 - (darkPct / 100) * 116);
  return `rgb(${v},${v},${v + 6})`;
}
function setVal(id, text) { const el = $(id); if (el) el.textContent = text; }
function setSlider(id, v) { const el = $(id); if (el && document.activeElement !== el) el.value = String(v); }
function applyUiPrefs() {
  const r = document.documentElement.style;
  const d = { ...UI_DEFAULTS, ...uiPrefs };
  r.setProperty('--bg-blur', d.blurPx + 'px');
  r.setProperty('--bg-bright', String(d.brightPct / 100));
  const ga = d.glassPct / 100;
  r.setProperty('--glass-alpha', String(ga));
  r.setProperty('--glass-alpha-2', String((d.groupPct != null ? d.groupPct : Math.round(ga * 100) - 10) / 100));
  r.setProperty('--glass-blur', d.glassBlurPx + 'px');
  r.setProperty('--glass-sat', String(d.glassSatPct / 100));
  r.setProperty('--accent', d.accent);
  r.setProperty('--border-alpha', String(d.borderPct / 100));
  r.setProperty('--panel-radius', d.panelRadiusPx + 'px');
  r.setProperty('--input-radius', d.inputRadiusPx + 'px');
  r.setProperty('--card-width', d.cardWidthPx + 'px');
  r.setProperty('--density', String(d.densityPct / 100));
  r.setProperty('--log-fs', d.logFsPx + 'px');
  r.setProperty('--anim-speed', String(d.animSpeedPct / 100));
  r.setProperty('--card-radius', d.cardRadiusPx + 'px');
  r.setProperty('--btn-radius', d.btnRadiusPx >= 40 ? '999px' : d.btnRadiusPx + 'px');
  r.setProperty('--shadow-alpha', String(d.shadowPct / 100));
  document.body.style.zoom = String(d.fontPct / 100);
  document.body.classList.toggle('no-anim', d.animations === false);
  const theme = effectiveTheme(d);
  const darkMode = theme === 'dark';
  document.body.classList.toggle('theme-dark', darkMode);
  document.body.classList.toggle('theme-light', !darkMode);
  if (darkMode) { const v = Math.min(238, Math.round(150 + d.subtextDark * 0.8)); r.setProperty('--subtext', `rgb(${v},${v},${v + 4})`); const mv = Math.min(242, Math.round(120 + d.textDark * 1.15)); r.setProperty('--main-text', `rgb(${mv},${mv},${mv + 4})`); }
  else { r.setProperty('--subtext', subtextColor(d.subtextDark)); const mv = Math.max(10, Math.round(190 - d.textDark * 1.8)); r.setProperty('--main-text', `rgb(${mv},${mv},${mv + 3})`); }
  document.querySelectorAll('[data-theme-mode]').forEach((b) => b.classList.toggle('active', b.dataset.themeMode === (d.themeMode || 'auto')));
  const bg = document.getElementById('bg');
  if (bg) { const want = '../assets/wall.png'; if (bg.dataset.theme !== theme) { bg.dataset.theme = theme; bg.src = want; } bg.style.display = ''; }
  if ($('accentSel')) $('accentSel').value = d.accent;
  if ($('animSw')) $('animSw').checked = d.animations !== false;
  setSlider('uiBlurRange', d.blurPx); setVal('uiBlurVal', d.blurPx + 'px');
  setSlider('uiGlassRange', d.glassPct); setVal('uiGlassVal', d.glassPct + '%');
  setSlider('uiGlassBlurRange', d.glassBlurPx); setVal('uiGlassBlurVal', d.glassBlurPx + 'px');
  setSlider('uiGlassSatRange', d.glassSatPct); setVal('uiGlassSatVal', d.glassSatPct + '%');
  setSlider('uiGlassMeltRange', d.glassMelt); setVal('uiGlassMeltVal', d.glassMelt + '%');
  setSlider('uiSubtextRange', d.subtextDark); setVal('uiSubtextVal', d.subtextDark + '%');
  setSlider('uiRadiusRange', d.cardRadiusPx); setVal('uiRadiusVal', d.cardRadiusPx + 'px');
  setSlider('uiBtnRadiusRange', d.btnRadiusPx); setVal('uiBtnRadiusVal', d.btnRadiusPx >= 40 ? 'pill' : d.btnRadiusPx + 'px');
  setSlider('uiShadowRange', d.shadowPct); setVal('uiShadowVal', d.shadowPct + '%');
  setSlider('uiBrightRange', d.brightPct); setVal('uiBrightVal', d.brightPct + '%');
  setSlider('uiFontRange', d.fontPct); setVal('uiFontVal', d.fontPct + '%');
  setSlider('uiGroupRange', d.groupPct != null ? d.groupPct : Math.max(10, d.glassPct - 10)); setVal('uiGroupVal', (d.groupPct != null ? d.groupPct : Math.max(10, d.glassPct - 10)) + '%');
  setSlider('uiTextRange', d.textDark); setVal('uiTextVal', d.textDark + '%');
  setSlider('uiBorderRange', d.borderPct); setVal('uiBorderVal', d.borderPct + '%');
  setSlider('uiPanelRange', d.panelRadiusPx); setVal('uiPanelVal', d.panelRadiusPx + 'px');
  setSlider('uiInputRange', d.inputRadiusPx); setVal('uiInputVal', d.inputRadiusPx + 'px');
  setSlider('uiWidthRange', d.cardWidthPx); setVal('uiWidthVal', d.cardWidthPx + 'px');
  setSlider('uiDensityRange', d.densityPct); setVal('uiDensityVal', d.densityPct + '%');
  setSlider('uiLogFsRange', d.logFsPx); setVal('uiLogFsVal', d.logFsPx + 'px');
  setSlider('uiAnimSpeedRange', d.animSpeedPct); setVal('uiAnimSpeedVal', d.animSpeedPct + '%');
  if ($('accentColor')) $('accentColor').value = d.accent;
}
function saveUiPrefs() { try { localStorage.setItem('anathema.ui.prefs', JSON.stringify(uiPrefs)); } catch {} }
function bindSlider(id, key) {
  const el = $(id); if (!el) return;
  el.addEventListener('input', () => { uiPrefs[key] = Number(el.value); applyUiPrefs(); saveUiPrefs(); });
}
bindSlider('uiBlurRange', 'blurPx');
bindSlider('uiGlassRange', 'glassPct');
bindSlider('uiGlassBlurRange', 'glassBlurPx');
bindSlider('uiGlassSatRange', 'glassSatPct');
bindSlider('uiGlassMeltRange', 'glassMelt');
bindSlider('uiSubtextRange', 'subtextDark');
bindSlider('uiRadiusRange', 'cardRadiusPx');
bindSlider('uiBtnRadiusRange', 'btnRadiusPx');
bindSlider('uiShadowRange', 'shadowPct');
bindSlider('uiBrightRange', 'brightPct');
bindSlider('uiFontRange', 'fontPct');
bindSlider('uiGroupRange', 'groupPct');
$('accentSel').addEventListener('change', (e) => { uiPrefs.accent = e.target.value; applyUiPrefs(); saveUiPrefs(); });
$('animSw').addEventListener('change', (e) => { uiPrefs.animations = e.target.checked; applyUiPrefs(); saveUiPrefs(); });
document.querySelectorAll('[data-theme-mode]').forEach((btn) => {
  btn.addEventListener('click', () => { uiPrefs.themeMode = btn.dataset.themeMode; applyUiPrefs(); saveUiPrefs(); });
});
if (window.api && window.api.systemDark) window.api.systemDark().then((dark) => { systemDark = !!dark; applyUiPrefs(); }).catch(() => {});
if (window.api && window.api.onThemeUpdated) window.api.onThemeUpdated((dark) => { systemDark = !!dark; applyUiPrefs(); });
try { const mq = window.matchMedia('(prefers-color-scheme: dark)'); const onMq = (e) => { systemDark = e.matches; applyUiPrefs(); }; if (mq.addEventListener) mq.addEventListener('change', onMq); } catch {}
bindSlider('uiTextRange', 'textDark');
bindSlider('uiBorderRange', 'borderPct');
bindSlider('uiPanelRange', 'panelRadiusPx');
bindSlider('uiInputRange', 'inputRadiusPx');
bindSlider('uiWidthRange', 'cardWidthPx');
bindSlider('uiDensityRange', 'densityPct');
bindSlider('uiLogFsRange', 'logFsPx');
bindSlider('uiAnimSpeedRange', 'animSpeedPct');
if ($('accentColor')) $('accentColor').addEventListener('input', (e) => { uiPrefs.accent = e.target.value; applyUiPrefs(); saveUiPrefs(); });
const GLASS_PRESETS = {
  solid: { glassPct: 96, glassBlurPx: 30, glassSatPct: 120, groupPct: 90 },
  frostedGlass: { glassPct: 40, glassBlurPx: 20, glassSatPct: 150, groupPct: null },
  mica: { glassPct: 60, glassBlurPx: 25, glassSatPct: 160, groupPct: null },
  appleLiquidGlass: { glassPct: 85, glassBlurPx: 45, glassSatPct: 200, groupPct: null, glassMelt: 150 },
};
const GLASS_PRESET_OPTS = {
  solid: [],
  frostedGlass: ['uiGlassBlurRange'],
  mica: ['uiGlassRange'],
  appleLiquidGlass: ['uiBlurRange', 'uiGlassRange', 'uiGlassBlurRange', 'uiGlassSatRange', 'uiGlassMeltRange'],
};
function applyGlassPreset(presetKey) {
  const pr = GLASS_PRESETS[presetKey];
  if (!pr) return;
  Object.assign(uiPrefs, pr);
  if (uiPrefs.glassMelt == null) uiPrefs.glassMelt = 150;
  applyUiPrefs();
  saveUiPrefs();
  const opts = GLASS_PRESET_OPTS[presetKey] || [];
  document.querySelectorAll('.glass-opt').forEach((row) => {
    const input = row.querySelector('input');
    if (!input) return;
    row.style.display = opts.includes(input.id) ? '' : 'none';
  });
}
document.querySelectorAll('[data-preset]').forEach((btn) => {
  btn.addEventListener('click', () => { applyGlassPreset(btn.dataset.preset); appendLog('Glass preset applied: ' + btn.dataset.preset + '.'); });
});
$('uiResetBtn').addEventListener('click', async () => {
  const ok = await showModal({ title: 'Reset UI customisation?', text: 'Restore all Personalisation values to defaults (real Settings like build/flash options are untouched).', okLabel: 'Reset UI', cancelLabel: 'Cancel' });
  if (!ok) return;
  uiPrefs = { ...UI_DEFAULTS };
  try { localStorage.removeItem('anathema.ui.prefs'); } catch {}
  applyUiPrefs(); saveUiPrefs();
  appendLog('UI customisation reset to defaults.');
});
// settings tabs: Settings / Personalisation
document.querySelectorAll('[data-settings-tab]').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-settings-tab]').forEach((b) => b.classList.toggle('active', b === btn));
    document.querySelectorAll('[data-settings-panel]').forEach((panel) => panel.classList.toggle('hidden', panel.dataset.settingsPanel !== btn.dataset.settingsTab));
  });
});
applyUiPrefs();
$('workdirLabel').textContent = WORKDIR;
$('folderLabel').textContent = WORKDIR;
window.api.workdir().then((d) => { WORKDIR = d; $('workdirLabel').textContent = d; $('folderLabel').textContent = d; });
showPage(0);
refreshDisks();
