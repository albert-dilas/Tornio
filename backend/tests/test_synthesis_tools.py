"""Pruebas de extractores multi-formato, pre-analisis determinista, SSE streaming, Map-Reduce y exportacion."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import pymupdf
import pytest

from app.main import app
from app.services.content_extractors import extract_for_specialist
from app.services.llm_runtime import llm_runtime_manager


@pytest.fixture()
def client():
    with TestClient(app) as tc:
        yield tc


def _create_sample_pdf(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 72), text, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def _create_sample_docx(path: Path) -> Path:
    doc = DocxDocument()
    doc.add_heading("Informe Anual de Operaciones", level=1)
    doc.add_paragraph("Los ingresos crecieron 18% durante el ultimo trimestre fiscal.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Region"
    tbl.cell(0, 1).text = "Ventas"
    tbl.cell(1, 0).text = "Lima"
    tbl.cell(1, 1).text = "45000"
    doc.save(str(path))
    return path


def _create_sample_pptx(path: Path) -> Path:
    slide_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
           xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
      <p:cSld><p:spTree><p:sp><p:txBody>
        <a:p><a:r><a:t>Arquitectura Tornio v3.1</a:t></a:r></a:p>
        <a:p><a:r><a:t>Procesamiento 100 por ciento local en 127.0.0.1</a:t></a:r></a:p>
      </p:txBody></p:sp></p:spTree></p:cSld>
    </p:sld>"""
    notes_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
             xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
      <p:cSld><p:spTree><p:sp><p:txBody>
        <a:p><a:r><a:t>Recalcar ahorro de costos sin nube</a:t></a:r></a:p>
      </p:txBody></p:sp></p:spTree></p:cSld>
    </p:notes>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide_xml)
        zf.writestr("ppt/notesSlides/notesSlide1.xml", notes_xml)
    return path


def _create_sample_epub(path: Path) -> Path:
    container = """<?xml version="1.0"?>
    <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
      <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
    </container>"""
    opf = """<?xml version="1.0"?>
    <package xmlns="http://www.idpf.org/2007/opf">
      <manifest><item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>
      <spine><itemref idref="ch1"/></spine>
    </package>"""
    ch1 = "<html><body><h1>Capitulo 1: Sistemas Locales</h1><p>La privacidad documental comienza por no subir archivos a terceros.</p></body></html>"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/ch1.xhtml", ch1)
    return path


def _create_sample_xlsx(path: Path) -> Path:
    workbook = """<?xml version="1.0" encoding="UTF-8"?>
    <workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
      <sheets><sheet name="Ventas2026" sheetId="1" r:id="rId1" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets>
    </workbook>"""
    shared = """<?xml version="1.0" encoding="UTF-8"?>
    <sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
      <si><t>Producto</t></si>
      <si><t>Monto</t></si>
      <si><t>Plan Pro</t></si>
      <si><t>Plan Base</t></si>
    </sst>"""
    sheet1 = """<?xml version="1.0" encoding="UTF-8"?>
    <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
      <sheetData>
        <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
        <row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>1200</v></c></row>
        <row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>800</v></c></row>
      </sheetData>
    </worksheet>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1)
    return path


def test_extractors_documents_multi_format(tmp_path: Path):
    pdf_p = _create_sample_pdf(tmp_path / "doc.pdf", "Contrato de servicios con plazo de 90 dias.")
    docx_p = _create_sample_docx(tmp_path / "informe.docx")
    pptx_p = _create_sample_pptx(tmp_path / "slides.pptx")
    epub_p = _create_sample_epub(tmp_path / "libro.epub")

    res = extract_for_specialist(
        "documents",
        [
            (str(pdf_p), "doc.pdf"),
            (str(docx_p), "informe.docx"),
            (str(pptx_p), "slides.pptx"),
            (str(epub_p), "libro.epub"),
        ],
    )
    assert res.detected_kind == "multi"
    assert len(res.sources) == 4
    assert "90 dias" in res.content
    assert "Informe Anual de Operaciones" in res.content
    assert "Notas del orador: Recalcar ahorro" in res.content
    assert "Sistemas Locales" in res.content


def test_extractors_meetings_srt_and_speakers(tmp_path: Path):
    srt_file = tmp_path / "reunion.srt"
    srt_file.write_text(
        "1\n00:00:05,000 --> 00:00:12,000\nAna: Aprobamos el lanzamiento para el viernes.\n\n"
        "2\n00:00:12,500 --> 00:00:18,000\nAna: Aprobamos el lanzamiento para el viernes.\n\n"
        "3\n00:01:02,000 --> 00:01:15,000\nLuis: Yo me encargo de subir los binarios verificados.\n",
        encoding="utf-8",
    )
    res = extract_for_specialist("meetings", [(str(srt_file), "reunion.srt")])
    assert res.detected_kind == "transcript"
    assert "[00:00:05]" in res.content or "[00:05]" in res.content
    assert res.content.count("Aprobamos el lanzamiento") == 1  # deduplicado
    assert "Ana" in res.metrics["speakers_detected"]
    assert "Luis" in res.metrics["speakers_detected"]


def test_extractors_data_xlsx_csv_logs_and_python_code(tmp_path: Path):
    # XLSX nativo
    xlsx_p = _create_sample_xlsx(tmp_path / "ventas.xlsx")
    r_xlsx = extract_for_specialist("data_code", [(str(xlsx_p), "ventas.xlsx")])
    assert r_xlsx.detected_kind == "table"
    assert r_xlsx.metrics["total_rows"] == 2
    assert "suma=2,000.00" in r_xlsx.verified_digest

    # CSV con atipicos y estadisticas exactas
    csv_p = tmp_path / "metricas.csv"
    csv_p.write_text(
        "region,monto\nNorte,100\nNorte,110\nSur,105\nSur,95\nNorte,102\nSur,98\nNorte,101\nSur,99\nNorte,9999\n",
        encoding="utf-8",
    )
    r_csv = extract_for_specialist("data_code", [(str(csv_p), "metricas.csv")])
    assert r_csv.metrics["rows"] == 9
    assert "atipicos(IQR)=1" in r_csv.verified_digest

    # Logs con agrupacion de errores y codigos HTTP
    log_p = tmp_path / "app.log"
    log_p.write_text(
        "2026-11-30 10:00:01 INFO Server started\n"
        "2026-11-30 10:01:12 ERROR HTTP 502 upstream timeout at 10.0.0.1\n"
        "2026-11-30 10:01:15 ERROR HTTP 502 upstream timeout at 10.0.0.2\n"
        "2026-11-30 10:02:00 WARN Slow query 1420ms\n",
        encoding="utf-8",
    )
    r_log = extract_for_specialist("data_code", [(str(log_p), "app.log")])
    assert r_log.detected_kind == "log"
    assert r_log.metrics["errors"] == 2
    assert "[2x]" in r_log.verified_digest
    assert "`502` (2)" in r_log.verified_digest

    # Codigo Python con AST
    py_p = tmp_path / "sample.py"
    py_p.write_text(
        "import math\n\nclass Engine:\n    def compute(self, x):\n        return math.sqrt(x)\n",
        encoding="utf-8",
    )
    r_py = extract_for_specialist("data_code", [(str(py_p), "sample.py")])
    assert r_py.detected_kind == "code"
    assert r_py.metrics["classes_count"] == 1
    assert r_py.metrics["functions_count"] == 1
    assert "`Engine (L3)`" in r_py.verified_digest


def test_synthesis_stream_requires_real_llm_and_streams_with_map_reduce(client, tmp_path: Path, monkeypatch):
    cfg_path = tmp_path / "empty_cfg" / "config.json"
    monkeypatch.setenv("TORNIO_CONFIG_PATH", str(cfg_path))
    monkeypatch.setattr("app.services.llm_runtime.find_llama_server", lambda: None)

    # 1. Sin modelo instalado: error honesto en SSE (cero resumen falso)
    res_no_llm = client.post(
        "/api/v1/synthesis/stream",
        data={"specialist": "documents", "mode": "executive", "pasted_text": "Texto de prueba"},
    )
    assert res_no_llm.status_code == 200
    assert '"type": "error"' in res_no_llm.text

    # 2. Con motor LLM local simulado (ventana pequena para forzar Map-Reduce real)
    monkeypatch.setattr(
        llm_runtime_manager,
        "resolve_active_endpoint",
        lambda: {
            "provider": "llama_cpp",
            "base_url": "http://127.0.0.1:19999",
            "model_name": "Qwen2.5 3B Instruct",
            "api_model": "qwen2.5-3b.gguf",
            "context_window": 2200,
            "acceleration": "vulkan",
            "fallback_notice": None,
        },
    )

    async def fake_stream(endpoint, messages, max_tokens=1200, temperature=0.25):
        for piece in ("## Idea Central\n", "Sintesis verificada ", "por LLM local."):
            yield piece

    monkeypatch.setattr(llm_runtime_manager, "stream_chat_completion", fake_stream)

    long_text = ("\n\n".join(f"Seccion {i}: El sistema procesa archivos localmente con integridad verificada." * 12 for i in range(8)))
    res_ok = client.post(
        "/api/v1/synthesis/stream",
        data={
            "specialist": "documents",
            "mode": "executive",
            "depth": "brief",
            "pasted_text": long_text,
        },
    )
    assert res_ok.status_code == 200
    events = [
        json.loads(ln[5:].strip())
        for ln in res_ok.text.splitlines()
        if ln.startswith("data:")
    ]
    types = [e["type"] for e in events]
    assert "metrics" in types
    assert "token" in types
    assert "done" in types
    done_evt = next(e for e in events if e["type"] == "done")
    assert done_evt["used_map_reduce"] is True
    assert "Sintesis verificada por LLM local." in done_evt["full_markdown"]


def test_synthesis_export_md_txt_json_pdf_and_tray(client):
    sample_md = "## Idea Central\nEl proyecto reduce costos en **35%**.\n\n- Punto A\n- Punto B\n\n| Area | Estado |\n| :--- | :--- |\n| QA | Listo |"

    for fmt, expected_prefix in (
        ("md", b"# Informe"),
        ("txt", b"Informe"),
        ("json", b"{"),
        ("pdf", b"%PDF-"),
    ):
        res = client.post(
            "/api/v1/synthesis/export",
            json={
                "export_format": fmt,
                "title": "Informe Q4",
                "markdown_content": sample_md,
                "specialist": "documents",
                "mode": "executive",
                "model_name": "Qwen2.5 3B Instruct",
            },
        )
        assert res.status_code == 200
        assert res.content.startswith(expected_prefix)

    # Envio a Bandeja de Sesion
    res_tray = client.post(
        "/api/v1/synthesis/export",
        json={
            "export_format": "md",
            "title": "Acta Reunion",
            "markdown_content": sample_md,
            "specialist": "meetings",
            "mode": "minutes",
            "save_to_tray": True,
        },
    )
    assert res_tray.status_code == 200
    tray_json = res_tray.json()
    assert tray_json["saved"] is True
    assert tray_json["asset"]["filename"].endswith(".md")
