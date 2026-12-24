import { useCallback } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";

export interface AsyncState<T> {
  data: T | undefined;
  /** True only while there is no data yet for this key. */
  loading: boolean;
  /** True during any read, including a background refresh that keeps the data on screen. */
  fetching: boolean;
  error: unknown;
  reload: () => void;
  setData: (updater: T | ((prev: T | undefined) => T)) => void;
}

/**
 * Reads server data under a query key. The key names what the data is and whose it is
 * (`["workflow", projectId]`), so progress events and writes can refresh it by name, and data
 * cached for one project never shows under another. A refresh keeps the current data visible.
 */
export function useAsync<T>(
  key: QueryKey,
  /** Receives the query's abort signal; a superseded or unmounted read is cancelled. */
  loader: (signal: AbortSignal) => Promise<T>,
  options: { enabled?: boolean; refetchInterval?: number | false } = {},
): AsyncState<T> {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => loader(signal),
    enabled: options.enabled ?? true,
    refetchInterval: options.refetchInterval,
  });
  const { refetch } = query;
  const reload = useCallback(() => void refetch(), [refetch]);
  const setData = useCallback(
    (updater: T | ((prev: T | undefined) => T)) => client.setQueryData<T>(key, updater as T),
    // The key is compared by value; callers build it inline.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [client, JSON.stringify(key)],
  );
  return {
    data: query.data,
    loading: query.isPending && query.fetchStatus !== "idle",
    fetching: query.isFetching,
    error: query.error,
    reload,
    setData,
  };
}

/** Refresh every cached read whose key starts with `key`, e.g. `["terms", pid]`. */
export function useInvalidate() {
  const client = useQueryClient();
  return useCallback(
    (...keys: QueryKey[]) => Promise.all(keys.map((key) => client.invalidateQueries({ queryKey: key }))),
    [client],
  );
}
