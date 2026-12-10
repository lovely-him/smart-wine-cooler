#!/usr/bin/env python3
"""工具目录必须有 shell 入口：`tools/<命令>/` 下没有 `.sh` 就报。

「入口与辅助源码混放」由通用检查管，不在这里重复。

用法: tool_entry.py [--json] <仓库根>
"""

import sys
from pathlib import Path

from _cli import run

TOOLS = Path("tools")


def _tool_dirs(root):
    base = root / TOOLS
    if not base.is_dir():
        return []
    return [item for item in sorted(base.iterdir()) if item.is_dir() and not item.name.startswith(".")]


def check(root):
    findings = []
    for command in _tool_dirs(root):
        if any(command.glob("*.sh")):
            continue
        findings.append(
            {
                "file": command.relative_to(root).as_posix(),
                "line": 1,
                "evidence": f"{command.name}/ 下没有 .sh 入口",
                "hint": "补一个入口脚本，把实现挪进 lib/",
            }
        )
    return findings


def main(argv=None):
    return run(check, argv)


if __name__ == "__main__":
    sys.exit(main())
