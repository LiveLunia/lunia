# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [未发布]

### 新增

- 最小 `Actor` 模块 `actor/`（R2）：
  - `ActorIdentity`、`ActorState`、`Presence`（`online`/`offline`）、`Activity`（`idle`/`chatting`）与 `Focus`（独立于单次 LLM 请求生命周期的会话注意力坐标）。
  - `Actor` 订阅聊天、戳一戳和撤回事件，补全并展示感知正文，识别自身行为，持有系统提示词，并经 `ConvService` 与 `ActionRouter` 执行聊天回复。收到符合响应条件的戳一戳时由 Actor 回戳。
- 最小 YAML 运行配置与模型级默认生成参数透传：
  - `config.py` 与 `config.example.yaml`：在启动入口加载并严格校验 `napcat`、`llm`（多 Provider、多模型别名及默认生成参数）、`harness.max_turns` 与 `actor` 配置；密钥仅通过环境变量名间接加载且在 `repr` 与错误信息中脱敏；引入 `PyYAML` 依赖。
  - `ModelConfig`、`LLMRequest`、`LLMManager._resolve()` 与 `OpenAICompatibleClient` 支持 `temperature`、`max_tokens`、`reasoning_effort` 的模型级默认值合并（请求显式参数优先）与 `None → omit` 通用协议透传。
- 共享感知补全、TTL/LRU 名称缓存与双呈现层：
  - `resolvers/event.py` 提供 `resolve_event()`，为 Actor 返回补全后的 `EventEnvelope` 副本。
  - `core/providers.py` 新增 `ConversationProvider`，`adapters/napcat/provider.py` 新增 `NapCatConversationProvider`，`ConversationResolver` 支持按需补查群聊名称。
  - `core/cache.py` 新增基于单调时钟的 `_TTLCache`，为 `UserNameCache`（600s / 4096）与 `ConversationCache`（600s / 1024）提供 TTL 过期与 LRU 淘汰。
  - `NapCatAdapter` 在 `NapCatMessageProvider.send_message()` 成功后通过 `_on_message_sent` 合成自身 `MessageEvent` 回流至 `EventBus`。
  - `formatters/actor.py` 提供纯字符串、角色视角（`你` / `自己`、无 `<-`）的 `format_actor_event()`；`formatters/ui.py` 新增 `PLATFORM_NAMES`、`format_location()`、角色视角映射及未展开引用占位。
- `PromptInjection` 提示词注入契约：
  - `harness/models.py` 定义 `PromptPosition = Literal["system"] | int` 与 `PromptInjection`。
  - `ConvService.chat()` 支持传入有序 `injections`，当前实现 `position="system"` 动态头部拼装（不写入 `Session.turns`），非 `"system"` 深度位置抛出 `NotImplementedError`，并校验输入消息角色为 `"user"`。
- Native Tool Calling 与工具执行层 `tools/`：
  - `Tool`、`ToolHandler`：将工具定义与异步执行函数绑定为只读注册单元。
  - `ToolRegistry`：在注册入口校验名称非空与不重复、深拷贝隔离参数 Schema，并递归校验所有子 Schema 符合 JSON Schema Draft 2020-12；内部按只读契约共享 `ToolDefinition`。
  - `ToolExecutor`：按序执行授权白名单校验（先于注册表查找）、有限数值 JSON 解析（拒绝 `NaN`/`Infinity`/溢出浮点）、Draft 2020-12 参数校验、`asyncio.timeout` 超时保护（超时按外部操作状态未知处理）与脱敏文本回填，外部取消（`CancelledError`）原样向上传播。
- Harness 模块 `harness/`（工具循环、Turn 管理与 Streaming）：
  - `SessionKey`、`Session`、`Turn`、`SessionStore`：按 `(adapter_id, conversation_type, conversation_id)` 隔离进程内多轮会话，以不可变 `Turn` 为最小原子提交与裁剪单位，并通过会话级 `asyncio.Lock` 保证同会话串行、跨会话并发。
  - `HarnessEngine`、`HarnessResult`、`StreamHandler`：支持最多 `max_steps`（默认 `8`）步的顺序工具执行与结果回填、达到步数上限时跳过该批工具、`Usage` 跨步累计（任一步缺失则整体为 `None`），并通过 `_invoke()` 让 `complete` 与 `stream` 双路径共享同一工具循环。
  - `ConvService`：动态拼装 `PromptInjection(system)`（不存入历史）、透传本轮授权 `tools` 与 `stream`/`on_event`、仅在引擎正常完成后提交完整 `Turn` 并按 `max_turns` 整轮裁剪，异常或取消时释放锁且不污染历史。
- 流式事件模型、聚合器与双接口 `llm/`：
  - 新增 `StreamEvent`（`TextDelta`、`ToolCallDelta`、`StreamEnd`）与 `StreamAggregator`（聚合交错到达的工具调用分片并执行与非流式一致的终态校验）。
  - `LLMManager` 提供 `complete()` 与 `stream()` 双接口；`OpenAICompatibleClient` 支持 Native Tool Calling 双向转换与严格配对校验，以及 `stream()`（开启 `stream_options.include_usage`、收集尾部 `usage` 分块、通过 `async with stream` 与 `aclosing` 保证提前结束/取消/异常时立即释放连接）。
- 多模态资源管理系统 `resources/`：
  - `URLSource`、`FileSource`、`BytesSource` 与 `Resource` 不可变数据模型。
  - `ResourceStore`：轻量登记生成 `res_*` 引用、按需读取、单资源体积（默认 10 MiB）/ 总条目数（4096）/ `BytesSource` 内存配额（32 MiB）/ 并发读取数（4）限制、流式 URL 下载保护（禁重定向、15s 单段 / 30s 总超时与超限中断）以及幂等关闭。
- 统一模型数据模型 `llm/models.py` 与 OpenAI 兼容协议多模态图片支持：
  - 定义 `ContentPart`（`TextPart`、`ImagePart`、`FilePart`）、`Message`、`parts_to_text()`、`to_text()`、`LLMRequest`、`LLMResponse`、`Usage`、`ToolDefinition`、`ToolCall`。
  - `OpenAICompatibleClient` 支持 `user` 消息图片输入：`URLSource` 直传 URL，`FileSource` / `BytesSource` 校验有效 `image/*` MIME 后按需读取并编码为 Base64 Data URL。
- `lunia.logging` 提供工程日志与感知正文的终端路由。`LUNIA_CONSOLE=perception` 配合工程日志文件显示纯正文，`LUNIA_DEBUG=1` 开启按需调试。图片预览隐藏地址和 Base64 内容。
- NapCat 消息解析新增 `message_sent` 自发消息上报支持（私聊优先以 `target_id` 作为 `conversation_id`）及私聊戳一戳 `sender_id` 解析。
- NapCat WebSocket 客户端，支持 Bearer 鉴权、断线重连、`echo` 请求响应匹配、超时控制与断线清理待完成请求。
- `NapCatAPI` 封装，按消息、群组、用户、文件、系统、扩展 6 个分类提供 108 个异步方法。
- QQ 私聊与群聊的统一聊天事件（`ChatEvent` / `LuniaEvent`）与携带 `adapter_id` 的 `EventEnvelope`，支持消息、戳一戳、私聊撤回和群聊撤回。
- 文本、提及、引用、图片、语音、视频、合并转发、JSON 卡片消息段解析，以及未知消息段的原始数据保留。
- 进程内事件总线 `EventBus`、同步分发器 `EventDispatcher` 与带独立邮箱的 `AsyncConsumer`。
- 行动路由 `ActionRouter` 与 `ActionExecutor`，按 `adapter_id` 定位 `AdapterProviders` 并执行 `SendMessage` 与 `Poke`。
- 模型管理与客户端层 `llm/`（`ProviderConfig`、`ModelConfig`、`LLMManager` 与基于 `openai.AsyncOpenAI` 的 `OpenAICompatibleClient`）。
- 8 个手动联调脚本：NapCat 连接检查、事件调试、聊天文本显示、交互式 API 控制台、终端多轮对话（`tests/manual/harness_chat.py`）、视觉模型读图联调（`tests/manual/vision_chat.py`）、工具循环联调（`tests/manual/tool_chat.py`）和流式多轮工具联调（`tests/manual/stream_chat.py`）。
- 自动化测试套件新增 `tests/actor/`、`tests/formatters/`、`tests/core/test_cache.py` 与 `tests/test_config.py`，并更新 R2 架构文档和架构图。

### 变更

- `Runtime` 由最小 YAML 配置驱动，启停时管理 Actor 生命周期和邮箱排空。
- `ConvService` 移除构造期固定 `system_prompt` 参数，改为由调用方（`Actor` 及各手动联调脚本）按次传入 `injections: tuple[PromptInjection, ...]`。
- `llm/types.py` 替换为 `llm/models.py`；`LLMManager` 与 `OpenAICompatibleClient` 注入共享 `ResourceStore`。
- OpenAI 协议转换中，纯文本 `user` 消息自动降级为字符串载荷；支持 Native Tool Calling 双向转换与工具调用/结果严格配对校验，以及 SSE 流式响应；拒绝旧版 `function_call`，`FilePart` 仍抛出 `NotImplementedError`。
- 运行依赖新增 `httpx>=0.29.0`、`jsonschema>=4.26.0` 与 `pyyaml>=6.0.4`，开发依赖新增 `types-pyyaml`。
- 内部聊天事件、载荷与消息段改为不可变 dataclass；总线统一接收 `EventEnvelope`，分发器按事件类型向订阅者投递完整信封。
- `NapCatAdapter` 接管连接生命周期，消息、用户与会话 Provider 共享同一个 `NapCatAPI`。
- `EventBus.publish()` 队列满时改为计数并限频记录警告后返回 `False`，不再抛出 `asyncio.QueueFull`；`EventBus.stop()` 增加超时控制与投递任务异常检测。
- NapCat API 按功能拆分为 6 个分类对象并移除扁平方法代理；NapCat 明确作为长期独立 Adapter 保留，不再规划整体迁移为通用 OneBot 适配器。
- 自动化测试按模块目录重新分组并默认离线运行，真实联调脚本迁至 `tests/manual/`。

### 修复

- 单条上报解析失败时记录错误并跳过，不再中断 WebSocket 接收循环。
- `Runtime` 退出时先暂停发布新上报，排空总线和 Actor 邮箱，重置角色状态，再依次关闭 NapCat、LLM 客户端与 `ResourceStore`。单步清理失败后仍会执行后续步骤。
- `EventBus.stop()` 在投递任务异常退出或排空超时时及时报错并回收任务，避免无限阻塞。
- 名称补全优先复用事件与缓存，空群名片回退到昵称，查询失败时保留已有名称，并发查询不会覆盖等待期间已学到的新会话名。
- `LLMManager` 透传生成参数与 `tools`，关闭时 `shield` 取消、尝试释放所有 Provider 客户端并汇总上报失败。
