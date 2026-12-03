#!/usr/bin/env python3
"""工具目录与脚本形态自检。

三条规则共用一个脚本，findings 里各自带 `rule` 字段区分：
- R-STRUCT-02  tools/<命令>/ 必须有 .sh 入口；其余 .py 放 lib/
- R-STRUCT-03  带 main() 的 .sh 必须 set -euo pipefail 且以 main "$@" 收尾；
               不带 main() 的被 source 库不许自己 set -euo（会污染调用方）
- R-DEP-02     用到第三方包就必须在同级或上级目录有 requirements.txt

用法: scripts_shape.py [--json] <仓库根>
退出码: 0 通过（--json 时只表示工具跑通）/ 1 不通过 / 2 参数不对
"""

import ast
import json
import re
import sys
from pathlib import Path

# ── 路径与常量 ──
TOOLS = Path("tools")
SKIP_PARTS = {".venv", "__pycache__", "node_modules", "tmp", "vendor", "assets", "data", "models"}
SHELL_FILES_INSIDE = {".git", ".github", "frontend", ".venv", "__pycache__", "node_modules", "tmp", "vendor"}

MAIN_DEF = re.compile(r"^main\s*\(\)")
MAIN_CALL = re.compile(r"^main\s+\"?\$@\"?")
STRICT = "set -euo pipefail"


# ── 函数 ──
def _finding(rule: str, file: Path, line: int, evidence: str, hint: str) -> dict:
    return {"rule": rule, "file": file.as_posix(), "line": line, "evidence": evidence, "hint": hint}


def _tool_dirs(root: Path):
    base = root / TOOLS
    if not base.is_dir():
        return []
    return [item for item in sorted(base.iterdir()) if item.is_dir() and not item.name.startswith(".")]


def check_tool_shape(root: Path) -> list:
    """R-STRUCT-02：目录形态。"""
    findings = []
    for command in _tool_dirs(root):
        has_entry = any(command.glob("*.sh"))
        for script in sorted(command.glob("*.py")):
            if script.stem.startswith("_"):
                continue
            if not has_entry:
                findings.append(
                    _finding(
                        "R-STRUCT-02",
                        script,
                        1,
                        f"{command.name}/ 下只有 {script.name}，没有 .sh 入口",
                        "在该目录补一个同名 .sh 入口，把 Python 挪进 lib/",
                    )
                )
            else:
                findings.append(
                    _finding(
                        "R-STRUCT-02",
                        script,
                        1,
                        f"{script.name} 平铺在 {command.name}/ 下",
                        f"挪进 {command.name}/lib/，入口只留 .sh",
                    )
                )
    return findings


def check_shell(root: Path) -> list:
    """R-STRUCT-03：入口三段式，被 source 的库不设 strict。"""
    findings = []
    for path in sorted(root.rglob("*.sh")):
        parts = path.relative_to(root).parts
        if SHELL_FILES_INSIDE & set(parts):
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        has_main = any(MAIN_DEF.match(line) for line in lines)
        has_strict = any(STRICT in line for line in lines)
        if has_main:
            if not has_strict:
                findings.append(
                    _finding("R-STRUCT-03", path, 1, "有 main() 但没有 set -euo pipefail", "在文件头补上")
                )
            if not any(MAIN_CALL.match(line) for line in lines):
                findings.append(
                    _finding("R-STRUCT-03", path, len(lines), "有 main() 但没有 main \"$@\" 收尾", "文件末尾写 main \"$@\"")
                )
        elif has_strict:
            findings.append(
                _finding(
                    "R-STRUCT-03",
                    path,
                    1,
                    "没有 main() 却被 set -euo pipefail 罩住",
                    "被 source 的库不设 strict，否则会改掉调用方的 shell 选项",
                )
            )
    return findings


def _top_level_imports(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def _has_requirements(path: Path, root: Path) -> bool:
    while True:
        if any(path.glob("requirements*.txt")):
            return True
        if path == root or path.parent == path:
            return False
        path = path.parent


def check_deps(root: Path) -> list:
    """R-DEP-02：第三方包要能在同级或上级的 requirements 里找到。"""
    local = {item.name for item in root.iterdir() if item.is_dir()}
    findings = []
    for directory in _tool_dirs(root) + [root / "server"]:
        if not directory.is_dir():
            continue
        third = set()
        scripts = list(directory.glob("*.py")) + list(directory.glob("lib/*.py"))
        for script in scripts:
            if SKIP_PARTS & set(script.parts):
                continue
            third |= _top_level_imports(script)
        third -= set(sys.stdlib_module_names) | local | {"server", "tools"}
        if third and not _has_requirements(directory, root):
            findings.append(
                _finding(
                    "R-DEP-02",
                    scripts[0],
                    1,
                    f"用到 {', '.join(sorted(third))}，但 {directory.relative_to(root).as_posix()}/ 及以上都没有 requirements.txt",
                    "在该目录写 requirements.txt，只列真正用到的包",
                )
            )
    return findings


def check(root: Path) -> list:
    return check_tool_shape(root) + check_shell(root) + check_deps(root)


def main(argv) -> int:
    as_json = "--json" in argv
    args = [item for item in argv[1:] if item != "--json"]
    if len(args) != 1:
        print("用法: scripts_shape.py [--json] <仓库根>", file=sys.stderr)
        return 2
    findings = check(Path(args[0]))
    if as_json:
        print(json.dumps({"findings": findings}, ensure_ascii=False))
        return 0
    if findings:
        for item in findings:
            print(f"[fail]  {item['file']}:{item['line']}  {item['evidence']}", file=sys.stderr)
        return 1
    print("  工具目录与脚本形态都对")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
