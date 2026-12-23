import { describe, expect, it } from "vitest";
import { extensionOf, sourceExtensions, sourceRefusal, suggestedName } from "./sourceFormats";

describe("source formats", () => {
  it("expands capability formats into file extensions", () => {
    expect(sourceExtensions(["epub", "markdown", "html", "txt", "pdf"])).toEqual(["epub", "md", "markdown", "html", "htm", "txt", "text", "pdf"]);
  });

  it("reads the lower-case extension, ignoring dot files", () => {
    expect(extensionOf("Book.EPUB")).toBe("epub");
    expect(extensionOf("archive.tar.gz")).toBe("gz");
    expect(extensionOf(".hidden")).toBe("");
    expect(extensionOf("README")).toBe("");
  });

  it("refuses empty or unsupported sources, and waits for capabilities", () => {
    const extensions = sourceExtensions(["epub"]);
    expect(sourceRefusal({ name: "a.epub", size: 0 }, extensions)).toBe("empty");
    expect(sourceRefusal({ name: "a.docx", size: 10 }, extensions)).toBe("unsupported");
    expect(sourceRefusal({ name: "a.epub", size: 10 }, extensions)).toBeNull();
    expect(sourceRefusal({ name: "a.docx", size: 10 }, null)).toBeNull();
  });

  it("suggests the file name without its extension", () => {
    expect(suggestedName("The Great Gatsby.epub")).toBe("The Great Gatsby");
    expect(suggestedName(".epub")).toBe(".epub");
  });
});
