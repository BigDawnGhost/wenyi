import { useCallback, useState } from "react";
import { platform, type PreferenceKey } from "../platform";

/**
 * A presentation preference kept by the host (never sent to the server). Invalid or unavailable
 * stored values fall back to the given default.
 */
export function useStoredPreference<T>(
  key: PreferenceKey,
  fallback: T,
  isValid: (value: unknown) => boolean,
): [T, (next: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = platform().preferences.get(key);
      if (raw === null) return fallback;
      const parsed: unknown = JSON.parse(raw);
      return isValid(parsed) ? (parsed as T) : fallback;
    } catch {
      return fallback;
    }
  });

  const update = useCallback(
    (next: T) => {
      setValue(next);
      try {
        platform().preferences.set(key, JSON.stringify(next));
      } catch {
        /* Storage unavailable: the preference still holds for this session. */
      }
    },
    [key],
  );

  return [value, update];
}
