"""Endpoints REST y Streaming SSE para los 3 Especialistas de Sintesis IA Local."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from app.core.config import settings
from app.core.jobs import job_manager
from app.services.synthesis_service import (
    SPECIALIST_MODES,
    export_synthesis_artifact,
    stream_synthesis,
)
from app.services.workspace_inspector import inspect_file_sync
from app.utils.helpers import remove_file

router = APIRouter()


class ExportSynthesisRequest(BaseModel):
    export_format: Literal["md", "txt", "json", "pdf"] = "md"
    title: str = Field(default="Sintesis Tornio", min_length=1, max_length=160)
    markdown_content: str = Field(..., min_length=1)
    specialist: str = "documents"
    mode: str = "executive"
    model_name: str = ""
    metrics: Dict[str, Any] = Field(default_factory=dict)
    verified_digest: str = ""
    save_to_tray: bool = False


@router.get("/modes")
async def synthesis_modes_endpoint():
    """Retorna el catalogo oficial de modos por especialista."""
    return {"specialists": SPECIALIST_MODES}


@router.post("/stream")
async def synthesis_stream_endpoint(
    specialist: str = Form("documents"),
    mode: str = Form(""),
    depth: str = Form("balanced"),
    output_language: str = Form("auto"),
    custom_focus: str = Form(""),
    pasted_text: str = Form(""),
    files: Optional[List[UploadFile]] = File(None),
):
    """Ejecuta extraccion, pre-analisis determinista y sintesis LLM local en streaming SSE."""
    temp_entries: List[Tuple[str, str]] = []
    temp_paths_to_clean: List[str] = []

    try:
        os.makedirs(settings.TEMP_DIR, exist_ok=True)
        for uf in files or []:
            if not uf or not uf.filename:
                continue
            ext = Path(uf.filename).suffix.lower() or ".bin"
            tmp_path = os.path.join(settings.TEMP_DIR, f"synth_{uuid.uuid4().hex}{ext}")
            total_bytes = 0
            with open(tmp_path, "wb") as out_f:
                while True:
                    chunk = await uf.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > settings.MAX_FILE_SIZE_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"El archivo '{uf.filename}' supera el limite de {settings.MAX_FILE_SIZE_MB} MB.",
                        )
                    out_f.write(chunk)
            temp_entries.append((tmp_path, uf.filename))
            temp_paths_to_clean.append(tmp_path)
    except Exception:
        for tp in temp_paths_to_clean:
            remove_file(tp)
        raise

    async def _event_stream():
        try:
            async for chunk in stream_synthesis(
                specialist=specialist,
                file_entries=temp_entries,
                pasted_text=pasted_text,
                mode=mode,
                depth=depth,
                output_language=output_language,
                custom_focus=custom_focus,
            ):
                yield chunk
        finally:
            for tp in temp_paths_to_clean:
                remove_file(tp)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/export")
async def synthesis_export_endpoint(req: ExportSynthesisRequest):
    """Exporta la sintesis generada a MD, TXT, JSON o PDF vectorial (o la envia a la Bandeja de Sesion)."""
    os.makedirs(settings.TEMP_DIR, exist_ok=True)
    ext = f".{req.export_format}"
    out_path = os.path.join(settings.TEMP_DIR, f"synth_export_{uuid.uuid4().hex}{ext}")

    out_name, media_type = export_synthesis_artifact(
        output_path=out_path,
        export_format=req.export_format,
        title=req.title,
        markdown_content=req.markdown_content,
        specialist=req.specialist,
        mode=req.mode,
        model_name=req.model_name,
        metrics=req.metrics,
        verified_digest=req.verified_digest,
    )

    if req.save_to_tray:
        asset_id = uuid.uuid4().hex[:16]
        settings.SESSION_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        tray_dest = settings.SESSION_ASSETS_DIR / f"{asset_id}{ext}"
        try:
            Path(out_path).replace(tray_dest)
            record = inspect_file_sync(
                file_path=tray_dest,
                filename=out_name,
                asset_id=asset_id,
                source_job_id=None,
                manager=job_manager,
            )
            return {"saved": True, "asset": record.to_public_dict()}
        except Exception as exc:
            remove_file(out_path)
            raise HTTPException(status_code=500, detail=f"No se pudo enviar a la Bandeja de Sesion: {exc}")

    return FileResponse(
        path=out_path,
        filename=out_name,
        media_type=media_type,
        background=BackgroundTask(remove_file, out_path),
    )
