"""用法闸门：动手之前，先确认「别人怎么用」。

为什么需要这道闸
----------------
2026-12-10 复盘（纪律 239/240）：把「用唱歌参考」当成要发明的东西，绕了三天，
实际它是 SVC/RVC 的默认用法。根因不是笨，是**顺序反了**——
把「工具怎么用」当成「研究问题」，先查论文后查社区。
于是用自己编的口径，在一个错误的前提上**自洽地过拟合**。

这道闸只做两件事：
  1. 逼你把「社区基线」写下来（至少 2 个**独立**来源），再动手；
  2. 逼你标出每个指标的出处（社区 / 论文 / 自己发明的），
     自己发明的那些必须在「偏离清单」里有理由。

它不判断你的做法对不对，只保证「你知道别人怎么用」。

子命令
------
    init     --slug <线> [--task tool_usage|research]   创建档案模板
    check    --slug <线>                                 能不能开实验（不过 ⇒ exit 2）
    diff     --slug <线>                                 并排看「我的做法 vs 基线」
    list                                                 有哪些线已经登记
    selftest                                             自检

档案位置：gates/usage/baseline-<slug>.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "gates" / "usage"

# 反问闸门：五项都要答，答不上来就不许开实验。
QUESTIONS = [
    ("q1_how_others_use",
     "别人默认怎么用这个工具/方法？我查了几个独立来源？最主流的那一种是什么？"),
    ("q2_metric_source",
     "我准备用的每个指标，是社区标准、论文定义、还是我自己发明的？"),
    ("q3_why_experiment",
     "如果社区已经有现成结论，我为什么还要做实验？是社区没覆盖，还是我没找到？"),
    ("q4_who_set_criteria",
     "「做成了」的标准是谁定的？会不会是我先设了判据、再去挑能过判据的做法？"),
    ("q5_falsifier",
     "如果我这条路是错的，会看到什么？我现在看到的证据能不能排除它？"),
]

MIN_Q_CHARS = 15          # 归一化后的最少字数
MIN_BASELINE = 2          # 至少几个独立来源


def norm(s: str) -> str:
    return "".join((s or "").split())


def path_of(slug: str) -> Path:
    return DIR / f"baseline-{slug}.json"


def template(slug: str, task: str) -> dict:
    return {
        "slug": slug,
        "task_type": task,
        "_help": {
            "task_type": "tool_usage（工具怎么用）| research（研究问题）。前者对 baseline 要求更严。",
            "community_baseline": "至少 2 条独立来源。level: A=官方文档/README，"
                                  "B=成熟教程/开源实现，C=二手转述（只算 0.5 条）。"
                                  "independent=false 表示自己项目的材料，不计入。",
            "metric_provenance.from": "community | paper | invented",
            "deviations": "自造指标（from=invented）的名字只要出现在 what/why/evidence 任意位置即可，"
                          "或用 metrics / for_metrics 列表显式列出指标名（不要求逐字匹配）。",
        },
        "community_baseline": [
            {"source": "", "url": "", "what_they_do": "", "level": "A", "independent": True},
            {"source": "", "url": "", "what_they_do": "", "level": "B", "independent": True},
        ],
        "my_approach": "",
        "deviations": [
            {"what": "（我的做法与基线不同的地方）", "why": "（为什么这么做）",
             "evidence": "（支撑它的实测或文献）"},
        ],
        "metric_provenance": [
            {"metric": "（指标名）", "from": "community", "detail": "（出处）"},
        ],
        "questions": {k: "" for k, _ in QUESTIONS},
    }


def load(slug: str):
    p = path_of(slug)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def audit(d: dict) -> tuple[list[str], list[str]]:
    """返回 (硬失败, 提醒)。硬失败 ⇒ 不许开实验。"""
    hard, warn = [], []
    task = d.get("task_type", "")
    if task not in ("tool_usage", "research"):
        hard.append(f"task_type 必须是 tool_usage 或 research（当前 {task!r}）")

    # ① 社区基线：独立来源数量
    bl = d.get("community_baseline") or []
    eff = 0.0
    for b in bl:
        if not b.get("independent", True):
            continue
        if not (norm(b.get("what_they_do")) and norm(b.get("source"))):
            continue
        lv = b.get("level", "C")
        eff += {"A": 1.0, "B": 1.0, "C": 0.5}.get(lv, 0.5)
    need = MIN_BASELINE if task == "tool_usage" else 1
    if eff < need - 1e-9:
        hard.append(f"社区基线有效来源 {eff:g} 条 < 要求 {need} 条"
                    f"（C 级只算 0.5；independent=false 不计）")
    if not any(b.get("level") in ("A", "B") and b.get("independent", True) for b in bl):
        warn.append("基线里没有 A/B 级来源（只有二手转述）")

    # ② 我的做法
    if len(norm(d.get("my_approach"))) < 10:
        hard.append("my_approach 没写（少于 10 字）")

    # ③ 反问闸门：五问必须答
    qs = d.get("questions") or {}
    for k, _ in QUESTIONS:
        v = norm(qs.get(k))
        if len(v) < MIN_Q_CHARS:
            hard.append(f"反问 {k} 未答或过短（<{MIN_Q_CHARS} 字）")

    # ④ 自造指标必须进偏离清单（不要求逐字匹配：支持 what/why/evidence 任意位置、
    #    大小写不敏感，或在 deviation 里用 metrics/for_metrics 明确列出指标名）
    inv = [m for m in (d.get("metric_provenance") or []) if m.get("from") == "invented"]
    dev_items = d.get("deviations") or []
    devs = " ".join(norm(x.get("what")) + norm(x.get("why")) + norm(x.get("evidence"))
                    for x in dev_items).lower()
    named = set()
    for x in dev_items:
        for key in ("metric", "metrics", "for_metrics"):
            vals = x.get(key)
            if isinstance(vals, str):
                named.add(norm(vals).lower())
            elif isinstance(vals, list):
                named.update(norm(v).lower() for v in vals if isinstance(v, str))
    for m in inv:
        name = norm(m.get("metric")).lower()
        if name and name not in devs and name not in named:
            hard.append(f"自造指标「{m.get('metric')}」没有在 deviations 里说明理由"
                        f"（写在 what/why 里，或给 deviation 加 metrics 列表）")

    # ⑤ 偏离清单每条要有 why
    for x in (d.get("deviations") or []):
        if norm(x.get("what")) and len(norm(x.get("why"))) < 5:
            hard.append(f"偏离项「{x.get('what')}」缺 why")

    return hard, warn


def cmd_init(a) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    p = path_of(a.slug)
    if p.exists() and not a.force:
        print(f"已存在：{p}（加 --force 覆盖）")
        return 2
    p.write_text(json.dumps(template(a.slug, a.task), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    print(f"→ {p}\n填完后跑：python gates/cli.py usage check --slug {a.slug}")
    return 0


def cmd_check(a) -> int:
    d = load(a.slug)
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug)}\n先跑：python gates/cli.py usage init --slug {a.slug}")
        return 2
    hard, warn = audit(d)
    print(f"线：{d.get('slug')}   类型：{d.get('task_type')}")
    if warn:
        for w in warn:
            print(f"  🟡 {w}")
    if hard:
        print(f"\n⛔ 不许开实验（{len(hard)} 项不过）：")
        for h in hard:
            print(f"  - {h}")
        return 2
    print("✅ 可以开实验：基线够了、五问已答、自造指标都有理由")
    return 0


def cmd_diff(a) -> int:
    d = load(a.slug)
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug)}")
        return 2
    print(f"# {d.get('slug')}（{d.get('task_type')}）\n")
    print("## 社区怎么做")
    for b in d.get("community_baseline") or []:
        tag = "（非独立，不计）" if not b.get("independent", True) else ""
        print(f"  [{b.get('level')}] {b.get('source')} {tag}")
        print(f"       {b.get('what_they_do')}")
    print("\n## 我怎么做")
    print(f"  {d.get('my_approach')}")
    print("\n## 偏离")
    for x in d.get("deviations") or []:
        print(f"  · {x.get('what')}")
        print(f"    理由：{x.get('why')}")
        if x.get("evidence"):
            print(f"    证据：{x.get('evidence')}")
    print("\n## 指标出处")
    for m in d.get("metric_provenance") or []:
        flag = "🔴 自造" if m.get("from") == "invented" else m.get("from")
        print(f"  {m.get('metric'):<28}{flag}")
    return 0


def cmd_list(a) -> int:
    if not DIR.exists():
        print("还没有任何用法基线档案")
        return 0
    fs = sorted(DIR.glob("baseline-*.json"))
    if not fs:
        print("还没有任何用法基线档案")
        return 0
    print(f"{'线':<28}{'类型':<14}{'能否开实验'}")
    for f in fs:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"{f.stem:<28}🔴 解析失败 {e}")
            continue
        hard, _ = audit(d)
        print(f"{d.get('slug', f.stem):<28}{d.get('task_type', '?'):<14}"
              f"{'✅' if not hard else f'⛔ {len(hard)} 项'}")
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

    good = template("t", "tool_usage")
    good["community_baseline"] = [
        {"source": "官方 README", "url": "https://x", "what_they_do":
         "默认拿一段目标音色的干声当参考，直接推理，不做任何后处理前先听一遍", "level": "A"},
        {"source": "某开源项目", "url": "https://y", "what_they_do":
         "参考取 15-30 秒，太短音色不稳，太长会带入无关韵律", "level": "B"},
    ]
    good["my_approach"] = "用唱歌参考，把有声密度调到源 + 4 个百分点，再走三道后处理"
    good["deviations"] = [{"what": "调有声密度", "why": "实测密度是主旋钮", "evidence": "掉音 358/168/153"}]
    good["metric_provenance"] = [
        {"metric": "掉音帧数", "from": "invented", "detail": "自定义"},
        {"metric": "crest", "from": "community", "detail": "常规"},
    ]
    good["questions"] = {k: "这是对这条线的实质回答内容，长度足够通过检查" for k, _ in QUESTIONS}
    # 自造指标必须出现在 deviations 里
    good["deviations"][0]["what"] = "调有声密度（掉音帧数 为自造指标）"
    case("完整档案 → 放行", json.loads(json.dumps(good)), True)

    bad = json.loads(json.dumps(good))
    bad["community_baseline"] = bad["community_baseline"][:1]
    case("只有 1 条独立来源 → 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["community_baseline"][1]["independent"] = False
    case("第二条是自家材料（independent=false）→ 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["questions"]["q3_why_experiment"] = ""
    case("五问少答一个 → 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["questions"]["q4_who_set_criteria"] = "不知道"
    case("反问敷衍（过短）→ 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["deviations"] = []
    case("自造指标没有偏离说明 → 拒", bad, False)

    # 措辞不逐字一致也能放行：指标名写在 evidence 或 metrics 列表里
    fuzzy = json.loads(json.dumps(good))
    fuzzy["deviations"] = [{"what": "调有声密度", "why": "实测密度是主旋钮",
                            "evidence": "掉音帧数 358/168/153"}]
    case("指标名写在 deviation.evidence 里 → 放行", fuzzy, True)

    listed = json.loads(json.dumps(good))
    listed["deviations"] = [{"what": "调有声密度", "why": "实测密度是主旋钮",
                             "metrics": ["掉音帧数"]}]
    case("deviation.metrics 显式列出自造指标 → 放行", listed, True)

    bad = json.loads(json.dumps(good))
    bad["my_approach"] = ""
    case("没写我的做法 → 拒", bad, False)

    bad = json.loads(json.dumps(good))
    bad["community_baseline"][0]["level"] = "C"
    bad["community_baseline"][1]["level"] = "C"
    case("两条都只有 C 级（二手）→ 拒", bad, False)

    # 研究线只要求 1 条
    r = json.loads(json.dumps(good))
    r["task_type"] = "research"
    r["community_baseline"] = r["community_baseline"][:1]
    case("研究线 1 条独立来源 → 放行", r, True)

    print(f"{ok}/{n} 通过")
    return 0 if ok == n else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="用法闸门")
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("init"); p.add_argument("--slug", required=True)
    p.add_argument("--task", default="tool_usage", choices=["tool_usage", "research"])
    p.add_argument("--force", action="store_true")

    p = sp.add_parser("check"); p.add_argument("--slug", required=True)
    p = sp.add_parser("diff"); p.add_argument("--slug", required=True)
    sp.add_parser("list")
    sp.add_parser("selftest")

    a = ap.parse_args()
    return {
        "init": cmd_init, "check": cmd_check, "diff": cmd_diff,
        "list": cmd_list, "selftest": lambda _: _selftest(),
    }[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
