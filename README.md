# Folio · 个人文档与知识管理平台

Folio 是一个基于 **FastAPI + Vue 3 + SQLite** 的轻量文档管理平台，围绕「写作 → 整理 → 回看 → 检索」的主线，提供 Markdown 编辑、自动目录、版本历史、全文搜索与附件管理能力。

- 在线地址：<http://122.51.32.81:8085>
- 健康检查：<http://122.51.32.81:8085/api/health> → `{"status":"ok","service":"folio","version":"1.0.0",...}`

![Folio 写作台](docs/screenshots/workspace.png)

## 功能特性

| 模块 | 说明 |
| --- | --- |
| Markdown 编辑 | 左侧编写、右侧实时预览，支持「编辑 / 分屏 / 预览」三种模式；支持标题、列表、表格、引用、代码块、链接与图片；`html: false` 渲染防注入 |
| 自动目录 | 根据 `#` ~ `######` 标题实时生成目录大纲，按层级缩进；点击目录项平滑滚动到对应章节，并随预览滚动高亮当前章节 |
| 版本历史 | 每次保存生成版本快照（含标题、正文、备注、时间）；可查看任意历史版本并一键恢复，恢复动作本身也会生成新版本，历史不丢失 |
| 全文搜索 | 同时检索文档标题与正文，标题命中优先；返回命中片段并在侧栏高亮关键词，点击结果直接打开文档 |
| 附件管理 | 支持点击/拖拽上传（单文件 ≤ 20MB），图片缩略图预览、下载、删除；可将附件以 Markdown 链接或图片语法一键插入正文 |
| 数据持久化 | SQLite 单文件数据库（`/var/lib/folio/folio.db`）保存文档/版本/附件元数据；附件原文件存放在 `/var/lib/folio/uploads/` |
| 统一身份认证 | 未登录访问自动跳转统一身份认证（SSO，与 Agent Pilot 同一套账号）；登录后回跳原文档链接，侧栏显示当前用户并支持退出登录（同时撤销 SSO 全局会话）；接口层强制鉴权 |
| 其他 | 未保存修改提示、`Ctrl/Cmd + S` 保存、切换文档自动暂存、删除文档级联清理版本与附件、响应式布局、健康检查与统计接口 |

### 版本历史

![版本历史](docs/screenshots/versions.png)

### 欢迎页

![欢迎页](docs/screenshots/welcome.png)

## 技术架构

```
┌──────────────────────────────┐        ┌──────────────────────────────┐
│  Vue 3 + Vite + TypeScript   │  REST  │        FastAPI (Python)       │
│  ─────────────────────────   │ ◄────► │  ──────────────────────────   │
│  AppSidebar                   │  /api  │  main.py  路由 / 静态资源托管  │
│  DocumentEditor (MarkdownIt)  │        │  db.py    SQLite 数据访问     │
│  VersionDrawer                │        │  schemas.py Pydantic 模型     │
│  AttachmentDrawer             │        └──────────────┬───────────────┘
└──────────────────────────────┘                       │
                                           ┌───────────┴───────────┐
                                           │  SQLite (folio.db)     │
                                           │  uploads/ (附件原文件)  │
                                           └───────────────────────┘
```

- **后端**：FastAPI + Pydantic + 原生 `sqlite3`（启用外键级联），`uvicorn` 提供服务，同时托管前端构建产物并支持 SPA 回退路由。
- **前端**：Vue 3 `<script setup>` + TypeScript + Vite，Markdown 渲染使用 `markdown-it`（禁用原始 HTML），无重型 UI 框架依赖。
- **部署**：单机 systemd 服务 `folio.service`，Python 虚拟环境位于 `/opt/folio/venv`，发布目录 `/opt/folio/releases/<UTC 时间戳>` 通过 `current` 软链原子切换。

## 目录结构

```text
folio/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 入口、路由、上传与静态资源托管
│   │   ├── db.py            # SQLite 表结构、文档/版本/附件/搜索数据访问
│   │   └── schemas.py       # Pydantic 请求模型
│   ├── tests/test_api.py    # pytest 接口测试
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── src/
│   │   ├── App.vue          # 工作台状态编排（文档、保存、抽屉、Toast）
│   │   ├── api.ts           # 类型化 API 客户端
│   │   ├── styles.css       # 设计变量与整体样式
│   │   ├── utils/markdown.ts# Markdown 渲染与标题提取
│   │   ├── utils/format.ts  # 时间、体积、搜索高亮工具
│   │   └── components/      # AppSidebar / DocumentEditor / VersionDrawer / AttachmentDrawer
│   ├── e2e/folio.spec.ts    # Playwright 端到端测试
│   ├── playwright.config.ts
│   └── package.json
├── deploy/
│   ├── deploy.sh            # 本地构建 → 打包 → 上传 → 远端安装
│   ├── install-server.sh    # 远端安装/切换版本/重启/健康检查
│   └── folio.service        # systemd 单元模板
└── docs/screenshots/        # README 截图
```

## 快速开始

### 1. 启动后端

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

默认数据目录为 `backend/data/`（包含 `folio.db` 与 `uploads/`），也可通过环境变量 `FOLIO_DATA_DIR` 指定。
后端启动后访问 <http://127.0.0.1:8000/api/health> 应返回 `{"status":"ok",...}`。

### 2. 启动前端开发服务器

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173 ，/api 自动代理到 127.0.0.1:8000
```

生产构建：

```bash
npm run build        # 类型检查 + 构建到 frontend/dist
```

### 3. 单进程运行（后端托管前端）

将 `frontend/dist` 的内容放到 `FOLIO_STATIC_DIR`（未设置时默认读取 `backend/static`），再启动 `uvicorn app.main:app`，访问后端端口即可同时使用页面与 API。

## 测试

### 后端接口测试

```bash
cd backend
pytest -q            # 6 passed
```

覆盖：健康检查与静态资源/SPA 回退、文档 CRUD 与参数校验、版本生成与内容未变不追加、版本恢复、附件上传/下载/内联/删除/级联清理、路径穿越文件名收敛、搜索排序与片段高亮、`%` 通配符转义。

### 前端端到端测试（Playwright）

```bash
cd frontend
# 默认针对线上 http://122.51.32.81:8085，使用本机 Chrome
npm run test:e2e
# 或指定地址与证据截图目录
E2E_BASE_URL=http://127.0.0.1:8000 E2E_EVIDENCE_DIR=./artifacts/ui-evidence npx playwright test
```

端到端用例覆盖：新建文档 → 编辑 Markdown（标题 / 表格 / 代码块）→ 目录数量与点击跳转 → 编辑/分屏/预览模式切换 → 保存生成版本 → 再次编辑保存 → 版本历史查看与恢复 → 附件上传（Markdown + PNG）/插入图片引用/下载/删除 → 全文搜索标题与正文命中高亮 → 点击搜索结果打开 → 刷新验证持久化 → 删除文档清理。

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查，返回 `{"status":"ok","service":"folio",...}` |
| GET | `/api/stats` | 统计文档数、版本数、附件数与附件占用字节数 |
| GET | `/api/documents` | 文档列表（按最近更新倒序，含摘要、版本数、附件数） |
| POST | `/api/documents` | 新建文档 `{title, content}`，同时创建版本 v1 |
| GET | `/api/documents/{id}` | 文档详情（正文与附件列表） |
| PUT | `/api/documents/{id}` | 更新文档 `{title, content, note?}`；有变化时追加新版本 |
| DELETE | `/api/documents/{id}` | 删除文档，级联删除版本、附件记录与附件文件 |
| GET | `/api/documents/{id}/versions` | 版本列表（版本号倒序） |
| GET | `/api/documents/{id}/versions/{versionId}` | 指定版本内容 |
| POST | `/api/documents/{id}/versions/{versionId}/restore` | 恢复到指定版本（生成新版本） |
| GET | `/api/documents/{id}/attachments` | 文档附件列表 |
| POST | `/api/documents/{id}/attachments` | 上传附件（`multipart/form-data`，字段 `file`，≤ 20MB） |
| GET | `/api/attachments/{id}/download` | 下载附件；`?inline=1` 时内联返回（用于图片预览/正文渲染） |
| DELETE | `/api/attachments/{id}` | 删除附件记录与文件 |
| GET | `/api/search?q=关键词` | 全文搜索，返回 `{query, count, results:[{id,title,snippet,matchedIn,updatedAt}]}` |

## 部署

### 一键部署

```bash
bash deploy/deploy.sh
# 可选环境变量：DEPLOY_SERVER / DEPLOY_USER / DEPLOY_SSH_PORT / DEPLOY_HTTP_PORT
```

脚本流程：`frontend` 类型检查与构建 → 组装 `backend/app`、`backend/requirements.txt` 与 `frontend/dist` → 打包上传至服务器 → 远端创建 `folio` 系统用户与 `/var/lib/folio` 数据目录 → 首次部署自动创建 `/opt/folio/venv` 并安装依赖 → 切换到新发布目录 → 重启 `folio.service` → 轮询 `/api/health` 直至就绪。

### 远端目录与配置

| 路径 | 说明 |
| --- | --- |
| `/opt/folio/current` | 当前生效的发布目录（指向 `/opt/folio/releases/<release_id>`） |
| `/opt/folio/venv` | Python 虚拟环境（FastAPI / uvicorn / python-multipart） |
| `/etc/folio/folio.env` | 环境变量：`FOLIO_DATA_DIR=/var/lib/folio`、`FOLIO_STATIC_DIR=/opt/folio/current/static` |
| `/var/lib/folio/folio.db` | SQLite 数据库 |
| `/var/lib/folio/uploads/` | 附件原文件（随机存储名，原始文件名保存在数据库） |
| `/etc/systemd/system/folio.service` | systemd 服务单元（默认端口 8085） |

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `FOLIO_DATA_DIR` | `backend/data`（线上 `/var/lib/folio`） | 数据库与附件存储目录 |
| `FOLIO_STATIC_DIR` | `backend/static`（线上 `/opt/folio/current/static`） | 前端构建产物目录 |

## 设计说明

- **版本策略**：新建文档写入 v1；当标题或正文发生变化时才生成新版本，重复保存相同内容不会产生冗余版本；恢复历史版本会以「恢复自 vN」备注追加一个新版本，保证历史只增不减。
- **附件安全**：原始文件名仅保留纯文件名并限制长度，存储名使用 UUID + 白名单后缀；下载响应带 `X-Content-Type-Options: nosniff`，单文件上限 20MB。
- **搜索**：对 `LIKE` 通配符 `%`、`_`、`\` 做转义，按字面量匹配；标题命中排在正文命中之前，同优先级按最近更新倒序。
- **前端渲染**：`markdown-it` 关闭原始 HTML，链接统一带 `target="_blank" rel="noopener noreferrer"`；标题 id 与目录提取共用同一套顺序规则，保证目录点击定位准确。
