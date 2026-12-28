# -*- coding: utf-8 -*-
"""模型闸门 —— 换模型/上新技术之前，先过这六道。

## 为什么要它（用户 2026-11-23 12:29）

> 「先试试或者下载下来**要看完整文档**，这个也要写个闸门，不然你又跟无头苍蝇似的」

今天（11-22）的实况：为了「让声音有情绪」，我先做了 9 个分支（α 插值、CosyVoice2 指令、
VoiceDesign、WORLD 弯折、PSOLA、mixed6、纯风格检查点、任务向量、后处理曲线），
**全部同一个结局**。根因不是运气：本机那个模型的输入里**根本没有情绪通道**，
而我没先查这个前提（犯错墙 W-2026-11-22-11）。

更糟的是第二层：社区说「v4 有 emo_ref」，我没读代码就当真，白等一轮才发现
`TTS.py` / `webui.py` / `api_v2.py` 里零命中，README 那行还被划掉了。

⇒ 这个闸门就干两件事：
   1. **文档闸**：必须先有**完整文档**在本地（自动核验字符数与关键章节，不接受"我看过了"）；
   2. **六道检查**：每道都要**可复现的证据**（文件+行号 / URL+字节数 / 实测数字），
      `unknown` 一律不许放行——「听说有」不算证据。

## 六道

| 闸 | 问什么 | 什么算证据 |
|---|---|---|
| D 文档 | 完整文档在本地吗？ | 文件路径 + 字符数 + 四个章节能在正文里搜到 |
| G1 通道 | 目标能力（情绪/风格）有**独立输入通道**吗？ | 代码里 `文件:行号` + 原文 quote |
| G2 权重 | 拿得到吗？ | 直链 + 实测 HTTP 状态 + 字节数 |
| G3 算力 | 本机（8 GB）跑得动吗？ | 官方声明 或 我们的实测显存 |
| G4 音色 | 能保住目标音色吗？ | 实测数字（MCD/F1 相对），或明确"待实测" |
| G5 复用 | 现有数据/桥能复用吗？ | 具体说明哪条管线要改 |

## 放行规则（分两级，否则 G3/G4 永远"装了才知道"，会死锁）

    --stage install（默认）：D + G1_通道 + G2_权重 必须 pass/waived
        ⇒ 允许「下载权重 / 装环境 / 跑第一条样本」
    --stage train：G1..G5 全部 pass/waived
        ⇒ 允许「迁移数据 / 开训 / 接进产品」

    任一 unknown  ⇒ 拒绝，并打印"下一步只许做什么"
    任一 fail     ⇒ 判死，写进 决策日志，不许再试

⚠️ `waived` 只能由**用户**给，且必须写理由；脚本拒绝自己把 unknown 改成 waived。

## 用法

    python gates/model_gate.py status
    python gates/model_gate.py check --model IndexTTS2
    python gates/model_gate.py doc --model IndexTTS2          # 现场核验文档完整性
    python gates/model_gate.py selftest
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "gates" / "model_ledger.json"

GATES = ["L_许可", "G1_通道", "G2_权重", "G3_算力", "G4_音色", "G5_复用"]
STATES = ("pass", "fail", "unknown", "waived")

# 文档四章：每个都要能在正文里搜到关键词，否则算"没读到"
SECTIONS = {
    "安装": r"pip install|conda |requirements|安装|Installation",
    "推理接口": r"infer\(|emo_audio_prompt|API|api|用法|Usage",
    "显存/资源": r"VRAM|显存|GPU memory|GB|GiB",
    "许可": r"license|License|许可|Apache|MIT|CC BY|AGPL",
}
MIN_DOC_CHARS = 15000


def load_ledger() -> dict:
    if not LEDGER.exists():
        return {"_readme": [], "models": {}}
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def save_ledger(d: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def check_docs(model: dict) -> tuple[bool, list[str]]:
    """现场核验：文件在、够长、四章都能搜到。返回 (是否通过, 报告行)。"""
    lines: list[str] = []
    files = [Path(f) if Path(f).is_absolute() else ROOT / f for f in model.get("docs", {}).get("files", [])]
    files = [f for f in files if f.exists()]
    if not files:
        return False, ["  🔴 本地没有文档文件（docs.files 为空或都不存在）"]

    text = ""
    total = 0
    for f in files:
        t = f.read_text(encoding="utf-8", errors="ignore")
        total += len(t)
        text += "\n" + t
        lines.append(f"  文件 {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}: {len(t)} 字符")

    ok = True
    if total < MIN_DOC_CHARS:
        ok = False
        lines.append(f"  🔴 合计 {total} 字符 < 下限 {MIN_DOC_CHARS}（太短，多半不是完整文档）")
    else:
        lines.append(f"  合计 {total} 字符 ≥ {MIN_DOC_CHARS} ✅")

    for name, pat in SECTIONS.items():
        hit = re.search(pat, text)
        if hit:
            lines.append(f"  章节「{name}」✅ 命中 `{hit.group(0)[:24]}`")
        else:
            ok = False
            lines.append(f"  章节「{name}」🔴 搜不到（说明这份文档不完整，或根本没读）")
    return ok, lines


def check_model(model: dict, stage: str = "install") -> tuple[str, list[str]]:
    """返回 (verdict, 报告行)。verdict ∈ pass / fail / blocked。

    stage="install" 只查 L + G1 + G2（装环境前的闸）；
    stage="train"   查全部（开训前的闸）。

    🔴 顺序很重要：**先看有没有 fail**（判死不需要完整文档，代码级证据就够），
       否则会出现「明明 G1 零命中，却因为文档不全报 blocked」这种误导。
    """
    need = ["L_许可", "G1_通道", "G2_权重"] if stage == "install" else list(GATES)
    out: list[str] = []
    hard_fail, blocked, waived = [], [], []
    out.append(f"【G1–G5｜stage={stage}，本次需要 {' + '.join(need)}】")
    for g in GATES:
        rec = (model.get("gates") or {}).get(g) or {}
        st = rec.get("state", "unknown")
        ev = (rec.get("evidence") or "").strip()
        if st not in STATES:
            st = "unknown"
        mark = {"pass": "✅", "fail": "🔴", "unknown": "❔", "waived": "⚪"}[st]
        need_mark = "" if g in need else "（本级不需要）"
        out.append(f"  {mark} {g}: {st}{need_mark}" + (f" — {ev}" if ev else "（无证据）"))
        # 🔴 fail 是**绝对**的：任何一道判死，不管本级需不需要，都不许放行
        #    （否则 CosyVoice2 在 install 级会显示成「blocked」，看着像"补证据就能行"）
        if st == "fail":
            hard_fail.append(g)
            continue
        if g not in need:
            continue
        if st == "unknown":
            blocked.append(g)
        elif st == "waived":
            waived.append(g)

    out.append("")
    if hard_fail:
        out.append(f"判词：🔴 判死 —— {', '.join(hard_fail)} 不过。写进决策日志，不许再试。")
        return "fail", out

    doc_ok, doc_lines = check_docs(model)
    out.append("【D 文档闸】" + ("通过" if doc_ok else "不通过"))
    out += doc_lines
    out.append("")

    if blocked:
        out.append(f"判词：🔴 拒绝 —— {', '.join(blocked)} 还是 unknown。")
        if not doc_ok:
            out.append("      另外文档闸也没过：完整文档没在本地，或四章搜不到。")
        out.append("      下一步只许做：补这几道的证据（代码行号 / 直链+字节数 / 实测数字）。")
        out.append("      不许跳到「装环境试试看」——那正是无头苍蝇的走法。")
        return "blocked", out
    if not doc_ok:
        out.append("判词：🔴 拒绝 —— **文档闸没过**。下一步只许做一件事：把完整文档下到本地。")
        out.append("      （不接受「我看过了」「grep 过了」；要文件在盘上、四章搜得到。）")
        return "blocked", out
    if waived:
        out.append(f"（注：{', '.join(waived)} 是用户豁免，理由见台账 notes）")
    if stage == "install":
        out.append("判词：✅ 放行（install）—— 允许下载权重 / 装环境 / 跑第一条样本。")
        out.append("      跑完必须回来补 G3 算力 与 G4 音色的实测数字，才能过 train 级。")
    else:
        out.append("判词：✅ 放行（train）—— 六道全过，允许迁移数据 / 开训 / 接进产品。")
    return "pass", out


def cmd_status(d: dict) -> int:
    models = d.get("models") or {}
    if not models:
        print("台账是空的。")
        return 0
    print(f"{'模型':<26}{'许可':<7}{'通道':<7}{'权重':<7}{'算力':<7}{'音色':<7}{'复用':<7}{'install':<9}{'train'}")
    print("-" * 93)
    for name, m in models.items():
        gs = (m.get("gates") or {})
        cells = []
        for g in GATES:
            st = (gs.get(g) or {}).get("state", "unknown")
            cells.append({"pass": "✅", "fail": "🔴", "unknown": "❔", "waived": "⚪"}.get(st, "?"))
        vi = check_model(m, "install")[0]
        vt = check_model(m, "train")[0]
        print(f"{name:<26}" + "".join(f"{c:<7}" for c in cells) + f"{vi:<9}{vt}")
    print("\n判词来源：`check --model <名> [--stage install|train]`；台账：gates/model_ledger.json")
    return 0


def cmd_check(d: dict, name: str, stage: str = "install") -> int:
    m = (d.get("models") or {}).get(name)
    if not m:
        print(f"台账里没有 `{name}`。先加条目（gates 全 unknown），再补证据。")
        return 2
    print(f"=== {name} ===")
    if m.get("what"):
        print(f"是什么：{m['what']}")
    print()
    verdict, lines = check_model(m, stage)
    print("\n".join(lines))
    return 0 if verdict == "pass" else 1


def cmd_doc(d: dict, name: str) -> int:
    m = (d.get("models") or {}).get(name)
    if not m:
        print(f"台账里没有 `{name}`。")
        return 2
    ok, lines = check_docs(m)
    print(f"=== {name} 文档核验（{len(m.get('docs', {}).get('files', []))} 个文件）===")
    print("\n".join(lines))
    print("\n通过" if ok else "\n不通过")
    return 0 if ok else 1


def selftest() -> int:
    """四种材料：全 pass / install 可过但 train 不可过 / 缺一道 / 有致命。"""
    fake_gates = {g: {"state": "pass", "evidence": "selftest"} for g in GATES}
    fake = {
        "T_全通过": fake_gates,
        "T_只差音色": {**fake_gates, "G4_音色": {"state": "unknown", "evidence": ""}},
        "T_缺通道": {**fake_gates, "G1_通道": {"state": "unknown", "evidence": ""}},
        "T_有致命": {**fake_gates, "G1_通道": {"state": "fail", "evidence": "代码零命中"}},
    }
    empty = {k: {"docs": {"files": []}, "gates": v} for k, v in fake.items()}

    tmp = ROOT / "_tmp" / "_gate_selftest_doc.txt"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    body = ("pip install x\n" * 400) + ("infer(emo_audio_prompt=...)\n" * 400) + \
           ("VRAM 8 GB\n" * 400) + ("License: Apache-2.0\n" * 400)
    tmp.write_text(body, encoding="utf-8")
    full = json.loads(json.dumps(empty))
    for v in full.values():
        v["docs"] = {"files": [str(tmp)]}

    r = {}
    for k in fake:
        r[(k, "install")] = check_model(full[k], "install")[0]
        r[(k, "train")] = check_model(full[k], "train")[0]
    # 文档缺失时：判死的仍然判死（fail），其余一律 blocked。
    # 🔴 这两个不是一回事，混成一个断言就是「自检本身没分辨力」。
    doc_block = all(
        check_model(v, "install")[0] == ("fail" if k == "T_有致命" else "blocked")
        for k, v in empty.items()
    )

    try:
        tmp.unlink()
    except OSError:
        pass

    checks = [
        ("文档缺失 ⇒ 一律被拦（不管 gates 多漂亮）", doc_block),
        ("全 pass ⇒ install 过", r[("T_全通过", "install")] == "pass"),
        ("全 pass ⇒ train 过", r[("T_全通过", "train")] == "pass"),
        ("只差音色 ⇒ install 过、train 拦", r[("T_只差音色", "install")] == "pass"
         and r[("T_只差音色", "train")] == "blocked"),
        ("缺通道 ⇒ install 就拦", r[("T_缺通道", "install")] == "blocked"),
        ("有致命 ⇒ 判 fail（不是 blocked）", r[("T_有致命", "install")] == "fail"),
    ]
    ok = True
    for name, good in checks:
        print(f"{'✅' if good else '🔴'} {name}")
        ok = ok and good
    print("（六种材料；任一不过，闸门本身不可信）")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "check", "doc", "selftest"])
    ap.add_argument("--model", default="")
    ap.add_argument("--stage", default="install", choices=["install", "train"])
    a = ap.parse_args()

    if a.cmd == "selftest":
        return selftest()
    d = load_ledger()
    if a.cmd == "status":
        return cmd_status(d)
    if not a.model:
        print("要 --model <名字>")
        return 2
    if a.cmd == "check":
        return cmd_check(d, a.model, a.stage)
    return cmd_doc(d, a.model)


if __name__ == "__main__":
    raise SystemExit(main())
