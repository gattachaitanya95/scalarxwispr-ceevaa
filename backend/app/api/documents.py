"""Scanned order notes: upload, poll, review, import (same propose -> confirm path as a spoken order)."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..agent.tools import execute
from ..business_data.base import BusinessDataError
from ..deps import Services, get_services
from ..documents import service as documents
from .common import ok_or_422

router = APIRouter(prefix="/api/documents")


async def _process(svc: Services, doc_id: str) -> None:
    doc = await asyncio.to_thread(documents.process, svc, doc_id)
    await svc.hub.publish({"type": "document.ready", "document": doc.model_dump(mode="json"),
                           "facts": documents.facts(svc, doc)})


@router.post("")
async def upload(request: Request, svc: Services = Depends(get_services)) -> dict:
    """Raw body (the photo); Content-Type is the file's type, X-Filename its name. Extraction runs in the
    background: poll GET /api/documents/{id} or wait for the document.ready event."""
    data = await request.body()
    doc, reused = documents.create(svc, data, request.headers.get("x-filename", "note"),
                                   request.headers.get("content-type", ""))
    if not reused:
        asyncio.create_task(_process(svc, doc.id))
    return {"document": doc.model_dump(mode="json"), "reused": reused}


@router.get("")
def list_all(svc: Services = Depends(get_services)) -> list[dict]:
    return [d.model_dump(mode="json") for d in documents.list_documents(svc)]


@router.get("/{doc_id}")
def get_one(doc_id: str, svc: Services = Depends(get_services)) -> dict:
    return documents.get(svc, doc_id).model_dump(mode="json")


@router.get("/{doc_id}/file")
def file(doc_id: str, svc: Services = Depends(get_services)) -> FileResponse:
    row = svc.db.one("SELECT path, mime FROM documents WHERE id = ?", (doc_id.upper(),))
    if not row or not row["path"]:
        raise HTTPException(status_code=404, detail="File not kept (retention period over) or unknown document")
    return FileResponse(row["path"], media_type=row["mime"], headers={"Cache-Control": "no-store"})


class ReviewRequest(BaseModel):
    fields: dict[str, Any] = {}
    reject: bool = False


@router.patch("/{doc_id}/review")
async def review(doc_id: str, body: ReviewRequest, svc: Services = Depends(get_services)) -> dict:
    doc = documents.reject(svc, doc_id) if body.reject else documents.review(svc, doc_id, body.fields)
    await svc.hub.publish({"type": "state.changed", "reason": "document"})
    return doc.model_dump(mode="json")


@router.post("/{doc_id}/import")
async def propose_import(doc_id: str, svc: Services = Depends(get_services)) -> dict:
    """Step 1: a pending action (or the existing order if already imported); confirm via /api/actions/{id}/confirm."""
    result = ok_or_422(execute(svc, "propose_order_from_note", {"document_id": doc_id}))
    await svc.hub.publish({"type": "state.changed", "reason": "proposed"})
    return result.model_dump()
