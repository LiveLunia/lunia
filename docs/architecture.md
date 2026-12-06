# 架构说明

这篇文档记录 Lunia 截至 R2 阶段实际运行的模块职责、运行时事件流、最小 Actor 架构、Harness 与 LLM 职责边界、多模态资源系统，以及已确认的架构决策、阶段进展、已知限制与开放研究问题。具体事件字段见[事件说明](events.md)，配置、测试与联调方式见[开发指南](development.md)，版本变更见[更新日志](../CHANGELOG.md)。

## 定位与设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动框架，长期目标是构建陪伴型角色运行时。聊天只是角色能做的事情之一，未来还可以参与社区、WebUI 互动与游戏。

### 核心架构原则

- **角色主体唯一性**：`Actor` 是角色主体，持有角色状态与行为协调权，不挂靠在某个聊天平台、LLM Session 或单次 Agent Loop 上。
- **统一事件空间**：外部平台经 Adapter 转成不可变内部事件并包进 `EventEnvelope`，走同一套事件入口；原始事件与补全后的感知视图保持分离。
- **感知不等于行动**：收到事件只表示“知道了”，不代表角色一定要关注或回复。
- **依赖方向清晰**：上层逻辑不直接依赖 NapCat、Discord 或具体模型 SDK，而是通过内部事件、行动模型、资源引用与统一消息模型协作。
- **增量演进**：优先保住最小可用闭环，不为尚未定型的研究方向提前堆砌重抽象或空目录。

### 工程原则

- **外部输入严格校验**：在配置文件、平台报文、模型输出、工具调用参数、JSON Schema 与外部媒体资源等不可信边界执行显式校验、有限值检查与脱敏兜底。
- **内部可信模块遵循接口契约**：内部模块依托不可变 dataclass、清晰类型签名与只读共享协作（如启动期收敛为只读 `RuntimeConfig`，`ToolRegistry` 注册期校验并共享只读 `ToolDefinition`，`HarnessEngine` 直接信任调用方传入的授权 `tools`）。
- **避免重复校验、防御性复制与过度抽象**：仅为真实存在的扩展点建模，保持控制流直接可读。
- **底层基础设施不硬编码上层业务模块**：例如 `core/logging.py` 通过 `get_opt_in_debug_logger()` 暴露按需调试能力，由上层模块自行声明。

## 整体架构与模块职责

![Lunia 当前整体运行时架构图](assets/architecture.svg)

> 可编辑源文件：[architecture.excalidraw](assets/architecture.excalidraw) · 导出图片：[architecture.svg](assets/architecture.svg)

当前 `Runtime` 由最小 YAML 配置（`config.py`）驱动装配：单个 `NapCatAdapter` 实例（按配置 `napcat.adapter_id` 命名）、事件总线与分发器、带 TTL/LRU 的名称缓存与共享 Resolver、`ResourceStore`、`ActionRouter`、`LLMManager`、`ToolRegistry` / `ToolExecutor`、Harness 会话组件、`Actor` 以及三路异步消费者。模块职责划分如下：

| 模块组 | 主要职责 |
| --- | --- |
| `config.py`、`config.example.yaml` | R2 最小 YAML 运行配置加载器。在启动入口校验 `napcat`、`llm`（多 Provider、多模型别名与模型级默认 `generation` 参数）、`harness.max_turns`、`actor` 字段及跨节引用；密钥仅在 YAML 中声明环境变量名并从进程环境读取，隐藏于 `repr`。 |
| `actor/` | R2 最小角色主体层：`state.py` 定义 `ActorIdentity`、`ActorState`、`Presence`、`Activity`、`Focus`；`actor.py` 实现 `Actor`，正式接管 `Runtime` 聊天响应，统筹全事件感知补全、角色视角格式化、最小回复过滤、提示词注入与出站行动。 |
| `adapters/napcat/` | 维护 WebSocket 连接（Bearer 鉴权、重连、`echo` 请求匹配）、将受支持 OneBot 上报（`message`、`message_sent`、戳一戳、撤回）解析为不可变 `ChatEvent`、按 6 个分类提供 108 个 `NapCatAPI` 方法；通过 `NapCatMessageProvider` / `NapCatUserProvider` / `NapCatConversationProvider` 暴露能力，并在消息发送成功后通过 `_on_message_sent` 将自身消息合成为 `MessageEvent` 回流至 `EventBus`。 |
| `core/events/` | 定义不可变聊天事件与 `EventEnvelope`，提供有界 FIFO 事件总线 `EventBus`、按 `event.kind` 同步派发的 `EventDispatcher`，以及各自带独立邮箱串行执行的 `AsyncConsumer`。 |
| `core/actions/`、`core/providers.py` | 定义 `AdapterProviders`（`message` / `user` / `conversation`）能力集合与 `SendMessage` / `Poke` 行动模型；`ActionRouter` 按 `adapter_id` 定位实例能力，`ActionExecutor` 分发执行；错误类型定义在 `core/actions/errors.py`。 |
| `resolvers/`、`core/cache.py` | `core/cache.py` 提供基于单调时钟的 TTL + LRU 有界内存缓存（`UserNameCache` 默认 600s/4096，`ConversationCache` 默认 600s/1024）；`resolvers/event.py` 提供共享补全函数 `resolve_event()`，协同 `UserNameResolver` 与 `ConversationResolver` 返回补全后的 `EventEnvelope` 副本，不修改原始事件。 |
| `formatters/` | 纯字符串呈现层，无资源读取、网络查询或模型调用：`ui.py` 维护 `PLATFORM_NAMES`、位置/昵称/消息段格式化及带 `<-` 标记的观测格式 `format_chat_event()`；`actor.py` 复用基础规则提供无方向标记、面向角色视角（`你` / `自己`）的 `format_actor_event()`。 |
| `harness/` | 会话执行与工程并发层：`SessionStore` 按 `SessionKey` 隔离进程内 `Session` 与 `asyncio.Lock`；`models.py` 定义 `PromptPosition`、`PromptInjection`、`HarnessResult`、`Turn`；`HarnessEngine` 通过 `complete`/`stream` 双路径共享工具循环；`ConvService` 负责动态组装 `PromptInjection(system)`、整轮 `Turn` 原子提交与窗口裁剪。 |
| `llm/` | 统一消息、工具调用、请求/响应与 `StreamEvent` 数据模型；`config.py` 支持模型级默认生成参数（`temperature`、`max_tokens`、`reasoning_effort`）；`LLMManager` 按别名路由、合并生成参数（请求显式参数优先）并按 Provider 复用客户端；`OpenAICompatibleClient` 通过 `omit` 通用透传可选参数，支持多模态图片、`tool_calls` 配对与 SSE 流式；`StreamAggregator` 聚合并校验流增量。 |
| `tools/` | `Tool` 绑定定义与异步 Handler；`ToolRegistry` 在注册期执行 Draft 2020-12 Schema 校验并深拷贝隔离；`ToolExecutor` 执行授权白名单、有限数值 JSON 解析、Schema 校验、超时隔离、脱敏回填与取消传播。 |
| `resources/` | 多模态资源管理系统：`URLSource`、`FileSource`、`BytesSource` 与 `Resource` 模型；`ResourceStore` 提供轻量 `res_*` 登记、按需读取、单体积/条目数/内存/并发配额与流式 HTTP 防护。 |
| `core/runtime.py`、`demo/`、`core/logging.py`、`__main__.py` | `Runtime` 负责配置驱动装配、事件订阅与经 `AsyncExitStack` 的 9 步逆序排空；`demo/chat_events.py` 提供共享 `resolve_event()` 的观测日志 `log_chat_event` 与临时保留的 `reply_to_poke`；`demo/chat.py`（`ChatDemo`）已由 `Actor` 接管退出运行时装配，仅保留用于独立回归测试与多模态 URL 登记参考；`logging.py` 配置彩色控制台、文件日志与 `get_opt_in_debug_logger()`。 |

## 运行时事件流与组件装配

### 入站、自身回流与三路并发消费

1. `NapCatClient` 解码 WebSocket JSON 并按 `echo` 分流：带 `echo` 的回包唤醒对应 `call_api()` Future，其余上报同步回调 `NapCatAdapter.on_event()`。
2. `NapCatAdapter` 调用 `parse_chat()` 将报文转为不可变 `ChatEvent`（单条解析失败记录并跳过），包装为 `EventEnvelope(adapter_id=self.adapter_id, event=event)` 后通过 `EventBus.publish()` 非阻塞入队；另外，当出站 `NapCatMessageProvider.send_message()` 发送成功并获得有效 `message_id` 时，会回调 `NapCatAdapter._on_message_sent()` 合成自身 `MessageEvent`（`actor_id == account_id`）回流到 `EventBus`，保证即使平台未推送 `message_sent`，下游也能统一感知自身发言。
3. `EventBus` 按入队顺序交给 `EventDispatcher.dispatch()`，按 `envelope.event.kind` 同步调用各订阅者并隔离异常。
4. `Runtime` 装配三路独立的 `AsyncConsumer`（默认邮箱容量 256），彼此并发、各自串行处理邮箱：
   - `actor_consumer` → `Actor.handle`：订阅全部聊天事件（`chat.message`、`chat.poke`、`chat.recall`），接收原始 `EventEnvelope`、协调感知补全并执行最小回复闭环。
   - `chat_consumer` → `log_chat_event`：订阅全部聊天事件，复用共享 `resolve_event()` 后通过 `format_chat_event()` 写入控制台与 `logs/lunia.log`。
   - `poke_consumer` → `reply_to_poke`：订阅 `chat.poke`，收到他人戳本账号时经 `ActionRouter` 发回 `Poke`（临时保留的演示处理器，后续并入 `Actor` 统一行为协调）。

### 启动与 9 步逆序排空释放

`Runtime.__init__` 依据 `RuntimeConfig` 装配核心组件，将同一份 `ResourceStore` 注入 `LLMManager`，并将 `providers_by_adapter` 同时共享给 `ActionRouter`、`Actor` 与 `log_chat_event`。

启动时依次拉起 `EventBus` → 调用 `actor.start()`（`presence` 置为 `"online"`）→ 启动三路 `AsyncConsumer` → 启动并运行 `NapCatAdapter`。退出或异常时，`_shutdown()` 通过 `AsyncExitStack` 按依赖逆序执行 9 步清理（任一步失败仍继续执行后续步骤）：

1. `adapter.stop_accepting_events()`：停止向总线发布新上报，但保留 WebSocket 连接以继续接收在途 API 回包。
2. `bus.stop()`：停止入队并在超时内（默认 5 秒）排空事件总线。
3. `actor_consumer.stop()`：等待 Actor 邮箱及在途 LLM 回复处理并发送完毕。
4. `actor.stop()`：在途对话结束后将 `ActorState` 重置为 `presence="offline"`、`activity="idle"`、`focus=None`。
5. `chat_consumer.stop()`：排空聊天观测日志邮箱。
6. `poke_consumer.stop()`：排空回戳演示邮箱。
7. `adapter.stop()`：取消接收任务并关闭 NapCat WebSocket 连接。
8. `llm.close()`：关闭 `LLMManager` 中的全部 `AsyncOpenAI` 客户端。
9. `resources.close()`：清空已登记资源、归零内存配额并关闭 `httpx.AsyncClient`。

> `actor.stop()` 排在 `actor_consumer.stop()` 之后，确保在途模型请求执行期间 `ActorState` 仍准确反映 `chatting` 与当前 `Focus`；`resources.close()` 排在最后，确保排空期间在途请求仍可读取已登记资源。

## Actor 最小架构与感知/行为闭环

### Actor 感知与行为闭环

R2 阶段引入最小 `Actor`（`src/lunia/actor/actor.py`、`state.py`），正式接管原 `ChatDemo` 在 `Runtime` 中的聊天响应职责：

- **最小角色状态模型（`actor/state.py`）**：
  - `ActorIdentity(id, name)`：稳定的跨平台角色身份，独立于具体 Adapter 与 QQ 账号。
  - `ActorState`：由 `Actor` 独占维护，包含 `presence: Literal["online", "offline"]`、`activity: Literal["idle", "chatting"]` 和 `focus: Focus | None`。
  - `Focus(adapter_id, conversation_type, conversation_id)`：记录角色当前主要关注的目标会话。进入对话时更新为目标会话并在单次回复完成后保留，可随角色切换对话转移、扩散或收回，**不与单次 LLM 请求生命周期绑定**（当前仅在 `Actor.stop()` 时重置收回）。
- **全事件接收与自身行为识别**：
  - `Actor` 订阅 `chat.message`、`chat.poke`、`chat.recall` 全量事件。
  - `_should_respond()` 首先通过 `event.actor_id == event.account_id` 识别并跳过自身行为（包含 `message_sent` 上报及 `_on_message_sent` 内部回流），防止自激回复；随后校验来源 `adapter_id`、私聊白名单 `private_allowlist`（保留图片等非文本段、跳过全空白消息）与群聊关键词 `group_trigger`（对拼接的 `TextSegment` 做忽略大小写子串匹配）。
- **提示词持有与行动链路**：
  - `Actor` 持有配置中的 `system_prompt`，通过 `_build_injections()` 生成 `(PromptInjection(content=self._system_prompt, position="system"),)`。
  - 仅在 `MessageEvent` 通过过滤后进入 `_chat()`：更新 `activity` 与 `focus`，将角色视角感知字符串包装为 `role="user"` 消息交给 `ConvService.chat()`，再把非空文本回复经 `ActionRouter.execute(SendMessage(...))` 发回来源实例。
  - `ActionRejectedError` 与其他未预期异常在 `Actor.handle()` 内捕获并记录日志，确保单条事件故障不中断消费循环。
- **未触发模型调用事件的现状**：
  - 自身事件、被过滤的消息、`PokeEvent` 与 `RecallEvent` 同样会走完 `resolve_event()` 和 `format_actor_event()`（记入 `DEBUG` 级 `Actor perception` 日志），但**尚未写入独立的角色 `History`**。

### Resolver、Formatter 与 Actor 的分离关系

R2 阶段明确将「原始事件」「感知补全」与「纯字符串呈现」拆分为三道清晰边界：

1. **原始事件与补全后感知事件分离**：
   - `EventBus` 与 `EventDispatcher` 投递的始终是不可变原始 `EventEnvelope`。
   - `resolvers/event.py` 提供共享函数 `resolve_event(envelope, providers_by_adapter=..., user_resolver=..., conversation_resolver=...)`，由 `Actor.handle()` 与 `log_chat_event()` 共用。
   - `resolve_event()` 按 `envelope.adapter_id` 查找来源实例的 `UserProvider` 与 `ConversationProvider`，经 `UserNameResolver` / `ConversationResolver` 结合共享 TTL/LRU 缓存按需补查缺失资料，最后用 `dataclasses.replace()` 返回携带补全事件的新 `EventEnvelope` 副本，**绝不原地修改原始事件**；缺少 `adapter_id` 或 Provider 时平滑退化为纯缓存补全。
2. **纯字符串双呈现层（无 I/O、无模型调用）**：
   - `formatters/ui.py` 提供共享的 `PLATFORM_NAMES`（QQ / WeChat / Telegram / Discord / Web / CLI）、`format_location()`（如 `[QQ][群聊 | 夜谈群]`、`[Discord][频道 | general]`、`[QQ][私聊]`）、`format_display_name()`、`format_segments()`（媒体段输出 `[图片]`/`[语音]`/`[视频]` 等占位，引用段输出 `\n↳ [引用消息, 尚未展开]\n`），以及带 `<-` 入站方向标记的 `format_chat_event()` 供日志与终端观测使用。
   - `formatters/actor.py` 提供 `format_actor_event()`，复用基础格式并去掉观测箭头 `<-`，以角色视角将自身账号操作者与被戳目标映射为「你」/「自己」（如 `[QQ][群聊 | 夜谈群] 小明: 你好`、`[QQ][群聊 | 夜谈群] 你戳了戳自己`）。
   - Formatter 层**严格保持纯字符串转换**，不承担资源下载、引用消息查询或视觉模型调用。

## Actor、Harness 与 LLM 的职责边界

### 详细内部执行链路（Harness、工具循环与流式聚合）

![LLM 与 Harness 内部架构图](assets/llm-harness-architecture.svg)

> 可编辑源文件：[llm-harness-architecture.excalidraw](assets/llm-harness-architecture.excalidraw) · 导出图片：[llm-harness-architecture.svg](assets/llm-harness-architecture.svg)

数据层级保持清晰的包含关系：**`Session` ⊃ 多个 `Turn` ⊃ 单次用户输入与多个 `Step` 产生的消息**。

- **`SessionStore` / `Session` / `Turn`（`src/lunia/harness/session.py`、`models.py`）**：
  - `SessionKey(adapter_id, conversation_type, conversation_id)` 隔离进程内会话历史与 `asyncio.Lock`（同会话串行、跨会话并发）。这属于**工程级并发隔离**，独立于上层 Actor 的角色行为调度。
  - `Turn` 作为最小原子提交与裁剪单位，完整打包单次 `user` 输入及其触发的全部 `assistant` / `tool` 消息，避免裁剪切断工具调用配对。
- **`PromptInjection` 与 `ConvService`（`src/lunia/harness/models.py`、`conversation.py`）**：
  - `ConvService.__init__(engine, store, max_turns=20)` 不再固定持有 `system_prompt`。提示词内容与注入策略由调用方（如 `Actor`）持有，每次调用 `chat(key, message, model="chat", tools=(), *, injections=(), stream=False, on_event=None)` 显式传入 `injections: tuple[PromptInjection, ...]`。
  - `PromptPosition = Literal["system"] | int`。当前 `ConvService.chat()` 支持 `position="system"`：按传入顺序以 `"\n\n"` 拼接为单条动态 `role="system"` 消息置于请求头部（不写入 `Session.turns`）；遇到非 `"system"` 的整数深度位置，会在模型调用前抛出 `NotImplementedError("暂不支持深度注入")` 且不污染历史。
  - 入口同时校验 `message.role == "user"`；仅在引擎正常返回 `HarnessResult` 后一次性提交完整 `Turn` 并按 `max_turns` 整轮裁剪，异常或取消自动释放锁并保持既有历史完整（但不回滚已执行工具的外部副作用）。
- **`HarnessEngine` 与 `Tools`（`src/lunia/harness/engine.py`、`src/lunia/tools/`）**：
  - 无状态单轮循环引擎，通过 `_invoke()` 使 `complete` 与 `stream` 共享同一套工具循环、终态校验（`stop` / `tool_calls`）与跨步 `Usage` 累计（任一步缺失则整体降级为 `None`；默认 `max_steps=8`，达上限时跳过该批工具直接报 `RuntimeError`）。
  - `ToolRegistry` 在注册期执行 Draft 2020-12 Schema 校验并深拷贝隔离；`ToolExecutor` 按「授权白名单优先 → 查注册表 → 有限数值 JSON 解析 → Schema 校验 → `asyncio.timeout`（30s）执行 → 脱敏文本回填」顺序运行，超时按外部操作状态未知处理，外部取消（`CancelledError`）原样向上传播。
- **统一模型数据层、默认生成参数与协议透传（`src/lunia/llm/`）**：
  - `llm/config.py` 中 `ModelConfig` 支持可选的模型级默认生成参数 `temperature`、`max_tokens` 与 `reasoning_effort`（缺省或 YAML `null` 均为 `None`）。
  - `LLMRequest` 支持同名的请求级覆盖字段；`LLMManager._resolve()` 在解析模型别名时合并参数，**请求显式非 `None` 值优先于 `ModelConfig` 默认值**，二者均为 `None` 时保持 `None`。
  - `OpenAICompatibleClient` 在 `complete()` 与 `stream()` 中对可选生成参数采用通用透传：值为 `None` 时通过 SDK `omit` 哨兵从请求体中省略，不硬编码厂商默认值。
  - 协议层继续执行工具调用 ID 非空唯一校验、出站 `tool_calls` 与 `tool` 结果严格配对校验、多模态 `user` 图片解析、`StreamAggregator` 交错分片聚合、`async with stream` + `aclosing` 连接释放，以及经 `get_opt_in_debug_logger()` 声明的 `LUNIA_DEBUG=1` 按需脱敏日志（截断超过 64 字符的 Base64，不记录 API Key）。

## ResourceStore 与多模态数据流

![ResourceStore 与多模态数据流图](assets/resource-multimodal-flow.svg)

> 可编辑源文件：[resource-multimodal-flow.excalidraw](assets/resource-multimodal-flow.excalidraw) · 导出图片：[resource-multimodal-flow.svg](assets/resource-multimodal-flow.svg)

`ResourceStore`（`src/lunia/resources/models.py`、`store.py`）以轻量 `res_{uuid4().hex}` 引用解耦媒体存储与消息历史：

| 来源类型 | `register()` 检查 | `ResourceStore.read()` 行为 | OpenAI `ImagePart` 转换路径 | `remove()` 影响 |
| --- | --- | --- | --- | --- |
| `URLSource(url)` | 不下载，不占 `max_memory` | `httpx` 流式 GET（禁重定向、`15s` 单段 / `30s` 总超时、流式截断超限） | **URL 直传**：仅 `get()` 取出 URL，不调用 `read()` | 仅移除索引 |
| `FileSource(path)` | 不读盘，不占 `max_memory` | `asyncio.to_thread` 最多读 `max_size + 1` 字节，超限报错 | 校验有效 `image/*` MIME 后 `read()` 并 Base64 编码 | 仅移除索引，不删磁盘文件 |
| `BytesSource(data)` | 立即校验 `max_size` 与 `max_memory` | 直接返回内存 `bytes` | 校验有效 `image/*` MIME 后 `read()` 并 Base64 编码 | 移除索引并释放内存配额 |

容量与并发控制：默认 `max_size=10 MiB`、`max_resources=4096`、`max_memory=32 MiB`、`max_concurrent_reads=4`；`close()` 清空索引与配额，并通过 `asyncio.shield` 幂等关闭底层 `httpx.AsyncClient`。

> 说明：虽然 `ResourceStore` 与 OpenAI 协议的图片链路已通过 `vision_chat.py` 实机联调，但 R2 阶段的 `Actor` 当前只把 `format_actor_event()` 生成的纯字符串感知文本（含 `[图片]` 占位）送入 `ConvService`，多模态按需观察链路尚未接入 `Actor`。

## 正式架构决策（已确认方向）

以下仅登记已经确认的长期架构方向；尚未拍板的实现细节保留在下一节「开放问题与后续研究」中。

| 编号 | 决策主题 | 已确认方向与设计原因 |
| --- | --- | --- |
| D-01 | **Actor 的定位** | `Actor` 是角色主体，**不等同于 `Session` 或 Agent Loop**。`Session` 是特定会话的上下文容器，`HarnessEngine` 是单轮限界执行循环，而 `Actor` 代表持续存在的角色本身。 |
| D-02 | **角色状态与协调权归属** | `Actor` 持有角色状态（`Identity` / `Presence` / `Activity` / `Focus` 等）和最终行为协调权，不由适配器、模型客户端或会话仓库代管。 |
| D-03 | **工程并发与角色行为调度分离** | `AsyncConsumer` 邮箱、`Session.lock` 等属于工程并发保护（防止共享状态竞争与 I/O 阻塞）；角色同一时间关注什么、是否回应、何时切换活动属于上层角色行为调度，二者语义独立、不得混为一谈。 |
| D-04 | **会话演进路径** | 角色交互能力按 **单会话 → 同平台多会话 → 跨平台** 逐步演进，先夯实单会话闭环与感知/历史契约，再逐级引入跨会话与跨端协调。 |
| D-05 | **Actor 自行协调感知补全** | `Actor` 接收原始不可变 `EventEnvelope`，自行调用 Resolver（如 `resolve_event()`）完成感知补全，保持原始事件与补全后的感知事件分离。 |
| D-06 | **Formatter 纯字符串边界** | `Formatter`（含 `formatters/actor.py` 与 `formatters/ui.py`）是确定、无副作用的纯字符串呈现层，**不负责资源读取、网络查询或模型调用**。 |
| D-07 | **History 的独立语义** | 未来的 `History` 记录**角色实际感知的事件**，明确区别于平台原始 `EventEnvelope` 与底层模型的 `Session.turns`。 |
| D-08 | **多模态资源按需观察** | 多模态资源不强制在入站即全量解码或喂给主模型，而是采用占位符进入感知、按需触发观察；感知结果可以缓存复用，也可以在需要时重新理解。 |
| D-09 | **提示词与组装职责切分** | `Actor` 负责提示词内容与注入策略（构造 `PromptInjection`），`Harness`（`ConvService` / `HarnessEngine`）负责按声明组装消息列表并执行模型请求。 |
| D-10 | **Focus 生命周期语义** | `Focus` 表示角色注意力指向，支持聚焦、扩散与收回，**不与单次 LLM 请求生命周期绑定**，不会在单次回复完成后机械清空。 |
| D-11 | **基础设施既有边界（沿用）** | `EventEnvelope` 携带具体实例的 `adapter_id`；Event（已发生事实）与 Action（待执行意图）分离；`ConvService` / `HarnessEngine` / `ToolExecutor` / `ResourceStore` 按职责分层；`adapters/napcat/` 作为独立 Adapter 长期保留，不改造成通用 OneBot SDK。 |

> 特别标注：**`Concerns` 的长短期生命周期模型仍待研究**，暂不作为已定型架构决策登记，详见下方开放问题。

## R2 阶段进展与演进路线

为了严格区分当前代码事实、已计划演进与候选研究，汇总状态如下：

| 领域 | 当前状态 | 事实依据与边界说明 |
| --- | --- | --- |
| 最小 YAML 配置与默认生成参数透传 | **已实现（R2）** | `config.py` + `config.example.yaml` 启动校验并读环境变量密钥；`ModelConfig` / `LLMRequest` / `LLMManager._resolve` / `OpenAICompatibleClient` 支持 `temperature` / `max_tokens` / `reasoning_effort` 合并与 `omit` 透传。 |
| 最小 `Actor` 与基础状态 | **已实现（R2）** | `actor/actor.py` 与 `actor/state.py` 正式接管 `Runtime` 原 `ChatDemo` 响应，落地 `ActorIdentity`、`ActorState`（`Presence` / `Activity` / `Focus`）、全事件接收与自身行为识别（含 `_on_message_sent` 回流）。 |
| 共享感知补全与 TTL/LRU 缓存 | **已实现（R2）** | `resolvers/event.py`（`resolve_event`）供 `Actor` 与 `log_chat_event` 共用；新增 `ConversationProvider` / `NapCatConversationProvider`；`UserNameCache` 与 `ConversationCache` 具备 TTL 过期与 LRU 淘汰（仅驻留内存，无持久化）。 |
| 纯字符串 Actor / UI Formatter | **已实现（R2）** | `formatters/actor.py` 与 `formatters/ui.py` 实现 `PLATFORM_NAMES`、位置前缀、角色视角（`你` / `自己`）与媒体/引用占位符。 |
| `PromptInjection`（`system` 位置） | **已实现（R2）** | `Actor` 持有 `system_prompt` 并传入 `PromptInjection(position="system")`；`ConvService` 动态拼装头部 `system` 消息；整数深度注入抛出 `NotImplementedError`。 |
| Harness 工具循环、Streaming 与多模态图片协议 | **已实现（已联调）** | `ConvService`、`HarnessEngine`、`ToolRegistry` / `ToolExecutor`、`StreamAggregator` 与 `ResourceStore` 均通过离线测试与真实 API 联调；但 `Actor` 聊天主链路当前默认传空工具且只发送纯文本感知。 |
| 独立角色 `History` 与持久化 | **计划中（未实现）** | 未触发模型调用的事件（被过滤消息、自身回流、戳一戳、撤回）当前仅记录 DEBUG 日志，尚未进入独立角色历史；`SessionStore`、`ResourceStore` 与名称缓存均无持久化。 |
| 深度注入、多模态按需感知、引用展开、时间感知 | **计划中（未实现）** | 均处于设计或待实现阶段，未进入生产代码。 |
| 完整注意力/行为调度、主动取消与多平台演进 | **计划中（未实现）** | 当前仅支持被动取消传播（`aclosing`）与单会话最小过滤，`reply_to_poke` 仍在 `Actor` 之外。 |
| `Concerns` / `Decision` / `XMLite` / `Capability` / `Memory` / 游戏 | **研究中候选（未实现）** | 属于探索性研究方向，均未定型，不作为当前已承诺接口。 |

## 已知限制、技术债与开放研究问题

### 当前已知限制与技术债

1. **未触发模型调用的事件尚未入史**：`Actor.handle()` 虽然对所有事件都执行了补全与格式化，但未触发 `_chat()` 的事件不会进入 `Session.turns`，也尚无独立的角色 `History` 存储，导致模型在后续对话中看不到之前被过滤的群聊背景、撤回或戳一戳事件。
2. **多模态尚未接入 `Actor` 主链路**：`Actor._chat()` 当前仅将 `format_actor_event()` 的纯字符串结果（图片显示为 `[图片]`）发送给 `ConvService`；`FilePart` 在协议层仍抛出 `NotImplementedError`。
3. **回戳演示尚未收归 `Actor`**：`Runtime` 仍挂有独立的 `poke_consumer` → `reply_to_poke`，未经过 `Actor` 的状态与行为协调。
4. **运行时入站串行消费**：尽管 `ConvService` 支持跨 `SessionKey` 并发，但 `Runtime` 将 `Actor.handle` 挂在单个 `actor_consumer` 邮箱上，目前跨会话事件仍按单邮箱顺序消费。
5. **取消边界与送达确认**：当前仅支持被动取消传播与历史原子保护，尚无外部主动取消句柄或实时补话打断；已执行工具的外部副作用不会回滚，且 `ConvService` 提交 `Turn` 早于 `ActionRouter.execute(SendMessage)`，尚未区分“模型生成成功”与“平台送达确认”。
6. **资源访问安全边界与生命周期回收**：
   - `URLSource` 尚无 SSRF 防护（未拦截回环地址、内网 IP 段或非白名单域名），假定调用方仅传入可信 URL。
   - `FileSource` 尚无根目录白名单或路径穿越校验。
   - `ConvService` 按 `max_turns` 裁剪旧轮次时不会自动调用 `ResourceStore.remove()`；长驻运行需配合资源回收治理；同一本地 `FileSource` 在多轮窗口内目前每轮会重复读盘与 Base64 编码。
7. **无持久化能力**：`ActorState`、`SessionStore`、`ResourceStore` 与 Resolver 缓存均仅驻留进程内存，重启后全部清空。

### 开放问题与后续研究清单

以下事项均**尚未实现或尚未拍板**，保留为后续研究与设计议题：

1. **深度提示词注入语义及 Studio 兼容设计**：`PromptInjection.position: int` 的基准锚点（按消息条数还是按 Turn 计数、从尾部 0 还是 1 起算、遇到工具调用中间步如何定位）、同深度多条注入的稳定排序，以及与外部预设/Studio 生态的兼容映射方式。
2. **`assistant` 等消息角色的注入与 Provider 兼容性**：若未来支持注入非 `system` 角色（如 `user` / `assistant` 预填或上下文提示），如何处理不同模型 Provider 对尾部 `assistant` 消息、连续同角色消息、原生思考字段（如 `reasoning_content` / `thoughtSignature`）及严格工具配对的协议约束。
3. **基于互动间隔的时间感知**：如何基于真实时间差与最近互动间隔向角色注入自然的时间流逝感，而不退化为高成本的固定轮询调用。
4. **`History` 与事件持久化**：角色实际感知事件的数据 schema、与原始事件及模型 `Session` 的关联映射、SQLite 持久化策略、撤回/修正语义及隐私可见范围过滤。
5. **引用消息（`ReplySegment`）的有限递归展开**：如何通过历史存储或平台 API 获取被引用原消息、限制递归深度与字符预算，并防止循环引用或刷屏放大上下文。
6. **多模态占位符及按需感知补全**：媒体段以占位符进入初筛后，触发观察的条件、感知摘要/详细理解的存储位置、同一资源在不同上下文下的复用与重新理解策略，以及历史图片的降级与回收。
7. **`Concerns` 的长短期生命周期**：角色心中“惦记着的事”（短期跟进 vs 长期挂念）如何产生、更新、衰减、完成或失效，以及它与 `Focus`、日程和主动行为的边界。
8. **`XMLite` 与 `Capability`**：结构化表达协议 `XMLite` 的定位与必要性，以及角色提出能力需求 → 审核授权 → 作用域与期限控制 → 撤销传播的完整 `Capability` 机制。
9. **完整角色注意力与行为调度**：从单会话演进到同平台多会话与跨平台时，唯一主要活动仲裁、`Focus` 聚焦/扩散/收回规则、忙碌时的事件暂存与呼唤优先级、外部主动取消与补话打断仲裁。
