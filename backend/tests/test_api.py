"""Folio 后端 API 测试（pytest + FastAPI TestClient）。"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth as folio_auth  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>Folio SPA</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('folio')", encoding="utf-8")
    app = create_app(data_dir=tmp_path / "data", static_dir=static)
    with TestClient(app) as c:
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
