"""SQLite 数据访问层：文档、版本、附件与全文检索。"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

_DATA_DIR: Path | None = None
_DB_PATH: Path | None = None
_UPLOAD_DIR: Path | None = None


def configure(data_dir: str | Path) -> None:
    global _DATA_DIR, _DB_PATH, _UPLOAD_DIR
    base = Path(data_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    _DATA_DIR = base
    _DB_PATH = base / "folio.db"
    _UPLOAD_DIR = base / "uploads"
    _UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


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


def _connect() -> sqlite3.Connection:
    assert _DB_PATH is not None, "db.configure() must be called first"
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    parent_id INTEGER REFERENCES documents(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (document_id, version_no)
);
CREATE INDEX IF NOT EXISTS idx_versions_document ON versions(document_id, version_no DESC);
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_document ON attachments(document_id);
"""


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(SCHEMA)
        # FOLIO-7：旧库幂等迁移——documents 缺 parent_id 列时补列（新库由 SCHEMA 自带）。
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
        if "parent_id" not in columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN parent_id INTEGER "
                "REFERENCES documents(id) ON DELETE SET NULL"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_parent ON documents(parent_id)"
        )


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


def _attachment_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "documentId": row["document_id"],
        "fileName": row["file_name"],
        "contentType": row["content_type"],
        "sizeBytes": row["size_bytes"],
        "createdAt": row["created_at"],
        "url": f"/api/attachments/{row['id']}/download",
    }


def _doc_summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    version_count = conn.execute(
        "SELECT COUNT(*) FROM versions WHERE document_id = ?", (row["id"],)
    ).fetchone()[0]
    attachment_count = conn.execute(
        "SELECT COUNT(*) FROM attachments WHERE document_id = ?", (row["id"],)
    ).fetchone()[0]
    return {
        "id": row["id"],
        "title": row["title"],
        "excerpt": make_excerpt(row["content"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "versionCount": version_count,
        "attachmentCount": attachment_count,
        "parentId": row["parent_id"],
    }


def list_documents() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        return [_doc_summary(conn, row) for row in rows]


def _breadcrumb(conn: sqlite3.Connection, row: sqlite3.Row) -> list[dict]:
    """自根到当前页的祖先链（含自身），最多 50 层，防止脏数据成环。"""
    trail: list[dict] = [{"id": row["id"], "title": row["title"]}]
    parent_id = row["parent_id"]
    seen = {row["id"]}
    while parent_id is not None and parent_id not in seen and len(trail) < 50:
        seen.add(parent_id)
        parent = conn.execute(
            "SELECT id, title, parent_id FROM documents WHERE id = ?", (parent_id,)
        ).fetchone()
        if parent is None:
            break
        trail.insert(0, {"id": parent["id"], "title": parent["title"]})
        parent_id = parent["parent_id"]
    return trail


def get_document(document_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            return None
        summary = _doc_summary(conn, row)
        attachments = conn.execute(
            "SELECT * FROM attachments WHERE document_id = ? ORDER BY id DESC",
            (document_id,),
        ).fetchall()
        summary["content"] = row["content"]
        summary["attachments"] = [_attachment_out(a) for a in attachments]
        summary["breadcrumb"] = _breadcrumb(conn, row)
        return summary


def create_document(title: str, content: str, parent_id: int | None = None) -> dict:
    now = now_iso()
    with _connect() as conn:
        if parent_id is not None:
            parent = conn.execute(
                "SELECT 1 FROM documents WHERE id = ?", (parent_id,)
            ).fetchone()
            if parent is None:
                raise ValueError("父文档不存在")
        cur = conn.execute(
            "INSERT INTO documents (title, content, created_at, updated_at, parent_id) VALUES (?, ?, ?, ?, ?)",
            (title, content, now, now, parent_id),
        )
        doc_id = cur.lastrowid
        conn.execute(
            "INSERT INTO versions (document_id, version_no, title, content, note, created_at) "
            "VALUES (?, 1, ?, ?, '创建文档', ?)",
            (doc_id, title, content, now),
        )
    result = get_document(doc_id)
    assert result is not None
    return result


def update_document(
    document_id: int, title: str, content: str, note: str | None = None
) -> tuple[dict, bool]:
    """更新文档；内容或标题有变化时追加新版本。返回 (详情, 是否新建版本)。"""
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(document_id)
        changed = row["title"] != title or row["content"] != content
        if changed:
            now = now_iso()
            next_no = conn.execute(
                "SELECT COALESCE(MAX(version_no), 0) + 1 FROM versions WHERE document_id = ?",
                (document_id,),
            ).fetchone()[0]
            conn.execute(
                "UPDATE documents SET title = ?, content = ?, updated_at = ? WHERE id = ?",
                (title, content, now, document_id),
            )
            conn.execute(
                "INSERT INTO versions (document_id, version_no, title, content, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (document_id, next_no, title, content, note or "保存", now),
            )
    detail = get_document(document_id)
    assert detail is not None
    return detail, changed


def delete_document(document_id: int) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, parent_id FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            return False
        files = conn.execute(
            "SELECT stored_name FROM attachments WHERE document_id = ?", (document_id,)
        ).fetchall()
        # FOLIO-7：删除父页面时，子页面提升到被删页的父级，避免整棵子树消失。
        conn.execute(
            "UPDATE documents SET parent_id = ? WHERE parent_id = ?",
            (row["parent_id"], document_id),
        )
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    for item in files:
        _remove_upload(item["stored_name"])
    return True


def move_document(document_id: int, parent_id: int | None) -> tuple[bool, str | None]:
    """把文档移动到新的父文档下（parent_id=None 表示移到根）。

    返回 (是否成功, 错误信息)。校验：父必须存在、不能是自己、不能是自己的后代。
    """
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, parent_id FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(document_id)
        if parent_id is not None:
            if parent_id == document_id:
                return False, "不能把文档移动到自己下面"
            parent = conn.execute(
                "SELECT 1 FROM documents WHERE id = ?", (parent_id,)
            ).fetchone()
            if parent is None:
                return False, "父文档不存在"
            # 沿新父的祖先链上溯，若遇到自己说明会形成环
            cursor = parent_id
            steps = 0
            while cursor is not None and steps < 50:
                if cursor == document_id:
                    return False, "不能把文档移动到自己的子文档下面"
                up = conn.execute(
                    "SELECT parent_id FROM documents WHERE id = ?", (cursor,)
                ).fetchone()
                if up is None:
                    break
                cursor = up["parent_id"]
                steps += 1
        conn.execute(
            "UPDATE documents SET parent_id = ? WHERE id = ?", (parent_id, document_id)
        )
        return True, None


# ---------------------------------------------------------------------------
# 版本
# ---------------------------------------------------------------------------


def list_versions(document_id: int) -> list[dict] | None:
    with _connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if exists is None:
            return None
        rows = conn.execute(
            "SELECT id, version_no, title, note, created_at, LENGTH(content) AS size "
            "FROM versions WHERE document_id = ? ORDER BY version_no DESC",
            (document_id,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "versionNo": r["version_no"],
                "title": r["title"],
                "note": r["note"],
                "createdAt": r["created_at"],
                "size": r["size"],
            }
            for r in rows
        ]


def get_version(document_id: int, version_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM versions WHERE id = ? AND document_id = ?",
            (version_id, document_id),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "documentId": row["document_id"],
            "versionNo": row["version_no"],
            "title": row["title"],
            "content": row["content"],
            "note": row["note"],
            "createdAt": row["created_at"],
        }


def restore_version(document_id: int, version_id: int) -> dict | None:
    with _connect() as conn:
        old = conn.execute(
            "SELECT * FROM versions WHERE id = ? AND document_id = ?",
            (version_id, document_id),
        ).fetchone()
        if old is None:
            return None
        now = now_iso()
        next_no = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM versions WHERE document_id = ?",
            (document_id,),
        ).fetchone()[0]
        conn.execute(
            "UPDATE documents SET title = ?, content = ?, updated_at = ? WHERE id = ?",
            (old["title"], old["content"], now, document_id),
        )
        conn.execute(
            "INSERT INTO versions (document_id, version_no, title, content, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (document_id, next_no, old["title"], old["content"], f"恢复自 v{old['version_no']}", now),
        )
    return get_document(document_id)


# ---------------------------------------------------------------------------
# 附件
# ---------------------------------------------------------------------------


def list_attachments(document_id: int) -> list[dict] | None:
    with _connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if exists is None:
            return None
        rows = conn.execute(
            "SELECT * FROM attachments WHERE document_id = ? ORDER BY id DESC",
            (document_id,),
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
        exists = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if exists is None:
            raise KeyError(document_id)
        cur = conn.execute(
            "INSERT INTO attachments (document_id, file_name, stored_name, content_type, size_bytes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (document_id, file_name, stored_name, content_type, size_bytes, now_iso()),
        )
        att_id = cur.lastrowid
        row = conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
        return _attachment_out(row)


def get_attachment(attachment_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
        if row is None:
            return None
        data = _attachment_out(row)
        data["storedName"] = row["stored_name"]
        return data


def delete_attachment(attachment_id: int) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT stored_name FROM attachments WHERE id = ?", (attachment_id,)
        ).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
    _remove_upload(row["stored_name"])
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
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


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
        rows = conn.execute(
            "SELECT * FROM documents WHERE title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\' "
            "ORDER BY updated_at DESC, id DESC LIMIT ?",
            (like, like, limit),
        ).fetchall()
    results = []
    ql = q.lower()
    for row in rows:
        title_hit = ql in row["title"].lower()
        content_hit = ql in row["content"].lower()
        matched_in = "title" if title_hit and not content_hit else ("both" if title_hit else "content")
        results.append(
            {
                "id": row["id"],
                "title": row["title"],
                "snippet": _snippet(row["content"], q),
                "matchedIn": matched_in,
                "updatedAt": row["updated_at"],
            }
        )
    # 标题命中优先，其次按最近更新倒序
    results.sort(key=lambda r: r["updatedAt"], reverse=True)
    results.sort(key=lambda r: 0 if r["matchedIn"] in ("title", "both") else 1)
    return results


def stats() -> dict:
    with _connect() as conn:
        documents = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        versions = conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
        attachments = conn.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]
        storage_bytes = conn.execute(
            "SELECT COALESCE(SUM(size_bytes), 0) FROM attachments"
        ).fetchone()[0]
    return {
        "documents": documents,
        "versions": versions,
        "attachments": attachments,
        "storageBytes": storage_bytes,
    }
