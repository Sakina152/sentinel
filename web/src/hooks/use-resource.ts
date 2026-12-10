"use client";

import { useCallback, useEffect, useState } from "react";
import { useApi } from "@/components/providers";
import type { SentinelApi } from "@/lib/api";

interface State<T> {
  key: string;
  data?: T;
  error?: unknown;
}

/**
 * Load data from the API (real or demo). `key` identifies the request: when it changes, the
 * resource reloads. Loading is derived (the settled key differs from the wanted key), so no
 * state is set synchronously inside the effect.
 */
export function useResource<T>(load: (api: SentinelApi) => Promise<T>, key: string) {
  const api = useApi();
  const [nonce, setNonce] = useState(0);
  const wanted = `${api.demo ? "demo" : "live"}|${key}|${nonce}`;
  const [state, setState] = useState<State<T>>({ key: "" });

  useEffect(() => {
    let live = true;
    load(api).then(
      (data) => live && setState({ key: wanted, data }),
      (error: unknown) => live && setState({ key: wanted, error }),
    );
    return () => {
      live = false;
    };
    // `load` is usually an inline arrow; the request is identified by `wanted`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, api]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const settled = state.key === wanted;
  return {
    data: state.data,
    error: settled ? state.error : undefined,
    loading: !settled,
    reload,
  };
}
