#!/usr/bin/env python3
"""文件名说明职责：读不出来是什么的通用名一律报。

禁词是 `utils` / `helpers` / `common` / `base` / `misc` 一类——谁都能往里塞，所以谁也
不知道里面有什么。改动前先想清楚归属，再决定文件名。

用法: no_vague_names.py [--json] <仓库根>
"""

import subprocess
import sys
from pathlib import Path

from _cli import run

BANNED = {"util", "utils", "helper", "helpers", "common", "commons", "base", "misc", "miscs"}

SOURCE_SUFFIXES = {
    ".c", ".h", ".cc", ".cpp", ".hpp",
    ".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".ts", ".tsx",
}

SKIP_PARTS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".mypy_cache", ".pytest_cache", "dist", "build", "vendor",
    "managed_components", "libdeps", ".cache",
}


def _ignored(root):
    """仓库 .gitignore 整目录排除掉的目录；不是 git 仓库就当没有。"""
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if proc.returncode != 0:
        return set()
    return {item.rstrip("/") for item in proc.stdout.split("\0") if item}


def _sources(root):
    root = Path(root)
    nested = {item.parent.relative_to(root).as_posix() for item in root.rglob(".git") if item.parent != root}
    skipped = nested | _ignored(root)
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
            continue
        relative = path.relative_to(root).as_posix()
        if any(relative == item or relative.startswith(item + "/") for item in skipped):
            continue
        if any(part in SKIP_PARTS for part in Path(relative).parts):
            continue
        yield path


def check(root):
    findings = []
    for path in _sources(root):
        if path.stem.lower() not in BANNED:
            continue
        findings.append(
            {
                "file": path.relative_to(root).as_posix(),
                "line": 1,
                "evidence": path.name,
                "hint": "按它真正负责的事重命名，别用谁都能塞的名字",
            }
        )
    return findings


def main(argv=None):
    return run(check, argv)


if __name__ == "__main__":
    sys.exit(main())
