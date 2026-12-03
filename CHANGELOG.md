# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [未发布]

### 新增

- Native Tool Calling 与工具执行层 `tools/`：
  - `Tool`、`ToolHandler`：将工具定义与异步执行函数绑定为只读注册单元。
  - `ToolRegistry`：在注册入口校验名称非空与不重复、深拷贝隔离参数 Schema，并递归校验所有子 Schema 符合 JSON Schema Draft 2020-12；内部按只读契约共享 `ToolDefinition`。
  - `ToolExecutor`：按序执行授权白名单校验（先于注册表查找）、有限数值 JSON 解析（拒绝 `NaN`/`Infinity`/溢出浮点）、Draft 2020-12 参数校验、`asyncio.timeout` 超时保护（超时按外部操作状态未知处理）与脱敏文本回填，外部取消（`CancelledError`）原样向上传播。
- Harness 模块 `harness/`（工具循环、Turn 管理与 Streaming）：
  - `SessionKey`、`Session`、`Turn`、`SessionStore`：按 `(adapter_id, conversation_type, conversation_id)` 隔离进程内多轮会话，以不可变 `Turn` 为最小原子提交与裁剪单位，并通过会话级 `asyncio.Lock` 保证同会话串行、跨会话并发。
  - `HarnessEngine`、`HarnessResult`、`StreamHandler`：支持最多 `max_steps`（默认 `8`）步的顺序工具执行与结果回填、达到步数上限时跳过该批工具、`Usage` 跨步累计（任一步缺失则整体为 `None`），并通过 `_invoke()` 让 `complete` 与 `stream` 双路径共享同一工具循环。
  - `ConvService`：动态注入 `system_prompt`（不存入历史）、透传本轮授权 `tools` 与 `stream`/`on_event`、仅在引擎正常完成后提交完整 `Turn` 并按 `max_turns` 整轮裁剪，异常或取消时释放锁且不污染历史。
- 流式事件模型、聚合器与双接口 `llm/`：
  - 新增 `StreamEvent`（`TextDelta`、`ToolCallDelta`、`StreamEnd`）与 `StreamAggregator`（聚合交错到达的工具调用分片并执行与非流式一致的终态校验）。
  - `LLMManager` 提供 `complete()` 与 `stream()` 双接口；`OpenAICompatibleClient` 支持 Native Tool Calling 双向转换与严格配对校验，以及 `stream()`（开启 `stream_options.include_usage`、收集尾部 `usage` 分块、通过 `async with stream` 与 `aclosing` 保证提前结束/取消/异常时立即释放连接）。
- 多模态资源管理系统 `resources/`：
  - `URLSource`、`FileSource`、`BytesSource` 与 `Resource` 不可变数据模型。
  - `ResourceStore`：轻量登记生成 `res_*` 引用、按需读取、单资源体积（默认 10 MiB）/ 总条目数（4096）/ `BytesSource` 内存配额（32 MiB）/ 并发读取数（4）限制、流式 URL 下载保护（禁重定向、15s 单段 / 30s 总超时与超限中断）以及幂等关闭。
- 统一模型数据模型 `llm/models.py` 与 OpenAI 兼容协议多模态图片支持：
  - 定义 `ContentPart`（`TextPart`、`ImagePart`、`FilePart`）、`Message`、`parts_to_text()`、`to_text()`、`LLMRequest`、`LLMResponse`、`Usage`、`ToolDefinition`、`ToolCall`。
  - `OpenAICompatibleClient` 支持 `user` 消息图片输入：`URLSource` 直传 URL，`FileSource` / `BytesSource` 校验有效 `image/*` MIME 后按需读取并编码为 Base64 Data URL。
- 调试日志开关、按需调试解耦与脱敏能力：支持 `LUNIA_FILE_LOG=0` 关闭文件日志、`LUNIA_DEBUG=1` 启用控制台和文件详细调试输出；`core/logging.py` 提供 `get_opt_in_debug_logger()`，由 `lunia.llm.protocols.openai` 与 `lunia.harness.engine` 自行声明按需调试（记录图片元信息、完整请求、非流式响应与流式聚合响应，自动截断超过 64 字符的 Base64 Data URL 且不记录 API Key），并在 `.env.example` 中补充配置说明。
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
- 8 个手动联调脚本：NapCat 连接检查、事件调试、聊天文本显示、交互式 API 控制台、终端多轮对话（`tests/manual/harness_chat.py`）、视觉模型读图联调（`tests/manual/vision_chat.py`）、工具循环联调（`tests/manual/tool_chat.py`）和流式多轮工具联调（`tests/manual/stream_chat.py`）。
- 基于 `uv` 的项目与依赖配置、`lunia` 占位命令入口、简体中文文档、Excalidraw 架构图与 SVG 导出，以及离线自动化测试套件（覆盖 `adapters/napcat/`、`core/`、`harness/`、`llm/`、`tools/`、`resources/`、`resolvers/` 与 `integration/`，含 `test_streaming.py`）。

### 变更

- `llm/types.py` 替换为 `llm/models.py`；`LLMManager` 与 `OpenAICompatibleClient` 注入共享 `ResourceStore`。
- OpenAI 协议转换中，纯文本 `user` 消息自动降级为字符串载荷；支持 Native Tool Calling 双向转换与工具调用/结果严格配对校验，以及 SSE 流式响应；拒绝旧版 `function_call`，`FilePart` 仍抛出 `NotImplementedError`。
- `ChatDemo` 从直连 `LLMManager` 的单轮回复升级为经由 `ConvService` 的多轮文本对话（默认传空工具集合，NapCat 图片尚未接入）；`Runtime` 装配 `ResourceStore`、`ToolRegistry`、`ToolExecutor`、`SessionStore`、`HarnessEngine`、`ConvService`，退出清理在关闭 `LLMManager` 后最后释放 `ResourceStore`。
- 运行依赖新增 `httpx>=0.29.0` 与 `jsonschema>=4.26.0`。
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
