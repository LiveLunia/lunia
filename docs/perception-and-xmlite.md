# 感知、资源与 XMLite 协议

本文档说明 Lunia `v0.2.1` 如何将聊天世界整理为角色可读的感知记录、模型如何通过 XMLite 协议表达流式行为，以及图片、引用、合并转发、撤回和本地资源的处理边界。

相关文档：[架构说明](architecture.md) · [安装、配置与运维指南](configuration.md) · [事件说明](events.md)

## 感知记录格式

角色看到的上下文由 `formatters/actor.py` 与 `actor/context.py` 从本地 `HistoryStore` 增量投影生成，并把连续外部经历合并为 `user` 消息、连续自身行为合并为 `assistant` 消息：

- **时间与环境**：按 `actor.context.timezone`（默认 `UTC`，使用 IANA 时区名称）渲染时间标头，首次与跨日输出 `—— YYYY-MM-DD 周X HH:MM ——`，同日时间间隔严格超过 `actor.context.time_gap_minutes`（默认 `30` 分钟）时标出 `—— HH:MM ——`；所在位置记作 `[QQ][私聊]` 或 `[QQ][群聊 | 群名]`，未变化时沿用上文。
- **发言者与角色视角**：冒号前为显示名称（如 `(昵称)群名片`）；由 Lunia 角色发出的消息（`lunia_sent=True`）显示为 `你`（戳自己显示为 `自己`），同一登录账号由人工手动发送的消息在记录与引用中显示为 `本账号` 且不视作角色自身发言。
- **消息短索引 `[mN]`**：为当前窗口内的可见消息分配最小空号（如 `[m12]`），用于引用回复、自身撤回与按需补读原消息；编号属于临时坐标，不属于聊天正文。
- **媒体资源与短索引 `#N`**：图片记作 `[图片 #1]`、合并转发记作 `[合并转发 #2]`，均映射到持久化资源库的稳定 `resource_id`；语音、视频、JSON 卡片与未知段分别呈现为 `[语音]`、`[视频]`、`[JSON卡片]`、`[未知段类型]` 占位。
- **引用与合并转发前缀**：`│` 表示引用层级（每多一根深入一层），超出预算的引用显示 `[引用消息 mN]`；合并转发在展开时作为当轮临时上下文呈现，同样用 `│` 标明嵌套内容。
- **撤回可见性标记**：
  - 角色已参与过的对话（本人发出的消息，或撤回前角色已在该会话发言之后）：保留可见内容并附加 `[该消息已撤回]` 标记。
  - 角色尚未参与过的消息：在模型视图中隐藏原文，显示为 `[原消息已撤回]` 或 `[引用消息已撤回]`（数据库中的原始事件事实不删除）。

## XMLite 行为协议

角色对外表达与主动读取动作统一通过 `src/lunia/xmlite.py` 定义的流式 XMLite 子集完成。流式生成过程中，标签之外的游离文本不会发送给聊天平台，且会被记录为解析诊断。

### 可用标签一览

| 标签 | 作用范围 | 行为与约束 |
| --- | --- | --- |
| `<speech>...</speech>` | 私聊 / 群聊 | 发送一条聊天消息，可连续输出多个 `<speech>` 分条发送。仅 `<speech>` 内允许嵌套 `<reply>` 与 `<at>`，子标签内只能写纯文本，不支持属性或更深嵌套 |
| `<reply>mN</reply>` | 仅限 `<speech>` 开头 | 至多出现一次，后面必须有正文或 `<at>`；目标 `mN` 无法核实时整条消息被拒绝发送 |
| `<at>完整显示名称</at>` | 仅限群聊 `<speech>` 内 | 可在一条消息中出现多次；必须匹配当前请求可见且唯一的完整显示名称，禁止填 QQ 号或 `@全体成员` |
| `<recall>mN</recall>` | 私聊 / 群聊 | 独立指令，仅允许申请撤回**本次运行中由 Lunia 自己发出**且经本地历史核实的消息；受理后以平台真实撤回通知为准 |
| `<intent>...</intent>` | 内部记录 | 可选行为意图，不会发往平台，也不写入 `HistoryStore`，建议置于其他动作之前 |
| `<poke/>` | 仅限私聊 | 戳一戳当前私聊对象 |
| `<poke>完整显示名称</poke>` | 私聊 / 群聊 | 按当前请求可见且唯一的显示名称戳一戳对方 |
| `<pokeself/>` | 私聊 / 群聊 | 戳一戳角色自己的登录账号 |
| `<perceive>mN</perceive>` | 仅本轮允许时 | 按需读取被截断或未展开的原消息（受 `actor.quotes.max_dereferences` 限制）。无需 `<observation>` |
| `<perceive>#N</perceive>` | 仅本轮 `perceive` 可用时 | 按需查看图片原图或展开合并转发。读取合并转发无需 `<observation>`；读取图片后进入视觉观察步骤 |
| `<observation>...</observation>` | 仅本次实际提供图片且 `observation` 可用时 | 必须先输出一条完整的第一人称图片感知（之前仅允许可选 `<intent>`），再继续发言、戳一戳或进一步 `<perceive>`。该记录不会发给对方，但会经总线持久化到 `HistoryStore` |

> `<perceive>` 会**立即中止当前流式生成**并丢弃标签之后的余文；系统先确认本步已发出的发言或感知反馈，再拉取目标内容并续接下一步生成（单轮最多 8 次连续感知）。

### 授权与防误发校验

`actor/targets.py` 中的 `RequestTargets` 在每次模型请求前冻结一份不可变目标快照：

- **显示名消歧**：仅从当前会话结构化事件与可见引用中收集参与者，若同一显示名称对应多个不同用户则标记歧义并拒绝定位；合并转发中的人物与聊天正文里的伪造昵称不会获得授权。
- **账号一致性检查**：`SendMessage`、`Poke` 与 `RecallMessage` 均携带请求时的 `account_id`，执行前由 NapCat Provider 再次核对当前登录账号；断线未恢复身份或切换账号时直接拒绝旧动作。
- **短索引隔离**：`mN` 与 `#N` 分属两套 `ShortIndex`，并且单次请求只能使用冻结快照中的编号，禁止拿旧编号去新索引重新解析。

## 图片理解、第一人称感知与重新观察

1. **入站媒体登记**：消息中的图片段由 `actor/media.py` 登记到 `ResourceStore`，获得稳定 `resource_id` 并由后台任务下载落盘，不阻塞消息接收。
2. **首次看图与印象沉淀**：触发回复的消息若包含尚未观察过的新图片，`TurnImages` 自动将其以 `ImagePart` 附带给模型，并在提示词中开放 `observation`。模型输出第一人称 `<observation>` 后，作为 `actor.observation` 写入 `HistoryStore`。
3. **跨轮复用与按需重看**：后续对话不再每轮重复上传原图，而是在图片对应位置投影 `[我的感知]` 文本印象。若上下文变化需要重新确认细节，模型可输出 `<perceive>#N</perceive>` 再次载入原图（即使旧图已随预算裁剪滑出当前窗口，重看时仍会按游标取回之前的感知描述作为参照），写出新的完整第一人称描述并追加落库。

## 嵌套引用与合并转发

- **引用消息（`actor/quotes.py`）**：`QuoteReader` 优先在本地 `HistoryStore` 查找被引用消息，缺失时受限调用 NapCat `get_msg` 补取（要求可验证同会话归属，防止跨会话串线），并按 `actor.quotes` 中的深度与字符预算防环展开。若正文被截断或层数更深，模型可用 `<perceive>mN</perceive>` 在本轮临时读出全文。
- **合并转发（`actor/forwards.py`）**：合并转发默认只显示 `[合并转发 #N]` 占位；模型发出 `<perceive>#N</perceive>` 后，`TurnForwards` 调用 `get_forward_msg` 按 `actor.forwards` 预算展开多层节点，转发内部的图片与嵌套转发也会登记资源编号供继续按需读取。转发内节点的本地文件路径与非 HTTPS 来源会被清洗，且转发记录仅作用于本轮临时请求，不写入 `HistoryStore`。

## 自然回复节奏（Pacing）

`actor/pacing.py` 为同一轮响应（包含所有续接步骤）维护连续计时状态，仅作用于 `<speech>`：

- 第一条消息检查距本轮开始已流逝的时间，不足 `first_delay` 时补足等待。
- 后续每条消息按 `base_delay + 字数 * 60 / chars_per_minute` 计算基础间隔，乘以 `[1 - jitter, 1 + jitter]` 随机波动，再套用 `min_delay` / `max_delay` 上下限，扣除模型流式生成已经消耗的时间后休眠剩余时长。
- 发送动作完成后记录发送时刻作为下一条计时的起点。

## 本地持久化与数据边界

所有持久化数据按角色 ID 存放在 `Lunia Home`（默认 `~/.lunia`，可通过 `--home` 或 `LUNIA_HOME` 自定义）下的 `data/actors/<actor.id>/`：

| 路径（相对 `Lunia Home`） | 生命周期 | 内容与约束 |
| --- | --- | --- |
| `data/actors/<actor.id>/history.db` | 持久保存 | SQLite WAL 追加式事件历史（按平台/适配器/账号/会话隔离），以及同库 `actions` / `fact_gaps` 行动账本 |
| `data/actors/<actor.id>/resources/resources.db` | 持久保存 | 按完整来源作用域（含消息/段序与转发父节点）隔离的稳定 `resource_id` 索引；旧库升级自动生成 `.pre-scope-*.bak` 备份并隔离异常旧记录 |
| `data/actors/<actor.id>/resources/blobs/` | 持久保存 | 已下载的媒体二进制文件；单文件默认上限 `10 MiB`、并发读取上限 `4`、仅允许 NapCat 媒体域名白名单与 HTTPS 受控读取 |
| `data/prompts/*.md` | 持久保存 | 四份 Markdown 提示词（`system.md`、`personality.md`、`perception.md`、`xmlite.md`）；支持官方模板对比与确认恢复，兼容 `config.yaml` 旧版内联提示词 |
| 进程内存 `Context` / `ShortIndex` | 进程内（重启恢复） | 最多保留 `128` 个活跃会话 LRU，重启后从 `history.db` 恢复并按 `actor.context` 请求 Token 水位整轮裁剪 |
| `TurnQuotes` / `TurnForwards` / `PromptInjection` | 单轮 / 单次请求 | 仅附加到当次模型调用，响应结束后释放，不写入 `history.db` |
