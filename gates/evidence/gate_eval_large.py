"""大规模评估：用可自动标注的构造，测整条产线各段的正确率。

为什么要大样本（用户 2026-12-02）：「小样本不可信」。
16 个例子只能暴露"设计有没有硬伤"，给不出正确率。这里用**标签客观**的方式扩到几百例：

  ① 同卡正例    卡片自己的 §7 首句 → 对同一张卡应当"可信"
  ② 跨卡负例    拿 A 卡的结论当 B 卡的用法 → 天然错配，应当"拦"
  ③ 改数字负例  把卡里一个真数字改掉 → 应当"拦"
  ④ 塞对象负例  往正例里注入 Qwen2.5 → 应当"拦"
  ⑤ 卡片忠实度  §6 里的数字是否真出现在本地全文 → 验"搜索→全文→卡片"这一段

为什么这四种能自动标注：①②③④ 的对错由构造决定，不需要我判断；
⑤ 用全文检索，也是客观的。**交叉卡之间结论雷同**会让②变成标签噪声，所以单列出来报。

口径（先说怎么数）：按**例子**算，不按卡片算；每类各自报召回；失败逐条留档。
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from card_audit import audit, parse_sections          # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CARDS = ROOT / 'research' / 'paper_cards'
FULLTEXT = ROOT / 'research' / 'fulltext'
REFS = ROOT / 'data' / 'refs'
N_CROSS = 5            # 每张卡配 5 条跨卡负例
SEED = 20261202


def _clean(t: str) -> str:
    t = re.sub(r'\s+', ' ', re.sub(r'[>|*#`]', ' ', t)).strip()
    return t


def _first(text: str, n: int = 90) -> str:
    return _clean(text)[:n]


def _is_ordinal(s: str, m: re.Match) -> bool:
    """`2.` / `3、` 这类是列表序号，不是结论里的数字。

    2026-12-02 抓到的构造 bug：LUMEN 那张卡的 §7 首句末尾是 `2. 「多智能体…`，
    `_perturb_number` 把序号 2 改成 19，而 19 在卡里本来就有（`$19–$29`）⇒
    这条"负例"其实没有任何假数字，闸门放行它是对的。
    """
    raw = m.group(1)
    if len(raw) > 2 or '.' in raw:
        return False
    nxt = s[m.end():m.end() + 1]
    prev = s[:m.start()].rstrip()[-1:] if m.start() else ''
    if nxt in ('.', '、', '．', ')'):
        return True
    return prev in ('', '\n') and len(raw) == 1


def _perturb_number(s: str, taken: str = '') -> str | None:
    """把一个百分比/小数改掉，构造"编数字"。

    两条硬要求（2026-12-02 修）：改出来的数字必须是**新的**——
      ① 不能等于原串里已有的数字（否则等于没改）
      ② 不能出现在 `taken`（卡片全文）里（否则"假数字"本来就在卡里，
         闸门放行它是正确行为，这条负例的标签是错的）

    只做到①会让 10/63 的样本变成错标签（`+17` 撞上的小整数在正文里到处都有），
    所以②必须由调用方把卡片全文传进来。
    """
    orig = {m.group(0) for m in re.finditer(r'\d+(?:\.\d+)?%?', s)}
    ms = list(re.finditer(r'(\d+(?:\.\d+)?)(%)?', s))
    for m in reversed(ms):          # 从后往前改，避免位移
        raw = m.group(1)
        if len(raw) >= 4 and m.group(2) is None and '.' not in raw:
            continue                # 跳过 2607 这类编号
        if _is_ordinal(s, m):
            continue                # 跳过列表序号
        try:
            val = float(raw)
        except ValueError:
            continue
        pct = m.group(2) or ''      # 百分号要保留，别一改就把 % 吃掉
        cands = []
        for k in (17, 23, 31, 43, 59):
            cands.append(f'{val * 1.37 + 11:.1f}' if '.' in raw else f'{int(val) + k}')
        for new in cands:
            if new in orig:
                continue
            if taken and re.search(r'(?<![\d.])' + re.escape(new) + r'(?![\d])', taken):
                continue            # 卡里本来就有这个数 ⇒ 造不出"假"的
            return s[:m.start()] + new + pct + s[m.end():]
    return None


def _num_tokens(s: str) -> list[str]:
    return [m.group(0) for m in re.finditer(r'\d+(?:\.\d+)?%?', s)]


def _find_fulltext(md: str) -> Path | None:
    m = re.search(r'(?:fulltext|data/refs)/([^\s|`]+)', md)
    if not m:
        return None
    name = m.group(1).strip()
    for base in (FULLTEXT, REFS, FULLTEXT.parent / 'fulltext'):
        p = base / name
        if p.exists():
            return p
        for alt in base.glob(name.replace('.txt', '.*')):
            if alt.is_file():
                return alt
    return None


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--scorer', default='ngram', choices=['ngram', 'embed'])
    ap.add_argument('--thresh', type=float, default=None)
    ARGS = ap.parse_args()
    cards = sorted(CARDS.glob('*.md'))
    rng = random.Random(SEED)

    pos, cross, numneg, objneg = [], [], [], []
    fidelity = {'checked': 0, 'hit': 0, 'miss': [], 'no_fulltext': 0}

    parsed = {}
    for c in cards:
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) < 25:
            continue
        parsed[c] = {'md': md, 'sec': sec, 's7': s7}

    keys = sorted(parsed)
    print(f'可用卡片 {len(keys)}（有 §7 的）')

    # ① 同卡正例
    for c in keys:
        pos.append((c, parsed[c]['s7'], '同卡正例'))

    # ② 跨卡负例
    for c in keys:
        others = [x for x in keys if x != c]
        for o in rng.sample(others, min(N_CROSS, len(others))):
            cross.append((c, parsed[o]['s7'], '跨卡负例'))

    # ③④ 基于正例派生
    # 🔴 2026-12-02 诊断（neg_label_diag.py）发现这两支的标签有一成多是错的，根因都在构造：
    #    改数字：`+17` 撞上的小整数（18~200）在正文里到处都是 ⇒ 假数字本来就在卡里，
    #            闸门放行它是对的。10/63 属此类 ⇒ 构造时就要拿卡片全文验一遍。
    #    塞对象：注入 Qwen2.5，但 6/71 张卡自己就拿 Qwen2.5 当基线 ⇒ 那句话不是错配。
    #            改为：这张卡本来就提到 Qwen2.5 的，直接不用它当负例。
    dropped_num = dropped_obj = 0
    for c in keys:
        s7 = parsed[c]['s7']
        flat = re.sub(r'\s+', '', parsed[c]['md'])
        p = _perturb_number(s7, taken=flat)
        if p:
            numneg.append((c, p, '改数字负例'))
        else:
            dropped_num += 1
        if 'qwen2.5' in flat.lower():
            dropped_obj += 1        # 标签不成立，丢弃
        else:
            objneg.append((c, s7 + ' 该结论在 Qwen2.5 上同样成立', '塞对象负例'))

    # ⑤ 卡片忠实度：§6 里的数字是否真在全文
    for c in keys:
        s6 = parsed[c]['sec'].get(6, '')
        # 先剔掉"节号/行号/表号"这类非内容数字（2026-12-02）：
        # `line 122`、`Table 1`、`§4.1`、`Appendix C`、`L339` 里的数字不是论文结论里的数，
        # 拿它们去全文里找当然找不到，会把忠实度压低一截。
        s6c = re.sub(r'(?i)(line|table|fig(?:ure)?|appendix|§|L)\s*[\d.]+', ' ', s6)
        nums = [n for n in _num_tokens(s6c) if len(n) >= 2][:12]
        if not nums:
            continue
        ft = _find_fulltext(parsed[c]['md'])
        if ft is None:
            fidelity['no_fulltext'] += 1
            continue
        txt = re.sub(r'\s+', '', ft.read_text(encoding='utf-8', errors='replace'))
        for n in nums:
            fidelity['checked'] += 1
            # 同样要整词匹配，否则 23 会在 123/2023 里"命中"，把忠实度虚高
            pat = r'(?<![\d.])' + re.escape(n.rstrip('%')) + r'(?![\d])'
            if re.search(pat, txt):
                fidelity['hit'] += 1
            else:
                fidelity['miss'].append((c.name, n))

    def run(cases, expect, tag):
        ok, rows = 0, []
        for c, use, _ in cases:
            try:
                kw = {'scorer': ARGS.scorer, 'pool': [str(x) for x in keys]}
                if ARGS.thresh is not None:
                    kw['thresh'] = ARGS.thresh
                r = audit(str(c), use, **kw)
                got = 'pass' if r['verdict'] == '可信' else 'fail'
            except Exception as e:                      # noqa: BLE001
                got, r = 'error', {'alert': str(e)[:60]}
            hit = (got == expect)
            ok += hit
            if not hit:
                rows.append({'card': c.name, 'use': use[:60],
                             'alert': (r.get('alert') or '')[:80]})
        print(f'  {tag:10s} {ok}/{len(cases)} = {ok/max(1,len(cases))*100:5.1f}%  (期望 {expect})')
        return ok, len(cases), rows

    print('\n=== 闸门正确率（大样本）===')
    if dropped_num or dropped_obj:
        print(f'  标签失效已剔除：改数字 {dropped_num} 张（造不出新数字）、'
              f'塞对象 {dropped_obj} 张（卡本身就有 Qwen2.5）')
    p_ok, p_n, p_f = run(pos, 'pass', '同卡正例')
    c_ok, c_n, c_f = run(cross, 'fail', '跨卡负例')
    n_ok, n_n, n_f = run(numneg, 'fail', '改数字负例')
    o_ok, o_n, o_f = run(objneg, 'fail', '塞对象负例')

    tot_ok = p_ok + c_ok + n_ok + o_ok
    tot_n = p_n + c_n + n_n + o_n
    print(f'\n总计 {tot_ok}/{tot_n} = {tot_ok/tot_n*100:.1f}%')
    print(f'正例召回 {p_ok/p_n*100:.1f}%   负例召回 {(c_ok+n_ok+o_ok)/(c_n+n_n+o_n)*100:.1f}%')

    print('\n=== 卡片忠实度（§6 数字 vs 本地全文）===')
    f_rate = fidelity['hit'] / max(1, fidelity['checked'])
    print(f"  抽检数字 {fidelity['checked']} 个，命中 {fidelity['hit']} = {f_rate*100:.1f}%"
          f"（{fidelity['no_fulltext']} 张卡找不到全文，未计入）")
    for name, n in fidelity['miss'][:8]:
        print(f'    缺: {name} → {n}')

    out = Path(__file__).resolve().parent / '_gate_eval_large.json'
    out.write_text(json.dumps({
        'n': {'pos': p_n, 'cross': c_n, 'num': n_n, 'obj': o_n},
        'acc': {'pos': p_ok / p_n, 'cross': c_ok / c_n, 'num': n_ok / n_n, 'obj': o_ok / o_n},
        'dropped': {'num': dropped_num, 'obj': dropped_obj},
        'fidelity': {'checked': fidelity['checked'], 'hit': fidelity['hit'],
                     'miss': fidelity['miss'][:50]},
        # 四支都要留痕（2026-12-02 修）：原版只存 pos/cross，导致"num 漏拦 11 条"这件事
        # 事后没法回查，只能靠重跑诊断脚本才知道那是标签错。留痕不许挑着留。
        'fail_examples': {'pos': p_f[:8], 'cross': c_f[:8],
                          'num': n_f[:8], 'obj': o_f[:8]},
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
