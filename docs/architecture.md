# 架构说明

这篇文档介绍 Lunia 当前实际运行的模块职责、数据流、Harness 与 LLM 内部结构、多模态资源系统、关键设计理由，以及当前边界、技术债和远期规划。具体事件字段见[事件说明](events.md)，运行与联调方式见[开发指南](development.md)。

## 定位与设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动框架，长期目标是做成陪伴型 Harness。聊天只是角色能做的事情之一，之后还可以参与社区、WebUI 互动和游戏。

### 架构原则

- **角色唯一性**：角色的行为控制和连续状态以后由 `Actor` 统一掌握，不挂靠在某个聊天平台、LLM Session 或协议端上。
- **统一事件空间**：外部平台经 Adapter 转成内部事件并包进 `EventEnvelope`，走同一套事件入口；不同领域可以使用各自的数据载荷，不必强行拉平。
- **感知不等于行动**：收到事件只表示“知道了”，不代表角色一定要关注或回复。角色在玩游戏或休息时也能继续接收后台事件。
- **依赖方向清晰**：上层逻辑不直接依赖 NapCat、Discord 或具体模型 SDK，而是通过内部事件、行动模型、资源引用与统一消息模型交互。
- **增量演进**：先保住能跑通的最小链路，优先复用成熟库，不为尚未落地的模块提前建空目录或重抽象。

### 工程原则

- **外部输入严格校验**：对平台报文、模型输出、工具调用参数、JSON Schema 与外部媒体资源等不可信边界执行显式校验、有限值检查与受控兜底。
- **内部可信模块遵循接口契约**：内部模块间依据清晰的数据结构与方法契约协作（如 `ToolRegistry` 注册期校验并共享只读 `ToolDefinition`，`HarnessEngine` 直接信任调用方传入的授权 `tools`）。
- **避免重复校验、防御性复制和不必要的抽象**：不在多层内部边界反复校验或盲目深拷贝已约定只读/不可变的对象，仅为真实存在的扩展点建立抽象。
- **底层基础设施不得硬编码上层业务模块**：例如 `core/logging.py` 通过 `get_opt_in_debug_logger()` 暴露按需调试能力，由上层模块自行声明，而不在日志基础设施中硬编码上层模块名称。
- **保持核心代码易于理解与维护**：优先显式数据流、小而内聚的模块和直接的控制流，控制复杂度以便单人长期演进。

## 整体架构与模块职责

![Lunia 当前整体架构图](assets/architecture.svg)

> 可编辑源文件：[architecture.excalidraw](assets/architecture.excalidraw) · 导出图片：[architecture.svg](assets/architecture.svg)

当前 `Runtime` 装配单个 `NapCatAdapter` 实例（`adapter_id="main"`）、事件总线、名称缓存与 Resolver、`ResourceStore`、`ActionRouter`、`LLMManager`、`ToolRegistry` / `ToolExecutor`、Harness 会话组件以及三个异步消费者。代码按职责分为下面几块：

| 模块组 | 主要职责 |
| --- | --- |
| `adapters/napcat/` | 维护 WebSocket 连接（鉴权、重连、`echo` 请求匹配）、将部分 OneBot 上报（`message`、`message_sent`、戳一戳、撤回）解析为 `ChatEvent`、按 6 个功能分类提供 108 个 `NapCatAPI` 方法，并通过 `NapCatMessageProvider` / `NapCatUserProvider` 向核心暴露能力。 |
| `core/events/` | 定义不可变聊天事件与 `EventEnvelope`，提供有界 FIFO 事件总线 `EventBus`、按事件类型同步派发的 `EventDispatcher`，以及各自带独立邮箱串行执行的 `AsyncConsumer`。 |
| `core/actions/`、`core/providers.py` | 定义 `AdapterProviders` 能力集合与 `SendMessage` / `Poke` 行动模型；`ActionRouter` 按 `adapter_id` 定位来源实例能力，`ActionExecutor` 按行动类型分发执行；错误类型定义在 `core/actions/errors.py`。 |
| `harness/` | `SessionStore` 按三元组键管理进程内 `Session` 与锁；`HarnessEngine` 通过 `complete`/`stream` 双路径共享同一工具循环并返回 `HarnessResult`；`ConvService` 拼装上下文、透传流式回调并按完整 `Turn` 原子提交和裁剪历史。 |
| `llm/` | 统一消息、工具调用、请求/响应与 `StreamEvent` 数据模型；`StreamAggregator` 将流式增量聚合为完整 `LLMResponse`；`LLMManager` 按别名路由模型、按 Provider 复用客户端并提供 `complete()` / `stream()` 双接口；`OpenAICompatibleClient` 转换文本、图片、`tool_calls` 与 SSE 流。 |
| `tools/` | `Tool` 绑定定义与异步 Handler；`ToolRegistry` 在注册期做 Draft 2020-12 Schema 校验并深拷贝隔离；`ToolExecutor` 执行授权白名单、有限数值 JSON 解析、Schema 校验、超时控制、脱敏回填与外部取消传播。 |
| `resources/` | 多模态资源管理系统：`URLSource`、`FileSource`、`BytesSource` 与 `Resource` 数据模型；`ResourceStore` 提供轻量登记、按需读取、单体积/数量/内存/并发限制与 HTTP 客户端生命周期管理。 |
| `resolvers/`、`formatters/`、`core/cache.py` | 进程内用户名与群名缓存，按需向 `UserProvider` 补查缺失的操作者资料，以及面向终端的可读事件格式化。 |
| `core/runtime.py`、`demo/`、`core/logging.py`、`__main__.py` | `Runtime` 负责组件装配、事件订阅与经由 `AsyncExitStack` 的逆序启停；`demo/chat.py` 提供接入 `ConvService` 的多轮文本对话演示（`ChatDemo`），`demo/chat_events.py` 提供聊天日志输出与被戳回戳；`logging.py` 配置彩色控制台、文件日志与 `get_opt_in_debug_logger` 按需调试机制；`__main__.py` 目前只是初始化占位入口。 |

## 运行时事件流与组件装配

### 入站与并发消费

1. `NapCatClient` 解码 WebSocket JSON 并按 `echo` 分流：带 `echo` 的响应直接唤醒对应 `call_api()` 的 Future，其余数据同步回调 `NapCatAdapter.on_event()`。
2. `NapCatAdapter` 调用 `parse_chat()` 转成不可变 `ChatEvent` dataclass（单条解析失败会记录并跳过，不支持的上报直接忽略），包装成 `EventEnvelope(adapter_id=self.adapter_id, event=event)` 后调用 `EventBus.publish()` 非阻塞入队。
3. `EventBus` 按入队顺序交给 `EventDispatcher.dispatch()`，分发器按 `envelope.event.kind` 同步调用订阅者并隔离单个订阅者的异常。
4. `Runtime` 挂了三个独立的 `AsyncConsumer`（默认邮箱容量 256），彼此并发、各自串行消化邮箱：
   - `chat_consumer` → `log_chat_event`：结合缓存与来源实例的 `UserProvider` 补全显示名称，格式化后写入控制台与日志文件。
   - `poke_consumer` → `reply_to_poke`：收到别人戳本账号时，通过 `ActionRouter` 提交 `Poke` 回戳来源实例。
   - `message_consumer` → `ChatDemo.handle`：跳过自身消息后仅提取 `TextSegment`；群聊命中 `lunia`（不区分大小写）或私聊来自 `TEST_QQ` 时，按 `(adapter_id, conversation_type, conversation_id)` 构造 `SessionKey`，调用 `ConvService.chat()`（默认空工具集合）进行多轮文本对话，再把 `to_text(result.response.message)` 经 `SendMessage` 发回来源实例。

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

### `ConvService`、`HarnessEngine`、`SessionStore` 职责与包含关系

调用方通过 `ConvService` 管理多轮会话；无状态的 `HarnessEngine` 使用 `LLMManager` 调用模型，并通过 `ToolExecutor` 执行工具。数据层级满足清晰的包含关系：**`Session` ⊃ 多个 `Turn` ⊃ 单次用户输入与多个 `Step` 产生的消息**（每个 `Step` 对应一次模型请求及其触发的一批顺序工具调用与回填）。

- **`SessionStore` / `Session` / `Turn`（`src/lunia/harness/session.py`、`models.py`）**：
  - `SessionKey(adapter_id, conversation_type, conversation_id)` 隔离不同实例与会话类型的上下文和锁。
  - 每个 `Session` 持有进程内 `turns: list[Turn]` 与专属 `asyncio.Lock`。`get_messages()` 按时间顺序展开全部已提交 `Turn` 中的消息。
  - `Turn` 是最小原子提交与裁剪单位，完整打包一次 `user` 输入及其后生成的全部 `assistant` / `tool` 消息，避免裁剪切断工具调用与结果配对。
- **`ConvService`（`src/lunia/harness/conversation.py`）**：
  - 构造时接收 `engine`、`store`、`system_prompt` 和正整数 `max_turns`（默认 `20`）。
  - `chat(key, message, model="chat", tools=(), *, stream=False, on_event=None)` 全程持有 `session.lock`，同会话严格串行、跨会话并发执行。
  - 每次调用动态在头部注入 `system_prompt`（不存入 `Session.turns`），拼装历史消息与本轮 `user` 消息交给 `HarnessEngine.run()`。
  - 仅在引擎正常返回 `HarnessResult` 后，才一次性提交完整 `Turn` 并按 `max_turns` 整轮裁剪；异常或外部取消会自动释放锁且不污染已有历史（但不会回滚中断前已发生的外部工具副作用）。
- **`HarnessEngine` 与 `HarnessResult`（`src/lunia/harness/engine.py`、`models.py`）**：
  - `run(request, *, stream=False, on_event=None) -> HarnessResult` 在独立工作消息列表上推进（不原地修改 `request.messages`），将 `request.tools` 中的工具名作为本轮授权白名单传给 `ToolExecutor`。
  - **`complete` / `stream` 双路径共享同一工具循环**：内部方法 `_invoke()` 在 `stream=False` 时调用 `LLMManager.complete()`，在 `stream=True` 时消费 `LLMManager.stream()`、送入 `StreamAggregator` 聚合为等价的 `LLMResponse`，并按事件到达顺序 `await on_event(event)`（`StreamHandler`）。循环主体的终态校验、工具执行与 Usage 累计在两条路径上完全一致。
  - **步数上限与 Usage 累计规则**：`max_steps` 默认 `8`，限制单轮模型调用总次数；第 `max_steps` 步若仍返回 `tool_calls`，直接抛出 `RuntimeError` 并**跳过该批工具执行**（防止产生无法回填的外部副作用）。遇到非 `stop` / `tool_calls` 终态则抛出 `ValueError`。全轮 `usage` 逐项累加各步统计，只要任意一步服务端未返回 `usage`，整轮累计值即降级为 `None`。正常完成时返回 `HarnessResult(response, messages, usage)`，其中 `messages` 仅包含本轮新产生的消息。

### Native Tool Calling：`ToolRegistry` 与 `ToolExecutor`（`src/lunia/tools/`）

- **`ToolRegistry`（`src/lunia/tools/registry.py`）**：
  - 在 `register(Tool(definition, handler))` 入口严格校验工具名非空、不重复，对输入 `parameters` 做一次深拷贝隔离调用方后续修改，并校验顶层及全部递归子 schema 均符合 JSON Schema Draft 2020-12。
  - `get()` / `definitions()` 向内部可信模块共享只读 `ToolDefinition`，避免在热路径重复深拷贝。
- **`ToolExecutor`（`src/lunia/tools/executor.py`）**：
  - `execute(call, allowed_tools) -> Message` 按严格顺序执行：先校验 `call.name in allowed_tools`（避免暴露未授权工具是否存在）→ 查注册表 → 有限数值 JSON 解析（拒绝 `NaN` / `Infinity` / 溢出浮点）→ 要求顶层为 JSON 对象 → `Draft202012Validator` 校验 → `asyncio.timeout(timeout)`（默认 `30.0s`）下执行异步 Handler。
  - 上述可恢复失败（未授权、不存在、参数非法、Schema 不通过、Handler 抛异常或返回非字符串）一律转为与 `call.id` 配对的脱敏 `role="tool"` 消息回填模型继续推理，日志与回填文本均不暴露原始敏感参数或异常详情。
  - **超时与副作用边界**：一旦 `deadline.expired()` 为真（即便 Handler 在取消时吞掉异常或返回结果），统一回填 `"工具执行超时，外部操作状态未知"`，绝不假定外部副作用未发生；而 Handler 在未超时状态下自行抛出 `TimeoutError` 则归类为 `handler_error`。
  - **取消传播**：外部 `asyncio.CancelledError`（未触发执行器超时）与 Schema 内部 `$ref` 无法解析错误不会转为工具结果，而是原样向上传播。

### 统一数据模型与流式聚合（`src/lunia/llm/models.py`、`aggregator.py`）

`llm/models.py` 以不可变 dataclass 将内容片段、消息、工具调用、请求/响应和流式事件从具体模型协议解耦：

- `Role`：`Literal["system", "user", "assistant", "tool"]`。
- `ContentPart`：`TextPart(text)` | `ImagePart(resource_id)` | `FilePart(resource_id)`。
- `Message`：包含 `role`、`content: tuple[ContentPart, ...]`，以及 Assistant 使用的 `tool_calls: tuple[ToolCall, ...]` 和 Tool 使用的 `tool_call_id: str | None`。
- `parts_to_text(content)` / `to_text(message)`：按顺序拼接 `TextPart`；若包含 `tool_calls`、`tool_call_id` 或任何非 `TextPart` 片段，直接抛出 `ValueError`，防止静默丢失多模态或工具信息。
- `LLMRequest`：包含内部模型别名 `model`、`messages`、可选 `max_tokens` 与本轮授权工具 `tools: tuple[ToolDefinition, ...]`。
- `LLMResponse`：包含模型返回的 `message`、`model`（服务端实际模型名）、可选 `usage: Usage`（`input_tokens` / `output_tokens` / `total_tokens`）和 `finish_reason`。
- `StreamEvent`：`TextDelta(text)` | `ToolCallDelta(index, id, name, arguments)` | `StreamEnd(model, finish_reason, usage)`。
- **`StreamAggregator`（`src/lunia/llm/aggregator.py`）**：按顺序 `feed()` 吸收 `StreamEvent`，拒绝 `StreamEnd` 后的脏事件、非法 `index` 及同 `index` 的 `id`/`name` 冲突；`build()` 按 `sorted(index)` 还原交错到达的工具调用顺序，执行与非流式一致的终态与字段校验（非 `stop` / `tool_calls` 异常终态仅保留文本、丢弃不完整工具片段），产出标准 `LLMResponse`。

### OpenAI 兼容协议、流关闭与调试日志（`src/lunia/llm/manager.py`、`protocols/openai.py`）

`LLMManager` 按内部别名解析 `ModelConfig(provider, model_id)` 并按 Provider 复用 `OpenAICompatibleClient`，对外提供 `complete()` 与 `stream()` 双接口；退出时 `close()` 会 `shield` 取消并尽量关闭全部客户端。协议客户端使用 `AsyncOpenAI` 调用 Chat Completions，默认超时 30 秒、重试 1 次。

1. **请求转换**：工具定义转为 `tools`，为空时省略该字段。`system` 与纯文本 `user` 消息使用字符串 `content`。多模态 `user` 消息把文本和图片转为内容数组，遇到 `FilePart` 时抛出 `NotImplementedError`。`assistant` 可携带文本和 `tool_calls`，`tool` 携带文本和 `tool_call_id`。
2. **工具配对**：入站和出站的工具调用 ID 必须是非空、非纯空白字符串，且同批唯一。出站时，Assistant 工具调用后必须紧跟该批所有 Tool 结果。结果按 ID 配对，顺序可不同，每个 ID 仅回填一次。孤立、未知、重复或缺少结果，以及中途插入其他角色消息，都会在发送前抛出 `ValueError`。
3. **非流式与流式响应校验**：
   - 非流式 `complete()`：`stop` 要求有效文本且无工具调用，`tool_calls` 要求至少一个有效工具调用；异常终态（`length`、`content_filter` 等）保留原始原因与已有文本并忽略可能残缺的工具字段；拒绝空 `choices`、缺失或无效 `finish_reason` 与旧版 `function_call`。
   - 流式 `stream()`：显式传入 `stream=True` 与 `stream_options={"include_usage": True}`；逐块产出 `TextDelta` 与 `ToolCallDelta`；收到合法 `finish_reason` 后继续读取尾部无 `choices` 的 `usage` 分块（拒绝重复 `finish_reason` 或终态后的额外增量），仅在流完整正常结束后产出唯一的 `StreamEnd`。
4. **异步生成器关闭与取消传播**：
   - `OpenAICompatibleClient.stream()` 使用 `async with stream:` 绑定底层 SDK 流生命周期，`LLMManager.stream()` 与 `HarnessEngine._invoke()` 逐层使用 `async with aclosing(events):`。
   - 一旦调用方提前退出、`StreamHandler` 抛异常、聚合校验失败、网络断流或外层任务被 `cancel()`，底层异步生成器与 HTTP SSE 连接会被立即关闭释放，同时释放 `Session.lock` 并保留原有历史。
   - **与未来主动打断的区别**：当前机制属于**被动取消传播与资源安全清理**（响应外层协程取消或错误），尚未提供面向运行时的外部主动取消句柄、实时补话打断或流草稿仲裁机制。
5. **分级与按需调试日志**：
   - `INFO` 始终记录请求模型、实际响应模型、`finish_reason`、`Usage` 与耗时。
   - `lunia.llm.protocols.openai` 与 `lunia.harness.engine` 各自通过 `core/logging.py` 的 `get_opt_in_debug_logger()` 声明按需调试，仅在 `LUNIA_DEBUG=1` 时向控制台和日志文件输出图片元信息、格式化请求 JSON（含 `stream` 与 `stream_options`）、非流式响应详情及流式聚合后的完整 `LLMResponse`。`_messages_for_log()` 自动截断超过 64 字符的图片 Data URL 的 Base64 部分并记录原始长度；API Key 与 `Authorization` 请求头绝不进入日志。

## ResourceStore 与多模态数据流

![ResourceStore 与多模态数据流图](assets/resource-multimodal-flow.svg)

> 可编辑源文件：[resource-multimodal-flow.excalidraw](assets/resource-multimodal-flow.excalidraw) · 导出图片：[resource-multimodal-flow.svg](assets/resource-multimodal-flow.svg)

### 资源模型与三种 Source 的区别（`src/lunia/resources/models.py`）

消息体中的 `ImagePart` 保存 `ResourceStore` 颁发的 `resource_id`（格式 `res_{uuid4().hex}`），让会话历史只需保存资源引用。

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
| Native Tool Calling 与工具循环 | **已实现并完成真实 API 联调** | `ToolRegistry`、`ToolExecutor`、OpenAI 兼容协议双向转换及 `HarnessEngine` 顺序多步工具循环、`Turn` 整轮提交与 `Usage` 累计均已落地，并通过离线测试与 `tests.manual.tool_chat` 真实 API 联调。 |
| Streaming 流式输出与取消传播 | **已实现基础流式（已联调）** | `LLMManager.stream()`、`OpenAICompatibleClient.stream()`、`StreamEvent`、`StreamAggregator` 与 `StreamHandler` 已与 `HarnessEngine` 工具循环打通，具备 `aclosing` 连接释放与被动取消传播，已通过离线集成测试与 `tests.manual.stream_chat` 真实 API 联调。 |
| 外部主动取消与实时打断入口 | **尚未实现** | 尚无外部主动取消句柄、实时补话打断、草稿缓冲与运行仲裁机制。 |
| NapCat 多模态接入 | **尚未实现** | `adapters/napcat/parser.py` 仅在 `ImageSegment` 保留 `file`/`url` 文本字段，尚未登记到 `ResourceStore`；`ChatDemo` 当前仅提取 `TextSegment`。 |
| Resource 持久化与生命周期管理 | **尚未实现** | `ResourceStore` 仅驻留内存，无持久化与自动回收（Turn 裁剪不会自动 `remove()` 资源），且缺少 SSRF / 路径白名单与本地图片编码缓存。 |
| Session 持久化与 Resolver 缓存治理 | **尚未实现** | `SessionStore` 与名称缓存仅驻留进程内存，无持久化、TTL 或淘汰策略。 |
| `Actor` / `History` / `Memory` / `XMLite` | **尚未实现** | 尚无角色行为调度中心、决策模型、唯一在场状态机、持久化历史、长期记忆与 `XMLite` 相关实现。 |

当前仍存在的技术债与资源访问安全限制：

1. **资源访问安全边界（接入不可信输入前必补）**：
   - `URLSource` 虽然禁用了 3xx 重定向并限制了超时和 10 MiB 体积，但**尚无 SSRF 防护**（未拦截回环地址、内网 IP 段或非白名单协议/域名），目前假定调用方仅传入可信 URL。
   - `FileSource` **尚无根目录白名单或路径穿越限制**，接入外部来源路径前必须增加访问范围约束。
2. **资源生命周期与重复编码开销**：
   - `ConvService` 按 `max_turns` 裁剪旧轮次时，不会自动调用 `ResourceStore.remove()` 清理被移出窗口的图片资源；`SessionStore` 也没有持久化与会话过期淘汰，长驻运行可能累积触及 `max_resources` 或 `max_memory`。
   - 若某条会话历史仍引用已被手动 `remove()` 的 `resource_id`，后续轮次在协议转换时会抛出 `KeyError`。
   - 多轮对话中只要含本地 `FileSource` 图片的轮次仍在窗口内，每一轮请求都会重新读盘并 Base64 编码，目前没有编码缓存或历史图片降级策略。
3. **取消边界、工具副作用与运行时并发**：
   - 当前取消传播与失败隔离仅保证 `Session.turns` 不被残缺历史污染且锁正常释放，若中途已执行带外部副作用的工具调用，其外部状态不会自动回滚；`ChatDemo` 也是在 `ConvService` 提交 Turn 后再执行 `SendMessage`，未区分生成成功与平台送达确认。
   - 虽然 `ConvService` 与 `SessionStore` 本身支持不同会话并发调用模型，但 `Runtime` 中 `ChatDemo` 挂在单个 `message_consumer`（`AsyncConsumer`）上，因此 QQ 入站消息目前仍是跨会话串行消费的。
   - `Runtime` 仍硬编码了 NapCat WS 地址（`ws://127.0.0.1:3799`）、DeepSeek 端点、`deepseek-flash` 模型和系统提示词，且不自动加载 `.env`。
   - `EventBus`（默认 1024）队列满时非阻塞拒收；Resolver 名称缓存、会话存储与资源登记表都在进程内存中，无持久化与 TTL 淘汰。

## 关键设计理由

### 为什么用 `EventEnvelope` 携带 `adapter_id`

`adapter_id` 标识的是具体的 Adapter **实例**（例如 `qq-main`、`qq-alt`），而不只是“QQ”这个平台类型。这样以后同时挂多个账号或接入多端时，消费者和 `SessionKey` 都不必感知底层连接细节，回复可以准确路由回来源实例，不同实例的会话也不会串线。

### 为什么分开 Event 和 Action

Event 表示**已经发生的事实**，Action 表示**希望执行的操作**。调用方只提交 `SendMessage` 或 `Poke`，不直接碰 `NapCatAPI`。`ActionRouter` 按实例定位 `AdapterProviders`，`ActionExecutor` 按行动类型分发，实例缺失、能力缺失和平台拒绝分别以 `LookupError`、`CapabilityError` 和 `ActionRejectedError` 区分。

### 为什么拆分 `ConvService`、`HarnessEngine`、`ToolExecutor` 与 `ResourceStore`

- 会话锁与 `Turn` 提交/裁剪由 `ConvService` 和 `SessionStore` 负责，无状态工具循环与流式/非流式汇聚由 `HarnessEngine` 负责，授权/参数校验与超时隔离由 `ToolExecutor` 负责，底层 `LLMManager` 专注模型路由与协议客户端复用，避免职责混杂和多层重复校验。
- 将媒体读取与配额控制抽进独立的 `ResourceStore`，并在 `Message` 中仅存 `resource_id`，让会话历史、日志系统和协议转换层保持轻量且与存储介质解耦，也为后续接入 NapCat 媒体、WebUI 上传或缓存复用打下基础。

### 为什么 NapCat 长期作为独立 Adapter 保留

不打算把 `adapters/napcat/` 改造成通用 OneBot 适配器，也不写通用 OneBot SDK。NapCat 内部允许按实际需要混用 OneBot 11、go-cqhttp 兼容接口和 NapCat 扩展；底层 `api/` 保留完整的分类协议方法，而 `provider.py` 只往上抽象 Lunia 真正用到的能力。以后接入 Telegram、Discord 或 WebUI 时，各自实现独立 Adapter 即可。

## 远期规划

| 名称 | 目标职责 |
| --- | --- |
| Actor | 角色行为与活动的统一调度中心，拥有最终行为控制权与唯一在场状态机 |
| Decision | 在 Actor 请求下快速判断是否行动、选择即时反应 |
| Harness 演进与治理 | 在现有工具循环与基础流式之上，补齐外部主动取消与实时打断入口、Session 持久化、Resource 持久化与生命周期回收、Resolver 缓存治理及 NapCat 多模态接入 |
| Experience / Memory / XMLite | 持久化角色经历时间线（`History`）、按需互动上下文、长期记忆（`Memory`）与规划中的结构化协议/表达能力（`XMLite`） |
| Game Agent（游戏智能体） | 在 Actor 调度下结合策略、算法或小模型完成游戏操作与即时互动 |
| WebUI & CLI / TUI | 面向数字房间、聊天与运维管理的图形与终端入口 |
| Worker / Nodes | 连接远端算力与游戏设备，主控节点保留唯一角色状态 |

PS：以上项目均尚未实现，不作为已完成能力承诺。
