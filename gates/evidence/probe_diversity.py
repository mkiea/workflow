# -*- coding: utf-8 -*-
"""探针独立性量具：名义 K 条探针里，真正独立的有几条。

## 为什么要有这个（用户 2026-12-04）

`card_audit` 名义上跑 7 个探针（P1–P7），但 P1/P2/P5/P7 共享同一套定位信号
（`_ov` / 句向量），P6 读的是人自己填的 §9 先验。探针**数量**不等于**独立证据数**。
把 7 条高度相关的探针当 7 票，会造出"伪多数"。

## 方法来源（AUTO 卡，未精读，只作设计线索，不作结论依据）

- Knight & Leveson 1986：多版本编程的独立性假设在 99% 置信度上被拒绝。
  本文件借用的是"独立性必须被检验，不能假设"这条方法论。
- Nogueira et al. 2026（arXiv:2607.02808）：用观测共失败数与超几何期望
  （E=F_iF_j/T）的偏差 Z 量化失败相关性；用冗余效率
  （实际增益 / 独立假设下的期望增益）衡量相关性对投票收益的侵蚀。
- Kuncheva & Whitaker 2003：成对 Q 统计量与一致率，用来度量分类器多样性。
- Chen et al. 1998 / Cho et al. 2025（arXiv:2511.02108）：无 oracle 时用
  变质关系（输入关系 ⇒ 输出关系）做反例验证。

## 输入

JSON：`{"probes": ["P1", ...], "samples": [{"id": ..., "truth": "可信",
"votes": {"P1": "支持", ...}}, ...]}`

- `votes` 取值：支持 / 反对 / 无关（也接受 yes/no/na）。
- `truth` 可选。没有它就不算冗余效率，只算独立性。
- 样本可选带 `mutant_of` / `expect`，用于反例（变质）验证的击杀率统计。

## 输出

- `q_matrix`：成对 Q 统计量（只在双方都投有效票的样本上计算）
- `mean_abs_q` / `mean_agreement`：平均相关强度 / 平均一致率
- `n_eff`：有效独立探针数 = K / (1 + (K−1)·mean(max(Q,0)))，落在 [1, K]
- `redundancy_eff`：冗余效率（有 truth 时）
- `mutants`：反例击杀率（有 mutant 标记时）
- `warnings`：n_eff ≤ K/2 时提示"伪多数"

## 边界

- ⛔ 它不证明探针判得对，只回答"它们是不是在重复说同一句话"。
- ⛔ 样本少（<10）时 Q 不稳定，会显式写"不足"。
- ⛔ 无关票是弃权，不进 2×2 表；弃权多时覆盖率会一起报出来。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

SUPPORT = {'支持', 'support', 'yes', '是', '一致'}
REFUTE = {'反对', 'refute', 'no', '否', '冲突'}
NEUTRAL = {'无关', 'neutral', '无关/不涉及', 'na', '-', ''}


def _norm(v) -> str:
    v = ('' if v is None else str(v)).strip()
    if v in SUPPORT:
        return '支持'
    if v in REFUTE:
        return '反对'
    if v in NEUTRAL:
        return '无关'
    return v


def _q_stat(fi: list[bool], fj: list[bool]) -> float | None:
    """成对 Q 统计量：Q=(ad−bc)/(ad+bc)。

    fi/fj 为"是否投反对票"的两条布尔序列（长度相同、同一样本集）。
    分母为 0 时返回 None（两条探针在该批样本上完全同向或完全没票）。
    """
    a = sum(1 for x, y in zip(fi, fj) if x and y)          # 都反对
    d = sum(1 for x, y in zip(fi, fj) if not x and not y)  # 都不反对
    b = sum(1 for x, y in zip(fi, fj) if x and not y)      # i 反对、j 不反对
    c = sum(1 for x, y in zip(fi, fj) if not x and y)      # i 不反对、j 反对
    den = a * d + b * c
    if den == 0:
        return None
    return (a * d - b * c) / den


def analyse(data: dict) -> dict:
    probes = list(data.get('probes') or [])
    samples = data.get('samples') or []
    warnings: list[str] = []
    if len(probes) < 2:
        return {'error': '探针少于 2 条，无法谈独立性', 'n_probes': len(probes)}
    n = len(samples)
    if n < 10:
        warnings.append(f'样本只有 {n} 条（<10）⇒ Q 统计量不稳定，结论标"不足"')

    # ---- 1) 成对 Q 与一致率 ------------------------------------------------
    eff: dict[str, list[bool]] = {p: [] for p in probes}   # 有效票：是否反对
    used: dict[str, int] = {p: 0 for p in probes}
    for s in samples:
        votes = {k: _norm(v) for k, v in (s.get('votes') or {}).items()}
        for p in probes:
            v = votes.get(p, '无关')
            if v == '无关':
                continue
            used[p] += 1
            eff[p].append(v == '反对')

    q_matrix: dict[str, dict[str, float | None]] = {}
    pair_cov: dict[str, dict[str, int]] = {}
    qs: list[float] = []
    agreements: list[float] = []
    for i, p in enumerate(probes):
        q_matrix[p] = {}
        pair_cov[p] = {}
        for j, q in enumerate(probes):
            if j <= i:
                continue
            # 只取两条探针都有效的样本
            fi, fj = [], []
            for s in samples:
                votes = {k: _norm(v) for k, v in (s.get('votes') or {}).items()}
                vi, vj = votes.get(p, '无关'), votes.get(q, '无关')
                if vi == '无关' or vj == '无关':
                    continue
                fi.append(vi == '反对')
                fj.append(vj == '反对')
            pair_cov[p][q] = len(fi)
            # 共现样本 <5 时 Q 不可估计；"估不出"不等于"独立"
            if len(fi) < 5:
                q_matrix[p][q] = None
                continue
            qv = _q_stat(fi, fj)
            q_matrix[p][q] = None if qv is None else round(qv, 3)
            agree = sum(1 for x, y in zip(fi, fj) if x == y) / len(fi)
            agreements.append(agree)
            if qv is not None:
                qs.append(qv)

    k = len(probes)
    mean_abs_q = (sum(abs(x) for x in qs) / len(qs)) if qs else None
    mean_pos_q = (sum(max(0.0, x) for x in qs) / len(qs)) if qs else None
    if not qs:
        n_eff = None
        warnings.append(
            f'没有任何一对探针的共现样本 ≥5 ⇒ Q 无法估计。'
            f'此时只能报"独立性未验证"，不得把名义 {k} 条探针当成 {k} 份独立证据')
    else:
        n_eff = k / (1.0 + (k - 1) * mean_pos_q) if k > 1 else 1.0
        n_eff = max(1.0, min(float(k), n_eff))
        if n_eff <= k / 2:
            warnings.append(
                f'有效独立探针数 {n_eff:.1f}/{k} ≤ 一半 ⇒ 名义票数里有伪多数，'
                f'聚合时不应按 {k} 票等权计')

    # ---- 2) 冗余效率（需要 truth）-----------------------------------------
    redundancy = None
    have_truth = [s for s in samples if s.get('truth') in ('可信', '不稳')]
    if have_truth:
        per_acc: dict[str, float | None] = {}
        for p in probes:
            ok = tot = 0
            for s in have_truth:
                v = _norm((s.get('votes') or {}).get(p, '无关'))
                if v == '无关':
                    continue
                pred = '可信' if v == '支持' else '不稳'
                ok += int(pred == s['truth'])
                tot += 1
            # 从不投有效票的探针不给准确率——弃权不是答错
            per_acc[p] = (ok / tot) if tot else None

        def majority(vs: list[str]) -> str | None:
            c = {'可信': 0, '不稳': 0}
            for v in vs:
                if v == '支持':
                    c['可信'] += 1
                elif v == '反对':
                    c['不稳'] += 1
            if c['可信'] == c['不稳']:
                return None
            return '可信' if c['可信'] > c['不稳'] else '不稳'

        # 只把"投过有效票"的探针纳入投票；弃权探针不能按 0% 准确率算
        valid = [p for p in probes if per_acc[p] is not None]
        ps = [per_acc[p] for p in valid]
        nv = len(ps)
        mean_ind = (sum(ps) / nv) if nv else 0.0
        actual_ok = 0
        indep_exp = 0.0
        indep_n = 0
        # 🔴 2026-12-04 按 arXiv:2607.02808 Eq.4 改为 Σgain/Σheadroom 聚合：
        #    逐样本算 gain/headroom 再取平均，在 headroom≈0 的样本上会爆炸；
        #    先跨样本求和再相除，等价于原文对子集 S 的 Σ 聚合。
        gain_sum = 0.0
        head_sum = 0.0
        for s in have_truth:
            vs = [_norm((s.get('votes') or {}).get(p, '无关')) for p in valid]
            m = majority(vs)
            # 独立假设下多数投票正确的期望
            exp = 0.0
            for mask in range(1 << nv):
                if bin(mask).count('1') * 2 <= nv:
                    continue
                prob = 1.0
                for i in range(nv):
                    prob *= ps[i] if (mask >> i) & 1 else (1 - ps[i])
                exp += prob
            indep_exp += exp
            if m is None:
                continue
            indep_n += 1
            actual_ok += int(m == s['truth'])
            gain_sum += int(m == s['truth']) - mean_ind
            head_sum += exp - mean_ind
        if indep_n and valid:
            actual = actual_ok / indep_n
            indep_avg = indep_exp / len(have_truth)
            eff_ratio = (gain_sum / head_sum) if abs(head_sum) > 1e-9 else None
            redundancy = {
                'n_truth': len(have_truth),
                'n_valid_probes': len(valid),
                'per_probe_acc': {p: (None if a is None else round(a, 3))
                                  for p, a in per_acc.items()},
                'mean_individual_acc': round(mean_ind, 3),
                'expected_independent_acc': round(indep_avg, 3),
                'actual_majority_acc': round(actual, 3),
                'gain_sum': round(gain_sum, 3),
                'headroom_sum': round(head_sum, 3),
                'redundancy_eff': None if eff_ratio is None else round(eff_ratio, 3),
            }
            if eff_ratio is not None and eff_ratio < 0.5:
                warnings.append(
                    f'冗余效率 {eff_ratio:.2f} < 0.5 ⇒ 多数投票只吃到不到一半的'
                    f'独立假设收益（与 arXiv:2607.02808 在 LLM 上的现象同向）')

    # ---- 3) 反例（变质）击杀率 --------------------------------------------
    mutants = None
    mut = [s for s in samples if s.get('mutant_of')]
    if mut:
        killed = 0
        for s in mut:
            expect = _norm(s.get('expect', '反对'))
            vs = [_norm((s.get('votes') or {}).get(p, '无关')) for p in probes]
            got = '反对' if '反对' in vs else ('支持' if '支持' in vs else '无关')
            killed += int(got == expect)
        mutants = {'n': len(mut), 'killed': killed,
                   'kill_rate': round(killed / len(mut), 3)}

    return {
        'n_probes': k,
        'n_samples': n,
        'n_effective_votes': used,
        'q_matrix': q_matrix,
        'pair_coverage': pair_cov,
        'mean_abs_q': None if mean_abs_q is None else round(mean_abs_q, 3),
        'mean_agreement': round(sum(agreements) / len(agreements), 3) if agreements else None,
        'n_eff': None if n_eff is None else round(n_eff, 2),
        'redundancy': redundancy,
        'mutants': mutants,
        'warnings': warnings,
    }


def selftest() -> int:
    """三种合成材料：完全相关 / 独立 / 互补，外加一次反例击杀。"""
    bad = 0

    def chk(name, cond, extra=''):
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    def make(votes_list, truth=None):
        return {'probes': ['A', 'B', 'C'],
                'samples': [{'id': f's{i}', 'votes': v,
                             **({'truth': truth[i]} if truth else {})}
                            for i, v in enumerate(votes_list)]}

    # 1) 三条完全相同的探针：Q=1、n_eff=1
    same = [{'A': '反对', 'B': '反对', 'C': '反对'},
            {'A': '支持', 'B': '支持', 'C': '支持'}] * 6
    r = analyse(make(same))
    chk('完全相关 → Q=1', all(v == 1.0 for row in r['q_matrix'].values()
                              for v in row.values()), f"Q={r['mean_abs_q']}")
    chk('完全相关 → 有效探针=1', abs(r['n_eff'] - 1.0) < 1e-9, f"n_eff={r['n_eff']}")
    chk('完全相关 → 伪多数告警', any('伪多数' in w for w in r['warnings']))

    # 2) 三条互补/独立：A 反对前 6 条，B 反对后 6 条，C 交替
    indep = []
    for i in range(12):
        indep.append({'A': '反对' if i < 6 else '支持',
                      'B': '支持' if i < 6 else '反对',
                      'C': '反对' if i % 2 == 0 else '支持'})
    r = analyse(make(indep))
    chk('互补/独立 → 有效探针 > 2', r['n_eff'] > 2.0, f"n_eff={r['n_eff']}")
    chk('互补/独立 → 无伪多数告警', not any('伪多数' in w for w in r['warnings']))

    # 3) 冗余效率：三条同源探针各有 75% 准确率，多数投票仍是 75%
    #    ⇒ 独立假设本应带来约 84% 的收益，实际增益 0，冗余效率应为 0。
    truth = ['可信' if i % 2 == 0 else '不稳' for i in range(12)]
    sync = []
    for i, t in enumerate(truth):
        pred = t if i >= 3 else ('不稳' if t == '可信' else '可信')   # 前 3 条全错
        vote = '支持' if pred == '可信' else '反对'
        sync.append({'A': vote, 'B': vote, 'C': vote})
    r = analyse(make(sync, truth))
    chk('完全同源 → 冗余效率≈0',
        r['redundancy'] is not None and r['redundancy']['redundancy_eff'] is not None
        and abs(r['redundancy']['redundancy_eff']) < 1e-9,
        f"eff={r['redundancy']['redundancy_eff'] if r['redundancy'] else None}")

    # 4) 反例击杀：注入的变异样本被反对票击杀
    m = make([{'A': '反对', 'B': '反对', 'C': '无关'},
              {'A': '反对', 'B': '无关', 'C': '无关'}])
    for s in m['samples']:
        s['mutant_of'] = 'clean'
        s['expect'] = '反对'
    r = analyse(m)
    chk('反例击杀率=1.0', r['mutants'] and r['mutants']['kill_rate'] == 1.0,
        f"kill={r['mutants']}")

    # 5) 样本太少必须显式告警
    r = analyse(make([{'A': '支持', 'B': '支持', 'C': '支持'}]))
    chk('样本 <10 → 标不足', any('不足' in w for w in r['warnings']))

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='探针独立性 / 冗余效率量具')
    ap.add_argument('--input', help='JSON 路径')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest or not a.input:
        return selftest()
    data = json.loads(Path(a.input).read_text(encoding='utf-8'))
    r = analyse(data)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if (r.get('n_eff') or 0) > 1 else 1


if __name__ == '__main__':
    raise SystemExit(main())
