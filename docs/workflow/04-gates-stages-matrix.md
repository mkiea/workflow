# 4.1–4.2 闸门工作流：阶段、profile 与闸门矩阵

> [← 返回工作流说明索引](../workflow.md)


![闸门工作流详解](../gate-workflow.png)

闸门工作流把「闸门」与「工作台阶段守卫」接成一条可记账、可拦截的流程。它只做四件事：

| 动作 | 作用 |
|---|---|
| `status` | 看：当前阶段、库存、各段闸门状态、未结事项、推进提示 |
| `run` | 跑：按顺序执行本段可自动化的闸门，逐闸真实记账 |
| `record` | 记：手工闸由人把命令与真实输出写进台账 |
| `advance` | 进：复用工作台阶段守卫，且本段必过闸全部 exit 0 才放行 |


## 4.1 阶段

阶段 id 固定为 S0 → S3（engineering-lite 默认只用 S0 → S1）；**默认段名按 profile**：

| profile | S0 | S1 | S2 | S3 |
|---|---|---|---|---|
| `research`（默认） | 检索 | 研究 | 回溯审计 | 成稿 |
| `engineering` | 需求 | 实现 | 验证 | 交付 |
| `engineering-lite` | 实现 | 交付 | —（无此段） | —（无此段） |

- 在 `workbench_config.json` 里**显式写 `stages` 时以配置为准**（id 仍建议用 S0…S3，不新增阶段 id）。
- 研究线默认段名对应的重点：

| 阶段 | 重点（research 默认名） | 通过后的典型产物 |
|---|---|---|
| **S0** 检索 | 选题、检索、撞车检查：先确认这题别人做过没有 | 撞车检查记录、需求与约束清单 |
| **S1** 研究 | 研究、实验、实现：写清对比对象、指标出处与负结果 | 前提台账、用法基线、过拟合体检、接口契约 |
| **S2** 回溯审计 | 逐条核对数字与出处，冲突单列；发现问题退回重做 | 精读准入、答案闸记录、自检与验证矩阵 |
| **S3** 成稿 | 成稿与交付：稿件与 claims 对齐，或发布与复盘 | 论文闸记录或发布闸记录 |

**不过返工**：S2 回溯审计发现证据、数字或用法问题 → 退回 S1 研究重做（必要时回到 S0）。回退放行，但不改写历史记录。

## 4.2 profile 与闸门矩阵

工作台配置中的 `profile` 决定使用哪套闸门集合；切换只发生在阶段边界，不是新开项目。

#### 研究线 `profile = research`（默认）

共 15 条闸门，其中 7 条必过：

| 阶段 | 必过闸（★） | 非必过闸 | 手工闸（✋） |
|---|---|---|---|
| S0 检索 | `preflight` 开题撞车检查 | `status` 精读状态视图、`swarm` 群体检索查全（线索） | `pipeline` 论文入库 / 精读 |
| S1 研究 | `premise` 承重前提台账、`usage` 用法闸门、`overfit` 过拟合闸门 | — | `model` 换模型 / 训练闸 |
| S2 回溯审计 | `ready` 精读准入（卡片逐张）、`answer` 答案闸（claims 台账） | — | `check` 单条用法总闸、`arith` 算术一致性、`entail` 语义蕴含审计、`council` 群体挑战 / 反对票 |
| S3 成稿 | `paper` 论文闸（引用闭环 / 数字 / 结构） | — | — |

#### 工程线 `profile = engineering`

共 7 条闸门，全部为必过闸（`usage` / `overfit` 可用 `waivers` 声明不适用，见下）：

| 阶段 | 必过闸（★） | 说明 |
|---|---|---|
| S0 需求 | `spec` 需求与约束闸 | 问题 / 需求 / 约束 / 验收判据 / 非目标 |
| S1 实现 | `usage` 用法闸门、`overfit` 过拟合闸门、`contract` 接口契约闸 | 动手前认社区基线；接口 / 调用方 / 兼容迁移；实现收尾时 `flow status` / `flow advance --to S2` 提示对照 `spec` 的 acceptance 逐条自查（只提示不拦截） |
| S2 验证 | `selftest` 闸门自检、`testplan` 验证矩阵闸 | 闸门全绿才算验证过；check 真跑台账里的命令，exit / out / ran_at 由脚本回填，手填不算 |
| S3 交付 | `release` 发布闸 | 影响面 / 验证证据（真跑）/ 回滚 / 发布后检查 / 复盘 |

工程线复用两类都成立的用法、过拟合、自检，加工程专属四道清单闸；研究专属闸（`preflight` 开题撞车、`ready` / `answer` / `paper`）不搬过来——工程线不做文献撞车检查，需求由 `spec` 台账把关。

**`waivers` 不适用声明**：`usage` / `overfit` 这类条件闸，只在涉及调参、选模型或引入新方法时才应该必过。本次不涉及就在 `workbench_config.json` 写：

```json
"waivers": {"usage": "本次为纯文档修复，不调参不选模型不引入新方法"}
```

理由 ≥10 字才算数：声明后该闸降为非必过，`status` 显「➖ 不适用」而不是 ✅；理由过短仍按必过处理并提示。脚本只把关「写没写清为什么」，判断本身交给人。

`waivers` 只对 `usage` / `overfit` 生效；`spec` / `contract` / `testplan` / `release` / `selftest` 等硬闸写 waiver 会被忽略并提示，仍按必过处理（C0 类约束不可绕过）。

#### 短路径 `profile = engineering-lite`

小改动（修配置、改文案、动一个函数）不必套全套 7 闸：默认两段、两道必过闸。

| 阶段 | 必过闸（★） | 说明 |
|---|---|---|
| S0 实现 | `testplan` 验证矩阵闸 | check 真跑台账里的命令，全部 exit 0 |
| S1 交付 | `release` 发布闸（`--lite` 简版） | 变更说明 / 影响面 / 验证证据（真跑）/ 回滚；不要求发布后检查与复盘 |

末段门槛同工程线（不要求稿件、`final_evidence_min = 0`）。要补 `spec` / `contract` 时应升级回完整工程线。

#### 混合线 `profile = hybrid`

- 按 `phase_profile` 逐段指定 `research` / `engineering`，例如 `{"S1": "engineering"}`；未指定段默认 `research`。
- 切换发生在阶段边界，不是新开项目；共享底座（指纹过期、收口记录、日志、守卫），不共享门槛尺度。
- 任何一段在所选 profile 下没有必过闸时，`status` 会标出，`advance` 会拒绝推进并提示先定门槛或加 `--force --note`（**空集合 ≠ 通过**）。
- 末段门槛默认按 profile：`require_manuscript` / `final_evidence_min` 不写时，研究线默认 `true / 1`（进末段要有稿件与至少 1 条 `level=evidence` 的 claims），工程线与 engineering-lite（含 hybrid 末段划给工程线）默认 `false / 0`；要覆盖就在 `workbench_config.json` 显式写。
