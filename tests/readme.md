# 验收

在项目根运行 `python -m unittest discover -s tests -v`。测试使用临时工作区，不需要模型额度或网络。完整套件包含 Git 集成测试，通常需要约 1–2 分钟；快速迭代可运行 `python -m unittest tests.test_tracks tests.test_workflow -v`。失败时末尾会显示具体用例名和原因。
