# -*- coding: utf-8 -*-
"""穷举率（覆盖率）估计：我到底读够/列够了没有。

问题（用户 2026-12-02）
----------------------
"精读论文"和"方法穷举"都有同一个隐变量：**分母**。
我只知道自己找到 N 个，不知道一共有多少 —— 所以"够不够"无从判断。

标准解法是**捕获-再捕获**（capture-recapture），不是自创指标：
  · Rücker et al. 2011, J Clin Epidemiol 64(12):1364-1372
    （DOI 10.1016/j.jclinepi.2011.03.008）用它对系统综述的**检索完整性**估漏检数；
  · 一项重症医学系统综述实测：估计 28,839 篇、实际检出 4,462 篇 ⇒ 覆盖率 15%；
  · Poorolajal et al. 2010, JRMS 15(2) 明确指出：**重叠不足时似然函数变平、估计不稳定**。

所以本模块的硬规则：**重叠不足就拒绝给数**（判"不足"），不给一个假装精确的估计。

两种估计量（都是教科书标准）：
  · Chao1（abundance）：S_obs + f1²/(2·f2)，f1=只出现1次的项，f2=出现2次的
  · Chao2（incidence，适用于"K 条检索路径"）：S_obs + Q1²/(2·Q2)，
    Q1=只在1条路径出现，Q2=在2条路径出现
本模块用 **Chao2**（输入天然是多条路径），同时把 Chao1 打出来做交叉参考。

输入（probes.json）：每条"检索路径"给了哪些"项"（论文/方法族/参数名都行）
[
  {"route": "arXiv:2203.11171 引用网络", "items": ["SC", "Maj@K", "加权投票"]},
  {"route": "OpenAlex title.search",     "items": ["SC", "best-of-N", "验证器"]},
  {"route": "CNKI 学位论文",             "items": ["SC", "Maj@K"]}
]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def _chao2(sets):
    """incidence-based Chao2；返回 (估计总数, Q1, Q2)。"""
    S = len(set().union(*sets)) if sets else 0
    inc = Counter()
    for s in sets:
        for x in s:
            inc[x] += 1
    q1 = sum(1 for v in inc.values() if v == 1)
    q2 = sum(1 for v in inc.values() if v == 2)
    if q2 == 0:
        return float('nan'), q1, q2       # 分母为 0 ⇒ 不稳定，不给数
    return S + (q1 * q1) / (2.0 * q2), q1, q2


def _chao1(sets):
    """abundance-based Chao1（把每条路径的命中当一次观测）。"""
    cnt = Counter()
    for s in sets:
        for x in s:
            cnt[x] += 1
    f1 = sum(1 for v in cnt.values() if v == 1)
    f2 = sum(1 for v in cnt.values() if v == 2)
    S = len(cnt)
    if f2 == 0:
        return float('nan'), f1, f2
    return S + (f1 * f1) / (2.0 * f2), f1, f2


def coverage(probes, min_routes: int = 3, min_overlap: int = 2,
             good_at: float = 0.10):
    """probes: [{"route": str, "items": [str, ...]}, ...] → 审计结果 dict。"""
    sets = [set(str(x) for x in p.get('items') or []) for p in probes]
    sets = [s for s in sets if s]
    routes = [p.get('route', f'route{i}') for i, p in enumerate(probes)]
    if len(sets) < min_routes:
        return {'verdict': '不足',
                'note': f'只有 {len(sets)} 条检索路径（要求 ≥{min_routes}），不下结论',
                'n_routes': len(sets)}

    seen = set().union(*sets)
    S_obs = len(seen)
    # 逐路径累积曲线：第 k 条之后又新增了几个
    acc, cur = [], set()
    for s in sets:
        new = s - cur
        cur |= s
        acc.append(len(new))

    est2, q1, q2 = _chao2(sets)
    est1, f1, f2 = _chao1(sets)
    # 样本覆盖度（Good-Turing 口径）：1 − 只见过一次的比例
    total_hits = sum(len(s) for s in sets)
    c_cov = 1.0 - q1 / total_hits if total_hits else 0.0

    out = {
        'n_routes': len(sets),
        'observed': S_obs,
        'new_per_route': acc,
        'q1_singleton': q1, 'q2_doubleton': q2,
        'chao2_total': None if est2 != est2 else round(est2, 1),
        'chao1_total': None if est1 != est1 else round(est1, 1),
        'route_coverage': round(c_cov, 3),
        'routes': routes,
    }

    # 🔴 先处理"全都被多条路径命中"这种**最强的饱和证据**（2026-12-02 自检抓到）：
    #    Q1=Q2=0 意味着每一项都出现在 ≥3 条路径里，一个都没漏。
    #    我原来把它当成"重叠不足"拒绝，正好把最该判"够"的情况判成了"不足"。
    if q1 == 0 and q2 == 0:
        out['verdict'] = '够'
        out['missing_est'] = 0.0
        out['missing_ratio'] = 0.0
        out['chao2_total'] = float(S_obs)
        out['note'] = (f'全部 {S_obs} 项都被 ≥3 条路径命中，无一遗漏 ⇒ 已穷举')
        return out

    # 硬规则：重叠不足 ⇒ 拒绝给数（Poorolajal 2010 的警告）
    if q2 < min_overlap:
        out['verdict'] = '不足'
        out['note'] = (f'只出现一次的有 {q1} 项、出现两次的只有 {q2} 项 '
                       f'（要求 ≥{min_overlap}）⇒ 估计器不稳定，不给覆盖率')
        out['missing_est'] = None
        return out

    missing = max(0.0, est2 - S_obs)
    ratio = missing / est2 if est2 > 0 else 0.0
    out['missing_est'] = round(missing, 1)
    out['missing_ratio'] = round(ratio, 3)

    # 累积曲线是否饱和：最后一条路径几乎没带来新项
    tail = acc[-1] if acc else 0
    out['tail_new'] = tail
    if ratio <= good_at and tail <= max(1, int(0.05 * S_obs)):
        out['verdict'] = '够'
        out['note'] = (f'Chao2 估总数 {est2:.0f}，已见 {S_obs}，'
                       f'漏检约 {missing:.0f} 项（{ratio*100:.0f}%）；末条路径只新增 {tail} 项 ⇒ 接近饱和')
    else:
        out['verdict'] = '不够'
        out['note'] = (f'Chao2 估总数 {est2:.0f}，已见 {S_obs}，'
                       f'估计还漏 {missing:.0f} 项（{ratio*100:.0f}%）；末条路径新增 {tail} 项 '
                       f'⇒ 继续换路径')
    return out


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='穷举率/覆盖率估计（capture-recapture）')
    ap.add_argument('--probes', help='probes JSON：每条形如 {"route":..., "items":[...]}')
    ap.add_argument('--min-routes', type=int, default=3)
    ap.add_argument('--min-overlap', type=int, default=2)
    ap.add_argument('--good-at', type=float, default=0.10)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest or not a.probes:
        return selftest()
    probes = json.loads(Path(a.probes).read_text(encoding='utf-8'))
    r = coverage(probes, a.min_routes, a.min_overlap, a.good_at)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r['verdict'] == '够' else 1


def selftest() -> int:
    """已知真值的模拟：估计器能不能把真值捞回来；该拒绝时会不会硬给数。"""
    import random
    bad = 0

    def chk(name, cond, extra=''):
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    random.seed(7)
    # 1) 饱和：10 项，5 条路径各抓到 8~10 项
    truth = [f'M{i}' for i in range(10)]
    probes = [{'route': f'R{i}', 'items': random.sample(truth, random.randint(8, 10))}
              for i in range(5)]
    r = coverage(probes)
    chk('饱和样本 → 判"够"', r['verdict'] == '够', r['note'])
    chk('  估值接近真值 10', r.get('chao2_total') and r['chao2_total'] <= 13,
        f"chao2={r.get('chao2_total')}")

    # 2) 远未饱和：50 项，3 条路径各只抓 8 项
    truth2 = [f'X{i}' for i in range(50)]
    probes2 = [{'route': f'R{i}', 'items': random.sample(truth2, 8)} for i in range(3)]
    r2 = coverage(probes2)
    chk('远未饱和 → 判"不够"', r2['verdict'] == '不够', r2['note'])
    chk('  估值远大于已见 24', r2.get('chao2_total') and r2['chao2_total'] > 30,
        f"chao2={r2.get('chao2_total')}")

    # 3) 路径太少 ⇒ 不足
    r3 = coverage(probes2[:2])
    chk('2 条路径 → 不足', r3['verdict'] == '不足', r3['note'])

    # 4) 几乎无重叠（Q2 不足）⇒ 拒绝给数
    probes4 = [{'route': 'A', 'items': ['p', 'q', 'r']},
               {'route': 'B', 'items': ['s', 't', 'u']},
               {'route': 'C', 'items': ['v', 'w', 'x']}]
    r4 = coverage(probes4)
    chk('无重叠 → 拒绝给数', r4['verdict'] == '不足' and r4['missing_est'] is None,
        r4['note'])

    # 5) 真值回收：N=40，5 条路径，每条命中概率 0.35
    truth5 = [f'Y{i}' for i in range(40)]
    probes5 = [{'route': f'R{i}', 'items': [x for x in truth5 if random.random() < 0.35]}
               for i in range(5)]
    r5 = coverage(probes5)
    est = r5.get('chao2_total')
    chk('真值回收在 40 的 0.5~2 倍内', est is not None and 20 <= est <= 80,
        f"真值 40，估 {est}")

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
