# -*- coding: utf-8 -*-
"""消息闸门：所有外界消息（网页、搜索结果、第三方转述、文档里引来的断言）都必须过这里。

为什么单独做一个
----------------
`gates/evidence/gate.py` 管的是「论文/全文/DOI 能不能当证据」，入口是 `--claims` / `--scan-md`；
它有两个够不着的地方，正好是这两天的坑：

1. **未收录域名默认拒**，但拒了之后没有「等用户拍板」的中间状态 —— 用户这次要求是
   **没写进分级表的先拦下来，问过再放**。所以要有 pending 台账。
2. **转述不带链接就绕过扫描**（实测：那份引了 5 个不可采信的文档，`--scan-md` 报「✅ 没有 C 级」）。
   所以这里多一道「无源转述」检查：带引号/带数字的断言行，若既没有 URL、也没有证据标签，
   直接拦。

子命令
------
  audit <md...>            体检文档：URL 分级 + 无源转述 + 未收录域名
  urls <url...>            只查几个 URL 属于哪一级
  pending                  列出等用户拍板的域名
  approve <domain> --level D --note "..."   用户同意后写进 gates/grading.json
  reject  <domain> --note "..."             记一笔「明确不可用」，以后不再问
  tags                     打印允许的证据标签

退出码：0 通过；2 有未收录域名（等拍板）；3 有 C 级；4 有无源转述。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gates" / "evidence"))

import gate as G  # noqa: E402

TIERS = ROOT / "gates" / "grading.json"
PENDING = ROOT / "gates" / "pending" / "unlisted_pending.json"

# 允许的证据标签：写在句子里，声明这句话是什么性质
TAGS = ("【实测】", "【推算】", "【转述·方向】", "【官方自述】", "【意见】", "【事实】")
URL_RE = re.compile(r"https?://[^\s\)\]，。；、\"'`]+", re.I)
# 可能是「引来的断言」的行：带引号，或带数字+单位
QUOTE_RE = re.compile(r"[「“\"]([^」”\"]{6,})[」”\"]")
# 只有在出现「来源性动词」时，才算「引来的断言」；
# 否则正文里的强调引号也会被当成转述（实测：一份正常文档被误报 12 处）
# 只用「归属动词」，且必须出现在引号**前面 12 字内**。
# 不能收进「说/说明/显示」这类日常动词 —— 实测它们会把正文误判成转述
# （「要能说清『这一条…』」「报告『没有 C 级』」都被误报过）。
# 踩过的坑：单字「据」会命中「判**据**预注册」，单字「称」会命中「名称」。
# 所以只用不会误伤的复合词。
SRC_VERB = re.compile(r"(根据|据称|据报|据统计|据了解|宣称|声称|原文|官方|文章|博客"
                      r"|转述|教程|产品说明|数据显示|第三方|某文|某站)")
NUM_RE = re.compile(r"\d+(\.\d+)?\s*(dB|dBFS|%|ms|Hz|kHz|倍|分钟|秒|个|条|次|档)")


def _load_pending():
    if PENDING.exists():
        try:
            return json.loads(PENDING.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"domains": {}, "rejected": {}}


def _save_pending(d):
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _note(dom, src, reason):
    d = _load_pending()
    rec = d["domains"].setdefault(dom, {"first_seen": time.strftime("%Y-%m-%d %H:%M"),
                                        "files": [], "reason": reason, "status": "pending"})
    if src and src not in rec["files"]:
        rec["files"].append(str(src))
    _save_pending(d)


DECL = "证据声明"


def _has_decl(lines, span=40):
    """文档开头有没有「证据声明」。有的话，纯数字类断言按声明的等级处理（不再逐条拦）。

    返回声明的等级（如「实测」「官方自述」），没有声明返回 None。
    """
    import re as _re
    for line in lines[:span]:
        if DECL not in line:
            continue
        # 优先找「均为/默认/一律 【X】」里的那一个（声明句里常同时出现多个标签）
        m = _re.search(r"(?:均为|默认|一律|按)\s*(【[^】]+】)", line)
        if m:
            return m.group(1).strip("【】")
        for tag in TAGS:
            if tag.strip("【】") in line:
                return tag.strip("【】")
    return None


def audit(paths, strict=True):
    """返回：0 通过；2 未收录域名或输入不存在；3 C 级来源；4 无源转述。"""
    tiers = G.load_tiers()
    d = _load_pending()
    rows, bad_c, bad_unknown, bad_unsourced = [], [], [], []
    missing = [str(p) for p in paths if not Path(p).is_file()]
    if missing:
        for m in missing:
            print(f"⛔ 输入不存在：{m}")
        return 2

    for p in paths:
        p = Path(p)
        lines = p.read_text(encoding="utf-8").splitlines()
        declared = _has_decl(lines)
        if declared:
            print(f"（{p.name}：已声明证据等级「{declared}」，纯数字断言按此等级处理）")
        for i, line in enumerate(lines, 1):
            for url in URL_RE.findall(line):
                lvl, hit = G.tier_of(url, tiers)
                rows.append((p.name, i, url, lvl, hit))
                if lvl == "C":
                    bad_c.append((p.name, i, url))
                elif lvl == "?":
                    if hit in d.get("rejected", {}):
                        bad_c.append((p.name, i, url))
                    else:
                        bad_unknown.append((p.name, i, url))
                        _note(G.domain_of(url), p, "未收录")
            # 无源转述：带引号或数字断言，却没有 URL、也没有证据标签
            if not URL_RE.search(line):
                mq = QUOTE_RE.search(line)
                src_claim = bool(mq and SRC_VERB.search(line[max(0, mq.start() - 12):mq.start()]))
                num_claim = bool(NUM_RE.search(line)) and not declared
                has_claim = src_claim or num_claim
                has_tag = any(t in line for t in TAGS)
                if has_claim and not has_tag and not line.lstrip().startswith(("#", ">", "|", "-")):
                    bad_unsourced.append((p.name, i, line.strip()[:70]))

    print("== URL 分级 ==")
    if not rows:
        print("  （没找到 URL）")
    for fn, i, url, lvl, hit in rows:
        mark = {"A": "✅", "B": "🟡", "C": "⛔", "D": "⛔", "?": "❓"}.get(lvl, "?")
        print(f"  {mark} {fn}:{i}  {lvl}  {hit or '未收录'}  {url}")

    if bad_unsourced:
        print("\n== 无源转述（带断言但既无链接也无证据标签）==")
        for fn, i, txt in bad_unsourced:
            print(f"  ⛔ {fn}:{i}  {txt}")
        print(f"  ⇒ 要么补链接、要么加标签：{' / '.join(TAGS)}")

    if bad_unknown:
        print("\n== 未收录域名（已进pending台账，等你拍板）==")
        for fn, i, url in bad_unknown:
            print(f"  ❓ {url}   （{fn}:{i}）")

    n = 0
    if bad_c:
        n = 3
    elif bad_unknown:
        n = 2
    elif bad_unsourced:
        n = 4
    if n == 0:
        print("\n✅ 通过")
    else:
        print("\n⛔ 未通过。未收录的先问，别自己决定。")
    return n


def cmd_urls(a):
    tiers = G.load_tiers()
    for u in a.url:
        lvl, hit = G.tier_of(u, tiers)
        desc = tiers.get(lvl, {}).get("desc", "") if lvl != "?" else "未收录 ⇒ 需先拍板"
        print(f"{lvl}  {G.domain_of(u) or '?'}  {hit or '—'}  {desc}")
    return 0


def cmd_pending(a):
    d = _load_pending()
    if not d["domains"]:
        print("没有pending域名")
        return 0
    for dom, rec in d["domains"].items():
        print(f"{dom}  [{rec['status']}]  {rec['first_seen']}  出现在 {len(rec['files'])} 个文件")
    return 2


def cmd_approve(a):
    tiers = G.load_tiers()
    lvl = a.level.upper()
    assert lvl in "ABCD", "级别只能是 A/B/C/D"
    tiers.setdefault(lvl, {"desc": "", "domains": []})
    if a.domain not in tiers[lvl]["domains"]:
        tiers[lvl]["domains"].append(a.domain)
    TIERS.write_text(json.dumps(tiers, ensure_ascii=False, indent=1), encoding="utf-8")
    d = _load_pending()
    d["domains"].pop(a.domain, None)
    _save_pending(d)
    print(f"已写入 gates/grading.json：{a.domain} → {lvl}（{a.note or '无备注'}）")
    return 0


def cmd_reject(a):
    d = _load_pending()
    d["domains"].pop(a.domain, None)
    d.setdefault("rejected", {})[a.domain] = {"ts": time.strftime("%Y-%m-%d %H:%M"),
                                              "note": a.note or ""}
    _save_pending(d)
    print(f"已记为不可用：{a.domain}")
    return 0


def cmd_tags(a):
    print("允许的证据标签（写在句子里，声明这句话是什么性质）：")
    for t in TAGS:
        print(f"  {t}")
    print("\n规则：带引号或带数字的断言行，必须二选一 ——")
    print("  1) 给 URL（闸门按域名分级）")
    print("  2) 给标签（并保证标签为真：实测=本项目跑出来的数字）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="消息闸门：外界消息一律先过这里")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("audit")
    s.add_argument("md", nargs="+")
    s.set_defaults(fn=lambda a: audit(a.md))

    s = sub.add_parser("urls")
    s.add_argument("url", nargs="+")
    s.set_defaults(fn=cmd_urls)

    s = sub.add_parser("pending")
    s.set_defaults(fn=cmd_pending)

    s = sub.add_parser("approve")
    s.add_argument("domain")
    s.add_argument("--level", required=True)
    s.add_argument("--note", default="")
    s.set_defaults(fn=cmd_approve)

    s = sub.add_parser("reject")
    s.add_argument("domain")
    s.add_argument("--note", default="")
    s.set_defaults(fn=cmd_reject)

    s = sub.add_parser("tags")
    s.set_defaults(fn=cmd_tags)

    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
