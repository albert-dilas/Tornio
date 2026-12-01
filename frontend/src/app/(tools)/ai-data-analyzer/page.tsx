'use client';

import React from 'react';
import SynthesisWorkbench, {
  SynthesisWorkbenchConfig,
} from '@/components/ai/SynthesisWorkbench';

const DATA_CODE_CONFIG: SynthesisWorkbenchConfig = {
  specialist: 'data_code',
  titleEs: 'Analizador de Datos, Tablas y Código',
  titleEn: 'Data, Tables & Code Analyzer',
  subtitleEs:
    'Pre-calcula métricas exactas, nulos, atípicos, patrones de error y mapas AST en Python antes de sintetizar con el LLM local, evitando cifras inventadas.',
  subtitleEn:
    'Pre-computes exact Python statistics, null rates, IQR outliers, log error clusters, and code AST symbols before local LLM synthesis so numbers are never hallucinated.',
  accepts: [
    '.csv',
    '.tsv',
    '.xlsx',
    '.json',
    '.yaml',
    '.yml',
    '.xml',
    '.log',
    '.py',
    '.ts',
    '.tsx',
    '.js',
    '.jsx',
    '.sql',
    '.java',
    '.cs',
    '.go',
    '.rs',
    '.cpp',
    '.html',
    '.css',
  ],
  acceptsHint: 'CSV · XLSX · JSON · YAML · XML · LOG · PY / TS / JS / SQL / GO / RUST',
  pastePlaceholderEs: 'Pega aquí filas CSV, JSON, un fragmento de log de servidor o código fuente...',
  pastePlaceholderEn: 'Paste CSV rows, JSON payload, server error logs, or source code here...',
  focusPlaceholderEs: 'Ej. Identifica cuellos de botella, valores atípicos o posibles fallos de seguridad',
  focusPlaceholderEn: 'E.g. Identify anomalies, bottlenecks, or potential security bugs',
  defaultMode: 'data_insights',
  modes: [
    {
      id: 'data_insights',
      labelEs: 'Hallazgos y Tendencias',
      labelEn: 'Data Insights',
      descEs: 'Métricas verificadas, patrones, atípicos IQR y recomendaciones.',
      descEn: 'Verified stats, trends, IQR outliers, and recommendations.',
    },
    {
      id: 'log_diagnosis',
      labelEs: 'Diagnóstico de Logs',
      labelEn: 'Log Diagnosis',
      descEs: 'Agrupación de errores por frecuencia, causa raíz y plan de acción.',
      descEn: 'Clustered errors by frequency, root cause, and remediation.',
    },
    {
      id: 'code_architecture',
      labelEs: 'Arquitectura de Código',
      labelEn: 'Code Architecture',
      descEs: 'Propósito, flujo, símbolos clave, dependencias y mejoras.',
      descEn: 'Module purpose, flow, key symbols, dependencies, and improvements.',
    },
    {
      id: 'schema_rules',
      labelEs: 'Esquema y Reglas',
      labelEn: 'Schema & Rules',
      descEs: 'Estructura de campos, tipos, nulos y validaciones sugeridas.',
      descEn: 'Entity schema, field types, missing values, and validation rules.',
    },
    {
      id: 'custom',
      labelEs: 'Enfoque Personalizado',
      labelEn: 'Custom Focus',
      descEs: 'Consulta dirigida sobre tus datos verificados o código.',
      descEn: 'Targeted question grounded on your verified data or code.',
    },
  ],
};

export default function AiDataAnalyzerPage() {
  return <SynthesisWorkbench config={DATA_CODE_CONFIG} />;
}
