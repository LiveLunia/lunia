# 开发指南

## 环境与命令

项目使用 Python 3.14 和 `uv`，版本与依赖约束以 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和 [.python-version](../.python-version) 为准。

在普通本机 PowerShell 中安装锁定依赖并检查 Python 版本：

```powershell
uv sync --locked
uv run python --version
```

`uv sync` 默认安装 `dev` 依赖组。`uv run lunia` 和 `uv run python -m lunia` 都会启动完整运行时并尝试连接 NapCat。启动前按示例准备项目根目录的 `config.yaml`，并设置配置指定的密钥环境变量。输入示例见 [README 快速开始](../README.md#环境要求与快速开始)。

## 最小 YAML 运行配置与调试日志

`src/lunia/config.py` 在启动时读取项目根目录的 `config.yaml`（UTF-8，支持 BOM），完成结构、类型、取值范围与跨节引用校验，收敛为不可变的 `RuntimeConfig`。配置错误会以 `ConfigError` 呈现，且报错信息与 `repr()` 均不泄漏环境变量密钥。

| 配置项或环境变量 | 实际行为 |
| --- | --- |
| `config.yaml` | 见 [config.example.yaml](../config.example.yaml)。包含 `napcat`（`adapter_id`、`url`、`token_env`）、`llm`（多 `providers` 与多 `models` 别名）、`harness.max_turns` 与 `actor`（`id`、`name`、`system_prompt`、`chat_model`、`response`） |
| `llm.models.<别名>.generation` | 可选模型级默认生成参数：`temperature`（0～2 或 `null`）、`max_tokens`（正整数或 `null`）、`reasoning_effort`（非空字符串或 `null`）。单次 `LLMRequest` 显式非 `None` 参数优先覆盖配置默认值；最终仍为 `None` 的字段通过 SDK `omit` 省略，交由远端 API 默认值决定 |
| `actor.id` / `actor.name` / `actor.system_prompt` | 构造 `ActorIdentity` 与 `Actor` 持有的系统提示词，后者每次请求以 `PromptInjection(position="system")` 交由 `ConvService` 动态拼装 |
| `actor.response` | `private_allowlist` 填入带引号的 QQ 号字符串列表（原 `TEST_QQ`），空列表关闭私聊回复；`group_trigger` 按子串匹配群消息纯文本，忽略大小写 |
| `NAPCAT_TOKEN` / `DEEPSEEK_API_KEY` | 示例配置中由 `token_env` / `api_key_env` 声明的进程环境变量名（仅允许无空白的可打印 ASCII）。手动 NapCat 脚本与 `tests.manual.harness_chat` 亦直接读取对应变量 |
| `VISION_BASE_URL` / `VISION_API_KEY` / `VISION_MODEL` | `tests.manual.vision_chat` 从进程环境变量读取，用于配置视觉模型的 OpenAI 兼容端点、密钥与模型 ID |
| `TOOL_BASE_URL` / `TOOL_API_KEY` / `TOOL_MODEL` | `tests.manual.tool_chat` 从进程环境变量读取，用于配置支持工具调用的 OpenAI 兼容端点、密钥与模型 ID |
| `STREAM_BASE_URL` / `STREAM_API_KEY` / `STREAM_MODEL` | `tests.manual.stream_chat` 从进程环境变量读取，用于配置支持流式工具调用的 OpenAI 兼容端点、密钥与模型 ID |
| `LUNIA_CONSOLE` | 默认 `mixed`。设为 `perception` 并启用文件日志时，终端只显示角色感知正文 |
| `LUNIA_FILE_LOG` | 默认启用工程日志文件 `logs/lunia.log`，仅 `0` 关闭 |
| `LUNIA_DEBUG` | 默认关闭，仅 `1` 开启按需调试，并将工程终端输出等级降至 `DEBUG` |
| `tests.manual.napcat_cli` 的 `NAPCAT_URL` | 支持通过环境变量覆盖，默认 `ws://127.0.0.1:3799`（其余手动 NapCat 脚本固定 `ws://127.0.0.1:3799`，示例 `config.example.yaml` 为 `ws://127.0.0.1:13799`） |
| `.env` / `.env.example` | 程序本身不自动加载 `.env`，普通 PowerShell 需显式设置进程环境变量；VS Code 集成终端因 `.vscode/settings.json` 启用 `python.terminal.useEnvFile` 可自动加载 `.env` |

> 参数支持情况及思考模式与工具调用的组合兼容性取决于具体远端 API 协议实现。

### 调试日志能力

排查一次角色响应时，可沿以下路径定位问题。

- **感知展示**由 `actor/perception.py` 在事件入库后调用 `format_actor_event`，复用 `formatters/ui.py` 的会话、名称和消息片段格式。内部 Observation 不在终端重复展示。
- **模型交互**由 `ResponseLoop` 标识轮次和感知续接。Actor 提供注入项，`ConvService.generate` 组装消息，`HarnessEngine` 逐步调用 `LLMManager`。最终请求和 SDK 解码文本以 OpenAI 兼容协议客户端为准。
- **指令处理**发生在 Harness 聚合流事件并回调 Actor 时。Actor 消费 `XMLiteParser.feed` 的结果并执行行为，正常结束或中断时由 `finish` 补充诊断。遇到 Perceive 可提前关闭流，同一分块内的余文仍属于模型输出。

[`lunia.logging`](../src/lunia/logging.py) 在启动时读取环境变量。角色感知 Handler 按 Logger 名称 `lunia.perception` 接收记录，以 `%(message)s` 输出到终端。工程终端与文件 Handler 排除该名称。文件以 UTF-8 追加写入。没有文件时，终端恢复工程输出，确保 `WARNING`、`ERROR` 和异常仍然可见。

| `LUNIA_CONSOLE` | `LUNIA_FILE_LOG` | `LUNIA_DEBUG` | 主终端 | `logs/lunia.log` |
| --- | --- | --- | --- | --- |
| `mixed` | 启用 | 关闭 | 感知正文、工程 `INFO+` | 工程 `DEBUG+`，过滤按需 `DEBUG` |
| `mixed` | 启用 | `1` | 感知正文、工程 `DEBUG+` | 工程 `DEBUG+` |
| `mixed` | `0` | 关闭 | 感知正文、工程 `INFO+` | 关闭 |
| `mixed` | `0` | `1` | 感知正文、工程 `DEBUG+` | 关闭 |
| `perception` | 启用 | 关闭 | 感知正文 | 工程 `DEBUG+`，过滤按需 `DEBUG` |
| `perception` | 启用 | `1` | 感知正文 | 工程 `DEBUG+` |
| `perception` | `0` | 关闭 | 感知正文、工程 `INFO+` | 关闭 |
| `perception` | `0` | `1` | 感知正文、工程 `DEBUG+` | 关闭 |

`LUNIA_CONSOLE` 的其他取值按 `mixed` 处理。启用文件日志时，如果文件无法打开，启动会报错。感知 Handler 仅负责终端展示，历史记录仍由各自的会话逻辑管理。

工程日志在 INFO 级保留每次调用的模型、完成原因、用量和耗时。以下两个开关默认关闭，均独立于 DEBUG。文件日志启用时，详细内容只写入对应文件。关闭文件日志后，显式启用的详细内容也会输出到终端。

- `LUNIA_LLM_RAW=1` 将最终消息、参数、图片元信息及 SDK 解码的响应写到 `logs/llm-raw.log`。每次请求结束时合并输出已收到的正文，包括提前关闭时的部分文本。未设置此变量时，仍可用 `LUNIA_LLM_PROMPT_CONTEXT=1` 和 `LUNIA_LLM_OUTPUT=1` 分别打开请求或响应。显式设为 `0` 可覆盖两个旧开关。
- `LUNIA_LLM_FORMATTED=1` 将 Actor 收到的 XMLite 指令、诊断、授权和行为结果写到 `logs/llm-formatted.log`。正文预览最多 160 个字符。直接调用模型时不经过 Actor，不产生此记录。

用 `request_id` 对照单次调用，用 `turn_id`、`step` 和 `continuation` 跟踪同一轮的感知续接。`interrupted` 表示提前关流，包括 Perceive 交接。`cancelled`、`timeout` 和 `failed` 分别表示取消、超时和失败。历史与感知加载过程跟踪由 `LUNIA_DEBUG=1` 开启。

启用任一详细通道后复用后台日志线程。队列积压达到 64 条时，跳过新增的详细记录并发出工程警告。文件可能包含系统提示词、私聊和工具数据。


#### 使用两个 PowerShell 终端

在项目根目录的第一个终端启动 Runtime。

```powershell
$env:LUNIA_CONSOLE = 'perception'
$env:LUNIA_FILE_LOG = '1'
uv run python -m lunia.core.runtime
```

文件创建后，在同一目录的第二个终端实时查看工程日志。

```powershell
Get-Content .\logs\lunia.log -Encoding UTF8 -Tail 50 -Wait
```

需要查看 LLM 详细调试时，在第一个终端启动前设置 `$env:LUNIA_LLM_OUTPUT = '1'`。在第二个终端执行 `Get-Content logs/llm-raw.log -Encoding utf8 -Tail 30 -Wait` 查看模型响应。

### Runtime 运行与退出行为

运行 `lunia.core.runtime` 后：

- `actor_consumer` 将聊天、戳一戳和撤回事件投递给 `Actor.handle()`，由 Actor 补全名称，并通过 `lunia.perception` 展示 `format_actor_event()` 的正文。
- 通过过滤的消息及指向自身的外部戳一戳登记待响应会话。单个响应任务调用 `ConvService.generate()`，按 XMLite 输出执行文字消息和戳一戳。生成期间外部事件仍可入库。

按 `Ctrl+C` 停止。Runtime 停收外部上报，在总线和感知消费者仍运行时排空已登记响应，再停止投递与感知，重置角色状态并释放历史库、连接及模型资源。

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

- **外部输入严格校验**：在配置加载、平台报文、模型输出、工具参数、JSON Schema 和外部资源入口完成合法性检查与脱敏处理。
- **内部可信模块遵循接口契约**：通过不可变 dataclass、清晰类型签名与只读共享（如 `RuntimeConfig`、`ToolRegistry.definitions()`）协作，避免层层重复校验和无意义的防御性复制。
- **避免不必要的抽象**：仅为已有真实需求建模，不提前引入工厂、过度包装或空壳接口。
- **底层基础设施不硬编码上层模块**：如 `lunia.logging` 通过 `get_opt_in_debug_logger()` 解耦模块调试过滤。
- **保持核心代码直观可读**：优先显式数据流、小而内聚的函数和清晰的错误/取消传播路径。

## 检查与测试

```powershell
uv run pytest
uv run pytest --collect-only -q
uv run ruff check .
uv run ruff format --check .
```

Ruff 目标版本为 Python 3.14，行宽 88，排除 `ref/`。pytest 默认收集 `tests/` 下 `test_*.py` 中的用例并跳过 `tests/manual/`。异步测试由同步测试函数通过 `asyncio.run()` 驱动，离线测试使用替身，无需真实 NapCat 或 LLM 环境变量。

| 目录 / 文件 | 覆盖范围 |
| --- | --- |
| `tests/test_config.py` | `config.example.yaml` 与多 Provider/模型别名加载、默认生成参数校验、非法字段与缺失密钥错误脱敏、`main()` 缺失配置退出 |
| `tests/actor/` | `Actor` 生命周期、`Activity` 与 `Focus` 跨轮保持与切换、自身事件过滤、私聊白名单与非文本消息、群关键词触发、持续感知、触发合并、反馈确认、私聊和群聊戳一戳、`PromptInjection` 传入与故障隔离 |
| `tests/formatters/` | `format_actor_event` 与 `format_chat_event` 的平台名称、位置前缀、角色视角（`你` / `自己`）、回复占位与撤回格式 |
| `tests/adapters/napcat/` | 108 个分类 API 路由与参数、Parser（含 `message_sent` 与私聊戳一戳）、Provider（含 `NapCatConversationProvider` 与发送回流）及平台异常转换 |
| `tests/core/` | Action 路由与执行、事件总线与消费、TTL/LRU 缓存，以及日志环境变量组合与异常路由 |
| `tests/harness/` | `ConvService` 动态 `PromptInjection(system)` 拼装、深度位置 `NotImplementedError`、`user` 角色校验、工具循环与 `Usage` 累计、`complete`/`stream` 整轮 Turn 裁剪、失败和取消保护、同会话串行与跨会话并发 |
| `tests/llm/` | `LLMManager` 别名路由、模型级默认生成参数合并与关闭，OpenAI 兼容协议可选参数 `omit` 透传、工具配对、多模态图片转换与调试预览脱敏 |
| `tests/tools/` | `ToolRegistry` Draft 2020-12 Schema 校验与深拷贝隔离；`ToolExecutor` 授权优先、有限数值 JSON 解析、超时副作用边界、异常脱敏与取消传播 |
| `tests/resources/` | `ResourceStore` 轻量登记、容量/内存上限、`URLSource` 流式下载与双层超时/禁重定向、并发信号量与幂等关闭 |
| `tests/resolvers/` | 共享 `resolve_event()` 路由与不可变副本隔离、`UserNameResolver` / `ConversationResolver` 缓存回退、负缓存哨兵、并发写竞争保护与 TTL 过期重查 |
| `tests/integration/` | `Runtime` 离线事件流、Actor 感知输出、自身回流、排空与资源释放，以及 SSE 模拟、工具增量聚合与中断回滚 |
| `tests/manual/` | 需要显式运行的真实 NapCat、Harness 多轮对话、视觉模型、工具调用与流式对话联调脚本 |

可以按目录单独跑某块测试，例如 `uv run pytest tests/actor tests/formatters tests/resolvers tests/test_config.py`。

## 手动联调入口

手动联调脚本位于 `tests/manual/`，需显式通过 `python -m` 运行。NapCat 相关脚本需要设置 `NAPCAT_TOKEN`；终端多轮对话脚本不需要 NapCat（现均通过 `PromptInjection` 向 `ConvService.chat()` 传入系统提示词）。

| 命令 | 所需环境变量 | 用途 |
| --- | --- | --- |
| `uv run python -m tests.manual.napcat_connection` | `NAPCAT_TOKEN` | 建立连接后调用 `get_login_info`，顺便测试各等级日志输出 |
| `uv run python -m tests.manual.napcat_events` | `NAPCAT_TOKEN` | 通过 `NapCatAdapter` 与 `EventBus` 持续接收上报，查看连接和解析诊断 |
| `uv run python -m tests.manual.chat_ui` | `NAPCAT_TOKEN` | 用同步回调直接将原始聊天事件格式化输出到终端（不经过缓存和名称补查） |
| `uv run python -m tests.manual.napcat_cli` | `NAPCAT_TOKEN`（可选 `NAPCAT_URL`） | 交互式调用 `NapCatAPI` 的 103 个公开异步方法（不包含 5 个以下划线开头的协议方法），支持 `list`、`help`、`exit` |
| `uv run python -m tests.manual.harness_chat` | `DEEPSEEK_API_KEY` | 终端多轮纯文本联调，直接验证 `ConvService`（`PromptInjection`）+ `HarnessEngine` + `SessionStore` + `LLMManager` + `ResourceStore`（`max_turns=10`，输入 `/exit` 退出） |
| `uv run python -m tests.manual.vision_chat` | `VISION_BASE_URL`、`VISION_API_KEY`、`VISION_MODEL` | 终端多模态读图多轮联调，支持输入本地图片路径（`FileSource` + 自动推断 `image/*` MIME）或可信 HTTP(S) 图片 URL（`URLSource`），首轮附带 `ImagePart`，后续轮次继续文本追问（输入 `/exit` 退出） |
| `uv run --with tzdata python -m tests.manual.tool_chat` | `TOOL_BASE_URL`、`TOOL_API_KEY`、`TOOL_MODEL` | 通过 `ConvService` 多轮联调 `HarnessEngine` 的 `get_time` 工具执行、结果回填与 Turn 提交（输入 `/exit` 退出） |
| `uv run --with tzdata python -m tests.manual.stream_chat` | `STREAM_BASE_URL`、`STREAM_API_KEY`、`STREAM_MODEL` | 通过 `ConvService.chat(..., stream=True, on_event=...)` 联调流式逐字输出、流式工具调用循环、首增量耗时与整轮累计 Usage（输入 `/exit` 退出） |
| `uv run python -m lunia.core.runtime` | `config.yaml` 指定的密钥变量 | 联调 QQ → `Actor` → `Harness` → `ActionRouter` 的完整运行时闭环 |

在 `napcat_cli` 中按 `分类.方法名` 调用接口，例如 `message.get_msg`、`group.get_group_info`、`user.get_stranger_info`。由于封装包含发消息、修改群资料等写操作，除内置只读列表外的接口在执行前都会弹出二次确认。

### 工具调用与流式联调

1. **非流式工具调用（`tests.manual.tool_chat`）**：在当前 PowerShell 终端设置 `TOOL_BASE_URL`、`TOOL_API_KEY` 和 `TOOL_MODEL`，运行 `uv run --with tzdata python -m tests.manual.tool_chat`（`--with tzdata` 提供 Windows 所需的 IANA 时区数据）。输入「请用工具查询 `Asia/Shanghai` 现在几点」并追问「同一时刻纽约是几点」，`HarnessEngine` 自动执行工具并回填结果（每轮最多调用模型 8 次），输出工具调用、回填结果、最终响应、本轮累计 Usage、本轮消息角色顺序和 Session Turn 数。
2. **流式多轮与工具调用（`tests.manual.stream_chat`）**：设置 `STREAM_BASE_URL`、`STREAM_API_KEY` 和 `STREAM_MODEL`（需支持流式工具调用），运行 `uv run --with tzdata python -m tests.manual.stream_chat`。脚本通过 `StreamHandler` 实时打印 `TextDelta` 增量文本、展示 `get_time` 工具执行过程，并在每轮完成后输出首个文本增量耗时、文本增量计数、整轮耗时与累计 Usage（本轮累计 Usage 取决于 Provider 是否在每步返回用量）。查看完整请求和合并后的响应时可同时开启 `LUNIA_LLM_PROMPT_CONTEXT` 和 `LUNIA_LLM_OUTPUT`。

### 真实 API 联调验证记录

- **多轮文本与视觉多模态联调（2026-11-29，`LUNIA_DEBUG=1`）**：
  - 通过 OpenAI 兼容接口（`deepseek-flash`）完成连续多轮文本对话，确认 `ConvService` 正确携带历史、`SessionStore` 维持上下文连贯且 `Usage` 与耗时正常记录。
  - 通过 `vision_chat.py` 验证本地 PNG（`FileSource` 按需读取并 Base64 编码，日志只展示资源 ID、类型和大小）与远程 WebP的多轮读图与追问。
- **Native Tool Calling、Harness 工具循环与 Streaming 联调（2026-12-04）**：
  - 通过真实 OpenAI 兼容 API 完成 `tool_chat.py` 与 `stream_chat.py` 联调，验证了工具定义下发、多步顺序工具执行与结果回填、完整 `Turn` 提交、流式 `TextDelta` / `ToolCallDelta` / `StreamEnd` 增量聚合与实时回调，以及整轮 `Usage` 累计行为。

> 注意：`vision_chat.py` 仅用于本机联调，当前 `ResourceStore` 尚未实现 SSRF IP/域名校验和本地路径白名单，联调时请只传入可信 URL 与本地图片路径。

相关文档：[架构说明](architecture.md) · [事件说明](events.md) · [更新日志](../CHANGELOG.md)
