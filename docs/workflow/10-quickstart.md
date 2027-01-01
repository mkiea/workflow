# 7.1–7.4 快速上手：建线、日常循环、工程线、自检

> [← 返回工作流说明索引](../workflow.md)



## 7.1 新建一条闸门线

```powershell
# 1. 脚手架建线（复制 workbench/_template 并写好 line / profile / since；默认 engineering-lite）
python gates/cli.py flow init --line <line> --profile engineering-lite

# 2. 按本线补 workbench_config.json 的 inventory / hints（模板不写死 stages/final_stage/hints，改 profile 即生效）
#    也可手动 Copy-Item workbench/_template workbench/<line> -Recurse 后改 line/profile/since

# 3. 自检与看状态
python workbench/<line>/workbench.py --selftest
python workbench/<line>/workbench.py status
python workbench/<line>/workbench.py next

# 4. 看闸门工作流状态
python gates/cli.py flow status --line <线名>
```

分档用：纯文档/调研不上闸；纯视觉/小修 `engineering-lite`；接口/契约/数据边界/物理/存档走 `engineering` 完整七闸。先选低一档，拿不准或出问题再升档；不为轻量任务建完整任务树或补六份台账（三档划分与开销复盘见 §7.9）。

## 7.2 日常循环

```powershell
# ① 看：当前段哪些必过闸还没过
python gates/cli.py flow status --line <线名>

# ② 跑：自动执行本段可自动化闸门，逐闸记账
python gates/cli.py flow run --line <线名>

# ③ 记：手工闸由人写命令 + 真实输出
python gates/cli.py flow record --line <线名> --gate check --exit 0 --out "python gates/cli.py check --card A1.md --use ...；输出：... exit 0"

# ④ 进：本段必过闸全 exit 0 后切段
python gates/cli.py flow advance --line <线名> --to S1 --note "S0 收口：撞车检查通过，检索词与纳入排除已登记"

# ⑤ 返工：S2 发现问题退回 S1（回退放行，不改历史）
python gates/cli.py flow advance --line <线名> --to S1 --note "回溯发现数字与出处不一致，退回 S1 重做"
```

## 7.3 工程线

```powershell
# 建四道清单闸台账
python gates/cli.py spec init --slug <线名>
python gates/cli.py contract init --slug <线名>
python gates/cli.py testplan init --slug <线名>
python gates/cli.py release init --slug <线名>

# 填完逐项核查（testplan / release 会真跑台账里的命令并回填结果）
python gates/cli.py spec check --slug <线名>
python gates/cli.py contract check --slug <线名>
python gates/cli.py testplan check --slug <线名>
python gates/cli.py release check --slug <线名>

# 用 flow 统一推进
python gates/cli.py flow status --line <线名>
python gates/cli.py flow run --line <线名>
python gates/cli.py flow advance --line <线名> --to S1 --note "..."
```

工程线只需在 `workbench_config.json` 写 `"profile": "engineering"`：阶段名自动用 需求/实现/验证/交付，末段不再要求稿件；`usage` / `overfit` 不适用时写 `waivers`（理由 ≥10 字）。

小改动走短路径：`"profile": "engineering-lite"`——两段两闸（`testplan` 真跑 + `release --lite`），改完跑测试、写清变更说明与回滚就能交付。lite 只用于表现层 / 小改动；涉及接口、契约、数据边界或绑定的改动改回 `engineering`（spec / contract 先行），`flow status` 会给出这条提示；`release --lite` 对 `post_checks` / `review` 留空只给 🟡 提示，正式发布去掉 `--lite` 补齐。

## 7.4 自检

```powershell
python gates/cli.py selftest   # 一次跑完：工作流编排 / 工作台守卫 / 用法 / 过拟合 / 工程线四道闸 / 研究线证据闸（有 evidence 时）
```

`cli.py selftest` 已包含 `flow.py --selftest` 与工作台守卫自检，无需重复跑；只改某一模块时可单独跑对应 `--selftest`。
