"""Folio 后端 API 测试（pytest + FastAPI TestClient + SQL Server）。

测试库默认 folio_test（自动在目标 SQL Server 上创建），连接串沿用 FOLIO_DB_* 环境变量；
如需单独指定测试库连接，可设置 FOLIO_TEST_DB_CONNECTION（此时需自行保证库已存在）。
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pyodbc
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth as folio_auth  # noqa: E402
from app import db as folio_db  # noqa: E402
from app.main import create_app  # noqa: E402

TEST_DB_NAME = os.environ.get("FOLIO_TEST_DB_NAME", "folio_test")


def _test_connection() -> str:
    explicit = os.environ.get("FOLIO_TEST_DB_CONNECTION", "").strip()
    if explicit:
        return explicit
    return folio_db.build_connection_string(database=TEST_DB_NAME)


def _reset_tables(connection: str) -> None:
    conn = pyodbc.connect(connection, autocommit=True, timeout=10)
    try:
        cur = conn.cursor()
        for table in ("attachments", "versions", "documents"):
            cur.execute(f"DELETE FROM dbo.{table};")
            cur.execute(
                f"IF IDENT_CURRENT(N'dbo.{table}') > 0 "
                f"DBCC CHECKIDENT (N'dbo.{table}', RESEED, 0) WITH NO_INFOMSGS;"
            )
    finally:
        conn.close()


@pytest.fixture(scope="session", autouse=True)
def _ensure_test_database():
    if not os.environ.get("FOLIO_TEST_DB_CONNECTION", "").strip():
        master = pyodbc.connect(
            folio_db.build_connection_string(database="master"), autocommit=True, timeout=10
        )
        try:
            master.cursor().execute(
                f"IF DB_ID(N'{TEST_DB_NAME}') IS NULL CREATE DATABASE [{TEST_DB_NAME}]"
            )
        finally:
            master.close()
    yield


@pytest.fixture()
def client(tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>Folio SPA</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('folio')", encoding="utf-8")
    connection = _test_connection()
    app = create_app(data_dir=tmp_path / "data", static_dir=static, db_connection=connection)
    with TestClient(app) as c:
        # 启动生命周期内已完成建表，用例之间清空数据并重置自增。
        _reset_tables(connection)
        # FOLIO-4：默认启用 SSO，接口测试统一带上已登录会话 Cookie。
        c.cookies.set(folio_auth.COOKIE_NAME, folio_auth.issue_token("agent@sso.com", "Agent"))
        yield c


def test_folio4_sso_requires_login_and_exposes_config(client):
    client.cookies.clear()
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/stats").status_code == 401
    # 健康检查与登录入口保持公开。
    assert client.get("/api/health").status_code == 200

    cfg = client.get("/api/auth/sso/config")
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["enabled"] is True
    assert body["clientId"] == "folio"
    assert body["loginUrl"].startswith("http")
    assert "clientId=folio" in body["loginUrl"]
    assert "redirectUri=" in body["loginUrl"]
    assert body["logoutUrl"].endswith("/logout")

    session = client.get("/api/auth/session").json()
    assert session["authenticated"] is False
    assert session["loginUrl"] == body["loginUrl"]


def test_folio4_sso_callback_sets_cookie_and_logout_clears(client, monkeypatch):
    client.cookies.clear()

    def fake_validate(ticket: str):
        assert ticket == "one-time-ticket"
        return {"email": "admin@sso.com", "displayName": "Admin", "sessionHash": "sid-hash"}

    monkeypatch.setattr(folio_auth, "validate_ticket", fake_validate)
    monkeypatch.setattr(folio_auth, "session_is_valid", lambda identity: bool(identity))

    resp = client.get(
        "/api/auth/sso/callback",
        params={"ticket": "one-time-ticket", "state": "st", "next": "/doc/12"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "/doc/12"
    assert folio_auth.COOKIE_NAME in resp.cookies or folio_auth.COOKIE_NAME in client.cookies

    session = client.get("/api/auth/session").json()
    assert session["authenticated"] is True
    assert session["email"] == "admin@sso.com"
    assert session["displayName"] == "Admin"
    assert client.get("/api/documents").status_code == 200
    me = client.get("/api/auth/me").json()
    assert me == {"email": "admin@sso.com", "displayName": "Admin"}

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/documents").status_code == 401

    # 再次用同一张已失效票据回调（mock 返回 None）应回到登录页并带错误标记。
    monkeypatch.setattr(folio_auth, "validate_ticket", lambda ticket: None)
    bad = client.get("/api/auth/sso/callback", params={"ticket": "expired", "next": "//evil.example"}, follow_redirects=False)
    assert bad.status_code == 302
    assert bad.headers["location"] == "/login?error=sso"


def test_folio4_sso_next_is_sanitized(client, monkeypatch):
    client.cookies.clear()
    monkeypatch.setattr(
        folio_auth,
        "validate_ticket",
        lambda ticket: {"email": "agent@sso.com", "displayName": "Agent", "sessionHash": None},
    )
    resp = client.get(
        "/api/auth/sso/callback",
        params={"ticket": "t", "next": "//evil.example/path"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "/"
    assert folio_auth.safe_next("https://evil.example") == "/"
    assert folio_auth.safe_next("/doc/3") == "/doc/3"


def test_folio4_expired_or_tampered_token_rejected(client):
    client.cookies.clear()
    client.cookies.set(folio_auth.COOKIE_NAME, "tampered.token")
    assert client.get("/api/documents").status_code == 401


def create_doc(client, title="我的第一篇文档", content="# 标题\n\n这是正文"):
    resp = client.post("/api/documents", json={"title": title, "content": content})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_health_and_static(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["service"] == "folio"
    assert r.json()["database"] == "ok"

    r = client.get("/")
    assert r.status_code == 200
    assert "Folio SPA" in r.text

    r = client.get("/assets/app.js")
    assert r.status_code == 200
    assert "folio" in r.text

    r = client.get("/some/spa/route")
    assert r.status_code == 200
    assert "Folio SPA" in r.text

    assert client.get("/api/not-exists").status_code == 404


def test_document_crud_and_versions(client):
    doc = create_doc(client)
    assert doc["title"] == "我的第一篇文档"
    assert doc["versionCount"] == 1
    doc_id = doc["id"]

    listed = client.get("/api/documents").json()
    assert len(listed) == 1
    assert listed[0]["id"] == doc_id
    assert "这是正文" in listed[0]["excerpt"]

    # 更新生成新版本
    r = client.put(
        f"/api/documents/{doc_id}",
        json={"title": "我的第一篇文档（修订）", "content": "# 标题\n\n修订后的正文内容", "note": "补充内容"},
    )
    assert r.status_code == 200
    updated = r.json()
    assert updated["versionCount"] == 2
    assert updated["content"].endswith("修订后的正文内容")

    # 内容未变化时不追加版本
    r = client.put(
        f"/api/documents/{doc_id}",
        json={"title": updated["title"], "content": updated["content"]},
    )
    assert r.json()["versionCount"] == 2

    versions = client.get(f"/api/documents/{doc_id}/versions").json()
    assert [v["versionNo"] for v in versions] == [2, 1]
    assert versions[0]["note"] == "补充内容"

    v1 = client.get(f"/api/documents/{doc_id}/versions/{versions[1]['id']}").json()
    assert v1["content"] == "# 标题\n\n这是正文"

    # 恢复到 v1 生成 v3
    restored = client.post(f"/api/documents/{doc_id}/versions/{versions[1]['id']}/restore").json()
    assert restored["versionCount"] == 3
    assert restored["content"] == "# 标题\n\n这是正文"
    v3 = client.get(f"/api/documents/{doc_id}/versions").json()[0]
    assert v3["note"] == "恢复自 v1"

    stats = client.get("/api/stats").json()
    assert stats["documents"] == 1 and stats["versions"] == 3


def test_title_validation_and_not_found(client):
    assert client.post("/api/documents", json={"title": "   ", "content": "x"}).status_code == 422
    assert client.get("/api/documents/9999").status_code == 404
    assert client.put("/api/documents/9999", json={"title": "a", "content": ""}).status_code == 404
    assert client.delete("/api/documents/9999").status_code == 404
    assert client.get("/api/documents/9999/versions").status_code == 404


def test_attachment_lifecycle_and_delete(client):
    doc = create_doc(client, title="附件测试", content="见附件")
    doc_id = doc["id"]

    files = {"file": ("需求说明 v1.txt", io.BytesIO("附件正文内容".encode("utf-8")), "text/plain")}
    r = client.post(f"/api/documents/{doc_id}/attachments", files=files)
    assert r.status_code == 201, r.text
    att = r.json()
    assert att["fileName"] == "需求说明 v1.txt"
    assert att["sizeBytes"] == len("附件正文内容".encode("utf-8"))
    assert att["url"] == f"/api/attachments/{att['id']}/download"

    listed = client.get(f"/api/documents/{doc_id}/attachments").json()
    assert len(listed) == 1

    dl = client.get(att["url"])
    assert dl.status_code == 200
    assert dl.content.decode("utf-8") == "附件正文内容"
    assert "attachment" in dl.headers["content-disposition"]

    inline = client.get(att["url"] + "?inline=1")
    assert inline.status_code == 200
    assert "inline" in inline.headers["content-disposition"]

    detail = client.get(f"/api/documents/{doc_id}").json()
    assert detail["attachmentCount"] == 1
    assert detail["attachments"][0]["id"] == att["id"]

    # 路径穿越文件名被收敛为纯文件名
    files2 = {"file": ("../../evil.md", io.BytesIO(b"# hi"), "text/markdown")}
    att2 = client.post(f"/api/documents/{doc_id}/attachments", files=files2).json()
    assert att2["fileName"] == "evil.md"

    assert client.delete(f"/api/attachments/{att2['id']}").status_code == 204
    assert client.get(att2["url"]).status_code == 404

    # 删除文档级联删除附件与文件
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/documents/{doc_id}").status_code == 404
    assert client.get(att["url"]).status_code == 404
    assert client.get("/api/documents").json() == []


def test_attachment_requires_existing_document(client):
    files = {"file": ("a.txt", io.BytesIO(b"x"), "text/plain")}
    assert client.post("/api/documents/999/attachments", files=files).status_code == 404
    assert client.get("/api/documents/999/attachments").status_code == 404


def test_search_ranks_title_and_builds_snippet(client):
    d1 = create_doc(client, title="会议纪要", content="本周讨论了产品路线图和发布计划")
    d2 = create_doc(client, title="路线图草稿", content="这是路线图的初稿，包含里程碑")
    d3 = create_doc(client, title="随手记", content="今天天气不错，适合散步")
    assert d1["id"] and d2["id"] and d3["id"]

    # 标题命中的排在前面
    data = client.get("/api/search", params={"q": "路线图"}).json()
    assert data["count"] == 2
    assert data["results"][0]["id"] == d2["id"]
    assert data["results"][0]["matchedIn"] in ("title", "both")
    assert "路线图" in data["results"][0]["snippet"]

    # 仅正文命中
    data = client.get("/api/search", params={"q": "天气"}).json()
    assert data["count"] == 1
    assert data["results"][0]["id"] == d3["id"]
    assert data["results"][0]["matchedIn"] == "content"

    # 空查询返回空结果
    assert client.get("/api/search", params={"q": "  "}).json()["count"] == 0
    # 通配符按字面量处理
    assert client.get("/api/search", params={"q": "%"}).json()["count"] == 0


def test_search_treats_like_wildcards_literally(client):
    # SQL Server LIKE 额外把 [ 当通配符，必须与 % _ 一样按字面量检索。
    doc = create_doc(client, title="引用[1] 与 100% 完成", content="含下划线 a_b 与方括号 [x]")
    for q in ("[1]", "[x]", "a_b", "100%"):
        data = client.get("/api/search", params={"q": q}).json()
        assert data["count"] == 1, q
        assert data["results"][0]["id"] == doc["id"]
    assert client.get("/api/search", params={"q": "a[b"}).json()["count"] == 0


def test_large_content_and_unicode_roundtrip(client):
    content = "# 大文档 📄\n\n" + ("中文内容 emoji 😀 line\n" * 2000)
    doc = create_doc(client, title="大文档 📄 往返", content=content)
    assert doc["title"] == "大文档 📄 往返"
    got = client.get(f"/api/documents/{doc['id']}").json()
    assert got["content"] == content
    versions = client.get(f"/api/documents/{doc['id']}/versions").json()
    assert versions[0]["size"] >= len(content)
    updated = client.put(
        f"/api/documents/{doc['id']}", json={"title": doc["title"], "content": content + "\n追加"}
    ).json()
    assert updated["content"].endswith("追加")
    assert updated["updatedAt"] >= doc["updatedAt"]


# ---------------------------------------------------------------------------
# FOLIO-7：文档层级树、面包屑与页面移动
# ---------------------------------------------------------------------------


def create_child(client, parent_id, title="子页面", content="子页面内容"):
    resp = client.post(
        "/api/documents", json={"title": title, "content": content, "parent_id": parent_id}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_folio7_parent_child_and_breadcrumb(client):
    root = create_doc(client, title="需求管理")
    child = create_child(client, root["id"], title="登录模块需求")
    grand = create_child(client, child["id"], title="验证码子需求")

    # 列表返回 parentId
    listing = {d["id"]: d for d in client.get("/api/documents").json()}
    assert listing[root["id"]]["parentId"] is None
    assert listing[child["id"]]["parentId"] == root["id"]
    assert listing[grand["id"]]["parentId"] == child["id"]

    # 详情返回自根到当前的面包屑
    crumbs = client.get(f"/api/documents/{grand['id']}").json()["breadcrumb"]
    assert [c["id"] for c in crumbs] == [root["id"], child["id"], grand["id"]]
    assert [c["title"] for c in crumbs] == ["需求管理", "登录模块需求", "验证码子需求"]
    # 根文档面包屑只有自己
    assert [c["id"] for c in client.get(f"/api/documents/{root['id']}").json()["breadcrumb"]] == [root["id"]]


def test_folio7_invalid_parent_rejected(client):
    assert client.post("/api/documents", json={"title": "孤儿", "parent_id": 999}).status_code == 422


def test_folio7_move_with_cycle_guard(client):
    root = create_doc(client, title="父页面")
    child = create_child(client, root["id"], title="子页面")

    # 移到根
    ok = client.post(f"/api/documents/{child['id']}/move", json={"parent_id": None})
    assert ok.status_code == 200
    assert ok.json()["parentId"] is None

    # 移回父下
    assert client.post(f"/api/documents/{child['id']}/move", json={"parent_id": root["id"]}).status_code == 200

    # 不能移到自己下面
    assert client.post(f"/api/documents/{root['id']}/move", json={"parent_id": root["id"]}).status_code == 422
    # 不能移到自己的子孙下面（成环）
    assert client.post(f"/api/documents/{root['id']}/move", json={"parent_id": child["id"]}).status_code == 422
    # 父不存在
    assert client.post(f"/api/documents/{root['id']}/move", json={"parent_id": 999}).status_code == 422
    # 文档不存在
    assert client.post("/api/documents/999/move", json={"parent_id": None}).status_code == 404


def test_folio7_delete_parent_reparents_children(client):
    root = create_doc(client, title="上级")
    mid = create_child(client, root["id"], title="中间层")
    leaf = create_child(client, mid["id"], title="叶子页")

    assert client.delete(f"/api/documents/{mid['id']}").status_code == 204
    after = {d["id"]: d for d in client.get("/api/documents").json()}
    assert leaf["id"] in after
    assert after[leaf["id"]]["parentId"] == root["id"]
    # 叶子的面包屑不再包含已删除的中间层
    crumbs = client.get(f"/api/documents/{leaf['id']}").json()["breadcrumb"]
    assert [c["id"] for c in crumbs] == [root["id"], leaf["id"]]


def _mcp(client, method, params=None, msg_id=1):
    payload = {"jsonrpc": "2.0", "method": method}
    if msg_id is not None:
        payload["id"] = msg_id
    if params is not None:
        payload["params"] = params
    return client.post("/api/mcp", json=payload)


def test_folio11_mcp_protocol_and_read_tools(client):
    doc = create_doc(client, title="MCP 接入说明", content="Folio 支持 MCP 只读查询文档。")
    create_child(client, doc["id"], title="子页面 MCP 说明", content="子页面正文")

    # initialize 握手
    r = _mcp(client, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}})
    assert r.status_code == 200
    init = r.json()["result"]
    assert init["protocolVersion"] == "2024-11-05"
    assert init["capabilities"]["tools"] == {"listChanged": False}
    assert init["serverInfo"]["name"] == "folio"

    # notifications/initialized 返回 202 且无 body
    r = _mcp(client, "notifications/initialized", msg_id=None)
    assert r.status_code == 202
    assert r.content == b""

    # tools/list 列出 6 个只读工具
    r = _mcp(client, "tools/list")
    names = [t["name"] for t in r.json()["result"]["tools"]]
    assert names == [
        "list_documents", "get_document", "search_documents", "list_document_versions", "list_attachments", "get_stats",
        "create_document", "update_document",
    ]

    def call(name, arguments=None):
        resp = _mcp(client, "tools/call", {"name": name, "arguments": arguments or {}})
        assert resp.status_code == 200
        return resp.json()["result"]

    # list_documents
    docs = json.loads(call("list_documents")["content"][0]["text"])
    assert {d["id"] for d in docs} == {d["id"] for d in client.get("/api/documents").json()}

    # get_document 含正文与面包屑
    detail = json.loads(call("get_document", {"documentId": doc["id"]})["content"][0]["text"])
    assert detail["title"] == "MCP 接入说明"
    assert "只读查询" in detail["content"]

    # search_documents
    search = json.loads(call("search_documents", {"query": "MCP"})["content"][0]["text"])
    assert search["count"] == 2
    assert search["results"][0]["matchedIn"] in ("title", "both")

    # versions / attachments / stats
    versions = json.loads(call("list_document_versions", {"documentId": doc["id"]})["content"][0]["text"])
    assert len(versions) == 1
    assert json.loads(call("list_attachments", {"documentId": doc["id"]})["content"][0]["text"]) == []
    stats = json.loads(call("get_stats")["content"][0]["text"])
    assert stats["documents"] == 2

    # 不存在的文档与未知工具均以 isError 返回
    missing = call("get_document", {"documentId": 99999})
    assert missing["isError"] is True
    unknown = call("no_such_tool")
    assert unknown["isError"] is True
    assert "未知工具" in unknown["content"][0]["text"]

    # 未登录不可访问 /api/mcp
    client.cookies.clear()
    assert _mcp(client, "tools/list").status_code == 401


def test_folio11_mcp_create_and_update_document(client):
    def call(name, arguments=None):
        resp = _mcp(client, "tools/call", {"name": name, "arguments": arguments or {}})
        assert resp.status_code == 200
        return resp.json()["result"]

    # 通过 MCP 新建根文档
    created = call("create_document", {"title": "  MCP 新建文档  ", "content": "# 初稿\n\n由 MCP 创建"})
    assert "isError" not in created
    doc = json.loads(created["content"][0]["text"])
    assert doc["id"] > 0
    assert doc["title"] == "MCP 新建文档"
    assert doc["content"] == "# 初稿\n\n由 MCP 创建"
    assert doc["parentId"] is None
    assert [c["id"] for c in doc["breadcrumb"]] == [doc["id"]]

    # 通过 REST 也能读到同一篇文档
    fetched = client.get(f"/api/documents/{doc['id']}").json()
    assert fetched["title"] == "MCP 新建文档"

    # 在父文档下新建子文档
    child = json.loads(call("create_document", {"title": "子文档", "content": "子正文", "parentId": doc["id"]})["content"][0]["text"])
    assert child["parentId"] == doc["id"]
    assert [c["id"] for c in child["breadcrumb"]] == [doc["id"], child["id"]]

    # 通过 MCP 更新标题与正文，生成新版本并记录备注
    updated = call("update_document", {"documentId": doc["id"], "title": "MCP 新建文档（修订）", "content": "修订后的正文", "note": "MCP 更新"})
    assert "isError" not in updated
    payload = json.loads(updated["content"][0]["text"])
    assert payload["versionCreated"] is True
    assert payload["document"]["title"] == "MCP 新建文档（修订）"
    assert payload["document"]["content"] == "修订后的正文"
    versions = json.loads(call("list_document_versions", {"documentId": doc["id"]})["content"][0]["text"])
    assert sorted(v["versionNo"] for v in versions) == [1, 2]
    assert versions[0]["versionNo"] == 2 and versions[0]["note"] == "MCP 更新"

    # 仅传 documentId：未传字段保持原值，不产生新版本
    noop = json.loads(call("update_document", {"documentId": doc["id"]})["content"][0]["text"])
    assert noop["versionCreated"] is False
    assert noop["document"]["title"] == "MCP 新建文档（修订）"
    assert noop["document"]["content"] == "修订后的正文"

    # 只改正文：标题保持原值
    content_only = json.loads(call("update_document", {"documentId": doc["id"], "content": "仅更新正文"})["content"][0]["text"])
    assert content_only["versionCreated"] is True
    assert content_only["document"]["title"] == "MCP 新建文档（修订）"
    assert content_only["document"]["content"] == "仅更新正文"

    # 参数校验与不存在的文档返回 isError
    assert call("create_document", {"title": "   "})["isError"] is True
    assert call("create_document", {})["isError"] is True
    assert call("create_document", {"title": "x" * 201})["isError"] is True
    bad_parent = call("create_document", {"title": "孤儿", "parentId": 99999})
    assert bad_parent["isError"] is True
    assert "父文档不存在" in bad_parent["content"][0]["text"]
    missing = call("update_document", {"documentId": 99999, "content": "x"})
    assert missing["isError"] is True
    assert "文档不存在" in missing["content"][0]["text"]
    bad_note = call("update_document", {"documentId": doc["id"], "note": "n" * 121})
    assert bad_note["isError"] is True
    bad_type = call("update_document", {"documentId": doc["id"], "content": 123})
    assert bad_type["isError"] is True

    # 统计反映新增文档
    stats = json.loads(call("get_stats")["content"][0]["text"])
    assert stats["documents"] == 2
