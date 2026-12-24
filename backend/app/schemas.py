"""Pydantic 请求/响应模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = ""


class DocumentUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = ""
    note: str | None = Field(default=None, max_length=120)
