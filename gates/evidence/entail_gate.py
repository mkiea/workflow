# -*- coding: utf-8 -*-
"""语义蕴含审计：专门抓“引文是真的，但结论被放大/因果化”的盲区。

为什么单独一层
--------------
`rag` 只证明 quote 是原文；句向量相似度能抓明显跑题，但抓不到
“一个 OLMo checkpoint → 后训练导致人格坍缩”这种**范围/因果越界**。
这一层用本地 Qwen2.5-3B 做严格裁判，只输出三档：
ENTAILED / PARTIAL / NOT_ENTAILED，并标 scope_overreach / causal_overreach。

它不是硬闸：默认 NOT_ENTAILED 返回 3（不足），`--strict` 才返回 2（拒）。
因为 NLI 本身只有 ~62%，不能拿它单独卡死结论。

两阶段复核：第一阶段判 PARTIAL 的，再问一次“是否只是忠实翻译/复述”；确认则升为
ENTAILED，避免把中英直译误标成范围越界。Q2/Q3a 这类真越界不会被升级。

用法
----
    python gates/cli.py entail --chunks chunks.jsonl --file draft.json
    python gates/cli.py entail --chunks ... --file ... --strict
    python gates/cli.py entail --selftest

    # 也可挂在 rag 后面：
    python gates/cli.py rag --chunks ... --file ... --entail
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = ROOT / "models" / "Qwen2.5-3B-Instruct"
FALLBACK = ROOT / "models" / "Qwen2.5-0.5B-Instruct"
LABELS = {"ENTAILED", "PARTIAL", "NOT_ENTAILED", "UNKNOWN"}


def _label(raw: str) -> str:
    s = str(raw).upper().replace(" ", "_")
    if "|" in s:
        parts = set(s.split("|"))
        if "PARTIAL" in parts:
            return "PARTIAL"
        if "NOT_ENTAILED" in parts:
            return "NOT_ENTAILED"
        if "ENTAILED" in parts:
            return "ENTAILED"
    if s == "NOTENTAILED":
        return "NOT_ENTAILED"
    return s if s in LABELS else "UNKNOWN"


def _load_model(path: Path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    torch.set_num_threads(max(1, os.cpu_count() or 4))
    for p in (path, FALLBACK):
        try:
            print(f"loading {p.name} ...", flush=True)
            tok = AutoTokenizer.from_pretrained(str(p))
            model = AutoModelForCausalLM.from_pretrained(
                str(p), dtype=torch.float32, low_cpu_mem_usage=True)
            model.eval()
            return tok, model, p.name
        except Exception as e:                       # noqa: BLE001
            print(f"load failed: {e}", flush=True)
    raise SystemExit("没有可用本地模型")


def _clean_quote(s: str) -> str:
    """只清理 PDF 提取噪声，不改语义：重复百分数、LaTeX 转义。"""
    s = re.sub(r"(\d+(?:\.\d+)?%)\1+", r"\1", s)
    s = s.replace("\\%", "%").replace("\\pm", "±").replace("\\times", "×")
    return s


def _prompt(claim: str, quote: str) -> str:
    quote = _clean_quote(quote)
    return (
        "You are a strict entailment auditor. Decide whether the QUOTE supports the CLAIM "
        "as stated, not whether the claim is plausible.\n\n"
        "Check three failure modes:\n"
        "1. Scope: does the CLAIM apply to more models/datasets/conditions than the QUOTE?\n"
        "2. Causality: does the CLAIM assert cause/necessity while the QUOTE only reports "
        "an association, a single case, or a possibility?\n"
        "3. Quantifiers: does the CLAIM use all/always/necessarily/会导致 when the QUOTE "
        "only shows one example?\n\n"
        "Labels:\n"
        "- ENTAILED: the quote supports the claim as stated.\n"
        "- PARTIAL: the quote supports only part of the claim.\n"
        "- NOT_ENTAILED: the claim is stronger, broader, or causal beyond the quote.\n\n"
        "A faithful translation or paraphrase that keeps the quote's scope is ENTAILED; "
        "being shorter is not a reason for PARTIAL. Only use PARTIAL when the quote "
        "supports only part of a multi-part claim, or the claim adds a condition/entity "
        "not in the quote.\n\n"
        f"QUOTE:\n{quote}\n\nCLAIM:\n{claim}\n\n"
        "In reason, name the specific model/condition in the quote that the claim "
        "overgeneralizes. Do not copy the placeholder.\n"
        'Return JSON only, no markdown:\n'
        '{"label":"ENTAILED|PARTIAL|NOT_ENTAILED",'
        '"scope_overreach":true/false,"causal_overreach":true/false,'
        '"reason":"<one specific sentence>"}'
    )


def _parse(ans: str) -> dict:
    m = re.search(r"\{.*\}", ans, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            label = _label(d.get("label", ""))
            if label != "UNKNOWN":
                return {
                    "label": label,
                    "scope_overreach": bool(d.get("scope_overreach", False)),
                    "causal_overreach": bool(d.get("causal_overreach", False)),
                    "reason": str(d.get("reason", "")).strip(),
                }
        except Exception:                            # noqa: BLE001
            pass
    # 输出被截断时，JSON 不完整；至少把 label/flags 抠出来，别把 NOT_ENTAILED 误判成 UNKNOWN。
    lm = re.search(r'"label"\s*:\s*"([^"]+)"', ans, re.I)
    if lm:
        label = _label(lm.group(1))
        if label != "UNKNOWN":
            sm = re.search(r'"scope_overreach"\s*:\s*(true|false)', ans, re.I)
            cm = re.search(r'"causal_overreach"\s*:\s*(true|false)', ans, re.I)
            rm = re.search(r'"reason"\s*:\s*"(.*)', ans, re.S)
            reason = rm.group(1).strip().rstrip('"}').replace("\\n", " ")[:200] if rm else ""
            return {"label": label,
                    "scope_overreach": bool(sm and sm.group(1).lower() == "true"),
                    "causal_overreach": bool(cm and cm.group(1).lower() == "true"),
                    "reason": reason}
    return {"label": "UNKNOWN", "scope_overreach": False,
            "causal_overreach": False, "reason": ans.strip()[:160]}


def _judge(tok, model, claim: str, quote: str, max_new_tokens: int = 160) -> dict:
    import torch
    msgs = [
        {"role": "system",
         "content": "你是严格的自然语言推理裁判，只根据 quote 判断 claim，不用外部知识。"},
        {"role": "user", "content": _prompt(claim, quote)},
    ]
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    inputs = tok([text], return_tensors="pt")
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
    return _parse(tok.decode(out[0][inputs["input_ids"].shape[1]:],
                             skip_special_tokens=True))


def _parse_faithful(ans: str) -> tuple[bool | None, str]:
    m = re.search(r"\{.*\}", ans, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if "faithful" in d:
                return bool(d["faithful"]), str(d.get("reason", "")).strip()
        except Exception:                            # noqa: BLE001
            pass
    if re.search(r'"faithful"\s*:\s*true', ans, re.I):
        return True, ""
    if re.search(r'"faithful"\s*:\s*false', ans, re.I):
        return False, ""
    return None, ans.strip()[:120]


def _recheck_partial(tok, model, claim: str, quote: str,
                     max_new_tokens: int = 120) -> tuple[bool | None, str]:
    """PARTIAL 二次复核：只判断是不是忠实翻译/复述，不重新判范围。"""
    import torch
    prompt = (
        "A previous judge marked this pair as PARTIAL. Your job is narrower: decide "
        "whether the CLAIM is merely a faithful translation or direct paraphrase of "
        "the QUOTE, without adding models, conditions, numbers, or causal claims.\n\n"
        f"QUOTE:\n{_clean_quote(quote)}\n\nCLAIM:\n{claim}\n\n"
        "A shorter claim is still faithful if it says the same thing. "
        'Return JSON only: {"faithful":true/false,"reason":"one sentence"}'
    )
    msgs = [
        {"role": "system",
         "content": "你只判断 claim 是否是 quote 的忠实翻译/复述，不重新判范围。"},
        {"role": "user", "content": prompt},
    ]
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    inputs = tok([text], return_tensors="pt")
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
    return _parse_faithful(tok.decode(out[0][inputs["input_ids"].shape[1]:],
                                      skip_special_tokens=True))


def evaluate(data: dict, chunks: dict | None = None, model_path: Path = DEFAULT_MODEL,
             strict: bool = False, quiet: bool = False,
             mock: dict | None = None, fast: bool = False) -> int:
    claims = [c for c in data.get("claims", [])
              if str(c.get("level", "evidence")).lower() == "evidence"]
    if not claims:
        if not quiet:
            print("⛔ 没有 evidence claims，无法做蕴含审计")
        return 2

    tok = model = None
    used = "mock"
    if mock is None:
        tok, model, used = _load_model(model_path)

    rows, bad, warn = [], 0, 0
    for i, c in enumerate(claims, 1):
        claim = str(c.get("text", "")).strip()
        quote = str(c.get("quote", "")).strip()
        if not quote:
            v = {"label": "UNKNOWN", "scope_overreach": False,
                 "causal_overreach": False, "reason": "没有 quote"}
        elif mock is not None:
            v = mock.get(claim, {"label": "UNKNOWN", "scope_overreach": False,
                                 "causal_overreach": False, "reason": "no mock"})
        else:
            if not quiet:
                print(f"judging {i}/{len(claims)} ...", flush=True)
            v = _judge(tok, model, claim, quote,
                       max_new_tokens=64 if fast else 160)
            # PARTIAL 再复核一次：很多直译会被第一阶段误标成“范围越界”。
            if v["label"] == "PARTIAL":
                if not quiet:
                    print(f"rechecking {i}/{len(claims)} ...", flush=True)
                faithful, why = _recheck_partial(
                    tok, model, claim, quote,
                    max_new_tokens=64 if fast else 120)
                if faithful is True:
                    v = {"label": "ENTAILED", "scope_overreach": False,
                         "causal_overreach": False,
                         "reason": "二次复核：忠实翻译/复述" + (f"；{why}" if why else "")}
                elif faithful is False:
                    v["reason"] = (v["reason"] + "｜复核：" + why).strip("｜")
        if v["label"] == "NOT_ENTAILED":
            bad += 1
        elif v["label"] in ("PARTIAL", "UNKNOWN"):
            warn += 1
        rows.append({"index": i, "claim": claim, **v})

    if not quiet:
        print(f"\n语义蕴含审计（{used}）")
        for r in rows:
            tag = {"ENTAILED": "✅", "PARTIAL": "🟡",
                   "NOT_ENTAILED": "⛔", "UNKNOWN": "🟡"}[r["label"]]
            flags = []
            if r["scope_overreach"]:
                flags.append("范围越界")
            if r["causal_overreach"]:
                flags.append("因果越界")
            flag_s = f"｜{'/'.join(flags)}" if flags else ""
            print(f"{tag} #{r['index']} {r['label']}{flag_s}：{r['claim']}")
            if r["reason"]:
                print(f"   理由：{r['reason']}")
        print(f"\n汇总：⛔ {bad} 条不支持 / 🟡 {warn} 条部分或未知 / "
              f"✅ {len(rows) - bad - warn} 条支持")

    if bad:
        return 2 if strict else 3
    return 3 if warn else 0


def _selftest() -> int:
    ok = 0
    d = _parse('{"label":"NOT_ENTAILED","scope_overreach":true,'
               '"causal_overreach":true,"reason":"single model"}')
    ok += d["label"] == "NOT_ENTAILED" and d["scope_overreach"] and d["causal_overreach"]
    ok += _parse("not json at all")["label"] == "UNKNOWN"
    ok += _parse('{"label":"NOT_ENTAILED","scope_overreach":true,'
                 '"causal_overreach":true,"reason":"truncated')["label"] == "NOT_ENTAILED"
    ok += _parse('{"label":"ENTAILED|PARTIAL","scope_overreach":true,'
                 '"causal_overreach":false,"reason":"uncertain"}')["label"] == "PARTIAL"
    ok += _parse_faithful('{"faithful":true,"reason":"direct translation"}')[0] is True
    ok += _parse_faithful('{"faithful":false,"reason":"adds a model"}')[0] is False
    ok += _parse_faithful("garbage")[0] is None
    q2 = {"text": "后训练会导致人格坍缩。", "quote": "OLMo-3-7B checkpoints show a shift "
          "toward reassurance after post-training.", "level": "evidence"}
    supported = {"text": "模型未能完全捕捉到人类人格随生活事件变化的形状。",
                 "quote": "Our results suggest that current PC-Agents simulate the mean "
                          "of human personality dynamics, but not its shape.",
                 "level": "evidence"}
    mock = {
        q2["text"]: {"label": "NOT_ENTAILED", "scope_overreach": True,
                     "causal_overreach": True, "reason": "single model"},
        supported["text"]: {"label": "ENTAILED", "scope_overreach": False,
                            "causal_overreach": False, "reason": "direct"},
    }
    ok += evaluate({"claims": [q2, supported]}, mock=mock, quiet=True) == 3
    ok += evaluate({"claims": [q2]}, mock=mock, quiet=True, strict=True) == 2
    ok += evaluate({"claims": [supported]}, mock=mock, quiet=True) == 0
    print(f"{ok}/10 通过")
    return 0 if ok == 10 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks")
    ap.add_argument("--file")
    ap.add_argument("--model", default=str(DEFAULT_MODEL))
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--fast", action="store_true",
                    help="少生成 token，只保证标签；理由可能截断")
    ap.add_argument("--json", action="store_true")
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
    except Exception as e:                          # noqa: BLE001
        print(f"⛔ 读不了 draft：{e}")
        return 2
    chunks = None
    if a.chunks:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from rag_gate import load_chunks
        chunks = load_chunks(Path(a.chunks) if Path(a.chunks).is_absolute()
                             else ROOT / a.chunks)
    return evaluate(data, chunks, Path(a.model), strict=a.strict, fast=a.fast)


if __name__ == "__main__":
    raise SystemExit(main())
