#!/bin/bash
# min50gb.sh [no-tahoe|tahoe]   (default: no-tahoe)
#
# Best-effort driver: builds the macOS 27.3 APFS container (step 81 output,
# $DEBDIR/pipe273.container.img), skipping step 82 (qcow2 target disk) and
# the stick/boot steps.
#
# Modes:
#   no-tahoe (default): bypasses the preflight Tahoe check (creates the
#       $WORK/tahoe/.done marker) and skips step 10 (Tahoe stand-ins).
#       Caveat: the root may still contain a few Tahoe stand-ins; a fully
#       Tahoe-free root needs the Mac-side m27aot conversions (NO_TAHOE.md).
#   tahoe: runs step 10 normally.
#
# Space gate: this driver refuses to start below 100 GB free under $WORK.
# Deletions below still reduce the peak (the natural pipeline peak is
# ~75 GiB during steps 30-40: root27 39 GiB + step-30 inputs ~36 GiB).
#
# Deletions:
#   * 27.3 dmg and KDK right after step 05 (not needed later)
#   * $WORK/root27 after step 50
#   * DEBDIR inst.img/overlay/signed and $WORK/payload after step 81
#
# WARNING: unverified. Needs: config ($WORK), M27_DMG (27.3 input),
# AOT_RT_OBJS (prebuilt runtime objects for 40-aot), 7z/dmg2img etc.
set -euo pipefail
cd "$(dirname "$0")"
. ./config.sh
MODE=${1:-no-tahoe}
[ "$MODE" = "tahoe" ] || [ "$MODE" = "no-tahoe" ] || { echo "usage: $0 [no-tahoe|tahoe]"; exit 2; }

# Mandatory 100 GB starting gate (the GUI enforces the same requirement).
MIN_FREE_GB=${MIN_FREE_GB:-100}; export MIN_FREE_GB
avail_gb=$(df -BG "$WORK" | awk 'NR==2 { gsub(/G/, "", $4); print $4 }')
if [ "${avail_gb:-0}" -lt ${MIN_FREE_GB:-100} ]; then
    echo "ERROR: setup blocked: needs ${MIN_FREE_GB:-100} GB free under $WORK (have ${avail_gb:-0} GB). Free space or set WORK to a larger disk." >&2
    exit 1
fi

# bypass the preflight Tahoe check (00/20/50 accept this marker)
if [ "$MODE" = "no-tahoe" ]; then
    mkdir -p "$WORK/tahoe"
    : > "$WORK/tahoe/.done"
fi

echo "=== min50gb: mode=$MODE"
if [ "${SKIP_PREFLIGHT:-0}" = "1" ]; then echo "=== 00-preflight (skipped by GUI)"; else echo "=== 00-preflight"; ./00-preflight.sh; fi

echo "=== 05-src-portable"; ./05-src-portable.sh

# delete the 27.3 dmg and the KDK (not needed after 05 / KDK extraction)
if [ -n "${M27_DMG:-}" ] && [ "$M27_DMG" != "apple" ]; then rm -f "$M27_DMG"; fi
if [ -n "${KDK_DIR:-}" ] && [ -d "$KDK_DIR" ]; then rm -rf "$KDK_DIR"; fi

if [ "$MODE" = "tahoe" ]; then
    echo "=== 10-tahoe-portable"; ./10-tahoe-portable.sh
    # delete the Tahoe stand-ins (no-Tahoe goal / disk)
    rm -rf "$WORK/tahoe_x86" "$WORK/tahoe_x86b" 2>/dev/null || true
else
    echo "=== (skipping 10-tahoe-portable: no-tahoe mode)"
fi

# slim profile (installer): remove heavyweight apps before exports/root/aot when SLIM_PROFILE=1
if [ "${SLIM_PROFILE:-0}" = 1 ]; then
rm -rf "$WORK/root27/System/Applications/Music.app"
rm -rf "$WORK/root27/System/Applications/TV.app"
rm -rf "$WORK/root27/System/Applications/Podcasts.app"
rm -rf "$WORK/root27/System/Applications/Books.app"
rm -rf "$WORK/root27/System/Applications/Photos.app"
rm -rf "$WORK/root27/System/Applications/Maps.app"
rm -rf "$WORK/root27/System/Applications/Freeform.app"
rm -rf "$WORK/root27/System/Applications/Weather.app"
rm -rf "$WORK/root27/System/Applications/Journal.app"
rm -rf "$WORK/root27/System/Applications/News.app"
rm -rf "$WORK/root27/System/Applications/Stocks.app"
rm -rf "$WORK/root27/System/Applications/VoiceMemos.app"
rm -rf "$WORK/root27/System/Applications/Home.app"
rm -rf "$WORK/root27/System/Applications/FindMy.app"
fi
echo "=== 20-exports-portable"; ./20-exports-portable.sh
echo "=== 30-root-portable"; ./30-root-portable.sh
echo "=== 40-aot-portable"; ./40-aot-portable.sh
echo "=== 50-payload-portable"; ./50-payload-portable.sh

# root27 is no longer needed after 50
rm -rf "$WORK/root27"

# Put the tree in tmpfs (needs ~32 GB /dev/shm) so it does not count against disk.
avail_kb=$(df -k /dev/shm 2>/dev/null | awk 'NR==2{print $4}')
if [ "${avail_kb:-0}" -ge 33554432 ]; then
    export TREE=/dev/shm/tree273
    echo "using tmpfs tree: $TREE"
else
    echo "WARNING: /dev/shm too small (~${avail_kb:-0} KB free); tree will use disk"
fi
echo "=== 81-install-host"; ./81-install-host.sh

# delete the step-30 inputs and the payload (no longer needed)
for f in "$DEBDIR"/*.inst.img "$DEBDIR"/*.overlay.tar "$DEBDIR"/*.signed.tar; do
    [ -e "$f" ] && rm -f "$f"
done
if [ -d "$WORK/payload" ]; then rm -rf "$WORK/payload"; fi

echo "done: $DEBDIR/${NAME:-pipe273}.container.img"
