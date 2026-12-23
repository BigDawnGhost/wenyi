/**
 * Pure helpers for the create-project source picker: which file extensions the backend's input
 * formats accept, and why a chosen file would be refused before anything is uploaded.
 */

const FORMAT_EXTENSIONS: Record<string, string[]> = {
  markdown: ["md", "markdown"],
  html: ["html", "htm"],
  text: ["txt", "text"],
  txt: ["txt", "text"],
};

/** File extensions (lower case, no dot) for the `/capabilities` input formats. */
export function sourceExtensions(formats: readonly string[]): string[] {
  return formats.flatMap((format) => FORMAT_EXTENSIONS[format] ?? [format]);
}

/** Lower-case extension of a file name, or "" when it has none. */
export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export type SourceRefusal = "empty" | "unsupported";

/** Why a source cannot be used, or null when it can; unknown formats wait for capabilities. */
export function sourceRefusal(source: { name: string; size: number }, extensions: readonly string[] | null): SourceRefusal | null {
  if (!source.size) return "empty";
  if (extensions && !extensions.includes(extensionOf(source.name))) return "unsupported";
  return null;
}

/** A project name suggested from the file name: the name without its extension. */
export function suggestedName(fileName: string): string {
  return fileName.replace(/\.[^.]+$/, "").trim() || fileName;
}
