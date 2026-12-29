# -*- coding: utf-8 -*-
"""前提闸：研究前提必须显式登记，承重前提不许过期、不许用已被推翻的。

为什么需要
----------
结论错很多时候不是算错，是**前提不一致**：两个实验默认了不同的「人格长在哪」，
或 S0 的判据换了口径却没同步。数据都真，结论却不可比。这个闸只做确定性检查：

  1. refuted_used  已被推翻的前提还在承重        ⛔
  2. dangling      depends_on / conflicts_with 指向不存在的前提  ⛔
  3. cycle         前提依赖成环                  ⛔
  4. conflict      显式登记了冲突，尚未裁决      🟡
  5. assumed_load  仍是 assumed 却被实验使用     🟡（承重未检验）
  6. stale         超过 90 天没复核              🟡
  7. no_evidence   登记的 evidence 路径不存在    🟡
  8. no_scope      没写适用范围                  🟡
  9. duplicate     同一句话登记了两遍            🟡

用法
----
    python gates/cli.py premise --file research/premises/main.json
    python gates/cli.py premise --file ... --json
    python gates/cli.py premise --template --out research/premises/_TEMPLATE.json

退出码：0 只有 🟡（必须回应但不阻塞）/ 2 有 ⛔（不许拿这些前提继续开实验）。
"""
import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATUS = {"assumed", "tested", "refuted", "dropped"}


def _norm(s: str) -> str:
    return re.sub(r"[\s，。；、,.;:「」『』（）()]", "", str(s or ""))


def _uses(p: dict) -> list[dict]:
    """used_by 允许写字符串，也允许写 {experiment, holds, fails}。"""
    out = []
    for u in p.get("used_by") or []:
        if isinstance(u, dict):
            out.append({"experiment": str(u.get("experiment", "?")),
                        "holds": list(u.get("holds") or []),
                        "fails": list(u.get("fails") or [])})
        else:
            out.append({"experiment": str(u), "holds": [], "fails": []})
    return out


def check(doc: dict, today: date | None = None, max_age: int = 90) -> list[dict]:
    today = today or date.today()
    ps = doc.get("premises", [])
    ids = [p.get("id") for p in ps]
    idset = set(ids)
    out: list[dict] = []
    seen: dict[str, str] = {}

    def add(level, code, pid, msg):
        out.append({"level": level, "code": code, "premise": pid, "msg": msg})

    if not ps:
        add("🟡", "empty", "-", "台账里没有前提；先登记再谈一致性")
        return out

    for p in ps:
        pid = p.get("id") or "?"
        if p.get("status") not in STATUS:
            add("🟡", "bad_status", pid, f"status={p.get('status')!r} 不在 {sorted(STATUS)} 里")
        uses = _uses(p)
        if p.get("status") == "refuted" and uses:
            add("⛔", "refuted_used", pid,
                f"已被推翻，却仍被 {', '.join(u['experiment'] for u in uses)} 使用")
        # 前提的适用条件 vs 使用点声明：这是「文献方法搬过来但不适用」的机核版
        req = [c for c in (p.get("applies_if") or []) if str(c).strip()]
        for u in uses:
            name = u["experiment"]
            holds = {_norm(c) for c in u["holds"]}
            fails = {_norm(c) for c in u["fails"]}
            hit = [c for c in req if _norm(c) in fails]
            if hit:
                add("⛔", "not_applicable", pid,
                    f"用于 {name} 时前提条件明确不成立：{hit}")
                continue
            miss = [c for c in req if _norm(c) not in holds]
            if miss:
                add("🟡", "scope_unverified", pid,
                    f"用于 {name} 时未声明这些条件成立：{miss}")
        for key in ("depends_on", "conflicts_with"):
            for ref in p.get(key) or []:
                if ref not in idset:
                    add("⛔", "dangling", pid, f"{key} 指向不存在的前提 {ref}")
        if p.get("conflicts_with"):
            add("🟡", "conflict", pid,
                f"登记了冲突 {p['conflicts_with']}，还没裁决")
        if p.get("status") == "assumed" and uses:
            add("🟡", "assumed_load", pid,
                f"仍是 assumed，却被 {', '.join(u['experiment'] for u in uses)} 当承重前提")
        if not str(p.get("scope", "")).strip():
            add("🟡", "no_scope", pid, "没写适用范围")
        chk = p.get("checked")
        if not chk:
            add("🟡", "stale", pid, "没写 checked 日期")
        else:
            try:
                age = (today - datetime.strptime(chk, "%Y-%m-%d").date()).days
                if age > max_age:
                    add("🟡", "stale", pid, f"已 {age} 天没复核（> {max_age}）")
            except ValueError:
                add("🟡", "stale", pid, f"checked={chk!r} 不是 YYYY-MM-DD")
        for ev in p.get("evidence") or []:
            q = Path(ev)
            if not (q if q.is_absolute() else ROOT / q).exists():
                add("🟡", "no_evidence", pid, f"evidence 不存在：{ev}")
        key = _norm(p.get("statement"))
        if key and key in seen:
            add("🟡", "duplicate", pid, f"与 {seen[key]} 的 statement 重复")
        elif key:
            seen[key] = pid

    # 结论范围 vs 依据实验的条件：防「这个做法不行 ⇒ 这个概念不重要」
    exps = {e.get("id"): e for e in doc.get("experiments", [])}
    for c in doc.get("claims", []):
        text = str(c.get("text", ""))[:30]
        based = c.get("based_on") or []
        if not based:
            add("🟡", "scope_overreach", "claim", f"结论没有登记依据实验：{text}")
            continue
        conds = set()
        for b in based:
            e = exps.get(b)
            if e is None:
                add("⛔", "dangling", "claim", f"based_on 指向不存在的实验 {b}")
                continue
            conds |= {_norm(x) for x in e.get("conditions") or []}
        extra = [s for s in (c.get("scope") or []) if _norm(s) not in conds]
        if extra:
            add("🟡", "scope_overreach", "claim",
                f"「{text}」的范围超出依据实验：{extra}")

    # 依赖成环
    graph = {p.get("id"): list(p.get("depends_on") or []) for p in ps}
    color: dict[str, int] = {}

    def dfs(u, stack):
        color[u] = 1
        for v in graph.get(u, []):
            if v not in graph:
                continue
            if color.get(v) == 1:
                add("⛔", "cycle", u, f"依赖成环：{' → '.join(stack + [v])}")
            elif color.get(v, 0) == 0:
                dfs(v, stack + [v])
        color[u] = 2

    for pid in graph:
        if color.get(pid, 0) == 0:
            dfs(pid, [pid])
    return out


def render(findings: list[dict]) -> str:
    if not findings:
        return "✅ 前提闸通过：没有 ⛔，也没有 🟡"
    bad = [f for f in findings if f["level"] == "⛔"]
    warn = [f for f in findings if f["level"] == "🟡"]
    lines = [f"⛔ {len(bad)} 条硬冲突 / 🟡 {len(warn)} 条待回应"]
    for f in bad + warn:
        lines.append(f"  {f['level']} [{f['code']}] {f['premise']}：{f['msg']}")
    if bad:
        lines.append("结论：⛔ 不许拿这些前提继续开实验。")
    else:
        lines.append("结论：🟡 可继续，但每条都要一句话回应；答不上来的标「未核」。")
    return "\n".join(lines)


def _selftest() -> int:
    base = {"id": "P1", "statement": "甲", "scope": "x", "status": "tested",
            "checked": "2026-12-01", "used_by": ["EX"]}
    ok = 0
    ok += any(f["code"] == "refuted_used" for f in check(
        {"premises": [dict(base, status="refuted")]}, date(2026, 12, 7)))
    ok += any(f["code"] == "dangling" for f in check(
        {"premises": [dict(base, depends_on=["P9"])]}, date(2026, 12, 7)))
    ok += any(f["code"] == "cycle" for f in check(
        {"premises": [dict(base, id="P1", depends_on=["P2"]),
                      dict(base, id="P2", depends_on=["P1"])]}, date(2026, 12, 7)))
    ok += any(f["code"] == "assumed_load" for f in check(
        {"premises": [dict(base, status="assumed")]}, date(2026, 12, 7)))
    ok += any(f["code"] == "assumed_load" for f in check(
        {"premises": [dict(base, status="assumed",
                           used_by=[{"experiment": "EX", "holds": [], "fails": []}])]},
        date(2026, 12, 7)))
    ok += any(f["code"] == "stale" for f in check(
        {"premises": [dict(base, checked="2026-01-01")]}, date(2026, 12, 7)))
    ok += any(f["code"] == "not_applicable" for f in check(
        {"premises": [dict(base, applies_if=["同歌手"],
                           used_by=[{"experiment": "EX", "fails": ["同歌手"]}])]},
        date(2026, 12, 7)))
    ok += any(f["code"] == "scope_unverified" for f in check(
        {"premises": [dict(base, applies_if=["同歌手"],
                           used_by=[{"experiment": "EX", "holds": []}])]},
        date(2026, 12, 7)))
    ok += any(f["code"] == "scope_overreach" for f in check(
        {"premises": [base],
         "experiments": [{"id": "E1", "conditions": ["同歌手"]}],
         "claims": [{"text": "语速不重要", "scope": ["语速不重要"], "based_on": ["E1"]}]},
        date(2026, 12, 7)))
    ok += not check(
        {"premises": [dict(base, applies_if=["同歌手"],
                           used_by=[{"experiment": "EX", "holds": ["同歌手"]}])]},
        date(2026, 12, 7))
    ok += not check({"premises": [base]}, date(2026, 12, 7))
    print(f"{ok}/11 通过")
    return 0 if ok == 11 else 1


TEMPLATE = {
    "line": "main",
    "updated": "YYYY-MM-DD",
    "premises": [{
        "id": "P1",
        "statement": "一句话写清前提",
        "scope": "适用于哪些实验/结论",
        "applies_if": ["必须成立的条件，例如：源语速本来就不对"],
        "status": "assumed",
        "source": "plan/main.md",
        "evidence": [],
        "depends_on": [],
        "conflicts_with": [],
        "used_by": [{"experiment": "EX-1", "holds": ["源语速本来就不对"], "fails": []}],
        "checked": "YYYY-MM-DD",
        "note": "可选；used_by 也可以写字符串，但那样无法机核条件",
    }],
    "experiments": [{
        "id": "EX-1",
        "what": "实验/观测名",
        "conditions": ["同歌手", "真人演唱", "音高已固定"],
    }],
    "claims": [{
        "text": "从实验里写下的那句话",
        "scope": ["同歌手", "真人演唱"],
        "based_on": ["EX-1"],
    }],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--max-age", type=int, default=90)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.template:
        text = json.dumps(TEMPLATE, ensure_ascii=False, indent=2)
        if a.out:
            p = Path(a.out)
            if not p.is_absolute():
                p = ROOT / p
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text + "\n", encoding="utf-8")
            print(f"✅ 模板已写入 {p}")
        else:
            print(text)
        return 0
    if not a.file:
        ap.error("需要 --file 或 --template 或 --selftest")
    p = Path(a.file)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        print(f"⛔ 台账不存在：{p}")
        return 2
    findings = check(json.loads(p.read_text(encoding="utf-8")), max_age=a.max_age)
    if a.json:
        print(json.dumps(findings, ensure_ascii=False, indent=2))
    else:
        print(render(findings))
    return 2 if any(f["level"] == "⛔" for f in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
