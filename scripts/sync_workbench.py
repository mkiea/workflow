# -*- coding: utf-8 -*-
"""研究记录镜像 / 索引脚本：仓库记录目录 → 工作台，逐件 sha256 校验。

研究线的工作台只放索引就够：哪份在仓库哪条路径、大小、sha256、有没有镜像副本。
人工 Copy-Item + 逐件 sha 核对的活交给脚本，避免漏抄、sha 笔误与「改了正文忘了同步」。

用法：
    python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录>
    python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录> --copy
    python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录> --check
    python scripts/sync_workbench.py --selftest

行为：
    默认       只写索引 <dst>/workbench_index.md（不复制文件，工作台只多一份索引）
    --copy     把 src 下的文件复制到 dst（已一致的跳过），复制后逐件复核 sha256
    --check    按当前 src 与 dst 重算索引，与现有索引不一致（过期）exit 1
    --dry-run  只打印计划动作，不写文件
    --pattern  只处理匹配的文件名，如 "*.md"（默认 *）

索引每行：相对路径 | 字节 | sha256（前 16 位）| 镜像（已镜像 / 仅索引 / 内容不一致）。
不含时间戳：同样的 src / dst 状态总是生成同一份索引，--check 直接比内容。
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

INDEX_NAME = "workbench_index.md"
SKIP_DIRS = {".git", "__pycache__", "_tmp"}
SHA16 = 16


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(src: Path, pattern: str = "*") -> list[Path]:
    out = []
    for p in sorted(src.rglob("*"), key=lambda q: q.relative_to(src).as_posix().lower()):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts):
            continue
        if p.suffix == ".pyc":
            continue
        if not fnmatch.fnmatch(p.name, pattern):
            continue
        out.append(p)
    return out


def _status(src_file: Path, dst_file: Path) -> str:
    if not dst_file.is_file():
        return "仅索引"
    return "已镜像" if sha256_of(dst_file) == sha256_of(src_file) else "内容不一致"


def render_index(src: Path, dst: Path, files: list[Path]) -> str:
    lines = [
        "# 工作台索引",
        "",
        "- 来源：`%s`" % src.as_posix(),
        "- 条目：%d 件（sha256 取前 %d 位；完整 sha 见仓库文件）" % (len(files), SHA16),
        "- 生成：`python scripts/sync_workbench.py --src <仓库目录> --dst <工作台> [--copy]`；"
        "`--check` 检查索引是否过期",
        "",
        "| 相对路径 | 字节 | sha256 | 镜像 |",
        "|---|---|---|---|",
    ]
    for p in files:
        rel = p.relative_to(src).as_posix()
        lines.append("| %s | %d | %s | %s |" % (
            rel, p.stat().st_size, sha256_of(p)[:SHA16], _status(p, dst / rel)))
    return "\n".join(lines) + "\n"


def run(args) -> int:
    src = Path(args.src).resolve() if args.src else None
    dst = Path(args.dst).resolve() if args.dst else None
    if not src or not src.is_dir():
        print("❌ --src 必须是已存在的目录")
        return 2
    if not dst:
        print("❌ 需要 --dst <工作台目录>")
        return 2
    files = collect(src, args.pattern)
    index_p = dst / INDEX_NAME

    if args.check:
        if not index_p.is_file():
            print("🔴 没有索引：%s（先跑一次不带 --check 的同步）" % index_p)
            return 1
        cur = index_p.read_text(encoding="utf-8")
        want = render_index(src, dst, files)
        if cur != want:
            print("🔴 索引过期：%s 与当前仓库 / 工作台状态不一致（重跑同步刷新）" % index_p)
            return 1
        print("✅ 索引与仓库一致：%d 件" % len(files))
        return 0

    copied = skipped = 0
    if args.copy:
        for p in files:
            rel = p.relative_to(src)
            dst_f = dst / rel
            if dst_f.is_file() and sha256_of(dst_f) == sha256_of(p):
                skipped += 1
                continue
            if args.dry_run:
                print("（dry-run）→ 复制 %s" % rel.as_posix())
                copied += 1
                continue
            dst_f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst_f)
            if sha256_of(dst_f) != sha256_of(p):
                print("🔴 复制后 sha256 不一致：%s" % rel.as_posix())
                return 1
            copied += 1
            print("→ 复制 %s（%s）" % (rel.as_posix(), sha256_of(p)[:8]))

    text = render_index(src, dst, files)
    n_mirror = sum(1 for p in files if _status(p, dst / p.relative_to(src)) == "已镜像")
    if args.dry_run:
        print("（dry-run）索引共 %d 件，其中已镜像 %d 件；未写 %s" % (len(files), n_mirror, index_p))
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    index_p.write_text(text, encoding="utf-8")
    print("✅ 索引已写：%s（%d 件，已镜像 %d 件）" % (index_p, len(files), n_mirror))
    if args.copy:
        print("   复制 %d 件，跳过（已一致）%d 件" % (copied, skipped))
    return 0


def _selftest() -> int:
    ok = n = 0

    def case(name, cond):
        nonlocal ok, n
        n += 1
        ok += bool(cond)
        print(("✅ " if cond else "🔴 ") + name)

    with tempfile.TemporaryDirectory(prefix="wb_st_") as td:
        t = Path(td)
        src, dst = t / "repo" / "audit", t / "workbench"
        src.mkdir(parents=True)
        dst.mkdir()
        (src / "a.md").write_text("alpha", encoding="utf-8")
        (src / "b.md").write_text("beta", encoding="utf-8")
        (src / "__pycache__").mkdir()
        (src / "__pycache__" / "x.pyc").write_text("noise", encoding="utf-8")

        base = argparse.Namespace(src=str(src), dst=str(dst), copy=False,
                                  check=False, dry_run=False, pattern="*")
        rc = run(base)
        idx = dst / INDEX_NAME
        text = idx.read_text(encoding="utf-8") if idx.is_file() else ""
        case("默认只写索引（exit 0）", rc == 0 and idx.is_file())
        case("索引列出文件与 sha 前 16 位",
             "a.md" in text and "b.md" in text and sha256_of(src / "a.md")[:SHA16] in text)
        case("跳过 __pycache__ 与 .pyc", "x.pyc" not in text)
        case("未复制文件（只索引）", not (dst / "a.md").exists())
        case("索引标「仅索引」", "仅索引" in text)

        case("--check 刚生成时通过", run(argparse.Namespace(**{**vars(base), "check": True})) == 0)

        (src / "a.md").write_text("alpha2", encoding="utf-8")
        case("源文件改了 → --check 失败（exit 1）",
             run(argparse.Namespace(**{**vars(base), "check": True})) == 1)

        dry = argparse.Namespace(**{**vars(base), "copy": True, "dry_run": True})
        run(dry)
        case("--copy --dry-run 不落盘", not (dst / "a.md").exists())

        cp = argparse.Namespace(**{**vars(base), "copy": True})
        rc = run(cp)
        case("--copy 复制并校验 sha", rc == 0 and (dst / "a.md").read_text(encoding="utf-8") == "alpha2")
        case("--copy 后 --check 通过", run(argparse.Namespace(**{**vars(base), "check": True})) == 0)
        case("--copy 后索引标「已镜像」", "已镜像" in idx.read_text(encoding="utf-8"))

        (dst / "a.md").write_text("tampered", encoding="utf-8")
        case("工作台副本被改 → --check 失败",
             run(argparse.Namespace(**{**vars(base), "check": True})) == 1)
        run(cp)
        case("再跑 --copy 修复副本", (dst / "a.md").read_text(encoding="utf-8") == "alpha2")

        pat = argparse.Namespace(**{**vars(base), "pattern": "a.md"})
        run(pat)
        t2 = idx.read_text(encoding="utf-8")
        case("--pattern 只索引匹配文件", "a.md" in t2 and "b.md" not in t2)

        case("缺 src 目录 exit 2",
             run(argparse.Namespace(src=str(t / "nope"), dst=str(dst), copy=False,
                                    check=False, dry_run=False, pattern="*")) == 2)
        case("--check 缺索引 exit 1",
             run(argparse.Namespace(src=str(src), dst=str(t / "empty"), copy=False,
                                    check=True, dry_run=False, pattern="*")) == 1)

    print("%d/%d 通过" % (ok, n))
    return 0 if ok == n else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="仓库记录 → 工作台：索引 / 镜像 / sha 校验")
    ap.add_argument("--src", help="仓库里的记录目录（如 docs/audit/alo01）")
    ap.add_argument("--dst", help="工作台目录")
    ap.add_argument("--copy", action="store_true", help="复制文件到工作台并逐件校验 sha256")
    ap.add_argument("--check", action="store_true", help="只校验现有索引是否与当前状态一致")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pattern", default="*", help="只处理匹配的文件名，如 '*.md'")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
