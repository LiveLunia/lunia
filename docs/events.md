# 事件说明

内部事件与信封定义在 [`core/events/models.py`](../src/lunia/core/events/models.py)，QQ 上报的解析逻辑在 [`adapters/napcat/parser.py`](../src/lunia/adapters/napcat/parser.py)。聊天事件、载荷、消息段和信封都使用 `@dataclass(frozen=True, slots=True)`，原始 NapCat 上报以字典接收。

## 事件信封：`EventEnvelope` 与 `LuniaEvent`

当前 `LuniaEvent` 是 `ChatEvent` 的类型别名。Adapter 解析出内部事件（或合成自身发送回流事件）后，会包进 `EventEnvelope` 再交给总线，方便下游识别事件来自哪一个 Adapter 实例：

```python
@dataclass(frozen=True, slots=True)
class EventEnvelope:
    event: LuniaEvent
    adapter_id: str | None = None
```

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `event` | `LuniaEvent` | 内部事件对象（当前为 `ChatEvent`） |
| `adapter_id` | `str \| None` | 来源 Adapter 实例标识（如 `NapCatAdapter` 的 `"main"`），缺省为 `None` |

需要补全资料或执行回复时（例如 `Actor`、`log_chat_event`、`reply_to_poke`），消费者使用 `envelope.adapter_id` 查找来源实例的 `AdapterProviders`、构造 `SessionKey` 以及路由出站行动，避免多实例会话串线。

## 公共字段（`ChatEventBase`）

所有 `ChatEvent` 都继承以下公共字段，`kind` 和 `payload` 由具体事件类声明；拿不到的名称字段为 `None`。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `kind` | 事件类型字面量 | `chat.message`、`chat.poke` 或 `chat.recall` |
| `platform` | `Platform` | 来源平台，当前解析器固定为 `qq` |
| `account_id` | `str` | 当前登录账号 ID |
| `conversation_type` | `ConversationType` | 会话类型，当前解析器输出 `private` 或 `group` |
| `conversation_id` | `str` | 群聊为群 ID，私聊为上报中的对方用户 ID（`message_sent` 优先取 `target_id`） |
| `conversation_name` | `str \| None` | 群名称；私聊时为 `None` |
| `actor_id` | `str \| None` | 事件操作者 ID（自身行为时等于 `account_id`） |
| `actor_name` | `str \| None` | 操作者昵称 |
| `actor_alias` | `str \| None` | 操作者群名片或私聊备注 |
| `timestamp` | `int` | 上游 `time` 字段（自身回流事件取本地 Unix 时间戳） |
| `payload` | 对应载荷 | 由 `kind` 决定的事件专属数据 |

`Platform` 还预留了 `wechat`、`telegram`、`discord`、`web`、`cli`，`ConversationType` 预留了 `channel`，目前只有 `qq` 接入了实际解析器。解析器会把各类 ID 统一转为字符串，并根据是否存在 `group_id` 判断群聊或私聊。

## 事件类型与载荷

### 消息：`chat.message`

对应 `post_type in ("message", "message_sent")`，以及出站成功后的内部回流事件：

- 普通入站消息操作者为发送者 `user_id`；本账号自发上报（`message_sent`）操作者固定为 `self_id`，且私聊时若上报携带 `target_id`，`conversation_id` 会取 `target_id` 以正确归属目标会话。
- 经 `NapCatMessageProvider.send_message()` 发送成功并拿到有效 `message_id` 时，`NapCatAdapter._on_message_sent()` 会构造 `actor_id == account_id` 的纯文本 `MessageEvent` 回流至 `EventBus`，使 `Actor` 与观测日志即使在平台未开启 `message_sent` 上报时也能统一感知自身发言。
- 载荷包含 `message_id: str` 和 `segments: tuple[MessageSegment, ...]`。昵称取 `sender.nickname`，别名在群聊中取 `sender.card`，私聊中取 `sender.remark`。

`parse_segments` 只处理消息段数组，不解析字符串形式的 CQ 码。

| 内部消息段 | 字段 | 转换行为 |
| --- | --- | --- |
| `text` | `text: str` | 文本内容 |
| `at` | `target_id: str` | 取 `data.qq`，`all` 表示全体成员 |
| `reply` | `message_id: str` | 被引用消息 ID（当前不递归展开原消息） |
| `image` | `file`、`url` | 可空字符串，保留图片位置信息 |
| `record` | `file`、`url`、`path` | 可空字符串，保留语音位置信息 |
| `video` | `file`、`url` | 可空字符串，保留视频位置信息 |
| `forward` | `forward_id: str` | 合并转发 ID，不展开内部消息 |
| `json` | `data: str \| Mapping[str, JsonValue]` | 保留 JSON 卡片内容 |
| `unknown` | `original_type: str`、`data: JsonValue` | 保留未识别类型及其原始数据 |

图片、语音、视频消息段目前只保留位置字段，不下载或解析媒体内容；在 `Actor` 主链路中当前统一以纯字符串占位进入感知，尚未接入按需多模态观察。JSON 卡片的 `data` 字段若既不是字符串也不是字典，会归为 `original_type="json"` 的 `UnknownSegment`。解析 JSON 卡片和未知段时，字典会转为只读映射（`MappingProxyType`），列表转为元组，保持事件整体不可变。

### 戳一戳：`chat.poke`

对应 `post_type == "notice"`、`notice_type == "notify"`、`sub_type == "poke"`；群聊操作者取 `user_id`，私聊取 `sender_id`。

| 载荷字段 | 类型 | 含义 |
| --- | --- | --- |
| `target_id` | `str` | 被戳用户 ID |
| `target_name`、`target_alias` | `str \| None` | 解析时为 `None`，可由缓存补全 |
| `action_text` | `str` | `raw_info` 中首段 `nor` 文本，缺失时默认为“戳了戳” |
| `suffix_text` | `str` | 其余 `nor` 文本的拼接结果 |

### 撤回：`chat.recall`

对应 `post_type == "notice"` 且 `notice_type` 为 `group_recall` 或 `friend_recall`。群聊操作者取 `operator_id`，私聊操作者与原发送者均取 `user_id`。

| 载荷字段 | 类型 | 含义 |
| --- | --- | --- |
| `message_id` | `str` | 被撤回的消息 ID |
| `sender_id` | `str \| None` | 原消息发送者（从 `user_id` 转换） |
| `sender_name`、`sender_alias` | `str \| None` | 解析时为 `None`，可由缓存补全 |

撤回事件不包含原消息正文，目前也没有持久化的角色历史存储。

## 从上报到消费者

1. `NapCatClient` 将收到的数据解码为 JSON 字典；非法 JSON 会记录警告并跳过。
2. `echo` 不为 `None` 的消息作为 API 响应唤醒对应 Future，不走聊天事件解析。
3. 其余消息同步回调 `NapCatAdapter.on_event()`，缓存 `self_id` 并交给 `parse_chat()` 处理。时间戳或必填文本类型不对会触发解析异常，由 Adapter 记录并跳过；可选名称字段类型不对按缺失处理；心跳和其他未支持的通知返回 `None` 直接忽略。
4. Adapter 构造 `EventEnvelope(adapter_id=self.adapter_id, event=event)`，调用 `EventBus.publish(envelope)` 非阻塞入队，返回 `False` 时记一条调试日志。
5. 后台任务 `lunia-event-bus` 按入队顺序调用 `EventDispatcher.dispatch(envelope)`。分发器按 `envelope.event.kind` 快照当前订阅列表，依注册顺序同步调用各 `receiver(envelope)`。
6. `Runtime` 中的三路 `AsyncConsumer` 通过 `receive(envelope)` 把信封放入各自邮箱（默认容量 256），再在独立异步任务中串行处理，彼此并发互不阻塞。

### 原始事件、感知补全与纯字符串呈现

- **共享补全函数（[`resolvers/event.py`](../src/lunia/resolvers/event.py)）**：`Actor.handle()` 与 `log_chat_event()` 共用 `resolve_event()`。它会按 `envelope.adapter_id` 查找来源实例的 `UserProvider` 与 `ConversationProvider`，通过 `UserNameResolver` 和 `ConversationResolver` 优先复用事件字段与进程内 TTL/LRU 缓存（`UserNameCache` 默认 600s/4096，`ConversationCache` 默认 600s/1024），仅在缺失时发起远端补查；查询失败保留已有名称，用户空群名片/备注写入 `""` 负缓存哨兵避免重复穿透查询。最后通过 `dataclasses.replace()` 返回补全后的新 `EventEnvelope` 副本，**保持原始事件不可变并与补全后的感知事件分离**。
- **角色主体消费（`Actor.handle`）**：订阅全量 `chat.message`、`chat.poke`、`chat.recall`。补全后调用纯字符串 [`formatters/actor.py`](../src/lunia/formatters/actor.py) 的 `format_actor_event()` 生成角色视角文本并记入 `DEBUG` 日志；识别并跳过自身行为（`actor_id == account_id`），仅对通过过滤的 `MessageEvent` 经 `ConvService`（注入 `PromptInjection(system)`）与 `ActionRouter` 发起回复。未触发模型调用的事件目前暂未进入独立角色 `History`。
- **观测日志与回戳演示（`log_chat_event`、`reply_to_poke`）**：`log_chat_event` 复用 `resolve_event()` 并以 [`formatters/ui.py`](../src/lunia/formatters/ui.py) 的 `format_chat_event()` 输出带 `<-` 方向标记的日志；`reply_to_poke` 订阅 `chat.poke` 并按 `envelope.adapter_id` 回发 `Poke`。

### 纯字符串格式化约定

`formatters/ui.py` 与 `formatters/actor.py` 均为纯字符串呈现层，不执行资源读取、网络查询或模型调用：

- **平台名称与位置前缀**：`PLATFORM_NAMES` 将平台标识映射为 `QQ`、`WeChat`、`Telegram`、`Discord`、`Web`、`CLI`；`format_location()` 拼装 `[平台][群聊 | 群名]`、`[平台][频道 | 频道名]` 或 `[平台][私聊]`（私聊省略会话名）。
- **角色视角**：当 `actor_id == account_id` 时操作者呈现为 `你`；戳一戳目标若等于操作者则呈现为 `自己`，若等于当前登录账号则呈现为 `你`。
- **双视图差异**：`format_chat_event()` 在位置与操作者之间带 `<-` 入站箭头（如 `[QQ][群聊 | 夜谈群] <- (小明)群名片: 你好`），用于开发者日志观测；`format_actor_event()` 省略箭头（如 `[QQ][群聊 | 夜谈群] (小明)群名片: 你好`），用于角色感知输入。
- **占位表示**：未知用户显示 `({user_id})未知用户`，未知群/频道显示 `({conversation_id})未知会话`；`ReplySegment` 显示 `\n↳ [引用消息, 尚未展开]\n`，媒体消息段显示 `[图片]`、`[语音]`、`[视频]`、`[合并转发]`、`[JSON卡片]` 等占位标记。

### 队列、异常与停止

- **满队拒收**：总线队列默认容量 `1024`。`publish()` 非阻塞入队，成功返回 `True`；队列满时不抛 `asyncio.QueueFull`，而是递增 `dropped_events`、在第 1 次及每 10 次拒收时记录警告并返回 `False`。
- **总线状态异常**：总线未运行（`not _accepting`）或后台投递任务已取消、报错、意外结束时，`publish()` 会抛出 `RuntimeError` 并交给发布者处理。
- **异常隔离**：单个 `EventReceiver` 抛异常（例如某个 `AsyncConsumer` 邮箱满抛出 `asyncio.QueueFull`）时，`EventDispatcher` 记录异常并继续投递其余订阅者；异步处理器内部抛出的异常由 `AsyncConsumer.run()` 捕获记录，失败事件不重投。
- **排空与关闭**：退出时 `Runtime` 经 `AsyncExitStack` 按依赖逆序清理：先调用 `adapter.stop_accepting_events()` 停收新上报（连接继续接收在途 API 回包）→ `EventBus.stop(timeout=5.0)` 排空总线 → 排空 `actor_consumer` 后调用 `actor.stop()` → 排空 `chat_consumer` 与 `poke_consumer` → 依次关闭 `NapCatAdapter`、`LLMManager` 与 `ResourceStore`；单步清理失败后仍会执行后续步骤。
