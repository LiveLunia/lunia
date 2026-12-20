# 架构说明

本文档说明 Lunia `v0.1.0 Preview` 实际运行的模块职责、事件流、持续感知与行为执行并发边界，以及本地持久化与请求级数据的生命周期边界。

相关文档：[安装、配置与调试日志](configuration.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [事件说明](events.md) · [开发指南](development.md) · [更新日志](../CHANGELOG.md)

## 设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动运行框架，核心设计围绕五条原则展开：

- **角色主体独立**：`Actor` 持有角色身份、运行状态与行为协调权，不挂靠在某个特定聊天平台、机器人框架或单次模型会话上。
- **统一事件空间**：外部平台经 Adapter 转换为不可变内部事件并包装为 `EventEnvelope` 进入总线，原始事件与名称补全后的感知事件保持分离。
- **感知与回复分离**：收到事件代表角色“知道了”，不意味着必须立刻回复；私聊白名单与群聊触发词仅约束回复条件，感知记录默认覆盖所有订阅事件。
- **平台与模型解耦**：上层角色逻辑不直接依赖 NapCat 协议细节或具体模型 SDK，而是通过内部事件、Provider 契约、行动模型、资源引用与统一消息模型协作。
- **外部边界严格校验**：配置文件、平台报文、模型输出的 XMLite 指令、目标身份和外部媒体资源均在入口处做显式校验与脱敏处理。

## 整体架构

![Lunia 整体架构](assets/architecture/overview.svg)

> 可编辑源文件：[overview.excalidraw](assets/architecture/overview.excalidraw) · 高清预览：[overview.png](assets/architecture/overview.png)

进程从 `uv run lunia`（或 `uv run python -m lunia`）进入 `lunia.cli:main`，读取 `config.yaml` 与进程环境变量完成校验并初始化日志，再由 `core/runtime.py` 装配单角色运行时所需的全部组件：单个 `NapCatAdapter` 实例、事件总线与分发器、TTL/LRU 名称缓存与共享 `Resolver`、本地 `HistoryStore` 与 `ResourceStore`、`ActionRouter`、`LLMManager`、`Harness` 组件、工具基础层、`Actor` 以及 `AsyncConsumer`。

### 核心模块职责

| 模块 | 路径 | 主要职责 |
| --- | --- | --- |
| 启动与配置 | `cli.py`、`config.py`、`logging.py`、`core/runtime.py` | 独立 CLI 两阶段 `Ctrl+C` 信号处理、YAML 严格校验与密钥脱敏读取、感知/工程/调试日志路由，以及组件装配与逆序停机监督 |
| 平台适配 | `adapters/napcat/` | 维护 NapCat WebSocket 连接（Bearer 鉴权、自动重连、`echo` 匹配）、入站解析、出站编码、分类 API 与 Provider 实现，以及发送成功后的自身消息回流 |
| 事件与历史 | `core/events/`、`core/history/`、`core/cache.py` | 不可变 `EventEnvelope`（UUIDv7）、有界 FIFO `EventBus`（含关键预留与 `DeliveryLog`）、`EventDispatcher`、串行 `AsyncConsumer`，以及按角色隔离的 SQLite WAL 追加式 `HistoryStore` |
| 行动与契约 | `core/actions/`、`core/providers/` | 定义平台无关的 `Message` / `User` / `Group` / `Conversation` 查询与行动契约；`ActionRouter` 与 `ActionExecutor` 按 `adapter_id` 派发 `SendMessage`、`Poke` 与 `RecallMessage` |
| 感知补全与格式化 | `resolvers/`、`formatters/` | `resolve_event()` 结合 TTL/LRU 缓存按需补全昵称与群名并产出不可变副本；`formatters/` 作为纯字符串层分别面向角色上下文与终端观测输出文本，不承担网络或模型调用 |
| 角色主体 | `actor/`、`xmlite.py` | 持有 `ActorIdentity` 与 `ActorState`（`Presence` / `Activity` / `Focus`），负责持续感知准备、增量 `Context`、`RecallPolicy`、引用/转发/图片按需读取、唯一 `ResponseLoop`、流式 `Generation`、`XMLite` 解析、`Pacing` 节奏与 `RequestTargets` 授权 |
| 模型与执行层 | `harness/`、`llm/`、`tools/` | `ConvService.generate()` 组装动态 `PromptInjection` 并交由 `HarnessEngine` 驱动流式调用；`LLMManager` 按别名路由并合并默认生成参数，`OpenAICompatibleClient` 处理 SSE 聚合、多模态图片编码与脱敏统计；`tools/` 提供原生工具注册与校验基础 |
| 媒体资源管理 | `resources/` | `ResourceStore` 结合 SQLite 元数据仓库与本地 `blobs/` 文件存储，生成稳定 `resource_id`，后台落盘并在需要时受控读取，实施域名白名单、大小与并发配额保护 |

## 持续感知与行为执行

![持续感知与行为执行](assets/architecture/interaction.svg)

> 可编辑源文件：[interaction.excalidraw](assets/architecture/interaction.excalidraw) · 高清预览：[interaction.png](assets/architecture/interaction.png)

Lunia 将**持续感知**与**响应生成**拆分为两条协作链路，同时保持清晰、可预测的并发边界：

1. **独立感知链（与模型生成并发运行）**：`NapCatClient` 持续接收 WebSocket 上报，经 `NapCatAdapter` 与 `Parser` 转为 `EventEnvelope` 入队 `EventBus`，由 `AsyncConsumer` 串行邮箱交给 `Actor.handle()`。`prepare_event()` 在 `snapshot_lock` 外完成自身回流去重、名称补全与媒体登记；随后在 `snapshot_lock` 内原子写入 `HistoryStore` 并调用 `ResponseLoop.notify()`。因此，即使模型正在流式生成回复，新到达的消息依然会持续入库，不会丢失。
2. **唯一 `ResponseLoop`（单响应 Worker 内顺序推进）**：同一时刻只运行一个响应任务。被唤醒后，Worker 在 `snapshot_lock` 内取走待响应会话与历史游标 `through`，锁外同步该会话的增量 `Context` 并冻结本步的 `RequestTargets` 快照，再调用 `ConvService.generate()` 流式读取模型增量。
3. **流式回调内顺序执行**：`Generation` 在流回调中逐块喂给 `XMLiteParser`。每当 `<speech>`、`<poke>`、`<pokeself/>` 或 `<recall>` 完整闭合时，立刻在回调内顺序执行授权校验、`Pacing` 打字节奏休眠（仅作用于 `<speech>`）以及 `ActionRouter` 平台调用（等待 WebSocket `echo`）。**当前版本中，生成增量读取、节奏等待与动作发送是顺序等待的，并非独立的并发行动调度。**
4. **`Perceive` 提前终止与生成续接**：遇到 `<perceive>mN</perceive>` 或 `<perceive>#N</perceive>` 时，解析器立即终止本步并丢弃后续余文，提前关闭 SSE 流；先确认本步已发出的发言或感知反馈，再在锁外拉取目标原消息、合并转发或图片（`ImagePart`），带着新感知输入进入下一步续接（单轮最多 8 次连续感知）。
5. **精确反馈确认与超时隔离**：本步结束后，`ResponseLoop` 按精确的反馈 `event_id` 核销已发出的 `Speech` 自身回流与 `Observation` 事件（共享 10 秒超时）。超时不会盲目重发消息或拖垮整个进程，而是仅隔离对应 `ConversationKey` 并保留最新触发；一旦迟到的反馈入库，会话自动解除隔离并恢复。`Poke` 与 `Recall` 受理后依赖平台真实通知入库。

## History、Context 与 Resources

![History、Context 与 Resources 数据流](assets/architecture/perception.svg)

> 可编辑源文件：[perception.excalidraw](assets/architecture/perception.excalidraw) · 高清预览：[perception.png](assets/architecture/perception.png)

Lunia 明确划分三层数据生命周期，避免临时上下文污染长期经历：

- **持久落盘（跨重启保留）**：按角色 ID 隔离存放在 `data/actors/<actor.id>/`。`history.db` 以追加模式保存 `chat.message`、`chat.poke`、`chat.recall` 与第一人称 `actor.observation` 原始信封，从不覆盖旧事实；`resources/resources.db` 与 `resources/blobs/` 保存稳定 `resource_id` 元数据与本地媒体文件。
- **进程内会话投影（重启后由 History 恢复）**：`Context` 按 `ConversationKey` 维护内存 LRU（上限 128 个会话），首次倒序分页恢复最近 `max_turns` 轮，后续按自增 `rowid` 游标增量同步。`RecallPolicy` 仅在投影层按角色是否参与过对应对话决定隐藏或标注撤回；消息短索引 `mN`（`ShortIndex[MessageKey]`）与资源短索引 `#N`（`ShortIndex[resource_id]`）彼此独立，仅覆盖当前可见窗口。
- **当次响应 / 请求临时状态（结束即释放，不写入 History）**：`TurnQuotes`（按需补取的引用原消息）、`TurnForwards`（按需展开的合并转发，内部人物不授予 `@` 或 `poke` 权限）、`TurnImages`（本步附加的 `ImagePart`）、`RequestTargets`（锁定本步不可变 `mN` 与无歧义用户名的授权快照），以及经 `PromptInjection` 动态注入的系统提示词与尾部深度提示（如 `position: 0` / D0 提醒），均只作用于单次请求或本轮响应。

## 运行生命周期与停机顺序

`Runtime.run()` 按 `HistoryStore → ResourceStore → EventBus → 感知消费者 → ResponseLoop → NapCatAdapter` 顺序启动，并同时监督连接与三个核心任务（总线、感知、响应）。

独立 CLI（`cli.py`）接管 `SIGINT` 并提供两阶段停止：

1. **首次 `Ctrl+C`（正常停止）**：立即停止接收外部平台上报，保留 WebSocket 连接以处理在途 API 回包与自身消息回流；在 60 秒排空期限内依次等待事件总线、感知邮箱与已登记响应完成，随后通过 `AsyncExitStack` 按依赖逆序停止总线、感知消费者、重置 `Actor` 状态，并依次关闭 `HistoryStore`、NapCat 连接、`LLMManager` 与 `ResourceStore`。
2. **再次 `Ctrl+C`（强制停止）**：跳过剩余排空，取消未完成的模型生成、`Pacing` 等待与发送等待，直接进入清理；独立 CLI 同时启动 3 秒强制退出兜底，防止底层连接阻塞导致进程卡死。已提交到平台的网络请求无法自动撤回，强退时未确认的发送结果可能未知。

## 当前版本范围与已知边界

`v0.1.0 Preview` 是面向单角色、单 NapCat 连接的独立 CLI 预览版本：

- **上下文裁剪方式**：当前按 `harness.max_turns` 整轮裁剪，尚未引入基于正式 Token 预算的裁剪策略；长期间无角色回复的活跃群聊仍可能积累较长输入（日志已记录实际输入规模便于观察）。
- **多模态与平台段范围**：当前支持图片理解与合并转发按需读取；语音、视频、JSON 卡片及未识别消息段以占位符呈现，暂不支持语音转写、视频理解或角色主动发送图片/表情/语音/文件。
- **工具授权边界**：`tools/` 与 `HarnessEngine` 的 Native Tool Calling 基础设施已就绪并具备独立联调脚本，但角色主对话链路默认未授权业务工具。
- **不在本版交付范围**：WebUI、Lunia Studio、长期 `Memory`、独立情感与 `Decision` 流程、多角色并发管理、跨进程状态恢复与全双工实时插话打断均属于后续演进方向。
