# -*- coding: utf-8 -*-
"""精读凭证：让 LLM 的「我读过了」变成可机器复核的证据。

为什么需要
----------
只写一行 `读取状态：deep-read` 不能证明真的读过；模型可能只看了摘要，
然后在错误的理论前提上开实验。这一层要求留下逐节原文引用、核心理论、
可证伪点和自检，且引用必须能在全文里逐字找到。

凭证位置：research/evidence/<card-stem>-deepread.json
凭证绑定全文 sha256（按 LF 归一计算，CRLF/LF 检出差异不算变）；全文一变，凭证自动失效。
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ATT = ROOT / 'research' / 'evidence'


def _norm(s: str) -> str:
    return re.sub(r'\s+', '', s or '')


def _sha(p: Path) -> str:
    """全文内容哈希：统一按 LF 换行计算，Windows/Linux 检出 CRLF 差异不影响凭证。"""
    data = Path(p).read_bytes().replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()


def resolve_path(p) -> Path:
    """凭证里的相对路径按仓库根解析；反斜杠兼容为 /（跨平台读旧凭证）。"""
    q = Path(str(p or '').replace('\\', '/'))
    return q if q.is_absolute() else ROOT / q


def attest_path(card) -> Path:
    return ATT / f'{Path(card).stem}-deepread.json'


def verify(card, att_path=None) -> dict:
    card = Path(card)
    ap = Path(att_path) if att_path else attest_path(card)
    reasons = []
    if not card.exists():
        return {'ok': False, 'level': 'missing', 'reasons': ['卡片不存在']}
    if not ap.exists():
        return {'ok': False, 'level': 'missing',
                'reasons': ['无精读凭证（只写 deep-read 不算）']}
    try:
        d = json.loads(ap.read_text(encoding='utf-8'))
    except Exception as e:
        return {'ok': False, 'level': 'invalid', 'reasons': [f'凭证 JSON 坏了：{e}']}

    ft = resolve_path(d.get('fulltext', ''))
    if not ft.exists():
        return {'ok': False, 'level': 'invalid', 'reasons': ['凭证指向的全文不存在']}
    stem = card.stem.split('-')[-1]
    if re.fullmatch(r'\d{4}\.\d{4,5}', stem) and stem not in ft.name:
        reasons.append('凭证全文与卡片编号不对应（不能拿别的论文顶替）')
    if _sha(ft) != d.get('fulltext_sha256'):
        reasons.append('全文已变，凭证失效（需重读并重签 sha256）')
    text = _norm(ft.read_text(encoding='utf-8', errors='ignore'))

    secs = d.get('sections', [])
    if len(secs) < 6:
        reasons.append(f'逐节引用只有 {len(secs)} 条，至少 6 条')
    tops = set()
    for s in secs:
        q = _norm(s.get('quote', ''))
        if len(q) < 40:
            reasons.append(f'章节 {s.get("id", "?")} 的引用太短（<40 字）')
        elif q not in text:
            reasons.append(f'章节 {s.get("id", "?")} 的引用在全文里找不到（不是原文）')
        m = re.match(r'§?\s*([0-9]+|[IVX]+)', str(s.get('id', '')))
        tops.add(m.group(1) if m else str(s.get('id', ''))[:2])
    if len(tops) < 4:
        reasons.append(f'引用只覆盖 {len(tops)} 个顶层章节，至少 4 个')

    claims = d.get('claims', [])
    if len(claims) < 5:
        reasons.append(f'关键断言只有 {len(claims)} 条，至少 5 条')
    for c in claims:
        q = _norm(c.get('quote', ''))
        if len(q) < 30 or q not in text:
            reasons.append(f'断言「{c.get("claim", "?")[:20]}」缺可核对的原文引用')
            continue
        for n in c.get('numbers', []):
            if _norm(str(n)) not in q:
                reasons.append(f'断言数字 {n} 不在它自己的引用里')

    th = d.get('theory', {})
    if len(th.get('claim', '')) < 30:
        reasons.append('缺核心理论主张（<30 字）')
    if len(th.get('assumptions', [])) < 2:
        reasons.append('理论假设少于 2 条')
    fals = th.get('falsifiers', [])
    if len(fals) < 2:
        reasons.append('可证伪点少于 2 条')
    for f in fals:
        q = _norm(f.get('quote', ''))
        if len(q) < 20 or q not in text:
            reasons.append('可证伪点缺原文引用')

    checks = d.get('checks', {})
    for k, label in (('method', '方法'), ('limitations', '局限'),
                     ('threats', '效度威胁')):
        if len(checks.get(k, '')) < 40:
            reasons.append(f'自检「{label}」不足 40 字')
    if len(d.get('open_questions', [])) < 2:
        reasons.append('未决问题少于 2 条')

    return {'ok': not reasons, 'level': 'attested' if not reasons else 'invalid',
            'reasons': reasons, 'coverage': len(tops), 'sections': len(secs)}


def _selftest() -> int:
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    ft = tmp / 'paper.txt'
    paras = [
        ('§1', '我们研究数值归属错误：模型把数字挂到错误的来源上，而不是凭空造数，这在真实研究代理的失败里占多数。'),
        ('§2', '方法要求每个断言给出逐字引用，并由独立程序核对引用是否真实存在，而不是让裁判模型自说自话。'),
        ('§3', '在 135 份提交中，53 条无支持断言里有 47 条属于挂错来源，只有 6 条是全文里根本找不到的凭空数字。'),
        ('§4', '在 held-out 集上严格认证的精确率为 0.95，召回率为 0.34，说明它偏向保守，未认证不等于造假。'),
        ('§5', '本文只覆盖单一 benchmark，样本量有限，不能外推到所有学科；作者也承认裁判模型本身可能出错。'),
        ('§6', '若换一个语料后挂错来源的比例降到随机水平，或者跨领域完全不复现，则本文的核心主张被证伪。'),
    ]
    ft.write_text('\n\n'.join(p[1] for p in paras), encoding='utf-8')
    card = tmp / 'CARD.md'
    card.write_text('| 读取状态 | deep-read |\n', encoding='utf-8')

    def att():
        return {
            'fulltext': str(ft), 'fulltext_sha256': _sha(ft),
            'sections': [{'id': k, 'quote': v} for k, v in paras],
            'claims': [
                {'claim': '53 条里 47 条挂错来源',
                 'quote': paras[2][1], 'numbers': ['53', '47']},
                {'claim': '精确率 0.95', 'quote': paras[3][1], 'numbers': ['0.95']},
                {'claim': '召回率 0.34', 'quote': paras[3][1], 'numbers': ['0.34']},
                {'claim': '135 份提交', 'quote': paras[2][1], 'numbers': ['135']},
                {'claim': '单一 benchmark', 'quote': paras[4][1], 'numbers': []},
            ],
            'theory': {
                'claim': '失败主要来自挂错来源，而不是凭空造数，因此核对 provenance 比核对数值更关键。',
                'assumptions': ['结果文件可被程序读取', '引用可逐字定位'],
                'falsifiers': [
                    {'quote': paras[5][1], 'why': '比例降到随机水平'},
                    {'quote': paras[4][1], 'why': '跨语料不复现'},
                ],
            },
            'checks': {
                'method': '双提取器先各自抽取数字与引文，再由独立程序复读核对引用是否逐字存在，最后人工抽查边界样本。',
                'limitations': '本文只覆盖单一 benchmark，样本量有限，不能外推到所有学科；跨领域时仍需重新校准。',
                'threats': '裁判本身可能出错；跨领域时引用格式差异会抬高漏检；语料筛选也可能引入选择偏差，导致召回估计偏高。',
            },
            'open_questions': ['跨学科是否同样成立？', '引用格式差异如何影响召回？'],
        }

    ap = tmp / 'att.json'
    ap.write_text(json.dumps(att(), ensure_ascii=False), encoding='utf-8')
    ok = 0
    ok += verify(card, ap)['ok'] is True

    bad = att()
    bad['sections'][0]['quote'] = '这句原文里根本没有'
    ap.write_text(json.dumps(bad, ensure_ascii=False), encoding='utf-8')
    ok += verify(card, ap)['ok'] is False

    bad = att()
    bad['fulltext_sha256'] = '0' * 64
    ap.write_text(json.dumps(bad, ensure_ascii=False), encoding='utf-8')
    ok += verify(card, ap)['ok'] is False

    bad = att()
    bad['sections'] = bad['sections'][:2]
    ap.write_text(json.dumps(bad, ensure_ascii=False), encoding='utf-8')
    ok += verify(card, ap)['ok'] is False

    ok += verify(card, tmp / 'none.json')['level'] == 'missing'

    # 跨平台：CRLF 检出的全文配 LF 哈希仍应通过；反斜杠相对路径也能解析
    ft_crlf = tmp / 'paper_crlf.txt'
    ft_crlf.write_bytes('\r\n\r\n'.join(p[1] for p in paras).encode('utf-8'))
    a_crlf = att()
    a_crlf['fulltext'] = str(ft_crlf)
    a_crlf['fulltext_sha256'] = hashlib.sha256(
        '\n\n'.join(p[1] for p in paras).encode('utf-8')).hexdigest()
    ap.write_text(json.dumps(a_crlf, ensure_ascii=False), encoding='utf-8')
    ok += verify(card, ap)['ok'] is True
    ok += resolve_path('research\\fulltext\\x.txt') == ROOT / 'research' / 'fulltext' / 'x.txt'
    print(f'{ok}/7 通过')
    return 0 if ok == 7 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--card')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.card and not a.all:
        ap.error('需要 --card 或 --all，或 --selftest')
    if a.card:
        cards = [Path(a.card)]
    else:
        cards = [p for p in sorted((ROOT / 'research' / 'paper_cards').glob('*.md'))
                 if not p.name.startswith('_')
                 and re.search(r'精读凭证\*{0,2}\s*(?:[:：]|\|)\s*required',
                               p.read_text(encoding='utf-8', errors='ignore'))]
        if not cards:
            print('没有声明「精读凭证：required」的卡片（存量卡按 legacy 放行）')
            return 0
    bad = 0
    for c in cards:
        r = verify(c)
        bad += not r['ok']
        mark = '✅' if r['ok'] else '🟡'
        print(f'{mark} {c}  —— {r["level"]}'
              + (f'：{"; ".join(r["reasons"][:3])}' if r['reasons'] else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
