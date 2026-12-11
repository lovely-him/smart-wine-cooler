#!/usr/bin/env python3
"""采一次样，追加一行 CSV。

由 systemd timer 每分钟触发。只读 /proc 与数据库，不触发业务、不驻留进程。
"""

import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("DATA_DIR") or (ROOT / "data"))
DB_PATH = Path(os.environ.get("DB_PATH") or (DATA_DIR / "app.db"))
IMAGE_DIR = Path(os.environ.get("IMAGE_DIR") or (DATA_DIR / "images"))
SERVICE = os.environ.get("MONITOR_SERVICE") or "wine-cooler"

REGION = re.compile(r"^([0-9a-f]+)-[0-9a-f]+ ")
ARENA_ALIGN = 0x4000000
BIG_ANON_KB = 8192
MAX_BYTES = 5 * 1024 * 1024
KEEP_DAYS = 30

HEADER = (
    "ts,iso,rss_mb,vmdata_mb,threads,arena_n,arena_mb,biganon_n,"
    "disk_free_mb,images,obs_total,last_obs_at,restarts"
)


def main_pid():
    try:
        out = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", SERVICE],
            capture_output=True, text=True, timeout=10,
        )
        pid = int(out.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0
    return pid if pid > 0 and Path(f"/proc/{pid}").exists() else 0


def read_status(pid):
    values = {}
    try:
        with open(f"/proc/{pid}/status", encoding="ascii") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmData", "Threads"):
                    values[key] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return values.get("VmRSS", 0), values.get("VmData", 0), values.get("Threads", 0)


def read_mappings(pid):
    arenas = []
    big = 0
    start = None
    try:
        with open(f"/proc/{pid}/smaps", encoding="ascii") as handle:
            for line in handle:
                region = REGION.match(line)
                if region:
                    start = int(region.group(1), 16)
                    continue
                if line.startswith("Anonymous:") and start is not None:
                    kb = int(line.split()[1])
                    if kb >= BIG_ANON_KB:
                        big += 1
                        if start % ARENA_ALIGN == 0:
                            arenas.append(kb)
    except (OSError, ValueError, IndexError):
        pass
    return len(arenas), sum(arenas) // 1024, big


def disk_free_mb():
    try:
        stat = os.statvfs(DATA_DIR)
        return stat.f_bavail * stat.f_frsize // (1024 * 1024)
    except OSError:
        return 0


def count_files():
    total = 0
    try:
        stack = [IMAGE_DIR]
        while stack:
            folder = stack.pop()
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir():
                        stack.append(entry.path)
                    else:
                        total += 1
    except OSError:
        pass
    return total


def read_observations():
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return 0, ""
    try:
        row = conn.execute("SELECT COUNT(*), MAX(finished_at) FROM observation").fetchone()
        return row[0] or 0, row[1] or ""
    except sqlite3.Error:
        return 0, ""
    finally:
        conn.close()


def read_restarts():
    try:
        out = subprocess.run(
            ["systemctl", "show", "-p", "NRestarts", "--value", SERVICE],
            capture_output=True, text=True, timeout=10,
        )
        return int(out.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def rotate(path):
    try:
        if path.stat().st_size <= MAX_BYTES:
            return
    except OSError:
        return
    keep = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [lines[0]] if lines else [HEADER]
    for line in lines[1:]:
        stamp = line.split(",", 1)[0]
        try:
            if datetime.fromtimestamp(float(stamp), timezone.utc) >= keep:
                kept.append(line)
        except ValueError:
            continue
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")


def main():
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "monitor" / "mem.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    pid = main_pid()
    rss, vmdata, threads = read_status(pid) if pid else (0, 0, 0)
    arena_n, arena_mb, big_n = read_mappings(pid) if pid else (0, 0, 0)
    obs_total, last_obs = read_observations()

    row = [
        f"{now.timestamp():.0f}",
        now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        f"{rss // 1024}",
        f"{vmdata // 1024}",
        f"{threads}",
        f"{arena_n}",
        f"{arena_mb}",
        f"{big_n}",
        f"{disk_free_mb()}",
        f"{count_files()}",
        f"{obs_total}",
        last_obs,
        f"{read_restarts()}",
    ]

    fresh = not out_path.exists() or out_path.stat().st_size == 0
    with open(out_path, "a", encoding="utf-8") as handle:
        if fresh:
            handle.write(HEADER + "\n")
        handle.write(",".join(row) + "\n")

    rotate(out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
