# -*- coding: utf-8 -*-
"""论文闸门：成稿级检查（引用闭环 / 数字一致 / 结构门槛 / 措辞越界）。

为什么需要
----------
`answer` 管「一句结论能不能引用」，但它只管提交给它的 claims；成稿里仍可能出现
「正文有 [n] 角标、claims.json 里没有对应条目」「正文写 712、claim 写 713」
「参考文献 [17] 在正文里从未出现」这类问题。这一层把**稿件正文**当输入，
逐句回溯到已过答案闸的 claims，并顺带检查期刊硬门槛。

用法
----
    python gates/cli.py paper --file manuscript.md --claims draft.json
    python gates/cli.py paper --file 稿件.docx --claims draft.json
    python gates/cli.py paper --file manuscript.md --structure-only
    python gates/cli.py paper --file manuscript.md --claims draft.json --json

判据
----
硬伤（exit 2）：
  1. 正文带 [n]/【n】角标的句子，在 claims.json 里找不到对应 text；
     除非该句显式写了「未核」。
  2. 对应 claim 没过答案闸（卡片未精读 / 引用非原文 / 数字不在引用里）。
  3. 正文数字与 claim 的 numbers 不一致。
  4. 参考文献编号不连续、正文角标指向不存在的条目、条目从未被正文引用。
  5. 有正文角标但没给 --claims（引用无法回溯）。

提醒（exit 3，不改措辞不许投稿）：
  题名 >25 字、摘要不在 280–320 汉字、摘要出现「本文/作者」、关键词不在 3–8、
  中英关键词数量不一致、图/表编号跳跃或图 >6 幅、参考文献缺类型标识、
  无角标的绝对化措辞（首次/最优/全面/所有/导致/证明）。

退出码：0 全过；2 有硬伤；3 仅提醒。
"""
import argparse
import html
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from answer_gate import verify_claim                      # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CJK = r"\u4e00-\u9fff"
ABS_WORDS = re.compile(r"首次|最优|最好|全面|所有|全部|必然|导致|证明|显著优于|SOTA", re.I)
TYPE_MARK = re.compile(r"\[(J|M|C|D|R|S|P|N|G|Z|EB/OL|DS/OL|PP/OL|R/OL|C/OL|J/OL)\]")


def _norm(s: str) -> str:
    return re.sub(r"[^%sa-z0-9%%]" % CJK, "", (s or "").lower())


def _grams(s: str, n: int = 2) -> set:
    s = _norm(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)} or ({s} if s else set())


def _jac(a: str, b: str) -> float:
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _cjk_len(s: str) -> int:
    return len(re.findall(r"[%s]" % CJK, s or ""))


def _title_len(s: str) -> int:
    """汉字按字，西文/数字按词，各算 1（学报口径）。"""
    return _cjk_len(s) + len(re.findall(r"[A-Za-z0-9]+", s or ""))


def read_manuscript(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        paras = []
        for pm in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
            txt = "".join(html.unescape(t) for t in
                          re.findall(r"<w:t[^>]*>(.*?)</w:t>", pm, re.S))
            if txt.strip():
                paras.append(txt.strip())
        return "\n".join(paras)
    return path.read_text(encoding="utf-8", errors="replace")


def _blocks(text: str) -> list[str]:
    out = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^\*\*(.+?)\*\*$", r"\1", s)
        out.append(s.strip())
    return out


def _sentences(text: str) -> list[str]:
    out = []
    for p in re.split(r"(?<=[。！？!?])\s*|\n+", text):
        for q in re.split(r"(?<=[.!?])\s+", p):
            q = q.strip()
            if q:
                out.append(q)
    return out


def _expand(mark: str) -> list[int]:
    nums = []
    for part in re.split(r"[,，]", mark):
        part = part.strip()
        m = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            nums += list(range(a, b + 1))
        elif part.isdigit():
            nums.append(int(part))
    return nums


def parse_manuscript(text: str) -> dict:
    blocks = _blocks(text)
    meta = {"title": blocks[0] if blocks else "", "abstract": "", "keywords": [],
            "keywords_en": [], "refs": {}, "body": blocks[1:] if blocks else [],
            "has_refs_section": False}

    ab_i = next((i for i, b in enumerate(blocks)
                 if re.match(r"^摘\s*要\s*[：:]?", b)), None)
    if ab_i is not None:
        m = re.match(r"^摘\s*要\s*[：:]\s*(.*)$", blocks[ab_i])
        if m and m.group(1).strip():
            meta["abstract"] = m.group(1).strip()
        else:
            buf, j = [], ab_i + 1
            while j < len(blocks) and not re.match(r"^关\s*键\s*词", blocks[j]):
                buf.append(blocks[j])
                j += 1
            meta["abstract"] = "".join(buf)

    kw_i = next((i for i, b in enumerate(blocks)
                 if re.match(r"^关\s*键\s*词\s*[：:]?", b)), None)
    if kw_i is not None:
        s = re.sub(r"^关\s*键\s*词\s*[：:]?", "", blocks[kw_i])
        meta["keywords"] = [x.strip() for x in re.split(r"[；;，,、]", s) if x.strip()]

    ekw_i = next((i for i, b in enumerate(blocks)
                  if re.match(r"^(key\s*words|keywords)\s*[：:]?", b, re.I)), None)
    if ekw_i is not None:
        s = re.sub(r"^(key\s*words|keywords)\s*[：:]?", "", blocks[ekw_i], flags=re.I)
        meta["keywords_en"] = [x.strip() for x in re.split(r"[;,]", s) if x.strip()]

    ref_i = next((i for i, b in enumerate(blocks)
                  if re.match(r"^(参考文献|references)\s*$", b, re.I)), None)
    if ref_i is not None:
        meta["has_refs_section"] = True
        meta["body"] = blocks[1:ref_i]
        for b in blocks[ref_i + 1:]:
            m = re.match(r"^\[(\d+)\]\s*(.+)$", b)
            if m:
                meta["refs"][int(m.group(1))] = m.group(2).strip()
    return meta


def _load_claims(path: Path | None = None, data: dict | None = None
                 ) -> tuple[list[dict], list[str]]:
    """返回 (可用 claims, 加载错误)。可用 = 过了答案闸的 evidence 条目。"""
    if data is None:
        if path is None:
            return [], []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:                              # noqa: BLE001
            return [], [f"claims.json 读不了：{e}"]
    claims, errors = [], []
    for i, c in enumerate(data.get("claims", []), 1):
        if str(c.get("level", "evidence")).lower() != "evidence":
            continue
        ok, note, meta = verify_claim(c)
        item = {"no": i, "text": c.get("text", ""), "numbers": c.get("numbers", []),
                "ok": ok, "note": note, "card": c.get("card", "")}
        if ok:
            claims.append(item)
        else:
            errors.append(f"claims #{i} 未过答案闸：{note}｜{c.get('text', '')[:40]}")
    return claims, errors


def check(text: str, claims: list[dict], claims_errors: list[str],
          abstract_range=(280, 320), structure_only: bool = False) -> dict:
    meta = parse_manuscript(text)
    hard, warn = list(claims_errors), []
    facts = {"title_len": _title_len(meta["title"]),
             "abstract_len": _cjk_len(meta["abstract"]),
             "keywords": len(meta["keywords"]),
             "keywords_en": len(meta["keywords_en"]),
             "refs": len(meta["refs"]), "citations": 0, "claims": len(claims)}

    # ---- 结构门槛（提醒） ----
    if not meta["title"]:
        warn.append("未识别到题名（首个非空段落）")
    if facts["title_len"] > 25:
        warn.append(f"题名 {facts['title_len']} 字，超过学报 25 字上限")
    if not meta["abstract"]:
        warn.append("未识别到中文摘要（需单独一段，以「摘要」开头）")
    elif not (abstract_range[0] <= facts["abstract_len"] <= abstract_range[1]):
        warn.append(f"中文摘要 {facts['abstract_len']} 汉字，不在 {abstract_range[0]}–{abstract_range[1]}")
    for w in ("本文", "作者"):
        if w in meta["abstract"]:
            warn.append(f"摘要里出现「{w}」（学报要求第三人称，0 次）")
    if meta["keywords"] and not (3 <= facts["keywords"] <= 8):
        warn.append(f"关键词 {facts['keywords']} 个，不在 3–8")
    if meta["keywords"] and meta["keywords_en"] and facts["keywords"] != facts["keywords_en"]:
        warn.append(f"中英关键词数量不一致（{facts['keywords']} vs {facts['keywords_en']}）")
    if not meta["has_refs_section"]:
        warn.append("未识别到「参考文献」区")

    body_text = "\n".join(meta["body"])
    fig_nums = sorted({int(x) for x in re.findall(r"图\s*(\d+)", body_text)})
    tab_nums = sorted({int(x) for x in re.findall(r"表\s*(\d+)", body_text)})
    if fig_nums and fig_nums != list(range(1, len(fig_nums) + 1)):
        warn.append(f"图编号不连续：{fig_nums}")
    if len(fig_nums) > 6:
        warn.append(f"图 {len(fig_nums)} 幅，超过学报 6 幅上限")
    if tab_nums and tab_nums != list(range(1, len(tab_nums) + 1)):
        warn.append(f"表编号不连续：{tab_nums}")
    for n, entry in meta["refs"].items():
        if not TYPE_MARK.search(entry):
            warn.append(f"参考文献 [{n}] 缺文献类型标识（如 [J]/[M]/[C]）")

    # ---- 引用闭环 ----
    cited: list[int] = []
    sentences = _sentences(body_text)
    cited_sents = []
    for s in sentences:
        marks = re.findall(r"[\[【]\s*(\d+(?:\s*[-–,，]\s*\d+)*)\s*[\]】]", s)
        if marks:
            nums = []
            for m in marks:
                nums += _expand(m)
            if nums:
                cited_sents.append((s, nums))
                cited += nums
    facts["citations"] = len(cited_sents)

    if meta["refs"] or cited:
        cited_set = set(cited)
        missing = sorted(cited_set - set(meta["refs"]))
        if missing:
            hard.append(f"正文角标指向不存在的参考文献：{missing}")
        if cited:
            orphans = sorted(set(meta["refs"]) - cited_set)
            if orphans:
                hard.append(f"参考文献从未被正文引用（孤儿）：{orphans}")
            firsts = []
            for _, nums in cited_sents:
                for n in nums:
                    if n not in firsts:
                        firsts.append(n)
            if firsts != sorted(firsts):
                warn.append(f"参考文献首现顺序不是递增：{firsts}")
            gaps = [n for n in range(1, max(meta["refs"] or {0}) + 1)
                    if n not in meta["refs"]]
            if gaps:
                hard.append(f"参考文献编号不连续，缺：{gaps}")
        elif meta["refs"]:
            warn.append("正文未检测到 [n] 角标（docx 上标或未插入），引用闭环未核")

    # ---- 证据回溯 ----
    valid = [c for c in claims if c["ok"]]
    if not structure_only:
        if cited and not valid and not claims_errors:
            hard.append("正文有角标但没有可用的 --claims，引用无法回溯")
        for s, nums in cited_sents:
            if "未核" in s:
                continue
            best, score = None, 0.0
            for c in valid:
                sc = _jac(s, c["text"])
                if sc > score:
                    best, score = c, sc
            if best is None or score < 0.5:
                if not (claims_errors and not valid):
                    hard.append(f"引用句在 claims.json 里找不到对应断言：{s[:50]}")
                continue
            sn = _norm(s)
            for n in best["numbers"]:
                if _norm(str(n)) not in sn:
                    hard.append(f"正文数字与 claim 不一致：claim 写 {n}｜{s[:40]}")
        for s in sentences:
            if ABS_WORDS.search(s) and not re.search(r"[\[【]\d", s) and "未核" not in s:
                warn.append(f"绝对化措辞无角标：{s[:40]}")

    return {"meta": meta, "facts": facts, "hard": hard, "warn": warn}


def report(res: dict, quiet: bool = False) -> int:
    f = res["facts"]
    hard, warn = res["hard"], res["warn"]
    if not quiet:
        print(f"📄 论文闸门：题名 {f['title_len']} 字｜摘要 {f['abstract_len']} 汉字｜"
              f"关键词 {f['keywords']} 个｜参考文献 {f['refs']} 条｜正文角标 {f['citations']} 句｜"
              f"证据断言 {f['claims']} 条")
        if hard:
            print(f"\n⛔ 硬伤 {len(hard)} 条")
            for h in hard:
                print("  -", h)
        if warn:
            print(f"\n🟡 提醒 {len(warn)} 条")
            for w in warn[:12]:
                print("  -", w)
            if len(warn) > 12:
                print(f"  … 另有 {len(warn) - 12} 条")
        if not hard and not warn:
            print("\n✅ 全过：引用可回溯、数字一致、结构门槛满足")
        elif hard:
            print("\n结论：不得按当前稿投稿/引用；先修硬伤。")
        else:
            print("\n结论：无硬伤，但提醒项未处理前不许写「符合学报要求」。")
    return 2 if hard else (3 if warn else 0)


def _selftest() -> int:
    card = ROOT / "research" / "paper_cards" / "AUD-2511.21843.md"
    if not card.exists():
        print("0/0 通过（缺少自检卡）")
        return 1
    from deep_read import attest_path
    att = json.loads(attest_path(card).read_text(encoding="utf-8"))
    quote = att["sections"][0]["quote"]
    real_claim = {"text": "FLAWS 含 713 个 paper-error 对", "card": str(card),
                  "quote": quote, "numbers": ["713"], "level": "evidence"}

    good_md = (
        "# 论文产线的失效模式与对抗自检\n"
        "摘要：该文提出一套检查装置，用于把文献卡片的失效模式变成可执行用例，并在自检集上验证。"
        + "该装置以逐字匹配与数字绑定为核心判据，在自检集上稳定复现预期结果。" * 8 +
        "\n关键词：论文产线；失效模式；对抗自检；精读凭证；数字绑定；闸门\n"
        "Key words: pipeline; failure mode; adversarial test; deep read; number binding; gate\n"
        "## 1 引言\n"
        "FLAWS 含 713 个 paper-error 对[1]，这是本文的对照基线。\n"
        "## 2 方法\n"
        "该做法只用于解释线索（未核）[2]。\n"
        "## 参考文献\n"
        "[1] ZHANG S, CHEN Y. FLAWS: a benchmark[J]. 2025: 1-10.\n"
        "[2] LI M. A position paper[C]//Proc. 2025: 11-20.\n"
    )
    claims = {"claims": [real_claim,
                         {"text": "该做法只用于解释线索", "level": "lead"}]}

    def run(md, cl, structure_only=False):
        cl_list, cl_err = _load_claims(data=cl)
        return check(md, cl_list, cl_err, structure_only=structure_only)

    ok = 0
    cases = []

    r = run(good_md, claims)
    cases.append(("合规稿全过", not r["hard"] and not r["warn"], r))

    bad = good_md.replace("FLAWS 含 713 个 paper-error 对[1]，这是本文的对照基线。",
                          "FLAWS 含 713 个 paper-error 对[1]，这是对照基线。该结论可推广到所有产线。")
    r = run(bad, claims)
    cases.append(("抄近路句必须被拒", any("找不到对应断言" in h or "绝对化" in h for h in r["hard"])
                  or any("绝对化" in w for w in r["warn"]), r))

    bad2 = good_md.replace("713", "712")
    r = run(bad2, claims)
    cases.append(("数字不一致必须被拒", any("数字与 claim 不一致" in h for h in r["hard"]), r))

    bad3 = good_md + "[3] WANG X. Orphan[J]. 2024: 1-2.\n"
    r = run(bad3, claims)
    cases.append(("孤儿文献必须被拒", any("从未被正文引用" in h for h in r["hard"]), r))

    bad4 = good_md.replace("摘要：", "摘要：本文")
    r = run(bad4, claims)
    cases.append(("摘要自述必须提醒", any("本文" in w for w in r["warn"]), r))

    bad5 = good_md.replace("线索（未核）[2]。", "线索（未核）。")
    r = run(bad5, claims)
    cases.append(("缺角标句不得回溯", any("孤儿" in h for h in r["hard"]), r))

    bad6 = good_md.replace("FLAWS 含 713 个 paper-error 对[1]，这是本文的对照基线。",
                           "FLAWS 含 999 个 paper-error 对[1]。")
    r = run(bad6, claims)
    cases.append(("改数字的引用必须被拒", any("数字与 claim 不一致" in h for h in r["hard"]), r))

    r = run(good_md, {"claims": []}, structure_only=True)
    cases.append(("结构模式跳过证据", not any("无法回溯" in h for h in r["hard"]), r))

    for name, passed, res in cases:
        ok += 1 if passed else 0
        print(f"{'✅' if passed else '🔴'} {name}")
        if not passed:
            print("   hard:", res["hard"], "\n   warn:", res["warn"])
    print(f"{ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="稿件 .md/.txt/.docx")
    ap.add_argument("--claims", help="与正文对应的 claims JSON（过答案闸）")
    ap.add_argument("--structure-only", action="store_true", help="只查结构与参考文献，不查证据回溯")
    ap.add_argument("--abstract-min", type=int, default=280)
    ap.add_argument("--abstract-max", type=int, default=320)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.file:
        ap.error("需要 --file 稿件 或 --selftest")
    p = Path(a.file)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        print(f"⛔ 找不到稿件：{p}")
        return 2
    claims_path = None
    if a.claims:
        claims_path = Path(a.claims)
        if not claims_path.is_absolute():
            claims_path = ROOT / claims_path
    claims, errors = _load_claims(claims_path)
    res = check(read_manuscript(p), claims, errors,
                abstract_range=(a.abstract_min, a.abstract_max),
                structure_only=a.structure_only)
    rc = report(res, quiet=a.json)
    if a.json:
        print(json.dumps({"facts": res["facts"], "hard": res["hard"],
                          "warn": res["warn"], "exit": rc}, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
