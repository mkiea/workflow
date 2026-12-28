# -*- coding: utf-8 -*-
"""群体检索闸门（S0）：多角色并行找「所有可能相关」的论文 → 去重 → 查全估计。

为什么要有它（用户 2026-12-14：「群体找所有可能的相关论文」）
------------------------------------------------------------
S0 的实测缺口是**查全**（覆盖率 29%），不是「读得不够」。
单条检索式永远只能证明「我找到这些」，证明不了「一共就这些」。
所以这里把检索拆成 8 个角色并行跑（同义词 / 上位 / 下位 / 方法 / 数据集 /
综述 / 反证 / 英文），再把各路结果对齐成同一套 item 做捕获-再捕获估计。
查全估计**复用 `coverage.py` 的 Chao2**，不另造公式。

三个子命令
----------
    plan    生成 8 个角色的检索式骨架（缺词的地方标 ⟨补:xxx⟩，不替你编同义词）
    merge   各路结果归一去重 → 检索矩阵 + 首见归属 + Chao2 查全估计
    report  渲染 markdown：检索矩阵 / 去重池 / 查全估计 / 文献差异表骨架 / 缺口

输入格式
--------
stmt.json（plan 用，字段都可选，缺的会被标成待填）
    {"topic": "高方差…", "aliases": ["…"], "en": ["…"], "broader": ["…"],
     "narrower": ["…"], "methods": ["…"], "datasets": ["…"],
     "databases": ["OpenAlex", "Crossref", "arXiv", "CNKI", "万方"]}

results.json（merge 用；items 里可以是 dict，也可以是 "doi:…/arxiv:…/t:…" 字符串）
    [{"route": "OpenAlex", "role": "synonym", "query": "…",
      "items": [{"doi": "10.1/a", "title": "…", "year": 2025, "url": "…"},
                {"arxiv": "2512.01080v2", "title": "…"}]}]

🔴 边界（不许越）
    · 本模块输出一律是**线索（lead）**，不是证据；「所有可能」不可证明，只能给估计与缺口。
    · 入库仍走 `python gates/cli.py pipeline <DOI/arXiv>`；
      可引仍走 `deepread → ready → check → answer`。
    · 未入库/未精读的条目不许当结论依据，也不许写进「文献差异表」的「可借用」列。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from coverage import coverage  # noqa: E402

DEFAULT_DBS = ["OpenAlex", "Crossref", "arXiv", "CNKI", "万方"]
SLOT = "⟨补:{}⟩"          # 没给词时留的占位，不许静默编造

# 8 个检索角色。counter（反证/零假设）必选：只找支持性文献会把偏差当结论。
ROLES = [
    {"id": "synonym", "name": "同义词/改写", "why": "同一概念不同叫法，最容易漏"},
    {"id": "broader", "name": "上位概念", "why": "综述与母领域里常藏着同问题的答案"},
    {"id": "narrower", "name": "下位/实例", "why": "具体任务或个案往往给可直接用的方法"},
    {"id": "method", "name": "方法名", "why": "同方法跨领域，结论可迁移"},
    {"id": "dataset", "name": "数据集/基准", "why": "同基准的对比论文是硬对照"},
    {"id": "survey", "name": "综述/系统评价", "why": "综述的参考文献表是现成的检索路径"},
    {"id": "counter", "name": "反证/零假设", "why": "只找支持性文献会把偏差当结论"},
    {"id": "english", "name": "英文主题词", "why": "中文库查不到的部分常在英文侧"},
]

_ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$", re.I)


# ── 归一 ────────────────────────────────────────────────
def norm_title(t: str) -> str:
    t = re.sub(r"<[^>]+>", "", str(t or "")).lower()
    t = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _prep(item) -> dict:
    """dict 或 'doi:/arxiv:/t:' 字符串 → 统一 dict。"""
    if isinstance(item, dict):
        return item
    s = str(item or "").strip()
    low = s.lower()
    if low.startswith("doi:"):
        return {"doi": s[4:]}
    if low.startswith("arxiv:"):
        return {"arxiv": s[6:]}
    if low.startswith("t:"):
        return {"title": s[2:]}
    return {"title": s}


def canon_key(item) -> str:
    """同一篇论文在不同库里的键归一，否则「重叠」永远算成 0。

    🔴 沿用 search_coverage.py 2026-12-14 实测缺陷的修法：
    OpenAlex 索引成 `doi:10.48550/arxiv.2512.21080`，arXiv 路给 `arxiv:2512.21080v2`，
    两串不相等 ⇒ Q2 恒为 0 ⇒ Chao2 永远退化、永远判「不足」。
    这里把 arXiv DOI 折回 `arxiv:<id>`，并去掉版本号。
    """
    it = _prep(item)
    doi = str(it.get("doi") or "").strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    arx = str(it.get("arxiv") or "").strip().lower()
    arx = re.sub(r"^arxiv:", "", arx)
    if doi:
        m = _ARXIV_DOI.match(doi)
        if m:
            arx = arx or m.group(1)
        else:
            return "doi:" + doi
    if arx:
        return "arxiv:" + re.sub(r"v\d+$", "", arx)
    t = norm_title(it.get("title") or it.get("url") or "")
    return ("t:" + t) if len(t) > 3 else ""


def _fields(item) -> tuple[str, str, str, str, str]:
    it = _prep(item)
    return (str(it.get("title") or ""), str(it.get("doi") or ""),
            str(it.get("arxiv") or ""), str(it.get("url") or ""),
            str(it.get("year") or ""))


# ── plan ────────────────────────────────────────────────
def _q(s: str) -> str:
    return f'"{s}"'


def _alt(xs: list[str]) -> str:
    xs = [str(x).strip() for x in xs if str(x).strip()]
    return " OR ".join(_q(x) for x in xs)


def build_plan(stmt: dict) -> dict:
    """按角色生成检索式骨架；缺词一律留占位并记进 missing，不替人编。"""
    topic = str(stmt.get("topic") or "").strip() or "⟨补:主题⟩"
    aliases = list(stmt.get("aliases") or [])
    en = list(stmt.get("en") or [])
    broader = list(stmt.get("broader") or [])
    narrower = list(stmt.get("narrower") or [])
    methods = list(stmt.get("methods") or [])
    datasets = list(stmt.get("datasets") or [])
    dbs = [str(x) for x in (stmt.get("databases") or DEFAULT_DBS)]

    missing: list[str] = []
    queries: dict[str, list[str]] = {}

    def need(vals: list[str], name: str) -> list[str]:
        if vals:
            return vals
        missing.append(name)
        return []

    a = need(aliases, "同义词")
    queries["synonym"] = ([f"{_q(topic)} OR {_alt(a)}"] if a
                          else [f"{_q(topic)} {SLOT.format('同义词')}"])
    b = need(broader, "上位概念")
    queries["broader"] = ([f"{_q(topic)} OR {_alt(b)}"] if b
                          else [f"{_q(topic)} {SLOT.format('上位概念')}"])
    n = need(narrower, "下位概念")
    queries["narrower"] = ([f"{_q(topic)} AND ({_alt(n)})"] if n
                           else [f"{_q(topic)} {SLOT.format('下位概念')}"])
    m = need(methods, "方法名")
    queries["method"] = ([f"{_q(topic)} AND ({_alt(m)})"] if m
                         else [f"{_q(topic)} {SLOT.format('方法名')}"])
    d = need(datasets, "数据集")
    queries["dataset"] = ([f"{_q(topic)} AND ({_alt(d)})"] if d
                          else [f"{_q(topic)} {SLOT.format('数据集')}"])
    queries["survey"] = [f"{_q(topic)} review OR survey OR 综述",
                         f"{_q(topic)} systematic review OR meta-analysis"]
    queries["counter"] = [f"{_q(topic)} negative result OR null result OR limitation",
                          f"{_q(topic)} 反例 OR 复现失败 OR 无效"]
    e = need(en, "英文主题词")
    queries["english"] = ([_alt(e)] if e else [SLOT.format("英文主题词")])

    roles = []
    for r in ROLES:
        qs = queries[r["id"]]
        roles.append({"id": r["id"], "name": r["name"], "why": r["why"], "queries": qs,
                      "status": "待填" if any("⟨补:" in x for x in qs) else "可用"})
    return {
        "topic": topic,
        "databases": dbs,
        "roles": roles,
        "missing": sorted(set(missing)),
        "note": "占位 ⟨补:…⟩ 必须由人填；本闸门不替你编同义词/英文词。"
                "结果只是线索，入库走 pipeline。",
    }


# ── merge ───────────────────────────────────────────────
def merge_results(plan: dict, results: list[dict]) -> dict:
    """各路结果 → 去重池 + 首见归属 + Chao2 查全估计。

    · 首见归属：一条 item 记在**第一次命中的那条路由**名下（顺序相关，报告里标明）。
    · 查全：把每条路由当一次独立捕捞。同一库的多条检索式独立性偏弱 ⇒ 估计偏乐观，
      这一点写在 coverage_scope 里，不许省略。
    """
    pool: dict[str, dict] = {}
    routes: list[dict] = []
    probes: list[dict] = []
    labels = Counter()
    hits = 0

    for r in results or []:
        if not isinstance(r, dict):
            continue
        label = str(r.get("route") or "未命名")
        labels[label] += 1
        if labels[label] > 1:
            label = f"{label}#{labels[label]}"
        role = str(r.get("role") or "")
        keys: list[str] = []
        new = 0
        for raw in r.get("items") or []:
            k = canon_key(raw)
            if not k:
                continue
            hits += 1
            if k not in pool:
                title, doi, arx, url, year = _fields(raw)
                pool[k] = {"key": k, "title": title, "doi": doi, "arxiv": arx,
                           "url": url, "year": year, "routes": [], "roles": []}
                new += 1
            if label not in pool[k]["routes"]:
                pool[k]["routes"].append(label)
            if role and role not in pool[k]["roles"]:
                pool[k]["roles"].append(role)
            keys.append(k)
        uniq = sorted(set(keys))
        routes.append({"route": label, "role": role,
                       "query": str(r.get("query") or ""),
                       "n_items": len(uniq), "n_new": new})
        probes.append({"route": label, "items": uniq})

    n_pool = len(pool)
    if n_pool == 0:
        cov = {"verdict": "不足", "n_routes": len(probes),
               "note": "去重池为空（0 条命中）⇒ 不下结论，拒绝估计查全率",
               "missing_est": None}
    else:
        cov = coverage(probes, min_routes=3, min_overlap=2)

    return {
        "topic": str(plan.get("topic") or ""),
        "hits": hits,
        "n_pool": n_pool,
        "duplicates": max(0, hits - n_pool),
        "routes": routes,
        "pool": sorted(pool.values(), key=lambda x: (-len(x["routes"]), x["key"])),
        "coverage": cov,
        "coverage_scope": ("口径：每条 route 视为一次独立捕捞；n_routes≥3、Q2≥2 才给数。"
                           "同一库多条检索式独立性偏弱 ⇒ 估计偏乐观。"),
    }


# ── report ──────────────────────────────────────────────
def _cell(s) -> str:
    return str(s or "—").replace("|", "\\|").replace("\n", " ")


def render_report(plan: dict, merged: dict) -> str:
    cov = merged.get("coverage") or {}
    pool = merged.get("pool") or []
    routes = merged.get("routes") or []
    role_meta = {r["id"]: r for r in plan.get("roles") or []}
    by_role: dict[str, list[dict]] = {}
    for rt in routes:
        by_role.setdefault(rt.get("role") or "未标角色", []).append(rt)

    L: list[str] = []
    L.append(f"# 群体检索报告 · {plan.get('topic') or merged.get('topic') or '(未命名)'}")
    L.append("")
    L.append("## 0 口径")
    L.append(f"- 角色 {len(role_meta)} 个；检索投入 {len(routes)} 条路由")
    L.append(f"- 原始命中 {merged.get('hits', 0)} 次 → 去重 {merged.get('n_pool', 0)} 条"
             f"（多路重复 {merged.get('duplicates', 0)} 次）")
    L.append(f"- 查全估计：{cov.get('verdict') or '不下结论'} — {cov.get('note') or '（无估计）'}")
    if cov.get("chao2_total") is not None:
        L.append(f"- Chao2 估总数 {cov['chao2_total']}；漏检 {cov.get('missing_est')}"
                 f"（{cov.get('missing_ratio')}）；Q1={cov.get('q1_singleton')} "
                 f"Q2={cov.get('q2_doubleton')}；路由样本覆盖 {cov.get('route_coverage')}")
    if cov.get("new_per_route"):
        L.append(f"- 逐路新增：{cov['new_per_route']}（末路新增 {cov.get('tail_new')}）")
    L.append(f"- {merged.get('coverage_scope') or ''}")
    for n in merged.get("notes") or []:
        L.append(f"- 取数备注：{n}")
    L.append("- 边界：本报告只算线索（lead）。「所有可能」不可证明，只能给估计与缺口；"
             "要当证据须 `python gates/cli.py pipeline <DOI/arXiv>` 入库，"
             "再走 deepread → ready → check → answer。")
    L.append("")

    L.append("## 1 检索矩阵")
    L.append("")
    L.append("| 角色 | 检索式 | 路由 | 命中 | 首见新增 | 状态 |")
    L.append("|---|---|---|---|---|---|")
    for rid, meta in role_meta.items():
        rts = by_role.get(rid) or []
        if not rts:
            L.append(f"| {meta['name']} | {_cell('；'.join(meta.get('queries') or []))} "
                     f"| — | 0 | 0 | {meta.get('status', '未跑')} |")
            continue
        for rt in rts:
            L.append(f"| {meta['name']} | {_cell(rt.get('query') or '；'.join(meta.get('queries') or []))} "
                     f"| {_cell(rt['route'])} | {rt['n_items']} | {rt['n_new']} | 已跑 |")
    for rid, rts in by_role.items():
        if rid in role_meta:
            continue
        for rt in rts:
            L.append(f"| {_cell(rid)}（计划外） | {_cell(rt.get('query'))} | {_cell(rt['route'])} "
                     f"| {rt['n_items']} | {rt['n_new']} | 已跑 |")
    L.append("")

    L.append("## 2 去重池")
    L.append("")
    if not pool:
        L.append("（空：一条都没命中 ⇒ 不下结论。先按 §1 把待填检索式填上再跑。）")
    else:
        L.append("| # | 标题 | DOI / arXiv | 年份 | 命中路数 | 角色 |")
        L.append("|---|---|---|---|---|---|")
        for i, it in enumerate(pool, 1):
            ident = it.get("doi") and f"doi:{it['doi'].strip()}" or (
                it.get("arxiv") and f"arxiv:{it['arxiv'].strip()}" or it["key"])
            L.append(f"| {i} | {_cell(it.get('title') or '（无标题）')} | {_cell(ident)} "
                     f"| {_cell(it.get('year'))} | {len(it['routes'])} "
                     f"| {_cell(', '.join(it['roles']))} |")
    L.append("")

    L.append("## 3 查全估计（capture-recapture，复用 coverage.py 的 Chao2）")
    L.append("")
    L.append(f"- 判读：**{cov.get('verdict') or '不下结论'}**")
    L.append(f"- 观察 {cov.get('observed', len(pool))} 条；"
             f"{cov.get('note') or ''}")
    L.append("- 「不足」不是「没有文献」，是本闸门拒绝给一个假装精确的数；"
             "下一步是换角色/换库补检索式，不是改口径。")
    L.append("")

    L.append("## 4 文献差异表（骨架，必须填写后才能宣称 S0 收口）")
    L.append("")
    L.append("> 下面只列池内前 20 条，且**未做相关度筛**：先把明显无关的删掉，再逐条填差异点；"
             "「可借用」列只有过了 deepread 的条目才能填。")
    L.append("")
    L.append("| 文献 | 与本线关系（同/近/反/方法） | 差异点（数据·方法·范围） | 可借用 | 状态 |")
    L.append("|---|---|---|---|---|")
    if not pool:
        L.append("| （空） | 待填 | 待填 | 待填 | 未读 |")
    else:
        for it in pool[:20]:
            label = it.get("title") or it.get("doi") or it.get("arxiv") or it["key"]
            L.append(f"| {_cell(label)} | 待填 | 待填 | 待填 | 未读 |")
        if len(pool) > 20:
            L.append(f"\n（只列前 20 条，池内共 {len(pool)} 条；状态只能填 "
                     f"未读 / 精读中 / 已精读（有凭证）/ 不可引）")
    L.append("")

    L.append("## 5 缺口与下一步")
    L.append("")
    if plan.get("missing"):
        L.append(f"- 待填检索词：{'、'.join(plan['missing'])}（填完重跑 plan → merge）")
    not_run = [m["name"] for rid, m in role_meta.items() if not by_role.get(rid)]
    if not_run:
        L.append(f"- 未跑角色：{'、'.join(not_run)}")
    if cov.get("verdict") == "够":
        L.append("- 查全判够：可以进 S1；但池内未精读的条目仍不许当证据。")
    elif pool:
        L.append("- 未饱和：换角色/换库补检索式（不加新口径、不改判据）；"
                 "不许把「没找到」写成「不存在」。")
    else:
        L.append("- 还没有结果：先按 §1 跑检索，再回来 merge。")
    return "\n".join(L) + "\n"


# ── 自检 ────────────────────────────────────────────────
def _selftest() -> int:
    bad = 0

    def chk(name: str, cond: bool, extra: str = "") -> None:
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    # 1 归一：OpenAlex 的 arXiv DOI 与 arXiv 路的 ID 必须并到同一个 key
    a = canon_key({"doi": "https://doi.org/10.48550/arXiv.2512.21080"})
    b = canon_key({"arxiv": "2512.21080v2"})
    chk("arXiv DOI 与 arXiv ID 归一为同一 key", a == b == "arxiv:2512.21080", f"{a} / {b}")

    # 2 plan 骨架
    p = build_plan({"topic": "高方差高模板重复的小样本 persona 实验"})
    chk("计划含 8 个角色", len(p["roles"]) == 8, str(len(p["roles"])))
    chk("含反证/零假设角色", any(r["id"] == "counter" for r in p["roles"]))
    chk("缺同义词/英文词时标待填", "同义词" in p["missing"] and "英文主题词" in p["missing"],
        str(p["missing"]))
    full = build_plan({"topic": "x", "aliases": ["y"], "en": ["x y"], "broader": ["z"],
                       "narrower": ["w"], "methods": ["m"], "datasets": ["d"]})
    chk("给齐词时不留占位", full["missing"] == [], str(full["missing"]))
    q_method = next(r for r in full["roles"] if r["id"] == "method")["queries"][0]
    chk("AND 组合加括号（否则 OR 会扩大范围）", "AND (" in q_method, q_method)

    # 3 merge 去重 + 首见归属
    res = [
        {"route": "OpenAlex", "role": "synonym",
         "items": [{"doi": "10.1/a", "title": "A"},
                   {"doi": "10.48550/arxiv.2401.00001", "title": "B"}]},
        {"route": "arXiv", "role": "english", "items": [{"arxiv": "2401.00001v3", "title": "B"}]},
        {"route": "Crossref", "role": "survey",
         "items": [{"doi": "10.1/A", "title": "A"}, {"title": "C 综述"}]},
    ]
    m = merge_results(p, res)
    chk("跨库同文只算一条", m["n_pool"] == 3, f"pool={m['n_pool']}")
    chk("首见新增数之和 == 池大小",
        sum(r["n_new"] for r in m["routes"]) == m["n_pool"],
        str([r["n_new"] for r in m["routes"]]))
    chk("重复命中被计数", m["duplicates"] == 2, f"dups={m['duplicates']}")

    # 4 空池：不许报查全率
    m0 = merge_results(p, [])
    chk("空池 → 拒绝给查全率", m0["coverage"]["verdict"] != "够"
        and m0["coverage"]["missing_est"] is None, m0["coverage"]["note"])
    chk("空池报告写明不下结论", "不下结论" in render_report(p, m0))

    # 5 单条路由 ⇒ 不足
    m1 = merge_results(p, [{"route": "R1", "role": "synonym", "items": [{"doi": "10.1/x"}]}])
    chk("单条检索路径 → 不足", m1["coverage"]["verdict"] == "不足", m1["coverage"]["note"])

    # 6 零重叠 ⇒ 不足且不给数
    m2 = merge_results(p, [{"route": f"R{i}", "role": "synonym",
                            "items": [{"doi": f"10.9/{i}{j}"} for j in range(3)]}
                           for i in range(3)])
    chk("零重叠 → 不足且不给漏检数", m2["coverage"]["verdict"] == "不足"
        and m2["coverage"]["missing_est"] is None, m2["coverage"]["note"])

    # 7 饱和 ⇒ 够，且估值不跑飞
    random.seed(11)
    truth = [f"10.7/{i}" for i in range(10)]
    res7 = [{"route": f"R{i}", "role": "synonym",
             "items": [{"doi": x} for x in random.sample(truth, random.randint(9, 10))]}
            for i in range(5)]
    m3 = merge_results(p, res7)
    chk("饱和样本 → 判够", m3["coverage"]["verdict"] == "够", m3["coverage"]["note"])
    est = m3["coverage"].get("chao2_total")
    chk("估值不超过真值的 2 倍", est is not None and est <= 20, f"chao2={est}")

    # 8 报告骨架
    txt = render_report(build_plan({"topic": "t", "aliases": ["a"]}), m)
    chk("报告含文献差异表骨架 + 未读状态", "文献差异表" in txt and "未读" in txt)
    chk("报告写明只算线索、入库走 pipeline", "线索" in txt and "pipeline" in txt)

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


# ── CLI ─────────────────────────────────────────────────
def _load(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="群体检索闸门（S0）：多角色并行检索 → 去重 → 查全估计（线索，不是证据）")
    ap.add_argument("--selftest", action="store_true")
    sp = ap.add_subparsers(dest="cmd")
    p1 = sp.add_parser("plan", help="生成 8 角色检索式骨架")
    p1.add_argument("--file", required=True, help="stmt JSON")
    p1.add_argument("--out", help="写出 plan JSON")
    p2 = sp.add_parser("merge", help="合并各路结果：去重 + 首见归属 + 查全估计")
    p2.add_argument("--plan", required=True)
    p2.add_argument("--results", required=True)
    p2.add_argument("--out")
    p3 = sp.add_parser("report", help="渲染 markdown 报告（含差异表骨架）")
    p3.add_argument("--plan", required=True)
    p3.add_argument("--merged", required=True)
    p3.add_argument("--out")
    a = ap.parse_args()

    if a.selftest:
        return _selftest()
    if not a.cmd:
        ap.print_help()
        return 2

    if a.cmd == "plan":
        plan = build_plan(_load(a.file))
        print(f"主题：{plan['topic']}｜角色 {len(plan['roles'])}｜待填 {len(plan['missing'])}")
        for r in plan["roles"]:
            print(f"  {r['name']:9s} [{r['status']}] {' ｜ '.join(r['queries'])}")
        if plan["missing"]:
            print(f"待填检索词：{'、'.join(plan['missing'])}")
        if a.out:
            Path(a.out).write_text(json.dumps(plan, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
            print(f"已写 {a.out}")
        return 0

    if a.cmd == "merge":
        plan = _load(a.plan)
        results = _load(a.results)
        if isinstance(results, dict):
            results = results.get("results") or results.get("routes") or []
        merged = merge_results(plan, results)
        cov = merged["coverage"]
        print(f"命中 {merged['hits']} 次 → 去重 {merged['n_pool']} 条"
              f"（重复 {merged['duplicates']}）；查全：{cov.get('verdict')} — {cov.get('note')}")
        if a.out:
            Path(a.out).write_text(json.dumps(merged, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
            print(f"已写 {a.out}")
        return 0 if merged["n_pool"] else 2

    plan = _load(a.plan)
    merged = _load(a.merged)
    txt = render_report(plan, merged)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
        print(f"已写 {a.out}（查全判读：{(merged.get('coverage') or {}).get('verdict')}）")
    else:
        print(txt)
    if not merged.get("n_pool"):
        return 2
    return 0 if (merged.get("coverage") or {}).get("verdict") == "够" else 3


if __name__ == "__main__":
    raise SystemExit(main())
