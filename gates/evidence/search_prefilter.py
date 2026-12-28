# -*- coding: utf-8 -*-
"""检索结果预筛：把几百条候选压到 LLM 能看的 top-k。

人看不过来，LLM 的上下文也有限。这一层只做确定性排序，不做「相关性结论」：
输出 top-k + 命中词，交给 LLM 复核；不替 LLM 说「这篇一定相关」。

用法
----
    python gates/evidence/search_prefilter.py --query "..." \
        --candidates cand.json --top 20 [--json]

候选 JSON 可以是列表，也可以是 {"results": [...]}；字段认 title/abstract/summary/url/doi/arxiv。
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

CJK = re.compile(r'[\u4e00-\u9fff]+')
WORD = re.compile(r'[a-z0-9]+')


def tokens(s: str) -> list[str]:
    s = (s or '').lower()
    out = WORD.findall(s)
    for run in CJK.findall(s):
        grams = [run[i:i + 2] for i in range(len(run) - 1)]
        out += grams or [run]
    return out


def _text(c: dict) -> str:
    return ' '.join(str(c.get(k, '')) for k in ('title', 'abstract', 'summary'))


def _key(c: dict) -> str:
    for k in ('doi', 'arxiv', 'url'):
        if c.get(k):
            return f'{k}:{str(c[k]).strip().lower()}'
    t = re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', str(c.get('title', '')).lower())
    return f'title:{t}'


def rank(query: str, cands: list[dict], top: int = 20) -> dict:
    seen, uniq = set(), []
    for c in cands:
        k = _key(c)
        if k and k not in seen:
            seen.add(k)
            uniq.append(c)
    docs = [tokens(_text(c)) for c in uniq]
    q = tokens(query)
    n = len(docs)
    df = {t: sum(t in d for d in docs) for t in set(q)}
    avg = sum(len(d) for d in docs) / max(n, 1)
    scored = []
    for c, d in zip(uniq, docs):
        score = 0.0
        for t in q:
            tf = d.count(t)
            if not tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(d) / max(avg, 1)))
        title = tokens(str(c.get('title', '')))
        if q and all(t in title for t in q):
            score *= 1.2
        scored.append((score, c, sorted({t for t in q if t in d})))
    scored.sort(key=lambda x: (-x[0], str(x[1].get('title', ''))))
    picked = [{'score': round(s, 4), 'matched': m,
               'title': c.get('title', ''), 'url': c.get('url', ''),
               'doi': c.get('doi', ''), 'arxiv': c.get('arxiv', ''),
               'year': c.get('year', '')}
              for s, c, m in scored[:top] if s > 0]
    return {'query': query, 'n_candidates': len(cands), 'n_unique': len(uniq),
            'top': picked}


def _selftest() -> int:
    cands = [
        {'title': 'Numeric misattribution in AI research agents',
         'abstract': 'audit numbers provenance citations', 'doi': '10.1/a'},
        {'title': 'Numeric attribution hallucination audit',
         'abstract': 'claim level audit numeric provenance', 'doi': '10.1/b'},
        {'title': 'Protein folding with graph networks',
         'abstract': 'structure prediction', 'doi': '10.1/c'},
        {'title': 'Numeric misattribution in AI research agents',
         'abstract': 'duplicate record', 'doi': '10.1/a'},
    ]
    r = rank('numeric attribution audit', cands, top=2)
    ok = 0
    ok += r['n_unique'] == 3
    ok += len(r['top']) == 2 and 'numeric' in r['top'][0]['title'].lower()
    ok += all('protein' not in x['title'].lower() for x in r['top'])
    print(f'{ok}/3 通过')
    return 0 if ok == 3 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--query')
    ap.add_argument('--candidates')
    ap.add_argument('--top', type=int, default=20)
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.query or not a.candidates:
        ap.error('需要 --query 与 --candidates，或 --selftest')
    data = json.loads(Path(a.candidates).read_text(encoding='utf-8'))
    cands = data.get('results', []) if isinstance(data, dict) else data
    r = rank(a.query, cands, a.top)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"查询：{r['query']}  候选 {r['n_candidates']} → 去重 {r['n_unique']} → "
              f"取出 {len(r['top'])}")
        for i, x in enumerate(r['top'], 1):
            print(f"{i:>2}. {x['score']:.3f}  {x['title']}  {x['url']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
