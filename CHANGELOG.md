# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [未发布]

### 新增

- 基础 Harness 模块 `harness/`：
  - `SessionKey`、`Session`、`SessionStore`：按 `(adapter_id, conversation_type, conversation_id)` 隔离进程内多轮会话，并通过会话级 `asyncio.Lock` 保证同会话串行、跨会话并发。
  - `HarnessEngine`：封装模型调用边界（当前透传 `LLMManager.complete()`，为后续工具循环与运行控制预留）。
  - `ConvService`：动态注入 `system_prompt`（不存入历史）、按 `max_turns` 整轮裁剪上下文，并在模型调用异常或取消时保持历史与锁完好。
- 多模态资源管理系统 `resources/`：
  - `URLSource`、`FileSource`、`BytesSource` 与 `Resource` 不可变数据模型。
  - `ResourceStore`：轻量登记生成 `res_*` 引用、按需读取、单资源体积（默认 10 MiB）/ 总条目数（4096）/ `BytesSource` 内存配额（32 MiB）/ 并发读取数（4）限制、流式 URL 下载保护（禁重定向、15s 单段 / 30s 总超时与超限中断）以及幂等关闭。
- 统一模型数据模型 `llm/models.py` 与 OpenAI 兼容协议多模态图片支持：
  - 定义 `ContentPart`（`TextPart`、`ImagePart`、`FilePart`）、`Message`、`to_text()`、`LLMRequest`、`LLMResponse`、`Usage`，以及预留的 `ToolDefinition` / `ToolCall`。
  - `OpenAICompatibleClient` 支持 `user` 消息图片输入：`URLSource` 直传 URL，`FileSource` / `BytesSource` 校验有效 `image/*` MIME 后按需读取并编码为 Base64 Data URL。
- 调试日志开关与脱敏能力：支持 `LUNIA_FILE_LOG=0` 关闭文件日志、`LUNIA_DEBUG=1` 启用控制台和 `lunia.llm.protocols.openai` 的 `DEBUG` 日志（记录图片元信息与完整请求/响应，自动截断超过 64 字符的 Base64 Data URL 且不记录 API Key），并在 `.env.example` 中补充配置说明。
- NapCat 消息解析新增 `message_sent` 自发消息上报支持（私聊优先以 `target_id` 作为 `conversation_id`）。
- NapCat WebSocket 客户端，支持 Bearer 鉴权、断线重连、`echo` 请求响应匹配、超时控制与断线清理待完成请求。
- `NapCatAPI` 封装，按消息、群组、用户、文件、系统、扩展 6 个分类提供 108 个异步方法。
- QQ 私聊与群聊的统一聊天事件（`ChatEvent` / `LuniaEvent`）与携带 `adapter_id` 的 `EventEnvelope`，支持消息、戳一戳、私聊撤回和群聊撤回。
- 文本、提及、引用、图片、语音、视频、合并转发、JSON 卡片消息段解析，以及未知消息段的原始数据保留。
- 进程内事件总线 `EventBus`、同步分发器 `EventDispatcher` 与带独立邮箱的 `AsyncConsumer`。
- 行动路由 `ActionRouter` 与 `ActionExecutor`，按 `adapter_id` 定位 `AdapterProviders` 并执行 `SendMessage` 与 `Poke`。
- 模型管理与客户端层 `llm/`（`ProviderConfig`、`ModelConfig`、`LLMManager` 与基于 `openai.AsyncOpenAI` 的 `OpenAICompatibleClient`）。
- 接入 `ConvService` 的多轮文本对话演示 `demo/chat.py`（`ChatDemo`），以及日志输出和被戳回戳演示 `demo/chat_events.py`。
- 按平台、账号和会话隔离的用户名称与会话名称内存缓存，以及 `UserNameResolver`、`ConversationResolver` 和 `NapCatUserProvider`。
- `Runtime` 演示运行器、终端可读文本格式化（`formatters/ui.py`）、彩色控制台与文件日志（`core/logging.py`）。
- 6 个手动联调脚本：NapCat 连接检查、事件调试、聊天文本显示、交互式 API 控制台，以及新增的终端多轮对话（`tests/manual/harness_chat.py`）和视觉模型读图联调（`tests/manual/vision_chat.py`）。
- 基于 `uv` 的项目与依赖配置、`lunia` 占位命令入口、简体中文文档、3 张 Excalidraw 架构图与 SVG 导出，以及离线自动化测试套件（新增 `harness/`、`resources/`、`core/test_logging.py` 与 `llm/test_openai_protocol.py`）。

### 变更

- `llm/types.py` 替换为 `llm/models.py`；`LLMManager` 与 `OpenAICompatibleClient` 注入共享 `ResourceStore`。
- OpenAI 协议转换中，纯文本 `user` 消息自动降级为字符串载荷；尚未实现的 `tools`、`role="tool"`、`tool_calls` / `tool_call_id` 与工具调用响应会在发送前或解析时显式抛出 `ValueError`，`FilePart` 抛出 `NotImplementedError`。
- `ChatDemo` 从直连 `LLMManager` 的单轮回复升级为经由 `ConvService` 的多轮文本对话（NapCat 图片尚未接入）；`Runtime` 装配 `ResourceStore`、`SessionStore`、`HarnessEngine`、`ConvService`，退出清理在关闭 `LLMManager` 后最后释放 `ResourceStore`。
- 运行依赖新增 `httpx>=0.29.0`。
- 内部聊天事件、载荷与消息段改为不可变 dataclass；总线统一接收 `EventEnvelope`，分发器按事件类型向订阅者投递完整信封。
- `NapCatAdapter` 接管连接生命周期，消息与用户 Provider 共享同一个 `NapCatAPI`。
- `EventBus.publish()` 队列满时改为计数并限频记录警告后返回 `False`，不再抛出 `asyncio.QueueFull`；`EventBus.stop()` 增加超时控制与投递任务异常检测。
- NapCat API 按功能拆分为 6 个分类对象并移除扁平方法代理；NapCat 明确作为长期独立 Adapter 保留，不再规划整体迁移为通用 OneBot 适配器。
- 自动化测试按模块目录重新分组并默认离线运行，真实联调脚本迁至 `tests/manual/`。

### 修复

- 单条上报解析失败时记录错误并跳过，不再中断 WebSocket 接收循环。
- `Runtime` 退出时先暂停发布新上报、保留连接与资源以处理在途回复，排空总线与消费者后再依次关闭 NapCat、LLM 客户端与 `ResourceStore`；单步清理失败后仍会执行后续步骤。
- `EventBus.stop()` 在投递任务异常退出或排空超时时及时报错并回收任务，避免无限阻塞。
- 名称补全优先复用事件与缓存，空群名片回退到昵称，查询失败时保留已有名称。
- `LLMManager` 透传 `max_tokens` 与 `tools`，关闭时 `shield` 取消、尝试释放所有 Provider 客户端并汇总上报失败。
