'use client';

import React from 'react';
import SynthesisWorkbench, {
  SynthesisWorkbenchConfig,
} from '@/components/ai/SynthesisWorkbench';

const DOCUMENTS_CONFIG: SynthesisWorkbenchConfig = {
  specialist: 'documents',
  titleEs: 'Resumidor de Documentos y Libros',
  titleEn: 'Document & Book Summarizer',
  subtitleEs:
    'Síntesis real con LLM local para PDF (con OCR automático si es escaneado), Word, PowerPoint, EPUB, HTML, Markdown, TXT y múltiples archivos simultáneos.',
  subtitleEn:
    'True local LLM synthesis for PDFs (with automatic OCR fallback for scans), Word, PowerPoint, EPUB, HTML, Markdown, TXT, and multi-file batches.',
  accepts: ['.pdf', '.docx', '.pptx', '.epub', '.md', '.txt', '.html', '.htm', '.rtf'],
  acceptsHint: 'PDF · DOCX · PPTX · EPUB · HTML · RTF · MD · TXT (multi-archivo)',
  pastePlaceholderEs: 'Pega aquí el texto, artículo, informe o capítulo que deseas sintetizar...',
  pastePlaceholderEn: 'Paste the article, report, contract, or chapter text here...',
  focusPlaceholderEs: 'Ej. Extrae solo los riesgos financieros y fechas límite',
  focusPlaceholderEn: 'E.g. Focus only on financial risks and deadlines',
  defaultMode: 'executive',
  modes: [
    {
      id: 'executive',
      labelEs: 'Resumen Ejecutivo',
      labelEn: 'Executive Brief',
      descEs: 'Idea central, hallazgos clave y conclusiones accionables.',
      descEn: 'Core thesis, key takeaways, and actionable conclusions.',
    },
    {
      id: 'study_guide',
      labelEs: 'Guía de Estudio',
      labelEn: 'Study Guide',
      descEs: 'Conceptos, glosario de términos y preguntas de repaso.',
      descEn: 'Core concepts, glossary definitions, and review questions.',
    },
    {
      id: 'outline',
      labelEs: 'Esquema Estructurado',
      labelEn: 'Structured Outline',
      descEs: 'Mapa jerárquico sección por sección o capítulo a capítulo.',
      descEn: 'Hierarchical breakdown preserving original sections.',
    },
    {
      id: 'legal_review',
      labelEs: 'Revisión Contractual',
      labelEn: 'Contract Review',
      descEs: 'Partes, obligaciones, plazos, montos y cláusulas críticas.',
      descEn: 'Parties, obligations, deadlines, amounts, and risk clauses.',
    },
    {
      id: 'plain_language',
      labelEs: 'Explicación Sencilla',
      labelEn: 'Plain Language',
      descEs: 'Lenguaje cotidiano sin tecnicismos ni jerga compleja.',
      descEn: 'Everyday language free of dense technical jargon.',
    },
    {
      id: 'custom',
      labelEs: 'Enfoque Personalizado',
      labelEn: 'Custom Focus',
      descEs: 'Responde exactamente a la instrucción que escribas abajo.',
      descEn: 'Follows your exact custom prompt instruction below.',
    },
  ],
};

export default function AiDocSummaryPage() {
  return <SynthesisWorkbench config={DOCUMENTS_CONFIG} />;
}
