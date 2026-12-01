"""Extractores multi-formato sin dependencias pesadas y pre-analizadores deterministas en Python.

Soporta 100% offline:
- Documentos y Libros: PDF (con OCR local automatico si es escaneado), DOCX, PPTX, EPUB, HTML, RTF, MD, TXT.
- Reuniones y Transcripciones: SRT, VTT, TXT, MD, DOCX y audio/video encadenado a faster-whisper local.
- Datos, Tablas y Codigo: CSV, TSV, XLSX (lector ZIP/XML nativo), JSON, YAML, XML (protegido contra XXE),
  LOGS y codigo fuente (con AST para Python y mapa estructural para TS/JS/Go/Rust/Java/C#/SQL).
"""
from __future__ import annotations

import ast
from collections import Counter
import csv
from dataclasses import dataclass, field
from html.parser import HTMLParser
import io
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple
import zipfile

from docx import Document as DocxDocument
from lxml import etree as lxml_etree
import pymupdf
import pytesseract
from PIL import Image
import yaml

from app.core.exceptions import BusinessRuleError
from app.utils.binaries import find_tesseract, get_effective_tessdata_dir, get_whisper_info

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

AUDIO_VIDEO_EXTS = {".mp3", ".wav", ".m4a", ".mp4", ".ogg", ".mkv", ".webm", ".flac", ".mov"}
CODE_EXT_LANG_MAP: Dict[str, str] = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript (React)",
    ".js": "JavaScript",
    ".jsx": "JavaScript (React)",
    ".java": "Java",
    ".cs": "C#",
    ".go": "Go",
    ".rs": "Rust",
    ".cpp": "C++",
    ".cc": "C++",
    ".c": "C",
    ".h": "C/C++ Header",
    ".sql": "SQL",
    ".sh": "Shell/Bash",
    ".ps1": "PowerShell",
    ".css": "CSS",
    ".scss": "SCSS",
    ".php": "PHP",
    ".rb": "Ruby",
    ".kt": "Kotlin",
    ".swift": "Swift",
}


@dataclass
class ExtractedSource:
    """Resultado normalizado y auditado de la extraccion de uno o mas archivos/textos."""

    specialist: str  # documents | meetings | data_code
    detected_kind: str  # pdf | docx | pptx | epub | transcript | audio_video | table | structured_data | log | code | text | multi
    sources: List[str] = field(default_factory=list)
    content: str = ""
    verified_digest: str = ""
    metrics: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)


def _read_text_resilient(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


class _CleanHtmlExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._heading_level = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg", "nav", "footer", "aside"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in ("h1", "h2", "h3", "h4"):
            self._heading_level = int(t[1])
            self._parts.append(f"\n\n{'#' * self._heading_level} ")
        elif t in ("p", "div", "section", "article", "tr", "br"):
            self._parts.append("\n")
        elif t == "li":
            self._parts.append("\n- ")
        elif t in ("td", "th"):
            self._parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg", "nav", "footer", "aside"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t in ("h1", "h2", "h3", "h4"):
            self._heading_level = 0
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = re.sub(r"\s+", " ", data)
        if cleaned.strip():
            self._parts.append(cleaned)

    def get_text(self) -> str:
        joined = "".join(self._parts)
        return re.sub(r"\n{3,}", "\n\n", joined).strip()


def _extract_html_text(raw_html: str) -> str:
    parser = _CleanHtmlExtractor()
    parser.feed(raw_html)
    return parser.get_text()


def _extract_rtf_text(raw_rtf: str) -> str:
    # Elimina grupos de cabecera no textuales (fonttbl, colortbl, stylesheet, info, pict)
    text = re.sub(
        r"\{\\\*?(?:fonttbl|colortbl|stylesheet|info|pict|header|footer)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}",
        " ",
        raw_rtf,
        flags=re.IGNORECASE,
    )
    # Decodifica escapes hex \'xx
    def _decode_hex(m: re.Match[str]) -> str:
        try:
            return bytes.fromhex(m.group(1)).decode("cp1252", errors="ignore")
        except Exception:
            return ""

    text = re.sub(r"\\'([0-9a-fA-F]{2})", _decode_hex, text)
    # Decodifica unicode \uN?
    def _decode_uni(m: re.Match[str]) -> str:
        code = int(m.group(1))
        if code < 0:
            code += 65536
        try:
            return chr(code)
        except ValueError:
            return ""

    text = re.sub(r"\\u(-?\d+)\??", _decode_uni, text)
    text = re.sub(r"\\par[d]?|\\line\b", "\n", text)
    text = re.sub(r"\\tab\b", "\t", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", text)
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _extract_pdf_document(path: Path) -> Tuple[str, Dict[str, Any], List[str]]:
    doc = pymupdf.open(str(path))
    warnings: List[str] = []
    pages_text: List[str] = []
    image_pages = 0
    total_pages = len(doc)
    ocr_used = False

    try:
        toc = doc.get_toc() or []
        for idx, page in enumerate(doc, start=1):
            t = (page.get_text("text") or "").strip()
            if len(t) < 25 and page.get_images(full=False):
                image_pages += 1
            if t:
                pages_text.append(f"--- Pagina {idx} ---\n{t}")

        extracted = "\n\n".join(pages_text).strip()
        avg_chars = len(extracted) / max(1, total_pages)

        # Fallback automatico a OCR local si el PDF parece escaneado
        if avg_chars < 40 and image_pages > 0:
            tess_bin = find_tesseract()
            if tess_bin:
                pytesseract.pytesseract.tesseract_cmd = tess_bin
                tessdata_dir = get_effective_tessdata_dir(tess_bin)
                cfg = f'--tessdata-dir "{tessdata_dir}"' if tessdata_dir else ""
                ocr_limit = min(total_pages, 20)
                ocr_pages: List[str] = []
                for idx in range(ocr_limit):
                    pix = doc[idx].get_pixmap(dpi=160, alpha=False)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    try:
                        txt = pytesseract.image_to_string(img, lang="spa+eng", config=cfg).strip()
                    except Exception:
                        txt = pytesseract.image_to_string(img, config=cfg).strip()
                    if txt:
                        ocr_pages.append(f"--- Pagina {idx + 1} (OCR) ---\n{txt}")
                if ocr_pages:
                    extracted = "\n\n".join(ocr_pages)
                    ocr_used = True
                    if total_pages > ocr_limit:
                        warnings.append(
                            f"PDF escaneado detectado: se aplico OCR local en las primeras {ocr_limit} de {total_pages} paginas."
                        )
                    else:
                        warnings.append("PDF escaneado detectado: texto recuperado automaticamente con OCR local.")
            else:
                warnings.append(
                    "Este PDF parece contener paginas escaneadas sin texto embebido. Activa Tesseract OCR en el Centro de Motores para leerlo."
                )

        toc_titles = [str(item[1]).strip() for item in toc[:20] if len(item) >= 2 and str(item[1]).strip()]
        metrics: Dict[str, Any] = {
            "pages": total_pages,
            "ocr_used": ocr_used,
            "toc_sections": len(toc_titles),
        }
        if toc_titles:
            metrics["outline_preview"] = toc_titles[:8]
        return extracted, metrics, warnings
    finally:
        doc.close()


def _extract_docx_document(path: Path) -> Tuple[str, Dict[str, Any], List[str]]:
    doc = DocxDocument(str(path))
    parts: List[str] = []
    headings = 0

    for p in doc.paragraphs:
        txt = (p.text or "").strip()
        if not txt:
            continue
        style_name = ((p.style.name if p.style else "") or "").lower()
        if "heading 1" in style_name or "titulo 1" in style_name or "título 1" in style_name:
            parts.append(f"# {txt}")
            headings += 1
        elif "heading 2" in style_name or "titulo 2" in style_name or "título 2" in style_name:
            parts.append(f"## {txt}")
            headings += 1
        elif "heading" in style_name or "titulo" in style_name or "título" in style_name:
            parts.append(f"### {txt}")
            headings += 1
        else:
            parts.append(txt)

    tables_count = len(doc.tables)
    for t_idx, table in enumerate(doc.tables[:15], start=1):
        rows_md: List[str] = []
        for r_idx, row in enumerate(table.rows[:40]):
            cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
            if any(cells):
                rows_md.append("| " + " | ".join(cells) + " |")
                if r_idx == 0:
                    rows_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
        if rows_md:
            parts.append(f"\n### Tabla {t_idx}\n" + "\n".join(rows_md))

    return "\n\n".join(parts).strip(), {"paragraphs": len(doc.paragraphs), "headings": headings, "tables": tables_count}, []


def _safe_xml_parser() -> lxml_etree.XMLParser:
    return lxml_etree.XMLParser(resolve_entities=False, no_network=True, recover=True)


def _extract_pptx_document(path: Path) -> Tuple[str, Dict[str, Any], List[str]]:
    slides_out: List[str] = []
    parser = _safe_xml_parser()
    slide_re = re.compile(r"^ppt/slides/slide(\d+)\.xml$", re.IGNORECASE)

    with zipfile.ZipFile(path, "r") as zf:
        slide_entries: List[Tuple[int, str]] = []
        for name in zf.namelist():
            m = slide_re.match(name)
            if m:
                slide_entries.append((int(m.group(1)), name))
        slide_entries.sort(key=lambda x: x[0])

        for num, entry_name in slide_entries:
            xml_bytes = zf.read(entry_name)
            root = lxml_etree.fromstring(xml_bytes, parser=parser)
            paragraphs: List[str] = []
            for p_node in root.xpath(".//*[local-name()='p']"):
                runs = [t.text for t in p_node.xpath(".//*[local-name()='t']") if t.text]
                line = "".join(runs).strip()
                if line:
                    paragraphs.append(line)

            # Notas del orador si existen
            notes_name = f"ppt/notesSlides/notesSlide{num}.xml"
            notes_lines: List[str] = []
            if notes_name in zf.namelist():
                try:
                    n_root = lxml_etree.fromstring(zf.read(notes_name), parser=parser)
                    for p_node in n_root.xpath(".//*[local-name()='p']"):
                        runs = [t.text for t in p_node.xpath(".//*[local-name()='t']") if t.text]
                        line = "".join(runs).strip()
                        if line and not line.isdigit():
                            notes_lines.append(line)
                except Exception:
                    pass

            if paragraphs or notes_lines:
                block = [f"## Diapositiva {num}"]
                block.extend(paragraphs)
                if notes_lines:
                    block.append("Notas del orador: " + " ".join(notes_lines))
                slides_out.append("\n".join(block))

    return "\n\n".join(slides_out).strip(), {"slides": len(slides_out)}, []


def _extract_epub_document(path: Path) -> Tuple[str, Dict[str, Any], List[str]]:
    parser = _safe_xml_parser()
    chapters: List[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        names_set = set(zf.namelist())
        opf_path: Optional[str] = None
        if "META-INF/container.xml" in names_set:
            c_root = lxml_etree.fromstring(zf.read("META-INF/container.xml"), parser=parser)
            rf = c_root.xpath(".//*[local-name()='rootfile']/@full-path")
            if rf:
                opf_path = str(rf[0])

        ordered_hrefs: List[str] = []
        if opf_path and opf_path in names_set:
            opf_dir = str(Path(opf_path).parent).replace("\\", "/")
            if opf_dir == ".":
                opf_dir = ""
            o_root = lxml_etree.fromstring(zf.read(opf_path), parser=parser)
            manifest: Dict[str, str] = {}
            for item in o_root.xpath(".//*[local-name()='manifest']/*[local-name()='item']"):
                item_id = item.get("id")
                href = item.get("href")
                if item_id and href:
                    manifest[item_id] = f"{opf_dir}/{href}".lstrip("/") if opf_dir else href
            for itemref in o_root.xpath(".//*[local-name()='spine']/*[local-name()='itemref']"):
                idref = itemref.get("idref")
                if idref and idref in manifest:
                    ordered_hrefs.append(manifest[idref])

        if not ordered_hrefs:
            ordered_hrefs = sorted(
                n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))
            )

        for idx, href in enumerate(ordered_hrefs, start=1):
            if href not in names_set:
                continue
            raw = zf.read(href).decode("utf-8", errors="replace")
            clean = _extract_html_text(raw)
            if len(clean) > 30:
                chapters.append(f"--- Capitulo {idx} ---\n{clean}")

    return "\n\n".join(chapters).strip(), {"chapters": len(chapters)}, []


# ============================================================================
# REUNIONES, TRANSCRIPCIONES Y AUDIO/VIDEO
# ============================================================================

def _parse_subtitle_transcript(raw_text: str) -> Tuple[str, Dict[str, Any]]:
    lines = raw_text.replace("\r\n", "\n").splitlines()
    time_re = re.compile(r"(\d{1,2}:)?(\d{2}:\d{2})[.,]\d{3}\s*-->\s*(\d{1,2}:)?(\d{2}:\d{2})[.,]\d{3}")
    tag_re = re.compile(r"<[^>]+>")
    speaker_re = re.compile(r"^([A-Za-zÁÉÍÓÚÑáéíóúñ][A-Za-zÁÉÍÓÚÑáéíóúñ0-9 ._-]{1,28}):\s+")

    segments: List[str] = []
    speakers: Counter[str] = Counter()
    current_ts: Optional[str] = None
    last_end_ts: Optional[str] = None
    last_clean = ""

    for line in lines:
        s = line.strip()
        if not s or s.upper() == "WEBVTT" or s.startswith("NOTE") or s.isdigit():
            continue
        m_ts = time_re.search(s)
        if m_ts:
            hrs = m_ts.group(1) or ""
            current_ts = f"{hrs}{m_ts.group(2)}"
            end_hrs = m_ts.group(3) or ""
            last_end_ts = f"{end_hrs}{m_ts.group(4)}"
            continue

        clean = re.sub(r"\s+", " ", tag_re.sub("", s)).strip()
        if not clean or clean == last_clean:
            continue
        last_clean = clean

        m_spk = speaker_re.match(clean)
        if m_spk:
            speakers[m_spk.group(1).strip()] += 1

        if current_ts:
            segments.append(f"[{current_ts}] {clean}")
            current_ts = None
        else:
            segments.append(clean)

    metrics = {
        "segments": len(segments),
        "duration_label": last_end_ts or "N/D",
        "speakers_detected": list(speakers.keys())[:10],
    }
    return "\n".join(segments).strip(), metrics


def _transcribe_audio_with_whisper(path: Path, language: str = "es") -> Tuple[str, Dict[str, Any], List[str]]:
    whisper_info = get_whisper_info()
    if not whisper_info.get("available"):
        raise BusinessRuleError(
            "Para analizar audio o video directo necesitas activar el motor Whisper CPU en el Centro de Motores (1 clic), "
            "o subir una transcripcion .SRT / .VTT / .TXT."
        )

    lang_arg = "" if language == "auto" else language
    segments_out: List[Tuple[float, float, str]] = []

    # 1. Intento en proceso actual si faster_whisper esta importable
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        kwargs: Dict[str, Any] = {}
        if lang_arg:
            kwargs["language"] = lang_arg
        segs, info = model.transcribe(str(path), **kwargs)
        for seg in segs:
            txt = (seg.text or "").strip()
            if txt:
                segments_out.append((float(seg.start), float(seg.end), txt))
    except ImportError:
        # 2. Ejecutar en el entorno aislado ai-venv
        py_bin = whisper_info.get("binary_path")
        if not py_bin or not os.path.isfile(py_bin):
            raise BusinessRuleError("El entorno aislado de Whisper no respondio correctamente.")
        script = (
            "import json, sys; from faster_whisper import WhisperModel; "
            "m = WhisperModel('tiny', device='cpu', compute_type='int8'); "
            "kw = {'language': sys.argv[2]} if len(sys.argv) > 2 and sys.argv[2] else {}; "
            "segs, _ = m.transcribe(sys.argv[1], **kw); "
            "print(json.dumps([[float(s.start), float(s.end), s.text.strip()] for s in segs if s.text.strip()], ensure_ascii=False))"
        )
        proc = subprocess.run(
            [py_bin, "-c", script, str(path), lang_arg],
            capture_output=True,
            text=True,
            timeout=600,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise BusinessRuleError(f"Error ejecutando Whisper local: {(proc.stderr or '')[:240]}")
        raw_lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("[")]
        if raw_lines:
            parsed = json.loads(raw_lines[-1])
            for st, en, txt in parsed:
                segments_out.append((float(st), float(en), str(txt)))

    if not segments_out:
        raise BusinessRuleError("Whisper no detecto voz inteligible en el archivo multimedia.")

    def _fmt_mmss(sec: float) -> str:
        m = int(sec // 60)
        s = int(sec % 60)
        return f"{m:02d}:{s:02d}"

    formatted = [f"[{_fmt_mmss(st)}] {txt}" for st, _, txt in segments_out]
    last_end = segments_out[-1][1]
    return (
        "\n".join(formatted),
        {
            "transcribed_with": "faster-whisper (CPU int8)",
            "segments": len(segments_out),
            "duration_label": _fmt_mmss(last_end),
        },
        ["Audio transcrito localmente con Whisper CPU antes de generar la sintesis."],
    )


# ============================================================================
# DATOS, TABLAS (CSV/XLSX), JSON/YAML/XML, LOGS Y CODIGO FUENTE
# ============================================================================

def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _read_xlsx_tables(path: Path, max_rows: int = 15000) -> Dict[str, List[List[str]]]:
    """Lector nativo de .xlsx (ZIP + XML via lxml) sin openpyxl."""
    parser = _safe_xml_parser()
    sheets: Dict[str, List[List[str]]] = {}

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())

        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = lxml_etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=parser)
            for si in ss_root.xpath(".//*[local-name()='si']"):
                parts = [t.text for t in si.xpath(".//*[local-name()='t']") if t.text]
                shared_strings.append("".join(parts))

        sheet_titles: List[str] = []
        if "xl/workbook.xml" in names:
            wb_root = lxml_etree.fromstring(zf.read("xl/workbook.xml"), parser=parser)
            for sh in wb_root.xpath(".//*[local-name()='sheet']"):
                sheet_titles.append(sh.get("name") or f"Hoja {len(sheet_titles) + 1}")

        sheet_files = sorted(
            [n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )

        cell_ref_re = re.compile(r"^([A-Z]+)(\d+)$", re.IGNORECASE)
        for idx, sf in enumerate(sheet_files[:6]):
            title = sheet_titles[idx] if idx < len(sheet_titles) else f"Hoja {idx + 1}"
            root = lxml_etree.fromstring(zf.read(sf), parser=parser)
            rows_out: List[List[str]] = []

            for r_node in root.xpath(".//*[local-name()='sheetData']/*[local-name()='row']"):
                if len(rows_out) >= max_rows:
                    break
                row_cells: Dict[int, str] = {}
                max_col = -1
                seq_col = 0
                for c_node in r_node.xpath("./*[local-name()='c']"):
                    ref = c_node.get("r") or ""
                    m_ref = cell_ref_re.match(ref)
                    col_idx = _col_letters_to_index(m_ref.group(1)) if m_ref else seq_col
                    seq_col = col_idx + 1
                    cell_type = c_node.get("t") or ""

                    val = ""
                    if cell_type == "s":
                        v_nodes = c_node.xpath("./*[local-name()='v']")
                        if v_nodes and v_nodes[0].text is not None:
                            try:
                                val = shared_strings[int(v_nodes[0].text)]
                            except (ValueError, IndexError):
                                val = ""
                    elif cell_type == "inlineStr":
                        val = "".join(t.text for t in c_node.xpath(".//*[local-name()='t']") if t.text)
                    else:
                        v_nodes = c_node.xpath("./*[local-name()='v']")
                        if v_nodes and v_nodes[0].text is not None:
                            val = v_nodes[0].text

                    row_cells[col_idx] = val.strip()
                    if col_idx > max_col:
                        max_col = col_idx

                if max_col >= 0:
                    row_list = [row_cells.get(ci, "") for ci in range(max_col + 1)]
                    if any(cell != "" for cell in row_list):
                        rows_out.append(row_list)

            if rows_out:
                sheets[title] = rows_out

    return sheets


def _parse_float_safe(raw: str) -> Optional[float]:
    s = raw.strip()
    if not s:
        return None
    cleaned = re.sub(r"^[\$€£¥S/.\s]+", "", s)
    cleaned = cleaned.replace("%", "").strip()
    if re.match(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$", cleaned):
        cleaned = cleaned.replace(",", "")
    elif re.match(r"^-?\d+,\d+$", cleaned) and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        val = float(cleaned)
        if math.isfinite(val):
            return val
    except ValueError:
        return None
    return None


def _analyze_tabular_rows(
    sheet_name: str,
    rows: List[List[str]],
) -> Tuple[str, Dict[str, Any]]:
    if not rows:
        return f"Hoja '{sheet_name}' vacia.", {"rows": 0, "columns": 0}

    headers = [h.strip() or f"col_{i + 1}" for i, h in enumerate(rows[0])]
    data_rows = rows[1:]
    n_rows = len(data_rows)
    n_cols = len(headers)

    # Normalizar ancho de filas
    norm_rows = [
        (r[:n_cols] + [""] * max(0, n_cols - len(r))) for r in data_rows
    ]
    duplicate_rows = n_rows - len({tuple(r) for r in norm_rows})

    col_profiles: List[Dict[str, Any]] = []
    digest_lines: List[str] = [
        f"### Hoja / Tabla: `{sheet_name}`",
        f"- Filas de datos: **{n_rows:,}** | Columnas: **{n_cols}** | Filas duplicadas exactas: **{duplicate_rows:,}**",
        "",
        "| Columna | Tipo | Nulos (%) | Unicos | Estadisticas verificadas |",
        "| :--- | :--- | :---: | :---: | :--- |",
    ]

    for c_idx, col_name in enumerate(headers[:40]):
        values = [r[c_idx].strip() for r in norm_rows]
        non_empty = [v for v in values if v != ""]
        null_count = n_rows - len(non_empty)
        null_pct = round((null_count / max(1, n_rows)) * 100.0, 1)
        unique_count = len(set(non_empty))

        nums = [x for x in (_parse_float_safe(v) for v in non_empty) if x is not None]
        is_numeric = len(non_empty) > 0 and (len(nums) / len(non_empty)) >= 0.8

        if is_numeric and nums:
            col_type = "numerico"
            mn = min(nums)
            mx = max(nums)
            avg = statistics.fmean(nums)
            med = statistics.median(nums)
            total = sum(nums)
            outliers = 0
            if len(nums) >= 8:
                s_nums = sorted(nums)
                q1 = s_nums[len(s_nums) // 4]
                q3 = s_nums[(3 * len(s_nums)) // 4]
                iqr = q3 - q1
                if iqr > 0:
                    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
                    outliers = sum(1 for x in nums if x < lo or x > hi)
            stat_str = (
                f"min={mn:,.2f}, max={mx:,.2f}, media={avg:,.2f}, mediana={med:,.2f}, suma={total:,.2f}"
                + (f", atipicos(IQR)={outliers}" if outliers else "")
            )
            col_profiles.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "null_pct": null_pct,
                    "unique": unique_count,
                    "min": round(mn, 4),
                    "max": round(mx, 4),
                    "mean": round(avg, 4),
                    "median": round(med, 4),
                    "sum": round(total, 4),
                    "outliers": outliers,
                }
            )
        else:
            col_type = "texto/categoria"
            top_vals = Counter(non_empty).most_common(4)
            stat_str = ", ".join(f"{k[:24]} ({v})" for k, v in top_vals) or "sin datos"
            col_profiles.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "null_pct": null_pct,
                    "unique": unique_count,
                    "top_values": [{"value": k[:40], "count": v} for k, v in top_vals],
                }
            )

        digest_lines.append(
            f"| {col_name[:30]} | {col_type} | {null_pct}% | {unique_count:,} | {stat_str} |"
        )

    # Muestra estratificada para contexto del LLM
    sample_indices: List[int] = list(range(min(6, n_rows)))
    if n_rows > 10:
        sample_indices.extend([n_rows // 2, n_rows - 2, n_rows - 1])
    sample_indices = sorted(set(i for i in sample_indices if 0 <= i < n_rows))

    sample_lines = ["", "#### Muestra de filas representativas", "| " + " | ".join(headers[:12]) + " |", "| " + " | ".join(["---"] * min(12, n_cols)) + " |"]
    for ri in sample_indices:
        row_preview = [norm_rows[ri][ci][:36].replace("|", "/") for ci in range(min(12, n_cols))]
        sample_lines.append("| " + " | ".join(row_preview) + " |")

    full_digest = "\n".join(digest_lines + sample_lines)
    metrics = {
        "rows": n_rows,
        "columns": n_cols,
        "duplicate_rows": duplicate_rows,
        "column_profiles": col_profiles[:15],
    }
    return full_digest, metrics


def _analyze_structured_data(raw_text: str, ext: str) -> Tuple[str, str, Dict[str, Any]]:
    data: Any = None
    fmt = ext.lstrip(".").upper()
    if ext == ".json":
        data = json.loads(raw_text)
    elif ext in (".yaml", ".yml"):
        data = yaml.safe_load(raw_text)
    elif ext == ".xml":
        root = lxml_etree.fromstring(raw_text.encode("utf-8"), parser=_safe_xml_parser())
        child_tags = Counter(etree_tag.split("}")[-1] for etree_tag in [c.tag for c in root if isinstance(c.tag, str)])
        digest = (
            f"### Estructura XML Verificada\n"
            f"- Elemento raiz: `{root.tag.split('}')[-1]}`\n"
            f"- Hijos directos: `{len(root)}`\n"
            f"- Distribucion de etiquetas hijas: "
            + ", ".join(f"`{k}` ({v})" for k, v in child_tags.most_common(12))
        )
        return raw_text[:18000], digest, {"format": "XML", "root_tag": root.tag.split("}")[-1], "direct_children": len(root)}

    schema_counter: Counter[str] = Counter()
    max_depth = 0
    total_nodes = 0

    def _walk(node: Any, path_prefix: str = "$", depth: int = 0) -> None:
        nonlocal max_depth, total_nodes
        total_nodes += 1
        if depth > max_depth:
            max_depth = depth
        if total_nodes > 4000 or depth > 8:
            return
        if isinstance(node, dict):
            for k, v in list(node.items())[:40]:
                tname = type(v).__name__
                schema_counter[f"{path_prefix}.{k} ({tname})"] += 1
                _walk(v, f"{path_prefix}.{k}", depth + 1)
        elif isinstance(node, list):
            schema_counter[f"{path_prefix}[] (len={len(node)})"] += 1
            for item in node[:15]:
                _walk(item, f"{path_prefix}[]", depth + 1)

    _walk(data)
    root_type = type(data).__name__
    root_len = len(data) if isinstance(data, (list, dict)) else 1

    digest_lines = [
        f"### Esquema {fmt} Verificado",
        f"- Tipo raiz: `{root_type}` | Elementos en raiz: `{root_len:,}` | Profundidad maxima: `{max_depth}`",
        "- Campos y tipos principales:",
    ]
    for field_sig, cnt in schema_counter.most_common(25):
        digest_lines.append(f"  - `{field_sig}` (apariciones muestreadas: {cnt})")

    pretty = json.dumps(data, indent=2, ensure_ascii=False)[:18000] if ext == ".json" else raw_text[:18000]
    metrics = {"format": fmt, "root_type": root_type, "root_items": root_len, "max_depth": max_depth}
    return pretty, "\n".join(digest_lines), metrics


def _looks_like_log(text: str) -> bool:
    sample = text.splitlines()[:40]
    hits = 0
    pat = re.compile(r"\b(ERROR|WARN|WARNING|INFO|DEBUG|FATAL|CRITICAL|Traceback|Exception)\b|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
    for ln in sample:
        if pat.search(ln):
            hits += 1
    return hits >= max(3, len(sample) // 4)


def _analyze_log_text(raw_text: str) -> Tuple[str, str, Dict[str, Any]]:
    lines = raw_text.splitlines()
    sev_counts: Counter[str] = Counter()
    http_counts: Counter[str] = Counter()
    error_sigs: Counter[str] = Counter()
    error_samples: Dict[str, str] = {}
    timestamps: List[str] = []

    ts_re = re.compile(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})")
    sev_re = re.compile(r"\b(FATAL|CRITICAL|ERROR|ERR|WARN|WARNING|INFO|DEBUG)\b", re.IGNORECASE)
    http_re = re.compile(r"\b([45]\d{2})\b")
    norm_re = re.compile(r"\b[0-9a-f]{8,}\b|\b\d{1,3}(?:\.\d{1,3}){3}\b|\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?\b|\b\d+\b")

    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        m_ts = ts_re.search(s)
        if m_ts:
            timestamps.append(m_ts.group(1))
        m_sev = sev_re.search(s)
        sev = m_sev.group(1).upper() if m_sev else "OTHER"
        if sev == "WARNING":
            sev = "WARN"
        if sev == "ERR":
            sev = "ERROR"
        sev_counts[sev] += 1

        for code in http_re.findall(s):
            if code in ("400", "401", "403", "404", "408", "422", "429", "500", "502", "503", "504"):
                http_counts[code] += 1

        if sev in ("FATAL", "CRITICAL", "ERROR", "WARN") or "exception" in s.lower() or "traceback" in s.lower():
            sig = norm_re.sub("<N>", s)[:140]
            error_sigs[sig] += 1
            if sig not in error_samples:
                error_samples[sig] = s[:260]

    time_range = f"{timestamps[0]} -> {timestamps[-1]}" if len(timestamps) >= 2 else (timestamps[0] if timestamps else "N/D")
    digest_lines = [
        "### Auditoria Determinista de Logs",
        f"- Total de lineas: **{len(lines):,}** | Ventana temporal: `{time_range}`",
        f"- Severidades: FATAL/CRITICAL=`{sev_counts['FATAL'] + sev_counts['CRITICAL']}`, ERROR=`{sev_counts['ERROR']}`, WARN=`{sev_counts['WARN']}`, INFO=`{sev_counts['INFO']}`",
    ]
    if http_counts:
        digest_lines.append(
            "- Codigos HTTP de error: " + ", ".join(f"`{k}` ({v})" for k, v in http_counts.most_common(8))
        )
    digest_lines.append("")
    digest_lines.append("#### Patrones de Error / Alerta Mas Frecuentes")
    if error_sigs:
        for sig, cnt in error_sigs.most_common(12):
            digest_lines.append(f"- **[{cnt}x]** `{error_samples.get(sig, sig)}`")
    else:
        digest_lines.append("- No se detectaron lineas de nivel ERROR/WARN explicitas.")

    excerpt_lines = [error_samples[sig] for sig, _ in error_sigs.most_common(25)]
    if len(excerpt_lines) < 20:
        excerpt_lines.extend(lines[:40])
    content_excerpt = "\n".join(excerpt_lines)[:18000]

    metrics = {
        "total_lines": len(lines),
        "time_range": time_range,
        "errors": sev_counts["ERROR"] + sev_counts["FATAL"] + sev_counts["CRITICAL"],
        "warnings": sev_counts["WARN"],
        "unique_error_patterns": len(error_sigs),
    }
    return content_excerpt, "\n".join(digest_lines), metrics


def _analyze_source_code(raw_text: str, ext: str, filename: str) -> Tuple[str, str, Dict[str, Any]]:
    lang = CODE_EXT_LANG_MAP.get(ext, "Codigo fuente")
    lines = raw_text.splitlines()
    blank_lines = sum(1 for ln in lines if not ln.strip())
    imports: List[str] = []
    classes: List[str] = []
    functions: List[str] = []

    if ext == ".py":
        try:
            tree = ast.parse(raw_text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.append(node.module)
                elif isinstance(node, ast.ClassDef):
                    classes.append(f"{node.name} (L{node.lineno})")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.append(f"{node.name} (L{node.lineno})")
        except SyntaxError:
            pass
    else:
        for i, ln in enumerate(lines, start=1):
            s = ln.strip()
            if re.match(r"^(import\s+|from\s+.+import\s+|using\s+|#include\s+|require\()", s):
                imports.append(s[:80])
            m_cls = re.search(r"\b(?:class|interface|struct|type)\s+([A-Za-z_][A-Za-z0-9_]*)", s)
            if m_cls:
                classes.append(f"{m_cls.group(1)} (L{i})")
            m_fn = re.search(
                r"\b(?:export\s+)?(?:async\s+)?(?:function|def|fn|func|CREATE\s+(?:OR\s+REPLACE\s+)?(?:FUNCTION|PROCEDURE|TABLE))\s+([A-Za-z_][A-Za-z0-9_.]*)",
                s,
                re.IGNORECASE,
            )
            if m_fn:
                functions.append(f"{m_fn.group(1)} (L{i})")

    unique_imports = sorted(set(imports))[:25]
    digest_lines = [
        f"### Mapa Estructural de Codigo: `{filename}` ({lang})",
        f"- Lineas totales: **{len(lines):,}** | Lineas con codigo/comentarios: **{len(lines) - blank_lines:,}**",
        f"- Clases / Tipos detectados ({len(classes)}): {', '.join(f'`{c}`' for c in classes[:18]) or 'Ninguna'}",
        f"- Funciones / Metodos detectados ({len(functions)}): {', '.join(f'`{f}`' for f in functions[:24]) or 'Ninguna'}",
        f"- Dependencias / Imports ({len(unique_imports)}): {', '.join(f'`{im}`' for im in unique_imports[:15]) or 'Ninguno'}",
    ]
    metrics = {
        "language": lang,
        "total_lines": len(lines),
        "classes_count": len(classes),
        "functions_count": len(functions),
        "imports_count": len(unique_imports),
    }
    return raw_text, "\n".join(digest_lines), metrics


# ============================================================================
# PUNTO DE ENTRADA UNIFICADO PARA LOS 3 ESPECIALISTAS
# ============================================================================

def extract_for_specialist(
    specialist: str,
    file_entries: List[Tuple[str, str]],  # [(temp_path, original_filename)]
    pasted_text: str = "",
    language_hint: str = "auto",
    on_stage: Optional[Callable[[str, str], None]] = None,
) -> ExtractedSource:
    """Extrae y pre-analiza 1 o mas archivos (o texto pegado) segun el especialista activo."""
    clean_pasted = (pasted_text or "").strip()
    if not file_entries and not clean_pasted:
        raise BusinessRuleError("Sube al menos un archivo o pega texto para analizar.")

    sources_names: List[str] = []
    content_blocks: List[str] = []
    digest_blocks: List[str] = []
    all_warnings: List[str] = []
    merged_metrics: Dict[str, Any] = {}
    detected_kinds: List[str] = []

    if clean_pasted:
        sources_names.append("Texto pegado")
        if specialist == "meetings":
            if "-->" in clean_pasted:
                parsed_txt, m = _parse_subtitle_transcript(clean_pasted)
                content_blocks.append(parsed_txt)
                merged_metrics.update(m)
                detected_kinds.append("transcript")
            else:
                content_blocks.append(clean_pasted)
                detected_kinds.append("meeting_notes")
        elif specialist == "data_code":
            if clean_pasted.startswith("{") or clean_pasted.startswith("["):
                try:
                    pretty, dig, m = _analyze_structured_data(clean_pasted, ".json")
                    content_blocks.append(pretty)
                    digest_blocks.append(dig)
                    merged_metrics.update(m)
                    detected_kinds.append("structured_data")
                except Exception:
                    content_blocks.append(clean_pasted)
                    detected_kinds.append("code")
            elif _looks_like_log(clean_pasted):
                excerpt, dig, m = _analyze_log_text(clean_pasted)
                content_blocks.append(excerpt)
                digest_blocks.append(dig)
                merged_metrics.update(m)
                detected_kinds.append("log")
            else:
                src_txt, dig, m = _analyze_source_code(clean_pasted, ".txt", "fragmento_pegado")
                content_blocks.append(src_txt)
                digest_blocks.append(dig)
                merged_metrics.update(m)
                detected_kinds.append("code")
        else:
            content_blocks.append(clean_pasted)
            detected_kinds.append("text")

    for idx, (temp_path, orig_name) in enumerate(file_entries, start=1):
        p = Path(temp_path)
        ext = Path(orig_name).suffix.lower() or p.suffix.lower()
        sources_names.append(orig_name)
        header_tag = f"=== [Fuente {idx}: {orig_name}] ===\n" if (len(file_entries) > 1 or clean_pasted) else ""

        if specialist == "meetings" and ext in AUDIO_VIDEO_EXTS:
            if on_stage:
                on_stage("transcribing", f"Transcribiendo {orig_name} localmente con Whisper CPU...")
            txt, m, warns = _transcribe_audio_with_whisper(p, language=language_hint)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            all_warnings.extend(warns)
            detected_kinds.append("audio_video")
            continue

        if ext in (".srt", ".vtt"):
            raw = _read_text_resilient(p)
            txt, m = _parse_subtitle_transcript(raw)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            detected_kinds.append("transcript")
            continue

        if ext == ".pdf":
            txt, m, warns = _extract_pdf_document(p)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            all_warnings.extend(warns)
            detected_kinds.append("pdf")
            continue

        if ext == ".docx":
            txt, m, warns = _extract_docx_document(p)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            all_warnings.extend(warns)
            detected_kinds.append("docx")
            continue

        if ext == ".pptx":
            txt, m, warns = _extract_pptx_document(p)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            all_warnings.extend(warns)
            detected_kinds.append("pptx")
            continue

        if ext == ".epub":
            txt, m, warns = _extract_epub_document(p)
            content_blocks.append(header_tag + txt)
            merged_metrics.update(m)
            all_warnings.extend(warns)
            detected_kinds.append("epub")
            continue

        if ext == ".xlsx":
            sheets = _read_xlsx_tables(p)
            if not sheets:
                raise BusinessRuleError(f"El archivo Excel '{orig_name}' no contiene celdas legibles.")
            sheet_digests: List[str] = []
            total_rows = 0
            for sname, srows in sheets.items():
                dig, m = _analyze_tabular_rows(sname, srows)
                sheet_digests.append(dig)
                total_rows += int(m.get("rows") or 0)
                if "columns" not in merged_metrics:
                    merged_metrics.update(m)
            merged_metrics["sheets"] = len(sheets)
            merged_metrics["total_rows"] = total_rows
            joined_dig = "\n\n".join(sheet_digests)
            digest_blocks.append(joined_dig)
            content_blocks.append(header_tag + joined_dig)
            detected_kinds.append("table")
            continue

        if ext in (".csv", ".tsv"):
            raw = _read_text_resilient(p)
            delimiter = "\t" if ext == ".tsv" else ","
            if ext == ".csv":
                try:
                    dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
                    delimiter = dialect.delimiter
                except csv.Error:
                    delimiter = ";" if raw[:1024].count(";") > raw[:1024].count(",") else ","
            reader = csv.reader(io.StringIO(raw), delimiter=delimiter)
            rows = [r for i, r in enumerate(reader) if i < 15000 and any(c.strip() for c in r)]
            dig, m = _analyze_tabular_rows(orig_name, rows)
            digest_blocks.append(dig)
            content_blocks.append(header_tag + dig)
            merged_metrics.update(m)
            detected_kinds.append("table")
            continue

        if ext in (".json", ".yaml", ".yml", ".xml"):
            raw = _read_text_resilient(p)
            try:
                pretty, dig, m = _analyze_structured_data(raw, ext)
                digest_blocks.append(dig)
                content_blocks.append(header_tag + dig + "\n\n### Muestra de Contenido\n```\n" + pretty[:10000] + "\n```")
                merged_metrics.update(m)
                detected_kinds.append("structured_data")
            except Exception as exc:
                all_warnings.append(f"No se pudo parsear estrictamente {orig_name} ({exc}); analizando como texto.")
                content_blocks.append(header_tag + raw)
                detected_kinds.append("text")
            continue

        if ext == ".log":
            raw = _read_text_resilient(p)
            excerpt, dig, m = _analyze_log_text(raw)
            digest_blocks.append(dig)
            content_blocks.append(header_tag + dig + "\n\n### Fragmentos de Log Relevantes\n```\n" + excerpt + "\n```")
            merged_metrics.update(m)
            detected_kinds.append("log")
            continue

        if ext in CODE_EXT_LANG_MAP:
            raw = _read_text_resilient(p)
            src_txt, dig, m = _analyze_source_code(raw, ext, orig_name)
            digest_blocks.append(dig)
            content_blocks.append(header_tag + dig + "\n\n### Codigo Fuente\n```" + ext.lstrip(".") + "\n" + src_txt + "\n```")
            merged_metrics.update(m)
            detected_kinds.append("code")
            continue

        if ext in (".html", ".htm"):
            raw = _read_text_resilient(p)
            clean = _extract_html_text(raw)
            content_blocks.append(header_tag + clean)
            detected_kinds.append("html")
            continue

        if ext == ".rtf":
            raw = _read_text_resilient(p)
            clean = _extract_rtf_text(raw)
            content_blocks.append(header_tag + clean)
            detected_kinds.append("rtf")
            continue

        # Texto plano / Markdown / generico
        raw = _read_text_resilient(p)
        if specialist == "data_code" and _looks_like_log(raw):
            excerpt, dig, m = _analyze_log_text(raw)
            digest_blocks.append(dig)
            content_blocks.append(header_tag + dig + "\n\n### Fragmentos de Log Relevantes\n```\n" + excerpt + "\n```")
            merged_metrics.update(m)
            detected_kinds.append("log")
        else:
            content_blocks.append(header_tag + raw.strip())
            detected_kinds.append("text")

    combined_content = "\n\n".join(b for b in content_blocks if b.strip()).strip()
    if not combined_content:
        raise BusinessRuleError(
            "No se encontro texto extraible en los archivos proporcionados. "
            + (all_warnings[0] if all_warnings else "Verifica que el documento no este vacio o protegido.")
        )

    words_count = len(re.findall(r"\S+", combined_content))
    merged_metrics["sources_count"] = len(sources_names)
    merged_metrics["sources"] = sources_names
    merged_metrics["characters"] = len(combined_content)
    merged_metrics["words"] = words_count
    merged_metrics["estimated_tokens"] = _estimate_tokens(combined_content)

    final_kind = "multi" if len(set(detected_kinds)) > 1 else (detected_kinds[0] if detected_kinds else "text")
    return ExtractedSource(
        specialist=specialist,
        detected_kind=final_kind,
        sources=sources_names,
        content=combined_content,
        verified_digest="\n\n".join(digest_blocks).strip(),
        metrics=merged_metrics,
        warnings=all_warnings,
    )
