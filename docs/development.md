# 开发指南

本文档面向参与开发、排查问题或运行本地联调的贡献者，涵盖工程约定、常用检查命令、`NapCatAPI` 封装结构、自动化测试目录与手动联调脚本。

首次安装、完整 `config.yaml` 字段与调试日志开关请见 [安装、配置与调试日志](configuration.md) 与 [快速开始](../README.md#快速开始)。

相关文档：[架构说明](architecture.md) · [感知、资源与 XMLite 协议](perception-and-xmlite.md) · [事件说明](events.md) · [更新日志](../CHANGELOG.md)

## 环境与常用命令

项目要求 Python `3.14`（`>=3.14, <3.15`）与 `uv`，依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。

在 Windows PowerShell 中安装锁定依赖（默认含 `dev` 组）并运行质量检查：

```powershell
uv sync --locked
uv run python --version
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

启动完整运行时使用：

```powershell
uv run lunia
# 或
uv run python -m lunia
```

## 工程编码约定

日常开发与模块维护遵循以下原则：

- **外部边界严格校验**：配置文件、平台报文、XMLite 模型输出、工具参数、JSON Schema 与外部媒体资源均在入口执行显式校验、有限值检查与脱敏兜底。
- **内部可信模块遵循契约**：内部通过不可变 dataclass、清晰类型签名与只读共享（如 `RuntimeConfig`、`ToolRegistry.definitions()`、`RequestTargets`）协作，避免层层重复校验与防御性复制。
- **避免不必要的抽象**：仅为已有真实需求建模，不提前引入工厂、空壳接口或过度包装。
- **基础设施解耦上层业务**：底层模块（如 `logging.py`、`core/events/`、`resources/`）不硬编码上层角色业务。
- **保持控制流直观清晰**：优先显式数据流、小而内聚的函数，以及明确的错误与取消传播路径。

Ruff 目标版本为 `py314`，行宽 `88`，启用 `E4`、`E7`、`E9`、`F`、`I`、`UP`、`B` 规则集。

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

## 自动化测试

`pytest` 默认收集 `tests/` 下所有 `test_*.py`（自动排除 `tests/manual/`）。所有自动化测试均完全离线运行，使用本地替身模拟 WebSocket 与 HTTP SSE，无需真实 QQ 账号或模型 API Key。

| 目录 / 文件 | 覆盖范围 |
| --- | --- |
| `tests/test_config.py` | `config.example.yaml` 校验、多 Provider/模型别名、生成参数、`pacing`/`quotes`/`forwards`/`injections` 边界与密钥脱敏 |
| `tests/test_xmlite.py` | XMLite 流式增量解析、`<speech>` 内嵌 `<reply>`/`<at>`、`<recall>`、`<poke>`、`<perceive>`、`<observation>` 与诊断规则 |
| `tests/actor/` | 持续感知、增量上下文、触发合并、图片感知与重看、多层引用与补取、合并转发、短索引、自然节奏、目标消歧与反馈确认/隔离 |
| `tests/adapters/napcat/` | 分类 API 路由、入站解析（含 `message_sent` 与戳一戳）、出站编码与账号校验、Provider 能力与发送回流 |
| `tests/core/` | 事件总线与关键预留、编解码、投递轨迹、SQLite `HistoryStore`、TTL/LRU 缓存、`ActionRouter` 与日志路由 |
| `tests/formatters/` | 角色视角与终端观测纯字符串格式化、位置前缀、消息段与撤回展示 |
| `tests/harness/` | `PromptInjection`（含 D0 深度注入与边界保护）、`ConvService`、`HarnessEngine` 工具循环与 `SessionStore` 并发锁 |
| `tests/llm/` | `LLMManager` 路由与参数合并、OpenAI 兼容协议转换、多模态图片编码、输入规模统计与流聚合 |
| `tests/resolvers/` | 共享 `resolve_event()` 不可变副本隔离、负缓存哨兵与并发防覆盖 |
| `tests/resources/` | `ResourceStore` 配额/超时保护、SQLite 元数据持久化、本地 `blobs/` 落盘、重开恢复与并发关闭 |
| `tests/tools/` | `ToolRegistry` Draft 2020-12 Schema 校验隔离与 `ToolExecutor` 白名单/有限值 JSON/超时与取消传播 |
| `tests/integration/` | 独立 CLI 子进程两阶段 `Ctrl+C` 中断闭环、`Runtime` 全链路启动/停机/排空与流式中断回归 |

可按目录单独运行局部回归，例如：

```powershell
uv run pytest tests/actor tests/test_xmlite.py tests/integration/test_cli.py
```

## 手动联调脚本

`tests/manual/` 提供独立联调脚本，用于分别验证 NapCat 连接、API 控制台与模型协议链路，需显式通过 `python -m` 启动并设置相应环境变量：

| 命令 | 所需环境变量 | 用途 |
| --- | --- | --- |
| `uv run python -m tests.manual.napcat_connection` | `NAPCAT_TOKEN` | 检查 NapCat 连接并调用 `get_login_info` |
| `uv run python -m tests.manual.napcat_events` | `NAPCAT_TOKEN` | 查看 `NapCatAdapter` 与 `EventBus` 实时上报与解析诊断 |
| `uv run python -m tests.manual.chat_ui` | `NAPCAT_TOKEN` | 直接在终端格式化显示原始聊天事件（不经缓存补查） |
| `uv run python -m tests.manual.napcat_cli` | `NAPCAT_TOKEN`（可选 `NAPCAT_URL`） | 交互式调用 `NapCatAPI` 公开异步方法（写操作含二次确认） |
| `uv run python -m tests.manual.harness_chat` | `DEEPSEEK_API_KEY` | 终端多轮文本对话联调（输入 `/exit` 退出） |
| `uv run python -m tests.manual.vision_chat` | `VISION_BASE_URL`、`VISION_API_KEY`、`VISION_MODEL` | 终端图片多模态多轮联调（输入本地路径或可信图片 URL） |
| `uv run --with tzdata python -m tests.manual.tool_chat` | `TOOL_BASE_URL`、`TOOL_API_KEY`、`TOOL_MODEL` | 非流式 Native Tool Calling 工具循环联调 |
| `uv run --with tzdata python -m tests.manual.stream_chat` | `STREAM_BASE_URL`、`STREAM_API_KEY`、`STREAM_MODEL` | 流式逐字输出与流式工具循环联调 |

> 手动联调脚本默认连接的本地地址见对应脚本顶部常量（部分 NapCat 联调脚本默认 `ws://127.0.0.1:3799`，与 `config.example.yaml` 的 `ws://127.0.0.1:13799` 不同）。`vision_chat.py` 仅面向本机开发者测试，请只传入可信 URL 与本地图片路径。
