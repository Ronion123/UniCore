import { useCallback, useEffect, useRef, useState } from 'react';

export interface AsyncState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  reload: (silent?: boolean) => void;
  setData: (value: T | null) => void;
}

/**
 * 轻量异步数据 hook：挂载加载、可选轮询（页面隐藏时暂停）、手动 reload。
 * deps 变化时重新加载（传 `[]` 表示只按轮询刷新）。
 */
export function useAsync<T>(
  loader: () => Promise<T>,
  deps: unknown[] = [],
  options: { pollMs?: number; enabled?: boolean } = {},
): AsyncState<T> {
  const { pollMs, enabled = true } = options;
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const aliveRef = useRef(true);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const value = await loaderRef.current();
      if (aliveRef.current) {
        setData(value);
        setError(null);
      }
    } catch (err) {
      if (aliveRef.current) {
        setError((err as Error).message || '加载失败');
      }
    } finally {
      if (aliveRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    if (enabled) void load();
    return () => {
      aliveRef.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled]);

  useEffect(() => {
    if (!pollMs || !enabled) return undefined;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void load(true);
    }, pollMs);
    return () => window.clearInterval(timer);
  }, [pollMs, enabled, load]);

  return {
    data,
    loading,
    error,
    reload: (silent = false) => {
      void load(silent);
    },
    setData,
  };
}
