"""过拟合闸门：在你宣称「最优 / 通用 / 有效」之前，先机检一遍是不是在自己调出的数据上自洽。

它查什么（都是可以机检的硬条件，不靠说）
----------------------------------------
1. **调参与评估是否同一批材料**
   在 A 上调 offset、又在 A 上报 offset 的最优值 ⇒ 那不是验证，是自洽。
   这是本闸的主判据（overlap）。

2. **判据是否预注册**
   先看结果再定阈值 ⇒ 阈值可以刚好把结果包进去。这种情况不许用「最优/显著/通用」。

3. **评估样本数**
   只有 1 个样本 ⇒ 可以报「在这个样本上」，不许报「通用/所有」。

4. **有没有负控制 / 恒等对照**
   没有就不是提醒，是警告：你无法区分「我的做法有效」和「换什么都会变」。

5. **最优值跨样本稳不稳**
   多个样本给出不同最优点 ⇒ 该报区间，不该报单点。

设计原则：**它只拦措辞与归属，不判断你的数对不对。**
数对不对要靠证据闸；这道闸管的是「你凭什么说这话」。

子命令
------
    init    --slug <线>            建体检档案
    check   --slug <线>            这一组结论能不能这么说（不过 ⇒ exit 2）
    report  --slug <线>            逐条打出体检表（不拦）
    list
    selftest
档案：gates/overfit/checkup-<slug>.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "gates" / "overfit"

# 只有评估样本 >= 这个数，才允许用「通用/所有/普适」这类词
MIN_SAMPLES_FOR_GENERAL = 3
UNIVERSAL_WORDS = ("通用", "所有", "普适", "任何歌", "任何素材", "均适用", "最优于", "普遍")


def norm(s) -> str:
    return "".join(str(s or "").split())


def path_of(slug: str) -> Path:
    return DIR / f"checkup-{slug}.json"


def template(slug: str) -> dict:
    return {
        "slug": slug,
        "_help": {
            "tuning": "被调过的参数。tuned_on 写样本名（歌名/数据集名）。",
            "evaluation": "要对外说的结论。evaluated_on 写验证时用的样本名。",
            "pre_registration": "判据（阈值/指标/停止条件）是不是在看见结果之前定下来的。",
            "negative_controls": "恒等对照 / 随机对照 / 反事实，kind 自填。",
            "claim_strength": "单样本 | 多能（general）| 最优（best）",
        },
        "tuning": [
            {"param": "（参数名）", "values": ["", ""], "tuned_on": [""], "best": ""}
        ],
        "evaluation": [
            {"claim": "（要说的结论）", "evaluated_on": [""], "metric": "",
             "claim_strength": "单样本"}
        ],
        "pre_registration": {
            "criteria_fixed_before_results": False,
            "evidence": "",
            "threshold_changed_after": False,
        },
        "negative_controls": [
            {"kind": "identity", "detail": "（恒等对照做了什么，结果如何）"}
        ],
        "notes": "",
    }


def load(slug: str):
    p = path_of(slug)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def audit(d: dict) -> tuple[list[str], list[str]]:
    """返回 (硬失败, 警告)。硬失败 ⇒ 不许按当前措辞宣称结论。"""
    hard, warn = [], []

    tune_map = {}          # 样本 -> 在该样本上调过的参数
    for t in d.get("tuning") or []:
        for s in t.get("tuned_on") or []:
            if norm(s):
                tune_map.setdefault(norm(s), []).append(t.get("param") or "?")

    pre = d.get("pre_registration") or {}
    fixed_before = bool(pre.get("criteria_fixed_before_results"))
    changed_after = bool(pre.get("threshold_changed_after"))
    if not norm(pre.get("evidence")):
        warn.append("pre_registration.evidence 空着：凭什么说判据是事先定的？")

    if not d.get("evaluation"):
        hard.append("evaluation 空：没有要检的结论")

    for e in d.get("evaluation") or []:
        claim = e.get("claim") or "?"
        ev = [norm(x) for x in (e.get("evaluated_on") or []) if norm(x)]
        strength = (e.get("claim_strength") or "单样本").strip()

        # ① 主判据：调参与评估重叠
        ov = sorted(set(ev) & set(tune_map))
        if ov:
            params = "、".join(sorted(set(sum((tune_map[s] for s in ov), []))))
            hard.append(
                f"「{claim}」的评估样本 {ov} 正好也在这些参数的调参样本里"
                f"（参数：{params}）⇒ 这是自洽，不是验证。"
                f"至少留一个样本只做评估、不参与调参。")

        # ② 判据预注册
        if changed_after:
            hard.append(f"「{claim}」的判据阈值在看过结果之后改过 ⇒ 不许用「最优/显著/有效」措辞")
        if not fixed_before and strength in ("最优", "best"):
            hard.append(f"「{claim}」声称「最优」但判据不是预注册的 ⇒ 降为「在当前样本上最好」")

        # ③ 评估样本数 vs 措辞
        text = (claim or "") + " " + str(e.get("metric") or "")
        if len(ev) < MIN_SAMPLES_FOR_GENERAL:
            hit = [w for w in UNIVERSAL_WORDS if w in text]
            if hit:
                hard.append(
                    f"「{claim}」只评估了 {len(ev)} 个样本（{ev}），却出现「{hit[0]}」这类词"
                    f"⇒ 要么补到 ≥{MIN_SAMPLES_FOR_GENERAL} 个样本，要么改成「在 {ev} 上」")

    # ④ 负控制
    nc = [x for x in (d.get("negative_controls") or []) if norm(x.get("detail"))]
    if not nc:
        warn.append("没有任何负控制/恒等对照：无法排除「换什么都会变」")
    kinds = {x.get("kind") for x in nc}
    if nc and "identity" not in kinds:
        warn.append("有负控制但没有恒等对照（identity）：不知道操作本身有没有副作用")

    # ⑤ 跨样本最优值稳定性
    for t in d.get("tuning") or []:
        on = [norm(x) for x in (t.get("tuned_on") or []) if norm(x)]
        vals = [norm(v) for v in (t.get("values") or []) if norm(v)]
        if len(on) >= 2 and len(vals) >= 2:
            warn.append(
                f"参数「{t.get('param')}」在 {len(on)} 个样本上调过："
                f"请确认各样本的最优点是否一致；不一致就报区间，不报单点")

    return hard, warn


def cmd_init(a) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    p = path_of(a.slug)
    if p.exists() and not a.force:
        print(f"已存在：{p}（加 --force 覆盖）")
        return 2
    p.write_text(json.dumps(template(a.slug), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {p}\n填完后跑：python gates/cli.py overfit check --slug {a.slug}")
    return 0


def cmd_check(a) -> int:
    d = load(a.slug)
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug)}\n先：python gates/cli.py overfit init --slug {a.slug}")
        return 2
    hard, warn = audit(d)
    print(f"线：{d.get('slug')}")
    for w in warn:
        print(f"  🟡 {w}")
    if hard:
        print(f"\n⛔ 不许按当前措辞宣称（{len(hard)} 项）：")
        for h in hard:
            print(f"  - {h}")
        return 2
    print("✅ 措辞与归属过关：调参/评估不重叠、判据预注册、样本数与措辞相称")
    return 0


def cmd_report(a) -> int:
    d = load(a.slug)
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug)}")
        return 2
    print(f"# {d.get('slug')} 过拟合体检\n")
    print("## 调参")
    for t in d.get("tuning") or []:
        print(f"  {t.get('param')}: 候选 {t.get('values')} → best {t.get('best')}")
        print(f"    在 {t.get('tuned_on')} 上调的")
    print("\n## 结论")
    for e in d.get("evaluation") or []:
        print(f"  「{e.get('claim')}」")
        print(f"    评估于 {e.get('evaluated_on')}｜指标 {e.get('metric')}｜措辞强度 {e.get('claim_strength')}")
    print("\n## 预注册")
    print(f"  判据事先定？{d.get('pre_registration', {}).get('criteria_fixed_before_results')}"
          f"｜事后改阈值？{d.get('pre_registration', {}).get('threshold_changed_after')}")
    print(f"  依据：{d.get('pre_registration', {}).get('evidence')}")
    print("\n## 负控制")
    for x in d.get("negative_controls") or []:
        print(f"  [{x.get('kind')}] {x.get('detail')}")
    hard, warn = audit(d)
    print(f"\n## 体检结论：{'⛔ ' + str(len(hard)) + ' 项硬失败' if hard else '✅ 过关'}"
          f"｜🟡 {len(warn)} 条提醒")
    return 0


def cmd_list(a) -> int:
    if not DIR.exists():
        print("还没有任何过拟合体检档案")
        return 0
    fs = sorted(DIR.glob("checkup-*.json"))
    if not fs:
        print("还没有任何过拟合体检档案")
        return 0
    print(f"{'线':<28}{'能不能这么说'}")
    for f in fs:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"{f.stem:<28}🔴 解析失败 {e}")
            continue
        hard, _ = audit(d)
        print(f"{d.get('slug', f.stem):<28}{'✅' if not hard else f'⛔ {len(hard)} 项'}")
    return 0


def _selftest() -> int:
    ok = n = 0

    def case(name, d, expect_ok):
        nonlocal ok, n
        n += 1
        hard, _ = audit(d)
        good = (not hard) if expect_ok else bool(hard)
        ok += good
        print(f"{'✅' if good else '🔴'} {name}" + ("" if good else f" → {hard[:2]}"))

    good = template("t")
    good["tuning"] = [{"param": "参考密度 offset", "values": ["0.02", "0.04", "0.06"],
                       "tuned_on": ["songA", "songB"], "best": "0.04"}]
    good["evaluation"] = [{"claim": "在 songC 上 offset=0.04 的掉音最低", "evaluated_on": ["songC"],
                           "metric": "掉音帧", "claim_strength": "单样本"}]
    good["pre_registration"] = {"criteria_fixed_before_results": True,
                                "evidence": "判据在调参前写在预注册文件里", "threshold_changed_after": False}
    good["negative_controls"] = [{"kind": "identity", "detail": "切块原序拼回 163 vs 原 153"}]
    case("调参 songA/B、评估 songC + 预注册 + 恒等对照 → 放行",
         json.loads(json.dumps(good)), True)

    bad = json.loads(json.dumps(good))
    bad["evaluation"][0]["evaluated_on"] = ["songA"]
    case("调参与评估同一批材料 → 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["pre_registration"]["threshold_changed_after"] = True
    case("事后改过阈值 → 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["evaluation"][0]["claim_strength"] = "最优"
    bad["pre_registration"]["criteria_fixed_before_results"] = False
    case("未预注册却称「最优」→ 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["evaluation"][0]["claim"] = "这个 offset 对所有歌通用"
    case("只 1 个样本却说「所有」→ 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["negative_controls"] = []
    case("没有负控制 → 只警告不拦", bad, True)

    bad = json.loads(json.dumps(good))
    bad["evaluation"] = []
    case("没有要检的结论 → 拒", bad, False)

    print(f"{ok}/{n} 通过")
    return 0 if ok == n else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="过拟合闸门")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init"); p.add_argument("--slug", required=True); p.add_argument("--force", action="store_true")
    p = sp.add_parser("check"); p.add_argument("--slug", required=True)
    p = sp.add_parser("report"); p.add_argument("--slug", required=True)
    sp.add_parser("list"); sp.add_parser("selftest")
    a = ap.parse_args()
    return {"init": cmd_init, "check": cmd_check, "report": cmd_report,
            "list": cmd_list, "selftest": lambda _: _selftest()}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
