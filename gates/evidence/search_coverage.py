"""搜索覆盖率实测：三路独立检索同一主题，用捕获-再捕获估"还漏多少"。

为什么这么测（用户 2026-12-02：要复刻产线全流程，从搜索开始）
----------------------------------------------------------
前两段（卡片→用法、卡片→全文）已经量过了。缺的是最上游：**搜索本身漏了多少**。
三个库各自有自己的索引与排序，是天然的"三次独立捕捞"：
    OpenAlex  —— 覆盖广，含预印本
    Crossref  —— DOI 权威，期刊为主
    arXiv     —— 预印本原文
把三路结果对齐成同一套 item（优先 DOI，其次 arXiv ID，再次归一化标题），
再用 `coverage.py` 的 Chao2 估总数与漏检。

口径声明（纪律 82）：
  · 只取每路 **前 N 条**（N=50），不翻页 —— 所以估的是"这个词条在这三路的前 50 里"
  · "命中"指**同一个 item**，不是同一篇论文的不同版本；版本差异会造成少量重复
  · 单库命中数**不能**用来否定某个方向存在（用户既有纪律），这里只算覆盖率
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coverage import coverage                     # noqa: E402

TOP = 50
UA = {'User-Agent': 'lit-coverage-probe/1.0 (research; contact: local)'}


def _get(url: str, timeout: int = 20) -> bytes:
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers=UA)
    with op.open(req, timeout=timeout) as r:
        return r.read()


def _norm_title(t: str) -> str:
    t = re.sub(r'<[^>]+>', '', t or '').lower()
    t = re.sub(r'[^a-z0-9\u4e00-\u9fff ]+', ' ', t)
    return re.sub(r'\s+', ' ', t).strip()


_ARXIV_DOI = re.compile(r'^doi:10\.48550/arxiv\.(.+)$')


def _canon(items: list[str]) -> list[str]:
    """把同一篇论文在不同库里的键归一，否则重叠永远算成 0。

    🔴 2026-12-14 实测缺陷：OpenAlex 把 arXiv 论文索引为
    `doi:10.48550/arxiv.2512.21080`，arXiv 路给的是 `arxiv:2512.21080v2`。
    两串不相等 ⇒ R1–R3 六轮检索的「同文重叠」全部记 0（实测漏记 13 篇），
    `q2_doubleton` 恒为 0 ⇒ Chao2 估计器永远退化、永远判「不足」。
    这不是文献稀少，是闸门把「重叠」看不见了。
    """
    out = []
    for x in items:
        m = _ARXIV_DOI.match(x)
        if m:
            x = 'arxiv:' + m.group(1)
        if x.startswith('arxiv:'):
            x = 'arxiv:' + re.sub(r'v\d+$', '', x[len('arxiv:'):])
        out.append(x)
    return list(dict.fromkeys(out))


def route_openalex(q: str) -> list[str]:
    url = ('https://api.openalex.org/works?search=' + urllib.parse.quote(q) +
           f'&per_page={TOP}&select=id,doi,title')
    d = json.loads(_get(url).decode('utf-8', 'replace'))
    out = []
    for w in d.get('results', []):
        doi = (w.get('doi') or '').replace('https://doi.org/', '').lower()
        out.append('doi:' + doi if doi else 't:' + _norm_title(w.get('title') or ''))
    return [x for x in out if len(x) > 4]


def route_crossref(q: str) -> list[str]:
    url = ('https://api.crossref.org/works?query=' + urllib.parse.quote(q) +
           f'&rows={TOP}&select=DOI,title')
    d = json.loads(_get(url).decode('utf-8', 'replace'))
    out = []
    for w in (d.get('message') or {}).get('items', []):
        doi = (w.get('DOI') or '').lower()
        if doi:
            out.append('doi:' + doi)
        else:
            ts = w.get('title') or ['']
            out.append('t:' + _norm_title(ts[0] if ts else ''))
    return [x for x in out if len(x) > 4]


def route_arxiv(q: str) -> list[str]:
    url = ('http://export.arxiv.org/api/query?search_query=all:' +
           urllib.parse.quote(q) + f'&max_results={TOP}')
    xml = _get(url, timeout=60).decode('utf-8', 'replace')
    ids = re.findall(r'<id>http://arxiv.org/abs/([^<]+)</id>', xml)
    return ['arxiv:' + i.lower() for i in ids]


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='三路检索 → 覆盖率')
    ap.add_argument('--topic', default='persona consistency large language model')
    ap.add_argument('--save', action='store_true')
    a = ap.parse_args()

    print(f'主题：{a.topic}    每路取前 {TOP} 条')
    probes = []
    for name, fn in (('OpenAlex', route_openalex), ('Crossref', route_crossref),
                     ('arXiv', route_arxiv)):
        try:
            items = fn(a.topic)
        except Exception as e:                       # noqa: BLE001
            print(f'  {name:9s} 失败：{type(e).__name__}: {e}')
            continue
        items = list(dict.fromkeys(items))           # 路内去重
        items = _canon(items)                        # 跨库同文归一（否则重叠恒为 0）
        print(f'  {name:9s} {len(items)} 条')
        probes.append({'route': name, 'items': items})

    if len(probes) < 3:
        print(f'\n只有 {len(probes)} 路成功，不足 3 路 ⇒ 不下结论（不足 ≠ 通过）')
        return 1

    r = coverage(probes, min_routes=3, min_overlap=2)
    print()
    print(json.dumps(r, ensure_ascii=False, indent=1))

    if a.save:
        out = Path(__file__).resolve().parent / '_search_coverage_last.json'
        out.write_text(json.dumps({'topic': a.topic, 'probes': probes, 'result': r},
                                  ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'\n已存 {out.name}')
    return 0 if r['verdict'] == '够' else 1


if __name__ == '__main__':
    raise SystemExit(main())
