# 3.17–3.18 论文闸门与论文五段闸

> [← 返回闸门体系索引](../README-gates.md)

### 3.17 论文闸门（`paper_gate.py`，2026-12-13）

前面各层管「一条结论 / 一个片段」；这一层管**成稿**：正文里的每个 `[n]` 角标，能不能回溯到已过答案闸的断言；参考文献与正文是否闭环；结构是否够投稿门槛。

```bash
python gates/cli.py paper --file manuscript.md --claims draft.json
python gates/cli.py paper --file 稿件.docx --claims draft.json
python gates/cli.py paper --file manuscript.md --structure-only
```

**硬伤（exit 2，不得投稿）**

1. 带 `[n]`/`【n】` 角标的句子，在 claims.json 里找不到对应断言（2-gram Jaccard < 0.5）。句内显式写「未核」可放行。
2. 对应 claim 没过 `answer` 闸（卡片未精读 / 引用非原文 / 数字不在引用里）。
3. 正文数字与 claim 的 `numbers` 不一致。
4. 参考文献编号不连续、正文角标指向不存在的条目、条目从未被正文引用（孤儿）。
5. 正文有角标却没给 `--claims`，引用无法回溯。

**提醒（exit 3，不改不许宣称「符合学报要求」）**

题名 >25 字；中文摘要不在 280–320 汉字；摘要出现「本文 / 作者」；关键词不在 3–8 或中英数量不一致；图 >6 幅或图/表编号跳跃；参考文献缺类型标识；无角标的绝对化措辞（首次 / 最优 / 全面 / 所有 / 导致 / 证明）。

**口径与边界**

- 摘要字数默认 280–320（模板口径「约 300 字」）；线上《投稿须知》写 200 字，两者冲突 ⇒ 用 `--abstract-min/--abstract-max` 显式选口径，不静默取一个。
- 只认文本角标 `[n]`。docx 里的**上标数字**抽成纯文本后没有括号，正文引用闭环会退化为「未检测到角标」提醒；精排稿需先导出带 `[n]` 的 Markdown 草稿再跑。
- 引用回溯是**字符级近似**（2-gram Jaccard），不是语义判定；改写幅度大的句子会被判「找不到对应断言」，此时应改 claims 的 `text` 使其与正文一致，而不是放宽阈值。
- 它不判断论文本身对不对、创新够不够；只保证「写进稿子的每个外部断言都能回溯，结构门槛没漏」。

### 3.18 论文五段闸：成稿只是最后一段（方向稿，2026-12-13）

论文不是「一条命令」，而是五个阶段。`paper` 只覆盖 S3；**S0–S2 没有 ✅ 记录，不许进 S3**。

| 阶段 | 回答的问题 | 入口 | 通过判据 | 不过怎么办 |
|---|---|---|---|---|
| S0 选题 / 检索 | 值不值得做 | `preflight` → `search` → `下载闸门` → `pipeline` → `status` | 不撞车；全文 ≥20000 字符；缺口/覆盖率有记录 | 换题或缩范围，不许先写稿 |
| S1 研究 / 实验 | 结论硬不硬 | `premise` → `usage` → `overfit` → `model check` → 实验 | 承重前提无 ⛔；社区基线 ≥2 条独立来源；调参与评估分离；有负控制 | 回设计，补实验；不许用措辞绕过 |
| S2 回溯 / 审计 | 敢不敢写 | `deepread` → `ready` → `check` → `arith`/`values` → `answer` / `rag` / `entail` → `council` / `oppose` | 关键断言 exit 0；审计记录可复现；反对票逐条回应 | 回 S1；删断言、降范围或补证据 |
| S3 成稿 | 有没有粉饰 | `paper --file 稿件 --claims draft.json` | exit 0；提醒清零 | 改稿，不改判据 |

三条硬约定：

1. **顺序不可跳**。S2 不过就进 S3，等于把「未核实」排版成论文；S1 不过就进 S3，成稿闸也查不出来——它只看「稿子与 claims 是否一致」，不看「claims 值不值钱」。
2. **成稿闸不产生价值**。它防的是「引用错、数字漂、结构漏」，不是「研究浅」。结论硬不硬由 S1 的实验设计和 S2 的回溯决定。
3. **返工是正常阶段，不是失败**。S3 打回 S1/S2 时，先改研究或证据，再改文字；`paper` 的提醒项不许靠调低 `--abstract-min` 之类参数消掉。

当前实现状态：编排入口已落地 —— `python gates/cli.py flow status|run|record|advance`（`gates/flow.py`）。它只做四件事：读阶段与库存、跑本段可自动化的闸门、把真实执行的命令 + 退出码 + 输出尾写进 `workbench/<line>/stage.json` 的 `gate_records`、按工作台守卫 + 本段必过闸放行。**不替代任何闸门、不判研究价值**。必过闸门：S0=`preflight`｜S1=`premise`/`usage`/`overfit`｜S2=`ready`/`answer`｜S3=`paper`；全部 exit 0 才允许 `advance`，`--force` 只跳阶段、不伪造闸门结论。阶段记录是审计凭据，不是证据本身；引用其中的数字仍要按 §9 带命令、n、口径。

2026-12-14 补三件事（都是记账层的，不加新判据）：

- **指纹 / 过期**：每条记录写 `fp`（`gates/**/*.py` 整体 sha + 该闸门输入文件的 sha256）。之后代码或输入被改/删/换，这条记录显示 `⚠️ 过期`，不算通过，必过闸会被 `advance` 拦下，必须重跑再记账；老记录没有 `fp` 不判过期，但也不能假装它现在仍成立。
- **原始日志**：`run` / `record` 把完整输出落盘到 `research/evidence/audits/<线>/<日期>/<闸门>-<时分秒>.log`，台账只存摘要 + `log` 路径，`flow status` 逐条显示。
- **未结事项**：`flow status` 末尾单列所有 `🟡不足 / 🔴拒绝 / ⚠️过期` 记录（含非必过闸），提醒「不算收口」；非必过闸的 exit 3 不再静默留在台账里。

`answer` 的 claims 另加了 `stance`（默认 `supports`；`refutes`/`partial`/`conditional`/`insufficient`/`mixed`），反驳与证据不足会单独警示、不得当支持使用，未知取值直接拒（exit 2）。

2026-12-22 加 `profile`（按截图拆分：研究线 / 工程线 / 混合，**按阶段切换而非按项目切换**）：

| profile | `gates_for` 返回 | 必过闸 |
|---|---|---|
| `research`（默认，缺省即此） | 上面 15 条 | S0 `preflight`｜S1 `premise`/`usage`/`overfit`｜S2 `ready`/`answer`｜S3 `paper` |
| `engineering` | 复用两类都成立的 3 条 + 工程专属四道清单闸 | S0 `spec`｜S1 `usage`/`overfit`/`contract`｜S2 `selftest`/`testplan`｜S3 `release` |
| `engineering-lite` | 小改动短路径：`testplan`（真跑）+ `release` 简版（`--lite`） | S0 `testplan`｜S1 `release` |
| `hybrid` | 按 `phase_profile` 逐段取 research 或 engineering | 逐段同上 |

- 共享的是**底座**（指纹过期、收口记录、日志、`stage_guard`），不是门槛尺度：开题撞车 `preflight`、精读凭证、claims 闭环、`paper` 这些研究专属闸不搬到工程线。
- `engineering` 的阶段骨架仍是 S0–S3 四段；**默认段名已按 profile 内建**（2026-12-27 起）：`engineering` 为 需求 / 实现 / 验证 / 交付，`engineering-lite` 为 实现 / 交付（两段）。显式写 `stages` 时以 `workbench_config.json` 为准。
- **工程线四道清单闸**（`gates/engineering_gate.py`，档案在 `gates/engineering/`：`spec-` / `contract-` / `testplan-` / `release-<slug>.json`），只查机械完整性：
  - `spec`（S0）：问题、需求、约束、验收判据、非目标；
  - `contract`（S1）：接口清单（名称/形状/调用方）、兼容策略；`breaking=true` 必须写迁移步骤；
  - `testplan`（S2）：每条验证对应一条验收判据 + 一条命令；`check` 真跑命令并把 `exit`/`out`/`ran_at` 回填台账（exit 非 0 不算验证，缺 `ran_at` 即手填、不算）；
  - `release`（S3）：影响面（改了什么 + 受影响面）、验证证据（同 `testplan` 真跑回填）、回滚（触发条件 + 步骤）、发布后检查项、复盘；`--lite` 简版不要求发布后检查与复盘（`post_checks` / `review` 可留空，只给 🟡 提示；正式发布去掉 `--lite` 补齐）。
  缺任一项 ⇒ exit 2；只有 1 条验证 ⇒ 🟡 提醒（不拦）。
- **空集合 ≠ 通过**：任何一段在所选 profile 下没有必过闸时，`flow status` 标出、`flow run` 提示、`advance` 拒绝（exit 2），除非 `--force --note`。这是安全网，防止「拆出 profile 后必过集合为空 ⇒ 无条件放行」。
- `gate_state` 现在把 `exit 1` 也判为 `🔴 拒绝`（`ready` 拒卡走 exit 1，原先显示 `❔ 未判定`）。
- 末段门槛（`require_manuscript` / `final_evidence_min`）在 `workbench_config.json` 省略时按 profile 取默认：研究线 `true/1`，工程线（含 hybrid 末段划给工程线）`false/0`；模板不再写死这两个值。
- `flow status` 会标出「没有必过闸的段」，`flow run` 跑空段时同样提示；这些段 `advance` 一律拦。

2026-12-27 工程线补四件事（回应「8 道必过闸没有一道会跑项目自己的测试」）：

- **验证是真跑，不是真填**：`testplan` / `release` 的 `check` 把台账里登记的命令逐条真实执行（相对仓库根、shell 语义），`exit` / `out` / `ran_at` 由脚本回填进台账；audit 查 `ran_at`，手填的退出码不算。单条命令超时按 `--timeout`（默认 600s）中止，记 `exit 124`。`flow run` 走同一条路（工程闸的命令就是 `check`）。
- **仓库内容进指纹（只给真跑命令的 `testplan` / `release`）**：这两个闸记账时 `fp` 多一个 `repo` 字段——全仓库文件的**路径 + 内容哈希**，**不带 git `HEAD`**（只提交不改内容不变，改内容无论是否提交都过期）；相对全库目录遍历优先用 `git ls-files -co --exclude-standard` 取已跟踪+未忽略文件，遵循 `.gitignore`，忽略的产物/日志/`.venv`/子目录 `node_modules` 不计入，无 git 时退回遍历。只排除仓库根下的 `research/`、`workbench/`、`gates/`、`_tmp/`、`node_modules/`、`.git/`，任意层 `__pycache__/`，以及**确定的说明文档**（根 `README.md` 与主仓库带下来的工作流文档：`docs/workflow.md` 与 `docs/workflow/` 子树、`docs/design-principles.md`、`docs/workflow-overview.png`、`docs/gate-workflow.png`）；其余 Markdown（提示词 / 文章 / 测试样本）与 `docs/` 下的网页（如 `docs/index.html`）都算运行内容，改了必须过期；项目自定义忽略写 `workbench_config.json` 的 `repo_fp_ignore`（`dir/` 前缀、含 `* ?` 通配符、无 `/` 匹配任意层文件名、其余精确路径；只影响新记账的记录）。嵌套的 `src/research/` 照常计入。测试通过后再改项目代码，旧记录 ⚠️ 过期，必须重跑；排除根下 `gates/` 是为了不让 `check` 回写台账把别的闸打成过期。`preflight` / `spec` / `contract` 等前期清单闸与研究闸不带仓库指纹，只按输入指纹过期。
- **release 可复用验证矩阵命令**：`gates/engineering/release-<slug>.json` 加 `"verification_from": "<testplan slug>"`，`release check` 自动从 `testplan-<slug>.json` 的 `cases[].cmd` 取命令真跑并回填 `verification`（每次 check 重新同步，不漂移）；`verification_from` 指向缺失台账或无可用命令 → 直接 exit 2。
- **S1（实现）收尾自查提示**：`engineering` 线当前在 S1 时，`flow status` 与 `flow advance` 会提示对照 `gates/engineering/spec-<线>.json` 的 acceptance 逐条确认已实现（只提示不拦截；`engineering-lite` 的 S1 是交付，不提示）。
- **`flow record` 只接受手工闸**：有自动命令的闸（`spec` / `contract` / `testplan` / `release` / `selftest` 等）调用 `flow record` 一律拒绝（返回 2），必须 `flow run` 真跑；不能靠手写 `--out` 绕过。
- **usage / overfit 可声明不适用**：`workbench_config.json` 加 `waivers` 字段，理由 ≥10 字才算数；声明后该闸降为非必过，`status` 显「➖ 不适用」而不是 ✅，必过集合不含它。只有 `usage` / `overfit` 可 waive；`spec` / `contract` / `testplan` / `release` / `selftest` 等硬闸写 waiver 会被忽略并提示，仍按必过处理。理由过短仍按必过处理并提示。适用于「本次不调参、不选模型、不引入新方法」的小改。
- **engineering-lite 短路径**：小改动不必套全套 7 闸——默认两段（S0 实现 / S1 交付）、两道必过闸：`testplan`（真跑）+ `release --lite` 简版（变更说明 / 影响面 / 验证证据 / 回滚，不要求发布后检查与复盘）。只适合表现层 / 小改动；涉及接口、契约、数据边界或绑定的改动改用 `engineering`，`flow status` 会给出该提示。
- **默认阶段名按 profile**：`engineering` 默认 S0 需求 / S1 实现 / S2 验证 / S3 交付，`engineering-lite` 默认 S0 实现 / S1 交付；任务类工作流与闸门线不再共用「检索 / 成稿」这套研究叫法。

2026-12-28 工程线瘦身与收口提示（演练后清理卡点）：

- **工程线不再设撞车闸 `preflight`**：两次演练下来工程线填研究式字段（命题/检索式/库/命中/头目）只能「未检索、结论不确定」，是走形式。`ENGINEERING_STAGE` 去掉 `preflight`，`engineering` 必过闸从 8 条变 7 条，S0 需求只剩 `spec`；`research` 线仍保留 `preflight`（真查文献撞车），`hybrid` 的 S0 划给研究线时也用得到它。
- **末段收口提示**：当前阶段已是末段且必过闸全 exit 0 时，`flow status` 改提示「末段必过闸已全部 exit 0：本线在 Sx 收口，没有下一段可进」，不再诱导去 `advance` 一个不存在的下一段。
- **模板不再写死 `stages` / `final_stage` / `hints`**：之前复制模板后显式写死的 research 段名会盖掉 `profile` 默认，必须手动删键；现在模板只留 `profile`，复制后改 `profile` 即生效（`DEFAULT_CFG` 里仍是 research 默认）。已在 `gates/flow.py` 自检里补「engineering 不含 preflight」。数据台账：既有 `gates/engineering/spec-*.json` 与 `research/_litcheck/preflight/*.md` 不删，留作历史。

2026-12-28 实际使用反馈后的完善：

- **`flow advance` 前进必须写理由**：前进（含 `--force`）要求 `--note` 至少 4 字，否则 exit 2；回退放行、可不写。避免切段流水里出现无理由的空 note。
- **lite 适用面提示**：`profile=engineering-lite` 时 `flow status` 多一行提示——两闸只适合表现层 / 小改动，涉及接口、契约、数据边界或绑定改用 `engineering`（spec / contract 先行）；`release --lite` 的警告明确 `post_checks` / `review` 可留空、正式发布去掉 `--lite` 补齐。
- **同步与迁移**：`sync.py` 新增 `--migrate-legacy`（旧中文布局 → 英文布局，改写 `line` / `inventory` / 台账 `slug` / `verification_from` / 日志路径）、`--rename-line 旧=新`（旧线名改 ASCII，可重复）、`--remove-legacy`（旧目录移入 `_legacy_backup/<时间戳>/`）、`--selftest`；同步跳过 `gates/engineering/`、`gates/usage/`、`gates/overfit/`、`gates/pending/`、`research/evidence/audits/`，主仓库不再携带 `lite-trial` 样例台账与日志。

2026-12-28 仓库指纹收窄（实测漏洞修复）：

- **不再排除所有 `.md` 与整个 `docs/`**：默认只排除根 `README.md` 与主仓库带下来的工作流文档（`docs/workflow.md` 与 `docs/workflow/` 子树、`docs/design-principles.md`、`docs/workflow-overview.png`、`docs/gate-workflow.png`）；`src/prompts/system.md`、`docs/index.html`、网站文章、测试样本等运行内容改了照样让 `testplan` / `release` 过期。
- **项目自定义忽略**：`workbench_config.json` 新增 `repo_fp_ignore`（字符串列表），支持 `dir/` 前缀、`* ?` 通配符（无 `/` 时匹配任意层文件名）与精确相对路径；忽略项随记录指纹写入 `fp.repo_ignore`，只影响新记账的记录。临时产物仍优先放进 `.gitignore`。

2026-12-30 真实使用反馈（L13–L17）后的减负：

- **release 复用 testplan 验证结果**：`testplan check` 真跑通过后写 `ran_fp={repo, repo_ignore, cmds_sha, results_sha}`（`repo_ignore` 记下该线 `workbench_config.json` 的 `repo_fp_ignore`，与 `flow` 记账的仓库指纹同一套忽略项）；`release check`（含 `verification_from`）发现忽略项、仓库内容指纹、命令清单与结果摘要 `results_sha`（`cmd`/`exit`/`out`/`ran_at`）都没变、且来源逐条有 `ran_at`/整数 `exit` 时，直接复制结果并打印 `♻ verification_from=... 复用 N 条（不重复执行）`，不再整套重跑 7 条命令；忽略项、仓库内容、命令或结果任一改了、无 `ran_fp`、旧版缺 `results_sha`、命令文本不一致则照旧重跑。`engineering_gate.py selftest` 49 项。
- **usage 自造指标不再逐字匹配**：`metric_provenance.from=invented` 的指标名出现在 `deviations[].what/why/evidence` 任意位置即算说明（大小写不敏感），或在 deviation 里用 `metric` / `metrics` / `for_metrics` 显式列出；只要 `my_approach`、五问、偏离理由仍齐全，硬约束不变。`usage_gate.py selftest` 11 项。
- **`flow init --line <新线> [--profile p]` 脚手架**：从 `workbench/_template` 复制新线并写好 `line` / `profile` / `since`（`--profile` 省略默认 `engineering-lite`，即小改动默认短路径；`engineering` 留给接口/契约/数据边界/物理/存档类改动；纯文档/调研不上闸）。线名仅 ASCII，线已存在直接拒绝，不改已有线；`workbench.py` 仍随之复制一份，但 `flow` 本身只借用 `workbench/_template/workbench.py`，各线那份仅用于 `workbench.py status/next`。
- **未做（按冻结原则）**：`stage.json` 瘦身（改数据结构会影响历史记录与自检，仍保留审计流水，完整输出只落 `research/evidence/audits/`）；事实源脚本生成骨架（spec/contract 与 release/usage/overfit 的口径不同，脚本无法判断新判断，暂不做）；视觉门/visual-fix profile（新增闸门，先用截图目检 + `testplan` 断言兜住，待真实试用有数据再定）。

现有 S2 审计产物（原位保留，未搬动）：

- `_tmp/real50.json` + `_tmp/real50_map.json`：50 条精读 claim 的蕴含审计样本与人工复核映射；
- `_tmp/rag_real_chunks.jsonl` + `_tmp/rag_real_draft_all.json`：5 个真实问题的片段与草稿；
- `_tmp/entail6.json`：Q2 定向的 6 条；
- 一次性构建/解析脚本：`_tmp/build_real50.py`、`_tmp/parse_real50.py`、`_tmp/rag_real_test.py`。

这些是**审计记录**，不是证据本身；引用其中的数字仍要按 §9 带上命令、n、口径。后续若做工作台，建议整体迁到 `research/evidence/audits/` 并按日期归档，迁移时同步改本表路径。
