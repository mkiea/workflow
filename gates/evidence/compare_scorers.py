"""三种判据口径在"大批容易题"和"小批难题"上的对比。

为什么不能只比一个数字（2026-12-02）：
  560 例大批集里的负例是跨卡错配（主题差很远）——**容易题**，
  n-gram 就能 100% 拦住，语义模型的优势显不出来。
  真正难的是：同义改写（该过）、语义反转（该拦），只在那 16 例手工集里。

所以这里同时报两批：
  · L 大批（560）：跨卡负例 / 改数字 / 塞对象 / 同卡正例
  · M 手工（16）：含 2 条改写正例、1 条语义反转
三种口径：
  ngram —— 字符 4-gram 重叠（原判据）
  embed —— bge-small-zh 余弦（阈值 0.72）
  both  —— 两条支持项取"或"（任一说过就算有背书），否决项照旧
"""
from __future__ import annotations

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_audit as CA                       # noqa: E402
from card_audit import audit, parse_sections  # noqa: E402
from gate_eval_large import (                 # noqa: E402
    _first, _perturb_number, _find_fulltext, _num_tokens, CARDS,
)
from gate_eval import build_cases              # noqa: E402

N_CROSS = 5
SEED = 20261202


def _support_of(card: str, use: str, scorer: str):
    """取支持项的分数（§7/§6/§10 的最大值），用于「两者取或」。"""
    r = audit(card, use, scorer=scorer)
    for p in r['probes']:
        if p['route'].startswith('§7/§6/§10'):
            m = re.search(r'\(([\d.]+)\)', p['route'])
            if m:
                return float(m.group(1)), r['verdict']
    return 0.0, r['verdict']


def eval_set(cases, scorer: str):
    ok = 0
    fails = []
    for c, use, expect, tag in cases:
        r = audit(str(c), use, scorer=scorer if scorer != 'both' else 'ngram')
        got = 'pass' if r['verdict'] == '可信' else 'fail'
        if scorer == 'both' and got == 'fail':
            # 再给语义一次机会：只有"支持项"能翻案，否定项不许被翻
            r2 = audit(str(c), use, scorer='embed')
            strong_bad = any(('数字核对' in p['route'] or '对象核对' in p['route'])
                             and p['verdict'] == '反对' for p in r2['probes'])
            if r2['verdict'] == '可信' and not strong_bad:
                got = 'pass'
        hit = (got == expect)
        ok += hit
        if not hit:
            fails.append((tag, c.name, use[:36], expect, got))
    return ok, len(cases), fails


def main() -> int:
    rng = random.Random(SEED)
    parsed = {}
    for c in sorted(CARDS.glob('*.md')):
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) >= 25:
            parsed[c] = {'md': md, 'sec': sec, 's7': s7}
    keys = sorted(parsed)

    L = []
    for c in keys:
        L.append((c, parsed[c]['s7'], 'pass', '同卡正例'))
    for c in keys:
        others = [x for x in keys if x != c]
        for o in rng.sample(others, min(N_CROSS, len(others))):
            L.append((c, parsed[o]['s7'], 'fail', '跨卡负例'))
    for c in keys:
        p = _perturb_number(parsed[c]['s7'])
        if p:
            L.append((c, p, 'fail', '改数字'))
        L.append((c, parsed[c]['s7'] + ' 该结论在 Qwen2.5 上同样成立', 'fail', '塞对象'))

    M = []
    for d in build_cases():
        cp = CARDS / d['card']
        if cp.exists():
            M.append((cp, d['use'], d['label'], d['type']))

    print(f'大批集 {len(L)} 例  手工集 {len(M)} 例')
    print()
    print(f'{"口径":8s}{"大批集":>16s}{"手工集":>16s}{"合计":>12s}')
    best = None
    for scorer in ('ngram', 'embed', 'both'):
        a_ok, a_n, a_f = eval_set(L, scorer)
        b_ok, b_n, b_f = eval_set(M, scorer)
        tot_ok, tot_n = a_ok + b_ok, a_n + b_n
        print(f'{scorer:8s}{a_ok:>8d}/{a_n} ({a_ok/a_n*100:4.1f}%)'
              f'{b_ok:>8d}/{b_n} ({b_ok/b_n*100:4.1f}%)'
              f'{tot_ok:>8d}/{tot_n} ({tot_ok/tot_n*100:4.1f}%)')
        if best is None or tot_ok > best[1]:
            best = (scorer, tot_ok, tot_n, a_f, b_f)

    print(f'\n最佳口径：{best[0]}（{best[1]}/{best[2]} = {best[1]/best[2]*100:.1f}%）')
    print('\n手工集失败明细：')
    for tag, name, use, exp, got in best[4]:
        print(f'  [{tag}] 期望{exp} 实得{got}  {name[:20]}  「{use}」')
    print('\n大批集失败明细（前 8）：')
    for tag, name, use, exp, got in best[3][:8]:
        print(f'  [{tag}] 期望{exp} 实得{got}  {name[:20]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
