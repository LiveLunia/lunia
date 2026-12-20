<div align="center">

# Lunia

<p>
  <img src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white" alt="Python 3.14">
  <img src="https://img.shields.io/badge/Version-v0.1.0%20Preview-D97706" alt="Version v0.1.0 Preview">
  <img src="https://img.shields.io/badge/QQ-NapCat-12B7F5" alt="QQ / NapCat">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-2EA043" alt="License Apache-2.0"></a>
</p>

<p><strong>Lunia 是一个面向持续感知、实时交互与自主行为的虚拟角色运行框架。</strong></p>

<p>
  <a href="#lunia-是什么">Lunia 是什么</a> ·
  <a href="#已经能做什么">已经能做什么</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#了解更多">了解更多</a> ·
  <a href="#未来">未来</a>
</p>

</div>

## Lunia 是什么

Lunia 希望让虚拟角色以连贯的身份留在日常里。长期来看，它面向能够跨越平台、设备与数字环境的角色，让角色持续感知身边发生的事情，形成自己的理解，再按自己的方式作出回应与行动。

你可以把现在的 Lunia 想象成一位待在 QQ 里的角色。平时大家在群里聊天，TA 会安静地听着，记下这段共同的经历；有人发来一张图片、引用了一段旧消息，或转来一串合并转发记录，TA 会在需要时看清画面、翻出上下文；轮到 TA 搭话时，TA 会带着此前看过的画面与聊过的话题，按自然的停顿分几条把话说完，偶尔也戳你一下，或者撤回自己刚发错的话。

在当前的 `v0.1.0 Preview` 版本中，Lunia 以 QQ（通过 NapCat 接入）作为第一个实际交互环境，提供单角色、本地运行的感知与对话体验。更长久的记忆、多平台交互与更主动的行为方式仍在持续探索中。

<details>
<summary>为什么叫 Lunia？</summary>

**L**ifelike **U**nified **N**etwork for **I**nteractive **A**gents.

好吧，这是取完名字之后才想出来的。

</details>

## 已经能做什么

- **持续感知与增量上下文**：角色持续接收消息、戳一戳和撤回，自动补全群名与成员昵称，并按会话增量整理近期对话；生成回复期间到达的新消息也会继续记录，重启后仍能接上之前的脉络。
- **角色人格与提示词配置**：在 `config.yaml` 中自由配置角色名称、人设提示词、感知说明与可选的请求级注入，支持多个 OpenAI 兼容模型服务、模型别名及默认生成参数。
- **图片理解、第一人称感知与重新观察**：搭配具备视觉能力的模型时，角色可以查看对话中的图片并以第一人称记下印象，留给后续轮次复用；需要看清细节或语境变化时，还可按需重新观察原图。
- **引用消息、嵌套引用与合并转发**：在预算内自动展开多层嵌套引用，必要时按需翻看原消息；支持按需展开多层合并转发及其中的图片，同时把转发人物与当前聊天区分开，并对撤回消息按参与情况隐藏或标注。
- **结构化角色行为与流式执行**：模型采用流式输出，角色生成的每条动作解析完成后立即顺序执行，支持连续发言、群聊 `@` 指定成员、引用回复、戳一戳他人或自己，以及撤回本次运行中自己发出的消息。
- **自然回复节奏**：连续发送多条消息时，结合字数、基础停顿与随机波动模拟打字间隔，可按角色习惯在配置中调整快慢。
- **本地经历与资源持久化**：角色感知到的聊天经历、图片印象和媒体资源按角色 ID 独立保存在本地 `data/actors/<actor.id>/` 目录中，完全在本地掌控。

当前预览版面向单角色与单 NapCat 连接运行。`private_allowlist` 与 `group_trigger` 仅约束角色何时回复；默认情况下，连接后收到的聊天、戳一戳和撤回事件都会进入感知并记录在本地历史库中。图片理解依赖所选模型本身的视觉能力，语音、视频与部分卡片消息目前以占位形式呈现。

## 快速开始

以下步骤以 Windows PowerShell 为例，帮助你完成首次配置与启动。

### 环境准备

- **Python 3.14**：项目要求 `>=3.14, <3.15`（本机未安装时也可由 `uv` 自动获取）
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**：用于安装锁定依赖与运行项目
- **Git**：用于克隆仓库（也可从 GitHub Releases 下载源码压缩包）
- **NapCat**：已登录 QQ 并开启 **正向 WebSocket 服务端** 的 NapCat 实例
- **模型服务**：兼容 OpenAI Chat Completions 接口的 API 服务与密钥（如需图片理解，请选用支持视觉输入的模型）

### 安装配置

**1. 获取项目并安装依赖**

```powershell
git clone https://github.com/LiveLunia/lunia.git
cd lunia
uv sync --locked
```

也可以从 [Releases](https://github.com/LiveLunia/lunia/releases) 下载 `v0.1.0` 源码压缩包，解压进入目录后执行 `uv sync --locked`。

**2. 创建配置文件**

从模板复制项目根目录下的 `config.yaml`：

```powershell
Copy-Item config.example.yaml config.yaml
```

打开 `config.yaml`，核对首次启动所需的几项关键配置：

- `napcat.url`：改为你的 NapCat 正向 WebSocket 服务端地址（模板默认为 `ws://127.0.0.1:13799`）。
- `llm.providers` 与 `llm.models`：按实际模型服务填写 `base_url`、`api_key_env` 和 `model_id`（模板中的 `deepseek-flash` 为示例占位，请替换为实际可用的模型 ID）。
- `actor.response.private_allowlist`：将 `"YOUR_QQ_ID"` 替换为允许私聊回复的 QQ 号（保留引号，留空 `[]` 则不主动回复私聊）；`group_trigger` 为群聊触发词。注意这两项只控制是否回复，不影响默认本地感知记录。
- `actor.id`、`actor.name` 与 `actor.system_prompt`：设置角色目录标识、名称和人设提示词（也可先沿用示例完成首次验证）。

**3. 配置 NapCat 连接**

在 NapCat 中启用一个 **正向 WebSocket 服务端**，确认以下三项：

- 监听地址与端口和 `config.yaml` 中的 `napcat.url` 一致；
- 设置一个非空 **Token**（无空格的可打印 ASCII 字符）；
- 消息上报格式保持 **Array（消息段数组）**。

**4. 设置必要环境变量**

Lunia 启动时不会自动读取 `.env` 文件，请在准备启动的 PowerShell 会话中设置密钥环境变量：

```powershell
$env:NAPCAT_TOKEN = "your-napcat-token"
$env:DEEPSEEK_API_KEY = "your-api-key"
```

如果修改了 `config.yaml` 中的 `token_env` 或 `api_key_env`，将上方变量名对应替换即可。完整配置项与调试日志说明见 [安装、配置与调试日志](docs/configuration.md) 和 [.env.example](.env.example)。

### 启动

在已设置环境变量的同一 PowerShell 终端中运行：

```powershell
uv run lunia
```

也可通过模块入口 `uv run python -m lunia` 启动。启动后 Lunia 会自动连接 NapCat，默认将工程日志写入 `logs/lunia.log`，并在 `data/actors/<actor.id>/` 下持久化角色经历与媒体资源。连接成功后，用白名单内的 QQ 发送私聊消息，或在群聊中发送包含 `group_trigger` 的消息，即可与角色互动。

**停止运行**

- **正常停止**：在终端按一次 `Ctrl+C`。Lunia 会停止接收新事件，排空正在生成和已登记的回复（最长等待 60 秒）后依次清理资源并退出。
- **强制停止**：在停止排空期间再按一次 `Ctrl+C`。Lunia 会跳过排空、立即中断未完成的生成与等待并尽快退出（若底层连接清理阻塞，独立命令行会在 3 秒后强制结束进程）。已发往平台的请求无法自动撤回，强制停止时未确认的发送结果可能未知。

## 了解更多

### 文档导航

| 文档 | 说明 |
| --- | --- |
| [架构说明](docs/architecture.md) | 整体运行时架构、持续感知与执行并发边界、数据生命周期与三张正式架构图 |
| [安装、配置与调试日志](docs/configuration.md) | `config.yaml` 完整字段、NapCat 连接要求、环境变量、两阶段停机与日志通道 |
| [感知、资源与 XMLite 协议](docs/perception-and-xmlite.md) | XMLite 行为标签、图片感知与重看、嵌套引用、合并转发、撤回可见性与本地持久化 |
| [事件说明](docs/events.md) | 内部事件结构、`EventEnvelope`、消息段解析、队列投递轨迹与共享感知补全 |
| [开发指南](docs/development.md) | 工程约定、NapCat API 组织、离线自动化测试与手动联调脚本 |
| [更新日志](CHANGELOG.md) | `v0.1.0 Preview` 发布内容及阶段性变更记录 |

### 项目树

```text
lunia/
├── docs/                   架构、配置、协议、事件与开发文档
├── src/lunia/              核心源码
│   ├── actor/              角色主体、感知与响应循环、上下文、读图、引用、转发与回复节奏
│   ├── adapters/napcat/    NapCat WebSocket 连接、事件解析与 QQ 平台适配
│   ├── core/               运行时装配、事件总线、SQLite 历史存储、行动路由与平台契约
│   ├── formatters/         角色感知视角与终端展示的纯字符串格式化
│   ├── harness/            会话隔离、提示词注入与模型执行循环
│   ├── llm/                多模型别名管理、OpenAI 兼容协议与流式聚合
│   ├── resolvers/          用户昵称与群聊名称的按需补全
│   ├── resources/          图片等媒体资源的本地持久化与按需读取
│   ├── tools/              原生工具注册、参数校验与执行基础
│   ├── cli.py              命令行入口与两阶段 Ctrl+C 停止处理
│   ├── config.py           YAML 运行配置加载与严格校验
│   ├── logging.py          感知正文、工程日志与可选调试日志路由
│   └── xmlite.py           流式角色行为标签解析器
├── tests/                  离线自动化测试与手动联调脚本
├── config.example.yaml     运行配置模板
├── .env.example            环境变量模板
└── pyproject.toml          项目元数据与依赖声明
```

### 架构图

![Lunia 整体架构](docs/assets/architecture/overview.svg)

更详细的运行时并发边界与数据生命周期见 [架构说明](docs/architecture.md)（包含[持续感知与行为执行](docs/assets/architecture/interaction.svg)及 [History、Context 与 Resources](docs/assets/architecture/perception.svg) 专题图，并附可编辑的 `.excalidraw` 源文件）。

## 未来

Lunia 的长期愿景，是让虚拟角色能够跨越平台、设备与数字环境，持续感知身边发生的事情，独立思考，并以自己的方式行动。接下来会围绕几个方向继续演进：

- **更完整的多模态感知**：在现有图片感知基础上，逐步扩展对语音、视频及更多平台内容形态的理解与表达。
- **长期记忆与情感系统**：在本地聊天经历之外建立可沉淀、可检索的长期记忆与情境化的情绪变化，让角色在更长的时间里保持连贯。
- **实时决策、主动行为与全双工交互**：探索更细粒度的注意力调度、流式生成中的插话打断与撤回仲裁，以及结合上下文和时间流逝的主动互动。
- **WebUI 与 Lunia Studio**：提供可视化的状态管理界面，以及面向创作者的角色设定、工作流编排与本地调试工具。
- **多平台与跨设备交互**：从 QQ 逐步延伸到更多社交平台、游戏环境与跨设备入口，让同一个角色在不同场景下保持连续的身份与经历。
- **插件及扩展生态**：完善角色能力授权边界与本地扩展机制，方便创作者和社区按需接入新的工具与环境。

## License

Lunia is licensed under the [Apache License 2.0](LICENSE).

## 尾声

你看完了这篇README, 超过了全球99%的人

或者, 直接滑到底, 超过了全球50%的人
