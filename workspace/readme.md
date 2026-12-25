# 你的本地工作区

双击根目录的“打开闲置智能”或运行 `python idle.py board` 刷新[成果与任务](reports/index.html)，不会开始研究。需要推进时明确告诉 Agent 读规则开始工作。可以把一条想法写成 Markdown 放入 inbox。文件第一行可写 `# 标题`，用文件名前缀选择方向，如 `insight-效率.md`，省略时归入 research。也可以放入 [各方向](../tracks/readme.md) 示范的 JSON。

- inbox 保留你的原件。改变内容会产生新候选，原记录保留。只接收无符号链接、无硬链接的普通 UTF-8 文件。
- state.sqlite3 存状态、证据、反馈与历史。不要手动编辑。用 `python idle.py backup` 生成可校验副本。
- reports 保存可重新生成的看板、交接单、[知识地图](reports/research-map.html)、[周报](reports/research-week.html)和[月报](reports/research-month.html)。本周的新交付可在看板展开，周报和月报展示上一个完整自然周期。手改会被覆盖。请用 `note` 添加新发现。
- history 保存你用 `snapshot` 创建的本地 Git 历史。demo 是隔离演示区。
- [rounds](rounds/readme.md) 按日期保存真实轮次的材料、脚本、补丁和结论。单独保管，SQLite 备份不包含这些独立文件。

这些数据默认不进入项目 Git。备份和历史都可能含私有内容，换机时单独保管。

## 保存一轮成果

个人看板顶部会出现最近一份轮次报告。日期目录按 `YYYY-MM-DD` 命名，同一天第二轮用 `-02`。放入 readme.md 和 agent.md，想在看板直达时再准备离线 index.html。其余材料按业务线命名，如 research-frames.csv，使用 bounty、opensource、research、insight 之一和连字符开头。支持小写字母、数字、短横线和下划线，扩展名为 md、txt、patch、py、csv 或 json。

归档前先检查目录无私密凭据。每轮最多 64 份普通 UTF-8 文本，沿用单文件输入限制，默认 256 KB。请勿放链接或子目录。运行 `python idle.py snapshot --round 2026-12-19`，命令逐份比对 Git 中的字节。若上次归档中断，下次只接管与当前生成内容完全一致的残留；发现人工修改会拒绝覆盖。需要恢复时，从 `history/rounds/日期` 复制到新的空目录再核对。保持 history 里的原件不变。
