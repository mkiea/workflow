# 工作台 · 主线模板

> 只保留跨方向通用的部分：阶段表、库存口径、阶段守卫。
> 六视图、判据、决策日志这些每条线都不一样，不放进模板；需要时从 `workbench/paper/` 挑对应页复制改写。
>
> **模板提供起点，不预设终点**：可参考、可裁剪、可调整，不可机械照搬（详见 `docs/design-principles.md`）。

## 模板适配与特化（可选记录）

复制模板后，这条线做了重要删减、修改或扩展，就写进 `workbench_config.json` 的 `specialization`，留个来源与原因，方便以后评估：

```json
"specialization": {
  "base": "workbench/_template",
  "changes": [
    "profile 改为 engineering-lite：只保留 testplan + release 简版",
    "waivers.overfit：本线无评估集，纯配置修复"
  ],
  "why": "小改动线，套完整 7 闸成本高于收益",
  "date": "2026-12-28"
}
```

- 不写也能跑，`specialization` 只是给人看的适配记录，不参与守卫与闸门判定；
- 允许剪枝（删阶段、减闸门）、增加（新 profile、专属台账）、修改（显式覆盖 `stages` / 末段门槛）、组合（`hybrid` + UI 子流程）、重构（现有结构不适合时重新设计阶段/闸门/模块边界）；配置项是常用落地方式，不是特化能力的上限，骨架本身也允许调整；
- 文档随项目成长：拆分或合并时按「按需拆分、允许合并」，不设机械行数阈值（见 `docs/design-principles.md` §3）。

## 文件

| 文件 | 作用 |
|---|---|
| `workbench.py` | `status / next / stage` + 阶段守卫，不手改；各段闸编排交给 `flow` |
| `workbench_config.json` | 线名、profile、库存路径；复制时改 |
| `stage.json` | 当前阶段 + 各段收口记录（人写记录，脚本切阶段） |
| `stage_log.jsonl` | 阶段切换流水，首次 `stage` 时自动生成 |

## 复制

```powershell
python gates/cli.py flow init --line <line> --profile engineering-lite
# 等价于复制本目录并写好 line / profile / since；--profile 省略时默认 engineering-lite
# 也可以手动：Copy-Item workbench/_template workbench/<line> -Recurse 后自己改 ①②
# ① 改 workbench_config.json：line、profile、inventory（改 profile 即换阶段名与闸门集合，不用删键）
# ② 改 stage.json：line、since（今天）
# ③ 自检 + 看状态
python workbench/<line>/workbench.py --selftest
python workbench/<line>/workbench.py status
python workbench/<line>/workbench.py next
```

按改动大小选 profile：纯文档/调研不上闸；纯视觉/小修 `engineering-lite`；接口/契约/数据边界/物理/存档走 `engineering` 完整七闸。

复制后视图目录自己建，缺哪页补哪页，不要求与别的线同构。

## 路径规则

`workbench_config.json` 里的路径：

- `./x` 或不含 `/` 的裸名（如 `卡片`、`claims.json`）→ 相对本线目录；
- 其余（如 `research/paper_cards`）→ 相对仓库根。

`workbench.py` 用 `Path(__file__).resolve().parents[1]` 推仓库根，所以本目录必须留在 `workbench/<line>/`。

## 守卫

- 一次只进一段；跨段必须 `--force` 且 `--note` 写理由；任何前进（含 `--force`）都要 `--note`（至少 4 字），回退放行；
- 进末段（默认 S3）必须有稿件，且 claims 台账里至少 1 条 `level=evidence`；
- 前进时，前一段 `gate_records` 必须非空；
- 回退放行，不改历史记录；未知阶段直接拒。

`gate_records` 每段写的是**命令 + 真实输出摘要**，不是「已通过」三个字。脚本不会替你填，也不判断研究价值。

## 接研究工作流（flow）

`python gates/cli.py flow ...`（`gates/flow.py`）把本模板的守卫与各段闸接成一条流程：

```powershell
python gates/cli.py flow status  --line <线名>    # 阶段 + 库存 + 每段闸门状态
python gates/cli.py flow run     --line <线名>    # 跑本段可自动化的闸门，逐条记账
python gates/cli.py flow record  --line <线名> --gate check --exit 0 --out "命令与真实输出摘要"
python gates/cli.py flow advance --line <线名> --to S1 --note "S0 收口：..."
```

- 必过闸：S0=`preflight`｜S1=`premise`/`usage`/`overfit`｜S2=`ready`/`answer`｜S3=`paper`；全 exit 0 才放行；
- `run` 只记真实执行（命令 + 退出码 + 输出尾），缺输入标 ⛔ 并给补法，不伪造；
- `advance` 复用本模板的 `stage_guard`，再加「本段必过闸」检查；前进或 `--force` 必须带 `--note`（至少 4 字），回退放行；`--force` 只跳阶段，不伪造闸门结论；
- 记录带指纹（闸门代码 + 输入文件 sha256）：代码或输入变了标 `⚠️ 过期`，不算通过，`advance` 会拦；完整输出落盘 `research/evidence/audits/<线>/<日期>/<闸门>-<时分秒>.log`，台账只存摘要；
- `flow status` 末尾有「未结事项」：所有 🟡不足 / 🔴拒绝 / ⚠️过期 记录（含非必过闸）逐条列出，不算收口。

### profile 与规则入口

`workbench_config.json` 的 `profile` 决定阶段名与闸门集合：`research`（研究线，默认）/ `engineering`（工程线 7 闸）/ `engineering-lite`（两段两闸）/ `hybrid`（按 `phase_profile` 逐段指定）。模板不写 `stages` / `final_stage` / `hints`，改 `profile` 即生效；显式写 `stages` 时以配置为准。

详细规则不在这里重复，按需查：

- 工作流说明入口（树状索引，按篇取读）：`docs/workflow.md`；
- 闸门集合、必过闸、阶段名、`waivers`：`docs/workflow/04-gates-stages-matrix.md` §4.2 / `docs/workflow/07-gates-workbench-eng.md` §4.7；
- 内容指纹与 `repo_fp_ignore`（只作用于 `testplan` / `release`）：`docs/workflow/06-gates-guard-fingerprint.md` §4.6；
- 工程线四道清单闸、`verification_from` 复用验证矩阵命令、`flow record` 仅手工闸、lite 适用面：`docs/workflow/07-gates-workbench-eng.md` §4.8 与仓库 `README.md`「起一条新工作线」；
- 必过闸为空不等于通过；末段门槛 `require_manuscript` / `final_evidence_min` 默认按 profile，显式写才覆盖；
- 省 token 与大文件编辑、中断恢复、定期自检建议：`docs/workflow/11-token-selftest-registration.md` §7.5 / §7.6；
- 研究线登记层从简（README 状态行 3 条、台账四行、待签稿一行、`scripts/sync_workbench.py` 镜像）：`docs/workflow/11-token-selftest-registration.md` §7.7；
- 小模型辅助边界（只加工不判定、只写产出、数字可回查、计数归脚本）与资源路由：`docs/workflow/11-token-selftest-registration.md` §7.8；
- 工作流开销审计（Net Value 视角、任务强度三档、多 Agent 协调开销不在当前范围）：`docs/workflow/11-token-selftest-registration.md` §7.9。

## 不做什么

1. 不提供六视图、判据、决策日志、错误墙：方向不同，套模板只会得到空话。
2. 不代替 `python gates/cli.py` 的任何子命令；`stage` 只记位置，不等于过闸。
3. 不写死任何数字、τ、n、准确率。
4. 不自动补 `gate_records`，避免把「切了阶段」洗成「过了闸」。
5. 不承诺跨线可比：不同线的材料口径不同，数字不许互相搬。

## 已知边界

- 历史越段只能被 `status` 标出来，不会自动补记录。
- 库存只数文件，不验证内容；凭证是否真对应卡片，仍要 `ready` / `check` 现场查。
- `stages` 可自定义 id，但默认提示语按 S0–S3 写，换阶段名要同步改 `hints`。
