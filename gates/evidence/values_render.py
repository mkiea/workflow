# -*- coding: utf-8 -*-
"""把数值台账渲染成卡片 §13.1 的 Markdown 表（单一渲染）。

§13.1 是**展示**，不是第二份数据：它只能由 `research/evidence/<卡>-values.json`
生成，冲突时以 JSON 为准。这样模型读到的表和用户看到的表是同一份。

    python gates/cli.py values --card research/paper_cards/A3-2609.00565.md
    python gates/cli.py values --card <卡> --write   # 就地改写 §13.1
    python gates/cli.py values --card <卡> --check   # 只比对，不一致退 2
    python gates/cli.py values --all --check

退出码：0 一致 / 2 不一致或缺台账。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEAD = "### 13.1 Markdown 视图（展示用，与 §13.2 同源）"
NOTE = ("> 由 `python gates/cli.py values --card <卡> --write` 生成；"
        "只展示 §13.2 记录，冲突以 JSON 为准。")


def ledger_path(card: Path) -> Path:
    return ROOT / "research" / "evidence" / f"{card.stem}-values.json"


def table_md(doc: dict) -> str:
    rows = ["| 实体 | 属性 | 值 | 来源 |", "|---|---|---|---|"]
    for r in doc.get("records", []):
        cells = [str(r.get("entity", "")), str(r.get("attr", "")),
                 str(r.get("value", "")), str(r.get("src", ""))]
        rows.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    return f"{HEAD}\n\n{NOTE}\n\n" + "\n".join(rows)


def section_span(text: str):
    """返回 (start, end, 当前块)；没有 §13.1 返回 None。"""
    m = re.search(r"^### 13\.1[^\n]*\n", text, re.M)
    if not m:
        return None
    start = m.start()
    nxt = re.search(r"^### ", text[m.end():], re.M)
    end = m.end() + (nxt.start() if nxt else len(text[m.end():]))
    return start, end, text[start:end]


def _same(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"\s+", "", s)  # noqa: E731
    return norm(a) == norm(b)


def run(card: Path, write: bool, check_only: bool) -> int:
    lp = ledger_path(card)
    if not card.exists() or not lp.exists():
        print(f"⛔ 缺卡片或台账：{card.name} / {lp.name}")
        return 2
    text = card.read_text(encoding="utf-8")
    want = table_md(json.loads(lp.read_text(encoding="utf-8")))
    span = section_span(text)
    if span is None:
        if write:
            new = text.rstrip() + "\n\n" + want + "\n"
            card.write_text(new, encoding="utf-8")
            print(f"✅ 已追加 §13.1：{card.name}")
            return 0
        if check_only:
            print(f"— {card.name} 没有 §13.1（未展示，不算冲突）")
            return 0
        print(f"⛔ 卡片没有 §13.1：{card.name}")
        return 2
    start, end, cur = span
    if check_only:
        ok = _same(cur, want)
        print(f"{'✅' if ok else '🔴'} {card.name} —— {'一致' if ok else '与台账不一致'}")
        return 0 if ok else 2
    if write:
        new = text[:start] + want + "\n\n" + text[end:]
        card.write_text(new, encoding="utf-8")
        print(f"✅ 已重写 §13.1：{card.name}")
        return 0
    print(want)
    return 0


def _selftest() -> int:
    doc = {"records": [{"entity": "微调后", "attr": "池大小", "value": "1.0", "src": "§4.3"}]}
    md = table_md(doc)
    ok1 = "| 微调后 | 池大小 | 1.0 | §4.3 |" in md
    fake = "# 卡\n\n" + HEAD + "\n\n旧表\n\n### 13.2 JSON\n"
    span = section_span(fake)
    ok2 = span is not None and span[2].startswith(HEAD)
    ok3 = not _same(span[2], md)
    ok4 = _same(md, table_md(doc))
    for name, good in [("表行生成", ok1), ("章节定位", ok2),
                       ("旧表被识为不一致", ok3), ("同输入同输出", ok4)]:
        print(f"{'✅' if good else '🔴'} {name}")
    return 0 if all([ok1, ok2, ok3, ok4]) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--card")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.all:
        cards = sorted((ROOT / "research" / "paper_cards").glob("*.md"))
        checked, bad = 0, 0
        for c in cards:
            if c.name.startswith("_") or not ledger_path(c).exists():
                continue
            checked += 1
            bad += run(c, write=a.write, check_only=not a.write) != 0
        print(f"有台账的卡 {checked} 张，不一致 {bad} 张")
        return 0 if bad == 0 else 2
    if not a.card:
        ap.error("需要 --card 或 --all 或 --selftest")
    card = Path(a.card)
    if not card.is_absolute():
        card = ROOT / card
    return run(card, write=a.write, check_only=a.check)


if __name__ == "__main__":
    raise SystemExit(main())
