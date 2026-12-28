#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""常驻反对票——不追求判断正确，只强制你回应。

设计前提：反对意见的价值不在“它对了”，而在“你必须解释它为什么不对”。
所以本模块不做预测、不报准确率、不阻塞；它只在每条结论旁边放 3 个具体质疑。
即使这些质疑是抛硬币，回应过程本身就能打断过拟合。

为避免“看久了脱敏”，模板池按天/周轮换，也可用 --seed 固定复现。
用法：
    python gates/cli.py oppose --claim "所有模型上全面最好"
    python gates/evidence/opposition.py --claim "..." --rotate week --json
    python gates/evidence/opposition.py --claim "..." --seed 7
    python gates/evidence/opposition.py --selftest
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import re

ALT = [
    {"kind": "替代解释", "question": "除了作者给你的解释，还有什么机制能产生同样的结果？"},
    {"kind": "替代解释", "question": "如果因果方向反过来，数据会不会一样好看？"},
    {"kind": "替代解释", "question": "这会不会只是选择效应：被留下的样本本来就更容易出现这个结果？"},
    {"kind": "替代解释", "question": "有没有一个更简单的基线或启发式，能达到同样效果？"},
]
CF = [
    {"kind": "反事实", "question": "如果这条结论是假的，我们会观察到什么不同？你现在看到了吗？"},
    {"kind": "反事实", "question": "如果换一个同样合理的对照，这个差异还会剩下多少？"},
    {"kind": "反事实", "question": "把作者的解释拿掉，只留数据，你会怎么重新描述它？"},
]
MEASURE = [
    {"kind": "测量", "question": "这个数字真的代表你说的概念吗？换一个更直接的测量，结论还成立吗？"},
    {"kind": "测量", "question": "这个指标的分辨率/噪声有多大？差异是不是落在测量误差里？"},
    {"kind": "测量", "question": "如果换一种评分口径或标注者，数字会往哪边动？"},
]
SCOPE = [
    {"kind": "范围", "question": "这个结论在哪个子群/数据集/边界条件下最先失效？有没有未测试的例外？"},
    {"kind": "范围", "question": "作者测了哪些语言/模型/场景？没测的那些，凭什么外推？"},
    {"kind": "范围", "question": "如果只保留最难的 10% 样本，这个优势还在吗？"},
]
CAUSAL = [
    {"kind": "识别", "question": "这是相关还是因果？有没有一个能排除反向因果/混淆的识别策略？"},
    {"kind": "识别", "question": "有没有一个未观测的第三变量，同时影响处理和结果？"},
    {"kind": "识别", "question": "如果处理组和对照组本来就不一样，这个差异还能归给处理吗？"},
]
SOURCE = [
    {"kind": "溯源", "question": "这条是原文直述，还是你的转述/推断？逐字引用在哪一节？"},
    {"kind": "溯源", "question": "这个数字来自正文、表格还是图？三者对得上吗？"},
    {"kind": "溯源", "question": "引用它的那篇论文，自己有没有核过原始来源？"},
]
COST = [
    {"kind": "成本", "question": "为了这条结论，你放弃了哪些更容易验证的问题？如果它错了，代价是什么？"},
    {"kind": "成本", "question": "如果这条结论最后被推翻，你已经投入的时间还能回收成什么？"},
    {"kind": "成本", "question": "有没有一个更便宜、更快的测试，能先把这个结论降级？"},
]
WILD = [
    {"kind": "伪影", "question": "如果这个结果是实现 bug、缓存或随机种子造成的，你会怎么排除？"},
    {"kind": "选择", "question": "如果只保留失败案例，这个结论还成立吗？"},
    {"kind": "版本", "question": "如果换一个数据版本或时间窗口，结论还成立吗？"},
    {"kind": "发表偏差", "question": "如果失败的结果没有发表，你看到的效应会被高估多少？"},
    {"kind": "基线", "question": "如果换一个更保守/更强的基线，结论还剩下多少？"},
    {"kind": "实现", "question": "这个效应会不会只在某个硬件/框架/超参下出现？"},
]


def rotation_seed(rotate: str = "day", today: dt.date | None = None) -> int:
    d = today or dt.date.today()
    if rotate == "week":
        return int(d.strftime("%G%V"))
    if rotate == "day":
        return int(d.strftime("%Y%m%d"))
    return 0


def challenges(claim: str, n: int = 3, seed: int | None = None,
               rotate: str = "day") -> list[dict]:
    rng = random.Random(seed if seed is not None else rotation_seed(rotate))
    c = claim or ""
    items = [dict(rng.choice(ALT)), dict(rng.choice(CF))]

    primary: list[dict] = []
    if re.search(r"\d", c):
        primary += MEASURE
    if re.search(r"全面|所有|全部|SOTA|最好|最优|最低|最高|线性|通用", c, re.I):
        primary += SCOPE
    if re.search(r"导致|因为|说明|证明|因果|驱动|影响", c):
        primary += CAUSAL
    if re.search(r"引用|论文|研究表明|文献|据.*研究", c):
        primary += SOURCE

    for pool in (primary, COST, WILD):
        pool = list(pool)
        rng.shuffle(pool)
        for it in pool:
            if len(items) >= n:
                break
            if it["kind"] not in {x["kind"] for x in items}:
                items.append(dict(it))
        if len(items) >= n:
            break
    return items[:n]


def format_md(items: list[dict], rotate: str = "day", seed: int | None = None) -> str:
    head = "⚔️ 反对票（未校准，仅用于强制回应；准确率不重要）"
    if seed is not None:
        head += f"｜seed {seed}"
    elif rotate and rotate != "none":
        head += f"｜轮换：{rotate} {rotation_seed(rotate)}"
    lines = [head]
    for i, it in enumerate(items, 1):
        lines.append(f"  {i}. [{it['kind']}] {it['question']}")
    lines.append("  回应要求：每条一句话；答不上来的标 🟡 未核。")
    return "\n".join(lines)


def _selftest() -> int:
    ok = True

    a = challenges("所有模型在所有语言上全面最好", seed=1)
    good1 = any(x["kind"] == "范围" for x in a) and len(a) >= 3
    ok &= good1
    print(f"{'✅' if good1 else '🔴'} 概括断言触发范围质疑：{[x['kind'] for x in a]}")

    b = challenges("温度从 0.7 调到 0.9，准确率从 81% 升到 84%", seed=2)
    good2 = any(x["kind"] == "测量" for x in b)
    ok &= good2
    print(f"{'✅' if good2 else '🔴'} 数字断言触发测量质疑：{[x['kind'] for x in b]}")

    c = challenges("A 导致 B", seed=3)
    good3 = any(x["kind"] == "识别" for x in c)
    ok &= good3
    print(f"{'✅' if good3 else '🔴'} 因果断言触发识别质疑：{[x['kind'] for x in c]}")

    d = challenges("随便一句", seed=4)
    good4 = len(d) >= 3 and {"替代解释", "反事实"} <= {x["kind"] for x in d}
    ok &= good4
    print(f"{'✅' if good4 else '🔴'} 普通断言也至少给替代+反事实：{[x['kind'] for x in d]}")

    e1 = challenges("所有模型上全面最好", seed=11)
    e2 = challenges("所有模型上全面最好", seed=11)
    good5 = e1 == e2
    ok &= good5
    print(f"{'✅' if good5 else '🔴'} 同 seed 可复现")

    variants = {tuple(x["question"] for x in challenges("所有模型上全面最好", seed=s))
                for s in range(8)}
    good6 = len(variants) >= 2
    ok &= good6
    print(f"{'✅' if good6 else '🔴'} 不同 seed 有轮换：{len(variants)} 种")

    good7 = rotation_seed("day", dt.date(2026, 12, 7)) == 20261207
    ok &= good7
    print(f"{'✅' if good7 else '🔴'} 按日轮换 seed=20261207")

    print(f"\n{'全部通过' if ok else '有失败'}：opposition 自检")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="常驻反对票（未校准，不阻塞）")
    ap.add_argument("--claim")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--rotate", choices=("none", "day", "week"), default="day")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.claim:
        ap.print_help()
        return 0
    items = challenges(a.claim, a.n, seed=a.seed, rotate=a.rotate)
    if a.json:
        print(json.dumps({"rotate": a.rotate, "seed": a.seed if a.seed is not None
                          else rotation_seed(a.rotate), "items": items},
                         ensure_ascii=False, indent=2))
    else:
        print(format_md(items, rotate=a.rotate, seed=a.seed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
