# -*- coding: utf-8 -*-
"""研究工作流 · 阶段 × 闸门编排（2026-12-14）。

把「闸门（python gates/cli.py 子命令）」与「工作台（阶段守卫）」接成一条流程：
S0 检索 → S1 研究 → S2 回溯审计 →（不过返工）→ S3 成稿（见 README-闸门体系 §3.18）。

本脚本只做编排与记账，四件事：

    init      建：从 workbench/_template 复制一条新线（默认 profile=engineering-lite），
              写好 line / profile / since，省去手抄模板；
    status    看：当前阶段、库存、各段闸门状态（通过/不足/拒绝/未跑/缺输入/手工）
    run       跑：按顺序执行本段可自动化的闸门，真实记账（命令 + 退出码 + 输出尾）
    record    记：手工闸（如 check --card --use、model check）由人把命令与真实输出写进台账；
              record 只接受手工闸（无自动命令），有自动命令的闸一律拒绝，必须 flow run 真跑
    advance   进：复用工作台的 stage_guard，且本段必过闸门全部 exit 0 才放行

边界（与工作台同一条）：

  * 不替代任何闸门，不判断研究价值、不判断结论对错；
  * gate_records 只允许两种来源：本脚本真实执行的结果，或人写的命令与输出；
  * exit 2（拒绝）/ exit 3（不足）都不算收口；--force 只放行阶段，不伪造闸门结果；
  * 记录带指纹（闸门代码 + 输入文件 sha256；真跑命令的工程闸 testplan / release
    另加仓库内容指纹：排除根级目录、__pycache__ 与「确定的说明文档」后的文件内容哈希，
    不带 git HEAD；git 仓库遵循 .gitignore（忽略产物/日志/依赖目录），无 git 退回目录遍历；
    默认只排除根 README.md 与主仓库工作流文档（docs/workflow.md 与 docs/workflow/ 子树、
    docs/design-principles.md、两张流程 png），其它 Markdown / docs 下的网页都算
    运行内容；项目自己的忽略项写 workbench_config.json 的 repo_fp_ignore）：
    代码、输入或仓库状态变了，旧记录标「过期」，不算通过；
    前期清单闸（preflight / spec / contract 等）不带仓库指纹，免得代码一改满屏过期；
    完整输出落盘 research/evidence/audits/，台账里只存摘要。

profile（workbench_config.json 的 profile 字段）：

  * research（默认）：现行 15 条研究/证据闸；
  * engineering：复用两类都成立的 3 条（usage / overfit / selftest）
    加工程专属四道清单闸：spec（需求）/ contract（接口）/ testplan（验证，
    check 会真跑台账里的命令）/ release（发布与复盘）；研究专属闸
    （preflight / ready / answer / paper）不搬过来——工程线不做文献撞车检查；
    末段默认不要求稿件与 claims；
    usage / overfit 可在配置的 waivers 里声明本线不适用（理由 ≥10 字）；
    其它闸写 waiver 会被忽略并提示（硬闸不可绕过），
    声明后降为非必过，状态显「➖ 不适用」；
  * engineering-lite：小改动短路径——默认两段（S0 实现 / S1 交付），
    必过只有 testplan（真跑）+ release 简版（--lite：变更说明/影响面/回滚）；
  * hybrid：按 phase_profile 逐段取 research 或 engineering（按阶段切，不按项目切）。
  阶段名默认值：research 检索/研究/回溯审计/成稿；engineering 需求/实现/验证/交付；
  engineering-lite 实现/交付。显式写 stages 时以配置为准。
  任何一段必过闸集合为空时，advance 拒绝放行（空集合 ≠ 通过）。

用法：
    python gates/cli.py flow init    --line my-line [--profile engineering-lite]
    python gates/cli.py flow status  --line main
    python gates/cli.py flow run     --line main [--stage S1]
    python gates/cli.py flow record  --line main --gate check --exit 0 --out "命令与输出摘要"
    python gates/cli.py flow advance --line main --to S1 --note "S0 收口：..."
    python gates/flow.py --selftest
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import fnmatch
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHECK = HERE / "cli.py"
DEFAULT_LINE = "main"

ICON = {"通过": "✅", "不足": "🟡", "拒绝": "🔴", "过期": "⚠️",
        "未判定": "❔", "未跑": "⬜", "缺输入": "⛔", "手工": "✋",
        "不适用": "➖"}

# research：证据线（现行 15 条闸门）；engineering：工程线；engineering-lite：短路径；
# hybrid：同一项目按阶段切换
PROFILE_CHOICES = ("research", "engineering", "engineering-lite", "hybrid")


# ---------------------------------------------------------------- 工作台复用

_WB = None


def _load_wb():
    """复用模板的 stage_guard（纯函数），不复制一份守卫逻辑。"""
    global _WB
    if _WB is not None:
        return _WB
    p = ROOT / "workbench" / "_template" / "workbench.py"
    if not p.is_file():
        raise SystemExit("找不到 %s：flow 借它做阶段守卫，缺了不许跑" % p)
    spec = importlib.util.spec_from_file_location("_wb_template", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    _WB = m
    return m


def line_dir(line: str) -> Path:
    return ROOT / "workbench" / line


def _final_profile(cfg: dict) -> str:
    """末段走哪套门槛：工程系 profile（engineering / engineering-lite）或
    hybrid 里把末段划给工程线时返回 engineering。"""
    prof = str(cfg.get("profile") or "research").strip()
    if prof in ("engineering", "engineering-lite"):
        return "engineering"
    if prof == "hybrid":
        ids = [s["id"] for s in cfg.get("stages") or []]
        final = cfg.get("final_stage") or (ids[-1] if ids else "")
        pp = cfg.get("phase_profile") or {}
        if str(pp.get(final) or "").strip() == "engineering":
            return "engineering"
    return "research"


def load_cfg(line: str) -> dict:
    wb = _load_wb()
    cfg = json.loads(json.dumps(wb.DEFAULT_CFG, ensure_ascii=False))
    raw = {}
    p = line_dir(line) / "workbench_config.json"
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            cfg = wb._deep(cfg, raw)
        except Exception as e:
            print("[警告] %s 解析失败，按默认配置跑：%s" % (p, e))
    # 「稿件 + evidence claims」是研究线末段的门槛；工程线末段（发布与复盘）
    # 没这两样东西；默认阶段名也按 profile 切（需求/实现/验证/交付 等）。
    # 这些默认统一放在模板的 apply_profile_defaults() 里，两条入口共用。
    cfg = wb.apply_profile_defaults(cfg, raw)
    cfg["line"] = line
    return cfg


def _resolve(spec, line: str) -> Path:
    """与工作台同规则：./x 或裸名 → 线目录；其余 → 仓库根。"""
    s = str(spec or "").replace("\\", "/")
    if not s:
        return line_dir(line)
    if s.startswith("./"):
        return line_dir(line) / s[2:]
    if "/" not in s:
        return line_dir(line) / s
    return ROOT / s


def _count(spec, pattern: str, prefix: str | None = None,
           recursive: bool = False, line: str = DEFAULT_LINE) -> int:
    if not spec:
        return 0
    d = _resolve(spec, line)
    if not d.is_dir():
        return 0
    it = d.rglob(pattern) if recursive else d.glob(pattern)
    return sum(1 for f in it
               if f.is_file() and not (prefix and f.name.startswith(prefix)))


def inventory(cfg: dict, line: str) -> dict:
    inv = cfg.get("inventory") or {}
    cards, cred = inv.get("cards") or {}, inv.get("credentials") or {}
    cl = inv.get("claims") or {}
    n_claims = n_ev = 0
    p = _resolve(cl.get("path"), line) if cl.get("path") else None
    if p and p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            items = doc.get("claims") if isinstance(doc, dict) else doc
            if isinstance(items, list):
                n_claims = len(items)
                n_ev = sum(1 for c in items
                           if isinstance(c, dict)
                           and str(c.get(cl.get("level_field", "level"), ""))
                           == cl.get("evidence_value", "evidence"))
        except Exception:
            pass
    ms = next((q for q in (_resolve(c, line) for c in (inv.get("manuscript") or []))
               if q.is_file()), None)
    return {
        "cards": _count(cards.get("dir"), cards.get("pattern", "*.md"),
                        cards.get("exclude_prefix"), cards.get("recursive", False), line),
        "credentials": _count(cred.get("dir"), cred.get("pattern", "*-deepread.json"),
                              None, cred.get("recursive", True), line),
        "claims": n_claims,
        "evidence_claims": n_ev,
        "manuscript": bool(ms),
        "manuscript_path": str(ms) if ms else "",
    }


def normalize_records(v) -> list[dict]:
    """旧 stage.json 的 gate_records 是空字符串；统一成列表，不丢人写的内容。"""
    if isinstance(v, list):
        return [r for r in v if isinstance(r, dict)]
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [{"gate": "legacy", "exit": None, "ok": None, "auto": False, "out": v}]
    if isinstance(v, dict):
        return [v]
    return []


def load_stage(cfg: dict, line: str) -> tuple[dict, bool]:
    ids = [s["id"] for s in cfg["stages"]]
    base = {"line": cfg.get("line", ""), "stage": ids[0], "since": "",
            "gate_records": {i: [] for i in ids}, "manuscript": "", "note": ""}
    p = line_dir(line) / "stage.json"
    if not p.is_file():
        return base, False
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print("[警告] %s 解析失败，按默认跑：%s" % (p, e))
        return base, False
    raw = doc.get("gate_records") or {}
    base.update({k: v for k, v in doc.items() if k != "gate_records"})
    base["gate_records"] = {i: normalize_records(raw.get(i)) for i in ids}
    if base.get("stage") not in ids:
        base["stage"] = ids[0]
    return base, True


def save_stage(cfg: dict, line: str, st: dict) -> None:
    p = line_dir(line) / "stage.json"
    if not p.parent.is_dir():
        raise SystemExit("线目录不存在：%s（先跑 python gates/cli.py flow init --line <线名>）" % p.parent)
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 指纹 / 日志

def _sha_file(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    except Exception:
        return ""


_CODE_FP = None


def _code_fp() -> str:
    """闸门代码指纹：gates/ 下所有 .py 按路径排序后整体哈希。

    记录只在「当时那套闸门代码」下成立；代码一改，旧记录标过期，必须重跑。
    """
    global _CODE_FP
    if _CODE_FP is None:
        h = hashlib.sha256()
        for p in sorted(HERE.rglob("*.py"),
                        key=lambda q: str(q).replace("\\", "/").lower()):
            try:
                h.update(str(p.relative_to(ROOT)).replace("\\", "/").encode("utf-8"))
                h.update(b"\0")
                h.update(p.read_bytes())
            except Exception:
                continue
        _CODE_FP = h.hexdigest()[:16]
    return _CODE_FP


# 仓库内容指纹排除目录：只排除仓库根下的这几个目录（嵌套的 src/research、lib/gates 等
# 照常计入，不能因为某层目录同名就被跳过）；__pycache__ 任意层都排除。
# 根下排除：.git 元数据、依赖、证据日志与临时目录、工作台自身（stage.json /
# stage_log.jsonl 在记账时会被本脚本写，不能自指过期）、闸门自身（gates/engineering/*.json
# 台账会被 check 回写 exit/out/ran_at，代码另由代码指纹覆盖）。
# 默认只排除「确定的说明文档」：根 README.md 与主仓库带下来的工作流文档
# （docs/workflow.md、docs/workflow/ 子树、docs/design-principles.md、两张流程 png）。
# 其余 Markdown（如 src/prompts/system.md、网站文章）与 docs/ 下的网页（docs/index.html）
# 都算运行内容，改了必须过期；项目自己的忽略项写在 workbench_config.json 的 repo_fp_ignore。
_REPO_SKIP_TOP = {".git", "node_modules", "research", "_tmp", "workbench", "gates"}
_REPO_SKIP_ANY = {"__pycache__"}
_REPO_SKIP_PREFIXES = ("docs/workflow/",)
_REPO_SKIP_FILES = {
    "readme.md",
    "docs/workflow.md",
    "docs/design-principles.md",
    "docs/workflow-overview.png",
    "docs/gate-workflow.png",
}

_REPO_FP: dict[tuple, str] = {}


def _norm_ignore(ignore) -> tuple[str, ...]:
    """归一 repo_fp_ignore：字符串或列表 → 去重排序的元组（统一 / 分隔）。"""
    if not ignore:
        return ()
    if isinstance(ignore, str):
        ignore = [ignore]
    out = []
    for x in ignore:
        s = str(x or "").replace("\\", "/").strip()
        if s:
            out.append(s)
    return tuple(sorted(set(out)))


def _ignore_hit(rel: str, ignore) -> bool:
    """配置忽略项匹配：`dir/` 按路径前缀；含 * ? [ 的按通配符（无 / 时匹配任意层
    文件名）；其余按精确相对路径。"""
    r = rel.replace("\\", "/")
    for pat in ignore or ():
        p = str(pat).replace("\\", "/")
        if p.endswith("/"):
            if r.startswith(p):
                return True
        elif any(ch in p for ch in "*?["):
            if fnmatch.fnmatch(r, p):
                return True
            if "/" not in p and fnmatch.fnmatch(r.rsplit("/", 1)[-1], p):
                return True
        elif r == p:
            return True
    return False


def _repo_skip(rel: str, ignore=()) -> bool:
    """仓库内相对路径是否排除：根级目录、任意层 __pycache__、确定的说明文档、配置忽略项。"""
    r = rel.replace("\\", "/")
    parts = r.split("/")
    if r.lower() in _REPO_SKIP_FILES:
        return True
    if r.startswith(_REPO_SKIP_PREFIXES):
        return True
    if parts[0] in _REPO_SKIP_TOP or any(p in _REPO_SKIP_ANY for p in parts):
        return True
    return _ignore_hit(r, ignore)


def _git_files(root: Path) -> list[str] | None:
    """git 可用时返回文件清单（已跟踪 + 未跟踪且未忽略，遵循 .gitignore）。

    `git ls-files -co --exclude-standard -z`：跳过忽略文件（构建产物、日志、
    `.venv`、子目录 `node_modules` 等），但清单与 HEAD 无关，只提交不影响。
    git 不可用或不在仓库里时返回 None，由调用方退回目录遍历。
    """
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"],
                           cwd=root, capture_output=True, timeout=30)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    return sorted({x for x in r.stdout.decode("utf-8", errors="replace").split("\0") if x})


def _hash_tree(root: Path | None = None, ignore=()) -> str:
    """仓库内容指纹：排除目录后对全仓库文件（路径 + 内容）整体哈希。

    不带 git HEAD：只提交、内容不变时指纹不变（记录不过期）；改了内容
    （无论是否提交、改了又改）指纹都会变。
    git 仓库优先用 `_git_files` 的文件清单（遵循 .gitignore，跳过构建产物 / 日志 /
    `.venv` / 子目录 `node_modules`）；没有 git 或不在仓库里时退回全目录遍历。
    ignore 为项目在 workbench_config.json 里声明的 repo_fp_ignore（见 _ignore_hit）。
    """
    base = Path(root) if root is not None else ROOT
    ig = _norm_ignore(ignore)
    h = hashlib.sha256()
    files = _git_files(base)
    if files is not None:
        for rel in files:
            if _repo_skip(rel, ig):
                continue
            p = base / rel
            h.update(rel.replace("\\", "/").encode("utf-8"))
            h.update(b"\0")
            try:
                h.update(p.read_bytes() if p.is_file() else b"missing")
            except Exception:
                h.update(b"unreadable")
        return h.hexdigest()[:16]

    def walk(d: Path, rel: str) -> None:
        for p in sorted(d.iterdir(), key=lambda q: q.name):
            r = (rel + "/" + p.name) if rel else p.name
            if _repo_skip(r, ig):
                continue
            if p.is_dir():
                walk(p, r)
            elif p.is_file():
                h.update(r.replace("\\", "/").encode("utf-8"))
                h.update(b"\0")
                try:
                    h.update(p.read_bytes())
                except Exception:
                    continue

    walk(base, "")
    return h.hexdigest()[:16]


def repo_fp(root: Path | None = None, ignore=None) -> str:
    """仓库代码状态指纹：排除目录外的全仓库文件内容哈希（与是否提交无关）。

    解决「测试通过后再改项目代码，旧通过记录仍显示 ✅」：真跑命令的工程闸
    （testplan / release）记账时连仓库内容一起记下；之后任何内容改动
    （提交与否、改了再改都算）都会让旧记录过期，只提交不改内容不会。
    git 仓库只算已跟踪 + 未忽略文件（遵循 .gitignore），构建产物 / 日志 / 依赖目录不算；
    默认只排除根 README.md 与主仓库工作流文档（docs/workflow.md 与 docs/workflow/
    子树、docs/design-principles.md、两张 png），其余文件（含 Markdown 与 docs/ 下的
    网页）都计入；项目可用 ignore（repo_fp_ignore）追加忽略项。
    """
    base = Path(root) if root is not None else ROOT
    ig = _norm_ignore(ignore)
    if root is not None and base != ROOT:
        return _hash_tree(base, ig)
    key = (str(ROOT), ig)
    if key not in _REPO_FP:
        _REPO_FP[key] = _hash_tree(ROOT, ig)
    return _REPO_FP[key]


def _rel_key(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p.resolve())


def gate_fp(gate: dict) -> dict:
    """记账时把闸门代码 + 关键输入文件的 sha256 一并写进记录。

    真跑命令的工程闸（gate 带 repo_fp 标记，仅 testplan / release）另加仓库状态
    指纹 repo；前期清单闸与研究闸不加——精读卡片、稿件、前期台账天天在动，
    加进去会把记录天天打成过期。
    """
    inputs = {}
    for x in gate.get("inputs") or []:
        p = Path(str(x))
        if p.is_file():
            inputs[_rel_key(p)] = _sha_file(p)
    fp = {"code": _code_fp(), "inputs": inputs}
    if gate.get("repo_fp"):
        ig = _norm_ignore(gate.get("repo_ignore"))
        fp["repo"] = repo_fp(None, ig)
        if ig:
            fp["repo_ignore"] = list(ig)
    return fp


def is_stale(rec: dict) -> bool:
    """记录里的指纹与当前不一致 = 过期（不算通过，也不算拒绝）。

    - 老记录没有 fp：不判过期（当时没这个机制），但不能假装它现在仍成立；
    - 代码、任一输入、或仓库状态（testplan / release）被改/删/换：判过期，必须重跑该闸门再记账。
    """
    fp = rec.get("fp")
    if not isinstance(fp, dict):
        return False
    if fp.get("code") and fp["code"] != _code_fp():
        return True
    if "repo" in fp and fp["repo"] != repo_fp(None, fp.get("repo_ignore")):
        return True
    for key, sha in (fp.get("inputs") or {}).items():
        q = Path(key)
        if not q.is_absolute():
            q = ROOT / key
        if not q.is_file() or _sha_file(q) != sha:
            return True
    return False


def _write_log(line: str, gid: str, text: str) -> str:
    """原始输出落盘（台账只存摘要），返回相对仓库根的路径。"""
    now = dt.datetime.now()
    d = ROOT / "research" / "evidence" / "audits" / line / now.strftime("%Y-%m-%d")
    d.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%H%M%S")
    p = d / ("%s-%s.log" % (gid, stamp))
    n = 1
    while p.exists():
        n += 1
        p = d / ("%s-%s-%d.log" % (gid, stamp, n))
    p.write_text(text or "", encoding="utf-8")
    return _rel_key(p)


# ---------------------------------------------------------------- 闸门清单

def gates_for(cfg: dict, line: str) -> list[dict]:
    """把 §3.18 的五段闸落成可执行清单。

    每条闸门：id / stage / name / required / cmd（None=手工）/ missing（缺输入原因）。
    cmd 只在输入齐备时才会被 run 执行；required 的闸门全部 exit 0 才允许 advance。
    """
    slug = str(cfg.get("slug") or line)
    inv = cfg.get("inventory") or {}
    cards_cfg = inv.get("cards") or {}
    claims = _resolve((inv.get("claims") or {}).get("path"), line)
    cdir = _resolve(cards_cfg.get("dir"), line)
    pat = cards_cfg.get("pattern", "*.md")
    excl = cards_cfg.get("exclude_prefix")
    cards = sorted(p for p in cdir.glob(pat)
                   if p.is_file() and not (excl and p.name.startswith(excl))) \
        if cdir.is_dir() else []
    ms = next((q for q in (_resolve(c, line) for c in (inv.get("manuscript") or []))
               if q.is_file()), None)
    pre = ROOT / "research" / "_litcheck" / "preflight" / ("%s.md" % slug)
    plan = ROOT / "research" / "swarm" / ("%s-S0.plan.json" % line)
    merged = ROOT / "research" / "swarm" / ("%s-S0.merged.json" % line)
    premise = ROOT / "research" / "premises" / ("%s.json" % line)
    # 文件名以两个闸门的 path_of() 为准：用法写 baseline-<slug>.json，过拟合写 checkup-<slug>.json
    usage = ROOT / "gates" / "usage" / ("baseline-%s.json" % slug)
    overfit = ROOT / "gates" / "overfit" / ("checkup-%s.json" % slug)
    # 工程线四道清单闸：文件名以 engineering_gate.py 的 path_of() 为准（spec/contract/testplan/release）
    eng_dir = ROOT / "gates" / "engineering"
    eng_ledgers = {k: eng_dir / ("%s-%s.json" % (k, slug))
                   for k in ("spec", "contract", "testplan", "release")}

    def g(gid, stage, name, required=False, cmd=None, missing=None,
          hint="", inputs=None):
        return {"id": gid, "stage": stage, "name": name, "required": required,
                "cmd": cmd, "missing": list(missing or []), "hint": hint,
                "inputs": [str(x) for x in (inputs or [])]}

    research = [
        # ---- S0 选题 / 检索
        g("preflight", "S0", "开题撞车检查", True,
          [CHECK, "preflight", "--slug", slug],
          [] if pre.is_file() else ["缺 %s（先 preflight --slug %s --init）" % (pre, slug)],
          inputs=[pre]),
        g("status", "S0", "精读状态视图", False, [CHECK, "status"]),
        g("swarm", "S0", "群体检索查全（线索）", False,
          [CHECK, "swarm", "report", "--plan", plan, "--merged", merged],
          [s for s, q in (("缺 %s" % plan, plan), ("缺 %s" % merged, merged))
           if not q.is_file()],
          "python gates/cli.py swarm plan --file stmt.json → merge → report",
          inputs=[plan, merged]),
        g("pipeline", "S0", "论文入库 / 精读", False, None,
          hint="python gates/cli.py pipeline <DOI/arXiv/PMC>；全文 <20000 字符标摘要级"),
        # ---- S1 研究 / 实验
        g("premise", "S1", "承重前提台账", True,
          [CHECK, "premise", "--file", premise],
          [] if premise.is_file() else ["缺 %s（先 premise --template 建台账）" % premise],
          inputs=[premise]),
        g("usage", "S1", "用法闸门（社区基线）", True,
          [CHECK, "usage", "check", "--slug", slug],
          [] if usage.is_file() else ["缺台账：usage init --slug %s 并填完" % slug],
          inputs=[usage]),
        g("overfit", "S1", "过拟合闸门（调参/评估分离）", True,
          [CHECK, "overfit", "check", "--slug", slug],
          [] if overfit.is_file() else ["缺台账：overfit init --slug %s 并填完" % slug],
          inputs=[overfit]),
        g("model", "S1", "换模型 / 训练闸", False, None,
          hint="python gates/cli.py model check --model <名>"),
        # ---- S2 回溯 / 审计
        g("ready", "S2", "精读准入（卡片逐张）", True,
          [CHECK, "ready"] + [str(c) for c in cards],
          [] if cards else ["卡片目录 0 张：先 pipeline 入库并精读"],
          inputs=cards),
        g("answer", "S2", "答案闸（claims 台账）", True,
          [CHECK, "answer", "--file", claims],
          [] if claims.is_file() else ["缺 %s：把要引用的断言逐条登记" % claims],
          inputs=[claims]),
        g("check", "S2", "单条用法总闸", False, None,
          hint="python gates/cli.py check --card <卡> --use \"<用法>\"；exit 0 才写「可信」"),
        g("arith", "S2", "算术一致性", False, None,
          hint="python gates/cli.py arith <卡或表>"),
        g("entail", "S2", "语义蕴含审计（范围/因果）", False, None,
          hint="python gates/cli.py entail --file <draft.json>"),
        g("council", "S2", "群体挑战 / 反对票", False, None,
          hint="python gates/cli.py council verify / oppose --claim \"...\""),
        # ---- S3 成稿
        g("paper", "S3", "论文闸（引用闭环/数字/结构）", True,
          [CHECK, "paper", "--file", ms]
          + (["--claims", str(claims)] if claims.is_file() else []),
          [] if ms else ["还没有稿件（候选：%s）"
                         % ", ".join(str(_resolve(c, line))
                                     for c in (inv.get("manuscript") or ["manuscript.md"]))],
          inputs=[ms] + ([claims] if claims.is_file() else [])),
    ]
    out = _apply_waivers(_by_profile(cfg, research, slug, eng_ledgers), cfg)
    ig = _norm_ignore(cfg.get("repo_fp_ignore"))
    for g in out:
        if g.get("repo_fp"):
            g["repo_ignore"] = list(ig)
    return out


# 只有条件闸可声明「不适用」；硬闸（spec / contract / testplan / release / selftest
# 等）与其它闸写 waiver 一律忽略并提示，C0 类约束不可绕过。
WAIVABLE_GATES = {"usage", "overfit"}


def _apply_waivers(gates: list[dict], cfg: dict) -> list[dict]:
    """不适用声明（workbench_config.json 的 waivers）：给了 ≥10 字理由 → 该闸降为非必过。

    只有条件闸（usage / overfit）可声明不适用；其它闸写 waiver 会被忽略并提示，
    仍按必过处理（C0 类约束不可绕过）。
    status 显示「➖ 不适用」而不是 ✅；必过集合不含它，advance 不再等它。
    理由不足 10 字视为没声明，照旧必过（status 里给提示）。
    用法：\"waivers\": {\"usage\": \"本次不调参、不选模型、不引入新方法\", ...}
    """
    wv = cfg.get("waivers") or {}
    for g in gates:
        w = wv.get(g["id"])
        if isinstance(w, dict):
            w = w.get("reason")
        w = str(w or "").strip()
        if not w:
            continue
        if g["id"] not in WAIVABLE_GATES:
            g["waive_note"] = ("该闸不可声明不适用（只有 usage / overfit 可 waive），"
                               "仍按必过处理：%s" % w)
            continue
        if len(w) < 10:
            g["waive_note"] = "不适用声明过短（<10 字），仍按必过处理：%s" % w
            continue
        g["required"] = False
        g["waived"] = w
    return gates


# engineering 侧复用两类都成立的门槛（用法基线 / 过拟合 / 自检），
# 加工程专属的四道清单闸：需求（S0）/ 接口（S1）/ 验证（S2）/ 发布（S3）。
# 撞车检查 preflight 是研究线闸，工程线不设（工程需求由 spec 台账把关）。
# 仓库指纹只给真跑命令的闸（testplan / release）：改了项目代码，验证与发布记录
# 自然过期；spec / contract / usage / overfit / selftest 这类前期清单闸不跟
# 项目代码一起过期，免得未结事项一直吵（它们的台账改了仍按输入指纹过期）。
ENGINEERING_STAGE = {
    "usage": "S1",       # 实现与集成：动手前认社区基线
    "overfit": "S1",     # 实现与集成：别在同一批数据上自洽
    "selftest": "S2",    # 测试与验证：闸门自检全绿
}

ENGINEERING_EXTRA = [
    ("spec", "S0", "需求与约束闸（需求/约束/验收/非目标）"),
    ("contract", "S1", "接口契约闸（接口/调用方/兼容）"),
    ("testplan", "S2", "验证矩阵闸（判据→命令真跑+退出码）"),
    ("release", "S3", "发布闸（影响面/回滚/复盘）"),
]

# 只有这两个闸真跑命令（台账里的命令由 check 执行），仓库状态变了它们的记录才该过期
REPO_GATES = {"testplan", "release"}

# engineering-lite（小改动短路径）：两段两闸。testplan 真跑是底线，
# release 用 --lite 简版（变更说明/影响面/回滚），不要求发布后检查与复盘。
LITE_GATES = [
    ("testplan", "S0", "验证矩阵闸（命令真跑，全部 exit 0）"),
    ("release", "S1", "发布闸（简版：变更说明/影响面/回滚）"),
]


def _ledger_gate(gid: str, slug: str, stage: str, name: str,
                 ledgers: dict, extra: list | None = None) -> dict:
    ledger = ledgers[gid]
    return {
        "id": gid, "stage": stage, "name": name, "required": True,
        "repo_fp": gid in REPO_GATES,
        "cmd": [CHECK, gid, "check", "--slug", slug] + (extra or []),
        "missing": [] if ledger.is_file()
        else ["缺台账：%s init --slug %s 并填完" % (gid, slug)],
        "hint": "python gates/cli.py %s init --slug %s" % (gid, slug),
        "inputs": [str(ledger)],
    }


def _engineering_gates(research: list[dict], slug: str,
                       ledgers: dict) -> list[dict]:
    out = [dict(g, stage=ENGINEERING_STAGE[g["id"]], required=True)
           for g in research if g["id"] in ENGINEERING_STAGE]
    out.append({
        "id": "selftest", "stage": "S2", "name": "闸门自检（全绿才算验证过）",
        "required": True,
        "cmd": [CHECK, "selftest"], "missing": [],
        "hint": "python gates/cli.py selftest：任一项红先停",
        "inputs": [],
    })
    for gid, stage, name in ENGINEERING_EXTRA:
        out.append(_ledger_gate(gid, slug, stage, name, ledgers))
    return out


def _lite_gates(slug: str, ledgers: dict) -> list[dict]:
    return [_ledger_gate(gid, slug, stage, name, ledgers,
                         ["--lite"] if gid == "release" else None)
            for gid, stage, name in LITE_GATES]


def _by_profile(cfg: dict, research: list[dict], slug: str,
                ledgers: dict) -> list[dict]:
    """按 profile 选闸门集合；hybrid 由 phase_profile 逐段切换（按阶段，不按项目）。

    默认 research：返回结果与拆分前完全一致。
    """
    profile = str(cfg.get("profile") or "research").strip()
    if profile not in PROFILE_CHOICES:
        raise SystemExit("未知 profile：%s（可选：%s）"
                         % (profile, "/".join(PROFILE_CHOICES)))
    if profile == "research":
        return research
    if profile == "engineering":
        return _engineering_gates(research, slug, ledgers)
    if profile == "engineering-lite":
        return _lite_gates(slug, ledgers)
    pp = cfg.get("phase_profile") or {}
    eng = _engineering_gates(research, slug, ledgers)
    out = []
    for sid in (s["id"] for s in cfg["stages"]):
        pick = "engineering" if str(pp.get(sid) or "").strip() == "engineering" \
            else "research"
        pool = eng if pick == "engineering" else research
        out.extend(g for g in pool if g["stage"] == sid)
    return out


def gate_state(gate: dict, recs: list[dict]) -> str:
    hits = [r for r in recs if r.get("gate") == gate["id"]]
    if not hits:
        return "未跑"
    last = hits[-1]
    if is_stale(last):
        return "过期"
    return {0: "通过", 1: "拒绝", 2: "拒绝", 3: "不足"}.get(last.get("exit"), "未判定")


def gate_view(gate: dict, recs: list[dict]) -> str:
    """状态优先级：真实记录 > 缺输入 > 手工/未跑；声明不适用且没跑过 → 不适用。

    记录是「当时确实执行过」的凭证；输入后来被挪走不应把已通过的闸门洗成缺输入。
    """
    state = gate_state(gate, recs)
    if state != "未跑":
        return state
    if gate.get("waived"):
        return "不适用"
    if gate.get("missing"):
        return "缺输入"
    if gate.get("cmd") is None:
        return "手工"
    return "未跑"


def required_in_stage(stage: str, gates: list[dict]) -> list[dict]:
    return [g for g in gates if g["stage"] == stage and g["required"]]


def required_pending(stage: str, gates: list[dict],
                     recs: list[dict]) -> list[tuple[dict, str]]:
    out = []
    for g in required_in_stage(stage, gates):
        v = gate_view(g, recs)
        if v != "通过":
            out.append((g, v))
    return out


# ---------------------------------------------------------------- 展示

def _human(cmd: list) -> str:
    parts = []
    for x in cmd:
        s = str(x)
        try:
            s = str(Path(s).relative_to(ROOT)).replace("\\", "/")
        except ValueError:
            pass
        parts.append('"%s"' % s if " " in s else s)
    return "python " + " ".join(parts)


def _tail(out: str, n: int) -> list[str]:
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    return lines[-n:] if n > 0 else []


def _clip(out: str, limit: int = 1200) -> str:
    s = (out or "").strip()
    return s if len(s) <= limit else s[:limit] + "…（截断）"


def status_hint(stage: str, ids: list[str], pending: list, no_req: list[str],
                profile: str) -> str:
    """cmd_status 末尾的推进提示（单独成函数便于自检）。"""
    if pending:
        return "本段必过闸未完成：%s" % "，".join(
            "%s(%s)" % (g["id"], v) for g, v in pending)
    if stage in no_req:
        return ("⚠ 本段 %s 在 profile=%s 下没有必过闸：空集合不算通过，flow advance 会拦"
                "（先定门槛或换 profile）。" % (stage, profile))
    if stage == ids[-1]:
        return ("末段必过闸已全部 exit 0：本线在 %s 收口，没有下一段可进（回退放行）。"
                % stage)
    return "本段必过闸已全部 exit 0；可 flow advance 进下一段。"


LITE_SCOPE_HINT = ("ℹ engineering-lite 两闸适合表现层 / 小改动；涉及接口、契约、数据边界"
                   "或绑定的改动请改用 engineering（spec / contract 先行）。")


def profile_hint(profile: str) -> str | None:
    """按 profile 给出适用面提示（单独成函数便于自检）。"""
    if profile == "engineering-lite":
        return LITE_SCOPE_HINT
    return None


def advance_note_error(cur: str, target: str, note: str, force: bool,
                       ids: list[str]) -> str | None:
    """前进或强推必须写切段理由（至少 4 字）；回退放行。"""
    if target not in ids or cur not in ids:
        return None
    forward = ids.index(target) > ids.index(cur)
    if (forward or force) and len((note or "").strip()) < 4:
        return "前进或强推必须配 --note 写切段理由（至少 4 字）"
    return None


def acceptance_selfcheck_hint(line: str, stage: str = "S1",
                              spec_dir: Path | None = None,
                              stage_name: str | None = None) -> str | None:
    """工程线 S1（实现）收尾自查提示：对照 spec 的 acceptance 逐条确认已实现。

    只提示不拦截：让「实现完 → 进 S2 验证」之间多一次对照验收判据的检查，
    避免像「复位键恢复默认相机」这类缺口拖到 S2 真跑时才发现。
    传了 stage_name 时只认名为「实现」的段（engineering-lite 的 S1 是交付，不提示）。
    """
    if stage_name is not None:
        if stage_name != "实现":
            return None
    elif stage != "S1":
        return None
    d = Path(spec_dir) if spec_dir is not None else (ROOT / "gates" / "engineering")
    p = d / ("spec-%s.json" % line)
    if not p.exists():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    acc = [str(x).strip() for x in (doc.get("acceptance") or []) if str(x).strip()]
    if not acc:
        return None
    try:
        rel = p.relative_to(ROOT).as_posix()
    except Exception:
        rel = p.as_posix()
    return ("✎ 实现收尾自查：对照 %s 的 %d 条 acceptance 逐条确认已实现"
            "（缺项现在 S1 补齐），再进 S2 真跑验证" % (rel, len(acc)))


def cmd_status(cfg: dict, line: str) -> int:
    if not line_dir(line).is_dir():
        print("❌ 没有这条线：%s（先把 workbench/_template 复制成 workbench/%s）"
              % (line_dir(line), line))
        return 2
    inv = inventory(cfg, line)
    st, exists = load_stage(cfg, line)
    ids = [s["id"] for s in cfg["stages"]]
    gates = gates_for(cfg, line)
    print("线：%s（%s）" % (line, line_dir(line)))
    prof = str(cfg.get("profile") or "research")
    extra = ""
    if prof == "hybrid":
        pp = cfg.get("phase_profile") or {}
        extra = "  ｜ 分段：" + "，".join(
            "%s=%s" % (s["id"], pp.get(s["id"]) or "research") for s in cfg["stages"])
    print("profile：%s（闸门集合来源）%s" % (prof, extra))
    p_hint = profile_hint(prof)
    if p_hint:
        print(p_hint)
    print("阶段：%s（自 %s）%s" % (st["stage"], st.get("since") or "未记",
                                "" if exists else "  [stage.json 缺失，按默认跑]"))
    print("库存：卡片 %d ｜ 精读凭证 %d ｜ claims %d（evidence %d）｜ 稿件 %s"
          % (inv["cards"], inv["credentials"], inv["claims"],
             inv["evidence_claims"], "有" if inv["manuscript"] else "无"))
    print("")
    for s in cfg["stages"]:
        sid = s["id"]
        recs = st["gate_records"].get(sid, [])
        mark = "  ← 当前" if sid == st["stage"] else ""
        print("%s %s（%s）%s" % (sid, s["name"], "%d 条记录" % len(recs), mark))
        for g in (x for x in gates if x["stage"] == sid):
            v = gate_view(g, recs)
            star = "*" if g["required"] else " "
            print("   %s%s %-16s %-8s %s"
                  % (star, ICON.get(v, "?"), g["id"], v, g["name"]))
            if v == "缺输入":
                print("        └ %s" % g["missing"][0])
            if v == "过期":
                print("        └ 过期：闸门代码、输入或仓库内容与记账时不一致，重跑后再记账")
            if v == "不适用":
                print("        └ 声明：%s" % g.get("waived", ""))
            if g.get("waive_note"):
                print("        └ ⚠ %s" % g["waive_note"])
            last = [r for r in recs if r.get("gate") == g["id"]]
            if last and last[-1].get("log"):
                print("        └ 日志：%s" % last[-1]["log"])
    no_req = [s["id"] for s in cfg["stages"] if not required_in_stage(s["id"], gates)]
    other_no_req = [sid for sid in no_req if sid != st["stage"]]
    if other_no_req:
        print("")
        print("⚠ 以下段在 profile=%s 下没有必过闸：%s（空集合不算通过，advance 会拦）"
              % (prof, "，".join(other_no_req)))
    pending = required_pending(st["stage"], gates, st["gate_records"].get(st["stage"], []))
    print("")
    print(status_hint(st["stage"], ids, pending, no_req, prof))
    cur_name = next((s["name"] for s in cfg["stages"] if s["id"] == st["stage"]), "")
    s1_hint = acceptance_selfcheck_hint(line, st["stage"], stage_name=cur_name)
    if s1_hint:
        print(s1_hint)
    gaps = [i for i in ids[:ids.index(st["stage"])]
            if not (st["gate_records"].get(i) or [])]
    if gaps:
        print("⚠ 历史越段：%s 没有收口记录；不得把历史阶段写成已收口。" % ", ".join(gaps))
    issues = []
    for g in gates:
        v = gate_view(g, st["gate_records"].get(g["stage"], []))
        if v in ("不足", "拒绝", "过期"):
            issues.append("%s %s（%s，%s，%s）"
                          % (ICON.get(v, "?"), g["id"], g["stage"], v,
                             "必过" if g["required"] else "非必过"))
    if issues:
        print("未结事项（不算收口，逐条回应或重跑）：")
        for s in issues:
            print("   " + s)
    else:
        print("未结事项：无（已记录的闸门均 exit 0）")
    print("（* = 必过闸；⬜未跑 ⛔缺输入 ✋手工 ✅通过 🟡不足 🔴拒绝 ⚠️过期 ➖不适用）")
    return 0


# ---------------------------------------------------------------- 执行 / 记账

def cmd_run(cfg: dict, line: str, stage: str | None, tail: int) -> int:
    ids = [s["id"] for s in cfg["stages"]]
    st, _ = load_stage(cfg, line)
    target = stage or st["stage"]
    if target not in ids:
        print("❌ 未知阶段 %s（可选：%s）" % (target, "/".join(ids)))
        return 2
    gates = [x for x in gates_for(cfg, line) if x["stage"] == target]
    recs = st["gate_records"].setdefault(target, [])
    print("线：%s ｜ 阶段：%s ｜ 闸门 %d 条" % (line, target, len(gates)))
    runs, fails, skipped = 0, [], []
    for g in gates:
        if g["cmd"] is None:
            continue
        if g["missing"]:
            skipped.append(g["id"])
            print("%s %-16s 缺输入：%s" % (ICON["缺输入"], g["id"], g["missing"][0]))
            continue
        cmd = [sys.executable] + [str(x) for x in g["cmd"]]
        human = _human(g["cmd"])
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        out = (r.stdout or "") + (r.stderr or "")
        log = _write_log(line, g["id"], out)
        rec = {"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "gate": g["id"], "name": g["name"], "cmd": human,
               "exit": r.returncode, "auto": True,
               "ok": r.returncode == 0, "out": _clip(out),
               "log": log, "fp": gate_fp(g)}
        recs.append(rec)
        runs += 1
        print("%s %-16s exit %d  %s"
              % (ICON.get(gate_state(g, [rec]), "?"), g["id"], r.returncode, human))
        print("     └ 日志：%s" % log)
        for ln in _tail(out, tail):
            print("     " + ln)
        if g["required"] and r.returncode != 0:
            fails.append((g["id"], r.returncode))
    if runs:
        save_stage(cfg, line, st)
    print("")
    print("执行 %d 条，缺输入 %d 条，记录已写入 stage.json" % (runs, len(skipped)))
    if fails:
        worst = max(e for _, e in fails)
        print("❌ 必过闸未通过：%s" % "，".join("%s(exit %d)" % f for f in fails))
        return 2 if worst == 2 else 3
    req_missing = [g for g in gates if g["required"] and g["missing"]]
    if req_missing:
        print("⛔ 必过闸缺输入：%s —— 补输入后重跑；不许靠换措辞绕过"
              % "，".join(g["id"] for g in req_missing))
        return 3
    if not required_in_stage(target, gates):
        print("⚠ 本段在 profile=%s 下没有必过闸：空集合不算通过，advance 会拦"
              % (cfg.get("profile") or "research"))
        return 0
    print("✅ 本段可自动化的必过闸全部 exit 0")
    return 0


def record_reject_reason(g: dict) -> str | None:
    """record 只接受手工闸（无自动命令）；有自动命令的闸必须 flow run 真跑。"""
    if g.get("cmd"):
        return "该闸有自动命令，必须用 flow run 真跑；record 只接受手工闸"
    return None


def cmd_record(cfg: dict, line: str, gid: str, code: int, out: str) -> int:
    gates = {g["id"]: g for g in gates_for(cfg, line)}
    g = gates.get(gid)
    if not g:
        print("❌ 未知闸门 %s（可选：%s）" % (gid, "/".join(gates)))
        return 2
    why = record_reject_reason(g)
    if why:
        print("❌ %s %s（%s）" % (gid, why, _human(g["cmd"])))
        return 2
    if not out.strip():
        print("❌ --out 必填：写命令与真实输出摘要，不许只写「已通过」")
        return 2
    st, _ = load_stage(cfg, line)
    recs = st["gate_records"].setdefault(g["stage"], [])
    rec = {"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "gate": gid, "name": g["name"],
           "cmd": _human(g["cmd"]) if g.get("cmd") else (g.get("hint") or gid),
           "exit": code, "auto": False,
           "ok": code == 0, "out": _clip(out),
           "log": _write_log(line, gid, out), "fp": gate_fp(g)}
    recs.append(rec)
    save_stage(cfg, line, st)
    print("✅ 已记账：%s → %s exit %d（%s）"
          % (gid, g["stage"], code, gate_state(g, [rec])))
    print("   └ 日志：%s" % rec["log"])
    return 0


def advance_block(stage: str, gates: list[dict],
                  recs: list[dict]) -> tuple[str, str]:
    """本段进下一段前的闸门检查。("", "")=放行；("empty"|"pending", 原因)=拦。"""
    if not required_in_stage(stage, gates):
        return "empty", "本段 %s 没有必过闸：空集合不等于通过" % stage
    pending = required_pending(stage, gates, recs)
    if pending:
        return "pending", "必过闸未完成：" + "，".join(
            "%s(%s)" % (g["id"], v) for g, v in pending)
    return "", ""


def cmd_advance(cfg: dict, line: str, target: str, note: str, force: bool) -> int:
    wb = _load_wb()
    ids = [s["id"] for s in cfg["stages"]]
    if target not in ids:
        print("❌ 未知阶段 %s（可选：%s）" % (target, "/".join(ids)))
        return 2
    st, _ = load_stage(cfg, line)
    inv = inventory(cfg, line)
    cur = st["stage"]
    ok, msg = wb.stage_guard(cur, target, inv, st["gate_records"], cfg, force)
    if not ok:
        print("❌ " + msg)
        return 2
    if target == cur:
        print("✅ " + msg)
        return 0
    err = advance_note_error(cur, target, note, force, ids)
    if err:
        print("❌ " + err)
        return 2
    if ids.index(target) > ids.index(cur) and not force:
        kind, why = advance_block(cur, gates_for(cfg, line),
                                  st["gate_records"].get(cur, []))
        if kind == "pending":
            print("❌ " + why)
            print("   （工作台守卫本身放行：%s）" % msg)
            print("   先 flow run / flow record 补记账；确需强推加 --force --note 写理由")
            return 2
        if kind == "empty":
            print("❌ %s（profile=%s）。" % (why, cfg.get("profile") or "research"))
            print("   先给这一段定门槛（或换 profile）；确需强推加 --force --note 写理由")
            return 2
    print("✅ " + msg)
    st["stage"] = target
    st["since"] = dt.date.today().isoformat()
    st["line"] = line
    st["manuscript"] = inv["manuscript_path"]
    st["note"] = note or st.get("note", "")
    save_stage(cfg, line, st)
    with (line_dir(line) / "stage_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "from": cur, "to": target, "note": note,
        }, ensure_ascii=False) + "\n")
    print("✅ %s → %s 已写入 stage.json" % (cur, target))
    cur_name = next((s["name"] for s in cfg["stages"] if s["id"] == cur), "")
    s1_hint = acceptance_selfcheck_hint(line, cur, stage_name=cur_name)
    if s1_hint:
        print(s1_hint)
    return 0


# ---------------------------------------------------------------- 自检

def _selftest() -> int:
    wb = _load_wb()
    cfg = json.loads(json.dumps(wb.DEFAULT_CFG, ensure_ascii=False))
    cases: list[tuple[str, bool, str]] = []

    def ok(name, got, want):
        cases.append((name, got == want, "%s（期望 %s，实际 %s）" % (name, want, got)))

    g_pre = {"id": "preflight", "stage": "S0", "name": "开题撞车检查",
             "required": True, "cmd": [CHECK, "preflight", "--slug", "s"],
             "missing": [], "hint": ""}
    ok("空串归一为空表", normalize_records(""), [])
    ok("旧文串保留为一条", len(normalize_records("人写的记录")), 1)
    ok("无记录=未跑", gate_state(g_pre, []), "未跑")
    ok("exit0=通过", gate_state(g_pre, [{"gate": "preflight", "exit": 0}]), "通过")
    ok("exit3=不足", gate_state(g_pre, [{"gate": "preflight", "exit": 3}]), "不足")
    ok("exit2=拒绝", gate_state(g_pre, [{"gate": "preflight", "exit": 2}]), "拒绝")
    ok("别的闸记录不算", gate_state(g_pre, [{"gate": "status", "exit": 0}]), "未跑")
    ok("通过记录优先于缺输入",
       gate_view(dict(g_pre, missing=["缺 x"]), [{"gate": "preflight", "exit": 0}]),
       "通过")
    ok("无记录+缺输入=缺输入",
       gate_view(dict(g_pre, missing=["缺 x"]), []), "缺输入")
    ok("缺输入算未完成",
       [(g["id"], v) for g, v in
        required_pending("S0", [dict(g_pre, missing=["缺 x"])], [])],
       [("preflight", "缺输入")])
    ok("必过已过不再 pending",
       required_pending("S0", [g_pre], [{"gate": "preflight", "exit": 0}]), [])
    ok("非必过不计", required_pending("S0", [dict(g_pre, required=False)], []), [])

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "input.json"
        f.write_text("v1", encoding="utf-8")
        g_in = dict(g_pre, inputs=[str(f)])
        fp = gate_fp(g_in)
        ok("指纹：无 fp 不算过期",
           is_stale({"gate": "preflight", "exit": 0}), False)
        ok("指纹：一致不过期",
           is_stale({"gate": "preflight", "exit": 0, "fp": fp}), False)
        f.write_text("v2", encoding="utf-8")
        ok("指纹：输入改了=过期",
           is_stale({"gate": "preflight", "exit": 0, "fp": fp}), True)
        fp2 = gate_fp(g_in)
        f.unlink()
        ok("指纹：输入删了=过期",
           is_stale({"gate": "preflight", "exit": 0, "fp": fp2}), True)
        ok("指纹：代码变了=过期",
           is_stale({"gate": "preflight", "exit": 0,
                     "fp": {"code": "deadbeefdeadbeef", "inputs": {}}}), True)
    ok("过期算未完成",
       [v for _, v in required_pending(
           "S0", [dict(g_pre, missing=[])],
           [{"gate": "preflight", "exit": 0,
             "fp": {"code": "deadbeefdeadbeef", "inputs": {}}}])],
       ["过期"])

    gates = gates_for(cfg, "_selftest_不存在")
    ids = [g["id"] for g in gates]
    ok("闸门 id 唯一", len(ids), len(set(ids)))
    req = {s: sorted(g["id"] for g in gates if g["stage"] == s and g["required"])
           for s in ("S0", "S1", "S2", "S3")}
    ok("S0 必过=preflight", req["S0"], ["preflight"])
    ok("S1 必过=premise/overfit/usage", req["S1"], ["overfit", "premise", "usage"])
    ok("S2 必过=answer/ready", req["S2"], ["answer", "ready"])
    ok("S3 必过=paper", req["S3"], ["paper"])
    ok("无卡片时 ready 标缺输入",
       [g for g in gates if g["id"] == "ready"][0]["missing"] != [], True)
    ok("exit1=拒绝（ready 拒卡不再显示未判定）",
       gate_state(g_pre, [{"gate": "preflight", "exit": 1}]), "拒绝")

    g_eng = gates_for(dict(cfg, profile="engineering"), "_selftest_不存在")
    ok("engineering 必过闸 id（不含撞车 preflight）",
       sorted(g["id"] for g in g_eng if g["required"]),
       ["contract", "overfit", "release", "selftest",
        "spec", "testplan", "usage"])
    ok("engineering 不设撞车闸 preflight",
       [g["id"] for g in g_eng if g["id"] == "preflight"], [])
    ok("engineering 不搬研究专属闸",
       [g["id"] for g in g_eng if g["id"] in ("ready", "answer", "paper")], [])
    ok("engineering S0 必过=spec",
       [g["id"] for g in required_in_stage("S0", g_eng)], ["spec"])
    ok("engineering S1 必过=usage/overfit/contract",
       sorted(g["id"] for g in required_in_stage("S1", g_eng)),
       ["contract", "overfit", "usage"])
    ok("engineering S2=selftest/testplan",
       [g["id"] for g in g_eng if g["stage"] == "S2"], ["selftest", "testplan"])
    ok("engineering S3 必过=release",
       [g["id"] for g in required_in_stage("S3", g_eng)], ["release"])
    ok("无台账时四道清单闸标缺输入",
       all([g for g in g_eng if g["id"] == gid][0]["missing"] != []
           for gid in ("spec", "contract", "testplan", "release")), True)
    g_hy = gates_for(dict(cfg, profile="hybrid",
                          phase_profile={"S2": "engineering", "S3": "engineering"}),
                     "_selftest_不存在")
    ok("hybrid S2 切到 engineering",
       [g["id"] for g in g_hy if g["stage"] == "S2"], ["selftest", "testplan"])
    ok("hybrid S3 用 release 不残留 paper",
       [g["id"] for g in g_hy if g["stage"] == "S3"], ["release"])
    ok("hybrid 各闸 id 不重复",
       len([g["id"] for g in g_hy]), len({g["id"] for g in g_hy}))
    ok("hybrid 闸数=11", len(g_hy), 11)
    try:
        gates_for(dict(cfg, profile="research2"), "_selftest_不存在")
        bad_profile = ""
    except SystemExit as e:
        bad_profile = str(e)
    ok("未知 profile 直接拒", bad_profile.startswith("未知 profile"), True)
    ok("advance_block：空必过集合拦", advance_block("S3", [], [])[0], "empty")
    ok("advance_block：必过未跑拦", advance_block("S0", gates, [])[0], "pending")
    ok("advance_block：必过全过放行",
       advance_block("S0", gates, [{"gate": "preflight", "exit": 0}]), ("", ""))
    ok("末段 profile：engineering",
       _final_profile(dict(cfg, profile="engineering")), "engineering")
    ok("末段 profile：hybrid 末段工程",
       _final_profile(dict(cfg, profile="hybrid",
                           phase_profile={"S3": "engineering"})), "engineering")
    ok("末段 profile：hybrid 末段研究",
       _final_profile(dict(cfg, profile="hybrid",
                           phase_profile={"S2": "engineering"})), "research")

    # ---- engineering-lite：小改动短路径
    g_lite = gates_for(dict(cfg, profile="engineering-lite"), "_selftest_不存在")
    ok("lite 只有 testplan/release",
       sorted(g["id"] for g in g_lite), ["release", "testplan"])
    lite_st = {g["id"]: g["stage"] for g in g_lite}
    ok("lite 阶段：testplan@S0 / release@S1",
       (lite_st.get("testplan"), lite_st.get("release")), ("S0", "S1"))
    ok("lite release 用 --lite 简版",
       [g for g in g_lite if g["id"] == "release"][0]["cmd"][-1], "--lite")
    ok("lite 两闸都是必过", all(g["required"] for g in g_lite), True)
    ok("末段 profile：lite 按工程线",
       _final_profile(dict(cfg, profile="engineering-lite")), "engineering")

    # ---- 不适用声明（waivers）
    cfg_w = dict(cfg, profile="engineering",
                 waivers={"usage": "本次为纯文档修复，不调参不选模型不引入新方法",
                          "overfit": "太短"})
    g_w = gates_for(cfg_w, "_selftest_不存在")
    u = [g for g in g_w if g["id"] == "usage"][0]
    o = [g for g in g_w if g["id"] == "overfit"][0]
    ok("声明不适用 → 降为非必过", u["required"], False)
    ok("声明不适用 → 状态「不适用」", gate_view(u, []), "不适用")
    ok("声明不适用 → 不在必过集合",
       sorted(g["id"] for g in required_in_stage("S1", g_w)),
       ["contract", "overfit"])
    ok("理由过短 → 仍必过", o["required"], True)
    ok("理由过短 → 有提示", bool(o.get("waive_note")), True)
    # 硬闸不可 waive：spec / contract / testplan / release / selftest 写 waiver 一律忽略
    cfg_w2 = dict(cfg, profile="engineering",
                  waivers={"spec": "本次没有硬约束，需求台账先跳过",
                           "testplan": "没有要跑的验证命令先跳过",
                           "selftest": "这次不自检了先跳过"})
    g_w2 = gates_for(cfg_w2, "_selftest_不存在")
    for gid in ("spec", "testplan", "selftest"):
        hg = [g for g in g_w2 if g["id"] == gid][0]
        ok("硬闸 %s 写 waiver → 仍必过且未标不适用" % gid,
           (hg["required"], bool(hg.get("waived"))), (True, False))
        ok("硬闸 %s 写 waiver → 有忽略提示" % gid, bool(hg.get("waive_note")), True)

    # 空必过闸集合：status 提示不得说「可 flow advance 进下一段」
    hint_empty = status_hint("S0", ["S0", "S1", "S2", "S3"], [], ["S0"], "engineering")
    ok("空必过闸：提示空集合不算通过",
       "空集合" in hint_empty and "可 flow advance" not in hint_empty, True)
    ok("正常段：仍提示可 advance",
       "可 flow advance" in status_hint("S0", ["S0", "S1", "S2", "S3"], [], [], "engineering"),
       True)
    ok("末段：提示收口",
       "收口" in status_hint("S3", ["S0", "S1", "S2", "S3"], [], [], "research"),
       True)

    # S1 收尾自查提示：对照 spec acceptance 逐条确认（只提示不拦截）
    with tempfile.TemporaryDirectory() as td:
        sp = Path(td)
        (sp / "spec-demo.json").write_text(json.dumps(
            {"slug": "demo",
             "acceptance": ["复位键恢复默认 3D 相机", "导出截图与基线一致"]},
            ensure_ascii=False), encoding="utf-8")
        h1 = acceptance_selfcheck_hint("demo", "S1", spec_dir=sp)
        ok("S1 收尾：提示对照 spec acceptance 自查",
           bool(h1) and "2 条 acceptance" in h1, True)
        ok("S2 不再提示", acceptance_selfcheck_hint("demo", "S2", spec_dir=sp), None)
        ok("无 spec 台账不提示", acceptance_selfcheck_hint("missing", "S1", spec_dir=sp), None)
        ok("非实现段（lite 的 S1 交付）不提示",
           acceptance_selfcheck_hint("demo", "S1", spec_dir=sp, stage_name="交付"), None)

    # 切段 note 强校验：前进 / 强推必须写理由，回退放行
    ids4 = ["S0", "S1", "S2", "S3"]
    ok("前进无 note → 拒绝",
       bool(advance_note_error("S0", "S1", "", False, ids4)), True)
    ok("前进 note 过短 → 拒绝",
       bool(advance_note_error("S0", "S1", " ok ", False, ids4)), True)
    ok("前进带 note → 放行",
       advance_note_error("S0", "S1", "验证通过，进交付", False, ids4), None)
    ok("强推无 note → 拒绝",
       bool(advance_note_error("S1", "S2", "", True, ids4)), True)
    ok("回退无 note → 放行",
       advance_note_error("S2", "S1", "", False, ids4), None)

    # lite 适用面提示
    ok("lite 有适用面提示", "表现层" in (profile_hint("engineering-lite") or ""), True)
    ok("engineering 无适用面提示", profile_hint("engineering"), None)

    # 项目配置忽略项 repo_fp_ignore：只传给带仓库指纹的闸，并记进记录指纹
    cfg_ig = json.loads(json.dumps(cfg, ensure_ascii=False))
    cfg_ig["profile"] = "engineering"
    cfg_ig["repo_fp_ignore"] = ["docs/", "*.min.js"]
    g_ig = {x["id"]: x for x in gates_for(cfg_ig, "_selftest_不存在")}
    ok("repo_fp_ignore 传到 testplan / release",
       g_ig["testplan"].get("repo_ignore") == sorted(["docs/", "*.min.js"])
       and g_ig["release"].get("repo_ignore") == sorted(["docs/", "*.min.js"]), True)
    ok("前期清单闸不带 repo_ignore",
       "repo_ignore" in g_ig["spec"], False)
    fp_ig = gate_fp(g_ig["testplan"])
    ok("带配置忽略项的记录指纹含 repo_ignore",
       fp_ig.get("repo_ignore") == sorted(["docs/", "*.min.js"]), True)
    cfg_def = json.loads(json.dumps(cfg, ensure_ascii=False))
    cfg_def["profile"] = "engineering"
    g_def = {x["id"]: x for x in gates_for(cfg_def, "_selftest_不存在")}
    ok("未配置 repo_fp_ignore 时为空表",
       g_def["testplan"].get("repo_ignore") == []
       and g_def["release"].get("repo_ignore") == [], True)

    # ---- 仓库状态指纹（只给真跑命令的工程闸：testplan / release）
    ok("仓库指纹只给 testplan / release",
       sorted(g["id"] for g in g_eng if g.get("repo_fp")), ["release", "testplan"])
    ok("preflight / spec 等前期闸不带仓库指纹",
       any(g.get("repo_fp") for g in g_eng if g["id"] in ("spec", "contract", "selftest")),
       False)
    ok("研究闸不带仓库指纹",
       any(g.get("repo_fp") for g in gates), False)
    ok("研究闸与工程闸里 testplan 之外的都不带仓库指纹",
       any(g.get("repo_fp") for g in gates + g_eng if g["id"] != "testplan" and g["id"] != "release"),
       False)
    fp_eng = gate_fp([g for g in g_eng if g["id"] == "testplan"][0])
    ok("testplan 记录含 repo 指纹", "repo" in fp_eng, True)
    ok("spec 记录不含 repo 指纹",
       "repo" in gate_fp([g for g in g_eng if g["id"] == "spec"][0]), False)
    ok("repo 指纹一致不过期",
       is_stale({"gate": "testplan", "exit": 0, "fp": fp_eng}), False)
    ok("repo 指纹变了 = 过期",
       is_stale({"gate": "testplan", "exit": 0,
                 "fp": dict(fp_eng, repo="ffffffffffffffff")}), True)

    # 仓库内容指纹：按文件内容算，不带 git HEAD；只排除根级同名目录
    gd = tempfile.mkdtemp(prefix="_wf_repo_")
    try:
        gr = Path(gd)
        (gr / "a.py").write_text("v1\n", encoding="utf-8")
        r0 = repo_fp(gr)
        (gr / "a.py").write_text("v2\n", encoding="utf-8")
        r1 = repo_fp(gr)
        (gr / "a.py").write_text("v3\n", encoding="utf-8")
        ok("改内容（改了又改）→ 指纹变", r0 != r1 and r1 != repo_fp(gr), True)
        (gr / "b.py").write_text("new1\n", encoding="utf-8")
        r3 = repo_fp(gr)
        (gr / "b.py").write_text("new2\n", encoding="utf-8")
        ok("新增/未跟踪文件内容变了 → 指纹变", r3 != repo_fp(gr), True)
        if subprocess.run(["git", "--version"], capture_output=True).returncode == 0:
            def _g(*a):
                return subprocess.run(["git"] + list(a), cwd=gr, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace")
            _g("init", "-q")
            _g("config", "user.email", "selftest@local")
            _g("config", "user.name", "selftest")
            before = repo_fp(gr)
            _g("add", "-A")
            _g("commit", "-qm", "init")
            ok("只提交、内容不变 → 指纹不变", repo_fp(gr) == before, True)
            # .gitignore 忽略的产物 / 日志 / .venv / 子目录 node_modules 不进指纹
            (gr / ".gitignore").write_text("dist/\n*.log\n.venv/\nnode_modules/\n", encoding="utf-8")
            gi0 = repo_fp(gr)
            (gr / "dist").mkdir(exist_ok=True)
            (gr / "dist" / "bundle.js").write_text("build\n", encoding="utf-8")
            (gr / "run.log").write_text("log\n", encoding="utf-8")
            (gr / ".venv").mkdir(exist_ok=True)
            (gr / ".venv" / "lib.py").write_text("venv\n", encoding="utf-8")
            (gr / "sub" / "node_modules").mkdir(parents=True, exist_ok=True)
            (gr / "sub" / "node_modules" / "x.js").write_text("dep\n", encoding="utf-8")
            ok("git 仓库：.gitignore 忽略的产物/日志/.venv/子目录 node_modules 不改指纹",
               repo_fp(gr) == gi0, True)
            (gr / "sub" / "real.py").write_text("real1\n", encoding="utf-8")
            gi1 = repo_fp(gr)
            (gr / "sub" / "real.py").write_text("real2\n", encoding="utf-8")
            ok("git 仓库：忽略目录旁的正常文件改动仍改指纹", repo_fp(gr) != gi1, True)
        # 根部 research/ 排除，但嵌套 src/research/ 必须计入
        (gr / "research").mkdir(exist_ok=True)
        h0 = repo_fp(gr)
        (gr / "research" / "x.md").write_text("log\n", encoding="utf-8")
        ok("根部 research/ 改日志不改指纹", repo_fp(gr) == h0, True)
        (gr / "src" / "research").mkdir(parents=True, exist_ok=True)
        hs0 = repo_fp(gr)
        (gr / "src" / "research" / "a.py").write_text("v1\n", encoding="utf-8")
        ok("嵌套 src/research/ 改代码必须改指纹", repo_fp(gr) != hs0, True)
        (gr / "gates" / "engineering").mkdir(parents=True, exist_ok=True)
        hg0 = repo_fp(gr)
        (gr / "gates" / "engineering" / "testplan-x.json").write_text("{\"a\":1}", encoding="utf-8")
        ok("写根下 gates/engineering/*.json 台账不改仓库指纹", repo_fp(gr) == hg0, True)
        hc0 = repo_fp(gr)
        (gr / "__pycache__").mkdir(exist_ok=True)
        (gr / "__pycache__" / "x.pyc").write_bytes(b"pyc")
        ok("__pycache__ 任意层都排除", repo_fp(gr) == hc0, True)
        # 默认只排除根 README.md 与主仓库工作流文档（含 docs/workflow/ 子树）；其它 Markdown / docs 下网页算运行内容
        (gr / "docs").mkdir(exist_ok=True)
        (gr / "docs" / "workflow.md").write_text("# wf v1\n", encoding="utf-8")
        (gr / "docs" / "workflow").mkdir(exist_ok=True)
        (gr / "docs" / "workflow" / "01-overview.md").write_text("# ov v1\n", encoding="utf-8")
        (gr / "README.md").write_text("# readme v1\n", encoding="utf-8")
        hm0 = repo_fp(gr)
        (gr / "README.md").write_text("# readme v2\n", encoding="utf-8")
        (gr / "docs" / "workflow.md").write_text("# wf v2\n", encoding="utf-8")
        (gr / "docs" / "workflow" / "01-overview.md").write_text("# ov v2\n", encoding="utf-8")
        ok("改根 README.md / 工作流文档（含 docs/workflow/ 子树）不改指纹", repo_fp(gr) == hm0, True)
        (gr / "docs" / "workflow-notes.md").write_text("notes\n", encoding="utf-8")
        ok("docs/workflow-notes.md 不在子树内 → 必须改指纹", repo_fp(gr) != hm0, True)
        hm0 = repo_fp(gr)
        (gr / "docs" / "index.html").write_text("<html>v1</html>\n", encoding="utf-8")
        ok("docs/index.html 新增必须改指纹", repo_fp(gr) != hm0, True)
        hm1 = repo_fp(gr)
        (gr / "docs" / "index.html").write_text("<html>v2</html>\n", encoding="utf-8")
        ok("改 docs/index.html 必须改指纹", repo_fp(gr) != hm1, True)
        hm2 = repo_fp(gr)
        (gr / "src" / "prompts").mkdir(parents=True, exist_ok=True)
        (gr / "src" / "prompts" / "system.md").write_text("prompt v1\n", encoding="utf-8")
        ok("新增 src/prompts/system.md 必须改指纹", repo_fp(gr) != hm2, True)
        hm3 = repo_fp(gr)
        (gr / "src" / "prompts" / "system.md").write_text("prompt v2\n", encoding="utf-8")
        ok("改 src/prompts/system.md 必须改指纹", repo_fp(gr) != hm3, True)

        # 项目配置忽略（repo_fp_ignore）：精确路径 / 目录前缀 / 通配符
        hm4 = repo_fp(gr)
        (gr / "docs" / "article.md").write_text("post\n", encoding="utf-8")
        ok("默认忽略外的 Markdown 改指纹", repo_fp(gr) != hm4, True)
        ig = _norm_ignore(["docs/index.html", "docs/article.md"])
        hi0 = repo_fp(gr, ig)
        (gr / "docs" / "index.html").write_text("<html>v3</html>\n", encoding="utf-8")
        (gr / "docs" / "article.md").write_text("post v2\n", encoding="utf-8")
        ok("项目声明忽略的路径改动不改指纹", repo_fp(gr, ig) == hi0, True)
        ok("ignore 精确路径", _ignore_hit("docs/index.html", ["docs/index.html"]), True)
        ok("ignore 不误伤同名后缀文件",
           _ignore_hit("other/index.html", ["docs/index.html"]), False)
        ok("ignore 目录前缀", _ignore_hit("logs/a/b.txt", ["logs/"]), True)
        ok("ignore 通配符（含 / 按路径）",
           _ignore_hit("docs/article.md", ["docs/*.md"]), True)
        ok("ignore 通配符（无 / 按任意层文件名）",
           _ignore_hit("src/prompts/system.md", ["*.md"]), True)
        ok("ignore 目录前缀不匹配同名嵌套目录",
           _ignore_hit("src/docs/index.html", ["docs/"]), False)
        (gr / "src_md").mkdir(exist_ok=True)
        (gr / "src_md" / "real.py").write_text("code\n", encoding="utf-8")
        ok("文档旁的代码文件仍计入指纹", repo_fp(gr, ig) != hi0, True)
    finally:
        import shutil as _sh
        _sh.rmtree(gd, ignore_errors=True)

    # record 只接受手工闸：有自动命令的闸（如 testplan / selftest）一律拒
    lite_g = {g["id"]: g for g in gates_for(dict(cfg, profile="engineering-lite"), "_selftest_不存在")}
    g_all = gates + g_eng + g_lite + list(lite_g.values())
    ok("record 拒绝有自动命令的闸",
       all(record_reject_reason(g) for g in g_all if g.get("cmd")), True)
    ok("record 接受手工闸（cmd 为 None）",
       all(record_reject_reason(g) is None for g in g_all if g.get("cmd") is None), True)
    ok("lite 的 testplan 有自动命令 → record 必拒",
       record_reject_reason(lite_g["testplan"]) is not None, True)

    # ---- 默认阶段名按 profile（显式写 stages 以配置为准）
    cfg_en = json.loads(json.dumps(cfg, ensure_ascii=False))
    wb.apply_profile_defaults(cfg_en, {"profile": "engineering"})
    ok("engineering 默认阶段名",
       [s["name"] for s in cfg_en["stages"]], ["需求", "实现", "验证", "交付"])
    cfg_en2 = json.loads(json.dumps(cfg, ensure_ascii=False))
    wb.apply_profile_defaults(cfg_en2, {"profile": "engineering-lite"})
    ok("lite 默认阶段名（两段）",
       [(s["id"], s["name"]) for s in cfg_en2["stages"]],
       [("S0", "实现"), ("S1", "交付")])

    inv0 = {"cards": 0, "credentials": 0, "claims": 0, "evidence_claims": 0,
            "manuscript": False, "manuscript_path": ""}
    ok("守卫：前段无记录必拦",
       wb.stage_guard("S0", "S1", inv0, {"S0": []}, cfg)[0], False)
    ok("守卫：有记录放行",
       wb.stage_guard("S0", "S1", inv0,
                      {"S0": [{"gate": "preflight", "exit": 0}]}, cfg)[0], True)
    ok("命令可读（相对仓库根）", _human([CHECK, "flow", "status"]),
       "python gates/cli.py flow status")

    # ---- flow init 脚手架：复制模板 + 改写 line/profile/since；已存在/非法参数拒绝
    import shutil
    test_line = "_selftest_init"
    tdir = ROOT / "workbench" / test_line
    if tdir.exists():
        shutil.rmtree(tdir)
    try:
        ns = argparse.Namespace(line=test_line, profile="engineering-lite")
        rc = cmd_init(ns)
        ok("init 创建新线（默认 lite）", rc, 0)
        ok("init 写出 workbench.py", (tdir / "workbench.py").is_file(), True)
        c_new = json.loads((tdir / "workbench_config.json").read_text(encoding="utf-8"))
        s_new = json.loads((tdir / "stage.json").read_text(encoding="utf-8"))
        ok("init 改写 line", c_new.get("line"), test_line)
        ok("init 写入 profile", c_new.get("profile"), "engineering-lite")
        ok("init 写入 since", bool(s_new.get("since")), True)
        ok("init 的 gate_records 只留本 profile 阶段（lite → S0/S1）",
           list((s_new.get("gate_records") or {}).keys()), ["S0", "S1"])
        ok("init 清掉模板说明 note", s_new.get("note"), "")
        rc2 = cmd_init(ns)
        ok("init 已存在拒绝覆盖", rc2, 2)
        rc3 = cmd_init(argparse.Namespace(line="中文线", profile="engineering-lite"))
        ok("init 拒绝非 ASCII 线名", rc3, 2)
        rc4 = cmd_init(argparse.Namespace(line="_selftest_bad", profile="nope"))
        ok("init 拒绝未知 profile", rc4, 2)
        cfg_new = load_cfg(test_line)
        ok("init 后的线可被 load_cfg 读入", cfg_new.get("profile"), "engineering-lite")
    finally:
        if tdir.exists():
            shutil.rmtree(tdir)

    bad = [c for c in cases if not c[1]]
    for name, good, detail in cases:
        print(("  PASS  " if good else "  FAIL  ") + detail)
    print("自检 %d/%d 通过" % (len(cases) - len(bad), len(cases)))
    return 0 if not bad else 1


def cmd_init(a) -> int:
    """flow init --line X [--profile p]：从模板复制一条新线并写好 line / profile / since。"""
    import shutil
    line = (a.line or "").strip()
    if not line:
        print("❌ flow init 需要 --line <新线名>（ASCII，如 my-line）")
        return 2
    if not line.isascii() or not line.replace("-", "").replace("_", "").isalnum():
        print("❌ 线名只用 ASCII 字母/数字/下划线/连字符：%s" % line)
        return 2
    prof = (a.profile or "engineering-lite").strip()
    if prof not in PROFILE_CHOICES:
        print("❌ profile 只支持：%s" % " / ".join(PROFILE_CHOICES))
        return 2
    tpl = ROOT / "workbench" / "_template"
    dst = ROOT / "workbench" / line
    if dst.exists():
        print("❌ 线已存在：%s" % dst)
        return 2
    if not (tpl / "workbench.py").is_file():
        print("❌ 缺少模板：%s" % tpl)
        return 2
    shutil.copytree(tpl, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    today = dt.date.today().isoformat()
    cfg_p = dst / "workbench_config.json"
    try:
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        cfg["line"] = line
        cfg["profile"] = prof
        cfg_p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:
        print("🔴 改写 workbench_config.json 失败：%s" % e)
        return 2
    st_p = dst / "stage.json"
    try:
        st = json.loads(st_p.read_text(encoding="utf-8"))
        st["line"] = line
        st["since"] = today
        st["note"] = ""
        # gate_records 只留本 profile 实际阶段，去掉模板里的其余段（如 lite 的 S2/S3）
        ids = [s["id"] for s in load_cfg(line).get("stages") or []]
        if ids:
            st["gate_records"] = {i: [] for i in ids}
            if st.get("stage") not in ids:
                st["stage"] = ids[0]
        st_p.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:
        print("🔴 改写 stage.json 失败：%s" % e)
        return 2
    print(f"✅ 已创建 workbench/{line}/（profile={prof}）")
    print("下一步：")
    if prof == "engineering-lite":
        print(f"  python gates/cli.py testplan init --slug {line}")
        print(f"  python gates/cli.py flow run --line {line}")
        print(f"  python gates/cli.py flow status --line {line}")
    else:
        print(f"  python gates/cli.py flow status --line {line}")
        print("  按 status 提示建台账 / 填清单后 flow run")
    print("（纯文档/调研无需上闸；小改动默认 engineering-lite，涉及接口/契约/数据边界/绑定再改 profile）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="研究工作流：阶段 × 闸门编排")
    ap.add_argument("cmd", nargs="?", default="status",
                    choices=["status", "run", "record", "advance", "init"])
    ap.add_argument("target", nargs="?", help="advance 的目标阶段（等同 --to）")
    ap.add_argument("--line", default=None, help="线名；init 时为新线名")
    ap.add_argument("--profile", default=None, help="init 用：engineering-lite（默认）/ engineering / research / hybrid")
    ap.add_argument("--stage", help="run 的阶段，默认当前段")
    ap.add_argument("--to", help="advance 的目标阶段")
    ap.add_argument("--gate", help="record 的闸门 id")
    ap.add_argument("--exit", dest="code", type=int, default=0,
                    help="record 的退出码（0/2/3）")
    ap.add_argument("--out", default="", help="record：命令 + 真实输出摘要")
    ap.add_argument("--note", default="", help="切段理由")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--tail", type=int, default=8, help="run 时每闸打印输出尾行数")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return _selftest()
    if a.cmd == "init":
        return cmd_init(a)
    line = a.line or DEFAULT_LINE
    cfg = load_cfg(line)
    if a.cmd == "status":
        return cmd_status(cfg, line)
    if a.cmd == "run":
        return cmd_run(cfg, line, a.stage, a.tail)
    if a.cmd == "record":
        if not a.gate:
            print("❌ record 需要 --gate <id>")
            return 2
        return cmd_record(cfg, line, a.gate, a.code, a.out)
    to = a.to or a.target
    if not to:
        print("❌ advance 需要目标阶段：advance --to S1 或 advance S1")
        return 2
    return cmd_advance(cfg, line, to, a.note, a.force)


if __name__ == "__main__":
    raise SystemExit(main())
