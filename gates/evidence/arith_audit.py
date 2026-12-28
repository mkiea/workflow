#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算术一致性检查：表行合计、表列合计、百分比和为 100、差值、比值、最优值、公式、SI 单位。

台账 JSON 可选字段 `tables`：

    "tables": [
      {"label": "Table 2 row mini", "kind": "row_sum",
       "parts": ["19.7%", "28.0%"], "total": "47.7%",
       "src": "§6 Table 2"},
      {"label": "40% + 75%", "kind": "pct100",
       "parts": ["40%", "75%"], "src": "注入例",
       "expect_violation": true}
    ]

规则：
- row_sum / col_sum 必须有 total；pct100 可省略，默认 100%。
- 只认纯数字/百分比（允许千分位、负号）；区间、单位、公式一律 skip，不猜。
- 容差 = 0.5×10^{-d}×(n+1)，d 为参与项与 total 的最大小数位，n 为项数。
- expect_violation=true 表示这是已登记的注入错误：拦住记 caught，
  没拦住记 missed（必须修或撤掉标记）。

用法：
    python gates/evidence/arith_audit.py --ledger research/evidence/xxx-values.json
    python gates/evidence/arith_audit.py --selftest
"""
import argparse
import ast
import json
import math
import re
from pathlib import Path


def _num(s):
    """解析数字；区间/单位/公式返回 None（跳过，不猜）。"""
    t = str(s).strip().replace(',', '').replace(' ', '')
    if not t:
        return None
    if re.search(r'\d\s*[–—~]\s*\d', t):
        return None
    pct = t.endswith('%')
    core = t[:-1] if pct else t
    if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', core):
        return None
    v = float(core)
    d = len(core.split('.')[1]) if '.' in core else 0
    return v, d, pct


_FUNCS = {
    'mean': lambda *xs: sum(xs) / len(xs),
    'sum': lambda *xs: sum(xs),
    'min': lambda *xs: min(xs),
    'max': lambda *xs: max(xs),
    'abs': abs,
    'sqrt': math.sqrt,
    'log': math.log,
}
_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name,
            ast.Load, ast.Call, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow,
            ast.USub, ast.UAdd)


def _safe_eval(expr, vars_):
    """只允许数字、四则、幂和上面几个函数；不执行属性/下标/导入。"""
    tree = ast.parse(str(expr), mode='eval')
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError(f'不允许的表达式节点：{type(node).__name__}')
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id in vars_:
                return float(vars_[n.id])
            raise ValueError(f'未知变量 {n.id}')
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add): return a + b
            if isinstance(n.op, ast.Sub): return a - b
            if isinstance(n.op, ast.Mult): return a * b
            if isinstance(n.op, ast.Div): return a / b
            if isinstance(n.op, ast.Pow): return a ** b
            raise ValueError('不支持的运算符')
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in _FUNCS:
                raise ValueError('不允许的函数')
            return float(_FUNCS[n.func.id](*[ev(x) for x in n.args]))
        raise ValueError('不支持的节点')
    return ev(tree)


# 只收国际单位制（含 SI 词头）；dB、复合单位、未知新量一律不认 → 降级 skip。
_SI = {
    'Hz': ('T^-1', 1.0), 's': ('T', 1.0), 'm': ('L', 1.0),
    'g': ('M', 1e-3), 'kg': ('M', 1.0), 'A': ('I', 1.0),
    'K': ('Θ', 1.0), 'mol': ('N', 1.0), 'cd': ('J', 1.0),
    'L': ('L^3', 1e-3), 'Pa': ('M L^-1 T^-2', 1.0),
    'N': ('M L T^-2', 1.0), 'J': ('M L^2 T^-2', 1.0),
    'W': ('M L^2 T^-3', 1.0), 'V': ('M L^2 T^-3 I^-1', 1.0),
}
_PREFIX = {'Y': 1e24, 'Z': 1e21, 'E': 1e18, 'P': 1e15, 'T': 1e12,
           'G': 1e9, 'M': 1e6, 'k': 1e3, 'h': 1e2, 'da': 1e1,
           'd': 1e-1, 'c': 1e-2, 'm': 1e-3, 'µ': 1e-6, 'u': 1e-6,
           'n': 1e-9, 'p': 1e-12, 'f': 1e-15}


def _unit_num(s):
    """'500 Hz' / '0.5 kHz' → (基本单位值, 小数位, 单位, 量纲)；不认识的返回 None。"""
    m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([A-Za-zµμ]+)?',
                     str(s).strip())
    if not m:
        return None
    raw, unit = m.group(1), m.group(2) or ''
    if not unit:
        return None
    d = len(raw.split('.')[1]) if '.' in raw else 0
    v = float(raw)
    if unit in _SI:
        dim, factor = _SI[unit]
        return v * factor, d, unit, dim
    for p in sorted(_PREFIX, key=len, reverse=True):
        base = unit[len(p):]
        if unit.startswith(p) and base in _SI:
            dim, factor = _SI[base]
            return v * _PREFIX[p] * factor, d, unit, dim
    return None


def check_table(t):
    label = t.get('label', '(unnamed)')
    kind = t.get('kind', '')
    if kind not in ('row_sum', 'col_sum', 'pct100', 'diff', 'ratio', 'best',
                    'formula', 'unit_eq'):
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': '未知 kind'}
    if kind == 'formula':
        expr = str(t.get('expr', '')).strip()
        total_raw = t.get('total')
        unit = str(t.get('unit', '')).strip()
        if not expr or total_raw is None:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': 'formula 需要 expr 和 total'}
        tn = _num(total_raw)
        if tn is None:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': 'total 非数字（混合单位请先归一）'}
        vars_ = t.get('vars') or {}
        try:
            got = _safe_eval(expr, vars_)
        except Exception as e:                      # noqa: BLE001
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': f'表达式无法求值：{e}'}
        ds = [tn[1]] + [len(str(v).split('.')[1]) if '.' in str(v) else 0
                        for v in vars_.values()]
        d = max(ds)
        tol = 0.5 * 10 ** -d * (len(vars_) + 1) * (1 + 1e-9)
        diff = abs(got - tn[0])
        ok = diff <= tol
        if t.get('expect_violation'):
            status = 'caught' if not ok else 'missed'
        else:
            status = 'ok' if ok else 'violation'
        return {'label': label, 'kind': kind, 'status': status,
                'sum': f'{got:g}{unit}', 'expect': f'{tn[0]:g}{unit}',
                'unit': unit, 'expr': expr,
                'diff': diff, 'tol': tol, 'src': t.get('src', '')}
    if kind == 'unit_eq':
        parts = t.get('parts') or []
        total_raw = t.get('total')
        if len(parts) < 2 or total_raw is None:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': 'unit_eq 需要 >=2 个 parts 和 total'}
        tn = _unit_num(total_raw)
        if tn is None:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': 'total 不是可识别的 SI 单位（特殊量降级）'}
        target, dt, tu, tdim = tn
        vals = []
        for p in parts:
            pn = _unit_num(p)
            if pn is None:
                return {'label': label, 'kind': kind, 'status': 'skip',
                        'reason': f'{p} 不是可识别的 SI 单位（特殊量降级）'}
            v, d, u, dim = pn
            if dim != tdim:
                return {'label': label, 'kind': kind, 'status': 'skip',
                        'reason': f'量纲不同：{u}({dim}) vs {tu}({tdim})'}
            vals.append((v, d))
        d = max([dt] + [x[1] for x in vals])
        tol = 0.5 * 10 ** -d * (len(parts) + 1) * (1 + 1e-9)
        dev = max(abs(v - target) for v, _ in vals)
        ok = dev <= tol
        if t.get('expect_violation'):
            status = 'caught' if not ok else 'missed'
        else:
            status = 'ok' if ok else 'violation'
        return {'label': label, 'kind': kind, 'status': status,
                'sum': ' / '.join(str(x) for x in parts), 'expect': str(total_raw),
                'diff': dev, 'tol': tol, 'src': t.get('src', '')}
    parts = t.get('parts') or []
    if len(parts) < 2:
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': 'parts < 2'}
    pn = [_num(x) for x in parts]
    if any(x is None for x in pn):
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': '含区间/单位/非数字，无法计算'}
    if kind in ('diff', 'ratio') and len(parts) != 2:
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': f'{kind} 需要恰好 2 项'}
    total_raw = t.get('total', '100%' if kind == 'pct100' else None)
    if total_raw is None:
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': '缺 total'}
    unit = t.get('unit', '')
    raw = str(total_raw).strip()
    low = raw.lower()
    # 自然写法 "24pp" / "6.7x" 直接认，不必强制拆成 total + unit
    if low.endswith('pp'):
        unit = unit or 'pp'
        raw = raw[:-2]
    elif low.endswith('x') or raw.endswith('×'):
        unit = unit or 'x'
        raw = raw[:-1]
    tn = _num(raw)
    if tn is None:
        return {'label': label, 'kind': kind, 'status': 'skip',
                'reason': 'total 非数字'}

    vals = [x[0] for x in pn]
    d = max([x[1] for x in pn] + [tn[1]])
    if kind in ('row_sum', 'col_sum', 'pct100'):
        if len({x[2] for x in pn} | {tn[2]}) > 1:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': '百分号混用'}
        got = sum(vals)
        unit = '%' if tn[2] else unit
        # 整数计数不做四舍五入容差：6811+4564 必须精确等于总数。
        exact = (not tn[2] and not unit and d == 0)
        tol = 0.0 if exact else 0.5 * 10 ** -d * (len(parts) + 1) * (1 + 1e-9)
    elif kind == 'best':
        direction = str(t.get('direction', 'min')).lower()
        if direction not in ('min', 'max'):
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': 'direction 必须是 min 或 max'}
        got = min(vals) if direction == 'min' else max(vals)
        exact = (not tn[2] and not unit and d == 0)
        tol = 0.0 if exact else 0.5 * 10 ** -d * (len(parts) + 1) * (1 + 1e-9)
    elif kind == 'diff':
        if not unit and len({x[2] for x in pn} | {tn[2]}) > 1:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': '百分号混用（百分点差值请写 unit: "pp"）'}
        got = vals[0] - vals[1]
        exact = (not unit and not any(x[2] for x in pn) and d == 0)
        tol = 0.0 if exact else 0.5 * 10 ** -d * (len(parts) + 1) * (1 + 1e-9)
    else:                                    # ratio
        if any(x[2] for x in pn) or tn[2]:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': '比值不接受百分比，请先归一'}
        if vals[1] == 0:
            return {'label': label, 'kind': kind, 'status': 'skip',
                    'reason': '分母为 0'}
        got = vals[0] / vals[1]
        # 比值只按自身量级放缩，不乘 (n+1)：3.5/23.4 这类两项比值不该有 3 倍容差。
        tol = 0.5 * 10 ** -d * (1 + abs(got)) * (1 + 1e-9)

    diff = abs(got - tn[0])
    ok = diff <= tol
    if t.get('expect_violation'):
        status = 'caught' if not ok else 'missed'
    else:
        status = 'ok' if ok else 'violation'
    out = {'label': label, 'kind': kind, 'status': status,
           'sum': f'{got:g}{unit}', 'expect': f'{tn[0]:g}{unit}',
           'diff': diff, 'tol': tol, 'src': t.get('src', '')}
    if kind == 'best':
        out['best'] = f'{got:g}{unit}'
        out['direction'] = direction
    return out


def audit_tables(tables):
    rows = [check_table(t) for t in (tables or [])]
    return {'rows': rows,
            'checked': sum(r['status'] in ('ok', 'violation', 'caught', 'missed')
                           for r in rows),
            'violations': [r for r in rows if r['status'] == 'violation'],
            'missed': [r for r in rows if r['status'] == 'missed'],
            'skipped': [r for r in rows if r['status'] == 'skip']}


def _selftest():
    cases = [
        ('row_ok', {'label': 'row', 'kind': 'row_sum',
                    'parts': ['19.7%', '28.0%'], 'total': '47.7%'}, 'ok'),
        ('row_bad', {'label': 'row', 'kind': 'row_sum',
                     'parts': ['47000', '269'], 'total': '47279'}, 'violation'),
        ('col_ok', {'label': 'col', 'kind': 'col_sum',
                    'parts': ['40', '60'], 'total': '100'}, 'ok'),
        ('pct_ok', {'label': 'pct', 'kind': 'pct100',
                    'parts': ['40%', '60%']}, 'ok'),
        ('pct_bad', {'label': 'pct', 'kind': 'pct100',
                     'parts': ['40%', '75%']}, 'violation'),
        ('pct_caught', {'label': 'pct', 'kind': 'pct100',
                        'parts': ['40%', '75%'], 'expect_violation': True},
         'caught'),
        ('pct_missed', {'label': 'pct', 'kind': 'pct100',
                        'parts': ['40%', '60%'], 'expect_violation': True},
         'missed'),
        ('round_ok', {'label': 'pct', 'kind': 'pct100',
                      'parts': ['33.3%', '33.3%', '33.3%']}, 'ok'),
        ('range_skip', {'label': 'range', 'kind': 'row_sum',
                        'parts': ['0.29–0.34', '0.34'], 'total': '0.68'},
         'skip'),
        ('missing_total', {'label': 'no-total', 'kind': 'row_sum',
                           'parts': ['1', '2']}, 'skip'),
        ('mixed_pct', {'label': 'mixed', 'kind': 'pct100',
                       'parts': ['40%', '0.6']}, 'skip'),
        ('neg_ok', {'label': 'neg', 'kind': 'row_sum',
                    'parts': ['-1.5', '-1.5'], 'total': '-3'}, 'ok'),
        ('diff_ok', {'label': 'diff', 'kind': 'diff', 'unit': 'pp',
                     'parts': ['28.0%', '19.7%'], 'total': '8.3'}, 'ok'),
        ('diff_bad', {'label': 'diff', 'kind': 'diff', 'unit': 'pp',
                      'parts': ['28.0%', '19.7%'], 'total': '8.6'}, 'violation'),
        ('ratio_ok', {'label': 'ratio', 'kind': 'ratio',
                      'parts': ['15.89', '5.02'], 'total': '3.16'}, 'ok'),
        ('ratio_bad', {'label': 'ratio', 'kind': 'ratio',
                       'parts': ['15.89', '5.02'], 'total': '3.30'}, 'violation'),
        ('ratio_zero', {'label': 'ratio', 'kind': 'ratio',
                        'parts': ['1', '0'], 'total': '1'}, 'skip'),
        ('int_exact_ok', {'label': 'count', 'kind': 'row_sum',
                          'parts': ['6811', '4564'], 'total': '11375'}, 'ok'),
        ('int_exact_bad', {'label': 'count', 'kind': 'row_sum',
                           'parts': ['6811', '4564'], 'total': '11376'},
         'violation'),
        ('best_min_ok', {'label': 'ffe-cn', 'kind': 'best', 'direction': 'min',
                         'parts': ['0.044', '0.132', '0.112'], 'total': '0.044'}, 'ok'),
        ('best_min_bad', {'label': 'ffe-en', 'kind': 'best', 'direction': 'min',
                          'parts': ['0.036', '0.088', '0.164'], 'total': '0.164'},
         'violation'),
        ('best_max_ok', {'label': 'singmos', 'kind': 'best', 'direction': 'max',
                         'parts': ['4.458', '4.355', '4.325'], 'total': '4.458'}, 'ok'),
        ('best_dir_bad', {'label': 'bad-dir', 'kind': 'best', 'direction': 'up',
                          'parts': ['1', '2'], 'total': '2'}, 'skip'),
        ('formula_nrc_ok', {'label': 'NRC', 'kind': 'formula',
                            'expr': 'mean(a250,a500,a1000,a2000)',
                            'vars': {'a250': 0.35, 'a500': 0.55,
                                     'a1000': 0.75, 'a2000': 0.85},
                            'total': '0.625'}, 'ok'),
        ('formula_nrc_round', {'label': 'NRC-round', 'kind': 'formula',
                               'expr': 'mean(a250,a500,a1000,a2000)',
                               'vars': {'a250': 0.35, 'a500': 0.55,
                                        'a1000': 0.75, 'a2000': 0.85},
                               'total': '0.63'}, 'ok'),
        ('formula_nrc_bad', {'label': 'NRC-bad', 'kind': 'formula',
                             'expr': 'mean(a250,a500,a1000,a2000)',
                             'vars': {'a250': 0.35, 'a500': 0.55,
                                      'a1000': 0.75, 'a2000': 0.85},
                             'total': '0.58'}, 'violation'),
        ('formula_sqrt', {'label': 'sqrt', 'kind': 'formula',
                          'expr': 'sqrt(16)', 'vars': {}, 'total': '4'}, 'ok'),
        ('formula_unsafe', {'label': 'unsafe', 'kind': 'formula',
                            'expr': "__import__('os').system('echo x')",
                            'vars': {}, 'total': '0'}, 'skip'),
        ('formula_unit_ok', {'label': 'Hz', 'kind': 'formula', 'expr': 'f',
                             'vars': {'f': 500}, 'total': '500', 'unit': 'Hz'},
         'ok'),
        ('formula_mixed_unit_skip', {'label': 'kHz', 'kind': 'formula', 'expr': 'f',
                                     'vars': {'f': 500}, 'total': '0.5 kHz'},
         'skip'),
        ('unit_hz_ok', {'label': 'Hz', 'kind': 'unit_eq',
                        'parts': ['500 Hz', '0.5 kHz'], 'total': '500 Hz'}, 'ok'),
        ('unit_hz_bad', {'label': 'Hz-bad', 'kind': 'unit_eq',
                         'parts': ['500 Hz', '0.4 kHz'], 'total': '500 Hz'},
         'violation'),
        ('unit_ms_ok', {'label': 'ms', 'kind': 'unit_eq',
                        'parts': ['500 ms', '0.5 s'], 'total': '0.5 s'}, 'ok'),
        ('unit_kpa_ok', {'label': 'kPa', 'kind': 'unit_eq',
                         'parts': ['1 kPa', '1000 Pa'], 'total': '1000 Pa'}, 'ok'),
        ('unit_cm_ok', {'label': 'cm', 'kind': 'unit_eq',
                        'parts': ['1 m', '100 cm'], 'total': '1 m'}, 'ok'),
        ('unit_db_skip', {'label': 'dB', 'kind': 'unit_eq',
                          'parts': ['3 dB', '3 dB'], 'total': '3 dB'}, 'skip'),
        ('unit_dim_skip', {'label': 'm-vs-s', 'kind': 'unit_eq',
                           'parts': ['1 m', '1 s'], 'total': '1 m'}, 'skip'),
    ]
    bad = 0
    for name, spec, want in cases:
        got = check_table(spec)['status']
        ok = got == want
        bad += not ok
        print(f'{"PASS" if ok else "FAIL"}  {name:14s} -> {got:9s} (期望 {want})')
    print(f'\n算术检查自检 {len(cases) - bad}/{len(cases)}')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ledger', help='台账 JSON（读取可选 tables 字段）')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.ledger:
        ap.error('需要 --ledger 或 --selftest')
    d = json.loads(Path(a.ledger).read_text(encoding='utf-8'))
    res = audit_tables(d.get('tables'))
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        icon = {'ok': '✅', 'violation': '⛔', 'caught': '✅',
                'missed': '❌', 'skip': '⏭'}
        for r in res['rows']:
            print(f'{icon[r["status"]]} {r["label"]} [{r["kind"]}] '
                  f'{r["status"]} sum={r.get("sum", "-")} '
                  f'expect={r.get("expect", "-")} '
                  f'diff={r.get("diff", "-")} tol={r.get("tol", "-")} '
                  f'{r.get("reason", "")}')
        print(f'\n检查 {res["checked"]} 项：{len(res["violations"])} 违反、'
              f'{len(res["missed"])} 应拦未拦、{len(res["skipped"])} 跳过')
    return 1 if (res['violations'] or res['missed']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
