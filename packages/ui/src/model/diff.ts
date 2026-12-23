export type DiffPart = { text: string; kind: "same" | "removed" | "added" };

const TOKEN = /[\u3400-\u9fff]|[^\s\u3400-\u9fff]+|\s+/gu;

function tokenize(text: string): string[] {
  return text.match(TOKEN) ?? [];
}

/**
 * Lightweight token diff for revision history: CJK characters count as single tokens, other
 * scripts as words; whitespace stays attached so the comparison keeps the original spacing.
 * Very large pairs fall back to whole-before / whole-after to keep the drawer responsive.
 */
export function diffText(before: string, after: string): DiffPart[] {
  if (before === after) return before ? [{ text: before, kind: "same" }] : [];
  const a = tokenize(before);
  const b = tokenize(after);
  if (a.length * b.length > 250_000) {
    return [
      { text: before, kind: "removed" },
      { text: after, kind: "added" },
    ];
  }
  const rows = a.length + 1;
  const cols = b.length + 1;
  const dp: Uint32Array[] = Array.from({ length: rows }, () => new Uint32Array(cols));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const parts: DiffPart[] = [];
  const push = (kind: DiffPart["kind"], text: string) => {
    const last = parts[parts.length - 1];
    if (last && last.kind === kind) last.text += text;
    else parts.push({ text, kind });
  };
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      push("same", a[i]);
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push("removed", a[i]);
      i += 1;
    } else {
      push("added", b[j]);
      j += 1;
    }
  }
  while (i < a.length) push("removed", a[i++]);
  while (j < b.length) push("added", b[j++]);
  return parts;
}
