"""SQL Server (MSSQL) 数据访问层：文档（含层级树）、版本、附件与全文检索。

连接配置（环境变量，均可选）：
- FOLIO_DB_CONNECTION：完整 ODBC 连接串，设置后优先使用；
- 否则按部件拼接：FOLIO_DB_DRIVER（默认自动选择 ODBC Driver 18/17）、
  FOLIO_DB_SERVER（Windows 默认 localhost，Linux 默认 127.0.0.1,1433）、FOLIO_DB_NAME（默认 folio）、
  FOLIO_DB_USER（默认 sa）、FOLIO_DB_PASSWORD；Windows 本地未设密码时走
  Trusted_Connection（Windows 集成认证），也可用 FOLIO_DB_TRUSTED=true 强制启用。

数据库由部署脚本或测试夹具创建；表结构由 init_db() 幂等初始化。
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pyodbc

_DATA_DIR: Path | None = None
_UPLOAD_DIR: Path | None = None
_CONNECTION: str | None = None

_DEFAULT_DRIVER = "ODBC Driver 18 for SQL Server"
# Windows 本地开发走本机默认实例（集成认证 + 命名管道/共享内存）；Linux 生产走 TCP。
_DEFAULT_SERVER = "localhost" if os.name == "nt" else "127.0.0.1,1433"
_DEFAULT_DATABASE = "folio"
_TRUTHY = ("1", "true", "yes", "on")
_FALSY = ("0", "false", "no", "off")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def pick_driver() -> str:
    """选择本机已安装的 SQL Server ODBC 驱动，优先 18。"""
    explicit = _env("FOLIO_DB_DRIVER")
    if explicit:
        return explicit
    installed = pyodbc.drivers()
    for candidate in (_DEFAULT_DRIVER, "ODBC Driver 17 for SQL Server", "SQL Server"):
        if candidate in installed:
            return candidate
    return _DEFAULT_DRIVER


def _odbc_value(value: str) -> str:
    """ODBC 连接串取值转义：含 ; { } = 或首尾空白时用 {} 包裹并双写 }。"""
    if value != value.strip() or any(ch in value for ch in ";{}="):
        return "{" + value.replace("}", "}}") + "}"
    return value


def build_connection_string(database: str | None = None) -> str:
    """按环境变量构建 ODBC 连接串。

    未指定 database 且设置了 FOLIO_DB_CONNECTION 时原样返回；
    显式指定 database（测试库 / master 建库）时按部件重拼。
    """
    raw = _env("FOLIO_DB_CONNECTION")
    if raw and database is None:
        return raw
    driver = pick_driver()
    server = _env("FOLIO_DB_SERVER", _DEFAULT_SERVER)
    name = database or _env("FOLIO_DB_NAME", _DEFAULT_DATABASE)
    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={_odbc_value(server)}",
        f"DATABASE={_odbc_value(name)}",
        "Encrypt=yes",
        "TrustServerCertificate=yes",
    ]
    trusted_flag = _env("FOLIO_DB_TRUSTED").lower()
    if trusted_flag in _TRUTHY:
        trusted = True
    elif trusted_flag in _FALSY:
        trusted = False
    else:
        trusted = os.name == "nt" and not _env("FOLIO_DB_PASSWORD")
    if trusted:
        parts.append("Trusted_Connection=yes")
    else:
        parts.append(f"UID={_odbc_value(_env('FOLIO_DB_USER', 'sa'))}")
        parts.append(f"PWD={_odbc_value(_env('FOLIO_DB_PASSWORD'))}")
    return ";".join(parts) + ";"


def configure(data_dir: str | Path, connection: str | None = None) -> None:
    global _DATA_DIR, _UPLOAD_DIR, _CONNECTION
    base = Path(data_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    uploads = base / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    _DATA_DIR = base
    _UPLOAD_DIR = uploads
    _CONNECTION = connection or build_connection_string()


def data_dir() -> Path:
    assert _DATA_DIR is not None
    return _DATA_DIR


def upload_dir() -> Path:
    assert _UPLOAD_DIR is not None
    return _UPLOAD_DIR


def now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _utcnow() -> datetime:
    """DATETIME2 参数：UTC 朴素时间（列内统一存 UTC）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: datetime) -> str:
    """DATETIME2（UTC）→ 前端使用的 ISO-8601 Z 字符串。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@contextmanager
def _connect() -> Iterator[pyodbc.Connection]:
    assert _CONNECTION is not None, "db.configure() must be called first"
    conn = pyodbc.connect(_CONNECTION, autocommit=False, timeout=10)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# 每张表 / 索引 / 补列单独一条语句，可重复执行（幂等）。
_SCHEMA: tuple[str, ...] = (
    # title：API 上限 200 字符；NVARCHAR 按 UTF-16 单元计，代理对占 2，故留 2 倍容量。
    """
    IF OBJECT_ID(N'dbo.documents', N'U') IS NULL
    CREATE TABLE dbo.documents (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_documents PRIMARY KEY,
        title NVARCHAR(400) NOT NULL,
        content NVARCHAR(MAX) NOT NULL CONSTRAINT DF_documents_content DEFAULT (N''),
        created_at DATETIME2(3) NOT NULL,
        updated_at DATETIME2(3) NOT NULL,
        parent_id INT NULL CONSTRAINT FK_documents_parent REFERENCES dbo.documents(id)
    );
    """,
    """
    IF OBJECT_ID(N'dbo.versions', N'U') IS NULL
    CREATE TABLE dbo.versions (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_versions PRIMARY KEY,
        document_id INT NOT NULL
            CONSTRAINT FK_versions_documents REFERENCES dbo.documents(id) ON DELETE CASCADE,
        version_no INT NOT NULL,
        title NVARCHAR(400) NOT NULL,
        content NVARCHAR(MAX) NOT NULL,
        note NVARCHAR(400) NOT NULL CONSTRAINT DF_versions_note DEFAULT (N''),
        created_at DATETIME2(3) NOT NULL,
        CONSTRAINT UQ_versions_document_version UNIQUE (document_id, version_no)
    );
    """,
    """
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_versions_document' AND object_id = OBJECT_ID(N'dbo.versions')
    )
    CREATE INDEX IX_versions_document ON dbo.versions (document_id, version_no DESC);
    """,
    """
    IF OBJECT_ID(N'dbo.attachments', N'U') IS NULL
    CREATE TABLE dbo.attachments (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_attachments PRIMARY KEY,
        document_id INT NOT NULL
            CONSTRAINT FK_attachments_documents REFERENCES dbo.documents(id) ON DELETE CASCADE,
        file_name NVARCHAR(400) NOT NULL,
        stored_name NVARCHAR(128) NOT NULL,
        content_type NVARCHAR(256) NOT NULL,
        size_bytes BIGINT NOT NULL,
        created_at DATETIME2(3) NOT NULL
    );
    """,
    """
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_attachments_document' AND object_id = OBJECT_ID(N'dbo.attachments')
    )
    CREATE INDEX IX_attachments_document ON dbo.attachments (document_id);
    """,
    # FOLIO-7：旧库幂等补 parent_id 列（新库由上面的 CREATE TABLE 自带）。
    """
    IF COL_LENGTH(N'dbo.documents', N'parent_id') IS NULL
    ALTER TABLE dbo.documents ADD parent_id INT NULL
        CONSTRAINT FK_documents_parent REFERENCES dbo.documents(id);
    """,
    """
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_documents_parent' AND object_id = OBJECT_ID(N'dbo.documents')
    )
    CREATE INDEX IX_documents_parent ON dbo.documents (parent_id);
    """,
)


def init_db() -> None:
    with _connect() as conn:
        cur = conn.cursor()
        for statement in _SCHEMA:
            cur.execute(statement)
        cur.close()


def ping() -> bool:
    """健康检查：确认数据库可连接并执行查询。"""
    with _connect() as conn:
        conn.cursor().execute("SELECT 1").fetchall()
    return True


# ---------------------------------------------------------------------------
# 展示辅助
# ---------------------------------------------------------------------------

_MD_STRIP = [
    (re.compile(r"```.*?```", re.S), " "),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s+", re.M), ""),
    (re.compile(r"^\s{0,3}>\s?", re.M), ""),
    (re.compile(r"^\s{0,3}[-*+]\s+", re.M), ""),
    (re.compile(r"[*_~]{1,3}"), ""),
]


def make_excerpt(content: str, limit: int = 140) -> str:
    text = content or ""
    for pattern, repl in _MD_STRIP:
        text = pattern.sub(repl, text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def _attachment_out(row) -> dict:
    return {
        "id": row[0],
        "documentId": row[1],
        "fileName": row[2],
        "contentType": row[4],
        "sizeBytes": row[5],
        "createdAt": _iso(row[6]),
        "url": f"/api/attachments/{row[0]}/download",
    }


_ATTACHMENT_COLUMNS = (
    "id, document_id, file_name, stored_name, content_type, size_bytes, created_at"
)
_DOCUMENT_COLUMNS = "id, title, content, created_at, updated_at, parent_id"


def _doc_summary(cur: pyodbc.Cursor, row) -> dict:
    doc_id, title, content, created_at, updated_at, parent_id = row
    version_count = cur.execute(
        "SELECT COUNT(*) FROM dbo.versions WHERE document_id = ?", doc_id
    ).fetchall()[0][0]
    attachment_count = cur.execute(
        "SELECT COUNT(*) FROM dbo.attachments WHERE document_id = ?", doc_id
    ).fetchall()[0][0]
    return {
        "id": doc_id,
        "title": title,
        "excerpt": make_excerpt(content),
        "createdAt": _iso(created_at),
        "updatedAt": _iso(updated_at),
        "versionCount": int(version_count),
        "attachmentCount": int(attachment_count),
        "parentId": parent_id,
    }


def list_documents() -> list[dict]:
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            f"SELECT {_DOCUMENT_COLUMNS} FROM dbo.documents "
            "ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        return [_doc_summary(cur, row) for row in rows]


def _breadcrumb(cur: pyodbc.Cursor, row) -> list[dict]:
    """自根到当前页的祖先链（含自身），最多 50 层，防止脏数据成环。"""
    trail: list[dict] = [{"id": row[0], "title": row[1]}]
    parent_id = row[5]
    seen = {row[0]}
    while parent_id is not None and parent_id not in seen and len(trail) < 50:
        seen.add(parent_id)
        parents = cur.execute(
            "SELECT id, title, parent_id FROM dbo.documents WHERE id = ?", parent_id
        ).fetchall()
        if not parents:
            break
        parent = parents[0]
        trail.insert(0, {"id": parent[0], "title": parent[1]})
        parent_id = parent[2]
    return trail


def get_document(document_id: int) -> dict | None:
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            f"SELECT {_DOCUMENT_COLUMNS} FROM dbo.documents WHERE id = ?",
            document_id,
        ).fetchall()
        if not rows:
            return None
        row = rows[0]
        summary = _doc_summary(cur, row)
        attachments = cur.execute(
            f"SELECT {_ATTACHMENT_COLUMNS} FROM dbo.attachments "
            "WHERE document_id = ? ORDER BY id DESC",
            document_id,
        ).fetchall()
        summary["content"] = row[2]
        summary["attachments"] = [_attachment_out(a) for a in attachments]
        summary["breadcrumb"] = _breadcrumb(cur, row)
        return summary


def create_document(title: str, content: str, parent_id: int | None = None) -> dict:
    now = _utcnow()
    with _connect() as conn:
        cur = conn.cursor()
        if parent_id is not None:
            parent = cur.execute(
                "SELECT 1 FROM dbo.documents WHERE id = ?", parent_id
            ).fetchall()
            if not parent:
                raise ValueError("父文档不存在")
        row = cur.execute(
            "INSERT INTO dbo.documents (title, content, created_at, updated_at, parent_id) "
            "OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?)",
            title, content, now, now, parent_id,
        ).fetchall()
        doc_id = int(row[0][0])
        cur.execute(
            "INSERT INTO dbo.versions (document_id, version_no, title, content, note, created_at) "
            "VALUES (?, 1, ?, ?, ?, ?)",
            doc_id, title, content, "创建文档", now,
        )
    result = get_document(doc_id)
    assert result is not None
    return result


def update_document(
    document_id: int, title: str, content: str, note: str | None = None
) -> tuple[dict, bool]:
    """更新文档；内容或标题有变化时追加新版本。返回 (详情, 是否新建版本)。"""
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT title, content FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not rows:
            raise KeyError(document_id)
        changed = rows[0][0] != title or rows[0][1] != content
        if changed:
            now = _utcnow()
            next_no = int(
                cur.execute(
                    "SELECT COALESCE(MAX(version_no), 0) + 1 FROM dbo.versions WHERE document_id = ?",
                    document_id,
                ).fetchall()[0][0]
            )
            cur.execute(
                "UPDATE dbo.documents SET title = ?, content = ?, updated_at = ? WHERE id = ?",
                title, content, now, document_id,
            )
            cur.execute(
                "INSERT INTO dbo.versions (document_id, version_no, title, content, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                document_id, next_no, title, content, note or "保存", now,
            )
    detail = get_document(document_id)
    assert detail is not None
    return detail, changed


def delete_document(document_id: int) -> bool:
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT id, parent_id FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not rows:
            return False
        files = cur.execute(
            "SELECT stored_name FROM dbo.attachments WHERE document_id = ?", document_id
        ).fetchall()
        # FOLIO-7：删除父页面时，子页面提升到被删页的父级，避免整棵子树消失。
        cur.execute(
            "UPDATE dbo.documents SET parent_id = ? WHERE parent_id = ?",
            rows[0][1], document_id,
        )
        # 删除文档时版本与附件行由外键 ON DELETE CASCADE 清理。
        cur.execute("DELETE FROM dbo.documents WHERE id = ?", document_id)
    for item in files:
        _remove_upload(item[0])
    return True


def move_document(document_id: int, parent_id: int | None) -> tuple[bool, str | None]:
    """把文档移动到新的父文档下（parent_id=None 表示移到根）。

    返回 (是否成功, 错误信息)。校验：父必须存在、不能是自己、不能是自己的后代。
    """
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT id, parent_id FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not rows:
            raise KeyError(document_id)
        if parent_id is not None:
            if parent_id == document_id:
                return False, "不能把文档移动到自己下面"
            parent = cur.execute(
                "SELECT 1 FROM dbo.documents WHERE id = ?", parent_id
            ).fetchall()
            if not parent:
                return False, "父文档不存在"
            # 沿新父的祖先链上溯，若遇到自己说明会形成环
            cursor = parent_id
            steps = 0
            while cursor is not None and steps < 50:
                if cursor == document_id:
                    return False, "不能把文档移动到自己的子文档下面"
                up = cur.execute(
                    "SELECT parent_id FROM dbo.documents WHERE id = ?", cursor
                ).fetchall()
                if not up:
                    break
                cursor = up[0][0]
                steps += 1
        cur.execute(
            "UPDATE dbo.documents SET parent_id = ? WHERE id = ?", parent_id, document_id
        )
        return True, None


# ---------------------------------------------------------------------------
# 版本
# ---------------------------------------------------------------------------


def list_versions(document_id: int) -> list[dict] | None:
    with _connect() as conn:
        cur = conn.cursor()
        exists = cur.execute(
            "SELECT 1 FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not exists:
            return None
        rows = cur.execute(
            "SELECT id, version_no, title, note, created_at, DATALENGTH(content) / 2 AS size "
            "FROM dbo.versions WHERE document_id = ? ORDER BY version_no DESC",
            document_id,
        ).fetchall()
        return [
            {
                "id": r[0],
                "versionNo": r[1],
                "title": r[2],
                "note": r[3],
                "createdAt": _iso(r[4]),
                "size": int(r[5] or 0),
            }
            for r in rows
        ]


def get_version(document_id: int, version_id: int) -> dict | None:
    with _connect() as conn:
        rows = conn.cursor().execute(
            "SELECT id, document_id, version_no, title, content, note, created_at "
            "FROM dbo.versions WHERE id = ? AND document_id = ?",
            version_id, document_id,
        ).fetchall()
        if not rows:
            return None
        row = rows[0]
        return {
            "id": row[0],
            "documentId": row[1],
            "versionNo": row[2],
            "title": row[3],
            "content": row[4],
            "note": row[5],
            "createdAt": _iso(row[6]),
        }


def restore_version(document_id: int, version_id: int) -> dict | None:
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT version_no, title, content FROM dbo.versions WHERE id = ? AND document_id = ?",
            version_id, document_id,
        ).fetchall()
        if not rows:
            return None
        old_no, old_title, old_content = rows[0]
        now = _utcnow()
        next_no = int(
            cur.execute(
                "SELECT COALESCE(MAX(version_no), 0) + 1 FROM dbo.versions WHERE document_id = ?",
                document_id,
            ).fetchall()[0][0]
        )
        cur.execute(
            "UPDATE dbo.documents SET title = ?, content = ?, updated_at = ? WHERE id = ?",
            old_title, old_content, now, document_id,
        )
        cur.execute(
            "INSERT INTO dbo.versions (document_id, version_no, title, content, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            document_id, next_no, old_title, old_content, f"恢复自 v{old_no}", now,
        )
    return get_document(document_id)


# ---------------------------------------------------------------------------
# 附件
# ---------------------------------------------------------------------------


def list_attachments(document_id: int) -> list[dict] | None:
    with _connect() as conn:
        cur = conn.cursor()
        exists = cur.execute(
            "SELECT 1 FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not exists:
            return None
        rows = cur.execute(
            f"SELECT {_ATTACHMENT_COLUMNS} FROM dbo.attachments "
            "WHERE document_id = ? ORDER BY id DESC",
            document_id,
        ).fetchall()
        return [_attachment_out(r) for r in rows]


def add_attachment(
    document_id: int,
    file_name: str,
    stored_name: str,
    content_type: str,
    size_bytes: int,
) -> dict:
    with _connect() as conn:
        cur = conn.cursor()
        exists = cur.execute(
            "SELECT 1 FROM dbo.documents WHERE id = ?", document_id
        ).fetchall()
        if not exists:
            raise KeyError(document_id)
        created_at = _utcnow()
        rows = cur.execute(
            "INSERT INTO dbo.attachments "
            "(document_id, file_name, stored_name, content_type, size_bytes, created_at) "
            "OUTPUT INSERTED.id, INSERTED.document_id, INSERTED.file_name, INSERTED.stored_name, "
            "INSERTED.content_type, INSERTED.size_bytes, INSERTED.created_at "
            "VALUES (?, ?, ?, ?, ?, ?)",
            document_id, file_name, stored_name, content_type, size_bytes, created_at,
        ).fetchall()
        return _attachment_out(rows[0])


def get_attachment(attachment_id: int) -> dict | None:
    with _connect() as conn:
        rows = conn.cursor().execute(
            f"SELECT {_ATTACHMENT_COLUMNS} FROM dbo.attachments WHERE id = ?",
            attachment_id,
        ).fetchall()
        if not rows:
            return None
        row = rows[0]
        data = _attachment_out(row)
        data["storedName"] = row[3]
        return data


def delete_attachment(attachment_id: int) -> bool:
    with _connect() as conn:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT stored_name FROM dbo.attachments WHERE id = ?", attachment_id
        ).fetchall()
        if not rows:
            return False
        cur.execute("DELETE FROM dbo.attachments WHERE id = ?", attachment_id)
    _remove_upload(rows[0][0])
    return True


def _remove_upload(stored_name: str) -> None:
    path = upload_dir() / stored_name
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 搜索 & 统计
# ---------------------------------------------------------------------------


def _escape_like(value: str) -> str:
    """SQL Server LIKE 的通配符为 % _ [，统一用反斜杠转义（ESCAPE N'\\'）。"""
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
        .replace("[", "\\[")
    )


def _snippet(content: str, query: str, radius: int = 48) -> str:
    lower = content.lower()
    idx = lower.find(query.lower())
    if idx < 0:
        return make_excerpt(content, 90)
    start = max(0, idx - radius)
    end = min(len(content), idx + len(query) + radius)
    snippet = content[start:end]
    snippet = re.sub(r"\s+", " ", snippet).strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(content):
        snippet = snippet + "…"
    return snippet


def search_documents(query: str, limit: int = 50) -> list[dict]:
    q = query.strip()
    if not q:
        return []
    like = f"%{_escape_like(q)}%"
    with _connect() as conn:
        rows = conn.cursor().execute(
            "SELECT id, title, content, updated_at FROM dbo.documents "
            "WHERE title LIKE ? ESCAPE N'\\' OR content LIKE ? ESCAPE N'\\' "
            "ORDER BY updated_at DESC, id DESC OFFSET 0 ROWS FETCH NEXT ? ROWS ONLY",
            like, like, limit,
        ).fetchall()
    results = []
    ql = q.lower()
    for row in rows:
        title, content = row[1], row[2]
        title_hit = ql in title.lower()
        content_hit = ql in content.lower()
        matched_in = "title" if title_hit and not content_hit else ("both" if title_hit else "content")
        results.append(
            {
                "id": row[0],
                "title": title,
                "snippet": _snippet(content, q),
                "matchedIn": matched_in,
                "updatedAt": _iso(row[3]),
            }
        )
    # 标题命中优先，其次按最近更新倒序（ISO-8601 UTC 定长字符串可直接按字典序比较）
    results.sort(key=lambda r: r["updatedAt"], reverse=True)
    results.sort(key=lambda r: 0 if r["matchedIn"] in ("title", "both") else 1)
    return results


def stats() -> dict:
    with _connect() as conn:
        cur = conn.cursor()
        documents = cur.execute("SELECT COUNT(*) FROM dbo.documents").fetchall()[0][0]
        versions = cur.execute("SELECT COUNT(*) FROM dbo.versions").fetchall()[0][0]
        row = cur.execute(
            "SELECT COUNT(*), COALESCE(SUM(size_bytes), 0) FROM dbo.attachments"
        ).fetchall()[0]
    return {
        "documents": int(documents),
        "versions": int(versions),
        "attachments": int(row[0]),
        "storageBytes": int(row[1]),
    }
