#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/lit_preflight.py —— **开训/开实验之前的文献闸**（可执行，不是文档）

## 为什么要这个东西

10-23「按权重」那一轮，我是**先把 48 分钟的模型训完、看完成绩，才去查文献**的。
结果一查就撞上 `2610.09384`（Persona Hierarchy Model，12 天前发布）——
我们那个"加 system ⇒ 人设外移"的读数，**是别人主命题的一个实例**。
代价不是训错，而是**判决写法错了**：差点把"已有机制"写成"我们的发现"。

用户的原话：**「每次训练啥的还是先看看论文吧，毕竟有论文精读产线了，效率要快得多」**。
⇒ 这条要变成闸，不能只变成一句记得住的话。

## 本脚本**不**判断"有没有人做过"

它做不到，任何脚本都做不到。它只做三件能机械化的事：

1. **要求有一份 preflight 记录**（`research/_litcheck/preflight/<slug>.md`）；
2. **检查七个必填字段**是否真写了（命题／检索式／库／命中／头目／关系／结论）；
3. **查自相矛盾**：
   * 写「结论：新」但**没查 CNKI** ⇒ 报错（中文侧未覆盖不能说新）；
   * 写「结论：新」且**找到了头目**却没写「与头目的差异」⇒ 报错；
   * 写「结论：不新」却没写头目 ⇒ 报错（"不新"必须能指名是谁）。

⇒ 它管的是**"有没有做过这个动作"**，不是"结论对不对"。
   ⚠️ 这是已知的能力边界，别把它当质量判断。

## 用法

    # 建模板（不覆盖已存在的）
    $PY tools/lit_preflight.py --slug 按权重-system通道 --init

    # 开训前过闸（不通过则 exit 1）
    $PY tools/lit_preflight.py --slug 按权重-system通道

    # 顺带查预注册里有没有登记这个 preflight
    $PY tools/lit_preflight.py --slug 按权重-system通道 \\
        --prereg 设计/按权重-带system重训-预注册-2026-10-23.md

    # 自检（4 组构造，验判决翻转）
    $PY tools/lit_preflight.py --self-test
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "research" / "_litcheck" / "preflight"

#: 必填字段 → 一句话说明（缺哪个就打印哪句）
FIELDS = {
    "命题": "一句话写清可检验的因果/相关陈述（不是「我想试试 X」）",
    "检索式": "≥2 条，至少 1 条英文；写实际敲进去的词",
    "库": "≥2 个库；CNKI 查没查必须写（没查就写「未查」）",
    "命中": "数字；写 0 必须带口径（否则触发纪律 85：None≠0）",
    "头目": "arXiv id / DOI；确实没有就写「未找到（范围：…）」",
    "关系": "支持 / 反对 / 双轴权衡 / 无关 —— 必须附支撑原句 + 节号",
    "结论": "新 / 不新 / 不确定",
}

TEMPLATE = """# Preflight：{slug}

> 开训/开实验**之前**填。填不完 = 不许开训（`tools/lit_preflight.py` 会拦）。
> 对应产线：`research/_litcheck/产线SOP.md` §3.5。

- **命题**：（一句话，可检验）
- **检索式**：
  - EN: 
  - EN: 
  - ZH: 
- **库**：arXiv API / OpenAlex / Semantic Scholar / CNKI=**未查**
- **命中**：（数字；0 要写口径）
- **头目**：（arXiv id 或「未找到（范围：…）」）
- **关系**：**？（支持/反对/双轴权衡/无关）** —— 原句：「」§？
- **结论**：**不确定**
- **与头目的差异**：（若"结论：新"或"不新但问题不同"，必须写清差在哪；否则写"无"）
- **这条如何改变本轮设计**：（若头目已有，我们的设计要改哪一处？没改就说明为什么不改）
"""


def parse(text: str) -> dict[str, str]:
    """把 `- **字段**：值` 抽成 dict；冒号后为空算"没填"。"""
    out: dict[str, str] = {}
    for k in FIELDS:
        m = re.search(rf"^[-*][ \t]*\*\*{k}\*\*[ \t]*[：:][ \t]*(.*)$", text, re.M)
        if not m:
            out[k] = ""
            continue
        val = m.group(1).strip()
        # 模板占位（全角括号开头 / 「？」/ 空）都算没填
        if not val or val.startswith("（") or val.startswith("**？"):
            out[k] = ""
        else:
            out[k] = val
    # 「关系」字段模板里是 `**？（…）** —— 原句…`，上面按空处理，这里单独兜
    return out


def bullets(text: str, field: str) -> list[str]:
    """取某个字段下的子条目（`  - EN: xxx`）。"""
    m = re.search(rf"^[-*][ \t]*\*\*{field}\*\*[ \t]*[：:][ \t]*$", text, re.M)
    if not m:
        return []
    out: list[str] = []
    started = False
    for line in text[m.end():].splitlines():
        t = line.strip()
        if not t:
            if started:            # 🔴 空行只在"已经开始"后才算结束
                break
            continue               # 字段行后面紧跟的那个空串要跳过，不能当"结束"
        if not t.startswith("-"):
            if started:
                break
            continue
        started = True
        val = re.sub(r"^-\s*(EN|ZH)\s*[：:]\s*", "", t).strip()
        if val:
            out.append(val)
    return out


def check(path: Path) -> list[str]:
    """返回问题列表；空 = 通过。"""
    if not path.exists():
        return [f"🔴 缺 preflight 记录：{path.name}（先 --init 再填，填不完不许开训）"]
    text = path.read_text(encoding="utf-8")
    vals = parse(text)
    qs0 = bullets(text, "检索式")
    if not vals.get("检索式") and qs0:      # 检索式是子条目式，有子项就算填了
        vals["检索式"] = "; ".join(qs0)
    probs = [f"🔴 未填字段「{k}」：{FIELDS[k]}" for k, v in vals.items() if not v]

    # 检索式：至少 2 条、至少 1 条英文（含 ASCII 字母）
    qs = bullets(text, "检索式")
    if len([q for q in qs if q]) < 2:
        probs.append("🔴 检索式不足 2 条（一条检索式等于没检索）")
    if not any(re.search(r"[A-Za-z]{3,}", q) for q in qs):
        probs.append("🔴 检索式里没有英文查询（本项目的主战场在英文预印本）")

    lib = vals.get("库", "")
    if lib:
        n_lib = len(re.findall(r"arXiv|OpenAlex|Semantic|CNKI|Crossref|Google Scholar|DBLP", lib))
        if n_lib < 2:
            probs.append("🔴「库」里少于 2 个库（纪律：不许用单库命中支撑否定结论）")

    concl = vals.get("结论", "")
    head = vals.get("头目", "")
    diff = vals.get("与头目的差异", "")
    # 「与头目的差异」不在 FIELDS 里（条件必填），单独取
    m = re.search(r"^[-*][ \t]*\*\*与头目的差异\*\*[ \t]*[：:][ \t]*(.*)$", text, re.M)
    diff = (m.group(1).strip() if m else "")
    if diff.startswith("（"):
        diff = ""

    if concl.startswith("新"):
        if "CNKI" in lib and re.search(r"CNKI\s*[=＝:：]?\s*未查", lib):
            probs.append("🔴 结论写「新」但 CNKI 未查 ⇒ 只能说「在本次检索范围内未找到」")
        if head and not head.startswith("未找到") and not diff:
            probs.append("🔴 结论写「新」且已找到头目 ⇒ 必须写「与头目的差异」")
    if concl.startswith("不新") and (not head or head.startswith("未找到")):
        probs.append("🔴 结论写「不新」却没指名头目 ⇒ 「不新」必须说得清是谁做过")

    return probs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug")
    ap.add_argument("--init", action="store_true", help="建模板（已存在则不覆盖）")
    ap.add_argument("--prereg", help="顺带检查预注册文档里是否登记了这份 preflight")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test()
    if not a.slug:
        ap.error("缺 --slug（或 --self-test）")

    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{a.slug}.md"
    if a.init:
        if path.exists():
            print(f"已存在，不覆盖：{path}")
        else:
            path.write_text(TEMPLATE.format(slug=a.slug), encoding="utf-8")
            print(f"已建模板：{path}（填完再跑本脚本过闸）")
        return 0

    probs = check(path)
    if a.prereg:
        p = Path(a.prereg)
        if not p.is_absolute():
            p = ROOT / a.prereg
        if not p.exists():
            probs.append(f"🔴 预注册不存在：{a.prereg}")
        else:
            t = p.read_text(encoding="utf-8")
            if f"{a.slug}.md" not in t:
                probs.append(f"🔴 预注册里没登记这份 preflight（应含 `{a.slug}.md` 字样）")

    print("=" * 84)
    print(f"文献闸：{path.relative_to(ROOT)}")
    print("=" * 84)
    if not probs:
        print("✅ 过闸。可以开训/开实验（判据仍须预注册）。")
        print("⚠️ 提醒：闸只证明「动作做过」，不证明「结论对」。头目若有，判决里必须点名。")
        return 0
    for x in probs:
        print(x)
    print(f"\n共 {len(probs)} 项不过 ⇒ ⛔ 不许开训。")
    return 1


# ─────────────────────────── 自检 ───────────────────────────
GOOD = """# Preflight：t

- **命题**：加 system 训练会让行为绑到 prefix 上
- **检索式**：
  - EN: persona hierarchy fine-tuning system prompt
  - EN: prompt dependence instruction tuning
  - ZH: 系统提示 微调 人设
- **库**：arXiv API / OpenAlex / CNKI=未查
- **命中**：42
- **头目**：2610.09384
- **关系**：**支持** —— 原句：「narrower generalization is associated with greater dependence on prefix representations」§4.1
- **结论**：不新
- **与头目的差异**：无（我们的默认人格非助手，属其空白，但未测）
- **这条如何改变本轮设计**：判决里点名它，不写"我们发现"
"""

CASES = [
    ("A 全齐且判不新", GOOD, 0, []),
    ("B 缺字段", GOOD.replace("- **命中**：42\n", ""), 1, ["未填字段「命中」"]),
    ("C 声称新但CNKI未查", GOOD.replace("**结论**：不新", "**结论**：新"), 1, ["CNKI 未查"]),
    ("D 声称新有头目无差异",
     GOOD.replace("**结论**：不新", "**结论**：新").replace(
         "- **与头目的差异**：无（我们的默认人格非助手，属其空白，但未测）", "- **与头目的差异**："),
     1, ["必须写「与头目的差异」", "CNKI 未查"]),
    ("E 只一个库", GOOD.replace("**库**：arXiv API / OpenAlex / CNKI=未查", "**库**：arXiv API"),
     1, ["少于 2 个库"]),
    ("F 不新但没头目", GOOD.replace("- **头目**：2610.09384", "- **头目**：未找到（范围：arXiv）"),
     1, ["必须说得清是谁做过"]),
]


def self_test() -> int:
    bad = 0
    for name, text, want_rc, wants in CASES:
        with tempfile.TemporaryDirectory() as td:
            global DIR
            old = DIR
            DIR = Path(td)
            p = DIR / "t.md"
            p.write_text(text, encoding="utf-8")
            probs = check(p)
            rc = 0 if not probs else 1
            miss = [w for w in wants if not any(w in x for x in probs)]
            ok = (rc == want_rc) and not miss
            print(f"[{'PASS' if ok else 'FAIL'}] {name}"
                  + ("" if ok else f"｜rc={rc} 期望={want_rc}｜缺提示 {miss}｜实得 {probs}"))
            bad += 0 if ok else 1
            DIR = old
    print("\n✅ 自检全部通过" if bad == 0 else f"\n🔴 {bad} 组失败")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
