# -*- coding: utf-8 -*-
"""断言审计：把「有证据」升级成「这条结论站得住，且不是废话」。

背景（用户 2026-12-02）
----------------------
现有闸门验的是**存在性**：全文够长、quote 逐字匹配、域名分级 OK ⇒ 通过。
但"通过了"不等于"结论对"：检索可能命中**虚假相关**（搜"群算法做验证"回来一堆
调超参数的论文），断言也可能只是**恒真**（任何材料都能支持它）。

做法借自两处一手文献（不是二手转述）：
  · Wang et al. ICLR'23, arXiv:2203.11171（self-consistency）：
    多条独立路径的**一致率与正确率强相关**，可当廉价置信度；
    且**按模型概率加权并不优于等权投票**（模型校准差）⇒ 本模块只做等权/人工权重。
  · Du et al. ICML'24, arXiv:2305.14325（multiagent debate）：
    多实例互驳能降事实错误；但 MAD 现形态**并未稳定超过 self-consistency**（综述口径），
    所以这里不引入"辩论"，只做**独立探针 + 一致性 + 负控制**。

三件事必须同时成立才算"想要的东西"：
  1. 多条**独立路径**（不同检索式/来源/章节）是否收敛 → consensus
  2. **负控制**：把断言改坏一点（否定、改数字、换主语）后，判据是否拒绝
     —— 拒绝不了 ⇒ 证据没有分辨力，原断言也不能算通过
  3. 探针数够不够（<3 判"不足"，不足 ≠ 通过）

输入格式（claims.json）：
{
  "claims": [
    {
      "id": "C1",
      "claim": "PSO 能显著提升验证闸门的判准率",
      "probes": [{"route": "arXiv:xxxx", "verdict": "支持"},
                 {"route": "交叉检索 A", "verdict": "无关"}],
      "control": {"claim": "PSO 完全无法用于任何优化",
                  "probes": [{"route": "arXiv:yyyy", "verdict": "反对"}]}
    }
  ]
}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consensus import consensus, Verdict          # noqa: E402

SUPPORT = {'支持', 'support', 'yes', '是', '一致'}
REFUTE = {'反对', 'refute', 'no', '否', '冲突'}
NEUTRAL = {'无关', 'neutral', '无关/不涉及', 'na', '-'}


def _norm(v: str) -> str:
    v = (v or '').strip()
    if v in SUPPORT:
        return '支持'
    if v in REFUTE:
        return '反对'
    if v in NEUTRAL:
        return '无关'
    return v


def audit_claim(c: dict, min_n: int = 3, agree_thr: float = 0.75) -> dict:
    probes = c.get('probes') or []
    votes = [(_norm(p.get('verdict')), float(p.get('weight', 1.0))) for p in probes]
    v: Verdict = consensus(votes, min_n=min_n, agree_thr=agree_thr)

    out = {
        'id': c.get('id', ''),
        'claim': c.get('claim', ''),
        'n_probes': v.n,
        'agreement': round(v.agreement, 3),
        'verdict': v.verdict,
        'note': v.note,
        'routes': [p.get('route', '') for p in probes],
    }

    # 负控制：改坏的断言必须被拒
    ctl = c.get('control')
    if not ctl:
        out['control'] = '缺'
        out['final'] = '不足（没有负控制，无法排除恒真）'
        return out
    cvotes = [(_norm(p.get('verdict')), float(p.get('weight', 1.0)))
              for p in (ctl.get('probes') or [])]
    cv = consensus(cvotes, min_n=min_n, agree_thr=agree_thr)
    # 负控制要看的是"探针是否一致反对它"，而不是 consensus 的标签本身
    # （一致"反对"时 consensus 也会返回 可信，那是"可信地反对"，显示成"可信"会误导）
    modal = max({_norm(p.get('verdict')): sum(float(q.get('weight', 1.0))
                                              for q in ctl['probes'] if _norm(q.get('verdict')) == _norm(p.get('verdict')))
                 for p in ctl['probes']}.items(), key=lambda kv: kv[1])[0] if ctl.get('probes') else ''
    if cv.verdict == '不足':
        ctl_state = '不足（控制组探针不够）'
        discriminating = False
    elif modal == '反对':
        ctl_state = '被拒 ✅'
        discriminating = True
    elif modal == '支持':
        ctl_state = '未被拒 ❌（判据太松）'
        discriminating = False
    else:
        ctl_state = f'无关/分裂（{cv.verdict}）'
        discriminating = False
    out['control'] = ctl_state
    out['control_claim'] = ctl.get('claim', '')
    out['discriminates'] = bool(discriminating)

    if v.verdict == '可信' and discriminating:
        out['final'] = '可信（多路收敛 + 负控制被拒）'
    elif v.verdict == '可信' and not discriminating:
        out['final'] = '⚠ 不可信（负控制也通过了 ⇒ 判据无分辨力）'
    else:
        out['final'] = f'{v.verdict}（{v.note}）'
    return out


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='断言审计：多路收敛 + 负控制')
    ap.add_argument('--claims', help='claims JSON 路径')
    ap.add_argument('--min-n', type=int, default=3)
    ap.add_argument('--agree', type=float, default=0.75)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest or not a.claims:
        return selftest()

    data = json.loads(Path(a.claims).read_text(encoding='utf-8'))
    rows = [audit_claim(c, a.min_n, a.agree) for c in data.get('claims', [])]
    bad = 0
    for r in rows:
        mark = '✅' if r['final'].startswith('可信') else ('⚠' if r['final'].startswith('⚠') else '❌')
        print(f"{mark} {r['id']:6s} {r['verdict']:4s}  n={r['n_probes']} "
              f"一致={r['agreement']:.2f}  负控制={r['control']}  ⇒ {r['final']}")
        print(f"    断言：{r['claim']}")
        print(f"    路径：{' | '.join(r['routes'])}")
        if not r['final'].startswith('可信'):
            bad += 1
    print(f'\n通过 {len(rows)-bad}/{len(rows)}')
    return 0 if bad == 0 else 1


def selftest() -> int:
    """三种材料：站得住 / 分裂 / 恒真（负控制也能过）。"""
    bad = 0

    def chk(name, cond, extra=''):
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    # 1) 站得住：4 路收敛 + 负控制被拒
    good = {'id': 'T1', 'claim': 'A 成立',
            'probes': [{'route': f'源{i}', 'verdict': '支持'} for i in range(4)],
            'control': {'claim': 'A 的反面', 'probes': [{'route': '源1', 'verdict': '反对'}] * 4}}
    r = audit_claim(good)
    chk('站得住 → 可信', r['final'].startswith('可信'), r['final'])

    # 2) 分裂 → 不稳（即使有负控制）
    split = {'id': 'T2', 'claim': 'B 成立',
             'probes': [{'route': 'x', 'verdict': '支持'}, {'route': 'y', 'verdict': '反对'},
                        {'route': 'z', 'verdict': '支持'}, {'route': 'w', 'verdict': '反对'}],
             'control': {'claim': 'B 的反面', 'probes': [{'route': 'x', 'verdict': '反对'}] * 4}}
    r = audit_claim(split)
    chk('分裂 → 不稳', r['verdict'] == '不稳', r['final'])

    # 3) 恒真：负控制也被判"可信" ⇒ 判据没分辨力，主断言不能算通过
    taut = {'id': 'T3', 'claim': 'C 成立',
            'probes': [{'route': f'源{i}', 'verdict': '支持'} for i in range(4)],
            'control': {'claim': 'C 的反面（也能被支持，说明判据太松）',
                        'probes': [{'route': f'源{i}', 'verdict': '支持'} for i in range(4)]}}
    r = audit_claim(taut)
    chk('恒真 → 被识破', r['final'].startswith('⚠'), r['final'])

    # 4) 没有负控制 → 判"不足"
    noctx = {'id': 'T4', 'claim': 'D 成立',
             'probes': [{'route': f'源{i}', 'verdict': '支持'} for i in range(4)]}
    r = audit_claim(noctx)
    chk('缺负控制 → 不足', r['final'].startswith('不足'), r['final'])

    # 5) 探针太少 → 不足（不足 ≠ 通过）
    thin = {'id': 'T5', 'claim': 'E 成立',
            'probes': [{'route': 'a', 'verdict': '支持'}, {'route': 'b', 'verdict': '支持'}],
            'control': {'claim': 'E 的反面', 'probes': [{'route': 'a', 'verdict': '反对'}] * 3}}
    r = audit_claim(thin)
    chk('探针 <3 → 不足', r['verdict'] == '不足', r['final'])

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
