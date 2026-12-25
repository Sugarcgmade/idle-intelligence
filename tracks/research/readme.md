# 科研工作流

只读成果可从[个人看板](../../workspace/reports/index.html)进入课题与知识地图、周报、月报。已验证读稿在任务报告中按 1 分钟、5 分钟和深入阅读展示。用户明确启动会话后，负责人按[选题与交付规范](selection.md)工作。

## 立项、验证和交付

下面的命令供 Agent 从项目根运行。[立项样例](assessment-example.json) 和 [验证样例](validation-example.json) 使用离线演示记录，真实立项时须换成实际证据、任务编号和署名。用户可运行 `python idle.py demo`，在隔离库体验完整流程。

```powershell
python idle.py add research "候选问题"
python idle.py plan 1 --by codex --why "若成立会改变哪个判断" --criterion "会推翻结论的条件" --assessment assessment.json
python idle.py run
python idle.py submit 1 result.md --by step-5 --summary "实际产物的摘要"
python idle.py verify 1 pass --by verifier --proof independent-check.md
python idle.py review 1 pass --by gpt-6-luna --note "实际独立审查的反例和判断"
python idle.py research evidence 1 validation.json --by codex
python idle.py decide 1 deliver --by codex --note "终审依据" --value 4
```

上例是科研自由题的命令顺序。各署名和文件由实际参与者填写，`pass` 依据实测复核与独立审查。结构化材料经 `run` 计算和复核后直接进入 `review`。实验要在立项时冻结样本、指标、对照、比较预算和停止条件，即使 `data` 用 `prepare` 在稍后绑定。既有未执行的旧立项可 `research assess ID assessment.json --by codex`。已经执行的旧材料可查看、复用或留档，新的可验证路线请另开任务。

| 立项文件 | 字段与作用 |
| --- | --- |
| 方向与风险 | `direction` 选 `deepen`、`new-route`、`cross-field`、`free`。`risk` 独立选 `steady`、`original`、`high`、`unknown`。 |
| 问题与来源 | `origin`、`contribution` 判断科学来源与贡献。`new-finding`、`new-method`、`new-theory` 必须同时把 `claims_novelty` 设为 true，并完成原文核查。理论驱动写 `derivation`，现象驱动写 `observation` 与 `competing`。写清预期认知变化 `change`、假设、基线、证伪和预算。 |
| 主线范围与前提 | `deepen`、`new-route` 要求 `scope` 中的 `single_frame`、`optical`、`position_and_separation`、`unknown_noise` 均为 true，承诺单帧、光学、定位与分离、噪声分布未指定。主线 `premises` 只可记录 `local-sparse` 和 `structured-background`。`premises` 总数最多 12 条；跨领域和自由探索按实际问题记录前提。 |
| 查重 | 三个领域各至少一条检索过程，`records` 总数 3–60 条。`status` 可为 `verified`、`no-match` 或 `unchecked`，`gap_state` 可记 `open`、`pending` 或 `answered`。已知充分答案时停止立项，待查结论不声明创新。 |
| 评分 | 分别填各维得分与理由。自由探索省略 `relevance`，其余满分 85 换算成百分制。`pi_override` 记额外取舍依据。 |
| 深度学习例外 | 仅 `free` 可填 `exception`，记录顶刊或顶会证据、与主业高度相关的证据、正式发表原文和发布日期。正式发表到检索日最多一周年，且至少关联一条 `verified`、非预印本、`source` 与 `publication_source` 一致的文献记录。 |
| 延续课题 | 新课题可给 `tier`。延续现有课题填根任务编号 `topic`，并以 `basis` 说明新依据。 |

分层验证通过后才能向用户交付。`layers` 填对应证据。L1 逻辑自检、L2 主动证伪、L3 独立模型审查是基础。再填 `l3_reviewer` 与实际 `review` 的通过署名对应，`l3_model` 写实际审查模型。实验须 L4 对照与消融，创新声明须 L5 原文核查，重要数学命题提供 L6 或 `skipped.L6` 说明。覆盖已有证据时必须在 JSON 中填写 `revision_reason`，旧证据保留在事件记录中；首次登记不填该字段。`kind` 为 `internal` 或 `conjecture` 的稿件可用 `show` 阅读，不能通过 `decide deliver` 进入成果区。`stats --allocation` 只使用实际登记的人工分钟和 Token。

策略中的当前 PI 若曾是本任务的执行者、验证者或审查者，不得登记分层证据或签署终审；角色历史不会因 PI 名单变化而失效。

## 课题止损与知识地图

```powershell
python idle.py research pool
python idle.py research tier 1 potential --by codex --reason "已有可测的候选机制"
python idle.py research round 1 2026-01-01 --task 1 --by codex --no-gain "同一反例仍未排除" --obstacle "边界样本不足" --next "等候独立材料" --recovery "新增可复核边界样本"
python idle.py research restart 1 evidence --by codex --reason "新证据和可复核位置"
python idle.py research knowledge 1 failure "保存反例与证据位置" --by codex
python idle.py research link 2 refutes 1 --by codex --note "节点 2 的反例如何反驳节点 1"
python idle.py research map
python idle.py research brief --period week
```

`research round` 通过 `--gain` 记录新增认识，或 `--no-gain` 记录无增量，给出障碍、下一步和恢复条件。可多次加 `--task`。连续三轮无增量后暂停整个课题，必须有新理论、证据或路径才可重启。`pause` 和 `resume` 只改变单项任务；`research pause` 和 `research restart` 改变课题。同一任务最多挽救一次。`research close` 可归档已有答案或已证不可行的路线。每条修改进入任务事件，可按稳定编号回看。

知识类型为 `question`、`method`、`failure`、`result`。关联类型为 `source`、`supports`、`refutes`、`revises`、`follow-up`。已交付稿件才可加入成果类。周报最多三项，月报最多六项，保留本期主要成果、相关课题和下一步。按本地完整自然周或月过滤交付日期，空期不输出聊天简报。在看板可随时浏览历史状态和完整证据。

## 配对研究

将 [示例](example.json) 中 baseline 和 candidate 换成同一批样本按同一顺序得到的指标。higher_is_better 控制方向。metric 说明指标与单位，scope 描述采集范围和限制。每一对要有可比的测量条件。

输出包含胜平负、逐对差、均值和中位数。可以用 sample_ids 填入与两列一一对应的唯一编号，方便追溯改善和退步发生在哪个样本。

默认只报告描述性结果。确认非平局样本对之间独立、零假设下改善与变差等概率后，才设置 `independent: true` 计算双侧精确符号检验。零差不参与检验。没有非平局时不报告 p 值。该检验不衡量效果大小，也不能证明创新性或跨场景泛化。旧任务的已存结果保留。

## 检测评测协议

[局部均值差与白顶帽协议](local_mean_vs_tophat_protocol.md) 规定开发集阈值校准、冻结顺序、SIRST v2 分组、匹配规则和停止条件。[detection_eval.py](detection_eval.py) 提供方法无关的连通区域、贪心匹配、阈值选择、分组等权与三组手算用例。旧版强制每图出点的结果仅作历史参考；开发预算 5 个未匹配点／百万像素不是已验证的空背景误报水平。
