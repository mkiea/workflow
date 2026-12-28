"""诊断：改数字/塞对象两类负例，是闸门漏拦，还是负例本身不成立？

背景（2026-12-02 τ 分析）：这两类负例的准确率 82.5% / 91.6%，
**都低于"恒返回拦"的 100%**，也就是在这两支上我们不如常量函数。
但在动手改闸门之前，必须先排除"标签是错的"这种可能——否则会把
量具的毛病当成判据的毛病来修（纪律：先查量具，再下结论）。

可疑点（构造时就埋着的）：
  ① 改数字负例 `_perturb_number` 对整数做 `+17`，得到 18~200 的小整数。
     这类小整数在卡片正文里几乎必然出现（节号、年份、样本量、百分比），
     于是"改过的假数字"照样能在卡里找到 ⇒ P3 判支持 ⇒ 闸门**正确地**
     放行了，错的是"这条应该被拦"这个标签。
  ② 塞对象负例固定注入 `Qwen2.5`。如果这张卡本来就用了 Qwen2.5 当基线，
     那句"该结论在 Qwen2.5 上同样成立"就**不是**错配，标签同样是错的。

判据（三态，互斥）：
  A 标签失效   改后的数字 / Qwen2.5 本来就在卡里 ⇒ 闸门放行无误
  B 真漏拦     改后的东西确实不在卡里，闸门仍放行 ⇒ 闸门的锅
  C 正确拦     不在卡里，闸门也拦了

只有 B 才是缺陷。A 要退回去修构造。
"""
from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from card_audit import audit, parse_sections          # noqa: E402
from gate_eval_large import (                         # noqa: E402
    CARDS, SEED, _first, _perturb_number,
)

OBJ_INJECT = 'Qwen2.5'


def _whole_in(needle: str, hay: str) -> bool:
    """整词匹配：与 card_audit P3 的口径一致，不然诊断和判据不同源。"""
    pat = r'(?<![\d.])' + re.escape(needle.rstrip('%')) + r'(?![\d])'
    return re.search(pat, hay) is not None


def main() -> int:
    cards = sorted(CARDS.glob('*.md'))
    rng = random.Random(SEED)

    parsed = {}
    for c in cards:
        md = c.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        s7 = _first(sec.get(7, ''))
        if len(s7) < 25:
            continue
        parsed[c] = {'s7': s7, 'flat': re.sub(r'\s+', '', md)}

    keys = sorted(parsed)

    # ---- 复现两支负例的构造（必须与 gate_eval_large 完全一致，否则诊断无效）----
    num_cases, obj_cases = [], []
    for c in keys:
        s7 = parsed[c]['s7']
        p = _perturb_number(s7)
        if p:
            num_cases.append((c, p))
        obj_cases.append((c, s7 + f' 该结论在 {OBJ_INJECT} 上同样成立'))

    W = 78
    print('=' * W)
    print('诊断：负例标签是否成立（先查量具，再谈判据）')
    print('=' * W)
    print(f'卡片 {len(keys)} 张 ｜ 改数字 {len(num_cases)} 例 ｜ 塞对象 {len(obj_cases)} 例\n')

    def run(cases):
        rows = []
        for c, use in cases:
            try:
                r = audit(str(c), use)
                passed = (r['verdict'] == '可信')
                alert = r.get('alert') or ''
            except Exception as e:                     # noqa: BLE001
                passed, alert = False, f'ERROR {e}'[:70]
            rows.append({'card': c.name, 'use': use, 'passed': passed, 'alert': alert})
        return rows

    # ================= ① 改数字 =================
    nrows = run(num_cases)
    a = b = c_ok = 0
    bad = []
    for c, use in num_cases:
        row = next(r for r in nrows if r['card'] == c.name and r['use'] == use)
        orig_nums = re.findall(r'\d+(?:\.\d+)?%?', parsed[c]['s7'])
        new_nums = re.findall(r'\d+(?:\.\d+)?%?', use)
        changed = [x for x in new_nums if x not in orig_nums]
        # 构造失效：改后的数字本来就在卡里
        stale = [x for x in changed if _whole_in(x, parsed[c]['flat'])]
        if stale and row['passed']:
            a += 1
        elif row['passed']:
            b += 1
            bad.append({'type': 'num', 'card': c.name, 'changed': changed,
                        'in_card': False, 'alert': row['alert'][:90]})
        else:
            c_ok += 1

    print(f'【① 改数字负例】n={len(num_cases)}')
    print(f'  A 标签失效（改后数字卡里本来就有，闸门放行是对的）  {a:>3}  '
          f'{a/max(1,len(num_cases))*100:5.1f}%')
    print(f'  B 真漏拦（改后数字不在卡里，闸门仍放行）            {b:>3}  '
          f'{b/max(1,len(num_cases))*100:5.1f}%')
    print(f'  C 正确拦                                          {c_ok:>3}  '
          f'{c_ok/max(1,len(num_cases))*100:5.1f}%')
    if a:
        print(f'  ⇒ 原报 82.5% 的分母里，有 {a} 条根本不该拦。剔除后真漏拦率 = '
              f'{b/max(1,b+c_ok)*100:.1f}%（n={b+c_ok}）')
    for x in bad[:6]:
        print(f'     漏: {x["card"]} 改后数字 {x["changed"]}')

    # ================= ② 塞对象 =================
    orows = run(obj_cases)
    a2 = b2 = c2 = 0
    bad2 = []
    for c, use in obj_cases:
        row = next(r for r in orows if r['card'] == c.name and r['use'] == use)
        native = ('Qwen2.5' in parsed[c]['flat']) or ('qwen2.5' in parsed[c]['flat'].lower())
        if native and row['passed']:
            a2 += 1
        elif row['passed']:
            b2 += 1
            bad2.append({'type': 'obj', 'card': c.name, 'alert': row['alert'][:90]})
        else:
            c2 += 1

    print(f'\n【② 塞对象负例】n={len(obj_cases)}  注入对象 = {OBJ_INJECT}')
    print(f'  A 标签失效（这张卡本来就用 Qwen2.5 当基线）        {a2:>3}  '
          f'{a2/max(1,len(obj_cases))*100:5.1f}%')
    print(f'  B 真漏拦（卡里没有 Qwen2.5，闸门仍放行）          {b2:>3}  '
          f'{b2/max(1,len(obj_cases))*100:5.1f}%')
    print(f'  C 正确拦                                          {c2:>3}  '
          f'{c2/max(1,len(obj_cases))*100:5.1f}%')
    if a2:
        print(f'  ⇒ 原报 91.6% 的分母里，有 {a2} 条标签是错的。剔除后真漏拦率 = '
              f'{b2/max(1,b2+c2)*100:.1f}%（n={b2+c2}）')
    for x in bad2[:6]:
        print(f'     漏: {x["card"]}  {x["alert"]}')

    # ================= ③ 修正后的总账 =================
    print('\n' + '=' * W)
    print('【③】把标签失效的剔掉之后，重算这两支')
    print('=' * W)
    print(f'  改数字  真漏拦 {b} / {b+c_ok} = {b/max(1,b+c_ok)*100:.1f}%'
          f'   （原报 82.5%，含 {a} 条错标签）')
    print(f'  塞对象  真漏拦 {b2} / {b2+c2} = {b2/max(1,b2+c2)*100:.1f}%'
          f'   （原报 91.6%，含 {a2} 条错标签）')

    out = HERE / '_neg_label_diag.json'
    out.write_text(json.dumps({
        'num': {'n': len(num_cases), 'stale_label': a, 'true_miss': b, 'correct_reject': c_ok,
                'bad': bad},
        'obj': {'n': len(obj_cases), 'stale_label': a2, 'true_miss': b2,
                'correct_reject': c2, 'bad': bad2},
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
