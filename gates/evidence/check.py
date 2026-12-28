# -*- coding: utf-8 -*-
"""单条用法的总闸：精读准入 → 台账算术 → 数字绑定 → 卡片探针。

给一个人研究用：一条命令、一个结论，不再手动串四个脚本。

    python gates/cli.py check --card research/paper_cards/A1-2604.16027.md \
        --use "Think-SFT 损失 41.4%，vanilla 基线 32.7%"

退出码：0 可信 / 2 不稳或未精读 / 3 不足。
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from readiness import check as readiness_check          # noqa: E402
from evidence_bind import analyze, load_ledger, load_ledger_doc  # noqa: E402
from arith_audit import audit_tables                    # noqa: E402
from card_audit import audit                            # noqa: E402
from opposition import challenges, format_md as opp_md, rotation_seed  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

CAPS = {
    'wer': 1.0, 'cer': 1.0, 'accuracy': 1.0, 'acc': 1.0,
    'pesq': 4.5, 'stoi': 1.0, 'sim': 1.0,
    'mos': 5.0, 'singmos': 5.0, 'utmos': 5.0,
    'rt60': 60.0, 'rdr': 1.0, 'latency': 5000.0,
}
CN_CAPS = {
    '准确率': 1.0, '错误率': 1.0, '字错率': 1.0, '相似度': 1.0,
    '吸声系数': 1.0, '延迟': 5000.0, '耗时': 5000.0,
}


def over_cap(text: str, caps: dict | None = None) -> list[dict]:
    """找出超过可信上限的指标；只提醒，不判断口径。"""
    table = dict(CAPS)
    table.update({str(k).lower(): float(v) for k, v in (caps or {}).items()})
    out = []
    # 🔴 2026-12-14 修两处误报（人格线 R3 首用即撞上）：
    #   ① 名字与数字之间必须真有分隔符。原式 `\s*[:=]?\s*` 允许零距离，
    #      于是指标编号 `D2` / `D4` 被读成「指标 d = 2」⇒ 报 `rdr=2.0 > 1.0`。
    #      编号不是赋值，粘着写的一律不算指标读数。
    #   ② 名字长度 <3 不做模糊包含匹配。原式 `name in k or k in name` 会让
    #      单字符 `d` 命中 `rdr`，任何 `D1/D2/D3` 编号都能造出假上限告警。
    for m in re.finditer(r'([A-Za-z][A-Za-z _-]{0,20})(?:\s*[:=]\s*|\s+)'
                         r'([0-9]+(?:\.[0-9]+)?)\s*(%)?', text):
        name = m.group(1).strip().lower().replace(' ', '').replace('_', '').replace('-', '')
        val = float(m.group(2)) / (100.0 if m.group(3) else 1.0)
        cap = table.get(name)
        if cap is None:
            if len(name) < 3:
                continue
            for k, v in table.items():
                if k in name or name in k:
                    cap, name = v, k
                    break
        if cap is not None and val > cap * (1 + 1e-9):
            out.append({'metric': name, 'value': val, 'cap': cap})
    for m in re.finditer(r'(准确率|错误率|字错率|相似度|吸声系数|延迟|耗时)\s*[:=]?\s*'
                         r'([0-9]+(?:\.[0-9]+)?)\s*(%)?', text):
        name = m.group(1)
        val = float(m.group(2)) / (100.0 if m.group(3) else 1.0)
        cap = CN_CAPS[name]
        if val > cap * (1 + 1e-9):
            out.append({'metric': name, 'value': val, 'cap': cap})
    return out


def no_null(text: str, card_text: str = '') -> bool:
    """全面/因果结论，但卡片没提零假设或负结果。"""
    broad = re.search(r'全面|所有|全部|SOTA|state-of-the-art|最优|最好|最低|最高|'
                      r'导致|因果|causes|leads to', text, re.I)
    if not broad:
        return False
    return re.search(r'零假设|没有效应|无效应|负结果|null|no effect|absence',
                     card_text, re.I) is None


def _selftest() -> int:
    ok = True
    caps = {'wer': 1.0, 'pesq': 4.5, 'accuracy': 1.0}
    good1 = len(over_cap('WER 1.2', caps)) == 1
    ok &= good1
    print(f"{'✅' if good1 else '🔴'} 越上限被识别（WER 1.2 > 1.0）")
    good2 = len(over_cap('WER 0.2，PESQ 3.3', caps)) == 0
    ok &= good2
    print(f"{'✅' if good2 else '🔴'} 正常值不误报")
    good3 = no_null('所有模型全面最好', '本文只报告了正向结果')
    ok &= good3
    print(f"{'✅' if good3 else '🔴'} 全面结论无零假设被识别")
    good4 = not no_null('所有模型全面最好', '我们做了零假设检验')
    ok &= good4
    print(f"{'✅' if good4 else '🔴'} 有零假设不误报")
    good5 = not no_null('WER 0.2', '没有负结果')
    ok &= good5
    print(f"{'✅' if good5 else '🔴'} 窄断言不触发零假设提醒")
    return 0 if ok else 1


def render(o: dict) -> str:
    """终端文本由 out 渲染：同一份数据只写一次，模型输入 = 用户所见。"""
    rd, ar, bind, ca = o['readiness'], o['arith'], o['bind'], o['audit']
    n = len(ar['rows'])
    caught = sum(r['status'] == 'caught' for r in ar['rows'])
    if n == 0:
        arith_line = '算术：未覆盖（0 条可核关系）'
    else:
        arith_line = (f'算术：{n} 条已核 / {len(ar["violations"])} 违反 / '
                      f'{len(ar["missed"])} 漏拦 / {caught} 已标记')
    lines = [
        f'卡片：{o["card"]}',
        f'用法：{o["use"]}',
        f'精读：{rd["status"]} —— {rd["note"]}',
        arith_line,
        f'绑定：{bind["verdict"]} —— {bind["detail"]}',
        f'探针：{ca["verdict"]} —— {ca["note"]}',
    ]
    if o['over_cap']:
        lines.append('上限：🟡 ' + '，'.join(
            f"{x['metric']}={x['value']} > {x['cap']}" for x in o['over_cap']))
    if o['no_null']:
        lines.append('零假设：🟡 结论是全面/因果，但卡片未提负结果')
    lines.append(f'最终：{o["final"]}')
    lines.append(opp_md(o['opposition'], rotate=o['opposition_rotation']))
    return '\n'.join(lines)


def main() -> int:
    if '--selftest' in sys.argv[1:]:
        return _selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument('--card', required=True)
    ap.add_argument('--use', required=True)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()

    card = Path(a.card)
    rd = readiness_check(card)
    ledger = load_ledger(card)
    bind = analyze(a.use, ledger)
    doc = load_ledger_doc(card)
    arith = audit_tables(doc.get('tables'))
    over = over_cap(a.use, doc.get('caps'))
    try:
        card_text = card.read_text(encoding='utf-8')
    except Exception:
        card_text = ''
    nn = no_null(a.use, card_text)
    pool = [str(p) for p in sorted((ROOT / 'research' / 'paper_cards').glob('*.md'))]
    ca = audit(str(card), a.use, pool=pool)
    n_arith = len(arith['rows'])
    universal = re.search(
        r'全面|所有|全部|SOTA|state-of-the-art|最优|最好|最低|最高|最差|best|'
        r'复杂度.{0,6}线性|线性复杂度|linear complexity|O\([nN]\)',
        a.use, re.I) is not None
    metrics = [m for m in ('rt60', 'rdr', 'wer', 'ffe', 'sim', 'singmos',
                           'sheet', 'mos', 'pesq', 'stoi', 'latency',
                           'complexity', 'ttft', 'throughput', 'prefill', 'decode')
               if m in a.use.lower()]
    def _relevant(r):
        hay = f"{r.get('label', '')} {r.get('src', '')}".lower()
        return (not metrics) or any(m in hay for m in metrics)
    caught_rel = sum(1 for r in arith['rows']
                     if r['status'] == 'caught' and _relevant(r))
    weak = ('仅 1 个独立维度' in ca.get('note', '')) or \
           ('75% 指向「无关」' in ca.get('note', ''))

    if not rd['ready']:
        final, code = '⛔ 未精读', 2
    elif arith['violations'] or arith['missed']:
        final, code = '⛔ 卡片算术不一致', 2
    elif bind['verdict'] == '反对':
        final, code = '🔴 不稳（数字绑定反对）', 2
    elif ca['verdict'] == '不稳':
        final, code = '🔴 不稳（卡片探针反对）', 2
    elif ca['verdict'] == '可信' and caught_rel and universal:
        final, code = f'🟡 需复核（同指标表内有 {caught_rel} 条反例）', 3
    elif ca['verdict'] == '可信' and weak and universal:
        final, code = '🟡 需复核（概括只有单一维度背书）', 3
    elif ca['verdict'] == '可信':
        final, code = ('✅ 引用可信（算术未覆盖）' if n_arith == 0 else '✅ 可信'), 0
    elif bind.get('strong'):
        final, code = '✅ 可信（仅数值绑定强）', 0
    else:
        final, code = '🟡 不足', 3

    if code == 0 and (over or nn):
        reasons = []
        if over:
            reasons.append('指标越可信上限')
        if nn:
            reasons.append('未提零假设')
        final, code = f"🟡 需复核（{'；'.join(reasons)}）", 3

    out = {
        'card': ca.get('card'), 'use': a.use, 'final': final,
        'readiness': rd, 'arith': arith, 'bind': bind,
        'over_cap': over, 'no_null': nn,
        'audit': {k: ca.get(k) for k in ('verdict', 'note', 'n', 'agreement',
                                         'effective_dimensions')},
        'opposition': challenges(a.use, rotate='day'),
        'opposition_rotation': 'day',
        'opposition_seed': rotation_seed('day'),
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return code

    print(render(out))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
