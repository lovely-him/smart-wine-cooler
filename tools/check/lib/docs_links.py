#!/usr/bin/env python3
"""文档自检：配置编号、功能编号、跨页引用。

用法: docs_links.py [--json] <仓库根>
退出码: 0 通过（--json 时只表示工具跑通）/ 1 不通过 / 2 参数不对
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

# ── 路径与常量 ──
WIKI_DIR = Path("docs/smart-wine-cooler-wiki")
DEFAULTS_PY = Path("server/platform/settings_def.py")

CONFIG_PREFIXES = ("NET", "CAM", "TRIG", "JUDGE", "AI", "DATA", "SEC", "SYS")
FEATURE_PREFIXES = ("BLD", "OBS", "DIF", "CAT", "HIS", "MNT")

ID_PATTERN = r"(?:{})-\d\d".format("|".join(CONFIG_PREFIXES + FEATURE_PREFIXES))
HEADING_ID = re.compile(rf"^#{{2,4}}.*?`({ID_PATTERN})`", re.M)
ROW_ID = re.compile(rf"^\|\s*`({ID_PATTERN})`\s*\|", re.M)
SETTING_DEF = re.compile(rf'SettingItemDef\(\s*"({ID_PATTERN})"')
ANY_ID = re.compile(rf"`({ID_PATTERN})`")
SECTION_REF = re.compile(r"`([A-Z]{2,3}) §(\d+(?:\.\d+)*)")
HEADING_NO = re.compile(r"^#{2,4}\s+(\d+(?:\.\d+)*)[.\s]", re.M)


# ── 函数 ──
def _finding(file: str, line: int, evidence: str, hint: str) -> dict[str, object]:
    return {"file": file, "line": line, "evidence": evidence, "hint": hint}


def _line_of(path: Path, needle: str) -> int:
    """needle 第一次出现的行号；找不到就退回 1（整页级问题）。"""
    for number, line in enumerate(read(path).splitlines(), start=1):
        if needle in line:
            return number
    return 1


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def page_files(wiki: Path) -> dict[str, Path]:
    """页代码 → 文件。文件名形如 flow-02-OBS-观察.md / cross-04-TM-....md"""
    pages = {}
    for path in sorted(wiki.glob("*.md")):
        parts = path.name.split("-")
        if parts[0] in ("flow", "cross") and len(parts) > 2:
            pages[parts[2]] = path
    return pages


def check_config_ids(root: Path, wiki: Path) -> tuple[int, list[dict]]:
    """SET 页上的配置编号 === defaults.py 的 ITEMS。"""
    set_page = next(wiki.glob("cross-01-SET-*.md"), None)
    if set_page is None:
        return 0, [_finding(WIKI_DIR.as_posix(), 1, "找不到 SET 页（cross-01-SET-*.md）", "补上 SET 页")]
    doc_ids = {i for i in ANY_ID.findall(read(set_page)) if i.split("-")[0] in CONFIG_PREFIXES}
    code_ids = set(SETTING_DEF.findall(read(root / DEFAULTS_PY)))

    findings = []
    rel = (WIKI_DIR / set_page.name).as_posix()
    for item in sorted(code_ids - doc_ids):
        findings.append(_finding(rel, 1, f"代码里有 {item}，SET 页没有", "在配置总表里补一行，编号保持一致"))
    for item in sorted(doc_ids - code_ids):
        findings.append(
            _finding(
                rel,
                _line_of(set_page, item),
                f"SET 页有 {item}，settings_def.py 里没有",
                "删掉这一行，或把对应配置项加回 settings_def.py",
            )
        )
    return len(code_ids), findings


def check_feature_ids(wiki: Path) -> tuple[int, list[dict]]:
    """功能编号：被引用就必须被定义；同一页里只能有一个小节、一行表格。"""
    pages = page_files(wiki)
    heading_pages: dict[str, set[str]] = {}
    row_pages: dict[str, set[str]] = {}
    headings: Counter[str] = Counter()
    rows: Counter[str] = Counter()

    for code, path in pages.items():
        text = read(path)
        for match in HEADING_ID.findall(text):
            if match.split("-")[0] in FEATURE_PREFIXES:
                heading_pages.setdefault(match, set()).add(code)
                headings[match] += 1
        for match in ROW_ID.findall(text):
            if match.split("-")[0] in FEATURE_PREFIXES:
                row_pages.setdefault(match, set()).add(code)
                rows[match] += 1

    referenced: dict[str, set[str]] = {}
    for path in sorted(wiki.glob("*.md")):
        for match in ANY_ID.findall(read(path)):
            if match.split("-")[0] in FEATURE_PREFIXES:
                referenced.setdefault(match, set()).add(path.name)

    findings = []
    defined = set(heading_pages) | set(row_pages)
    for item, where in sorted(referenced.items()):
        if item not in defined:
            for name in sorted(where):
                findings.append(
                    _finding(
                        (WIKI_DIR / name).as_posix(),
                        _line_of(wiki / name, item),
                        f"引用未定义的功能编号 {item}",
                        "先在对应页的节标题或表格里定义它，再引用",
                    )
                )
    for item in sorted(defined):
        where = heading_pages.get(item, set()) | row_pages.get(item, set())
        if len(where) > 1:
            codes = sorted(where)
            findings.append(
                _finding(
                    (WIKI_DIR / pages[codes[0]].name).as_posix(),
                    _line_of(pages[codes[0]], item),
                    f"功能编号 {item} 在 {'、'.join(codes)} 重复定义",
                    "一个编号只在一页里定义，另一页改成引用",
                )
            )
        elif headings[item] > 1 or rows[item] > 1:
            code = next(iter(where))
            kind = "小节" if headings[item] > 1 else "表格行"
            findings.append(
                _finding(
                    (WIKI_DIR / pages[code].name).as_posix(),
                    _line_of(pages[code], item),
                    f"功能编号 {item} 在 {code} 有多个{kind}",
                    "合并成一个定义位置",
                )
            )
    return len(defined), findings


def check_section_refs(wiki: Path) -> tuple[int, list[dict]]:
    """`CODE §N` 与 `§N.M` 必须指向存在的节。"""
    pages = page_files(wiki)
    sections = {code: set(HEADING_NO.findall(read(path))) for code, path in pages.items()}

    total = 0
    findings = []
    for path in sorted(wiki.glob("*.md")):
        for code, number in SECTION_REF.findall(read(path)):
            total += 1
            if code not in pages:
                findings.append(
                    _finding(
                        (WIKI_DIR / path.name).as_posix(),
                        _line_of(path, f"{code} §{number}"),
                        f"引用了不存在的页 {code}",
                        "页代码看文件名中段，写错的改成真实页代码",
                    )
                )
            elif number not in sections[code]:
                findings.append(
                    _finding(
                        (WIKI_DIR / path.name).as_posix(),
                        _line_of(path, f"{code} §{number}"),
                        f"{code} 里没有 §{number}",
                        "改成真实存在的节号，或在目标页补上这一节",
                    )
                )
    return total, findings


def main() -> int:
    as_json = "--json" in sys.argv
    args = [item for item in sys.argv[1:] if item != "--json"]
    root = Path(args[0]).resolve() if args else Path.cwd()
    wiki = root / WIKI_DIR
    if not wiki.is_dir():
        print(f"[fail]  找不到 {wiki}", file=sys.stderr)
        return 2

    configs, config_findings = check_config_ids(root, wiki)
    features, feature_findings = check_feature_ids(wiki)
    refs, ref_findings = check_section_refs(wiki)
    findings = config_findings + feature_findings + ref_findings

    if as_json:
        print(json.dumps({"findings": findings}, ensure_ascii=False))
        return 0
    if findings:
        for item in findings:
            print(f"[fail]  {item['file']}:{item['line']}  {item['evidence']}", file=sys.stderr)
        return 1
    print(f"  配置编号 {configs} 项、功能编号 {features} 项、跨页引用 {refs} 处，全部对得上")
    return 0


if __name__ == "__main__":
    sys.exit(main())
