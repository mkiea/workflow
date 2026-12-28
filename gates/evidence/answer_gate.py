# -*- coding: utf-8 -*-
"""答案闸：结论里的每一句外部引用，必须来自已鉴定的精读凭证。

为什么需要
----------
`ready` 只能拦「拿卡片去 check」这一条路；模型仍可以直接读全文、手写一段
看起来有引用的话。这个闸把**输出**卡住：答案先写成 claims JSON，由本脚本
逐条核对「卡片有凭证 → 引用确实在凭证里 → 数字在引用里」，全部通过才渲染
成可给用户看的 Markdown。没过闸就只打印拒绝原因，不渲染正文。

用法
----
    python gates/cli.py answer --file draft.json
    python gates/cli.py answer --file draft.json --entail   # 再过语义蕴含审计

draft.json:
    {"claims": [
      {"text": "FLAWS 有 713 个 paper-error 对",
       "card": "research/paper_cards/AUD-2511.21843.md",
       "quote": "automated benchmark consisting of 713 paper-error pairs",
       "numbers": ["713"], "level": "evidence"},
      {"text": "这可能说明 LLM 审稿的上限不高", "level": "lead"}
    ]}

两档：
- `level: evidence`（默认）：硬校验，必须有卡片凭证 + 逐字引用 + 数字在引用里。
- `level: lead`：探索/假设/线索，不要求凭证，渲染成「🟡 未核」，不阻塞思考。

立场（`stance`，默认 `supports`，仅对 evidence 有意义）：
    supports 支持 / refutes 反驳 / partial 部分支持 / conditional 条件成立 /
    insufficient 证据不足 / mixed 相互冲突
反驳、证据不足、相互冲突的条目会单独警示，不得当支持使用；未知取值直接拒。

退出码：0 = 全部过闸（可渲染）；2 = 有 evidence 条目被拒（不得当结论）。
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from readiness import check as readiness_check          # noqa: E402
from deep_read import attest_path                       # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

STANCES = {"supports": "支持", "refutes": "反驳", "partial": "部分支持",
           "conditional": "条件成立", "insufficient": "证据不足",
           "mixed": "相互冲突"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _attested_quotes(att: dict) -> list[str]:
    qs = [s.get("quote", "") for s in att.get("sections", [])]
    qs += [c.get("quote", "") for c in att.get("claims", [])]
    qs += [f.get("quote", "") for f in att.get("theory", {}).get("falsifiers", [])]
    qs += [t.get("quote", "") for t in att.get("tables", [])]
    return [_norm(q) for q in qs if _norm(q)]


def verify_claim(c: dict) -> tuple[bool, str, dict]:
    stance = str(c.get("stance", "supports")).lower()
    if stance not in STANCES:
        return False, "未知 stance：%s（可选：%s）" % (stance, "/".join(STANCES)), {}
    level = str(c.get("level", "evidence")).lower()
    if level in ("lead", "hypothesis", "speculation", "clue"):
        if not str(c.get("text", "")).strip():
            return False, "线索条目没有 text", {}
        return True, "lead", {"level": "lead", "sha": "", "stance": stance}
    card = Path(str(c.get("card", "")))
    if not card.is_absolute():
        card = ROOT / card
    if not card.exists():
        return False, f"卡片不存在：{c.get('card')}", {}
    rd = readiness_check(card)
    if not rd["ready"]:
        return False, f"卡片未过精读准入：{rd['note']}", {}
    ap = attest_path(card)
    if not ap.exists():
        return False, "卡片没有精读凭证", {}
    try:
        att = json.loads(ap.read_text(encoding="utf-8"))
    except Exception as e:                              # noqa: BLE001
        return False, f"凭证 JSON 坏了：{e}", {}
    qn = _norm(c.get("quote", ""))
    if len(qn) < 30:
        return False, "引用太短（<30 字），不足以定位", {}
    pq = Path(att.get("fulltext", ""))
    if not pq.is_absolute():
        pq = ROOT / pq
    if not pq.exists():
        return False, "凭证指向的全文不存在", {}
    text = _norm(pq.read_text(encoding="utf-8", errors="ignore"))
    if qn not in text:
        return False, "引用在全文里找不到（不是原文）", {}
    if not any(qn in aq for aq in _attested_quotes(att)):
        return False, "引用不在该卡的精读凭证里（不能绕过精读临时摘句）", {}
    for n in c.get("numbers", []):
        if _norm(str(n)) not in qn:
            return False, f"数字 {n} 不在它自己的引用里", {}
    return True, "ok", {"card": str(card), "sha": (att.get("fulltext_sha256") or "")[:12],
                        "caveats": att.get("caveats", []), "stance": stance}


def run(data: dict, quiet: bool = False) -> int:
    claims = data.get("claims", [])
    if not claims:
        if not quiet:
            print("⛔ 没有 claims，拒绝渲染")
        return 2
    rendered, bad, shas = [], [], []
    evidence_n = lead_n = 0
    stance_n = {k: 0 for k in STANCES}
    for i, c in enumerate(claims, 1):
        ok, note, meta = verify_claim(c)
        if not ok:
            bad.append(f"#{i} {note}")
            continue
        if meta.get("level") == "lead":
            lead_n += 1
            rendered.append(
                f"### {i}. {c.get('text', '')}\n\n"
                f"> 🟡 线索/推测，未核：不作为结论依据"
            )
        else:
            evidence_n += 1
            shas.append(meta["sha"])
            stance = meta.get("stance", "supports")
            stance_n[stance] += 1
            display = c.get('quote', '').strip()
            block = (
                f"### {i}. {c.get('text', '')}\n\n"
                f"> {display}\n\n"
                f"— {Path(c['card']).name}｜凭证 sha {meta['sha']}"
                f"｜立场 {STANCES[stance]}"
            )
            if stance == "refutes":
                block += ("\n\n> ⚠️ 这条证据与结论方向相反：不得当支持使用；"
                          "结论要改写或撤回。")
            elif stance == "insufficient":
                block += "\n\n> ⚠️ 证据不足：只能写「未核/存疑」，不得写「可信」。"
            elif stance == "mixed":
                block += ("\n\n> ⚠️ 引用之间相互冲突：拆成两条各记立场，"
                          "别合并成一句结论。")
            for cv in meta.get("caveats", []):
                block += f"\n\n> ⚠️ 口径提醒：{cv}"
            rendered.append(block)
    if bad:
        if not quiet:
            print("⛔ 未过答案闸，以下 evidence 条目不得写进结论：")
            for b in bad:
                print("  -", b)
        return 2
    receipt = hashlib.sha256(
        json.dumps(claims, ensure_ascii=False, sort_keys=True).encode("utf-8")
        + "".join(shas).encode("utf-8")
    ).hexdigest()[:16]
    if not quiet:
        tally = "／".join("%s %d" % (STANCES[k], v)
                         for k, v in stance_n.items() if v)
        print(f"✅ 答案闸通过（{evidence_n} 条证据 / {lead_n} 条线索"
              + (f"｜立场 {tally}" if tally else "") + f"）｜回执 {receipt}\n")
        print("\n\n".join(rendered))
    return 0


def _selftest() -> int:
    card = ROOT / "research" / "paper_cards" / "AUD-2511.21843.md"
    if not card.exists():
        print("0/6 通过（缺少自检卡）")
        return 1
    att = json.loads(attest_path(card).read_text(encoding="utf-8"))
    real = att["sections"][0]["quote"]
    ok = 0
    ok += run({"claims": [{"text": "真实引用", "card": str(card), "quote": real, "numbers": []}]},
              quiet=True) == 0
    ok += run({"claims": [{"text": "假引用", "card": str(card),
                           "quote": "这句话在原文里根本不存在，纯属模型编造，不应通过答案闸。" * 2,
                           "numbers": []}]}, quiet=True) == 2
    ok += run({"claims": [{"text": "无凭证卡", "card": "research/paper_cards/A5-2607.28818.md",
                           "quote": real, "numbers": []}]}, quiet=True) == 2
    # 探索级不锁：没有凭证、没有引用，也应该放行并标成未核。
    ok += run({"claims": [{"text": "这可能说明 LLM 审稿的上限不高", "level": "lead"}]},
              quiet=True) == 0
    # 立场：refutes 要进 meta（渲染时按「反驳」警示），未知取值直接拒。
    okv, _, meta = verify_claim({"text": "立场进 meta", "card": str(card),
                                 "quote": real, "numbers": [], "stance": "refutes"})
    ok += bool(okv and meta.get("stance") == "refutes")
    ok += run({"claims": [{"text": "未知立场", "card": str(card), "quote": real,
                           "numbers": [], "stance": "maybe"}]}, quiet=True) == 2
    print(f"{ok}/6 通过")
    return 0 if ok == 6 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--entail", action="store_true",
                    help="再过一层本地模型蕴含审计（慢，warning 层）")
    ap.add_argument("--strict-entail", action="store_true",
                    help="蕴含审计 NOT_ENTAILED 直接拒")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.file:
        ap.error("需要 --file draft.json 或 --selftest")
    p = Path(a.file)
    if not p.is_absolute():
        p = ROOT / p
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:                              # noqa: BLE001
        print(f"⛔ 读不了 draft：{e}")
        return 2
    rc = run(data)
    if rc != 0:
        return rc
    if a.entail:
        from entail_gate import evaluate
        return evaluate(data, strict=a.strict_entail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
