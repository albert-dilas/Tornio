"""Orquestador de Sintesis IA Local [LOCAL-FIRST] con Map-Reduce, Streaming SSE y Exportacion Editorial.

Soporta 3 especialistas dedicados:
- documents  (/ai-doc-summary):   Documentos, informes, articulos y libros.
- meetings   (/ai-meeting-notes): Reuniones, actas, clases, entrevistas y transcripciones.
- data_code  (/ai-data-analyzer): Datos tabulares (CSV/XLSX), JSON/YAML/XML, logs y codigo fuente.
"""
from __future__ import annotations

from datetime import datetime, timezone
import html as html_stdlib
import json
from pathlib import Path
import re
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.exceptions import BusinessRuleError
from app.services.content_extractors import ExtractedSource, extract_for_specialist
from app.services.llm_runtime import llm_runtime_manager
from app.services.url_to_pdf import render_html_story_to_pdf

VALID_SPECIALISTS = ("documents", "meetings", "data_code")
VALID_DEPTHS = ("brief", "balanced", "deep")
VALID_LANGUAGES = ("auto", "es", "en")

DEPTH_SPECS: Dict[str, Dict[str, Any]] = {
    "brief": {
        "max_tokens": 550,
        "map_max_tokens": 300,
        "instruction": "Mantente conciso y directo (aprox. 200-350 palabras). Prioriza lo critico y elimina relleno.",
    },
    "balanced": {
        "max_tokens": 1100,
        "map_max_tokens": 450,
        "instruction": "Ofrece una sintesis equilibrada y bien estructurada (aprox. 450-750 palabras) con contexto util.",
    },
    "deep": {
        "max_tokens": 1900,
        "map_max_tokens": 650,
        "instruction": "Ofrece un analisis profundo y exhaustivo por secciones, conservando matices, cifras y detalles clave.",
    },
}

SPECIALIST_MODES: Dict[str, Dict[str, Dict[str, str]]] = {
    "documents": {
        "executive": {
            "label_es": "Resumen Ejecutivo",
            "label_en": "Executive Brief",
            "prompt": (
                "Genera un Resumen Ejecutivo de alto valor practico en Markdown con esta estructura:\n"
                "## Idea Central\n(2-3 oraciones directas sobre de que trata y por que importa)\n"
                "## Puntos Clave\n(5-8 hallazgos concretos y accionables)\n"
                "## Datos, Fechas o Cifras Relevantes\n(solo si aparecen en el texto; si no hay, omite la seccion)\n"
                "## Conclusiones y Recomendaciones\n(que decidir o hacer a partir de este documento)."
            ),
        },
        "study_guide": {
            "label_es": "Guia de Estudio y Repaso",
            "label_en": "Study & Review Guide",
            "prompt": (
                "Transforma el material en una Guia de Estudio estructurada en Markdown:\n"
                "## Conceptos Fundamentales\n(explicados con claridad)\n"
                "## Glosario de Terminos Clave\n(definiciones precisas basadas en el texto)\n"
                "## Relaciones e Ideas Clave\n(como se conectan los temas)\n"
                "## Preguntas de Autoevaluacion\n(5 preguntas de comprension con respuesta breve verificable)."
            ),
        },
        "outline": {
            "label_es": "Esquema Estructurado",
            "label_en": "Structured Outline",
            "prompt": (
                "Construye un Esquema Jerarquico detallado en Markdown siguiendo el orden logico o capitulos del documento:\n"
                "Usa encabezados ## y ### con vinetas concretas por cada seccion, resumiendo que aporta cada bloque sin perder la estructura original."
            ),
        },
        "legal_review": {
            "label_es": "Revision Contractual y Riesgos",
            "label_en": "Contract & Risk Review",
            "prompt": (
                "Analiza el documento con rigor practico (aclarando que es una sintesis informativa, no asesoria legal formal) en Markdown:\n"
                "## Objeto y Partes Involucradas\n"
                "## Obligaciones Principales\n"
                "## Plazos, Montos y Condiciones Clave\n"
                "## Riesgos, Penalidades o Clausulas Criticas\n"
                "## Puntos a Verificar Antes de Firmar o Aprobar."
            ),
        },
        "plain_language": {
            "label_es": "Explicacion Sencilla",
            "label_en": "Plain Language",
            "prompt": (
                "Traduce el documento a espanol o idioma solicitado completamente claro, cotidiano y libre de jerga tecnica:\n"
                "## De Que Trata en Palabras Simples\n"
                "## Como Funciona o Que Dice Realmente\n"
                "## Que Significa en la Practica\n(usa ejemplos concretos derivados del contenido)."
            ),
        },
        "custom": {
            "label_es": "Enfoque Personalizado",
            "label_en": "Custom Focus",
            "prompt": (
                "Responde y sintetiza el contenido siguiendo estrictamente el enfoque solicitado por el usuario, "
                "organizando la respuesta en Markdown claro con encabezados y evidencia directa del documento."
            ),
        },
    },
    "meetings": {
        "minutes": {
            "label_es": "Acta de Reunion",
            "label_en": "Meeting Minutes",
            "prompt": (
                "Redacta un Acta de Reunion limpia y profesional en Markdown:\n"
                "## Resumen de la Sesion\n"
                "## Participantes y Temas Tratados\n"
                "## Decisiones Aprobadas\n"
                "## Acuerdos y Proximos Pasos\n"
                "## Temas Pendientes o Bloqueos."
            ),
        },
        "action_items": {
            "label_es": "Tareas y Responsables",
            "label_en": "Action Items & Owners",
            "prompt": (
                "Extrae todos los compromisos, entregables y tareas mencionadas en Markdown:\n"
                "## Tabla de Acciones\n"
                "| Accion / Entregable | Responsable | Plazo / Fecha | Prioridad / Contexto |\n"
                "| :--- | :--- | :--- | :--- |\n"
                "(Si un responsable o fecha no se menciono, indica 'Por definir' sin inventarlo.)\n"
                "## Dependencias y Bloqueos Detectados."
            ),
        },
        "lecture_podcast": {
            "label_es": "Apuntes de Clase o Podcast",
            "label_en": "Lecture / Podcast Notes",
            "prompt": (
                "Convierte la transcripcion en apuntes de alto valor en Markdown:\n"
                "## Tesis Principal\n"
                "## Desarrollo por Bloques Tematicos\n(conserva marcas de tiempo [MM:SS] si existen en la transcripcion)\n"
                "## Ideas Memorables y Ejemplos Clave\n"
                "## Recursos, Libros o Referencias Mencionadas."
            ),
        },
        "interview_client": {
            "label_es": "Analisis de Entrevista o Cliente",
            "label_en": "Interview / Client Synthesis",
            "prompt": (
                "Sintetiza la conversacion desde una perspectiva operativa en Markdown:\n"
                "## Perfil y Contexto\n"
                "## Necesidades y Problemas Expresados\n"
                "## Requisitos, Expectativas y Objeciones\n"
                "## Oportunidades y Siguientes Pasos Recomendados."
            ),
        },
        "custom": {
            "label_es": "Enfoque Personalizado",
            "label_en": "Custom Focus",
            "prompt": (
                "Analiza la transcripcion o notas siguiendo estrictamente la instruccion personalizada del usuario, "
                "citando marcas temporales o participantes solo cuando aparezcan en la fuente."
            ),
        },
    },
    "data_code": {
        "data_insights": {
            "label_es": "Hallazgos y Tendencias",
            "label_en": "Data Insights & Trends",
            "prompt": (
                "Redacta un Informe de Hallazgos basado EXCLUSIVAMENTE en las estadisticas verificadas en Python y la muestra entregada:\n"
                "## Resumen Ejecutivo de los Datos\n"
                "## Metricas y Tendencias Principales\n(cita cifras exactas del bloque verificado, nunca inventes calculos)\n"
                "## Calidad de Datos y Anomalias\n(nulos, duplicados, atipicos IQR)\n"
                "## Recomendaciones Accionables."
            ),
        },
        "log_diagnosis": {
            "label_es": "Diagnostico de Logs y Errores",
            "label_en": "Log & Error Diagnosis",
            "prompt": (
                "Genera un Diagnostico Tecnico de Logs en Markdown basado en el conteo verificado y trazas reales:\n"
                "## Estado General e Impacto\n"
                "## Incidentes Criticos Ordenados por Frecuencia\n"
                "## Causa Raiz Probable\n"
                "## Plan de Correccion y Verificacion."
            ),
        },
        "code_architecture": {
            "label_es": "Explicacion y Arquitectura de Codigo",
            "label_en": "Code Architecture & Review",
            "prompt": (
                "Realiza un analisis claro de ingenieria de software en Markdown:\n"
                "## Proposito del Modulo\n"
                "## Arquitectura y Flujo Principal\n"
                "## Clases, Funciones y Dependencias Clave\n"
                "## Riesgos Tecnicos, Bugs Potenciales y Mejoras Recomendadas."
            ),
        },
        "schema_rules": {
            "label_es": "Esquema y Reglas de Datos",
            "label_en": "Schema & Data Rules",
            "prompt": (
                "Documenta la estructura tecnica del archivo en Markdown:\n"
                "## Entidades y Campos Principales\n"
                "## Tipos de Datos, Relaciones y Cardinalidad\n"
                "## Inconsistencias, Campos Faltantes y Reglas de Validacion Sugeridas."
            ),
        },
        "custom": {
            "label_es": "Enfoque Personalizado",
            "label_en": "Custom Focus",
            "prompt": (
                "Responde a la consulta especifica del usuario usando unicamente los datos verificados y el codigo/contenido proporcionado, "
                "sin inventar metricas ni simbolos inexistentes."
            ),
        },
    },
}


def get_default_mode(specialist: str) -> str:
    defaults = {
        "documents": "executive",
        "meetings": "minutes",
        "data_code": "data_insights",
    }
    return defaults.get(specialist, "executive")


def _language_instruction(output_language: str) -> str:
    if output_language == "es":
        return "Redacta toda la salida en espanol natural, claro y sobrio."
    if output_language == "en":
        return "Write the entire output in clear, crisp, natural English."
    return "Responde en el mismo idioma principal del contenido analizado."


def _build_system_prompt(
    specialist: str,
    mode: str,
    depth: str,
    output_language: str,
    custom_focus: str = "",
) -> str:
    mode_spec = SPECIALIST_MODES[specialist][mode]
    depth_spec = DEPTH_SPECS[depth]

    strict_rules = [
        "Eres el motor de sintesis documental local de Tornio.",
        "Reglas estrictas de fidelidad:",
        "1. Basate UNICAMENTE en el contenido proporcionado. Jamas inventes datos, citas, nombres, fechas o cifras.",
        "2. Si una informacion no esta presente en la fuente, indicalo brevemente sin especular.",
        "3. No uses emojis, ni frases vacias de relleno ('En resumen, este texto es fascinante...'). Ve directo al valor practico.",
        "4. Usa formato Markdown limpio y legible (encabezados ##, listas, tablas cuando ayuden).",
        _language_instruction(output_language),
        depth_spec["instruction"],
        "",
        "Formato requerido:",
        mode_spec["prompt"],
    ]
    if specialist == "data_code":
        strict_rules.append(
            "REGLA CRITICA DE PRECISION: Toda cifra numerica que menciones debe provenir exactamente del bloque de estadisticas verificadas en Python."
        )
    if custom_focus.strip():
        strict_rules.append(f"\nENFOQUE PRIORITARIO DEL USUARIO: {custom_focus.strip()[:600]}")

    return "\n".join(strict_rules)


def _split_semantic_chunks(text: str, max_chars: int, max_chunks: int = 14) -> List[str]:
    """Divide textos largos respetando limites de pagina/seccion/parrafos sin cortar oraciones."""
    if len(text) <= max_chars:
        return [text]

    # Dividir primero por separadores de pagina/fuente/parrafos
    paragraphs = re.split(r"\n{2,}", text)
    chunks: List[str] = []
    current: List[str] = []
    current_len = 0

    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        if len(p) > max_chars:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_len = 0
            for start in range(0, len(p), max_chars):
                chunks.append(p[start : start + max_chars])
            continue

        if current_len + len(p) + 2 > max_chars and current:
            chunks.append("\n\n".join(current))
            current = [p]
            current_len = len(p)
        else:
            current.append(p)
            current_len += len(p) + 2

    if current:
        chunks.append("\n\n".join(current))

    if len(chunks) <= max_chunks:
        return chunks

    # Muestreo estratificado uniforme si el archivo es monumental (>14 bloques), preservando inicio y final
    indices = [0]
    step = (len(chunks) - 1) / (max_chunks - 1)
    for k in range(1, max_chunks - 1):
        indices.append(int(round(k * step)))
    indices.append(len(chunks) - 1)
    unique_idx = sorted(set(indices))
    return [chunks[i] for i in unique_idx]


def _sse_event(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_synthesis(
    specialist: str,
    file_entries: List[Tuple[str, str]],
    pasted_text: str = "",
    mode: str = "",
    depth: str = "balanced",
    output_language: str = "auto",
    custom_focus: str = "",
) -> AsyncIterator[str]:
    """Pipeline asincrono completo que emite eventos SSE (stage, metrics, token, done, error)."""
    t0 = time.monotonic()
    spec = specialist if specialist in VALID_SPECIALISTS else "documents"
    chosen_mode = mode if mode in SPECIALIST_MODES[spec] else get_default_mode(spec)
    chosen_depth = depth if depth in VALID_DEPTHS else "balanced"
    chosen_lang = output_language if output_language in VALID_LANGUAGES else "auto"

    try:
        # 1. Comprobar que exista motor LLM local listo (sin respuestas falsas)
        yield _sse_event({"type": "stage", "step": "connecting", "message": "Verificando motor LLM local..."})
        endpoint = await run_in_threadpool(llm_runtime_manager.resolve_active_endpoint)

        # 2. Extraer contenido y pre-analizar en Python
        yield _sse_event({"type": "stage", "step": "extracting", "message": "Extrayendo y analizando estructura del contenido..."})

        extracted: ExtractedSource = await run_in_threadpool(
            extract_for_specialist,
            spec,
            file_entries,
            pasted_text,
            chosen_lang,
            None,
        )

        yield _sse_event(
            {
                "type": "metrics",
                "specialist": spec,
                "mode": chosen_mode,
                "detected_kind": extracted.detected_kind,
                "sources": extracted.sources,
                "metrics": extracted.metrics,
                "verified_digest": extracted.verified_digest,
                "warnings": extracted.warnings,
                "model": {
                    "provider": endpoint["provider"],
                    "name": endpoint["model_name"],
                    "acceleration": endpoint["acceleration"],
                    "context_window": endpoint["context_window"],
                    "fallback_notice": endpoint.get("fallback_notice"),
                },
            }
        )

        # 3. Calcular presupuesto de contexto y decidir pasada unica vs Map-Reduce
        ctx_tokens = int(endpoint.get("context_window") or 4096)
        depth_spec = DEPTH_SPECS[chosen_depth]
        out_budget = int(depth_spec["max_tokens"])
        safe_input_tokens = max(1200, ctx_tokens - out_budget - 650)
        safe_input_chars = safe_input_tokens * 3  # margen conservador ~3 chars/token para espanol/codigo

        system_prompt = _build_system_prompt(
            specialist=spec,
            mode=chosen_mode,
            depth=chosen_depth,
            output_language=chosen_lang,
            custom_focus=custom_focus,
        )

        content_for_llm = extracted.content
        chunks = _split_semantic_chunks(content_for_llm, max_chars=safe_input_chars)
        used_map_reduce = len(chunks) > 1
        final_user_content = ""

        if not used_map_reduce:
            final_user_content = (
                f"Fuentes analizadas: {', '.join(extracted.sources)}\n"
                f"Tipo detectado: {extracted.detected_kind}\n\n"
                f"{content_for_llm}"
            )
        else:
            # Fase MAP: resumir cada bloque secuencialmente reportando progreso real
            map_summaries: List[str] = []
            map_system = (
                "Eres un extractor de notas tecnicas precisas. Resume este bloque conservando hechos, "
                "cifras, decisiones, nombres, fechas, marcas de tiempo y terminos clave sin inventar nada. "
                + _language_instruction(chosen_lang)
            )
            if custom_focus.strip():
                map_system += f"\nPresta especial atencion a: {custom_focus.strip()[:300]}"

            for idx, chunk in enumerate(chunks, start=1):
                yield _sse_event(
                    {
                        "type": "stage",
                        "step": "mapping",
                        "current": idx,
                        "total": len(chunks),
                        "message": f"Sintetizando bloque {idx} de {len(chunks)}...",
                    }
                )
                partial = await llm_runtime_manager.complete_chat(
                    endpoint=endpoint,
                    messages=[
                        {"role": "system", "content": map_system},
                        {
                            "role": "user",
                            "content": f"[Bloque {idx}/{len(chunks)}]\n{chunk}",
                        },
                    ],
                    max_tokens=int(depth_spec["map_max_tokens"]),
                    temperature=0.15,
                )
                if partial:
                    map_summaries.append(f"### Notas del Bloque {idx}/{len(chunks)}\n{partial}")

            combined_notes = "\n\n".join(map_summaries)
            if extracted.verified_digest:
                combined_notes = extracted.verified_digest + "\n\n" + combined_notes
            final_user_content = (
                f"Fuentes analizadas: {', '.join(extracted.sources)} ({len(chunks)} bloques procesados)\n"
                f"Integra estas notas parciales en una unica sintesis coherente y sin repeticiones:\n\n"
                f"{combined_notes[:safe_input_chars]}"
            )

        # 4. Fase final en STREAMING token a token
        yield _sse_event(
            {
                "type": "stage",
                "step": "streaming",
                "message": "Redactando sintesis final..." if used_map_reduce else "Generando sintesis local...",
            }
        )

        generated_parts: List[str] = []
        token_count = 0
        gen_start = time.monotonic()

        async for token in llm_runtime_manager.stream_chat_completion(
            endpoint=endpoint,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": final_user_content},
            ],
            max_tokens=out_budget,
            temperature=0.25,
        ):
            generated_parts.append(token)
            token_count += 1
            yield _sse_event({"type": "token", "text": token})

        elapsed_total = round(time.monotonic() - t0, 2)
        gen_elapsed = max(0.1, time.monotonic() - gen_start)
        tps = round(token_count / gen_elapsed, 1)

        yield _sse_event(
            {
                "type": "done",
                "elapsed_seconds": elapsed_total,
                "chunks_processed": len(chunks),
                "used_map_reduce": used_map_reduce,
                "tokens_streamed": token_count,
                "tokens_per_second": tps,
                "full_markdown": "".join(generated_parts).strip(),
            }
        )
    except BusinessRuleError as exc:
        yield _sse_event({"type": "error", "code": "business_rule", "message": str(exc)})
    except Exception as exc:
        yield _sse_event(
            {
                "type": "error",
                "code": "runtime_error",
                "message": f"No se pudo completar la sintesis local: {exc}",
            }
        )


async def run_synthesis_complete(
    specialist: str,
    file_entries: List[Tuple[str, str]],
    pasted_text: str = "",
    mode: str = "",
    depth: str = "balanced",
    output_language: str = "auto",
    custom_focus: str = "",
) -> Tuple[str, Dict[str, Any]]:
    """Version completa no-streaming (usada por /pipelines y /api/v1/tools/ai-doc-summary)."""
    full_md = ""
    meta: Dict[str, Any] = {}
    async for raw_evt in stream_synthesis(
        specialist=specialist,
        file_entries=file_entries,
        pasted_text=pasted_text,
        mode=mode,
        depth=depth,
        output_language=output_language,
        custom_focus=custom_focus,
    ):
        if not raw_evt.startswith("data:"):
            continue
        payload = json.loads(raw_evt[5:].strip())
        etype = payload.get("type")
        if etype == "error":
            raise BusinessRuleError(str(payload.get("message") or "Error en sintesis local."))
        elif etype == "metrics":
            meta["metrics"] = payload.get("metrics") or {}
            meta["model"] = payload.get("model") or {}
            meta["sources"] = payload.get("sources") or []
        elif etype == "done":
            full_md = str(payload.get("full_markdown") or "")
            meta["elapsed_seconds"] = payload.get("elapsed_seconds")
            meta["used_map_reduce"] = payload.get("used_map_reduce")
    return full_md, meta


# ============================================================================
# EXPORTACION EDITORIAL (MD / TXT / JSON / PDF VECTORIAL)
# ============================================================================

def _markdown_to_plain_text(md: str) -> str:
    txt = re.sub(r"^#{1,6}\s+", "", md, flags=re.MULTILINE)
    txt = re.sub(r"\*\*(.+?)\*\*", r"\1", txt)
    txt = re.sub(r"\*(.+?)\*", r"\1", txt)
    txt = re.sub(r"`([^`]+)`", r"\1", txt)
    return txt.strip()


def _markdown_to_editorial_html(
    title: str,
    markdown_body: str,
    subtitle: str = "",
    verified_digest: str = "",
) -> str:
    """Convierte Markdown a HTML limpio y seguro para PyMuPDF Story."""
    lines = markdown_body.replace("\r\n", "\n").splitlines()
    blocks: List[str] = []
    in_code = False
    code_buf: List[str] = []
    in_list = False
    table_rows: List[List[str]] = []

    def _fmt_inline(raw: str) -> str:
        esc = html_stdlib.escape(raw)
        esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
        esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
        esc = re.sub(r"\*(.+?)\*", r"<i>\1</i>", esc)
        return esc

    def _flush_list() -> None:
        nonlocal in_list
        if in_list:
            blocks.append("</ul>")
            in_list = False

    def _flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        html_tbl = ["<table>"]
        for r_idx, cols in enumerate(table_rows):
            if r_idx == 1 and all(re.match(r"^:?-{2,}:?$", c.strip()) for c in cols):
                continue
            tag = "th" if r_idx == 0 else "td"
            row_html = "".join(f"<{tag}>{_fmt_inline(c.strip())}</{tag}>" for c in cols)
            html_tbl.append(f"<tr>{row_html}</tr>")
        html_tbl.append("</table>")
        blocks.append("".join(html_tbl))
        table_rows = []

    for ln in lines:
        s = ln.strip()
        if s.startswith("```"):
            _flush_list()
            _flush_table()
            if in_code:
                blocks.append(f"<pre>{html_stdlib.escape(chr(10).join(code_buf))}</pre>")
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue

        if in_code:
            code_buf.append(ln)
            continue

        if s.startswith("|") and s.endswith("|") and s.count("|") >= 2:
            _flush_list()
            cols = [c for c in s.strip("|").split("|")]
            table_rows.append(cols)
            continue
        else:
            _flush_table()

        if not s:
            _flush_list()
            continue

        if s.startswith("### "):
            _flush_list()
            blocks.append(f"<h3>{_fmt_inline(s[4:])}</h3>")
        elif s.startswith("## "):
            _flush_list()
            blocks.append(f"<h2>{_fmt_inline(s[3:])}</h2>")
        elif s.startswith("# "):
            _flush_list()
            blocks.append(f"<h2>{_fmt_inline(s[2:])}</h2>")
        elif s.startswith(("- ", "* ")) or re.match(r"^\d+\.\s+", s):
            item_txt = re.sub(r"^(?:[-*]|\d+\.)\s+", "", s)
            if not in_list:
                blocks.append("<ul>")
                in_list = True
            blocks.append(f"<li>{_fmt_inline(item_txt)}</li>")
        elif s.startswith("> "):
            _flush_list()
            blocks.append(f"<blockquote>{_fmt_inline(s[2:])}</blockquote>")
        else:
            _flush_list()
            blocks.append(f"<p>{_fmt_inline(s)}</p>")

    _flush_list()
    _flush_table()
    if in_code and code_buf:
        blocks.append(f"<pre>{html_stdlib.escape(chr(10).join(code_buf))}</pre>")

    if verified_digest.strip():
        blocks.append("<hr /><h2>Datos Verificados del Archivo</h2>")
        blocks.append(f"<pre>{html_stdlib.escape(verified_digest[:4000])}</pre>")

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  body {{ font-family: sans-serif; font-size: 10pt; line-height: 1.55; color: #18181b; }}
  .hdr {{ border-bottom: 1.5px solid #e04826; padding-bottom: 8pt; margin-bottom: 14pt; }}
  h1 {{ font-size: 16pt; margin: 0 0 4pt 0; color: #09090b; }}
  .sub {{ font-size: 8.5pt; color: #52525b; margin: 0; }}
  h2 {{ font-size: 12.5pt; color: #18181b; margin: 13pt 0 5pt 0; }}
  h3 {{ font-size: 10.8pt; color: #27272a; margin: 10pt 0 4pt 0; }}
  p {{ margin: 0 0 6pt 0; }}
  ul {{ margin: 0 0 8pt 14pt; padding: 0; }}
  li {{ margin-bottom: 3pt; }}
  blockquote {{ margin: 6pt 0 8pt 12pt; padding-left: 8pt; border-left: 2px solid #d4d4d8; color: #3f3f46; font-style: italic; }}
  code {{ font-family: monospace; font-size: 8.8pt; background-color: #f4f4f5; padding: 1pt 3pt; }}
  pre {{ font-family: monospace; font-size: 8pt; background-color: #f4f4f5; padding: 6pt; margin: 6pt 0 10pt 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8pt 0 10pt 0; font-size: 8.8pt; }}
  th, td {{ border: 0.6pt solid #d4d4d8; padding: 4pt 6pt; text-align: left; }}
  th {{ background-color: #f4f4f5; font-weight: bold; }}
</style>
</head>
<body>
  <div class="hdr">
    <h1>{html_stdlib.escape(title[:140])}</h1>
    <p class="sub">{html_stdlib.escape(subtitle)} · Generado localmente con Tornio v{settings.VERSION} ({ts})</p>
  </div>
  {"".join(blocks)}
</body>
</html>"""


def export_synthesis_artifact(
    output_path: str,
    export_format: str,
    title: str,
    markdown_content: str,
    specialist: str = "documents",
    mode: str = "executive",
    model_name: str = "",
    metrics: Optional[Dict[str, Any]] = None,
    verified_digest: str = "",
) -> Tuple[str, str]:
    """Exporta la sintesis a .md, .txt, .json o .pdf vectorial."""
    fmt = (export_format or "md").strip().lower()
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "_", title)[:48].strip("_") or "sintesis_tornio"
    subtitle = f"Especialista: {specialist} · Modo: {mode}" + (f" · Modelo: {model_name}" if model_name else "")

    if fmt == "md":
        header = f"# {title}\n\n> {subtitle}\n\n"
        body = header + markdown_content.strip()
        if verified_digest.strip():
            body += "\n\n---\n\n## Datos Verificados\n\n" + verified_digest.strip()
        Path(output_path).write_text(body + "\n", encoding="utf-8")
        return f"{safe_stem}.md", "text/markdown"

    if fmt == "txt":
        plain = f"{title}\n{'=' * min(72, len(title))}\n{subtitle}\n\n{_markdown_to_plain_text(markdown_content)}\n"
        Path(output_path).write_text(plain, encoding="utf-8")
        return f"{safe_stem}.txt", "text/plain"

    if fmt == "json":
        payload = {
            "title": title,
            "specialist": specialist,
            "mode": mode,
            "model": model_name,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "markdown": markdown_content,
            "verified_digest": verified_digest,
            "metrics": metrics or {},
        }
        Path(output_path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return f"{safe_stem}.json", "application/json"

    if fmt == "pdf":
        story_html = _markdown_to_editorial_html(
            title=title,
            markdown_body=markdown_content,
            subtitle=subtitle,
            verified_digest=verified_digest,
        )
        render_html_story_to_pdf(story_html, output_path, page_size="a4", title=title)
        return f"{safe_stem}.pdf", "application/pdf"

    raise BusinessRuleError("Formato de exportacion invalido. Usa: md, txt, json o pdf.")
