'use client';

import React, { useMemo, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Cpu,
  Download,
  FileText,
  FolderInput,
  Layers,
  Play,
  RefreshCw,
  Settings2,
  Square,
  Trash2,
  Type,
  Upload,
} from 'lucide-react';
import FileDropZone from '@/components/ui/FileDropZone';
import { InlineSpinner, ProgressBar } from '@/components/ui/Loaders';
import LlmSetupCard from '@/components/ai/LlmSetupCard';
import SynthesisMarkdownView from '@/components/ai/SynthesisMarkdownView';
import { useLlmEngine } from '@/hooks/useLlmEngine';
import {
  isSynthesisBusy,
  useSynthesisController,
} from '@/hooks/useSynthesisController';
import {
  formatBytes,
  SynthesisDepthId,
  SynthesisExportFormat,
  SynthesisLanguageId,
  SynthesisSpecialistId,
} from '@/lib/api';
import { isMutationPending } from '@/lib/fsm';
import { selectAssets, useWorkspaceStore } from '@/store/useWorkspaceStore';
import { useI18n } from '@/i18n';

export interface SpecialistModeOption {
  id: string;
  labelEs: string;
  labelEn: string;
  descEs: string;
  descEn: string;
}

export interface SynthesisWorkbenchConfig {
  specialist: SynthesisSpecialistId;
  titleEs: string;
  titleEn: string;
  subtitleEs: string;
  subtitleEn: string;
  accepts: string[];
  acceptsHint: string;
  pastePlaceholderEs: string;
  pastePlaceholderEn: string;
  focusPlaceholderEs: string;
  focusPlaceholderEn: string;
  modes: SpecialistModeOption[];
  defaultMode: string;
}

export default function SynthesisWorkbench({
  config,
}: {
  config: SynthesisWorkbenchConfig;
}) {
  const { locale } = useI18n();
  const isEn = locale === 'en';
  const engine = useLlmEngine();
  const ctrl = useSynthesisController(config.specialist, config.defaultMode);
  const trayAssets = useWorkspaceStore(selectAssets);

  const [setupExpanded, setSetupExpanded] = useState(false);
  const [metricsOpen, setMetricsOpen] = useState(false);

  const compatibleTrayAssets = useMemo(() => {
    const exts = new Set(config.accepts.map((e) => e.toLowerCase()));
    return trayAssets
      .filter((a) => {
        const lower = a.filename.toLowerCase();
        return Array.from(exts).some((ext) => lower.endsWith(ext));
      })
      .slice(0, 6);
  }, [trayAssets, config.accepts]);

  const busy = isSynthesisBusy(ctrl.phase);
  const llmReady = Boolean(engine.data?.ready);
  const showSetupPanel = !llmReady || setupExpanded;
  const exportBusy = isMutationPending(ctrl.exportState);

  const canRun =
    llmReady &&
    !busy &&
    ((ctrl.inputMode === 'files' && ctrl.files.length > 0) ||
      (ctrl.inputMode === 'text' && ctrl.pastedText.trim().length > 0));

  const phaseProgress = useMemo(() => {
    if (ctrl.phase.status === 'mapping') {
      const pct = Math.round((ctrl.phase.current / Math.max(1, ctrl.phase.total)) * 85);
      return { value: Math.max(12, pct), indeterminate: false };
    }
    if (ctrl.phase.status === 'streaming') {
      return { value: 92, indeterminate: false };
    }
    if (
      ctrl.phase.status === 'connecting' ||
      ctrl.phase.status === 'extracting' ||
      ctrl.phase.status === 'transcribing'
    ) {
      return { value: undefined, indeterminate: true };
    }
    return null;
  }, [ctrl.phase]);

  const stageMessage = useMemo(() => {
    switch (ctrl.phase.status) {
      case 'connecting':
      case 'extracting':
      case 'transcribing':
      case 'mapping':
      case 'streaming':
        return ctrl.phase.message;
      default:
        return '';
    }
  }, [ctrl.phase]);

  return (
    <div className="flex-1 w-full max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-5">
      {/* Cabecera editorial */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 pb-4 border-b border-[var(--border)]">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2.5 flex-wrap">
            <Link
              href="/studios/ai-local"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--fg-muted)] hover:text-[var(--fg)] transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>{isEn ? 'Local AI Studio' : 'Studio IA Local'}</span>
            </Link>
            <span className="text-[var(--border)]">/</span>
            <span className="text-[11px] font-mono uppercase tracking-wider text-[var(--fg-muted)]">
              [LOCAL-FIRST · 127.0.0.1]
            </span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold text-[var(--fg)] tracking-tight">
            {isEn ? config.titleEn : config.titleEs}
          </h1>
          <p className="text-xs sm:text-sm text-[var(--fg-muted)] max-w-2xl leading-relaxed">
            {isEn ? config.subtitleEn : config.subtitleEs}
          </p>
        </div>

        {/* Pildora compacta de estado del motor LLM */}
        <button
          type="button"
          onClick={() => setSetupExpanded((v) => !v)}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface)] hover:border-[var(--accent)] text-xs font-medium text-[var(--fg)] transition-colors self-start md:self-auto shrink-0"
        >
          <Cpu className="w-3.5 h-3.5 text-[var(--accent)]" />
          <span className="truncate max-w-[220px]">
            {llmReady
              ? `${engine.data?.active_engine} · ${engine.data?.active_model_id}`
              : isEn
              ? 'Configure Local Model'
              : 'Configurar Modelo Local'}
          </span>
          <Settings2 className="w-3.5 h-3.5 text-[var(--fg-muted)]" />
        </button>
      </div>

      {/* Asistente de instalacion / configuracion de modelo local */}
      {showSetupPanel && <LlmSetupCard engine={engine} compact />}

      {/* Estacion principal de 2 columnas (60/40 equilibrado) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* COLUMNA IZQUIERDA: Entrada + Modo + Controles */}
        <div className="lg:col-span-5 space-y-4">
          {/* Selector de origen: Archivos vs Texto pegado */}
          <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[var(--fg)]">
                {isEn ? '1. Source Content' : '1. Fuente a analizar'}
              </span>
              <div className="inline-flex rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => ctrl.setInputMode('files')}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] font-medium transition-colors ${
                    ctrl.inputMode === 'files'
                      ? 'bg-[var(--surface)] text-[var(--fg)] shadow-xs'
                      : 'text-[var(--fg-muted)] hover:text-[var(--fg)]'
                  }`}
                >
                  <Upload className="w-3 h-3" />
                  <span>{isEn ? 'Files' : 'Archivos'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => ctrl.setInputMode('text')}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] font-medium transition-colors ${
                    ctrl.inputMode === 'text'
                      ? 'bg-[var(--surface)] text-[var(--fg)] shadow-xs'
                      : 'text-[var(--fg-muted)] hover:text-[var(--fg)]'
                  }`}
                >
                  <Type className="w-3 h-3" />
                  <span>{isEn ? 'Paste text' : 'Pegar texto'}</span>
                </button>
              </div>
            </div>

            {ctrl.inputMode === 'files' ? (
              <div className="space-y-3">
                <FileDropZone
                  variant="compact"
                  interactionState={busy ? 'pending' : 'idle'}
                  accept={config.accepts.join(',')}
                  multiple
                  onFilesSelected={ctrl.addFiles}
                  title={isEn ? 'Drop one or more files here' : 'Suelta uno o varios archivos aqui'}
                  subtitle={config.acceptsHint}
                  buttonLabel={isEn ? 'Browse files' : 'Elegir archivos'}
                />

                {ctrl.files.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] text-[var(--fg-muted)]">
                      <span>
                        {ctrl.files.length}{' '}
                        {ctrl.files.length === 1
                          ? isEn
                            ? 'file loaded'
                            : 'archivo cargado'
                          : isEn
                          ? 'files loaded'
                          : 'archivos cargados'}
                      </span>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={ctrl.clearFiles}
                        className="hover:text-red-500 transition-colors"
                      >
                        {isEn ? 'Clear all' : 'Limpiar'}
                      </button>
                    </div>
                    <ul className="divide-y divide-[var(--border)] rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)]">
                      {ctrl.files.map((f, idx) => (
                        <li
                          key={`${f.name}-${f.size}-${idx}`}
                          className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <FileText className="w-3.5 h-3.5 text-[var(--accent)] shrink-0" />
                            <span className="truncate font-medium text-[var(--fg)]">{f.name}</span>
                            <span className="text-[10px] font-mono text-[var(--fg-muted)] shrink-0">
                              {formatBytes(f.size)}
                            </span>
                          </div>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => ctrl.removeFileAt(idx)}
                            className="p-1 text-[var(--fg-muted)] hover:text-red-500 shrink-0"
                            aria-label="Remove file"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {compatibleTrayAssets.length > 0 && (
                  <div className="pt-2 border-t border-[var(--border)] space-y-1.5">
                    <span className="text-[10px] font-mono uppercase tracking-wider text-[var(--fg-muted)] block">
                      {isEn ? 'From Live Session Tray' : 'Desde tu Bandeja de Sesion'}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {compatibleTrayAssets.map((asset) => (
                        <button
                          key={asset.id}
                          type="button"
                          disabled={busy}
                          onClick={() => void ctrl.loadFromTrayAsset(asset)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] text-[var(--fg)] hover:border-[var(--accent)] truncate max-w-full"
                        >
                          <FolderInput className="w-3 h-3 text-[var(--accent)] shrink-0" />
                          <span className="truncate max-w-[180px]">{asset.filename}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-1.5">
                <textarea
                  value={ctrl.pastedText}
                  onChange={(e) => ctrl.setPastedText(e.target.value)}
                  disabled={busy}
                  rows={8}
                  placeholder={isEn ? config.pastePlaceholderEn : config.pastePlaceholderEs}
                  className="w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-3 text-xs font-mono leading-relaxed text-[var(--fg)] placeholder:text-[var(--fg-muted)]/70 focus:outline-none focus:border-[var(--accent)] resize-y"
                />
                <div className="flex items-center justify-between text-[11px] text-[var(--fg-muted)] font-mono">
                  <span>{ctrl.pastedText.length.toLocaleString()} chars</span>
                  {ctrl.pastedText.length > 0 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => ctrl.setPastedText('')}
                      className="hover:text-red-500"
                    >
                      {isEn ? 'Clear' : 'Limpiar'}
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Selector de Modo de Sintesis */}
          <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3.5">
            <span className="text-xs font-semibold text-[var(--fg)] block">
              {isEn ? '2. Synthesis Mode & Depth' : '2. Modo de síntesis y profundidad'}
            </span>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {config.modes.map((m, idx) => {
                const selected = ctrl.mode === m.id;
                const isLastOdd =
                  config.modes.length % 2 === 1 && idx === config.modes.length - 1;
                return (
                  <button
                    key={m.id}
                    type="button"
                    disabled={busy}
                    onClick={() => ctrl.setMode(m.id)}
                    className={`text-left rounded-[var(--radius-control)] border p-2.5 transition-colors space-y-0.5 ${
                      isLastOdd ? 'sm:col-span-2' : ''
                    } ${
                      selected
                        ? 'border-[var(--accent)] bg-[var(--bg)]'
                        : 'border-[var(--border)] bg-[var(--bg)]/50 hover:border-[var(--fg-muted)]/40'
                    }`}
                  >
                    <span className="text-xs font-semibold text-[var(--fg)] block">
                      {isEn ? m.labelEn : m.labelEs}
                    </span>
                    <span className="text-[11px] text-[var(--fg-muted)] leading-snug block">
                      {isEn ? m.descEn : m.descEs}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* Profundidad e Idioma */}
            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-[var(--fg-muted)] block">
                  {isEn ? 'Depth' : 'Nivel de detalle'}
                </span>
                <select
                  value={ctrl.depth}
                  disabled={busy}
                  onChange={(e) => ctrl.setDepth(e.target.value as SynthesisDepthId)}
                  className="w-full px-2.5 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--fg)]"
                >
                  <option value="brief">{isEn ? 'Brief (concise)' : 'Breve (conciso)'}</option>
                  <option value="balanced">
                    {isEn ? 'Balanced (recommended)' : 'Equilibrado (recomendado)'}
                  </option>
                  <option value="deep">{isEn ? 'Deep (exhaustive)' : 'Detallado (exhaustivo)'}</option>
                </select>
              </label>

              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-[var(--fg-muted)] block">
                  {isEn ? 'Output language' : 'Idioma de salida'}
                </span>
                <select
                  value={ctrl.outputLanguage}
                  disabled={busy}
                  onChange={(e) => ctrl.setOutputLanguage(e.target.value as SynthesisLanguageId)}
                  className="w-full px-2.5 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--fg)]"
                >
                  <option value="auto">
                    {isEn ? 'Match source language' : 'Mismo del archivo'}
                  </option>
                  <option value="es">{isEn ? 'Spanish' : 'Espanol'}</option>
                  <option value="en">{isEn ? 'English' : 'Ingles'}</option>
                </select>
              </label>
            </div>

            {/* Enfoque opcional / instruccion personalizada */}
            <label className="space-y-1 text-xs block">
              <span className="text-[11px] text-[var(--fg-muted)] block">
                {ctrl.mode === 'custom'
                  ? isEn
                    ? 'Custom instruction (required for Custom Focus)'
                    : 'Instruccion personalizada (que deseas extraer)'
                  : isEn
                  ? 'Optional priority focus'
                  : 'Enfoque prioritario opcional'}
              </span>
              <input
                type="text"
                value={ctrl.customFocus}
                disabled={busy}
                onChange={(e) => ctrl.setCustomFocus(e.target.value)}
                placeholder={isEn ? config.focusPlaceholderEn : config.focusPlaceholderEs}
                className="w-full px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--fg)] placeholder:text-[var(--fg-muted)]/70 focus:outline-none focus:border-[var(--accent)]"
              />
            </label>

            {/* Boton primario Ejecutar / Cancelar */}
            <div className="pt-1 flex items-center gap-2">
              {busy ? (
                <button
                  type="button"
                  onClick={ctrl.cancel}
                  className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-[var(--radius-control)] border border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400 text-xs font-semibold hover:bg-red-500/15 transition-colors"
                >
                  <Square className="w-3.5 h-3.5 fill-current" />
                  <span>{isEn ? 'Cancel synthesis immediately' : 'Cancelar sintesis al instante'}</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled={!canRun}
                  onClick={() => void ctrl.runSynthesis()}
                  className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-[var(--radius-control)] text-xs font-semibold transition-opacity disabled:opacity-45"
                  style={{ backgroundColor: 'var(--accent)', color: 'var(--accent-fg)' }}
                >
                  <Play className="w-3.5 h-3.5 fill-current" />
                  <span>
                    {llmReady
                      ? isEn
                        ? 'Generate Local Synthesis'
                        : 'Generar Sintesis Local'
                      : isEn
                      ? 'Install or Connect a Local Model First'
                      : 'Instala o conecta un modelo local primero'}
                  </span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* COLUMNA DERECHA: Lector Interactivo en Vivo + Metricas + Exportacion */}
        <div className="lg:col-span-7 space-y-4">
          <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] min-h-[460px] flex flex-col">
            {/* Barra superior del lector */}
            <div className="px-4 py-3 border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Layers className="w-4 h-4 text-[var(--accent)] shrink-0" />
                <span className="text-xs font-semibold text-[var(--fg)]">
                  {isEn ? 'Live Synthesis Reader' : 'Lector de Sintesis en Vivo'}
                </span>
                {ctrl.phase.status === 'ready' && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono border border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                    <CheckCircle2 className="w-3 h-3" />
                    {ctrl.phase.stats.elapsed_seconds}s
                    {ctrl.phase.stats.tokens_per_second > 0
                      ? ` · ${ctrl.phase.stats.tokens_per_second} tok/s`
                      : ''}
                  </span>
                )}
              </div>

              {ctrl.markdown.trim().length > 0 && !busy && (
                <div className="flex items-center gap-1.5 flex-wrap">
                  <button
                    type="button"
                    onClick={() => void ctrl.copyMarkdown()}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-medium text-[var(--fg)] hover:border-[var(--accent)]"
                  >
                    <Copy className="w-3 h-3" />
                    <span>{isEn ? 'Copy' : 'Copiar'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void ctrl.runSynthesis()}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-medium text-[var(--fg)] hover:border-[var(--accent)]"
                  >
                    <RefreshCw className="w-3 h-3" />
                    <span>{isEn ? 'Regenerate' : 'Regenerar'}</span>
                  </button>
                </div>
              )}
            </div>

            {/* Progreso en vivo */}
            {busy && phaseProgress && (
              <div className="px-4 py-3 border-b border-[var(--border)] bg-[var(--bg)]/60 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="inline-flex items-center gap-2 font-medium text-[var(--fg)]">
                    <InlineSpinner size="xs" />
                    {stageMessage}
                  </span>
                  {ctrl.phase.status === 'mapping' && (
                    <span className="font-mono text-[11px] text-[var(--fg-muted)]">
                      {ctrl.phase.current}/{ctrl.phase.total}
                    </span>
                  )}
                </div>
                <ProgressBar
                  value={phaseProgress.value}
                  indeterminate={phaseProgress.indeterminate}
                  label={stageMessage}
                />
              </div>
            )}

            {/* Avisos de extraccion / auto-fallback */}
            {metaWarnings(ctrl.meta).length > 0 && (
              <div className="px-4 py-2.5 border-b border-[var(--border)] bg-amber-500/5 space-y-1">
                {metaWarnings(ctrl.meta).map((w, idx) => (
                  <p
                    key={idx}
                    className="text-[11px] text-amber-700 dark:text-amber-300 flex items-start gap-1.5"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span>{w}</span>
                  </p>
                ))}
              </div>
            )}

            {/* Cuerpo del lector */}
            <div className="flex-1 p-5 overflow-y-auto">
              {ctrl.phase.status === 'error' ? (
                <div className="rounded-[var(--radius-control)] border border-red-500/30 bg-red-500/5 p-4 space-y-2">
                  <p className="text-xs font-semibold text-red-600 dark:text-red-400">
                    {isEn ? 'Synthesis interrupted' : 'No se pudo completar la sintesis'}
                  </p>
                  <p className="text-xs text-[var(--fg-muted)] leading-relaxed">
                    {ctrl.phase.error}
                  </p>
                </div>
              ) : ctrl.markdown.trim().length > 0 ? (
                <SynthesisMarkdownView
                  content={ctrl.markdown}
                  streaming={ctrl.phase.status === 'streaming'}
                />
              ) : (
                <div className="h-full min-h-[300px] flex flex-col items-center justify-center text-center px-6 space-y-2.5">
                  <div className="w-10 h-10 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] flex items-center justify-center text-[var(--fg-muted)]">
                    <FileText className="w-5 h-5" />
                  </div>
                  <p className="text-sm font-semibold text-[var(--fg)]">
                    {isEn ? 'Ready for local synthesis' : 'Listo para sintetizar en tu equipo'}
                  </p>
                  <p className="text-xs text-[var(--fg-muted)] max-w-md leading-relaxed">
                    {isEn
                      ? 'Add your file(s) or paste text on the left, pick a specialized mode, and watch the verified summary stream live.'
                      : 'Carga tus archivos o pega el contenido a la izquierda, elige el modo de sintesis y lee el resultado en vivo sin subir datos a internet.'}
                  </p>
                </div>
              )}
            </div>

            {/* Barra inferior de Exportacion y Bandeja de Sesion */}
            {ctrl.markdown.trim().length > 0 && !busy && (
              <div className="px-4 py-3 border-t border-[var(--border)] bg-[var(--bg)]/50 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-[11px] font-medium text-[var(--fg-muted)] mr-1">
                      {isEn ? 'Export:' : 'Exportar:'}
                    </span>
                    {(['md', 'pdf', 'txt', 'json'] as SynthesisExportFormat[]).map((fmt) => (
                      <button
                        key={fmt}
                        type="button"
                        disabled={exportBusy}
                        onClick={() => void ctrl.exportResult(fmt, false)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface)] text-[11px] font-mono uppercase text-[var(--fg)] hover:border-[var(--accent)] disabled:opacity-50"
                      >
                        <Download className="w-3 h-3" />
                        <span>.{fmt}</span>
                      </button>
                    ))}
                  </div>

                  <button
                    type="button"
                    disabled={exportBusy}
                    onClick={() => void ctrl.exportResult('md', true)}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-[var(--radius-control)] text-[11px] font-semibold disabled:opacity-50"
                    style={{ backgroundColor: 'var(--accent)', color: 'var(--accent-fg)' }}
                  >
                    <FolderInput className="w-3.5 h-3.5" />
                    <span>{isEn ? 'Send to Session Tray' : 'Enviar a Bandeja'}</span>
                  </button>
                </div>

                {/* Cambio rapido de modo sin resubir */}
                <div className="flex items-center gap-1.5 flex-wrap pt-2 border-t border-[var(--border)]/70">
                  <span className="text-[10px] font-mono uppercase text-[var(--fg-muted)]">
                    {isEn ? 'Re-synthesize as:' : 'Regenerar como:'}
                  </span>
                  {config.modes
                    .filter((m) => m.id !== ctrl.mode && m.id !== 'custom')
                    .slice(0, 4)
                    .map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => void ctrl.runSynthesis(m.id)}
                        className="px-2 py-0.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--fg-muted)] hover:text-[var(--fg)] hover:border-[var(--accent)] transition-colors"
                      >
                        {isEn ? m.labelEn : m.labelEs}
                      </button>
                    ))}
                </div>
              </div>
            )}
          </div>

          {/* Panel plegable de Metricas Verificadas y Pre-Analisis Python */}
          {ctrl.meta && (
            <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
              <button
                type="button"
                onClick={() => setMetricsOpen((v) => !v)}
                className="w-full px-4 py-3 flex items-center justify-between text-xs font-semibold text-[var(--fg)] hover:bg-[var(--bg)]/50 transition-colors"
              >
                <span>
                  {isEn
                    ? 'Verified Source Metrics & Deterministic Pre-Analysis'
                    : 'Datos Verificados y Pre-Analisis Determinista'}
                </span>
                {metricsOpen ? (
                  <ChevronUp className="w-4 h-4 text-[var(--fg-muted)]" />
                ) : (
                  <ChevronDown className="w-4 h-4 text-[var(--fg-muted)]" />
                )}
              </button>

              {metricsOpen && (
                <div className="px-4 pb-4 pt-2 border-t border-[var(--border)] space-y-3 text-xs">
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono">
                    <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2">
                      <span className="text-[10px] text-[var(--fg-muted)] block">
                        {isEn ? 'Sources' : 'Fuentes'}
                      </span>
                      <span className="font-semibold text-[var(--fg)]">
                        {ctrl.meta.sources.length}
                      </span>
                    </div>
                    <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2">
                      <span className="text-[10px] text-[var(--fg-muted)] block">
                        {isEn ? 'Words' : 'Palabras'}
                      </span>
                      <span className="font-semibold text-[var(--fg)]">
                        {Number(ctrl.meta.metrics.words || 0).toLocaleString()}
                      </span>
                    </div>
                    <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2">
                      <span className="text-[10px] text-[var(--fg-muted)] block">
                        {isEn ? 'Est. Tokens' : 'Tokens est.'}
                      </span>
                      <span className="font-semibold text-[var(--fg)]">
                        {Number(ctrl.meta.metrics.estimated_tokens || 0).toLocaleString()}
                      </span>
                    </div>
                    <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2">
                      <span className="text-[10px] text-[var(--fg-muted)] block">
                        {isEn ? 'Engine' : 'Motor'}
                      </span>
                      <span className="font-semibold text-[var(--fg)] truncate block">
                        {ctrl.meta.model.name} ({ctrl.meta.model.acceleration})
                      </span>
                    </div>
                  </div>

                  {ctrl.meta.verified_digest && (
                    <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-3 max-h-64 overflow-y-auto">
                      <SynthesisMarkdownView content={ctrl.meta.verified_digest} />
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function metaWarnings(
  meta: ReturnType<typeof useSynthesisController>['meta']
): string[] {
  if (!meta) return [];
  const out = [...(meta.warnings || [])];
  if (meta.model?.fallback_notice) {
    out.push(meta.model.fallback_notice);
  }
  return out;
}
