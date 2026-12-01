"""Endpoints REST para gestionar el motor LLM local (hardware, modelos GGUF, llama.cpp y Ollama/LM Studio)."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.llm_runtime import llm_runtime_manager, save_llm_config

router = APIRouter()


class LlmConfigPatchRequest(BaseModel):
    provider: Optional[Literal["llama_cpp", "ollama", "openai_compat"]] = None
    active_model_id: Optional[str] = None
    acceleration: Optional[Literal["auto", "vulkan", "cpu"]] = None
    ollama_url: Optional[str] = None
    ollama_model: Optional[str] = None
    openai_compat_url: Optional[str] = None
    openai_compat_model: Optional[str] = None
    idle_unload_seconds: Optional[int] = Field(default=None, ge=60, le=3600)


class LlmInstallRequest(BaseModel):
    model_id: Optional[str] = None
    acceleration: Literal["auto", "vulkan", "cpu"] = "auto"


class OllamaPullRequest(BaseModel):
    tag: str = Field(..., min_length=2, max_length=80)


class RegisterGgufRequest(BaseModel):
    path: str = Field(..., min_length=3, max_length=600)


class DeleteModelRequest(BaseModel):
    model_id: str = Field(..., min_length=1, max_length=160)


@router.get("/status")
async def llm_status_endpoint(refresh: bool = False):
    """Retorna hardware detectado, catalogo recomendado, modelos instalados, proveedores externos y progreso activo."""
    return llm_runtime_manager.get_full_status(refresh_hardware=refresh)


@router.post("/config")
async def llm_config_endpoint(req: LlmConfigPatchRequest):
    """Actualiza proveedor activo, modelo seleccionado, aceleracion o URL loopback."""
    patch = req.model_dump(exclude_none=True)
    save_llm_config(patch)
    return llm_runtime_manager.get_full_status()


@router.post("/install")
async def llm_install_stack_endpoint(req: LlmInstallRequest):
    """Instala en 1 clic el binario portable llama.cpp (si falta) y descarga el modelo GGUF elegido."""
    return llm_runtime_manager.start_install_stack(
        model_id=req.model_id,
        acceleration=req.acceleration,
    )


@router.post("/install-ollama")
async def llm_install_ollama_endpoint():
    """Inicia la instalacion silenciosa de Ollama mediante WinGet."""
    return llm_runtime_manager.start_install_ollama()


@router.post("/ollama-pull")
async def llm_ollama_pull_endpoint(req: OllamaPullRequest):
    """Descarga un modelo recomendado dentro de Ollama local (127.0.0.1)."""
    return llm_runtime_manager.start_ollama_pull(req.tag)


@router.post("/cancel-task")
async def llm_cancel_task_endpoint():
    """Cancela la descarga o instalacion de modelo en curso."""
    return llm_runtime_manager.cancel_active_task()


@router.post("/register-gguf")
async def llm_register_gguf_endpoint(req: RegisterGgufRequest):
    """Registra manualmente un archivo .gguf local ya presente en el equipo."""
    return llm_runtime_manager.register_custom_gguf(req.path)


@router.post("/pick-gguf")
async def llm_pick_gguf_endpoint():
    """Abre el selector nativo de Windows para vincular un archivo .gguf existente."""
    return llm_runtime_manager.pick_gguf_dialog()


@router.post("/delete-model")
async def llm_delete_model_endpoint(req: DeleteModelRequest):
    """Elimina un modelo GGUF descargado (o desvincula uno externo) liberando espacio en disco."""
    return llm_runtime_manager.delete_installed_model(req.model_id)


@router.post("/unload")
async def llm_unload_endpoint():
    """Detiene llama-server inmediatamente para devolver RAM/VRAM al sistema operativo."""
    return llm_runtime_manager.unload_runtime()
