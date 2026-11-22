# Lunia

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![开发状态：早期开发](https://img.shields.io/badge/开发状态-早期开发-orange)
![QQ / NapCat](https://img.shields.io/badge/QQ-NapCat-12B7F5)
![Check：Ruff](https://img.shields.io/badge/Check-Ruff-D7FF64?logo=ruff&logoColor=black)

Lunia 是一个正在开发中的开源 AI 虚拟角色框架。

这是一个能够持续存在于数字环境中的角色。她可以参与日常聊天，关注身边发生的事情，也可以和大家一起玩游戏。

她不必等待别人发出明确的指令才开始行动。面对不同的事件，她可以自行决定是否回应、如何回应，以及接下来想做什么。

为此，Lunia 围绕实时事件流、行动路由、大语言模型调用与角色状态管理展开设计，并尝试将决策模型与大语言模型结合，让角色拥有更自然的互动节奏。

项目目前处于早期开发阶段：已经跑通 QQ（NapCat）入站事件流、按实例路由的出站行动、基于 OpenAI 兼容协议的最小模型调用层，以及一个单轮对话演示。`Actor`、记忆上下文、决策系统和唯一在场状态机还在规划中。

## 定位与长期目标

Lunia 面向持续的角色陪伴，希望逐步长出稳定的人格、连贯的上下文和可积累的经历。长期设计沿着这几个方向走：

- 核心逻辑独立于具体的机器人框架、聊天平台、模型和游戏，外部接入都保持可替换。
- 同一时间只处于一个主要在场状态或活动，避免同时参与彼此冲突的场景。
- 优先复用成熟库，保持模块小而清晰，不为还没用到的需求提前搭重架子。
- 逐步支持聊天、游戏和更多互动形式，同时保持角色状态与经历的连续性。

## 已经能做什么

- **QQ / NapCat 接入**：`NapCatAdapter` 负责 WebSocket 连接（Bearer 鉴权、断线重连、`echo` 请求匹配与超时清理），并通过 `NapCatAPI` 按 6 个功能分类封装了 108 个协议接口。
- **统一事件模型与事件流**：将 QQ 私聊、群聊消息、戳一戳和撤回转为不可变 `ChatEvent` dataclass（支持常见消息段和未知段保留），套上携带 `adapter_id` 的 `EventEnvelope`，经 `EventBus`、`EventDispatcher` 和 `AsyncConsumer` 投递给各路消费者。
- **出站行动路由**：`ActionRouter` 根据 `adapter_id` 找到来源实例的能力，由 `ActionExecutor` 执行发消息（`SendMessage`）和戳一戳（`Poke`）。
- **最小 LLM 调用层**：`LLMManager` 按 Provider 复用客户端、按别名路由模型，通过 `OpenAICompatibleClient` 调用 Chat Completions 接口。
- **单轮对话演示与运行时**：`Runtime` 串联了聊天日志输出、被戳回戳以及单轮 LLM 回复（`ChatDemo`，群聊含 `lunia` 或私聊来自 `TEST_QQ` 时触发），退出时会先停收新事件、排空队列，再关闭连接和客户端。
- **名称补全、格式化与联调工具**：内置用户名与群名内存缓存、按需补查 Resolver、终端可读文本格式化、彩色控制台日志与 `logs/lunia.log` 文件日志，以及 4 个手动联调脚本。

## 还在规划中的部分

- `Actor` 行为调度中心、决策模型，以及完整的 LLM Harness（多轮上下文、Run、工具循环与中断控制）。
- 通用 `Adapter` 契约与注册机制，以及按会话隔离的事件队列。
- 稳定人格、动态上下文、长期记忆和持续状态。
- 唯一在场状态机与互斥活动管理。
- 「谁是卧底」、UNO 等多人游戏界面与交互接口。
- 更多聊天平台、语音与视觉能力，以及面向 VPS 长期运行的部署方案。

## 环境要求与快速开始

项目使用 Python **3.13**（`>=3.13,<3.14`）和 `uv` 管理环境。运行依赖为 `websockets` 和 `openai`，开发依赖包含 Ruff 和 pytest，具体约束见 [pyproject.toml](pyproject.toml)。QQ 联调需要本机运行已登录并开启 WebSocket 服务的 NapCat。

在项目根目录的 PowerShell 中安装依赖并验证入口：

```powershell
uv sync --locked
uv run python --version
uv run lunia
```

`uv run lunia` 目前只会输出“Lunia工程已初始化。”并退出，不建立聊天连接。

要运行当前的 QQ + LLM 对话演示，先确认 NapCat 在 `ws://127.0.0.1:3799` 提供 WebSocket 服务，且消息上报格式设为消息段数组，然后在同一个终端里设置环境变量并启动运行时：

```powershell
$env:NAPCAT_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 NapCat Token" -AsSecureString)).Password
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "请输入 DeepSeek API Key" -AsSecureString)).Password
$env:TEST_QQ = Read-Host "请输入允许私聊测试的 QQ 号"
uv run python -m lunia.core.runtime
```

启动后会连接 QQ，输出聊天日志，并开启单轮回复和被戳回戳演示，按 `Ctrl+C` 停止。当前 `core/runtime.py` 里固定连接 `ws://127.0.0.1:3799` 并使用 DeepSeek 兼容端点；程序不会自动读取 `.env` 文件，环境变量需要在终端中显式设置。

默认 `uv run pytest` 只跑离线自动化测试，不会连接真实 QQ 或模型服务。更多运行、测试和联调方式见[开发指南](docs/development.md)。

## 项目结构

```text
.
├── .vscode/
│   ├── extensions.json
│   └── settings.json
├── docs/
│   ├── assets/
│   │   ├── architecture.excalidraw
│   │   └── architecture.svg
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
│       ├── llm/
│       │   ├── __init__.py
│       │   ├── config.py
│       │   ├── manager.py
│       │   ├── protocols/
│       │   │   └── openai.py
│       │   └── types.py
│       └── resolvers/
│           ├── __init__.py
│           ├── conversation.py
│           └── username.py
├── tests/
│   ├── __init__.py
│   ├── adapters/napcat/
│   ├── core/
│   │   ├── actions/
│   │   └── events/
│   ├── integration/
│   ├── llm/
│   ├── manual/
│   └── resolvers/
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

- [架构说明](docs/architecture.md)：模块职责、数据流、关键设计理由与远期规划。
- [事件说明](docs/events.md)：事件字段、`EventEnvelope`、消息段与投递语义。
- [开发指南](docs/development.md)：环境命令、配置行为、API 组织、测试与手动联调。
- [更新日志](CHANGELOG.md)：记录当前已完成的改动。

## 尾声

你看完了这篇README, 超过了全球99%的人

或者, 直接滑到底, 超过了全球50%的人
