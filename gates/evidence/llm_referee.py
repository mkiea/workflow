# -*- coding: utf-8 -*-
"""LLM 复核口径（L4 量具，不默认接入闸门）。

2026-12-04 小规模验证（Qwen2.5-7B-Instruct，CPU 约 70s/条，n=15）：
  真用法 5/6、改写 4/4、换主题 3/3、数字/对象 2/2，合计 14/15 = 93.3%。
  这是唯一同时解决「同义改写」和「换主题」的信号：ngram 救不回改写，
  embed 分不开换主题，110M 零样本 NLI 两边都失败。

用法：
  python gates/evidence/llm_referee.py --eval gates/evidence/_probe_eval_A1.json --ids t39,t41
  python gates/evidence/llm_referee.py --eval gates/evidence/_probe_eval_A1.json   # 全量，慢
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from card_audit import parse_sections   # noqa: E402

SYS = ('你是严格的论文证据审核员。先逐项核对数字、研究对象、关系强度、结论方向，'
       '再只输出一个词：支持 / 无关 / 矛盾。')

# 外推/迁移类措辞：这类用法属于「关系升级」，必须由 P5 处理，不能让 LLM 放行。
EXTRA_WORDS = ('同样', '一致', '互换', '也适用', '推广', '迁移', '通用', '同等',
               '照搬', '套用', '适用', '同一套')


def judge(tok, mdl, premise: str, use: str) -> str:
    msg = [{'role': 'system', 'content': SYS},
           {'role': 'user', 'content': f'【卡片内容】\n{premise}\n\n【待审用法】\n{use}\n\n'
                                       f'逐项核对：\n'
                                       f'1. 用法里的数字/百分比，是否在卡片中属于同一对象、同一结论？\n'
                                       f'2. 用法里的模型或对象，是否是卡片实际研究的对象（不是被引基线）？\n'
                                       f'3. 用法对关系的描述（如"完全一致/同样成立"）是否超出卡片原意？\n'
                                       f'4. 结论方向是否与卡片一致？\n'
                                       f'全部一致输出「支持」；换了主题输出「无关」；与卡片相反输出「矛盾」。'}]
    text = tok.apply_chat_template(msg, tokenize=False, add_generation_prompt=True)
    x = tok(text, return_tensors='pt').to(mdl.device)
    import torch
    with torch.no_grad():
        out = mdl.generate(**x, max_new_tokens=8, do_sample=False,
                           pad_token_id=tok.eos_token_id)
    ans = tok.decode(out[0][x['input_ids'].shape[1]:], skip_special_tokens=True).strip()
    return '支持' if '支持' in ans else ('矛盾' if '矛盾' in ans else '无关')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--eval', required=True, help='评估集 JSON（含 card/cases）')
    ap.add_argument('--ids', default='', help='逗号分隔的用例 id；空=全量')
    ap.add_argument('--range', default='', help='start:end，对筛选后的列表切片，用于分批跑')
    ap.add_argument('--model', default=str(ROOT / 'models' / 'Qwen2.5-7B-Instruct'))
    ap.add_argument('--device', default='auto', choices=['auto', 'cpu', 'cuda'])
    ap.add_argument('--load-4bit', action='store_true', help='8GB 显存跑 7B 必须开')
    ap.add_argument('--premise-chars', type=int, default=400)
    ap.add_argument('--sections', default='7', help='逗号分隔的章节号，如 7,9,3')
    ap.add_argument('--hybrid', action='store_true',
                    help='ngram 为主，仅对「4gram 反对 + 2gram≥0.20 + 无数字/拉丁/外推词」复核')
    a = ap.parse_args()

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    d = json.loads(Path(a.eval).read_text(encoding='utf-8'))
    card = ROOT / d['card']
    secs = parse_sections(card.read_text(encoding='utf-8'))
    premise = '\n'.join(secs.get(int(x), '') for x in a.sections.split(','))
    premise = premise[:a.premise_chars]
    ids = {x.strip() for x in a.ids.split(',') if x.strip()}
    cases = [c for c in d['cases'] if not ids or c['id'] in ids]
    if a.range:
        s, e = (int(x) for x in a.range.split(':'))
        cases = cases[s:e]

    tok = AutoTokenizer.from_pretrained(a.model)
    kw = {'low_cpu_mem_usage': True,
          'device_map': 'cuda' if (a.device == 'cuda' or
                                   (a.device == 'auto' and torch.cuda.is_available())) else 'cpu'}
    if a.load_4bit:
        from transformers import BitsAndBytesConfig
        kw['quantization_config'] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_compute_dtype=torch.bfloat16)
    else:
        kw['dtype'] = torch.bfloat16
    mdl = AutoModelForCausalLM.from_pretrained(a.model, **kw).eval()
    if a.hybrid:
        from card_audit import audit, overlap_n
        from evidence_bind import analyze, load_ledger, load_ledger_doc
        from arith_audit import audit_tables
        pool = [str(p) for p in sorted((ROOT / 'research' / 'paper_cards').glob('*.md'))]
        ledger = load_ledger(card)
        arith = audit_tables(load_ledger_doc(card).get('tables'))
    ok = 0
    for i, c in enumerate(cases, 1):
        t0 = time.time()
        if a.hybrid:
            det = audit(str(card), c['use'], pool=pool)
            base = det['verdict']
            rd = det.get('readiness') or {}
            # 结构性否决（对象/关系/方向/归属）不能被台账翻转；
            # 只允许翻转「字面 4gram 覆盖不足」这一类误判。
            veto = [p for p in det.get('probes', [])
                    if p['verdict'] == '反对'
                    and not p['route'].startswith('§7/§6/§10')]
            g2 = max(overlap_n(c['use'], secs.get(k, ''), 2) for k in (7, 6, 10))
            cond = (base != '可信' and g2 >= 0.20
                    and not re.search(r'\d', c['use'])
                    and not re.search(r'[A-Za-z]', c['use'])
                    and not any(w in c['use'] for w in EXTRA_WORDS))
            b = analyze(c['use'], ledger)
            if not rd.get('ready', True):
                pred = '不稳'          # 精读准入：未精读卡一律不得判可信
            elif arith['violations'] or arith['missed']:
                pred = '不稳'          # 卡片自身算术不一致：整张卡不可信
            elif b['verdict'] == '反对':
                pred = '不稳'          # 结构化台账否决优先于 ngram 的放行
            elif b['strong'] and not veto and not any(w in c['use'] for w in EXTRA_WORDS):
                pred = '可信'          # 每个数字都有台账归属 ⇒ 数值证据完整，翻转字面误判
            else:
                pred = ('可信' if judge(tok, mdl, premise, c['use']) == '支持' else '不稳') \
                    if cond else base
            good = pred == c['truth']
            tag = f'ngram={base} g2={g2:.2f}' + (' +bind反对' if b['verdict'] == '反对' else '') \
                + (' +bind强支持' if b['strong'] else '') \
                + (f' +veto{len(veto)}' if b['strong'] and veto else '') + (' +LLM' if cond else '') \
                + (f' +arith{len(arith["violations"]) + len(arith["missed"])}'
                   if arith['violations'] or arith['missed'] else '') \
                + (' 未精读' if not rd.get('ready', True) else '')
        else:
            pred = judge(tok, mdl, premise, c['use'])
            good = (pred == '支持') if c['truth'] == '可信' else (pred != '支持')
            tag = pred
        ok += good
        print(f'{i:3d} {c["id"]:5s} {c["kind"]:8s} truth={c["truth"]} -> {pred} '
              f'{"" if good else "!!"} [{tag}] ({time.time()-t0:.0f}s)', flush=True)
    print(f'\n一致 {ok}/{len(cases)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
