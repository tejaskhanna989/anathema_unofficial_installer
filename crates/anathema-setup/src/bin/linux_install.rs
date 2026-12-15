//! Linux CLI installer/writer for Anathema boot media.
//!
//! Fast path to set up macOS 27 (loader side) on Linux:
//! - downloads pinned KDK and builds xkernel+xkc.bin (existing anathema-setup logic)
//! - builds an ESP or GPT image
//! - optionally writes the image to a removable USB disk safely
//!
//! Full macOS userspace boot also needs a macOS 27.3 APFS root/target image (separate input).

use anathema_setup::fat32::{self, FileSpec};
use anathema_setup::gpt::{self, PartitionData, PartitionSpec};
use anathema_setup::kernel_files::{self, KernelFiles};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Clone, Debug)]
struct Disk {
    name: String,
    path: String,
    model: String,
    size_bytes: u64,
    tran: String,
    removable: bool,
    mountpoints: Vec<String>,
}

fn main() {
    if let Err(e) = run() {
        eprintln!("error: {e}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let mut args = std::env::args().skip(1).collect::<Vec<_>>();
    if args.iter().any(|a| a == "-h" || a == "--help") { print_help(); return Ok(()); }
    let dry_run = take_flag(&mut args, "--dry-run");
    let no_verify = take_flag(&mut args, "--no-verify");
    let setup_boot = take_flag(&mut args, "--setup-boot");
    let yes_name = take_value(&mut args, "--yes-i-know");
    let image = take_value(&mut args, "--image").map(PathBuf::from);
    let efi = take_value(&mut args, "--efi").map(PathBuf::from);
    let kernel = take_value(&mut args, "--kernel").map(PathBuf::from);
    let xkc = take_value(&mut args, "--xkc").map(PathBuf::from);
    let cache = take_value(&mut args, "--cache").map(PathBuf::from);
    let apfs = take_value(&mut args, "--apfs").map(PathBuf::from);
    let out = take_value(&mut args, "--out").map(PathBuf::from);
    let device = take_value(&mut args, "--device");
    let mode = take_value(&mut args, "--mode").unwrap_or_else(|| "auto".into());
    if !args.is_empty() { return Err(format!("unknown args: {}", args.join(" "))); }

    println!("Anathema Linux installer (fast CLI)");
    println!("- sets up Anathema boot files (xkernel+xkc from pinned KDK)");
    println!("- builds ESP/GPT boot media; can write to USB safely");
    println!("- full macOS 27 userspace boot still needs a macOS 27.3 APFS root image\n");

    let img_path = if let Some(img) = image { img } else {
        let out = out.ok_or("provide --image <file> OR --out <file> with --efi/--setup-boot inputs")?;
        let efi_path = efi.or_else(find_default_efi).ok_or("missing --efi (path to anathema-xboot.efi). Build it with: cargo build --release -p anathema-xboot --target x86_64-unknown-uefi")?;
        let efi = read_file(&efi_path)?;
        let k = if let Some(kernel) = kernel {
            KernelFiles { xkernel: read_file(&kernel)?, xkc: read_file(xkc.as_deref().ok_or("--xkc is required when --kernel is provided")?)? }
        } else if setup_boot || cache.is_some() {
            let cache = cache.unwrap_or_else(default_cache);
            eprintln!("cache: {}", cache.display());
            let mut last = std::time::Instant::now();
            kernel_files::prepare(&cache, available_bytes(&cache), &mut |p, stage| {
                if last.elapsed().as_millis() >= 500 { eprintln!("{:5.1}% {stage}", p * 100.0); last = std::time::Instant::now(); }
            }, &mut |line| eprintln!("{line}"))?
        } else {
            return Err("need --kernel/--xkc, or --setup-boot (downloads pinned KDK), or --cache <dir>".into());
        };
        let files: Vec<FileSpec> = kernel_files::esp_files(&efi, &k);
        let sectors = (200u64 << 20) / fat32::SECTOR;
        let esp_img = fat32::image(&fat32::build(sectors, 0, "ANATHEMA", &files)?, sectors);
        let make_gpt = mode == "gpt" || (mode == "auto" && apfs.is_some());
        if make_gpt {
            let mut parts = vec![PartitionSpec { name: "ESP", type_guid: gpt::ESP_GUID, data: PartitionData::Bytes(&esp_img) }];
            if let Some(apfs) = apfs.as_ref() {
                parts.push(PartitionSpec { name: "anathema-apfs", type_guid: gpt::APPLE_APFS_GUID, data: PartitionData::File(apfs) });
            }
            let mut f = fs::File::create(&out).map_err(|e| format!("cannot create {}: {e}", out.display()))?;
            gpt::write_gpt_image(&mut f, &parts)?;
            println!("wrote GPT image: {} ({} partitions)", out.display(), parts.len());
            if apfs.is_none() { println!("note: no --apfs provided; GPT has ESP only. Add macOS 27.3 APFS root for full userspace boot."); }
        } else {
            fs::write(&out, &esp_img).map_err(|e| format!("cannot write {}: {e}", out.display()))?;
            println!("wrote ESP image: {}", out.display());
            println!("note: ESP boots the Anathema loader/kernel stage. Full macOS 27 userspace needs a separate macOS 27.3 APFS root/target disk.");
        }
        out
    };

    let img_meta = fs::metadata(&img_path).map_err(|e| format!("cannot stat {}: {e}", img_path.display()))?;
    println!("image: {} ({} bytes)", img_path.display(), img_meta.len());

    let Some(device) = device else {
        println!("\nNo --device given. Removable disks:");
        let disks = list_disks()?;
        if disks.is_empty() { println!("  (none found)"); }
        for d in &disks {
            let mounts = if d.mountpoints.is_empty() { "".to_string() } else { format!(" mounts={}", d.mountpoints.join(",")) };
            println!("  {}  {}  {}  {}{}{}", d.path, human(d.size_bytes), d.tran, d.model, if d.removable { " [removable]" } else { "" }, mounts);
        }
        println!("\nWrite command (DESTROYS selected disk):");
        println!("  sudo {} --image {} --device /dev/sdX --yes-i-know sdX", std::env::args().next().unwrap_or_else(|| "anathema-install-linux".into()), img_path.display());
        return Ok(());
    };

    let disk = list_disks()?.into_iter().find(|d| d.path == device || d.name == device).ok_or(format!("device {device} not found as a safe removable disk; use /dev/sdX"))?;
    validate_target(&disk, img_meta.len())?;
    println!("\nABOUT TO ERASE:");
    println!("  device: {}", disk.path);
    println!("  model:  {}", disk.model);
    println!("  size:   {} bytes ({})", disk.size_bytes, human(disk.size_bytes));
    println!("  tran:   {}", disk.tran);
    println!("  mounts: {}", if disk.mountpoints.is_empty() { "(none)".into() } else { disk.mountpoints.join(", ") });
    println!("  image:  {} ({} bytes)", img_path.display(), img_meta.len());
    if dry_run { println!("\n--dry-run: no data written."); return Ok(()); }
    if !is_root() { return Err("writing a block device requires root (use sudo)".into()); }
    let expected = disk.name.clone();
    let confirm = yes_name.ok_or("refusing to write without --yes-i-know <disk-name> (e.g. --yes-i-know sdb)".to_string())?;
    if confirm != expected { return Err(format!("confirmation '{}' did not match '{}'; nothing written", confirm, expected)); }
    write_image(&img_path, &disk, !no_verify)?;
    println!("write complete: {}", disk.path);
    Ok(())
}

fn print_help() {
    println!("Usage:");
    println!("  anathema-install-linux --setup-boot --efi target/x86_64-unknown-uefi/release/anathema-xboot.efi --out anathema-boot.img");
    println!("  anathema-install-linux --efi BOOTX64.EFI --kernel xkernel --xkc xkc.bin --out anathema-boot.img");
    println!("  anathema-install-linux --image anathema-boot.img [--device /dev/sdX --yes-i-know sdX] [--dry-run]");
    println!("  anathema-install-linux --setup-boot --efi BOOTX64.EFI --out disk.img --apfs macos273-root.apfs --mode gpt");
    println!("\nOptions:");
    println!("  --setup-boot         Download pinned KDK and build xkernel+xkc.bin (macOS 27 boot files)");
    println!("  --cache DIR          Cache dir for KDK/build (default: ~/.cache/anathema)");
    println!("  --efi PATH           anathema-xboot.efi (auto-detected if built in repo)");
    println!("  --apfs PATH          Raw macOS 27.3 APFS root image to include in GPT image");
    println!("  --mode esp|gpt|auto  Output image type (auto: gpt when --apfs given)");
    println!("  --no-verify          Skip head/tail verify after writing (not recommended)");
    println!("\nSafety: refuses non-removable/non-usb disks, mounted/system targets, image size mismatch.");
    println!("Requires explicit --yes-i-know <sdX> and root to write. Use --dry-run first.");
}

fn take_flag(args: &mut Vec<String>, name: &str) -> bool { if let Some(i) = args.iter().position(|a| a == name) { args.remove(i); true } else { false } }
fn take_value(args: &mut Vec<String>, name: &str) -> Option<String> { let i = args.iter().position(|a| a == name)?; args.remove(i); if i < args.len() { Some(args.remove(i)) } else { None } }
fn read_file(p: &Path) -> Result<Vec<u8>, String> { fs::read(p).map_err(|e| format!("cannot read {}: {e}", p.display())) }
fn is_root() -> bool { fs::read_to_string("/proc/self/status").ok().and_then(|s| s.lines().find(|l| l.starts_with("Uid:")).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse::<u32>().ok())).unwrap_or(1) == 0 }
fn human(bytes: u64) -> String { let b = bytes as f64; if b >= 1024.0*1024.0*1024.0 { format!("{:.1} GiB", b/(1024.0*1024.0*1024.0)) } else if b >= 1024.0*1024.0 { format!("{:.1} MiB", b/(1024.0*1024.0)) } else { format!("{} B", bytes) } }
fn default_cache() -> PathBuf { std::env::var_os("XDG_CACHE_HOME").map(PathBuf::from).or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".cache"))).unwrap_or_else(|| PathBuf::from(".cache")).join("anathema") }
fn find_default_efi() -> Option<PathBuf> {
    let here = std::env::current_exe().ok().and_then(|p| p.parent().map(|p| p.to_path_buf()));
    let mut cands = vec![];
    if let Some(h) = here { cands.push(h.join("anathema-xboot.efi")); cands.push(h.join("../anathema-xboot.efi")); }
    cands.push(PathBuf::from("target/x86_64-unknown-uefi/release/anathema-xboot.efi"));
    cands.push(PathBuf::from("anathema-xboot.efi"));
    cands.into_iter().find(|p| p.is_file())
}
fn available_bytes(path: &Path) -> u64 {
    let p = if path.exists() { path.to_path_buf() } else { path.parent().unwrap_or(Path::new(".")).to_path_buf() };
    let out = Command::new("df").args(["-B1","--output=avail"]).arg(&p).output().ok();
    out.and_then(|o| String::from_utf8(o.stdout).ok()).and_then(|s| s.lines().nth(1).and_then(|l| l.trim().parse::<u64>().ok())).unwrap_or(u64::MAX/2)
}
fn list_disks() -> Result<Vec<Disk>, String> {
    let mut out = Vec::new();
    for ent in fs::read_dir("/sys/block").map_err(|e| format!("cannot read /sys/block: {e}"))? {
        let ent = ent.map_err(|e| e.to_string())?;
        let name = ent.file_name().to_string_lossy().into_owned();
        let whole_sd = name.starts_with("sd") && name.len() == 3;
        let mmc = name.starts_with("mmcblk") && !name.contains('p');
        let nvme = name.starts_with("nvme") && !name.contains('p');
        if !(whole_sd || mmc || nvme) { continue; }
        let path = format!("/dev/{name}");
        if !Path::new(&path).exists() { continue; }
        let rm = read_trim(&format!("/sys/block/{name}/removable")).unwrap_or_default() == "1";
        let tran = read_trim(&format!("/sys/block/{name}/device/transport")).unwrap_or_else(|| if mmc { "mmc".into() } else { String::new() });
        let model = read_trim(&format!("/sys/block/{name}/device/model")).unwrap_or_default().replace('\u{0}', "");
        let size_sectors: u64 = read_trim(&format!("/sys/block/{name}/size")).unwrap_or_else(|| "0".into()).parse().unwrap_or(0);
        let size_bytes = size_sectors * 512;
        let mountpoints = mountpoints_for(&name);
        if !rm && tran != "usb" && tran != "mmc" { continue; }
        out.push(Disk { name, path, model, size_bytes, tran, removable: rm, mountpoints });
    }
    out.sort_by(|a,b| a.name.cmp(&b.name));
    Ok(out)
}
fn read_trim(p: &str) -> Option<String> { fs::read_to_string(p).ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty()) }
fn mountpoints_for(name: &str) -> Vec<String> {
    let mut out = Vec::new();
    let Ok(mounts) = fs::read_to_string("/proc/mounts") else { return out; };
    for line in mounts.lines() {
        let mut parts = line.split_whitespace();
        let src = parts.next().unwrap_or(""); let mp = parts.next().unwrap_or("");
        if src.starts_with(&format!("/dev/{name}")) { out.push(mp.to_string()); }
    }
    out
}
fn validate_target(disk: &Disk, image_bytes: u64) -> Result<(), String> {
    if ["sda","sdb","sdc"].contains(&disk.name.as_str()) { return Err(format!("{} is deny-listed for safety; pass an explicit removable USB disk", disk.path)); }
    if !disk.removable && disk.tran != "usb" && disk.tran != "mmc" { return Err(format!("{} is not marked removable/usb/mmc; refusing", disk.path)); }
    if !disk.mountpoints.is_empty() { return Err(format!("{} has mounted partitions: {}; unmount first", disk.path, disk.mountpoints.join(", "))); }
    for mp in ["/", "/boot", "/boot/efi", "/home"] {
        let src = Command::new("findmnt").args(["-nro","SOURCE","--target",mp]).output().ok().and_then(|o| String::from_utf8(o.stdout).ok()).unwrap_or_default();
        if src.contains(&disk.name) { return Err(format!("{} backs {mp}; refusing", disk.path)); }
    }
    if image_bytes > disk.size_bytes { return Err(format!("image ({} bytes) does not fit on {} ({} bytes)", image_bytes, disk.path, disk.size_bytes)); }
    if image_bytes < 128*1024*1024 { return Err("image is smaller than 128 MiB; refusing".into()); }
    Ok(())
}
fn write_image(image: &Path, disk: &Disk, verify: bool) -> Result<(), String> {
    let status = Command::new("dd").arg(format!("if={}", image.display())).arg(format!("of={}", disk.path)).args(["bs=4M","conv=fsync","oflag=direct","status=progress"]).status().map_err(|e| format!("failed to run dd: {e}"))?;
    if !status.success() { return Err(format!("dd failed: {status}")); }
    let _ = Command::new("sync").status();
    let _ = Command::new("blockdev").args(["--rereadpt", &disk.path]).status();
    if !verify { println!("verify skipped (--no-verify)"); return Ok(()); }
    let mut img = fs::File::open(image).map_err(|e| e.to_string())?;
    let img_len = img.metadata().map_err(|e| e.to_string())?.len();
    let chunk = (64 * 1024 * 1024u64).min(img_len) as usize;
    let mut head = vec![0u8; chunk]; img.read_exact(&mut head).map_err(|e| e.to_string())?;
    let mut tail = vec![0u8; chunk];
    use std::io::{Seek, SeekFrom};
    img.seek(SeekFrom::End(-(chunk as i64))).map_err(|e| e.to_string())?; img.read_exact(&mut tail).map_err(|e| e.to_string())?;
    let mut dev = fs::File::open(&disk.path).map_err(|e| format!("cannot reopen {} for verify: {e}", disk.path))?;
    let mut dhead = vec![0u8; chunk]; dev.read_exact(&mut dhead).map_err(|e| e.to_string())?;
    let mut dtail = vec![0u8; chunk]; dev.seek(SeekFrom::End(-(chunk as i64))).map_err(|e| e.to_string())?; dev.read_exact(&mut dtail).map_err(|e| e.to_string())?;
    if head != dhead { return Err("VERIFY FAILED: head differs".into()); }
    if tail != dtail { return Err("VERIFY FAILED: tail differs".into()); }
    println!("verified first/last {} bytes", chunk);
    Ok(())
}
