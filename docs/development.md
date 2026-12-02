# 开发指南

## 环境与命令

项目使用 Python 3.13 和 `uv`，版本与依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。运行依赖为 `httpx`、`openai` 和 `websockets`，开发依赖包含 `pytest` 和 `ruff`。

在普通本机 PowerShell 中安装锁定依赖并验证入口：

```powershell
uv sync --locked
uv run python --version
uv run lunia
```

`uv sync` 默认安装 `dev` 依赖组。`uv run lunia` 和 `uv run python -m lunia` 都会走到初始化占位入口，只打印提示并退出；运行 QQ + Harness 多轮对话演示请使用：

```powershell
uv run python -m lunia.core.runtime
```

启动前需要本机运行已登录的 NapCat，开启 WebSocket 服务并将消息上报格式设为消息段数组，同时在当前终端设置 `NAPCAT_TOKEN`、`DEEPSEEK_API_KEY` 和 `TEST_QQ`。输入示例见 [README 快速开始](../README.md#环境要求与快速开始)。

## 当前配置行为与调试日志

| 配置或入口 | 实际行为 |
| --- | --- |
| `NAPCAT_TOKEN` | Runtime 和所有手动 NapCat 联调脚本从进程环境变量读取 |
| `DEEPSEEK_API_KEY` | Runtime 启动入口和 `tests.manual.harness_chat` 从进程环境变量读取 |
| `TEST_QQ` | Runtime 启动入口从进程环境变量读取，作为 `ChatDemo` 的私聊白名单 |
| `VISION_BASE_URL` / `VISION_API_KEY` / `VISION_MODEL` | `tests.manual.vision_chat` 从进程环境变量读取，用于配置视觉模型的 OpenAI 兼容端点、密钥与模型 ID |
| `TOOL_BASE_URL` / `TOOL_API_KEY` / `TOOL_MODEL` | `tests.manual.tool_chat` 从进程环境变量读取，用于配置支持工具调用的 OpenAI 兼容端点、密钥与模型 ID |
| `LUNIA_FILE_LOG` | 默认启用并写入 `logs/lunia.log`（`DEBUG` 级）；仅当显式设为 `0` 时关闭文件日志 |
| `LUNIA_DEBUG` | 默认关闭；设为 `1` 时控制台输出提升为 `DEBUG` 级，同时将 `lunia.llm.protocols.openai` 提升至 `DEBUG` 级以输出完整 LLM 请求/响应与图片元信息（启用文件日志时也会写入 `logs/lunia.log`） |
| Runtime 的 WebSocket 地址 | 固定为 `ws://127.0.0.1:3799`，不读取 `NAPCAT_URL` |
| Runtime 的 LLM 与 Harness 配置 | 固定注册 `deepseek` Provider（`https://api.deepseek.com`）、`chat` 别名（`model_id="deepseek-flash"`）、默认系统提示词与 `max_turns=20` 的 `ConvService` |
| `tests.manual.napcat_cli` 的 `NAPCAT_URL` | 支持通过环境变量覆盖，默认 `ws://127.0.0.1:3799` |
| 其余手动 NapCat 联调脚本地址 | 固定为 `ws://127.0.0.1:3799`（仅需要 `NAPCAT_TOKEN`） |
| `.env` / `.env.example` | `.env.example` 已列出 `LUNIA_FILE_LOG` 与 `LUNIA_DEBUG` 说明；程序本身不自动加载 `.env`，普通 PowerShell 需显式设置环境变量 |
| VS Code 终端 | `.vscode/settings.json` 启用了 `python.terminal.useEnvFile`，仅对 VS Code 集成终端有效 |

### 调试日志能力

日志配置位于 [`core/logging.py`](../src/lunia/core/logging.py)，OpenAI 协议日志位于 [`llm/protocols/openai.py`](../src/lunia/llm/protocols/openai.py)：

- **常规模式（未设 `LUNIA_DEBUG=1`）**：控制台输出 `INFO` 及以上日志，`logs/lunia.log` 记录其他模块的 `DEBUG` 日志（例如 NapCat 解析结果），但 `lunia.llm.protocols.openai` 固定为 `INFO` 级——只记录模型名、实际响应模型、`Usage` 与耗时，不输出完整提示词和响应正文。
- **调试模式（`LUNIA_DEBUG=1`）**：控制台与日志文件（未设 `LUNIA_FILE_LOG=0` 时）均输出：
  - 每张图片资源的 `resource_id`、`source` 类型、`location`（URL 或本地路径）与 `mime_type`。
  - 格式化后的 Chat Completions 请求，包括完整工具定义和 JSON Schema、历史 Assistant 工具调用、回填的 Tool 消息及对应 `tool_call_id`。图片 Data URL 的 Base64 超过 64 字符时显示前 64 字符及原始长度。
  - 模型的完整文本、`finish_reason` 和工具调用的 ID、名称及原始 `arguments` 字符串。
  - 日志过程绝不记录 API Key 或 `Authorization` 请求头。

### Runtime 运行与退出行为

运行 `lunia.core.runtime` 后：

- 所有聊天事件由 `log_chat_event` 补全名称后输出到终端和 `logs/lunia.log`。
- `ChatDemo` 响应群聊中包含 `lunia`（不区分大小写）的文本，以及私聊中来自 `TEST_QQ` 的文本，按 `(adapter_id, conversation_type, conversation_id)` 经 `ConvService` 进行多轮文本对话并通过 `ActionRouter` 回复（当前仅提取 `TextSegment`，NapCat 图片资源尚未接入）。
- 收到其他用户戳一戳时，`reply_to_poke` 通过 `ActionRouter` 发回一个戳一戳。

按 `Ctrl+C` 停止。`Runtime` 会通过 `AsyncExitStack` 按依赖逆序清理：先停收新上报，排空总线与三路消费者邮箱（等待在途模型请求完成并发送），再依次关闭 NapCat 连接、`LLMManager` 客户端与 `ResourceStore`。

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

Ruff 目标版本为 Python 3.13，行宽 88，排除 `ref/`。pytest 默认收集 `tests/` 下 `test_*.py` 中的用例并跳过 `tests/manual/`。异步测试由同步测试函数通过 `asyncio.run()` 驱动，离线测试使用替身，无需真实 NapCat 或 LLM 环境变量。

| 目录 / 文件 | 覆盖范围 |
| --- | --- |
| `tests/adapters/napcat/` | 108 个分类 API 的路由、参数和返回值，API 控制台交互，Parser（含 `message_sent`）、Provider 与平台异常转换 |
| `tests/core/actions/` | 按实例路由、Executor 能力匹配与异常传递 |
| `tests/core/events/` | Envelope 投递、FIFO、容量限制、分发隔离与关闭行为 |
| `tests/core/test_logging.py` | `LUNIA_FILE_LOG` 与 `LUNIA_DEBUG` 组合下的控制台与文件日志输出行为 |
| `tests/harness/` | `SessionKey` 隔离、`SessionStore` 懒创建、`ConvService` 多轮历史拼接、整轮裁剪、失败/取消不污染历史、同会话加锁串行与跨会话并发 |
| `tests/llm/` | `LLMManager` 关闭、模型路由与异常传播，工具定义及调用结果往返、异常协议字段与响应元数据，OpenAI 多模态图片转换、MIME 校验、File 输入拒绝与调试日志 Base64 截断 |
| `tests/resources/` | `ResourceStore` 轻量登记、参数校验、条目/体积/内存上限、`URLSource` 流式下载与双层超时/禁重定向、并发信号量与取消释放、幂等关闭及排队复检 |
| `tests/resolvers/` | 名称补全、缓存回退与事件副本 |
| `tests/integration/` | 群聊和私聊的多轮离线回复链路（含 `message_sent`），以及 `Runtime` 的排空顺序与 `LLMManager`/`ResourceStore` 释放保证 |
| `tests/manual/` | 需要显式运行的真实 NapCat、Harness 多轮对话、视觉模型与工具调用联调脚本 |

可以按目录单独跑某块测试，例如 `uv run pytest tests/harness tests/resources tests/llm`。

## 手动联调入口

手动联调脚本位于 `tests/manual/`，需显式通过 `python -m` 运行。NapCat 相关脚本需要设置 `NAPCAT_TOKEN`；终端多轮对话脚本不需要 NapCat。

| 命令 | 所需环境变量 | 用途 |
| --- | --- | --- |
| `uv run python -m tests.manual.napcat_connection` | `NAPCAT_TOKEN` | 建立连接后调用 `get_login_info`，顺便测试各等级日志输出 |
| `uv run python -m tests.manual.napcat_events` | `NAPCAT_TOKEN` | 通过 `NapCatAdapter` 与 `EventBus` 持续接收上报，在 `logs/lunia.log` 的 `DEBUG` 日志中查看解析结果 |
| `uv run python -m tests.manual.chat_ui` | `NAPCAT_TOKEN` | 用同步回调直接将原始聊天事件格式化输出到终端（不经过缓存和名称补查） |
| `uv run python -m tests.manual.napcat_cli` | `NAPCAT_TOKEN`（可选 `NAPCAT_URL`） | 交互式调用 `NapCatAPI` 的 103 个公开异步方法（不包含 5 个以下划线开头的协议方法），支持 `list`、`help`、`exit` |
| `uv run python -m tests.manual.harness_chat` | `DEEPSEEK_API_KEY` | 终端多轮纯文本联调，直接验证 `ConvService` + `HarnessEngine` + `SessionStore` + `LLMManager` + `ResourceStore`（`max_turns=10`，输入 `/exit` 退出） |
| `uv run python -m tests.manual.vision_chat` | `VISION_BASE_URL`、`VISION_API_KEY`、`VISION_MODEL` | 终端多模态读图多轮联调，支持输入本地图片路径（`FileSource` + 自动推断 `image/*` MIME）或可信 HTTP(S) 图片 URL（`URLSource`），首轮附带 `ImagePart`，后续轮次继续文本追问（输入 `/exit` 退出） |
| `uv run --with tzdata python -m tests.manual.tool_chat` | `TOOL_BASE_URL`、`TOOL_API_KEY`、`TOOL_MODEL` | 使用 `get_time` 验证两次请求之间的工具调用、结果回填与文本回复（输入 `/exit` 退出） |
| `uv run python -m lunia.core.runtime` | `NAPCAT_TOKEN`、`DEEPSEEK_API_KEY`、`TEST_QQ` | 联调 QQ → Harness 多轮文本对话 → QQ 的完整链路 |

在 `napcat_cli` 中按 `分类.方法名` 调用接口，例如 `message.get_msg`、`group.get_group_info`、`user.get_stranger_info`。由于封装包含发消息、修改群资料等写操作，除内置只读列表外的接口在执行前都会弹出二次确认。

### 工具调用联调

在当前 PowerShell 终端设置 `TOOL_BASE_URL`（Chat Completions 的 API 基础地址）、`TOOL_API_KEY`（供应商密钥）和 `TOOL_MODEL`（支持函数工具调用的模型 ID），再运行 `uv run --with tzdata python -m tests.manual.tool_chat`。`--with tzdata` 为本次运行提供 Windows 上所需的 IANA 时区数据。需要查看协议日志时可设置 `$env:LUNIA_DEBUG = '1'`。

输入「请用工具查询 `Asia/Shanghai` 现在几点」。脚本会显示第一次响应和原始工具参数，读取指定时区的本机当前时间，再回填工具结果并显示第二次响应。每道题使用独立消息列表，最多发起两次模型请求。

### 当前真实多轮与视觉联调结果

基于 2026-11-29 的真实端点联调记录（`LUNIA_DEBUG=1`）：

- **真实多轮纯文本对话**：通过 OpenAI 兼容接口（`deepseek-flash`）完成连续多轮对话，确认 `ConvService` 正确携带上轮历史、`SessionStore` 维持上下文连贯，且 `Usage`（`input_tokens` / `output_tokens` / `total_tokens`）与耗时正常记录。
- **真实视觉模型读图（本地 PNG，`FileSource`）**：通过 `vision_chat.py` 登记本地 PNG 文件并按需读取为 `data:image/png;base64,...`，首轮成功识别图片内容；第二轮进行文本纠错追问时，历史中的 `ImagePart` 被正确复用，模型结合原图完成修正；调试日志将约 4.3 MB 的 Base64 数据自动截断至 64 字符并打印原始长度。
- **真实视觉模型读图（远程 WebP，`URLSource`）**：通过 `vision_chat.py` 登记远程 HTTPS WebP 图片（`mime_type=None`），协议层走 URL 直传路径（未在本地下载），首轮成功识别画面细节，第二轮文本交互正常衔接。

> 注意：`vision_chat.py` 仅用于本机联调，当前 `ResourceStore` 尚未实现 SSRF IP/域名校验和本地路径白名单，联调时请只传入可信 URL 与本地图片路径。

相关文档：[架构说明](architecture.md) · [事件说明](events.md) · [更新日志](../CHANGELOG.md)
