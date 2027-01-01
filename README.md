# 工作流体系（主仓库）

给项目用的「阶段 × 闸门」工作流：每个改动按阶段推进，每道闸留下带真实命令输出的台账，改完闸门或项目代码后旧记录会标「过期」，必须重跑。

**本仓库是工作流的唯一主仓库**：闸门脚本、配置、模板、文档只在这里改；新项目用 `sync.py` 直接从主仓库长出，不在项目里手改闸门，也不再维护旧的项目副本。仓库只放工作流本身，不放任何具体项目的业务代码。

## 适用范围

- **适用**：个人项目、小团队、**单根**（一个项目只有一个仓库根目录：一个 `.git`、一个 `.gitignore`、一个 `workbench/`）的证据留痕与阶段约束（例如单人/少数人维护的工程线、研究线）。小项目肯定适用。
- **尚未验证 / 不直接适用**：大项目适不适用目前不知道，暂不宣称支持——包括多团队并行、monorepo、多根（多仓库或多子包各自成根）与多负责人共同推进的项目。当前台账是仓库根内的 JSON 文件，没有并发锁、角色权限、审批分离与命令沙箱，不能替代 CI、PR 检查或工单审批体系。
- **大项目想借鉴**：只取局部机制（命令真跑并回填、验证矩阵复用、内容指纹过期、日志落盘），接进现有 CI 与代码评审，不要把整套工作流当强制门禁照搬。

## 目录

| 路径 | 内容 |
|---|---|
| `gates/cli.py` | 统一入口：`flow`（阶段推进）、`spec/contract/testplan/release`（工程线四道清单闸）、`usage`、`overfit`、`msg`、`model`、研究线证据闸、`selftest` |
| `gates/flow.py` | 阶段 × 闸门编排：`status / run / record / advance`；profile 决定闸门集合 |
| `gates/engineering_gate.py` | 工程线四道清单闸；`testplan check` / `release check` 会真跑台账里的命令并回填 exit/out/ran_at |
| `gates/usage_gate.py`、`gates/overfit_gate.py` | 条件闸（不适用可在配置里声明 waivers） |
| `gates/message_gate.py`、`gates/model_gate.py`、`gates/download_gate.py` | 消息闸（来源分级）、模型闸（换模型/训练前）、下载闸（下载准入） |
| `gates/evidence/` | 研究线证据闸全套（精读凭证、准入、算术、答案、RAG、蕴含、论文、前提、群体挑战等）与自检夹具 |
| `gates/grading.json`、`gates/download_grading.json` | 来源分级、下载准入分级配置 |
| `gates/model_ledger.json`、`gates/download_ledger.jsonl`、`gates/clue_ledger.md` | 模型/下载/线索台账（主仓库只留模板与说明，各项目自行记账） |
| `gates/README.md` | 闸门入门总览：四条路、下载闸门、子命令、分级、数据目录、模型闸门、消息闸门（详见「详细文档」） |
| `gates/README-gates.md` | 闸门体系索引（规则详表与历史实录已拆为 `gates/readme-gates/` 树，按需取篇） |
| `workbench/_template/` | 新工作线的模板（workbench.py、workbench_config.json、stage.json、README） |
| `docs/` | 工作流说明、设计原则、工作流全景图与闸门工作流详解图（详见下节「详细文档」） |
| `research/` | 自检夹具（4 张样例卡片、精读凭证、2 份全文），不是任何项目的研究数据 |
| `scripts/sync_workbench.py` | 研究记录镜像 / 索引：仓库记录目录 → 工作台，默认只写索引，`--copy` 复制并逐件校验 sha256，`--check` 查过期；`--selftest` 自检 |
| `sync.py` | 把主仓库同步到目标项目（`--dry-run` / `--verify`）；`--migrate-legacy` + `--rename-line` / `--remove-legacy` 迁移旧中文布局；`--selftest` 自检 |

## 详细文档

本 README 只保留主仓库定位、目录、同步与快速上手；**机制细节、规则详表、profile 与闸门矩阵、设计理由都在 `docs/` 与各 README 里**，需要深入时按下面入口阅读：

| 文档 | 内容 |
|---|---|
| [docs/workflow.md](docs/workflow.md) | 工作流说明入口（树状索引）：一页看懂 + 12 篇分册（`docs/workflow/`）——三层结构、三类工作流（研究型/工程型/通用型）、UI Design & Validation 子流程、闸门工作流 S0 → S3、profile 与闸门矩阵、边界与常见误区、快速上手、省 token 与中断恢复、小模型路由与工作流开销审计、研究线登记层从简、小模型辅助（只加工不判定）、术语表 |
| [docs/design-principles.md](docs/design-principles.md) | 设计原则：模板适配与特化、骨架演化与重构、文档规模自适应、约束分级（C0/C1/C2）、工作模式 |
| [docs/workflow-overview.png](docs/workflow-overview.png) | 工作流全景图 |
| [docs/gate-workflow.png](docs/gate-workflow.png) | 闸门工作流详解图 |
| [gates/README.md](gates/README.md) | 闸门入门总览：四条路、下载闸门、子命令、来源/下载分级、数据目录、模型闸门、消息闸门 |
| [gates/README-gates.md](gates/README-gates.md) | 闸门体系索引：按主题分 11 篇（`gates/readme-gates/`），规则详表与历史实录按需取篇，不必整篇加载 |
| [workbench/_template/README.md](workbench/_template/README.md) | 工作线模板说明：文件清单、复制步骤、阶段守卫、适配与特化记录 |

## profile（决定闸门集合）

| profile | 段 | 必过闸 | 适用 |
|---|---|---|---|
| `engineering-lite` | S0 实现 / S1 交付 | testplan、release --lite | 表现层微调、文档收尾等小改动；涉及接口 / 契约 / 数据边界 / 绑定的改动走 `engineering` |
| `engineering` | S0 需求 / S1 实现 / S2 验证 / S3 交付 | spec、contract、selftest、testplan、release（usage/overfit 可 waive） | 功能改动 |
| `research` | S0 检索 / S1 研究 / S2 回溯审计 / S3 成稿 | preflight、premise、usage、overfit、ready、answer、paper | 论文/证据线 |

## 同步到项目

```bash
# 1. 同步闸门、模板、文档到目标项目（不覆盖项目自己的 workbench/<line>/ 与已有 research/ 数据）
python sync.py <项目>/

# 2. 同步并立即在目标项目跑自检
python sync.py <项目>/ --verify

# 只看会改哪些文件
python sync.py <项目>/ --dry-run

# 3. 旧中文布局项目：迁移到英文布局（旧线名映射成 ASCII，可重复）
python sync.py <项目>/ --migrate-legacy --rename-line "L06-太阳系3D=L06-solar3d"
#    迁移后把旧中文目录（闸门/、工作台/、工作流文档/、调研/…）移入 _legacy_backup/<时间戳>/
python sync.py <项目>/ --migrate-legacy --rename-line "L06-太阳系3D=L06-solar3d" --remove-legacy

# 4. 自检迁移与跳过规则
python sync.py --selftest
```

同步会覆盖 `gates/`、`workbench/_template/`、`docs/`、`scripts/` 下的同名文件；`research/` 只补缺的文件，不覆盖已有数据。

不同步各项目自己的台账与运行日志：`gates/engineering/`、`gates/usage/`、`gates/overfit/`、`gates/pending/`、`research/evidence/audits/`；这些目录也已加入 `.gitignore`，主仓库不会携带任何项目的台账或 `lite-trial` 样例日志。

旧布局迁移（`--migrate-legacy`）会：改名目录与文件（`闸门/工程/验证-<线>.json` → `gates/engineering/testplan-<线>.json`、`工作台/<线>/卡片` → `workbench/<线>/cards`、`工作流文档/工作流说明.md` → `docs/workflow.md`、`调研/` → `research/`、`计划/` → `plan/` 等）；改写配置与阶段文件里的 `line` / `inventory` 目录名 / 日志路径；已存在的目标文件不覆盖；旧线名含非 ASCII 时给出警告，用 `--rename-line 旧=新` 指定新名。迁移只搬内容，旧闸门记录仍会因闸门代码指纹变化标「过期」，属正常换代。

## 起一条新工作线

```bash
# 1. 脚手架建线（复制 workbench/_template，写 line / profile / since）
python gates/cli.py flow init --line <line> --profile engineering-lite
#    --profile 省略时默认 engineering-lite；线名仅 ASCII（字母/数字/下划线/连字符）
#    会随线复制一份 workbench.py（供 workbench.py status/next 用）；flow 编排只借用
#    workbench/_template/workbench.py，不依赖各线那份，升级模板后无需逐线同步

# 2. 推进（engineering-lite 默认两段两闸）
python gates/cli.py testplan init --slug <line>
python gates/cli.py flow run --line <line>
python gates/cli.py flow status --line <line>
```

按改动大小选 profile：纯文档/调研不上闸；纯视觉/小修 `engineering-lite`（S0 实现 → S1 交付，testplan 真跑 + release `--lite`）；接口/契约/数据边界/物理/存档等对外部可观察行为负责的改动才用 `engineering` 完整七闸。

`engineering-lite`（S0 实现 → S1 交付）走完两段的顺序：

```bash
python gates/cli.py testplan init --slug <line>     # 填 cases：criterion + cmd（真会执行）
python gates/cli.py flow run --line <line>          # 真跑 testplan check，回填 exit/out/ran_at
python gates/cli.py flow advance --line <line> --to S1 --note "验证通过，进交付"
python gates/cli.py release init --slug <line>      # 填 change_scope / verification / rollback
python gates/cli.py flow run --line <line>          # 真跑 release check --lite
python gates/cli.py flow status --line <line>       # 末段必过闸 exit 0 即收口
```

`flow record` 只用于手工闸（如研究线的 check / answer / model）；`testplan`、`release` 这类有自动命令的闸必须 `flow run` 真跑。`flow advance` 前进或 `--force` 强推都必须带 `--note`（至少 4 字）写切段理由；回退放行。

## 自检

```bash
python gates/cli.py selftest
```

- 共 33 项：研究线证据闸 28 项 + 工作流基础 5 项（工作流编排、工作台守卫、用法闸门、过拟合闸门、工程线四道清单闸）。
- 末行输出「共 N 项：通过 X，失败 Y」；新增检查后 N 应随预期增加，N 未变或出现「未自检」说明新增项未注册/被跳过。
- 自检依赖仓库里的 `research/` 夹具（样例卡片、精读凭证、全文）与 `gates/evidence/_fixtures/`。
- `gates/evidence/` 被删掉时研究线 28 项自动跳过，只跑基础 5 项（只装工程线的项目）。

## 同步后注意

同步会改写目标项目的 `gates/`，已记账的闸门会因闸门代码指纹变化标「过期」，需按 `flow status` 提示重跑；项目自己的 `workbench/<line>/`、`research/` 数据与 `gates/` 下各台账目录不受影响（台账与 `research/evidence/audits/` 不同步）。

仓库内容指纹（只对 `testplan` / `release`）覆盖仓库运行内容：排除 `.git`、`node_modules`、`research/`、`_tmp/`、`workbench/`、`gates/` 与任意层 `__pycache__`，并遵循 `.gitignore`；默认另外只排除根 `README.md` 与主仓库工作流文档（`docs/workflow.md` 与 `docs/workflow/` 子树、`docs/design-principles.md`、`docs/workflow-overview.png`、`docs/gate-workflow.png`），其余 Markdown（提示词 / 文章 / 样本）与 `docs/` 下的网页（如 `docs/index.html`）改了会让旧记录过期。项目自己不想触发过期的路径写在 `workbench_config.json` 的 `repo_fp_ignore`（如 `["docs/", "*.min.js"]`），临时产物优先放进 `.gitignore`。

## 许可

本项目采用**双许可**：

- **开源许可**：[AGPL-3.0](LICENSE)（GNU Affero General Public License v3.0），个人、开源项目及可履行 AGPL 开源义务的使用直接适用；
- **商业授权**：闭源分发、SaaS 对外服务或不能遵守 AGPL 开源义务的商业使用，需另行取得商业授权，条款与申请方式见 [LICENSE-COMMERCIAL.md](LICENSE-COMMERCIAL.md)；商业授权联系：jiking160@163.com。
