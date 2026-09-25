"""Document upload with size / type allow-listing and content sniffing."""

import uuid

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.config import get_settings
from ballast.models import Document
from ballast.permissions import Perm
from ballast.storage import get_storage

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def _sniff(data: bytes, ext: str) -> bool:
    if ext == ".pdf":
        return data.startswith(b"%PDF")
    if ext == ".png":
        return data.startswith(b"\x89PNG")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8")
    try:
        data[:4096].decode("utf-8")
        return b"\x00" not in data[:4096]
    except UnicodeDecodeError:
        return False


@router.post("", status_code=201)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    principal: Principal = Depends(require(Perm.DOC_UPLOAD)),
    db: AsyncSession = Depends(get_db),
):
    name = (file.filename or "document").replace("\\", "/").split("/")[-1][:200]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED:
        raise AppError(415, "unsupported_type", f"Allowed file types: {', '.join(sorted(ALLOWED))}")
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise AppError(413, "too_large", f"Maximum upload size is {get_settings().max_upload_mb} MB")
    if not data:
        raise AppError(422, "empty_file", "File is empty")
    if not _sniff(data, ext):
        raise AppError(415, "content_mismatch", "File content does not match its extension")

    key, digest = await get_storage().put(principal.tenant_id, data, ext)
    doc = Document(
        tenant_id=principal.tenant_id, filename=name, content_type=ALLOWED[ext], size_bytes=len(data),
        sha256=digest, storage_key=key, uploaded_by_user_id=principal.user_id,
    )
    db.add(doc)
    await db.flush()
    await audit(db, request, principal, "document.upload", "document", str(doc.id),
                {"filename": name, "size": len(data), "sha256": digest})
    await db.commit()
    return ser.document(doc)


@router.get("/{document_id}")
async def get_document(document_id: uuid.UUID, principal: Principal = Depends(require(Perm.EXEC_READ)),
                       db: AsyncSession = Depends(get_db)):
    doc = (await db.execute(select(Document).where(Document.id == document_id, Document.tenant_id == principal.tenant_id))
           ).scalar_one_or_none()
    if doc is None:
        raise not_found("Document")
    return ser.document(doc)


@router.get("/{document_id}/content")
async def download(document_id: uuid.UUID, principal: Principal = Depends(require(Perm.EXEC_READ)),
                   db: AsyncSession = Depends(get_db)):
    doc = (await db.execute(select(Document).where(Document.id == document_id, Document.tenant_id == principal.tenant_id))
           ).scalar_one_or_none()
    if doc is None:
        raise not_found("Document")
    data = await get_storage().get(doc.storage_key)
    return Response(
        data,
        media_type=doc.content_type,
        headers={"Content-Disposition": f'attachment; filename="{doc.filename}"', "X-Content-Type-Options": "nosniff"},
    )
