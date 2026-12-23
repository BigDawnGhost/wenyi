# Standalone EPUB structure and exact write-back

Use the [reading map](book-structure.md) before changing structure. The
[API reference](api.md#epub) lists what can be edited, what cannot, and every result.

Start with `book = wy.Epub.open(path, state_dir=private_folder)`; omit `state_dir` for
temporary history only. Tell the user which folder you chose. Reopen the same original
with it, not each new export. Record `book.source_sha256` and `book.revision`.

1. Compare `book.spine`, `book.toc`, `book.navigation`, `book.links`, `book.issues` and the
   visible contents page. A working link can still land on the wrong page. Take paths from
   `book.resources`, never guess them.
2. Inspect the title, headings, anchors and links of the pages in question. Inline elements
   can split a word. Prefer [content edits](glossary.md) for labels and `plan.set_field` for
   single links.
3. Use single `plan.toc` operations where possible. Use `plan.toc.replace` only when the whole
   outline is known, including children and end matter, for example when missing or divergent
   trees prevent local edits. Do not guess a landing from the title alone.
4. Compare `plan.preview()` with the reading map: changes, chapters, entries before and after,
   remaining issues. If a change is not supported, say so instead of approximating it.
5. After approval commit, inspect `new.diff(book)` and export. Use **the returned path**: an
   existing file is kept and the new one gets a number. Check `new.verify(output)`, follow the
   changed links in that file and compare chapters, notes, styles and unrelated resources.

A changed source requires separate matching project state.
