#!/usr/bin/env bash
# 用法: tools/convert/convert.sh rknn --onnx <in.onnx> --out <out.rknn> [--target rk3588] [--quant-img <目录>]
#       tools/convert/convert.sh augment --images <源目录> --pick 1,3,5 --out <输出目录> [--per-image 10]
#   augment 造 INT8 校准图，rknn 把 ONNX 转成板端模型；两步都在 x86 上跑。
# 本机配置：PY 可覆盖解释器，默认 tools/.venv
# 退出码: 0 跑通 / 2 环境或参数问题 / 其余由底层脚本决定
set -euo pipefail

# ── 路径与常量 ──
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PY=${PY:-$ROOT/tools/.venv/bin/python}

# ── 函数 ──
usage() {
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    exit 2
}

die() { printf '[fail] %s\n' "$*" >&2; exit 2; }

# ── main ──
main() {
    local sub=${1:-}
    [ -n "$sub" ] || usage
    shift
    [ -x "$PY" ] || die "缺少解释器: $PY（先建 tools/.venv）"

    case $sub in
        rknn)    "$PY" "$HERE/lib/convert_onnx.py" "$@" ;;
        augment) "$PY" "$HERE/lib/augment.py" "$@" ;;
        help | -h | --help) usage ;;
        *)       die "未知子命令: $sub（用 --help 看用法）" ;;
    esac
}

main "$@"
