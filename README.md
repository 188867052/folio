# Folio · 个人文档与知识管理平台

Folio 是一个基于 **FastAPI + Vue 3 + SQL Server (MSSQL)** 的轻量文档管理平台，围绕「写作 → 整理 → 回看 → 检索」的主线，提供 Markdown 编辑、自动目录、版本历史、全文搜索与附件管理能力。

- 在线地址（天翼云）：<http://117.62.207.234:8085>
- 健康检查：<http://117.62.207.234:8085/api/health> → `{"status":"ok","service":"folio","version":"1.0.0","database":"ok",...}`

![Folio 写作台](docs/screenshots/workspace.png)

## 功能特性

| 模块 | 说明 |
| --- | --- |
| Markdown 编辑 | 左侧编写、右侧实时预览，支持「编辑 / 分屏 / 预览」三种模式；支持标题、列表、表格、引用、代码块、链接与图片；`html: false` 渲染防注入 |
| 自动目录 | 根据 `#` ~ `######` 标题实时生成目录大纲，按层级缩进；点击目录项平滑滚动到对应章节，并随预览滚动高亮当前章节 |
| 版本历史 | 每次保存生成版本快照（含标题、正文、备注、时间）；可查看任意历史版本并一键恢复，恢复动作本身也会生成新版本，历史不丢失 |
| 全文搜索 | 同时检索文档标题与正文，标题命中优先；返回命中片段并在侧栏高亮关键词，点击结果直接打开文档 |
| 附件管理 | 支持点击/拖拽上传（单文件 ≤ 20MB），图片缩略图预览、下载、删除；可将附件以 Markdown 链接或图片语法一键插入正文 |
| 页面层级树 | 类 Confluence 的父子页面嵌套：侧栏树形导航（展开/收起、当前高亮、悬停新建子页）、面包屑路径、移动页面（防环校验）；删除父页面时子页面提升到父级 |
| 默认查看态 | 打开文档默认进入查看态（不分屏），可手动切换到编辑 / 分屏 / 预览模式 |
| 数据持久化 | SQL Server `folio` 库（`dbo.documents` / `dbo.versions` / `dbo.attachments`）保存文档/版本/附件元数据；附件原文件存放在 `/var/lib/folio/uploads/` |
| 统一身份认证 | 未登录访问自动跳转统一身份认证（SSO，与 Agent Pilot 同一套账号，`http://117.62.207.234:8083`）；登录后回跳原文档链接，侧栏显示当前用户并支持退出登录（同时撤销 SSO 全局会话）；接口层强制鉴权 |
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
│  DocumentEditor (MarkdownIt)  │        │  db.py    pyodbc 数据访问      │
│  VersionDrawer                │        │  schemas.py Pydantic 模型     │
│  AttachmentDrawer             │        └──────────────┬───────────────┘
└──────────────────────────────┘                       │ ODBC Driver 18
                                           ┌───────────┴───────────┐
                                           │  SQL Server (folio)    │
                                           │  uploads/ (附件原文件)  │
                                           └───────────────────────┘
```

- **后端**：FastAPI + Pydantic + `pyodbc`（ODBC Driver 18 for SQL Server），`uvicorn` 提供服务，同时托管前端构建产物并支持 SPA 回退路由。
- **前端**：Vue 3 `<script setup>` + TypeScript + Vite，Markdown 渲染使用 `markdown-it`（禁用原始 HTML），无重型 UI 框架依赖。
- **部署**：天翼云服务器（`117.62.207.234`）单机 systemd 服务 `folio.service`（端口 `8085`），Python 虚拟环境位于 `/opt/folio/venv`，发布目录 `/opt/folio/releases/<UTC 时间戳>` 通过 `current` 软链原子切换；数据库为同机 SQL Server 的 `folio` 库。

## 目录结构

```text
folio/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 入口、路由、上传与静态资源托管
│   │   ├── db.py            # SQL Server 表结构、文档/版本/附件/搜索数据访问
│   │   └── schemas.py       # Pydantic 请求模型
│   ├── tests/test_api.py    # pytest 接口测试（针对 folio_test 库）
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
│   ├── deploy.sh            # 本地构建 → 打包 → 上传 → 远端安装（默认天翼云）
│   ├── install-server.sh    # 远端安装/切换版本/重启/健康检查（含 SQL Server 建库）
│   ├── folio.service        # systemd 单元模板
│   └── migrate-sqlite-to-mssql.py  # 旧版 SQLite 数据 → SQL Server 迁移脚本
└── docs/screenshots/        # README 截图
```

## 快速开始

### 0. 准备 SQL Server

本地开发需要一台可连接的 SQL Server（Windows 本机默认实例即可）与 SQL Server ODBC 驱动（17 / 18 任一，后端自动选择）。连接通过环境变量配置：

```bash
# Windows 本机默认实例 + Windows 集成认证（不设密码时自动走 Trusted_Connection）
set FOLIO_DB_NAME=folio_dev

# 或 SQL 登录（Linux / 远程实例）
export FOLIO_DB_SERVER=127.0.0.1,1433
export FOLIO_DB_NAME=folio_dev
export FOLIO_DB_USER=sa
export FOLIO_DB_PASSWORD='<password>'
# 也可以直接给完整连接串：FOLIO_DB_CONNECTION='DRIVER={ODBC Driver 18 for SQL Server};SERVER=...;DATABASE=...;UID=...;PWD=...;Encrypt=yes;TrustServerCertificate=yes'
```

首次启动会自动 `CREATE TABLE`（幂等，已存在则跳过）；`folio_dev` 库需提前建好（部署脚本会自动建生产库 `folio`）。

### 1. 启动后端

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

数据目录默认 `backend/data/`（仅存放 `uploads/` 附件原文件），也可通过环境变量 `FOLIO_DATA_DIR` 指定。
后端启动后访问 <http://127.0.0.1:8000/api/health> 应返回 `{"status":"ok",...,"database":"ok",...}`。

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
pytest -q            # 16 passed
```

测试默认连接 `FOLIO_DB_*` 指向的 SQL Server，并自动创建/使用独立测试库 `folio_test`（每个用例前清空三张表并重置自增；`FOLIO_TEST_DB_NAME` 可改测试库名，`FOLIO_TEST_DB_CONNECTION` 可直接指定测试库完整连接串，此时需自行保证库已存在）。

覆盖：健康检查（含数据库探活）与静态资源/SPA 回退、文档 CRUD 与参数校验、版本生成与内容未变不追加、版本恢复、附件上传/下载/内联/删除/级联清理、路径穿越文件名收敛、搜索排序与片段高亮、`%` / `_` / `[` 通配符按字面量转义、超长正文与 emoji 往返；FOLIO-7 父子页面与面包屑、非法父 422、移动防环、删除父页提升子页。

### 前端端到端测试（Playwright）

```bash
cd frontend
# 默认针对天翼云线上 http://117.62.207.234:8085，使用本机 Chrome
npm run test:e2e
# 或指定地址与证据截图目录
E2E_BASE_URL=http://127.0.0.1:8000 E2E_EVIDENCE_DIR=./artifacts/ui-evidence npx playwright test
```

端到端用例覆盖：未登录跳转 SSO 并登录回跳、退出登录全局登出；新建文档 → 编辑 Markdown（标题 / 表格 / 代码块）→ 目录数量与点击跳转 → 编辑/分屏/预览模式切换 → 保存生成版本 → 再次编辑保存 → 版本历史查看与恢复 → 附件上传（Markdown + PNG）/插入图片引用/下载/删除 → 全文搜索标题与正文命中高亮 → 点击搜索结果打开 → 刷新验证持久化 → 删除文档清理。

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查（含数据库 `SELECT 1` 探活，失败返回 503），返回 `{"status":"ok","service":"folio","database":"ok",...}` |
| GET | `/api/stats` | 统计文档数、版本数、附件数与附件占用字节数 |
| GET | `/api/documents` | 文档列表（按最近更新倒序，含摘要、版本数、附件数） |
| POST | `/api/documents` | 新建文档 `{title, content, parent_id?}`，同时创建版本 v1（父不存在返回 422） |
| GET | `/api/documents/{id}` | 文档详情（正文、附件列表、`parentId` 与自根到当前页的 `breadcrumb`） |
| PUT | `/api/documents/{id}` | 更新文档 `{title, content, note?}`；有变化时追加新版本 |
| DELETE | `/api/documents/{id}` | 删除文档，级联删除版本、附件记录与附件文件；子页面提升到被删页的父级 |
| POST | `/api/documents/{id}/move` | 移动文档 `{parent_id}`（null 移到根；校验父存在、不能自己或子孙，防成环） |
| GET | `/api/documents/{id}/versions` | 版本列表（版本号倒序） |
| GET | `/api/documents/{id}/versions/{versionId}` | 指定版本内容 |
| POST | `/api/documents/{id}/versions/{versionId}/restore` | 恢复到指定版本（生成新版本） |
| GET | `/api/documents/{id}/attachments` | 文档附件列表 |
| POST | `/api/documents/{id}/attachments` | 上传附件（`multipart/form-data`，字段 `file`，≤ 20MB） |
| GET | `/api/attachments/{id}/download` | 下载附件；`?inline=1` 时内联返回（用于图片预览/正文渲染） |
| DELETE | `/api/attachments/{id}` | 删除附件记录与文件 |
| GET | `/api/search?q=关键词` | 全文搜索，返回 `{query, count, results:[{id,title,snippet,matchedIn,updatedAt}]}` |

## 部署（天翼云）

### 一键部署

```bash
bash deploy/deploy.sh
# 默认目标 root@117.62.207.234:8085，可选环境变量：DEPLOY_SERVER / DEPLOY_USER / DEPLOY_SSH_PORT / DEPLOY_HTTP_PORT
```

脚本流程：`frontend` 类型检查与构建 → 组装 `backend/app`、`backend/requirements.txt` 与 `frontend/dist` → 打包上传至天翼云服务器 → 远端创建 `folio` 系统用户与 `/var/lib/folio` 数据目录 → 端口隔离检查（`8085` 被其它进程占用即中止）→ 从 `/etc/sso/sso.env` 读取 sa 密码与 `folio` 客户端密钥 → `sqlcmd` 确保 SQL Server 存在 `folio` 库 → 首次部署创建 `/opt/folio/venv` 并引导 pip、安装依赖（`requirements.txt` 内容变化时自动重装）→ 切换到新发布目录 → 重写 `/etc/folio/folio.env` → 重启 `folio.service` → 轮询 `/api/health` 直至就绪。

### 远端目录与配置

| 路径 | 说明 |
| --- | --- |
| `/opt/folio/current` | 当前生效的发布目录（指向 `/opt/folio/releases/<release_id>`） |
| `/opt/folio/venv` | Python 虚拟环境（FastAPI / uvicorn / python-multipart / pyodbc） |
| `/etc/folio/folio.env` | 环境变量：`FOLIO_DATA_DIR`、`FOLIO_STATIC_DIR`、`FOLIO_DB_*`（SQL Server 连接）、`FOLIO_SSO_*`（指向同机 SSO `http://117.62.207.234:8083`，回调 `http://117.62.207.234:8085/api/auth/sso/callback`） |
| SQL Server `folio` 库 | `dbo.documents` / `dbo.versions` / `dbo.attachments`（外键 `ON DELETE CASCADE`） |
| `/var/lib/folio/uploads/` | 附件原文件（随机存储名，原始文件名保存在数据库） |
| `/etc/systemd/system/folio.service` | systemd 服务单元（端口 8085，仅 `/var/lib/folio` 可写） |

同机端口隔离：SSO `8083`、Agent Pilot `8082`、Quant `8080`、Ledger `8081`、Workspace `8088`，Folio 固定使用 **8085**。

常用运维命令：

```bash
systemctl status folio.service
systemctl restart folio.service
journalctl -u folio.service -n 100 --no-pager
curl -s http://127.0.0.1:8085/api/health
```

### 从旧版 SQLite 迁移数据

旧服务器（`122.51.32.81`）的 `/var/lib/folio/folio.db` 与 `/var/lib/folio/uploads/` 可通过 `deploy/migrate-sqlite-to-mssql.py` 迁移到 SQL Server `folio` 库：

```bash
# 1) 生成 T-SQL（保留主键、外键与 UTC 时间戳；换行用 NCHAR(10) 拼接，正文逐字符一致）
python deploy/migrate-sqlite-to-mssql.py --sqlite folio.db --emit folio-migrate.sql

# 2) 在天翼云服务器执行（sa 密码取自 /etc/sso/sso.env）
export SQLCMDPASSWORD='<sa 密码>'
/opt/mssql-tools18/bin/sqlcmd -S 127.0.0.1,1433 -U sa -C -d folio -I -f 65001 -b -i /tmp/folio-migrate.sql

# 3) 同步附件原文件
ssh root@122.51.32.81 'tar -C /var/lib/folio/uploads -cf - .' \
  | ssh root@117.62.207.234 'tar -C /var/lib/folio/uploads -xf - && chown -R folio:folio /var/lib/folio/uploads'
```

生成的脚本可重复执行：按外键安全顺序清空 `attachments → versions → documents` 后按原主键写回（`SET IDENTITY_INSERT ... ON`），自增当前值随之对齐到最大主键。旧库中已废弃的列（如 `documents.parent_id`）会被忽略。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `FOLIO_DATA_DIR` | `backend/data`（线上 `/var/lib/folio`） | 数据目录（`uploads/` 附件原文件） |
| `FOLIO_STATIC_DIR` | `backend/static`（线上 `/opt/folio/current/static`） | 前端构建产物目录 |
| `FOLIO_DB_CONNECTION` | — | 完整 ODBC 连接串；设置后优先于下面的分项变量 |
| `FOLIO_DB_SERVER` | Windows `localhost`；Linux `127.0.0.1,1433` | SQL Server 地址（`主机,端口`） |
| `FOLIO_DB_NAME` | `folio` | 数据库名 |
| `FOLIO_DB_USER` | `sa` | SQL 登录名 |
| `FOLIO_DB_PASSWORD` | — | SQL 登录密码；Windows 本地未设置时自动走 `Trusted_Connection`（集成认证） |
| `FOLIO_DB_TRUSTED` | 自动 | `true` 强制 Windows 集成认证，`false` 强制 SQL 登录 |
| `FOLIO_DB_DRIVER` | 自动（18 → 17 → SQL Server） | ODBC 驱动名 |
| `FOLIO_TEST_DB_NAME` | `folio_test` | 后端测试使用的数据库名 |
| `FOLIO_TEST_DB_CONNECTION` | — | 后端测试使用的完整连接串（设置后不再自动建库） |
| `FOLIO_SSO_ENABLED` / `FOLIO_SSO_SERVER_URL` / `FOLIO_SSO_CLIENT_ID` / `FOLIO_SSO_CLIENT_SECRET` / `FOLIO_SSO_REDIRECT_URI` | 见 `deploy/install-server.sh` | 统一身份认证客户端配置（线上 `folio` / `http://117.62.207.234:8083`） |

## 设计说明

- **版本策略**：新建文档写入 v1；当标题或正文发生变化时才生成新版本，重复保存相同内容不会产生冗余版本；恢复历史版本会以「恢复自 vN」备注追加一个新版本，保证历史只增不减。
- **附件安全**：原始文件名仅保留纯文件名并限制长度，存储名使用 UUID + 白名单后缀；下载响应带 `X-Content-Type-Options: nosniff`，单文件上限 20MB。
- **搜索**：SQL Server `LIKE` 的通配符 `%`、`_`、`[` 与转义符 `\` 统一用 `ESCAPE N'\'` 转义，按字面量匹配；标题命中排在正文命中之前，同优先级按最近更新倒序。
- **页面层级**：`documents.parent_id` 自引用外键（`NULL` 表示根页面）；面包屑沿父链上溯（最多 50 层、带成环保护）；移动页面校验目标父存在且不能是自己或自己的子孙。
- **时间与主键**：`created_at` / `updated_at` 以 `DATETIME2(3)` 存 UTC，接口统一输出 `YYYY-MM-DDTHH:mm:ss.sssZ`；文档/版本/附件主键为 `INT IDENTITY(1,1)`，插入用 `OUTPUT INSERTED.id` 取回。
- **前端渲染**：`markdown-it` 关闭原始 HTML，链接统一带 `target="_blank" rel="noopener noreferrer"`；标题 id 与目录提取共用同一套顺序规则，保证目录点击定位准确。
