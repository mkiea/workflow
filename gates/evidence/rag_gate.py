# -*- coding: utf-8 -*-
"""RAG 片段闸：检索到的 chunk 能不能支撑生成里的这句话。

为什么需要
----------
答案闸（answer_gate）管的是「论文卡片 → 结论」；RAG 走的是另一条路：
检索片段直接进上下文，模型更容易写出「看起来有出处」的句子。这个闸把
RAG 的输出卡住，但**不碰检索器**，也不引入向量库依赖。

用法
----
    python gates/cli.py rag --chunks chunks.jsonl --file draft.json
    python gates/cli.py rag --chunks chunks.jsonl --file draft.json --json
    python gates/cli.py rag --selftest

chunks.jsonl 每行一个片段：
    {"id":"c1","doc":"research/fulltext/x.txt","doc_sha":"db69fd...","span":[0,260],
     "text":"……","trust":"B","conditions":["同歌手"]}

draft.json:
    {"claims":[
      {"text":"FLAWS 有 713 个 paper-error 对","chunk":"c1",
       "quote":"automated benchmark consisting of 713 paper-error pairs",
       "numbers":["713"],"level":"evidence"},
      {"text":"这可能说明 LLM 审稿的上限不高","level":"lead"}
    ]}

evidence 四条硬检查：
  1. chunk 存在，且 trust 属于 A/B/C（D 只能当 lead）
  2. quote ≥30 字，逐字出现在 chunk.text 里；若给了 span，还必须落在 span 内
  3. numbers 都出现在它自己的 quote 里
  4. doc 本地存在，sha256 与 doc_sha 对得上（无本地快照不得引用）

level=lead：探索/假设/线索，不要求 chunk 和引用，渲染成 🟡 未核，不阻塞。

额外两条防过度解读：
  - 结论里出现的数字也必须在 quote 里（即使没填 numbers）。
  - claim 与 quote 的句向量相似度低于阈值（默认 0.35）时，默认**降为 🟡「结论支持未核」**，
    不混进证据；加 `--strict-support` 则直接拒。它只是提醒，不是 NLI 判定。

chunk 的 conditions 与 claim 的 scope 只做字面比较，超出时附 ⚠️ 提醒，不拦。

退出码：0 = 全部过闸（可渲染）；2 = 有 evidence 条目被拒。
"""
import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRUST_OK = {"A", "B", "C"}
SUPPORT_THRESHOLD = 0.35
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or ""))


def _norm_tex(s: str) -> str:
    """去掉 PDF 提取造成的重复百分号/LaTeX 转义，避免真引文被误拒。

    例：全文里是 `44.4%44.4\\%`，模型只抄 `44.4\\%`；去空白后仍不相等。
    这里只折叠**完全重复的百分数**（`44.4%44.4%` → `44.4%`），不做模糊匹配。
    """
    s = _norm(s)
    s = s.replace("\\%", "%").replace("\\_", "_").replace("\\&", "&")
    s = s.replace("\\{", "{").replace("\\}", "}")
    s = re.sub(r"(\d+(?:\.\d+)?%)\1+", r"\1", s)
    return s


def _support_score(claim: str, quote: str) -> float | None:
    """句向量相似度，只当提醒用；模型不可用返回 None。"""
    try:
        from card_audit import _vec
        a = _vec(claim, key=("rag-claim", claim))
        b = _vec(quote, key=("rag-quote", quote))
        if a is None or b is None:
            return None
        return float(a @ b)
    except Exception:                                   # noqa: BLE001
        return None


def _file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_chunks(path: Path) -> dict:
    chunks: dict[str, dict] = {}
    text = path.read_text(encoding="utf-8", errors="replace")
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
        except Exception as e:                          # noqa: BLE001
            raise ValueError(f"第 {i} 行不是 JSON：{e}") from e
        cid = str(c.get("id", "")).strip()
        if not cid:
            raise ValueError(f"第 {i} 行 chunk 没有 id")
        if cid in chunks:
            raise ValueError(f"chunk id 重复：{cid}")
        chunks[cid] = c
    return chunks


def verify_claim(c: dict, chunks: dict, root: Path = ROOT,
                 support_threshold: float = SUPPORT_THRESHOLD,
                 strict_support: bool = False) -> tuple[bool, str, dict]:
    level = str(c.get("level", "evidence")).lower()
    if level in ("lead", "hypothesis", "speculation", "clue"):
        if not str(c.get("text", "")).strip():
            return False, "线索条目没有 text", {}
        return True, "lead", {"level": "lead"}

    cid = str(c.get("chunk", "")).strip()
    if not cid:
        return False, "evidence 条目没有 chunk", {}
    ch = chunks.get(cid)
    if ch is None:
        return False, f"chunk 不存在：{cid}", {}
    trust = str(ch.get("trust", "")).strip().upper()
    if trust not in TRUST_OK:
        return False, f"chunk {cid} 信任级 {trust or '未标'}，不能当 evidence（D 只能 lead）", {}

    text = str(ch.get("text", ""))
    if not text.strip():
        return False, f"chunk {cid} 没有 text", {}
    qn = _norm_tex(c.get("quote", ""))
    if len(qn) < 30:
        return False, "引用太短（<30 字），不足以定位", {}
    if qn not in _norm_tex(text):
        return False, f"引用不在 chunk {cid} 的文本里（不是原文）", {}

    span = ch.get("span")
    if span is not None:
        try:
            s, e = int(span[0]), int(span[1])
        except Exception:                               # noqa: BLE001
            return False, f"chunk {cid} 的 span 不是 [start,end]", {}
        if not (0 <= s < e <= len(text)):
            return False, f"chunk {cid} 的 span 越界", {}
        if qn not in _norm_tex(text[s:e]):
            return False, f"引用不在 chunk {cid} 声明的 span 内", {}

    for n in c.get("numbers", []):
        if _norm(n) not in qn:
            return False, f"数字 {n} 不在它自己的引用里", {}
    # 即使模型没填 numbers，结论里出现的数字也必须在引用里。
    for n in re.findall(r"\d+(?:[.,]\d+)*%?", str(c.get("text", ""))):
        if _norm(n) not in qn:
            return False, f"结论里的数字 {n} 不在引用里", {}

    doc = str(ch.get("doc", "")).strip()
    if not doc:
        return False, f"chunk {cid} 没有 doc，无法核对来源", {}
    dp = Path(doc)
    if not dp.is_absolute():
        dp = root / dp
    if not dp.exists():
        return False, f"chunk 的 doc 不存在：{doc}（无本地快照不得引用）", {}
    exp = str(ch.get("doc_sha", "")).strip().lower()
    if len(exp) < 8:
        return False, f"chunk {cid} 的 doc_sha 缺失或太短", {}
    actual = _file_sha(dp)
    if not actual.startswith(exp):
        return False, f"chunk {cid} 的 doc_sha 与 {doc} 不符（内容已变，chunk 失效）", {}

    caveats = []
    conds = {_norm(x) for x in (ch.get("conditions") or [])}
    extra = [s for s in (c.get("scope") or []) if _norm(s) not in conds]
    if conds and extra:
        caveats.append(f"结论范围超出 chunk 条件：{extra}")
    meta = {"level": "evidence", "chunk": cid, "doc": doc,
            "sha": actual[:12], "trust": trust, "caveats": caveats}
    support = (_support_score(str(c.get("text", "")), str(c.get("quote", "")))
               if support_threshold >= 0 else None)
    if support is not None and support < support_threshold:
        msg = (f"结论与引用句向量相似度 {support:.2f} < {support_threshold:.2f}，"
               f"可能过度解读")
        if strict_support:
            return False, msg, {}
        caveats.append(msg)
        meta["support_warn"] = support
    return True, "ok", meta


def run(data: dict, chunks: dict, quiet: bool = False, as_json: bool = False,
        support_threshold: float = SUPPORT_THRESHOLD,
        strict_support: bool = False) -> int:
    claims = data.get("claims", [])
    if not claims:
        if not quiet:
            print("⛔ 没有 claims，拒绝渲染")
        return 2

    rendered, bad, results = [], [], []
    evidence_n = lead_n = warn_n = 0
    shas = []
    for i, c in enumerate(claims, 1):
        ok, note, meta = verify_claim(c, chunks, support_threshold=support_threshold,
                                      strict_support=strict_support)
        results.append({"index": i, "ok": ok, "note": note, "text": c.get("text", "")})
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
            warned = "support_warn" in meta
            if warned:
                warn_n += 1
            else:
                evidence_n += 1
                shas.append(meta["sha"])
            block = (
                f"### {i}. {c.get('text', '')}\n\n"
                f"> {c.get('quote', '').strip()}\n\n"
                f"— chunk {meta['chunk']}｜{Path(meta['doc']).name}｜"
                f"信任级 {meta['trust']}｜doc sha {meta['sha']}"
                + (f"｜🟡 结论支持未核（相似度 {meta['support_warn']:.2f}）"
                   if warned else "")
            )
            for cv in meta.get("caveats", []):
                label = "支持提醒" if warned else "范围提醒"
                block += f"\n\n> ⚠️ {label}：{cv}"
            rendered.append(block)

    if bad:
        if as_json:
            print(json.dumps({"ok": False, "errors": bad, "results": results},
                             ensure_ascii=False, indent=2))
        elif not quiet:
            print("⛔ 未过 RAG 片段闸，以下 evidence 条目不得写进结论：")
            for b in bad:
                print("  -", b)
        return 2

    receipt = hashlib.sha256(
        json.dumps(claims, ensure_ascii=False, sort_keys=True).encode("utf-8")
        + "".join(shas).encode("utf-8")
    ).hexdigest()[:16]
    if as_json:
        print(json.dumps({"ok": True, "evidence": evidence_n, "lead": lead_n,
                          "warn": warn_n, "receipt": receipt, "results": results},
                         ensure_ascii=False, indent=2))
    elif not quiet:
        print(f"✅ RAG 片段闸通过（{evidence_n} 条证据 / {lead_n} 条线索 / "
              f"{warn_n} 条待核）｜回执 {receipt}\n")
        print("\n\n".join(rendered))
    return 0


def _selftest() -> int:
    quote = ("In this work, we introduce Fault Localization Across Writing in Science "
             "(FLAWS), an automated benchmark consisting of 713 paper-error pairs "
             "designed to evaluate how effectively LLMs detect errors.")
    ok = 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        doc = tmp / "doc.txt"
        doc.write_text("Header line.\n" + quote + "\nTail.\n", encoding="utf-8")
        good_sha = _file_sha(doc)

        base = {"id": "c1", "doc": str(doc), "doc_sha": good_sha,
                "text": "Header line.\n" + quote + "\nTail.\n",
                "trust": "B", "conditions": []}
        chunks = {"c1": base}
        claim = {"text": "FLAWS 有 713 个 paper-error 对", "chunk": "c1",
                 "quote": quote, "numbers": ["713"]}

        ok += verify_claim(claim, chunks, support_threshold=-1.0)[0]
        ok += not verify_claim(dict(claim, quote="这句话在原文里根本不存在，" * 4),
                               chunks, support_threshold=-1.0)[0]
        ok += not verify_claim(dict(claim, numbers=["999"]), chunks,
                               support_threshold=-1.0)[0]
        ok += not verify_claim(dict(claim, text="FLAWS 有 999 个 paper-error 对",
                                    numbers=[]), chunks,
                               support_threshold=-1.0)[0]
        ok += not verify_claim(claim, {"c1": dict(base, trust="D")},
                               support_threshold=-1.0)[0]
        ok += not verify_claim(claim, {"c1": dict(base, doc_sha="0" * 64)},
                               support_threshold=-1.0)[0]
        ok += not verify_claim(claim, {"c1": dict(base, span=[0, 10])},
                               support_threshold=-1.0)[0]
        ok += verify_claim({"text": "这可能说明 LLM 审稿的上限不高", "level": "lead"},
                           chunks, support_threshold=-1.0)[0]

        # PDF 提取重复：全文是 44.4%44.4\%，引文只抄 44.4\%，应放行
        pdf_quote = "trajectory accuracy averages only 44.4\\%"
        pdf_chunk = {"id": "c2", "doc": str(doc), "doc_sha": good_sha,
                     "text": "Results: trajectory accuracy averages only 44.4%44.4\\%.",
                     "trust": "B", "conditions": []}
        ok += verify_claim({"text": "轨迹准确率只有 44.4%", "chunk": "c2",
                            "quote": pdf_quote, "numbers": ["44.4%"]},
                           {"c2": pdf_chunk}, support_threshold=-1.0)[0]

        # 从 JSONL 读回也要一致
        cpath = tmp / "chunks.jsonl"
        cpath.write_text(json.dumps(base, ensure_ascii=False) + "\n", encoding="utf-8")
        ok += run({"claims": [claim]}, load_chunks(cpath), quiet=True,
                  support_threshold=-1.0) == 0

    print(f"{ok}/10 通过")
    return 0 if ok == 10 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks")
    ap.add_argument("--file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--support-threshold", type=float, default=SUPPORT_THRESHOLD)
    ap.add_argument("--strict-support", action="store_true")
    ap.add_argument("--entail", action="store_true",
                    help="再过一层本地模型蕴含审计（慢，warning 层）")
    ap.add_argument("--strict-entail", action="store_true",
                    help="蕴含审计 NOT_ENTAILED 直接拒")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.chunks or not a.file:
        ap.error("需要 --chunks chunks.jsonl 与 --file draft.json，或 --selftest")

    cp = Path(a.chunks)
    if not cp.is_absolute():
        cp = ROOT / cp
    fp = Path(a.file)
    if not fp.is_absolute():
        fp = ROOT / fp
    try:
        chunks = load_chunks(cp)
    except Exception as e:                              # noqa: BLE001
        print(f"⛔ 读不了 chunks：{e}")
        return 2
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as e:                              # noqa: BLE001
        print(f"⛔ 读不了 draft：{e}")
        return 2
    rc = run(data, chunks, as_json=a.json,
             support_threshold=a.support_threshold,
             strict_support=a.strict_support)
    if rc != 0:
        return rc
    if a.entail:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from entail_gate import evaluate
        return evaluate(data, chunks, strict=a.strict_entail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
