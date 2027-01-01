# 4.7–4.8 工作台文件与结构、工程线四道清单闸

> [← 返回工作流说明索引](../workflow.md)

### 4.7 工作台文件与结构

每条工作线一个目录：`workbench/<line>/`。

| 文件 | 作用 |
|---|---|
| `workbench.py` | `status / next / stage` + 阶段守卫；不手改；闸门编排交给 `flow` |
| `workbench_config.json` | 线名、阶段表、profile、库存路径、提示语；复制模板时改 |
| `stage.json` | 当前阶段 + 各段 `gate_records`（人写记录，脚本切阶段） |
| `stage_log.jsonl` | 切段流水：谁、何时、从哪到哪、理由（`--note`），首次切段时自动生成 |

模板复制与初始配置步骤见 [`10-quickstart.md` §7.1](./10-quickstart.md#71-新建一条闸门线)。

**路径规则**：`./x` 或不含 `/` 的裸名（如 `卡片`、`claims.json`）相对本线目录，其余路径（如 `research/paper_cards`）相对仓库根；`workbench.py` 依赖 `workbench/<line>/` 位置推导仓库根，目录必须留在该位置（详见模板 README）。

**`workbench_config.json` 关键字段**

| 字段 | 说明 |
|---|---|
| `profile` | `research`（默认）/ `engineering` / `engineering-lite` / `hybrid` |
| `phase_profile` | hybrid 时逐段指定，如 `{"S1": "engineering"}` |
| `waivers` | 不适用声明：只对 `usage` / `overfit` 生效，`{"usage": "理由（≥10 字）"}`；声明后该闸降为非必过、显「➖ 不适用」；其它闸写 waiver 被忽略并提示 |
| `line` | 线名 |
| `stages` | 阶段表；模板省略，按 profile 取默认（研究线 检索/研究/回溯审计/成稿；工程线 需求/实现/验证/交付；lite 实现/交付）；显式写则以配置为准 |
| `final_stage` | 末段，默认 `S3` |
| `inventory` | 库存口径：卡片目录与模式、精读凭证模式、claims 文件与字段、稿件候选 |
| `hints` | 各阶段提示语与 `next` 动作提示 |
| `require_manuscript` / `final_evidence_min` | 末段门槛；省略时按 profile 取默认 |

### 4.8 工程线四道清单闸

工程线专属的 `spec` / `contract` / `testplan` / `release` 共用一套清单闸：

```bash
# 建档案：gates/engineering/<spec|contract|testplan|release>-<slug>.json
python gates/cli.py spec init --slug <线>
python gates/cli.py contract init --slug <线>
python gates/cli.py testplan init --slug <线>
python gates/cli.py release init --slug <线>

# 填完台账后核查；缺项 ⇒ exit 2
# testplan / release 的 check 会把台账里的命令逐条真跑（相对仓库根），
# exit / out / ran_at 由脚本回填进台账——手填的退出码不算验证。
# 单条命令超时按 --timeout（默认 600 秒）中止，记 exit 124。
python gates/cli.py spec check --slug <线>
python gates/cli.py contract check --slug <线>
python gates/cli.py testplan check --slug <线>
python gates/cli.py release check --slug <线>
python gates/cli.py release check --slug <线> --lite   # 简版（engineering-lite 用）
```

- `spec`：问题 / 需求 / 约束 / 验收判据 / 非目标；约束每条以 `[C0]`/`[C1]`/`[C2]` 开头，至少一条 `C0`（确无硬约束写 `[C0] 无`）
- `contract`：接口 / 调用方 / 兼容迁移
- `testplan`：验收判据 → 一条命令（check 真跑并回填 `exit` / `out` / `ran_at`）
- `release`：影响面 / 验证证据（真跑）/ 回滚 / 发布后检查 / 复盘；`--lite` 简版不要求发布后检查与复盘（`post_checks` / `review` 可留空，只给 🟡 提示；正式发布去掉 `--lite` 补齐）
- `release.verification_from`（可选）：填 `testplan` 的 slug（如 `lite-trial`、`testplan-lite-trial` 或路径）；`release check` 会自动从 `gates/engineering/testplan-<slug>.json` 的 `cases[].cmd` 取命令并回填 `verification`，不用手抄两遍命令。`testplan check` 真跑通过后会写入 `ran_fp`（仓库指纹 + 该线 `repo_fp_ignore` 忽略项 + 命令清单摘要 + 结果摘要 `results_sha`，覆盖每条命令的 `cmd`/`exit`/`out`/`ran_at`）：release 时这四项都没变就直接复用上次结果（输出 `♻ 复用 N 条，不重复执行`）；仓库内容、忽略项、命令、`exit`/`out`/`ran_at` 任一变了、没有 `ran_fp` 或旧版缺 `results_sha` 时一律重跑。每次 check 都重新同步，验证矩阵改了不会漂移。注意验证复用只覆盖已登记输入（仓库内容指纹、忽略项、命令清单与结果摘要）；仓库外依赖（环境变量、全局安装、外部服务、数据快照、时间相关行为）变化不会自动让记录过期，改动过或存疑时手动重跑；局部修改可按影响面只跑相关子集，但收口 / 发布仍以完整验证矩阵为准。

台账文件不存在时，对应闸门在 `flow status` 里显示「缺输入」，`flow advance` 会拦；`flow run` 也不会执行缺输入的闸门。`report` / `list` 是离线体检表，不执行命令；没跑过的验证条目在体检表里会以缺 `ran_at` 标出。
