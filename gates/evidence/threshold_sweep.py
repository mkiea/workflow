"""阈值扫描：证明「语义口径不行」不是阈值没调好的问题。

为什么要这个（2026-12-02）
--------------------------
独立测试集上语义口径整体 53.2%，接近抛硬币。但一个自然的反驳是：
"阈值 0.72 定高了，调到 0.6 不就好了？"

要回答它，只能把阈值扫一遍，看两个率怎么变：
  · 方向对的放行率（越高越好）
  · 方向反的放行率（越低越好）—— 注意这里报的是**放行**，和上面同一口径

如果两条曲线几乎重合（同一阈值下两个率差不多），那说明**分数里根本没有方向信息**，
调阈值只是同时移动两个率，换不来区分力。这不是"没调好"，是"没有可调的东西"。

口径：只用 P1（相关性）的分数，因为在这批材料里 P2–P7 基本不触发
（用法不带数字、不带模型名）。所以扫描的是 P1 单探针的能力上限。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import parse_sections, sim_semantic, overlap   # noqa: E402

CARDS = HERE.parents[1] / 'research' / 'paper_cards'


def score_all(data_file: Path, mode: str):
    d = json.loads(data_file.read_text(encoding='utf-8'))
    rows = []
    for p in d['pairs']:
        cp = CARDS / p['card']
        if not cp.exists():
            continue
        sec = parse_sections(cp.read_text(encoding='utf-8', errors='replace'))
        txt = [sec.get(7, ''), sec.get(6, ''), sec.get(10, '')]
        for side in ('forward', 'reversed'):
            use = p[side]
            if mode == 'embed':
                s = max(sim_semantic(use, t, key=(p['card'], f'{side}{i}'))
                        for i, t in enumerate(txt))
            else:
                s = max(overlap(use, t) for t in txt)
            rows.append({'card': p['card'], 'side': side, 'score': float(s)})
    return rows


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=str(HERE / '_holdout_direction_v2.json'))
    ap.add_argument('--mode', default='embed', choices=['embed', 'ngram'])
    a = ap.parse_args()

    rows = score_all(Path(a.data), a.mode)
    fwd = [r['score'] for r in rows if r['side'] == 'forward']
    rev = [r['score'] for r in rows if r['side'] == 'reversed']
    n = len(fwd)

    print('=' * 74)
    print(f'阈值扫描 ｜ 材料 {Path(a.data).name} ｜ 口径 {a.mode} ｜ n={n} 对')
    print('=' * 74)
    print(f'方向对 分数：中位 {sorted(fwd)[n//2]:.3f}  区间 [{min(fwd):.2f}, {max(fwd):.2f}]')
    print(f'方向反 分数：中位 {sorted(rev)[n//2]:.3f}  区间 [{min(rev):.2f}, {max(rev):.2f}]')

    print(f'\n{"阈值":>6}{"方向对放行":>12}{"方向反放行":>12}{"区分力(差)":>12}   总正确率')
    best = None
    for t in [x / 100 for x in range(30, 91, 5)]:
        pf = sum(1 for s in fwd if s >= t) / n
        pr = sum(1 for s in rev if s >= t) / n
        # 总正确率 = 方向对放行 + 方向反拦住
        acc = (pf + (1 - pr)) / 2
        gap = pf - pr
        if best is None or acc > best[1]:
            best = (t, acc)
        print(f'{t:>6.2f}{pf*100:>11.1f}%{pr*100:>11.1f}%{gap*100:>+11.1f}pp{acc*100:>11.1f}%')

    print(f'\n最好的阈值 {best[0]:.2f}，总正确率 {best[1]*100:.1f}%')
    print(f'两组的分数中位差 {sorted(fwd)[n//2]-sorted(rev)[n//2]:+.3f}')
    print('\n解读：')
    print('  · 若"区分力"整列都接近 0 ⇒ 分数里没有方向信息，调阈值换不来区分。')
    print('  · 若最好的阈值下总正确率仍 <60% ⇒ 这条路的天花板就在这里，不是没调好。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
