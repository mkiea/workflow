#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""tools/lit_status.py —— 文献精读状态视图（单一真相源 = 卡片头部「读取状态」行）

## 为什么要有这个

硬闸门：「没精读论文就不得下结论」。此前状态散在 47 张卡片头部 / 地图 / MEMORY，
没有机器可查的视图。本脚本扫 paper_cards/ 解析「读取状态」行，输出能否引用。

## 状态判定

- deep-read：卡片存在且「未读：无」（或无未读清单）
- partial：卡片存在且「未读：」列了具体节
- unknown：卡片存在但解析不到读取状态行（需人工补）
- no-card：只有全文没有卡片 = 未读

用法：  $PY tools/lit_status.py [关键词]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CARD_DIR = ROOT / "research" / "paper_cards"
FULL_DIR = ROOT / "research" / "fulltext"

STATUS_ROW = re.compile(
    r"(?:\|\s*\*{0,2}读取状态\*{0,2}\s*\|(.*?)\||>\s*\*{0,2}读取状态\*{0,2}[:：](.*?))\n", re.S
)


def _row_of(m: re.Match) -> str:
    return (m.group(1) or m.group(2) or "").strip()
UNREAD_RE = re.compile(r"未读[:：](.*?)(?:\n|$|\|)")


def classify(card: Path) -> tuple[str, str]:
    text = card.read_text(encoding="utf-8")
    m = STATUS_ROW.search(text[:6000])
    if not m:
        return "unknown", "解析不到「读取状态」行——须人工补"
    row = _row_of(m)
    u = UNREAD_RE.search(row)
    if "deep-read" in row:
        return "deep-read", ""
    if "partial" in row:
        return "partial", row[:90]
    if u:
        detail = u.group(1).strip()
        if detail.startswith("无"):
            return "deep-read", ""
        return "partial", f"未读：{detail[:80]}"
    if "已读" in row:
        return "deep-read", ""
    return "unknown", row[:80]


def main() -> int:
    kw = sys.argv[1] if len(sys.argv) > 1 else ""
    fulls = {p.name.replace(".txt", "") for p in FULL_DIR.glob("*.txt")}
    rows = []
    for card in sorted(CARD_DIR.glob("*.md")):
        if card.name.startswith("_"):
            continue
        st, note = classify(card)
        rows.append((card.name, st, note))
    # 有全文但没卡片的
    card_ids = " ".join(r[0] for r in rows)
    for f in sorted(fulls):
        if f not in card_ids and f + ".sections" not in card_ids:
            rows.append((f, "no-card", "有全文但无卡片 = 未读"))

    n_deep = sum(1 for _, s, _ in rows if s == "deep-read")
    n_part = sum(1 for _, s, _ in rows if s == "partial")
    n_unk = sum(1 for _, s, _ in rows if s == "unknown")
    n_noc = sum(1 for _, s, _ in rows if s == "no-card")
    icon = {"deep-read": "✅", "partial": "🟡", "unknown": "❓", "no-card": "⬜"}
    print(f"合计 {len(rows)}：deep-read {n_deep}｜partial {n_part}｜unknown {n_unk}｜no-card {n_noc}")
    print("─" * 72)
    for name, st, note in rows:
        if kw and kw not in name:
            continue
        line = f"{icon[st]} {name}"
        if note:
            line += f"  —— {note}"
        print(line)
    print("─" * 72)
    print("引用规则：✅ 可作结论依据｜🟡/❓ 仅可作线索、标注状态｜⬜ 不得引用（=未读）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
