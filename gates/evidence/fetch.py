#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/lit_fulltext.py —— 下 arXiv 全文并转纯文本，供**逐篇通读**

## 为什么必须这一步

用户：「**你必须把论文全部看完才能说结论，否则不可当作结论**」。

⇒ 摘要级阅读在这几个地方**必然出错**（本项目已实测两次）：
* CET：只看摘要会以为"它测了熵"；读全文才知道 `H(B)` 只是理论符号、
  实测 DV 全是 LLM 判题打分（`1145/3806774.3827973` §4.4）。
* `2608.06485`：只看摘要会拿"3–4 倍压缩"当结论，读全文才知道那是**上下文长度**维度的压缩。

## 口径

* 优先 `arxiv.org/html/<id>`（LaTeXML 版，2024 年后基本都有）⇒ 已是正文，去标签即可。
* 回退 `arxiv.org/pdf/<id>` ⇒ 需 pypdf；无则记录"未取得全文"。
* **落盘 + 报字符数**，字符数太少（< 20000）视为"没读到正文"必须标红。
* 🔴 抓不到全文的，一律进 `unread` 列表 ⇒ 这些条目**不许作为结论依据**。

用法：
    $PY tools/lit_fulltext.py --ids 2511.02979 2605.19351
    $PY tools/lit_fulltext.py --list tools/_reading_list.txt
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # gates/evidence/fetch.py → 项目根
DEST = ROOT / "research" / "fulltext"
UA = "Mozilla/5.0 (lit-fulltext; mailto:research@example.org)"
MIN_CHARS = 20000

SEC = re.compile(r"^(?:\d+(?:\.\d+)*)\s+[A-Z][^\n]{2,80}$", re.M)


def get(url: str, n: int = 3) -> bytes | None:
    for i in range(n):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=60).read()
        except Exception as e:
            if i == n - 1:
                print(f"    ⚠️ {type(e).__name__}: {e}")
                return None
            time.sleep(2.0 * (i + 1))
    return None


def html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?is)<math[^>]*alttext=\"([^\"]*)\"[^>]*>.*?</math>", r" \1 ", h)
    h = re.sub(r"(?i)</(p|div|li|h[1-6]|tr|section|figure)>", "\n", h)
    h = re.sub(r"(?i)<br\s*/?>", "\n", h)
    h = re.sub(r"<[^>]+>", "", h)
    h = html.unescape(h)
    h = re.sub(r"[ \t\u00a0]+", " ", h)
    h = re.sub(r"\n\s*\n\s*\n+", "\n\n", h)
    return h.strip()


def fetch(aid: str) -> dict:
    out = {"id": aid}
    b = get(f"https://arxiv.org/html/{aid}")
    if b and len(b) > 3000:
        txt = html_to_text(b.decode("utf-8", "replace"))
        if len(txt) >= MIN_CHARS:
            out.update(src="html", chars=len(txt), text=txt)
            return out
        out["html_chars"] = len(txt)
    # 回退 PDF
    b = get(f"https://arxiv.org/pdf/{aid}")
    if b and b[:4] == b"%PDF":
        try:
            import io
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(b))
            txt = "\n".join(p.extract_text() or "" for p in r.pages)
            out.update(src="pdf", chars=len(txt), text=txt, pages=len(r.pages))
            return out
        except Exception as e:
            out["pdf_err"] = f"{type(e).__name__}: {e}"
    out.update(src=None, chars=0, text="")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="+", default=[])
    ap.add_argument("--list", default=None)
    a = ap.parse_args()

    ids = list(a.ids)
    if a.list:
        ids += [x.strip() for x in Path(a.list).read_text(encoding="utf-8").splitlines()
                if x.strip() and not x.startswith("#")]
    if not ids:
        raise SystemExit("需要 --ids 或 --list")

    DEST.mkdir(parents=True, exist_ok=True)
    # 🔴 必须**合并**旧 manifest，不能覆盖 —— 第一次实现直接 write_text 覆盖，
    #    结果第二次只抓 1 篇就把前 6 篇的记录抹掉了（目录还在，记录没了，且不报错）。
    mpath = DEST / "_manifest.json"
    man: dict = {}
    if mpath.exists():
        try:
            man = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception:
            print("  ⚠️ 旧 manifest 解析失败，将重建（不覆盖已有 .txt）")
            man = {}
    for aid in ids:
        print(f"  ↓ {aid} ...", end=" ", flush=True)
        r = fetch(aid)
        man[aid] = {k: v for k, v in r.items() if k != "text"}
        if r["src"]:
            (DEST / f"{aid}.txt").write_text(r["text"], encoding="utf-8")
            # 抓出小节标题，便于定位（读的时候直接从 §N 进）
            secs = SEC.findall(r["text"])[:40]
            man[aid]["sections"] = secs
            print(f"{r['src']} {r['chars']} 字符  小节 {len(secs)}")
        else:
            print("🔴 未取得全文（不得作为结论依据）")
        time.sleep(1.5)

    (DEST / "_manifest.json").write_text(
        json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    unread = [k for k, v in man.items() if not v.get("src")]
    thin = [k for k, v in man.items() if v.get("src") and v.get("chars", 0) < MIN_CHARS]
    print(f"\n✅ 取到全文 {len(man) - len(unread)} 篇；🔴 未取得 {len(unread)} 篇 {unread}")
    if thin:
        print(f"⚠️ 字符数偏少（<{MIN_CHARS}）{thin} ⇒ 可能只抓到摘要页，需人工确认")
    print(f"→ {DEST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
