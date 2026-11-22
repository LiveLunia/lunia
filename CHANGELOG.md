# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [未发布]

### 新增

- NapCat WebSocket 客户端，支持 Bearer 鉴权、断线重连、`echo` 请求响应匹配、超时控制与断线清理待完成请求。
- `NapCatAPI` 封装，按消息、群组、用户、文件、系统、扩展 6 个分类提供 108 个异步方法。
- QQ 私聊与群聊的统一聊天事件（`ChatEvent` / `LuniaEvent`）与携带 `adapter_id` 的 `EventEnvelope`，支持消息、戳一戳、私聊撤回和群聊撤回。
- 文本、提及、引用、图片、语音、视频、合并转发、JSON 卡片消息段解析，以及未知消息段的原始数据保留。
- 进程内事件总线 `EventBus`、同步分发器 `EventDispatcher` 与带独立邮箱的 `AsyncConsumer`。
- 行动路由 `ActionRouter` 与 `ActionExecutor`，按 `adapter_id` 定位 `AdapterProviders` 并执行 `SendMessage` 与 `Poke`。
- 最小 LLM 调用层 `llm/`（`ProviderConfig`、`ModelConfig`、`LLMRequest`、`LLMResponse`、`LLMManager` 及基于 `openai.AsyncOpenAI` 的 `OpenAICompatibleClient`）。
- 单轮 LLM 对话演示 `demo/chat.py`（`ChatDemo`），以及日志输出和被戳回戳演示 `demo/chat_events.py`。
- 按平台、账号和会话隔离的用户名称与会话名称内存缓存，以及 `UserNameResolver`、`ConversationResolver` 和 `NapCatUserProvider`。
- `Runtime` 演示运行器、终端可读文本格式化（`formatters/ui.py`）、彩色控制台与文件日志（`core/logging.py`）。
- 4 个手动 NapCat 联调脚本（连接检查、事件调试、聊天文本显示、交互式 API 控制台）。
- 基于 `uv` 的项目与依赖配置、`lunia` 占位命令入口、简体中文文档及离线自动化测试套件。

### 变更

- 内部聊天事件、载荷与消息段改为不可变 dataclass；总线统一接收 `EventEnvelope`，分发器按事件类型向订阅者投递完整信封。
- `NapCatAdapter` 接管连接生命周期，消息与用户 Provider 共享同一个 `NapCatAPI`。
- `EventBus.publish()` 队列满时改为计数并限频记录警告后返回 `False`，不再抛出 `asyncio.QueueFull`；`EventBus.stop()` 增加超时控制与投递任务异常检测。
- NapCat API 按功能拆分为 6 个分类对象并移除扁平方法代理；NapCat 明确作为长期独立 Adapter 保留，不再规划整体迁移为通用 OneBot 适配器。
- `Runtime` 消息演示从固定关键词回复切换为 `ChatDemo` 单轮 LLM 对话。
- 自动化测试按模块目录重新分组并默认离线运行，真实 NapCat 联调脚本迁至 `tests/manual/`。

### 修复

- 单条上报解析失败时记录错误并跳过，不再中断 WebSocket 接收循环。
- `Runtime` 退出时先暂停发布新上报、保留连接处理在途回复，排空总线与消费者后再关闭 NapCat 和 LLM 客户端；单步清理失败后仍会执行后续步骤。
- `EventBus.stop()` 在投递任务异常退出或排空超时时及时报错并回收任务，避免无限阻塞。
- 名称补全优先复用事件与缓存，空群名片回退到昵称，查询失败时保留已有名称。
- `LLMManager` 透传 `max_tokens`，关闭时尝试释放所有 Provider 客户端并汇总上报失败。
