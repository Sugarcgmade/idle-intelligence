# 你的本地工作区

从项目根运行 `python idle.py run`，然后打开 [成果与任务](reports/index.html)。可以把一条想法写成 Markdown 放入 inbox。文件第一行可写 `# 标题`，用文件名前缀选择方向，如 `insight-效率.md`，省略时归入 research。也可以放入 [各方向](../tracks/readme.md) 示范的 JSON。

- inbox 保留你的原件。改变内容会产生新候选，原记录保留。
- state.sqlite3 存状态、证据、反馈与历史。不要手动编辑。用 `python idle.py backup` 生成可校验副本。
- reports 保存可重新生成的看板和交接单。手改会被覆盖。请用 `note` 添加新发现。
- history 保存你用 `snapshot` 创建的本地 Git 历史。demo 是隔离演示区。

这些数据默认不进入项目 Git。备份和历史都可能含私有内容，换机时单独保管。
