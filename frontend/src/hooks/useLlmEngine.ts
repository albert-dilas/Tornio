'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  cancelLlmTask,
  deleteLocalLlmModel,
  extractErrorMessage,
  fetchLlmStatus,
  installLlmStack,
  installOllamaEngine,
  LlmAccelerationMode,
  LlmProviderId,
  LlmStatusResponse,
  pickLocalGgufModel,
  pullOllamaModel,
  unloadLocalLlmRuntime,
  updateLlmConfig,
} from '@/lib/api';
import { AsyncResourceState, getResourceData, MutationState } from '@/lib/fsm';
import { useSystemStore } from '@/store/useSystemStore';

export function useLlmEngine() {
  const [resource, setResource] = useState<AsyncResourceState<LlmStatusResponse>>({
    status: 'idle',
  });
  const [mutation, setMutation] = useState<MutationState<string>>({ status: 'idle' });
  const refreshSystemStatus = useSystemStore((s) => s.checkStatus);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadStatus = useCallback(async (refresh = false) => {
    setResource((prev) => {
      const existing = getResourceData(prev);
      return existing ? { status: 'revalidating', data: existing } : { status: 'loading' };
    });
    try {
      const data = await fetchLlmStatus(refresh);
      setResource({ status: 'ready', data });
      return data;
    } catch (err) {
      const msg = await extractErrorMessage(err, 'No se pudo consultar el motor LLM local.');
      setResource((prev) => ({
        status: 'error',
        error: msg,
        data: getResourceData(prev),
      }));
      return null;
    }
  }, []);

  useEffect(() => {
    void loadStatus(false);
  }, [loadStatus]);

  const statusData = getResourceData(resource);
  const taskRunning =
    statusData?.task.status === 'installing' || statusData?.task.status === 'downloading';

  useEffect(() => {
    if (!taskRunning) {
      if (pollTimerRef.current) {
        clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      return;
    }

    pollTimerRef.current = setInterval(async () => {
      try {
        const next = await fetchLlmStatus(false);
        setResource({ status: 'ready', data: next });
        if (next.task.status !== 'installing' && next.task.status !== 'downloading') {
          void refreshSystemStatus();
        }
      } catch {
        // Reintentara en el siguiente tick
      }
    }, 1000);

    return () => {
      if (pollTimerRef.current) {
        clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [taskRunning, refreshSystemStatus]);

  const runAction = useCallback(
    async (label: string, fn: () => Promise<LlmStatusResponse>) => {
      setMutation({ status: 'pending', label });
      try {
        const updated = await fn();
        setResource({ status: 'ready', data: updated });
        setMutation({ status: 'success', data: label });
        void refreshSystemStatus();
        return updated;
      } catch (err) {
        const msg = await extractErrorMessage(err, 'Operacion no completada.');
        setMutation({ status: 'error', error: msg });
        return null;
      }
    },
    [refreshSystemStatus]
  );

  const installStack = useCallback(
    (modelId?: string, acceleration: LlmAccelerationMode = 'auto') =>
      runAction('install', () => installLlmStack({ model_id: modelId, acceleration })),
    [runAction]
  );

  const saveConfig = useCallback(
    (patch: {
      provider?: LlmProviderId;
      active_model_id?: string;
      acceleration?: LlmAccelerationMode;
      ollama_url?: string;
      ollama_model?: string;
      openai_compat_url?: string;
      openai_compat_model?: string;
    }) => runAction('config', () => updateLlmConfig(patch)),
    [runAction]
  );

  const installOllama = useCallback(
    () => runAction('install_ollama', () => installOllamaEngine()),
    [runAction]
  );

  const pullOllama = useCallback(
    (tag: string) => runAction('pull_ollama', () => pullOllamaModel(tag)),
    [runAction]
  );

  const cancelTask = useCallback(
    () => runAction('cancel', () => cancelLlmTask()),
    [runAction]
  );

  const pickGguf = useCallback(
    () => runAction('pick_gguf', () => pickLocalGgufModel()),
    [runAction]
  );

  const deleteModel = useCallback(
    (modelId: string) => runAction('delete', () => deleteLocalLlmModel(modelId)),
    [runAction]
  );

  const unloadRuntime = useCallback(
    () => runAction('unload', () => unloadLocalLlmRuntime()),
    [runAction]
  );

  return {
    resource,
    data: statusData,
    mutation,
    taskRunning,
    refresh: () => loadStatus(true),
    installStack,
    saveConfig,
    installOllama,
    pullOllama,
    cancelTask,
    pickGguf,
    deleteModel,
    unloadRuntime,
  };
}
