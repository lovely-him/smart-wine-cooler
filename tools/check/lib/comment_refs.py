#!/usr/bin/env python3
"""代码里指别处文档的具体节号的自检。

这类引用（文档名后跟节号）在目标文档一改节号后就烂了，而且读者会被带到
一个已经不成立的段落。判据要自包含，不靠跳转。

只查代码文件；`docs/` 下的文档用自己的页代码引用约定，不归这条管。

用法: comment_refs.py [--json] <仓库根>
退出码: 0 通过（--json 时只表示工具跑通）/ 1 不通过 / 2 参数不对
"""

import json
import re
import sys
from pathlib import Path

# ── 路径与常量 ──
CODE_SUFFIXES = {".py", ".sh", ".ts", ".tsx", ".js", ".jsx", ".c", ".h"}
SKIP_PARTS = {
    ".git",
    ".github",
    "frontend",
    ".venv",
    "__pycache__",
    "node_modules",
    "tmp",
    "vendor",
    "dist",
    "dist-standalone",
}

DOC_SECTION = re.compile(r"[\w./\\-]+\.md\s*(?:§\s*\d|第\s*[\d.]+\s*节)", re.I)


# ── 函数 ──
def check(root: Path) -> list:
    findings = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in CODE_SUFFIXES:
            continue
        if SKIP_PARTS & set(path.relative_to(root).parts):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            matched = DOC_SECTION.search(line)
            if not matched:
                continue
            findings.append(
                {
                    "file": path.relative_to(root).as_posix(),
                    "line": number,
                    "evidence": matched.group(0),
                    "hint": "把判据就地写清，或只留文档名、不指节号",
                }
            )
    return findings


def main(argv) -> int:
    as_json = "--json" in argv
    args = [item for item in argv[1:] if item != "--json"]
    if len(args) != 1:
        print("用法: comment_refs.py [--json] <仓库根>", file=sys.stderr)
        return 2
    findings = check(Path(args[0]))
    if as_json:
        print(json.dumps({"findings": findings}, ensure_ascii=False))
        return 0
    if findings:
        for item in findings:
            print(f"[fail]  {item['file']}:{item['line']}  {item['evidence']}", file=sys.stderr)
        return 1
    print("  代码里没有指向文档节号的引用")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
