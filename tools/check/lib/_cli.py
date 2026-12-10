#!/usr/bin/env python3
"""检查脚本的公共外壳：解析参数、按 `--json` 输出 findings。

每个检查脚本只管「怎么判」，输出格式与退出码都由这里统一：

- `--json` : stdout 打 `{"findings": [...]}`，退出码 0（查出问题也算跑通）
- 默认     : 逐条打到 stderr，有发现返回 1、没有返回 0、参数不对返回 2

文件名以 `_` 开头：它只被同目录的检查脚本 import，不会被当成一条检查。
"""

import json
import sys
from pathlib import Path


def run(check, argv=None):
    argv = list(sys.argv if argv is None else argv)
    as_json = "--json" in argv
    args = [item for item in argv[1:] if item != "--json"]
    if len(args) != 1:
        print(f"用法: {Path(argv[0]).name} [--json] <仓库根>", file=sys.stderr)
        return 2
    root = Path(args[0])
    if not root.is_dir():
        print(f"仓库根不存在: {root}", file=sys.stderr)
        return 2

    findings = check(root)
    if as_json:
        print(json.dumps({"findings": findings}, ensure_ascii=False))
        return 0
    for item in findings:
        print(f"[fail]  {item['file']}:{item['line']}  {item['evidence']}", file=sys.stderr)
    if findings:
        return 1
    print(f"  {Path(argv[0]).stem} 通过")
    return 0
