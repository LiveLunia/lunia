# 架构说明

这篇文档介绍 Lunia 当前实际运行的模块职责、数据流、Harness 与 LLM 内部结构、多模态资源系统、关键设计理由，以及当前边界、技术债和远期规划。具体事件字段见[事件说明](events.md)，运行与联调方式见[开发指南](development.md)。

## 定位与设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动框架，长期目标是做成陪伴型 Harness。聊天只是角色能做的事情之一，之后还可以参与社区、WebUI 互动和游戏。

- **角色唯一性**：角色的行为控制和连续状态以后由 `Actor` 统一掌握，不挂靠在某个聊天平台、LLM Session 或协议端上。
- **统一事件空间**：外部平台经 Adapter 转成内部事件并包进 `EventEnvelope`，走同一套事件入口；不同领域可以使用各自的数据载荷，不必强行拉平。
- **感知不等于行动**：收到事件只表示“知道了”，不代表角色一定要关注或回复。角色在玩游戏或休息时也能继续接收后台事件。
- **依赖方向清晰**：上层逻辑不直接依赖 NapCat、Discord 或具体模型 SDK，而是通过内部事件、行动模型、资源引用与统一消息模型交互。
- **增量演进**：先保住能跑通的最小链路，优先复用成熟库，不为尚未落地的模块提前建空目录或重抽象。

## 整体架构与模块职责

![Lunia 当前整体架构图](assets/architecture.svg)

> 可编辑源文件：[architecture.excalidraw](assets/architecture.excalidraw) · 导出图片：[architecture.svg](assets/architecture.svg)

当前 `Runtime` 装配单个 `NapCatAdapter` 实例（`adapter_id="main"`）、事件总线、名称缓存与 Resolver、`ResourceStore`、`ActionRouter`、`LLMManager`、`SessionStore`、`HarnessEngine`、`ConvService` 以及三个异步消费者。代码按职责分为下面几块：

| 模块组 | 主要职责 |
| --- | --- |
| `adapters/napcat/` | 维护 WebSocket 连接（鉴权、重连、`echo` 请求匹配）、将部分 OneBot 上报（`message`、`message_sent`、戳一戳、撤回）解析为 `ChatEvent`、按 6 个功能分类提供 108 个 `NapCatAPI` 方法，并通过 `NapCatMessageProvider` / `NapCatUserProvider` 向核心暴露能力。 |
| `core/events/` | 定义不可变聊天事件与 `EventEnvelope`，提供有界 FIFO 事件总线 `EventBus`、按事件类型同步派发的 `EventDispatcher`，以及各自带独立邮箱串行执行的 `AsyncConsumer`。 |
| `core/actions/`、`core/providers.py` | 定义 `AdapterProviders` 能力集合与 `SendMessage` / `Poke` 行动模型；`ActionRouter` 按 `adapter_id` 查找来源实例能力，`ActionExecutor` 按行动类型分发执行；错误类型定义在 `core/actions/errors.py`。 |
| `harness/` | 基础对话 Harness 层：`SessionStore` 按三元组键管理进程内会话与会话锁；`HarnessEngine` 封装模型执行入口（当前透传 `LLMManager`）；`ConvService` 负责同会话串行加锁、动态拼接 `system_prompt` 与按轮次裁剪历史。 |
| `llm/` | 统一模型数据层与协议客户端：`models.py` 定义 `ContentPart`、`Message`、`LLMRequest`、`LLMResponse` 及预留的 Tool 类型；`LLMManager` 按模型别名路由并按 Provider 复用客户端；`OpenAICompatibleClient`（基于 `openai.AsyncOpenAI`，超时 30s、重试 1 次）实现 OpenAI 兼容协议的纯文本与图片多模态转换。 |
| `resources/` | 多模态资源管理系统：`URLSource`、`FileSource`、`BytesSource` 与 `Resource` 数据模型；`ResourceStore` 提供轻量登记、按需读取、单体积/数量/内存/并发限制与 HTTP 客户端生命周期管理。 |
| `resolvers/`、`formatters/`、`core/cache.py` | 进程内用户名与群名缓存，按需向 `UserProvider` 补查缺失的操作者资料，以及面向终端的可读事件格式化。 |
| `core/runtime.py`、`demo/`、`core/logging.py`、`__main__.py` | `Runtime` 负责组件装配、事件订阅与经由 `AsyncExitStack` 的逆序启停；`demo/chat.py` 提供接入 `ConvService` 的多轮文本对话演示（`ChatDemo`），`demo/chat_events.py` 提供聊天日志输出与被戳回戳；`logging.py` 配置彩色控制台、文件日志与 `LUNIA_DEBUG` 调试开关；`__main__.py` 目前只是初始化占位入口。 |

## 运行时事件流与组件装配

### 入站与并发消费

1. `NapCatClient` 解码 WebSocket JSON 并按 `echo` 分流：带 `echo` 的响应直接唤醒对应 `call_api()` 的 Future，其余数据同步回调 `NapCatAdapter.on_event()`。
2. `NapCatAdapter` 调用 `parse_chat()` 转成不可变 `ChatEvent` dataclass（单条解析失败会记录并跳过，不支持的上报直接忽略），包装成 `EventEnvelope(adapter_id=self.adapter_id, event=event)` 后调用 `EventBus.publish()` 非阻塞入队。
3. `EventBus` 按入队顺序交给 `EventDispatcher.dispatch()`，分发器按 `envelope.event.kind` 同步调用订阅者并隔离单个订阅者的异常。
4. `Runtime` 挂了三个独立的 `AsyncConsumer`（默认邮箱容量 256），彼此并发、各自串行消化邮箱：
   - `chat_consumer` → `log_chat_event`：结合缓存与来源实例的 `UserProvider` 补全显示名称，格式化后写入控制台与日志文件。
   - `poke_consumer` → `reply_to_poke`：收到别人戳本账号时，通过 `ActionRouter` 提交 `Poke` 回戳来源实例。
   - `message_consumer` → `ChatDemo.handle`：跳过自身消息后仅提取 `TextSegment`；群聊命中 `lunia`（不区分大小写）或私聊来自 `TEST_QQ` 时，按 `(adapter_id, conversation_type, conversation_id)` 构造 `SessionKey`，调用 `ConvService.chat()` 进行多轮文本对话，再把 `to_text(response.message)` 经 `SendMessage` 发回来源实例。

### Runtime 装配与逆序资源释放

`Runtime.__init__` 在进程内装配全部核心对象，并将同一份 `ResourceStore` 注入 `LLMManager`，将 `providers_by_adapter` 共享给 `ActionRouter` 与 `log_chat_event`。

启动时先拉起 `EventBus` 和三个消费者，再启动并运行 `NapCatAdapter`。退出时 `_shutdown()` 使用 `AsyncExitStack` 按依赖逆序清理，且任一阶段失败仍会继续执行剩余步骤：

1. `adapter.stop_accepting_events()`：停止向总线发布新上报，但保留 WebSocket 连接以继续接收在途 API 响应。
2. `bus.stop()`：停止入队并在超时时间（默认 5 秒）内排空总线。
3. 依次调用 `chat_consumer.stop()`、`poke_consumer.stop()`、`message_consumer.stop()`，等待各邮箱及在途 LLM 回复处理完毕并发送完成。
4. `adapter.stop()`：取消接收任务并关闭 NapCat WebSocket 连接。
5. `llm.close()`：关闭 `LLMManager` 中的全部 `AsyncOpenAI` 客户端。
6. `resources.close()`：清空已登记资源、归零内存配额并关闭 `httpx.AsyncClient`。

> 之所以把 `resources.close()` 放在最后，是因为在步骤 3 排空在途回复时，正在执行的 LLM 请求可能还需要通过 `ResourceStore` 读取已登记的多模态资源。

## LLM 与 Harness 内部架构

![LLM 与 Harness 内部架构图](assets/llm-harness-architecture.svg)

> 可编辑源文件：[llm-harness-architecture.excalidraw](assets/llm-harness-architecture.excalidraw) · 导出图片：[llm-harness-architecture.svg](assets/llm-harness-architecture.svg)

### `ConvService`、`HarnessEngine`、`SessionStore` 职责与调用关系

三者构成了最小多轮对话链路：`调用方 → ConvService → SessionStore / HarnessEngine → LLMManager`。

- **`SessionStore`（`src/lunia/harness/session.py`）**：
  - 使用不可变三元组 `SessionKey(adapter_id, conversation_type, conversation_id)` 隔离不同实例、不同会话类型的上下文。
  - 每个 `Session` 持有独立的 `messages: list[Message]` 与 `lock: asyncio.Lock`，通过 `get_or_create(key)` 懒创建并复用。
- **`ConvService`（`src/lunia/harness/conversation.py`）**：
  - 构造时接收 `engine`、`store`、`system_prompt` 和正整数 `max_turns`（默认 `20`）。
  - `chat(key, message, model="chat")` 执行时先获取会话并进入 `async with session.lock:`，保证**同一会话内的请求严格按序执行，不同会话可以并发调用模型**。
  - 校验输入 `message.role == "user"` 后，动态构造 `system` 消息并组装 `[system, *session.messages, message]` 提交给 `HarnessEngine.run()`（`system_prompt` 不会存入 `session.messages`）。
  - 仅在模型调用成功后才将 `[message, response.message]` 写入 `session.messages`，并按 `max_turns * 2` 整轮裁剪最旧消息；若模型调用抛异常或任务被取消，会话历史保持原样且锁正常释放。
- **`HarnessEngine`（`src/lunia/harness/engine.py`）**：
  - `run(request: LLMRequest) -> LLMResponse` 当前直接转发给 `LLMManager.complete(request)`。
  - 它独立于 `ConvService` 的意义在于预留未来执行循环边界（如 Tool Calling 多步循环、流式事件、运行中断），目前这些高级执行能力尚未实现。

### 统一数据模型（`src/lunia/llm/models.py`）

原 `llm/types.py` 已替换为不可变 dataclass 集合 `llm/models.py`，将内容片段、消息、请求和响应从具体模型协议解耦：

- `Role`：`Literal["system", "user", "assistant", "tool"]`。
- `ContentPart`：`TextPart(text)` | `ImagePart(resource_id)` | `FilePart(resource_id)`。
- `Message`：包含 `role`、`content: tuple[ContentPart, ...]`，以及为后续工具调用预留的 `tool_calls: tuple[ToolCall, ...]` 和 `tool_call_id: str | None`。
- `to_text(message)`：按顺序拼接消息中的 `TextPart`；若包含 `tool_calls`、`tool_call_id` 或任何非 `TextPart` 片段，直接抛出 `ValueError`，防止静默丢失多模态或工具信息。
- `LLMRequest`：包含内部模型别名 `model`、`messages`、可选 `max_tokens` 与预留字段 `tools: tuple[ToolDefinition, ...]`。
- `LLMResponse`：包含模型返回的 `message`、`model`（服务端返回的实际模型名）、可选 `usage: Usage`（`input_tokens` / `output_tokens` / `total_tokens`）和 `finish_reason`。

### OpenAI 兼容协议转换与调试日志（`src/lunia/llm/protocols/openai.py`）

`LLMManager` 按内部别名解析 `ModelConfig(provider, model_id)` 并路由到对应 Provider 的 `OpenAICompatibleClient`（按 Provider 复用，退出时 `close()` 会 `shield` 取消并尽量关闭全部客户端）。在 `OpenAICompatibleClient.complete()` 中：

1. **前置校验**：若 `tools` 非空，直接抛出 `ValueError`，不发出 HTTP 请求。
2. **消息转换（`to_openai_messages`）**：
   - `system` / `assistant` 角色通过 `to_text()` 转为纯文本字符串（不支持非文本片段或工具字段）。
   - `tool` 角色直接抛出 `ValueError`。
   - `user` 角色：若全部片段均为 `TextPart`，自动**降级为纯文本字符串**以兼容只接受字符串 `content` 的上游端点；若包含非文本片段，则先拒绝携带 `tool_calls`/`tool_call_id` 的消息，再通过 `to_openai_parts()` 转为内容数组（`TextPart` → `{"type": "text", ...}`，`ImagePart` → `{"type": "image_url", ...}`，`FilePart` → 抛出 `NotImplementedError`）。
3. **响应校验**：通过 `AsyncOpenAI`（默认超时 30s、重试 1 次）调用 Chat Completions 接口；拒绝空 `choices`、拒绝含 `tool_calls`/`function_call` 或工具相关 `finish_reason` 的响应、拒绝空白正文，最终将有效文本封装为 `Message(role="assistant", content=(TextPart(content),))`。
4. **分级调试日志**：
   - `INFO` 始终记录模型名、实际响应模型、`Usage` 与耗时。
   - 仅在 `LUNIA_DEBUG=1` 时，`lunia.llm.protocols.openai` 提升至 `DEBUG` 级，输出每张图片的 `resource_id`/`source`/`location`/`mime_type`、格式化请求 JSON 与完整响应文本；其中 `_messages_for_log()` 会将超过 64 字符的 `data:...;base64,...` 截断为 `… [已截断，原始 Base64 长度=N]`，且日志绝不输出 API Key 或 `Authorization` 头。

## ResourceStore 与多模态数据流

![ResourceStore 与多模态数据流图](assets/resource-multimodal-flow.svg)

> 可编辑源文件：[resource-multimodal-flow.excalidraw](assets/resource-multimodal-flow.excalidraw) · 导出图片：[resource-multimodal-flow.svg](assets/resource-multimodal-flow.svg)

### 资源模型与三种 Source 的区别（`src/lunia/resources/models.py`）

消息体中的 `ImagePart` 不直接携带二进制数据或巨型 Base64 字符串，而是只保存 `ResourceStore` 颁发的 `resource_id`（格式 `res_{uuid4().hex}`），避免在 `Session.messages` 与调试日志中复制大体积媒体载荷。

| 来源类型 | 持有内容 | `register()` 时的开销与检查 | `ResourceStore.read()` 行为 | OpenAI `ImagePart` 转换路径 | `remove()` 影响 |
| --- | --- | --- | --- | --- | --- |
| `URLSource(url)` | 远程 URL 字符串 | 不发起下载，不计入 `max_memory` | `httpx` 流式 GET（禁重定向、`15s` 单段 / `30s` 总超时、流式截断超限） | **URL 直传**：仅 `get()` 取出 URL，不调用 `read()`，也不校验 `mime_type` | 仅移除索引 |
| `FileSource(path)` | 本地 `Path` 对象 | 不读盘，不计入 `max_memory` | `asyncio.to_thread` 最多读取 `max_size + 1` 字节，超限抛 `ValueError` | **按需读取 + Base64**：正则校验有效 `image/*` MIME 后 `read()` 并编码为 `data:` URL | 仅移除索引，**不删除磁盘文件** |
| `BytesSource(data)` | 内存中的 `bytes` | 立即校验 `max_size` 与累计 `max_memory` | 直接返回内存中的 `bytes` | **按需读取 + Base64**：正则校验有效 `image/*` MIME 后 `read()` 并编码为 `data:` URL | 移除索引并扣减 `_memory_used` |

### 容量限制、并发限制与生命周期（`src/lunia/resources/store.py`）

- **容量限制**（构造时均校验为正整数，拒绝 `bool`）：
  - `max_size`（默认 `10 MiB`）：单个资源的最大字节数。`BytesSource` 在登记时检查，`FileSource` 在读盘时限制上限，`URLSource` 在流式读取每个 chunk 时即时截断并关闭响应流。
  - `max_resources`（默认 `4096`）：允许同时登记的资源条目总数。
  - `max_memory`（默认 `32 MiB`）：`BytesSource` 占用的累计内存上限；登记失败不会污染计数，移除或关闭后释放。
- **并发限制**：`read()` 受 `asyncio.Semaphore(max_concurrent_reads)`（默认 `4`）控制；异常或任务取消都会可靠归还许可，等待许可期间若仓库被关闭，拿到许可后会再次复检关闭状态并抛出 `RuntimeError`。
- **HTTP 读取保护**：`URLSource` 使用共享 `httpx.AsyncClient(timeout=15.0, follow_redirects=False)`，并在外层加 `asyncio.timeout(30.0)` 覆盖连接、响应头与正文全过程；遇到 3xx/4xx/5xx 会直接抛出 `httpx.HTTPStatusError` 并关闭响应流，不消费响应体。
- **关闭语义**：`close()` 会立即清空 `_resources` 与 `_memory_used`，缓存关闭任务并用 `asyncio.shield` 保护底层 `httpx.AsyncClient.aclose()`，确保并发或重复调用时底层客户端只关闭一次且幂等。

## 当前实现边界、技术债与安全限制

为了忠实反映项目现状，下面明确区分已落地能力与尚未实现部分：

| 领域 | 当前状态 | 说明 |
| --- | --- | --- |
| 多模态协议支持 | **已实现（仅 `user` 图片）** | `ResourceStore` + `ImagePart` + OpenAI 兼容协议已打通，并通过 `vision_chat.py` 实机验证了本地 PNG（Base64）和远程 WebP（URL 直传）的多轮读图；`FilePart` 抛 `NotImplementedError`，`system`/`assistant` 仅支持纯文本。 |
| NapCat 图片接入 | **尚未完成** | `adapters/napcat/parser.py` 仅在 `ImageSegment` 保留 `file`/`url` 文本字段，尚未登记到 `ResourceStore`；`ChatDemo` 当前仅提取 `TextSegment`。 |
| Tool Calling | **仅定义数据模型** | `ToolDefinition`、`ToolCall`、`Message.tool_calls`/`tool_call_id`、`Role="tool"`、`LLMRequest.tools` 已定义；OpenAI 协议层显式拒绝请求与响应中的工具调用，`HarnessEngine` 尚无工具执行循环。 |
| 流式响应 | **尚未实现** | 仅支持非流式单次返回。 |
| `Actor` / `History` / `Memory` | **尚未实现** | 尚无角色行为调度中心、决策模型、唯一在场状态机、持久化历史与长期记忆。 |

当前仍存在的技术债与资源访问安全限制：

1. **资源访问安全边界（接入不可信输入前必补）**：
   - `URLSource` 虽然禁用了 3xx 重定向并限制了超时和 10 MiB 体积，但**尚无 SSRF 防护**（未拦截回环地址、内网 IP 段或非白名单协议/域名），目前假定调用方仅传入可信 URL。
   - `FileSource` **尚无根目录白名单或路径穿越限制**，接入外部来源路径前必须增加访问范围约束。
2. **资源生命周期与重复编码开销**：
   - `ConvService` 按 `max_turns` 裁剪旧轮次时，不会自动调用 `ResourceStore.remove()` 清理被移出窗口的图片资源；`SessionStore` 也没有会话过期淘汰，长驻运行可能累积触及 `max_resources` 或 `max_memory`。
   - 若某条会话历史仍引用已被手动 `remove()` 的 `resource_id`，后续轮次在协议转换时会抛出 `KeyError`。
   - 多轮对话中只要含本地 `FileSource` 图片的轮次仍在窗口内，每一轮请求都会重新读盘并 Base64 编码，目前没有编码缓存或历史图片降级策略。
3. **运行时并发与配置边界**：
   - 虽然 `ConvService` 与 `SessionStore` 本身支持不同会话并发调用模型，但 `Runtime` 中 `ChatDemo` 挂在单个 `message_consumer`（`AsyncConsumer`）上，因此 QQ 入站消息目前仍是跨会话串行消费的。
   - `Runtime` 仍硬编码了 NapCat WS 地址（`ws://127.0.0.1:3799`）、DeepSeek 端点、`deepseek-flash` 模型和系统提示词，且不自动加载 `.env`。
   - `EventBus`（默认 1024）队列满时非阻塞拒收；名称缓存、会话缓存与资源登记表都在进程内存中，无持久化与 TTL 淘汰。

## 关键设计理由

### 为什么用 `EventEnvelope` 携带 `adapter_id`

`adapter_id` 标识的是具体的 Adapter **实例**（例如 `qq-main`、`qq-alt`），而不只是“QQ”这个平台类型。这样以后同时挂多个账号或接入多端时，消费者和 `SessionKey` 都不必感知底层连接细节，回复可以准确路由回来源实例，不同实例的会话也不会串线。

### 为什么分开 Event 和 Action

Event 表示**已经发生的事实**，Action 表示**希望执行的操作**。调用方只提交 `SendMessage` 或 `Poke`，不直接碰 `NapCatAPI`。`ActionRouter` 按实例定位 `AdapterProviders`，`ActionExecutor` 按行动类型分发，实例缺失、能力缺失和平台拒绝分别以 `LookupError`、`CapabilityError` 和 `ActionRejectedError` 区分。

### 为什么拆分 `ConvService`、`HarnessEngine` 与 `ResourceStore`

- 将会话管理（`ConvService` / `SessionStore`）与单次/多步执行（`HarnessEngine`）拆开后，未来引入 Tool Calling 循环、运行取消或由 `Actor` 接管上下文拼装时，不需要重写底层 `LLMManager`。
- 将媒体读取与配额控制抽进独立的 `ResourceStore`，并在 `Message` 中仅存 `resource_id`，让会话历史、日志系统和协议转换层保持轻量且与存储介质解耦，也为后续接入 NapCat 媒体、WebUI 上传或缓存复用打下基础。

### 为什么 NapCat 长期作为独立 Adapter 保留

不打算把 `adapters/napcat/` 改造成通用 OneBot 适配器，也不写通用 OneBot SDK。NapCat 内部允许按实际需要混用 OneBot 11、go-cqhttp 兼容接口和 NapCat 扩展；底层 `api/` 保留完整的分类协议方法，而 `provider.py` 只往上抽象 Lunia 真正用到的能力。以后接入 Telegram、Discord 或 WebUI 时，各自实现独立 Adapter 即可。

## 远期规划

| 名称 | 目标职责 |
| --- | --- |
| Actor | 角色行为与活动的统一调度中心，拥有最终行为控制权与唯一在场状态机 |
| Decision | 在 Actor 请求下快速判断是否行动、选择即时反应 |
| 完整 LLM Harness | 在现有 `harness/` 之上补齐 Tool Calling 循环、流式响应、中断控制与资源回收 |
| Experience / Memory | 持久化角色经历时间线（History）、按需互动上下文与长期记忆（Memory） |
| Game Agent（游戏智能体） | 在 Actor 调度下结合策略、算法或小模型完成游戏操作与即时互动 |
| WebUI & CLI / TUI | 面向数字房间、聊天与运维管理的图形与终端入口 |
| Worker / Nodes | 连接远端算力与游戏设备，主控节点保留唯一角色状态 |

PS：这些项目不属于近期开发任务。
