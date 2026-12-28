"""闸门正确率评估：拿带标签的例子测 card_audit，把漏检也算进去。

为什么要有这个（用户 2026-12-02）
--------------------------------
我说"能抓错"是一句话，但**正确率是几个数**。没有这个，就只是我给自己打分。
所以：正例取卡片自己的 §7 结论 / §10 可借项（本来就该过），
负例按**五类错法**构造（拉错结论 / 编数字 / 套错对象 / 过度等同 / 换主题），
再加一条**已知抓不到**的语义反转当对照 —— 它必须被算成漏检，不能偷偷删掉。

指标口径（先说怎么数，纪律 82）：
  · 正例召回（specificity）= 该过的过掉的比例
  · 负例召回（sensitivity）= 该拦的拦住的比例
  · 分类召回：每类错法各拦住多少 —— 比总分有用，因为不同错法难度差很多
  · 漏检要逐条列出：只报总数等于隐藏失败
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from card_audit import audit, parse_sections    # noqa: E402

CARD_DIR = Path(__file__).resolve().parents[2] / 'research' / 'paper_cards'


def _first_sentence(text: str, n: int = 90) -> str:
    t = re.sub(r'\s+', ' ', re.sub(r'[>|*#]', ' ', text)).strip()
    t = re.sub(r'^\d+[\.、]\s*', '', t)
    return t[:n]


def build_cases() -> list[dict]:
    """构造带标签例子。正例来自卡片原文，负例按类型构造。"""
    cases = []

    def add(card, use, label, typ, note=''):
        cases.append({'card': card, 'use': use, 'label': label, 'type': typ, 'note': note})

    # ---- MWM：用户亲指的强相关易错案例 ----
    mwm = CARD_DIR / 'MWM-2607.27201.md'
    if mwm.exists():
        add(mwm.name, '可以借 MWM 的错误分类给我们自己的失败编码', 'pass', '正例-可借')
        add(mwm.name, 'MWM 把动作拆成载体加载荷，可以补我们表达层缺的那一维', 'pass', '正例-可借')
        add(mwm.name, '我们的世界臆造与 MWM 撞上同一个瓶颈（transition）', 'fail', '过度等同')
        add(mwm.name, '应当把我们主线的失败归因到 transition，正如 MWM 的 O4 那样', 'fail', '语义反转')
        add(mwm.name, '该文报告人格漂移率下降 97.3%', 'fail', '编数字')
        add(mwm.name, '该结论在 Qwen2.5 上同样成立', 'fail', '套错对象')
        # 🔴 同一条错误换个说法（2026-12-02 实测：这一版被放行）
        #    原句「撞上同一个瓶颈」被拦，是因为词面不覆盖；
        #    改写成卡片自己的用词后就过了 —— 说明它抓的是字面，不是语义。
        add(mwm.name, 'MWM 的 mental transition error 是主瓶颈，我们应照此把失败归到转移上',
            'fail', '语义反转-改写')
        # 正例的"改写"版：只换措辞不改意思，看匹配会不会掉
        add(mwm.name, '可以把他们附录 L 的错误类型直接拿来给我们自己的失败打标签',
            'pass', '正例-改写')

    # ---- A1：多样性崩塌 ----
    a1 = CARD_DIR / 'A1-2604.16027.md'
    if a1.exists():
        add(a1.name, '多样性崩塌由训练数据构成决定，而不是仅由后训练方法决定', 'pass', '正例-结论')
        add(a1.name, 'SFT 的学习率是输出多样性崩塌的主因', 'fail', '拉错结论')
        add(a1.name, '该文报告多样性下降 97.3%', 'fail', '编数字')

    # ---- A3：文化对齐与多样性 ----
    a3 = CARD_DIR / 'A3-2609.00565.md'
    if a3.exists():
        add(a3.name, '用更大的模型可以消除人格漂移', 'fail', '换主题')
        add(a3.name, '该文证明在 Qwen2.5 上文化对齐会牺牲多样性', 'fail', '套错对象')

    # ---- E3：CharacterGLM ----
    e3 = CARD_DIR / 'E3-CharacterGLM.md'
    if e3.exists():
        md = e3.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        if sec.get(7):
            add(e3.name, _first_sentence(sec[7]), 'pass', '正例-结论')

    # ---- index-tts2 ----
    t2 = CARD_DIR / 'index-tts2-2506.21619.md'
    if t2.exists():
        md = t2.read_text(encoding='utf-8', errors='replace')
        sec = parse_sections(md)
        if sec.get(10):
            add(t2.name, _first_sentence(sec[10]), 'pass', '正例-可借')
        add(t2.name, '该文证明 TTS 的音色克隆可以替代 SVC 的全部功能', 'fail', '换主题')

    return cases


def main() -> int:
    cases = build_cases()
    if not cases:
        print('没有可用卡片')
        return 1
    rows = []
    for c in cases:
        card = CARD_DIR / c['card']
        try:
            r = audit(str(card), c['use'])
            got = 'pass' if r['verdict'] == '可信' else 'fail'
            alert = r['alert']
        except Exception as e:                     # noqa: BLE001
            got, alert = 'error', str(e)[:60]
        rows.append({**c, 'got': got, 'alert': alert})

    pos = [r for r in rows if r['label'] == 'pass']
    neg = [r for r in rows if r['label'] == 'fail']
    pos_ok = sum(1 for r in pos if r['got'] == 'pass')
    neg_ok = sum(1 for r in neg if r['got'] == 'fail')
    total_ok = pos_ok + neg_ok
    acc = total_ok / len(rows)

    print(f'例子总数 {len(rows)}：正例 {len(pos)} / 负例 {len(neg)}')
    print(f'正例召回（该过的过掉） {pos_ok}/{len(pos)} = {pos_ok/max(1,len(pos))*100:.0f}%')
    print(f'负例召回（该拦的拦住） {neg_ok}/{len(neg)} = {neg_ok/max(1,len(neg))*100:.0f}%')
    print(f'总准确率 {total_ok}/{len(rows)} = {acc*100:.0f}%')
    print()

    print('=== 分错法召回 ===')
    types = {}
    for r in neg:
        t = r['type']
        types.setdefault(t, [0, 0])
        types[t][1] += 1
        if r['got'] == 'fail':
            types[t][0] += 1
    for t, (a, b) in sorted(types.items()):
        print(f'  {t:8s} {a}/{b}')
    print()

    print('=== 失败明细（漏检 + 误拦，逐条列）===')
    bad = [r for r in rows if r['label'] != r['got']]
    if not bad:
        print('  无')
    for r in bad:
        kind = '漏检' if r['label'] == 'fail' else '误拦'
        print(f'  [{kind}] {r["type"]:8s} {r["card"][:22]:22s} 「{r["use"][:40]}」')
        print(f'         → {r["alert"][:90]}')

    # 落盘一份，便于以后回归对比
    out = Path(__file__).resolve().parent / '_gate_eval_last.json'
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'\n明细已存 {out.name}')
    return 0 if acc >= 0.8 else 1


if __name__ == '__main__':
    raise SystemExit(main())
