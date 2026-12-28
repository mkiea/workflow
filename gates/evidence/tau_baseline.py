"""τ 基线：把「正确率」换成「比瞎蒙高多少」。

为什么需要它（用户 2026-12-02「自省」）：
评估集是 71 正 / 489 负，负例占 87.3%。在这个比例下，**一个恒返回"拦"的
常量函数就能拿到 87.3%**。所以"总准确率 96.x%"这个数字本身说服力有限，
必须先减掉 τ（瞎蒙基线）才知道真本事有多少。

三种 τ：
  全放行   71/560 = 12.68%      （恒 True）
  全拦    489/560 = 87.32%      （恒 False）  ← 真正的对手
  随机     按先验二选一，期望 50%（理论值）

为什么按子类再算一遍 τ：
总样本里正例只占 12.7%，负例占 87.3% ⇒ 总准确率被负例主导。而负例分三支，
难度差得很远（跨卡负例几乎白送）。**每个子类内的最优常量策略**才是该子类
真正的 τ：
  负例子类 → τ = 100%（全拦），我们的准确率减掉 100% 才是真增益
  正例子类 → τ =   0%（全拦下正例全错），反过来

这个减法会暴露一个总准确率掩盖的事实：某个子类可能**不如常量函数**。

口径声明（纪律 82「先声明怎么数」）：
  · 按**例子**数，不按卡片数
  · 正确数 = round(n * acc)，来自 _gate_eval_large.json
  · CI 用 Wilson 区间（不假设正态，小样本更稳），z=1.96
  · 平衡准确率 = (灵敏度 + 特异度)/2，两类等权

用法：
  python gates/evidence/tau_baseline.py
  python gates/evidence/tau_baseline.py --json gates/evidence/_gate_eval_large.json
  python gates/evidence/tau_baseline.py --selftest
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_JSON = Path(__file__).resolve().parent / '_gate_eval_large.json'

# 子类 → (是不是负例, 中文名)
SUBSETS = {
    'pos':   (False, '正例·该放行'),
    'cross': (True,  '负例·跨卡错配'),
    'num':   (True,  '负例·改动数字'),
    'obj':   (True,  '负例·塞入对象'),
}
Z = 1.96


def wilson(k: float, n: int, z: float = Z) -> tuple[float, float]:
    """Wilson 得分区间。k 可为小数（因为我们只有 n*acc）。"""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1.0 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def analyse(n: dict, acc: dict) -> dict:
    """返回分表 + 总表 + 增益分解。全部数字可由 n/acc 手算复现。"""
    rows = []
    for key, (is_neg, label) in SUBSETS.items():
        if key not in n:
            continue
        cnt = n[key]
        right = round(cnt * acc[key])
        # 子类的 τ = 该子类内的最优常量策略
        tau_local = 1.0 if is_neg else 0.0
        rows.append({
            'key': key, 'label': label, 'neg': is_neg, 'n': cnt,
            'right': right, 'acc': right / cnt if cnt else 0.0,
            'tau': tau_local,
            'gain_pp': 100.0 * (right / cnt - tau_local) if cnt else 0.0,
        })

    total_n = sum(r['n'] for r in rows)
    total_right = sum(r['right'] for r in rows)
    n_pos = sum(r['n'] for r in rows if not r['neg'])
    n_neg = sum(r['n'] for r in rows if r['neg'])
    right_pos = sum(r['right'] for r in rows if not r['neg'])
    right_neg = sum(r['right'] for r in rows if r['neg'])

    sens = right_pos / n_pos if n_pos else 0.0
    spec = right_neg / n_neg if n_neg else 0.0
    acc_all = total_right / total_n if total_n else 0.0

    tau_reject = n_neg / total_n if total_n else 0.0      # 全拦
    tau_pass = n_pos / total_n if total_n else 0.0        # 全放行

    # 增益分解：正例从 0 提到 sens 拿到的，负例相对"全拦"丢掉的
    gain_from_pos = n_pos * sens / total_n
    loss_from_neg = (n_neg - right_neg) / total_n
    net = acc_all - tau_reject

    lo, hi = wilson(right_pos, n_pos)
    lo_t, hi_t = wilson(total_right, total_n)

    return {
        'rows': rows,
        'total_n': total_n, 'total_right': total_right, 'acc_all': acc_all,
        'n_pos': n_pos, 'n_neg': n_neg,
        'right_pos': right_pos, 'right_neg': right_neg,
        'sens': sens, 'spec': spec,
        'balanced': (sens + spec) / 2,
        'tau_reject': tau_reject, 'tau_pass': tau_pass,
        'net_gain': net,
        'gain_from_pos': gain_from_pos, 'loss_from_neg': loss_from_neg,
        'ci_pos': (lo, hi), 'ci_all': (lo_t, hi_t),
    }


def report(res: dict) -> None:
    print('=' * 68)
    print('τ 基线：把「正确率」减掉「瞎蒙」')
    print('=' * 68)
    print(f'\n【1】分类别（τ = 该子类内的最优常量策略）')
    hdr = f"  {'子类':<16}{'n':>5}{'正确':>6}{'准确率':>9}{'τ':>8}{'真增益':>11}"
    print(hdr)
    print('  ' + '-' * 60)
    for r in res['rows']:
        mark = '  ← 不如常量' if r['gain_pp'] < 0 else ''
        print(f"  {r['label']:<16}{r['n']:>5}{r['right']:>6}"
              f"{r['acc']*100:>8.2f}%{r['tau']*100:>7.0f}%"
              f"{r['gain_pp']:>+10.2f}pp{mark}")

    print(f'\n【2】总表（负例占 {res["n_neg"]/res["total_n"]*100:.1f}%）')
    print(f'  全放行  {res["tau_pass"]*100:>6.2f}%')
    print(f'  全拦    {res["tau_reject"]*100:>6.2f}%   ← 真正的对手')
    print(f'  随机     50.00%（理论值）')
    print(f'  我们    {res["acc_all"]*100:>6.2f}%')
    print(f'  净增益  {res["net_gain"]*100:>+6.2f}pp')

    print(f'\n【3】增益分解（合计应等于净增益）')
    print(f'  正例贡献  +{res["gain_from_pos"]*100:.2f}pp'
          f'   （{res["right_pos"]}/{res["total_n"]}，来自"能放行"）')
    print(f'  负例损失  -{res["loss_from_neg"]*100:.2f}pp'
          f'   （漏拦 {res["n_neg"]-res["right_neg"]}/{res["total_n"]}）')
    print(f'  合计      {res["net_gain"]*100:+.2f}pp')

    print(f'\n【4】两类等权（去掉类别不平衡）')
    print(f'  灵敏度 {res["sens"]*100:.2f}%  '
          f'95%CI [{res["ci_pos"][0]*100:.1f}, {res["ci_pos"][1]*100:.1f}]'
          f'  (n={res["n_pos"]})')
    print(f'  特异度 {res["spec"]*100:.2f}%  (n={res["n_neg"]})')
    print(f'  平衡准确率 {res["balanced"]*100:.2f}%')

    bad = [r for r in res['rows'] if r['gain_pp'] < 0]
    print('\n【5】结论')
    if bad:
        names = '、'.join(r['label'] for r in bad)
        print(f'  · {names} 这几类里，我们**不如恒返回"拦"**。')
        print(f'  · 也就是说总准确率高出全拦的 {res["net_gain"]*100:+.2f}pp，')
        print(f'    全部来自正例召回，拦错例这一侧是负贡献。')
    else:
        print(f'  · 每个子类都优于该子类的常量策略。')


def selftest() -> int:
    """喂三组构造，验证计算器本身没写错（纪律 152：恒真/无差异/有差异）。"""
    ok = 0
    cases = []

    # ① 完美分类：正例全对、负例全对 ⇒ 净增益 = 1 - 负例占比
    cases.append(('完美分类', {'pos': 50, 'cross': 100, 'num': 50, 'obj': 50},
                  {'pos': 1.0, 'cross': 1.0, 'num': 1.0, 'obj': 1.0},
                  {'acc_all': 1.0, 'net_gain': 1.0 - 200 / 250,
                   'gain_from_pos': 50 / 250, 'loss_from_neg': 0.0}))
    # ② 恒拦：所有负例对、所有正例错 ⇒ 准确率恰等于负例占比，净增益 0
    cases.append(('恒拦', {'pos': 50, 'cross': 100, 'num': 50, 'obj': 50},
                  {'pos': 0.0, 'cross': 1.0, 'num': 1.0, 'obj': 1.0},
                  {'acc_all': 200 / 250, 'net_gain': 0.0,
                   'gain_from_pos': 0.0, 'loss_from_neg': 0.0}))
    # ③ 恒放行：正例全对、负例全错 ⇒ 准确率 = 正例占比，净增益为负
    cases.append(('恒放行', {'pos': 50, 'cross': 100, 'num': 50, 'obj': 50},
                  {'pos': 1.0, 'cross': 0.0, 'num': 0.0, 'obj': 0.0},
                  {'acc_all': 50 / 250, 'net_gain': 50 / 250 - 200 / 250,
                   'gain_from_pos': 50 / 250, 'loss_from_neg': 200 / 250}))

    for name, n, acc, want in cases:
        r = analyse(n, acc)
        for k, v in want.items():
            got = r[k]
            if abs(got - v) > 1e-9:
                print(f'  ✗ {name}.{k}: 得 {got:.6f} 期望 {v:.6f}')
                break
        else:
            ok += 1
            print(f'  ✓ {name}（acc={r["acc_all"]*100:.1f}% '
                  f'净增益{r["net_gain"]*100:+.1f}pp 分解自洽）')

    # ④ Wilson 边界：0/0 与 n/n 不出界
    lo, hi = wilson(0, 10)
    ok += 1 if lo == 0.0 and 0 < hi < 1 else 0
    print(f'  {"✓" if lo == 0.0 and 0 < hi < 1 else "✗"} Wilson(0/10)=[{lo:.3f},{hi:.3f}]')
    lo, hi = wilson(10, 10)
    ok += 1 if hi == 1.0 and 0 < lo < 1 else 0
    print(f'  {"✓" if hi == 1.0 and 0 < lo < 1 else "✗"} Wilson(10/10)=[{lo:.3f},{hi:.3f}]')

    # ⑤ 分解恒等式：正例贡献 - 负例损失 == 净增益
    r = analyse({'pos': 71, 'cross': 355, 'num': 63, 'obj': 71},
                {'pos': 0.9718, 'cross': 1.0, 'num': 0.8254, 'obj': 0.9155})
    lhs = r['gain_from_pos'] - r['loss_from_neg']
    ok += 1 if abs(lhs - r['net_gain']) < 1e-9 else 0
    print(f'  {"✓" if abs(lhs - r["net_gain"]) < 1e-9 else "✗"} '
          f'分解恒等式 {lhs*100:+.2f}pp == {r["net_gain"]*100:+.2f}pp')

    print(f'\n  {ok}/{len(cases)+3} 通过')
    return 0 if ok == len(cases) + 3 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=str(DEFAULT_JSON))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    p = Path(a.json)
    if not p.exists():
        print(f'找不到 {p}')
        return 2
    d = json.loads(p.read_text(encoding='utf-8'))
    res = analyse(d['n'], d['acc'])
    report(res)
    return 0


if __name__ == '__main__':
    sys.exit(main())
