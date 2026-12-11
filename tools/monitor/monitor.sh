#!/usr/bin/env bash
# 用法: tools/monitor/monitor.sh <子命令> [参数]
#   sample [CSV]         采一次样，追加一行（systemd timer 每分钟调用）
#   report [选项]        出内存走势报告，默认回看 24 小时
#   help                 看这条说明
#
# 采样只读 /proc 与数据库，不触发业务、不驻留进程。
# 数据默认写 <仓库根>/monitor/mem.csv，超过 5 MB 时按 30 天窗口裁剪。
# 退出码: 0 成功 / 1 报告判定为异常 / 2 参数或环境问题
set -euo pipefail

# ── 路径与常量 ──
HERE=$(cd "$(dirname "$0")" && pwd)
LIB=$HERE/lib
PY=${PY:-$(command -v python3 2>/dev/null || true)}

# ── 函数 ──
usage() {
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    exit 2
}

die() { printf '[fail]  %s\n' "$*" >&2; exit 1; }

# ── main ──
main() {
    local sub=${1:-}
    [ -n "$sub" ] || usage
    shift

    [ -n "$PY" ] || die "找不到 python3"

    case $sub in
        sample)
            if [ $# -gt 0 ]; then
                exec "$PY" "$LIB/sample.py" "$1"
            fi
            exec "$PY" "$LIB/sample.py"
            ;;
        report) exec "$PY" "$LIB/report.py" "$@" ;;
        help | -h | --help) usage ;;
        *) die "未知子命令: $sub（用 --help 看用法）" ;;
    esac
}

main "$@"
