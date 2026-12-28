# -*- coding: utf-8 -*-
"""L4 量具：结构化数值台账绑定校验（evidence_bind）。

与 P3 的区别：P3 只查「数字在卡片里出现过」，本模块查「数字是否落在它
应该归属的那条记录里」。依赖人工登记的数值台账（实体-属性-值-别名），
不依赖字符重叠去猜属性。

用法：
    python gates/evidence/evidence_bind.py --eval gates/evidence/_probe_eval_A3.json
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from readiness import check as readiness_check   # noqa: E402
from arith_audit import audit_tables              # noqa: E402
NUM = re.compile(r'(?<![A-Za-z0-9.])\d+(?:\.\d+)?%?(?![A-Za-z0-9])')


def load_ledger_doc(card: Path):
    """读整份台账（records + 可选 tables）；不存在返回空 dict。"""
    p = ROOT / 'research' / 'evidence' / f'{card.stem}-values.json'
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding='utf-8'))


def load_ledger(card: Path):
    return load_ledger_doc(card).get('records')


def _has(val: str, x: str) -> bool:
    """整词匹配：`8` 不能命中 `83.4%`，`24%` 必须连 % 匹配。"""
    core = x.rstrip('%')
    pct = '%' if x.endswith('%') else ''
    return re.search(r'(?<![\d.])' + re.escape(core) + re.escape(pct) + r'(?![\d])', val) is not None


def _clause_before(text: str, pos: int) -> str:
    """数字所在分句里、数字左侧的部分（最多 40 字）。

    用分句而不是固定窗口：固定 16 字会把 "vanilla 基线""Gemma-2 SFT-E" 这类
    长实体截断，导致属性匹配落到错误的记录上。
    """
    start = max(text.rfind('，', 0, pos), text.rfind('；', 0, pos),
                text.rfind('。', 0, pos), text.rfind('|', 0, pos),
                text.rfind('\n', 0, pos))
    return text[max(start + 1, pos - 40):pos]


CN = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
      '六': 6, '七': 7, '八': 8, '九': 9}
CN_NUM = re.compile(r'([一二三四五六七八九十两]+)成(半|[一二三四五六七八九])?|百分之([一二三四五六七八九十百零两]+)')


def _cn_int(s: str):
    if s in CN:
        return CN[s]
    if s == '十':
        return 10
    if '十' in s:
        a, _, b = s.partition('十')
        return (CN.get(a) or 1) * 10 + (CN.get(b) or 0)
    return None


def _cn_numbers(text: str):
    """中文数词 → 比例值：两成=0.20、一成半=0.15、一成一=0.11、百分之十八=0.18。"""
    out = []
    for m in CN_NUM.finditer(text):
        if m.group(1):
            v = _cn_int(m.group(1))
            if v is None:
                continue
            tail = m.group(2)
            if tail == '半':
                val = v / 10 + 0.05
            elif tail:
                val = (v * 10 + CN[tail]) / 100
            else:
                val = v / 10
        else:
            v = _cn_int(m.group(3))
            if v is None:
                continue
            val = v / 100
        out.append((val, m.start()))
    return out


def _val_num(val: str):
    m = re.search(r'(\d+(?:\.\d+)?)', val)
    if not m:
        return None
    v = float(m.group(1))
    return v / 100 if '%' in val else v


def _claim_parts(x: str):
    """拆 claim 值：(v, 小数位 d, 是否百分比 π)，对应论文 Eq.2。"""
    m = re.fullmatch(r'(\d+(?:\.\d+)?)(%?)', x)
    if not m:
        return None
    s = m.group(1)
    return float(s), (len(s.split('.')[1]) if '.' in s else 0), bool(m.group(2))


def _ev_num(val: str):
    """证据值转原始量纲（`62%` → 0.62），与 claim 的 π 配合做 λ∈{1,100} 缩放。"""
    m = re.search(r'-?\d+(?:\.\d+)?', val)
    if not m:
        return None
    u = float(m.group())
    return u / 100 if '%' in val else u


def _same_value(val: str, x: str) -> bool:
    """论文 Eq.2 的值同一性：证据值在原声称精度上四舍五入后等于 claim。

    `δ = 0.5×10^{-d}`，`λ ∈ {1,100}`（claim 带 % 才允许 ×100，因此
    `18%` ↔ `0.18`、`62%` ↔ `0.62`）；字面整词命中仍保留，用来兼容
    符号（`-0.957`）和区间写法（`2.0–2.6`）这类无法用单一数值表达的登记。
    """
    if _has(val, x):
        return True
    c, u = _claim_parts(x), _ev_num(val)
    if c is None or u is None:
        return False
    v, d, pct = c
    delta = 0.5 * 10 ** -d * (1 + 1e-9)
    return any(abs(lam * u - v) <= delta for lam in ((1, 100) if pct else (1,)))


def _last_pos(ent: str, text: str):
    """实体在 text 里最后一次出现的位置；没有返回 None。ASCII 实体按整词匹配。"""
    if re.fullmatch(r'[A-Za-z0-9.\- ]+', ent):
        ms = list(re.finditer(r'(?<![A-Za-z0-9])' + re.escape(ent) + r'(?![A-Za-z0-9])',
                              text, re.I))
        return ms[-1].start() if ms else None
    i = text.lower().rfind(ent.lower())
    return i if i >= 0 else None


def _sentence_before(text: str, pos: int, cap: int = 80) -> str:
    """数字所在句子里、数字左侧的部分（最多 80 字）。

    比 `_clause_before` 宽一级：中文主语常在前一分句（"Llama3 的表现……
    只有大约一成八"），只取本分句会丢掉实体线索。
    """
    start = max(text.rfind('。', 0, pos), text.rfind('！', 0, pos),
                text.rfind('？', 0, pos), text.rfind('\n', 0, pos))
    return text[max(start + 1, pos - cap):pos]


def _nearest_entity(ledger, text: str):
    """句子里距离数字最近的实体（位置最靠后的那条记录）。"""
    best, out = -1, []
    for r in ledger:
        p = _last_pos(r['entity'], text)
        if p is None:
            continue
        if p > best:
            best, out = p, [r]
        elif p == best:
            out.append(r)
    return out


def _nearest_alias(ledger, text: str):
    """句子里距离数字最近的属性别名所属记录。"""
    best, out = -1, []
    for r in ledger:
        ps = [text.rfind(a) for a in r['aliases']]
        ps = [p for p in ps if p >= 0]
        if not ps:
            continue
        p = max(ps)
        if p > best:
            best, out = p, [r]
        elif p == best:
            out.append(r)
    return out


# 结构化字段的词表（Table 5 六类错源的 ①③⑤⑥）。
# 只收无歧义的说法：agg 刻意不收裸「平均」，否则会和 stat 的 mean 打架。
STAT_LEX = (
    ('mean', ('平均', '均值', 'mean')),
    ('median', ('中位', '中位数', 'median')),
    ('std', ('标准差', 'std')),
    ('max', ('最大值',)),
    ('min', ('最小值',)),
)
AGG_LEX = (
    ('avg', ('三次种子', '种子平均', '多次种子', '多次运行平均')),
    ('single', ('单次运行', '单次')),
    ('seeds', ('各种子', '逐个种子')),
)
KIND_LEX = (
    ('config', ('温度', '超参', '设置', '配置', '学习率')),
    ('timing', ('耗时', '计时', '用时')),
)


def _nearest_hit(window: str, lex):
    """词表里在 window 中位置最靠后（离数字最近）的 (取值, 位置)。"""
    best = None
    for key, words in lex:
        for w in words:
            i = window.rfind(w)
            if i >= 0 and (best is None or i > best[1]):
                best = (key, i)
    return best


def _field_conflict(rec: dict, window: str, ledger):
    """用法里的显式统计量/聚合/来源词与记录字段冲突时返回冲突名。

    严格遵循「字段缺失不否决」：只有记录带该字段、且用法里出现了更近的
    同类词、两者取值不同，才判冲突。window 为空一律不判。
    """
    if not window:
        return None
    for field, lex, label in (('stat', STAT_LEX, '统计量'),
                              ('agg', AGG_LEX, '聚合'),
                              ('kind', KIND_LEX, '来源')):
        hv = _nearest_hit(window, lex)
        if hv and rec.get(field) and rec[field] != hv[0]:
            return label
    if rec.get('condition'):
        vals = {r['condition'] for r in ledger if r.get('condition')}
        cbest = None
        for c in vals:
            i = window.rfind(c)
            if i >= 0 and (cbest is None or i > cbest[1]):
                cbest = (c, i)
        if cbest and cbest[0] != rec['condition']:
            return '条件'
    return None


def _val_match(res_val: str, val: float, delta: float) -> bool:
    rv = _val_num(res_val)
    return rv is not None and abs(val - rv) <= delta


def _cn_audit(val: float, ledger, text: str = '', pos: int = 0) -> str:
    """中文数词的属性归属审计，返回 'ok' / 'bad' / 'unknown'。

    线索检索顺序（越靠前越具体）：
      1. 句子内最近的实体名；
      2. 句子内最近的属性别名（"平均失败率""中位数""真阳性率"…）；
      3. 两者都有时取交集，交集为空则信实体（实体比通用属性词更硬）。
    有候选却对不上值 ⇒ 'bad'（错配，应否决）；完全没有线索才退回全局值
    匹配，此时对不上只算 'unknown'（未登记，不判错但破坏 strong）。
    值比较同样走论文 Eq.2：中文数词按写出的位数定精度（`两成`=0.2 → d=1，
    `一成半`=0.15 → d=2），`δ=0.5×10^{-d}`，不再用 15% 相对容差。
    """
    txt = f'{val:g}'
    d = len(txt.split('.')[1]) if '.' in txt else 0
    delta = 0.5 * 10 ** -d * (1 + 1e-9)

    def hit(rs):
        for r in rs:
            rv = _val_num(r['value'])
            if rv is not None and abs(val - rv) <= delta:
                return True
        return False

    sent = _sentence_before(text, pos) if text else ''
    ents = _nearest_entity(ledger, sent) if sent else []
    al = _nearest_alias(ledger, sent) if sent else []
    if ents and al:
        inter = [r for r in ents if any(r is x for x in al)]
        cand = inter or ents
    else:
        cand = ents or al
    if cand:
        m = [r for r in cand if _val_match(r['value'], val, delta)]
        if not m:
            return 'bad'
        if all(_field_conflict(r, sent, ledger) for r in m):
            return 'bad'              # 统计量/条件明确对不上（字段缺失不判）
        return 'ok'
    return 'ok' if hit(ledger) else 'unknown'


def analyze(use: str, ledger):
    """返回 {verdict, detail, strong}。

    strong=True 表示用法里每个数字（阿拉伯 + 中文数词）都能在台账中找到归属，
    可作为「数值层面完全可信」的证据，用于翻转字面覆盖的误判。
    """
    if not ledger:
        return {'verdict': '无关', 'detail': '无台账', 'strong': False}
    bad, covered, unknown = [], [], []
    for m in NUM.finditer(use):
        x = m.group()
        pre = use[max(0, m.start() - 2):m.start()]
        if re.fullmatch(r'[A-Za-z]-', pre):
            continue                      # 模型名里的版本号（Qwen-2.5 / Gemma-2）
        # 界值/阈值（不足/超过/至少/≥/阈值…）不是"报告值"，不能用 Eq.2 的
        # 四舍五入去撞相邻真实值（"不足 50%" 会撞上 49.98%；"阈值 0.8" 会
        # 撞上 ρ=0.813）；这类只认字面登记。
        bound = any(w in use[max(0, m.start() - 6):m.start()]
                    for w in ('不足', '超过', '至少', '至多', '高于', '低于',
                              '不到', '多于', '少于', '≥', '≤', '>', '<',
                              '阈值', '门限'))
        if bound:
            registered = any(_has(r['value'], x) for r in ledger)
        else:
            registered = any(_same_value(r['value'], x) for r in ledger)
        if not registered:
            unknown.append(x)             # 台账未登记 ⇒ 不判错，但破坏 strong
            continue
        win = _clause_before(use, m.start())
        # 实体别名与属性别名一起按最长匹配计分：实体是"哪一行"的硬信号，
        # A3 t02「vanilla 基线」必须压过泛化的"多样性"，否则真用法被误伤。
        # 代价是同一实体的不同统计量无法区分（Table 5 ①），见 KNOWN 组。
        hits = [(r, max((len(a) for a in r['aliases'] if a in win), default=0))
                for r in ledger]
        hits = [(r, n) for r, n in hits if n > 0]
        if not hits:
            unknown.append(f'{x}?')       # 有数值但属性对不上任何记录
            continue
        # 先取属性匹配最具体的记录；并列时用本分句的实体消歧。
        # 表格卡常在上一分句点行名（"GPT-4 表现最好，其失败率只有 12%"），
        # 本分句没有实体时回退到整句里最近的实体。
        top_n = max(n for _, n in hits)
        top = [(r, n) for r, n in hits if n == top_n]
        if len(top) > 1:
            ent = [(r, n) for r, n in top if r['entity'].lower() in win.lower()]
            if not ent:
                sent = _sentence_before(use, m.start())
                ent = [(r, n) for r, n in top
                       if _last_pos(r['entity'], sent) is not None]
            if ent:
                top = ent
        matched = [(r, n) for r, n in top if _same_value(r['value'], x)]
        if matched:
            # 值对得上，但用法里的显式统计量/聚合/条件/来源词若与该记录字段
            # 冲突，仍判错配（例："中位失败率 0.18" 命中均值行）。
            clean = [r for r, _ in matched if _field_conflict(r, win, ledger) is None]
            if clean:
                covered.append(x)
            else:
                r, _ = matched[0]
                why = _field_conflict(r, win, ledger)
                bad.append(f'{x}→{r["entity"]}/{r["attr"]}={r["value"]}（{why}冲突）')
        else:
            best, _ = max(top, key=lambda t: t[1])
            bad.append(f'{x}→{best["entity"]}/{best["attr"]}={best["value"]}')
    cn = _cn_numbers(use)
    cn_ok = cn_bad = 0
    for v, pos in cn:
        st = _cn_audit(v, ledger, use, pos)
        if st == 'ok':
            cn_ok += 1
        elif st == 'bad':
            cn_bad += 1
            bad.append(f'{v:g}→分句里点名的实体/属性对不上台账')
    if bad:
        return {'verdict': '反对', 'detail': '; '.join(bad), 'strong': False}
    strong = not unknown and len(cn) == cn_ok and (bool(covered) or cn_ok > 0)
    verdict = '支持' if (covered or cn_ok) else '无关'
    detail = f'绑定 {covered}'
    if cn:
        detail += f' 中文数词 {cn_ok}/{len(cn)}' + (f'（错配 {cn_bad}）' if cn_bad else '')
    return {'verdict': verdict, 'detail': detail, 'strong': strong}


def bind(use: str, ledger):
    """兼容两元组接口。返回 (verdict, detail)。"""
    r = analyze(use, ledger)
    return r['verdict'], r['detail']


def _selftest() -> int:
    """中文数词属性归属的自检用例（合成台账，不依赖卡片）。

    分两组：
      REQUIRE  必须通过的规则要求（实体/属性收窄、跨分句实体回退、容差边界、错配否决）
      KNOWN    已知边界：整句完全没有实体/属性线索时只能按值全局匹配，
               台账里同值记录无法区分 —— 作为已知风险登记，不算失败。
    """
    led = [
        {'entity': '全体', 'attr': '平均失败率', 'value': '0.18', 'aliases': ['平均失败率']},
        {'entity': '全体', 'attr': '中位失败率', 'value': '0.15', 'aliases': ['中位', '中位数']},
        {'entity': 'QA', 'attr': '失败率', 'value': '0.12', 'aliases': ['QA', '失败率']},
        {'entity': 'RE', 'attr': '失败率', 'value': '0.32', 'aliases': ['RE', '失败率']},
        {'entity': 'MT', 'attr': '独有检出', 'value': '11%', 'aliases': ['独有检出', '漏掉']},
        {'entity': '人工验证', 'attr': '真阳性率', 'value': '62%', 'aliases': ['真阳性', 'TP']},
        {'entity': 'Llama3', 'attr': '失败率', 'value': '0.26', 'aliases': ['Llama3', '失败率']},
    ]
    require = [
        ('cn_ok', 'QA 任务的失败率约一成二', '支持', True,
         '实体+值都对得上'),
        ('cn_bad_entity', 'RE 任务的失败率约一成二', '反对', False,
         'RE 是 0.32，0.12 属于 QA ⇒ 错配否决'),
        ('cn_bad_attr', '人工验证的真阳性率约一成半', '反对', False,
         '真阳性率是 62% ⇒ 错配否决'),
        ('cn_bad_entity2', 'MT 的失败率约两成', '反对', False,
         'MT 只有 11%/53% ⇒ 错配否决'),
        ('cn_unknown', '整体上大概四成半', '无关', False,
         '台账无 0.45 ⇒ 不判错但破坏 strong（原用 0.35 会撞 0.32 的 15% 容差）'),
        ('cn_free', '失败约占两成不到，中位数约一成半', '支持', True,
         '第一分句无线索走全局值匹配，第二分句按中位数命中'),
        ('tol_pass', '中位数约一成三', '反对', False,
         'Eq.2 口径：0.13 vs 0.15 差 0.02 > δ=0.005（旧 15% 容差会放行）'),
        ('tol_fail', '中位数约一成二', '反对', False,
         'Eq.2：0.12 vs 0.15 差 0.03 > δ=0.005 ⇒ 否决'),
        ('ent_boundary', 'RE 的失败率约三成二', '支持', True,
         'ASCII 实体整词匹配，RE 命中'),
        ('mixed', '平均失败率 0.18，中位约一成半', '支持', True,
         '阿拉伯数字 + 中文数词混合，均归属成功'),
        ('mixed_bad', '平均失败率 0.18，RE 的失败率约一成二', '反对', False,
         '阿拉伯数字对、中文数词错 ⇒ 仍否决'),
        ('sent_entity_bad', 'Llama3 的失败率不高，只有大约一成二', '反对', False,
         '实体在前一分句，跨分句回退到 Llama3(0.26)；0.12 属于 QA ⇒ 否决'),
        ('sent_entity_ok', 'Llama3 的失败率偏高，只有大约两成六', '支持', True,
         '跨分句实体回退，0.26 命中 Llama3'),
        ('nearest_entity', 'QA 的任务失败率 0.12，RE 则只有大约一成二', '反对', False,
         '两句实体并存时取最近实体 RE(0.32)，0.12 对不上 ⇒ 否决'),
    ]
    # 表格卡：实体在行/列头，属性在列名/行名；正文常用百分比引用小数表格
    tbl = [
        {'entity': '全体', 'attr': '平均失败率', 'value': '0.18', 'aliases': ['平均失败率']},
        {'entity': 'QA', 'attr': '失败率', 'value': '0.12', 'aliases': ['失败率']},
        {'entity': 'RE', 'attr': '失败率', 'value': '0.32', 'aliases': ['失败率']},
        {'entity': 'GPT-4', 'attr': '失败率', 'value': '0.14', 'aliases': ['失败率']},
        {'entity': 'Llama3', 'attr': '失败率', 'value': '0.18', 'aliases': ['失败率']},
        {'entity': '人工验证', 'attr': '样本量', 'value': '967', 'aliases': ['样本', '人工验证']},
        {'entity': '人工验证', 'attr': '真阳性率', 'value': '62%',
         'aliases': ['真阳性', 'TP', '真阳性率']},
        {'entity': 'Flakiness', 'attr': '10 次全失败', 'value': '28%',
         'aliases': ['10 次', '全失败']},
        {'entity': 'W/O', 'attr': '选项池大小', 'value': '2.0–2.6', 'aliases': ['选项池']},
        {'entity': '微调后', 'attr': '塌陷后选项池大小', 'value': '1.0',
         'aliases': ['塌到接近', '塌到']},
    ]
    table_req = [
        ('tbl_unit_pct', '平均失败率为 18%', '支持', True,
         '表格 0.18 ↔ 正文 18%，量纲归一同值'),
        ('tbl_unit_bad', '平均失败率为 28%', '反对', False,
         '28% 归一为 0.28，对不上 0.18'),
        ('tbl_eq2_1dp', '平均失败率为 0.2', '支持', True,
         'Eq.2：0.18 在 0.2 的 1 位精度 δ=0.05 内'),
        ('tbl_eq2_bad', '平均失败率为 0.28', '反对', False,
         'Eq.2：0.28 与 0.18 差 0.10 ≫ δ=0.005'),
        ('tbl_dec_of_pct', '人工验证的真阳性率为 0.62', '支持', True,
         '表格 62% ↔ 正文 0.62'),
        ('tbl_row_prev_clause_bad', 'GPT-4 表现最好，其失败率只有 12%', '反对', False,
         '行名在上一分句：整句回退到 GPT-4(0.14)，12% 属于 QA ⇒ 否决'),
        ('tbl_row_prev_clause_ok', 'GPT-4 表现最好，其失败率只有 14%', '支持', True,
         '整句回退到 GPT-4(0.14) 命中'),
        ('tbl_same_value', 'Llama3 的失败率是 18%', '支持', True,
         '同值行（全体/Llama3 都是 0.18），按实体归属到 Llama3'),
        ('tbl_same_value_bad', 'Llama3 的失败率为 12%', '反对', False,
         '同值行场景下 0.12 属于 QA，不能因值存在就放行'),
        ('tbl_specific_beats_entity', '选项池从 W/O 的 2.0–2.6 塌到接近 2.0', '反对', False,
         '更具体的属性词（塌到接近=1.0）优先于行名 W/O，2.0 判错配'),
        ('tbl_range', '选项池为 2.0–2.6', '支持', True,
         '范围两端都能整词命中'),
        ('tbl_cn_entity', '人工验证 967 条违规', '支持', True,
         '中文实体行名也能收窄'),
    ]
    tbl_known = [
        ('tbl_transposed', '0.14（GPT-4）', '无关', False,
         '数字在前、实体在括号里：只认左上下文，判不了归属；保守不予认证，不误放'),
    ]
    # 论文 2610.38691 Table 5 六类错源（合成台账，不复用真卡数字）
    ws = [
        {'entity': 'Llama3', 'attr': '平均失败率', 'value': '0.18', 'stat': 'mean',
         'aliases': ['Llama3', '平均失败率', '失败率']},
        {'entity': 'Llama3', 'attr': '失败率标准差', 'value': '0.07', 'stat': 'std',
         'aliases': ['标准差', '波动']},
        {'entity': '微调后', 'attr': '多样性', 'value': '33.0',
         'aliases': ['微调后', '多样性']},
        {'entity': '人类参照', 'attr': '多样性', 'value': '37.9',
         'aliases': ['人类参照', '人类', '多样性']},
        {'entity': 'Llama3', 'attr': '三次种子平均多样性', 'value': '31.5', 'agg': 'avg',
         'aliases': ['三次种子平均', '种子平均', '平均多样性']},
        {'entity': 'Llama3', 'attr': '单次运行多样性', 'value': '31.2', 'agg': 'single',
         'aliases': ['单次运行', '单次']},
        {'entity': 'Llama3', 'attr': 'BoolQ 准确率', 'value': '0.79', 'condition': 'BoolQ',
         'aliases': ['BoolQ', '准确率']},
        {'entity': 'Llama3', 'attr': 'SQuAD 准确率', 'value': '0.82', 'condition': 'SQuAD',
         'aliases': ['SQuAD', '准确率']},
        {'entity': '训练耗时', 'attr': '单卡耗时', 'value': '1.57', 'kind': 'timing',
         'aliases': ['耗时', '计时']},
        {'entity': '训练配置', 'attr': '温度', 'value': '0.7', 'kind': 'config',
         'aliases': ['温度', '超参']},
    ]
    ws_req = [
        ('ws_stat_std', 'Llama3 的平均失败率为 0.07', '反对', False,
         '① 错误统计量：0.07 是标准差，不能当均值'),
        ('ws_arm', '微调后的模型多样性为 37.9', '反对', False,
         '② 错误实验臂：37.9 是人工参照，不是微调模型'),
        ('ws_agg', '三个随机种子的平均多样性为 31.2', '反对', False,
         '③ 错误聚合：31.2 是单次运行，不是三次种子平均'),
        ('ws_cond', 'BoolQ 上的准确率为 0.82', '反对', False,
         '④ 错误条件：0.82 属于 SQuAD，不属于 BoolQ'),
        ('ws_unrelated', 'GPT-4 的失败率为 1.57', '反对', False,
         '⑤ 无关行：1.57 是计时器读数，不是结果指标'),
        ('ws_setting', 'GPT-4 的失败率为 0.7', '反对', False,
         '⑥ 配置当结果：0.7 是温度设置，不是失败率'),
        ('ws_ok_stat', 'Llama3 的平均失败率为 0.18', '支持', True,
         '对照：正确统计量正控'),
        ('ws_ok_cond', 'BoolQ 上的准确率为 0.79', '支持', True,
         '对照：正确条件正控'),
        ('ws_stat_fabricated', 'Llama3 的中位失败率为 0.18', '反对', False,
         '① 错误统计量：台账只有均值行（stat=mean），中位无登记 ⇒ 字段冲突否决'),
    ]
    # 结构化字段（stat/agg/condition/kind）：同实体、同值，靠显式词区分归属
    st = [
        {'entity': 'Ms', 'attr': '平均失败率', 'value': '0.18', 'stat': 'mean',
         'aliases': ['平均失败率', '失败率']},
        {'entity': 'Ms', 'attr': '失败率标准差', 'value': '0.07', 'stat': 'std',
         'aliases': ['标准差']},
        {'entity': 'Ma', 'attr': '单次运行多样性', 'value': '31.2', 'agg': 'single',
         'aliases': ['多样性']},
        {'entity': 'Ma', 'attr': '三次种子平均多样性', 'value': '31.5', 'agg': 'avg',
         'aliases': ['多样性']},
        {'entity': 'Mc', 'attr': 'BoolQ 准确率', 'value': '0.79', 'condition': 'BoolQ',
         'aliases': ['准确率']},
        {'entity': 'Mc', 'attr': 'SQuAD 准确率', 'value': '0.82', 'condition': 'SQuAD',
         'aliases': ['准确率']},
        {'entity': 'Mk', 'attr': '失败率', 'value': '0.66', 'kind': 'result',
         'aliases': ['失败率']},
        {'entity': 'Mk', 'attr': '温度', 'value': '0.66', 'kind': 'config',
         'aliases': ['温度']},
        {'entity': '人类', 'attr': '判 ≥0.8 的占比', 'value': '24.5%',
         'aliases': ['人类', '占比']},
        {'entity': 'e5', 'attr': '原始序一致性 ρ', 'value': '0.813',
         'aliases': ['ρ', 'Spearman']},
    ]
    struct_req = [
        ('st_stat_bad', 'Ms 的中位失败率为 0.18', '反对', False,
         '① 同实体同值：均值行被中位词命中 ⇒ stat 冲突否决'),
        ('st_stat_ok', 'Ms 的平均失败率为 0.18', '支持', True,
         '① 正控：均值词命中均值行'),
        ('st_std_ok', 'Ms 的标准差为 0.07', '支持', True,
         '① 正控：标准差词命中 std 行'),
        ('st_agg_bad', 'Ma 的三次种子的多样性为 31.2', '反对', False,
         '③ 同实体同别名：31.2 是单次运行，用法说三次种子平均 ⇒ agg 冲突否决'),
        ('st_agg_ok', 'Ma 的三次种子的多样性为 31.5', '支持', True,
         '③ 正控：三次种子词命中 avg 行'),
        ('st_cond_bad', 'Mc 的 BoolQ 上的准确率为 0.82', '反对', False,
         '④ 同实体同别名：0.82 属于 SQuAD，用法点名 BoolQ ⇒ condition 冲突否决'),
        ('st_cond_ok', 'Mc 的 BoolQ 上的准确率为 0.79', '支持', True,
         '④ 正控：BoolQ 词命中 BoolQ 行'),
        ('st_kind_bad', 'Mk 的失败率设置为 0.66', '反对', False,
         '⑥ 同实体同值：0.66 是结果，用法说"设置为" ⇒ kind 冲突否决'),
        ('st_kind_ok', 'Mk 的失败率为 0.66', '支持', True,
         '⑥ 正控：无来源词，不触发 kind 判定'),
        ('st_threshold', '人类判 ≥0.8 的只占 24.5%', '支持', False,
         '阈值 0.8 不是报告值：不得由 ρ=0.813 舍入撞上后判归属（held-out M4 暴露）'),
        ('st_rho_ok', 'e5 的 ρ 为 0.813', '支持', True,
         '正控：ρ 精确命中，不受阈值规则影响'),
    ]
    ws_known = []
    known = [
        ('no_clue', '只有大约一成八', '支持', True,
         '整句无实体/属性线索，只能全局按值匹配；同值记录（全体 0.18）仍会混淆'),
    ]
    bad = 0
    print('— REQUIRE —')
    for cid, use, want_v, want_s, note in require:
        r = analyze(use, led)
        good = r['verdict'] == want_v and r['strong'] == want_s
        bad += not good
        print(f'{"PASS" if good else "FAIL"}  {cid:16s} -> {r["verdict"]}/{r["strong"]}  '
              f'(期望 {want_v}/{want_s})  {note}')
    print('— TABLE（表格卡：实体在行列头、属性在列名、正文用百分比）—')
    for cid, use, want_v, want_s, note in table_req:
        r = analyze(use, tbl)
        good = r['verdict'] == want_v and r['strong'] == want_s
        bad += not good
        print(f'{"PASS" if good else "FAIL"}  {cid:22s} -> {r["verdict"]}/{r["strong"]}  '
              f'(期望 {want_v}/{want_s})  {note}')
    print('— WRONG-SOURCE（论文 2610.38691 Table 5 六类错源）—')
    for cid, use, want_v, want_s, note in ws_req:
        r = analyze(use, ws)
        good = r['verdict'] == want_v and r['strong'] == want_s
        bad += not good
        print(f'{"PASS" if good else "FAIL"}  {cid:18s} -> {r["verdict"]}/{r["strong"]}  '
              f'(期望 {want_v}/{want_s})  {note}')
    print('— STRUCT（结构化字段 stat/agg/condition/kind：同实体同值靠显式词区分）—')
    for cid, use, want_v, want_s, note in struct_req:
        r = analyze(use, st)
        good = r['verdict'] == want_v and r['strong'] == want_s
        bad += not good
        print(f'{"PASS" if good else "FAIL"}  {cid:16s} -> {r["verdict"]}/{r["strong"]}  '
              f'(期望 {want_v}/{want_s})  {note}')
    print('— KNOWN（已知边界，仅登记不计失败）—')
    for cid, use, want_v, want_s, note in known:
        r = analyze(use, led)
        same = r['verdict'] == want_v and r['strong'] == want_s
        print(f'{"⚠ 如期" if same else "⚠ 变了"}  {cid:16s} -> {r["verdict"]}/{r["strong"]}  {note}')
    for cid, use, want_v, want_s, note in tbl_known:
        r = analyze(use, tbl)
        same = r['verdict'] == want_v and r['strong'] == want_s
        print(f'{"⚠ 如期" if same else "⚠ 变了"}  {cid:22s} -> {r["verdict"]}/{r["strong"]}  {note}')
    for cid, use, want_v, want_s, note in ws_known:
        r = analyze(use, ws)
        same = r['verdict'] == want_v and r['strong'] == want_s
        print(f'{"⚠ 如期" if same else "⚠ 变了"}  {cid:20s} -> {r["verdict"]}/{r["strong"]}  {note}')
    print(f'\n自检 {"全部通过" if not bad else f"{bad} 条失败"}（KNOWN 组不计）')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--eval', default='', help='评估集 JSON（含 card/cases）')
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--selftest', action='store_true', help='跑中文数词属性归属自检')
    ap.add_argument('--allow-unread', action='store_true',
                    help='诊断用：允许未精读卡的台账跑分（默认直接拒绝）')
    a = ap.parse_args()

    if a.selftest:
        return _selftest()
    if not a.eval:
        ap.error('需要 --eval 或 --selftest')

    d = json.loads((ROOT / a.eval).read_text(encoding='utf-8'))
    rd = readiness_check(ROOT / d['card'])
    if not rd['ready'] and not a.allow_unread:
        print(f'⛔ 卡片未精读（{rd["status"]}：{rd["note"]}）⇒ 拒绝引用；'
              f'确需诊断加 --allow-unread')
        return 2
    doc = load_ledger_doc(ROOT / d['card'])
    ledger = doc.get('records')
    tab = audit_tables(doc.get('tables'))
    if tab['violations'] or tab['missed']:
        print(f"⛔ 台账算术不一致：{len(tab['violations'])} 违反 / "
              f"{len(tab['missed'])} 应拦未拦")
        for r in tab['violations'] + tab['missed']:
            print(f"   - {r['label']}: sum={r.get('sum')} "
                  f"expect={r.get('expect')} tol={r.get('tol')}")
        return 2
    if tab['checked']:
        print(f"算术检查 {tab['checked']} 项通过/已标记"
              f"（跳过 {len(tab['skipped'])}）")
    print(f'台账 {len(ledger or [])} 条  {d["card"]}')
    stat = {}
    for c in d['cases']:
        v, detail = bind(c['use'], ledger)
        good = (v == '支持' if c['truth'] == '可信' else v != '支持')
        stat.setdefault(c['kind'], [0, 0])
        stat[c['kind']][0] += good
        stat[c['kind']][1] += 1
        if a.verbose or c['id'] in ('n04', 't04', 't05', 't06'):
            print(f'  {c["id"]:4s} {c["kind"]:8s} truth={c["truth"]:2s} -> {v} '
                  f'{"OK" if good else "!!"}  {detail[:70]}')
    ok = sum(v[0] for v in stat.values())
    tot = sum(v[1] for v in stat.values())
    print(f'\n绑定口径 {ok}/{tot}')
    for k, (g, n) in sorted(stat.items()):
        print(f'  {k:8s} {g}/{n}')


if __name__ == '__main__':
    sys.exit(main())
