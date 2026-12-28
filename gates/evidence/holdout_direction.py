"""独立方向评估集：人手写用法，测 P7 能到什么程度（不参与调参）。

为什么单独造这一套（2026-12-02 晚）
------------------------------------
之前 P7 的 95.3% 是在「把卡片 §7 首句改一个方向词」的材料上得出的：字面重叠 0.82，
滑窗能精确对上，所以抓得住。真实用法是**我自己写的一句话**——会删减、换说法、
只引半条。`p7_robust.py` 已经显示字面一降就掉到 55.8%，但那还是"改写同一个句子"，
不是"另写一句话"。

这套材料换了构造方式：
  · 用法**人工手写**，不抄原文（读 §7 之后用自己的话说一遍）
  · **不含数字** —— 避免 P3 数字核对抢先拦，把功劳算错
  · 每张卡一对，只差方向；其余尽量保持同样的长度与措辞
  · 这批材料**没有参与** P7 的任何阈值/词表/窗口调整

三件事分开报（否则归因会错）：
  A 方向对 → 该放行。放行率低 = 误伤
  B 方向反 → 该拦。拦住率高 = 召回
  C 拦住时**是谁拦的**：P7 投的反对票才算 P7 的本事；P1（字面不重叠）投的
    不算 —— 真实场景里错用往往字面很像，靠字面不像拦下来没有推广性

⚠ 实验者偏差：这批用法是我写的，而我知道 P7 存在。写作时只要求"像我会怎么写"，
  没有针对 P7 调整。但这一点无法自证，必须在文档里写明。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import THRESH, audit, overlap, parse_sections   # noqa: E402


def _argv_scorer() -> str:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--scorer', default='ngram', choices=['ngram', 'embed', 'both'])
    ap.add_argument('--thresh', type=float, default=None)
    ap.add_argument('--data', default=str(DATA))
    return ap.parse_args()

CARDS = HERE.parents[1] / 'research' / 'paper_cards'
DATA = HERE / '_holdout_direction.json'


def main() -> int:
    ARGS = _argv_scorer()
    d = json.loads(Path(ARGS.data).read_text(encoding='utf-8'))
    pairs = d['pairs']

    print('=' * 80)
    print('独立方向评估集：人手写用法（未参与 P7 调参）')
    print('=' * 80)
    print(f'配对数 {len(pairs)}  ⇒ 方向对 {len(pairs)} 条 / 方向反 {len(pairs)} 条')
    print(f'判据口径 scorer={ARGS.scorer}\n')

    rows = []
    for p in pairs:
        cp = CARDS / p['card']
        if not cp.exists():
            print(f'  ⚠ 缺卡片 {p["card"]}，跳过')
            continue
        sec = parse_sections(cp.read_text(encoding='utf-8', errors='replace'))
        for side in ('forward', 'reversed'):
            use = p[side]
            try:
                kw = {'scorer': ARGS.scorer}
                if ARGS.thresh is not None:
                    kw['thresh'] = ARGS.thresh
                r = audit(str(cp), use, **kw)
            except Exception as e:                     # noqa: BLE001
                print(f'  ✗ {p["card"]} {side} 崩了: {e}')
                continue
            blocked = (r['verdict'] != '可信')
            bad = [x['route'] for x in r.get('probes', []) if x['verdict'] == '反对']
            p7 = any(x.startswith('极性') for x in bad)
            p1 = any(x.startswith('§7/§6/§10') for x in bad)   # 相关性探针
            ov = max(overlap(use, sec.get(7, '')), overlap(use, sec.get(6, '')),
                     overlap(use, sec.get(10, '')))
            rows.append({'card': p['card'], 'side': side, 'use': use,
                         'verdict': r['verdict'], 'blocked': blocked,
                         'by_p7': p7, 'by_p1': p1, 'overlap': round(ov, 3),
                         'who': bad})

    fwd = [r for r in rows if r['side'] == 'forward']
    rev = [r for r in rows if r['side'] == 'reversed']

    def rate(rs, key):
        return sum(1 for r in rs if r[key]) / max(1, len(rs))

    print(f'【A】方向对（该放行）  n={len(fwd)}')
    print(f'  放行 {len(fwd)-sum(r["blocked"] for r in fwd)}/{len(fwd)} = '
          f'{(1-rate(fwd,"blocked"))*100:.1f}%   '
          f'误伤 {sum(r["blocked"] for r in fwd)} 条')
    for r in fwd:
        if r['blocked']:
            print(f'    ✗ {r["card"][:30]:<30} 重叠 {r["overlap"]:.2f}  {r["who"][:1]}')

    print(f'\n【B】方向反（该拦）    n={len(rev)}')
    print(f'  拦住 {sum(r["blocked"] for r in rev)}/{len(rev)} = {rate(rev,"blocked")*100:.1f}%')
    print(f'    其中 P7 投反对 {sum(r["by_p7"] for r in rev)} 条'
          f'（{rate(rev,"by_p7")*100:.1f}%）← P7 的真本事')
    print(f'    其中只靠相关性探针 P1 {sum(r["by_p1"] for r in rev)} 条'
          f'（{rate(rev,"by_p1")*100:.1f}%）← 分数没过门槛，不是"判出方向"')

    print('\n【C】逐条（方向反）')
    for r in rev:
        mark = 'P7' if r['by_p7'] else ('P1' if r['by_p1'] else '--')
        flag = '拦住' if r['blocked'] else '漏拦'
        print(f'  {flag} [{mark}] 重叠{r["overlap"]:.2f} {r["card"][:26]:<26} {r["use"][:30]}')

    print('\n【D】字面重叠分布（说明这批材料确实"不抄原文"）')
    allov = sorted(r['overlap'] for r in rows)
    print(f'  中位 {allov[len(allov)//2]:.2f}  最低 {allov[0]:.2f}  最高 {allov[-1]:.2f}  '
          f'（前一批"改一个词"的材料平均 0.82）')

    # 关键交叉：只在"字面还挺像"的子集里看 P7 —— 这才是真实错用的形态
    hi = [r for r in rev if r['overlap'] >= THRESH]
    if hi:
        print(f'\n【E】只看字面仍像（重叠 ≥ {THRESH}）的反向样本：n={len(hi)}')
        print(f'  拦住 {sum(r["blocked"] for r in hi)}/{len(hi)}，'
              f'其中 P7 投反对 {sum(r["by_p7"] for r in hi)}/{len(hi)}')

    tag = Path(ARGS.data).stem.replace('_holdout_direction', '').strip('_') or 'v1'
    out = HERE / f'_holdout_direction_result_{tag}_{ARGS.scorer}.json'
    out.write_text(json.dumps({
        'n_pairs': len(rows) // 2,
        'forward_pass_rate': round(1 - rate(fwd, 'blocked'), 3),
        'rev_block_rate': round(rate(rev, 'blocked'), 3),
        'rev_by_p7': round(rate(rev, 'by_p7'), 3),
        'rev_by_p1': round(rate(rev, 'by_p1'), 3),
        'median_overlap': allov[len(allov) // 2] if allov else 0,
        'rows': rows,
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
