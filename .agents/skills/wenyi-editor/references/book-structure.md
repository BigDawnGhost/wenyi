# What good book structure means

Reconstruct **this edition's intended reading experience** before proposing changes.
A reader should be able to read straight through, jump to a named section and return
from a note without losing their place. Wenyi should see coherent translation units in
the same order. A clean validator report proves none of this. Preserve a good structure;
an assessment can legitimately end with no edits.

## Infer the outline

1. Identify the organizing principle from independent evidence. Look at front matter,
   representative openings, transitions and the ending. Distinguish editorial divisions
   from production artifacts such as file breaks, running heads and page numbers.
2. Build a compact map in reading order: **parent / section identity / intended opening /
   extent to the next peer or higher division / navigation labels and actual landings /
   evidence and uncertainty**. Identify a section by context, not just a title or ordinal.
   Distinguish what is printed from what you infer.
3. Reconcile the map with the spine, body, visible contents page, NAV, NCX and page titles
   where present. None is always authoritative. Two directories copied from the same
   source are not independent evidence. Follow each relevant link to its resolved path
   **and fragment**. Compare what actually opens with its label, parent and neighbors.

Adapt the map to the work. A collection may repeat “Introduction” under different
authors. A play can have acts, scenes and speaker names that all use bold text.
A dictionary may need a thematic index and alphabetical reading order. A parallel
edition may intentionally repeat a passage in another language. These are reasons
to examine the edition, not templates to impose.

## Weigh traces of conversion

Converted files often share some traces. Each needs a judgment, not a cleanup:

- **A page title that is a file name** does not affect the translation. Repair it if the user
  wants a tidy file.
- **Pages after the last contents entry**, often advertisements, are translated with the last
  chapter. Tell the user; pages cannot be removed here.
- **A page list (`pageList`, `page-map.xml`)** holds the page numbers of the printed book.
  Keep it.
- **A page with only a heading** may be an intended part divider. Compare it with the outline.

## Judge the result from three perspectives

- **Continuous reading:** Text appears in order without accidental gaps or repetition.
  Headings introduce the right text. Preserve front and back matter, illustrations,
  captions, verse, tables and note relationships. A chapter may span files; one file may
  contain many chapters.
- **Navigation:** A label predicts where a reader lands, including the correct volume or
  part when numbering restarts. Different views can have different depth, shortened
  labels or typography. A parent and its first child may legitimately share an opening.
  Conversely, two valid links can be swapped. Neither string equality nor distinct
  destination counts establish correctness.
- **Translation:** Compare intended divisions with [Wenyi's actual units](translation-units.md).
  Report translation tradeoffs separately from reader-facing defects.

## Propose the smallest supported change and prove it

For each discrepancy, describe what the reader or Wenyi gets, what they should get,
and why. Preserve intentional variants, prose, anchors, styles and links. When several
interpretations fit, present them and ask about consequential choices. If the SDK
cannot express a safe fix, describe the limitation rather than approximating it with
a destructive text change.

Compare the dry-run chapter list and exported book with the map. Follow changed links
and check the opening, transitions, adjacent sections, notes and ending for unintended
changes. For translations inspect the requested monolingual and bilingual outputs.
Report what was verified exhaustively versus sampled, remaining ambiguities and checks
not performed. Do not claim a reader test from XML inspection alone.
