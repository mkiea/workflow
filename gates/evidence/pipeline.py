# -*- coding: utf-8 -*-
r"""tools/lit_pipeline.py —— 论文精读**产线**：一条命令 = 元数据 + 全文 + 节树 + 卡片

## 为什么建这条产线（2026-10-24，用户：「弄好产线读论文要快得多」）

抽查（`research/精读流水线-抽查报告-2026-10-24.md`）抓出三类错，全部**手工路径**造成：
  ① 作者写错（Radvansky & Zacks 写成 Zacks & Tversky）——元数据没有自动来源；
  ② 节号错 33%——全文被压平成 txt，节结构丢失，节名只能凭记忆补；
  ③ 摘要句标成正文——没有「出处类型」这个字段。
⇒ 产线把这三件事全部自动化，快的本质是：**人只做「读和判断」，其余零手工**。

## 一条命令做什么

    $PY tools/lit_pipeline.py 10.1002/wcs.133
    $PY tools/lit_pipeline.py 2601.10387
    $PY tools/lit_pipeline.py PMC3472805
    $PY tools/lit_pipeline.py 10.3390/bs7040066 --claims research/claims_bs7_4_66.json

| 阶段 | 内容 | 来源 |
|---|---|---|
| S0 | 作者/年/卷期页/期刊（**逐字取自 API**，禁止手打） | Crossref / arXiv abs / JATS XML |
| S1 | 全文落盘：`raw.xml`（JATS）+ `flat.txt`（压平），报字符数，<20000 显式红标 | Europe PMC → PMC efetch → arXiv html → pdf |
| S2 | **节树**（含 `<abstract>` 标记 + 每节字符数）——跳读用 | JATS `<sec>` 结构 |
| S3 | 引文核验（`--claims` 时自动跑 `lit_section_verify.verify_claims`） | 同左 |

产出：`research/paper_cards/AUTO-<id>.md`（元数据区自动、精读区留白人填）。

## 边界（跑前写死）

* ⛔ 全文取不到时**显式写**「未取得」，不许静默只出元数据卡。
* ⛔ S2 节树只对 JATS 有效；arXiv HTML 论文提示「无 JATS 结构，节树不可用」。
* ⛔ 本脚本不判「读没读懂」——那是精读的事；它只保证「你读的是真的、在哪一节是真的」。

## 2026-11-14 修复（W-2026-11-14-6）

旧版 `re.sub(r"\s+", " ", strip_tags(html))` 一行里有两个坑：① 没剥 `<script>/<style>`
⇒ 页头 JS/CSS 变成「正文」（实测前 300 字符全是 `localStorage`）；② `\s+ → " "` 压平换行
⇒ 节结构不可恢复，S2 永远报「不可用」。现修：

* `_clean_arxiv_html()`：先删 script/style/nav/footer/header 整块 → 标题转 `#` → 块级转换行
* `section_tree_html()`：从 `#` 标题推节树（推不出返回空表，**不编假节号**）
* 抓取 3 次重试 + 保留 `.raw.html`
* `--file`：吃本地 HTML/txt（网络不可靠时的后备）
* `_safe_meta()`：元数据失败降级不崩；**卡已存在时不覆盖**（降级不许破坏已有数据）

⚠️ **已知边界**：若「正式精读卡」是在产线**之后**才建的，AUTO 卡里不会自动带指针
（指针只在「跑产线时正式卡已存在」才写）。补法：正式卡建好后再跑一次产线。
但若此时元数据抓取失败，会走「跳过写入」分支 ⇒ 指针仍需**手工补**。
"""
from __future__ import annotations

import argparse
import datetime
import html as html_mod
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

# 🔴 搬迁后要自己算根目录：本文件在 gates/evidence/ 下（depth 3）
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
# lit_section_verify 只在 --claims 时用；可选依赖，缺了不阻塞产线（见 S3）

UA = {"User-Agent": "lit-pipeline/1.0 (project rin)"}
OUT_DIR = str(ROOT / "research" / "fulltext")     # 绝对路径，别依赖 cwd
CARD_DIR = str(ROOT / "research" / "paper_cards")


# ---------------------------------------------------------------- 基础
def http(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read()


def strip_tags(x: str) -> str:
    return re.sub(r"<[^>]+>", "", x)


def human(n: int) -> str:
    return f"{n/1000:.1f}k" if n >= 1000 else str(n)


# ---------------------------------------------------------------- id 解析
def parse_id(s: str) -> tuple[str, str]:
    """返回 (kind, raw)。kind ∈ doi / arxiv / pmc。

    2026-12-08 修复：旧式 arXiv 编号（math/0603123）含 `/`，原先被误判成 DOI，
    导致 Crossref 404。这里先认 `arXiv:` 前缀与旧式编号，再落到 DOI。
    """
    s = re.sub(r"^arxiv:\s*", "", s.strip(), flags=re.I)
    if re.match(r"https?://", s, re.I):
        return "url", s
    if re.fullmatch(r"PMC\d+", s, re.I):
        return "pmc", s.upper()
    if re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", s):
        return "arxiv", s
    if re.fullmatch(r"[a-z]+(-[a-z]+)?(\.[A-Z]{2})?/\d{7}(v\d+)?", s, re.I):
        return "arxiv", s
    if s.startswith("10.") or "/" in s:
        return "doi", s
    raise SystemExit(f"⛔ 认不出这个 id：{s}（支持 DOI / arXiv / PMCID）")


# ---------------------------------------------------------------- S0 元数据
def meta_crossref(doi: str) -> dict:
    import urllib.error
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi)
    try:
        d = json.loads(http(url).decode())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # 🔴 负对照实测：假 DOI 必须显式拒绝，不许裸栈也不许静默
            raise SystemExit(f"⛔ Crossref 404：这个 DOI 不存在（{doi}）。先核编号，别硬跑。")
        raise
    m = d["message"]
    auth = []
    for a in m.get("author", []):
        nm = (a.get("family") or "") + ", " + (a.get("given") or "")
        if nm.strip(", "):
            auth.append(nm.strip(", "))
    year = ""
    for k in ("published-print", "published-online", "issued"):
        if m.get(k, {}).get("date-parts"):
            year = str(m[k]["date-parts"][0][0])
            break
    return {
        "kind": "doi", "id": doi,
        "title": (m.get("title") or [""])[0],
        "authors": auth,
        "venue": (m.get("container-title") or [""])[0],
        "year": year,
        "volume": m.get("volume", ""), "issue": m.get("issue", ""),
        "pages": m.get("page", ""),
        "source": "api.crossref.org/works",
    }


def meta_arxiv(aid: str) -> dict:
    html = http(f"https://arxiv.org/abs/{aid}", timeout=60).decode("utf-8", "replace")
    get = lambda name: (re.search(r'<meta name="%s" content="([^"]*)"' % name, html) or [None, ""])[1]
    auth = re.findall(r'<meta name="citation_author" content="([^"]*)"', html)
    return {
        "kind": "arxiv", "id": aid,
        "title": get("citation_title"),
        "authors": [a for a in auth if a],
        "venue": "arXiv", "year": get("citation_date")[:4],
        "volume": "", "issue": "", "pages": "",
        "source": "arxiv.org/abs meta 标签",
    }


def meta_from_jats(xml_bytes: bytes) -> dict:
    """从 JATS `<article-meta>` 抽（与抽查同一套，唯一来源）。"""
    root = ET.fromstring(xml_bytes)
    am = None
    for e in root.iter():
        if e.tag.split("}")[-1] == "article-meta":
            am = e
            break
    if am is None:
        raise SystemExit("⛔ 这份 XML 里没有 <article-meta>，不是期刊 JATS？")
    auth = []
    for e in am.iter():
        if e.tag.split("}")[-1] == "contrib":
            s = e.find(".//{*}surname")
            g = e.find(".//{*}given-names")
            if s is not None:
                auth.append((s.text or "") + ", " + ((g.text or "") if g is not None else ""))
    title = year = vol = iss = fpage = ""
    for e in am.iter():
        t = e.tag.split("}")[-1]
        if t == "article-title" and not title:
            title = " ".join("".join(e.itertext()).split())
        elif t == "year" and not year:
            year = (e.text or "").strip()
        elif t == "volume" and not vol:
            vol = (e.text or "").strip()
        elif t == "issue" and not iss:
            iss = (e.text or "").strip()
        elif t == "fpage" and not fpage:
            fpage = (e.text or "").strip()
    jr = ""
    for e in root.iter():
        if e.tag.split("}")[-1] == "journal-title":
            jr = "".join(e.itertext()).strip()
            break
    return {"kind": "jats", "id": "", "title": title, "authors": auth, "venue": jr,
            "year": year, "volume": vol, "issue": iss, "pages": fpage,
            "source": "JATS <article-meta>"}


# ---------------------------------------------------------------- S1 全文
def fetch_fulltext_doi(doi: str, tag: str) -> dict:
    """DOI：Europe PMC 找 OA 版本 → PMC efetch。找不到就显式写未取得。"""
    q = urllib.parse.quote('DOI:"%s"' % doi)
    url = ("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query="
           + q + "&format=json&resultType=core")
    try:
        d = json.loads(http(url).decode())
    except Exception as exc:
        return {"state": "fail", "msg": f"Europe PMC 查询失败: {exc}"}
    hits = d.get("resultList", {}).get("result", [])
    if not hits:
        return {"state": "absent", "msg": "Europe PMC 无此 DOI（多为非 OA 期刊）——全文未取得"}
    r = hits[0]
    pmcid = r.get("pmcid", "")
    if not pmcid:
        return {"state": "absent", "msg": "Europe PMC 命中但无 PMCID（无 OA 全文）——全文未取得"}
    return fetch_fulltext_pmc(pmcid, tag)


def fetch_fulltext_pmc(pmcid: str, tag: str) -> dict:
    num = re.sub(r"^PMC", "", pmcid, flags=re.I)
    try:
        raw = http("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id="
                   + num + "&retmode=xml")
    except Exception as exc:
        return {"state": "fail", "msg": f"PMC efetch 失败: {exc}"}
    p_xml = f"{OUT_DIR}/{tag}_raw.xml"
    open(p_xml, "wb").write(raw)
    txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace")))
    p_txt = f"{OUT_DIR}/{tag}.txt"
    open(p_txt, "w", encoding="utf-8").write(txt)
    return {"state": "ok", "pmcid": pmcid.upper(), "xml": p_xml, "txt": p_txt,
            "xml_b": len(raw), "txt_b": len(txt.encode("utf-8"))}


def _clean_arxiv_html(html: str) -> str:
    """把 arXiv / ar5iv 的 HTML 清洗成**带节标题**的文本。

    旧实现是 `re.sub(r"\\s+", " ", re.sub(r"<[^>]+>", " ", html))`，一行里有两个坑
    （2026-11-14 实测，见 W 记录）：
      ① 没先剥 `<script>/<style>` ⇒ 页头 JS/CSS 原样变成"正文"，
         EmoSphere++ 那次前 300 字符全是 `localStorage`、`.arxiv-html-header`。
      ② `\\s+ → " "` 把所有换行压平 ⇒ 节结构不可恢复，
         于是 S2 永远报「无 JATS 节结构」，跳读只能手工 grep。

    本函数：先删脚本样式 → 标题转 markdown `#` → 块级元素转换行 → 再规整行内空白。
    """
    s = re.sub(r"<(script|style|nav|footer|header)\b[^>]*>.*?</\1>", " ",
               html, flags=re.S | re.I)

    # 🔴 2026-12-14 修 MathJax 双写（与 text_sanitize._html 同病、不同站点）：
    #   arXiv HTML 每处公式是 <math alttext="1.42\to 1.54"><semantics><mn>1.42</mn>
    #   <mo>→</mo><mn>1.54</mn><annotation encoding="application/x-tex">1.42\to 1.54
    #   </annotation></semantics></math>。只剥标签会把**渲染字形**与**LaTeX 源码**都留下，
    #   正文变成「1.42→1.541.42\to 1.54」——原文里不存在的字符串，任何逐字引用都会核验失败。
    #   修法：在剥标签之前整块摘掉 annotation（LaTeX 源码），只留渲染字形。
    #   2609.30492 实测：2683 个 math 块全部带 annotation，摘掉后渲染字形无一为空。
    s = re.sub(r"<annotation\b[^>]*>.*?</annotation\s*>", "", s, flags=re.S | re.I)

    def _h(m: re.Match) -> str:
        lvl = int(m.group(1))
        t = html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(2)))
        t = re.sub(r"\s+", " ", t).strip()
        return ("\n\n" + "#" * lvl + " " + t + "\n") if t else "\n"

    s = re.sub(r"<h([1-6])[^>]*>(.*?)</h\1>", _h, s, flags=re.S | re.I)
    s = re.sub(r"</(p|div|li|tr|figcaption|caption|td|th|h[1-6])>", "\n", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html_mod.unescape(s)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in s.splitlines()]
    s = "\n".join(lines)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def pdf_to_text(path: str) -> str:
    """PDF → 文本。pypdf 为可选依赖；缺失时显式报错，不静默降级。"""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("缺 pypdf：先 pip install pypdf") from exc
    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def fetch_fulltext_arxiv(aid: str, tag: str) -> dict:
    errs: list[str] = []
    raw = b""
    for i in range(3):
        try:
            raw = http(f"https://arxiv.org/html/{aid}", timeout=120)
            break
        except Exception as exc:  # 网络抖动 / 超时，重试而不是立刻放弃
            errs.append(f"{type(exc).__name__}: {str(exc)[:60]}")
            time.sleep(2 + 2 * i)
    else:
        # PDF 回退：很多 2025 年后的论文没有 arXiv HTML，但 PDF 一定有
        try:
            pdf = http(f"https://arxiv.org/pdf/{aid}", timeout=180)
            p_pdf = f"{OUT_DIR}/{tag}.pdf"
            open(p_pdf, "wb").write(pdf)
            txt = pdf_to_text(p_pdf)
            if len(txt.encode("utf-8")) < 20000:
                return {"state": "absent",
                        "msg": f"PDF 回退成功但正文 <20000 字符；HTML 错误：{'；'.join(errs)}"}
            p_txt = f"{OUT_DIR}/{tag}.txt"
            open(p_txt, "w", encoding="utf-8").write(txt)
            return {"state": "ok-pdf", "txt": p_txt, "raw": p_pdf,
                    "txt_b": len(txt.encode("utf-8")),
                    "msg": "PDF 抽取（无节树，节号需人工核对）"}
        except Exception as exc:
            errs.append(f"pdf: {type(exc).__name__}: {str(exc)[:60]}")
            return {"state": "absent",
                    "msg": f"arXiv HTML 与 PDF 均失败（{'；'.join(errs)}）"}

    html = raw.decode("utf-8", "replace")
    txt = _clean_arxiv_html(html)
    p_txt = f"{OUT_DIR}/{tag}.txt"
    open(p_txt, "w", encoding="utf-8").write(txt)
    p_raw = f"{OUT_DIR}/{tag}.raw.html"
    open(p_raw, "w", encoding="utf-8").write(html)   # 留原始件，清洗出问题可回查
    return {"state": "ok-html", "txt": p_txt, "raw": p_raw,
            "txt_b": len(txt.encode("utf-8")),
            "msg": "HTML 版（已清洗；节树由 # 标题推出）"}


def fetch_fulltext_url(url: str, tag: str) -> dict:
    """任意公开 PDF/HTML。PDF 走 pypdf，HTML 走 strip_tags。"""
    raw = http(url, timeout=180)
    p_txt = f"{OUT_DIR}/{tag}.txt"
    if raw[:5] == b"%PDF-":
        p_pdf = f"{OUT_DIR}/{tag}.pdf"
        open(p_pdf, "wb").write(raw)
        txt = pdf_to_text(p_pdf)
        open(p_txt, "w", encoding="utf-8").write(txt)
        return {"state": "ok-pdf", "txt": p_txt,
                "txt_b": len(txt.encode("utf-8")), "msg": f"PDF 直取 {len(raw)}B"}
    txt = re.sub(r"\n{3,}", "\n\n", strip_tags(raw.decode("utf-8", "replace")))
    open(p_txt, "w", encoding="utf-8").write(txt)
    return {"state": "ok-html", "txt": p_txt,
            "txt_b": len(txt.encode("utf-8")), "msg": "HTML 直取"}


def _safe_meta(fn, ident: str) -> dict:
    """元数据抓取失败**不许**让整条产线崩。

    2026-11-14 实测：走代理抓 `arxiv.org/abs/...` 报 `Tunnel connection failed: 502`，
    main 直接抛异常退出 —— 于是刚加的 `--file` 后备路径形同虚设
    （全文能本地读，元数据却卡死）。这里降级为占位，并在卡里标明未取得。
    """
    try:
        return fn(ident)
    except Exception as exc:
        return {"title": "(元数据未取得)", "authors": [],
                "source": f"抓取失败 {type(exc).__name__}", "venue": "", "year": "",
                "volume": "", "issue": "", "pages": ""}


def load_local(path: str, tag: str) -> dict:
    """把本地文件当全文。HTML 走同一套清洗，txt 直接读。

    为什么要有这条路：arXiv HTML 会超时/限流（2026-11-14 本轮 4 篇里 3 篇产线抓不到），
    而人工 `curl` 一次就拿到了。没有它，产线只会在「失败」和「手工绕过产线」之间二选一，
    而手工绕过正是抽查报告里那三类错（作者错/节号错/摘要当正文）的来源。
    """
    p = Path(path)
    if not p.exists():
        return {"state": "absent", "msg": f"本地文件不存在：{path}"}
    raw = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix.lower() in (".html", ".htm"):
        txt = _clean_arxiv_html(raw)
        p_txt = f"{OUT_DIR}/{tag}.txt"
        open(p_txt, "w", encoding="utf-8").write(txt)
        return {"state": "ok-html", "txt": p_txt, "raw": str(p),
                "txt_b": len(txt.encode("utf-8")),
                "msg": f"本地 HTML 已清洗（{p.name}）"}
    if p.suffix.lower() == ".pdf":
        txt = pdf_to_text(str(p))
        p_txt = f"{OUT_DIR}/{tag}.txt"
        open(p_txt, "w", encoding="utf-8").write(txt)
        return {"state": "ok-pdf", "txt": p_txt, "raw": str(p),
                "txt_b": len(txt.encode("utf-8")),
                "msg": f"本地 PDF 已抽取（{p.name}）"}
    return {"state": "ok-html", "txt": str(p), "raw": str(p),
            "txt_b": len(raw.encode("utf-8")), "msg": f"本地文本（{p.name}）"}


# ---------------------------------------------------------------- S2 节树
def section_tree(xml_path: str) -> list[tuple[str, int]]:
    root = ET.parse(xml_path).getroot()
    out: list[tuple[str, int]] = []
    for e in root.iter():
        if e.tag.split("}")[-1] == "abstract":
            n = len("".join(e.itertext()))
            out.append(("<abstract>", n))
            break
    def walk(el, depth, prefix):
        for ch in el:
            t = ch.tag.split("}")[-1]
            if t == "sec":
                title = ""
                for c2 in ch:
                    if c2.tag.split("}")[-1] == "title":
                        title = " ".join(strip_tags(ET.tostring(c2, encoding="unicode")).split())
                        break
                n = sum(len(strip_tags(ET.tostring(p, encoding="unicode")))
                        for p in ch if p.tag.split("}")[-1] == "p")
                out.append(("  " * depth + (title or "(无题节)"), n))
                walk(ch, depth + 1, prefix)
    for body in root.iter():
        if body.tag.split("}")[-1] == "body":
            walk(body, 0, "")
            break
    return out


H_MD = re.compile(r"^(#{2,6})\s+(\S.*?)\s*$")


def section_tree_html(txt_path: str) -> list[tuple[str, int]]:
    """从**清洗后**的文本里按 markdown `##` 标题建节树（含每节字符数）。

    为什么要有这一步：arXiv HTML 没有 JATS `<sec>`，旧产线只能报「S2 不可用」，
    整个跳读环节退化成手工 grep。清洗后标题已转成 `#`，节树可以直接推出来。

    ⚠️ 边界：它依赖 `_clean_arxiv_html` 的标题转换。若某篇 HTML 用 `<div class="ltx_title">`
    而不是 `<h2>`，这里会推不出节树 —— **推不出就返回空表，不许编一个假的**。
    """
    lines = open(txt_path, encoding="utf-8").read().splitlines()
    heads: list[tuple[int, int, str]] = []
    for i, ln in enumerate(lines):
        m = H_MD.match(ln)
        if m:
            heads.append((i, len(m.group(1)) - 1, m.group(2)))
    if not heads:
        return []
    heads.append((len(lines), 0, ""))
    out: list[tuple[str, int]] = []
    for k in range(len(heads) - 1):
        i, lvl, name = heads[k]
        body = "\n".join(lines[i + 1:heads[k + 1][0]])
        out.append(("  " * (lvl - 1) + name, len(body)))
    return out


# ---------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ident")
    ap.add_argument("--claims", default="", help="claims JSON（可选，自动核验）")
    ap.add_argument("--no-fetch", action="store_true", help="只出元数据卡")
    ap.add_argument("--file", default="", help="本地 HTML/txt 路径，跳过网络抓取")
    a = ap.parse_args()

    kind, ident = parse_id(a.ident)
    tag = re.sub(r"[^0-9A-Za-z._-]", "_", ident)   # DOI/旧式 arXiv 含斜杠，文件名必须安全
    today = datetime.date.today().isoformat()
    print(f"[S0] id 类型 = {kind}  raw = {ident}")

    meta, full = {}, {"state": "skip"}
    if a.file:
        full = load_local(a.file, tag)
        if kind == "doi":
            meta = _safe_meta(meta_crossref, ident)
        elif kind == "arxiv":
            meta = _safe_meta(meta_arxiv, ident)
    elif kind == "doi":
        meta = meta_crossref(ident)
        if not a.no_fetch:
            full = fetch_fulltext_doi(ident, tag)
    elif kind == "arxiv":
        meta = _safe_meta(meta_arxiv, ident)
        if not a.no_fetch:
            full = fetch_fulltext_arxiv(ident, tag)
    elif kind == "url":
        import urllib.parse as _up
        meta = {"kind": "url", "id": ident, "title": "", "authors": [],
                "venue": _up.urlparse(ident).netloc, "year": "",
                "source": "URL 直取（无结构化元数据）"}
        if not a.no_fetch:
            full = fetch_fulltext_url(ident, tag)
            if str(full.get("state", "")).startswith("ok"):
                head = [l.strip() for l in open(full["txt"], encoding="utf-8")
                        .read().splitlines() if l.strip()][:12]
                meta["title"] = head[0][:120] if head else ""
    else:  # pmc
        full = fetch_fulltext_pmc(ident, ident)
        meta = meta_from_jats(open(full["xml"], "rb").read()) if full["state"] == "ok" else {}
        meta["kind"], meta["id"], meta["source"] = "pmc", ident, "JATS <article-meta>"

    print("     题名 :", meta.get("title", "?")[:80])
    print("     作者 :", " · ".join(meta.get("authors", []))[:160])
    print("     出处 :", meta.get("venue", ""), meta.get("year", ""),
          "%s(%s):%s" % (meta.get("volume", ""), meta.get("issue", ""), meta.get("pages", "")))

    tree = []
    if full.get("state") == "ok":
        print(f"[S1] 全文 ✅  {full['xml']} ({human(full['xml_b'])}B)  {full['txt']} ({human(full['txt_b'])}B)")
        if full["txt_b"] < 20000:
            print("     🔴 flat.txt < 20000 字符——大概率没读到正文，不得当精读材料")
        tree = section_tree(full["xml"])
        print(f"[S2] 节树 {len(tree)} 条（含 <abstract>）：")
        for name, n in tree:
            print(f"      {human(n):>7}  {name}")
    elif full["state"] in ("ok-html", "ok-pdf"):
        print(f"[S1] 全文 ✅  {full['txt']} ({human(full['txt_b'])}B)｜{full['msg']}")
        if full["txt_b"] < 20000:
            print("     🔴 全文 < 20000 字符——大概率没读到正文，不得当精读材料")
        tree = section_tree_html(full["txt"])
        if tree:
            print(f"[S2] 节树 {len(tree)} 条（由 HTML 标题推出）：")
            for name, n in tree:
                print(f"      {human(n):>7}  {name}")
        else:
            print("[S2] ⚠️ 推不出节树（该 HTML 无 h1–h6 标题结构）—— 按纪律不许编造节号")
    else:
        print(f"[S1] ⛔ 全文未取得：{full['msg']}")

    # S3 引文核验
    ver = None
    if a.claims and full.get("state") == "ok":
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            from lit_section_verify import verify_claims  # 可选依赖：放在项目 tools/ 下
        except ImportError:
            raise SystemExit("⛔ --claims 需要 tools/lit_section_verify.py（不在本仓库内）；"
                             "去掉 --claims 只出元数据/节树，或把该文件放回 tools/")
        claims = json.load(open(a.claims, encoding="utf-8"))
        ver = verify_claims(full["xml"], claims)
        print(f"[S3] 引文核验 {len(claims)} 条：✅{ver['ok']}  🔴节名{ver['bad_sec']}  ❌找不到{ver['missing']}")

    # 卡片
    tag = ident.replace("/", "_")
    card = f"{CARD_DIR}/AUTO-{tag}.md"
    formal = [p for p in Path(CARD_DIR).glob(f"*-{tag}.md") if not p.name.startswith("AUTO-")]
    L = [f"# AUTO-{tag} · {meta.get('title','?')[:70]}", ""]
    if formal:
        # 同一篇已经有正式精读卡时，AUTO 卡只是重复登记（工作台会算成两张卡），必须指过去
        L += [f"> ✅ 本篇已有正式精读卡：`{formal[0].as_posix()}`",
              "> 本文件只保留产线元数据（作者/出处逐字取自 API），**不要再往这里写精读内容**。", ""]
    L += [f"> 产线生成 {today}｜⭐ 元数据**逐字取自 {meta.get('source','?')}**，禁止手打——",
          "> 抽查曾抓到把 Radvansky & Zacks 写成 Zacks & Tversky（Tversky 根本不是作者）", ""]
    L.append(f"- 标识: kind={kind}  id={ident}" + (f"  PMCID={full['pmcid']}" if full.get("pmcid") else ""))
    L.append(f"- 作者(API原序): " + " · ".join(meta.get("authors", [])))
    L.append(f"- 出处: {meta.get('venue','')}  {meta.get('year','')}  "
             f"{meta.get('volume','')}({meta.get('issue','')}):{meta.get('pages','')}")
    if full["state"] == "ok":
        L.append(f"- 全文: `{full['xml']}`({human(full['xml_b'])}B) + `{full['txt']}`({human(full['txt_b'])}B) ✅")
    elif full["state"] == "ok-html":
        L.append(f"- 全文: `{full['txt']}`({human(full['txt_b'])}B) HTML版（已清洗）✅")
    else:
        L.append(f"- 全文: ⛔ **未取得**（{full['msg']}）—— 按纪律只能当摘要级")
    if tree:
        L += ["", "## 节树（字符数）"]
        L += [f"- `{human(n)}` {name}" for name, n in tree]
    if ver:
        L += ["", "## 引文核验（自动）", "", "| status | claimed | real | excerpt |",
              "|---|---|---|---|"]
        for st, cl, reals, ex in ver["rows"]:
            L.append(f"| {st} | {cl} | {'; '.join(reals) or '-'} | {ex[:80]} |")
    L += ["", "## 【人填】精读区", "", "- 与本项目的关系：", "- 判决（能说/不能说）：", "- 待查：", ""]
    if meta.get("title") == "(元数据未取得)" and Path(card).exists():
        # 降级不许破坏已有数据：元数据没抓到，就别拿占位标题覆盖上一轮抓对的那份
        print(f"[出卡] 跳过写入（元数据未取得，保留已有卡）：{card}")
        return 0
    open(card, "w", encoding="utf-8").write("\n".join(L))
    print(f"[出卡] {card}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
