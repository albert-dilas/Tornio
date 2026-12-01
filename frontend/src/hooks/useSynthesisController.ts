'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import {
  API_BASE_URL,
  exportSynthesisFile,
  extractErrorMessage,
  getWorkspaceAssetDownloadUrl,
  SessionAssetRecord,
  SynthesisDepthId,
  SynthesisExportFormat,
  SynthesisLanguageId,
  SynthesisSpecialistId,
} from '@/lib/api';
import { MutationState } from '@/lib/fsm';
import { useFileStore } from '@/store/useFileStore';
import { useWorkspaceStore } from '@/store/useWorkspaceStore';

export interface SynthesisMetricsPayload {
  specialist: SynthesisSpecialistId;
  mode: string;
  detected_kind: string;
  sources: string[];
  metrics: Record<string, unknown>;
  verified_digest: string;
  warnings: string[];
  model: {
    provider: string;
    name: string;
    acceleration: string;
    context_window: number;
    fallback_notice?: string | null;
  };
}

export interface SynthesisCompletionStats {
  elapsed_seconds: number;
  chunks_processed: number;
  used_map_reduce: boolean;
  tokens_streamed: number;
  tokens_per_second: number;
}

export type SynthesisPhaseState =
  | { status: 'idle' }
  | { status: 'connecting'; message: string }
  | { status: 'extracting'; message: string }
  | { status: 'transcribing'; message: string }
  | { status: 'mapping'; message: string; current: number; total: number }
  | { status: 'streaming'; message: string }
  | { status: 'ready'; stats: SynthesisCompletionStats }
  | { status: 'aborted'; partialAvailable: boolean }
  | { status: 'error'; error: string };

export function isSynthesisBusy(phase: SynthesisPhaseState): boolean {
  return (
    phase.status === 'connecting' ||
    phase.status === 'extracting' ||
    phase.status === 'transcribing' ||
    phase.status === 'mapping' ||
    phase.status === 'streaming'
  );
}

export function useSynthesisController(specialist: SynthesisSpecialistId, defaultMode: string) {
  const [inputMode, setInputMode] = useState<'files' | 'text'>('files');
  const [files, setFiles] = useState<File[]>([]);
  const [pastedText, setPastedText] = useState<string>('');
  const [mode, setMode] = useState<string>(defaultMode);
  const [depth, setDepth] = useState<SynthesisDepthId>('balanced');
  const [outputLanguage, setOutputLanguage] = useState<SynthesisLanguageId>('auto');
  const [customFocus, setCustomFocus] = useState<string>('');

  const [phase, setPhase] = useState<SynthesisPhaseState>({ status: 'idle' });
  const [markdown, setMarkdown] = useState<string>('');
  const [meta, setMeta] = useState<SynthesisMetricsPayload | null>(null);
  const [exportState, setExportState] = useState<MutationState<string>>({ status: 'idle' });

  const abortRef = useRef<AbortController | null>(null);
  const loadWorkspaceAssets = useWorkspaceStore((s) => s.loadAssets);

  useEffect(() => {
    const staged = useFileStore.getState().files;
    if (staged.length > 0) {
      setFiles(staged);
      setInputMode('files');
      useFileStore.getState().clearFiles();
    }
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const addFiles = useCallback((incoming: File[]) => {
    setFiles((prev) => {
      const existingKeys = new Set(prev.map((f) => `${f.name}:${f.size}`));
      const next = [...prev];
      for (const f of incoming) {
        const k = `${f.name}:${f.size}`;
        if (!existingKeys.has(k)) {
          existingKeys.add(k);
          next.push(f);
        }
      }
      return next;
    });
    setInputMode('files');
  }, []);

  const removeFileAt = useCallback((index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const clearFiles = useCallback(() => {
    setFiles([]);
  }, []);

  const loadFromTrayAsset = useCallback(async (asset: SessionAssetRecord) => {
    try {
      const res = await fetch(getWorkspaceAssetDownloadUrl(asset.id));
      if (!res.ok) throw new Error('No se pudo cargar el archivo de la Bandeja.');
      const blob = await res.blob();
      const loaded = new File([blob], asset.filename, {
        type: asset.mime_type || 'application/octet-stream',
      });
      addFiles([loaded]);
      toast.success(`Cargado desde Bandeja: ${asset.filename}`);
    } catch (err) {
      const msg = await extractErrorMessage(err, 'No se pudo cargar el archivo desde la Bandeja.');
      toast.error(msg);
    }
  }, [addFiles]);

  const cancel = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setPhase((prev) =>
      isSynthesisBusy(prev) ? { status: 'aborted', partialAvailable: Boolean(markdown.trim()) } : prev
    );
  }, [markdown]);

  const runSynthesis = useCallback(
    async (overrideMode?: string) => {
      const activeMode = overrideMode || mode;
      if (overrideMode) {
        setMode(overrideMode);
      }

      const hasFiles = inputMode === 'files' && files.length > 0;
      const hasText = inputMode === 'text' && pastedText.trim().length > 0;
      if (!hasFiles && !hasText) {
        toast.error(
          inputMode === 'files'
            ? 'Sube al menos un archivo para iniciar la sintesis.'
            : 'Pega el texto o fragmento que deseas analizar.'
        );
        return;
      }

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setMarkdown('');
      setMeta(null);
      setPhase({ status: 'connecting', message: 'Verificando motor LLM local...' });

      const formData = new FormData();
      formData.append('specialist', specialist);
      formData.append('mode', activeMode);
      formData.append('depth', depth);
      formData.append('output_language', outputLanguage);
      formData.append('custom_focus', customFocus.trim());
      if (inputMode === 'text') {
        formData.append('pasted_text', pastedText.trim());
      } else {
        for (const f of files) {
          formData.append('files', f);
        }
      }

      try {
        const response = await fetch(`${API_BASE_URL}/synthesis/stream`, {
          method: 'POST',
          body: formData,
          signal: controller.signal,
        });

        if (!response.ok || !response.body) {
          let detail = `Error del motor local (HTTP ${response.status})`;
          try {
            const parsed = await response.json();
            if (parsed?.detail) detail = String(parsed.detail);
          } catch {
            // noop
          }
          setPhase({ status: 'error', error: detail });
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buffer = '';
        let accumulated = '';
        let completed = false;

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split('\n');
          buffer = lines.pop() ?? '';

          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line.startsWith('data:')) continue;
            const jsonStr = line.slice(5).trim();
            if (!jsonStr) continue;

            let evt: Record<string, unknown>;
            try {
              evt = JSON.parse(jsonStr);
            } catch {
              continue;
            }

            const etype = String(evt.type || '');
            if (etype === 'stage') {
              const step = String(evt.step || 'extracting');
              const message = String(evt.message || '');
              if (step === 'mapping') {
                setPhase({
                  status: 'mapping',
                  message,
                  current: Number(evt.current || 1),
                  total: Number(evt.total || 1),
                });
              } else if (step === 'transcribing') {
                setPhase({ status: 'transcribing', message });
              } else if (step === 'streaming') {
                setPhase({ status: 'streaming', message });
              } else if (step === 'connecting') {
                setPhase({ status: 'connecting', message });
              } else {
                setPhase({ status: 'extracting', message });
              }
            } else if (etype === 'metrics') {
              setMeta(evt as unknown as SynthesisMetricsPayload);
            } else if (etype === 'token') {
              const delta = String(evt.text || '');
              if (delta) {
                accumulated += delta;
                setMarkdown(accumulated);
              }
            } else if (etype === 'done') {
              completed = true;
              const finalText = String(evt.full_markdown || accumulated);
              setMarkdown(finalText);
              setPhase({
                status: 'ready',
                stats: {
                  elapsed_seconds: Number(evt.elapsed_seconds || 0),
                  chunks_processed: Number(evt.chunks_processed || 1),
                  used_map_reduce: Boolean(evt.used_map_reduce),
                  tokens_streamed: Number(evt.tokens_streamed || 0),
                  tokens_per_second: Number(evt.tokens_per_second || 0),
                },
              });
            } else if (etype === 'error') {
              completed = true;
              setPhase({
                status: 'error',
                error: String(evt.message || 'No se pudo completar la sintesis.'),
              });
            }
          }
        }

        if (!completed && !controller.signal.aborted) {
          if (accumulated.trim()) {
            setPhase({
              status: 'ready',
              stats: {
                elapsed_seconds: 0,
                chunks_processed: 1,
                used_map_reduce: false,
                tokens_streamed: 0,
                tokens_per_second: 0,
              },
            });
          } else {
            setPhase({ status: 'error', error: 'La conexion de sintesis finalizo sin resultados.' });
          }
        }
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') {
          setPhase({ status: 'aborted', partialAvailable: Boolean(markdown.trim()) });
          return;
        }
        const msg = await extractErrorMessage(err, 'No se pudo conectar con el servidor local.');
        setPhase({ status: 'error', error: msg });
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
      }
    },
    [specialist, mode, depth, outputLanguage, customFocus, inputMode, files, pastedText, markdown]
  );

  const exportResult = useCallback(
    async (format: SynthesisExportFormat, saveToTray = false) => {
      if (!markdown.trim()) return;
      const baseTitle =
        meta?.sources && meta.sources.length > 0
          ? meta.sources[0].replace(/\.[^.]+$/, '')
          : `sintesis_${specialist}`;
      setExportState({ status: 'pending', label: saveToTray ? 'tray' : format });

      try {
        const res = await exportSynthesisFile({
          export_format: format,
          title: baseTitle,
          markdown_content: markdown,
          specialist,
          mode,
          model_name: meta?.model?.name || '',
          metrics: meta?.metrics || {},
          verified_digest: meta?.verified_digest || '',
          save_to_tray: saveToTray,
        });

        if (saveToTray) {
          await loadWorkspaceAssets({ silent: true });
          toast.success('Sintesis guardada en la Bandeja de Sesion.');
        } else if (res instanceof Blob) {
          const url = URL.createObjectURL(res);
          const a = document.createElement('a');
          a.href = url;
          a.download = `${baseTitle.replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 48) || 'sintesis'}.${format}`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
          toast.success(`Archivo .${format.toUpperCase()} exportado.`);
        }
        setExportState({ status: 'success', data: format });
      } catch (err) {
        const msg = await extractErrorMessage(err, 'No se pudo exportar la sintesis.');
        setExportState({ status: 'error', error: msg });
        toast.error(msg);
      }
    },
    [markdown, meta, specialist, mode, loadWorkspaceAssets]
  );

  const copyMarkdown = useCallback(async () => {
    if (!markdown.trim()) return;
    try {
      await navigator.clipboard.writeText(markdown);
      toast.success('Sintesis copiada al portapapeles.');
    } catch {
      toast.error('No se pudo copiar al portapapeles.');
    }
  }, [markdown]);

  return {
    inputMode,
    setInputMode,
    files,
    addFiles,
    removeFileAt,
    clearFiles,
    loadFromTrayAsset,
    pastedText,
    setPastedText,
    mode,
    setMode,
    depth,
    setDepth,
    outputLanguage,
    setOutputLanguage,
    customFocus,
    setCustomFocus,
    phase,
    markdown,
    meta,
    exportState,
    runSynthesis,
    cancel,
    exportResult,
    copyMarkdown,
  };
}
