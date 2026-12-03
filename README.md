# Lunia

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![开发状态：早期开发](https://img.shields.io/badge/开发状态-早期开发-orange)
![QQ / NapCat](https://img.shields.io/badge/QQ-NapCat-12B7F5)
![Check：Ruff](https://img.shields.io/badge/Check-Ruff-D7FF64?logo=ruff&logoColor=black)

Lunia 是一个正在开发中的开源 AI 虚拟角色框架。

这是一个能够持续存在于数字环境中的角色。她可以参与日常聊天，关注身边发生的事情，也可以和大家一起玩游戏。

她不必等待别人发出明确的指令才开始行动。面对不同的事件，她可以自行决定是否回应、如何回应，以及接下来想做什么。

为此，Lunia 围绕实时事件流、行动路由、大语言模型调用与角色状态管理展开设计，并尝试将决策模型与大语言模型结合，让角色拥有更自然的互动节奏。

项目目前处于早期开发阶段，已跑通 QQ（NapCat）入站事件流、按实例路由的出站行动、隔离会话的多轮对话（`Turn` / `Session`）、OpenAI 兼容协议的图片多模态输入、Native Tool Calling、Harness 工具循环与 Streaming 流式输出，并均已通过离线测试与真实 API 联调。

## 定位与长期目标

Lunia 面向持续的角色陪伴，希望逐步长出稳定的人格、连贯的上下文和可积累的经历。长期设计沿着这几个方向走：

- 核心逻辑独立于具体的机器人框架、聊天平台、模型和游戏，外部接入都保持可替换。
- 同一时间只处于一个主要在场状态或活动，避免同时参与彼此冲突的场景。
- 外部输入严格校验，内部可信模块遵循接口契约，避免重复校验、防御性复制与不必要的抽象，底层基础设施不硬编码上层业务模块。
- 优先复用成熟库，保持核心代码小而清晰，不为还没用到的需求提前搭重架子。
- 逐步支持聊天、游戏和更多互动形式，同时保持角色状态与经历的连续性。

## 已经能做什么

- **QQ / NapCat 接入**：`NapCatAdapter` 负责 WebSocket 连接（Bearer 鉴权、断线重连、`echo` 请求匹配与超时清理），解析 `message`、`message_sent`、戳一戳和撤回事件，并通过 `NapCatAPI` 按 6 个功能分类封装了 108 个协议接口。
- **统一事件模型与事件流**：将 QQ 私聊、群聊事件转为不可变 `ChatEvent` dataclass（支持常见消息段和未知段保留），套上携带 `adapter_id` 的 `EventEnvelope`，经 `EventBus`、`EventDispatcher` 和 `AsyncConsumer` 投递给各路消费者。
- **出站行动路由**：`ActionRouter` 根据 `adapter_id` 定位来源实例的 `AdapterProviders`，由 `ActionExecutor` 执行发消息（`SendMessage`）和戳一戳（`Poke`）。
- **Harness、会话与 Turn 管理**：`ConvService`、`HarnessEngine`、`SessionStore` 按 `(adapter_id, conversation_type, conversation_id)` 隔离进程内会话历史；同会话通过 `asyncio.Lock` 串行保护，跨会话支持并发；动态注入 `system_prompt`，以完整 `Turn` 为单位原子提交并按 `max_turns` 整轮裁剪，异常或取消时不污染已有历史。
- **Native Tool Calling 与工具循环**：`ToolRegistry` 在注册入口做 Draft 2020-12 Schema 校验并深拷贝隔离，`ToolExecutor` 负责授权白名单、有限数值 JSON 解析、参数 Schema 校验、超时保护与脱敏错误回填；`HarnessEngine` 按模型发出顺序执行工具、回填结果并累计全轮 `Usage`（最多 `max_steps=8` 步），已通过真实 API 联调。QQ 普通文本对话默认传入空工具集合。
- **统一模型数据层、多模态与 Streaming 流式输出**：`llm/models.py` 定义统一的 `ContentPart`（`TextPart` / `ImagePart` / `FilePart`）、`Message`、`LLMRequest`、`LLMResponse` 与 `StreamEvent`（`TextDelta` / `ToolCallDelta` / `StreamEnd`）；`LLMManager` 按 Provider 复用客户端、按别名路由模型，对外提供 `complete()` 与 `stream()` 双接口；`OpenAICompatibleClient` 支持 `user` 图片输入（`URLSource` 直传，`FileSource` / `BytesSource` 按需读取并 Base64 编码）、Native Tool Calling 与 SSE 流式响应；流式增量由 `StreamAggregator` 聚合为完整 `LLMResponse` 并经 `StreamHandler` 实时回调，与 `complete()` 共享同一套工具循环，并通过 `aclosing` / `async with stream` 保证取消或出错时立即释放连接。均已通过真实 API 联调。
- **多模态资源系统（`ResourceStore`）**：支持 `URLSource`、`FileSource`、`BytesSource` 轻量登记并生成 `res_*` 引用，提供按需读取、单资源体积/条目数/内存配额/并发读取限制、流式 URL 下载保护（禁重定向与双层超时）和幂等关闭。
- **运行时、调试日志与联调工具**：`Runtime` 串联日志输出、被戳回戳及基于 `ConvService` 的多轮文本对话演示（`ChatDemo`，群聊含 `lunia` 或私聊来自 `TEST_QQ` 时触发），退出时经 `AsyncExitStack` 按依赖逆序排空并依次关闭连接、模型客户端与资源管理器。内置彩色控制台日志、`logs/lunia.log` 文件日志（`LUNIA_FILE_LOG=0` 可关闭）、基于 `get_opt_in_debug_logger` 的 `LUNIA_DEBUG=1` 按需调试日志（自动截断长 Base64），以及 8 个手动联调脚本（含终端多轮、视觉读图、工具循环与流式对话）。

## 尚未实现与规划中的部分

- **外部主动取消与实时打断入口**：当前已支持异步任务取消沿调用链传播并关闭流连接，但尚未提供面向外部的主动取消控制句柄、实时补话打断与运行仲裁机制。
- **NapCat 多模态接入**：当前 NapCat 解析器仅在 `ImageSegment` 中保留 `file` / `url` 字段，尚未自动登记到 `ResourceStore`，`ChatDemo` 也只提取 `TextSegment`。
- **文件输入**：`FilePart` 已预留类型，OpenAI 兼容协议目前仅支持文本和图片输入。
- **持久化、缓存与资源生命周期治理**：`Session` 持久化、`Resource` 持久化与生命周期回收（Turn 裁剪不会自动 `remove()` 资源，且无 SSRF / 本地路径白名单）、`Resolver` 缓存的淘汰/TTL 与持久化均尚未实现。
- **角色核心与高级框架能力**：`Actor` 行为调度中心、决策模型、唯一在场状态机、持久化 `History` / 经历时间线、长期 `Memory` 以及 `XMLite` 等均尚未实现。
- **平台扩展与游戏**：通用 `Adapter` 契约与多平台接入、按会话隔离的事件队列，以及「谁是卧底」、UNO 等多人游戏交互。

## 架构概览

![Lunia 当前整体架构图](docs/assets/architecture.svg)

更多模块职责、工程原则、LLM 与 Harness 内部架构（工具循环、Turn/Session、Streaming）、ResourceStore 与多模态数据流及当前技术债见[架构说明](docs/architecture.md)。

## 环境要求与快速开始

项目使用 Python **3.13**（`>=3.13,<3.14`）和 `uv` 管理环境。运行依赖为 `httpx`、`jsonschema`、`openai` 和 `websockets`，开发依赖包含 `pytest` 和 `ruff`，具体约束见 [pyproject.toml](pyproject.toml)。QQ 联调需要本机运行已登录并开启 WebSocket 服务的 NapCat。

在项目根目录的 PowerShell 中安装依赖并验证入口：

```powershell
uv sync --locked
uv run python --version
uv run lunia
```

`uv run lunia` 目前只会输出“Lunia工程已初始化。”并退出，不建立聊天连接。

要运行当前的 QQ + Harness 多轮文本对话演示，先确认 NapCat 在 `ws://127.0.0.1:3799` 提供 WebSocket 服务，且消息上报格式设为消息段数组，然后在同一个终端里设置环境变量并启动运行时：

```powershell
$env:NAPCAT_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 NapCat Token" -AsSecureString)).Password
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 DeepSeek API Key" -AsSecureString)).Password
$env:TEST_QQ = Read-Host "请输入允许私聊测试的 QQ 号"
uv run python -m lunia.core.runtime
```

启动后会连接 QQ，输出聊天日志，并开启基于 `ConvService` 的多轮文本回复与被戳回戳演示，按 `Ctrl+C` 停止。如需查看完整 LLM 请求与响应日志，可在运行前设置 `$env:LUNIA_DEBUG = "1"`；如需关闭 `logs/lunia.log` 写入，可设置 `$env:LUNIA_FILE_LOG = "0"`。当前 `core/runtime.py` 固定连接 `ws://127.0.0.1:3799` 并使用 DeepSeek 兼容端点；程序不会自动读取 `.env` 文件，环境变量需要在终端中显式设置（`.env.example` 仅记录日志开关说明，VS Code 集成终端会按工作区配置加载 `.env`）。

无需连接 QQ 即可运行终端多轮文本联调（`uv run python -m tests.manual.harness_chat`）、视觉模型读图联调（`uv run python -m tests.manual.vision_chat`）、工具循环联调（`uv run --with tzdata python -m tests.manual.tool_chat`）或流式多轮工具联调（`uv run --with tzdata python -m tests.manual.stream_chat`）。`uv run pytest` 默认只运行离线自动化测试。运行配置见[开发指南](docs/development.md)。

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
│   ├── adapters/napcat/
│   ├── core/
│   │   ├── actions/
│   │   └── events/
│   ├── harness/
│   ├── integration/
│   ├── llm/
│   ├── manual/
│   ├── resolvers/
│   ├── resources/
│   └── tools/
├── .editorconfig
├── .env.example
├── .gitattributes
├── .gitignore
├── .python-version
├── CHANGELOG.md
├── pyproject.toml
├── README.md
└── uv.lock
```

## 相关文档

- [架构说明](docs/architecture.md)：整体架构、Harness 与 LLM 层设计、ResourceStore 与多模态数据流、当前边界与技术债。
- [事件说明](docs/events.md)：事件字段、`EventEnvelope`、消息段与投递语义。
- [开发指南](docs/development.md)：环境命令、配置与日志开关、API 组织、离线测试与手动联调。
- [更新日志](CHANGELOG.md)：记录当前已完成的改动。

## 尾声

你看完了这篇README, 超过了全球99%的人

或者, 直接滑到底, 超过了全球50%的人
