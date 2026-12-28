# 工作流体系（专用仓库）

给项目用的「阶段 × 闸门」工作流：每个改动按阶段推进，每道闸留下带真实命令输出的台账，改完闸门或项目代码后旧记录会标「过期」，必须重跑。

本仓库只放工作流本身（脚本、模板、文档），不放任何具体项目的业务代码；各项目从这里复制一份使用。

## 目录

| 路径 | 内容 |
|---|---|
| `gates/cli.py` | 统一入口：`flow`（阶段推进）、`spec/contract/testplan/release`（工程线四道清单闸）、`usage`、`overfit`、`selftest` |
| `gates/flow.py` | 阶段 × 闸门编排：`status / run / record / advance`；profile 决定闸门集合 |
| `gates/engineering_gate.py` | 工程线四道清单闸；`testplan check` / `release check` 会真跑台账里的命令并回填 exit/out/ran_at |
| `gates/usage_gate.py`、`gates/overfit_gate.py` | 条件闸（不适用可在配置里声明 waivers） |
| `gates/README-gates.md` | 闸门体系说明 |
| `workbench/_template/` | 新工作线的模板（workbench.py、workbench_config.json、stage.json、README） |
| `docs/` | 工作流说明、设计原则、两张全景图 |

## profile（决定闸门集合）

| profile | 段 | 必过闸 | 适用 |
|---|---|---|---|
| `engineering-lite` | S0 实现 / S1 交付 | testplan、release --lite | 小改动、文档收尾 |
| `engineering` | S0 需求 / S1 实现 / S2 验证 / S3 交付 | spec、contract、selftest、testplan、release（usage/overfit 可 waive） | 功能改动 |
| `research` | S0 检索 / S1 研究 / S2 回溯审计 / S3 成稿 | 研究线证据闸（需另装 `gates/evidence/`） | 论文/证据线 |

## 装进一个项目

```bash
# 1. 复制脚本、模板、文档到目标项目根目录
cp -r gates workbench docs <项目>/

# 2. 目标项目自检（只装工程线时自动跳过研究线证据闸）
python <项目>/gates/cli.py selftest

# 3. 起第一条线：复制模板，改 workbench_config.json 的 profile 与 line，改 stage.json 的 line 与 since
#    线名会成为目录名 workbench/<line>/，只用 ASCII（字母/数字/下划线/连字符），不要用中文
python <项目>/gates/cli.py flow status --line <line>
python <项目>/gates/cli.py testplan init --slug <line>
python <项目>/gates/cli.py flow run --line <line>
```

## 自检

```bash
python gates/cli.py selftest
```

- 工作流基础自检（任何项目都要过）：工作流编排、工作台守卫、用法闸门、过拟合闸门、工程线四道清单闸。
- 研究线证据闸：仅当项目里存在 `gates/evidence/` 目录时才一起自检（工程线项目不装，自动跳过）。

## 各项目里的副本

- `Adaptive AI Resource Hub`：研究线 + 工程线都在用（含 `gates/evidence/` 全套证据闸）。
- `another plan`（地外计划）：只装了工程线（脚本 + 模板 + 文档）。

以后改工作流以本仓库为准，再同步到各项目；同步后项目里已记账的闸门会因闸门代码指纹变化标「过期」，需按 `flow status` 提示重跑。
