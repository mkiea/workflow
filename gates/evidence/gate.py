# -*- coding: utf-8 -*-
r"""tools/lit_hardgate.py —— 硬闸门：**没过闸的断言，不许写成结论**

## 为什么要有这个（2026-11-15，用户：「你去做个硬闸门」）

同一天栽了四次，全是「拿没核实的东西当结论」：
  ① 用歌的**前奏**判声码器坏（判据材料不含目标信号）
  ② `ref_audit` 首跑没做阳性对照
  ③ 共振峰量具 α=1 往返就走样，却拿它判工具无效
  ④ **「共 1,544 条录音」这个数字论文全文里根本没有**，来源是一次 AI 摘要

前三件是量具问题（已进 `W-2026-11-15-1`），第四件是**引用**问题。
前三条可以靠「先做无操作对照」挡；第四条靠这个闸门挡。

## 闸门判什么（零 LLM、零网络、确定性）

### 轨道 A：论文断言
一条断言过关，必须同时满足：
1. **全文在产线目录里**（`research/fulltext/<id>.txt`），且字符数 ≥ `--min-chars`（默认 20000）
   —— 字符数太少 = 只拿到摘要，`lit_fulltext.py` 的口径。
2. **`quote` 非空**（原句）—— 空 = 摘要级 = 直接拒。
3. **`quote` 能在全文里逐字找到**（归一化后子串匹配）。
   —— 找不到直接 FAIL，并给出最接近的窗口，方便我改引用而不是改结论。

### 轨道 B：消息/事实
一条事实过关，必须：
1. `source_url` 的域名在 `--tiers` 表里是 **A 或 B**；
2. 声明的 `tier` **不能高于**实测 tier（不许自我升级）；
3. C 级（SEO / 厂商软文 / **自述 AIGC 生成** / 链接失效的二手转述）**一律不能当证据**。

### 轨道 C：非论文证据（网页 / 条款 / LICENSE / 数据集卡）
`track: "web"` —— 2026-11-15 补。原因：条款页与数据集卡**不是论文**，`lit_fulltext` 管不到，
但它们常是「能不能用」这类结论的唯一依据（绮萱禁训练、LEM 允许训练，都来自这类页面）。
实测教训：`magichub.com` 数据集页 404 后，那条「NC-ND」判定当场失去一手依据。

过关必须：① 域名 A/B 级 ② `quote` 非空 ③ **`research/snapshots/` 里有本地快照** ④ quote 能在快照里逐字查到。
快照用 `--snapshot <URL>` 生成（存 `research/snapshots/<slug>.txt`，含 source 与 fetched_at）。
⚠️ 抓不到就**报失败**，不存空壳——被 Cloudflare 挡的站点（如 `bluearchive.jp`）需人工存证。

### `--fetch` / `--snapshot`
论文全文缺失走 `lit_fulltext.py` 补；网页证据缺失走 `--snapshot` 补。**闸门与产线是同一条路。**

## 用法

    # 判一组断言（JSON）
    $PY tools/lit_hardgate.py --claims research/claims_1115.json

    # 缺全文时先走产线补齐，再判
    $PY tools/lit_hardgate.py --claims research/claims_1115.json --fetch

    # 扫一份 md，列出所有 C 级来源
    $PY tools/lit_hardgate.py --scan-md research/调研-童声参考源与社区做法-2026-11-15.md

    # 自检（三种材料：应当过 / 应当不过）
    $PY tools/lit_hardgate.py --selftest

## 边界（跑前写死）

* ⛔ 本脚本**不判断「说得对不对」**，只判断「这句话是不是真的出自那里」。
  引对了但论文本身错 —— 不归它管。
* ⛔ 归一化会吞掉空白、引号体、破折号体、全半角差异；**数字不归一**（1,544 ≠ 1544 会被判不同，
  这是故意的：今天那个错数正是靠这个被抓住的）。
* ⛔ 退出码：0 = 全过；1 = 有条目被拦；2 = 输入本身有问题。
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import subprocess
import sys
import unicodedata
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # gates/evidence/gate.py → 项目根
FULLTEXT = ROOT / "research" / "fulltext"
TIERS_FILE = ROOT / "gates" / "grading.json"      # 2026-11-22 合并到gates/

# 默认分级（可被 plan/source_grading.json 覆盖）
DEFAULT_TIERS = {
    "A": {
        "desc": "一手可核：官方域名 / 期刊 / 数据集官方页 / 论文本体",
        "domains": [
            "arxiv.org", "doi.org", "api.crossref.org", "api.openalex.org",
            "commonvoice.mozilla.org", "mozilladatacollective.com",
            "data.baai.ac.cn", "bluearchive.jp", "magichub.com",
            "pubs.aip.org", "sciencedirect.com", "ieeexplore.ieee.org",
            "aclanthology.org", "openreview.net", "nature.com",
        ],
    },
    "B": {
        "desc": "二手可交叉：百科 / 聚合站，需多源一致",
        "domains": ["moegirl.org.cn", "zh.moegirl.org.cn", "moegirl.uk",
                    "wikipedia.org", "hpoi.net", "animegoclub.com"],
    },
    "D": {
        "desc": "实践线索（视频/短视频/社交平台）：可提供「怎么练」的思路，**永不作证据**；须进 gates/clue_ledger.md 并标注验证状态",
        "domains": [
            "bilibili.com", "douyin.com", "iesdouyin.com", "xiaohongshu.com",
            "kuaishou.com", "weibo.com", "tieba.baidu.com", "youtube.com",
            "youtu.be", "tiktok.com", "mp.weixin.qq.com", "x.com", "twitter.com",
        ],
    },
    "C": {
        "desc": "不可作证据：SEO 站 / 厂商软文 / 自述 AIGC 生成 / 失效转述",
        "domains": [
            "blog.gitcode.com", "hqwc.cn", "flowpixai.com", "voxbooster.com",
            "hypeart.ai", "yeyulingfeng.com", "selectdataset.com",
            "global-datasets.com", "csdn.net", "zhihu.com",
        ],
    },
}


def load_tiers() -> dict:
    if TIERS_FILE.exists():
        try:
            return json.loads(TIERS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return DEFAULT_TIERS


def domain_of(url: str) -> str:
    m = re.match(r"^https?://([^/]+)", url.strip(), re.I)
    if not m:
        return ""
    host = m.group(1).lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def tier_of(url: str, tiers: dict) -> tuple[str, str]:
    """返回 (级别, 命中的域名)。未收录 ⇒ ('?', '')。"""
    host = domain_of(url)
    if not host:
        return "?", ""
    for lvl in ("A", "B", "C", "D"):
        for d in tiers.get(lvl, {}).get("domains", []):
            if host == d or host.endswith("." + d):
                return lvl, d
    return "?", ""


# ---------------- 归一化 ----------------

_PUNCT_MAP = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " ",
    "\u3000": " ",
}


def norm(s: str) -> str:
    """只吞空白/引号/破折号/全半角。**数字不归一**——故意的。"""
    s = unicodedata.normalize("NFKC", s)
    for a, b in _PUNCT_MAP.items():
        s = s.replace(a, b)
    s = re.sub(r"\s+", "", s)
    return s.lower()


# ---------------- 轨道 A ----------------

ALIAS_FILE = FULLTEXT / "_ALIASES.json"


def _load_aliases() -> dict:
    """DOI → [PMC/arXiv 别名]。同一篇论文常有多个标识，只按 DOI 找文件名会误判"未取全文"。"""
    if not ALIAS_FILE.exists():
        return {}
    try:
        return json.loads(ALIAS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def fulltext_path(pid: str) -> Path:
    """优先同名文件；找不到时按别名表逐个试，返回第一个存在的。"""
    direct = FULLTEXT / f"{pid.replace('/', '_')}.txt"
    if direct.exists():
        return direct
    for alt in _load_aliases().get(pid, []):
        p = FULLTEXT / f"{str(alt).replace('/', '_')}.txt"
        if p.exists():
            return p
    return direct                      # 都不存在时返回原名，便于报错说清找的是哪个


def find_quote(quote: str, body: str) -> tuple[bool, str]:
    """归一化后子串匹配。失败时给最接近的窗口。"""
    q = norm(quote)
    b = norm(body)
    if not q:
        return False, "quote 为空"
    if q in b:
        return True, ""
    # 用 quote 里最长的连续片段当锚，定位候选窗口再比
    best = ("", 0.0)
    for anchor_len in (24, 16, 10):
        for i in range(0, max(1, len(q) - anchor_len + 1)):
            a = q[i:i + anchor_len]
            pos = b.find(a)
            if pos < 0:
                continue
            lo = max(0, pos - i)
            win = b[lo:lo + len(q) + 40]
            ratio = _lcs_ratio(q, win)
            if ratio > best[1]:
                best = (win, ratio)
            break
        if best[1] >= 0.85:
            break
    if not best[0]:
        return False, "全文里找不到该片段（连锚点都没有）"
    return False, f"最接近的原文（相似 {best[1]:.2f}）：「{best[0][:220]}」"


def _lcs_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    # 抽样 LCS，避免长文本 O(nm) 爆内存
    import difflib
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sm.ratio()


def check_paper_claim(c: dict, min_chars: int, fetch: bool, out: list) -> bool:
    pid = str(c.get("id", "")).strip()
    if not pid:
        out.append(("FAIL", "?", "缺 id"))
        return False
    fp = fulltext_path(pid)
    if not fp.exists() and fetch:
        _run_fulltext([pid])
    if not fp.exists():
        out.append(("FAIL", pid, f"全文不在产线目录（{fp.relative_to(ROOT)}）⇒ 未精读，不许当结论"))
        return False
    body = fp.read_text(encoding="utf-8", errors="replace")
    if len(body) < min_chars:
        out.append(("FAIL", pid, f"全文仅 {len(body)} 字符 < {min_chars} ⇒ 视为只拿到摘要"))
        return False
    quote = str(c.get("quote", "") or "")
    if not quote.strip():
        out.append(("FAIL", pid, "没给原句 ⇒ 摘要级，不许当结论"))
        return False
    ok, why = find_quote(quote, body)
    if ok:
        out.append(("PASS", pid, f"原句可查（全文 {len(body)} 字符）"))
        return True
    out.append(("FAIL", pid, f"原句查不到：{why}"))
    return False


def _run_fulltext(ids: list[str], chunk: int = 3, per_call_sec: int = 300) -> None:
    """分批调产线。单次调用塞太多会被内部超时截断（2026-11-15 实测：11 篇一起跑只成了 3 篇）。"""
    script = ROOT / "gates" / "evidence" / "fetch.py"
    if not script.exists():
        return
    for i in range(0, len(ids), chunk):
        part = ids[i:i + chunk]
        try:
            subprocess.run([sys.executable, str(script), "--ids", *part],
                           cwd=str(ROOT), timeout=per_call_sec,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


# ---------------- 轨道 B ----------------

def check_message_claim(c: dict, tiers: dict, out: list) -> bool:
    url = str(c.get("source_url", "") or "")
    claim = str(c.get("fact", "") or "")[:46]
    if not url:
        out.append(("FAIL", "?", f"没给 source_url：{claim}"))
        return False
    actual, hit = tier_of(url, tiers)
    declared = str(c.get("tier", "") or "").upper()
    if actual == "?":
        out.append(("FAIL", domain_of(url), f"域名未分级（{domain_of(url)}）⇒ 先补 plan/source_grading.json"))
        return False
    if actual == "D":
        out.append(("FAIL", domain_of(url),
                    f"D 级实践线索（命中 {hit}）：不得作证据；"
                    f"请写入 gates/clue_ledger.md 并标注「未验证/已验证」"))
        return False
    if actual == "C":
        out.append(("FAIL", domain_of(url), f"C 级不可作证据（命中 {hit}）：{claim}"))
        return False
    order = {"A": 2, "B": 1}
    if declared and order.get(declared, 9) > order.get(actual, 0):
        out.append(("FAIL", domain_of(url), f"自我升级：声明 {declared}，实测 {actual}"))
        return False
    if actual == "B" and not c.get("cross_checked"):
        out.append(("FAIL", domain_of(url), "B 级必须给 cross_checked（≥2 个独立来源）"))
        return False
    out.append(("PASS", domain_of(url), f"{actual} 级{('（' + hit + '）') if hit else ''}"))
    return True


def scan_md(path: Path, tiers: dict) -> list[tuple]:
    rows = []
    txt = path.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(r"https?://[^\s)\]\`'\"]+", txt):
        url = m.group(0)
        lvl, hit = tier_of(url, tiers)
        if lvl in ("C", "?"):
            rows.append((lvl, domain_of(url) or url, f"第 {txt[:m.start()].count(chr(10)) + 1} 行"))
    return rows


# ---------------- 非论文证据：网页快照 ----------------
# 为什么需要：条款页 / 数据集卡 / LICENSE 文件**不是论文**，`lit_fulltext` 管不到，
# 但它们常是「能不能用」这类结论的唯一依据。
# 2026-11-15 实测教训：`magichub.com` 的数据集页 404 了，"NC-ND" 判定当场失去一手依据。
# ⇒ 规则：引用网页必须有**本地快照**，且 quote 能在快照里逐字查到。

SNAP_DIR = ROOT / "research" / "snapshots"


def _slug(url: str) -> str:
    s = re.sub(r"^https?://", "", url.strip())
    s = re.sub(r"[^\w.\-]+", "_", s)
    return s[:120]


def snapshot_path(url: str) -> Path:
    return SNAP_DIR / f"{_slug(url)}.txt"


def fetch_snapshot(url: str) -> tuple[bool, str]:
    """抓网页正文落盘（去标签）。返回 (成功, 说明)。"""
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (research-gate/1.0)",
            "Accept": "text/html,application/xhtml+xml,text/plain,*/*",
        })
        with urllib.request.urlopen(req, timeout=45) as f:
            raw = f.read()
        enc = "utf-8"
        ctype = f.headers.get_content_charset()
        if ctype:
            enc = ctype
        txt = raw.decode(enc, errors="replace")
    except Exception as e:
        return False, f"抓取失败 {type(e).__name__}: {e}"

    if "<" in txt[:400] and ">" in txt[:400]:
        t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", txt, flags=re.S | re.I)
        t = re.sub(r"<[^>]+>", " ", t)
        t = html_lib.unescape(t)
    else:
        t = txt                                   # 纯文本（如 LICENSE / raw 文件）
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t).strip()

    if len(t) < 200:
        return False, f"正文过短（{len(t)} 字符），可能被挡或需登录"

    p = snapshot_path(url)
    p.write_text(f"# source: {url}\n# fetched_at: {datetime.now().isoformat(timespec='seconds')}\n\n{t}",
                 encoding="utf-8")
    return True, f"{p.relative_to(ROOT)}（{len(t)} 字符）"


def check_web_claim(c: dict, tiers: dict, out: list) -> bool:
    """非论文证据：域名必须 A/B 级，且 quote 必须能在本地快照里逐字查到。"""
    url = str(c.get("source_url", "") or "")
    claim = str(c.get("fact", "") or "")[:46]
    quote = str(c.get("quote", "") or "")
    if not url:
        out.append(("FAIL", "?", f"没给 source_url：{claim}"))
        return False
    actual, hit = tier_of(url, tiers)
    if actual in ("C", "?"):
        out.append(("FAIL", domain_of(url) or url, f"{actual} 级不可作证据：{claim}"))
        return False
    if not quote.strip():
        out.append(("FAIL", domain_of(url), f"没给 quote ⇒ 转述级，不许当原话：{claim}"))
        return False
    sp = snapshot_path(url)
    if not sp.exists():
        out.append(("FAIL", domain_of(url), f"无本地快照（跑 --snapshot 补）：{sp.name}"))
        return False
    body = sp.read_text(encoding="utf-8", errors="replace")
    ok, why = find_quote(quote, body)
    if ok:
        out.append(("PASS", domain_of(url), f"{actual} 级且原话可查（快照 {len(body)} 字符）"))
        return True
    out.append(("FAIL", domain_of(url), f"原话在快照里查不到：{why}"))
    return False


# ---------------- 覆盖强制：文档里引的每篇都得在产线里 ----------------

ARXIV_RE = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?(?![\d.])")
DOI_RE = re.compile(r"(?<![\w.])(10\.\d{4,9}/[^\s)\]\`'\"，。、；（）]+)")

# 同一行出现这些词 ⇒ 该 ID 是在「声明不引」，不算引用遗漏。
# 例：「⚠️ `2610.11437` 无 HTML 版，抓不到全文 ⇒ 本篇不引它」
NOCITE_MARKERS = ("未引", "不引", "#nocite", "未取得全文", "抓不到全文", "线索级", "只能算线索")


def scan_ids(paths: list[Path]) -> dict:
    """抽 arXiv ID / DOI，核对是否已在产线目录（research/fulltext/）。"""
    seen: dict[str, dict] = {}
    for p in paths:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for kind, rx in (("arxiv", ARXIV_RE), ("doi", DOI_RE)):
            for m in rx.finditer(txt):
                raw = m.group(1).rstrip(".,;:")
                rec = seen.setdefault(raw, {"kind": kind, "files": set(), "lines": set(),
                                            "nocite": False})
                rec["files"].add(p.name)
                line_no = txt[:m.start()].count("\n") + 1
                rec["lines"].add(line_no)
                # 看该 ID 所在整行有没有排除标记
                ls = txt.rfind("\n", 0, m.start()) + 1
                le = txt.find("\n", m.end())
                line = txt[ls: le if le > 0 else len(txt)]
                if any(k in line for k in NOCITE_MARKERS):
                    rec["nocite"] = True

    for pid, rec in seen.items():
        fp = fulltext_path(pid)
        rec["covered"] = fp.exists()
        rec["chars"] = len(fp.read_text(encoding="utf-8", errors="replace")) if rec["covered"] else 0
        rec["min_ok"] = rec["chars"] >= 20000
    return seen


def coverage_report(seen: dict, fetch: bool, min_chars: int) -> int:
    # 声明不引的单独列，不参与覆盖判定
    nocite = {k: v for k, v in seen.items() if v.get("nocite") and not (v["covered"] and v["min_ok"])}
    live = {k: v for k, v in seen.items() if k not in nocite}
    miss = {k: v for k, v in live.items() if not (v["covered"] and v["min_ok"])}

    print(f"文档里出现过 {len(seen)} 个 ID（其中 {len(nocite)} 个已声明「不引」）；"
          f"**过产线的 {len(live) - len(miss)} 个；没过的 {len(miss)} 个**\n")
    if nocite:
        print("已声明不引（不计入覆盖）：")
        for k in nocite:
            print(f"  ⛔ {k}")
        print()
    if miss and fetch:
        ids = list(miss)
        print(f"→ 调产线补 {len(ids)} 篇：{ids}\n")
        _run_fulltext(ids)
        for pid in ids:
            fp = fulltext_path(pid)
            if fp.exists():
                n = len(fp.read_text(encoding="utf-8", errors="replace"))
                miss[pid]["covered"] = True
                miss[pid]["chars"] = n
                miss[pid]["min_ok"] = n >= min_chars
        miss = {k: v for k, v in miss.items() if not (v["covered"] and v["min_ok"])}

    if miss:
        print(f"{'ID':<30}{'在哪些文档':<40}状态")
        for pid, v in sorted(miss.items(), key=lambda x: -len(x[1]["files"])):
            where = "、".join(sorted(v["files"]))[:38]
            st = "文件在但太短(%d)" % v["chars"] if v["covered"] else "未取全文"
            print(f"{pid:<30}{where:<40}{st}")
    else:
        print("✅ 全部已在产线里，可用作结论依据。")

    # 落盘覆盖台账
    reg = ROOT / "plan" / "literature_coverage.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_by": "tools/lit_hardgate.py --scan-ids",
        "n_ids": len(seen),
        "n_covered": len(seen) - len(miss),
        "n_missing": len(miss),
        "items": {k: {"kind": v["kind"], "covered": v["covered"], "chars": v["chars"],
                      "files": sorted(v["files"])} for k, v in seen.items()},
    }
    reg.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n台账 → {reg.relative_to(ROOT)}")
    return 0 if not miss else 1


# ---------------- 自检 ----------------

SELFTEST = [
    # (期望, 轨道, 载荷, 说明)
    ("PASS", "paper", {"id": "SELFTEST", "quote": "硬闸门自检锚点字符串"}, "应当通过"),
    ("FAIL", "paper", {"id": "SELFTEST", "quote": ""}, "空原句应拒"),
    ("FAIL", "paper", {"id": "SELFTEST", "quote": "这句话原文里绝对没有ZXQV"}, "伪造原句应拒"),
    ("FAIL", "paper", {"id": "NOPE-0000.00000", "quote": "x"}, "无全文应拒"),
    ("PASS", "msg", {"fact": "官方页", "source_url": "https://bluearchive.jp/fankit/guidelines", "tier": "A"}, "官方域名应过"),
    ("FAIL", "msg", {"fact": "博客", "source_url": "https://blog.gitcode.com/x", "tier": "A"}, "C 级自我升级应拒"),
    ("FAIL", "msg", {"fact": "无 URL", "source_url": ""}, "缺 URL 应拒"),
]


def selftest(min_chars: int) -> int:
    tiers = load_tiers()
    FULLTEXT.mkdir(parents=True, exist_ok=True)
    fp = fulltext_path("SELFTEST")
    body = ("硬闸门自检锚点字符串" + "填充正文以越过字符数阈值。" * 2000)
    fp.write_text(body, encoding="utf-8")

    bad = 0
    print(f"{'期望':<6}{'实得':<6}{'轨道':<7}说明")
    for expect, track, payload, why in SELFTEST:
        out: list = []
        if track == "paper":
            got = check_paper_claim(payload, min_chars, False, out)
        else:
            got = check_message_claim(payload, tiers, out)
        actual = "PASS" if got else "FAIL"
        mark = "✅" if actual == expect else "❌"
        print(f"{expect:<6}{actual:<6}{track:<7}{mark} {why}  {out[0][2] if out else ''}")
        if actual != expect:
            bad += 1
    # 🔴 沙箱的「安全删除」钩子会拦 unlink（实测 SHFileOperationW 0x78）⇒ 不能让它把自检判成失败
    try:
        fp.unlink(missing_ok=True)
    except OSError as e:
        print(f"  （临时文件未删除：{type(e).__name__}，不影响判定）")
    print(f"\n自检：{len(SELFTEST) - bad}/{len(SELFTEST)} 符合预期")
    return 0 if bad == 0 else 1


# ---------------- 主流程 ----------------

POLICY_TEXT = """
精读闸门 · 用途路由（2026-11-22 增，用户要求：给"不确定的经验/习惯术语"一个明确出路）

A 级（论文/官方/数据集官方页）
  可作证据。前提：全文在 research/fulltext/ 且 ≥ min-chars；quote 逐字可查。

B 级（百科/聚合站/新闻转述）
  可作线索；作证据须 cross_checked（≥2 个独立来源），且**不得当原文引**。

C 级（SEO 站/厂商软文/自述 AIGC/失效转述）
  一律不可作证据。看到就换源，不要试图"交叉验证"一个软文。

D 级（视频/短视频/社交平台/公众号：bilibili、抖音、小红书、快手、微博、YouTube、公众号…）
  用途**只有一个**：确认「行话与经验」指的是什么，并生成可验证的假设。
  ✅ 允许：① 不确定的术语/习惯说法（如"夹子音""气口""黏糊""抬软腭"）去 D 级看它到底指什么；
           ② 找"别人怎么设参数/配比"的候选值（当作待验证假设）；
           ③ 找反例与失败经验。
  ⛔ 禁止：把 D 级的说法写进结论段；把它当"文献里发现"；直接照抄其 API/参数。
  📌 强制：每条进 gates/clue_ledger.md（来源→声称→怎么验→现状）。
  🔼 升级：要么找到 A/B 级来源，要么我们自己实测复现（附脚本+数字）。
"""

CLUE_TEMPLATE = """## L-YYYY-MM-DD-N ｜一句话标题
- **来源**：平台 + 链接（D 级）
- **声称**：（只写它到底说了什么，不加解释）
- **怎么验**：（具体到指标/脚本/对照）
- **现状**：未验证 / 已验证 / 已验证否（附数字）
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claims", help="断言 JSON：论文条目需 id/quote；消息条目需 fact/source_url")
    ap.add_argument("--scan-md", help="扫一份 md，列出 C 级/未分级域名")
    ap.add_argument("--scan-ids", nargs="+", metavar="MD",
                    help="强制覆盖检查：抽这些 md 里的 arXiv ID/DOI，逐个核对是否已过产线")
    ap.add_argument("--snapshot", nargs="+", metavar="URL",
                    help="给网页证据（条款/license/数据集卡）存本地快照，供 --claims 的 web 轨核验")
    ap.add_argument("--fetch", action="store_true", help="缺全文时先调 lit_fulltext.py 补齐")
    ap.add_argument("--min-chars", type=int, default=20000)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--policy", action="store_true", help="打印四级用途路由（含 D 级的合法用法）")
    ap.add_argument("--tier", help="查一个 URL 属于哪一级、允许怎么用")
    ap.add_argument("--clue-template", action="store_true", help="打印线索台账条目的模板")
    # 2026-12-02：闸门原来只回答"证据在不在"（存在性），不回答"这是不是我们要的结论"。
    # --consensus 收一组**独立探针**的判断，只有当多数派收敛时才放行；
    # 样本不足判"不足"（不等于通过），分裂判"不稳"（断言过强或只在局部成立）。
    ap.add_argument("--consensus", metavar="VOTES",
                    help='多探针投票 JSON：[["是",1],["否",0.5],...] 或 @votes.json')
    ap.add_argument("--consensus-min-n", type=int, default=3)
    ap.add_argument("--consensus-agree", type=float, default=0.75)
    a = ap.parse_args()

    if a.selftest:
        return selftest(a.min_chars)

    if a.consensus:
        import json as _json
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parent))
        from consensus import consensus as _cons
        raw = a.consensus
        if raw.startswith('@'):
            raw = Path(raw[1:]).read_text(encoding='utf-8')
        votes = _json.loads(raw)
        v = _cons(votes, a.consensus_min_n, a.consensus_agree)
        print(_json.dumps(v.as_dict(), ensure_ascii=False, indent=1))
        # 只有"可信"才算通过；"不足"和"不稳"一律放行失败（不足 ≠ 通过）
        return 0 if v.verdict == '可信' else 1

    if a.policy:
        print(POLICY_TEXT.strip())
        return 0

    if a.clue_template:
        print(CLUE_TEMPLATE.strip())
        return 0

    if a.tier:
        tiers = load_tiers()
        lvl, hit = tier_of(a.tier, tiers)
        desc = (tiers.get(lvl) or {}).get("desc", "未收录 ⇒ 先补 plan/source_grading.json")
        print(f"{a.tier}\n  级别: {lvl}（命中 {hit or '—'}）\n  说明: {desc}")
        if lvl == "D":
            print("  ⇒ 只能进 gates/clue_ledger.md，写「来源→声称→怎么验→现状」；不得作证据。")
        elif lvl == "C":
            print("  ⇒ 不可作证据，换源。")
        elif lvl == "B":
            print("  ⇒ 作证据须 cross_checked（≥2 独立来源），不得当原文引。")
        elif lvl == "A":
            print("  ⇒ 可作证据，但仍需全文在 research/fulltext/ 且 quote 逐字可查。")
        else:
            print("  ⇒ 未收录：先补 plan/source_grading.json，闸门按拒处理。")
        return 0

    tiers = load_tiers()

    if a.snapshot:
        bad = 0
        for u in a.snapshot:
            ok, msg = fetch_snapshot(u)
            print(f"{'✅' if ok else '🔴'} {u}\n   {msg}")
            bad += int(not ok)
        return 0 if bad == 0 else 1

    if a.scan_ids:
        paths: list[Path] = []
        for p in a.scan_ids:
            q = Path(p) if Path(p).is_absolute() else ROOT / p
            if q.is_dir():
                paths += sorted(q.glob("*.md"))
            elif q.exists():
                paths.append(q)
        if not paths:
            print("没有可扫的文件")
            return 2
        return coverage_report(scan_ids(paths), a.fetch, a.min_chars)

    if a.scan_md:
        p = Path(a.scan_md)
        if not p.is_absolute():
            p = ROOT / p
        rows = scan_md(p, tiers)
        if not rows:
            print(f"✅ {p.name}：没有 C 级/未分级域名")
            return 0
        print(f"🔴 {p.name}：{len(rows)} 处不可作证据的来源")
        for lvl, host, where in rows:
            print(f"   [{lvl}] {host:<28} {where}")
        return 1

    if not a.claims:
        ap.print_help()
        return 2

    cp = Path(a.claims)
    if not cp.is_absolute():
        cp = ROOT / cp
    try:
        data = json.loads(cp.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"输入读不了：{e}")
        return 2
    items = data if isinstance(data, list) else data.get("claims", [])
    if not items:
        print("输入里没有条目")
        return 2

    out: list = []
    npass = 0
    for c in items:
        track = str(c.get("track", "")).lower()
        if not track:
            track = "paper" if c.get("id") else "msg"
        if track == "paper":
            ok = check_paper_claim(c, a.min_chars, a.fetch, out)
        elif track == "web":
            ok = check_web_claim(c, tiers, out)
        else:
            ok = check_message_claim(c, tiers, out)
        npass += int(ok)

    print(f"{'结果':<6}{'对象':<28}说明")
    for st, who, why in out:
        flag = "✅" if st == "PASS" else "🔴"
        print(f"{flag}{st:<5}{str(who)[:27]:<28}{why}")

    nfail = len(out) - npass
    print(f"\n过闸 {npass}/{len(out)}；被拦 {nfail}")
    if nfail:
        print("⛔ 被拦的条目**不许**写进结论段。改引用，或者把它降级成「待读线索」。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
