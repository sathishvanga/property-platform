from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, get_documents
from app.evidence import files
from app.evidence.schemas import FileLinkOut, FileOut

router = APIRouter(prefix="/api/v1", tags=["evidence"])
# Everyone who can add to or read an issue, a complaint, an inspection or a deposit record holds
# one of these; the file's own subject decides the rest (spec 8a 6.2, 8b 8, 6c 6.1).
_evidence = require("issues.view", "complaints.view", "inspections.view", "rent.view")


@router.post("/evidence/{file_id}/confirm", response_model=FileOut)
async def confirm_file(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileOut:
    row = await files.confirm(ctx, request, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return files.to_out(row)


@router.get("/evidence/{file_id}/download", response_model=FileLinkOut)
async def download_file(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileLinkOut:
    out = await files.download(ctx, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return out


@router.get("/evidence/{file_id}/thumbnail", response_model=FileLinkOut)
async def file_thumbnail(
    file_id: UUID,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_evidence),
) -> FileLinkOut:
    out = await files.thumbnail(ctx, store, request.app.state.scanner, file_id)
    await ctx.db.commit()
    return out
