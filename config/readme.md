# 调整工作量

编辑 [policy.toml](policy.toml)，保存后下一次运行即生效。批次越小，机器空闲时越容易随时停下。权重只改变候选顺序，不替你决定哪些问题值得做。暂停一个方向可从 enabled 列表去掉它，旧记录仍能查看。

`python idle.py doctor` 会检查配置和本机入口，并初始化指定工作区，同时汇总任务积压、未读交付、备份文件和 Git 历史状态。这里没有任何密钥。退出码主要表示数据库完整性；Git、dsh 等工具是否可用请阅读输出。模型名称限定分工和交接，不代表有余额。Step 5 可生成本机 dsh ACP 手动交接单；自动发送默认关闭，因为当前 ACP profile 会挂载工具，无法证明满足零工具边界。只有另行确认专用 profile 完全不挂载工具后，才可把 `roles.allow_send` 设为 true。Neon 和 Helium 只接收手动交接单。

## 常用设置

| 字段 | 对使用的影响 |
| --- | --- |
| discovery.research_topic | OpenAlex 公开检索词。默认 `weak optical signal detection`。只填可公开的文字。 |
| discovery.opensource_language | GitHub 初学者任务的语言过滤条件。默认 Python。 |
| limits.min_available_memory_mb | 可用内存低于这个值时暂停新批次。默认保留 1 GB。 |
| limits.min_free_mb / workspace_mb | 保留的磁盘空间和工作区容量上限，单位 MiB。默认工作区上限 20 GiB。 |
| limits.batch / seconds | 每次最多处理多少项、最多运行多久。检查发生在阶段之间；seconds 默认 1800，且 1–1800 秒是固定解析范围，不能配置超过 30 分钟。 |
| limits.planned_tokens / max_attention_minutes | 安排工作的估计额度。不会改变平台的计费规则。 |
| tracks.targets | 四条线的长期目标比例，科研 80%、洞察 10%、开源 5%、赏金 5%。整数之和须为 100。长期目标提供同阶段任务排序的偏好，并供实际投入对照。`tracks.weights` 可进一步调整优先级。 |
| lead.highlight_value | 终审评级不低于这个值才进入“值得你读”。 |
| roles.allow_send | 默认 false。仅在已确认 ACP profile 完全不挂载工具时开启自动发送。 |

修改后先运行 `python idle.py doctor`。如果设置无效，程序会拒绝运行，避免无意间放宽限制。将 planned_tokens 设为 0 会停用直接模型调用，预计用量为 0 的本地计算仍可执行。
