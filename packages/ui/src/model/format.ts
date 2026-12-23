/** Locale-neutral formatting helpers shared with host-owned panels (`@wenyi/ui/format`). */

/** Human-readable byte size with one decimal, e.g. "1.5 MB"; "—" when unknown or zero. */
export function formatBytes(bytes?: number | null): string {
  if (!bytes) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let index = 0;
  let value = bytes;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index++;
  }
  return `${value.toFixed(1)} ${units[index]}`;
}
