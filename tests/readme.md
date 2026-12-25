# 验收

在项目根运行 `python -m unittest discover -s tests -v`。测试使用临时工作区和固定 [policy_fixture.toml](policy_fixture.toml)，不受用户编辑 config/policy.toml 影响，不需要模型额度或网络。完整套件包含 Git 集成测试，通常需要约 1–2 分钟；快速迭代可运行 `python -m unittest tests.test_tracks tests.test_workflow tests.test_research -v`。提交前另从干净克隆运行完整套件，确认没有依赖未提交文件或私有工作区。失败时末尾会显示具体用例名和原因。
