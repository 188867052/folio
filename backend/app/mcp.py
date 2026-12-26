"""FOLIO-11：Folio 的 MCP（Model Context Protocol）服务实现。

传输走 Streamable HTTP：POST /api/mcp，JSON-RPC 2.0，复用 Folio 现有登录态
（Cookie `folio_token` 或 Authorization: Bearer，与 /api/documents 等接口一致）。
提供只读工具：文档列表 / 详情 / 搜索 / 版本 / 附件 / 统计，以及文档写入工具：
新建文档 / 更新文档（标题、正文与版本备注）。
"""
from __future__ import annotations

import json
from typing import Any, Callable

from . import db

SERVER_INFO = {"name": "folio", "version": "1.0.0"}
DEFAULT_PROTOCOL_VERSION = "2024-11-05"
MAX_SEARCH_LIMIT = 100
MAX_TITLE_LEN = 200
MAX_NOTE_LEN = 120


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS: list[dict[str, Any]] = [
    _tool("list_documents", "列出 Folio 全部文档（标题、摘要、父页面、更新时间等）。", {}),
    _tool(
        "get_document",
        "按文档 ID 读取文档详情（含完整 Markdown 正文与面包屑路径）。",
        {"documentId": {"type": "integer", "description": "文档 ID"}},
        ["documentId"],
    ),
    _tool(
        "search_documents",
        "按关键词全文搜索文档（标题命中优先，返回命中片段）。",
        {
            "query": {"type": "string", "description": "搜索关键词"},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_SEARCH_LIMIT, "description": "返回条数上限，默认 20"},
        },
        ["query"],
    ),
    _tool(
        "list_document_versions",
        "列出指定文档的历史版本（标题、备注、时间）。",
        {"documentId": {"type": "integer", "description": "文档 ID"}},
        ["documentId"],
    ),
    _tool(
        "list_attachments",
        "列出指定文档的附件元数据。",
        {"documentId": {"type": "integer", "description": "文档 ID"}},
        ["documentId"],
    ),
    _tool("get_stats", "获取 Folio 文档 / 版本 / 附件数量与存储占用统计。", {}),
    _tool(
        "create_document",
        "新建文档（可指定父文档），返回创建后的文档详情（含文档 ID、正文与面包屑路径）。",
        {
            "title": {"type": "string", "description": f"文档标题（非空，最长 {MAX_TITLE_LEN} 个字符）"},
            "content": {"type": "string", "description": "文档 Markdown 正文，默认空字符串"},
            "parentId": {"type": "integer", "description": "父文档 ID（可选，不传或 null 表示根目录）"},
        },
        ["title"],
    ),
    _tool(
        "update_document",
        "更新已有文档的标题和/或正文（未传的字段保持原值），内容或标题变化时自动生成新版本。",
        {
            "documentId": {"type": "integer", "description": "文档 ID"},
            "title": {"type": "string", "description": f"新标题（可选，非空，最长 {MAX_TITLE_LEN} 个字符）"},
            "content": {"type": "string", "description": "新 Markdown 正文（可选）"},
            "note": {"type": "string", "description": f"版本备注（可选，最长 {MAX_NOTE_LEN} 个字符），默认「保存」"},
        },
        ["documentId"],
    ),
]


def _require_int(args: dict[str, Any], name: str) -> int:
    value = args.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"参数 {name} 必须是整数。")
    return value


def _list_documents(_args: dict[str, Any]) -> Any:
    return db.list_documents()


def _get_document(args: dict[str, Any]) -> Any:
    document_id = _require_int(args, "documentId")
    document = db.get_document(document_id)
    if document is None:
        raise ValueError(f"文档不存在：{document_id}")
    return document


def _search_documents(args: dict[str, Any]) -> Any:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("参数 query 不能为空。")
    limit = args.get("limit", 20)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_SEARCH_LIMIT:
        raise ValueError(f"参数 limit 必须是 1~{MAX_SEARCH_LIMIT} 的整数。")
    results = db.search_documents(query, limit=limit)
    return {"query": query, "count": len(results), "results": results}


def _list_document_versions(args: dict[str, Any]) -> Any:
    document_id = _require_int(args, "documentId")
    versions = db.list_versions(document_id)
    if versions is None:
        raise ValueError(f"文档不存在：{document_id}")
    return versions


def _list_attachments(args: dict[str, Any]) -> Any:
    document_id = _require_int(args, "documentId")
    attachments = db.list_attachments(document_id)
    if attachments is None:
        raise ValueError(f"文档不存在：{document_id}")
    return attachments


def _get_stats(_args: dict[str, Any]) -> Any:
    return db.stats()


def _validate_title(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("参数 title 必须是字符串。")
    title = value.strip()
    if not title:
        raise ValueError("标题不能为空。")
    if len(title) > MAX_TITLE_LEN:
        raise ValueError(f"标题长度不能超过 {MAX_TITLE_LEN} 个字符。")
    return title


def _create_document(args: dict[str, Any]) -> Any:
    title = _validate_title(args.get("title"))
    content = args.get("content", "")
    if content is None:
        content = ""
    if not isinstance(content, str):
        raise ValueError("参数 content 必须是字符串。")
    parent_id = args.get("parentId")
    if parent_id is not None and (isinstance(parent_id, bool) or not isinstance(parent_id, int)):
        raise ValueError("参数 parentId 必须是整数。")
    try:
        return db.create_document(title, content, parent_id)
    except ValueError as exc:
        raise ValueError(str(exc)) from None


def _update_document(args: dict[str, Any]) -> Any:
    document_id = _require_int(args, "documentId")
    existing = db.get_document(document_id)
    if existing is None:
        raise ValueError(f"文档不存在：{document_id}")
    title = _validate_title(args.get("title", existing["title"]))
    content = args.get("content", existing["content"])
    if not isinstance(content, str):
        raise ValueError("参数 content 必须是字符串。")
    note = args.get("note")
    if note is not None:
        if not isinstance(note, str):
            raise ValueError("参数 note 必须是字符串。")
        if len(note) > MAX_NOTE_LEN:
            raise ValueError(f"版本备注长度不能超过 {MAX_NOTE_LEN} 个字符。")
        note = note.strip() or None
    detail, created = db.update_document(document_id, title, content, note)
    return {"document": detail, "versionCreated": created}


_HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "list_documents": _list_documents,
    "get_document": _get_document,
    "search_documents": _search_documents,
    "list_document_versions": _list_document_versions,
    "list_attachments": _list_attachments,
    "get_stats": _get_stats,
    "create_document": _create_document,
    "update_document": _update_document,
}


def _text_result(data: Any, is_error: bool = False) -> dict[str, Any]:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return result


def _call_tool(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    handler = _HANDLERS.get(name) if isinstance(name, str) else None
    if handler is None:
        return _text_result(f"未知工具：{name}", is_error=True)
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        return _text_result("arguments 必须是对象。", is_error=True)
    try:
        return _text_result(handler(arguments))
    except ValueError as exc:
        return _text_result(str(exc), is_error=True)
    except Exception as exc:  # noqa: BLE001 - MCP 工具错误以文本返回给调用方
        return _text_result(f"工具执行失败：{exc}", is_error=True)


def handle_message(payload: Any) -> Any:
    """处理单条 JSON-RPC 消息；通知（无 id）返回 None。"""
    if isinstance(payload, list):
        responses = [r for r in (handle_message(item) for item in payload) if r is not None]
        return responses or None
    if not isinstance(payload, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}

    method = payload.get("method")
    msg_id = payload.get("id")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if not isinstance(method, str):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32600, "message": "Invalid Request"}}
    # 通知（notifications/initialized 等）无需响应
    if msg_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if isinstance(requested, str) and requested else DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        return {"jsonrpc": "2.0", "id": msg_id, "result": _call_tool(params)}
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
