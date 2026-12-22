<div align="center">

# Lunia

<p>
  <img src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white" alt="Python 3.14">
  <img src="https://img.shields.io/badge/Version-v0.2.1-7B67D4" alt="Version v0.2.1">
  <a href="https://pypi.org/project/lunia/"><img src="https://img.shields.io/badge/PyPI-lunia-3775A9?logo=pypi&logoColor=white" alt="PyPI lunia"></a>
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

在 `v0.2.1` 中，Lunia 以 QQ（通过 NapCat 接入）作为首个实际交互环境，提供内置本地 **WebUI 管理工作台**、独立隔离的角色运行子进程、统一的 `Lunia Home` 数据目录以及开箱即用的 **Windows 便携版（Portable）**；配置服务商与连接过滤、编辑提示词、设置上下文预算与独立时区、启停角色及查看跨重启保留的运行日志和轮次都可以在浏览器里完成。更长久的记忆、多平台交互与更主动的行为方式仍在持续探索中。

<details>
<summary>为什么叫 Lunia？</summary>

**L**ifelike **U**nified **N**etwork for **I**nteractive **A**gents.

好吧，这是取完名字之后才想出来的。

</details>

### WebUI 预览

`lunia` 默认启动本机管理服务并在浏览器打开内置 WebUI（`http://127.0.0.1:8765`），安装 Python 包即可直接使用，无需额外安装 Node.js。以下为独立演示环境与虚构角色下的界面示例：

![WebUI 提示词编辑与上下文预览](docs/assets/webui/prompts-and-context.png)

![WebUI 实时运行日志与轮次检查器](docs/assets/webui/runtime-logs-and-trace.png)

## 已经能做什么

- **原生本地 WebUI 与登录保护**：随 Python 安装包与 Windows 便携版内置离线可用前端，默认仅监听本机回环地址；首次启动在终端一次性生成随机管理密码，支持单管理员登录、持久会话、密码重置与独立的管理面板显示时区。
- **独立角色子进程与生命周期控制**：常驻管理服务托管单角色运行子进程，支持在 WebUI 中启动、优雅停止、强制终止与重启；配置错误或角色异常退出不会拖垮管理面板。也保留 `lunia run` 纯命令行运行方式。
- **平台过滤、角色策略与本地密钥管理**：在界面中管理多个 OpenAI 兼容模型服务商、模型别名（含可选上下文窗口）、生成参数、NapCat 账号绑定与群/私聊收取范围，以及角色级屏蔽/旁听/互动和消息忽略规则；支持目标绑定的受限本地密钥保存、脱敏显示与连通性测试，同时兼容进程环境变量来源。
- **四份 Markdown 提示词、模板恢复与上下文预览**：支持分文件编辑 `system.md`、`personality.md`、`perception.md` 与 `xmlite.md`、导入本地 Markdown 草稿、对比并确认恢复官方默认模板及实时预览（带本地估算标识），兼容 `v0.1.0` 的 `config.yaml` 内联提示词。
- **跨重启日志流与诚实轮次检查器**：管理服务在内存中按运行实例保留近期日志与请求记录（支持断线游标补发与缺口提示，自动脱敏凭据），按轮次检查耗时、状态与区分来源的 Token 用量（服务商实报 / 已知小计 / 本地估算 / 未知；开启详细日志后可查看请求上下文与模型输出）。
- **按预算裁剪的持续感知与多模态上下文**：持续记录准入的消息、戳一戳与撤回，限时补全群名与昵称，按配置时区与请求 Token 水位批量裁剪完整旧轮；支持视觉模型第一人称看图沉淀印象与按需重看、多层嵌套引用补读、合并转发展开与撤回可见性控制。
- **流式 XMLite 角色行为、自然节奏与行动账本**：模型流式输出闭合即顺次执行连续发言、群聊 `@`、引用回复、戳一戳及本次运行内自身撤回，并可按字数与抖动模拟自然打字间隔；同库记录未决行动与关键事件缺口，跨重启核销同域回执而不自动重发。
- **统一本地持久化与身份隔离**：配置、提示词、本地密钥、管理会话、固定角色身份以及按角色与来源作用域隔离的经历库（SQLite WAL）与媒体资源统一保存在 `Lunia Home`（Python 安装模式默认 `~/.lunia`，Windows 便携版默认程序同级 `workspace/`），完全由本地掌控。

**当前边界与未验证范围**：`v0.2.1` 面向单角色与单个 NapCat **正向 WebSocket** 连接运行。新连接默认不限制群聊/私聊收取范围，可在 WebUI 中按需配置 `napcat.event_filter`（平台收取过滤）与 `actor.policy`（角色屏蔽/旁听/互动及忽略规则），而 `private_allowlist` 与 `group_trigger` 仅约束互动模式下的回复触发；请在接入真实账号前核对过滤与绑定设置。图片理解依赖所选模型本身的视觉能力，语音、视频与部分卡片消息目前以占位形式呈现；前端仓库中的 Studio、插件管理、动态注入编辑及未决行动人工核销暂未在正式模式开放。当前公开版本已完成 Windows 离线自动化回归及核心私聊/群聊真机基础联调，但 Linux/macOS 完整运行、纯净无工具链 Windows 实机、公开 PyPI 线上安装及全部模型服务商的 Token 预算裁剪/中断计费差异尚未逐一实机验证，详见 [更新日志](CHANGELOG.md)。

## 快速开始

### 环境准备

- **Python 3.14**：使用 Python 包安装时要求 `>=3.14, <3.15`（使用 `uv tool install --python 3.14` 时可由 `uv` 自动获取；**Windows 便携版已内置官方 Python 3.14，无需单独安装 Python、uv 或 Node.js**）
- **NapCat**：已登录 QQ 并开启 **正向 WebSocket 服务端**（配置非空 ASCII Token，消息上报格式保持 **Array**；便携版与 Python 包均**不捆绑 NapCat**）
- **模型服务**：兼容 OpenAI Chat Completions 接口的 API 服务与密钥（如需图片理解，请选用支持视觉输入的模型）

### 安装与启动

**方式一：Windows 便携版（Portable，免安装 Python）**

1. 下载并解压 `Lunia-0.2.1-Windows-x64-Portable.zip` 到任意可写目录（支持中文路径、含空格路径及整目录移动，建议避免放在需要管理员权限的 `Program Files` 下）。
2. 双击目录中的 `Lunia.cmd`，终端窗口会保持打开以显示首次一次性管理密码，并自动打开浏览器进入 `http://127.0.0.1:8765`。
3. 便携版数据自动保存在同级 `workspace/` 目录，不会读写系统 `~/.lunia`；如需重置密码，可在该目录打开终端执行 `Lunia.cmd reset-password`。

**方式二：推荐命令行用户使用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 安装**

```powershell
uv tool install --python 3.14 lunia
lunia
```

**方式三：在 Python 3.14 环境中使用 `pip` 安装**

```powershell
pip install lunia
lunia
```

> 希望从源码运行、修改前后端或参与开发，请参考 [开发指南](docs/development.md)。Linux 无桌面环境可运行 `lunia --no-browser`，并通过 SSH 端口转发在本机浏览器访问管理页面；便携版升级、卸载及完整跨平台说明见 [安装、配置与运维指南](docs/configuration.md)。

### 首次登录与启动角色

1. **查看一次性管理密码**：首次启动会自动初始化数据目录（Python 安装模式默认 `~/.lunia`，可用 `--home <目录>` 或 `LUNIA_HOME` 自定义；Windows 便携版默认同级 `workspace/`），并在终端打印一次随机管理密码，随后自动打开 `http://127.0.0.1:8765`。
2. **登录 WebUI**：在登录页输入终端显示的管理密码进入工作台（可在「设置」页修改密码；若忘记密码，可在终端执行 `lunia reset-password`，使用自定义 Home 时需传入相同目录，便携版执行 `Lunia.cmd reset-password`）。
3. **完成基础配置并保存**：在「配置」页填写 OpenAI 兼容服务商地址与 API Key（可先点击测试连接）、确认模型路由与上下文预算，在「平台接入」填写 NapCat 正向 WebSocket 地址、Token 与可选的账号绑定/收取过滤，在「角色」页核对角色名称、感知策略、回应触发条件与时区后保存；需要调整人设时可在「提示词」页编辑四份 Markdown 文件或对比恢复官方默认模板。
4. **启动角色**：管理服务启动后默认**不会自动运行角色**。点击左下角状态卡片中的 **启动** 按钮拉起角色进程，可在「运行日志」查看实时连接状态与对话轨迹。

**停止运行**

- 在 WebUI 状态卡片中点击 **停止** 可优雅排空在途回复并关闭角色（管理服务仍保持在线）；排空期间再次点击可立即强制终止角色进程。
- 在启动 `lunia` 的终端按 `Ctrl+C` 会先停止运行中的角色子进程，再退出管理服务。如需脱离 WebUI 直接运行单角色，可执行 `lunia run`（沿用两阶段 `Ctrl+C`）。

## 了解更多

### 文档导航

| 文档 | 说明 |
| --- | --- |
| [安装、配置与运维指南](docs/configuration.md) | 安装/升级/卸载、Windows 便携版与 Linux 运行、Lunia Home、平台/角色策略、上下文预算与时区、从旧版迁移及故障排查 |
| [架构说明](docs/architecture.md) | 管理服务与独立子进程 IPC 架构、持续感知与执行并发边界、数据生命周期与三张正式架构图 |
| [感知、资源与 XMLite 协议](docs/perception-and-xmlite.md) | XMLite 行为标签、图片感知与重看、嵌套引用、合并转发、撤回可见性与本地持久化 |
| [事件说明](docs/events.md) | 内部事件结构、`EventEnvelope`、消息段解析、平台与策略过滤、队列投递轨迹与共享感知补全 |
| [开发指南](docs/development.md) | Python 与 WebUI 前端工程约定、本地联调代理、离线自动化测试、Python 包与 Portable 构建脚本及手动联调脚本 |
| [更新日志](CHANGELOG.md) | `v0.2.1`、`v0.2.0` 与 `v0.1.0` 发布内容、升级兼容、功能边界与尚未实机验证范围 |

### 项目树

```text
lunia/
├── docs/                   安装配置、架构、协议、事件、开发文档与架构图/WebUI 示意图
├── frontend/               统一前端工作区（@lunia/webui、@lunia/studio 原型与共享基础包）
├── src/lunia/              核心后端与管理服务源码
│   ├── actor/              角色主体、感知策略、按预算裁剪上下文、读图、引用、转发与回复节奏
│   ├── adapters/napcat/    NapCat 正向 WebSocket 连接、账号核验、平台过滤、事件解析与 QQ 平台适配
│   ├── core/               运行时装配、事件总线、SQLite 历史存储、行动账本与路由、平台契约
│   ├── formatters/         角色感知视角（含时区与星期）与终端展示的纯字符串格式化
│   ├── harness/            会话隔离、提示词注入与模型执行循环
│   ├── llm/                多模型别名管理、OpenAI 兼容协议、流式聚合、输入估算与轮次追踪
│   ├── resolvers/          用户昵称与群聊名称的限时按需补全
│   ├── resources/          图片等媒体资源的按作用域持久化与按需读取
│   ├── templates/          内置默认配置模板与四份初始 Markdown 提示词
│   ├── tools/              原生工具注册、参数校验与执行基础
│   ├── web/                FastAPI 管理服务、Argon2id 认证会话、YAML/密钥配置与日志推送 API
│   ├── application.py      常驻管理服务与单角色子进程监督（Runtime Supervisor）
│   ├── cli.py              命令行入口（lunia / lunia run / lunia reset-password）
│   ├── config.py           YAML 运行配置加载、时区与策略校验、身份固定与提示词读取
│   ├── local.py            提示词副本、目标绑定本地密钥与修订号计算
│   ├── logging.py          感知正文、工程日志、脱敏保护与按需 LLM 调试日志路由
│   ├── observations.py     管理端跨实例有界内存日志与轮次追踪缓存
│   ├── ownership.py        同一 Lunia Home 的单角色写入文件锁
│   ├── paths.py            Lunia Home 路径解析、初始化与内置静态资源定位
│   ├── worker.py           独立 Runtime 子进程入口与 stdin/stdout JSON 行 IPC
│   └── xmlite.py           流式角色行为标签解析器
├── scripts/                Windows Portable 构建脚本与独立手动用量探针
├── tests/                  离线自动化测试、发行包验证与手动联调脚本
├── build_backend.py        PEP 517 自定义构建后端（打包隔离副本与内置 WebUI 静态资源）
├── config.example.yaml     命令行参考配置模板
├── .env.example            环境变量模板
├── NOTICE                  字体与第三方资源声明
├── WEBUI-LICENSES.md       内置 WebUI 前端依赖许可汇总
└── pyproject.toml          项目元数据与依赖声明
```

### 架构图

![Lunia 整体架构](docs/assets/architecture/overview.svg)

更详细的管理服务 IPC、运行时并发边界与数据生命周期见 [架构说明](docs/architecture.md)（包含[持续感知与行为执行](docs/assets/architecture/interaction.svg)及 [History、Context 与 Resources](docs/assets/architecture/perception.svg) 专题图，并附可编辑的 `.excalidraw` 源文件）。

## 未来

Lunia 的长期愿景，是让虚拟角色能够跨越平台、设备与数字环境，持续感知身边发生的事情，独立思考，并以自己的方式行动。接下来会围绕几个方向继续演进：

- **更完善的接入与运维能力**：探索 NapCat 反向 WebSocket 接入、多连接管理、未决行动的人工核销与历史清理工具，以及更灵活的跨平台打包与服务商账单对账。
- **更完整的多模态感知**：在现有图片感知基础上，逐步扩展对语音、视频及更多平台内容形态的理解与表达。
- **长期记忆与情感系统**：在本地聊天经历之外建立可沉淀、可检索的长期记忆与情境化的情绪变化，让角色在更长的时间里保持连贯。
- **实时决策、主动行为与全双工交互**：探索更细粒度的注意力调度、流式生成中的插话打断与撤回仲裁，以及结合上下文和时间流逝的主动互动。
- **Lunia Studio 与插件扩展**：逐步完善面向创作者的工作流编排、实验评测工具与受控插件扩展生态（目前前端源码仅含开发原型，尚未接入正式后端执行链路）。
- **多平台与跨设备交互**：从 QQ 逐步延伸到更多社交平台、游戏环境与跨设备入口，让同一个角色在不同场景下保持连续的身份与经历。

## License

Lunia is licensed under the [Apache License 2.0](LICENSE). Bundled WebUI third-party attributions and architecture diagram font notices are documented in [NOTICE](NOTICE) and [WEBUI-LICENSES.md](WEBUI-LICENSES.md).

## 尾声

你看完了这篇README, 超过了全球99%的人

或者, 直接滑到底, 超过了全球50%的人
