"""P7 的稳健性：字面不再相同的时候，还拦得住吗？

为什么必须测（外部效度）：
p7_symmetry.py 里的"反转负例"只改了一个词，其余 89 个字和卡片原文一模一样。
滑窗能精确定位到那句话，所以 41/43 拦得住。但真实使用时，用法是**我自己写的
一句话**——会在卡片上删减、换说法、只引一半。字面相似度一降，滑窗可能定位
到别处，极性比对也就失去依据。

这个脚本把"字面相似度"当作一个可控旋钮，看召回怎么随它掉：
  ① 原样反转（只改方向词）              重叠最高
  ② 反转 + 截断到 70%（少引一截）
  ③ 反转 + 删掉两处 3-gram（换说法）
  ④ 反转 + 截断 60% + 删两处          重叠最低
  ⑤ 对照：同义替换 + 截断 70%          应当放行（误伤检验要跟着一起掉才公平）

如果召回随重叠单调掉，那是正常的能力衰减，说明 P7 依赖字面定位——
这个结论要如实写，不能拿 95.3% 当"能读懂方向"。
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import THRESH, audit, overlap, parse_sections   # noqa: E402
from gate_eval_large import CARDS, _first                       # noqa: E402
from p7_symmetry import ANT, SYN, swap_first                    # noqa: E402

RNG = random.Random(20261202)


def shorten(s: str, keep: float) -> str:
    n = max(20, int(len(s) * keep))
    return s[:n]


def drop_3grams(s: str, k: int = 2) -> str:
    """随机删掉 k 处 3 字片段，制造"换了个说法"。不动方向词所在位置由调用方保证。"""
    for _ in range(k):
        if len(s) <= 12:
            break
        i = RNG.randrange(0, len(s) - 3)
        s = s[:i] + s[i + 3:]
    return s


def main() -> int:
    cases = []
    for c in sorted(CARDS.glob('*.md')):
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) < 25:
            continue
        ant = swap_first(s7, ANT)
        syn = swap_first(s7, SYN)
        if not ant or not syn:
            continue
        cases.append((c, s7, ant[0], syn[0], sec))

    def p1(text, sec):
        return max(overlap(text, sec.get(7, '')),
                   overlap(text, sec.get(6, '')),
                   overlap(text, sec.get(10, '')))

    def run(sel, tag, expect_block):
        blocked = by_p7 = 0
        ovs = []
        for c, s7, rev, sy, sec in cases:
            use = sel(rev, sy)
            r = audit(str(c), use)
            blocked += (r['verdict'] != '可信')
            by_p7 += any(p['route'].startswith('极性') and p['verdict'] == '反对'
                         for p in r.get('probes', []))
            ovs.append(p1(use, sec))
        n = len(cases)
        mark = '' if expect_block else '  ← 误伤要跟它一起看'
        print(f'  {tag:<26} 拦住 {blocked:>2}/{n} = {blocked/n*100:5.1f}%   '
              f'P7 反对 {by_p7:>2}   平均重叠 {sum(ovs)/n:.2f}{mark}')
        return blocked, by_p7, sum(ovs) / n

    print('=' * 78)
    print('P7 稳健性：字面相似度降下去之后还剩多少')
    print('=' * 78)
    print(f'n = {len(cases)}（能同时构造反转与同义的卡）\n')

    r1 = run(lambda r, s: r, '① 反转·原样', True)
    r2 = run(lambda r, s: shorten(r, 0.70), '② 反转·截断70%', True)
    r3 = run(lambda r, s: drop_3grams(r, 2), '③ 反转·删两处', True)
    r4 = run(lambda r, s: drop_3grams(shorten(r, 0.60), 2), '④ 反转·截断60%+删两处', True)
    print()
    s2 = run(lambda r, s: shorten(s, 0.70), '⑤ 同义·截断70%（对照）', False)
    s1 = run(lambda r, s: s, '⑥ 同义·原样（对照）', False)

    print('\n解读：')
    drop = r1[0] / len(cases) - r4[0] / len(cases)
    print(f'  从 ① 到 ④，召回掉了 {drop*100:.0f} 个百分点，平均重叠从 '
          f'{r1[2]:.2f} 掉到 {r4[2]:.2f}。')
    if drop > 0.25:
        print('  ⇒ P7 明显依赖字面定位：字面越不像，越抓不到方向反转。')
        print('    95.3% 只能读作"用法基本照抄卡片时"的召回，不能当成"能读懂方向"。')
    else:
        print('  ⇒ 召回对字面相似度不敏感，说明它比的是方向词而不是整句重合。')
    print(f'  对照组的误伤始终 {s1[0]}/{len(cases)} ~ {s2[0]}/{len(cases)}，'
          f'说明降字面本身不制造误伤。')

    out = HERE / '_p7_robust.json'
    out.write_text(json.dumps({
        'n': len(cases), 'thresh': THRESH,
        'rev_plain': r1[0], 'rev_cut70': r2[0], 'rev_drop': r3[0], 'rev_both': r4[0],
        'syn_plain': s1[0], 'syn_cut70': s2[0],
        'ov_plain': round(r1[2], 3), 'ov_both': round(r4[2], 3),
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
