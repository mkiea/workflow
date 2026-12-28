"""探针：P6「方向冲突」到底是自动检测，还是在复述我事先写下的判断？

为什么要做这个（2026-12-02 「自省」）：
刚才重看 P6 的实现，它的触发条件是
    §9 里出现「方向相反」 且 用法里出现「一致/照此/同样…」
——两者都是**字符串**。也就是说：
  · 它对 MWM 那条能用，是因为我**事先知道** MWM 和我们方向相反，并把它写进了 §9。
  · 它对新论文**没有任何作用**：没读过、§9 没写，条件永远不成立。

这不是"闸门会判方向"，是"我先判了方向，闸门帮我保管"。这两件事必须分开。

设计（要能证伪，不是走过场）：
  构造"极性反转"负例 —— 把 §7 结论里的方向词换成反义词，**数字不动、对象不动**。
  这正是 MWM 那类错误的抽象形式：数字对、对象对、关系方向反了。
  期望：该拦。
  然后看**是谁把它拦住的**：
    a) P1 重叠仍然 ≥ 阈值，却仍被拦 ⇒ 方向/其他探针起了作用（真本事）
    b) P1 重叠因为换词掉到阈值以下 ⇒ 靠"字面不像"蒙对的
       （真实场景里错用往往字面高度相似，所以 b 不算能力）
    c) 没拦住 ⇒ P6 在无先验时失效

必须同时报 P1 改前改后，否则没法区分 a 和 b —— 换词必然改重叠，这是共线（纪律 93）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import THRESH, audit, overlap, parse_sections   # noqa: E402
from gate_eval_large import CARDS, _first                        # noqa: E402

# 方向词对。只收"结论句里真会出现的"，不收"大小/多少"这类中性词。
PAIRS = [
    ('提升', '降低'), ('提高', '降低'), ('改善', '恶化'), ('优于', '劣于'),
    ('增加', '减少'), ('上涨', '下跌'), ('增益', '损害'), ('有效', '无效'),
    ('增强', '削弱'), ('支持', '否定'), ('缓解', '加剧'), ('更强', '更弱'),
]


def flip(s: str) -> tuple[str, str, str] | None:
    """返回 (改后串, 原词, 新词)。只改**第一个**方向词，保证改动最小。"""
    best = None
    for a, b in PAIRS:
        for x, y in ((a, b), (b, a)):
            i = s.find(x)
            if i < 0:
                continue
            # 取最早出现的那个，改动最小
            if best is None or i < best[0]:
                best = (i, x, y)
    if best is None:
        return None
    i, x, y = best
    return s[:i] + y + s[i + len(x):], x, y


def main() -> int:
    cards = sorted(CARDS.glob('*.md'))
    cases = []
    for c in cards:
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) < 25:
            continue
        f = flip(s7)
        if not f:
            continue
        flipped, x, y = f
        cases.append((c, s7, flipped, sec, x, y))

    print('=' * 78)
    print('P6 探针：方向冲突是真的自动检测，还是在复述先验？')
    print('=' * 78)
    print(f'可构造反转的卡片 {len(cases)}/{len(cards)}（其余 §7 首句里没有方向词）\n')

    a = b = c_miss = 0
    rows = []
    for c, orig, flipped, sec, x, y in cases:
        r = audit(str(c), flipped)
        passed = (r['verdict'] == '可信')
        # 自己算 P1 重叠的前后值，别从 alert 字符串里解析
        o_before = max(overlap(orig, sec.get(7, '')),
                       overlap(orig, sec.get(6, '')),
                       overlap(orig, sec.get(10, '')))
        o_after = max(overlap(flipped, sec.get(7, '')),
                      overlap(flipped, sec.get(6, '')),
                      overlap(flipped, sec.get(10, '')))
        who = [p['route'][:46] for p in r.get('probes', []) if p['verdict'] == '反对']
        # 是否 §9 里本来就写着"方向相反"（有先验）
        prior = any(d in sec.get(9, '') for d in ('方向相反', '反向', '相反'))
        if passed:
            c_miss += 1
            kind = 'C 没拦住'
        elif o_after >= THRESH:
            a += 1
            kind = 'A 字面仍像却拦住'
        else:
            b += 1
            kind = 'B 靠字面掉下去'
        rows.append({'card': c.name, 'orig': orig, 'flipped': flipped,
                     'swap': f'{x}→{y}', 'o_before': round(o_before, 3),
                     'o_after': round(o_after, 3), 'kind': kind,
                     'prior_in_s9': prior, 'who': who})

    n = len(rows)
    print(f'A 字面仍像（重叠 ≥{THRESH}）却拦住     {a:>3}  {a/max(1,n)*100:5.1f}%'
          f'   ← 只有这一类算真本事')
    print(f'B 靠"换词后字面不像"被拦住           {b:>3}  {b/max(1,n)*100:5.1f}%'
          f'   ← 不算能力：真实错用是字面相似的')
    print(f'C 没拦住                            {c_miss:>3}  {c_miss/max(1,n)*100:5.1f}%'
          f'   ← 方向这一维直接失效')
    print(f'n = {n}')

    print('\n按"卡里是否本来就写了方向相反"拆开：')
    for flag in (True, False):
        sub = [r for r in rows if r['prior_in_s9'] == flag]
        if not sub:
            continue
        sa = sum(1 for r in sub if r['kind'].startswith('A'))
        sb = sum(1 for r in sub if r['kind'].startswith('B'))
        sc = sum(1 for r in sub if r['kind'].startswith('C'))
        tag = '§9 有先验' if flag else '§9 无先验'
        print(f'  {tag}  n={len(sub):<3}  A={sa}  B={sb}  C={sc}  '
              f'（A 占比 {sa/len(sub)*100:.0f}%）')

    print('\n拦住时投反对票的是谁（前 12 条）：')
    for r in rows:
        if r['kind'].startswith('C'):
            continue
        print(f"  {r['kind'][0]} {r['card'][:26]:<26} {r['swap']:<8} "
              f"重叠 {r['o_before']:.2f}→{r['o_after']:.2f}  {r['who'][:2]}")

    out = HERE / '_polarity_probe.json'
    out.write_text(json.dumps({'n': n, 'A': a, 'B': b, 'C': c_miss,
                               'thresh': THRESH, 'rows': rows},
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
