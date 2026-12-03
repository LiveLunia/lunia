# 开发指南

## 环境与命令

项目使用 Python 3.13 和 `uv`，版本与依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。运行依赖为 `httpx`、`jsonschema`、`openai` 和 `websockets`，开发依赖包含 `pytest` 和 `ruff`。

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
| `STREAM_BASE_URL` / `STREAM_API_KEY` / `STREAM_MODEL` | `tests.manual.stream_chat` 从进程环境变量读取，用于配置支持流式工具调用的 OpenAI 兼容端点、密钥与模型 ID |
| `LUNIA_FILE_LOG` | 默认启用并写入 `logs/lunia.log`（`DEBUG` 级）；仅当显式设为 `0` 时关闭文件日志 |
| `LUNIA_DEBUG` | 默认关闭。设为 `1` 时控制台输出 `DEBUG` 日志，并开启各模块通过 `get_opt_in_debug_logger()` 声明的详细调试日志（如完整 LLM 请求、非流式响应、流式聚合响应与图片元信息；启用文件日志时也会写入 `logs/lunia.log`） |
| Runtime 的 WebSocket 地址 | 固定为 `ws://127.0.0.1:3799`，不读取 `NAPCAT_URL` |
| Runtime 的 LLM 与 Harness 配置 | 固定注册 `deepseek` Provider（`https://api.deepseek.com`）、`chat` 别名（`model_id="deepseek-flash"`）、默认系统提示词与 `max_turns=20` 的 `ConvService` |
| `tests.manual.napcat_cli` 的 `NAPCAT_URL` | 支持通过环境变量覆盖，默认 `ws://127.0.0.1:3799` |
| 其余手动 NapCat 联调脚本地址 | 固定为 `ws://127.0.0.1:3799`（仅需要 `NAPCAT_TOKEN`） |
| `.env` / `.env.example` | `.env.example` 已列出 `LUNIA_FILE_LOG` 与 `LUNIA_DEBUG` 说明；程序本身不自动加载 `.env`，普通 PowerShell 需显式设置环境变量 |
| VS Code 终端 | `.vscode/settings.json` 启用了 `python.terminal.useEnvFile`，仅对 VS Code 集成终端有效 |

### 调试日志能力

日志配置位于 [`core/logging.py`](../src/lunia/core/logging.py)，OpenAI 协议日志位于 [`llm/protocols/openai.py`](../src/lunia/llm/protocols/openai.py)，流式聚合响应调试日志位于 [`harness/engine.py`](../src/lunia/harness/engine.py)：

- **按需调试机制（`get_opt_in_debug_logger`）**：底层日志系统通过记录属性 `lunia_debug_only` 过滤详细调试日志，由上层模块自行声明，不在 `core/logging.py` 中硬编码具体业务模块名。
- **常规模式（未设 `LUNIA_DEBUG=1`）**下，控制台输出 `INFO` 及以上日志，`logs/lunia.log` 也记录普通 `DEBUG` 日志（例如 NapCat 解析结果），但过滤 `lunia_debug_only` 日志。LLM 非流式与流式请求均在 `INFO` 级记录模型、实际响应模型、`finish_reason`、`Usage` 与耗时摘要。
- **调试模式（`LUNIA_DEBUG=1`）**：控制台与日志文件（未设 `LUNIA_FILE_LOG=0` 时）均输出：
  - 每张图片资源的 `resource_id`、`source` 类型、`location`（URL 或本地路径）与 `mime_type`。
  - 格式化后的 Chat Completions 请求（流式请求附带 `stream: true` 与 `stream_options: {"include_usage": true}`），包括完整工具定义和 JSON Schema、历史 Assistant 工具调用、回填的 Tool 消息及对应 `tool_call_id`。图片 Data URL 的 Base64 超过 64 字符时显示前 64 字符及原始长度。
  - 非流式响应的完整文本、`finish_reason` 和原始工具调用字段，以及流式路径经 `StreamAggregator` 聚合后的完整 `LLMResponse`（由 `lunia.harness.engine` 输出）。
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

## 工程编码约定

日常开发与模块演进遵循以下原则（详见[架构说明 · 工程原则](architecture.md#工程原则)）：

- **外部输入严格校验**：在平台报文、模型输出、工具参数、JSON Schema 和外部资源入口完成合法性检查与脱敏处理。
- **内部可信模块遵循接口契约**：通过不可变 dataclass、清晰类型签名与只读共享（如 `ToolRegistry.definitions()`）协作，避免层层重复校验和无意义的防御性复制。
- **避免不必要的抽象**：仅为已有真实需求建模，不提前引入工厂、过度包装或空壳接口。
- **底层基础设施不硬编码上层模块**：如 `core/logging.py` 通过 `get_opt_in_debug_logger()` 解耦模块调试过滤。
- **保持核心代码直观可读**：优先显式数据流、小而内聚的函数和清晰的错误/取消传播路径。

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
| `tests/core/test_logging.py` | `LUNIA_FILE_LOG`、`LUNIA_DEBUG` 与 `get_opt_in_debug_logger()` 组合下的控制台与文件日志过滤行为 |
| `tests/harness/` | 工具顺序执行与回填、授权、最大模型步数、Usage 累计、`complete` / `stream` 双路径整轮 Turn 裁剪、失败和取消时的历史保留、同会话串行与跨会话并发 |
| `tests/llm/` | `LLMManager` 关闭、模型路由与异常传播，工具定义及调用结果往返、异常协议字段与响应元数据，OpenAI 多模态图片转换、MIME 校验、File 输入拒绝与调试日志 Base64 截断 |
| `tests/tools/` | `ToolRegistry` 名称与 Draft 2020-12 Schema 校验、深拷贝隔离与只读共享；`ToolExecutor` 授权优先、有限数值 JSON 解析、Schema 校验、超时副作用边界、异常脱敏与外部取消传播 |
| `tests/resources/` | `ResourceStore` 轻量登记、参数校验、条目/体积/内存上限、`URLSource` 流式下载与双层超时/禁重定向、并发信号量与取消释放、幂等关闭及排队复检 |
| `tests/resolvers/` | 名称补全、缓存回退与事件副本 |
| `tests/integration/` | 群聊/私聊多轮离线回复链路（含 `message_sent`）、`Runtime` 排空顺序与资源释放，以及 `test_streaming.py`（端到端 SSE 模拟、交错 `ToolCallDelta` 聚合、流关闭清理、回调异常/断流/取消中断回滚与 `StreamAggregator` 校验） |
| `tests/manual/` | 需要显式运行的真实 NapCat、Harness 多轮对话、视觉模型、工具调用与流式对话联调脚本 |

可以按目录单独跑某块测试，例如 `uv run pytest tests/tools tests/harness tests/llm tests/integration/test_streaming.py`。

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
| `uv run --with tzdata python -m tests.manual.tool_chat` | `TOOL_BASE_URL`、`TOOL_API_KEY`、`TOOL_MODEL` | 通过 `ConvService` 多轮联调 `HarnessEngine` 的 `get_time` 工具执行、结果回填与 Turn 提交（输入 `/exit` 退出） |
| `uv run --with tzdata python -m tests.manual.stream_chat` | `STREAM_BASE_URL`、`STREAM_API_KEY`、`STREAM_MODEL` | 通过 `ConvService.chat(..., stream=True, on_event=...)` 联调流式逐字输出、流式工具调用循环、首增量耗时与整轮累计 Usage（输入 `/exit` 退出） |
| `uv run python -m lunia.core.runtime` | `NAPCAT_TOKEN`、`DEEPSEEK_API_KEY`、`TEST_QQ` | 联调 QQ → Harness 多轮文本对话 → QQ 的完整链路 |

在 `napcat_cli` 中按 `分类.方法名` 调用接口，例如 `message.get_msg`、`group.get_group_info`、`user.get_stranger_info`。由于封装包含发消息、修改群资料等写操作，除内置只读列表外的接口在执行前都会弹出二次确认。

### 工具调用与流式联调

1. **非流式工具调用（`tests.manual.tool_chat`）**：在当前 PowerShell 终端设置 `TOOL_BASE_URL`、`TOOL_API_KEY` 和 `TOOL_MODEL`，运行 `uv run --with tzdata python -m tests.manual.tool_chat`（`--with tzdata` 提供 Windows 所需的 IANA 时区数据）。输入「请用工具查询 `Asia/Shanghai` 现在几点」并追问「同一时刻纽约是几点」，`HarnessEngine` 自动执行工具并回填结果（每轮最多调用模型 8 次），输出工具调用、回填结果、最终响应、本轮累计 Usage、本轮消息角色顺序和 Session Turn 数。
2. **流式多轮与工具调用（`tests.manual.stream_chat`）**：设置 `STREAM_BASE_URL`、`STREAM_API_KEY` 和 `STREAM_MODEL`（需支持流式工具调用），运行 `uv run --with tzdata python -m tests.manual.stream_chat`。脚本通过 `StreamHandler` 实时打印 `TextDelta` 增量文本、展示 `get_time` 工具执行过程，并在每轮完成后输出首个文本增量耗时、文本增量计数、整轮耗时与累计 Usage（本轮累计 Usage 取决于 Provider 是否在每步返回用量）。需要查看完整请求和流式聚合响应时可设置 `$env:LUNIA_DEBUG = '1'`。

### 真实 API 联调验证记录

- **多轮文本与视觉多模态联调（2026-11-29，`LUNIA_DEBUG=1`）**：
  - 通过 OpenAI 兼容接口（`deepseek-flash`）完成连续多轮文本对话，确认 `ConvService` 正确携带历史、`SessionStore` 维持上下文连贯且 `Usage` 与耗时正常记录。
  - 通过 `vision_chat.py` 验证本地 PNG（`FileSource` 按需读取并 Base64 编码，约 4.3 MB Base64 在调试日志中截断至 64 字符并打印原始长度）与远程 WebP（`URLSource` 直传不下载）的多轮读图与追问。
- **Native Tool Calling、Harness 工具循环与 Streaming 联调（2026-12-04）**：
  - 通过真实 OpenAI 兼容 API 完成 `tool_chat.py` 与 `stream_chat.py` 联调，验证了工具定义下发、多步顺序工具执行与结果回填、完整 `Turn` 提交、流式 `TextDelta` / `ToolCallDelta` / `StreamEnd` 增量聚合与实时回调，以及整轮 `Usage` 累计行为。

> 注意：`vision_chat.py` 仅用于本机联调，当前 `ResourceStore` 尚未实现 SSRF IP/域名校验和本地路径白名单，联调时请只传入可信 URL 与本地图片路径。

相关文档：[架构说明](architecture.md) · [事件说明](events.md) · [更新日志](../CHANGELOG.md)
