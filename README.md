# Lunia

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![开发状态：早期开发](https://img.shields.io/badge/开发状态-早期开发-orange)
![QQ / NapCat](https://img.shields.io/badge/QQ-NapCat-12B7F5)
![Check：Ruff](https://img.shields.io/badge/Check-Ruff-D7FF64?logo=ruff&logoColor=black)

Lunia 是一个正在开发中的开源 AI 虚拟角色框架。

这是一个能够持续存在于数字环境中的角色。她可以参与日常聊天，关注身边发生的事情，也可以和大家一起玩游戏。

她不必等待别人发出明确的指令才开始行动。面对不同的事件，她可以自行决定是否回应、如何回应，以及接下来想做什么。

为此，Lunia 围绕实时事件流、角色主体（`Actor`）、行动路由、大语言模型调用与角色状态管理展开设计，并逐步向自主注意力、独立感知历史与持续陪伴演进。

项目目前处于早期开发阶段（R2 阶段归档），已跑通最小 YAML 配置驱动、QQ（NapCat）入站事件流与自身回流、共享事件感知补全与 TTL/LRU 缓存、纯字符串角色/观测双呈现层、最小 `Actor`（接管聊天响应与最小 `Identity`/`Presence`/`Activity`/`Focus` 状态）、`PromptInjection(system)` 边界、隔离会话的多轮对话（`Turn` / `Session`）、OpenAI 兼容协议的图片多模态输入、Native Tool Calling、Harness 工具循环、Streaming 流式输出及模型级默认生成参数透传。

## 定位与长期目标

Lunia 面向持续的角色陪伴，希望逐步长出稳定的人格、连贯的上下文和可积累的经历。长期设计沿着这几个方向走：

- `Actor` 是角色主体，独立于具体的机器人框架、聊天平台、LLM Session 与单次 Agent Loop，外部接入都保持可替换。
- 工程并发（邮箱与会话锁）与角色行为调度分离；未来按单会话 → 同平台多会话 → 跨平台逐步演进。
- 同一时间只处于一个主要在场状态或活动，避免同时参与彼此冲突的场景。
- 外部输入严格校验，内部可信模块遵循接口契约，避免重复校验、防御性复制与不必要的抽象，底层基础设施不硬编码上层业务模块。
- 优先复用成熟库，保持核心代码小而清晰，不为还没用到的需求提前搭重架子。

## 已经能做什么

- **最小 YAML 运行配置与默认生成参数透传**：`config.py` 启动加载并校验 `config.yaml`（多 Provider、多模型别名、`harness.max_turns` 与 `actor` 配置，密钥仅通过环境变量名间接加载且不进入 `repr`）；`ModelConfig` 支持 `temperature`、`max_tokens`、`reasoning_effort` 默认参数，`LLMRequest` 显式参数优先，协议层以 `omit` 通用透传。
- **最小 `Actor` 接管运行时聊天**：`actor/` 实现 `Actor`、`ActorIdentity`、`ActorState`（`Presence` / `Activity` / `Focus`），正式替换 `Runtime` 中的 `ChatDemo`。订阅全量聊天事件、识别自身行为、持有 `system_prompt` 并通过 `PromptInjection(system)` 委托 `ConvService` 生成回复、经 `ActionRouter` 发回来源实例；`Focus` 在多轮回复间保持与切换，不与单次 LLM 请求生命周期绑定。
- **共享感知补全与纯字符串双呈现层**：`resolvers/event.py` 提供共享 `resolve_event()`（由 `Actor` 与 `log_chat_event` 共用），结合 `UserProvider` / `ConversationProvider` 与带 TTL/LRU 淘汰的内存缓存返回补全后的事件副本，保持原始事件不可变；`formatters/actor.py` 与 `formatters/ui.py` 严格保持纯字符串无 I/O，统一输出平台名称与角色视角（`你` / `自己`）。
- **QQ / NapCat 接入与统一事件流**：`NapCatAdapter` 负责 WebSocket 连接（Bearer 鉴权、断线重连、`echo` 请求匹配），解析 `message`、`message_sent`、戳一戳和撤回事件，在发送成功后通过 `_on_message_sent` 回流自身消息事件，并通过 `NapCatAPI` 按 6 个分类封装了 108 个协议接口。事件以不可变 `EventEnvelope` 经 `EventBus`、`EventDispatcher` 和 `AsyncConsumer` 投递。
- **出站行动路由**：`ActionRouter` 根据 `adapter_id` 定位来源实例的 `AdapterProviders`，由 `ActionExecutor` 执行发消息（`SendMessage`）和戳一戳（`Poke`）。
- **Harness、会话与 `Turn` 管理**：`ConvService`、`HarnessEngine`、`SessionStore` 按 `SessionKey` 隔离进程内会话历史与 `asyncio.Lock`（同会话串行、跨会话并发）；动态组装 `PromptInjection(position="system")`（不存入历史），以完整 `Turn` 为单位原子提交并按 `max_turns` 整轮裁剪，异常或取消时不污染已有历史。
- **Native Tool Calling、多模态图片与 Streaming 流式输出**：`ToolRegistry`（Draft 2020-12 校验与深拷贝隔离）、`ToolExecutor`（授权白名单、有限数值 JSON 解析、超时保护与脱敏回填）、`HarnessEngine`（`complete` / `stream` 双路径共享最多 `max_steps=8` 步工具循环与 `Usage` 累计）、`StreamAggregator`、`OpenAICompatibleClient`（支持 `user` 图片输入与 SSE 关流释放）以及 `ResourceStore`（`res_*` 轻量登记、按需读取与配额保护）均已通过离线测试与真实 API 联调。
- **运行时、调试日志与联调工具**：`Runtime` 串联 `Actor`、聊天观测日志与被戳回戳演示，退出时经 `AsyncExitStack` 按 9 步依赖逆序排空并释放资源。内置彩色控制台日志、`logs/lunia.log` 文件日志（`LUNIA_FILE_LOG=0` 可关闭）、`LUNIA_DEBUG=1` 按需调试日志（自动截断长 Base64），以及 8 个手动联调脚本。

## 尚未实现与规划中的部分

- **独立角色 `History` 与事件持久化**：当前未触发模型调用的事件（被过滤消息、自身回流、戳一戳、撤回）只记录 `DEBUG` 日志，尚未进入独立角色历史；`ActorState`、`SessionStore`、`ResourceStore` 与名称缓存也均无持久化。
- **深度提示词注入与角色消息兼容**：`PromptInjection.position` 目前仅实现 `"system"`，整数深度注入语义与 Studio 兼容、`assistant` 等角色注入及跨 Provider 兼容性仍待研究与实现。
- **多模态按需观察与引用展开**：`Actor` 聊天主链路当前只发送纯字符串感知文本（图片为 `[图片]`、引用为未展开占位）；多模态按需观察与结果复用/重理解、引用消息有限递归展开及 `FilePart` 协议均尚未实现。
- **时间感知与完整角色注意力/行为调度**：基于互动间隔的时间感知、完整 `Focus` 聚焦/扩散/收回与多会话/跨平台调度、外部主动取消与实时打断入口、以及 `reply_to_poke` 并入 `Actor` 均尚未实现。
- **研究候选与长期扩展**：`Concerns` 长短期生命周期、`Decision` 决策模块、长期人格化 `Memory`、`XMLite`、`Capability` 授权机制、资源 SSRF/路径白名单与生命周期回收，以及多平台接入和「谁是卧底」/ UNO 游戏互动。

## 架构概览

![Lunia 当前整体运行时架构图](docs/assets/architecture.svg)

更多模块职责、Actor 感知与行为闭环、Resolver/Formatter/Actor 分离、Actor/Harness/LLM 职责边界、已确认架构决策、R2 至后续路线图及开放问题见[架构说明](docs/architecture.md)。

## 环境要求与快速开始

项目使用 Python **3.13**（`>=3.13,<3.14`）和 `uv` 管理环境。运行依赖包含 `httpx`、`jsonschema`、`openai`、`PyYAML` 和 `websockets`，开发依赖包含 `pytest`、`ruff` 与 `types-pyyaml`，具体约束见 [pyproject.toml](pyproject.toml)。QQ 联调需要本机运行已登录并开启 WebSocket 服务的 NapCat。

在项目根目录的 PowerShell 中安装依赖并验证入口：

```powershell
uv sync --locked
uv run python --version
uv run lunia
```

`uv run lunia` 目前只会输出“Lunia工程已初始化。”并退出，不建立聊天连接。

要运行 QQ + Actor + Harness 运行时，在项目根目录将 [config.example.yaml](config.example.yaml) 复制为 `config.yaml`（已有文件直接编辑）。在 `actor.response.private_allowlist` 中填入允许私聊回复的 QQ 号（每个 QQ 号都用引号括起），将 `napcat.url` 改为实际的 WebSocket 地址，并将 NapCat 的消息上报格式设为消息段数组。在 PowerShell 中设置配置指定的密钥环境变量并启动（以下命令使用示例中的变量名）：

```powershell
$env:NAPCAT_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 NapCat Token" -AsSecureString)).Password
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 DeepSeek API Key" -AsSecureString)).Password
uv run python -m lunia.core.runtime
```

启动后会连接 QQ，输出聊天日志，并由 `Actor` 接管多轮聊天回复（同时保留被戳回戳演示）。按 `Ctrl+C` 停止。可通过 `$env:LUNIA_DEBUG = "1"` 查看 LLM 调试日志，或通过 `$env:LUNIA_FILE_LOG = "0"` 关闭文件日志。程序从进程环境读取变量，VS Code 集成终端可按工作区配置加载 `.env`。

无需连接 QQ 即可运行终端多轮文本联调（`uv run python -m tests.manual.harness_chat`）、视觉模型读图联调（`uv run python -m tests.manual.vision_chat`）、工具循环联调（`uv run --with tzdata python -m tests.manual.tool_chat`）或流式多轮工具联调（`uv run --with tzdata python -m tests.manual.stream_chat`）。`uv run pytest` 默认只运行离线自动化测试。详细配置与测试清单见[开发指南](docs/development.md)。

## 项目结构

```text
.
├── .vscode/
│   ├── extensions.json
│   └── settings.json
├── docs/
│   ├── assets/
│   │   ├── architecture.excalidraw
│   │   ├── architecture.svg
│   │   ├── llm-harness-architecture.excalidraw
│   │   ├── llm-harness-architecture.svg
│   │   ├── resource-multimodal-flow.excalidraw
│   │   └── resource-multimodal-flow.svg
│   ├── architecture.md
│   ├── development.md
│   └── events.md
├── src/
│   └── lunia/
│       ├── __init__.py
│       ├── __main__.py
│       ├── config.py
│       ├── actor/
│       │   ├── __init__.py
│       │   ├── actor.py
│       │   └── state.py
│       ├── adapters/
│       │   └── napcat/
│       │       ├── __init__.py
│       │       ├── adapter.py
│       │       ├── api/
│       │       │   ├── __init__.py
│       │       │   ├── extensions.py
│       │       │   ├── file.py
│       │       │   ├── group.py
│       │       │   ├── message.py
│       │       │   ├── system.py
│       │       │   └── user.py
│       │       ├── client.py
│       │       ├── parser.py
│       │       └── provider.py
│       ├── core/
│       │   ├── __init__.py
│       │   ├── actions/
│       │   │   ├── __init__.py
│       │   │   ├── errors.py
│       │   │   ├── executor.py
│       │   │   ├── models.py
│       │   │   └── router.py
│       │   ├── cache.py
│       │   ├── events/
│       │   │   ├── __init__.py
│       │   │   ├── bus.py
│       │   │   ├── consumer.py
│       │   │   ├── dispatcher.py
│       │   │   └── models.py
│       │   ├── logging.py
│       │   ├── providers.py
│       │   └── runtime.py
│       ├── demo/
│       │   ├── __init__.py
│       │   ├── chat.py
│       │   └── chat_events.py
│       ├── formatters/
│       │   ├── __init__.py
│       │   ├── actor.py
│       │   └── ui.py
│       ├── harness/
│       │   ├── __init__.py
│       │   ├── conversation.py
│       │   ├── engine.py
│       │   ├── models.py
│       │   └── session.py
│       ├── llm/
│       │   ├── __init__.py
│       │   ├── aggregator.py
│       │   ├── config.py
│       │   ├── manager.py
│       │   ├── models.py
│       │   └── protocols/
│       │       └── openai.py
│       ├── resolvers/
│       │   ├── __init__.py
│       │   ├── conversation.py
│       │   ├── event.py
│       │   └── username.py
│       ├── resources/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   └── store.py
│       └── tools/
│           ├── __init__.py
│           ├── executor.py
│           ├── models.py
│           └── registry.py
├── tests/
│   ├── __init__.py
│   ├── actor/
│   ├── adapters/napcat/
│   ├── core/
│   │   ├── actions/
│   │   └── events/
│   ├── demo/
│   ├── formatters/
│   ├── harness/
│   ├── integration/
│   ├── llm/
│   ├── manual/
│   ├── resolvers/
│   ├── resources/
│   ├── tools/
│   └── test_config.py
├── .editorconfig
├── .env.example
├── .gitattributes
├── .gitignore
├── .python-version
├── CHANGELOG.md
├── config.example.yaml
├── pyproject.toml
├── README.md
└── uv.lock
```

## 相关文档

- [架构说明](docs/architecture.md)：整体运行时架构、Actor 感知与行为闭环、Resolver/Formatter/Actor 关系、Actor/Harness/LLM 职责边界、已确认架构决策、R2 演进路线与开放研究问题。
- [事件说明](docs/events.md)：事件字段、`EventEnvelope`、消息段、共享补全、纯字符串双视图格式与投递语义。
- [开发指南](docs/development.md)：环境命令、最小 YAML 配置、调试日志开关、API 组织、离线测试与手动联调。
- [更新日志](CHANGELOG.md)：记录当前已完成的改动。

## 尾声

你看完了这篇README, 超过了全球99%的人

或者, 直接滑到底, 超过了全球50%的人
