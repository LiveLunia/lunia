# 开发指南

本文档面向参与开发、排查问题或运行本地联调的贡献者，涵盖 Python 后端与 WebUI 前端工作区的开发环境、常用命令、前后端联调、发行构建验收、`NapCatAPI` 封装、自动化测试与手动联调脚本。

普通用户安装、配置、迁移与运维请见 [安装、配置与运维指南](configuration.md) 与 [快速开始](../README.md#快速开始)。

相关文档：[架构说明](architecture.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [事件说明](events.md) · [前端工作区说明](../frontend/README.md) · [更新日志](../CHANGELOG.md)

---

## Python 后端开发环境

项目要求 Python `3.14`（`>=3.14, <3.15`）与 [uv](https://docs.astral.sh/uv/getting-started/installation/)，依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。

在 Windows PowerShell 中安装锁定依赖（默认含 `dev` 组）并运行质量检查：

```powershell
uv sync --locked
uv run python --version
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

从源码启动后端服务（建议开发期使用 `--home` 隔离测试数据，避免污染个人 `~/.lunia`）：

```powershell
# 启动本机管理服务（默认 127.0.0.1:8765）
uv run lunia --home D:\tmp\lunia-dev --no-browser

# 或直接以独立命令行运行单角色
uv run lunia run --home D:\tmp\lunia-dev
```

---

## WebUI 前端开发与正式构建

前端工作区位于 [`frontend/`](../frontend/)，采用 `pnpm workspace` 组织，包含统一 SPA（`@lunia/webui`）、独立编排与实验模块包原型（`@lunia/studio`）以及三个共享基础包（`@lunia/theme`、`@lunia/ui`、`@lunia/api-client`）。详细结构见 [frontend/README.md](../frontend/README.md)。

### 前端环境要求

- Node.js `>= 22.0.0`
- pnpm `>= 10.0.0`（推荐 `pnpm@10.28.0`）

### 日常开发与本地联调

```powershell
# 安装锁定前端依赖
pnpm --dir frontend install --frozen-lockfile

# 启动统一前端开发服务（默认 http://127.0.0.1:5182/）
pnpm --dir frontend dev
```

联调真实 Python 管理后端时，先在终端一启动管理服务（如 `uv run lunia --home D:\tmp\lunia-dev --no-browser`），再在终端二配置代理目标后启动 Vite：

```powershell
$env:LUNIA_API_TARGET = "http://127.0.0.1:8765"
pnpm --dir frontend dev
```

后端 [`src/lunia/web/app.py`](../src/lunia/web/app.py) 已放行来自 `http://127.0.0.1:5182` 与 `http://localhost:5182` 的同源开发代理请求，同时代理 HTTP API 与 `/api/v1/ws/logs` WebSocket。

> **正式模式与原型边界**：生产构建默认关闭模拟模式（`VITE_LUNIA_MOCK_MODE` 切勿在正式构建中设为 `true`），并在界面中隐藏尚未接入后端执行链路的 Studio（节点编辑器 / Lab / Benchmark）、插件管理与动态注入编辑入口。如需独立调试 Studio 原型，可运行 `pnpm --dir frontend dev:studio`（默认 `http://127.0.0.1:5173/studio/`）。

### 前端质量检查命令

```powershell
pnpm --dir frontend typecheck            # 校验全部 packages/* 与 apps/* 类型
pnpm --dir frontend lint                 # 校验架构边界、Vue Flow 隔离、样式作用域与离线字体
pnpm --dir frontend test                 # 运行 WebUI (Vitest) 与 Studio (node:test) 单元测试
pnpm --dir frontend build                # 生成统一生产构建产物至 frontend/dist/
pnpm --dir frontend build:studio         # 校验独立 Studio 包构建
pnpm --dir frontend preview              # 本地静态预览生产构建（默认 127.0.0.1:4182）
pnpm --dir frontend test:studio:browser  # 运行独立 Studio 真实 Chrome 浏览器回归
```

---

## 正式发行构建与离线安装包验收

Lunia 使用自定义 PEP 517 构建后端 [`build_backend.py`](../build_backend.py)：

- 源码仓库**不提交** `frontend/dist/`。可编辑安装（`uv sync`）在开发期直接由 `paths.web_assets()` 读取本地 `frontend/dist/`（若未构建，访问页面返回 503 提示先执行 `pnpm build`）。
- 执行 `uv build` 构建 sdist 与 wheel 时，`build_backend.py` 会在隔离临时目录校验并复制 `frontend/dist/` 中的 `index.html`、`assets/`、`fonts/` 及三份字体许可至包内 `lunia/static/`，同时收录 `src/lunia/templates/` 与 `NOTICE`、`WEBUI-LICENSES.md`。缺少前端构建产物时正式打包会直接失败。
- sdist 已包含编译好的前端静态资源，因此脱离源码仓库重新从 sdist 构建或安装 wheel 时不再需要 Node.js。

完整 Python 发行包构建、Windows Portable 构建与隔离安装验收流程：

```powershell
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
uv build
$version = uv run python -c "from importlib.metadata import version; print(version('lunia'))"
uv run python tests/manual/verify_distribution.py "dist/lunia-$version-py3-none-any.whl"

# 构建 Windows x64 Portable（内置官方 Python 3.14 嵌入式发行版与锁定生产依赖，不复制 .venv）
uv run python scripts/build_portable.py --wheel "dist/lunia-$version-py3-none-any.whl" --output-dir dist
```

`verify_distribution.py` 会在临时目录中隔离安装目标 wheel，自动校验包内静态资源、无 Node.js 运行环境、首次登录、子进程启动与停机以及同版本重装后的用户数据保留，全程不连接真实 QQ 或外部付费模型。`scripts/build_portable.py` 会下载并校验官方 Python 3.14 Windows x64 嵌入式压缩包的 SHA256，使用 `uv.lock` 锁定的生产依赖重新安装到独立 `runtime/Lib/site-packages`（不复制开发 `.venv`），自动收集并核对 Python 与全部第三方依赖的许可证，最终生成 `Lunia-<版本>-Windows-x64-Portable.zip`。

发版前若更新了前端依赖或架构图字体，请使用 Vite 的许可清单同步核对 [WEBUI-LICENSES.md](../WEBUI-LICENSES.md) 与 [NOTICE](../NOTICE)。

---

## 工程编码约定

日常开发与模块维护遵循以下原则：

- **外部边界严格校验**：配置文件、平台报文、HTTP/WS 管理接口、XMLite 模型输出、工具参数、JSON Schema 与外部媒体资源均在入口执行显式校验、有限值检查与脱敏兜底。
- **内部可信模块遵循契约**：内部通过不可变 dataclass、清晰类型签名与只读共享（如 `RuntimeConfig`、`ToolRegistry.definitions()`、`RequestTargets`）协作，避免层层重复校验与防御性复制。
- **避免不必要的抽象**：仅为已有真实需求建模，不提前引入工厂、空壳接口或过度包装。
- **基础设施解耦上层业务**：底层模块（如 `logging.py`、`core/events/`、`resources/`、`paths.py`）不硬编码上层角色业务。
- **保持控制流直观清晰**：优先显式数据流、小而内聚的函数，以及明确的错误与取消传播路径。

Ruff 目标版本为 `py314`，行宽 `88`，启用 `E4`、`E7`、`E9`、`F`、`I`、`UP`、`B` 规则集。

---

## `NapCatAPI` 调用组织

[`src/lunia/adapters/napcat/api/`](../src/lunia/adapters/napcat/api/) 按 6 个领域组织了 **103 个公开异步方法**（另含 5 个以下划线开头的协议方法，共 108 个），各分类对象共享同一个 `NapCatClient`。调用未封装的接口可直接使用 `client.call_api(action, params)`。

```python
from lunia.adapters.napcat.api import NapCatAPI

api = NapCatAPI(client)  # 复用已有的 NapCatClient
await api.message.send_group_msg(group_id="群号", message="你好")
await api.group.get_group_member_info(group_id="群号", user_id="用户QQ")
await api.user.get_stranger_info(user_id="用户QQ")
```

| 分类 | 公开方法数 | 范围 |
| --- | ---: | --- |
| `message` | 16 | 消息发送、单条读取、合并转发读取、撤回、历史与戳一戳 |
| `group` | 47 | 群资料、成员查询、群管理、相册、待办及群组扩展 |
| `user` | 15 | 陌生人资料、好友、备注、点赞与用户扩展 |
| `file` | 14 | 文件和媒体信息、上传下载与群文件管理 |
| `system` | 9 | 登录信息、状态、版本、能力检查与链接安全检查 |
| `extensions` | 2 | `ocr_image` 与 `handle_quick_operation` |

> 上述封装参考 NapCat 4.15.1 文档整理；当前角色运行时主链路实际仅按需通过 Provider 调用其中核心查询与行动端点（如 `send_msg`、`delete_msg`、`send_poke`、`get_msg`、`get_forward_msg`、`get_group_info`、`get_group_member_info`、`get_stranger_info`），其余端点尚未逐一实机验证，可用性取决于所连接 NapCat 版本与账号权限。

---

## 自动化测试

`pytest` 默认收集 `tests/` 下所有 `test_*.py`（自动排除 `tests/manual/`）。所有自动化测试均完全离线运行，使用本地替身模拟 WebSocket 与 HTTP SSE，无需真实 QQ 账号或模型 API Key。

| 目录 / 文件 | 覆盖范围 |
| --- | --- |
| `tests/test_config.py` | `config.example.yaml` 校验、多 Provider/禁用开关/模型别名、提示词文件与旧内联兼容、`pacing`/`quotes`/`forwards`/`injections` 边界与密钥脱敏 |
| `tests/test_home.py` | `Lunia Home` 路径解析优先级（`--home` / `LUNIA_HOME` / `~/.lunia`）、初始化、端口文件与 `runtime.lock` 排他锁 |
| `tests/test_web_auth.py` | Argon2id 单管理员凭据、持久会话摘要、限流、改密与 CLI 重置撤销事务 |
| `tests/test_distribution.py` | `build_backend.copy_ui` 资产校验、软链拒绝、许可检查与隔离打包行为 |
| `tests/test_xmlite.py` | XMLite 流式增量解析、`<speech>` 内嵌 `<reply>`/`<at>`、`<recall>`、`<poke>`、`<perceive>`、`<observation>` 与诊断规则 |
| `tests/actor/` | 持续感知、增量上下文、触发合并、图片感知与重看、多层引用与补取、合并转发、短索引、自然节奏、目标消歧与反馈确认/隔离 |
| `tests/adapters/napcat/` | 分类 API 路由、入站解析（含 `message_sent` 与戳一戳）、出站编码与账号校验、Provider 能力与发送回流 |
| `tests/core/` | 事件总线与关键预留、编解码、投递轨迹、SQLite `HistoryStore`、TTL/LRU 缓存、`ActionRouter` 与日志路由 |
| `tests/formatters/` | 角色视角与终端观测纯字符串格式化、位置前缀、消息段与撤回展示 |
| `tests/harness/` | `PromptInjection`（含 D0 深度注入与边界保护）、`ConvService`、`HarnessEngine` 工具循环与 `SessionStore` 并发锁 |
| `tests/llm/` | `LLMManager` 路由与参数合并、OpenAI 兼容协议转换、多模态图片编码、输入规模统计、`GeneratorExit` 中断状态与流聚合 |
| `tests/resolvers/` | 共享 `resolve_event()` 不可变副本隔离、负缓存哨兵与并发防覆盖 |
| `tests/resources/` | `ResourceStore` 配额/超时保护、SQLite 元数据持久化、本地 `blobs/` 落盘、重开恢复与并发关闭 |
| `tests/tools/` | `ToolRegistry` Draft 2020-12 Schema 校验隔离与 `ToolExecutor` 白名单/有限值 JSON/超时与取消传播 |
| `tests/integration/` | CLI 两阶段 `Ctrl+C` 与管理服务停机闭环、`Application` 子进程监督与 IPC、`Settings` 配置/密钥/提示词读写、实时日志与轮次追踪接口及全链路运行回归 |

可按目录单独运行局部回归，例如：

```powershell
uv run pytest tests/test_home.py tests/test_web_auth.py tests/integration/test_management.py
```

---

## 手动联调与验收脚本

`tests/manual/` 提供独立联调与发行验收脚本，需显式运行并按需设置环境变量：

| 命令 | 所需环境变量 | 用途 |
| --- | --- | --- |
| `uv run python tests/manual/verify_distribution.py <wheel>` | 无 | 隔离安装本地 wheel 并验证静态资源、登录、子进程与重装保留 |
| `uv run python -m tests.manual.napcat_connection` | `NAPCAT_TOKEN` | 检查 NapCat 连接并调用 `get_login_info` |
| `uv run python -m tests.manual.napcat_events` | `NAPCAT_TOKEN` | 查看 `NapCatAdapter` 与 `EventBus` 实时上报与解析诊断 |
| `uv run python -m tests.manual.chat_ui` | `NAPCAT_TOKEN` | 直接在终端格式化显示原始聊天事件（不经缓存补查） |
| `uv run python -m tests.manual.napcat_cli` | `NAPCAT_TOKEN`（可选 `NAPCAT_URL`） | 交互式调用 `NapCatAPI` 公开异步方法（写操作含二次确认） |
| `uv run python -m tests.manual.harness_chat` | `DEEPSEEK_API_KEY` | 终端多轮文本对话联调（输入 `/exit` 退出） |
| `uv run python -m tests.manual.vision_chat` | `VISION_BASE_URL`、`VISION_API_KEY`、`VISION_MODEL` | 终端图片多模态多轮联调（输入本地路径或可信图片 URL） |
| `uv run python scripts/probe_usage.py <A\|B\|C> --live` | `LUNIA_PROBE_BASE_URL`、`LUNIA_PROBE_MODEL`、`LUNIA_PROBE_API_KEY` | 独立流中断用量对照实验（仅手动传 `--live` 启用；C 组可能产生额外计费） |
| `uv run python -m tests.manual.tool_chat` | `TOOL_BASE_URL`、`TOOL_API_KEY`、`TOOL_MODEL` | 非流式 Native Tool Calling 工具循环联调 |
| `uv run python -m tests.manual.stream_chat` | `STREAM_BASE_URL`、`STREAM_API_KEY`、`STREAM_MODEL` | 流式逐字输出与流式工具循环联调 |

> 手动联调脚本默认连接的本地地址见对应脚本顶部常量（部分 NapCat 联调脚本默认 `ws://127.0.0.1:3799`，与 `config.example.yaml` 的 `ws://127.0.0.1:13799` 不同）。`vision_chat.py` 仅面向本机开发者测试，请只传入可信 URL 与本地图片路径。
