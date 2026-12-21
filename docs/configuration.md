# 安装、配置与运维指南

本文档面向普通用户与自托管部署者，完整说明 Lunia `v0.2.0` 的安装/升级/卸载、Windows 与 Linux 运行方式、管理密码与 `Lunia Home` 治理、模型/平台/角色配置、本地密钥与环境变量优先级、从 `v0.1.0` 迁移、日志开关及故障排查。

相关文档：[快速开始](../README.md#快速开始) · [架构说明](architecture.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [开发指南](development.md)

---

## 安装、升级与卸载

### 环境要求

- **Python**：`>=3.14, <3.15`（与 `pyproject.toml` 一致）
- **QQ 平台接入**：已登录 QQ 并开启 **正向 WebSocket 服务端** 的 NapCat 实例
- **模型服务**：兼容 OpenAI Chat Completions 接口的 API 服务（如需图片理解，所选模型需支持视觉输入）
- **Node.js**：**普通用户不需要**（Python 安装包已内置 WebUI 静态资源与本地字体；仅修改前端源码时需要 Node.js）

### 方式一：使用 `uv` 工具安装（推荐）

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，由 `uv` 自动准备 Python 3.14 并创建隔离工具环境：

```powershell
# 安装
uv tool install --python 3.14 lunia

# 升级到最新版本
uv tool upgrade lunia

# 卸载程序（不会删除 ~/.lunia 中的用户数据）
uv tool uninstall lunia
```

### 方式二：使用 `pip` 安装

在已安装 Python 3.14 的独立虚拟环境中执行：

```powershell
# 安装
pip install lunia

# 升级
pip install -U lunia

# 卸载程序（不会删除 ~/.lunia 中的用户数据）
pip uninstall lunia
```

### 方式三：从源码运行（开发者）

如需基于仓库源码运行、修改代码或参与开发，请克隆仓库后使用 `uv sync --locked`，详见 [开发指南](development.md)。

> 卸载 `lunia` 软件包不会删除用户数据目录（默认 `~/.lunia`）；如需彻底清理个人配置、会话与聊天历史，请在停止服务后手动删除对应的 `Lunia Home` 目录。

---

## 启动方式与跨平台运行

### 1. Windows 本地运行（默认 WebUI 管理模式）

安装完成后，在普通 PowerShell 终端运行：

```powershell
lunia
```

（也可使用模块入口 `python -m lunia`。）执行后会完成以下动作：

1. 自动初始化 `Lunia Home`（默认 `C:\Users\<用户名>\.lunia`）及默认端口文件 `data\web\server.toml`（默认 `8765`）。
2. 首次启动时，在终端一次性打印随机管理密码：`首次初始化，管理密码（仅显示一次）：<密码>`。
3. 启动仅监听本机回环 `http://127.0.0.1:8765/` 的管理服务，并自动打开默认浏览器进入登录页。
4. 管理服务启动后**默认不会自动运行角色**；登录并保存配置后，在 WebUI 左下角状态卡片点击 **启动** 才会拉起独立角色子进程。

常用命令行参数：

| 命令 / 参数 | 说明 |
| --- | --- |
| `lunia` | 启动本机管理服务并自动打开浏览器 |
| `lunia --no-browser` | 启动管理服务但不自动打开浏览器 |
| `lunia --port 8766` | 临时指定监听端口（优先于 `data/web/server.toml` 中的 `port`） |
| `lunia --home D:\my-lunia` | 指定独立的 `Lunia Home` 数据目录（优先于 `LUNIA_HOME` 与 `~/.lunia`） |
| `lunia run` | 脱离 WebUI，直接在前台以纯命令行运行单角色（支持 `--home`） |
| `lunia reset-password` | 重置管理员密码并立即撤销全部既有会话（自定义 Home 需同步传入 `--home` 或设置 `LUNIA_HOME`） |

### 2. Linux 无浏览器 / 远程服务器运行

在没有图形界面的 Linux 终端或服务器上，建议使用 `--no-browser` 启动管理服务：

```bash
lunia --no-browser
# 指定自定义数据目录与端口
lunia --no-browser --home /srv/lunia --port 8765
```

出于安全边界，管理服务**固定仅监听 `127.0.0.1`**，且后端会校验请求来源必须为本机回环（`127.0.0.1` / `localhost` / `::1`）并核对同源 `Origin`，不直接暴露在公网或局域网接口上。如需从本地电脑访问远程服务器上的 WebUI，请通过 **SSH 本地端口转发**：

```bash
ssh -L 8765:127.0.0.1:8765 user@your-server
```

转发建立后，在本地浏览器打开 `http://127.0.0.1:8765/` 即可安全登录管理。无需图形管理界面时，也可以直接运行 `lunia run`（配合 `systemd`、`tmux` 或 `screen` 后台托管）。

### 3. 管理密码、会话与密码重置

- **认证与会话**：管理密码使用 Argon2id 哈希保存在 `<Lunia Home>/data/web/admin.sqlite3`，浏览器通过 `HttpOnly` Cookie（`lunia_session`）维持会话，服务端仅保存令牌摘要。普通登录会话有效期 **12 小时**；勾选「保持登录」后有效期 **30 天**，重启管理服务后仍可免登录恢复。
- **防暴力限流**：60 秒内连续输错 5 次密码将触发限流（HTTP 429），需等待窗口过期或通过 CLI 重置。
- **修改与重置密码**：
  - 在 WebUI「设置」页可修改当前管理密码，修改后所有既有会话将立即失效并要求重新登录。
  - 若忘记密码或遗失首次随机密码，请在终端执行：

```powershell
# 默认 ~/.lunia 工作空间
lunia reset-password

# 若启动时使用了自定义 Home，必须指定同一目录
lunia reset-password --home D:\my-lunia
```

  （使用 `LUNIA_HOME` 环境变量的用户，请在设置了相同 `LUNIA_HOME` 的终端中执行 `lunia reset-password`。）重置会在终端打印一次新密码，并立即撤销全部已有登录会话。

### 4. 服务启停与两阶段停止

- **管理模式下停止角色**：在 WebUI 左下角状态卡片点击 **停止**，管理服务通过管道通知角色子进程停止接收新消息并排空在途回复（上限 60 秒），此时管理面板保持在线；排空期间再次点击停止会立即强制终止角色子进程。
- **停止管理服务**：在运行 `lunia` 的终端按一次 `Ctrl+C`，管理服务会先通知运行中的角色子进程优雅排空并关闭（等待上限 70 秒，超时后自动强杀），再结束 HTTP/WS 服务（连接优雅收尾上限 5 秒）；若在收尾期间再次按 `Ctrl+C`，会立刻强制终止角色进程并退出。
- **独立 CLI 模式（`lunia run`）**：首次 `Ctrl+C` 停收新事件并排空最多 60 秒后逆序清理；再次 `Ctrl+C` 跳过排空并中断生成与节奏等待，设 3 秒强制退出兜底。
- 无论哪种模式，已发往 QQ 平台的请求都无法自动撤回，强制停止时未确认的发送结果可能未知。

---

## Lunia Home 数据目录、备份与迁移

### 目录解析规则

`v0.2.0` 不再隐式读取当前工作目录下的 `config.yaml`，而是统一从 `Lunia Home` 加载与写入数据，优先级依次为：

1. 命令行参数 `--home <路径>`
2. 环境变量 `LUNIA_HOME`
3. 默认路径 `~/.lunia`（Windows 通常为 `C:\Users\<用户名>\.lunia`，Linux/macOS 为 `$HOME/.lunia`）

### 目录结构

```text
<Lunia Home>/
├── config.yaml                       主配置文件（首次在 WebUI 保存或手动创建后生成）
├── data/
│   ├── prompts/                      四份用户 Markdown 提示词（首次启动由内置模板初始化）
│   │   ├── system.md                 系统基础约束
│   │   ├── personality.md            角色人格与性格细节
│   │   ├── perception.md             感知记录格式说明
│   │   └── xmlite.md                 XMLite 行为协议说明
│   ├── web/
│   │   ├── admin.sqlite3             管理员 Argon2id 哈希与会话摘要（受限权限）
│   │   └── server.toml               默认管理端口（首次生成内容为 port = 8765）
│   ├── private/
│   │   └── secrets.json              目标绑定的本地密钥存储（受限权限）
│   ├── runtime.lock                  单角色写入排他锁（防止同一 Home 并发启动两个角色）
│   └── actors/
│       └── <actor.id>/
│           ├── history.db            SQLite WAL 追加式事件与第一人称感知历史
│           └── resources/
│               ├── resources.db      媒体资源索引与元数据
│               └── blobs/            后台落盘的图片等媒体文件
└── logs/
    ├── lunia.log                     工程日志（默认开启）
    ├── llm-raw.log                   按需开启的 LLM 原始请求/响应日志
    └── llm-formatted.log             按需开启的 XMLite 指令解析与执行诊断日志
```

### 备份与迁移建议

1. **先停机再备份**：务必先停止运行中的角色与管理服务，确保 SQLite WAL 日志完整落盘并释放文件锁，再复制或打包整个 `Lunia Home` 目录。
2. **核心业务资产**：迁移到新机器时，至少保留 `config.yaml`、`data/prompts/` 与 `data/actors/`。
3. **敏感文件保护**：`data/private/secrets.json` 与 `data/web/admin.sqlite3` 包含本地密钥与管理凭据，切勿上传到公开仓库或发给他人；迁移后建议核对文件权限（POSIX `0600` / Windows 仅当前用户可读写），或在新环境重新输入密钥并执行 `lunia reset-password`。

---

## 从 `v0.1.0` 升级至 `v0.2.0`

如果你此前在仓库目录使用过 `v0.1.0 Preview`，升级至 `v0.2.0` 需关注三点变化：

1. **CLI 默认行为变化**：`lunia`（原 `uv run lunia`）现默认启动 WebUI 管理服务；原纯命令行直启单角色入口改为 `lunia run`。
2. **数据目录迁移**：`v0.2.0` 不再自动发现当前工作目录的 `config.yaml` 和 `data/`。你有两种平滑迁法：
   - **推荐（迁入默认 `~/.lunia`）**：先停止旧版进程，将旧目录下的 `config.yaml` 与整个 `data/actors/` 目录复制到 `~/.lunia/`（即 `~/.lunia/config.yaml` 与 `~/.lunia/data/actors/`），然后执行 `lunia` 启动。
   - **就地沿用旧目录**：启动时显式传入 `--home <旧目录路径>`（或设置 `LUNIA_HOME=<旧目录路径>`），例如 `lunia --home D:\old-lunia` 或 `lunia run --home D:\old-lunia`。
3. **旧版内联提示词与密钥兼容**：
   - `v0.1.0` 的 `config.yaml` 在 `actor` 下内联编写了 `system_prompt`、`perception_prompt`、`xmlite_prompt`。`v0.2.0` **完全兼容**该格式，可直接读取运行，WebUI 提示词页面也会标注其来源为「旧内联」并支持继续编辑保存（此时 `data/prompts/personality.md` 与未内联的 `perception.md` 会标记为未生效，避免与旧内联系统提示词重复拼接）。
   - 若希望迁移到 `v0.2.0` 的四份独立 Markdown 文件，可先停止角色，将 `config.yaml` 中旧内联内容复制到 `<Lunia Home>/data/prompts/` 对应 `.md` 文件中，再删除 `config.yaml` 里的 `actor.system_prompt`、`actor.perception_prompt` 与 `actor.xmlite_prompt` 键。
   - 密钥方面，原有 `token_env` / `api_key_env` 环境变量继续有效；你也可以在 WebUI 中重新填写并保存到本地 `data/private/secrets.json`。

---

## 配置来源、密钥保存与环境变量

### 配置读取与 WebUI 写回机制

- `<Lunia Home>/config.yaml` 不存在时，WebUI 会载入包内置默认模板 `src/lunia/templates/default.yaml` 作为初始表单；首次保存后生成用户自己的 `config.yaml`。
- WebUI 修改配置时通过 `ruamel.yaml` 写回，**保留手工注释、字段顺序与未在界面展示的高级字段**（例如 `actor.pacing`、`actor.quotes`、`actor.forwards`、`actor.injections`），并通过全局内容哈希修订号（`revision`）与原子替换防止并发覆盖或半写入损坏。
- 含 YAML 锚点或别名（`&anchor` / `*alias`）的手写配置请继续在本地编辑器中维护，WebUI 会拒绝自动重写以避免破坏结构。
- 角色运行期间修改配置或提示词不会热替换内存中的运行态，页面会提示「重启角色后生效」。

### 本地密钥与环境变量优先级

Lunia 始终不把明文 API Key 或 NapCat Token 写入 `config.yaml`，支持两种密钥来源：

1. **受限本地密钥（优先）**：在 WebUI 保存的密钥存入 `<Lunia Home>/data/private/secrets.json`（POSIX 设为 `0600`，Windows 通过 `icacls` 仅授予当前用户完全控制权限）。每条密钥严格**绑定目标身份**：
   - 模型服务商密钥绑定 `base_url`；
   - NapCat Token 绑定 `adapter_id@url`。
2. **外部进程环境变量（回退）**：当未找到匹配的本地密钥时，回退读取 `config.yaml` 中声明的 `api_key_env` 或 `token_env` 对应进程环境变量。

**安全约束**：

- 在 WebUI 中修改服务商 `base_url` 或修改 `napcat.url` / `napcat.adapter_id` 后，原有的目标绑定本地密钥会失效，且对应 `*_env` 声明也会自动清除，防止旧密钥被意外发送到新地址；需为新目标重新保存密钥。
- 接口与界面永不回显明文密钥；长度不少于 16 的密钥最多展示前三后四脱敏预览（如 `sk-…abcd`）。
- Lunia 启动时**不会自动加载 `.env` 文件**。若使用外部环境变量（例如运行 `lunia run`），需在当前终端会话显式设置：

```powershell
$env:NAPCAT_TOKEN = "your-napcat-token"
$env:DEEPSEEK_API_KEY = "your-api-key"
```

（若使用 VS Code 集成终端开发，仓库自带 `.vscode/settings.json` 已开启 `python.terminal.useEnvFile`，可由 VS Code 自动加载 `.env`，格式见 [.env.example](../.env.example)。）

---

## NapCat 与模型服务配置要求

### NapCat 正向 WebSocket 配置

Lunia 作为 WebSocket 客户端主动连接 NapCat（当前版本**仅支持正向 WebSocket**，不支持反向 WebSocket）。请在 NapCat 中启用 **正向 WebSocket 服务端（WebSocket Server）** 并核对：

| 设置项 | 要求 |
| --- | --- |
| 协议与地址 | `ws://` 或 `wss://`，与 `napcat.url` 一致（默认模板为 `ws://127.0.0.1:13799`），不支持内嵌用户名或查询参数 |
| 鉴权 Token | 必须设置非空 Token，且仅包含无空白的可打印 ASCII 字符；Lunia 连接时以 `Authorization: Bearer <token>` 发送 |
| 消息上报格式 | 必须使用 **Array（消息段数组）**；Lunia 不解析 CQ 码字符串格式 |
| 自身消息上报 | 可选；即使未开启 `message_sent` 上报，Lunia 也会在自身发送成功后合成内部事件回流 |

### 模型服务商与连接测试限制

- 支持同时配置多个兼容 OpenAI Chat Completions 接口的服务商，并通过 `enabled` 开关按需启用或停用（已禁用的服务商在启动角色时会被跳过，无需填写密钥）。
- 在 WebUI 点击「测试连接」时，管理服务会先使用**已保存**的服务商配置与密钥向 `<base_url>/models` 发起 `GET` 探测（超时 8 秒，禁用重定向与系统代理），且出于防 SSRF 边界，**仅允许公网 `https://` 地址或本机回环地址**（`127.0.0.1` / `localhost` / `::1`）。若使用局域网私网 IP 部署本地模型，测试连接按钮会返回 422 拦截，但配置本身仍可保存供角色运行使用。

---

## `config.yaml` 配置与提示词详解

完整命令行示例见 [config.example.yaml](../config.example.yaml)，WebUI 默认精简模板见 [`src/lunia/templates/default.yaml`](../src/lunia/templates/default.yaml)。

### 1. `napcat`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `napcat.adapter_id` | 是 | 适配器实例标识（如 `"main"`），用于隔离会话历史、路由出站动作与绑定本地 Token |
| `napcat.url` | 是 | NapCat 正向 WebSocket 服务端地址（`ws://` 或 `wss://`） |
| `napcat.token_env` | 否（使用本地密钥时可省略） | 存放 NapCat Token 的进程环境变量名；配置了目标匹配的本地密钥时优先取本地密钥 |

### 2. `llm`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `llm.providers.<别名>.base_url` | 是 | OpenAI 兼容 API 基础地址（`http://` 或 `https://`） |
| `llm.providers.<别名>.enabled` | 否 | 布尔值，默认 `true`；设为 `false` 时禁用该服务商，启动时不校验其密钥 |
| `llm.providers.<别名>.api_key_env` | 否（使用本地密钥或禁用时可省略） | 存放 API Key 的进程环境变量名；目标匹配的本地密钥优先于环境变量 |
| `llm.models.<别名>.provider` | 是 | 引用的已启用服务商别名 |
| `llm.models.<别名>.model_id` | 是 | 远端实际模型 ID（模板中的 `deepseek-flash` 为占位示例，请替换为实际可用模型） |
| `llm.models.<别名>.generation.temperature` | 否 | 默认采样温度，`0`～`2` 或 `null` |
| `llm.models.<别名>.generation.max_tokens` | 否 | 默认最大输出 Token 数，正整数或 `null` |
| `llm.models.<别名>.generation.reasoning_effort` | 否 | 思考强度字符串（如 `low` / `medium` / `high`）或 `null`，实际支持取决于远端 API |

### 3. `harness`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `harness.max_turns` | 是 | 正整数（默认 `20`），控制角色上下文窗口保留的最近完整对话轮数 |

### 4. `actor` 与提示词来源

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `actor.id` | 是 | 角色稳定标识，须为合法单级目录名；历史与资源保存在 `<Lunia Home>/data/actors/<actor.id>/`。修改 `actor.id` 会切换到新的独立历史目录 |
| `actor.name` | 是 | 角色显示名称 |
| `actor.chat_model` | 是 | 主对话模型别名，必须已在 `llm.models` 中定义 |
| `actor.response.private_allowlist` | 是 | 允许主动回复的私聊 QQ 号字符串列表（每个 QQ 号须加引号）；空列表 `[]` 表示不回复私聊 |
| `actor.response.group_trigger` | 是 | 群聊文本唤醒词（忽略大小写的子串匹配）；群内戳一戳角色账号也会触发响应 |
| `actor.injections` | 否 | 可选请求级动态注入列表（默认 `[]`，仅作用于当次模型请求、不写入历史）。每项支持 `content`（必填）、`enabled`（可选布尔值，默认 `true`）、`key`、`role`（`system` / `user` / `assistant`）、`position`（`"start"` 或非负整数如 `0`）、`mode`（`append` / `replace`）。当前需直接编辑 `config.yaml` 维护 |
| 提示词文件 / 旧内联键 | 是（`system` 与 `xmlite` 不可为空） | 默认读取 `<Lunia Home>/data/prompts/` 下的 `system.md`、`personality.md`（若非空会自动拼接在 `system.md` 之后）、`perception.md` 与 `xmlite.md`；若 `config.yaml` 仍显式包含 `actor.system_prompt` / `perception_prompt` / `xmlite_prompt`，则优先按旧内联模式读取 |

> **当前功能边界提醒**：
> - `private_allowlist` 与 `group_trigger` **仅控制角色何时回复**。群聊唤醒词不等同于群消息接收隔离——只要 NapCat 处于连接状态，该账号收到的私聊与群聊消息、戳一戳和撤回事件默认都会进入感知并记录在本地 `history.db` 中。请在启动前确认测试账号与群聊范围。
> - 当前版本面向单角色、单 NapCat 正向 WebSocket 运行；Studio、插件管理、动态注入可视化编辑、完整长期记忆与全双工决策系统暂未开放。

### 5. `actor.quotes`、`actor.forwards` 与 `actor.pacing`

三节均为可选高级配置，省略字段时沿用默认值（在 WebUI 保存配置时会自动保留手工调整后的值）：

| 配置节 | 字段 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `actor.quotes` | `max_depth` | `3` | 引用消息自动嵌套展开的最大层数 |
| `actor.quotes` | `max_chars_per_level` | `200` | 每层引用正文截断字符预算 |
| `actor.quotes` | `max_total_chars` | `600` | 单条消息全部引用展开的总字符预算 |
| `actor.quotes` | `max_dereferences` | `3` | 单轮响应中通过 `<perceive>mN</perceive>` 补读原消息的最大次数 |
| `actor.forwards` | `max_depth` | `3` | 合并转发嵌套展开的最大层数 |
| `actor.forwards` | `max_nodes` | `50` | 单次转发展开的最大节点条数 |
| `actor.forwards` | `max_chars` | `6000` | 单次转发展开的总字符预算 |
| `actor.pacing` | `enabled` | 代码默认 `false`（模板启用 `true`） | 是否开启自然回复节奏延迟 |
| `actor.pacing` | `first_delay` | `0.0` | 首条回复最低等待时间（秒） |
| `actor.pacing` | `base_delay` | `0.5` | 后续每条回复基础停顿时间（秒） |
| `actor.pacing` | `chars_per_minute` | `900` | 模拟打字语速（字/分钟，须为正数） |
| `actor.pacing` | `jitter` | `0.2` | 间隔随机浮动比例（`0`～`1`） |
| `actor.pacing` | `min_delay` / `max_delay` | `0.0` / `0.0` | 单条延迟下限与上限（秒，`0` 表示不限制） |

---

## 日志、轮次检查与调试排障

[`src/lunia/logging.py`](../src/lunia/logging.py) 与 [`src/lunia/llm/protocols/trace.py`](../src/lunia/llm/protocols/trace.py) 读取以下环境变量（管理模式下启动角色子进程会继承启动 `lunia` 时的进程环境变量）：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LUNIA_HOME` | `~/.lunia` | 默认用户数据根目录（优先级低于 `--home`） |
| `LUNIA_FILE_LOG` | `1`（启用） | 默认写入 `<Lunia Home>/logs/lunia.log`（UTF-8 追加），仅设为 `0` 时关闭文件日志 |
| `LUNIA_CONSOLE` | `mixed` | 仅影响 `lunia run` 终端输出：`mixed` 同时显示感知正文与工程日志；`perception` 在开启文件日志时仅显示感知正文 |
| `LUNIA_DEBUG` | `0` | 仅设为 `1` 时开启按需工程调试日志（WebUI 日志流也将同步转发 `DEBUG` 级日志） |
| `LUNIA_LLM_RAW` | 未设置 | 设为 `1` 时将完整请求上下文与模型原始输出写入 `logs/llm-raw.log`，**同时**令 WebUI「轮次检查器」展示可读输出、原始响应与请求快照（旧开关 `LUNIA_LLM_PROMPT_CONTEXT=1` 与 `LUNIA_LLM_OUTPUT=1` 仍可分别控制；显式设 `LUNIA_LLM_RAW=0` 可覆盖二者） |
| `LUNIA_LLM_FORMATTED` | `0` | 设为 `1` 时将 XMLite 指令解析诊断与执行结果写入 `logs/llm-formatted.log`（正文截断至 160 字符） |

> **隐私提示**：为保护隐私，默认不记录完整请求上下文与模型输出正文，因此在未开启 `LUNIA_LLM_RAW=1`（或细粒度开关）时，WebUI 轮次检查器仅展示状态、耗时与 Token 用量等摘要字段，原始响应与请求快照为空属正常现象。开启详细日志后请勿将日志文件分享或提交到公开仓库；所有日志通道均自动脱敏已配置密钥、凭据头与长 Base64 编码。

### 常见故障排查

| 现象 | 可能原因与处理方法 |
| --- | --- |
| 启动 `lunia` 提示端口被占用 | 默认 `8765` 端口已被占用。可用 `lunia --port 8766` 临时更换，或修改 `<Lunia Home>/data/web/server.toml` 中的 `port` 字段 |
| 启动 `lunia run` 提示找不到 `config.yaml` | `v0.2.0` 不再读取当前目录。请确认配置文件位于 `~/.lunia/config.yaml`，或使用 `lunia run --home <目录>` 指定位置 |
| 启动角色提示「当前 Lunia Home 已有角色运行」 | 同一个 Home 下已经有一个角色实例（另一个 WebUI 或 `lunia run`）持有 `data/runtime.lock`。请先停止旧实例，或为第二个角色使用不同的 `--home` |
| 修改服务商地址或 NapCat URL 后角色无法启动 | 出于密钥防错发保护，更改连接目标后旧本地密钥绑定自动失效且清除 `*_env`。请在 WebUI 中为新目标重新填写并保存密钥 |
| WebUI 测试服务商连接报 `422`（仅支持公网 HTTPS 或本机回环） | 连接测试接口拦截了非回环的 HTTP 或局域网私网地址。若为本机模型请改用 `http://127.0.0.1:<端口>/v1`；局域网服务商可直接保存配置后启动角色使用 |
| 登录页提示密码错误或被限流（429） | 60 秒内输错 5 次将触发限流。可等待 60 秒后重试，或在终端执行 `lunia reset-password`（自定义 Home 须附加相同的 `--home` 或 `LUNIA_HOME`） |
| 角色启动失败但 WebUI 仍可打开 | 这是 `v0.2.0` 的进程隔离设计。可直接在「运行日志」查看报错原因并前往「配置」页修正后重新点击启动 |
| 重启角色后 WebUI 日志列表清空 | 管理端 `Observations` 仅在内存中保留当前运行实例最近 200 条日志与 100 条轮次；完整历史工程日志保留在 `<Lunia Home>/logs/lunia.log` 中 |
