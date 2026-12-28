"""NLI 答案稳不稳：看 A/B/C 的概率边际，而不是重跑三遍。

为什么不用重采样（2026-12-02）
------------------------------
生成式判定是 do_sample=False（贪心），本身是确定性的——重跑三遍结果必然一样，
那不叫稳定性检验，那叫重复执行。

真正该问的是：**答案离"翻过去"有多远**。做法是读最后一个位置的 logits，
取 A/B/C 三个 token 的概率，看 top1 与 top2 的差距（margin）：
  · margin 很大  ⇒ 这个判断稳
  · margin 接近 0 ⇒ 换一个 tokenization、换一点 padding，答案就可能翻

所以这个脚本报三件事：
  1. 每个样本 A/B/C 的概率，以及 margin
  2. margin 的中位数（整体有多稳）
  3. 若把 margin < 0.1 的样本算作"不可靠"，各组的不可靠率

这比"跑三遍都一样"信息量大得多，而且只要一次前向。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from card_audit import _closest_by_embed, parse_sections   # noqa: E402
from nli_probe import PROMPT, build                          # noqa: E402

CARDS = ROOT / 'research' / 'paper_cards'
DEFAULT_MODEL = ROOT / 'models' / 'Qwen2.5-3B-Instruct'


def letter_ids(tok):
    """取 A/B/C 三个 token 的 id。中文模型的 tokenizer 可能把字母并到前一个 token，
    所以先试单独编码，长度不为 1 就退回报错（宁可报错也不静默用错 id）。"""
    out = {}
    for ch in 'ABC':
        ids = tok(ch, add_special_tokens=False)['input_ids']
        if len(ids) != 1:
            raise RuntimeError(f'{ch} 不是单 token（{ids}），这个 tokenizer 不适合本判据')
        out[ch] = ids[0]
    return out


def score_batch(tok, mdl, torch, pairs, lid, bs: int = 8):
    tok.padding_side = 'left'
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    rows = []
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
            # num_logits_to_keep=1：只要最后一个位置的 logits。
            # 不加这个参数时，模型会算并保留整段序列的 logits
            # （batch 16 × 700 token × 152k 词表 ≈ 6.8GB），直接吃满内存进 swap，
            # 实测 bs=16 跑 47 对超过 40 分钟没完；限制后只留 1 个位置。
            try:
                o = mdl(**ids, num_logits_to_keep=1).logits[:, -1, :]
            except TypeError:                    # 老版本 transformers 没这个参数
                o = mdl(**ids).logits[:, -1, :]
        probs = torch.softmax(o, dim=-1)
        for r in range(len(chunk)):
            p = {c: float(probs[r, lid[c]]) for c in 'ABC'}
            s = sum(p.values()) or 1.0
            p = {c: v / s for c, v in p.items()}
            top = sorted(p.items(), key=lambda kv: -kv[1])
            rows.append({'p': p, 'pick': top[0][0], 'top1': top[0][1],
                         'margin': top[0][1] - top[1][1]})
        print(f'    ... {min(i + bs, len(pairs))}/{len(pairs)}', file=sys.stderr)
    return rows


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=str(DEFAULT_MODEL))
    ap.add_argument('--data', default=str(HERE / '_holdout_direction.json'))
    ap.add_argument('--bs', type=int, default=8)
    a = ap.parse_args()

    MODEL = Path(a.model)
    d = json.loads(Path(a.data).read_text(encoding='utf-8'))
    tok, mdl, torch = build(MODEL)
    lid = letter_ids(tok)

    prep = []
    for p in d['pairs']:
        cp = CARDS / p['card']
        if not cp.exists():
            continue
        sec = parse_sections(cp.read_text(encoding='utf-8', errors='replace'))
        txt = '\n'.join(sec.get(k, '') for k in (7, 6, 10))
        src, _ = _closest_by_embed(p['forward'], txt, topk=1, key=(p['card'], 'nli'))
        prep.append((p, src))

    flat = []
    for p, src in prep:
        flat.append((src, p['forward']))
        flat.append((src, p['reversed']))
    sc = score_batch(tok, mdl, torch, flat, lid, bs=a.bs)

    print('\n' + '=' * 78)
    print(f'NLI 概率边际 ｜ {MODEL.name} ｜ {Path(a.data).name} ｜ {len(prep)} 对')
    print('=' * 78)
    print(f'{"卡":<26}{"正向":>10}{"margin":>9}{"反向":>10}{"margin":>9}')
    rows = []
    for i, (p, src) in enumerate(prep):
        f, r = sc[2 * i], sc[2 * i + 1]
        rows.append({'card': p['card'], 'f_pick': f['pick'], 'f_margin': f['margin'],
                     'r_pick': r['pick'], 'r_margin': r['margin']})
        print(f'{p["card"][:26]:<26}{f["pick"]}({f["top1"]:.2f}){f["margin"]:>9.3f}'
              f'{r["pick"]}({r["top1"]:.2f}){r["margin"]:>9.3f}')

    n = len(rows)
    fm = sorted(r['f_margin'] for r in rows)
    rm = sorted(r['r_margin'] for r in rows)
    print(f'\nmargin 中位：正向 {fm[n//2]:.3f}  反向 {rm[n//2]:.3f}')
    weak = [r for r in rows if min(r['f_margin'], r['r_margin']) < 0.10]
    print(f'margin < 0.10（随时可能翻）的样本：{len(weak)}/{n} = {len(weak)/n*100:.1f}%')
    for r in weak[:8]:
        print(f'    {r["card"][:30]:<30} 正向 margin {r["f_margin"]:.3f} / 反向 {r["r_margin"]:.3f}')

    out = HERE / f'_nli_margin_{MODEL.name}.json'
    out.write_text(json.dumps({'n': n, 'rows': rows}, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
