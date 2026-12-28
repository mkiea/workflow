# -*- coding: utf-8 -*-
"""把主仓库的闸门与模板同步到目标项目。

主仓库（本仓库）是工作流的唯一真源；各项目只接收同步，不在项目里改闸门。

用法：
    python sync.py <目标项目目录> [--dry-run] [--verify]

同步内容：
    gates/                 全部闸门脚本、配置与自检夹具（覆盖同名文件）
    workbench/_template/   工作线模板（覆盖同名文件）
    docs/                  工作流文档（覆盖同名文件）
    research/              自检夹具（只补目标项目缺的文件，不覆盖已有数据）

不碰：
    目标项目的 workbench/<line>/ 工作线目录；目标项目自己的 research/ 数据。

选项：
    --dry-run   只列出会写入/覆盖的文件，不落盘
    --verify    同步后跑一次目标项目的 gates/cli.py selftest
"""
import filecmp
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
COPY_TREES = ["gates", "workbench/_template", "docs"]
FILL_TREES = ["research"]
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def _iter_files(base: Path):
    if base.is_file():
        yield base
        return
    for p in sorted(base.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            yield p


def _plan(target: Path):
    """返回 (要写的文件列表, 跳过的文件列表)。"""
    writes, skips = [], []
    for tree in COPY_TREES:
        src_base = REPO / tree
        if not src_base.exists():
            continue
        for src in _iter_files(src_base):
            dst = target / src.relative_to(REPO)
            if dst.exists() and filecmp.cmp(src, dst, shallow=False):
                skips.append(dst)
            else:
                writes.append((src, dst))
    for tree in FILL_TREES:
        src_base = REPO / tree
        if not src_base.exists():
            continue
        for src in _iter_files(src_base):
            dst = target / src.relative_to(REPO)
            if not dst.exists():
                writes.append((src, dst))
    return writes, skips


def main() -> int:
    args = [a for a in sys.argv[1:]]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    dry = "--dry-run" in args
    verify = "--verify" in args
    pos = [a for a in args if not a.startswith("--")]
    if not pos:
        print("缺目标项目目录。用法：python sync.py <目标项目目录> [--dry-run] [--verify]")
        return 2
    target = Path(pos[0]).resolve()
    if not target.is_dir():
        print("目标目录不存在：%s" % target)
        return 2
    if target == REPO:
        print("目标是主仓库本身，不需要同步。")
        return 2
    if (target / "闸门").is_dir():
        print("⚠️ 目标项目仍是旧的中文路径布局（有 闸门/ 目录）；同步只写英文路径 gates/，"
              "旧目录需项目自己迁移或移除。")

    writes, skips = _plan(target)
    for src, dst in writes:
        rel = dst.relative_to(target)
        mark = "覆盖" if dst.exists() else "新增"
        print("%s %s" % (mark, rel))
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    print("\n%s %d 个文件，未变 %d 个。" % ("将写入" if dry else "已同步", len(writes), len(skips)))
    if dry:
        return 0

    if verify:
        print("\n运行目标项目自检：gates/cli.py selftest")
        rc = subprocess.call([sys.executable, str(target / "gates" / "cli.py"), "selftest"])
        if rc != 0:
            print("❌ 目标项目自检未通过（exit %d）" % rc)
            return rc
        print("✅ 目标项目自检通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
