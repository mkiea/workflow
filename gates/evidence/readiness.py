#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""精读准入闸：只有 deep-read 卡片才可作结论依据。

单一真相源仍是卡片头部的「读取状态」行（status.py）。本层只做一件事：
把「未精读」变成**硬拒绝**，防止 AUTO/❓ 卡的摘要被当成证据引用。

放行：deep-read **且** 精读凭证通过（默认拒绝，不看卡片自己写没写 required）
拒绝：partial / unknown / no-card（可作线索，但不得作结论）

用法：
    python gates/cli.py ready research/paper_cards/M3-2610.00833.md
    python gates/cli.py ready --all
返回：全部放行 0；有拒绝 1；输入文件不存在 2（输入错误，不算规则拒绝）。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from status import classify                     # noqa: E402
from deep_read import verify as deep_verify     # noqa: E402

ICON = {"deep-read": "✅", "partial": "🟡", "unknown": "❓", "no-card": "⬜"}


def check(card_path) -> dict:
    card = Path(card_path)
    if not card.exists():
        return {"card": str(card), "status": "no-card", "ready": False,
                "note": "卡片不存在 = 未读"}
    st, note = classify(card)
    # 默认拒绝：只写 deep-read 不算证据，必须有可机核的精读凭证。
    # 不再看卡片有没有写「精读凭证：required」——那句话本身也是模型写的，
    # 拿它当开关等于让模型自己决定要不要被检查。
    if st == "deep-read":
        r = deep_verify(card)
        if not r["ok"]:
            return {"card": str(card), "status": "partial", "ready": False,
                    "note": "无有效精读凭证（deep-read 只是声明，不算证据）："
                            + "；".join(r["reasons"][:3])}
        note = (note + " | 凭证通过") if note else "凭证通过"
    return {"card": str(card), "status": st, "ready": st == "deep-read",
            "note": note}


def _selftest() -> int:
    """默认拒绝：无凭证的 deep-read 必拒；有凭证的必放行。"""
    ok = 0
    root = Path(__file__).resolve().parents[2]
    ok += check(root / "research" / "paper_cards" / "A1-2604.16027.md")["ready"] is True
    tmp = Path(tempfile.mkdtemp())
    bare = tmp / "AUD-9999.99999.md"
    bare.write_text("> **读取状态**：deep-read（自述已读，但没有凭证）\n", encoding="utf-8")
    r = check(bare)
    ok += r["ready"] is False and "无有效精读凭证" in r["note"]
    print(f"{ok}/2 通过")
    return 0 if ok == 2 else 1


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--selftest":
        return _selftest()
    if args[0] == "--all":
        root = Path(__file__).resolve().parents[2] / "research" / "paper_cards"
        paths = [p for p in sorted(root.glob("*.md")) if not p.name.startswith("_")]
    else:
        paths = [Path(a) for a in args]
    missing = [p for p in paths if not p.is_file()]
    if missing:
        for p in missing:
            print(f"⛔ 输入不存在：{p}")
        return 2
    bad = 0
    for p in paths:
        r = check(p)
        bad += not r["ready"]
        print(f'{ICON.get(r["status"], "?")} {r["card"]}  —— {r["note"] or r["status"]}')
    print(f'\n准入 {"全部放行" if not bad else f"{bad} 张未过（不得作结论依据）"}')
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
