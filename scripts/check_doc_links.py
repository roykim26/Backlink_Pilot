#!/usr/bin/env python3
"""检查仓库 Markdown 文档中的本地链接是否存在、且未被 .gitignore 忽略。

仅依赖 Python 标准库，供 scripts/check.ps1 在 Windows PowerShell 5.1 下调用。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "node_modules", ".next", ".pytest_cache", "__pycache__"}
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)


def _doc_files() -> list[Path]:
    files: list[Path] = sorted(ROOT.glob("*.md"))
    docs = ROOT / "docs"
    if docs.exists():
        for path in sorted(docs.rglob("*.md")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            files.append(path)
    return sorted(set(files))


def _target_path(md_file: Path, raw: str) -> Path | None:
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        target = raw[1 : raw.index(">")]
    else:
        target = raw.split()[0] if raw.split() else ""
    if not target or target.startswith(("http://", "https://", "mailto:", "tel:", "#")):
        return None
    target = target.split("#", 1)[0].split("?", 1)[0]
    if not target:
        return None
    return (md_file.parent / unquote(target)).resolve()


def _is_git_ignored(rel: Path) -> bool:
    if shutil.which("git") is None:
        return False
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--", rel.as_posix()],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def main() -> int:
    files = _doc_files()
    checked = 0
    errors: list[str] = []
    for md_file in files:
        text = FENCE_RE.sub("", md_file.read_text(encoding="utf-8"))
        for match in LINK_RE.finditer(text):
            target = _target_path(md_file, match.group(1))
            if target is None:
                continue
            checked += 1
            rel_doc = md_file.relative_to(ROOT).as_posix()
            try:
                rel_target = target.relative_to(ROOT)
            except ValueError:
                errors.append(f"{rel_doc}: 链接指向仓库外部：{match.group(1)}")
                continue
            if not target.exists():
                errors.append(f"{rel_doc}: 链接目标不存在：{rel_target.as_posix()}")
            elif _is_git_ignored(rel_target):
                errors.append(f"{rel_doc}: 链接目标被 .gitignore 忽略：{rel_target.as_posix()}")
    if errors:
        print(f"文档链接检查失败（{len(errors)} 项）：", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(f"文档链接检查通过：{len(files)} 个 Markdown 文件，{checked} 个本地链接。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
