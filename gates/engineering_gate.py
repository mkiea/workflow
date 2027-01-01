# -*- coding: utf-8 -*-
"""工程线闸门：需求 / 接口 / 验证 / 发布 四道清单闸（2026-12-22）。

对应工程线四段：S0 需求与约束 → S1 实现与集成 → S2 测试与验证 → S3 发布与复盘。
四道闸都只查「清单有没有写全、验证命令是不是真跑过且 exit 0」，不判断方案好坏。

验证是「真跑」，不是「真填」：testplan / release 的 check 会把台账里登记的命令
逐条真实执行（相对仓库根，shell 语义），exit / out / ran_at 由脚本回填进台账，
手填的退出码不算数（audit 查 ran_at）。单条命令超时按 --timeout（默认 600s）
中止，记 exit 124。

  spec      需求与约束：问题 / 需求 / 约束（每条标 C0/C1/C2，至少一条 C0）/ 验收判据 / 非目标
  contract  接口契约：接口清单（名称/形状/调用方）/ 兼容与迁移策略
  testplan  验证矩阵：每条验收判据 → 一条命令（check 真跑并回填结果）
  release   发布闸：影响面 / 验证证据（check 真跑）/ 回滚 / 发布后检查 / 复盘；
            --lite 简版 = 变更说明 / 影响面 / 验证证据 / 回滚，不要求发布后
            检查与复盘（engineering-lite 短路径用）；
            可选 verification_from=<testplan slug>：check 自动从验证矩阵 cases
            取命令并回填 verification，不用手抄两遍命令；testplan 真跑后记录
            ran_fp（仓库指纹 + 忽略项 + 命令清单摘要 + 结果摘要），四项都没变时
            直接复用上次结果不重复执行；仓库/忽略项/命令/结果任一变了、缺结果摘要
            或来源缺 ran_at/exit 一律重跑

子命令
------
    init     --slug <线> [--force]    创建模板
    check    --slug <线>              能不能收口（不过 ⇒ exit 2）
    report   --slug <线>              逐条打出体检表（不拦）
    list                              有哪些线已经登记
    selftest                          自检（四种闸全跑）

全局参数：--kind spec|contract|testplan|release（默认 release）
档案位置：gates/engineering/<前缀>-<slug>.json（需求 / 接口 / 验证 / 发布）
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "gates" / "engineering"

MIN_TEXT = 10      # 问题 / 复盘 / 兼容策略的最少字数（归一化后）
MIN_OUT = 5        # 验证输出摘要的最少字数
MIN_STEP = 4       # 回滚步骤 / 需求条目的最少字数
DEFAULT_TIMEOUT = 600   # 单条验证命令超时秒数（超时记 exit 124）

# 约束条目等级标注：每条以 [C0]/[C1]/[C2] 开头（容忍 C0: / 【C0】 / (C0) 等写法）
C_LEVEL_RE = re.compile(r"^[\[【(（]?C([012])(?![0-9])")

KINDS = {
    "spec": {"label": "需求与约束闸", "prefix": "spec"},
    "contract": {"label": "接口契约闸", "prefix": "contract"},
    "testplan": {"label": "验证矩阵闸", "prefix": "testplan"},
    "release": {"label": "发布闸", "prefix": "release"},
}


def norm(s) -> str:
    return "".join(str(s or "").split())


def _clean_list(xs) -> list[str]:
    return [norm(x) for x in (xs or []) if norm(x)]


def path_of(slug: str, kind: str = "release") -> Path:
    return DIR / f"{KINDS[kind]['prefix']}-{slug}.json"


def template(slug: str, kind: str = "release") -> dict:
    if kind == "spec":
        return {
            "slug": slug,
            "_help": {
                "problem": "要解决的问题（≥10 字）。",
                "requirements": "需求条目（每条 ≥4 字）。",
                "constraints": "约束条目：每条以 [C0]/[C1]/[C2] 开头（C0 硬约束不可绕过；"
                               "C1 受控约束；C2 软约束）。至少一条 C0；确无硬约束写「[C0] 无」。",
                "acceptance": "验收判据：可观察、可执行（不写「体验好」）。",
                "non_goals": "非目标：这次明确不做什么（防范围蔓延）。",
            },
            "problem": "",
            "requirements": [""],
            "constraints": [""],
            "acceptance": [""],
            "non_goals": [""],
        }
    if kind == "contract":
        return {
            "slug": slug,
            "_help": {
                "interfaces": "变更/新增的接口：name=名称，shape=签名/路由/字段，"
                              "callers=谁在调。",
                "compat": "breaking=是否破坏兼容；plan=兼容/迁移策略（≥10 字）；"
                          "migration=breaking=true 时必须写迁移步骤。",
            },
            "interfaces": [{"name": "", "shape": "", "callers": [""]}],
            "compat": {"breaking": False, "plan": "", "migration": []},
        }
    if kind == "testplan":
        return {
            "slug": slug,
            "_help": {
                "cases": "每条：criterion=对应哪条验收判据；cmd=要执行的命令"
                         "（相对仓库根，shell 语义）。exit/out/ran_at 由 check "
                         "真跑后回填，手填的退出码不算验证。",
            },
            "cases": [{"criterion": "", "cmd": ""}],
        }
    return {
        "slug": slug,
        "_help": {
            "change_scope": "what=改了什么（模块/接口/配置/数据）；"
                            "affected=受影响的面（调用方/数据/部署）。",
            "verification_from": "可选：填验证矩阵的 slug（如 lite-trial）或 testplan-<slug>；"
                                 "填了之后 check 自动从该矩阵 cases 取 cmd 真跑并回填 verification，"
                                 "不用手抄，verification 会被覆盖。",
            "verification": "cmd=要执行的命令（相对仓库根）；exit/out/ran_at 由 "
                            "check 真跑后回填，手填不算验证；exit 非 0 的条目不通过。"
                            "填了 verification_from 时可留空，由 check 自动同步生成。",
            "rollback": "trigger=什么现象触发回滚；steps=回滚步骤（每步非空）。",
            "post_checks": "发布后要验的检查项（写可观察的现象，不写「看看是否正常」）。",
            "review": "findings=复盘（符合/超出预期）；followups=遗留项或后续动作。发布后回填。",
        },
        "change_scope": {"what": "", "affected": [""]},
        "verification_from": "",
        "verification": [{"cmd": ""}],
        "rollback": {"trigger": "", "steps": [""]},
        "post_checks": [""],
        "review": {"findings": "", "followups": []},
    }


def load(slug: str, kind: str = "release"):
    p = path_of(slug, kind)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def testplan_commands(tp: dict) -> list[dict]:
    """从验证矩阵台账生成 release 的验证条目（只带 criterion + cmd，待 check 真跑回填）。"""
    out = []
    for c in (tp.get("cases") or []):
        if not isinstance(c, dict):
            continue
        cmd = str(c.get("cmd") or "").strip()
        if not cmd:
            continue
        item = {"cmd": cmd}
        crit = str(c.get("criterion") or "").strip()
        if crit:
            item["criterion"] = crit
        # 带上次真跑结果，release 指纹一致时可复用，不重复跑
        for k in ("exit", "out", "ran_at"):
            if k in c:
                item[k] = c[k]
        out.append(item)
    return out


def resolve_testplan_ref(ref: str, root: Path | None = None) -> tuple[Path | None, dict | None]:
    """解析 release 的 verification_from：可填验证矩阵 slug、testplan-<slug> 或 json 路径。

    返回 (期望文件路径, 台账)；找不到或解析失败时台账为 None。
    """
    s = str(ref or "").strip()
    base = Path(root) if root is not None else ROOT
    if not s:
        return None, None
    if s.endswith(".json") or "/" in s or "\\" in s:
        q = Path(s.replace("\\", "/"))
        cand = q if q.is_absolute() else base / q
    else:
        slug = s[len("testplan-"):] if s.startswith("testplan-") else s
        cand = base / "gates" / "engineering" / ("testplan-%s.json" % slug)
    if not cand.exists():
        return cand, None
    try:
        return cand, json.loads(cand.read_text(encoding="utf-8"))
    except Exception:
        return cand, None


def _cmds_sha(cases: list) -> str:
    """验证矩阵命令清单的摘要：命令文本变了就不该复用旧结果。"""
    cmds = [str(c.get("cmd") or "").strip() for c in cases
            if isinstance(c, dict) and str(c.get("cmd") or "").strip()]
    return hashlib.sha256(json.dumps(cmds, ensure_ascii=False).encode("utf-8")).hexdigest()


def _results_sha(cases: list) -> str:
    """验证矩阵结果摘要（cmd / exit / out / ran_at）：台账里结果被手改后复用必须失效。

    只防随手修改与旧版缺字段；防不了有意重算摘要的伪造（与输入指纹同一威胁模型）。
    """
    rows = []
    for c in cases:
        if not isinstance(c, dict):
            continue
        cmd = str(c.get("cmd") or "").strip()
        if not cmd:
            continue
        rows.append([cmd, c.get("exit"), str(c.get("out") or ""), str(c.get("ran_at") or "")])
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()


def _repo_ignore_for(slug: str) -> list[str]:
    """读该线 workbench_config.json 的 repo_fp_ignore，与 flow 记账时的忽略项一致。"""
    try:
        p = ROOT / "workbench" / str(slug) / "workbench_config.json"
        if not p.is_file():
            return []
        raw = json.loads(p.read_text(encoding="utf-8")).get("repo_fp_ignore")
        if not raw:
            return []
        import flow as _flow
        return list(_flow._norm_ignore(raw))
    except Exception:
        return []


def _cur_repo_fp(root: Path | None = None, ignore=None) -> str | None:
    try:
        import flow as _flow
        return _flow.repo_fp(root, ignore)
    except Exception:
        return None


def _reuse_release_verification(tp: dict, entries: list | None,
                                repo_cur: str | None = None, ignore=None) -> bool:
    """release 复用验证矩阵已真跑的结果；返回是否复用。

    复用条件（全部满足）：验证矩阵每条 cases 都有 ran_at 与非布尔整数 exit；
    验证矩阵带 ran_fp（testplan check 真跑后写入的仓库内容指纹 + 忽略项 + 命令清单
    摘要 + 结果摘要 results_sha），当前忽略项、仓库指纹、命令清单与结果摘要都未变；
    release.verification 与 matrix 命令逐条一致。否则返回 False，由调用方老实重跑
    （结果摘要对不上 = 台账结果被手改或旧版缺字段，宁可重跑）。
    """
    cases = [c for c in (tp.get("cases") or []) if isinstance(c, dict)
             and str(c.get("cmd") or "").strip()]
    if not cases or not entries or len(entries) != len(cases):
        return False
    ran_fp = tp.get("ran_fp") or {}
    if not ran_fp.get("repo"):
        return False
    try:
        import flow as _flow
        cur_ig = list(_flow._norm_ignore(ignore))
    except Exception:
        cur_ig = sorted({str(x).replace("\\", "/").strip() for x in (ignore or []) if str(x).strip()})
    if list(ran_fp.get("repo_ignore") or []) != cur_ig:
        return False
    cur = repo_cur if repo_cur is not None else _cur_repo_fp(ignore=cur_ig)
    if cur is None or cur != ran_fp["repo"]:
        return False
    if ran_fp.get("cmds_sha") != _cmds_sha(cases):
        return False
    if ran_fp.get("results_sha") != _results_sha(cases):
        return False
    for v, c in zip(entries, cases):
        if not isinstance(v, dict):
            return False
        if str(v.get("cmd") or "").strip() != str(c.get("cmd") or "").strip():
            return False
        if not str(c.get("ran_at") or "").strip():
            return False
        if isinstance(c.get("exit"), bool) or not isinstance(c.get("exit"), int):
            return False
    for v, c in zip(entries, cases):
        for k in ("criterion", "exit", "out", "ran_at"):
            if k in c:
                v[k] = c[k]
    return True


def run_entries(entries, timeout: int = DEFAULT_TIMEOUT) -> int:
    """把台账里登记的命令逐条真跑一遍，exit/out/ran_at 回填进条目。

    相对仓库根、shell 语义执行；单条超时按 --timeout 中止，记 exit 124。
    命令为空的条目跳过（audit 会拦）。返回实际执行的条数。
    """
    ran = 0
    for i, c in enumerate(entries or [], 1):
        if not isinstance(c, dict):
            continue
        cmd = str(c.get("cmd") or "").strip()
        if not cmd:
            continue
        print(f"  ▶ [{i}] {cmd}")
        try:
            r = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=max(1, int(timeout)))
            code, out = int(r.returncode), (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            code, out = 124, f"超时（>{timeout}s）被中止"
        c["exit"] = code
        c["out"] = (out.strip() or "（无输出）")[-600:]
        c["ran_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ran += 1
        print(f"    ↳ exit {code}")
    return ran


def _audit_spec(d: dict) -> tuple[list[str], list[str]]:
    hard, warn = [], []
    if len(norm(d.get("problem"))) < MIN_TEXT:
        hard.append(f"problem 没写清要解决什么（<{MIN_TEXT} 字）")
    reqs = _clean_list(d.get("requirements"))
    if not reqs:
        hard.append("requirements 空：没列需求")
    elif any(len(x) < MIN_STEP for x in reqs):
        hard.append(f"requirements 有条目过短（<{MIN_STEP} 字）")
    cons = _clean_list(d.get("constraints"))
    if not cons:
        hard.append("constraints 空：没写约束（每条以 [C0]/[C1]/[C2] 开头，至少一条 C0）")
    else:
        levels, bad_tag, empty_text = [], [], []
        for x in cons:
            m = C_LEVEL_RE.match(x.upper())
            if not m:
                bad_tag.append(x)
                continue
            levels.append(m.group(1))
            if not x[m.end():].strip(":：-—[]【】()（） "):
                empty_text.append(x)
        if bad_tag:
            hard.append("constraints 有条目没标等级（每条以 [C0]/[C1]/[C2] 开头）：%s"
                        % "；".join(y[:20] for y in bad_tag[:3]))
        if empty_text:
            hard.append("constraints 有条目只写了等级没写内容：%s"
                        % "；".join(y[:20] for y in empty_text[:3]))
        if "0" not in levels:
            hard.append("constraints 缺 C0 硬约束：至少写一条 [C0]；确无硬约束写「[C0] 无」")
    if not _clean_list(d.get("acceptance")):
        hard.append("acceptance 空：没写验收判据（可观察、可执行）")
    if not _clean_list(d.get("non_goals")):
        hard.append("non_goals 空：没写非目标（防范围蔓延）")
    return hard, warn


def _audit_contract(d: dict) -> tuple[list[str], list[str]]:
    hard, warn = [], []
    ifs = d.get("interfaces") or []
    if not ifs:
        hard.append("interfaces 空：没有列出变更/新增的接口")
    for i, it in enumerate(ifs, 1):
        if not isinstance(it, dict):
            hard.append(f"interfaces[{i}] 不是对象")
            continue
        if len(norm(it.get("name"))) < 2:
            hard.append(f"interfaces[{i}] 缺 name（接口名）")
        if len(norm(it.get("shape"))) < 3:
            hard.append(f"interfaces[{i}] 缺 shape（签名/路由/字段）")
        if not _clean_list(it.get("callers")):
            hard.append(f"interfaces[{i}] 缺 callers（谁在调）")
    compat = d.get("compat") or {}
    if len(norm(compat.get("plan"))) < MIN_TEXT:
        hard.append(f"compat.plan 空或过短（<{MIN_TEXT} 字）：没写兼容/迁移策略")
    if compat.get("breaking") is True and not _clean_list(compat.get("migration")):
        hard.append("compat.breaking=true 但没有 migration 步骤")
    return hard, warn


def _audit_testplan(d: dict) -> tuple[list[str], list[str]]:
    hard, warn = [], []
    cs = d.get("cases") or []
    if not cs:
        hard.append("cases 空：没有验证条目")
    for i, c in enumerate(cs, 1):
        if not isinstance(c, dict):
            hard.append(f"cases[{i}] 不是对象")
            continue
        if len(norm(c.get("criterion"))) < 3:
            hard.append(f"cases[{i}] 缺 criterion（对应哪条验收判据）")
        if not norm(c.get("cmd")):
            hard.append(f"cases[{i}] 缺 cmd（要执行的命令）")
        if not str(c.get("ran_at") or "").strip():
            hard.append(f"cases[{i}] 缺 ran_at：命令不是脚本真跑的；"
                        f"执行 testplan check --slug {d.get('slug', '')}，"
                        f"exit/out 由脚本回填，手填不算")
        ex = c.get("exit")
        if isinstance(ex, bool) or not isinstance(ex, int):
            hard.append(f"cases[{i}] exit 必须是整数（命令的真实退出码）")
        elif ex != 0:
            hard.append(f"cases[{i}] exit {ex}：验证没过不算验证（先修再发布）")
        if len(norm(c.get("out"))) < MIN_OUT:
            hard.append(f"cases[{i}] out 过短：写真实输出摘要，不许只写「已通过」")
    if len(cs) == 1:
        warn.append("验证条目只有 1 条：单点验证，确认覆盖了几条验收判据")
    return hard, warn


def _audit_release(d: dict, lite: bool = False) -> tuple[list[str], list[str]]:
    hard, warn = [], []

    # ① 变更影响面
    cs = d.get("change_scope") or {}
    if len(norm(cs.get("what"))) < MIN_TEXT:
        hard.append(f"change_scope.what 没写清改了什么（<{MIN_TEXT} 字）")
    if not _clean_list(cs.get("affected")):
        hard.append("change_scope.affected 空：没列受影响的面（调用方/数据/部署）")

    # ② 验证证据
    vs = d.get("verification") or []
    if not vs:
        tip = ("（已填 verification_from，先跑 release check 同步验证矩阵并真跑）"
               if str(d.get("verification_from") or "").strip() else "")
        hard.append("verification 空：没有验证证据" + tip)
    for i, v in enumerate(vs, 1):
        if not isinstance(v, dict):
            hard.append(f"verification[{i}] 不是对象")
            continue
        if not norm(v.get("cmd")):
            hard.append(f"verification[{i}] 缺 cmd（要执行的命令）")
        if not str(v.get("ran_at") or "").strip():
            hard.append(f"verification[{i}] 缺 ran_at：命令不是脚本真跑的；"
                        f"执行 release check --slug {d.get('slug', '')}，"
                        f"exit/out 由脚本回填，手填不算")
        ex = v.get("exit")
        if isinstance(ex, bool) or not isinstance(ex, int):
            hard.append(f"verification[{i}] exit 必须是整数（命令的真实退出码）")
        elif ex != 0:
            hard.append(f"verification[{i}] exit {ex}：验证没过不算验证（先修再发布）")
        if len(norm(v.get("out"))) < MIN_OUT:
            hard.append(f"verification[{i}] out 过短：写真实输出摘要，不许只写「已通过」")
    if len(vs) == 1:
        warn.append("验证证据只有 1 条：单点验证，确认够不够覆盖影响面")

    # ③ 回滚方案
    rb = d.get("rollback") or {}
    if len(norm(rb.get("trigger"))) < MIN_OUT:
        hard.append("rollback.trigger 空或过短：没写什么现象触发回滚")
    steps = _clean_list(rb.get("steps"))
    if not steps:
        hard.append("rollback.steps 空：没有回滚步骤")
    elif any(len(s) < MIN_STEP for s in steps):
        hard.append(f"rollback.steps 有步骤过短（<{MIN_STEP} 字）")

    # ④ 发布后检查项 / ⑤ 复盘：lite 简版不要求（engineering-lite 短路径）
    if lite:
        warn.append("lite 简版：不要求发布后检查与复盘（post_checks / review 可留空）；"
                    "正式发布请去掉 --lite 重跑并补齐")
    else:
        if not _clean_list(d.get("post_checks")):
            hard.append("post_checks 空：没写发布后要验什么")

        # ⑤ 复盘
        rv = d.get("review") or {}
        if len(norm(rv.get("findings"))) < MIN_TEXT:
            hard.append(f"review.findings 空或过短（<{MIN_TEXT} 字）：S3「发布与复盘」还没复盘")

    return hard, warn


_AUDIT = {
    "spec": _audit_spec,
    "contract": _audit_contract,
    "testplan": _audit_testplan,
    "release": _audit_release,
}


def audit(d: dict, kind: str = "release",
          lite: bool = False) -> tuple[list[str], list[str]]:
    """返回 (硬失败, 提醒)。硬失败 ⇒ 不许宣称该段已收口；lite 只对 release 生效。"""
    if kind == "release":
        return _audit_release(d, lite)
    return _AUDIT[kind](d)


def cmd_init(a) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    p = path_of(a.slug, a.kind)
    if p.exists() and not a.force:
        print(f"已存在：{p}（加 --force 覆盖）")
        return 2
    p.write_text(json.dumps(template(a.slug, a.kind), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    print(f"→ {p}\n填完后跑：python gates/cli.py {a.kind} check --slug {a.slug}")
    return 0


def cmd_check(a) -> int:
    d = load(a.slug, a.kind)
    label = KINDS[a.kind]["label"]
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug, a.kind)}\n"
              f"先跑：python gates/cli.py {a.kind} init --slug {a.slug}")
        return 2
    dirty = False
    if a.kind in ("testplan", "release"):
        src_ref = str(d.get("verification_from") or "").strip() if a.kind == "release" else ""
        if src_ref:
            tp_path, tp = resolve_testplan_ref(src_ref)
            if tp is None:
                print("🔴 release.verification_from 指向的验证矩阵不存在或解析失败：%s\n"
                      "   期望文件：%s" % (src_ref, tp_path or "（无法解析）"))
                return 2
            gen = testplan_commands(tp)
            if not gen:
                print("🔴 verification_from=%s 的验证矩阵没有可用命令（cases[].cmd 为空）：%s"
                      % (src_ref, tp_path))
                return 2
            d["verification"] = gen
            dirty = True
            print("  ↻ verification_from=%s：从 %s 同步 %d 条命令" % (src_ref, tp_path, len(gen)))
        # 真跑台账里的命令并回填 exit/out/ran_at；有执行就落盘台账。
        # release 设了 verification_from 时：验证矩阵有 ran_fp 且仓库指纹、命令清单
        # 都没变 → 复用验证矩阵结果，不整批重跑；否则老实重跑（过期仍是底线）。
        entries = d.get("cases" if a.kind == "testplan" else "verification")
        line_ig = _repo_ignore_for(a.slug)
        if a.kind == "release" and src_ref:
            if _reuse_release_verification(tp, entries, ignore=line_ig):
                dirty = True
                print("  ♻ verification_from=%s：验证矩阵结果未过期，复用 %d 条（不重复执行）"
                      % (src_ref, len(entries)))
            elif run_entries(entries, a.timeout):
                dirty = True
        elif run_entries(entries, a.timeout):
            dirty = True
        if a.kind == "testplan" and dirty:
            cases = [c for c in (d.get("cases") or []) if isinstance(c, dict)
                     and str(c.get("cmd") or "").strip()]
            if cases and all(str(c.get("ran_at") or "").strip()
                             and not isinstance(c.get("exit"), bool)
                             and isinstance(c.get("exit"), int) for c in cases):
                d["ran_fp"] = {"repo": _cur_repo_fp(ignore=line_ig),
                               "repo_ignore": line_ig,
                               "cmds_sha": _cmds_sha(cases),
                               "results_sha": _results_sha(cases)}
        if dirty:
            path_of(a.slug, a.kind).write_text(
                json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    hard, warn = audit(d, a.kind, lite=a.lite)
    print(f"{label} ｜ 线：{d.get('slug', a.slug)}")
    for w in warn:
        print(f"  🟡 {w}")
    if hard:
        print(f"\n⛔ 不许宣称已收口（{len(hard)} 项不过）：")
        for h in hard:
            print(f"  - {h}")
        return 2
    tail = "，命令由脚本真实执行且全部 exit 0" if a.kind in ("testplan", "release") else ""
    print(f"✅ {label}通过：清单字段都填了{tail}")
    return 0


def _report_spec(d: dict) -> None:
    print("## 需求与约束")
    print(f"  问题：{d.get('problem') or '（空）'}")
    for key, title in (("requirements", "需求"), ("constraints", "约束"),
                       ("acceptance", "验收判据"), ("non_goals", "非目标")):
        print(f"  {title}：")
        for s in d.get(key) or []:
            print(f"    · {s or '（空）'}")


def _report_contract(d: dict) -> None:
    print("## 接口契约")
    for i, it in enumerate(d.get("interfaces") or [], 1):
        print(f"  [{i}] {it.get('name') or '（缺名称）'} ｜ {it.get('shape') or '（缺形状）'}")
        print("      调用方：" + ("；".join(_clean_list(it.get("callers"))) or "（空）"))
    compat = d.get("compat") or {}
    print(f"  破坏兼容：{'是' if compat.get('breaking') else '否'}")
    print(f"  兼容策略：{compat.get('plan') or '（空）'}")
    for s in compat.get("migration") or []:
        print(f"  迁移：{s}")


def _report_testplan(d: dict) -> None:
    print("## 验证矩阵")
    for i, c in enumerate(d.get("cases") or [], 1):
        print(f"  [{i}] 判据：{c.get('criterion') or '（空）'}")
        print(f"      exit {c.get('exit')}  {c.get('cmd') or '（缺命令）'}")
        print(f"      {c.get('out') or '（缺输出摘要）'}")


def _report_release(d: dict) -> None:
    cs = d.get("change_scope") or {}
    rb = d.get("rollback") or {}
    rv = d.get("review") or {}
    print("## 变更影响面")
    print(f"  改了什么：{cs.get('what') or '（空）'}")
    print("  受影响：" + ("；".join(_clean_list(cs.get("affected"))) or "（空）"))
    print("\n## 验证证据")
    src = str(d.get("verification_from") or "").strip()
    if src:
        print(f"  验证来源：verification_from = {src}")
    for i, v in enumerate(d.get("verification") or [], 1):
        print(f"  [{i}] exit {v.get('exit')}  {v.get('cmd') or '（缺命令）'}")
        print(f"      {v.get('out') or '（缺输出摘要）'}")
    print("\n## 回滚")
    print(f"  触发：{rb.get('trigger') or '（空）'}")
    for i, s in enumerate(rb.get("steps") or [], 1):
        print(f"  {i}. {s or '（空）'}")
    print("\n## 发布后检查")
    for s in d.get("post_checks") or []:
        print(f"  · {s or '（空）'}")
    print("\n## 复盘")
    print(f"  发现：{rv.get('findings') or '（空）'}")
    for s in rv.get("followups") or []:
        print(f"  后续：{s}")


_REPORT = {
    "spec": _report_spec,
    "contract": _report_contract,
    "testplan": _report_testplan,
    "release": _report_release,
}


def cmd_report(a) -> int:
    d = load(a.slug, a.kind)
    if d is None:
        print(f"🔴 没有档案：{path_of(a.slug, a.kind)}")
        return 2
    hard, warn = audit(d, a.kind)
    print(f"# {KINDS[a.kind]['label']} · {d.get('slug', a.slug)}\n")
    _REPORT[a.kind](d)
    print("")
    print("硬失败：%d 项 ｜ 提醒：%d 项" % (len(hard), len(warn)))
    for h in hard:
        print(f"  ⛔ {h}")
    for w in warn:
        print(f"  🟡 {w}")
    return 0


def cmd_list(a) -> int:
    prefix = KINDS[a.kind]["prefix"]
    if not DIR.exists():
        print(f"还没有任何{KINDS[a.kind]['label']}档案")
        return 0
    fs = sorted(DIR.glob(f"{prefix}-*.json"))
    if not fs:
        print(f"还没有任何{KINDS[a.kind]['label']}档案")
        return 0
    print(f"{'线':<28}{'能否收口'}")
    for f in fs:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"{f.stem:<28}🔴 解析失败 {e}")
            continue
        hard, _ = audit(d, a.kind)
        print(f"{d.get('slug', f.stem):<28}{'✅' if not hard else f'⛔ {len(hard)} 项'}")
    return 0


def _selftest() -> int:
    ok = n = 0

    def case(name, d, kind, expect_ok, lite=False):
        nonlocal ok, n
        n += 1
        hard, _ = audit(d, kind, lite=lite)
        good = (not hard) if expect_ok else bool(hard)
        ok += good
        print(f"{'✅' if good else '🔴'} {name}" + ("" if good else f" → {hard[:2]}"))

    def good_of(kind: str) -> dict:
        d = template("t", kind)
        if kind == "spec":
            d.update({
                "problem": "工程线缺少阶段门槛，工作流只覆盖研究线",
                "requirements": ["S0 有需求与约束清单", "S1 有接口契约清单"],
                "constraints": ["[C0] 不得伪造验证输出",
                                "[C1] 沿用 Python 标准库，改动需说明理由与验证"],
                "acceptance": ["flow status 显示工程线各段必过闸", "release check exit 0"],
                "non_goals": ["不自动判断方案好坏"],
            })
        elif kind == "contract":
            d["interfaces"] = [{
                "name": "flow.gates_for",
                "shape": "gates_for(cfg, line) -> list[dict]",
                "callers": ["flow.py 的 run/advance"],
            }]
            d["compat"] = {
                "breaking": False,
                "plan": "只增字段不改签名，旧调用方无需改动",
                "migration": [],
            }
        elif kind == "testplan":
            d["cases"] = [{
                "criterion": "工程线四道闸自检全绿",
                "cmd": "python gates/engineering_gate.py selftest",
                "exit": 0,
                "out": "29/29 通过",
                "ran_at": "2026-12-27 12:00:00",
            }]
        else:
            d["change_scope"] = {
                "what": "改了 flow 的 profile 分派与末段门槛默认值",
                "affected": ["flow.py 的 advance 分支", "workbench_config.json 模板"],
            }
            d["verification"] = [{
                "cmd": "python gates/flow.py --selftest", "exit": 0,
                "out": "自检 43/43 通过",
                "ran_at": "2026-12-27 12:00:00",
            }]
            d["rollback"] = {"trigger": "advance 放行行为与旧版不一致",
                             "steps": ["git checkout 上一个提交的 flow.py", "重跑 selftest"]}
            d["post_checks"] = ["flow status 显示 profile 行"]
            d["review"] = {"findings": "profile 拆分后研究线行为与拆分前一致，无回归",
                           "followups": []}
        return d

    # ---- spec
    print("-- spec（需求与约束） --")
    case("完整需求清单 → 放行", good_of("spec"), "spec", True)
    bad = good_of("spec"); bad["problem"] = ""
    case("问题没写 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["requirements"] = []
    case("没有需求条目 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["constraints"] = []
    case("没写约束 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["constraints"] = ["不新增研究专属闸"]
    case("约束没标等级 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["constraints"] = ["[C1] 沿用 Python 标准库", "[C2] 台账暂存 JSON"]
    case("没有 C0 硬约束 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["constraints"] = ["[C0] "]
    case("只写等级没写内容 → 拒", bad, "spec", False)
    d_none = good_of("spec"); d_none["constraints"] = ["[C0] 无", "[C2] 台账暂存 JSON"]
    case("显式 [C0] 无 → 放行", d_none, "spec", True)
    bad = good_of("spec"); bad["acceptance"] = []
    case("没写验收判据 → 拒", bad, "spec", False)
    bad = good_of("spec"); bad["non_goals"] = []
    case("没写非目标 → 拒", bad, "spec", False)

    # ---- contract
    print("-- contract（接口契约） --")
    case("完整接口清单 → 放行", good_of("contract"), "contract", True)
    bad = good_of("contract"); bad["interfaces"] = []
    case("没有接口条目 → 拒", bad, "contract", False)
    bad = good_of("contract"); bad["interfaces"][0]["shape"] = ""
    case("接口缺形状（签名/路由）→ 拒", bad, "contract", False)
    bad = good_of("contract"); bad["interfaces"][0]["callers"] = []
    case("接口缺调用方 → 拒", bad, "contract", False)
    bad = good_of("contract"); bad["compat"]["plan"] = ""
    case("没写兼容策略 → 拒", bad, "contract", False)
    bad = good_of("contract"); bad["compat"]["breaking"] = True
    case("破坏兼容但无迁移步骤 → 拒", bad, "contract", False)

    # ---- testplan
    print("-- testplan（验证矩阵） --")
    case("完整验证条目 → 放行", good_of("testplan"), "testplan", True)
    bad = good_of("testplan"); bad["cases"] = []
    case("没有验证条目 → 拒", bad, "testplan", False)
    bad = good_of("testplan"); bad["cases"][0]["criterion"] = ""
    case("验证条目没对应判据 → 拒", bad, "testplan", False)
    bad = good_of("testplan"); bad["cases"][0]["exit"] = 1
    case("验证 exit 非 0 → 拒", bad, "testplan", False)
    bad = good_of("testplan"); del bad["cases"][0]["ran_at"]
    case("缺 ran_at（不是脚本真跑）→ 拒", bad, "testplan", False)
    bad = good_of("testplan"); bad["cases"][0]["out"] = "已通过"
    case("输出只写「已通过」→ 拒", bad, "testplan", False)
    hard, warn = audit(good_of("testplan"), "testplan")
    n += 1
    ok += bool(warn)
    print(f"{'✅' if warn else '🔴'} 单条验证触发提醒")

    # ---- release
    print("-- release（发布闸） --")
    case("完整发布清单 → 放行", good_of("release"), "release", True)
    bad = good_of("release"); bad["change_scope"]["what"] = ""
    case("影响面没写 → 拒", bad, "release", False)
    bad = good_of("release"); bad["change_scope"]["affected"] = []
    case("受影响面没列 → 拒", bad, "release", False)
    bad = good_of("release"); bad["verification"][0]["exit"] = 1
    case("验证 exit 非 0 → 拒", bad, "release", False)
    bad = good_of("release"); del bad["verification"][0]["ran_at"]
    case("发布证据缺 ran_at（不是脚本真跑）→ 拒", bad, "release", False)
    bad = good_of("release"); bad["verification"][0]["out"] = "已通过"
    case("输出只写「已通过」→ 拒", bad, "release", False)
    bad = good_of("release"); bad["verification"] = []
    case("没有验证证据 → 拒", bad, "release", False)
    bad = good_of("release"); bad["rollback"]["steps"] = []
    case("没有回滚步骤 → 拒", bad, "release", False)
    bad = good_of("release"); bad["rollback"]["trigger"] = ""
    case("没写回滚触发条件 → 拒", bad, "release", False)
    bad = good_of("release"); bad["post_checks"] = []
    case("没有发布后检查项 → 拒", bad, "release", False)
    bad = good_of("release"); bad["review"]["findings"] = ""
    case("复盘空着 → 拒", bad, "release", False)
    lite_d = good_of("release")
    lite_d["post_checks"] = []
    lite_d["review"] = {"findings": "", "followups": []}
    case("lite 简版（无发布后检查/复盘）→ 放行", lite_d, "release", True, lite=True)
    case("同一份数据按完整发布闸 → 拒", lite_d, "release", False)
    hard, warn = audit(good_of("release"), "release")
    n += 1
    ok += bool(warn)
    print(f"{'✅' if warn else '🔴'} 单条验证触发提醒")

    # ---- verification_from：release 复用验证矩阵命令（不手抄）
    print("-- verification_from（release 复用验证矩阵） --")
    tp_good = good_of("testplan")
    gen = testplan_commands(tp_good)
    # 生成条目带 criterion+cmd，并继承上次真跑结果（供指纹一致时复用）
    c1 = (len(gen) == 1 and gen[0].get("cmd") == tp_good["cases"][0]["cmd"]
          and gen[0].get("criterion")
          and gen[0].get("ran_at") == tp_good["cases"][0]["ran_at"]
          and gen[0].get("exit") == 0)
    n += 1
    ok += c1
    print(f"{'✅' if c1 else '🔴'} 从验证矩阵 cases 生成 release 验证条目（criterion+cmd+上次真跑结果）")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        dd = Path(td) / "gates" / "engineering"
        dd.mkdir(parents=True)
        (dd / "testplan-demo.json").write_text(json.dumps(tp_good, ensure_ascii=False),
                                               encoding="utf-8")
        _, d1 = resolve_testplan_ref("demo", Path(td))
        _, d2 = resolve_testplan_ref("testplan-demo", Path(td))
        _, d3 = resolve_testplan_ref("gates/engineering/testplan-demo.json", Path(td))
        p4, d4 = resolve_testplan_ref("missing", Path(td))
        c2 = (d1 is not None and d2 is not None and d3 is not None
              and d4 is None and p4.name == "testplan-missing.json")
    n += 1
    ok += c2
    print(f"{'✅' if c2 else '🔴'} verification_from 支持 slug / testplan-<slug> / 路径，缺文件可识别")
    d_ref = good_of("release")
    d_ref["verification"] = []
    d_ref["verification_from"] = "demo"
    hard_ref, _ = audit(d_ref, "release")
    c3 = bool(hard_ref) and any("verification_from" in h for h in hard_ref)
    n += 1
    ok += c3
    print(f"{'✅' if c3 else '🔴'} 只填 verification_from 未跑 check（verification 空）→ 拒并提示")

    # 复用逻辑：指纹一致才复用；指纹变了/缺 ran_fp/命令改了 → 不复用（老实重跑）
    tp_r = good_of("testplan")
    tp_r["cases"][0]["cmd"] = "echo x"
    tp_r["cases"][0]["exit"] = 0
    tp_r["cases"][0]["out"] = "x"
    tp_r["cases"][0]["ran_at"] = "2026-12-28 12:00:00"
    tp_r["ran_fp"] = {"repo": "abc123", "repo_ignore": [],
                      "cmds_sha": _cmds_sha(tp_r["cases"]),
                      "results_sha": _results_sha(tp_r["cases"])}
    rel_r = good_of("release")
    rel_r["verification"] = tp_r["cases"] and [{"cmd": "echo x", "criterion": "工程线四道闸自检全绿"}]
    c4 = _reuse_release_verification(tp_r, rel_r["verification"], repo_cur="abc123")
    n += 1
    ok += c4
    print(f"{'✅' if c4 else '🔴'} 指纹与命令清单一致 → 复用验证矩阵结果（不重跑）")
    c5 = _reuse_release_verification(tp_r, rel_r["verification"], repo_cur="changed")
    n += 1
    ok += (not c5)
    print(f"{'✅' if not c5 else '🔴'} 指纹变了 → 不复用（老实重跑）")
    tp_nf = good_of("testplan")
    c6 = _reuse_release_verification(tp_nf, rel_r["verification"], repo_cur="abc123")
    n += 1
    ok += (not c6)
    print(f"{'✅' if not c6 else '🔴'} 验证矩阵无 ran_fp（手填/旧版）→ 不复用")
    rel_bad = good_of("release")
    rel_bad["verification"] = [{"cmd": "changed", "criterion": "x"}]
    c7 = _reuse_release_verification(tp_r, rel_bad["verification"], repo_cur="abc123")
    n += 1
    ok += (not c7)
    print(f"{'✅' if not c7 else '🔴'} release 命令与验证矩阵不一致 → 不复用")

    # 项目声明 repo_fp_ignore 时：ran_fp 记下忽略项，一致才复用，配置变了不复用
    tp_ig = json.loads(json.dumps(tp_r))
    tp_ig["ran_fp"] = {"repo": "fp_ig", "repo_ignore": ["docs/"],
                       "cmds_sha": _cmds_sha(tp_ig["cases"]),
                       "results_sha": _results_sha(tp_ig["cases"])}
    c8 = _reuse_release_verification(tp_ig, rel_r["verification"],
                                     repo_cur="fp_ig", ignore=["docs/"])
    n += 1
    ok += c8
    print(f"{'✅' if c8 else '🔴'} 带 repo_fp_ignore 的线：忽略项一致 → 复用")
    c9 = _reuse_release_verification(tp_ig, rel_r["verification"],
                                     repo_cur="fp_ig", ignore=[])
    n += 1
    ok += (not c9)
    print(f"{'✅' if not c9 else '🔴'} 忽略项与上次记账不一致 → 不复用")

    # 结果摘要：手改 exit/out/ran_at 或旧版 ran_fp 缺 results_sha → 不复用
    tp_forge = json.loads(json.dumps(tp_r))
    tp_forge["cases"][0]["exit"] = 1
    c10 = _reuse_release_verification(tp_forge, rel_r["verification"], repo_cur="abc123")
    n += 1
    ok += (not c10)
    print(f"{'✅' if not c10 else '🔴'} 手改 exit（与 ran_fp 结果摘要不符）→ 不复用")
    tp_forge2 = json.loads(json.dumps(tp_r))
    tp_forge2["cases"][0]["out"] = "改过的输出"
    tp_forge2["cases"][0]["ran_at"] = "2026-12-29 00:00:00"
    c11 = _reuse_release_verification(tp_forge2, rel_r["verification"], repo_cur="abc123")
    n += 1
    ok += (not c11)
    print(f"{'✅' if not c11 else '🔴'} 手改 out/ran_at → 不复用")
    tp_old = json.loads(json.dumps(tp_r))
    tp_old["ran_fp"].pop("results_sha", None)
    c12 = _reuse_release_verification(tp_old, rel_r["verification"], repo_cur="abc123")
    n += 1
    ok += (not c12)
    print(f"{'✅' if not c12 else '🔴'} 旧版 ran_fp 无 results_sha → 不复用（重跑）")

    print(f"{ok}/{n} 通过")
    return 0 if ok == n else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="工程线闸门（需求/接口/验证/发布）")
    ap.add_argument("--kind", default="release", choices=list(KINDS))
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("init"); p.add_argument("--slug", required=True)
    p.add_argument("--force", action="store_true")
    p = sp.add_parser("check"); p.add_argument("--slug", required=True)
    p.add_argument("--lite", action="store_true",
                   help="release 简版：不要求发布后检查与复盘（engineering-lite 用）")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                   help=f"单条验证命令超时秒数（默认 {DEFAULT_TIMEOUT}）")
    p = sp.add_parser("report"); p.add_argument("--slug", required=True)
    sp.add_parser("list")
    sp.add_parser("selftest")

    a = ap.parse_args()
    return {
        "init": cmd_init, "check": cmd_check, "report": cmd_report,
        "list": cmd_list, "selftest": lambda _: _selftest(),
    }[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
