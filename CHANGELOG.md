# 更新日志

记录 Lunia 的主要功能更新与变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格组织。

## [0.2.1] - 2026-12-22

围绕稳定性、感知与数据作用域边界、基于 Token 预算的上下文管理、独立时区、跨实例观测保留与 WebUI 体验冻结进行集中维护，并新增开箱即用的 Windows x64 便携版（Portable）。

### 新增

- **平台准入过滤与角色分层策略**：
  - `napcat` 新增可选 `account_id`（预期登录账号核验）与 `event_filter`（`groups` / `private` 群聊与私聊收取白名单；`null` 表示不限，`[]` 表示拒收全部），由 `NapCatAdapter` 在进入事件总线前统一过滤，并覆盖引用补取与合并转发节点。
  - `actor` 新增独立策略 `actor.policy`（按群聊/私聊设置 `blocked` / `listen` / `interact`，以及 `ignore_prefixes` 与 Python 正则 `ignore_patterns`），被屏蔽或忽略的消息在名称补全与媒体登记前跳过；`listen` 仅记录不触发回复；`interact` 沿用原有 `actor.response` 触发条件。
  - 区分角色自身发送（`lunia_sent=True`）与同账号人工发言，人工发言在上下文中呈现为「本账号」且不视为角色自身回复。
- **基于请求 Token 水位的上下文裁剪**：
  - 新增 `actor.context` 配置（`token_budget` 默认 `16384`、`trim_turns` 默认 `2`、`time_gap_minutes` 默认 `30`、`timezone` 默认 `UTC`）与 `llm.models.<别名>.context_window`（可选模型窗口上限）。
  - 每次模型请求（含 `<perceive>` 续接步骤）在完成全部提示词注入后重新核对有效水位（配置 `context_window` 时取 `min(token_budget, context_window - 输出预留)`），按完整旧轮批量裁剪并同步更新授权快照与短索引；不可裁剪部分超限时明确记录错误并中止该轮请求。
  - 新增进程内输入估算器（`llm/estimate.py`），在同服务商同模型累计至少 8 条符合条件的正常实报样本后应用有界中位数（`0.8`～`2.0`，保留近期 32 条）校准；旧 `harness.max_turns` 保留给独立 Harness 使用，不再限制 `Runtime` 角色上下文。
- **独立显示时区与角色感知时区**：
  - 新增 `application.display_timezone`（默认 `UTC`）控制 WebUI 运行日志与轮次检查器时间显示，与角色感知时区 `actor.context.timezone` 完全解耦；两项均按 IANA 时区名称校验并内置 `tzdata` 依赖。
  - 角色感知记录的日期分割标头新增中文星期（`—— YYYY-MM-DD 周X HH:MM ——`），同日时间间隔超过 `time_gap_minutes` 时显示短时间标头。
- **跨 Runtime 重启保留观测流与四态 Token 用量展示**：
  - 管理进程内 `Observations` 改为随管理服务常驻保留（最近 200 条日志、100 条请求）并附带运行实例标识 `runtime_id`；WebSocket `/api/v1/ws/logs` 支持携带 `stream_id` 与 `after` 游标补发，并明确返回 `gap` 缺口标记；WebUI 支持跨实例分割显示与按实例筛选。
  - 轮次检查器按 `runtime_id` + `turn_id` 精确查询，并将 Token 用量诚实区分为 `reported`（服务商实报）、`subtotal`（已知小计）、`estimated`（本地估算 `~`）与 `unknown`（未知），不再把缺失用量当作 `0` 或拿部分步骤冒充完整轮次；上下文预览同步标注本地估算说明。
- **持久行动账本与身份/资源作用域隔离**：
  - 角色 `history.db` 新增 `actions` 与 `fact_gaps` 表（`core/actions/ledger.py`），跨重启按作用域核销同域精确回执，不自动重发、不伪造聊天记录；对未决撤回实施目标排他保护；普通发言反馈未确认时仅停止当轮续接，不再长期隔离整个会话。
  - `HistoryStore` 与 `ResourceRepository` 收紧作用域至完整平台/适配器/账号/会话（资源进一步区分消息、段序及转发父节点）；首次打开含数据的旧版 `resources.db` 时自动生成 `resources.db.pre-scope-<随机值>.bak` 备份，并将归属不明或冲突记录隔离至 `resource_quarantine` 表。
- **角色身份固定与官方模板确认恢复**：
  - 首次保存或启动已有配置时通过 `<Lunia Home>/data/actor.id` 固定单角色身份，防止误改 `actor.id` 导致历史目录切换；默认配置模板统一为中性 `default` / `Lunia`。
  - 新增 `POST /api/v1/prompts/restore` 与 WebUI 两步确认弹窗，支持查看官方默认模板全文与 Diff 对比后确认直写恢复指定槽位，同时支持从本地 `.md` 文件导入草稿。
- **Windows x64 便携版（Portable）与构建脚本**：
  - 新增可重复执行的便携版构建脚本 `scripts/build_portable.py`，基于 Python 3.14 官方 Windows x64 嵌入式发行版内置 Lunia、生产依赖、已编译 WebUI 与完整第三方许可声明；解压后双击 `Lunia.cmd` 即可启动（数据保存在同级 `workspace/`，支持目录移动、中文路径与含空格路径，无需预装 Python / uv / Node.js，不捆绑 NapCat）。
- **手动中断对照探针**：
  - 新增 `scripts/probe_usage.py`（仅开发者显式传入 `--live` 与独立环境变量时启用），供按需对比不同流中断方式下的服务商 usage 返回行为。

### 变更与修复

- **WebUI 信息架构重组与视觉收尾**：
  - 侧边栏与配置页重构为清晰分组（含独立悬浮角色状态卡片、「平台接入」「角色上下文」「显示与服务」子页），修复宽屏/常规屏/窄屏下右侧检查器遮挡问题，并移除 Chromium/Edge 重复搜索清除按钮与密码眼睛控件。
  - 移除旧版平台过滤告警向导，新连接默认不限并直接展示三态收取范围；在设置页隐藏旧 `harness.max_turns` 表单（后端仍保真读写兼容）。
- **运行时可靠性和吞吐保护**：
  - 串行名称补全（`resolve_event`）共享 `750ms` 超时预算，超时后降级使用既有缓存而不阻塞入库。
  - `Runtime` 显式监督 `ResourceStore` 后台写入任务，并在任一消费队列 Worker 异常退出后立即结束无效排空等待。
  - 修复无对端自身私聊撤回在平台过滤下的原始回执核查，以及引用消息中同账号人工发言的归属展示。

### 当前版本边界与尚未实机验证范围

- **功能边界**：
  - 仍面向单角色与单个 NapCat **正向 WebSocket** 连接；新连接默认不限制平台收取范围，请按需在 WebUI 配置 `napcat.account_id`、`napcat.event_filter` 与 `actor.policy`。
  - 未决行动（`actions`）与事实缺口（`fact_gaps`）目前仅自动核销与日志提示，不提供 WebUI 人工核销、清理或自动重发；流式中断后服务商后台可能继续生成或计费，本地估算仅覆盖已收到的可见内容，未接入服务商专有账单补查。
  - 语音、视频、JSON 卡片与未识别消息段仍以占位形式呈现；Studio、插件管理、动态注入可视化编辑、长期记忆、独立情感/决策系统、反向 WebSocket 与全双工打断仍未在正式模式开放。
  - Windows 便携版不捆绑 NapCat，也不提供自动更新或自定义 EXE 封装。
- **尚未实机验证的场景**：
  - **跨平台完整运行**：Linux / macOS 未运行完整应用与端到端联调（仅在 WSL Linux 核对过部分 IANA 时区换算）。
  - **纯净 Windows 实机**：Windows 便携版验收在剥离外部工具 `PATH` 的隔离环境中完成，尚未在完全未安装过开发工具的全新纯净 Windows 机器上实机测试。
  - **公开 PyPI 与线上跨版本升级**：尚未在公开 PyPI 执行下载安装或从已发布 `v0.2.0` 的真实线上环境执行原地升级验证。
  - **部分新机制的真机穷举**：`v0.2.1` 新增的 Token 预算整轮裁剪、跨 Runtime 重启观测流、旧资源库隔离升级与中断流用量差异主要通过离线自动化测试及本地替身验证，尚未在各类真实模型服务商与长时间真机 QQ 会话中逐一验证；`NapCatAPI` 中角色主链路之外的扩展端点亦未逐一实机验证。

## [0.2.0] - 2026-12-21

引入内置本地 WebUI 管理工作台、独立角色子进程监督与统一 `Lunia Home` 用户数据目录治理，支持以 Python 安装包形式开箱运行（无需运行期 Node.js 环境）。

### 新增

- **原生本地 WebUI 管理工作台**：
  - 随 Python wheel 与 sdist 内置生产构建前端（`lunia/static/`）及本地离线 WOFF2 字体，由 FastAPI 同源托管，提供提示词编辑与上下文预览、可视化配置中心、运行状态浮窗、实时日志流、轮次检查器与管理设置页面。
  - 正式构建默认关闭模拟模式并隐藏尚未接入后端的原型入口（Studio、插件管理、Lab、Benchmark 与动态注入编辑暂未正式开放）。
- **单管理员密码认证与持久化会话**：
  - 首次启动管理服务时自动在终端一次性打印随机管理密码，后端使用 Argon2id 哈希存储凭据，并以服务端 SQLite 会话表（仅存令牌摘要）配合 `HttpOnly` Cookie 维持登录状态。
  - 支持常规 12 小时会话与勾选「保持登录」后的 30 天跨重启持久会话；实施本机回环 Host/Origin 校验与登录失败限流（60 秒内连续 5 次触发 429）。
  - 在 WebUI 修改密码或执行 `lunia reset-password` 时，通过单事务立即撤销全部现有会话。
- **常驻管理服务与独立 Runtime 子进程监督**：
  - 新增 `Application`（Runtime Supervisor）与独立子进程入口 `lunia.worker`，管理服务启动后默认不自动运行角色，每次启动创建全新隔离角色子进程，配置校验失败或角色异常退出均反馈至面板而不影响管理服务可用性。
  - 管理进程与角色子进程通过 `stdin` 管道（发送优雅排空指令或强制结束）与 `stdout` JSON 行 IPC（回传状态、脱敏日志、轮次详情与错误）协作，支持 WebUI 启动、优雅停止、二次点击强制终止与重启。
  - 引入 `<Lunia Home>/data/runtime.lock` 排他锁，防止在同一 Home 下同时运行多个角色写入进程。
- **图形化服务商、模型与本地密钥管理**：
  - 支持在 WebUI 中新增、修改、删除及启用/禁用多个 OpenAI 兼容服务商、编辑模型路由别名与默认生成参数、配置 NapCat 地址与角色回应策略；后端基于 `ruamel.yaml` 保留手工注释与字段顺序，结合全局修订号校验（防并发覆盖）原子写回 `config.yaml`。
  - 新增目标绑定的本地密钥保存（`<Lunia Home>/data/private/secrets.json`，自动收敛文件访问权限），支持写入、替换、清除与脱敏预览（长密钥最多显示前三后四），同时兼容 `config.yaml` 声明的外部环境变量来源；修改服务商地址或 NapCat 连接目标时自动解除旧密钥绑定。
  - 新增受限服务商连通性测试（`POST /api/v1/config/test`），向目标 `/models` 发起验证请求，仅允许公网 HTTPS 或本机回环地址，防止重定向与代理误用。
- **四份 Markdown 提示词与注入开关**：
  - 新增 `<Lunia Home>/data/prompts/` 下的四份独立 Markdown 提示词副本（`system.md`、`personality.md`、`perception.md`、`xmlite.md`），首次启动由内置模板自动初始化，并在 WebUI 提供编辑器与实时组装预览；完整兼容 `v0.1.0` 在 `config.yaml` 内联书写提示词的旧配置。
  - `actor.injections` 每项支持可选布尔开关 `enabled`（默认 `true`），便于无损停用单条请求级注入。
- **实时运行日志流与结构化轮次检查**：
  - 管理服务在内存中维护当前角色实例的有界 `Observations`（近期 200 条日志、100 条模型请求记录），经 WebSocket `/api/v1/ws/logs` 推送历史回放与实时日志，自动脱敏密钥、凭据头、内嵌 URL 与长编码串。
  - 新增结构化轮次追踪接口（`/api/v1/turns` 与 `/api/v1/turns/{turn_id}`），展示每步模型、服务商、状态、耗时、Token 用量与结束原因；显式开启 `LUNIA_LLM_RAW=1`（或细粒度提示词/输出开关）时可进一步查看可读输出、原始流式响应与请求快照。
- **统一 `Lunia Home` 与 Python 分发构建**：
  - 新增 `paths.py` 统一管理用户数据根目录（解析顺序 `--home` > `LUNIA_HOME` > `~/.lunia`），自动初始化目录树与默认端口文件 `data/web/server.toml`（默认 `8765`）。
  - 新增自定义 PEP 517 构建后端 `build_backend.py`，在隔离副本中自动打包前端静态资源、默认模板与第三方许可声明（新增 `WEBUI-LICENSES.md` 并更新 `NOTICE`）。

### 变更与迁移

- **CLI 启动语义变更**：
  - `lunia`（及 `python -m lunia`）现默认启动本机 WebUI 管理服务（监听 `127.0.0.1:8765` 并自动打开浏览器），新增 `--home <路径>`、`--port <端口>`、`--no-browser` 参数与 `lunia reset-password` 子命令。
  - 原 `v0.1.0` 不经过 WebUI 直接启动单角色命令行的行为迁移至 `lunia run`（同样支持 `--home`）。
- **默认数据目录迁移（不自动发现当前工作目录）**：
  - Lunia 不再隐式读取当前工作目录下的 `config.yaml`、`data/` 与 `logs/`，统一改为从 `Lunia Home` 读取。
  - 从 `v0.1.0` 升级时，可将原有的 `config.yaml` 与 `data/actors/` 迁入 `~/.lunia/`，或在启动时通过 `--home <原目录>` / `LUNIA_HOME` 继续沿用原路径；详细步骤见 [安装、配置与运维指南](docs/configuration.md#从-v010-升级至-v020)。

### 修复与可靠性改进

- **Windows 停机与生命周期可靠性**：
  - 管理服务停机设置 5 秒优雅收尾上限（规避 Windows Proactor 连接重置后 `wait_closed()` 阻塞），并在 Uvicorn 二次中断跳过 ASGI lifespan 时兜底回收角色子进程；捕获 Uvicorn 正常停机后重发的 `KeyboardInterrupt` 避免终端打印无意义堆栈。
  - 修复 `<perceive>` 提前关闭模型流时 `RequestLog` 将正常结束的 `GeneratorExit` 同时写入 `error` 导致轮次检查误报异常的问题。
- **WebUI 编辑、断线恢复与缓存恢复稳定性**：
  - 模型路由表改用编辑期内稳定的行标识并补充中文 IME 组合输入保护，修复修改模型别名时逐字失焦以及空值/重名删行错位的问题。
  - 完善管理面板断网自动恢复与有限指数退避逻辑，清晰区分管理服务不可达、角色停止、平台断连与 401 会话失效，避免断线期丢失未保存配置与提示词草稿。
  - 补齐浏览器 BFCache 前进/后退恢复（`pageshow`）时的会话重验、单实例轮询与日志流重建，并隔离旧连接延迟关闭回调。

### 当前版本边界说明

- 面向单角色、单 NapCat **正向 WebSocket** 连接运行；`private_allowlist` 与 `group_trigger` 仅控制角色是否回复，群聊唤醒词不等同于群消息接收隔离。
- WebUI 内置的 Studio 节点编辑器、Lab、Benchmark、插件管理与动态注入可视化编辑暂未在正式模式开放；长期记忆、独立情感/决策系统与全双工打断仍属后续方向。
- 语音、视频、JSON 卡片及未识别消息段仍以占位形式呈现；底层已具备 Native Tool Calling 基础，但角色主对话默认未授权业务工具。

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
