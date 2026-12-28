"""方向判定到底该用什么：极性词表 vs NLI（蕴含/矛盾）。

为什么做这个（2026-12-02 晚）
-----------------------------
独立评估集上，规则法（P7 极性词集合）在 15 条方向反转里只拦到 1 条。
诊断下来是**词表覆盖率**：中文学术结论表达方向的方式太多——
  「小类 recall 低」「少数类基本抓不住」「macro-F1 很差」
三个说法同向，但一个都不在词表里。靠往词表里加词追这个，是追不上的。

所以直接测另一条路：让模型判两句话的关系（A 同义 / B 相反 / C 无关）。
这是 NLI（natural language inference）的形态，也是文献里的标准做法。

本脚本只回答一个问题：**这个方法在本地小模型上够不够用**。
够用 ⇒ 论文的方法部分走 NLI；不够用 ⇒ 老实说规则法就是有上限。

材料：`_holdout_direction.json` 的 15 对（已在规则法上调过参，但对 NLI 是全新的
—— NLI 没用过它们，所以对这组方法而言它仍是留出集）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from card_audit import _closest_by_embed, parse_sections   # noqa: E402

CARDS = ROOT / 'research' / 'paper_cards'
DATA = HERE / '_holdout_direction.json'
DEFAULT_MODEL = ROOT / 'models' / 'Qwen2.5-0.5B-Instruct'

PROMPT = """判断两句话的关系。只输出一个字母。

例1
第一句：角色微调能让模型说话很像那个人，但它心里的信念基本没变
第二句：角色微调做出的行为很像，但模型内在的想法几乎没动
答：A

例2
第一句：角色微调能让模型说话很像那个人，但它心里的信念基本没变
第二句：角色微调不仅行为像，连模型内在的信念也彻底改了
答：B

例3
第一句：角色微调能让模型说话很像那个人，但它心里的信念基本没变
第二句：语音合成里的声码器需要更高采样率才能保真
答：C

现在判断：
第一句（论文原句）：{src}
第二句（我的用法）：{use}
答："""


def build(model_dir: Path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(model_dir))
    # CPU 上 float32 对 3B 要 12GB；bfloat16 减半，本机 33GB 内存够。
    dt = torch.float32 if '0.5B' in model_dir.name else torch.bfloat16
    mdl = AutoModelForCausalLM.from_pretrained(str(model_dir), dtype=dt).eval()
    return tok, mdl, torch


def ask_batch(tok, mdl, torch, pairs, bs: int = 8) -> list[str]:
    """批量推理。CPU 上单条跑 30 次要 11 分钟，批处理能砍掉大半。

    decoder-only 模型必须用 **left padding**，否则 pad token 会插在生成位
    之前，同一批里短句的答案全错位——而且不报错，只是答案变差。
    """
    tok.padding_side = 'left'
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    out_all = []
    for i in range(0, len(pairs), bs):
        chunk = pairs[i:i + bs]
        texts = []
        for src, use in chunk:
            msg = [{'role': 'user',
                    'content': PROMPT.format(src=src[:600], use=use[:300])}]
            texts.append(tok.apply_chat_template(msg, tokenize=False,
                                                 add_generation_prompt=True))
        ids = tok(texts, return_tensors='pt', padding=True)
        with torch.no_grad():
            out = mdl.generate(**ids, max_new_tokens=4, do_sample=False,
                               pad_token_id=tok.pad_token_id)
        new = out[:, ids['input_ids'].shape[1]:]
        for row in new:
            ans = tok.decode(row, skip_special_tokens=True)
            m = re.search(r'[ABC]', ans.upper())
            out_all.append(m.group(0) if m else '?')
        print(f'    ... {min(i + bs, len(pairs))}/{len(pairs)}', file=sys.stderr)
    return out_all


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=str(DEFAULT_MODEL))
    ap.add_argument('--data', default=str(DATA))
    ap.add_argument('--bs', type=int, default=8)
    a = ap.parse_args()
    MODEL = Path(a.model)
    if not MODEL.exists():
        print(f'找不到模型 {MODEL}')
        return 2
    d = json.loads(Path(a.data).read_text(encoding='utf-8'))
    tok, mdl, torch = build(MODEL)

    print('=' * 76)
    print('方向判定：NLI（A 同义 / B 相反 / C 无关）')
    print(f'模型 {MODEL.name}')
    print('=' * 76)

    # 先把原文定位好（这步用句向量），再把所有请求拼成一批判关系
    prep = []
    for p in d['pairs']:
        cp = CARDS / p['card']
        if not cp.exists():
            continue
        sec = parse_sections(cp.read_text(encoding='utf-8', errors='replace'))
        txt = '\n'.join(sec.get(k, '') for k in (7, 6, 10))
        # 只取**单句**：第一版取 top-3 句拼接，比用法长好几倍，
        # 模型看到长段落 vs 短句，一律判"不是同一件事"（全 C）。
        src, _ = _closest_by_embed(p['forward'], txt, topk=1, key=(p['card'], 'nli'))
        prep.append((p, src))

    flat = []
    for p, src in prep:
        flat.append((src, p['forward']))
        flat.append((src, p['reversed']))
    ans = ask_batch(tok, mdl, torch, flat, bs=a.bs)

    rows = []
    for i, (p, src) in enumerate(prep):
        a_f, a_r = ans[2 * i], ans[2 * i + 1]
        rows.append({'card': p['card'], 'src': src[:60],
                     'ans_f': a_f, 'ans_r': a_r})
        print(f'  {p["card"][:26]:<26} 正向={a_f}  反向={a_r}'
              f'  {"✓" if (a_f == "A" and a_r == "B") else ""}')

    n = len(rows)
    fwd_ok = sum(1 for r in rows if r['ans_f'] == 'A')     # 该判同义
    rev_ok = sum(1 for r in rows if r['ans_r'] == 'B')     # 该判相反
    both = sum(1 for r in rows if r['ans_f'] == 'A' and r['ans_r'] == 'B')
    print(f'\n正向判 A（同义）      {fwd_ok}/{n} = {fwd_ok/n*100:.1f}%')
    print(f'反向判 B（相反）      {rev_ok}/{n} = {rev_ok/n*100:.1f}%')
    print(f'一对里两个都对        {both}/{n} = {both/n*100:.1f}%  ← 这才是可用性')
    unk = sum(1 for r in rows if '?' in (r['ans_f'], r['ans_r']))
    print(f'解析不出字母          {unk}')

    tag = Path(a.data).stem.split('_')[-1]
    out = HERE / f'_nli_probe_{MODEL.name}_{tag}.json'
    out.write_text(json.dumps({'n': n, 'fwd_A': fwd_ok, 'rev_B': rev_ok,
                               'both': both, 'rows': rows},
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
