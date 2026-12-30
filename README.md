# 投资 X Buddy

[打开 Streamlit 工作台](https://investxbuddy.streamlit.app/) · [验证记录](AI_RECORD.md) · [测试方法](TESTS.md)

研究者常常先发现回撤，再决定是否值得对照市场。这里把第二次取数留给研究者授权。以 2025 年上半年四个 A 股样本演示，默认运行不需要密钥。

## 一分钟复现

1. 保持模拟数据和 2% 阈值，提交「对比贵州茅台和五粮液的走势与最大回撤」。审核两个 prices 任务后批准。
2. 五粮液模拟回撤达到 2%，计划自动增加沪深 300。此时只存在 E1、E2。可复制私人恢复码，在新会话的「跨会话恢复」接回这个审批点。
3. 批准追加查询，查看「执行轨迹」及 E3。若拒绝，系统跳过请求并解释缺口。下载简报与证据，在 JSON 中按 E 编号从 1 起定位。
4. 输入「继续看上轮回撤更大那家的估值和营收增长」。工作台从上轮证据选择五粮液。将估值接口设为超时再生成计划，观察报告排除该字段。正常重试会新建分支。
5. 新建研究，切到腾讯证券，查询「宁德时代和比亚迪谁跑赢沪深300？」。若外部服务不可达，报告保留错误，模拟数据只能显式切换。

## 运行

使用 Python 3.12，在项目根目录运行以下命令。

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
python test_app.py
```

Streamlit Community Cloud 选择 Charlesjoy01/invest-xbuddy、main、app.py 和 Python 3.12。默认 Secrets 留空。可选在 Secrets 根级设置 OPENAI_API_KEY、OPENAI_MODEL（默认 gpt-4o-mini）和 OPENAI_BASE_URL。仅在勾选授权后，研究目标和压缩证据会发到配置的服务。公开演示请限制供应商额度，避免访客消耗费用。

## 执行与边界

- app.py 保存研究线程、目标与审批范围。research.py 使用 create_deep_agent、TodoListMiddleware、SqliteSaver 以及四个只读工具。规则解析支持四家公司、代码和常见维度词，未识别维度默认综合比较。无密钥时由确定性策略调用工具。有密钥且获授权时模型 在多项候选中依据已有证据逐步选择下一动作，每轮最多一次，无重试。DeepSeek 直接使用 HTTP 请求，最多 32 个输出 token，超时 12 秒；其他兼容接口使用 ChatOpenAI，最多 100 个输出 token，超时 6 秒。失败回退规则。报告由字段计算生成，模型不能直接产生金融断言。
- 每次取数后重算回撤、更新 write_todos。新增基准动作使用 LangGraph interrupt 和 Command 恢复。最多七项取数，110 个图步骤，单段 25 秒软限，检查发生在步骤之间。拒绝、过期、冲突和失败证据均不可用于计算。虚拟文件 /brief.md 与 /evidence.json 随线程保存。
- Deep Agents 默认文件系统和摘要中间件保留。受限短任务通常达不到原生大返回卸载或长对话摘要阈值。实际跨轮压缩由 compact 提取状态、指标和风险，最多保留最近三轮同标的同源摘要。完整原值留在 SQLite。追问以新线程关联父线程。恢复码是读取凭证，勿分享。Cloud 存储非永久，重建实例可能清空，未实现多租户鉴权或永久数据库。
- engine.py 的模拟数据全部人为构造，含月末归一指数、6 月末 PE TTM、一季度营收同比。腾讯证券为可选外部数据源，使用日线 qfqday 或指数 day 第三列收盘值，按首尾日期、数量、正值与交易日对齐检查。前复权可能随公司行动调整。仅查询历史走势，不混入模拟估值。未接入扶摇或 iFinD，未实现真实交易、开放域问答或任意日期。

为控制公开演示费用，MODEL_DAILY_LIMIT 默认 20。按 UTC 自然日、单实例 SQLite 计数，失败请求也占用名额，设为 0 可关闭付费请求。实例重建会清空计数，不能替代供应商账户消费限制。

## DeepSeek 配置与排查

在 Streamlit Community Cloud 的应用 Settings → Secrets 中，根级填写 `DEEPSEEK_API_KEY = "替换为自己的密钥"` 即可，也兼容原来的 OPENAI_API_KEY、OPENAI_BASE_URL 和 OPENAI_MODEL 三项组合。不要在代码、聊天或截图里披露密钥。v2.2 侧栏顶部始终显示「模型授权」。未检测到配置时复选框禁用。已读取配置仅表示存在密钥，尚未验证服务。勾选后用默认双标的目标生成计划并批准，在执行轨迹查看调用结果。仅有一个候选任务时不调用模型。

官方 DeepSeek 地址下，旧配置 deepseek-chat 自动映射到 deepseek-flash，关闭思考模式，只允许返回候选动作编号。接口失败时保留规则流程。[模型文档](https://api-docs.deepseek.com/zh-cn/)

[源码仓库](https://github.com/Charlesjoy01/invest-xbuddy) · [示例简报](examples/brief.md) · [对应工具证据](examples/evidence.json)
