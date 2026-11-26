#!/usr/bin/env python3
"""
rip_iso_windows.py - dump an optical disc (CD/DVD) to an ISO image on Windows.

Usage (run from an Administrator Command Prompt / PowerShell):
    python rip_iso_windows.py D: game.iso

Features:
  * Reads in 2048-byte sectors, so one bad sector doesn't ruin a whole chunk
  * Retries unreadable sectors, then zero-fills them and records them
  * Progress, speed and ETA
  * MD5 / SHA-1 / CRC32 at the end (compare to redump.org)
  * Python standard library only - nothing to install
"""
import argparse
import ctypes
import hashlib
import msvcrt
import os
import shutil
import sys
import time
import zlib
from ctypes import wintypes

SECTOR = 2048
CHUNK_SECTORS = 64                      # 128 KiB per fast read
IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def get_length(f):
    """Ask Windows how big the disc is (bytes). Returns None if unavailable."""
    handle = msvcrt.get_osfhandle(f.fileno())
    length = ctypes.c_longlong(0)
    returned = wintypes.DWORD(0)
    ok = ctypes.windll.kernel32.DeviceIoControl(
        wintypes.HANDLE(handle),
        IOCTL_DISK_GET_LENGTH_INFO,
        None, 0,
        ctypes.byref(length), ctypes.sizeof(length),
        ctypes.byref(returned),
        None,
    )
    return length.value if ok and length.value > 0 else None


def read_sector(src, offset, retries):
    """Try to read one sector, retrying on error. Returns bytes or None."""
    for _ in range(retries):
        try:
            src.seek(offset)
            data = src.read(SECTOR)
            if len(data) == SECTOR:
                return data
            if not data:
                return b""          # genuine end of disc
        except OSError:
            time.sleep(0.05)
    return None


def salvage(src, pos, want, retries, bad, stop_on_bad):
    """Re-read a failed chunk sector by sector, zero-filling bad sectors."""
    out = bytearray()
    for off in range(pos, pos + want, SECTOR):
        data = read_sector(src, off, retries)
        if data == b"":
            break
        if data is None:
            if stop_on_bad:         # size unknown: assume we hit the end
                break
            bad.append(off // SECTOR)
            data = b"\0" * SECTOR
        out += data
    return bytes(out)


def fmt_time(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def rip(drive, out_path, retries, force):
    drive = drive.rstrip(":\\/").upper()
    if len(drive) != 1 or not drive.isalpha():
        sys.exit("Give a drive letter such as D: or E:")
    dev_path = "\\\\.\\" + drive + ":"

    if os.path.exists(out_path) and not force:
        sys.exit(f"{out_path} already exists (use --force to overwrite).")

    try:
        src = open(dev_path, "rb", buffering=0)
    except PermissionError:
        sys.exit("Permission denied. Run this from an Administrator terminal.")
    except OSError as e:
        sys.exit(f"Could not open {drive}: ({e}). Is a disc in the drive?")

    with src:
        total = get_length(src)
        if total:
            print(f"Disc size: {total / 1024**3:.2f} GiB ({total // SECTOR} sectors)")
            out_dir = os.path.dirname(os.path.abspath(out_path))
            free = shutil.disk_usage(out_dir).free
            if free < total:
                sys.exit(f"Not enough free space ({free / 1024**3:.2f} GiB free).")
            if total >= 4 * 1024**3 and os.name == "nt":
                try:
                    vol = ctypes.create_unicode_buffer(32)
                    ctypes.windll.kernel32.GetVolumeInformationW(
                        os.path.splitdrive(os.path.abspath(out_path))[0] + "\\",
                        None, 0, None, None, None, vol, 32)
                    if vol.value.upper() == "FAT32":
                        sys.exit("Output drive is FAT32 (4 GB file limit). Use an NTFS/exFAT drive.")
                except Exception:
                    pass
        else:
            print("Warning: couldn't determine disc size; reading until the end.")

        md5, sha1, crc = hashlib.md5(), hashlib.sha1(), 0
        bad = []
        pos = 0
        start = last_print = time.time()

        with open(out_path, "wb") as dst:
            while total is None or pos < total:
                want = CHUNK_SECTORS * SECTOR
                if total is not None:
                    want = min(want, total - pos)

                try:
                    src.seek(pos)
                    data = src.read(want)
                    if len(data) < want and total is not None:
                        # short read in the middle of the disc: redo carefully
                        data = salvage(src, pos, want, retries, bad, False)
                except OSError:
                    data = salvage(src, pos, want, retries, bad, total is None)

                if not data:
                    break

                dst.write(data)
                md5.update(data)
                sha1.update(data)
                crc = zlib.crc32(data, crc)
                pos += len(data)

                now = time.time()
                if now - last_print >= 0.5:
                    last_print = now
                    speed = pos / max(now - start, 1e-6)
                    if total:
                        eta = (total - pos) / speed if speed else 0
                        msg = (f"\r{pos / total * 100:5.1f}%  {pos / 1024**2:8.0f} MiB  "
                               f"{speed / 1024**2:5.1f} MiB/s  ETA {fmt_time(eta)}  "
                               f"bad sectors: {len(bad)}   ")
                    else:
                        msg = f"\r{pos / 1024**2:8.0f} MiB  {speed / 1024**2:5.1f} MiB/s   "
                    print(msg, end="", flush=True)

    elapsed = time.time() - start
    print(f"\n\nFinished in {fmt_time(elapsed)}: {pos:,} bytes written to {out_path}")
    result = [
        f"File : {os.path.basename(out_path)}",
        f"Size : {pos}",
        f"CRC32: {crc & 0xFFFFFFFF:08x}",
        f"MD5  : {md5.hexdigest()}",
        f"SHA-1: {sha1.hexdigest()}",
    ]
    if bad:
        result.append(f"WARNING: {len(bad)} unreadable sector(s) were zero-filled: "
                      + ", ".join(map(str, bad[:50])) + (" ..." if len(bad) > 50 else ""))
        result.append("This dump is NOT a perfect copy. Clean the disc and try again.")
    else:
        result.append("No read errors. Compare the hashes with redump.org to confirm a perfect dump.")
    print("\n".join(result))

    with open(out_path + ".hashes.txt", "w") as f:
        f.write("\n".join(result) + "\n")


def main():
    ap = argparse.ArgumentParser(description="Rip a CD/DVD to an ISO on Windows.")
    ap.add_argument("drive", help="drive letter of the optical drive, e.g. D:")
    ap.add_argument("output", help="output .iso path")
    ap.add_argument("--retries", type=int, default=5,
                    help="read attempts per bad sector (default 5)")
    ap.add_argument("--force", action="store_true", help="overwrite existing output file")
    args = ap.parse_args()

    if os.name != "nt":
        sys.exit("This script is for Windows. On Linux/macOS use dd or ddrescue.")
    if not is_admin():
        sys.exit("Please run this from an Administrator Command Prompt or PowerShell.")

    rip(args.drive, args.output, args.retries, args.force)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
