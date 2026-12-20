# 安装、配置与调试日志

本文档面向首次部署和日常自托管使用者，完整说明 `v0.1.0 Preview` 的运行环境、NapCat 接入要求、`config.yaml` 配置项、环境变量、启停操作以及日志排障方法。

相关文档：[快速开始](../README.md#快速开始) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [架构说明](architecture.md) · [开发指南](development.md)

## 环境要求与安装

- **操作系统**：优先验证于 Windows PowerShell（其余平台需自行准备 Python 3.14 与 NapCat 连接环境）
- **Python**：`>=3.14, <3.15`（与 `.python-version` 和 `pyproject.toml` 一致）
- **包管理**：[uv](https://docs.astral.sh/uv/getting-started/installation/)
- **QQ 平台接入**：已登录 QQ 的 NapCat 实例
- **模型服务**：兼容 OpenAI Chat Completions 接口的 API 服务（若需图片理解，所选模型需支持视觉输入）

在项目根目录安装锁定依赖并验证版本：

```powershell
uv sync --locked
uv run python --version
```

安装完成后，复制配置模板到项目根目录：

```powershell
Copy-Item config.example.yaml config.yaml
```

## NapCat 连接配置

Lunia 作为 WebSocket 客户端主动连接 NapCat。在 NapCat 中启用 **正向 WebSocket 服务端（WebSocket Server）** 并核对以下设置：

| 设置项 | 要求 |
| --- | --- |
| 协议与地址 | `ws://` 或 `wss://`，地址和端口与 `config.yaml` 中的 `napcat.url` 一致（模板默认 `ws://127.0.0.1:13799`） |
| 鉴权 Token | 必须设置非空 Token，且仅包含无空白的可打印 ASCII 字符；Lunia 连接时以 `Authorization: Bearer <token>` 发送 |
| 消息上报格式 | 必须使用 **Array（消息段数组）**；Lunia 不解析 CQ 码字符串格式 |
| 自身消息上报 | 可选；即使未开启 `message_sent` 上报，Lunia 也会在自身发送成功后合成内部事件回流 |

## `config.yaml` 配置详解

启动时，`src/lunia/config.py` 读取当前工作目录的 `config.yaml`（UTF-8，支持 BOM），完成结构、类型、取值范围及跨节引用校验。任何配置错误都会阻止启动并提示具体路径，且报错信息与对象输出均不回显密钥值。

完整示例见仓库根目录的 [config.example.yaml](../config.example.yaml)。

### 1. `napcat`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `napcat.adapter_id` | 是 | 当前适配器实例标识（如 `"main"`），用于隔离会话历史和路由出站动作 |
| `napcat.url` | 是 | NapCat 正向 WebSocket 服务端地址，支持 `ws://` 或 `wss://`，不支持内嵌用户名 |
| `napcat.token_env` | 是 | 存放 NapCat Token 的进程环境变量名（模板为 `"NAPCAT_TOKEN"`），配置文件中不写明文密钥 |

### 2. `llm`

支持同时声明多个 OpenAI 兼容服务商（`providers`）与多个模型别名（`models`）：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `llm.providers.<别名>.base_url` | 是 | OpenAI 兼容 API 基础地址（`http://` 或 `https://`） |
| `llm.providers.<别名>.api_key_env` | 是 | 存放 API Key 的进程环境变量名（模板为 `"DEEPSEEK_API_KEY"`） |
| `llm.models.<别名>.provider` | 是 | 引用的服务商别名，必须已在 `llm.providers` 中定义 |
| `llm.models.<别名>.model_id` | 是 | 远端实际模型 ID（模板中的 `deepseek-flash` 为示例占位，请替换为实际可用模型） |
| `llm.models.<别名>.generation.temperature` | 否 | 默认采样温度，`0`～`2` 或 `null`（省略交由远端决定） |
| `llm.models.<别名>.generation.max_tokens` | 否 | 默认最大输出 Token 数，正整数或 `null` |
| `llm.models.<别名>.generation.reasoning_effort` | 否 | 思考强度字符串或 `null`（实际支持情况取决于远端 API） |

### 3. `harness`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `harness.max_turns` | 是 | 正整数（模板默认 `20`），控制角色上下文窗口保留的最近完整对话轮数 |

### 4. `actor`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `actor.id` | 是 | 角色稳定标识，须为合法的单级目录名；本地数据将保存在 `data/actors/<actor.id>/` |
| `actor.name` | 是 | 角色显示名称 |
| `actor.system_prompt` | 是 | 角色人设与基础系统提示词，每次请求作为 `position: "start"` 头部注入 |
| `actor.perception_prompt` | 否 | 感知记录格式说明，帮助模型理解时间戳、位置、`[mN]`、`#N`、引用、转发和撤回标记 |
| `actor.xmlite_prompt` | 是 | XMLite 行为协议说明，指导模型输出 `<speech>`、`<poke>`、`<recall>`、`<perceive>`、`<observation>` 等标签 |
| `actor.chat_model` | 是 | 对话使用的模型别名，必须已在 `llm.models` 中定义 |
| `actor.injections` | 否 | 可选请求级动态注入列表（默认 `[]`），仅作用于当次模型请求、不写入历史；每项支持 `content`（必填）、`key`、`role`（`system` / `user` / `assistant`）、`position`（`"start"` 或非负整数，如 `0` 表示尾部 D0 注入）、`mode`（`append` / `replace`） |
| `actor.response.private_allowlist` | 是 | 允许主动回复的私聊 QQ 号字符串列表（每个 QQ 号须加引号）；空列表 `[]` 表示关闭私聊回复 |
| `actor.response.group_trigger` | 是 | 群聊文本触发关键词，按忽略大小写的子串匹配；群内戳一戳角色账号同样会触发响应 |

> **默认感知范围提示**：`private_allowlist` 与 `group_trigger` **仅约束角色何时回复**。只要连接 NapCat，该账号收到的私聊与群聊消息、戳一戳和撤回事件默认都会进入持续感知，并保存在本地 `data/actors/<actor.id>/history.db` 中。请在启动前确认运行账号与数据目录的使用边界。

### 5. `actor.quotes`、`actor.forwards` 与 `actor.pacing`

三节均为可选配置，省略字段时沿用默认值：

| 配置节 | 字段 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `actor.quotes` | `max_depth` | `3` | 引用消息自动嵌套展开的最大层数 |
| `actor.quotes` | `max_chars_per_level` | `200` | 每层引用正文截断字符预算 |
| `actor.quotes` | `max_total_chars` | `600` | 单条消息全部引用展开的总字符预算 |
| `actor.quotes` | `max_dereferences` | `3` | 单轮响应中允许通过 `<perceive>mN</perceive>` 主动补读消息的最大次数 |
| `actor.forwards` | `max_depth` | `3` | 合并转发嵌套展开的最大层数 |
| `actor.forwards` | `max_nodes` | `50` | 单次转发展开的最大节点条数 |
| `actor.forwards` | `max_chars` | `6000` | 单次转发展开的总字符预算 |
| `actor.pacing` | `enabled` | 代码默认 `false`（模板启用 `true`） | 是否开启自然回复节奏延迟 |
| `actor.pacing` | `first_delay` | `0.0` | 首条回复的最低等待时间（秒） |
| `actor.pacing` | `base_delay` | `0.5` | 后续每条回复的基础停顿时间（秒） |
| `actor.pacing` | `chars_per_minute` | `900` | 模拟打字语速（字/分钟，须为正数） |
| `actor.pacing` | `jitter` | `0.2` | 间隔随机浮动比例（`0`～`1`，`0.2` 表示上下浮动 20%） |
| `actor.pacing` | `min_delay` / `max_delay` | `0.0` / `0.0` | 单条延迟下限与上限（秒，`0` 表示不限制） |

## 环境变量与启停

### 设置环境变量

Lunia **不会**在启动时自动加载 `.env` 文件。在普通 Windows PowerShell 中，请在启动命令前设置当前会话的进程环境变量：

```powershell
$env:NAPCAT_TOKEN = "your-napcat-token"
$env:DEEPSEEK_API_KEY = "your-api-key"
```

> 如果使用 VS Code 集成终端，仓库自带 `.vscode/settings.json` 已开启 `python.terminal.useEnvFile`，可由 VS Code 自动加载根目录 `.env`（可参考 [.env.example](../.env.example) 创建，`.env` 已被 `.gitignore` 排除）。

### 启动与两阶段停止

在同一终端启动 Lunia：

```powershell
uv run lunia
# 或使用模块入口
uv run python -m lunia
```

停止运行时支持两阶段 `Ctrl+C`：

- **首次 `Ctrl+C`（正常停止）**：停止接收外部新上报，保留连接与总线排空正在生成或已登记的响应及自身回流（排空期限 60 秒），随后按顺序关闭数据库、NapCat 连接与模型资源。
- **再次 `Ctrl+C`（强制停止）**：跳过排空，取消未完成的生成、节奏休眠与发送等待并尽快退出；若底层清理阻塞，独立 CLI 会在 3 秒后强制退出进程。已提交到平台的请求不会自动撤回，强制停止时未确认的发送结果可能未知。

## 日志与调试排障

[`src/lunia/logging.py`](../src/lunia/logging.py) 在启动时读取以下环境变量控制输出路由：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LUNIA_FILE_LOG` | `1`（启用） | 默认写入 `logs/lunia.log`（UTF-8 追加），仅设为 `0` 时关闭文件日志 |
| `LUNIA_CONSOLE` | `mixed` | `mixed` 同时显示感知正文与工程日志；设为 `perception` 且开启文件日志时，主终端仅显示角色感知正文 |
| `LUNIA_DEBUG` | `0` | 仅设为 `1` 时开启按需工程调试日志（含历史与感知加载跟踪），并将终端工程日志降至 `DEBUG` |
| `LUNIA_LLM_RAW` | 未设置 | 设为 `1` 将最终请求载荷、参数、图片元信息与模型解码输出写入 `logs/llm-raw.log`（旧开关 `LUNIA_LLM_PROMPT_CONTEXT=1` 与 `LUNIA_LLM_OUTPUT=1` 仍可用；显式设 `LUNIA_LLM_RAW=0` 可覆盖二者） |
| `LUNIA_LLM_FORMATTED` | `0` | 设为 `1` 将 Actor 收到的 XMLite 指令、解析诊断、授权校验与执行结果写入 `logs/llm-formatted.log`（正文预览截断至 160 字符） |

### 控制台与文件路由矩阵

| `LUNIA_CONSOLE` | `LUNIA_FILE_LOG` | `LUNIA_DEBUG` | 主终端输出 | `logs/lunia.log` |
| --- | --- | --- | --- | --- |
| `mixed` | 启用 | 关闭 | 感知正文、工程 `INFO+` | 工程 `DEBUG+`（过滤按需调试） |
| `mixed` | 启用 | `1` | 感知正文、工程 `DEBUG+` | 工程 `DEBUG+`（全部） |
| `mixed` | `0` | 关闭 | 感知正文、工程 `INFO+` | 关闭 |
| `mixed` | `0` | `1` | 感知正文、工程 `DEBUG+` | 关闭 |
| `perception` | 启用 | 关闭 | 仅感知正文 | 工程 `DEBUG+`（过滤按需调试） |
| `perception` | 启用 | `1` | 仅感知正文 | 工程 `DEBUG+`（全部） |
| `perception` | `0` | 关闭 | 感知正文、工程 `INFO+`（保底可见告警） | 关闭 |
| `perception` | `0` | `1` | 感知正文、工程 `DEBUG+` | 关闭 |

> **隐私提示**：`LUNIA_LLM_RAW=1` 与 `LUNIA_LLM_FORMATTED=1` 对应的日志文件可能包含系统提示词与私聊正文，仅建议在排查问题时按需开启，切勿提交到公开仓库。日志中始终不会输出 API Key 与图片的原始 Base64 数据。

### 双终端推荐排障方式

在第一个 PowerShell 窗口保持终端清爽地查看角色感知：

```powershell
$env:LUNIA_CONSOLE = "perception"
$env:LUNIA_FILE_LOG = "1"
$env:LUNIA_LLM_FORMATTED = "1"
uv run lunia
```

在第二个 PowerShell 窗口实时跟踪工程或格式化指令日志（可用 `request_id`、`turn_id`、`step`、`continuation` 对照同一轮续接）：

```powershell
Get-Content .\logs\lunia.log -Encoding UTF8 -Tail 50 -Wait
# 或查看指令执行诊断
Get-Content .\logs\llm-formatted.log -Encoding UTF8 -Tail 30 -Wait
```
