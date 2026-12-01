'use client';

import React, { useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  Download,
  FolderOpen,
  HardDrive,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
  X,
  Zap,
  AlertTriangle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { InlineSpinner, ProgressBar } from '@/components/ui/Loaders';
import { LlmAccelerationMode, LlmProviderId } from '@/lib/api';
import { isMutationPending } from '@/lib/fsm';
import { useLlmEngine } from '@/hooks/useLlmEngine';
import { useI18n } from '@/i18n';

interface LlmSetupCardProps {
  engine: ReturnType<typeof useLlmEngine>;
  compact?: boolean;
}

export default function LlmSetupCard({ engine, compact = false }: LlmSetupCardProps) {
  const { locale } = useI18n();
  const isEn = locale === 'en';
  const { data, resource, mutation, taskRunning } = engine;

  const [tab, setTab] = useState<LlmProviderId>(data?.provider || 'llama_cpp');
  const [selectedAccel, setSelectedAccel] = useState<LlmAccelerationMode>(
    data?.config.acceleration || 'auto'
  );
  const [ollamaUrl, setOllamaUrl] = useState<string>(
    data?.config.ollama_url || 'http://127.0.0.1:11434'
  );
  const [compatUrl, setCompatUrl] = useState<string>(
    data?.config.openai_compat_url || 'http://127.0.0.1:1234'
  );
  const [compatModel, setCompatModel] = useState<string>(
    data?.config.openai_compat_model || ''
  );

  if (resource.status === 'loading' && !data) {
    return (
      <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] p-5 flex items-center gap-3 text-xs text-[var(--fg-muted)]">
        <InlineSpinner size="sm" />
        <span>
          {isEn
            ? 'Inspecting CPU, RAM, GPU acceleration and local LLM models...'
            : 'Detectando CPU, RAM, aceleracion GPU y modelos LLM locales...'}
        </span>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="rounded-[var(--radius-card)] border border-red-500/30 bg-red-500/5 p-4 flex items-center justify-between gap-3 text-xs">
        <span className="text-red-600 dark:text-red-400">
          {resource.status === 'error'
            ? resource.error
            : isEn
            ? 'Could not reach the local LLM service.'
            : 'No se pudo consultar el servicio de motor LLM local.'}
        </span>
        <button
          type="button"
          onClick={() => void engine.refresh()}
          className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface)] text-[var(--fg)] font-medium"
        >
          {isEn ? 'Retry' : 'Reintentar'}
        </button>
      </div>
    );
  }

  const hw = data.hardware;
  const busy = isMutationPending(mutation);

  const handleInstallModel = async (modelId: string) => {
    const res = await engine.installStack(modelId, selectedAccel);
    if (res) {
      toast.success(
        isEn
          ? 'Local runtime & model download started.'
          : 'Instalacion local de motor y modelo iniciada.'
      );
    } else if (mutation.status === 'error') {
      toast.error(mutation.error);
    }
  };

  const handleActivateInstalled = async (modelId: string) => {
    const res = await engine.saveConfig({
      provider: 'llama_cpp',
      active_model_id: modelId,
      acceleration: selectedAccel,
    });
    if (res) {
      toast.success(isEn ? 'Active local model updated.' : 'Modelo local activo actualizado.');
    }
  };

  const handleConnectOllama = async (modelTag?: string) => {
    const res = await engine.saveConfig({
      provider: 'ollama',
      ollama_url: ollamaUrl.trim() || 'http://127.0.0.1:11434',
      ollama_model: modelTag || data.external.ollama.models[0] || '',
    });
    if (res) {
      toast.success(isEn ? 'Connected to local Ollama.' : 'Conectado a Ollama local.');
    }
  };

  const handleConnectCompat = async () => {
    const res = await engine.saveConfig({
      provider: 'openai_compat',
      openai_compat_url: compatUrl.trim() || 'http://127.0.0.1:1234',
      openai_compat_model: compatModel.trim() || data.external.openai_compat.models[0] || '',
    });
    if (res) {
      toast.success(
        isEn ? 'Connected to local OpenAI-compatible server.' : 'Conectado al servidor local.'
      );
    }
  };

  return (
    <div className="rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
      {/* Cabecera Hardware + Estado */}
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-sm font-semibold text-[var(--fg)]">
              {isEn ? 'Local AI Engine Setup (127.0.0.1)' : 'Motor de IA Local (127.0.0.1)'}
            </h2>
            {data.ready ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                <CheckCircle2 className="w-3 h-3" />
                {data.active_engine} · {data.active_model_id}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-300">
                <AlertTriangle className="w-3 h-3" />
                {isEn ? 'Model required to synthesize' : 'Requiere modelo local para resumir'}
              </span>
            )}
          </div>
          <p className="text-xs text-[var(--fg-muted)] leading-relaxed">
            {isEn
              ? 'Every summary is written by a real local language model calibrated to your PC hardware. Zero cloud uploads.'
              : 'Cada sintesis es redactada por un modelo de lenguaje local calibrado a tu PC. Sin envios a la nube.'}
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {data.llama_cpp.runtime.server_running && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void engine.unloadRuntime()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-medium text-[var(--fg-muted)] hover:text-[var(--fg)] transition-colors"
            >
              <Zap className="w-3 h-3" />
              <span>{isEn ? 'Free RAM' : 'Liberar RAM'}</span>
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void engine.refresh()}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-medium text-[var(--fg-muted)] hover:text-[var(--fg)] transition-colors"
          >
            <RefreshCw className="w-3 h-3" />
            <span>{isEn ? 'Re-scan' : 'Re-escanear'}</span>
          </button>
        </div>
      </div>

      {/* Telemetria real del equipo */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-xs">
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2.5">
          <span className="text-[10px] font-mono uppercase text-[var(--fg-muted)] block">CPU</span>
          <span className="font-semibold text-[var(--fg)]">
            {hw.cpu_physical_cores}C / {hw.cpu_logical_cores}T {hw.has_avx2 ? '· AVX2' : '· Compat'}
          </span>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2.5">
          <span className="text-[10px] font-mono uppercase text-[var(--fg-muted)] block">RAM</span>
          <span className="font-semibold text-[var(--fg)]">
            {hw.available_ram_gb} / {hw.total_ram_gb} GB
          </span>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2.5">
          <span className="text-[10px] font-mono uppercase text-[var(--fg-muted)] block">GPU</span>
          <span className="font-semibold text-[var(--fg)] truncate block" title={hw.gpu?.name || 'CPU'}>
            {hw.gpu ? `${hw.gpu.name}${hw.gpu.vram_gb > 0 ? ` (${hw.gpu.vram_gb} GB)` : ''}` : 'Solo CPU'}
          </span>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] p-2.5">
            <span className="text-[10px] font-mono uppercase text-[var(--fg-muted)] block">
              {isEn ? 'Acceleration' : 'Aceleración'}
            </span>
          <span className="font-semibold text-[var(--fg)]">
            {hw.vulkan_available ? 'Vulkan GPU -> CPU Fallback' : 'CPU Multi-Hilo Seguro'}
          </span>
        </div>
      </div>

      {/* Progreso de descarga / instalacion en tiempo real */}
      {(taskRunning || data.task.status === 'failed') && (
        <div
          className={`rounded-[var(--radius-control)] border p-3.5 space-y-2 ${
            data.task.status === 'failed'
              ? 'border-red-500/30 bg-red-500/5'
              : 'border-[var(--border)] bg-[var(--bg)]'
          }`}
        >
          <div className="flex items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              {taskRunning && <InlineSpinner size="xs" />}
              <span className="font-medium text-[var(--fg)] truncate">
                {data.task.message || data.task.stage}
              </span>
            </div>
            <div className="flex items-center gap-2 shrink-0 font-mono text-[11px] text-[var(--fg-muted)]">
              {taskRunning && data.task.speed_mb_s > 0 && <span>{data.task.speed_mb_s} MB/s</span>}
              {taskRunning && <span>{Math.round(data.task.percent)}%</span>}
              {taskRunning && (
                <button
                  type="button"
                  onClick={() => void engine.cancelTask()}
                  className="p-1 rounded hover:bg-[var(--surface)] text-[var(--fg-muted)] hover:text-red-500"
                  title={isEn ? 'Cancel download' : 'Cancelar descarga'}
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>
          {taskRunning && (
            <ProgressBar
              value={data.task.percent > 0 ? data.task.percent : undefined}
              indeterminate={data.task.percent <= 0}
              label={data.task.stage}
            />
          )}
        </div>
      )}

      {/* Selector de proveedor local */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[var(--border)] pb-2.5">
        {(
          [
            {
              id: 'llama_cpp',
              label: isEn ? 'Portable llama.cpp (Recommended)' : 'llama.cpp Portable (Recomendado)',
              icon: Cpu,
            },
            {
              id: 'ollama',
              label: `Ollama Local${data.external.ollama.running ? ' (Activo)' : ''}`,
              icon: Server,
            },
            {
              id: 'openai_compat',
              label: isEn ? 'LM Studio / Local API' : 'LM Studio / API Local',
              icon: HardDrive,
            },
          ] as const
        ).map(({ id, label, icon: Icon }) => {
          const active = tab === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[var(--radius-control)] text-xs font-medium transition-colors border ${
                active
                  ? 'border-[var(--accent)] bg-[var(--bg)] text-[var(--fg)]'
                  : 'border-transparent text-[var(--fg-muted)] hover:text-[var(--fg)]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: llama.cpp portable autocontenido */}
      {tab === 'llama_cpp' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2">
              <span className="text-[var(--fg-muted)]">
                {isEn ? 'Hardware mode:' : 'Modo de aceleracion:'}
              </span>
              <select
                value={selectedAccel}
                onChange={(e) => {
                  const next = e.target.value as LlmAccelerationMode;
                  setSelectedAccel(next);
                  void engine.saveConfig({ acceleration: next });
                }}
                className="px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--fg)]"
              >
                <option value="auto">
                  {isEn ? 'Auto (GPU Vulkan + CPU fallback)' : 'Automatico (GPU Vulkan + fallback CPU)'}
                </option>
                <option value="vulkan">Vulkan GPU (NVIDIA / AMD / Intel)</option>
                <option value="cpu">{isEn ? 'CPU Safe Mode' : 'Solo CPU Seguro'}</option>
              </select>
            </div>

            <button
              type="button"
              disabled={busy || taskRunning}
              onClick={() => void engine.pickGguf()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-medium text-[var(--fg)] hover:border-[var(--accent)] transition-colors"
            >
              <FolderOpen className="w-3.5 h-3.5" />
              <span>{isEn ? 'Link local .GGUF' : 'Vincular .GGUF local'}</span>
            </button>
          </div>

          <div className={`grid grid-cols-1 ${compact ? 'md:grid-cols-2' : 'md:grid-cols-2'} gap-2.5`}>
            {data.catalog.map((item) => {
              const isCurrent = data.provider === 'llama_cpp' && data.active_model_id === item.id;
              return (
                <div
                  key={item.id}
                  className={`rounded-[var(--radius-control)] border p-3 flex flex-col justify-between gap-2.5 transition-colors ${
                    isCurrent
                      ? 'border-[var(--accent)] bg-[var(--bg)]'
                      : 'border-[var(--border)] bg-[var(--bg)]/60'
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <span className="text-xs font-semibold text-[var(--fg)] block">
                          {item.name}
                        </span>
                        <span className="text-[10px] font-mono text-[var(--fg-muted)]">
                          {item.quantization} · {(item.size_mb / 1024).toFixed(2)} GB · {item.license}
                        </span>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {item.recommended && (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-[var(--accent)]/15 text-[var(--accent)]">
                            {isEn ? 'Recommended for PC' : 'Recomendado para tu PC'}
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="text-[11px] text-[var(--fg-muted)] leading-relaxed">
                      {isEn ? item.summary_en : item.summary_es}
                    </p>
                    {!item.fits_hardware && (
                      <p className="text-[10px] text-amber-600 dark:text-amber-400">
                        {isEn
                          ? `Needs ~${item.min_ram_gb} GB RAM (may run slowly on this PC).`
                          : `Sugiere ${item.min_ram_gb} GB RAM (puede ir lento en este equipo).`}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-1.5 border-t border-[var(--border)]">
                    {item.installed ? (
                      <>
                        <button
                          type="button"
                          disabled={busy || isCurrent}
                          onClick={() => void handleActivateInstalled(item.id)}
                          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-control)] text-[11px] font-semibold transition-colors ${
                            isCurrent
                              ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 cursor-default'
                              : 'border border-[var(--border)] bg-[var(--surface)] text-[var(--fg)] hover:border-[var(--accent)]'
                          }`}
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          <span>
                            {isCurrent
                              ? isEn
                                ? 'Active'
                                : 'Activo'
                              : isEn
                              ? 'Use model'
                              : 'Activar'}
                          </span>
                        </button>
                        <button
                          type="button"
                          disabled={busy || taskRunning}
                          onClick={() => void engine.deleteModel(item.id)}
                          className="p-1.5 rounded-[var(--radius-control)] text-[var(--fg-muted)] hover:text-red-500 transition-colors"
                          title={isEn ? 'Delete downloaded model' : 'Eliminar modelo del disco'}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={busy || taskRunning}
                        onClick={() => void handleInstallModel(item.id)}
                        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[var(--radius-control)] text-[11px] font-semibold transition-all disabled:opacity-50 ${
                          item.recommended
                            ? 'hover:opacity-90'
                            : 'border border-[var(--border)] bg-[var(--surface)] text-[var(--fg)] hover:border-[var(--accent)]'
                        }`}
                        style={
                          item.recommended
                            ? { backgroundColor: 'var(--accent)', color: 'var(--accent-fg)' }
                            : undefined
                        }
                      >
                        <Download className="w-3 h-3" />
                        <span>
                          {data.llama_cpp.installed
                            ? isEn
                              ? 'Download model'
                              : 'Descargar modelo'
                            : isEn
                            ? 'Install runtime + model'
                            : 'Instalar motor + modelo'}
                        </span>
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* TAB 2: Ollama Local */}
      {tab === 'ollama' && (
        <div className="space-y-3 text-xs">
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              value={ollamaUrl}
              onChange={(e) => setOllamaUrl(e.target.value)}
              placeholder="http://127.0.0.1:11434"
              className="flex-1 px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] font-mono text-xs text-[var(--fg)]"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleConnectOllama()}
              className="px-3.5 py-1.5 rounded-[var(--radius-control)] font-semibold"
              style={{ backgroundColor: 'var(--accent)', color: 'var(--accent-fg)' }}
            >
              {isEn ? 'Connect Ollama' : 'Conectar Ollama'}
            </button>
            {!data.external.ollama.installed && data.winget_available && (
              <button
                type="button"
                disabled={busy || taskRunning}
                onClick={() => void engine.installOllama()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] font-medium text-[var(--fg)]"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{isEn ? 'Install via WinGet' : 'Instalar con WinGet'}</span>
              </button>
            )}
          </div>

          {data.external.ollama.running ? (
            <div className="space-y-2">
              {data.external.ollama.models.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {data.external.ollama.models.map((tag) => {
                    const active = data.provider === 'ollama' && data.active_model_id === tag;
                    return (
                      <button
                        key={tag}
                        type="button"
                        onClick={() => void handleConnectOllama(tag)}
                        className={`px-2.5 py-1 rounded-[var(--radius-control)] border font-mono text-[11px] transition-colors ${
                          active
                            ? 'border-[var(--accent)] bg-[var(--accent)]/10 text-[var(--fg)] font-semibold'
                            : 'border-[var(--border)] bg-[var(--bg)] text-[var(--fg-muted)] hover:text-[var(--fg)]'
                        }`}
                      >
                        {tag}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="text-[var(--fg-muted)]">
                  {isEn
                    ? 'Ollama is running with no models yet. Pull a lightweight model in 1 click:'
                    : 'Ollama esta activo pero sin modelos. Descarga uno ligero en 1 clic:'}
                </p>
              )}
              <div className="flex flex-wrap gap-2 pt-1">
                {['qwen2.5:1.5b', 'qwen2.5:3b', 'qwen2.5:7b'].map((tag) => (
                  <button
                    key={tag}
                    type="button"
                    disabled={busy || taskRunning}
                    onClick={() => void engine.pullOllama(tag)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] text-[11px] font-mono text-[var(--fg)] hover:border-[var(--accent)]"
                  >
                    <Download className="w-3 h-3" />
                    <span>ollama pull {tag}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <p className="text-[var(--fg-muted)]">
              {isEn
                ? 'Ollama was not detected on http://127.0.0.1:11434. Launch Ollama or use the built-in Portable llama.cpp engine without external apps.'
                : 'No se detecto Ollama activo en http://127.0.0.1:11434. Abre Ollama o usa el motor portable llama.cpp integrado sin instalar aplicaciones externas.'}
            </p>
          )}
        </div>
      )}

      {/* TAB 3: LM Studio / Jan / OpenAI-Compatible Local */}
      {tab === 'openai_compat' && (
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <input
              type="text"
              value={compatUrl}
              onChange={(e) => setCompatUrl(e.target.value)}
              placeholder="http://127.0.0.1:1234"
              className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] font-mono text-xs text-[var(--fg)]"
            />
            <input
              type="text"
              value={compatModel}
              onChange={(e) => setCompatModel(e.target.value)}
              placeholder={
                data.external.openai_compat.models[0] ||
                (isEn ? 'Loaded model ID (auto-detected)' : 'ID del modelo cargado (autodetectado)')
              }
              className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] font-mono text-xs text-[var(--fg)]"
            />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--fg-muted)]">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
              {isEn
                ? 'Strict loopback only (127.0.0.1 / localhost).'
                : 'Solo hosts locales (127.0.0.1 / localhost).'}
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleConnectCompat()}
              className="px-3.5 py-1.5 rounded-[var(--radius-control)] font-semibold"
              style={{ backgroundColor: 'var(--accent)', color: 'var(--accent-fg)' }}
            >
              {isEn ? 'Connect Local API' : 'Conectar API Local'}
            </button>
          </div>
        </div>
      )}

      {hw.notes.length > 0 && (
        <div className="text-[11px] text-[var(--fg-muted)] flex items-start gap-2 pt-1 border-t border-[var(--border)]">
          <ShieldCheck className="w-3.5 h-3.5 shrink-0 mt-0.5 text-emerald-500" />
          <span>{hw.notes.join(' ')}</span>
        </div>
      )}
    </div>
  );
}
