# 闲置智能 · Idle Intelligence

把空闲额度用在可以留下证据的问题上。你只需决定方向和是否对外发布，负责人负责立项、验收和终止。默认离线，不常驻，不读取账户余额，不替你付费或发布。

**科研主线是单帧光学图像中的微弱信号定位与分离。** 想知道哪些问题值得研究、哪些结果值得阅读，先看[访谈结论的一分钟版](tracks/research/selection.md)。选题评分、证据记录和知识整理都由 Agent 负责。

**第一次用，双击 [看演示.cmd](看演示.cmd)**。它在隔离区跑通四条线，模拟审核，打开[演示看板](workspace/demo/reports/index.html)。演示中的金额、数据和意见不进入个人记录。

**想看结果时，双击 [打开闲置智能.cmd](打开闲置智能.cmd)**。它从本地记录重建并打开[个人看板](workspace/reports/index.html)。收件、排队执行和研究由独立的手动工作会话触发。点开“值得你读”查看交付，点“课题与知识地图”查看方向、暂停依据和证据关联。周报与月报也可从看板直接打开。

## 留给 Agent 的工作

要让 Agent 开始工作，可以直接说“读项目规则，开始工作。这次 25 分钟后暂停，先看单帧弱光定位和分离”。时间、任务、成果、模型与已知余额等暂停条件只用于这次会话。Agent 按 [负责人手册](agent.md) 选择下一步，保留会话总预算和恢复条件。打开项目、只读规则或看简报时，任务进度保持原样。

也可以自己把材料放入 [workspace/inbox](workspace/inbox/)。直接放 Markdown 想法，或从下表取一份 JSON 换成你的数据。相同内容重复运行不会新建任务。

| 方向 | 交给它什么 | 拿回什么 |
| --- | --- | --- |
| [悬赏](tracks/bounty/readme.md) | 挂牌与付款条件、竞争依据 | 先判断是否值得投入。概率和工时有依据时可估值 |
| [开源](tracks/opensource/readme.md) | 本地 Git 仓库或文件清单 | 断链位置与候选补丁，保留原工作树 |
| [研究](tracks/research/readme.md) | 科研问题、已知证据、预算或配对数据 | 冻结立项、分层证据、科研课题池、知识地图与阅读稿 |
| [洞见](tracks/insight/readme.md) | 非政治现象、材料、解释和反例 | 三句草稿和待核查来源 |

## 在终端用

需要 Python 3.11 或以上，Git 功能需要本机 Git。无须安装 Python 依赖。在项目根运行以下命令。

```powershell
python idle.py doctor
python idle.py demo --open
python idle.py board --open
python idle.py next
```

| 目标 | 命令 |
| --- | --- |
| 只预览公开机会，不入库 | `python idle.py collect all --preview` |
| 给已立项、尚未执行的自由题补充材料 | `python idle.py prepare 2 data.json --by codex`，文件只包含该方向的 data 对象 |
| 查公开机会，每条线最多两项 | `python idle.py collect all --count 2` |
| 只收科研候选 | `python idle.py collect research` |
| 用不同关键词预览科研候选 | `python idle.py collect research --preview --query "single frame optical faint signal"` |
| 检查当前仓库 HEAD 中的文档 | `python idle.py scan .` |
| 添加自由题 | `python idle.py add insight "为什么提效后仍然忙"` |
| 本次只给 5 分钟预计注意力 | `python idle.py run --minutes 5` |
| 本次批次最多 45 秒，处理指定任务后停 | `python idle.py run --seconds 45 --until-task 2` |
| 查看任务及过程 | `python idle.py show 1` |
| 暂停、恢复 | `python idle.py pause 1` / `python idle.py resume 1` |
| 看高价值交付、标为已读 | `python idle.py inbox` / `python idle.py read 1` |
| 查以前的失败或观察 | `python idle.py search "基线"` |
| 看投入、收益与判断偏差 | `python idle.py stats` |
| 看反馈、用量登记和阶段分布覆盖率 | `python idle.py stats --coverage` |
| 查看全部命令和参数 | `python idle.py --help` / `python idle.py plan --help` |
| 解释任务排序、预算和停滞原因 | `python idle.py next --explain` |
| 查看课题与恢复依据 | `python idle.py research pool` |
| 查看长期资源目标及实际登记占比 | `python idle.py stats --allocation` |

`run --until-deliveries` 只用于观察其他进程并发登记的新交付；普通单进程 `run` 不会产生交付。常规停止条件用 `--seconds` 或 `--until-task`。

退出码：`0` 表示成功，`1` 表示业务、配置、I/O 或数据库错误，`2` 表示命令行参数语法错误，`130` 表示中断。全局参数 `--home` 必须放在子命令之前，例如 `python idle.py --home 路径 board`。

`collect` 主动查询公开源。悬赏和开源来自 GitHub Issues，科研默认从 OpenAlex 查 `weak optical signal detection`，洞察从 Hacker News 近七天的科技讨论初筛。只存线索与来源链接，入选前由负责人复核原文和范围。连接失败时仍可查看已有记录。

## 给简单任务分配模型

任务处于“待交接”或“待独立审查”时，用 `python idle.py assist 1 --excerpt excerpt.md` 预览这次可以发给 Step 5 的脱敏片段。自动发送默认关闭。仅在专用 ACP profile 已确认零工具、且本次授权和免费额度已核实的情况下启用 `roles.allow_send`，再用 `python idle.py assist 1 --excerpt excerpt.md --send` 调用一次。回复只写入产物或独立意见，失败时保留待办。

`--to gpt-6-luna`、`--to neon` 和 `--to helium` 生成手动交接文字。调用前核实范围与免费额度，使用 `--excerpt FILE` 仅预览已脱敏的单条材料。执行者按 [项目规则](CLAUDE.md) 和 [公共引擎的交接说明](idle_intelligence/readme.md) 操作。

## 如何判定成果

1. PI 写下问题价值和可失败的验收条件。科研立项还需 [选题评分与冻结条件](tracks/research/readme.md)。任务先按阶段排队，阶段相同时考虑预期价值、成功概率、长期投入目标、配置权重和预计投入。科研、洞察、开源、赏金的长期资源目标为 80%、10%、5%、5%。
2. 结构化材料走本地 Python 处理器。自由题生成交接单，实际执行者交回产物后，另一位验证者登记实测文件。独立审查者还要评估反例、真实性和局限。
3. PI 终审。可以交付、提出一次新路线或记录原因后终止。复核失败不能交付。挽救会保存旧版本并清空旧审批。已交付和终止任务都留在库里。
4. 终审可用 `--headline` 提炼结论、`--value` 重新评级。默认评级 4 或 5 的已交付结果进入未读区。反馈用唯一凭据去重，收入以实际到账为准。绩效仅按已登记的投入计算，未记录的 Token 与时间不当成零消耗。

角色由本地操作人如实署名，系统检查署名分离和产物版本，不验证现实身份。程序复算不证明创新，人工上传的复核记录也不代表系统亲自重跑了外部实验。

## 保存与恢复

- 代码在项目 Git 仓库。没有自动 push、发 PR 或向外发布。真实任务的补丁、脚本和逐项数据在本机 [轮次记录](workspace/rounds/readme.md)，换机时单独保管。
- `python idle.py snapshot` 把交接单写入独立的本地 Git 历史，重复保存不制造空提交。用 `python idle.py history` 查看，或用 `git -C workspace/history show HEAD:task-0001.md` 阅读旧版。快照含私人内容，不要添加远端。
- 有真实轮次时，个人看板顶部可打开最新的本轮报告。运行 `python idle.py snapshot --round 2026-12-19` 可把该日期的脚本、补丁、数据表和报告一起保存在 `workspace/history/rounds/` 下。重复运行会核对副本。若原件有变化，会指出差异文件并保留历史。更正材料时另用日期后缀如 `-02`。详见 [工作区](workspace/readme.md)。
- `python idle.py backup` 生成经完整性校验的 SQLite 副本。换机时把副本复制为**新空工作区**的 state.sqlite3，再用 `python idle.py --home 路径 board` 重建报告。原始 inbox 文件单独保管。
- `python idle.py backup --check 备份文件` 可只读预检任意备份的 SHA-256、SQLite 完整性、外键、版本、结构和记录数量，不会修改备份或目标工作区。本程序生成的备份会转换为独立单文件；外部 WAL 模式文件需先 checkpoint 再预检。inbox 与 rounds 不在数据库备份内。
- 关机或中断后再次运行 `run`，从最近保存的阶段继续。单步尚未完成时会重新计算该步。

## 边界与维护

[项目规则](CLAUDE.md) · [配置](config/readme.md) · [业务线](tracks/readme.md) · [工作区](workspace/readme.md) · [引擎](idle_intelligence/readme.md) · [测试](tests/readme.md)

默认单个 CLI 批次最多 4 项、一个执行者、预计 12,000 Token 和 20 分钟人工注意力；时长默认 30 分钟，且 30 分钟是固定上限，不能通过配置调大。阶段间检查时间、磁盘、20 GiB 工作区上限和可用内存。支持读取内存的主机低于 1 GiB 可用内存时暂缓。CPU、内存百分比、GPU 与电源状态需由 Agent 遵循 [资源规则](CLAUDE.md) 主动限载，平台余额只按已核实的实际值判断。研究会话通过手动指令开始，关闭后无项目服务常驻。
