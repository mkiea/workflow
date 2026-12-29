# -*- coding: utf-8 -*-
"""闸门统一入口：所有外部资料都从这里过。

## 子命令

    evidence   断言核验（全文 + 逐字引用 + 域名分级）   ← gates/evidence/gate.py
    fetch      取全文 / 存网页快照                      ← gates/evidence/fetch.py
    pipeline   论文精读产线（元数据+全文+节树+卡片）    ← gates/evidence/pipeline.py
    status     精读状态视图（哪些卡片能引用）           ← gates/evidence/status.py
    preflight  开论文/开实验前的撞车检查                ← gates/evidence/preflight.py
    msg        外界消息闸门（URL 分级 / 无源转述 / 未收录先问）← gates/message_gate.py
    model      换模型前的闸门（许可/通道/权重/算力/音色/复用）← gates/model_gate.py
    usage      用法闸门（动手前先认社区基线；五问未答不许开实验）← gates/usage_gate.py
    overfit    过拟合闸门（调参/评估重叠、未预注册、样本数与措辞不符 ⇒ 拦）← gates/overfit_gate.py
    policy     打印四级用途路由（含 D 级合法用法）
    clue       打开线索台账（D 级线索）
    check      单条用法总闸（精读准入→算术→绑定→探针，一个结论）
    sanitize   外部文本入模前清洗（PDF/HTML 隐藏文字、零宽、bidi）
    search     检索结果预筛（去重 + BM25，压到 LLM 能看的 top-k）
    deepread   精读凭证核验（逐节原文引用、理论、可证伪点）
    answer     答案闸（结论引用必须来自精读凭证，过了才渲染）
    rag        RAG 片段闸（chunk 逐字 + 数字 + doc_sha + 信任级）← gates/evidence/rag_gate.py
    entail     语义蕴含审计（范围/因果越界；本地模型，warning 层）← gates/evidence/entail_gate.py
    paper      论文闸门（成稿：引用闭环/数字一致/结构门槛/措辞越界）← gates/evidence/paper_gate.py
    values     数值台账 → 卡片 §13.1 表格（单一渲染，不手写）
    premise    研究前提台账（承重/过期/冲突/依赖环）
    council    群体智能挑战卡（偏离/过拟合/杀死标准；线索，不阻塞）
    swarm      群体检索（8 角色并行 → 去重 → Chao2 查全估计；线索，不是证据）
    flow       研究工作流（S0→S3 阶段 × 闸门编排：status/run/record/advance；profile=research/engineering/engineering-lite/hybrid）← gates/flow.py
    spec       需求与约束闸（工程线：问题/需求/约束/验收判据/非目标）← gates/engineering_gate.py
    contract   接口契约闸（工程线：接口/调用方/兼容迁移）← gates/engineering_gate.py
    testplan   验证矩阵闸（工程线：check 真跑台账里的命令，exit/out/ran_at 脚本回填）← gates/engineering_gate.py
    release    发布闸（工程线：影响面/验证证据真跑/回滚/发布后检查/复盘；--lite 简版）← gates/engineering_gate.py
    oppose     常驻反对票（未校准，只强制回应；不阻塞）
    selftest   自检：硬闸门 + 探针群体 + 量具一次跑完（改完闸门先跑这个）

例：
    python gates/cli.py msg audit doc.md
    python gates/cli.py msg pending
    python gates/cli.py policy
    python gates/cli.py evidence --claims claims.json
    python gates/cli.py fetch --ids 2604.25133
    python gates/cli.py status
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUB = {
    "evidence": ROOT / "gates" / "evidence" / "gate.py",
    "fetch": ROOT / "gates" / "evidence" / "fetch.py",
    "pipeline": ROOT / "gates" / "evidence" / "pipeline.py",
    "status": ROOT / "gates" / "evidence" / "status.py",
    "ready": ROOT / "gates" / "evidence" / "readiness.py",
    "arith": ROOT / "gates" / "evidence" / "arith_audit.py",
    "check": ROOT / "gates" / "evidence" / "check.py",
    "sanitize": ROOT / "gates" / "evidence" / "text_sanitize.py",
    "search": ROOT / "gates" / "evidence" / "search_prefilter.py",
    "deepread": ROOT / "gates" / "evidence" / "deep_read.py",
    "answer": ROOT / "gates" / "evidence" / "answer_gate.py",
    "rag": ROOT / "gates" / "evidence" / "rag_gate.py",
    "entail": ROOT / "gates" / "evidence" / "entail_gate.py",
    "paper": ROOT / "gates" / "evidence" / "paper_gate.py",
    "values": ROOT / "gates" / "evidence" / "values_render.py",
    "premise": ROOT / "gates" / "evidence" / "premise_gate.py",
    "council": ROOT / "gates" / "evidence" / "council.py",
    "swarm": ROOT / "gates" / "evidence" / "swarm_gate.py",
    "flow": ROOT / "gates" / "flow.py",
    "oppose": ROOT / "gates" / "evidence" / "opposition.py",
    "preflight": ROOT / "gates" / "evidence" / "preflight.py",
    "msg": ROOT / "gates" / "message_gate.py",
    "model": ROOT / "gates" / "model_gate.py",
    "usage": ROOT / "gates" / "usage_gate.py",
    "overfit": ROOT / "gates" / "overfit_gate.py",
    "spec": ROOT / "gates" / "engineering_gate.py",
    "contract": ROOT / "gates" / "engineering_gate.py",
    "testplan": ROOT / "gates" / "engineering_gate.py",
    "release": ROOT / "gates" / "engineering_gate.py",
}
# 工程线四道清单闸共用一个脚本，入口按子命令注入 --kind
KIND_SUB = {"spec": "spec", "contract": "contract",
            "testplan": "testplan", "release": "release"}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = sys.argv[1]
    if cmd == "policy":
        return subprocess.call([sys.executable, str(SUB["evidence"]), "--policy"])
    if cmd == "selftest":
        # (名称, 命令行, 期望返回 0?)
        # 上一版用「命令行里有没有 selftest 字样」判断期望值，结果
        # _tmp/msg_selftest.md 这个文件名里含 selftest，把「应被拦」错当成「应通过」。
        # 研究线证据闸（只有装了 gates/evidence 的项目才自检；工程线项目不装，跳过）
        research_checks = [
            ("分级路由（A/B/C/D 自检）", [sys.executable, str(SUB["evidence"]), "--selftest"], True),
            ("证据闸自检（D 级必须被拒）", [sys.executable, str(SUB["evidence"]), "--claims",
                                            str(ROOT / "gates" / "evidence" / "_fixtures" / "claims_d.json")], 1, "被拦"),
            ("模型闸门自检（文档闸/两级放行/判死）", [sys.executable, str(SUB["model"]), "selftest"], True),
            ("消息闸门自检（未收录应被拦）", [sys.executable, str(SUB["msg"]), "audit",
                                              str(ROOT / "gates" / "evidence" / "_fixtures" / "msg_gate_probe.md")], 2, "未通过"),
            # 探针群体：L2 七探针 / 断言多路 / 三态聚合 / 覆盖率
            ("精读卡片探针群（P1–P7）", [sys.executable, str(ROOT / "gates" / "evidence" / "card_audit.py"),
                                          "--selftest"], True),
            ("精读准入（deep-read 放行）", [sys.executable, str(ROOT / "gates" / "evidence" / "readiness.py"),
                                            str(ROOT / "research" / "paper_cards" / "A1-2604.16027.md")], True),
            ("精读准入（AUTO/❓ 必拒）", [sys.executable, str(ROOT / "gates" / "evidence" / "readiness.py"),
                                          str(ROOT / "research" / "paper_cards" / "AUTO-2610.38691.md")], 1, "未过"),
            ("精读准入（无凭证必拒）", [sys.executable, str(ROOT / "gates" / "evidence" / "readiness.py"),
                                        "--selftest"], True),
            ("算术一致性（行/列/百分比）", [sys.executable, str(ROOT / "gates" / "evidence" / "arith_audit.py"),
                                            "--selftest"], True),
            ("断言核验探针群（多路+负控制）", [sys.executable, str(ROOT / "gates" / "evidence" / "claim_audit.py"),
                                               "--selftest"], True),
            ("探针聚合（支持/反对/不足）", [sys.executable, str(ROOT / "gates" / "evidence" / "consensus.py"),
                                             "--selftest"], True),
            ("覆盖率探针（Chao2/路径数）", [sys.executable, str(ROOT / "gates" / "evidence" / "coverage.py"),
                                            "--selftest"], True),
            ("探针独立性（Q/有效维度/冗余效率）",
             [sys.executable, str(ROOT / "gates" / "evidence" / "probe_diversity.py"), "--selftest"], True),
            # 量具与下载闸门
            ("τ 基线量具（减 τ/分解自洽）", [sys.executable, str(ROOT / "gates" / "evidence" / "tau_baseline.py"),
                                             "--selftest"], True),
            ("下载闸门自检（类型/准入）", [sys.executable, str(ROOT / "gates" / "download_gate.py"), "selftest"], True),
            ("入模清洗（隐藏文字/零宽）", [sys.executable, str(ROOT / "gates" / "evidence" / "text_sanitize.py"),
                                            "--selftest"], True),
            ("检索预筛（去重/BM25）", [sys.executable, str(ROOT / "gates" / "evidence" / "search_prefilter.py"),
                                        "--selftest"], True),
            ("精读凭证（防偷懒/防错理论）", [sys.executable, str(ROOT / "gates" / "evidence" / "deep_read.py"),
                                            "--selftest"], True),
            ("答案闸（假引用/无凭证必拒）", [sys.executable, str(ROOT / "gates" / "evidence" / "answer_gate.py"),
                                            "--selftest"], True),
            ("RAG 片段闸（假引用/D 级/换源必拒）", [sys.executable, str(ROOT / "gates" / "evidence" / "rag_gate.py"),
                                            "--selftest"], True),
            ("语义蕴含审计（范围/因果越界）", [sys.executable, str(ROOT / "gates" / "evidence" / "entail_gate.py"),
                                            "--selftest"], True),
            ("论文闸门（假引用/孤儿文献/数字不一致）", [sys.executable, str(ROOT / "gates" / "evidence" / "paper_gate.py"),
                                                   "--selftest"], True),
            ("数值台账渲染（§13.1 与 JSON 同源）", [sys.executable, str(ROOT / "gates" / "evidence" / "values_render.py"),
                                                   "--selftest"], True),
            ("前提闸（推翻仍承重/依赖环/过期）", [sys.executable, str(ROOT / "gates" / "evidence" / "premise_gate.py"),
                                                "--selftest"], True),
            ("结论层提醒（越上限/无零假设）", [sys.executable, str(ROOT / "gates" / "evidence" / "check.py"),
                                            "--selftest"], True),
            ("群体智能启发器（偏离/过拟合/杀死标准）", [sys.executable, str(ROOT / "gates" / "evidence" / "council.py"),
                                                      "--selftest"], True),
            ("群体检索（归一/去重/查全估计）", [sys.executable, str(ROOT / "gates" / "evidence" / "swarm_gate.py"),
                                              "--selftest"], True),
            ("常驻反对票（未校准，只强制回应）", [sys.executable, str(ROOT / "gates" / "evidence" / "opposition.py"),
                                                "--selftest"], True),
        ]
        # 工作流基础自检：任何接入工作流的项目都要过（工程线 / lite / 研究线共用）
        checks = [
            ("工作流（阶段×闸门编排/记账/守卫）", [sys.executable, str(ROOT / "gates" / "flow.py"),
                                                "--selftest"], True),
            ("工作台守卫（模板阶段守卫自检）", [sys.executable, str(ROOT / "workbench" / "_template" / "workbench.py"),
                                              "--selftest"], True),
            ("用法闸门（基线不足/反问未答必拒）", [sys.executable, str(ROOT / "gates" / "usage_gate.py"),
                                              "selftest"], True),
            ("过拟合闸门（调参评估重叠/未预注册必拒）", [sys.executable, str(ROOT / "gates" / "overfit_gate.py"),
                                                "selftest"], True),
            ("工程线闸门（需求/接口/验证/发布 四道清单闸）",
             [sys.executable, str(ROOT / "gates" / "engineering_gate.py"), "selftest"], True),
        ]
        has_evidence = (ROOT / "gates" / "evidence").is_dir()
        if has_evidence:
            checks = research_checks + checks
        ok = True
        crash_markers = ("Traceback (most recent call last)", "ImportError",
                         "ModuleNotFoundError", "SyntaxError")
        passed = 0
        for entry in checks:
            name, cmdline, expect = entry[:3]
            must_have = entry[3] if len(entry) > 3 else ""
            r = subprocess.run(cmdline, capture_output=True, text=True, encoding="utf-8", errors="replace")
            text = (r.stdout or "") + "\n" + (r.stderr or "")
            crashed = any(m in text for m in crash_markers)
            if expect is True:
                good = r.returncode == 0
            elif expect is False:
                good = r.returncode != 0
            else:
                good = r.returncode == expect
            # 负例必须同时满足：预期退出码 + 预期拒绝标记 + 无崩溃痕迹，
            # 避免「程序没跑起来」被当成为「按规则拒绝」。
            if must_have and must_have not in text:
                good = False
            if crashed:
                good = False
            note = "" if good else f"（退出码 {r.returncode}" + ("，疑似异常" if crashed else "") + "）"
            print(f"{'✅' if good else '🔴'} {name}{note}")
            passed += 1 if good else 0
            ok = ok and good
        if has_evidence:
            print("（负例自检的「通过」= 按预期拒绝：退出码匹配 + 拒绝标记在 + 无异常痕迹）")
        else:
            print("（只装工程线的项目：研究线证据闸不在安装范围，未自检）")
        print(f"共 {len(checks)} 项：通过 {passed}，失败 {len(checks) - passed}")
        return 0 if ok else 1

    if cmd == "clue":
        p = ROOT / "gates" / "clue_ledger.md"
        print(f"线索台账：{p}\n（共 {len(p.read_text(encoding='utf-8').splitlines())} 行）")
        print("模板：python gates/cli.py evidence --clue-template")
        return 0
    if cmd not in SUB:
        print(f"未知子命令 {cmd}\n")
        print(__doc__)
        return 2
    args = [sys.executable, str(SUB[cmd])]
    if cmd in KIND_SUB:
        args += ["--kind", KIND_SUB[cmd]]
    return subprocess.call(args + sys.argv[2:])


if __name__ == "__main__":
    raise SystemExit(main())
