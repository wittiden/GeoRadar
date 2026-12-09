from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_write_access
from app.api.schemas import Page, UploadOut, UploadResultOut
from app.core.config import settings
from app.core.db import get_db
from app.models import Upload
from app.services.csv_io import (
    UploadError,
    content_disposition,
    create_upload,
    csv_template,
    import_csv,
    upload_errors_csv,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])
MAX_BYTES = settings.max_upload_mb * 1024 * 1024


@router.get("/template.csv", summary="Пустой CSV-шаблон со всеми колонками")
def template():
    return Response(
        content=csv_template(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition("georadar_template.csv")},
    )


@router.post(
    "/csv",
    response_model=UploadResultOut,
    dependencies=[Depends(require_write_access)],
    summary="Загрузить новый CSV с измерениями",
)
def upload_csv(
    file: UploadFile = File(..., description="CSV в формате шаблона"),
    dedupe: bool = Query(True, description="Вернуть существующую загрузку с тем же SHA-256"),
    db: Session = Depends(get_db),
):
    buffer = bytearray()
    while chunk := file.file.read(1024 * 1024):
        buffer.extend(chunk)
        if len(buffer) > MAX_BYTES:
            raise HTTPException(413, f"файл больше {settings.max_upload_mb} МБ")
    content = bytes(buffer)
    if not content:
        raise HTTPException(422, "файл пуст")
    import hashlib

    digest = hashlib.sha256(content).hexdigest()
    if dedupe:
        existing = db.scalar(
            select(Upload)
            .where(Upload.sha256 == digest, Upload.status == "success")
            .order_by(Upload.id.desc())
            .limit(1)
        )
        if existing is not None:
            return UploadResultOut(
                upload=existing,
                result={},
                errors=existing.errors or [],
                duplicate=True,
            )

    upload = create_upload(
        db,
        filename=file.filename,
        content_type=file.content_type,
        content=content,
    )
    try:
        upload, result, errors = import_csv(db, upload, content)
    except UploadError as exc:
        raise HTTPException(422, str(exc)) from exc
    return UploadResultOut(
        upload=upload,
        result=result.model_dump(),
        errors=errors,
        duplicate=False,
    )


@router.get("", response_model=Page[UploadOut], summary="История загрузок CSV")
def list_uploads(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Upload).order_by(Upload.id.desc()).limit(limit).offset(offset)).all()
    total = db.scalar(select(func.count(Upload.id))) or 0
    return Page(total=total, limit=limit, offset=offset, items=rows)


@router.get("/{upload_id}", response_model=UploadOut, summary="Одна загрузка")
def get_upload(upload_id: int, db: Session = Depends(get_db)):
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(404, "upload not found")
    return upload


@router.get("/{upload_id}/errors.csv", summary="Ошибки загрузки отдельным CSV")
def get_upload_errors(upload_id: int, db: Session = Depends(get_db)):
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(404, "upload not found")
    return Response(
        content=upload_errors_csv(upload.errors),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(f"upload_{upload_id}_errors.csv")},
    )
