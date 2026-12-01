"""Motor LLM local [LOCAL-FIRST] para Tornio v3.1.0.

Gestiona de forma 100% local (127.0.0.1):
- Deteccion de hardware (CPU, AVX2, RAM, GPU NVIDIA/AMD/Intel, Vulkan) y recomendacion de modelos.
- Instalador portable de llama.cpp (llama-server.exe) con aceleracion Vulkan y auto-fallback seguro a CPU.
- Descarga verificada (cabecera GGUF + cuota de disco + progreso en tiempo real) de modelos ligeros Apache 2.0.
- Conector opcional 100% loopback para Ollama, LM Studio, Jan, KoboldCpp o servidores OpenAI-compatibles.
- Ciclo de vida bajo demanda con auto-descarga por inactividad y cierre limpio al salir de Tornio.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
import psutil

from app.core.exceptions import BusinessRuleError
from app.core.logging import logger
from app.services.desktop_service import check_disk_quota, get_effective_data_dir
from app.utils.binaries import (
    clear_binaries_cache,
    find_winget,
    load_user_config,
    save_user_config,
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GGUF_MAGIC = b"GGUF"

LLAMA_CPP_LATEST_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"
ALLOWED_MODEL_HOSTS = {
    "huggingface.co",
    "cdn-lfs.huggingface.co",
    "cdn-lfs-us-1.huggingface.co",
    "cdn-lfs-eu-1.huggingface.co",
    "cas-bridge.xethub.hf.co",
    "hf.co",
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
LOCALHOST_NAMES = {"127.0.0.1", "localhost", "::1"}
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_LMSTUDIO_URL = "http://127.0.0.1:1234"
IDLE_UNLOAD_SECONDS = 300  # 5 minutos sin uso -> libera RAM/VRAM automaticamente

MODEL_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "qwen2.5-0.5b",
        "tier": "ultra_light",
        "name": "Qwen2.5 0.5B Instruct",
        "family": "Qwen2.5",
        "quantization": "Q4_K_M",
        "repo": "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "ollama_tag": "qwen2.5:0.5b",
        "size_mb": 491,
        "min_ram_gb": 4.0,
        "min_vram_gb": 0.0,
        "context_window": 4096,
        "license": "Apache-2.0",
        "languages": ["es", "en", "multi"],
        "summary_es": "Ultra-ligero para equipos basicos (4-6 GB RAM). Respuestas rapidas en CPU.",
        "summary_en": "Ultra-lightweight for entry-level PCs (4-6 GB RAM). Fast CPU execution.",
    },
    {
        "id": "qwen2.5-1.5b",
        "tier": "light",
        "name": "Qwen2.5 1.5B Instruct",
        "family": "Qwen2.5",
        "quantization": "Q4_K_M",
        "repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "ollama_tag": "qwen2.5:1.5b",
        "size_mb": 1120,
        "min_ram_gb": 6.0,
        "min_vram_gb": 0.0,
        "context_window": 6144,
        "license": "Apache-2.0",
        "languages": ["es", "en", "multi"],
        "summary_es": "Ligero y agil para portatiles solo CPU (8 GB RAM). Buen balance velocidad/calidad.",
        "summary_en": "Light and snappy for CPU-only laptops (8 GB RAM). Solid speed/quality ratio.",
    },
    {
        "id": "qwen2.5-3b",
        "tier": "balanced",
        "name": "Qwen2.5 3B Instruct",
        "family": "Qwen2.5",
        "quantization": "Q4_K_M",
        "repo": "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "ollama_tag": "qwen2.5:3b",
        "size_mb": 2100,
        "min_ram_gb": 10.0,
        "min_vram_gb": 3.5,
        "context_window": 8192,
        "license": "Apache-2.0",
        "languages": ["es", "en", "multi"],
        "summary_es": "Equilibrio recomendado para 12-16 GB RAM o GPU de 4 GB. Alta fidelidad en espanol e ingles.",
        "summary_en": "Recommended sweet spot for 12-16 GB RAM or 4 GB GPU. Strong synthesis fidelity.",
    },
    {
        "id": "qwen2.5-7b",
        "tier": "precision",
        "name": "Qwen2.5 7B Instruct",
        "family": "Qwen2.5",
        "quantization": "Q4_K_M",
        "repo": "Qwen/Qwen2.5-7B-Instruct-GGUF",
        "filename": "qwen2.5-7b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m.gguf",
        "ollama_tag": "qwen2.5:7b",
        "size_mb": 4680,
        "min_ram_gb": 16.0,
        "min_vram_gb": 6.0,
        "context_window": 8192,
        "license": "Apache-2.0",
        "languages": ["es", "en", "multi"],
        "summary_es": "Maxima precision para contratos, libros tecnicos y auditorias (16+ GB RAM y GPU 6+ GB VRAM).",
        "summary_en": "Maximum precision for contracts, technical books, and audits (16+ GB RAM and 6+ GB VRAM).",
    },
]

MODEL_CATALOG_BY_ID: Dict[str, Dict[str, Any]] = {m["id"]: m for m in MODEL_CATALOG}


def get_llm_bin_dir() -> Path:
    return get_effective_data_dir() / "bin" / "llama"


def get_llm_models_dir() -> Path:
    return get_effective_data_dir() / "models" / "llm"


def validate_local_endpoint_url(raw_url: str) -> str:
    """Valida que una URL de servidor LLM apunte exclusivamente a loopback local (127.0.0.1/localhost/::1)."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        raise BusinessRuleError("Ingresa una URL local valida (ejemplo: http://127.0.0.1:11434).")

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise BusinessRuleError("La URL del motor LLM debe usar protocolo http:// o https://.")

    host = (parsed.hostname or "").strip().lower()
    if host not in LOCALHOST_NAMES:
        raise BusinessRuleError(
            "Por privacidad [LOCAL-FIRST], solo se permiten servidores LLM locales en 127.0.0.1 o localhost."
        )
    return cleaned


def validate_gguf_file(file_path: Path, min_bytes: int = 1024) -> bool:
    """Comprueba que el archivo exista, supere el tamano minimo y comience con la firma magica GGUF."""
    try:
        if not file_path.is_file():
            return False
        if file_path.stat().st_size < min_bytes:
            return False
        with open(file_path, "rb") as fh:
            magic = fh.read(4)
        return magic == GGUF_MAGIC
    except OSError:
        return False


def _validate_download_host(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        raise BusinessRuleError("Solo se permiten descargas oficiales sobre HTTPS.")
    if host not in ALLOWED_MODEL_HOSTS and not host.endswith(".githubusercontent.com") and not host.endswith(".hf.co"):
        raise BusinessRuleError(f"Host de descarga no autorizado: {host}")


def _extract_zip_safe(zip_path: Path, dest_dir: Path) -> List[Path]:
    """Extrae un ZIP protegiendo contra Zip-Slip y aplanando carpetas raiz unicas si aplica."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    extracted: List[Path] = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            raw_name = member.filename.replace("\\", "/").lstrip("/")
            if not raw_name or ".." in Path(raw_name).parts:
                raise BusinessRuleError(f"Archivo peligroso detectado en ZIP (Zip-Slip): {member.filename}")

            # Extraer binarios/DLLs directamente en dest_dir conservando subestructura limpia si no es carpeta raiz redundante
            fname = Path(raw_name).name
            if not fname:
                continue
            target = (dest_dir / fname).resolve()
            try:
                target.relative_to(dest_resolved)
            except ValueError:
                raise BusinessRuleError(f"Ruta fuera de destino detectada en ZIP: {member.filename}")

            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)

    return extracted


def _detect_avx2_support() -> bool:
    if sys.platform == "win32":
        try:
            # PF_AVX2_INSTRUCTIONS_AVAILABLE = 40
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
        except Exception:
            return True
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").lower()
        return "avx2" in cpuinfo
    except Exception:
        return True


def _detect_vulkan_support() -> bool:
    if sys.platform == "win32":
        sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vulkan-1.dll"
        return sys32.is_file()
    return shutil.which("vulkaninfo") is not None


def _detect_nvidia_gpu() -> Optional[Dict[str, Any]]:
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
        if candidate.is_file():
            nvidia_smi = str(candidate)
    if not nvidia_smi:
        return None

    try:
        proc = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        first_line = proc.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) >= 2:
            name = parts[0]
            vram_mb = float(parts[1])
            driver = parts[2] if len(parts) >= 3 else ""
            return {
                "vendor": "nvidia",
                "name": name,
                "vram_gb": round(vram_mb / 1024.0, 2),
                "driver": driver,
                "dedicated": True,
            }
    except Exception:
        return None
    return None


def _detect_windows_gpu_cim() -> Optional[Dict[str, Any]]:
    if sys.platform != "win32":
        return None
    try:
        ps = (
            "Get-CimInstance Win32_VideoController | "
            "Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=3.5,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout.strip())
        items = parsed if isinstance(parsed, list) else [parsed]
        best: Optional[Dict[str, Any]] = None
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            if not name:
                continue
            lname = name.lower()
            if "basic display" in lname or "virtual" in lname or "remote" in lname or "parsec" in lname:
                continue
            raw_ram = item.get("AdapterRAM") or 0
            try:
                vram_gb = round(max(0, int(raw_ram)) / (1024 ** 3), 2)
            except Exception:
                vram_gb = 0.0

            vendor = "other"
            dedicated = False
            if "nvidia" in lname or "geforce" in lname or "rtx" in lname or "gtx" in lname or "quadro" in lname:
                vendor = "nvidia"
                dedicated = True
            elif "amd" in lname or "radeon" in lname:
                vendor = "amd"
                dedicated = "rx " in lname or "pro " in lname or vram_gb >= 3.0
            elif "intel" in lname:
                vendor = "intel"
                dedicated = "arc" in lname

            candidate = {
                "vendor": vendor,
                "name": name,
                "vram_gb": vram_gb,
                "driver": str(item.get("DriverVersion") or ""),
                "dedicated": dedicated,
            }
            if best is None or (candidate["dedicated"] and not best["dedicated"]) or candidate["vram_gb"] > best["vram_gb"]:
                best = candidate
        return best
    except Exception:
        return None


def recommend_model_for_hardware(
    total_ram_gb: float,
    available_ram_gb: float,
    gpu: Optional[Dict[str, Any]],
) -> str:
    """Selecciona el perfil de modelo mas adecuado sin saturar RAM/VRAM del equipo."""
    vram_gb = float((gpu or {}).get("vram_gb") or 0.0)
    dedicated = bool((gpu or {}).get("dedicated"))

    if total_ram_gb < 6.0 or available_ram_gb < 2.2:
        return "qwen2.5-0.5b"
    if (dedicated and vram_gb >= 6.0 and total_ram_gb >= 15.0) or (total_ram_gb >= 24.0 and available_ram_gb >= 10.0):
        return "qwen2.5-7b"
    if (dedicated and vram_gb >= 3.5 and total_ram_gb >= 10.0) or (total_ram_gb >= 11.5 and available_ram_gb >= 4.5):
        return "qwen2.5-3b"
    return "qwen2.5-1.5b"


def compute_safe_context_window(total_ram_gb: float, gpu: Optional[Dict[str, Any]]) -> int:
    vram_gb = float((gpu or {}).get("vram_gb") or 0.0)
    if total_ram_gb >= 15.0 or vram_gb >= 5.5:
        return 8192
    if total_ram_gb >= 10.0 or vram_gb >= 3.5:
        return 6144
    return 4096


def find_llama_server() -> Optional[str]:
    cfg = load_user_config()
    custom_raw = cfg.get("custom_paths", {}).get("llama_server")
    if custom_raw:
        p = Path(str(custom_raw).strip())
        if p.is_file():
            return str(p.resolve())
        if p.is_dir():
            for name in ("llama-server.exe", "llama-server"):
                c = p / name
                if c.is_file():
                    return str(c.resolve())

    bin_dir = get_llm_bin_dir()
    for name in ("llama-server.exe", "llama-server"):
        c = bin_dir / name
        if c.is_file():
            return str(c.resolve())

    which_bin = shutil.which("llama-server")
    if which_bin and os.path.isfile(which_bin):
        return str(Path(which_bin).resolve())
    return None


def find_ollama_binary() -> Optional[str]:
    which_bin = shutil.which("ollama")
    if which_bin and os.path.isfile(which_bin):
        return str(Path(which_bin).resolve())
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate.resolve())
    return None


def _find_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _default_llm_config() -> Dict[str, Any]:
    return {
        "provider": "llama_cpp",  # llama_cpp | ollama | openai_compat
        "active_model_id": "",
        "acceleration": "auto",  # auto | vulkan | cpu
        "ollama_url": DEFAULT_OLLAMA_URL,
        "ollama_model": "",
        "openai_compat_url": DEFAULT_LMSTUDIO_URL,
        "openai_compat_model": "",
        "custom_gguf_paths": [],
        "idle_unload_seconds": IDLE_UNLOAD_SECONDS,
    }


def get_llm_config() -> Dict[str, Any]:
    cfg = load_user_config()
    raw = cfg.get("llm")
    defaults = _default_llm_config()
    if not isinstance(raw, dict):
        return defaults
    merged = {**defaults, **raw}
    if merged["provider"] not in ("llama_cpp", "ollama", "openai_compat"):
        merged["provider"] = "llama_cpp"
    if merged["acceleration"] not in ("auto", "vulkan", "cpu"):
        merged["acceleration"] = "auto"
    if not isinstance(merged.get("custom_gguf_paths"), list):
        merged["custom_gguf_paths"] = []
    return merged


def save_llm_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    cfg = load_user_config()
    current = get_llm_config()
    updated = {**current, **patch}

    if updated["provider"] not in ("llama_cpp", "ollama", "openai_compat"):
        raise BusinessRuleError("Proveedor LLM invalido. Usa: llama_cpp, ollama o openai_compat.")
    if updated["acceleration"] not in ("auto", "vulkan", "cpu"):
        raise BusinessRuleError("Modo de aceleracion invalido. Usa: auto, vulkan o cpu.")

    if "ollama_url" in patch and patch["ollama_url"]:
        updated["ollama_url"] = validate_local_endpoint_url(str(patch["ollama_url"]))
    if "openai_compat_url" in patch and patch["openai_compat_url"]:
        updated["openai_compat_url"] = validate_local_endpoint_url(str(patch["openai_compat_url"]))

    cfg["llm"] = updated
    save_user_config(cfg)
    clear_binaries_cache()
    return updated


class LlmRuntimeManager:
    """Gestor singleton seguro para hilos del motor LLM local (llama-server + Ollama/OpenAI-compat)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._hw_cache: Optional[Dict[str, Any]] = None
        self._hw_cache_ts: float = 0.0
        self._ext_cache: Optional[Dict[str, Any]] = None
        self._ext_cache_ts: float = 0.0

        # Estado del subproceso llama-server
        self._proc: Optional[subprocess.Popen] = None
        self._server_port: Optional[int] = None
        self._loaded_model_path: Optional[str] = None
        self._active_accel_mode: str = "idle"  # idle | vulkan | cpu | cpu_fallback
        self._fallback_notice: Optional[str] = None
        self._last_used_ts: float = 0.0
        self._active_requests: int = 0

        # Estado de instalacion / descarga en segundo plano
        self._task_state: Dict[str, Any] = {
            "status": "idle",  # idle | installing | downloading | completed | failed | cancelled
            "kind": None,  # stack | runtime | model | ollama | ollama_pull
            "target_id": None,
            "stage": "",
            "message": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0.0,
            "speed_mb_s": 0.0,
        }
        self._cancel_event = threading.Event()
        self._watchdog_started = False

    def _ensure_watchdog(self) -> None:
        if self._watchdog_started:
            return
        self._watchdog_started = True
        t = threading.Thread(target=self._idle_watchdog_loop, name="tornio-llm-watchdog", daemon=True)
        t.start()

    def _idle_watchdog_loop(self) -> None:
        while True:
            time.sleep(30.0)
            try:
                cfg = get_llm_config()
                idle_limit = max(60, int(cfg.get("idle_unload_seconds") or IDLE_UNLOAD_SECONDS))
                with self._lock:
                    if (
                        self._proc is not None
                        and self._active_requests == 0
                        and self._last_used_ts > 0
                        and (time.time() - self._last_used_ts) > idle_limit
                    ):
                        logger.info("Descargando llama-server por inactividad para liberar RAM/VRAM.")
                        self._stop_server_locked()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Hardware & Discovery
    # ------------------------------------------------------------------
    def detect_hardware_profile(self, refresh: bool = False) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            if not refresh and self._hw_cache is not None and (now - self._hw_cache_ts) < 60.0:
                return dict(self._hw_cache)

        vm = psutil.virtual_memory()
        total_ram_gb = round(vm.total / (1024 ** 3), 1)
        available_ram_gb = round(vm.available / (1024 ** 3), 1)
        cpu_logical = os.cpu_count() or 2
        cpu_physical = psutil.cpu_count(logical=False) or max(1, cpu_logical // 2)
        has_avx2 = _detect_avx2_support()
        vulkan_dll = _detect_vulkan_support()

        gpu = _detect_nvidia_gpu() or _detect_windows_gpu_cim()
        can_use_vulkan = bool(vulkan_dll and gpu is not None and (gpu.get("dedicated") or gpu.get("vendor") in ("nvidia", "amd", "intel")))
        recommended_accel = "vulkan" if can_use_vulkan else "cpu"
        recommended_model_id = recommend_model_for_hardware(total_ram_gb, available_ram_gb, gpu)
        safe_ctx = compute_safe_context_window(total_ram_gb, gpu)

        notes: List[str] = []
        if not has_avx2:
            notes.append("CPU sin instrucciones AVX2 detectadas: se recomienda el modo CPU compatible y perfil Ultra-Ligero.")
        if total_ram_gb < 6.0:
            notes.append("Memoria RAM ajustada (< 6 GB): usa el perfil Ultra-Ligero (0.5B) para evitar bloqueos.")
        elif can_use_vulkan and gpu:
            notes.append(f"Aceleracion GPU Vulkan disponible en {gpu['name']} con respaldo automatico a CPU.")
        else:
            notes.append("Ejecucion optimizada en CPU multi-hilo con perfiles ligeros Q4_K_M.")

        profile = {
            "cpu_physical_cores": cpu_physical,
            "cpu_logical_cores": cpu_logical,
            "has_avx2": has_avx2,
            "total_ram_gb": total_ram_gb,
            "available_ram_gb": available_ram_gb,
            "gpu": gpu,
            "vulkan_available": can_use_vulkan,
            "recommended_acceleration": recommended_accel,
            "recommended_model_id": recommended_model_id,
            "recommended_context": safe_ctx,
            "notes": notes,
        }
        with self._lock:
            self._hw_cache = dict(profile)
            self._hw_cache_ts = now
        return profile

    def list_installed_gguf_models(self) -> List[Dict[str, Any]]:
        """Escanea modelos GGUF validos en USER_MODELS_DIR/llm y rutas personalizadas."""
        models_dir = get_llm_models_dir()
        found: Dict[str, Dict[str, Any]] = {}

        if models_dir.is_dir():
            for entry in sorted(models_dir.glob("*.gguf")):
                if not validate_gguf_file(entry, min_bytes=64):
                    continue
                size_mb = round(entry.stat().st_size / (1024 * 1024), 1)
                catalog_match = next(
                    (m for m in MODEL_CATALOG if m["filename"].lower() == entry.name.lower()),
                    None,
                )
                model_id = catalog_match["id"] if catalog_match else f"custom:{entry.stem}"
                found[model_id] = {
                    "id": model_id,
                    "name": catalog_match["name"] if catalog_match else entry.stem,
                    "filename": entry.name,
                    "path": str(entry.resolve()),
                    "size_mb": size_mb,
                    "source": "catalog" if catalog_match else "local_folder",
                    "context_window": catalog_match["context_window"] if catalog_match else 4096,
                }

        cfg = get_llm_config()
        for raw_custom in cfg.get("custom_gguf_paths", []):
            p = Path(str(raw_custom))
            if validate_gguf_file(p, min_bytes=64):
                model_id = f"custom:{p.stem}"
                if model_id not in found:
                    found[model_id] = {
                        "id": model_id,
                        "name": p.stem,
                        "filename": p.name,
                        "path": str(p.resolve()),
                        "size_mb": round(p.stat().st_size / (1024 * 1024), 1),
                        "source": "custom_file",
                        "context_window": 4096,
                    }

        return list(found.values())

    def probe_external_providers(self, refresh: bool = False) -> Dict[str, Any]:
        """Sondea en <= 0.6s Ollama y servidores OpenAI-compatibles en loopback (con cache corto de 12s)."""
        now = time.time()
        with self._lock:
            if not refresh and self._ext_cache is not None and (now - self._ext_cache_ts) < 12.0:
                return dict(self._ext_cache)

        cfg = get_llm_config()
        ollama_url = cfg.get("ollama_url") or DEFAULT_OLLAMA_URL
        compat_url = cfg.get("openai_compat_url") or DEFAULT_LMSTUDIO_URL

        ollama_info: Dict[str, Any] = {
            "installed": find_ollama_binary() is not None,
            "running": False,
            "url": ollama_url,
            "models": [],
        }
        try:
            safe_url = validate_local_endpoint_url(ollama_url)
            with httpx.Client(timeout=0.6) as client:
                r = client.get(f"{safe_url}/api/tags")
                if r.status_code == 200:
                    data = r.json()
                    raw_models = data.get("models") if isinstance(data, dict) else []
                    names = [str(m.get("name")) for m in (raw_models or []) if isinstance(m, dict) and m.get("name")]
                    ollama_info["running"] = True
                    ollama_info["installed"] = True
                    ollama_info["models"] = names
        except Exception:
            pass

        compat_info: Dict[str, Any] = {
            "running": False,
            "url": compat_url,
            "models": [],
        }
        try:
            safe_url = validate_local_endpoint_url(compat_url)
            with httpx.Client(timeout=0.6) as client:
                r = client.get(f"{safe_url}/v1/models")
                if r.status_code == 200:
                    data = r.json()
                    raw_models = data.get("data") if isinstance(data, dict) else []
                    names = [str(m.get("id")) for m in (raw_models or []) if isinstance(m, dict) and m.get("id")]
                    compat_info["running"] = True
                    compat_info["models"] = names
        except Exception:
            pass

        result = {"ollama": ollama_info, "openai_compat": compat_info}
        with self._lock:
            self._ext_cache = dict(result)
            self._ext_cache_ts = now
        return result

    def get_full_status(self, refresh_hardware: bool = False) -> Dict[str, Any]:
        hw = self.detect_hardware_profile(refresh=refresh_hardware)
        cfg = get_llm_config()
        llama_bin = find_llama_server()
        installed_gguf = self.list_installed_gguf_models()
        installed_ids = {m["id"] for m in installed_gguf}
        external = self.probe_external_providers(refresh=refresh_hardware)

        # Determinar modelo activo efectivo segun proveedor
        provider = cfg["provider"]
        active_model_id = cfg.get("active_model_id") or ""
        if provider == "llama_cpp":
            if active_model_id not in installed_ids and installed_gguf:
                active_model_id = installed_gguf[0]["id"]
        elif provider == "ollama":
            ollama_models = external["ollama"]["models"]
            active_model_id = cfg.get("ollama_model") or (ollama_models[0] if ollama_models else "")
        elif provider == "openai_compat":
            compat_models = external["openai_compat"]["models"]
            active_model_id = cfg.get("openai_compat_model") or (compat_models[0] if compat_models else "")

        # Evaluar si existe al menos un motor listo para sintetizar ahora mismo
        ready = False
        active_engine_label = ""
        if provider == "llama_cpp" and llama_bin and active_model_id in installed_ids:
            ready = True
            active_engine_label = "llama.cpp"
        elif provider == "ollama" and external["ollama"]["running"] and bool(active_model_id):
            ready = True
            active_engine_label = "Ollama"
        elif provider == "openai_compat" and external["openai_compat"]["running"] and bool(active_model_id):
            ready = True
            active_engine_label = "Local OpenAI-API"

        catalog_enriched: List[Dict[str, Any]] = []
        for item in MODEL_CATALOG:
            fits_ram = hw["total_ram_gb"] >= (item["min_ram_gb"] - 0.5)
            catalog_enriched.append(
                {
                    **item,
                    "installed": item["id"] in installed_ids,
                    "recommended": item["id"] == hw["recommended_model_id"],
                    "fits_hardware": fits_ram,
                }
            )

        with self._lock:
            runtime_loaded = self._proc is not None and self._proc.poll() is None
            runtime_info = {
                "server_running": runtime_loaded,
                "port": self._server_port if runtime_loaded else None,
                "loaded_model_path": self._loaded_model_path if runtime_loaded else None,
                "active_acceleration": self._active_accel_mode if runtime_loaded else "idle",
                "fallback_notice": self._fallback_notice,
            }
            task_copy = dict(self._task_state)

        return {
            "ready": ready,
            "provider": provider,
            "active_engine": active_engine_label or None,
            "active_model_id": active_model_id or None,
            "config": cfg,
            "hardware": hw,
            "llama_cpp": {
                "installed": llama_bin is not None,
                "binary_path": llama_bin,
                "models_dir": str(get_llm_models_dir()),
                "installed_models": installed_gguf,
                "runtime": runtime_info,
            },
            "external": external,
            "catalog": catalog_enriched,
            "task": task_copy,
            "winget_available": find_winget() is not None,
        }

    def get_module_summary(self) -> Dict[str, Any]:
        """Resumen liviano compatible con /api/v1/system/status (modulo llm_local)."""
        cfg = get_llm_config()
        llama_bin = find_llama_server()
        installed_gguf = self.list_installed_gguf_models()
        provider = cfg["provider"]
        available = False
        engine: Optional[str] = None
        binary_path: Optional[str] = llama_bin

        if provider == "llama_cpp" and llama_bin and installed_gguf:
            available = True
            engine = "llama.cpp"
        else:
            external = self.probe_external_providers(refresh=False)
            if provider == "ollama" and external["ollama"]["running"] and external["ollama"]["models"]:
                available = True
                engine = "ollama"
                binary_path = external["ollama"]["url"]
            elif provider == "openai_compat" and external["openai_compat"]["running"] and external["openai_compat"]["models"]:
                available = True
                engine = "openai_compat"
                binary_path = external["openai_compat"]["url"]
            elif llama_bin and installed_gguf:
                available = True
                engine = "llama.cpp"
            elif external["ollama"]["running"] and external["ollama"]["models"]:
                available = True
                engine = "ollama"
                binary_path = external["ollama"]["url"]

        with self._lock:
            task_status = self._task_state.get("status") or "idle"
            install_status = (
                "installing"
                if task_status in ("installing", "downloading")
                else ("completed" if task_status == "completed" else ("failed" if task_status == "failed" else "idle"))
            )
            install_message = self._task_state.get("message") or None

        return {
            "available": available,
            "engine": engine,
            "binary_path": binary_path,
            "source": "auto",
            "provider": provider,
            "installed_models_count": len(installed_gguf),
            "install_status": install_status,
            "install_message": install_message,
        }

    # ------------------------------------------------------------------
    # Background Installation & Model Download
    # ------------------------------------------------------------------
    def _set_task(self, **kwargs: Any) -> None:
        with self._lock:
            self._task_state.update(kwargs)

    def cancel_active_task(self) -> Dict[str, Any]:
        self._cancel_event.set()
        self._set_task(status="cancelled", message="Operacion cancelada por el usuario.")
        return self.get_full_status()

    def _stream_download_with_progress(
        self,
        url: str,
        target_path: Path,
        stage_label: str,
        min_bytes: int = 1024,
        validate_gguf: bool = False,
    ) -> None:
        _validate_download_host(url)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_suffix(target_path.suffix + ".part")
        downloaded = 0
        started = time.monotonic()

        try:
            with httpx.Client(timeout=httpx.Timeout(20.0, read=120.0), follow_redirects=True) as client:
                with client.stream("GET", url, headers={"User-Agent": "Tornio-LLM-Installer/3.1.0"}) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("content-length") or 0)
                    if total > 0:
                        check_disk_quota(int(total * 1.15), target_path.parent)

                    with open(tmp_path, "wb") as out_f:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                            if self._cancel_event.is_set():
                                raise InterruptedError("Descarga cancelada por el usuario.")
                            if not chunk:
                                continue
                            out_f.write(chunk)
                            downloaded += len(chunk)
                            elapsed = max(0.1, time.monotonic() - started)
                            speed_mb_s = round((downloaded / (1024 * 1024)) / elapsed, 2)
                            pct = round(min(99.5, (downloaded / total) * 100.0), 1) if total > 0 else 0.0
                            self._set_task(
                                status="downloading",
                                stage=stage_label,
                                message=f"{stage_label} ({downloaded / (1024 * 1024):.1f} MB)",
                                downloaded_bytes=downloaded,
                                total_bytes=total,
                                percent=pct,
                                speed_mb_s=speed_mb_s,
                            )

            if downloaded < min_bytes:
                raise RuntimeError("El archivo descargado esta incompleto o vacio.")
            if validate_gguf and not validate_gguf_file(tmp_path, min_bytes=min_bytes):
                raise RuntimeError("El archivo descargado no tiene una cabecera GGUF valida.")

            tmp_path.replace(target_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def _resolve_llama_release_asset(self, prefer_vulkan: bool) -> Tuple[str, str]:
        """Consulta la ultima Release oficial de ggml-org/llama.cpp y escoge el ZIP correcto para Windows x64."""
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            resp = client.get(
                LLAMA_CPP_LATEST_API,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "Tornio/3.1.0"},
            )
            resp.raise_for_status()
            data = resp.json()

        assets = data.get("assets") or []
        vulkan_asset: Optional[Tuple[str, str]] = None
        cpu_asset: Optional[Tuple[str, str]] = None

        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            dl_url = str(asset.get("browser_download_url") or "")
            lname = name.lower()
            if not lname.endswith(".zip") or not dl_url:
                continue
            if "win-vulkan-x64" in lname and vulkan_asset is None:
                vulkan_asset = (name, dl_url)
            elif ("win-cpu-x64" in lname or "win-avx2-x64" in lname) and cpu_asset is None:
                cpu_asset = (name, dl_url)

        if prefer_vulkan and vulkan_asset:
            return vulkan_asset
        if cpu_asset:
            return cpu_asset
        if vulkan_asset:
            return vulkan_asset
        raise RuntimeError("No se encontro un binario compatible de llama.cpp para Windows x64 en GitHub Releases.")

    def _install_llama_runtime_sync(self, accel_pref: str = "auto") -> str:
        hw = self.detect_hardware_profile()
        prefer_vulkan = (accel_pref == "vulkan") or (accel_pref == "auto" and bool(hw.get("vulkan_available")))
        self._set_task(
            status="installing",
            stage="Consultando ultima compilacion oficial de llama.cpp...",
            message="Buscando binario compatible con tu hardware...",
            percent=2.0,
        )
        asset_name, dl_url = self._resolve_llama_release_asset(prefer_vulkan=prefer_vulkan)

        bin_dir = get_llm_bin_dir()
        bin_dir.mkdir(parents=True, exist_ok=True)
        zip_path = bin_dir / asset_name

        try:
            self._stream_download_with_progress(
                url=dl_url,
                target_path=zip_path,
                stage_label=f"Descargando motor {asset_name}",
                min_bytes=1_000_000,
                validate_gguf=False,
            )
            self._set_task(
                status="installing",
                stage="Extrayendo motor local llama-server...",
                message="Extrayendo ejecutables y librerias...",
                percent=95.0,
            )
            self.unload_runtime()
            _extract_zip_safe(zip_path, bin_dir)
        finally:
            if zip_path.exists():
                try:
                    zip_path.unlink()
                except OSError:
                    pass

        server_bin = find_llama_server()
        if not server_bin:
            raise RuntimeError("La extraccion finalizo pero no se encontro llama-server.exe.")
        return server_bin

    def start_install_stack(self, model_id: Optional[str] = None, acceleration: str = "auto") -> Dict[str, Any]:
        """Instala en 1 clic el binario llama.cpp (si falta) y el modelo GGUF recomendado/seleccionado."""
        with self._lock:
            if self._task_state.get("status") in ("installing", "downloading"):
                raise BusinessRuleError("Ya hay una instalacion o descarga de modelo en curso.")

        hw = self.detect_hardware_profile()
        chosen_id = (model_id or hw["recommended_model_id"]).strip()
        if chosen_id not in MODEL_CATALOG_BY_ID:
            raise BusinessRuleError(f"Modelo desconocido: {chosen_id}")

        model_spec = MODEL_CATALOG_BY_ID[chosen_id]
        check_disk_quota(int(model_spec["size_mb"] * 1.25 * 1024 * 1024), get_llm_models_dir())

        self._cancel_event.clear()
        self._set_task(
            status="installing",
            kind="stack",
            target_id=chosen_id,
            stage="Preparando instalacion local...",
            message=f"Preparando motor local y modelo {model_spec['name']}...",
            downloaded_bytes=0,
            total_bytes=0,
            percent=0.0,
            speed_mb_s=0.0,
        )

        def _worker() -> None:
            try:
                if not find_llama_server():
                    self._install_llama_runtime_sync(accel_pref=acceleration)

                models_dir = get_llm_models_dir()
                models_dir.mkdir(parents=True, exist_ok=True)
                target_gguf = models_dir / model_spec["filename"]

                if not validate_gguf_file(target_gguf, min_bytes=50 * 1024 * 1024):
                    self._stream_download_with_progress(
                        url=model_spec["url"],
                        target_path=target_gguf,
                        stage_label=f"Descargando {model_spec['name']} ({model_spec['quantization']})",
                        min_bytes=50 * 1024 * 1024,
                        validate_gguf=True,
                    )

                save_llm_config(
                    {
                        "provider": "llama_cpp",
                        "active_model_id": chosen_id,
                        "acceleration": acceleration if acceleration in ("auto", "vulkan", "cpu") else "auto",
                    }
                )
                self._set_task(
                    status="completed",
                    stage="Listo para sintetizar",
                    message=f"{model_spec['name']} instalado y activado localmente.",
                    percent=100.0,
                    speed_mb_s=0.0,
                )
            except InterruptedError:
                self._set_task(
                    status="cancelled",
                    stage="Cancelado",
                    message="Instalacion cancelada por el usuario.",
                    speed_mb_s=0.0,
                )
            except Exception as exc:
                logger.warning("Fallo instalacion LLM local: %s", exc)
                self._set_task(
                    status="failed",
                    stage="Error de instalacion",
                    message=f"No se pudo completar la instalacion: {exc}",
                    speed_mb_s=0.0,
                )

        threading.Thread(target=_worker, name="tornio-llm-installer", daemon=True).start()
        return self.get_full_status()

    def start_install_ollama(self) -> Dict[str, Any]:
        with self._lock:
            if self._task_state.get("status") in ("installing", "downloading"):
                raise BusinessRuleError("Ya hay una instalacion en curso.")

        winget = find_winget()
        if not winget:
            raise BusinessRuleError(
                "WinGet no esta disponible en este equipo. Instala Ollama manualmente o usa el motor portable llama.cpp."
            )

        self._cancel_event.clear()
        self._set_task(
            status="installing",
            kind="ollama",
            target_id="ollama",
            stage="Instalando Ollama mediante WinGet...",
            message="Instalando Ollama.Ollama en segundo plano...",
            downloaded_bytes=0,
            total_bytes=0,
            percent=15.0,
            speed_mb_s=0.0,
        )

        def _worker() -> None:
            try:
                proc = subprocess.run(
                    [
                        winget,
                        "install",
                        "--id",
                        "Ollama.Ollama",
                        "-e",
                        "--silent",
                        "--accept-package-agreements",
                        "--accept-source-agreements",
                        "--disable-interactivity",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=900,
                    creationflags=CREATE_NO_WINDOW,
                )
                clear_binaries_cache()
                if proc.returncode == 0 or find_ollama_binary() is not None:
                    save_llm_config({"provider": "ollama"})
                    self._set_task(
                        status="completed",
                        stage="Ollama instalado",
                        message="Ollama instalado. Abre Ollama o descarga un modelo ligero para empezar.",
                        percent=100.0,
                    )
                else:
                    self._set_task(
                        status="failed",
                        stage="Error en WinGet",
                        message="WinGet no pudo instalar Ollama. Puedes usar el motor portable llama.cpp sin permisos admin.",
                    )
            except Exception as exc:
                self._set_task(status="failed", stage="Error", message=str(exc))

        threading.Thread(target=_worker, name="tornio-ollama-installer", daemon=True).start()
        return self.get_full_status()

    def start_ollama_pull(self, tag: str) -> Dict[str, Any]:
        clean_tag = (tag or "").strip()
        if not clean_tag or not re.match(r"^[a-zA-Z0-9._:/-]{2,80}$", clean_tag):
            raise BusinessRuleError("Nombre de modelo Ollama invalido.")

        with self._lock:
            if self._task_state.get("status") in ("installing", "downloading"):
                raise BusinessRuleError("Ya hay una descarga en curso.")

        cfg = get_llm_config()
        base_url = validate_local_endpoint_url(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL)

        self._cancel_event.clear()
        self._set_task(
            status="downloading",
            kind="ollama_pull",
            target_id=clean_tag,
            stage=f"Descargando {clean_tag} en Ollama...",
            message=f"Conectando con Ollama local ({base_url})...",
            downloaded_bytes=0,
            total_bytes=0,
            percent=0.0,
            speed_mb_s=0.0,
        )

        def _worker() -> None:
            try:
                with httpx.Client(timeout=httpx.Timeout(15.0, read=600.0)) as client:
                    with client.stream(
                        "POST",
                        f"{base_url}/api/pull",
                        json={"name": clean_tag, "stream": True},
                    ) as resp:
                        resp.raise_for_status()
                        for line in resp.iter_lines():
                            if self._cancel_event.is_set():
                                raise InterruptedError("Cancelado")
                            if not line:
                                continue
                            try:
                                evt = json.loads(line)
                            except json.JSONDecodeError:
                                continue
                            if evt.get("error"):
                                raise RuntimeError(str(evt["error"]))
                            completed = int(evt.get("completed") or 0)
                            total = int(evt.get("total") or 0)
                            pct = round(min(99.5, (completed / total) * 100.0), 1) if total > 0 else self._task_state.get("percent", 0.0)
                            self._set_task(
                                status="downloading",
                                stage=str(evt.get("status") or f"Descargando {clean_tag}"),
                                message=str(evt.get("status") or f"Descargando {clean_tag}"),
                                downloaded_bytes=completed,
                                total_bytes=total,
                                percent=pct,
                            )

                save_llm_config({"provider": "ollama", "ollama_model": clean_tag})
                self._set_task(
                    status="completed",
                    stage="Modelo Ollama listo",
                    message=f"Modelo {clean_tag} listo en Ollama local.",
                    percent=100.0,
                )
            except InterruptedError:
                self._set_task(status="cancelled", stage="Cancelado", message="Descarga cancelada.")
            except Exception as exc:
                self._set_task(
                    status="failed",
                    stage="Error en Ollama",
                    message=f"No se pudo descargar {clean_tag} en Ollama: {exc}",
                )

        threading.Thread(target=_worker, name="tornio-ollama-pull", daemon=True).start()
        return self.get_full_status()

    def register_custom_gguf(self, raw_path: str) -> Dict[str, Any]:
        p = Path((raw_path or "").strip().strip('"').strip("'"))
        if not validate_gguf_file(p, min_bytes=64):
            raise BusinessRuleError("El archivo seleccionado no es un modelo .gguf valido.")
        resolved = str(p.resolve())
        cfg = get_llm_config()
        paths = list(cfg.get("custom_gguf_paths") or [])
        if resolved not in paths:
            paths.append(resolved)
        model_id = f"custom:{p.stem}"
        save_llm_config({"custom_gguf_paths": paths, "provider": "llama_cpp", "active_model_id": model_id})
        return self.get_full_status()

    def pick_gguf_dialog(self) -> Dict[str, Any]:
        if sys.platform != "win32":
            raise BusinessRuleError("El selector nativo de archivos solo esta disponible en Windows.")
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.OpenFileDialog; "
            "$dlg.Title = 'Seleccionar modelo local GGUF (*.gguf)'; "
            "$dlg.Filter = 'Modelos GGUF (*.gguf)|*.gguf'; "
            "$dlg.Multiselect = $false; "
            "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($dlg.FileName) }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Sta", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
        chosen = (proc.stdout or "").strip()
        if not chosen:
            return {"selected": False, **self.get_full_status()}
        status = self.register_custom_gguf(chosen)
        return {"selected": True, "path": chosen, **status}

    def delete_installed_model(self, model_id: str) -> Dict[str, Any]:
        installed = self.list_installed_gguf_models()
        target = next((m for m in installed if m["id"] == model_id), None)
        if not target:
            raise BusinessRuleError("Modelo no encontrado en almacenamiento local.")

        target_path = Path(target["path"])
        with self._lock:
            if self._loaded_model_path and Path(self._loaded_model_path).resolve() == target_path.resolve():
                self._stop_server_locked()

        if target["source"] == "custom_file":
            cfg = get_llm_config()
            remaining = [p for p in cfg.get("custom_gguf_paths", []) if Path(p).resolve() != target_path.resolve()]
            patch: Dict[str, Any] = {"custom_gguf_paths": remaining}
            if cfg.get("active_model_id") == model_id:
                patch["active_model_id"] = ""
            save_llm_config(patch)
        else:
            if target_path.is_file():
                target_path.unlink()
            cfg = get_llm_config()
            if cfg.get("active_model_id") == model_id:
                save_llm_config({"active_model_id": ""})

        return self.get_full_status()

    # ------------------------------------------------------------------
    # Managed llama-server Process Lifecycle (with GPU -> CPU Fallback)
    # ------------------------------------------------------------------
    def _stop_server_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._server_port = None
        self._loaded_model_path = None
        self._active_accel_mode = "idle"
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def unload_runtime(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_server_locked()
            self._fallback_notice = None
        return self.get_full_status()

    def shutdown(self) -> None:
        self._cancel_event.set()
        with self._lock:
            self._stop_server_locked()

    def _spawn_llama_server(
        self,
        binary: str,
        model_path: str,
        port: int,
        ctx_size: int,
        threads: int,
        n_gpu_layers: int,
    ) -> subprocess.Popen:
        cmd = [
            binary,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-m",
            model_path,
            "-c",
            str(ctx_size),
            "-t",
            str(threads),
            "-ngl",
            str(n_gpu_layers),
            "--no-webui",
        ]
        return subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )

    def _wait_for_server_health(self, proc: subprocess.Popen, port: int, timeout_s: float = 35.0) -> bool:
        deadline = time.monotonic() + timeout_s
        url = f"http://127.0.0.1:{port}/health"
        with httpx.Client(timeout=1.5) as client:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    return False
                try:
                    r = client.get(url)
                    if r.status_code == 200:
                        return True
                except Exception:
                    pass
                time.sleep(0.35)
        return False

    def ensure_llama_server_ready(self, model_path: str) -> Tuple[str, int, str]:
        """Inicia llama-server bajo demanda con auto-fallback Vulkan GPU -> CPU Seguro."""
        self._ensure_watchdog()
        binary = find_llama_server()
        if not binary:
            raise BusinessRuleError(
                "El motor portable llama.cpp no esta instalado. Activalo en 1 clic desde el asistente de modelo local."
            )
        if not validate_gguf_file(Path(model_path), min_bytes=64):
            raise BusinessRuleError("El archivo de modelo GGUF no existe o esta danado.")

        hw = self.detect_hardware_profile()
        cfg = get_llm_config()
        accel_pref = cfg.get("acceleration", "auto")
        ctx_size = int(hw.get("recommended_context") or 4096)
        threads = max(2, min(int(hw.get("cpu_physical_cores") or 2), 12))

        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._loaded_model_path == model_path
                and self._server_port is not None
            ):
                self._last_used_ts = time.time()
                return f"http://127.0.0.1:{self._server_port}", ctx_size, self._active_accel_mode

            self._stop_server_locked()
            self._fallback_notice = None

            want_gpu = (accel_pref == "vulkan") or (accel_pref == "auto" and bool(hw.get("vulkan_available")))
            attempts: List[Tuple[int, str]] = (
                [(99, "vulkan"), (0, "cpu_fallback")] if want_gpu else [(0, "cpu")]
            )

            last_err = ""
            for ngl, mode_label in attempts:
                port = _find_free_local_port()
                try:
                    proc = self._spawn_llama_server(
                        binary=binary,
                        model_path=model_path,
                        port=port,
                        ctx_size=ctx_size if mode_label != "cpu_fallback" else min(ctx_size, 4096),
                        threads=threads,
                        n_gpu_layers=ngl,
                    )
                except Exception as exc:
                    last_err = str(exc)
                    continue

                if self._wait_for_server_health(proc, port, timeout_s=35.0):
                    self._proc = proc
                    self._server_port = port
                    self._loaded_model_path = model_path
                    self._active_accel_mode = mode_label
                    self._last_used_ts = time.time()
                    if mode_label == "cpu_fallback":
                        self._fallback_notice = (
                            "La aceleracion GPU no respondio correctamente; Tornio cambio automaticamente a modo CPU seguro."
                        )
                        logger.warning(self._fallback_notice)
                    return f"http://127.0.0.1:{port}", ctx_size, mode_label

                # Fallo este intento: recoger detalle y limpiar
                try:
                    stderr_raw = (proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else "")[:400]
                    last_err = stderr_raw.strip() or f"codigo de salida {proc.poll()}"
                except Exception:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

            raise BusinessRuleError(
                f"No fue posible iniciar el motor LLM local ({last_err or 'timeout de inicio'}). "
                "Prueba con un modelo mas ligero o cambia al modo CPU en Configuracion."
            )

    # ------------------------------------------------------------------
    # Unified OpenAI-Compatible Completion API (Streaming + Sync)
    # ------------------------------------------------------------------
    def resolve_active_endpoint(self) -> Dict[str, Any]:
        """Resuelve URL base loopback, nombre de modelo, ventana de contexto y metadatos del motor activo."""
        cfg = get_llm_config()
        provider = cfg["provider"]
        hw = self.detect_hardware_profile()

        if provider == "llama_cpp":
            installed = self.list_installed_gguf_models()
            if not installed:
                raise BusinessRuleError(
                    "Aun no tienes un modelo local instalado. Descarga un modelo ligero en 1 clic desde el panel superior."
                )
            active_id = cfg.get("active_model_id") or installed[0]["id"]
            chosen = next((m for m in installed if m["id"] == active_id), installed[0])
            base_url, ctx_size, accel_mode = self.ensure_llama_server_ready(chosen["path"])
            return {
                "provider": "llama_cpp",
                "base_url": base_url,
                "model_name": chosen["name"],
                "api_model": chosen["filename"],
                "context_window": min(ctx_size, int(chosen.get("context_window") or ctx_size)),
                "acceleration": accel_mode,
                "fallback_notice": self._fallback_notice,
            }

        if provider == "ollama":
            base_url = validate_local_endpoint_url(cfg.get("ollama_url") or DEFAULT_OLLAMA_URL)
            ext = self.probe_external_providers()["ollama"]
            if not ext["running"]:
                raise BusinessRuleError(
                    f"Ollama no responde en {base_url}. Inicia Ollama o cambia al motor portable llama.cpp."
                )
            model_name = cfg.get("ollama_model") or (ext["models"][0] if ext["models"] else "")
            if not model_name:
                raise BusinessRuleError("Ollama esta activo pero no tiene modelos descargados.")
            return {
                "provider": "ollama",
                "base_url": base_url,
                "model_name": model_name,
                "api_model": model_name,
                "context_window": int(hw.get("recommended_context") or 6144),
                "acceleration": "ollama_auto",
                "fallback_notice": None,
            }

        # openai_compat
        base_url = validate_local_endpoint_url(cfg.get("openai_compat_url") or DEFAULT_LMSTUDIO_URL)
        ext = self.probe_external_providers()["openai_compat"]
        if not ext["running"]:
            raise BusinessRuleError(
                f"El servidor local OpenAI-compatible no responde en {base_url}."
            )
        model_name = cfg.get("openai_compat_model") or (ext["models"][0] if ext["models"] else "")
        if not model_name:
            raise BusinessRuleError("El servidor local esta activo pero no reporta ningun modelo cargado.")
        return {
            "provider": "openai_compat",
            "base_url": base_url,
            "model_name": model_name,
            "api_model": model_name,
            "context_window": int(hw.get("recommended_context") or 6144),
            "acceleration": "external_local",
            "fallback_notice": None,
        }

    async def stream_chat_completion(
        self,
        endpoint: Dict[str, Any],
        messages: List[Dict[str, str]],
        max_tokens: int = 1200,
        temperature: float = 0.25,
    ) -> AsyncIterator[str]:
        """Hace streaming de tokens desde el endpoint local (127.0.0.1) via /v1/chat/completions."""
        url = f"{endpoint['base_url']}/v1/chat/completions"
        payload = {
            "model": endpoint["api_model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        with self._lock:
            self._active_requests += 1
            self._last_used_ts = time.time()

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, read=180.0)) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    if resp.status_code >= 400:
                        raw_body = (await resp.aread()).decode("utf-8", errors="ignore")[:300]
                        raise BusinessRuleError(
                            f"El motor LLM local devolvio HTTP {resp.status_code}: {raw_body}"
                        )
                    async for raw_line in resp.aiter_lines():
                        if not raw_line:
                            continue
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices")
                        if not isinstance(choices, list) or not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        token = delta.get("content")
                        if isinstance(token, str) and token:
                            yield token
        finally:
            with self._lock:
                self._active_requests = max(0, self._active_requests - 1)
                self._last_used_ts = time.time()

    async def complete_chat(
        self,
        endpoint: Dict[str, Any],
        messages: List[Dict[str, str]],
        max_tokens: int = 900,
        temperature: float = 0.2,
    ) -> str:
        """Ejecuta una llamada completa (no streaming) para fases Map o pipelines."""
        parts: List[str] = []
        async for token in self.stream_chat_completion(
            endpoint=endpoint,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        ):
            parts.append(token)
        return "".join(parts).strip()

    def complete_chat_sync(
        self,
        endpoint: Dict[str, Any],
        messages: List[Dict[str, str]],
        max_tokens: int = 900,
        temperature: float = 0.2,
    ) -> str:
        """Version sincronica para llamadas desde hilos de trabajo (pipelines)."""
        return asyncio.run(
            self.complete_chat(
                endpoint=endpoint,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        )


llm_runtime_manager = LlmRuntimeManager()
