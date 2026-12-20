# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [0.1.0] - 2026-12-20

首个公开预览版本（**v0.1.0 Preview**），提供不依赖第三方机器人框架的独立命令行虚拟角色运行时，面向单角色、单 NapCat（QQ）连接与本地数据持久化。

### 新增

- **独立 CLI 运行与两阶段停止**：
  - 提供正式命令行入口 `uv run lunia` 与模块入口 `uv run python -m lunia`（`lunia.cli:main`），由项目根目录 `config.yaml` 与进程环境变量驱动启动校验，报错与对象输出均对密钥脱敏。
  - 实现 Windows 友好的两阶段 `Ctrl+C` 信号处理：首次按键停止接收外部新上报并排空在途响应与自身回流（排空上限 60 秒）后逆序清理资源；再次按键跳过排空并中断未完成生成与等待，独立 CLI 设 3 秒强制退出兜底。
- **单角色与 QQ（NapCat）接入**：
  - `NapCatAdapter` 与 `NapCatClient` 维护正向 WebSocket 客户端连接、Bearer Token 鉴权、自动重连、`echo` 请求匹配与断线清理；按 6 个功能领域封装 `NapCatAPI`（103 个公开异步方法），并通过 `Message` / `User` / `Group` / `Conversation` Provider 暴露核心能力。
  - 统一解析私聊与群聊的 `chat.message`（含 `message_sent` 自发上报）、`chat.poke` 与 `chat.recall` 事件，并在发送成功后合成自身消息回流。
- **持续感知与本地 SQLite History**：
  - `Actor` 持续感知全部已订阅事件并按角色 ID 追加落盘至本地 `data/actors/<actor.id>/history.db`（SQLite WAL）；私聊白名单 `private_allowlist` 与群聊触发词 `group_trigger` / 戳一戳仅约束是否触发回复。
  - 共享 `resolve_event()` 结合 TTL/LRU 内存缓存按需补全群名与成员昵称，保持原始事件不可变；感知与模型生成解耦，生成期间新消息持续入库。
- **增量 Context 与双短索引**：
  - 按会话维护内存 LRU（上限 128 会话），首次倒序分页恢复最近 `max_turns` 轮，后续按游标增量同步；连续外部感知合并为 `user`，连续自身行为合并为 `assistant`。
  - 引入彼此独立的消息短索引 `mN` 与资源短索引 `#N`，单次请求通过不可变快照锁定可见目标与显示名消歧。
- **XMLite 结构化角色行为与流式执行**：
  - 实现流式增量解析器 `xmlite.py` 与顺序执行器 `Generation`，支持在流式生成中闭合即执行：`<speech>`（支持连续多条发言、群聊 `<at>` 指定成员与开头 `<reply>` 引用回复）、`<poke/>` / `<poke>名称</poke>` / `<pokeself/>`、`<recall>`（仅限本次运行中本角色发出的消息）、内部 `<intent>`、`<perceive>` 提前中止续接（单轮最多 8 步）与 `<observation>`。
- **图片感知、第一人称印象与重新观察**：
  - `ResourceStore` 结合 SQLite 元数据与本地 `blobs/` 文件目录为媒体登记稳定 `resource_id`，后台落盘并在需要时受控读取（支持域名白名单、体积与并发配额保护）。
  - 搭配具备视觉能力的 OpenAI 兼容模型时，自动感知新图片并将第一人称 `<observation>` 作为 `actor.observation` 持久化到 `HistoryStore`，后续轮次以 `[我的感知]` 复用，支持通过 `<perceive>#N</perceive>` 重新观察原图并更新描述。
- **多层引用、合并转发与撤回可见性**：
  - `QuoteReader` 与 `TurnQuotes` 支持本地查找与受限平台 `get_msg` 补取，在深度与字符预算内防环展开嵌套引用，并支持 `<perceive>mN</perceive>` 按需补读原消息。
  - `TurnForwards` 支持按需展开多层合并转发（`get_forward_msg`）及转发内图片，清洗不可信本地路径，且不伪造聊天经历或授予内部人物互动权限。
  - `RecallPolicy` 在不修改原始历史的前提下，按角色是否参与对应对话在视图层分别隐藏或标注已撤回消息。
- **自然回复节奏（Pacing）**：
  - 可配置的 `actor.pacing` 根据首条最低延迟、单条字数、打字语速、基础停顿与随机抖动模拟自然的分条发送间隔。
- **多模型管理、灵活提示词注入与日志稳定性**：
  - 支持在 `config.yaml` 配置多 OpenAI 兼容 Provider、多模型别名、默认生成参数（`temperature`、`max_tokens`、`reasoning_effort`）及请求级 `PromptInjection`（支持 `position="start"` 与尾部深度如 `position=0` / D0 注入，不写入历史）。
  - `EventBus` 与 `AsyncConsumer` 增设关键事件队列预留与 `DeliveryLog` 投递追踪；`ResponseLoop` 实施精确反馈 `event_id` 确认与 10 秒超时单会话隔离（支持迟到反馈自动恢复）；执行出站动作前核验登录账号匹配。
  - 完善的日志体系：默认输出工程日志至 `logs/lunia.log`，支持 `LUNIA_CONSOLE=perception` 纯感知终端模式、`LUNIA_DEBUG=1` 按需调试，以及 `LUNIA_LLM_RAW=1` / `LUNIA_LLM_FORMATTED=1` 详细排查日志与输入规模统计。
- **文档与可视化**：
  - 同步公开预览版 README、架构说明、配置与日志指南、感知与 XMLite 协议文档、事件说明、开发指南，以及三张浅色手绘风格 Excalidraw 架构图。

### 当前版本边界说明

- 本预览版面向单角色、单 NapCat 实例独立运行，按轮数（`max_turns`）裁剪上下文，尚未内置正式 Token 预算裁剪。
- 语音、视频、JSON 卡片及未识别消息段目前以占位形式呈现；底层已具备 Native Tool Calling 基础设施，但角色主对话默认未授权业务工具。
- WebUI、Lunia Studio、长期记忆、独立情感与决策系统、跨进程状态恢复以及全双工实时插话打断不在 `v0.1.0 Preview` 交付范围内。

## 早期开发归档（v0.1.0 Preview 之前）

以下记录保留自前期 R1 / R2 原型验证阶段，作为项目演进参考：

- **R1 · Harness 与模型协议基础**：完成 `LLMManager`、`OpenAICompatibleClient`（OpenAI 兼容多模态图片、Native Tool Calling、SSE 流聚合与 `aclosing` 连接释放）、`ToolRegistry` / `ToolExecutor`（Draft 2020-12 校验、白名单、超时边界）、`SessionStore` / `HarnessEngine` / `ConvService` 多步工具循环与独立联调脚本（`tests/manual/`）。
- **R2 · 最小 Actor 闭环与事件补全**：建立 `EventBus` / `EventDispatcher` / `AsyncConsumer` 事件链路、TTL/LRU 名称缓存与 `resolve_event()` 共享补全、纯字符串双视角 Formatter、`ActionRouter` / `ActionExecutor` 以及最小 `Actor`（`Identity` / `Presence` / `Activity` / `Focus`）原型。
