# 事件系统说明

本文档说明 Lunia `v0.2.1` 的内部事件模型、事件信封、QQ 消息段解析、平台与角色过滤、事件总线投递轨迹，以及共享感知补全与纯字符串呈现约定。

相关文档：[架构说明](architecture.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [安装、配置与运维指南](configuration.md) · [开发指南](development.md)

内部事件与信封定义在 [`core/events/models.py`](../src/lunia/core/events/models.py)，编解码在 [`core/events/codec.py`](../src/lunia/core/events/codec.py)，QQ 上报解析在 [`adapters/napcat/parser.py`](../src/lunia/adapters/napcat/parser.py)。事件、载荷、消息段与信封均使用 `@dataclass(frozen=True, slots=True)` 保持不可变。

## 事件信封：`EventEnvelope` 与 `LuniaEvent`

`LuniaEvent` 是 `ChatEvent | ObservationEvent` 的联合类型。适配器解析外部上报（或合成自身发送回流），以及角色记录第一人称图片感知时，都会包装为 `EventEnvelope` 投递给总线：

```python
@dataclass(frozen=True, slots=True)
class EventEnvelope:
    event: LuniaEvent
    adapter_id: str | None = None
    event_id: str = field(default_factory=lambda: f"evt_{uuid7().hex}")
    created_at: int = field(init=False)
    lunia_sent: bool = False
```

| 字段 / 属性 | 类型 | 含义 |
| --- | --- | --- |
| `event` | `LuniaEvent` | 内部事件对象（聊天消息、戳一戳、撤回或第一人称感知） |
| `adapter_id` | `str \| None` | 来源适配器实例标识（如 `"main"`），用于查资料、隔离会话与路由动作 |
| `event_id` | `str` | 全局唯一事件 ID，格式为 `evt_` 加 32 位小写十六进制 UUIDv7 |
| `created_at` | `int` | 由 `event_id` 中的 UUIDv7 时间戳派生，用于全局近期排序 |
| `lunia_sent` | `bool` | 仅由内部发送成功回流设置，记录来源而非平台操作凭据 |
| `is_lunia_message` | `bool`（只读属性） | 判定该信封是否为本次由 Lunia 发送且具备有效 `message_id` 的自身消息 |

## 公共字段（`ChatEventBase`）

四类内部事件均继承以下公共字段（缺失的名称字段为 `None`）：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `kind` | `EventKind` | `chat.message`、`chat.poke`、`chat.recall` 或 `actor.observation` |
| `platform` | `Platform` | 来源平台，当前接入解析器为 `qq`（类型已预留 `wechat`、`telegram`、`discord`、`web`、`cli`） |
| `account_id` | `str` | 当前登录账号 ID |
| `conversation_type` | `ConversationType` | 会话类型，当前输出 `private` 或 `group`（类型已预留 `channel`） |
| `conversation_id` | `str` | 群聊为群 ID，私聊为对方用户 ID（`message_sent` 优先取 `target_id`） |
| `conversation_name` | `str \| None` | 群名称；私聊为 `None` |
| `actor_id` | `str \| None` | 事件操作者 ID（自身行为时等于 `account_id`） |
| `actor_name` | `str \| None` | 操作者昵称 |
| `actor_alias` | `str \| None` | 操作者群名片或私聊备注 |
| `timestamp` | `int` | 上游时间戳（内部回流与感知事件取本地 Unix 时间戳） |
| `payload` | 专属载荷 | 由 `kind` 决定的事件数据 |

## 四类事件与载荷

### 1. 消息：`chat.message`

对应 NapCat `message` / `message_sent` 上报，以及 `NapCatMessageProvider.send_message()` 成功后合成的自身回流事件（带 `lunia_sent=True`）。载荷为 `MessagePayload(message_id, segments)`。

`parse_segments()` 仅解析 OneBot **Array（消息段数组）** 格式，不解析字符串 CQ 码：

| 消息段类型 | 关键字段 | 转换与处理说明 |
| --- | --- | --- |
| `text` | `text` | 纯文本正文 |
| `at` | `target_id`、`display_name` | 取 `data.qq`（`all` 表示全体成员），感知补全阶段可补充显示名称 |
| `face` | `face_id` | 原生表情编号，独立于图片资源 |
| `reply` | `message_id` | 被引用消息 ID，上下文投影阶段按预算展开 |
| `image` | `file`、`url`、`file_id`、`resource_id` | 感知阶段登记至 `ResourceStore` 获取稳定 `resource_id`，支持按需读图 |
| `record` | `file`、`url`、`path`、`file_id`、`resource_id` | 语音占位，暂不转写 |
| `video` | `file`、`url`、`file_id`、`resource_id` | 视频占位，暂不做视频理解 |
| `forward` | `forward_id`、`resource_id` | 合并转发占位，由 `<perceive>#N</perceive>` 按需展开 |
| `json` | `data` | 保留只读 JSON 卡片结构，模型视图以占位呈现 |
| `unknown` | `original_type`、`data` | 保留未识别消息段类型及只读原始数据 |

### 2. 戳一戳：`chat.poke`

对应 `notice / notify / poke` 上报；群聊操作者取 `user_id`，私聊取 `sender_id`。载荷 `PokePayload` 包含 `target_id`、`target_name`、`target_alias`、`action_text`（缺失默认“戳了戳”）与 `suffix_text`。

### 3. 撤回：`chat.recall`

对应 `group_recall` 与 `friend_recall` 上报。载荷 `RecallPayload` 包含 `message_id`、`sender_id`、`sender_name`、`sender_alias`。撤回事件不携带原消息正文，入库后不会删除原事件记录；自身私聊撤回会在感知准备阶段经 `resolve_private_recall()` 反查唯一发送记录以修正会话归属。

### 4. 角色视觉感知：`actor.observation`

内部事实事件，由角色在看图后输出 `<observation>` 经总线发布并追加至 `HistoryStore`。载荷为 `ObservationPayload(resource_id, description, source_event_id)`，绑定稳定资源 ID 与来源事件，供后续轮次在对应图片处投影为 `[我的感知]`。

## 投递链路、队列预留与追踪

1. **收包、账号核验与平台过滤**：`NapCatClient` 解码 JSON，带 `echo` 的回包唤醒对应 `call_api()` Future，其余上报交由 `NapCatAdapter.on_event()` 核验预期 `account_id`、解析为内部事件并应用平台级 `event_filter`（无对端自身私聊撤回会在补查原始发送记录后复核准入），通过后包装为 `EventEnvelope` 调用 `EventBus.publish()` 非阻塞入队。单条解析失败只记录错误并跳过，不中断连接。
2. **总线与关键预留**：`EventBus` 默认队列容量 `1024`，`AsyncConsumer` 邮箱默认容量 `256`。当容量不小于 `16` 时，两级队列均为自身发言回流、`actor.observation` 与 `chat.recall` 预留 `min(16, capacity // 16)` 个位置，降低高负载下关键反馈被普通流量挤占的风险；硬满时记录原因并拒收，不阻塞调用方，同时通过 `DeliveryLog.on_gap` 将关键事件缺口异步登记到 `history.db` 的 `fact_gaps` 表。
3. **投递轨迹（`DeliveryLog`）**：[`core/events/delivery.py`](../src/lunia/core/events/delivery.py) 按 `event_id` 保留最近 `4096` 条投递状态与累计计数（不存正文），串联 `queued → dispatched/partial → accepted → processing → persisted → handled/skipped/failed/rejected/cancelled`，便于排查丢件或失败点。
4. **策略过滤、限时感知补全与呈现**：
   - `Actor.handle()` 先由 `ActorPolicy` 过滤 `blocked` 会话与 `ignore_prefixes` / `ignore_patterns` 忽略规则，被过滤消息不触发名称补全、媒体登记或历史写入；通过后在 `snapshot_lock` 外调用 [`resolvers/event.py`](../src/lunia/resolvers/event.py) 中的 `resolve_event()`，在共享 **`750ms`** 超时预算内结合 TTL/LRU 内存缓存（`UserNameCache` 600s/4096、`ConversationCache` 600s/1024）与对应适配器 Provider 补全缺失昵称和群名，超时后降级使用既有缓存并返回不可变副本而不修改原始事件；随后登记媒体资源并在 `snapshot_lock` 内追加至 `HistoryStore` 与唤醒 `ResponseLoop`。
   - `formatters/actor.py` 与 `formatters/ui.py` 严格保持纯字符串无 I/O：`format_actor_event()` 输出无方向箭头、角色视角（`你` / `本账号` / `自己`）文本并按配置时区标注日期与星期；`format_chat_event()` 带 `<-` 方向标记供独立观测脚本使用。
5. **行动账本与反馈核销**：`Speech` 自身回流与 `Observation` 均走同一条 `EventBus → AsyncConsumer → HistoryStore` 路径入库，`Ledger` 在同库 `actions` 表跟踪行动阶段并跨重启按作用域核销精确回执（绝不自动重发）；`ResponseLoop` 在本步结束后按精确 `event_id` 等待确认（超时 10 秒则仅停止本轮续接，不长期锁死会话）。`Poke` 以 API 确认为准，`Recall` 受理后依赖平台真实通知核销并对未决目标实施排他保护。
