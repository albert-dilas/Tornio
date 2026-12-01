"""Pruebas del motor LLM local: deteccion de hardware, loopback guard, GGUF, Zip-Slip y fallback GPU -> CPU."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import BusinessRuleError
from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as tc:
        yield tc
from app.services.llm_runtime import (
    LlmRuntimeManager,
    _extract_zip_safe,
    recommend_model_for_hardware,
    validate_gguf_file,
    validate_local_endpoint_url,
)


def test_hardware_recommendation_tiers():
    assert recommend_model_for_hardware(4.0, 2.0, None) == "qwen2.5-0.5b"
    assert recommend_model_for_hardware(8.0, 4.0, None) == "qwen2.5-1.5b"
    assert recommend_model_for_hardware(16.0, 8.0, {"dedicated": True, "vram_gb": 4.0}) == "qwen2.5-3b"
    assert recommend_model_for_hardware(16.0, 10.0, {"dedicated": True, "vram_gb": 8.0}) == "qwen2.5-7b"


def test_validate_local_endpoint_url_strict_loopback():
    assert validate_local_endpoint_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_local_endpoint_url("http://localhost:1234") == "http://localhost:1234"
    assert validate_local_endpoint_url("http://[::1]:8080") == "http://[::1]:8080"

    for bad_url in (
        "https://api.openai.com/v1",
        "http://192.168.1.50:11434",
        "http://10.0.0.5:1234",
        "ftp://127.0.0.1:21",
        "",
    ):
        with pytest.raises(BusinessRuleError):
            validate_local_endpoint_url(bad_url)


def test_validate_gguf_magic_header(tmp_path: Path):
    good = tmp_path / "good.gguf"
    good.write_bytes(b"GGUF" + b"\x00" * 128)
    assert validate_gguf_file(good, min_bytes=64) is True

    bad = tmp_path / "fake.gguf"
    bad.write_bytes(b"NOTG" + b"\x00" * 128)
    assert validate_gguf_file(bad, min_bytes=64) is False

    tiny = tmp_path / "tiny.gguf"
    tiny.write_bytes(b"GGUF")
    assert validate_gguf_file(tiny, min_bytes=64) is False


def test_extract_zip_safe_blocks_zip_slip(tmp_path: Path):
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.exe", b"bad")

    with pytest.raises(BusinessRuleError):
        _extract_zip_safe(evil_zip, tmp_path / "out")

    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("nested/llama-server.exe", b"MZ-dummy")
        zf.writestr("nested/ggml.dll", b"DLL-dummy")

    extracted = _extract_zip_safe(good_zip, tmp_path / "clean")
    names = {p.name for p in extracted}
    assert names == {"llama-server.exe", "ggml.dll"}


def test_llama_server_gpu_to_cpu_auto_fallback(tmp_path: Path, monkeypatch):
    mgr = LlmRuntimeManager()
    fake_bin = tmp_path / "llama-server.exe"
    fake_bin.write_bytes(b"MZ")
    fake_model = tmp_path / "model.gguf"
    fake_model.write_bytes(b"GGUF" + b"\x00" * 200)

    monkeypatch.setattr("app.services.llm_runtime.find_llama_server", lambda: str(fake_bin))
    monkeypatch.setattr(
        mgr,
        "detect_hardware_profile",
        lambda refresh=False: {
            "cpu_physical_cores": 4,
            "cpu_logical_cores": 8,
            "has_avx2": True,
            "total_ram_gb": 16.0,
            "available_ram_gb": 8.0,
            "gpu": {"vendor": "amd", "name": "Radeon Test", "vram_gb": 4.0, "dedicated": True, "driver": "1.0"},
            "vulkan_available": True,
            "recommended_acceleration": "vulkan",
            "recommended_model_id": "qwen2.5-3b",
            "recommended_context": 6144,
            "notes": [],
        },
    )

    spawned_ngls = []

    class FakeProc:
        def __init__(self, alive: bool):
            self._alive = alive
            self.stderr = io.BytesIO(b"vkCreateDevice failed")

        def poll(self):
            return None if self._alive else 1

        def terminate(self):
            self._alive = False

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self._alive = False

    def fake_spawn(binary, model_path, port, ctx_size, threads, n_gpu_layers):
        spawned_ngls.append(n_gpu_layers)
        return FakeProc(alive=(n_gpu_layers == 0))

    monkeypatch.setattr(mgr, "_spawn_llama_server", fake_spawn)
    monkeypatch.setattr(mgr, "_wait_for_server_health", lambda proc, port, timeout_s=35.0: proc.poll() is None)

    url, ctx, mode = mgr.ensure_llama_server_ready(str(fake_model))
    assert url.startswith("http://127.0.0.1:")
    assert spawned_ngls == [99, 0]
    assert mode == "cpu_fallback"
    assert mgr._fallback_notice is not None
    mgr.shutdown()


def test_llm_and_system_status_endpoints(client, tmp_path: Path, monkeypatch):
    cfg_path = tmp_path / "tornio_cfg" / "config.json"
    monkeypatch.setenv("TORNIO_CONFIG_PATH", str(cfg_path))

    res_sys = client.get("/api/v1/system/status")
    assert res_sys.status_code == 200
    body_sys = res_sys.json()
    assert "llm_local" in body_sys["capabilities"]
    assert "llm_local" in body_sys["modules"]

    res_llm = client.get("/api/v1/llm/status")
    assert res_llm.status_code == 200
    body_llm = res_llm.json()
    assert "hardware" in body_llm
    assert len(body_llm["catalog"]) == 4
    assert any(item["recommended"] for item in body_llm["catalog"])

    # Guardar configuracion loopback valida
    res_cfg = client.post(
        "/api/v1/llm/config",
        json={"provider": "ollama", "ollama_url": "http://127.0.0.1:11434"},
    )
    assert res_cfg.status_code == 200
    assert res_cfg.json()["provider"] == "ollama"

    # Rechazar URL remota (Anti-Cloud / Local-First)
    res_bad = client.post(
        "/api/v1/llm/config",
        json={"provider": "openai_compat", "openai_compat_url": "https://api.openai.com"},
    )
    assert res_bad.status_code == 400
