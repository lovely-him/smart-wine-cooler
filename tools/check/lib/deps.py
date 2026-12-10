#!/usr/bin/env python3
"""依赖就地声明：用到第三方包，就得在它所在目录或更上层有 requirements 清单。

本工程认的「可独立运行的部分」是 `tools/` 下每个命令目录与 `server/`——这份目录清单
是工程约定，不属于通用规范，所以这条检查留在工程里。

用法: deps.py [--json] <仓库根>
"""

import ast
import sys
from pathlib import Path

from _cli import run

TOOLS = Path("tools")
SERVER = Path("server")
LOCAL_NAMES = {"server", "tools"}
SKIP_PARTS = {".venv", "__pycache__", "node_modules", "tmp", "vendor", "assets", "data", "models"}


def _tool_dirs(root):
    base = root / TOOLS
    if not base.is_dir():
        return []
    return [item for item in sorted(base.iterdir()) if item.is_dir() and not item.name.startswith(".")]


def _sources(directory):
    return [
        path
        for path in list(directory.glob("*.py")) + list(directory.glob("lib/*.py"))
        if not (SKIP_PARTS & set(path.parts))
    ]


def _top_level_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def _has_requirements(path, root):
    while True:
        if any(path.glob("requirements*.txt")) or (path / "pyproject.toml").is_file():
            return True
        if path == root or path.parent == path:
            return False
        path = path.parent


def check(root):
    local = {item.name for item in root.iterdir() if item.is_dir()}
    stdlib = getattr(sys, "stdlib_module_names", set())
    findings = []
    for directory in _tool_dirs(root) + [root / SERVER]:
        if not directory.is_dir():
            continue
        scripts = _sources(directory)
        third = set()
        for script in scripts:
            try:
                third |= _top_level_imports(script)
            except (SyntaxError, OSError):
                continue
        third -= set(stdlib) | local | LOCAL_NAMES
        if not third or _has_requirements(directory, root):
            continue
        anchor = scripts[0].relative_to(root).as_posix() if scripts else directory.relative_to(root).as_posix()
        findings.append(
            {
                "file": anchor,
                "line": 1,
                "evidence": f"用到 {', '.join(sorted(third))}",
                "hint": f"{directory.relative_to(root).as_posix()}/ 或更上层补 requirements.txt",
            }
        )
    return findings


def main(argv=None):
    return run(check, argv)


if __name__ == "__main__":
    sys.exit(main())
