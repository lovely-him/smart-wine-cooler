#!/usr/bin/env python3
"""读采样 CSV，出内存走势报告。

判定规则写死，避免主观：
  重启次数增加            → 发生过重启
  拟合斜率 ≥ 5 MB/小时    → 增长中
  其余                    → 稳定
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SLOPE_LIMIT = 5.0
MIN_SPAN_HOURS = 0.5


def load(path):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        sys.exit(f"读不到采样文件 {path}: {exc}")
    if len(lines) < 2:
        sys.exit(f"采样文件 {path} 还没有数据")
    header = lines[0].split(",")
    rows = []
    for line in lines[1:]:
        parts = line.split(",")
        if len(parts) != len(header):
            continue
        row = dict(zip(header, parts))
        try:
            row["ts"] = float(row["ts"])
            for key in ("rss_mb", "vmdata_mb", "threads", "arena_n", "arena_mb",
                        "biganon_n", "disk_free_mb", "images", "obs_total", "restarts"):
                row[key] = int(row[key])
        except (KeyError, ValueError):
            continue
        rows.append(row)
    if not rows:
        sys.exit("采样文件里没有可用数据行")
    return rows


def slope_mb_per_hour(rows):
    if len(rows) < 2:
        return 0.0
    t0 = rows[0]["ts"]
    xs = [(row["ts"] - t0) / 3600.0 for row in rows]
    ys = [float(row["rss_mb"]) for row in rows]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den = sum((x - mean_x) ** 2 for x in xs)
    return num / den if den else 0.0


def fmt_time(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%m-%d %H:%M")


def main():
    parser = argparse.ArgumentParser(description="内存走势报告")
    parser.add_argument("--hours", type=float, default=24.0, help="回看小时数，默认 24")
    parser.add_argument("--path", default=str(ROOT / "monitor" / "mem.csv"))
    parser.add_argument("--jump", type=int, default=100, help="跳变阈值 MB，默认 100")
    args = parser.parse_args()

    rows = load(Path(args.path))
    newest = rows[-1]["ts"]
    cutoff = newest - args.hours * 3600
    window = [row for row in rows if row["ts"] >= cutoff]
    if len(window) < 2:
        sys.exit(f"最近 {args.hours:g} 小时只有 {len(window)} 个采样点，不够出报告")

    first, last = window[0], window[-1]
    peak = max(row["rss_mb"] for row in window)
    slope = slope_mb_per_hour(window)
    span_hours = (last["ts"] - first["ts"]) / 3600.0
    restarts = last["restarts"] - first["restarts"]
    baseline = first["last_obs_at"]
    observed = len(
        {row["last_obs_at"] for row in window if row["last_obs_at"] and row["last_obs_at"] != baseline}
    )

    tail = window[max(0, len(window) * 2 // 3):]
    tail_slope = slope_mb_per_hour(tail) if len(tail) >= 3 else slope

    jumps = [
        (window[index]["ts"], window[index]["rss_mb"] - window[index - 1]["rss_mb"])
        for index in range(1, len(window))
        if abs(window[index]["rss_mb"] - window[index - 1]["rss_mb"]) >= args.jump
    ]

    arena_first = first["arena_n"]
    arena_last = last["arena_n"]
    arena_peak = max(row["arena_n"] for row in window)

    if span_hours < MIN_SPAN_HOURS:
        verdict = f"窗口太短（{span_hours:.2f} 小时），暂不判定"
    elif restarts > 0:
        verdict = "发生过重启"
    elif tail_slope >= SLOPE_LIMIT:
        verdict = "增长中"
    else:
        verdict = "稳定"

    print(f"采样 {len(window)} 点，跨 {span_hours:.1f} 小时"
          f"（{fmt_time(first['ts'])} ~ {fmt_time(last['ts'])}）")
    print(f"RSS        起点 {first['rss_mb']} MB → 终点 {last['rss_mb']} MB   最大 {peak} MB")
    print(f"斜率       全程 {slope:+.1f} MB/小时；最近三分之一 {tail_slope:+.1f} MB/小时"
          f"   → 判定：{verdict}")
    print(f"arena      {arena_first} → {arena_last} 个（峰值 {arena_peak}，"
          f"{first['arena_mb']} MB → {last['arena_mb']} MB）")
    print(f"线程       {first['threads']} → {last['threads']}")
    print(f"重启       {restarts} 次")
    print(f"观察       {observed} 次（最近 {last['last_obs_at'] or '无'}）")
    print(f"磁盘       剩余 {last['disk_free_mb']} MB，图片 {last['images']} 张")

    if jumps:
        detail = "  ".join(f"{fmt_time(stamp)}({delta:+d}MB)" for stamp, delta in jumps[:8])
        print(f"跳变       {len(jumps)} 处超过 {args.jump} MB：{detail}")
    else:
        print(f"跳变       无超过 {args.jump} MB 的单次变化")

    return 0 if verdict in ("稳定",) or verdict.startswith("窗口太短") else 1


if __name__ == "__main__":
    sys.exit(main())
