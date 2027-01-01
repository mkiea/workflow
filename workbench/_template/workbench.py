# -*- coding: utf-8 -*-
"""工作台 · 通用阶段守卫与库存统计（模板版，2026-12-13）。

用途：把 workbench/paper 那套半自动流程抽成可复制模板。
复制方法见同目录 README.md；本脚本只负责三件事：

  1. status  看阶段、库存、各段收口记录
  2. next    按「五段闸」顺序给下一步（不判断研究价值）
  3. stage   切阶段，带守卫（跨段 / 末段缺稿 / 前段无记录一律拦）

设计约束（与 workbench/paper/workbench.py 一致）：
  * 只读库存、只写本目录的 stage.json 与 stage_log.jsonl；
  * 不替代任何闸门；阶段记录必须人写命令与真实输出；
  * 模板不写死任何一条线的数字与结论。

路径规则（workbench_config.json 里的路径）：
  * 以 ./ 开头，或不含 / 与 \\ 的裸名  → 相对本线目录（HERE）
  * 其余                               → 相对仓库根（ROOT）

用法：
  python workbench/<line>/workbench.py status
  python workbench/<line>/workbench.py next
  python workbench/<line>/workbench.py stage --to S1 --note "S0 收口：..."
  python workbench/<line>/workbench.py --selftest
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONFIG_PATH = HERE / "workbench_config.json"
STAGE_PATH = HERE / "stage.json"
RECORD_PATH = HERE / "stage_log.jsonl"

DEFAULT_CFG = {
    "line": "未命名线",
    "stages": [
        {"id": "S0", "name": "检索"},
        {"id": "S1", "name": "研究"},
        {"id": "S2", "name": "回溯审计"},
        {"id": "S3", "name": "成稿"},
    ],
    "final_stage": "S3",
    "require_manuscript": True,
    "final_evidence_min": 1,
    "repo_fp_ignore": [],
    "inventory": {
        "cards": {"dir": "cards", "pattern": "*.md", "exclude_prefix": "_"},
        "credentials": {"dir": "credentials", "pattern": "*-deepread.json", "recursive": True},
        "claims": {"path": "claims.json", "level_field": "level",
                   "evidence_value": "evidence"},
        "manuscript": ["manuscript.md"],
    },
    "hints": {
        "S0": "S0 检索未收口：登记检索词、库、命中数与纳入/排除理由",
        "S1": "S1 研究未收口：写清对比对象、指标出处与负结果",
        "S2": "S2 回溯审计未收口：逐条核对数字与出处，冲突单列",
        "S3": "S3 成稿未收口：稿件与 claims 台账对齐后再投稿",
        "claims_empty": "claims 台账 0 条：把准备引用的断言逐条登记（level=evidence）",
        "credentials_short": "精读凭证少于卡片数：缺凭证的卡片按未读处理，不得当结论依据",
        "manuscript_missing": "还没有稿件：进 S3 前先写 manuscript.md",
        "all_done": "各段均有收口记录；按 gates/readme-gates/05-l1-paper-gates.md §3.18 复核后投稿",
    },
}

# 工程 profile 的默认阶段名与提示（显式写 stages / hints 时以配置为准）
ENG_STAGES = [
    {"id": "S0", "name": "需求"},
    {"id": "S1", "name": "实现"},
    {"id": "S2", "name": "验证"},
    {"id": "S3", "name": "交付"},
]
ENG_HINTS = {
    "S0": "S0 需求未收口：spec 台账填全（问题/需求/约束/验收判据/非目标）",
    "S1": "S1 实现未收口：contract 接口清单；usage/overfit 不适用就在 waivers 写理由",
    "S2": "S2 验证未收口：testplan check 会真跑台账里的命令，全部 exit 0 才算过",
    "S3": "S3 交付未收口：release 影响面/验证证据/回滚/复盘",
}
# engineering-lite（小改动短路径）：两段两闸
LITE_STAGES = [
    {"id": "S0", "name": "实现"},
    {"id": "S1", "name": "交付"},
]
LITE_HINTS = {
    "S0": "S0 实现未收口：testplan check 真跑台账命令，全部 exit 0",
    "S1": "S1 交付未收口：release 简版（--lite：变更说明/影响面/回滚）",
}


def _deep(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep(out[k], v)
        else:
            out[k] = v
    return out


def load_cfg() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    raw = {}
    if CONFIG_PATH.is_file():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg = _deep(cfg, raw)
        except Exception as e:
            print("[警告] workbench_config.json 解析失败，按默认配置跑：%s" % e)
    return apply_profile_defaults(cfg, raw)


def apply_profile_defaults(cfg: dict, raw: dict) -> dict:
    """按 profile 补「没显式写」的默认：阶段名、final_stage、末段门槛。

    workbench_config.json 里显式写了的 stages / final_stage / require_manuscript /
    final_evidence_min 永远优先；这里只填缺省。

    * engineering：默认阶段 需求/实现/验证/交付，末段不要稿件、evidence≥0；
    * engineering-lite：默认两段 实现/交付（final_stage=S1），末段同上；
    * hybrid 末段划给工程线时，末段门槛同工程线；
    * research：一切保持 DEFAULT_CFG 原样。
    """
    raw = raw or {}
    # 正常入口先 _deep 合并过 raw，cfg 里已有 profile；兼容直接传 raw 的调用
    prof = str(cfg.get("profile") or raw.get("profile") or "research").strip()
    if prof in ("engineering", "engineering-lite"):
        if "stages" not in raw:
            cfg["stages"] = json.loads(json.dumps(
                LITE_STAGES if prof == "engineering-lite" else ENG_STAGES))
            cfg.setdefault("hints", {})
            cfg["hints"].update(json.loads(json.dumps(
                LITE_HINTS if prof == "engineering-lite" else ENG_HINTS)))
        if "final_stage" not in raw:
            cfg["final_stage"] = cfg["stages"][-1]["id"]
        if "require_manuscript" not in raw:
            cfg["require_manuscript"] = False
        if "final_evidence_min" not in raw:
            cfg["final_evidence_min"] = 0
    elif prof == "hybrid":
        ids = [s["id"] for s in (cfg.get("stages") or [])]
        final = cfg.get("final_stage") or (ids[-1] if ids else "")
        pp = cfg.get("phase_profile") or {}
        if str(pp.get(final) or "").strip() == "engineering":
            if "require_manuscript" not in raw:
                cfg["require_manuscript"] = False
            if "final_evidence_min" not in raw:
                cfg["final_evidence_min"] = 0
    return cfg


def _resolve(spec) -> Path:
    s = str(spec).replace("\\", "/")
    if s.startswith("./"):
        return HERE / s[2:]
    if "/" not in s:
        return HERE / s
    return ROOT / s


def _count(spec, pattern: str, prefix: str | None = None,
           recursive: bool = False) -> int:
    if not spec:
        return 0
    d = _resolve(spec)
    if not d.is_dir():
        return 0
    it = d.rglob(pattern) if recursive else d.glob(pattern)
    return sum(1 for f in it
               if f.is_file() and not (prefix and f.name.startswith(prefix)))


def _claims(spec, level_field: str, evidence_value: str) -> tuple[int, int]:
    if not spec:
        return 0, 0
    p = _resolve(spec)
    if not p.is_file():
        return 0, 0
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return 0, 0
    items = doc.get("claims") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        return 0, 0
    ev = sum(1 for c in items
             if isinstance(c, dict) and str(c.get(level_field, "")) == evidence_value)
    return len(items), ev


def _manuscript(cands) -> Path | None:
    for c in cands or []:
        p = _resolve(c)
        if p.is_file():
            return p
    return None


def inventory(cfg: dict) -> dict:
    inv = cfg.get("inventory") or {}
    cards = inv.get("cards") or {}
    cred = inv.get("credentials") or {}
    cl = inv.get("claims") or {}
    ms = _manuscript(inv.get("manuscript"))
    n_claims, n_ev = _claims(cl.get("path"), cl.get("level_field", "level"),
                             cl.get("evidence_value", "evidence"))
    return {
        "cards": _count(cards.get("dir"), cards.get("pattern", "*.md"),
                        cards.get("exclude_prefix"), cards.get("recursive", False)),
        "credentials": _count(cred.get("dir"), cred.get("pattern", "*-deepread.json"),
                              None, cred.get("recursive", True)),
        "claims": n_claims,
        "evidence_claims": n_ev,
        "manuscript": bool(ms),
        "manuscript_path": str(ms) if ms else "",
    }


def load_stage(cfg: dict) -> tuple[dict, bool]:
    ids = [s["id"] for s in cfg["stages"]]
    base = {
        "line": cfg.get("line", ""),
        "stage": ids[0],
        "since": "",
        "gate_records": {i: [] for i in ids},
        "manuscript": "",
        "note": "",
    }
    if not STAGE_PATH.is_file():
        return base, False
    try:
        doc = json.loads(STAGE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return base, False
    gr = doc.get("gate_records") or {}
    for i in ids:
        gr.setdefault(i, [])
    base.update({k: v for k, v in doc.items() if k != "gate_records"})
    base["gate_records"] = gr
    if base.get("stage") not in ids:
        base["stage"] = ids[0]
    return base, True


def next_actions(cur: str, inv: dict, gr: dict, cfg: dict) -> list[tuple[str, str]]:
    ids = [s["id"] for s in cfg["stages"]]
    h = cfg.get("hints") or {}
    if cur not in ids:
        cur = ids[0]
    acts: list[tuple[str, str]] = []
    for s in ids[:ids.index(cur)]:
        if not (gr.get(s) or []):
            acts.append((s, h.get(s, s + " 未登记收口记录")))
    cl = (cfg.get("inventory") or {}).get("claims") or {}
    if cl.get("path") and inv.get("claims", 0) == 0:
        acts.append((cur, h.get("claims_empty", "claims 台账 0 条")))
    if inv.get("cards", 0) and inv.get("credentials", 0) < inv["cards"]:
        acts.append((cur, h.get("credentials_short", "精读凭证少于卡片数")))
    if not (gr.get(cur) or []):
        acts.append((cur, h.get(cur, cur + " 未登记收口记录")))
    final = cfg.get("final_stage") or ids[-1]
    if (cur == final and cfg.get("require_manuscript", True)
            and not inv.get("manuscript")):
        acts.append((final, h.get("manuscript_missing", "还没有稿件")))
    if not acts:
        acts.append((final, h.get("all_done", "各段均有收口记录")))
    return acts


def stage_guard(cur: str, new: str, inv: dict, gr: dict, cfg: dict,
                force: bool = False) -> tuple[bool, str]:
    ids = [s["id"] for s in cfg["stages"]]
    if new not in ids:
        return False, "未知阶段 %s（可选：%s）" % (new, "/".join(ids))
    if new == cur:
        return True, "已在 %s，无需切换" % new
    i, j = ids.index(cur), ids.index(new)
    if j < i:
        return True, "回退 %s → %s 放行（回退不改历史记录）" % (cur, new)
    if j - i > 1 and not force:
        return False, ("跨段前进 %s → %s 被拦：一次只进一段；"
                       "确需跳段加 --force 并在 --note 写理由" % (cur, new))
    final = cfg.get("final_stage") or ids[-1]
    if new == final:
        if cfg.get("require_manuscript", True) and not inv.get("manuscript"):
            cands = ", ".join((cfg.get("inventory") or {}).get("manuscript") or [])
            return False, "进 %s 需先有稿件（候选：%s）" % (new, cands)
        need = int(cfg.get("final_evidence_min", 1))
        if inv.get("evidence_claims", 0) < need:
            return False, ("进 %s 需 claims 台账至少 %d 条 level=evidence 的断言（当前 %d）"
                           % (new, need, inv.get("evidence_claims", 0)))
    prev = ids[j - 1]
    if not (gr.get(prev) or []):
        return False, ("前一段 %s 没有收口记录：先在 stage.json 的 gate_records.%s "
                       "写一条（含命令与真实输出）" % (prev, prev))
    return True, "前进 %s → %s 放行" % (cur, new)


def cmd_status(cfg: dict) -> int:
    inv = inventory(cfg)
    st, exists = load_stage(cfg)
    ids = [s["id"] for s in cfg["stages"]]
    print("线：%s" % cfg.get("line", "未命名线"))
    print("阶段：%s（自 %s）%s" % (st["stage"], st.get("since") or "未记",
                                "" if exists else "  [stage.json 缺失，按默认跑]"))
    print("库存：卡片 %d ｜ 精读凭证 %d ｜ claims %d（evidence %d）｜ 稿件 %s"
          % (inv["cards"], inv["credentials"], inv["claims"],
             inv["evidence_claims"], "有" if inv["manuscript"] else "无"))
    print("收口记录：%s" % " ｜ ".join(
        "%s=%d" % (i, len(st["gate_records"].get(i) or [])) for i in ids))
    gaps = [i for i in ids[:ids.index(st["stage"])]
            if not (st["gate_records"].get(i) or [])]
    if gaps:
        print("⚠ 历史越段：%s 没有收口记录；当前阶段不因此改判，但结论不得写成已收口"
              % ", ".join(gaps))
    return 0


def cmd_next(cfg: dict) -> int:
    inv = inventory(cfg)
    st, _ = load_stage(cfg)
    print("阶段：%s" % st["stage"])
    for s, msg in next_actions(st["stage"], inv, st["gate_records"], cfg):
        print("  [%s] %s" % (s, msg))
    return 0


def cmd_stage(cfg: dict, target: str, note: str, force: bool) -> int:
    st, _ = load_stage(cfg)
    inv = inventory(cfg)
    cur = st["stage"]
    ok, msg = stage_guard(cur, target, inv, st["gate_records"], cfg, force)
    print(("✅ " if ok else "❌ ") + msg)
    if not ok:
        return 2
    if target == cur:
        return 0
    st["stage"] = target
    st["since"] = dt.date.today().isoformat()
    st["line"] = cfg.get("line", st.get("line", ""))
    st["manuscript"] = inv["manuscript_path"]
    st["note"] = note or st.get("note", "")
    STAGE_PATH.write_text(json.dumps(st, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    with RECORD_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "from": cur, "to": target, "note": note,
        }, ensure_ascii=False) + "\n")
    return 0


def _selftest() -> int:
    cfg = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    cases: list[tuple[str, bool, str]] = []

    def ok(name, got, want):
        cases.append((name, got == want, "%s（期望 %s，实际 %s）" % (name, want, got)))

    inv0 = {"cards": 10, "credentials": 3, "claims": 0, "evidence_claims": 0,
            "manuscript": False, "manuscript_path": ""}
    inv_ms = dict(inv0, manuscript=True, manuscript_path="manuscript.md")
    inv_ready = dict(inv_ms, credentials=10, claims=2, evidence_claims=2)
    gr_none = {i: [] for i in ("S0", "S1", "S2", "S3")}
    gr_s0 = dict(gr_none, S0=[{"note": "x"}])
    gr_s01 = dict(gr_s0, S1=[{"note": "x"}])

    ok("S3 无稿必拦", stage_guard("S2", "S3", inv0, gr_s01, cfg)[0], False)
    ok("S3 有稿无 evidence 必拦",
       stage_guard("S2", "S3", inv_ms, gr_s01, cfg)[0], False)
    ok("S1→S3 跳段必拦", stage_guard("S1", "S3", inv_ready, gr_s01, cfg)[0], False)
    ok("S1→S2 缺 S1 记录必拦",
       stage_guard("S1", "S2", inv0, gr_s0, cfg)[0], False)
    ok("S0→S1 有记录放行", stage_guard("S0", "S1", inv0, gr_s0, cfg)[0], True)
    ok("回退放行", stage_guard("S2", "S1", inv0, gr_none, cfg)[0], True)
    ok("未知阶段必拦", stage_guard("S0", "S9", inv0, gr_none, cfg)[0], False)
    acts = next_actions("S2", inv0, gr_s01, cfg)
    ok("claims 0 有提示", any("claims" in m for _, m in acts), True)
    gr_all = dict(gr_s01, S2=[{"note": "x"}], S3=[{"note": "x"}])
    acts2 = next_actions("S3", inv_ready, gr_all, cfg)
    ok("全齐给收口提示",
       acts2[0][1] == cfg["hints"]["all_done"], True)
    ok("S3 齐备放行",
       stage_guard("S2", "S3", inv_ready, dict(gr_s01, S2=[{"note": "x"}]), cfg)[0],
       True)

    # ---- profile 默认值（阶段名 / 末段门槛）
    c_eng = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    apply_profile_defaults(c_eng, {"profile": "engineering"})
    ok("engineering 默认阶段名", [s["name"] for s in c_eng["stages"]],
       ["需求", "实现", "验证", "交付"])
    ok("engineering 末段门槛默认关",
       (c_eng["require_manuscript"], c_eng["final_evidence_min"]), (False, 0))
    ok("engineering final_stage 收在 S3", c_eng["final_stage"], "S3")
    c_lite = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    apply_profile_defaults(c_lite, {"profile": "engineering-lite"})
    ok("lite 默认两段", [(s["id"], s["name"]) for s in c_lite["stages"]],
       [("S0", "实现"), ("S1", "交付")])
    ok("lite final_stage 收在 S1", c_lite["final_stage"], "S1")
    c_fix = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    raw_fix = {"profile": "engineering",
               "stages": [{"id": "S0", "name": "自定义"}],
               "final_evidence_min": 2}
    c_fix = _deep(c_fix, raw_fix)   # 与 load_cfg 一致：先合并再补默认
    apply_profile_defaults(c_fix, raw_fix)
    ok("显式 stages 以配置为准",
       c_fix["stages"], [{"id": "S0", "name": "自定义"}])
    ok("显式 evidence 下限以配置为准", c_fix["final_evidence_min"], 2)
    c_res = json.loads(json.dumps(DEFAULT_CFG, ensure_ascii=False))
    apply_profile_defaults(c_res, {})
    ok("research 不改默认",
       ([s["name"] for s in c_res["stages"]],
        c_res["require_manuscript"], c_res["final_evidence_min"]),
       (["检索", "研究", "回溯审计", "成稿"], True, 1))

    bad = [c for c in cases if not c[1]]
    for name, good, detail in cases:
        print(("  PASS  " if good else "  FAIL  ") + detail)
    print("自检 %d/%d 通过" % (len(cases) - len(bad), len(cases)))
    return 0 if not bad else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="工作台通用阶段守卫（模板版）")
    ap.add_argument("cmd", nargs="?", default="status",
                    choices=["status", "next", "stage"])
    ap.add_argument("target", nargs="?", help="stage 的目标阶段，等同 --to")
    ap.add_argument("--to", help="目标阶段（S0/S1/S2/S3）")
    ap.add_argument("--note", default="", help="切换理由；写命令与真实输出")
    ap.add_argument("--force", action="store_true", help="允许跨段前进")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return _selftest()
    cfg = load_cfg()
    if a.cmd == "status":
        return cmd_status(cfg)
    if a.cmd == "next":
        return cmd_next(cfg)
    to = a.to or a.target
    if not to:
        print("❌ stage 需要目标阶段：stage --to S1 或 stage S1")
        return 2
    return cmd_stage(cfg, to, a.note, a.force)


if __name__ == "__main__":
    raise SystemExit(main())
