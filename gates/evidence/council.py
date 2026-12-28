#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群体智能启发器（council）——一个人研究时的外部视角强制器。

它不判定真伪，也不替代证据闸门。只做三件确定性的事：
  1. 量「主线偏离步长」：当前问题相对原目标新增了多少词/范围。
  2. 查「过拟合风险」：概括断言 + 单一来源 / 单一 benchmark / 假设过多 / 连续失败。
  3. 强制写「杀死标准」与「最便宜测试」：每个视角都必须给数字阈值，否则不通过。

输出一律是线索（🟡），不是证据；不阻塞探索，也不许把它的结论当论文结论。
用法：
    python gates/evidence/council.py prepare --file stmt.json [--out challenge.md]
    python gates/evidence/council.py verify  --file challenge.json
    python gates/evidence/council.py drift   --goal "..." --current "..."
    python gates/evidence/council.py audit   --file metrics.json
    python gates/evidence/council.py explore --file stmt.json --out cands.json
    python gates/evidence/council.py explore --candidates cands.json --scores scores.json
    python gates/evidence/council.py --selftest
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
from pathlib import Path

ROLES = {
    "outsider": ("领域外行", "如果我只懂常识，这个结论哪里像术语包装？"),
    "methodologist": ("方法学家", "样本、对照、混淆、度量和统计功效哪里不足？"),
    "adversary": ("反方审稿人", "最强的替代解释是什么？什么结果会杀死这个主张？"),
    "replicator": ("复现者", "换数据集/模型/种子/环境，哪些结论最可能消失？"),
    "practitioner": ("落地工程师", "真实部署、成本、边界条件哪里会崩？"),
}

_STOP = {
    "我们", "一个", "这个", "那个", "是否", "可以", "能够", "研究", "问题", "方法",
    "结果", "论文", "所有", "全部", "以及", "而且", "但是", "因为", "所以", "如果",
    "那么", "进行", "通过", "对于", "关于", "验证", "看看", "一下",
}
_SCOPE = ("所有", "全部", "全面", "任意", "一切", "通用", "跨领域", "多语言", "所有领域")
_UNIVERSAL = re.compile(r"全面|所有|全部|任意|一切|通用|最好|最优|SOTA|state-of-the-art|线性|always|all",
                        re.I)


def tokens(text: str) -> set[str]:
    s = (text or "").lower()
    out = re.findall(r"[a-z0-9]+", s)
    for run in re.findall(r"[\u4e00-\u9fa5]+", s):
        if len(run) == 1:
            out.append(run)
        else:
            out += [run[i:i + 2] for i in range(len(run) - 1)]
    return {t for t in out if t not in _STOP}


def drift(goal: str, current: str) -> dict:
    g, c = tokens(goal), tokens(current)
    union = len(g | c) or 1
    step = 1 - len(g & c) / union
    level = "低" if step < 0.35 else ("中" if step < 0.6 else "高")
    return {
        "step": round(step, 3),
        "level": level,
        "new_terms": sorted(c - g)[:20],
        "scope_words": [w for w in _SCOPE if w in (current or "")],
    }


def assess(stmt: dict) -> dict:
    claim = str(stmt.get("claim", ""))
    cards = [c for c in (stmt.get("evidence_cards") or []) if c]
    benches = [b for b in (stmt.get("benchmarks") or []) if b]
    assumptions = [a for a in (stmt.get("assumptions") or []) if a]
    failed = int(stmt.get("failed_attempts") or 0)
    universal = bool(_UNIVERSAL.search(claim))
    flags: list[str] = []
    if universal and len(set(cards)) < 3:
        flags.append("概括断言但独立证据 <3")
    if len(set(cards)) == 1:
        flags.append("单一来源")
    if len(benches) >= 2 and len(set(benches)) == 1:
        flags.append("单一 benchmark")
    if len(assumptions) >= 5:
        flags.append("假设 >=5，自由度偏高")
    if failed >= 3:
        flags.append("连续失败 >=3，警惕沉没成本")
    level = "高" if len(flags) >= 2 else ("中" if flags else "低")
    return {
        "universal": universal,
        "cards": len(set(cards)),
        "benchmarks": len(set(benches)),
        "assumptions": len(assumptions),
        "failed_attempts": failed,
        "flags": flags,
        "level": level,
    }


def _section(text: str, start: str, end: str) -> str:
    m = re.search(start, text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    m2 = re.search(end, rest, re.M)
    return (rest[:m2.start()] if m2 else rest).strip()


def method_hints(method: str, limits: str = "") -> list[dict]:
    """从 §5/§8 的文本里生成 3 条方法替代 + 1 条最便宜测试。"""
    blob = f"{method}\n{limits}".lower()
    alts: list[dict] = []

    def add(kind: str, text: str) -> None:
        if not any(x["kind"] == kind for x in alts):
            alts.append({"kind": kind, "suggestion": text})

    if re.search(r"\d+\s*篇|n\s*=|\d+\s*个(模型|数据集|样本)|样本", blob):
        add("抽样", "按领域/难度分层，留出至少 20% 做 hold-out；先算功效，再决定 n。")
    if re.search(r"单模型|single model|一个模型|同一模型|同族|架构|architecture|模型规模|124m|70b", blob):
        add("模型", "换 2 个不同家族/规模/架构复跑；只在单模型/单架构成立就降级。")
    if re.search(r"benchmark|数据集|corpus|测试集", blob):
        add("基准", "加一个未参与调参的 benchmark；报告跨 benchmark 方差，不只均值。")
    if re.search(r"合成|仿真|synthetic|simulat|材料|material|房间|room", blob):
        add("外部效度", "合成/仿真结果与真实测量差多少？加一个真实场景/实测子集，报告差距。")
    if re.search(r"人工|标注|annotator|rater|主观", blob):
        add("标注", "报告标注者一致性（κ/ICC）；不一致的样本单独分析，不混进均值。")
    if re.search(r"llm|judge|判官|评审|评分|打分", blob):
        add("判官", "做判官校准：小样本人工复核 + 报误报/漏报/通过率漂移，不只报 F1。")
    if re.search(r"延迟|latency|rtf|实时|吞吐|throughput", blob):
        add("延迟", "在目标硬件上端到端测；报 P50/P95，不只均值；区分算法延迟与系统延迟。")
    if re.search(r"表|数字|算术|统计|均值|百分比", blob):
        add("数值", "双人/双模型独立抽数，逐字锚定；表内关系确定性重算，冲突即停。")
    if re.search(r"随机|seed|种子|重复", blob):
        add("随机性", "至少 3 个 seed；报均值与区间，不报单次最好结果。")
    if re.search(r"因果|相关|导致|影响|效应", blob):
        add("识别", "写清识别策略：对照、工具变量、断点或反事实；没有就降级为相关。")
    if not alts:
        add("复制", "换一个未见数据集/模型做最小复现；先定失败判据，再跑。")

    cheapest = {"kind": "最便宜测试",
                "suggestion": "用 1 天以内能跑完的最小样本先测第一条；失败就降级，不扩样。"}
    return alts[:3] + [cheapest]


def _card_md(stmt: dict, card_path: str | None = None) -> str:
    d = drift(str(stmt.get("goal", "")), str(stmt.get("current_question", "")))
    a = assess(stmt)
    hints: list[dict] = []
    if card_path and Path(card_path).exists():
        text = Path(card_path).read_text(encoding="utf-8")
        method = _section(text, r"^##\s*5\..*$", r"^##\s*6\.")
        limits = _section(text, r"^##\s*8\..*$", r"^##\s*9\.")
        hints = method_hints(method, limits)
    lines = [
        "# 群体智能挑战卡",
        "",
        "> 🟡 线索，不是证据；不阻塞探索。填完后跑 "
        "`python gates/cli.py council verify --file <card.json>`。",
        "",
        "## 0. 机器体检（确定性）",
        "",
        f"- 主线偏离步长：**{d['step']}（{d['level']}）**",
        f"- 新增词：{', '.join(d['new_terms']) or '（无）'}",
        f"- 范围词：{', '.join(d['scope_words']) or '（无）'}",
        f"- 过拟合风险：**{a['level']}**",
        f"- 触发：{'; '.join(a['flags']) or '（无）'}",
        f"- 证据卡：{a['cards']} 张；benchmark：{a['benchmarks']} 个；假设：{a['assumptions']} 条；"
        f"连续失败：{a['failed_attempts']} 次",
        "",
        "## 1. 先改问题（纠用户，不只纠 LLM）",
        "",
        f"- 原目标：{stmt.get('goal', '')}",
        f"- 当前问题：{stmt.get('current_question', '')}",
        "- 可证伪版本（把「能不能/是否」改成「在 X 条件下，Y 指标是否 ≥/≤ Z」）：",
        "- 如果答案是否定的，我还愿意做吗？为什么：",
        "- 最小可判别实验（<=1 天，含指标和阈值）：",
        "- 我可能忽略的替代解释：",
        "",
        "## 2. 五角色（每格必填；空着 verify 不通过）",
        "",
    ]
    for i, (key, (name, q)) in enumerate(ROLES.items(), 1):
        lines += [
            f"### 2.{i} {name}",
            "",
            f"问题：{q}",
            "",
        ]
        if key == "methodologist" and hints:
            lines.append("针对本卡（读 §5/§8）：")
            for h in hints:
                lines.append(f"- [{h['kind']}] {h['suggestion']}")
            lines.append("")
        lines += [
            "- 反对意见：",
            "- 替代解释：",
            "- 最便宜测试：",
            "- 杀死标准（必须含数字/阈值，例如「如果 X < 0.5 就降级」）：",
            "",
        ]
    lines += [
        "## 3. 外部条件（至少做一件，写进 external_action）",
        "",
        "- [ ] 找 1 篇结论相反的论文，写清它为什么相反",
        "- [ ] 换 1 个数据集/模型/种子复现",
        "- [ ] 让一个不看解释的人/模型只看结论，指出最弱的一句",
        "",
        "## 4. 决策",
        "",
        "- 继续 / 改题 / 降级 / 停：",
        "- 下一步（<=1 天）：",
        "- 外部条件：",
        "",
        "## 5. 提交格式（另存为 JSON，再跑 verify）",
        "",
        "```json",
        json.dumps({
            "goal": stmt.get("goal", ""),
            "current_question": stmt.get("current_question", ""),
            "claim": stmt.get("claim", ""),
            "personas": [
                {"role": k, "objection": "", "alternative": "",
                 "cheapest_test": "", "kill_criterion": ""}
                for k in ROLES
            ],
            "decision": "继续",
            "next_action": "",
            "external_action": "",
        }, ensure_ascii=False, indent=2),
        "```",
    ]
    return "\n".join(lines) + "\n"


def verify_obj(obj: dict) -> dict:
    reasons: list[str] = []
    personas = obj.get("personas") or []
    by_role = {}
    for p in personas:
        r = p.get("role")
        if r in by_role:
            reasons.append(f"角色重复：{r}")
        by_role[r] = p
    missing = [r for r in ROLES if r not in by_role]
    extra = [r for r in by_role if r not in ROLES]
    if missing:
        reasons.append(f"缺少角色：{', '.join(missing)}")
    if extra:
        reasons.append(f"未知角色：{', '.join(extra)}")
    for r, p in by_role.items():
        if r not in ROLES:
            continue
        for field in ("objection", "alternative", "cheapest_test", "kill_criterion"):
            if len(str(p.get(field, "")).strip()) < 15:
                reasons.append(f"{r}.{field} 不足 15 字")
        kc = str(p.get("kill_criterion", ""))
        if not re.search(r"\d", kc):
            reasons.append(f"{r}.kill_criterion 没有数字阈值")
        if not re.search(r"如果|当|若|低于|高于|超过|少于|>=|<=|>|<|%", kc):
            reasons.append(f"{r}.kill_criterion 没有条件/比较")
        ct = str(p.get("cheapest_test", ""))
        if not re.search(r"python|跑|换|对比|复现|抽|查|测|实验", ct, re.I):
            reasons.append(f"{r}.cheapest_test 不像可执行动作")
    if obj.get("decision") not in ("继续", "改题", "降级", "停"):
        reasons.append("decision 必须是 继续/改题/降级/停")
    if len(str(obj.get("next_action", "")).strip()) < 10:
        reasons.append("next_action 不足 10 字")
    if len(str(obj.get("external_action", "")).strip()) < 8:
        reasons.append("external_action 不足 8 字（至少做一件外部动作）")
    return {"ok": not reasons, "reasons": reasons}


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def audit_obj(obj: dict) -> dict:
    """人格/概念/预期/停止规则的确定性体检；只提醒，不阻塞。"""
    w: list[str] = []
    p = obj.get("persona") or {}
    if not p:
        w.append("未提供人格体检（反对率/认错率/迁移/校准）")
    else:
        n = int(p.get("n") or 0)
        if n and n < 10:
            w.append(f"人格样本 n={n} <10，校准不可信")
        dr = p.get("dissent_rate")
        if dr is not None and dr < 0.10:
            w.append(f"反对率 {dr:.0%} <10%，可能是镜子")
        if dr is not None and dr > 0.60:
            w.append(f"反对率 {dr:.0%} >60%，可能是杠精")
        ur = p.get("update_rate")
        if ur is not None and ur < 0.10:
            w.append(f"认错率 {ur:.0%} <10%，可能不更新")
        ce = p.get("calibration_error")
        if ce is not None and ce > 0.20:
            w.append(f"校准误差 {ce:.2f} >0.20，过度自信")
        ts = p.get("transfer_score")
        if ts is not None and ts < 0.50:
            w.append(f"迁移分 {ts:.2f} <0.50，可能只在原项目有效")

    concepts = obj.get("concepts") or []
    seen: dict[str, set[str]] = {}
    for c in concepts:
        term = str(c.get("term", "")).strip()
        d = str(c.get("definition", "")).strip()
        if not term or not d:
            w.append("概念缺 term/definition")
            continue
        seen.setdefault(term, set()).add(d)
    for term, defs in seen.items():
        if len(defs) > 1:
            w.append(f"概念漂移：{term} 有 {len(defs)} 个不同定义")

    exps = obj.get("expectations") or []
    if len(exps) < 3:
        w.append(f"预期只有 {len(exps)} 条，<3")
    counts: dict[str, int] = {}
    for e in exps:
        a = str(e.get("after", "")).strip()
        counts[a] = counts.get(a, 0) + 1
    if exps and all(str(e.get("after", "")).strip() == "match" for e in exps):
        w.append("全部符合预期，可能没真读/没找反证")

    stops = obj.get("stops") or []
    if not stops:
        w.append("没有停止规则")
    for s in stops:
        if not re.search(r"\d", str(s.get("threshold", "")) + str(s.get("rule", ""))):
            w.append("停止规则无数字阈值")

    jh = obj.get("judge_holdout") or {}
    if not jh:
        w.append("未提供判官 held-out（调参集/评估集）")
    else:
        tn = int(jh.get("tune_n") or 0)
        hn = int(jh.get("holdout_n") or 0)
        ta = jh.get("tune_acc")
        ha = jh.get("holdout_acc")
        if tn and tn < 10:
            w.append(f"判官调参集 n={tn} <10")
        if hn and hn < 30:
            w.append(f"判官 held-out n={hn} <30，校准不可信")
        if isinstance(ta, (int, float)) and isinstance(ha, (int, float)):
            if not (0 <= ta <= 1 and 0 <= ha <= 1):
                w.append("判官 tune_acc/holdout_acc 必须在 0–1")
            else:
                gap = ta - ha
                if gap > 0.10:
                    w.append(f"判官过拟合：调参集 {ta:.0%} vs held-out {ha:.0%}，差 {gap:.0%} >10%")
                if ha < 0.60:
                    w.append(f"判官 held-out 一致率 {ha:.0%} <60%")
        else:
            w.append("判官 held-out 缺 tune_acc/holdout_acc")

    rs = obj.get("rubric_stability") or {}
    runs = rs.get("runs") or []
    overlap = None
    if not runs:
        w.append("未提供 rubric dropout 稳定性（runs）")
    else:
        if len(runs) < 3:
            w.append(f"rubric dropout 只跑了 {len(runs)} 次，<3")
        sets = [set(r.get("top2") or []) for r in runs]
        if any(len(s) != 2 for s in sets):
            w.append("rubric runs.top2 必须正好 2 个家族")
        else:
            vals = [_jaccard(sets[i], sets[j])
                    for i in range(len(sets)) for j in range(i + 1, len(sets))]
            overlap = round(sum(vals) / len(vals), 3) if vals else 0.0
            if overlap < 0.5:
                w.append(f"top2 不稳定（平均重叠 {overlap:.2f} <0.5），评分表过拟合")

    mv = obj.get("multiverse") or {}
    paths = mv.get("paths") or []
    prereg = bool(mv.get("preregistered"))
    if not paths:
        w.append("未提供多宇宙规格台账（multiverse.paths）")
    else:
        if len(paths) < 2:
            w.append("多宇宙只有 1 条规格，无法评估稳健性")
        if len(paths) > 20 and not prereg:
            w.append(f"多宇宙 {len(paths)} 条且未预注册，可能事后挑路径")
        if not prereg:
            w.append("多宇宙规格未预注册")
        seen_choices = set()
        for i, p in enumerate(paths, 1):
            if not isinstance(p, dict) or not p.get("choice") or not p.get("rationale"):
                w.append(f"多宇宙第 {i} 条缺 choice/rationale")
                continue
            choice = str(p["choice"]).strip()
            if choice in seen_choices:
                w.append(f"多宇宙重复规格：{choice}")
            seen_choices.add(choice)

    return {"warnings": w, "counts": counts, "concepts": len(seen),
            "expectations": len(exps), "stops": len(stops),
            "judge_holdout": bool(jh), "rubric_overlap": overlap,
            "multiverse_paths": len(paths), "multiverse_preregistered": prereg}


FAMILIES = [
    ("empirical", "实证/观测"),
    ("causal", "因果/识别"),
    ("simulation", "仿真/理论"),
    ("ablation", "消融/机制"),
    ("replication", "复现/外部效度"),
    ("adversarial", "对抗/红队"),
    ("null", "零假设/负结果"),
]
MODES = [("conservative", "保守"), ("exploratory", "探索")]
CRITERIA = ["falsifiability", "cost", "data", "info", "risk", "diversity"]
CRITERIA_CN = {"falsifiability": "可证伪", "cost": "成本", "data": "数据",
               "info": "信息", "risk": "风险", "diversity": "多样性"}


def _fill(tpl: str, **kw) -> str:
    for k, v in kw.items():
        tpl = tpl.replace("{" + k + "}", str(v))
    return tpl


def build_candidates(stmt: dict) -> list[dict]:
    claim = stmt.get("claim") or stmt.get("current_question") or "当前主张"
    domain = stmt.get("domain") or "目标场景"
    metric = stmt.get("metric") or "主指标"
    comp = stmt.get("component") or "关键模块"
    tpl = {
        "empirical": "在 {domain} 上固定条件，只改数据/测量，观察 {metric} 是否随「{claim}」变化。",
        "causal": "找一个外生变动（断点/工具变量/对照），估计「{claim}」的因果效应；没有识别策略就降级为相关。",
        "simulation": "先写最小模型预测 {metric} 的方向和量级，再用真实数据对照；预测错就改理论。",
        "ablation": "只关掉 {component}，看 {metric} 掉多少；不掉说明机制解释不成立。",
        "replication": "换一个未见数据集/模型/语言复现「{claim}」；先定失败判据再跑。",
        "adversarial": "构造一个应该让「{claim}」失败的样本或条件；它仍成立，结论才更强。",
        "null": "检验「{claim}」的零假设：在 {domain} 上，{metric} 的效应是否小于噪声/最小可检测效应。",
    }
    mode_tail = {
        "conservative": "只用现有数据，先做最小检验。",
        "exploratory": "换一个未见条件/子群，允许失败。",
    }
    cheapest = {
        "empirical": "取 30 个样本，固定其余条件，只改测量口径；看差异是否 > 2×噪声。",
        "causal": "找 1 个自然断点/前后对照，先画趋势图，不跑模型。",
        "simulation": "用 1 页纸推导方向和量级，与已有 1 张表对照。",
        "ablation": "跑 1 组消融（去掉关键模块），看主指标是否超过种子方差。",
        "replication": "在 1 个未见数据集上跑现成代码，先看方向是否复现。",
        "adversarial": "手工构造 20 个对抗样本，统计失败率。",
        "null": "用现有数据算 95% 区间；若跨 0 或小于最小可检测效应，先判零。",
    }
    kill = {
        "empirical": "效应 < 2×噪声 → 降级为线索。",
        "causal": "无外生变动/识别策略不成立 → 降级为相关。",
        "simulation": "预测方向错 → 理论作废。",
        "ablation": "去掉模块后指标不降 → 机制解释不成立。",
        "replication": "未见数据上方向反转 → 结论不成立。",
        "adversarial": "失败率 < 10% 结论更稳；> 50% 降级。",
        "null": "效应 > 最小可检测效应且区间不跨 0 → 零假设不成立。",
    }
    grid = stmt.get("adversarial_grid") or {}
    risks = grid.get("risk_types") or ["数值", "引用", "范围"]
    styles = grid.get("styles") or ["删除", "替换", "反转"]

    out = []
    for key, name in FAMILIES:
        for mode, mode_cn in MODES:
            base = _fill(tpl[key], claim=claim, domain=domain,
                         metric=metric, component=comp)
            if key == "adversarial" and mode == "conservative":
                base = (f"在 {'/'.join(risks)} × {'/'.join(styles)} 网格里先补空格："
                        f"每个空格造 1 个应失败的样本，按新增覆盖格计分。")
            elif key == "adversarial":
                base = (f"挑 1 个未覆盖的 {'/'.join(risks)} × {'/'.join(styles)} 格，"
                        f"造 1 个应让「{claim}」失败的样本；覆盖增益优先于样本数。")
            item = {
                "id": f"{key}:{mode}",
                "family": key, "family_cn": name,
                "mode": mode, "mode_cn": mode_cn,
                "name": f"{name}·{mode_cn}",
                "candidate": f"{base} {mode_tail[mode]}",
                "cheapest_test": cheapest[key],
                "kill": kill[key],
            }
            if key == "adversarial":
                item["coverage_grid"] = {"risk_types": risks, "styles": styles}
            out.append(item)
    return out


def render_candidates(cands: list[dict]) -> str:
    lines = [
        "# 群体启发候选池（一轮，不迭代）",
        "",
        "> 7 族 × 2 档 = 14 个候选；先填评分卡，再排序。输出是 🟡 线索，不是证据。",
        "",
        "| # | 家族 | 档位 | 候选方法 | 最便宜测试 | 杀死标准 |",
        "|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(cands, 1):
        lines.append(f"| {i} | {c['family_cn']} | {c['mode_cn']} | {c['candidate']} | "
                     f"{c['cheapest_test']} | {c['kill']} |")
    lines += ["", "评分卡（0–1；14 个候选都要填；key 是 id）：", "```json",
              json.dumps({c["id"]: {k: 0.0 for k in CRITERIA} for c in cands},
                         ensure_ascii=False, indent=2),
              "```", "",
              "填好后：`council explore --candidates <candidates.json> --scores <scores.json>`"]
    grids = [c for c in cands if c.get("coverage_grid")]
    if grids:
        g = grids[0]["coverage_grid"]
        lines += ["", f"对抗覆盖网格：风险 {'/'.join(g['risk_types'])} × "
                      f"风格 {'/'.join(g['styles'])}；按新增覆盖格计分，不按样本数。"]
    return "\n".join(lines)


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def rank_candidates(cands: list[dict], scores: dict,
                    drop: str | None = None) -> tuple[list[dict], list[dict], list[str]]:
    errs = []
    for c in cands:
        s = scores.get(c["id"])
        if not isinstance(s, dict):
            errs.append(f"缺少 {c['id']} 的评分")
            continue
        for k in CRITERIA:
            v = s.get(k)
            if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                errs.append(f"{c['id']}.{k} 必须是 0–1 的数字")
    if errs:
        return [], [], errs

    criteria = [k for k in CRITERIA if k != drop]
    if not criteria:
        return [], [], ["drop 不能丢掉全部评分维度"]

    def quality(c: dict) -> float:
        s = scores[c["id"]]
        return sum(float(s[k]) for k in criteria) / len(criteria)

    # 族内存档：每族只留质量最高的那一档（同分优先保守）
    best: dict[str, tuple[float, dict]] = {}
    for c in cands:
        q = quality(c)
        cur = best.get(c["family"])
        if cur is None or q > cur[0]:
            best[c["family"]] = (q, c)
    archive = [dict(c, quality=round(q, 3)) for q, c in best.values()]

    # 相似度惩罚：只和“质量更高的已入档者”比，避免同族换皮
    archive.sort(key=lambda c: c["quality"], reverse=True)
    for i, c in enumerate(archive):
        prior = archive[:i]
        pen = max([_similarity(c["candidate"], p["candidate"]) for p in prior] or [0.0])
        c["similarity_penalty"] = round(pen, 3)
        c["adjusted"] = round(c["quality"] - 0.25 * max(0.0, pen - 0.5), 3)

    ordered = sorted(archive, key=lambda c: c["adjusted"], reverse=True)
    top2 = [dict(c) for c in ordered[:2]]
    used = {c["family"] for c in top2}
    wild = next((c for c in ordered[2:] if c["family"] not in used), None)
    out = list(top2)
    if wild:
        out.append(dict(wild, wildcard=True))
    # 零假设必选：LLM 不主动提“没有效应”，所以强制留一格
    null_best = next((c for c in ordered if c["family"] == "null"), None)
    if null_best and null_best["family"] not in {c["family"] for c in out}:
        out.append(dict(null_best, mandatory=True))
    return out, archive, []


def render_ranked(ranked: list[dict], archive: list[dict]) -> str:
    lines = [
        "# 群体启发排序（7 族存档 + top2 + 野卡）",
        "",
        "> 先按族留最优（质量控制），再按相似度惩罚选 top2 + 野卡。",
        "> 🟡 线索，不是证据；用前先跑最便宜测试。",
        "",
        "## 族内存档",
        "",
        "| 家族 | 档位 | 质量 | 相似惩罚 | 调整后 |",
        "|---|---|---|---|---|",
    ]
    for c in archive:
        lines.append(f"| {c['family_cn']} | {c['mode_cn']} | {c['quality']:.3f} | "
                     f"{c['similarity_penalty']:.3f} | {c['adjusted']:.3f} |")
    lines += [
        "",
        "## 入选（top2 + 野卡 + 必选零假设）",
        "",
        "| 名次 | 家族 | 档位 | 候选 | 调整后 | 最便宜测试 | 杀死标准 |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(ranked, 1):
        if c.get("mandatory"):
            tag = "必选零假设"
        elif c.get("wildcard"):
            tag = "野卡"
        else:
            tag = str(i)
        lines.append(f"| {tag} | {c['family_cn']} | {c['mode_cn']} | {c['candidate']} | "
                     f"{c['adjusted']:.3f} | {c['cheapest_test']} | {c['kill']} |")
    return "\n".join(lines)


def _selftest() -> int:
    ok = True

    d1 = drift("验证闸门能否防止幻觉", "验证闸门能否防止幻觉")
    ok &= d1["level"] == "低"
    print(f"{'✅' if d1['level'] == '低' else '🔴'} 同题偏离低：step={d1['step']}")

    d2 = drift("验证闸门能否防止幻觉", "验证闸门在所有领域、所有语言、所有模型上全面通用")
    good2 = d2["step"] > 0.5 and bool(d2["scope_words"])
    ok &= good2
    print(f"{'✅' if good2 else '🔴'} 扩题偏离高：step={d2['step']} scope={d2['scope_words']}")

    a = assess({"claim": "在所有领域全面最好", "evidence_cards": ["A"],
                "benchmarks": ["X", "X"], "assumptions": list("abcde"),
                "failed_attempts": 3})
    good3 = a["level"] == "高" and len(a["flags"]) >= 2
    ok &= good3
    print(f"{'✅' if good3 else '🔴'} 过拟合高风险：{a['flags']}")

    bad = {"personas": [{"role": "outsider"}], "decision": "继续",
           "next_action": "再看看"}
    good4 = not verify_obj(bad)["ok"]
    ok &= good4
    print(f"{'✅' if good4 else '🔴'} 残缺挑战卡被拒")

    good = {
        "personas": [
            {"role": k, "objection": "这条反对意见至少十五个字，指出一个具体薄弱点。",
             "alternative": "替代解释也至少十五个字，给出另一种因果或选择效应。",
             "cheapest_test": "跑一个小实验，换一个数据集，比较指标 A 与 B。",
             "kill_criterion": "如果指标 A 低于 0.5，或 B 超过 10%，就降级。"}
            for k in ROLES
        ],
        "decision": "降级",
        "next_action": "先跑最便宜测试，再决定是否继续。",
        "external_action": "找一篇结论相反的论文并记录差异。",
    }
    good5 = verify_obj(good)["ok"]
    ok &= good5
    print(f"{'✅' if good5 else '🔴'} 完整挑战卡通过")

    good_audit = {
        "persona": {"n": 30, "dissent_rate": 0.25, "update_rate": 0.4,
                    "calibration_error": 0.12, "transfer_score": 0.7},
        "concepts": [{"term": "人格", "definition": "控制器里的取舍", "version": 2}],
        "expectations": [{"after": "match"}, {"after": "surprise"}, {"after": "missing"}],
        "stops": [{"rule": "3 次失败就停", "threshold": "3 次"}],
        "judge_holdout": {"tune_n": 20, "holdout_n": 100,
                          "tune_acc": 0.72, "holdout_acc": 0.68},
        "rubric_stability": {"runs": [
            {"top2": ["ablation", "adversarial"]},
            {"top2": ["ablation", "null"]},
            {"top2": ["ablation", "adversarial"]},
        ]},
        "multiverse": {"preregistered": True, "paths": [
            {"choice": "按说话人分层", "rationale": "避免同一说话人泄漏"},
            {"choice": "按噪声等级分层", "rationale": "覆盖未见噪声条件"},
            {"choice": "按语言分层", "rationale": "检验跨语言稳健性"},
        ]},
    }
    good6 = not audit_obj(good_audit)["warnings"]
    ok &= good6
    print(f"{'✅' if good6 else '🔴'} 健康人格/概念/预期/判官体检无警告")

    bad_audit = {
        "persona": {"n": 5, "dissent_rate": 0.0, "update_rate": 0.0,
                    "calibration_error": 0.4, "transfer_score": 0.2},
        "concepts": [{"term": "人格", "definition": "A"}, {"term": "人格", "definition": "B"}],
        "expectations": [{"after": "match"}, {"after": "match"}, {"after": "match"}],
        "stops": [],
        "judge_holdout": {"tune_n": 20, "holdout_n": 20,
                          "tune_acc": 0.80, "holdout_acc": 0.52},
        "rubric_stability": {"runs": [
            {"top2": ["a", "b"]}, {"top2": ["c", "d"]}, {"top2": ["e", "f"]},
        ]},
        "multiverse": {"preregistered": False, "paths": [{"choice": "只用一个切法"}]},
    }
    bad6 = len(audit_obj(bad_audit)["warnings"]) >= 5
    ok &= bad6
    print(f"{'✅' if bad6 else '🔴'} 过拟合人格/概念漂移被提醒")

    jh_bad = dict(good_audit, judge_holdout={"tune_n": 20, "holdout_n": 20,
                                             "tune_acc": 0.80, "holdout_acc": 0.52})
    good13 = any("判官过拟合" in x for x in audit_obj(jh_bad)["warnings"])
    ok &= good13
    print(f"{'✅' if good13 else '🔴'} 判官 held-out 落差被提醒")

    rs_bad = dict(good_audit, rubric_stability={"runs": [
        {"top2": ["a", "b"]}, {"top2": ["c", "d"]}, {"top2": ["e", "f"]},
    ]})
    good14 = any("top2 不稳定" in x for x in audit_obj(rs_bad)["warnings"])
    ok &= good14
    print(f"{'✅' if good14 else '🔴'} rubric dropout 排名不稳定被提醒")

    good16 = not any("多宇宙" in x for x in audit_obj(good_audit)["warnings"])
    ok &= good16
    print(f"{'✅' if good16 else '🔴'} 预注册的 3 条规格不报警")

    bad_mv = dict(good_audit, multiverse={"preregistered": False,
                                          "paths": [{"choice": "只用一个切法"}]})
    good17 = any("多宇宙只有 1 条" in x for x in audit_obj(bad_mv)["warnings"])
    ok &= good17
    print(f"{'✅' if good17 else '🔴'} 单规格/未预注册被提醒")

    h = method_hints("我们用 20 篇论文，单模型，LLM 判官评分，表内数字", "样本小")
    kinds = {x["kind"] for x in h}
    good7 = len(h) == 4 and {"抽样", "模型", "判官", "最便宜测试"} <= kinds
    ok &= good7
    print(f"{'✅' if good7 else '🔴'} 读卡生成方法替代：{[x['kind'] for x in h]}")

    sec = _section("## 5. 技术方案\n内容A\n## 6. 结果\n内容B",
                   r"^##\s*5\..*$", r"^##\s*6\.")
    good8 = "内容A" in sec and "内容B" not in sec
    ok &= good8
    print(f"{'✅' if good8 else '🔴'} 章节抽取只取 §5，不串到 §6")

    cands = build_candidates({"claim": "X 导致 Y", "domain": "声学",
                              "metric": "RT60", "component": "SSU"})
    good9 = (len(cands) == 14 and len({c["family"] for c in cands}) == 7
             and any(c["family"] == "null" for c in cands))
    ok &= good9
    print(f"{'✅' if good9 else '🔴'} 候选池 7 族 × 2 档，含零假设")

    flat = {c["id"]: {k: 0.5 for k in CRITERIA} for c in cands}
    drop_top, _, drop_errs = rank_candidates(cands, flat, drop="risk")
    good15 = not drop_errs and len(drop_top) >= 3
    ok &= good15
    print(f"{'✅' if good15 else '🔴'} 丢掉一个 rubric 维度仍能排序")

    good18 = any("coverage_grid" in c for c in cands)
    ok &= good18
    print(f"{'✅' if good18 else '🔴'} 对抗族带覆盖网格")
    ranked, archive, errs = rank_candidates(cands, flat)
    good10 = (not errs and len(ranked) in (3, 4) and len(archive) == 7
              and any(c["family"] == "null" for c in ranked)
              and ranked[2].get("wildcard"))
    ok &= good10
    print(f"{'✅' if good10 else '🔴'} 排序给 7 族存档 + top2 + 野卡 + 必选零假设："
          f"{[c['family'] for c in ranked]}")

    good11 = all("similarity_penalty" in c and "adjusted" in c for c in archive)
    ok &= good11
    print(f"{'✅' if good11 else '🔴'} 存档带相似度惩罚与调整分")

    missing = {c["id"]: {k: 0.5 for k in CRITERIA} for c in cands[:-1]}
    _, _, errs2 = rank_candidates(cands, missing)
    good12 = bool(errs2)
    ok &= good12
    print(f"{'✅' if good12 else '🔴'} 缺评分被拒")

    print(f"\n{'全部通过' if ok else '有失败'}：council 自检")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="群体智能启发器（线索，不是证据）")
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("prepare")
    p.add_argument("--file", required=True)
    p.add_argument("--card", help="可选：读卡片的 §5/§8，生成针对性的方法替代")
    p.add_argument("--out")
    v = sub.add_parser("verify")
    v.add_argument("--file", required=True)
    d = sub.add_parser("drift")
    d.add_argument("--goal", required=True)
    d.add_argument("--current", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--file", required=True)
    e = sub.add_parser("explore")
    e.add_argument("--file", help="问题 JSON（生成 6 个候选）")
    e.add_argument("--candidates", help="候选 JSON（排序）")
    e.add_argument("--scores", help="评分 JSON（排序）")
    e.add_argument("--drop-rubric", action="store_true",
                   help="生成 rubric dropout 的 top2 runs，供 council audit 使用")
    e.add_argument("--out", help="生成时写出候选 JSON")
    args = ap.parse_args()

    if args.selftest:
        return _selftest()
    if args.cmd == "prepare":
        stmt = json.loads(Path(args.file).read_text(encoding="utf-8"))
        md = _card_md(stmt, card_path=args.card)
        if args.out:
            Path(args.out).write_text(md, encoding="utf-8")
            print(f"✅ 已写出挑战卡：{args.out}")
        else:
            print(md)
        return 0
    if args.cmd == "verify":
        obj = json.loads(Path(args.file).read_text(encoding="utf-8"))
        res = verify_obj(obj)
        if res["ok"]:
            print("✅ 挑战卡通过（5 角色）")
            print("   🟡 线索，不是证据；不阻塞探索。")
            return 0
        print("⛔ 挑战卡不通过：")
        for r in res["reasons"]:
            print(f"  - {r}")
        return 2
    if args.cmd == "explore":
        if args.candidates:
            if not args.scores:
                print("⛔ 排序需要 --scores")
                return 2
            cands = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
            scores = json.loads(Path(args.scores).read_text(encoding="utf-8"))
            ranked, archive, errs = rank_candidates(cands, scores)
            if errs:
                print("⛔ 评分不完整：")
                for r in errs:
                    print(f"  - {r}")
                return 2
            print(render_ranked(ranked, archive))
            if args.drop_rubric:
                runs = []
                for d in CRITERIA:
                    t, _, e = rank_candidates(cands, scores, drop=d)
                    if e:
                        print(f"⛔ dropout {d} 失败：{e}")
                        return 2
                    runs.append({"drop": d, "top2": [c["family"] for c in t[:2]]})
                print("\n```json")
                print(json.dumps({"rubric_stability": {"runs": runs}},
                                 ensure_ascii=False, indent=2))
                print("```")
            return 0
        if not args.file:
            print("⛔ 需要 --file 或 --candidates")
            return 2
        stmt = json.loads(Path(args.file).read_text(encoding="utf-8"))
        cands = build_candidates(stmt)
        if args.out:
            Path(args.out).write_text(json.dumps(cands, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
            print(f"✅ 已写出候选 JSON：{args.out}")
        print(render_candidates(cands))
        return 0
    if args.cmd == "drift":
        print(json.dumps(drift(args.goal, args.current), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "audit":
        obj = json.loads(Path(args.file).read_text(encoding="utf-8"))
        r = audit_obj(obj)
        print("🟡 认知体检（线索，不阻塞）")
        print(f"- 概念：{r['concepts']}；预期：{r['expectations']}；停止规则：{r['stops']}")
        if r["warnings"]:
            print("- 提醒：")
            for x in r["warnings"]:
                print(f"  - {x}")
        else:
            print("- ✅ 未发现明显过拟合信号（不等于没问题）")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
