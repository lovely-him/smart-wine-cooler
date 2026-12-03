#!/usr/bin/env bash
# 用法: tools/bench/bench.sh --backend onnx --det-model <onnx> [--emb-model <onnx>] --images <目录>
#       tools/bench/bench.sh --backend rknn --det-model <rknn> --images <目录>
#   同一份推理代码在宿主机（onnx）与板卡（rknn）上各跑一遍，耗时才可比。
# 本机配置：PY 可覆盖解释器，默认 tools/.venv
# 退出码: 0 跑通 / 2 环境或参数问题
set -euo pipefail

# ── 路径与常量 ──
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PY=${PY:-$ROOT/tools/.venv/bin/python}
SCRIPT=$HERE/lib/bench.py

# ── 函数 ──
usage() {
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    exit 2
}

die() { printf '[fail] %s\n' "$*" >&2; exit 2; }

# ── main ──
main() {
    [ $# -ge 1 ] || usage
    [ -x "$PY" ] || die "缺少解释器: $PY（先建 tools/.venv）"
    "$PY" "$SCRIPT" "$@"
}

main "$@"
