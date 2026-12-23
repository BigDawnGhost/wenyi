# Standalone EPUB structure and exact write-back

Use the [reading map](book-structure.md) before changing structure. Start with
`book = wy.Epub.open(path, state_dir=private_folder)`; omit `state_dir` for temporary
history only. Reopen the same original and state folder, not each new export.
Record `book.source_sha256` and `book.revision`. `book.at(n)` pins a historical view.

1. Compare `book.spine`, `book.toc` (first nonempty tree in preorder), `book.navigation`
   (all NAV and NCX entries), `book.links` and `book.issues`. Check `entry.page`,
   `entry.fragment`, `entry.depth` and `entry.parent_index`. A working link can still
   land on the wrong page. Compare visible contents separately.
2. Inspect `page.title`, `page.headings`, `page.anchors`, `page.incoming` and
   `page.outgoing`. `page.units` contains the same units as `book.editor()`. Inline
   elements can split a word. Prefer [content edits](glossary.md) for label changes.
   Translation extraction may deduplicate labels; do not use it for exact source edits.
   Body text and notes are for reading: `book.edit(changes)` refuses to change them.
3. For structure, start `plan = book.edit()` or include a content batch with
   `book.edit(changes)`. Do not edit OPF or navigation XML fields in the same revision
   as tree operations. Each tree operation is projected to all declared directories.
4. Check `plan.preview()` for `changes`, chapters, remaining issues and navigation before/after.
   On authorization, `new = plan.commit("Describe the change")`, inspect `new.diff(book)`,
   then `output = new.export(destination)`. Verify `new.verify(output)` and follow
   the changed links in the actual export. Compare number of chapters, notes, styles
   and unrelated resources. `new.restore(n)` appends a restore; it never erases history.

## Structure operations

- `plan.toc.insert("Start", page, index=0)` inserts at a zero-based sibling position.
  Pass `parent=entry` for a child. Omit `index` to append.
- `plan.toc.update(entry, title="Opening", destination=heading)` accepts a heading
  with its own anchor. Use a page for an intentional page landing, or specify a decoded
  path and `fragment` without `#`. Do not guess a landing from the title alone.
- `plan.toc.move(entry, parent=None, index=1)` moves to the root, after detachment.
- `plan.toc.remove(entry)` removes navigation, not prose. Deleting descendants needs
  explicit `subtree=True`.
- `plan.toc.replace([wy.TocEntry("Opening", page)])` replaces the **entire** tree.
  Include all intended entries, nested `children` and end matter. Use only when the
  whole outline is known, including when missing or divergent trees prevent local edits.
  Prefer incremental changes to retain label markup.

For exact link repairs, `book.nodes(resource)` exposes node indices and existing
attributes. Use `plan.set_field(resource, node, "href", expected=old, value=new_href)`.
Here links are relative to that resource. Never use node numbers from another revision.
Keep the actual exported path; a changed source requires separate matching project state.
