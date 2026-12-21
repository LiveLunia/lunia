# 架构说明

本文档说明 Lunia `v0.2.0` 实际运行的双进程管理架构、模块职责、事件流、持续感知与行为执行并发边界，以及 `Lunia Home` 本地持久化与请求级数据的生命周期边界。

相关文档：[安装、配置与运维指南](configuration.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [事件说明](events.md) · [开发指南](development.md) · [更新日志](../CHANGELOG.md)

## 设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动运行框架，核心设计围绕五条原则展开：

- **角色主体独立**：`Actor` 持有角色身份、运行状态与行为协调权，不挂靠在某个特定聊天平台、机器人框架或单次模型会话上。
- **管理面与运行面隔离**：常驻管理服务（WebUI / FastAPI / `Application`）与单角色运行子进程（`lunia.worker` / `Runtime`）进程隔离，配置出错或角色异常退出不会拖垮管理面板。
- **统一事件空间**：外部平台经 Adapter 转换为不可变内部事件并包装为 `EventEnvelope` 进入总线，原始事件与名称补全后的感知事件保持分离。
- **感知与回复分离**：收到事件代表角色“知道了”，不意味着必须立刻回复；私聊白名单与群聊唤醒词仅约束回复条件，感知记录默认覆盖所有订阅事件。
- **平台与模型解耦、边界严格校验**：上层角色逻辑通过内部事件、Provider 契约、行动模型、资源引用与统一消息模型协作；配置文件、凭据绑定、平台报文、XMLite 指令、目标身份和外部媒体资源均在入口处做显式校验与脱敏处理。

## 整体架构

![Lunia 整体架构](assets/architecture/overview.svg)

> 可编辑源文件：[overview.excalidraw](assets/architecture/overview.excalidraw) · 高清预览：[overview.png](assets/architecture/overview.png)

执行 `lunia`（或 `python -m lunia`）进入 `lunia.cli:main`，首先通过 `paths.Home.resolve()` 定位 `Lunia Home`（`--home` > `LUNIA_HOME` > `~/.lunia`）并完成目录与端口初始化，随后启动仅监听 `127.0.0.1` 的 FastAPI / Uvicorn 常驻管理服务。

- **管理平面（常驻进程）**：托管内置 WebUI 单页应用（打包后位于 `lunia/static/`，源码开发期回退读取 `frontend/dist/`）、`Auth` 单管理员认证与会话、`Settings` 配置/提示词/本地密钥管理，以及 `Application` 单角色子进程监督器。管理服务启动后默认**不自动运行角色**。
- **运行平面（独立子进程）**：用户在 WebUI 点击启动时，`Application` 派生全新隔离的子进程 `python -I -X utf8 -m lunia.worker <home>`。子进程先获取 `<Lunia Home>/data/runtime.lock` 排他锁，再装配 `Runtime` 的全部核心组件；使用 `lunia run` 时则跳过管理服务，直接在前台获取同一把文件锁并运行 `Runtime`。

### 核心模块职责

| 模块 | 路径 | 主要职责 |
| --- | --- | --- |
| 启动、路径与锁 | `cli.py`、`paths.py`、`ownership.py`、`local.py` | CLI 命令分发（默认管理服务 / `run` / `reset-password`）、`Lunia Home` 路径解析与初始化、单角色写入文件锁、四份提示词副本、目标绑定本地密钥与全局修订号计算 |
| 常驻管理与 Web | `web/`、`application.py`、`observations.py`、`frontend/` | FastAPI 静态托管与 REST/WS 接口、Argon2id 单管理员认证与持久会话、`ruamel.yaml` 保留注释配置写回与服务商探测、`Application` 单角色子进程监督及内存有界 `Observations` 缓存 |
| 角色子进程与配置 | `worker.py`、`config.py`、`logging.py`、`core/runtime.py` | 独立 `Runtime` 子进程 IPC（`stdin` 控制与 `stdout` JSON 行回传）、YAML/提示词/密钥严格校验、感知/工程/按需调试日志路由与脱敏，以及组件装配与逆序停机 |
| 平台适配 | `adapters/napcat/` | 维护 NapCat 正向 WebSocket 连接（Bearer 鉴权、自动重连、`echo` 匹配）、入站解析、出站编码、分类 API 与 Provider 实现，以及发送成功后的自身消息回流 |
| 事件与历史 | `core/events/`、`core/history/`、`core/cache.py` | 不可变 `EventEnvelope`（UUIDv7）、有界 FIFO `EventBus`（含关键预留与 `DeliveryLog`）、`EventDispatcher`、串行 `AsyncConsumer`，以及按角色隔离的 SQLite WAL 追加式 `HistoryStore` |
| 行动与契约 | `core/actions/`、`core/providers/` | 定义平台无关的 `Message` / `User` / `Group` / `Conversation` 查询与行动契约；`ActionRouter` 与 `ActionExecutor` 按 `adapter_id` 派发 `SendMessage`、`Poke` 与 `RecallMessage` |
| 感知补全与格式化 | `resolvers/`、`formatters/` | `resolve_event()` 结合 TTL/LRU 缓存按需补全昵称与群名并产出不可变副本；`formatters/` 作为纯字符串层分别面向角色上下文与终端观测输出文本，不承担网络或模型调用 |
| 角色主体 | `actor/`、`xmlite.py` | 持有 `ActorIdentity` 与 `ActorState`（`Presence` / `Activity` / `Focus`），负责持续感知准备、增量 `Context`、`RecallPolicy`、引用/转发/图片按需读取、唯一 `ResponseLoop`、流式 `Generation`、`XMLite` 解析、`Pacing` 节奏与 `RequestTargets` 授权 |
| 模型与执行层 | `harness/`、`llm/`、`tools/` | `ConvService.generate()` 组装动态 `PromptInjection` 并交由 `HarnessEngine` 驱动流式调用；`LLMManager` 按别名路由并合并默认生成参数，`OpenAICompatibleClient` 与 `trace.py` 处理 SSE 聚合、多模态读图、脱敏统计与轮次详情；`tools/` 提供原生工具注册与校验基础 |
| 媒体资源管理 | `resources/` | `ResourceStore` 结合 SQLite 元数据仓库与本地 `blobs/` 文件存储，生成稳定 `resource_id`，后台落盘并在需要时受控读取，实施域名白名单、大小与并发配额保护 |

## 管理服务与子进程 IPC 边界

在管理模式下，常驻进程（`Application`）与角色子进程（`lunia.worker`）仅通过标准管道交换极简控制信号与结构化事件，不共享进程内状态：

1. **串行控制与单实例互斥**：`Application` 在管理服务事件循环内独占维护唯一的子进程任务，支持 `start`、`stop`（优雅排空）、`abort`（强制终止）与 `restart`；同一 `Lunia Home` 通过 `data/runtime.lock` 禁止并发运行多个角色进程（包括同时运行管理模式与 `lunia run`）。
2. **控制下行（`stdin` 管道）**：点击「停止」时，`Application` 向子进程 `stdin` 写入单字节 `S` 触发优雅排空；排空期间再次点击停止或调用 `abort` 时调用 `proc.kill()` 立即终止；子进程后台线程持续读取 `stdin`，一旦检测到管理端意外断开（EOF）立即退出，防止遗留孤儿角色进程。
3. **观测上行（`stdout` JSON 行）**：子进程将原 `sys.stdout` 重定向至 `sys.stderr`，独占管道输出四类 JSON 行帧：
   - `status`：携带当前配置修订号、角色名、NapCat 连接状态与主对话模型 ID（每 0.25s 变化即报）；
   - `log`：脱敏后的感知与工程日志（受 4096 字符单条截断保护，默认不转发 `raw`/`formatted` 详细通道）；
   - `trace`：每步模型请求的 `RequestDetail`（耗时、状态、Token 用量、结束原因；显式开启 `LUNIA_LLM_RAW=1` 等开关时附加脱敏后的上下文与原始输出，单字段上限 60000 字符）；
   - `error`：启动配置错误、文件锁冲突或运行失败摘要。
4. **管理端观测缓冲与推送**：`Application.history`（`Observations`）在内存中保留当前运行实例最近 **200 条日志**与 **100 条模型请求**（每次重启角色时新建），通过 `/api/v1/ws/logs` 向已登录浏览器推送历史回放与实时帧，通过 `/api/v1/turns` 提供轮次列表与详情读取。

## 持续感知与行为执行

![持续感知与行为执行](assets/architecture/interaction.svg)

> 可编辑源文件：[interaction.excalidraw](assets/architecture/interaction.excalidraw) · 高清预览：[interaction.png](assets/architecture/interaction.png)

`Runtime` 内部将**持续感知**与**响应生成**拆分为两条协作链路，同时保持清晰、可预测的并发边界：

1. **独立感知链（与模型生成并发运行）**：`NapCatClient` 持续接收 WebSocket 上报，经 `NapCatAdapter` 与 `Parser` 转为 `EventEnvelope` 入队 `EventBus`，由 `AsyncConsumer` 串行邮箱交给 `Actor.handle()`。`prepare_event()` 在 `snapshot_lock` 外完成自身回流去重、名称补全与媒体登记；随后在 `snapshot_lock` 内原子写入 `HistoryStore` 并调用 `ResponseLoop.notify()`。因此，即使模型正在流式生成回复，新到达的消息依然会持续入库，不会丢失。
2. **唯一 `ResponseLoop`（单响应 Worker 内顺序推进）**：同一时刻只运行一个响应任务。被唤醒后，Worker 在 `snapshot_lock` 内取走待响应会话与历史游标 `through`，锁外同步该会话的增量 `Context` 并冻结本步的 `RequestTargets` 快照，再调用 `ConvService.generate()` 流式读取模型增量。
3. **流式回调内顺序执行**：`Generation` 在流回调中逐块喂给 `XMLiteParser`。每当 `<speech>`、`<poke>`、`<pokeself/>` 或 `<recall>` 完整闭合时，立刻在回调内顺序执行授权校验、`Pacing` 打字节奏休眠（仅作用于 `<speech>`）以及 `ActionRouter` 平台调用（等待 WebSocket `echo`）。**当前版本中，生成增量读取、节奏等待与动作发送是顺序等待的，并非独立的并发行动调度。**
4. **`Perceive` 提前终止与生成续接**：遇到 `<perceive>mN</perceive>` 或 `<perceive>#N</perceive>` 时，解析器立即终止本步并丢弃后续余文，提前关闭 SSE 流（此时正常触发的 `GeneratorExit` 记录为 `interrupted`，不视为错误）；先确认本步已发出的发言或感知反馈，再在锁外拉取目标原消息、合并转发或图片（`ImagePart`），带着新感知输入进入下一步续接（单轮最多 8 次连续感知）。
5. **精确反馈确认与超时隔离**：本步结束后，`ResponseLoop` 按精确的反馈 `event_id` 核销已发出的 `Speech` 自身回流与 `Observation` 事件（共享 10 秒超时）。超时不会盲目重发消息或拖垮整个进程，而是仅隔离对应 `ConversationKey` 并保留最新触发；一旦迟到的反馈入库，会话自动解除隔离并恢复。`Poke` 与 `Recall` 受理后依赖平台真实通知入库。

## History、Context 与 Resources

![History、Context 与 Resources 数据流](assets/architecture/perception.svg)

> 可编辑源文件：[perception.excalidraw](assets/architecture/perception.excalidraw) · 高清预览：[perception.png](assets/architecture/perception.png)

Lunia 明确划分三层数据生命周期，避免临时上下文污染长期经历：

- **持久落盘（跨重启保留）**：统一存放在 `<Lunia Home>/data/actors/<actor.id>/`（默认 `~/.lunia/data/actors/<actor.id>/`）。`history.db` 以追加模式保存 `chat.message`、`chat.poke`、`chat.recall` 与第一人称 `actor.observation` 原始信封，从不覆盖旧事实；`resources/resources.db` 与 `resources/blobs/` 保存稳定 `resource_id` 元数据与本地媒体文件。
- **进程内会话投影（重启后由 History 恢复）**：`Context` 按 `ConversationKey` 维护内存 LRU（上限 128 个会话），首次倒序分页恢复最近 `max_turns` 轮，后续按自增 `rowid` 游标增量同步。`RecallPolicy` 仅在投影层按角色是否参与过对应对话决定隐藏或标注撤回；消息短索引 `mN`（`ShortIndex[MessageKey]`）与资源短索引 `#N`（`ShortIndex[resource_id]`）彼此独立，仅覆盖当前可见窗口。
- **当次响应 / 请求临时状态（结束即释放，不写入 History）**：`TurnQuotes`（按需补取的引用原消息）、`TurnForwards`（按需展开的合并转发，内部人物不授予 `@` 或 `poke` 权限）、`TurnImages`（本步附加的 `ImagePart`）、`RequestTargets`（锁定本步不可变 `mN` 与无歧义用户名的授权快照），以及经 `PromptInjection` 动态注入的系统提示词与尾部深度提示（如 `position: 0` / D0 提醒），均只作用于单次请求或本轮响应。

## 运行生命周期与停机顺序

`Runtime.run()` 按 `HistoryStore → ResourceStore → EventBus → 感知消费者 → ResponseLoop → NapCatAdapter` 顺序启动，并同时监督连接与三个核心任务（总线、感知、响应）。

两种运行模式均支持优雅排空与强制停止：

1. **管理服务模式（`lunia`）**：
   - 在 WebUI 首次点击 **停止**（或在终端按一次 `Ctrl+C` 停止管理服务）时，`Application` 经 `stdin` 通知角色子进程停止接收新上报并进入排空（上限 60 秒；管理端等待关闭上限 70 秒，超时后自动强杀）。
   - 排空期间在 WebUI 再次点击停止或强制终止会立刻 `kill` 子进程；管理服务退出时设置 5 秒 Uvicorn 连接优雅关闭上限，并在二次 `Ctrl+C` 跳过 ASGI lifespan 时兜底回收角色子进程。
2. **独立 CLI 模式（`lunia run`）**：
   - 首次 `Ctrl+C` 停止接收新上报并排空在途响应与自身回流（上限 60 秒），随后经 `AsyncExitStack` 按依赖逆序清理资源。
   - 再次 `Ctrl+C` 跳过剩余排空、取消未完成的生成与 `Pacing` 等待，并启用 3 秒强制退出兜底。已提交到平台的请求不会自动撤回，强退时未确认的发送结果可能未知。

## 当前版本范围与已知边界

`v0.2.0` 是面向单角色、单 NapCat **正向 WebSocket** 连接并配备本机 WebUI 管理工作台的运行框架：

- **上下文裁剪方式**：当前按 `harness.max_turns` 整轮裁剪，尚未引入基于正式 Token 预算的裁剪策略；长期间无角色回复的活跃群聊仍可能积累较长输入（日志已记录实际输入规模便于观察）。
- **群聊唤醒词与感知范围**：`private_allowlist` 与 `group_trigger` 仅约束角色何时触发回复，不等同于群消息接收隔离；已连接账号收到的消息、戳一戳与撤回事件默认都会入库记录。
- **多模态与平台段范围**：当前支持图片理解与合并转发按需读取；语音、视频、JSON 卡片及未识别消息段以占位符呈现，暂不支持语音转写、视频理解或角色主动发送图片/表情/语音/文件。
- **前端原型与未开放能力**：源码仓库包含 Studio（节点编辑器、Lab、Benchmark）与插件界面原型，但在 `v0.2.0` 正式模式下均未开放；动态 `actor.injections` 暂不支持在 WebUI 直接编辑（可在 `config.yaml` 中手工配置）。
- **长期演进方向**：长期 `Memory`、独立情感与 `Decision` 流程、多角色并发管理、NapCat 反向 WebSocket 与全双工实时插话打断均不在 `v0.2.0` 交付范围内。
