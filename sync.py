# -*- coding: utf-8 -*-
"""把主仓库的闸门与模板同步到目标项目。

主仓库（本仓库）是工作流的唯一真源；各项目只接收同步，不在项目里改闸门。

用法：
    python sync.py <目标项目目录> [--dry-run] [--verify]
    python sync.py <目标项目目录> --migrate-legacy [--rename-line 旧线名=新线名] [--remove-legacy]
    python sync.py --selftest

同步内容：
    gates/                 全部闸门脚本、配置与自检夹具（覆盖同名文件）
    workbench/_template/   工作线模板（覆盖同名文件）
    docs/                  工作流文档（覆盖同名文件）
    scripts/               研究记录镜像脚本 sync_workbench.py（覆盖同名文件）
    research/              自检夹具（只补目标项目缺的文件，不覆盖已有数据）

不同步（各项目自己的数据，主仓库不携带）：
    gates/engineering/、gates/usage/、gates/overfit/、gates/pending/   项目台账
    research/evidence/audits/                                          项目运行日志

不碰：
    目标项目的 workbench/<line>/ 工作线目录；目标项目自己的 research/ 数据。

选项：
    --dry-run              只列出会写入/覆盖的文件，不落盘
    --verify               同步后跑一次目标项目的 gates/cli.py selftest
    --migrate-legacy       把目标项目旧的中文路径布局（闸门/、工作台/、工作流文档/、调研/ 等）
                           迁移成英文路径布局；旧目录保留，不删除
    --rename-line 旧=新    迁移时把旧线名映射成 ASCII 新线名（可重复；用于 workbench/<线>/
                           目录名、配置里的 line/slug、gates/engineering 等台账文件名与 slug）
    --remove-legacy        迁移成功后把旧中文目录移到 _legacy_backup/<时间戳>/ 下（隐含迁移）
    --selftest             用临时目录自检迁移与同步跳过规则
"""
import filecmp
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent
COPY_TREES = ["gates", "workbench/_template", "docs", "scripts"]
FILL_TREES = ["research"]
IGNORE_NAMES = {"__pycache__", ".DS_Store"}
# 各项目自己的台账与运行日志，不随主仓库同步
SKIP_PREFIXES = (
    "gates/engineering/",
    "gates/usage/",
    "gates/overfit/",
    "gates/pending/",
    "research/evidence/audits/",
)

LEGACY_DIRS = ["闸门", "工作台", "工作流文档", "调研", "计划", "待批"]
ENG_PREFIX = {"需求-": "spec-", "接口-": "contract-", "验证-": "testplan-", "发布-": "release-"}
DOC_RENAME = {
    "工作流说明.md": "workflow.md",
    "设计原则.md": "design-principles.md",
    "工作流全景图.png": "workflow-overview.png",
    "闸门工作流详解.png": "gate-workflow.png",
}
LINE_RENAME = {
    "工作台.py": "workbench.py",
    "工作台配置.json": "workbench_config.json",
    "阶段.json": "stage.json",
    "阶段记录.jsonl": "stage_log.jsonl",
    "稿件.md": "manuscript.md",
    "卡片": "cards",
    "凭证": "credentials",
}


def _iter_files(base: Path):
    if base.is_file():
        yield base
        return
    for p in sorted(base.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc" \
                and p.name not in IGNORE_NAMES:
            yield p


def _skipped(rel: str) -> bool:
    return rel.replace("\\", "/").startswith(SKIP_PREFIXES)


def _plan(target: Path):
    """返回 (要写的文件列表, 跳过的文件列表)。"""
    writes, skips = [], []
    for tree in COPY_TREES:
        src_base = REPO / tree
        if not src_base.exists():
            continue
        for src in _iter_files(src_base):
            rel = src.relative_to(REPO).as_posix()
            if _skipped(rel):
                continue
            dst = target / rel
            if dst.exists() and filecmp.cmp(src, dst, shallow=False):
                skips.append(dst)
            else:
                writes.append((src, dst))
    for tree in FILL_TREES:
        src_base = REPO / tree
        if not src_base.exists():
            continue
        for src in _iter_files(src_base):
            rel = src.relative_to(REPO).as_posix()
            if _skipped(rel):
                continue
            dst = target / rel
            if not dst.exists():
                writes.append((src, dst))
    return writes, skips


# ---------------------------------------------------------------- 旧布局迁移

def _same(a: Path, b: Path) -> bool:
    try:
        return a.is_file() and b.is_file() and filecmp.cmp(a, b, shallow=False)
    except Exception:
        return False


def _put(src: Path, dst: Path, actions: list, warnings: list, dry: bool,
         overwrite: bool = False) -> None:
    if dst.exists():
        if _same(src, dst):
            return
        if not overwrite:
            warnings.append("已存在且内容不同，保留目标：%s（旧来源 %s）" % (dst, src))
            return
    actions.append(("覆盖 " if dst.exists() else "迁移 ") + dst.as_posix())
    if dry:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _put_json(dst: Path, data: dict, actions: list, warnings: list, dry: bool) -> None:
    if dst.exists():
        try:
            old = json.loads(dst.read_text(encoding="utf-8"))
        except Exception:
            old = None
        if old == data:
            return
        warnings.append("已存在且内容不同，保留目标：%s" % dst)
        return
    actions.append("迁移 " + dst.as_posix())
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _fix_cfg(cfg: dict, old_line: str, new_line: str) -> dict:
    cfg["line"] = new_line
    if isinstance(cfg.get("slug"), str) and cfg["slug"] == old_line:
        cfg["slug"] = new_line
    note = cfg.get("_说明")
    if isinstance(note, str):
        cfg["_说明"] = note.replace("阶段.json", "stage.json").replace("工作台/<线名>", "workbench/<线名>")
    inv = cfg.get("inventory")
    if isinstance(inv, dict):
        cards = inv.get("cards")
        if isinstance(cards, dict) and cards.get("dir") in ("卡片", "cards"):
            cards["dir"] = "cards"
        creds = inv.get("credentials")
        if isinstance(creds, dict) and creds.get("dir") in ("凭证", "credentials"):
            creds["dir"] = "credentials"
        ms = inv.get("manuscript")
        if isinstance(ms, list):
            inv["manuscript"] = ["manuscript.md" if str(x) in ("稿件.md", "manuscript.md") else x
                                 for x in ms]
    return cfg


def _fix_stage(st: dict, old_line: str, new_line: str) -> dict:
    st["line"] = new_line
    ms = st.get("manuscript")
    if isinstance(ms, str) and ms:
        st["manuscript"] = ms.replace("稿件.md", "manuscript.md").replace("工作台/", "workbench/")
    if old_line != new_line:
        old_seg = "research/evidence/audits/%s/" % old_line
        new_seg = "research/evidence/audits/%s/" % new_line
        for recs in (st.get("gate_records") or {}).values():
            if isinstance(recs, list):
                for r in recs:
                    if isinstance(r, dict) and isinstance(r.get("log"), str) and old_seg in r["log"]:
                        r["log"] = r["log"].replace(old_seg, new_seg)
    return st


def _fix_ledger(d: dict, rename_line: dict) -> tuple[dict, str | None]:
    """更新台账里的 slug / verification_from；返回 (新内容, 新 slug)。"""
    new_slug = None
    slug = d.get("slug")
    if isinstance(slug, str) and slug in rename_line:
        new_slug = rename_line[slug]
        d["slug"] = new_slug
    vf = d.get("verification_from")
    if isinstance(vf, str) and vf in rename_line:
        d["verification_from"] = rename_line[vf]
    return d, new_slug


def _migrate_ledger(src: Path, dst: Path, rename_line: dict,
                    actions: list, warnings: list, dry: bool) -> None:
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except Exception:
        _put(src, dst, actions, warnings, dry)
        return
    if not isinstance(d, dict):
        _put(src, dst, actions, warnings, dry)
        return
    d, new_slug = _fix_ledger(d, rename_line)
    if new_slug:
        for old_name, new_name in rename_line.items():
            suffix = "-%s.json" % old_name
            if dst.name.endswith(suffix):
                dst = dst.with_name(dst.name[:-len(suffix)] + "-%s.json" % new_name)
                break
    _put_json(dst, d, actions, warnings, dry)


def _migrate_tree(src_dir: Path, dst_dir: Path, rename_map: dict,
                  actions: list, warnings: list, dry: bool, overwrite: bool = False) -> None:
    for src in _iter_files(src_dir):
        rel = src.relative_to(src_dir)
        parts = list(rel.parts)
        if parts:
            parts[0] = rename_map.get(parts[0], parts[0])
        dst = dst_dir.joinpath(*parts)
        _put(src, dst, actions, warnings, dry, overwrite=overwrite)


def _migrate_line_dir(src_dir: Path, dst_dir: Path, old_line: str, new_line: str,
                      actions: list, warnings: list, dry: bool) -> None:
    for entry in sorted(src_dir.iterdir(), key=lambda p: p.name):
        name = entry.name
        if name in ("__pycache__", ".DS_Store") or name.endswith(".pyc"):
            continue
        if name in ("工作台配置.json", "阶段.json"):
            continue  # 下面改写 JSON 内容后再写
        new_name = LINE_RENAME.get(name, name)
        dst = dst_dir / new_name
        if entry.is_dir():
            if dst.exists():
                warnings.append("已存在目录，跳过：%s" % dst)
                continue
            actions.append("迁移 " + dst.as_posix() + "/")
            if not dry:
                shutil.copytree(entry, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            _put(entry, dst, actions, warnings, dry)

    cfg_src = src_dir / "工作台配置.json"
    if not cfg_src.is_file():
        cfg_src = src_dir / "workbench_config.json"
    if cfg_src.is_file():
        try:
            cfg = json.loads(cfg_src.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                _put_json(dst_dir / "workbench_config.json",
                          _fix_cfg(cfg, old_line, new_line), actions, warnings, dry)
        except Exception:
            pass
    st_src = src_dir / "阶段.json"
    if not st_src.is_file():
        st_src = src_dir / "stage.json"
    if st_src.is_file():
        try:
            st = json.loads(st_src.read_text(encoding="utf-8"))
            if isinstance(st, dict):
                _put_json(dst_dir / "stage.json",
                          _fix_stage(st, old_line, new_line), actions, warnings, dry)
        except Exception:
            pass

    # 线里的 workbench.py 是旧版（中文路径），用主仓库模板替换
    tpl_wb = REPO / "workbench" / "_template" / "workbench.py"
    if tpl_wb.is_file():
        _put(tpl_wb, dst_dir / "workbench.py", actions, warnings, dry, overwrite=True)


def migrate_legacy(target: Path, rename_line: dict, dry: bool = False) -> tuple[list, list]:
    """把旧中文布局迁移到英文布局。返回 (actions, warnings)。"""
    actions: list = []
    warnings: list = []

    g = target / "闸门"
    if g.is_dir():
        eng = g / "工程"
        if eng.is_dir():
            for src in sorted(eng.glob("*.json")):
                name = src.name
                for old_p, new_p in ENG_PREFIX.items():
                    if name.startswith(old_p):
                        name = new_p + name[len(old_p):]
                        break
                _migrate_ledger(src, target / "gates" / "engineering" / name,
                                rename_line, actions, warnings, dry)
        usage = g / "用法"
        if usage.is_dir():
            for src in sorted(usage.glob("*.json")):
                name = src.name
                if name.startswith("基线-"):
                    name = "baseline-" + name[len("基线-"):]
                _migrate_ledger(src, target / "gates" / "usage" / name,
                                rename_line, actions, warnings, dry)
        overfit = g / "过拟合"
        if overfit.is_dir():
            for src in sorted(overfit.glob("*.json")):
                name = src.name
                if name.startswith("体检-"):
                    name = "checkup-" + name[len("体检-"):]
                _migrate_ledger(src, target / "gates" / "overfit" / name,
                                rename_line, actions, warnings, dry)
        for old_sub, new_dir in (("证据", target / "gates" / "evidence"),
                                 ("待批", target / "gates" / "pending")):
            sub = g / old_sub
            if sub.is_dir():
                _migrate_tree(sub, new_dir, {}, actions, warnings, dry)

    w = target / "工作台"
    if w.is_dir():
        for entry in sorted(w.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name == "_模板":
                continue
            old_name = entry.name
            new_name = rename_line.get(old_name, old_name)
            if not new_name.isascii():
                warnings.append("线名含非 ASCII：%s；建议加 --rename-line %s=<ASCII线名>"
                                % (old_name, old_name))
            _migrate_line_dir(entry, target / "workbench" / new_name,
                              old_name, new_name, actions, warnings, dry)

    d = target / "工作流文档"
    if d.is_dir():
        _migrate_tree(d, target / "docs", DOC_RENAME, actions, warnings, dry)

    r = target / "调研"
    if r.is_dir():
        _migrate_tree(r, target / "research", {}, actions, warnings, dry)

    p = target / "计划"
    if p.is_dir():
        _migrate_tree(p, target / "plan", {}, actions, warnings, dry)

    pend = target / "待批"
    if pend.is_dir():
        _migrate_tree(pend, target / "gates" / "pending", {}, actions, warnings, dry)

    return actions, warnings


# ---------------------------------------------------------------- 参数与入口

def _add_rename(mapping: dict, spec: str) -> None:
    if "=" not in spec:
        raise SystemExit("--rename-line 需要 旧=新 形式：%s" % spec)
    old, new = spec.split("=", 1)
    old, new = old.strip(), new.strip()
    if not old or not new:
        raise SystemExit("--rename-line 旧线名与新线名都不能为空：%s" % spec)
    mapping[old] = new


def _parse_args(argv: list[str]) -> tuple[dict, list[str]]:
    opts = {"dry": False, "verify": False, "migrate": False, "remove": False,
            "selftest": False, "rename": {}}
    pos: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--dry-run":
            opts["dry"] = True
        elif a == "--verify":
            opts["verify"] = True
        elif a == "--migrate-legacy":
            opts["migrate"] = True
        elif a == "--remove-legacy":
            opts["remove"] = True
        elif a == "--selftest":
            opts["selftest"] = True
        elif a == "--rename-line":
            i += 1
            if i >= len(argv):
                raise SystemExit("--rename-line 需要 旧=新 参数")
            _add_rename(opts["rename"], argv[i])
        elif a.startswith("--rename-line="):
            _add_rename(opts["rename"], a.split("=", 1)[1])
        elif a.startswith("-"):
            print("未知选项：%s" % a)
            raise SystemExit(2)
        else:
            pos.append(a)
        i += 1
    return opts, pos


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    opts, pos = _parse_args(argv)
    if opts["selftest"]:
        return _selftest()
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

    legacy = [d for d in LEGACY_DIRS if (target / d).exists()]
    if legacy and not (opts["migrate"] or opts["remove"]):
        print("⚠️ 目标项目仍是旧的中文路径布局（有 %s）；可加 --migrate-legacy 迁移到英文布局。"
              % "、".join(legacy))

    dry = opts["dry"]
    if opts["migrate"] or opts["remove"]:
        actions, warnings = migrate_legacy(target, opts["rename"], dry)
        print("\n旧布局迁移：%d 项" % len(actions))
        for a in actions[:40]:
            print("  " + a)
        if len(actions) > 40:
            print("  …… 另有 %d 项" % (len(actions) - 40))
        for w in warnings:
            print("  ⚠ " + w)
        if opts["remove"] and legacy and not dry:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = target / "_legacy_backup" / stamp
            backup.mkdir(parents=True, exist_ok=True)
            for name in legacy:
                src = target / name
                if src.exists():
                    shutil.move(str(src), str(backup / name))
                    print("  旧目录已移入备份：_legacy_backup/%s/%s" % (stamp, name))
        if dry:
            print("\n[dry-run] 未落盘")
            return 0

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

    if opts["verify"]:
        print("\n运行目标项目自检：gates/cli.py selftest")
        rc = subprocess.call([sys.executable, str(target / "gates" / "cli.py"), "selftest"])
        if rc != 0:
            print("❌ 目标项目自检未通过（exit %d）" % rc)
            return rc
        print("✅ 目标项目自检通过")
    return 0


# ---------------------------------------------------------------- 自检

def _selftest() -> int:
    ok = 0
    total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        ok += bool(cond)
        print(("✅ " if cond else "🔴 ") + name)

    with tempfile.TemporaryDirectory(prefix="sync_st_") as td:
        t = Path(td)
        (t / "闸门" / "工程").mkdir(parents=True)
        (t / "闸门" / "用法").mkdir(parents=True)
        (t / "闸门" / "过拟合").mkdir(parents=True)
        (t / "闸门" / "证据").mkdir(parents=True)
        old = "L06-太阳系3D"
        new = "L06-solar3d"
        (t / "闸门" / "工程" / ("验证-%s.json" % old)).write_text(
            json.dumps({"slug": old, "cases": []}, ensure_ascii=False), encoding="utf-8")
        (t / "闸门" / "工程" / ("需求-%s.json" % old)).write_text(
            json.dumps({"slug": old, "acceptance": []}, ensure_ascii=False), encoding="utf-8")
        (t / "闸门" / "用法" / ("基线-%s.json" % old)).write_text(
            json.dumps({"slug": old}, ensure_ascii=False), encoding="utf-8")
        (t / "闸门" / "过拟合" / ("体检-%s.json" % old)).write_text(
            json.dumps({"slug": old}, ensure_ascii=False), encoding="utf-8")
        (t / "闸门" / "证据" / "x.txt").write_text("ev", encoding="utf-8")

        line = t / "工作台" / old
        (line / "卡片").mkdir(parents=True)
        (line / "凭证").mkdir(parents=True)
        (line / "卡片" / "a.md").write_text("card", encoding="utf-8")
        (line / "凭证" / "b.json").write_text("{}", encoding="utf-8")
        (line / "稿件.md").write_text("ms", encoding="utf-8")
        (line / "工作台.py").write_text("# old", encoding="utf-8")
        (line / "工作台配置.json").write_text(json.dumps({
            "profile": "engineering-lite", "line": old,
            "inventory": {"cards": {"dir": "卡片"}, "credentials": {"dir": "凭证"},
                          "manuscript": ["稿件.md"]}}, ensure_ascii=False), encoding="utf-8")
        (line / "阶段.json").write_text(json.dumps({
            "line": old, "stage": "S1",
            "gate_records": {"S0": [{
                "gate": "testplan", "exit": 0,
                "log": "research/evidence/audits/%s/2026-12-01/testplan-1.log" % old}]},
            "manuscript": "稿件.md"}, ensure_ascii=False), encoding="utf-8")

        (t / "工作流文档").mkdir()
        (t / "工作流文档" / "工作流说明.md").write_text("# wf", encoding="utf-8")
        (t / "调研" / "paper_cards").mkdir(parents=True)
        (t / "调研" / "paper_cards" / "x.md").write_text("c", encoding="utf-8")
        (t / "计划").mkdir()
        (t / "计划" / "main.md").write_text("p", encoding="utf-8")

        actions, warnings = migrate_legacy(t, {old: new})
        check("工程台账 验证→testplan 并改名",
              (t / "gates" / "engineering" / ("testplan-%s.json" % new)).is_file())
        check("工程台账 需求→spec 并改名",
              (t / "gates" / "engineering" / ("spec-%s.json" % new)).is_file())
        d = json.loads((t / "gates" / "engineering" / ("testplan-%s.json" % new))
                       .read_text(encoding="utf-8"))
        check("台账 slug 同步改成新线名", d.get("slug") == new)
        check("用法台账 基线→baseline",
              (t / "gates" / "usage" / ("baseline-%s.json" % new)).is_file())
        check("过拟合台账 体检→checkup",
              (t / "gates" / "overfit" / ("checkup-%s.json" % new)).is_file())
        check("证据目录迁移", (t / "gates" / "evidence" / "x.txt").is_file())

        wl = t / "workbench" / new
        check("线目录改名", wl.is_dir() and not (t / "workbench" / old).exists())
        cfg = json.loads((wl / "workbench_config.json").read_text(encoding="utf-8"))
        inv = cfg.get("inventory") or {}
        check("配置 line 与 inventory 目录改写",
              cfg.get("line") == new
              and inv.get("cards", {}).get("dir") == "cards"
              and inv.get("credentials", {}).get("dir") == "credentials"
              and inv.get("manuscript") == ["manuscript.md"])
        check("卡片/凭证/稿件文件改名",
              (wl / "cards" / "a.md").is_file() and (wl / "credentials" / "b.json").is_file()
              and (wl / "manuscript.md").is_file())
        st = json.loads((wl / "stage.json").read_text(encoding="utf-8"))
        check("stage.json 的 line/manuscript/日志路径更新",
              st.get("line") == new
              and st.get("manuscript") == "manuscript.md"
              and ("audits/%s/" % new) in st["gate_records"]["S0"][0]["log"])
        check("文档迁移并改名", (t / "docs" / "workflow.md").is_file())
        check("调研→research", (t / "research" / "paper_cards" / "x.md").is_file())
        check("计划→plan", (t / "plan" / "main.md").is_file())
        check("旧目录保留（未加 --remove-legacy）",
              (t / "闸门").is_dir() and (t / "工作台").is_dir())

        (t / "research" / "paper_cards" / "x.md").write_text("own", encoding="utf-8")
        migrate_legacy(t, {})
        check("已存在项目数据不覆盖",
              (t / "research" / "paper_cards" / "x.md").read_text(encoding="utf-8") == "own")

        writes, _ = _plan(t)
        rels = [dst.relative_to(t).as_posix() for _, dst in writes]
        check("同步跳过 gates/engineering 等台账与 audits 日志",
              not any(r.startswith(("gates/engineering/", "gates/usage/", "gates/overfit/",
                                    "gates/pending/", "research/evidence/audits/")) for r in rels))
        check("同步仍包含闸门脚本", any(r == "gates/cli.py" for r in rels))

    print("%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
