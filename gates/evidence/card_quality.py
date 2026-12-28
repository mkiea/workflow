"""用审稿人的尺子量我们的卡片：如果这篇"卡"拿去评审，会被挑什么毛病。

为什么（用户 2026-12-02「查查别人 OPR 之类的怎么做的论文，顺便当实战了」）
--------------------------------------------------------------------
OpenReview / ICLR 的评审表把判断拆成可打分的维度：
  Soundness（结论是否被严谨支持）/ Presentation / Informativeness，各 1–3 档；
NeurIPS 的审稿指引还明确几条：
  · **按"纸上写的"评，不按"改完之后可能怎样"** 评
  · 评估可复现性（别人能不能验证）
  · **不要因为作者诚实承认局限而扣分**
社区总结的五类典型退稿模式：贡献不足 / 不清楚 / 效果弱（无统计检验）/ 评估不全（缺 baseline、ablation）/ 方法有缺（假设不合理、数据泄漏、不公平比较）。

这些**大多可以机械检查**，所以拿它来量我们自己的卡片：
一张卡如果缺"数字的不确定性""baseline""与最接近工作的 delta"，
那这张卡在审稿人眼里就是"结论没被严谨支持"。

口径：全部用关键词/正则，不做语义判断 —— 所以它量的是"**有没有写**"，不是"写得对不对"。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from card_audit import parse_sections            # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CARDS = ROOT / 'research' / 'paper_cards'

# 数字的"不确定性标记"：有这些才算报告了误差
UNC = ('±', '+/-', '±', 'std', 'Std', 'SD', 'CI', '置信区间', '标准误', '方差',
       'p=', 'p<', 'p <', '显著', 'n=', 'N=', '三seed', 'seeds', 'runs')
BASE = ('baseline', 'Baseline', '基线', '对比方法', '对照', 'compared with',
        'against', 'vs.', '优于', '不如')
DELTA = ('不同在于', '差异', 'delta', '相比之下', '与…相比', '相比之', 'in contrast',
         '与最接近', '方向相反', '区别在于')
LIMIT = ('局限', 'Limitation', '限制', '不适用', '不能外推', 'boundary', '边界')
REPRO = ('代码', 'github', 'Github', '复现', '超参', 'hyperparam', 'seed', '数据可得')


def _has(text: str, words) -> bool:
    return any(w in text for w in words)


def audit_card(p: Path) -> dict:
    md = p.read_text(encoding='utf-8', errors='replace')
    sec = parse_sections(md)
    s3, s6, s8, s9, s12 = (sec.get(3, ''), sec.get(6, ''), sec.get(8, ''),
                           sec.get(9, ''), sec.get(12, ''))
    nums = re.findall(r'\d+(?:\.\d+)?\s*%', s6)
    r = {
        'card': p.name,
        'has_s6': len(s6) > 20,
        'n_pct_numbers': len(nums),
        'uncertainty': _has(s6, UNC),
        'baseline': _has(s3 + s6, BASE),
        'delta': _has(s9, DELTA),
        'limitation': len(s8.strip()) > 20,
        'repro': _has(md, REPRO),
        'spotcheck': len(s12.strip()) > 10,
    }
    # 三类可判定的"审稿人会说"：
    issues = []
    if r['n_pct_numbers'] >= 3 and not r['uncertainty']:
        issues.append('效果弱/无统计检验（有 %d 个百分比但没报 ±/CI/n）' % r['n_pct_numbers'])
    if not r['baseline']:
        issues.append('评估不全（没写 baseline/对比）')
    if not r['delta']:
        issues.append('贡献定位缺失（§9 没说与最接近工作的差异）')
    if not r['limitation']:
        issues.append('局限未记')
    r['issues'] = issues
    return r


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='用审稿人尺子量卡片质量')
    ap.add_argument('--top', type=int, default=10, help='列出问题最多的前 N 张')
    a = ap.parse_args()

    cards = sorted(CARDS.glob('*.md'))
    rows = [audit_card(p) for p in cards]
    n = len(rows)
    print(f'卡片 {n} 张（用关键词/正则判"有没有写"，不判"写得对不对"）\n')

    def rate(key):
        return sum(1 for r in rows if r[key]) / n * 100

    print(f'{"检查项":<26}{"有":>6}{"占比":>8}')
    for key, label in (('uncertainty', '数字带不确定性(±/CI/n)'),
                       ('baseline', '写了 baseline/对比'),
                       ('delta', '写了与最接近工作的差异'),
                       ('limitation', '记了局限'),
                       ('repro', '提到代码/复现'),
                       ('spotcheck', '做了三抽一删复核')):
        print(f'{label:<26}{sum(1 for r in rows if r[key]):>6}{rate(key):>7.0f}%')

    print()
    print('=== 按"审稿人会挑的毛病"计数 ===')
    from collections import Counter
    cnt = Counter()
    for r in rows:
        for i in r['issues']:
            cnt[i.split('（')[0]] += 1
    for k, v in cnt.most_common():
        print(f'  {k:<24}{v:>4} 张 ({v/n*100:.0f}%)')

    print()
    print(f'=== 问题最多的前 {a.top} 张 ===')
    bad = sorted(rows, key=lambda r: -len(r['issues']))[:a.top]
    for r in bad:
        print(f'  {r["card"][:34]:34s} [{len(r["issues"])}] {"；".join(r["issues"])[:80]}')

    out = Path(__file__).resolve().parent / '_card_quality.json'
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
