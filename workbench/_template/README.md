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
| `workbench.py` | `status / next / stage` + 阶段守卫，不手改；五段闸编排交给 `flow` |
| `workbench_config.json` | 线名、profile、库存路径；复制时改 |
| `stage.json` | 当前阶段 + 各段收口记录（人写记录，脚本切阶段） |
| `stage_log.jsonl` | 阶段切换流水，首次 `stage` 时自动生成 |

## 复制

```powershell
Copy-Item workbench/_template workbench/<line> -Recurse
# ① 改 workbench_config.json：line、profile、inventory（改 profile 即换阶段名与闸门集合，不用删键）
# ② 改 stage.json：line、since（今天）
# ③ 自检 + 看状态
python workbench/<line>/workbench.py --selftest
python workbench/<line>/workbench.py status
python workbench/<line>/workbench.py next
```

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

`python gates/cli.py flow ...`（`gates/flow.py`）把本模板的守卫与五段闸接成一条流程：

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

### profile：研究线 / 工程线 / 混合

`workbench_config.json` 的 `profile` 决定 `flow` 用哪套闸门集合（工作台自己的 `stage` 守卫不受影响）：

| profile | 闸门集合 | 适用 |
|---|---|---|
| `research`（默认） | 现行 15 条（含精读凭证、claims 闭环、`paper`） | 论文 / 证据线 |
| `engineering` | 复用两类都成立的：S1 `usage`+`overfit`（动手先认基线，可用 `waivers` 声明不适用）、S2 `selftest`（自检验证）；加工程专属四道清单闸：S0 `spec`（需求与约束）、S1 `contract`（接口契约）、S2 `testplan`（验证矩阵，check 真跑命令）、S3 `release`（发布闸：影响面/验证证据真跑/回滚/发布后检查/复盘）。撞车闸 `preflight` 与研究专属闸（`ready`/`answer`/`paper`）不搬过来 | 工程 / 实现线 |
| `engineering-lite` | 小改动短路径：两段（S0 实现 / S1 交付）两道必过闸——`testplan`（真跑）+ `release --lite` 简版（变更说明/影响面/验证证据/回滚） | 表现层微调、修配置、改文案等小改动；涉及接口 / 契约 / 数据边界 / 绑定走 `engineering` |
| `hybrid` | 由 `phase_profile` 逐段指定 `research`/`engineering` | 同一项目跨两类 |

- 切换发生在**阶段边界**（`phase_profile: {"S1": "engineering"}`），不是新开项目；
- 共享的是底座（指纹过期、收口记录、日志、守卫），不是门槛尺度；
- **默认阶段名按 profile**：`research` 检索/研究/回溯审计/成稿；`engineering` 需求/实现/验证/交付；`engineering-lite` 实现/交付。模板配置不写 `stages` / `final_stage` / `hints`，复制后只改 `profile` 就生效；要自定义阶段再显式写 `stages`（写了就以配置为准）；
- **真跑命令的工程闸（`testplan` / `release`）记录带仓库内容指纹**：全仓库文件路径与内容哈希，不带 git HEAD（只提交不改内容不变，改内容即过期）；git 仓库用 `git ls-files -co --exclude-standard` 遵循 `.gitignore`（产物/日志/`.venv`/子目录 `node_modules` 不计入）；只排除仓库根下 `research/`、`workbench/`、`gates/` 等目录、任意层 `__pycache__/` 与确定的说明文档（根 `README.md` 与主仓库 4 份工作流文档）——其余 Markdown 与 `docs/` 下网页算运行内容，改了会过期；项目自己不想触发过期的路径写本配置的 `repo_fp_ignore`；嵌套 `src/research/` 照常计入——测试通过后再改项目代码（改过再改也算），旧记录自动 ⚠️ 过期，必须重跑；`spec` / `contract` / `usage` / `overfit` / `selftest` 等前期清单闸不带，台账本身改了才过期；
- **release 可复用验证矩阵命令**：`release-<线>.json` 填 `"verification_from": "<testplan slug>"`，`release check` 自动从验证矩阵 `cases[].cmd` 取命令真跑并回填 `verification`，不用手抄两遍；`engineering` 线 S1（实现）收尾时 `flow status` 会提示对照 `spec` 的 acceptance 自查；
- **lite 适用面**：`engineering-lite` 的 `flow status` 会提示两闸只适合表现层 / 小改动，涉及接口、契约、数据边界或绑定改用 `engineering`；`release --lite` 对 `post_checks` / `review` 留空只给 🟡 提示，正式发布去掉 `--lite` 补齐；
- **`flow record` 只接受手工闸**：有自动命令的闸必须 `flow run` 真跑，`record` 写 `testplan` 之类一律拒绝；
- 工程线四道清单闸：`python gates/cli.py <spec|contract|testplan|release> init --slug <线>` 建档案 `gates/engineering/<需求|接口|验证|发布>-<线>.json`，填完 `… check --slug <线>`（testplan / release 会真跑台账里的命令并回填 exit/out/ran_at，手填不算）；缺项 ⇒ exit 2，`flow advance` 对应段的必过闸也认它；
- **必过闸为空 ≠ 通过**：任何一段在所选 profile 下没有必过闸时，`flow status` 会标出、`flow advance` 会拒绝推进并提示先定门槛或加 `--force --note`（安全网）。
- **末段门槛默认按 profile**：`require_manuscript` / `final_evidence_min` 不写时，研究线默认 `true/1`（进末段要有稿件与 evidence claims），工程线与 engineering-lite（含 hybrid 末段划给工程线）默认 `false/0`；要覆盖就在 `workbench_config.json` 里显式写。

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
