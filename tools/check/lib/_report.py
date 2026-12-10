#!/usr/bin/env python3
"""把 lib 下每个检查跑一遍，合并成一份 findings。只被 `check.sh --json` 调用。

文件名以 `_` 开头：它不是一条检查，是检查入口的聚合器。

用法: _report.py [<仓库根>]
退出码: 0 = 跑完（有问题也算跑完）；2 = 某个检查自身出错
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _checks():
    return sorted(path for path in HERE.glob("*.py") if not path.name.startswith("_"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]).resolve() if argv else HERE.parent.parent

    findings = []
    failed = []
    for script in _checks():
        proc = subprocess.run(
            [sys.executable, str(script), "--json", str(root)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode != 0:
            failed.append(f"{script.name} 退出码 {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}")
            continue
        try:
            findings.extend(json.loads(proc.stdout).get("findings", []))
        except json.JSONDecodeError as exc:
            failed.append(f"{script.name} 输出不是 JSON: {exc}")

    if failed:
        print("\n".join(failed), file=sys.stderr)
        return 2

    print(json.dumps({"root": str(root), "findings": findings}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
