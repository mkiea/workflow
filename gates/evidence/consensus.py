# -*- coding: utf-8 -*-
"""共识判据：把「过不过」升级成「是不是想要的东西」。

为什么要这个（用户 2026-12-02）
------------------------------
现有闸门验的是**存在性**：全文够长、quote 逐字匹配、域名分级 OK ⇒ 通过。
但"通过了"不等于"这就是我们要的结论"——一条断言可以完全成立却毫无信息量，
也可以在一处成立、换条路径就翻。

所以这里不问"有没有证据"，改问**多条独立探针是否收敛到同一个结论**：
    · 全部指向同一结论  → 可信（是想要的东西）
    · 分成几派          → 不稳（断言过强 / 只在特定条件下成立）
    · 样本太少          → 不足（不下结论，也不许当通过）

⚠ 三种材料必须都喂过（否则判据本身没被验证）：
    1. **恒真**   —— 探针永远说"是"（如"这段文本有字符"）⇒ 必须被判"不足/无分辨力"
    2. **无差异** —— 两派各半              ⇒ 必须判"不稳"
    3. **有差异** —— 一致指向 A            ⇒ 必须判"可信"
    恒真材料是专门用来抓"判据太松、什么都能过"的，没有它就等于没验过。

这不是粒子群：粒子的位置在这里没有物理意义。
"群"指的是**一群独立的探针**，算法只做聚合与显著性判断。
把它硬套成 PSO 只会让结果更难复现（详见 2026-12-01 的升调搜索：
同一目标换段就翻，说明当时缺的是目标而不是算法）。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict
from typing import Iterable, Sequence


@dataclass
class Verdict:
    n: int                 # 有效探针数
    yes: int
    no: int
    agreement: float       # 多数派占比 0~1
    verdict: str           # 可信 / 不稳 / 不足
    note: str

    def as_dict(self):
        return asdict(self)


def consensus(votes: Iterable, min_n: int = 3, agree_thr: float = 0.75) -> Verdict:
    """对 K 条独立探针的投票做聚合。

    votes: 可迭代，元素为 (标签,) 或 (标签, 权重)；权重默认 1。
           标签会被转成 str 后比较，避免 True/1 这类混用被当成两派。
    min_n: 少于这个数就不下结论——**"不足"不等于"通过"**。
    agree_thr: 多数派达到这个占比才算收敛。
    """
    tally: dict[str, float] = {}
    n = 0
    for v in votes:
        if isinstance(v, (tuple, list)):
            label = str(v[0])
            w = float(v[1]) if len(v) > 1 else 1.0
        else:
            label, w = str(v), 1.0
        if w <= 0:
            continue
        tally[label] = tally.get(label, 0.0) + w
        n += 1
    if n == 0:
        return Verdict(0, 0, 0, 0.0, '不足', '没有任何探针')
    total = sum(tally.values())
    top_label, top_w = max(tally.items(), key=lambda kv: kv[1])
    agree = top_w / total
    yes = int(round(tally.get(top_label, 0)))
    if n < min_n:
        return Verdict(n, yes, n - yes, agree, '不足',
                       f'只有 {n} 条探针（要求 ≥{min_n}），不下结论')
    if agree >= agree_thr:
        return Verdict(n, yes, n - yes, agree, '可信',
                       f'{n} 条探针里 {agree*100:.0f}% 指向「{top_label}」')
    return Verdict(n, yes, n - yes, agree, '不稳',
                   f'最多的一派只占 {agree*100:.0f}%（{len(tally)} 派），结论不收敛')


def discriminates(probe, pass_case, fail_case) -> tuple[bool, str]:
    """判据有没有分辨力：既要在该过的地方过，也要在该拦的地方拦。

    只验"该过的能过"是半个测试——恒真判据能满分通过这一半。
    """
    try:
        ok_pass = bool(probe(pass_case))
    except Exception as e:                       # noqa: BLE001
        return False, f'正样本抛异常：{type(e).__name__}: {e}'
    try:
        ok_fail = not bool(probe(fail_case))
    except Exception as e:                       # noqa: BLE001
        return False, f'负样本抛异常：{type(e).__name__}: {e}'
    if ok_pass and ok_fail:
        return True, '既放行正样本、又拦住负样本'
    if ok_pass and not ok_fail:
        return False, '负样本也被放行 ⇒ 判据太松（恒真风险）'
    return False, '正样本没通过 ⇒ 判据太紧'


def _selftest() -> int:
    """三种材料：恒真 / 无差异 / 有差异。全过才算这个判据可用。"""
    bad = 0

    def chk(name, cond, extra=''):
        nonlocal bad
        if not cond:
            bad += 1
        print(f'{"PASS" if cond else "FAIL"}  {name}{("  " + extra) if extra else ""}')

    # 1) 有差异：全票一致 ⇒ 可信
    v = consensus(['是'] * 5 + ['否'])
    chk('有差异材料 → 可信', v.verdict == '可信', v.note)
    chk('  一致度 5/6', abs(v.agreement - 5 / 6) < 1e-9, f'{v.agreement:.3f}')

    # 2) 无差异：两派各半 ⇒ 不稳
    v = consensus(['是', '是', '是', '否', '否', '否'])
    chk('无差异材料 → 不稳', v.verdict == '不稳', v.note)

    # 3) 样本太少 ⇒ 不足（且**不能**当成通过）
    v = consensus(['是', '是'])
    chk('只有 2 条 → 不足', v.verdict == '不足', v.note)
    chk('  不足 ≠ 可信', v.verdict != '可信')

    # 4) 恒真判据：永远通过 ⇒ discriminates 必须判它没分辨力
    def always_true(_):
        return True

    ok, why = discriminates(always_true, pass_case='任意', fail_case='任意')
    chk('恒真判据被识别为无分辨力', not ok, why)

    # 5) 永远拒绝 ⇒ 太紧
    ok, why = discriminates(lambda _: False, 'a', 'b')
    chk('恒拒判据被识别为太紧', not ok, why)

    # 6) 有分辨力的判据 ⇒ 通过
    ok, why = discriminates(lambda s: len(str(s)) >= 3, '这是通过的', '短')
    chk('有分辨力的判据被接受', ok, why)

    # 7) 三派分散 ⇒ 不稳（不是"少数服从多数"就完事）
    v = consensus(['A', 'A', 'B', 'B', 'C', 'C'])
    chk('三派均分 → 不稳', v.verdict == '不稳', v.note)

    # 8) 权重生效
    v = consensus([('是', 0.9), ('否', 0.2), ('是', 0.9)])
    chk('权重聚合', v.verdict == '可信' and abs(v.agreement - 1.8 / 2.0) < 1e-9, v.note)

    print(f'\n{"全部通过" if bad == 0 else f"{bad} 项未通过"}')
    return 0 if bad == 0 else 1


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description='共识判据：多条探针投票 → 可信/不稳/不足')
    ap.add_argument('--votes', help='投票 JSON：[["是",1],["否",0.5],...] 或 ["是","否",...]')
    ap.add_argument('--min-n', type=int, default=3)
    ap.add_argument('--agree', type=float, default=0.75)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest or not a.votes:
        return _selftest()
    votes = json.loads(open(a.votes, encoding='utf-8').read()) if a.votes.endswith('.json') \
        else json.loads(a.votes)
    v = consensus(votes, a.min_n, a.agree)
    print(json.dumps(v.as_dict(), ensure_ascii=False, indent=1))
    return 0 if v.verdict == '可信' else 1


if __name__ == '__main__':
    raise SystemExit(main())
