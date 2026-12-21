# Lunia Frontend

正式构建默认使用同源管理服务。以下工作区也包含开发原型，Studio、插件管理、Lab 和 Benchmark 在正式模式下隐藏。
Lunia 统一前端工作区，采用轻量级 `pnpm workspace` 管理统一入口应用（`WebUI`）、独立可开发的编排模块包（`Studio`）以及三个共享基础包（`theme`、`ui`、`api-client`）。

- **统一 SPA（`@lunia/webui`）**：集成角色管理工作台（提示词、配置中心、运行日志与轮次检查、插件扩展、登录验证）与原生一级模块 **Studio**（节点编辑器、Lab、Benchmark）。按路由懒加载，**WebUI、Lab、Benchmark 首屏零 `@vue-flow/*` 依赖**，仅进入 `/studio/graph` 时按需加载节点画布引擎。
- **独立 Studio 模块包（`@lunia/studio`）**：基于 Vue 3 + Vue Flow，通过 `package.json` `exports`（`./shell`、`./graph`、`./lab`、`./benchmark`、`./keys-dialog`）向统一 SPA 提供视图组件，同时完整保留独立开发服务（`pnpm dev:studio`）、独立构建（`pnpm build:studio`）与 12 项真实浏览器回归测试。
- **完全离线可用**：所有字体（`Nunito`、`ChillRoundF`、`ChillRoundM`、`JetBrains Mono`）均以 TrueType-outline WOFF2 形式本地托管于 `packages/theme/fonts/`，无外部 Google Fonts 依赖。

---

## 环境要求

- Node.js `>= 22.0.0`
- pnpm `>= 10.0.0`（推荐 `pnpm@10.28.0`）

## 快速开始

在 `frontend/` 目录下执行（Windows PowerShell / bash 通用）：

```powershell
# 1. 安装工作区全部依赖
pnpm install

# 2. 启动统一前端 SPA 开发服务
pnpm dev
```

启动后访问地址：

| 入口 | 默认地址 | 说明 |
|---|---|---|
| 统一入口（WebUI） | `http://127.0.0.1:5182/` | 提示词、配置、运行日志、插件扩展、登录 |
| Studio · 节点编辑器 | `http://127.0.0.1:5182/studio/graph` | 全屏节点画布、D1/D2 导航、T2 工具栏、纯净 Inspector |
| Studio · Lab | `http://127.0.0.1:5182/studio/lab` | `L2` 提示词实验、盲测、角色观察、能力沙盒 |
| Studio · Benchmark | `http://127.0.0.1:5182/studio/benchmark` | `B2` 评测分析、运行记录、样本详情与回 Lab 复现 |
| Studio 独立调试服务 | `http://127.0.0.1:5173/studio/` | 运行 `pnpm dev:studio` 脱离 WebUI 独立开发或跑独立浏览器回归 |

## 常用命令

```powershell
# 开发启动
pnpm dev                   # 统一 SPA 开发服务（默认 127.0.0.1:5182）
pnpm dev:webui             # 同上，直接启动 @lunia/webui
pnpm dev:studio            # 独立启动 @lunia/studio（默认 127.0.0.1:5173/studio/）

# 生产构建
pnpm build                 # 构建统一单 SPA 产物至 frontend/dist/
pnpm build:webui           # 同 pnpm build
pnpm build:studio          # 独立构建 Studio 产物至 apps/studio/dist/（验证独立包可用性）

# 本地静态服务预览生产构建（模拟 FastAPI 同源挂载与 SPA 回退）
pnpm preview               # 默认 http://127.0.0.1:4182/（覆盖 /, /login, /studio/*）

# 类型检查、单元测试、端到端验证与设计规范静态检查
pnpm typecheck             # 校验 packages/* 与 apps/* 全部 TypeScript / Vue 类型
pnpm test                  # 运行 WebUI (Vitest) + Studio (node:test) 全部单元测试
pnpm test:studio:browser   # 运行独立版 Studio 12 项真实 Chrome 浏览器场景（含 256 节点压测）
pnpm lint                  # 架构边界、Vue Flow 隔离、Studio CSS 作用域、离线字体与 Token 校验
```

可选环境变量：

- `LUNIA_WEBUI_PORT`：统一 SPA 开发端口（默认 `5182`）
- `LUNIA_PREVIEW_PORT`：生产预览静态服务端口（默认 `4182`）
- `LUNIA_API_TARGET`：开发期代理 `/api/*` 至后端的地址（例如 `http://127.0.0.1:8000`）
- `STUDIO_URL`：覆盖 `pnpm test:studio:browser` 的目标地址（例如 `http://127.0.0.1:5173/studio/`）

---

## 目录结构

```text
frontend/
├── apps/
│   ├── webui/                 # @lunia/webui — 统一 SPA 宿主与日常管理工作台（Vue 3 + Pinia + Vue Router + Tailwind v4 + CodeMirror 6）
│   └── studio/                # @lunia/studio — 节点编排与实验模块包（Vue 3 + Vue Flow，支持嵌入与独立运行）
├── packages/
│   ├── theme/                 # @lunia/theme — 两层 Design Tokens、本地 WOFF2 字体、微交互样式与 Studio 主题桥接
│   ├── ui/                    # @lunia/ui — 15 个零业务耦合共享 UI 原语组件
│   └── api-client/            # @lunia/api-client — 同源 HTTP/WS 工具与共享业务接口契约
├── scripts/
│   ├── dev.mjs                # 统一 SPA 开发启动器
│   ├── preview.mjs            # FastAPI 兼容的本地单 SPA 静态预览服务
│   └── lint.mjs               # 架构隔离、CSS 作用域与设计规范静态校验脚本
├── README.md
├── package.json
├── pnpm-workspace.yaml
└── pnpm-lock.yaml
```

生产构建统一产物结构（`frontend/dist/`）：

```text
frontend/dist/
├── index.html                 # 统一 SPA 单入口（服务 /, /prompts, /config, /runtime, /plugins, /login, /studio/*）
├── assets/                    # 按路由拆分的 JS / CSS 分包（vue-flow-*.js 仅由 /studio/graph 懒加载）
└── fonts/                     # 单份本地 WOFF2 字体与 OFL 许可证
```

---

## 共享包使用指南

### 1. 使用共享 UI 组件（`@lunia/ui`）

`@lunia/ui` 仅包含零 Store/Router 依赖的基础原语（`LButton`、`LIconButton`、`LInput`、`LSelect`、`LSwitch`、`LTooltip`、`LPopover`、`LDialog`、`LContextMenu`、`LToastHost`、`LFloatingPanel`、`LFloatingToolbar`、`LSearchInput`、`LStatusBadge`、`LEmptyState`），不含 CodeMirror 或 Vue Flow：

```ts
import { LButton, LContextMenu, LDialog, LPopover, LToastHost } from '@lunia/ui'
```

在 Tailwind v4 应用中引入 `@lunia/ui` 时，确保样式入口包含 `@source` 指向 `packages/ui/src`；在非 Tailwind 环境（如独立版 `@lunia/studio`）引入时，同时加载 `@lunia/theme/interactions.css` 即可获得框架无关的浮层与菜单样式。

### 2. 修改主题与 Design Tokens（`@lunia/theme`）

- **全局令牌单一来源**：[tokens.css](packages/theme/src/tokens.css) 采用「基础色（Layer 1 Primitive）→ 语义色（Layer 2 Semantic）」两层结构；组件仅允许消费 Layer 2 语义变量。
- **字体栈与字重**：[fonts.css](packages/theme/src/fonts.css) 声明本地 WOFF2 字体，由 [vite-fonts-plugin.mjs](packages/theme/vite-fonts-plugin.mjs) 统一挂载至 `/fonts/*`。
- **Studio 主题映射与作用域**：[studio-bridge.css](packages/theme/src/studio-bridge.css) 与 Studio 全量样式均限定在 `.studio-scope` 作用域内，将品牌底色、墨色、强调色、字体、圆角与阴影统一映射，同时保留 12 类节点功能分类色、19 种连线/端口数据类型色及 `[data-theme='graphite']` 深色模式兼容。

### 3. 同源管理服务

开发时设置 `LUNIA_API_TARGET=http://127.0.0.1:8765` 后启动 Vite，代理 HTTP 和 WebSocket。正式构建不要设置 `VITE_LUNIA_MOCK_MODE=true`。

开发时使用可编辑安装和 Vite 代理，无需先构建静态资源。发行前在仓库根目录执行以下命令，先准备前端生产产物，再构建 sdist 并从中生成 wheel。

```powershell
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
uv build
$version = uv run python -c "from importlib.metadata import version; print(version('lunia'))"
uv run python tests/manual/verify_distribution.py "dist/lunia-$version-py3-none-any.whl"
```

验收命令的文件名应与本次版本一致。它在临时工具目录安装本地 wheel，依赖由 uv 解析，检查包内容、静态资源、登录、子进程和重装后的用户数据，不连接外部模型或 QQ。构建无需提交 `frontend/dist`，缺少前端构建时正式打包会失败。sdist 已包含生产资源，离开仓库后重新构建不需要 Node.js。

`build_backend.py` 只在隔离副本里将生产产物放入 `lunia/static`，模板取自 `src/lunia/templates`。发布前用 Vite 的 `build.license` 重新核对 [WebUI 第三方声明](../WEBUI-LICENSES.md)，补全 npm 包未附带的上游许可正文。字体许可随字体分发。
