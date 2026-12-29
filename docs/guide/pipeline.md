# Translation workflow

Wenyi prepares a book before translating its chapters, saves completed work as it
goes, then reviews and exports the translation. This guide explains the choices that
affect quality, time, cost, and recovery. For commands, use the [CLI guide](cli.md);
for settings, use the [configuration reference](../reference/configuration.md).
Input preservation and export limitations belong to the
[format reference](../reference/formats.md).

<a id="overview"></a>

## The default workflow

1. Parse and save the source.
2. Prepare chapter digests, style guidance and a whole-book synopsis.
3. Translate and polish chapters, align formatting and update the glossary.
4. Review the complete book and publish revisions when Autofix is enabled.
5. Export the saved translation.

The defaults are standard translation, whole-book understanding, polishing,
annotation alignment, final Review, and **Autofix publishing enabled**.
Three drafts + synthesis and incremental glossary notes are opt-in.
The default export is monolingual; a bilingual edition is optional.

![Translation, terminology and review sequence: batches save text before extracting terms; Review checks evidence in a working copy, and Autofix verifies saved text before publishing revisions.](../images/translation-sequence.svg)

<a id="quality-and-cost"></a>

### Quality and cost choices

| Choice | What it buys | Cost or limitation |
| --- | --- | --- |
| Whole-book understanding | Chapter facts and an overview before the first body batch | Reads all chapter source text; long chapters need multiple prescan calls |
| Polishing | A second pass for target-language expression | Adds a model call to a normal standard batch; fluency is not proof of fidelity |
| Three drafts + synthesis | Three independent attempts followed by source-aware synthesis | Normally four body-stage calls instead of two with standard translation and polishing |
| Annotation/style alignment | Places links and mixed formatting in translated text | Translated partial spans can require additional model calls; uncertain placements use format-specific fallbacks |
| Review and Autofix | Whole-book consistency checks, evidence gathering and revisions | Can make several passes and additional Fixer calls; publishing changes the saved translation |
| Larger context or terminology evidence | More cross-passage evidence | Larger prompts and, for evidence production, additional calls |

Disabling a stage reduces its work, not necessarily the total cost in a predictable
ratio. Retries, output length, reasoning tokens, and provider prices matter. Prompt
prefix reuse may help provider caching but does not guarantee a cache hit.
None of these options guarantees a more accurate translation; compare representative
passages and review important results yourself.

<a id="preparation"></a>

## Preparation before translation

Parsing identifies chapters and paragraphs without calling a translation model.
`wenyi parse` and Web/Desktop upload parsing save a read-only
[source snapshot](../reference/formats.md#source-snapshots). PDF parsing can still
require MinerU or BabelDOC. Parsing alone does not initialize translation state.

`prepare`, or preparation at the start of `translate`, then:

1. Detects the source language from a passage in the middle of the body text when
   `language.source` is `auto`. An explicit source language skips that request.
2. With `pipeline.book_understanding: true`, summarizes the **headings and prose of
   every chapter**, splitting long chapters into bounded chunks. Notes, image
   descriptions, captions and page headers are not summarized, nor is a chapter with
   only a heading.
3. Builds style guidance from five passages spread across the body text, leaving out
   contents pages, notes and other front and back matter, with chapter digests as
   factual context.
4. Builds the whole-book synopsis from that guidance and the chapter digests.

Preparation **does not translate body text or extract glossary entries**. It keeps
existing project terms, including imported mappings. Turning off book understanding
skips chapter digests and the synopsis, not style analysis.

With book understanding enabled, a chapter containing prose must have a usable digest
before body translation starts. Digest failure stops preparation; a failed whole-book
synopsis produces a warning and allows translation to use the chapter digests instead.
Complete successful digests and style analysis are reusable on a matching retry.
An unfinished chapter's individual prescan chunks are not separately checkpointed.

<a id="context-and-glossary"></a>

## Translation context and the glossary

Chapters and body batches progress in source order. A normal batch receives style
guidance, the book synopsis, its chapter digest, the **full current glossary**,
relevant source notes, recent translated text, the requested source, and one following
source segment as a read-only reference. The following segment helps with continuity;
it is not translated early or included in the expected output count.

Recent translation is reconstructed from saved targets, including preceding chapters.
`pipeline.rolling_context_tokens` defaults to 512 tokens.
It favors complete recent paragraphs; an oversized newest
paragraph contributes only its tail. Setting the budget to zero removes preceding
translation, not the following source reference. BabelDOC uses a
[layout-aware context boundary](../reference/formats.md#babeldoc) instead.

Ordinary glossary extraction starts with completed source-and-translation pairs.
Without imported terms, the first batch therefore has no predefined mappings.
New terms and conflicts inform later batches; they do not automatically rewrite
earlier translations. The glossary is authoritative for names and people; style
guidance describes only the writing.

Each pending body batch receives all current mappings, including terms absent from
its chapter. Fresh Reviewer requests receive the complete final glossary.
This favors book-wide consistency at the cost of larger prompts. Evidence queries
and individual Fixers can use relevant subsets.

After EPUB body translation, Wenyi completes the parsed navigation tree and adds its
source-and-translation pairs to the glossary before final Review, including nested,
reused and previously saved titles. Existing glossary translations are retained;
different navigation translations become conflicts for resolution. Review uses these
mappings to check body headings, visible contents and prose. Publishing its revisions
requires Autofix. With Review disabled, navigation terms are still saved, but this
step does not synchronize body text or visible contents during export.

No person discovery or whole-book terminology verification runs before translation. Terms are extracted after translation; optional [incremental CLI notes](cli.md#terminology-context) maintain cited facts.

<a id="three-draft-precision"></a>

## Three drafts + synthesis

`pipeline.translation_mode: three_draft_synthesis` means **three independent drafts followed
by one source-aware synthesis**, not choosing a winning draft.
Polishing must be enabled.

```text
Same frozen source and context
  ├─ independent draft T1 ─┐
  ├─ independent draft T2 ─┼─ source-aware synthesis → final translation
  └─ independent draft T3 ─┘
```

The three drafts run concurrently and do not see one another. Synthesis receives
their proposals as fallible data, prioritizes the source, and combines useful parts.
There is no independent accuracy judge. The stored before-polish comparison is T1,
not a draft certified to be the most accurate.

A normal batch makes three draft calls and one synthesis call,
versus one translation and one polish call in standard mode. It uses the same model
routes and output limits. Four versus two calls does **not** mean a fixed 2× price:
input sizes, output tokens, retries and the other book stages still count.

If a draft or synthesis cannot produce a usable result after the configured retries,
the batch stops instead of silently switching to single-paragraph translation.
Only the failed stage is retried; compatible successful drafts remain reusable on resume.

Use the same source, mode, context and model settings to reuse pending checkpoints.
Changing the mode does not redo completed formal translations. Commands and
creation-time project choices are documented in the
[CLI guide](cli.md) and [configuration reference](../reference/configuration.md).

## Review and Autofix

Review requires every chapter to be translated. It examines contiguous chunks with
the final glossary, can request evidence for uncertain issues, reconciles conflicting
recommendations, and may propose revisions. Additional rounds recheck the revised
text and add model usage.

> [!WARNING]
> `pipeline.review_autofix` defaults to `true`, so Review can change the saved
> translation. It never changes the glossary.

| What you want | What to use |
| --- | --- |
| Suggestions only, in the complete workflow | `pipeline.review_autofix: false` |
| Suggestions only, from a separate Review | `wenyi review book.epub --no-autofix` |
| Apply fixes even when YAML turns them off | `wenyi review book.epub --autofix` |
| Skip automatic Review after translation | `pipeline.review: false` or `translate --no-review` |

Turning Autofix off prevents new changes, but is not an undo. If an earlier run was
interrupted while writing fixes, the next Review finishes writing them first, even with
`--no-autofix`.

You can still run `wenyi review` when automatic Review is off. If the translation,
glossary, guidance, language policy and models are unchanged, Review reuses a completed
result or resumes unfinished work. Otherwise, it may start again and use more tokens.

Review may stop at its round budget, with unresolved issues, or after detecting no
progress or a revision cycle. A later pass not reporting an issue again is not proof
that its replacement is correct. Inspect the saved result before relying on a
publication for accuracy-sensitive work.

## Pause and resume

Rerun the same input with the same target language and compatible configuration.
CLI state is isolated under `state/<book>/targets/<target-language>/`; Web and
Desktop keep independent project state. A different file with the same name is not
the same source.

- Completed translation batches remain saved. Changing polishing or translation mode
  does not automatically reprocess them.
- Resume may first finish terminology extraction for an already translated batch;
  this does not mean the batch is being translated again.
- Preparation, three-draft translation and Review reuse successful matching checkpoints rather than
  requesting their completed model stages again. In-flight work without a durable
  success record may need another request.
- A language-policy or prompt change can rebuild affected derived guidance and incur
  model usage while preserving completed translations and glossary entries.
- Finishing translation can retry previously failed annotation placements. A
  `translate` invocation on a completed book is therefore not necessarily model-free.

Use `wenyi status` for saved progress and `wenyi inspect-run` for recorded events,
usage and timing. Cumulative token totals include earlier attempts and resumes, not
only the latest invocation. Keep state and source files when recovering; use a
separate project/state directory for intentional fresh translations or comparisons.

<a id="re-export"></a>

## Re-export without translating again

`wenyi assemble` renders saved state **without translation-model calls**. Use it to change
the output format, bilingual order, or source styling.
It does not rerun preparation, polishing, Review, or annotation repair.

An export uses one consistent snapshot of the saved book.
Translation may continue elsewhere; export again to include batches saved afterward.
Original templates and, for PDF, the BabelDOC session may still be required.
See [export snapshots](../reference/formats.md#export-snapshots) and
[PDF requirements](../reference/formats.md#pdf).

For checkpoint ownership, publication journals, cache identities and accounting
rules, see the [developer workflow contracts](../development/pipeline.md).
