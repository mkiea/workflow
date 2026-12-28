"""P7 极性探针的对称检验：同一种编辑，只差"极性反不反"。

为什么要对称（纪律：对照组与实验组结构必须对称）：
如果只测"反转负例被拦了多少"，那可能是任何探针拦的、也可能是字面掉下去拦的。
必须同时测"**同样改一个词，但保义**"——这两组的编辑幅度完全一样，
唯一的差别是极性，于是：
  反转拦得住 & 保义放得过 ⇒ 差别来自极性（P7 有功）
  两组一起被拦            ⇒ 是"改了字"就被拦，P7 没功劳
  两组一起放行            ⇒ P7 没生效

三组材料：
  ① 反转    把方向词换成反义   期望拦
  ② 同义    把方向词换成同义   期望放行   ← 这组是"误伤检验"，且**非恒真**
  ③ 原文    不动              期望放行   ← 自反，只能当 sanity，不能算证据

⚠ ③ 是恒真的（要求和它对得上，本来就对得上），拿它证明"不误伤"是自欺。
   真正有分辨力的是 ②。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import audit, polarity                        # noqa: E402
from gate_eval_large import CARDS, _first, _perturb_number    # noqa: E402

# 极性反转对（同 polarity_probe）
ANT = [('提升', '降低'), ('提高', '降低'), ('改善', '恶化'), ('优于', '劣于'),
       ('增加', '减少'), ('上涨', '下跌'), ('增益', '损害'), ('有效', '无效'),
       ('增强', '削弱'), ('支持', '否定'), ('缓解', '加剧')]
# 同义对（极性不变）。左边必须在 card_audit.POL_* 里、右边也必须在，
# 否则替换后极性算成 0 ⇒ P7 因"判不出"而放行，把"测不出"伪装成"没误伤"。
SYN = [('提升', '提高'), ('提高', '提升'), ('改善', '改进'), ('优化', '改善'),
       ('优于', '好于'), ('增加', '增多'), ('上涨', '上升'), ('增益', '收益'),
       ('有效', '管用'), ('增强', '加强'), ('支持', '支撑'), ('缓解', '减轻'),
       ('降低', '下降'), ('下降', '降低'), ('减少', '缩减'), ('恶化', '变差'),
       ('劣于', '差于')]


def swap_first(s: str, pairs) -> tuple[str, str, str] | None:
    best = None
    for a, b in pairs:
        i = s.find(a)
        if i < 0:
            continue
        if best is None or i < best[0]:
            best = (i, a, b)
    if best is None:
        return None
    i, a, b = best
    return s[:i] + b + s[i + len(a):], a, b


def main() -> int:
    cards = sorted(CARDS.glob('*.md'))
    rows = []
    for c in cards:
        md = c.read_text(encoding='utf-8', errors='replace')
        from card_audit import parse_sections
        s7 = _first(parse_sections(md).get(7, ''))
        if len(s7) < 25:
            continue
        ant = swap_first(s7, ANT)
        syn = swap_first(s7, SYN)
        if not ant or not syn:
            continue
        rows.append((c, s7, ant, syn))

    print('=' * 76)
    print('P7 极性探针：对称检验')
    print('=' * 76)
    print(f'可构造的卡片 {len(rows)}\n')

    def run(sel, tag):
        ok = 0
        by_p7 = 0
        examples = []
        for c, s7, ant, syn in rows:
            use = sel(s7, ant, syn)
            r = audit(str(c), use)
            blocked = (r['verdict'] != '可信')
            p7 = [p for p in r.get('probes', []) if p['route'].startswith('极性')]
            p7_bad = any(p['verdict'] == '反对' for p in p7)
            ok += blocked
            by_p7 += p7_bad
            if blocked and len(examples) < 4:
                who = [p['route'][:40] for p in r['probes'] if p['verdict'] == '反对']
                examples.append((c.name, who))
        return ok, by_p7, examples

    n = len(rows)
    r_ant, p_ant, ex_ant = run(lambda s, a, y: a[0], '反转')
    r_syn, p_syn, ex_syn = run(lambda s, a, y: y[0], '同义')
    r_id, p_id, _ = run(lambda s, a, y: s, '原文')

    print(f'① 反转（该拦）      拦住 {r_ant:>3}/{n} = {r_ant/n*100:5.1f}%   '
          f'其中 P7 投反对 {p_ant}')
    print(f'② 同义（该放行）    拦住 {r_syn:>3}/{n} = {r_syn/n*100:5.1f}%   '
          f'其中 P7 投反对 {p_syn}   ← 这数越小越好（误伤）')
    print(f'③ 原文（该放行）    拦住 {r_id:>3}/{n} = {r_id/n*100:5.1f}%   '
          f'（恒真对照，仅 sanity）')

    print('\n解读：')
    gap = r_ant / n - r_syn / n
    if gap > 0.3:
        print(f'  反转 vs 同义的差距 {gap*100:.0f} 个百分点 ⇒ 拦住反转不是靠"改了字"，')
        print(f'  是极性这一维起了作用。')
    elif gap > 0.05:
        print(f'  差距 {gap*100:.0f} 个百分点 ⇒ 有作用但不大，需要看误伤明细。')
    else:
        print(f'  差距 {gap*100:.0f} 个百分点 ⇒ 两组表现一样，说明拦不拦跟极性无关，')
        print(f'  P7 没起作用（或者被别的探针盖过了）。')

    if p_syn:
        print(f'\n  ⚠ 同义组被 P7 拦了 {p_syn} 条 —— 那是把"换了个说法"当成"说反了"，属误伤。')
    if ex_ant:
        print('\n反转被拦的例子：')
        for name, who in ex_ant[:3]:
            print(f'  {name[:30]:<30} {who[:2]}')

    out = HERE / '_p7_symmetry.json'
    out.write_text(json.dumps({
        'n': n,
        'reversed': {'blocked': r_ant, 'by_p7': p_ant},
        'synonym': {'blocked': r_syn, 'by_p7': p_syn},
        'identity': {'blocked': r_id},
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
