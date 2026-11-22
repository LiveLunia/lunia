# 开发指南

## 环境与命令

项目使用 Python 3.13 和 `uv`，版本与依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。运行依赖为 `websockets` 和 `openai`，开发依赖包含 `pytest` 和 `ruff`。

在普通本机 PowerShell 中安装锁定依赖并验证入口：

```powershell
uv sync --locked
uv run python --version
uv run lunia
```

`uv sync` 默认安装 `dev` 依赖组。`uv run lunia` 和 `uv run python -m lunia` 都会走到初始化占位入口，只打印提示并退出；运行 QQ + LLM 对话演示请使用：

```powershell
uv run python -m lunia.core.runtime
```

启动前需要本机运行已登录的 NapCat，开启 WebSocket 服务并将消息上报格式设为消息段数组，同时在当前终端设置 `NAPCAT_TOKEN`、`DEEPSEEK_API_KEY` 和 `TEST_QQ`。输入示例见 [README 快速开始](../README.md#环境要求与快速开始)。

## 当前配置行为

| 配置或入口 | 实际行为 |
| --- | --- |
| `NAPCAT_TOKEN` | Runtime 和所有手动 NapCat 联调脚本从进程环境变量读取 |
| `DEEPSEEK_API_KEY` | Runtime 启动入口从进程环境变量读取，传给 LLM 配置 |
| `TEST_QQ` | Runtime 启动入口从进程环境变量读取，作为 `ChatDemo` 的私聊白名单 |
| Runtime 的 WebSocket 地址 | 固定为 `ws://127.0.0.1:3799`，不读取 `NAPCAT_URL` |
| Runtime 的 LLM 配置 | 固定注册 `deepseek` Provider（`https://api.deepseek.com`）和 `chat` 别名（当前代码写为 `model_id="deepseek-flash"`） |
| `tests.manual.napcat_cli` 的 `NAPCAT_URL` | 支持通过环境变量覆盖，默认 `ws://127.0.0.1:3799` |
| 其余手动联调脚本地址 | 固定为 `ws://127.0.0.1:3799`（仅需要 `NAPCAT_TOKEN`） |
| `.env` / `.env.example` | 代码里没有自动加载 `.env` 的逻辑；示例文件暂未列出配置项 |
| VS Code 终端 | `.vscode/settings.json` 启用了 `python.terminal.useEnvFile`，仅对 VS Code 集成终端有效，普通 PowerShell 仍需手动设置环境变量 |

运行 `lunia.core.runtime` 后：

- 所有聊天事件由 `log_chat_event` 补全名称后输出到终端和 `logs/lunia.log`。
- `ChatDemo` 响应群聊中包含 `lunia`（不区分大小写）的文本，以及私聊中来自 `TEST_QQ` 的文本，发起单轮 LLM 补全并通过 `ActionRouter` 回复（演示使用模型默认输出上限；若显式传入 `LLMRequest.max_tokens` 会透传给接口）。
- 收到其他用户戳一戳时，`reply_to_poke` 通过 `ActionRouter` 发回一个戳一戳。

按 `Ctrl+C` 停止。Runtime 会先停收新上报，排空总线与消费者邮箱（如果队列里还有在途回复，会等模型请求完成），再关闭 NapCat 连接和 LLM 客户端。

## API 调用组织

`NapCatAPI` 按 6 个功能领域组织了 108 个异步方法，各分类对象共享同一个 `NapCatClient`，不再提供扁平代理。需要调用未封装的接口时，也可以直接使用 `client.call_api(action, params)`。

```python
from lunia.adapters.napcat.api import NapCatAPI

api = NapCatAPI(client)  # 复用已有的 NapCatClient
await api.message.send_group_msg(group_id="测试群 ID", message="你好")
await api.group.get_group_member_info(group_id="测试群 ID", user_id="测试用户 ID")
await api.user.get_stranger_info(user_id="测试用户 ID")
```

| 分类 | 方法数 | 范围 |
| --- | ---: | --- |
| `message` | 17 | 消息发送、读取、历史、转发、已读与戳一戳 |
| `group` | 50 | 群资料、管理、相册、群待办及群组扩展 |
| `user` | 16 | 用户资料、好友、备注、点赞与用户扩展 |
| `file` | 14 | 文件和媒体信息、上传下载及群文件管理 |
| `system` | 9 | 系统信息、能力检查、状态及链接安全检查 |
| `extensions` | 2 | `ocr_image` 与跨领域的 `handle_quick_operation` |

这些接口参考 [NapCat Apifox](https://napcat.apifox.cn) 4.15.1 文档按实际用途归类（Go-CQHTTP 兼容接口和大部分扩展接口都并入对应领域，只把 OCR 和快速操作放在 `extensions`）。其中一部分参数别名和兼容字段按原文档保留，大多数接口尚未逐一做实机验证，实际可用性取决于所连接的 NapCat 版本和账号权限。流式、频道、QQ 空间等暂未用到，等有实际需求再补。

## 检查与测试

```powershell
uv run pytest
uv run pytest --collect-only -q
uv run ruff check .
uv run ruff format --check .
```

Ruff 目标版本为 Python 3.13，行宽 88，排除 `ref/`。pytest 默认收集 `tests/` 下 `test_*.py` 中的用例并跳过 `tests/manual/`；异步测试由同步测试函数通过 `asyncio.run()` 驱动，所有离线测试均使用替身，不需要真实 NapCat 或 LLM 环境变量。

| 目录 | 覆盖范围 |
| --- | --- |
| `tests/adapters/napcat/` | 108 个分类 API 的路由、参数和返回值，API 控制台交互，Parser、Provider 与平台异常转换 |
| `tests/core/actions/` | 按实例路由、Executor 能力匹配与异常传递 |
| `tests/core/events/` | Envelope 投递、FIFO、容量限制、分发隔离与关闭行为 |
| `tests/llm/` | 客户端复用与关闭、模型路由、请求参数与异常传播 |
| `tests/resolvers/` | 名称补全、缓存回退与事件副本 |
| `tests/integration/` | 群聊和私聊的完整离线回复链路，以及 Runtime 的排空与关闭顺序 |
| `tests/manual/` | 需要显式运行的真实 NapCat 联调脚本 |

可以按目录单独跑某块测试，例如 `uv run pytest tests/adapters/napcat`。

### 手动联调入口

手动联调脚本会连接真实 NapCat，运行前在终端设置 `NAPCAT_TOKEN`；运行 `lunia.core.runtime` 还需要 `DEEPSEEK_API_KEY` 和 `TEST_QQ`。

| 命令 | 用途 |
| --- | --- |
| `uv run python -m tests.manual.napcat_connection` | 建立连接后调用 `get_login_info`，顺便测试各等级日志输出 |
| `uv run python -m tests.manual.napcat_events` | 通过 `NapCatAdapter` 与 `EventBus` 持续接收上报，在 `logs/lunia.log` 的 `DEBUG` 日志中查看解析结果 |
| `uv run python -m tests.manual.chat_ui` | 用同步回调直接将原始聊天事件格式化输出到终端（不经过缓存和名称补查） |
| `uv run python -m tests.manual.napcat_cli` | 交互式调用 `NapCatAPI` 的 103 个公开异步方法（不包含 5 个以下划线开头的协议方法），支持 `list`、`help`、`exit` |
| `uv run python -m lunia.core.runtime` | 联调 QQ → DeepSeek → QQ 的完整对话链路 |

在 `napcat_cli` 中按 `分类.方法名` 调用接口，例如 `message.get_msg`、`group.get_group_info`、`user.get_stranger_info`。由于封装包含发消息、修改群资料等写操作，除内置只读列表外的接口在执行前都会弹出二次确认。

相关文档：[架构说明](architecture.md) · [事件说明](events.md) · [更新日志](../CHANGELOG.md)
