"""Folio 文档管理平台 FastAPI 入口。"""
from __future__ import annotations

import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import auth, db, mcp
from .schemas import DocumentCreate, DocumentMove, DocumentUpdate

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")


def _safe_file_name(raw: str | None) -> str:
    name = (raw or "").replace("\\", "/").split("/")[-1].strip().replace("\x00", "")
    name = re.sub(r"[\r\n\t]", " ", name)
    if not name:
        name = "file"
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 10:
            name = stem[: 180 - len(ext) - 1] + "." + ext
        else:
            name = name[:180]
    return name


def _stored_name(file_name: str) -> str:
    suffix = Path(file_name).suffix.lower()
    if not _SAFE_EXT.match(suffix):
        suffix = ""
    return uuid.uuid4().hex + suffix


def create_app(
    data_dir: str | Path | None = None,
    static_dir: str | Path | None = None,
    db_connection: str | None = None,
) -> FastAPI:
    resolved_data = Path(
        data_dir or os.environ.get("FOLIO_DATA_DIR") or (Path(__file__).resolve().parents[1] / "data")
    )
    db.configure(resolved_data, connection=db_connection)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # 启动时幂等建表（SQL Server）；数据库不可用时启动失败，交由 systemd 重试。
        db.init_db()
        yield

    app = FastAPI(
        title="Folio API",
        version="1.0.0",
        description="个人文档与知识管理平台 API",
        lifespan=lifespan,
    )
    app.state.data_dir = resolved_data
    app.state.static_dir = (
        Path(static_dir).resolve()
        if static_dir
        else Path(
            os.environ.get("FOLIO_STATIC_DIR")
            or (Path(__file__).resolve().parents[1] / "static")
        ).resolve()
    )

    # ---------------- 健康检查 ----------------
    @app.get("/api/health")
    def health() -> dict:
        try:
            db.ping()
        except Exception:
            raise HTTPException(status_code=503, detail="数据库不可用") from None
        return {
            "status": "ok",
            "service": "folio",
            "version": "1.0.0",
            "database": "ok",
            "time": db.now_iso(),
        }

    @app.get("/api/stats")
    def stats() -> dict:
        return db.stats()

    # ---------------- FOLIO-4：统一身份认证（SSO） ----------------
    @app.middleware("http")
    async def sso_auth_guard(request: Request, call_next):
        path = request.url.path
        if (
            auth.sso_enabled()
            and path.startswith("/api/")
            and path != "/api/health"
            and not path.startswith("/api/auth/")
        ):
            identity = auth.resolve_identity(request)
            if identity is None or not await run_in_threadpool(auth.session_is_valid, identity):
                return JSONResponse(
                    {"detail": "未登录或登录已过期"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    @app.get("/api/auth/sso/config")
    def auth_sso_config() -> dict:
        return auth.public_config()

    @app.get("/api/auth/session")
    def auth_session(request: Request) -> dict:
        config = auth.public_config()
        if not config["enabled"]:
            return {"authenticated": True, "email": "", "displayName": "本地用户", **config}
        identity = auth.resolve_identity(request)
        if identity is not None and auth.session_is_valid(identity):
            return {
                "authenticated": True,
                "email": identity["sub"],
                "displayName": identity.get("name") or identity["sub"],
                **config,
            }
        return {"authenticated": False, "email": None, "displayName": None, **config}

    @app.get("/api/auth/me")
    def auth_me(request: Request) -> dict:
        identity = auth.require_identity(request)
        return {"email": identity["sub"], "displayName": identity.get("name") or identity["sub"]}

    @app.get("/api/auth/sso/callback")
    def auth_sso_callback(
        ticket: str = Query(default=""),
        state: str = Query(default=""),
        next: str = Query(default="/"),
    ):
        target = auth.safe_next(next)
        if not auth.sso_enabled():
            return RedirectResponse(target, status_code=302)
        identity = auth.validate_ticket(ticket)
        if identity is None:
            return RedirectResponse("/login?error=sso", status_code=302)
        token = auth.issue_token(identity["email"], identity["displayName"], identity.get("sessionHash"))
        response = RedirectResponse(target, status_code=302)
        response.set_cookie(
            auth.COOKIE_NAME,
            token,
            max_age=auth.TOKEN_TTL_HOURS * 3600,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return response

    @app.post("/api/auth/logout")
    def auth_logout() -> JSONResponse:
        response = JSONResponse({"ok": True})
        response.delete_cookie(auth.COOKIE_NAME, path="/")
        return response

    # ---------------- 文档 ----------------
    @app.get("/api/documents")
    def list_documents() -> list[dict]:
        return db.list_documents()

    @app.post("/api/documents", status_code=201)
    def create_document(payload: DocumentCreate) -> dict:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="标题不能为空")
        try:
            return db.create_document(title, payload.content, payload.parent_id)
        except ValueError as err:
            raise HTTPException(status_code=422, detail=str(err)) from None

    @app.get("/api/documents/{document_id}")
    def get_document(document_id: int) -> dict:
        doc = db.get_document(document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="文档不存在")
        return doc

    @app.put("/api/documents/{document_id}")
    def update_document(document_id: int, payload: DocumentUpdate) -> dict:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="标题不能为空")
        try:
            detail, _created = db.update_document(document_id, title, payload.content, payload.note)
        except KeyError:
            raise HTTPException(status_code=404, detail="文档不存在") from None
        return detail

    @app.delete("/api/documents/{document_id}", status_code=204)
    def delete_document(document_id: int) -> None:
        if not db.delete_document(document_id):
            raise HTTPException(status_code=404, detail="文档不存在")

    @app.post("/api/documents/{document_id}/move")
    def move_document(document_id: int, payload: DocumentMove) -> dict:
        try:
            ok, error = db.move_document(document_id, payload.parent_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="文档不存在") from None
        if not ok:
            raise HTTPException(status_code=422, detail=error)
        return db.get_document(document_id) or {}

    # ---------------- 版本 ----------------
    @app.get("/api/documents/{document_id}/versions")
    def list_versions(document_id: int) -> list[dict]:
        versions = db.list_versions(document_id)
        if versions is None:
            raise HTTPException(status_code=404, detail="文档不存在")
        return versions

    @app.get("/api/documents/{document_id}/versions/{version_id}")
    def get_version(document_id: int, version_id: int) -> dict:
        version = db.get_version(document_id, version_id)
        if version is None:
            raise HTTPException(status_code=404, detail="版本不存在")
        return version

    @app.post("/api/documents/{document_id}/versions/{version_id}/restore")
    def restore_version(document_id: int, version_id: int) -> dict:
        detail = db.restore_version(document_id, version_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="版本不存在")
        return detail

    # ---------------- 附件 ----------------
    @app.get("/api/documents/{document_id}/attachments")
    def list_attachments(document_id: int) -> list[dict]:
        items = db.list_attachments(document_id)
        if items is None:
            raise HTTPException(status_code=404, detail="文档不存在")
        return items

    @app.post("/api/documents/{document_id}/attachments", status_code=201)
    async def upload_attachment(document_id: int, file: UploadFile = File(...)) -> dict:
        if db.get_document(document_id) is None:
            raise HTTPException(status_code=404, detail="文档不存在")
        file_name = _safe_file_name(file.filename)
        stored = _stored_name(file_name)
        target = db.upload_dir() / stored
        size = 0
        try:
            with target.open("wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="单个附件不能超过 20MB")
                    out.write(chunk)
        except HTTPException:
            target.unlink(missing_ok=True)
            raise
        except OSError:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="附件保存失败") from None
        content_type = file.content_type or "application/octet-stream"
        return db.add_attachment(document_id, file_name, stored, content_type, size)

    @app.get("/api/attachments/{attachment_id}/download")
    def download_attachment(attachment_id: int, inline: int = Query(default=0)) -> FileResponse:
        att = db.get_attachment(attachment_id)
        if att is None:
            raise HTTPException(status_code=404, detail="附件不存在")
        path = db.upload_dir() / att["storedName"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="附件文件缺失")
        return FileResponse(
            path,
            media_type=att["contentType"],
            filename=att["fileName"],
            content_disposition_type="inline" if inline else "attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.delete("/api/attachments/{attachment_id}", status_code=204)
    def delete_attachment(attachment_id: int) -> None:
        if not db.delete_attachment(attachment_id):
            raise HTTPException(status_code=404, detail="附件不存在")

    # ---------------- 搜索 ----------------
    @app.get("/api/search")
    def search(q: str = Query(default="", max_length=200)) -> dict:
        query = q.strip()
        results = db.search_documents(query)
        return {"query": query, "count": len(results), "results": results}

    # ---------------- MCP（FOLIO-11） ----------------
    @app.post("/api/mcp")
    async def mcp_endpoint(payload: dict = Body(...)):
        # 与 /api/* 一致受登录态保护（sso_auth_guard），工具以当前登录用户身份只读访问 Folio 数据。
        result = await run_in_threadpool(mcp.handle_message, payload)
        if result is None:
            return Response(status_code=202)
        return JSONResponse(result)

    # ---------------- 前端静态资源 ----------------
    static_root: Path = app.state.static_dir
    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if full_path:
            candidate = (static_root / full_path).resolve()
            try:
                candidate.relative_to(static_root)
            except ValueError:
                candidate = None
            if candidate is not None and candidate.is_file():
                return FileResponse(candidate)
        index = static_root / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "Folio 前端尚未构建"}, status_code=503)

    return app


app = create_app()
