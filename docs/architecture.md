# 架构说明

这篇文档介绍 Lunia 当前的模块职责、数据流、关键设计理由，以及之后的演进方向。具体事件字段见[事件说明](events.md)，运行与联调方式见[开发指南](development.md)。

## 定位与设计原则

Lunia 是面向持续存在的虚拟角色的事件驱动框架，长期目标是做成陪伴型 Harness。聊天只是角色能做的事情之一，之后还可以参与社区、WebUI 互动和游戏。

- **角色唯一性**：角色的行为控制和连续状态以后由 `Actor` 统一掌握，不挂靠在某个聊天平台、LLM Session 或协议端上。
- **统一事件空间**：外部平台经 Adapter 转成内部事件并包进 `EventEnvelope`，走同一套事件入口；不同领域可以使用各自的数据载荷，不必强行拉平。
- **感知不等于行动**：收到事件只表示“知道了”，不代表角色一定要关注或回复。角色在玩游戏或休息时也能继续接收后台事件。
- **依赖方向清晰**：上层逻辑不直接依赖 NapCat、Discord 等协议 SDK，而是通过内部事件、行动模型和能力接口与外部交互。
- **增量演进**：先保住能跑通的最小链路，优先复用成熟库，不为尚未落地的模块提前建空目录或重抽象。

## 模块职责

当前 `Runtime` 装配单个 `NapCatAdapter` 实例（`adapter_id="main"`）、事件总线、名称缓存与 Resolver、`ActionRouter`、`LLMManager` 和三个异步消费者。代码按职责分为下面几块：

| 模块组 | 主要职责 |
| --- | --- |
| `adapters/napcat/` | 维护 WebSocket 连接（鉴权、重连、`echo` 请求匹配）、将部分 OneBot 上报解析为 `ChatEvent`、按 6 个功能分类提供 108 个 `NapCatAPI` 方法，并通过 `NapCatMessageProvider` / `NapCatUserProvider` 向核心暴露能力。 |
| `core/events/` | 定义不可变聊天事件与 `EventEnvelope`，提供有界 FIFO 事件总线 `EventBus`、按事件类型同步派发的 `EventDispatcher`，以及各自带独立邮箱串行执行的 `AsyncConsumer`。 |
| `core/actions/`、`core/providers.py` | 定义 `AdapterProviders` 能力集合与 `SendMessage` / `Poke` 行动模型；`ActionRouter` 按 `adapter_id` 查找来源实例能力，`ActionExecutor` 按行动类型分发执行；错误类型定义在 `core/actions/errors.py`。 |
| `llm/` | 最小模型调用层：`LLMManager` 管理模型别名并按 Provider 复用客户端，通过 `OpenAICompatibleClient`（基于 `openai.AsyncOpenAI`，超时 30s、重试 1 次）发起 Chat Completions 请求，退出时统一关闭客户端。 |
| `resolvers/`、`formatters/`、`core/cache.py` | 进程内用户名与群名缓存，按需向 `UserProvider` 补查缺失的操作者资料，以及面向终端的可读事件格式化。 |
| `core/runtime.py`、`demo/`、`core/logging.py`、`__main__.py` | `Runtime` 负责组件装配、事件订阅与有序启停；`demo/chat.py` 提供单轮 LLM 对话演示（`ChatDemo`），`demo/chat_events.py` 提供聊天日志输出与被戳回戳；`logging.py` 配置彩色控制台和文件日志；`__main__.py` 目前只是初始化占位入口。 |

## 数据流

> 早期架构图可作为历史参考：[SVG](assets/architecture.svg) · [Excalidraw 源文件](assets/architecture.excalidraw)

### 入站：外部事件进入运行时

```text
QQ / NapCat（未来可扩展到其他平台、WebUI、游戏）
    ↓
Adapter（维护连接、解析为 ChatEvent、包装携带 adapter_id 的 EventEnvelope）
    ↓ publish
EventBus + EventDispatcher（有界排队、按事件类型同步投递）
    ↓
AsyncConsumer（当前为三路演示消费者；未来由 Actor 接管调度）
```

1. `NapCatClient` 解码 WebSocket JSON 并按 `echo` 分流：带 `echo` 的响应直接唤醒对应 `call_api()` 的 Future，其余数据同步回调 `NapCatAdapter.on_event()`。
2. `NapCatAdapter` 调用 `parse_chat()` 转成不可变 `ChatEvent` dataclass（单条解析失败会记录并跳过，不支持的上报直接忽略），包装成 `EventEnvelope(adapter_id=self.adapter_id, event=event)` 后调用 `EventBus.publish()` 非阻塞入队。
3. `EventBus` 按入队顺序交给 `EventDispatcher.dispatch()`，分发器按 `envelope.event.kind` 同步调用订阅者并隔离单个订阅者的异常。

### 并发消费与出站：发出行为命令

```text
演示消费者（未来为 Actor）
    ↓ SendMessage / Poke
ActionRouter（按 adapter_id 定位 AdapterProviders）
    ↓
ActionExecutor → Provider → NapCatAPI → NapCatClient
    ↓
外部平台
```

`Runtime` 当前挂了三个独立的 `AsyncConsumer`，各自串行消化自己的邮箱（默认容量 256），彼此并发、互不阻塞：

- `chat_consumer` → `log_chat_event`：结合缓存与来源实例的 `UserProvider` 补全显示名称，格式化后写入日志。
- `message_consumer` → `ChatDemo.handle`：群聊命中 `lunia`（不区分大小写）或私聊来自 `TEST_QQ` 时，调用 `LLMManager` 发起单轮补全（使用模型默认输出上限），再通过 `SendMessage` 发回来源实例。
- `poke_consumer` → `reply_to_poke`：收到别人戳本账号时，通过 `Poke` 回戳来源实例。

### 启停顺序与当前边界

启动时 `Runtime` 先拉起 `EventBus` 和三个消费者，再启动 `NapCatAdapter`。退出时按依赖逆序清理：

1. 先调用 `adapter.stop_accepting_events()` 停收新上报，同时保留 WebSocket 连接继续处理在途 API 响应。
2. 调用 `bus.stop()` 停止入队并在超时时间（默认 5 秒）内排空总线。
3. 依次等待三个消费者排空邮箱。
4. 最后关闭 `NapCatAdapter` 连接并释放 `LLMManager` 中的全部客户端。某个步骤失败时，仍会继续执行后续清理。

几个和当前使用直接相关的现实边界：

- `Runtime` 目前固定装配单个 `NapCatAdapter`（`ws://127.0.0.1:3799`），硬编码了 DeepSeek 端点与 `deepseek-flash` 模型配置，密钥和 `TEST_QQ` 从进程环境变量读取。
- `EventBus` 队列（默认 1024）满时非阻塞拒收，计数并限频警告后返回 `False`；若总线未运行或后台投递任务已异常退出，`publish()` 会抛出 `RuntimeError` 并中断连接循环。
- 队列与名称缓存都只在进程内存中，缓存目前没有过期和容量淘汰机制。

## 关键设计理由

### 为什么用 `EventEnvelope` 携带 `adapter_id`

`adapter_id` 标识的是具体的 Adapter **实例**（例如 `qq-main`、`qq-alt`），而不只是“QQ”这个平台类型。这样以后同时挂多个账号或接入多端时，消费者不需要知道底层连接细节，只要把收到的 `envelope.adapter_id` 原样放进出站行动，回复就会准确回到来源实例。

### 为什么分开 Event 和 Action

Event 表示**已经发生的事实**，Action 表示**希望执行的操作**。调用方只提交 `SendMessage` 或 `Poke`，不直接碰 `NapCatAPI`。`ActionRouter` 负责按实例找能力，`ActionExecutor` 负责分发调用，`SendMessage` 成功返回 `SendMessageResult`，`Poke` 成功返回 `None`。实例不存在、实例缺少对应能力、平台拒绝执行，分别用 `LookupError`、`CapabilityError` 和 `ActionRejectedError` 区分开。

### 为什么 NapCat 长期作为独立 Adapter 保留

不打算把 `adapters/napcat/` 改造成通用 OneBot 适配器，也不写通用 OneBot SDK。NapCat 内部允许按实际需要混用 OneBot 11、go-cqhttp 兼容接口和 NapCat 扩展；底层 `api/` 保留完整的分类协议方法，而 `provider.py` 只往上抽象 Lunia 真正用到的能力。

以后接入 Telegram、Discord 或 Milky 时，各自实现独立的 Adapter 即可——像 Telegram、Discord 这样有成熟生态的平台可以直接用现成 SDK，不必为了目录对称去手写一堆接口；WebUI、社区或游戏也可以接入事件流，不一定非得实现聊天接口。

### 为什么拆出总线、分发器和异步消费者

`NapCatClient` 的接收循环还要同时处理 API 请求的 `echo` 响应，如果直接在回调里等 LLM 回复或查用户资料，整条连接都会卡住。把入队（`EventBus`）、同步派发（`EventDispatcher`）和异步处理（`AsyncConsumer`）拆开后，日志、对话和回戳各自独立排队，互不拖慢，单条处理异常也不会击穿其他订阅者。

这套结构也为以后演进留了位置。多会话并发时要区分三个顺序：**接收顺序、状态处理顺序、外部行为完成顺序**。当前单队列只保证出队 FIFO；等未来引入 `Actor` 和多会话状态时，再按会话等顺序域拆分队列、决定背压策略，同时由 `Actor` 统一处理回复取消、合并与发送节奏。

### Runtime 的长期定位

长期来看，`Runtime` 只负责配置加载、核心组件组装、依赖注入和生命周期管理，不参与角色决策，也不依赖 NapCat 的具体类型。现在的 `demo/` 消费者和硬编码配置是早期验证链路的过渡写法，后续会随着统一入口和配置机制逐步抽离。

## 远期规划

| 名称 | 目标职责 |
| --- | --- |
| Actor | 角色行为与活动的统一调度中心，拥有最终行为控制权 |
| Decision | 在 Actor 请求下快速判断是否行动、选择即时反应 |
| LLM Harness | 在现有 `llm/` 之上构建多轮上下文、Run、工具循环与中断控制 |
| Experience / Memory | 一条角色经历时间线、按需互动上下文与长期记忆 |
| Game Agent（游戏智能体） | 在 Actor 调度下结合策略、算法或小模型完成游戏操作与即时互动 |
| WebUI | 以数字房间和聊天为中心的图形界面，兼顾客户端、插件和设置管理 |
| CLI / TUI | 统一的终端管理入口，与 WebUI 共用管理能力 |
| Worker / Nodes | 连接远端算力与游戏设备，主控节点保留唯一角色状态 |

PS：这些项目不属于近期开发任务。
