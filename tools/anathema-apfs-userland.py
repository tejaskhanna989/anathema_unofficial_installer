#!/usr/bin/env python3
"""Extract the macOS 27.3 root/userland files from an Apple installer image.

There is no standalone userland download from Apple. The official sources are:
  * InstallAssistant.pkg -> SharedSupport.dmg (what tools/m27/r273/pipeline/fetch_apple.py
    downloads after you type AGREE), or
  * a macOS IPSW (zip) containing the largest .dmg.

This tool takes either a local SharedSupport.dmg path (--dmg) or a URL (--url),
then extracts the macOS root files (APFS userland: System, usr, /System/Library/Filesystems/apfs.fs contents,
APFS framework/tools) onto disk. It needs dmg2img (for UDIF/HFS+ DMGs) and 7z (p7zip).

usage:
  python3 tools/anathema-apfs-userland.py --dmg DIR/SharedSupport.dmg --out DIR
  python3 tools/anathema-apfs-userland.py --url <APPLE_URL> --out DIR
"""
import argparse, os, subprocess, sys, shutil, zipfile
from pathlib import Path

def run(cmd, **kw):
    print('+', ' '.join(cmd), file=sys.stderr)
    r = subprocess.run(cmd, **kw)
    if r.returncode != 0:
        raise SystemExit(r.returncode)

def need(tool):
    if not shutil.which(tool):
        sys.exit(f'{tool} not found. Install it (dmg2img, p7zip).')

def download(url, dest):
    need('curl')
    run(['curl', '-fL', '-C', '-', '-o', str(dest), url])

def extract_dmg_files(dmg, out):
    """Convert UDIF DMG to img (dmg2img) then pull the interesting paths with 7z."""
    need('dmg2img')
    need('7z')
    img = out / (dmg.name.replace('.dmg', '.img'))
    run(['dmg2img', str(dmg), str(img)])
    tool_dir = out / 'extracted'
    tool_dir.mkdir(exist_ok=True)
    patterns = ['*apfs.util*', '*fsck_apfs*', '*newfs_apfs*', '*APFS.framework*',
                 'System/Library/Filesystems/apfs.fs/*', 'System/*', 'usr/*']
    run(['7z', 'x', '-y', str(img), f'-o{tool_dir}'] + patterns)
    return tool_dir

def extract_from_ipsw(dl, out):
    with zipfile.ZipFile(dl) as z:
        dmgs = [n for n in z.namelist() if n.lower().endswith('.dmg')]
        if not dmgs:
            sys.exit('No DMG found in IPSW')
        biggest = max(dmgs, key=lambda n: z.getinfo(n).file_size)
        print(f'extracting {biggest}', file=sys.stderr)
        z.extract(biggest, out)
        dmg = out / biggest
    return extract_dmg_files(dmg, out)

def main():
    ap = argparse.ArgumentParser(description='Extract macOS 27.3 root/userland files from an Apple installer image.')
    ap.add_argument('--dmg', help='Path to a local SharedSupport.dmg, IPSW or zip (with macOS root DMG inside).')
    ap.add_argument('--url', help='Apple CDN URL to an IPSW (zip) or InstallAssistant.pkg.')
    ap.add_argument('--out', required=True, help='Output directory')
    args = ap.parse_args()
    if not (args.dmg or args.url):
        sys.exit('give --dmg or --url')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.dmg:
        if not Path(args.dmg).exists():
            sys.exit(f'no such file: {args.dmg}')
        p = Path(args.dmg)
        if p.suffix in ('.zip', '.ipsw'):
            tool_dir = extract_from_ipsw(p, out)
        else:
            tool_dir = extract_dmg_files(p, out)
        print(f'Done. Check: {tool_dir}')
        print('Note: this extracts APFS userland files, not a bootable macOS 27 userland/root image by itself.')
        return
    url = args.url
    name = url.rstrip('/').split('/')[-1] or 'apple.ipsw'
    dl = out / name
    if not dl.exists():
        download(url, dl)
    if name.endswith(('.ipsw', '.zip')):
        tool_dir = extract_from_ipsw(dl, out)
    else:
        tool_dir = extract_dmg_files(dl, out)
    print(f'Done. Check: {tool_dir}')
    print('Note: this extracts APFS userland files, not a bootable macOS 27 userland/root image by itself.')

if __name__ == '__main__':
    main()
