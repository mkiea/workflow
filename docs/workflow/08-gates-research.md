# 4.9 研究线 15 闸一览

> [← 返回工作流说明索引](../workflow.md)

### 4.9 研究线 15 闸一览

| 阶段 | 闸门 | 必过 | 类型 | 命令 / 提示 | 关键输入 |
|---|---|---|---|---|---|
| S0 | `preflight` 开题撞车检查 | ★ | 自动 | `python gates/cli.py preflight --slug <slug>` | `research/_litcheck/preflight/<slug>.md` |
| S0 | `status` 精读状态视图 |  | 自动 | `python gates/cli.py status` | — |
| S0 | `swarm` 群体检索查全（线索） |  | 自动 | `python gates/cli.py swarm report --plan <plan> --merged <merged>` | `research/swarm/<线>-S0.plan.json`、`<线>-S0.merged.json` |
| S0 | `pipeline` 论文入库 / 精读 |  | 手工 | `python gates/cli.py pipeline <DOI/arXiv/PMC>` | — |
| S1 | `premise` 承重前提台账 | ★ | 自动 | `python gates/cli.py premise --file <premise>` | `research/premises/<线>.json` |
| S1 | `usage` 用法闸门（社区基线） | ★ | 自动 | `python gates/cli.py usage check --slug <slug>` | `gates/usage/baseline-<slug>.json` |
| S1 | `overfit` 过拟合闸门（调参 / 评估分离） | ★ | 自动 | `python gates/cli.py overfit check --slug <slug>` | `gates/overfit/checkup-<slug>.json` |
| S1 | `model` 换模型 / 训练闸 |  | 手工 | `python gates/cli.py model check --model <名>` | — |
| S2 | `ready` 精读准入（卡片逐张） | ★ | 自动 | `python gates/cli.py ready <卡片…>` | 卡片目录全部卡片 |
| S2 | `answer` 答案闸（claims 台账） | ★ | 自动 | `python gates/cli.py answer --file <claims>` | `claims.json` |
| S2 | `check` 单条用法总闸 |  | 手工 | `python gates/cli.py check --card <卡> --use "<用法>"` | — |
| S2 | `arith` 算术一致性 |  | 手工 | `python gates/cli.py arith <卡或表>` | — |
| S2 | `entail` 语义蕴含审计（范围 / 因果） |  | 手工 | `python gates/cli.py entail --file <draft.json>` | — |
| S2 | `council` 群体挑战 / 反对票 |  | 手工 | `python gates/cli.py council verify` / `oppose --claim "..."` | — |
| S3 | `paper` 论文闸（引用闭环 / 数字 / 结构） | ★ | 自动 | `python gates/cli.py paper --file <稿件> [--claims <claims>]` | 稿件 + `claims.json` |

> `slug` 默认等于线名，可在 `workbench_config.json` 中用 `slug` 覆盖。
