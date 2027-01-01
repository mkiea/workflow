# 4.5–4.6 推进守卫、记账与指纹

> [← 返回工作流说明索引](../workflow.md)

### 4.5 推进守卫

推进由 **工作台阶段守卫** 与 **`flow advance` 的闸门检查** 双重把关：

1. **一次只进一段**：跨段前进被拦；确需跳段必须 `--force` 且 `--note` 写理由。
2. **前进必须写理由**：任何前进（含 `--force`）都要 `--note`，至少 4 字；回退放行、可不写。
3. **前一段必须有收口记录**：前进时前一段 `gate_records` 为空，不让进下一段。
4. **进末段门槛**：研究线默认要求稿件存在，且 claims 台账至少 1 条 `level=evidence`；工程线与 engineering-lite 默认不要求稿件、`final_evidence_min = 0`。
5. **回退放行**：往回切阶段允许，且不改历史记录；未知阶段直接拒绝。
6. **必过闸全部 exit 0 才放行**：本段必过闸必须全部为「通过」；「不足 / 拒绝 / 过期 / 未判定 / 未跑 / 缺输入 / 手工」都算未完成。
7. **空集合 ≠ 通过**：本段在所选 profile 下没有必过闸时，`advance` 拒绝。
8. **历史越段只提示**：检测到历史阶段没有收口记录只 warning，不自动补记录。
9. **`--force` 的边界**：跳过「一次只进一段」限制与「本段必过闸全部 exit 0」检查，但：
   - 必须配 `--note` 写理由；
   - 工作台守卫中的「前一段有收口记录」「末段稿件 / claims 门槛」仍然生效；
   - 不会写入、修改或伪造任何闸门记录。

### 4.6 记账与指纹

`gate_records` 是闸门结果的唯一账本；**没有记录就没有通过**。

一条记录包含：

| 字段 | 含义 |
|---|---|
| `at` | 记录时间（`YYYY-MM-DD HH:MM:SS`） |
| `gate` | 闸门 id |
| `name` | 闸门名称 |
| `cmd` | 实际命令（手工闸为提示命令或闸门 id） |
| `exit` | 退出码 |
| `auto` | 是否由脚本自动执行（`true` / `false`） |
| `ok` | 是否 `exit === 0` |
| `out` | 输出摘要（过长会截断，最多约 1200 字符） |
| `log` | 原始输出落盘路径 |
| `fp` | 指纹：`{ code, inputs, repo?, repo_ignore? }`（`repo` 只有真跑命令的工程闸 `testplan` / `release` 有；`repo_ignore` 为项目声明的忽略项） |

**指纹与过期**

- **代码指纹**：`gates/` 下所有 `.py` 文件按路径排序后整体哈希（取前 16 位）。闸门逻辑一改，旧记录自动标 ⚠️ 过期。
- **输入指纹**：闸门登记的关键输入文件逐个计算 sha256（取前 16 位）。输入一改或文件被删，旧记录自动标 ⚠️ 过期。
- **仓库内容指纹（只给 `testplan` / `release`）**：`fp.repo` = 排除根级目录后全仓库文件的**路径 + 内容哈希**，**不带 git `HEAD`**：只提交、内容不变时指纹不变（记录不过期）；改了内容无论是否提交、改过再改都会变。git 仓库用 `git ls-files -co --exclude-standard` 取「已跟踪 + 未忽略」文件，**遵循 `.gitignore`**（构建产物、日志、`.venv`、子目录 `node_modules` 等忽略文件不算）；没有 git 或不在仓库里时退回全目录遍历（按文件内容算）。**测试通过后再改项目代码，旧记录自动过期**，堵住「改了代码旧 ✅ 还挂着」的漏洞。只排除**仓库根下**的 `research/`、`workbench/`、`gates/`、`_tmp/`、`node_modules/`、`.git/`，任意层的 `__pycache__/`，以及**确定的说明文档**（根 `README.md` 与主仓库带下来的工作流文档：`docs/workflow.md` 与 `docs/workflow/` 子树、`docs/design-principles.md`、`docs/workflow-overview.png`、`docs/gate-workflow.png`）；其余 Markdown（如 `src/prompts/system.md`、网站文章、测试样本）与 `docs/` 下的网页（如 `docs/index.html`）都算运行内容，改了照样过期；嵌套在 `src/research/` 这类子目录里的代码照常计入。项目自己不想触发过期的路径写在 `workbench_config.json` 的 `repo_fp_ignore`（如 `["docs/", "assets/", "*.min.js"]`：`dir/` 按路径前缀、含 `* ?` 的通配符、无 `/` 时匹配任意层文件名、其余精确相对路径），生效于新记账的记录。`research/` 是证据日志，`workbench/` 与 `gates/` 是记账自写文件（stage.json、`gates/engineering/*.json` 台账会被 check 回写），不排除就会让闸门互相打成过期。前期清单闸（`spec` / `contract` / `usage` / `overfit` / `selftest`）和全部研究闸（含研究线的 `preflight`）不带仓库指纹：它们的记录只管「当时那份清单写过」，不该跟着项目代码改动一直变 ⚠️（台账本身改了仍按输入指纹过期）。
- 老记录没有 `fp` 字段时不判过期，但也不能假装它现在仍成立。
- 过期不算通过，`advance` 会被拦，必须重跑并写入新记录；旧记录保留用于追溯。

**原始输出与摘要**

- 完整输出落盘：`research/evidence/audits/<线>/<日期>/<闸门>-<时分秒>.log`（重名自动加序号）。
- 台账里只存摘要，不塞全文；`status` 会显示最近一条记录的日志路径。

**记录来源**

只允许两种：

1. 闸门真实执行结果（`flow run`）。
2. 人写的命令 + 真实输出（`flow record --out "…"`，仅限手工闸）。

不允许凭空写「已通过」三个字。`flow record` 只接受手工闸（无自动命令）；有自动命令的闸（如 `testplan` / `selftest`）必须用 `flow run` 真跑，`record` 调用即返回 `2` 并提示该闸的自动命令；`--out` 为空也直接拒绝。
