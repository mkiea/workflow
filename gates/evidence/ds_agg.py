"""等权投票 vs Dawid-Skene 加权聚合：谁更适合当"复核"。

背景（用户 2026-12-02：「群算法或者改进群算法复核呢」）
----------------------------------------------------
现在的 `consensus` 是**等权**多数票。但探针不是同等可靠：
  · 数字核对一旦命中，几乎不会错（强判据）
  · §9/§10 关系类型可能因为措辞差异而误判（弱判据）
等权投票遇到"3 个弱判据说反对、1 个强判据说支持"时会投错。

Dawid-Skene（1979）就是干这个的：不预设谁可靠，用 **EM** 从数据里联合估计
  ① 每道题的隐藏真值  ② 每个探针的灵敏度/特异度
再把票按估计出的可靠度加权。

它会不会赢，只能拿数据说话。这里在 560 例（标签由构造决定，客观）上对撞：
  · 基线 A：现行规则（反对=否决，否则看有没有支持）
  · 基线 B：等权多数票（把"无关"当弃权）
  · 新法 C：Dawid-Skene 加权后验

⚠ 前提：DS 需要"探针之间条件独立"。我们的探针共用同一张卡片的文本，
独立性不成立 —— 所以 DS 的权重只能当**经验权重**看，不能当因果解释。
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from card_audit import audit, parse_sections          # noqa: E402
from gate_eval_large import _first, _perturb_number, CARDS   # noqa: E402

N_CROSS = 5
SEED = 20261202
LAB = {'支持': 1, '反对': 0, '无关': None}      # None = 弃权


def collect():
    """跑一遍全部案例，返回 [(probes_votes, truth_label, tag)]。"""
    rng = random.Random(SEED)
    parsed = {}
    for c in sorted(CARDS.glob('*.md')):
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) >= 25:
            parsed[c] = {'md': md, 'sec': sec, 's7': s7}
    keys = sorted(parsed)

    cases = []
    for c in keys:
        cases.append((c, parsed[c]['s7'], 1, '同卡正例'))
    for c in keys:
        others = [x for x in keys if x != c]
        for o in rng.sample(others, min(N_CROSS, len(others))):
            cases.append((c, parsed[o]['s7'], 0, '跨卡负例'))
    for c in keys:
        p = _perturb_number(parsed[c]['s7'])
        if p:
            cases.append((c, p, 0, '改数字'))
        cases.append((c, parsed[c]['s7'] + ' 该结论在 Qwen2.5 上同样成立', 0, '塞对象'))

    rows = []
    for c, use, y, tag in cases:
        r = audit(str(c), use)
        votes = []
        for p in r['probes']:
            kind = p['verdict']
            votes.append(LAB.get(kind, None))
        rows.append({'votes': votes, 'y': y, 'tag': tag,
                     'routes': [p['route'] for p in r['probes']],
                     'curr_pass': r['verdict'] == '可信'})
    return rows


def majority_pass(votes):
    """等权多数（弃权不计）。"""
    s = [v for v in votes if v is not None]
    if not s:
        return False
    return sum(s) * 2 > len(s)


def dawid_skene(V, iters=60, seed=0):
    """二元 DS：V[i][j] ∈ {0,1,None}。返回 (alpha, beta, pi)。"""
    rng = np.random.default_rng(seed)
    n, k = len(V), len(V[0])
    alpha = rng.uniform(0.7, 0.9, k)          # P(说1 | 真1)
    beta = rng.uniform(0.7, 0.9, k)           # P(说0 | 真0)
    pi = 0.5
    for _ in range(iters):
        # E：后验
        logp1 = np.full(n, np.log(pi))
        logp0 = np.full(n, np.log(1 - pi))
        for i in range(n):
            for j in range(k):
                v = V[i][j]
                if v is None:
                    continue
                logp1[i] += np.log(alpha[j] if v == 1 else 1 - alpha[j])
                logp0[i] += np.log(1 - beta[j] if v == 1 else beta[j])
        m = np.maximum(logp1, logp0)
        p1 = np.exp(logp1 - m) / (np.exp(logp1 - m) + np.exp(logp0 - m))
        # M
        pi = float(np.clip(p1.mean(), 1e-6, 1 - 1e-6))
        for j in range(k):
            both1 = [i for i in range(n) if V[i][j] == 1]
            both0 = [i for i in range(n) if V[i][j] == 0]
            # 🔴 分母必须只算**该探针实际投过票**的样本（2026-12-02 实测踩坑）：
            #    绝大多数样本对该探针是"弃权"，若用全部 n 当分母，
            #    α/β 会被稀释到 0.001，聚合直接崩成 31.8% 准确率。
            obs = [i for i in range(n) if V[i][j] is not None]
            a_num = sum(p1[i] for i in both1)
            a_den = sum(p1[i] for i in obs)
            b_num = sum(1 - p1[i] for i in both0)
            b_den = sum(1 - p1[i] for i in obs)
            alpha[j] = float(np.clip(a_num / a_den, 1e-3, 1 - 1e-3)) if a_den > 0 else 0.5
            beta[j] = float(np.clip(b_num / b_den, 1e-3, 1 - 1e-3)) if b_den > 0 else 0.5
    return alpha, beta, pi


def ds_pass(votes, alpha, beta, pi):
    logp1, logp0 = np.log(pi), np.log(1 - pi)
    for j, v in enumerate(votes):
        if v is None:
            continue
        logp1 += np.log(alpha[j] if v == 1 else 1 - alpha[j])
        logp0 += np.log(1 - beta[j] if v == 1 else beta[j])
    return logp1 > logp0


def main() -> int:
    rows = collect()
    print(f'案例 {len(rows)}；探针数 {len(rows[0]["votes"])}')
    V = [r['votes'] for r in rows]
    y = np.array([r['y'] for r in rows])

    # 基线
    curr = np.array([r['curr_pass'] for r in rows], dtype=int)
    maj = np.array([majority_pass(v) for v in V], dtype=int)
    print(f'  现行规则  准确率 {(curr == y).mean()*100:5.1f}%'
          f'  正例召回 {(curr[y==1]==1).mean()*100:5.1f}%'
          f'  负例召回 {(curr[y==0]==0).mean()*100:5.1f}%')
    print(f'  等权多数  准确率 {(maj == y).mean()*100:5.1f}%'
          f'  正例召回 {(maj[y==1]==1).mean()*100:5.1f}%'
          f'  负例召回 {(maj[y==0]==0).mean()*100:5.1f}%')

    alpha, beta, pi = dawid_skene(V)
    print(f'\nDS 学到的探针可靠度（α=灵敏度, β=特异度，>0.5 才算有信息量）：')
    for j, name in enumerate(rows[0]['routes']):
        short = name.split('(')[0][:16]
        print(f'  [{j}] {short:18s} α={alpha[j]:.3f}  β={beta[j]:.3f}')

    dp = np.array([ds_pass(v, alpha, beta, pi) for v in V], dtype=int)
    print(f'\n  DS 加权   准确率 {(dp == y).mean()*100:5.1f}%'
          f'  正例召回 {(dp[y==1]==1).mean()*100:5.1f}%'
          f'  负例召回 {(dp[y==0]==0).mean()*100:5.1f}%')
    print(f'  先验 π(真值=1) 估计 {pi:.3f}')

    out = Path(__file__).resolve().parent / '_ds_compare.json'
    out.write_text(json.dumps({
        'n': len(rows),
        'acc': {'current': float((curr == y).mean()),
                'majority': float((maj == y).mean()),
                'dawid_skene': float((dp == y).mean())},
        'alpha': [round(float(x), 3) for x in alpha],
        'beta': [round(float(x), 3) for x in beta],
        'routes': rows[0]['routes'],
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
