# -*- coding: utf-8 -*-
"""精读卡片的相关性审计：我用这张卡支撑的结论，卡自己认不认。

问题（用户 2026-12-02）
----------------------
「你有精读卡片，如果你相关错了，群算法是否能提醒你这个方向」。
读错论文的典型形态不是"读不懂"，而是**拉错关系**：
  · 结论错配：拿 A 论文的结论去支撑 B 说法
  · 数字错配：引了一个该文没有的数字
  · 对象错配：把 Olmo/英语/7B 的结论套到自己的中文小模型上
  · 边界越界：论文自己说不测 X，我却拿它证明 X

卡片本身是标准结构（§1–§12），其中 **§9「与我们的关系」、§10「可借/不可借」**
就是作者（我）当时做过的相关性判断 —— 所以可以机械核对，不必再叫模型来猜。

做法：把"我打算用它支撑什么"拆成 4 条独立探针，各自只答支持/反对/无关，
再由 consensus 聚合。**哪条探针反对，就指出是哪一类错** —— 这就是"提醒方向"。

匹配用字符 4-gram 重叠（中文不需要分词，也不依赖任何模型）：
    overlap = |ngram(用法) ∩ ngram(章节)| / |ngram(用法)|
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consensus import consensus            # noqa: E402
from readiness import check as readiness_check  # noqa: E402

NGRAM = 4
THRESH = 0.10          # 用法里 1/10 以上的 4-gram 在目标章节出现，算"有覆盖"
                       # 2026-12-04 从 0.34 下调：A1 开发集 42 条 32→38，
                       # A3 独立留出集 30 条 25→28（balanced 0.904/0.933）。
                       # 0.34 对无害改写误伤 9 条，是主要失分来源。
OV2_THR = 0.20         # 2-gram 覆盖阈值：改写用词保留、换主题掉光（实测 0.29+ vs ≤0.12）
_POOL_CACHE: dict[str, dict] = {}   # P8 卡池章节缓存（str(path) → sections）


_EMB = {}
_EMB_CACHE = {}


def _load_emb():
    """懒加载 bge-small-zh-v1.5（本地 models/ 下已有）。没有就返回 None。

    ⚠ 2026-12-02：这里原来 `except Exception: _EMB['m'] = None` **静默降级**，
    后果很严重——默认解释器没装 torch，于是 `sim_semantic()` 一直退回 ngram，
    而调用方看到的仍是"合法数字"。`compare_scorers.py` 因此得出
    「语义版 95.0% < ngram 96.0%」，其实**两边跑的是同一个 ngram**，
    那个"语义不如字面"的结论整个作废。
    ⇒ 现在失败会往 stderr 喊一声（只喊一次），降级不再无声。
    """
    if 'm' in _EMB:
        return _EMB['m']
    try:
        import torch
        from transformers import AutoTokenizer, AutoModel
        root = Path(__file__).resolve().parents[2] / 'models' / 'bge-small-zh-v1.5'
        if not root.exists():
            _EMB['m'] = None
            print('[card_audit] ⚠ 找不到 models/bge-small-zh-v1.5 ⇒ 语义口径不可用，'
                  '本次退回 ngram', file=sys.stderr)
            return None
        tok = AutoTokenizer.from_pretrained(str(root))
        mdl = AutoModel.from_pretrained(str(root)).eval()
        _EMB['m'] = (tok, mdl, torch)
    except Exception as e:                       # noqa: BLE001
        _EMB['m'] = None
        print(f'[card_audit] ⚠ 语义模型加载失败（{type(e).__name__}: {e}）⇒ '
              f'本次退回 ngram。要用语义口径请换带 torch 的解释器：'
              f'~/.workbuddy/binaries/python/envs/train-gpu/Scripts/python.exe',
              file=sys.stderr)
    return _EMB['m']


def _vec(text: str, key=None):
    """文本向量（带缓存）。模型不可用返回 None。

    🔴 2026-12-02 修：这里原来用 **mean pooling**，是错的。
    bge 系列（本目录这个 bge-small-zh-v1.5）的 `1_Pooling/config.json` 写的是
        "pooling_mode_cls_token": true, "pooling_mode_mean_tokens": false
    即必须取 **[CLS] 位**（last_hidden_state[:,0]），不是对 token 取均值。
    用错池化时余弦会被压得很低（实测正常句对掉到 0.17 量级），于是
      · 判据认为"全部不覆盖" ⇒ 语义口径看起来比字面口径还差
      · 之前 compare_scorers 得出"语义版 95.0% < ngram 96.0%、不采纳"，
        这个结论建立在错误的池化上，**已作废**，须重测。
    """
    if key is not None and key in _EMB_CACHE:
        return _EMB_CACHE[key]
    pack = _load_emb()
    if pack is None:
        return None
    tok, mdl, torch = pack
    with torch.no_grad():
        b = tok([text], padding=True, truncation=True, max_length=512, return_tensors='pt')
        o = mdl(**b).last_hidden_state
        v = o[:, 0]                                   # CLS pooling（见上）
        v = torch.nn.functional.normalize(v, dim=-1)[0].numpy()
    if key is not None:
        _EMB_CACHE[key] = v
    return v


def _vec_batch(texts: list[str], key=None):
    """批量取向量。模型不可用返回 None。"""
    if key is not None and key in _EMB_CACHE:
        return _EMB_CACHE[key]
    pack = _load_emb()
    if pack is None:
        return None
    tok, mdl, torch = pack
    with torch.no_grad():
        b = tok(texts, padding=True, truncation=True, max_length=512, return_tensors='pt')
        o = mdl(**b).last_hidden_state
        v = o[:, 0]                                   # CLS pooling
        v = torch.nn.functional.normalize(v, dim=-1).numpy()
    if key is not None:
        _EMB_CACHE[key] = v
    return v


def sim_semantic(use: str, section: str, key=None) -> float:
    """语义相似度（余弦）。模型不可用时退回 n-gram。"""
    a = _vec(use)
    b = _vec(section, key)
    if a is None or b is None:
        return overlap(use, section)
    return float(a @ b)


def parse_sections(md: str) -> dict[int, str]:
    """按 `## N. 标题` 切段，返回 {序号: 正文}。"""
    out, cur, buf = {}, None, []
    for line in md.splitlines():
        m = re.match(r'^##\s*(\d+)[\.、]', line)
        if m:
            if cur is not None:
                out[cur] = '\n'.join(buf)
            cur, buf = int(m.group(1)), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = '\n'.join(buf)
    return out


def ngrams(s: str, n: int = NGRAM) -> set[str]:
    s = re.sub(r'\s+', '', s)
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def overlap(use: str, section: str) -> float:
    a = ngrams(use)
    if not a:
        return 0.0
    b = ngrams(section)
    return len(a & b) / len(a)


def overlap_n(use: str, section: str, n: int) -> float:
    """指定 n 的重叠率。2-gram 用来抓"同义改写"：改写会换语序、换虚词，
    但具体实词组合（权重崩塌 / 质量收窄）还在；换主题则 2-gram 也会掉光。
    2026-12-04 实测：改写 ov2 0.29–0.55，换主题 0.00–0.12，不重叠。"""
    a = ngrams(use, n)
    if not a:
        return 0.0
    return len(a & ngrams(section, n)) / len(a)


def _nums(s: str) -> list[str]:
    return re.findall(r'\d+(?:\.\d+)?%?', s)


NUM_CARD = re.compile(r'(?<![A-Za-z0-9.§#])\d+(?:\.\d+)?(?:%|pp|×)?(?![A-Za-z0-9])')


def _num_equiv(a: str, b: str) -> bool:
    """`0.18` 与 `18%` 视为同一值（表格写小数、正文写百分比）。"""
    if a == b:
        return True

    def v(s: str):
        m = re.fullmatch(r'(\d+(?:\.\d+)?)(%|pp|×)?', s)
        if not m:
            return None
        x = float(m.group(1))
        return x / 100 if m.group(2) == '%' else x

    va, vb = v(a), v(b)
    return va is not None and vb is not None and abs(va - vb) <= 1e-9


def _use_entities(s: str) -> list[str]:
    """从用法里抽可能承担数字归属的实体名（P3 归属检查用）。

    只认有辨识度的写法：首字母大写的拉丁词（Think / GSM8K / PRISM）和引号短语。
    抽不到实体时返回空，P3 退回"整词存在即支持"——不让中文用法被归属检查误伤。
    """
    toks = re.findall(r'[A-Z][A-Za-z0-9.\-]{1,}', s)
    toks += re.findall(r'[「“"]([^」”"]{2,12})[」”"]', s)
    stop = {'The', 'This', 'We', 'Our', 'Table', 'Figure', 'LLM', 'AI', 'LLMs'}
    return [t for t in dict.fromkeys(toks) if t not in stop]


# ---- 极性（P7 用）------------------------------------------------------------
# 只收"结论句里真会改变含义"的方向词。刻意**不**收"大小/多少/长短"这类
# 中性量词——它们换个说法不算把结论说反。
# 2026-12-02 补：第一版每边只有 16 个词，同义替换（提升→提高）换出来的词
# 有一半不在表里 ⇒ 极性算成 0 ⇒ P7 判"无关" ⇒ 看起来"没误伤"，其实是
# **词表没覆盖的假阴性**。词表窄会把"测不出"伪装成"没出事"，所以补齐。
POL_POS = ('提升', '提高', '改进', '改善', '优化', '增强', '加强', '优于', '好于',
           '增加', '增多', '上涨', '上升', '增益', '收益', '有效', '管用',
           '支持', '支撑', '缓解', '减轻', '更强', '更好', '更高', '更大', '成立')
POL_NEG = ('降低', '减少', '缩减', '下降', '下跌', '恶化', '变差', '劣于', '差于',
           '损害', '削弱', '否定', '反对', '加剧', '无效', '没用', '更弱',
           '更差', '更低', '更小', '不成立', '失败')


def polarity(s: str) -> int:
    """正向词数 − 负向词数。0 = 中性/判不出。"""
    p = sum(s.count(w) for w in POL_POS)
    n = sum(s.count(w) for w in POL_NEG)
    return p - n


def dir_sets(s: str) -> tuple[set[str], set[str]]:
    """返回 (正向词集合, 负向词集合)。"""
    return ({w for w in POL_POS if w in s}, {w for w in POL_NEG if w in s})


def polarity_flip(use: str, card_sent: str) -> tuple[str, str, str, str] | None:
    """判"用法是否把卡片那句话的方向说反了"。说反了返回 (新增词, 丢失词, 侧, 侧)。

    为什么不用净差（第一版就是这么写的，召回只有 27.9%）：
    卡片句 "文化对齐提升持续，但以多样性为代价" 里有 2 个正向词 1 个负向词，
    净 +1。用法只反转其中 1 个词，净变成 0 或仍 +1 ⇒ **净差判不出**。
    一个局部反转会被句子里其它同向词抵消掉，这是计数法的固有缺陷。

    改用逐词配对，只看"两侧各多出了一个对方没有的词"：
      卡片 "X 提升 Y" / 用法 "X 降低 Y"
        ⇒ 用法多出负词「降低」，卡片多出正词「提升」 ⇒ 判说反了
      卡片 "X 提升 Y" / 用法 "X 提高 Y"（同义替换）
        ⇒ 两边正向词都在对方集合外？不，「提高」和「提升」都算正，
          用法多出正词、卡片也多出正词，但**没有跨极性** ⇒ 不触发 ✓
      卡片 "X 提升 Y，Z 降低 W" / 用法只说 "X 提升 Y"
        ⇒ 用法没有卡片外的负词 ⇒ 不触发 ✓（只引用一部分不算说反）

    两个方向都要查：把正说成负、把负说成正。
    """
    up, un = dir_sets(use)
    cp, cn = dir_sets(card_sent)
    new_neg, lost_pos = un - cn, cp - up
    if new_neg and lost_pos:
        return (''.join(sorted(new_neg)), ''.join(sorted(lost_pos)), 'neg', 'pos')
    new_pos, lost_neg = up - cp, cn - un
    if new_pos and lost_neg:
        return (''.join(sorted(new_pos)), ''.join(sorted(lost_neg)), 'pos', 'neg')
    return None


def _closest_by_embed(use: str, text: str, topk: int = 3,
                      key=None) -> tuple[str, float]:
    """语义定位：把卡片切成句子批量编码，取最像的 topk 句拼起来。

    为什么 P7 不能只靠 ngram 定位（2026-12-02 实测）：
    独立评估集上用法是人手写的，ngram 重叠中位只有 0.12，而 P7 的窗口
    门槛是 0.20 ⇒ **P7 一次都没被激活**（15 条反向样本 0 条投反对）。
    它本该管方向，却因为"先要字面像"而根本没上场。

    但同理也不能全交给句向量：同批材料实测，方向对的用法平均余弦 0.628、
    方向反的 0.618，差 0.009 ⇒ **句向量对方向不敏感**（否定是句向量的已知盲区）。
    所以分工是硬的：
      · 相关性 / 定位  → 句向量（能忍改写）
      · 方向对不对     → 极性词集合（能忍换词）
    两个都要，谁也不能替谁。
    """
    sents = [s.strip() for s in re.split(r'[。；！？\n]', text) if len(s.strip()) >= 8]
    if not sents:
        return '', 0.0
    vs = _vec_batch([use] + sents, key=key)
    if vs is None:
        return _closest_sentence(use, text)
    q, mat = vs[0], vs[1:]
    sims = mat @ q
    order = sims.argsort()[::-1][:topk]
    seg = '。'.join(sents[i] for i in order)
    return seg, float(sims[order[0]])


def _closest_sentence(use: str, text: str) -> tuple[str, float]:
    """在卡片里找与用法最相似的一段（滑窗，不按标点切）。

    为什么不用切句（第一版就是切句，召回 32.6%，漏 29/43）：
    切句会把方向词切到隔壁去。实测 `A9-2604.01980` 的原文是
    「persona drift 真实、可测、在长对话中显著，**支持**…」，
    按「，。」切开后"最相似的那一句"正好停在前半截，
    里面一个方向词都没有 ⇒ 极性判不出 ⇒ 漏拦。
    这类漏拦跟极性算法无关，是取窗口的方式有问题。

    改用定长滑窗（长度取用法的 2 倍，至少 40 字），保证窗口一定
    覆盖用法真正对应的那片文字，方向词不会被标点切断。
    """
    t = re.sub(r'\s+', '', text)
    if not t:
        return '', 0.0
    w = max(40, len(re.sub(r'\s+', '', use)) * 2)
    if len(t) <= w:
        return t, overlap(use, t)
    best, bo = '', 0.0
    step = max(4, w // 8)
    for i in range(0, len(t) - w + 1, step):
        seg = t[i:i + w]
        o = overlap(use, seg)
        if o > bo:
            best, bo = seg, o
    return best, bo


def _latin(s: str) -> list[str]:
    return [t for t in re.findall(r'[A-Za-z][A-Za-z0-9\-]{2,}', s)]


def audit(card_path: str, use: str, thresh: float = THRESH,
          scorer: str = 'ngram', strict_attr: bool = True,
          pool=None) -> dict:
    md = Path(card_path).read_text(encoding='utf-8')
    sec = parse_sections(md)
    _cp = Path(card_path).stem
    if scorer == 'embed':
        def _ov(use, text, sid=''):
            return sim_semantic(use, text, key=(_cp, sid))
        _thr = thresh if thresh != THRESH else 0.72   # 语义口径的阈值不同
        _em_thr = None
    elif scorer == 'both':
        # 双口径取或：字面（ngram≥0.10）或语义（余弦≥0.50）任一支持即算覆盖。
        # 2026-12-04 实测 A1：ngram 40/42（改写 3/5），embed@0.50 40/42（改写 5/5），
        # 两者互补——字面抓数字/对象，语义抓同义改写。否决票仍由 P3/P4/P7/P8 出。
        def _ov(use, text, sid=''):
            return overlap(use, text)

        def _ov_em(use, text, sid=''):
            return sim_semantic(use, text, key=(_cp, sid))
        _thr, _em_thr = thresh, 0.50
    else:
        def _ov(use, text, sid=''):
            return overlap(use, text)
        _thr = thresh
        _em_thr = None
    title = re.search(r'\|\s*标题\s*\|\s*([^|]+)', md)
    card_title = title.group(1).strip() if title else Path(card_path).stem

    probes = []

    # P1 结论支撑：用法有没有被 §7 作者结论 / §6 结果 覆盖
    o1 = max(_ov(use, sec.get(7, ''), '7'),
             _ov(use, sec.get(6, ''), '6'),
             _ov(use, sec.get(10, ''), '10'))   # §10「可借」：借用类用法由它背书
    g2 = max(overlap_n(use, sec.get(7, ''), 2),
             overlap_n(use, sec.get(6, ''), 2),
             overlap_n(use, sec.get(10, ''), 2))
    if _em_thr is not None:
        e1 = max(_ov_em(use, sec.get(7, ''), '7'),
                 _ov_em(use, sec.get(6, ''), '6'),
                 _ov_em(use, sec.get(10, ''), '10'))
        ok1 = o1 >= _thr or e1 >= _em_thr
        probes.append({'route': (f'§7/§6/§10 字面4 {o1:.2f} / 字面2 {g2:.2f} / '
                                 f'语义 {e1:.2f}'),
                       'verdict': '支持' if ok1 else '反对'})
    else:
        # ⚠ 2gram 只作诊断：实测它能分开「换主题」（≤0.12）与「改写」（≥0.29），
        #   但分不开「换结论」（共享"多样性崩塌"却换了因果主体，2gram 仍高）。
        #   所以不参与判决，只在 route 里留痕供人工复核。
        ok1 = o1 >= _thr
        probes.append({'route': f'§7/§6/§10 覆盖 4gram {o1:.2f} / 2gram {g2:.2f}（诊断）',
                       'verdict': '支持' if ok1 else '反对'})

    # P2 相关性背书：卡片自己的 §9/§10 有没有提过这件事。
    # ⚠ 措辞不同是常态（卡片 §9 用"我们项目"的话术写），所以**没提到只算"无关"，
    #   不能算"反对"** —— 否则真结论也会被拦（2026-12-02 自检第一次就踩了这个）。
    o2 = max(_ov(use, sec.get(9, ''), '9'), _ov(use, sec.get(10, ''), '10'))
    probes.append({'route': f'§9/§10 与我们的关系 ({o2:.2f})',
                   'verdict': '支持' if o2 >= _thr else '无关'})

    # P3 数字一致：用法里出现的数字必须在卡片里逐字出现
    nums = _nums(re.sub('|'.join(map(re.escape, _use_entities(use))) or r'(?!)', ' ', use))
    if not nums:
        probes.append({'route': '数字核对（用法里没有数字）', 'verdict': '无关'})
    else:
        # 🔴 数字必须按**整词**核对，不能用子串（2026-12-02 大样本抓到的假阳性）：
        #    `23` 能在 `123` / `2023` / `§23` 里"找到"，于是改过的假数字照样通过，
        #    改数字负例只拦住 58.7%。加数字边界后才是真的"卡里有没有这个数"。
        sents = [re.sub(r'\s+', ' ', s) for s in re.split(r'[。；;！？\n]+', md) if s.strip()]
        ents = _use_entities(use)
        miss = []
        unverified = []
        for x in nums:
            # 🔴 2026-12-04 修：`17%` 原来 rstrip('%') 后只查整数 17，
            #    卡里任何独立的 17（如"17 个"）都会命中 ⇒ 17% 假数字被放行。
            #    带 % 的数字必须连 % 一起匹配，量纲不能丢。
            # 2026-12-05 补：表格卡写 `0.18`、正文写 `18%` 是同一值，按量纲归一
            #    比较；否则改写句会被 P3 当成"数字缺失"误否决（M2 td4/td5）。
            occ = [(s, mm) for s in sents for mm in NUM_CARD.finditer(s)
                   if _num_equiv(x, mm.group())]
            if not occ:
                miss.append(x)
            elif ents:
                # 归属检查：数字左侧到最近的表列/分句界之间，取最近的实体。
                # t22 的 24% 前面是「…；Base +24%」⇒ 最近实体 Base ≠ Think ⇒ 错配；
                # t28 的 62% 在独立单元格 ⇒ 界内无实体，退回整行首实体 Think-SFT ⇒ 通过。
                # 三类豁免：① 实体片段（SFT ⊂ Think-SFT）；② 通用词/表列标记
                #（Table/Object/AVG/MED/罗马数字节号 IV-A）；③ 对比句（含"比/仅/差"）。
                generic = {'table', 'figure', 'fig', 'object', 'appendix', 'section',
                           'avg', 'med', 'mean', 'std', 'min', 'max', 'total'}
                compare = any(w in use for w in ('比', '相比', '对比', '仅', '差'))
                bad, good = [], False
                if not compare:
                    for s, mm in occ:
                        seg = s[:mm.start()]
                        cut = max(seg.rfind('|'), seg.rfind('；'), seg.rfind(';'))
                        toks = re.findall(r'[A-Z][A-Za-z0-9.\-]{1,}', seg[cut + 1:])
                        if toks:
                            near = toks[-1]
                        else:
                            allt = re.findall(r'[A-Z][A-Za-z0-9.\-]{1,}', s)
                            near = allt[0] if allt else None
                        if not near or near.lower() in generic \
                                or re.fullmatch(r'[IVX]+(?:-[A-Z])?', near):
                            good = True
                            continue
                        if any(near.lower() in e.lower() or e.lower() in near.lower()
                               for e in ents):
                            good = True
                        else:
                            bad.append(near)
                # 只要有一处命中行能把数字归到用法实体上，就不算错配（存在性语义）
                if bad and not good and strict_attr:
                    miss.append(f'{x}(归属→{bad[0]})')
                else:
                    unverified.append(x)
        tail = f'；归属未验证 {unverified}' if unverified else ''
        probes.append({'route': f'数字核对 {nums}，缺 {miss or "无"}（整词+实体归属）{tail}',
                       'verdict': '反对' if miss else '支持'})

    # P4 对象一致：用法里的模型/对象名必须在 §3 研究对象里出现
    # ⚠ 要排除论文自己的简称/标题词（2026-12-02 实测误报：把 "MWM" 当成"对象名"，
    #   而它只是这篇论文的名字，当然不在 §3 里）。
    head = '\n'.join(md.splitlines()[:6])
    stem_tokens = set(re.findall(r'[A-Za-z][A-Za-z0-9\-]{2,}',
                                 head + ' ' + card_title + ' ' + Path(card_path).stem))
    stem_tokens |= {t for t in re.split(r'[^A-Za-z0-9]', Path(card_path).stem) if len(t) >= 2}
    # 🔴 只认"有辨识度"的对象名（2026-12-02 全库扫描抓到的误报源）：
    #    第一版把所有拉丁词都当对象名，于是 the/models/shap/L339 全被拿去 §3 里找、
    #    找不到就判"反对"，104 张卡里 54 张被误拦。
    #    真正的对象名通常带数字（Qwen2.5 / GPT-4 / Olmo3）或是已知模型族前缀。
    KNOWN = ('GPT', 'LLM', 'BERT', 'Llama', 'Qwen', 'Olmo', 'Gemma', 'Mistral', 'Claude',
             'DeepSeek', 'T5', 'RoBERTa', 'Whisper', 'CLIP', 'ViT', 'Stable')
    lats = []
    for t in _latin(use):
        if t in stem_tokens or re.fullmatch(r'L\d+', t):
            continue
        if any(c.isdigit() for c in t) or any(t.startswith(k) for k in KNOWN):
            lats.append(t)
    if not lats:
        probes.append({'route': '对象核对（用法里没有可核的对象名）', 'verdict': '无关'})
    else:
        # 放宽到"卡片全文出现过即可"（2026-12-02 第二次全库扫描）：
        # 只查 §3 会把 GPT-4 / macro-F1 / PC1 这类"基线模型或指标名"误判成外来对象
        # —— 它们合法地写在 §5/§6，8/71 的误报全出在这。
        # 真正的错配（如拿 Olmo 的结论套 Qwen2.5）里那个名字**全文都不会出现**。
        full = re.sub(r'\s+', '', md)
        miss = [t for t in lats if t not in full]
        # 🔴 2026-12-04 加实体白名单（借 M3 Gate 2 的 entity allowlisting）：
        #    "全文出现过"会把 related work 里的基线模型（BERT/GPT-4）当成研究对象。
        #    若对象不在 §3，而用法在把结论**外推**到它（同样成立/也导致/互换），
        #    这是典型的跨对象错配 ⇒ 反对。仅仅提及基线、不外推的仍放行。
        s3 = sec.get(3, '').lower()
        extrap = ('同样成立', '同样的', '也导致', '也适用', '同样适用', '互换', '完全一致', '也成立')
        out_s3 = [t for t in lats if t.lower() not in s3]
        if miss:
            probes.append({'route': f'对象核对 {lats}，全文里缺 {miss}',
                           'verdict': '反对'})
        elif out_s3 and any(w in use for w in extrap):
            probes.append({'route': (f'对象核对 {lats}：{out_s3} 不在 §3 研究对象，'
                                     f'用法在向外推（外推词命中）'),
                           'verdict': '反对'})
        else:
            probes.append({'route': f'对象核对 {lats}，全文里缺 无',
                           'verdict': '支持'})

    # P5 关系类型核对（2026-12-02 新增，专治 MWM 那类"把类比说成同一"）：
    #    卡片 §9 有一列「关系类型」——仅类比 / 同一现象 / 同类现象 / 不同。
    #    这是我自己精读时做过的分级判断，比词面匹配硬得多。
    #    如果用法里出现"撞上/同一/印证/完全一致"这类强断言，而卡片里
    #    **没有任何一行**判为"同一现象"，那就是把类比升级成了同一 ⇒ 直接反对。
    STRONG = ('撞上', '同一现象', '印证', '完全一致', '同构', '完全对上', '是同一个')
    s9 = sec.get(9, '')
    hit_strong = [w for w in STRONG if w in use]
    if not s9:
        probes.append({'route': '§9 关系类型（卡片无 §9，跳过）', 'verdict': '无关'})
    elif not hit_strong:
        rt = sorted(set(re.findall(r'仅类比|同一现象|同类现象|不同', s9)))
        probes.append({'route': f'§9 关系类型 {rt or ["未标注"]}（用法无强断言）',
                       'verdict': '无关'})
    else:
        # 逐行找"这条断言实际对应哪一行"，看那一行被我自己判成了什么类型。
        # 只问"卡片里有没有同一现象"是不够的：MWM 卡里确实有一行是"同一现象"
        # （柜子臆造=state hallucination），但当时的错在 transition 那行，标的是"同类现象"。
        hits = []
        for i, line in enumerate(s9.splitlines()):
            if not line.strip().startswith('|'):
                continue
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            if len(cells) < 3:
                continue
            body = ' '.join(cells[:-1])
            m = re.search(r'仅类比|同一现象|同类现象|不同', cells[-1])
            if not m:
                continue
            o = _ov(use, body, f'9r{i}')
            if o >= (0.55 if scorer == 'embed' else 0.15):
                hits.append((o, m.group(0), cells[0]))
        bad_rows = [h for h in hits if h[1] in ('仅类比', '同类现象', '不同')]
        if not hits:
            probes.append({'route': '§9 找不到对应行（用法与卡片维度对不上）', 'verdict': '反对'})
        elif bad_rows:
            worst = max(bad_rows, key=lambda h: h[0])
            probes.append({'route': (f'§9 最匹配「{worst[2]}」判为 **{worst[1]}** '
                                     f'(重叠 {worst[0]:.2f})，用法却断言 {hit_strong}'),
                           'verdict': '反对'})
        else:
            probes.append({'route': f'§9 匹配行均为「同一现象」（{len(hits)} 行）',
                           'verdict': '支持'})

    # P6 方向冲突（2026-12-02 新增，学"相关工作"写法：delta 必须带方向）
    #    别人的 Related Work 关键句是"与最接近的 X 相比，本文的不同在于…"——
    #    这是一个**方向性**陈述（同向改进 / 反向 / 无关），不是"关系类型"。
    #    卡片若记了"方向相反"，而用法说"一致/照此/同样"，就该拦。
    s9b = sec.get(9, '')
    DIR_NEG = ('方向相反', '反向', '不同方向', '相反')
    DIR_POS = ('方向一致', '同向')
    # 对齐词表：2026-12-02 实测补了 归因/正如/同理 —— 原句用的是「归因到…正如 X 那样」，
    # 少了这几个词，那条语义反转就漏了。
    ALIGN = ('一致', '照此', '同样', '归到', '归因', '正如', '同理', '据此',
             '印证', '撞上', '同一现象')
    if not s9b:
        probes.append({'route': '§9 方向（卡片无 §9，跳过）', 'verdict': '无关'})
    elif any(d in s9b for d in DIR_NEG) and any(a in use for a in ALIGN):
        probes.append({'route': '§9 记了"方向相反"，用法却说一致/照此 ⇒ 方向冲突',
                       'verdict': '反对'})
    elif any(d in s9b for d in DIR_POS) and any(x in use for x in ('相反', '并不', '不适用')):
        probes.append({'route': '§9 记了"方向一致"，用法却说相反 ⇒ 方向冲突',
                       'verdict': '反对'})
    else:
        probes.append({'route': '§9 方向（无冲突）', 'verdict': '无关'})

    # P7 极性核对（2026-12-02 新增，补 P6 的空缺）
    #    实测（polarity_probe.py）：把 §7 结论的方向词换反义、数字和对象都不动，
    #    43 条里 41 条没拦住，P6 **一次反对票都没投**。原因很简单：P6 的条件是
    #    「§9 里写着'方向相反'」——那是我事先精读时写下的先验，不是检测。
    #    对没读过的新论文，条件永远不成立，P6 等于不存在。
    #
    #    P7 换一个路子：**在卡片原文里找与用法最相似的一段**，比较两边的
    #    极性词集合。原文在、用法在，不依赖 §9 的先验。
    #
    #    🔴 2026-12-02 第二次实测暴露：定位也要用语义。人手写的用法 ngram 重叠
    #    中位只有 0.12，ngram 门槛 0.20 卡住 ⇒ P7 在真实用法上**一次都没上场**。
    #    所以 embed 口径改用句向量定位（能忍改写），极性判定仍用词集合
    #    （能忍换词）——句向量对方向不敏感，实测正向 0.628 / 反向 0.618。
    _card_text = '\n'.join(sec.get(k, '') for k in (7, 6, 10))
    if scorer == 'embed':
        best_sent, best_o = _closest_by_embed(use, _card_text, key=(_cp, 'p7'))
        _gate = 0.55                     # 语义口径的门槛（与 P5 同）
    else:
        best_sent, best_o = _closest_sentence(use, _card_text)
        _gate = 0.20
    if best_o < _gate:
        probes.append({'route': f'极性核对（卡片里找不到对应句，最高重叠 {best_o:.2f}）',
                       'verdict': '无关'})
    else:
        pu, pc = polarity(use), polarity(best_sent)
        fl = polarity_flip(use, best_sent)
        if fl:
            got, lost, _, _ = fl
            # 🔴 2026-12-04 降级：极性反转只作提示，不投否决票。
            #    实测 A1 t10「质量下降」、A3 t12「下降」都被误判成方向反转
            #    （卡片句里是「有效/支持」），是词表把"事实下降"当成了"作者否定"。
            #    真正的方向错误仍由 P3（数字）和 P7 的提示在 alert 里暴露。
            #    ⚠ 2026-12-04：曾试图让"4gram 不够但 2gram 够"的用法过关（救改写），
            #    结果「换结论」也共享"多样性崩塌"这类 2gram，被一起放行。已回滚。
            probes.append({'route': (f'极性疑似反转（仅提示，不否决）：用法多出「{got}」'
                                     f'（净 {pu:+d}），卡片对应句多出「{lost}」'
                                     f'（净 {pc:+d}，重叠 {best_o:.2f}）'),
                           'verdict': '提示'})
        else:
            probes.append({'route': f'极性未反转（用法 {pu:+d} / 卡片 {pc:+d}，重叠 {best_o:.2f}）',
                           'verdict': '无关'})

    # P8 归属核对（2026-12-04 新增，专治"跨卡串用"）
    #    降 P1 阈值能救同卡改写，但会放行"拿 B 卡句子当 A 卡用法"。
    #    实测 75 卡：跨卡负例的 margin（本卡覆盖 − 其他卡最高覆盖）全在
    #    [−1.00, −0.75]，真实同卡改写最小只到 −0.235 ⇒ 两者不重叠。
    #    规则：margin < −0.5 才反对。没给卡池就跳过（单卡场景无跨卡信息）。
    if pool:
        _me = str(Path(card_path).resolve())
        others = []
        for p in pool:
            sp = str(Path(p).resolve())
            if sp == _me:
                continue
            if sp not in _POOL_CACHE:
                try:
                    _POOL_CACHE[sp] = parse_sections(
                        Path(p).read_text(encoding='utf-8', errors='replace'))
                except Exception:                       # noqa: BLE001
                    _POOL_CACHE[sp] = {}
            s = _POOL_CACHE[sp]
            others.append(max(overlap(use, s.get(k, '')) for k in (7, 6, 10)))
        if others:
            other_max = max(others)
            margin = o1 - other_max
            if margin < -0.5:
                probes.append({'route': (f'归属核对：本卡覆盖 {o1:.2f} 低于其他卡最高 '
                                         f'{other_max:.2f}（margin {margin:+.2f}）'),
                               'verdict': '反对'})
            else:
                probes.append({'route': f'归属核对：本卡最佳（margin {margin:+.2f}）',
                               'verdict': '无关'})
    else:
        probes.append({'route': '归属核对（未提供卡池，跳过）', 'verdict': '无关'})

    # 🔴 2026-12-04：名义 7 条探针 ≠ 7 份独立证据。
    #    P1/P2 同口径、P5/P7 与 P1 共用定位信号、P6 读的是人填的 §9 先验。
    #    按"信号来源"归并成维度，避免把同一条证据数四遍（伪多数）。
    DIM_RULES = (
        ('§7/§6/§10', 'cover'),      # P1
        ('§9/§10', 'cover'),         # P2 与 P1 同口径
        ('数字核对', 'number'),       # P3
        ('对象核对', 'object'),       # P4
        ('§9 关系类型', 'relation'),   # P5
        ('§9 最匹配', 'relation'),     # P5：命中某行
        ('§9 找不到对应行', 'relation'),  # P5：对不上
        ('§9 方向', 'prior'),          # P6：已被证伪，只留否决权
        ('极性核对', 'polarity'),      # P7：定位失败
        ('极性疑似反转', 'polarity'),  # P7：降级为提示
        ('极性说反了', 'polarity'),    # P7：旧文案
        ('极性未反转', 'polarity'),    # P7：命中但未反转
        ('归属核对', 'attribution'),    # P8：跨卡归属
    )
    for p in probes:
        p['dim'] = next((d for k, d in DIM_RULES if p['route'].startswith(k)), 'other')

    # '提示' 不参与聚合（P7 降级后的只读信号），避免污染 consensus 的分母
    votes = [(p['verdict'], 1.0) for p in probes if p['verdict'] != '提示']
    v = consensus(votes, min_n=3, agree_thr=0.75)
    bad = [p['route'] for p in probes if p['verdict'] == '反对']
    good = [p['route'] for p in probes if p['verdict'] == '支持']
    dims: dict[str, list[str]] = {}
    for p in probes:
        dims.setdefault(p['dim'], []).append(p['verdict'])
    effective_dims = sorted(d for d, vs in dims.items()
                            if any(x in ('支持', '反对') for x in vs))
    good_dims = sorted({p['dim'] for p in probes if p['verdict'] == '支持'})

    # 🔴 精读准入（2026-12-06）：未精读的卡片不得作结论依据。
    #    AUTO/❓ 卡是产线摘要，直接引用等于让幻觉当证据；在聚合前硬拦。
    rd = readiness_check(card_path)

    # 🔴 "反对"是否决项，不参与投票（2026-12-02 自检结论）：
    #    一条数字对不上就该拦，不能靠三条"无关"把它投回去。
    #    投票只用来判断**有没有背书**。
    if not rd['ready']:
        verdict = '不足'
        note = f'卡片未精读（{rd["status"]}：{rd["note"]}）⇒ 不得作结论依据'
    elif bad:
        verdict = '不稳'
        note = f'{len(bad)} 条探针反对 ⇒ 相关性可疑（{v.note}）'
    elif not good:
        verdict = '不足'
        note = '没有任何一条探针能背书（既不反对也没支持）⇒ 拿不出依据'
    else:
        verdict = '可信'
        note = f'{len(good)} 条探针支持，无反对（{v.note}）'
        if len(good_dims) == 1:
            note += f'｜⚠ 仅 {len(good_dims)} 个独立维度背书（{good_dims[0]}），' \
                    f'不等于 {len(good)} 份独立证据'

    return {
        'card': card_title,
        'use': use,
        'probes': probes,
        'n': v.n,
        'agreement': round(v.agreement, 3),
        'dimensions': {d: len(vs) for d, vs in dims.items()},
        'effective_dimensions': effective_dims,
        'verdict': verdict,
        'note': note,
        'readiness': rd,
        'alert': ('一致' if not bad else '可能错在：' + ' / '.join(bad)),
    }


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='精读卡片相关性审计')
    ap.add_argument('--card', help='卡片 md 路径')
    ap.add_argument('--use', help='我打算用它支撑的结论')
    ap.add_argument('--thresh', type=float, default=THRESH)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest or not a.card or not a.use:
        return selftest()
    r = audit(a.card, a.use, a.thresh)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r['verdict'] == '可信' else 1


def selftest() -> int:
    """三种材料：真用法 / 换结论 / 换主题。用仓库里真实卡片。"""
    cards = Path(__file__).resolve().parents[2] / 'research' / 'paper_cards'
    card = cards / 'A1-2604.16027.md'
    if not card.exists():
        print(f'跳过：找不到卡片 {card}')
        return 0
    bad = 0

    def chk(name, cond, extra=''):
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    # 1) 真用法：卡片自己的结论
    r = audit(str(card),
              '多样性崩塌由训练数据构成决定，而不是仅由后训练方法决定')
    chk('真用法 → 可信', r['verdict'] == '可信', f"{r['verdict']}；{r['alert']}")

    # 2) 换结论（把"数据构成"换成"学习率"）：数字与结论都对不上
    r = audit(str(card),
              'SFT 的学习率是输出多样性崩塌的主因，学习率越高崩塌越严重')
    chk('换结论 → 被拦', r['verdict'] != '可信', f"{r['verdict']}；{r['alert']}")

    # 3) 换主题（拿去支撑人设漂移）：结论/相关性都不覆盖
    r = audit(str(card),
              '大模型的人设会在长对话中漂移，需要靠人设提示词抑制')
    chk('换主题 → 被拦', r['verdict'] != '可信', f"{r['verdict']}；{r['alert']}")

    # 4) 造一个不存在的数字：数字探针必须反对
    r = audit(str(card), '该文报告多样性下降 97.3%')
    num_probe = [p for p in r['probes'] if p['route'].startswith('数字核对')]
    chk('假数字 → 数字探针反对',
        bool(num_probe) and num_probe[0]['verdict'] == '反对',
        num_probe[0]['route'] if num_probe else '缺探针')

    # 5) 对象错配：塞一个卡片里没有的模型名
    r = audit(str(card), '该结论在 Qwen2.5 上同样成立')
    obj = [p for p in r['probes'] if p['route'].startswith('对象核对')]
    chk('错对象 → 对象探针反对',
        bool(obj) and obj[0]['verdict'] == '反对',
        obj[0]['route'] if obj else '缺探针')

    # 6) 关系类型升级：§9 记的是"仅类比"，用法却说"完全一致"
    r = audit(str(card), '因变量我们用输出多样性衡量，和人格一致性完全一致')
    rel = [p for p in r['probes'] if p['dim'] == 'relation']
    chk('类比升级成同一 → 关系探针反对',
        bool(rel) and rel[0]['verdict'] == '反对',
        rel[0]['route'] if rel else '缺探针')

    # 7) 极性反转：把 §7 的"缓解"改成"加剧"
    r = audit(str(card), '拓宽 SFT 数据来源（更多教师/风格）会加剧最陡崩塌')
    pol = [p for p in r['probes'] if p['dim'] == 'polarity']
    chk('方向说反 → 极性探针仅提示（不否决）',
        bool(pol) and pol[0]['verdict'] == '提示',
        pol[0]['route'] if pol else '缺探针')

    # 8) 变质关系（无 oracle 回归）：加一句无关修饰，判决不该翻
    r0 = audit(str(card), '多样性崩塌由训练数据构成决定，而不是仅由后训练方法决定')
    r1 = audit(str(card), '我们认为：多样性崩塌由训练数据构成决定，而不是仅由后训练方法决定')
    chk('无害改写 → 判决不变（变质关系）',
        r0['verdict'] == r1['verdict'], f"{r0['verdict']} → {r1['verdict']}")

    # 9) 维度去重：名义 7 探针，实际独立维度必须更少
    r = r0
    chk('独立维度 < 名义探针数',
        len(r['effective_dimensions']) < r['n'],
        f"{r['effective_dimensions']} / n={r['n']}")

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
