# Workflow contracts

This page defines persistent workflow behavior for maintainers. It is not a release
history or a catalogue of every internal record. User-facing stages and tradeoffs
belong to the [workflow guide](../guide/pipeline.md); preservation rules belong to
the [format reference](../reference/formats.md). See [architecture](architecture.md)
for package ownership and dependency boundaries.

<a id="ownership"></a>

## Ownership and execution

The Orchestrator is a thin façade over preparation, translation, annotation, Review,
Autofix and finalization services. Runtime supplies configuration, frozen language
plans, storage and one routed model client. Domain services own their concurrency
and checkpoints; agents do not own workflow state or select providers.

Keep concurrent results in stable input order. Completion order must not change
chapter content, draft identity, annotations, glossary ordering or Review results.
Use the operation registry for model routing, validation and inference identities.
Provider transport retries belong to the shared retry layer; disable SDK retries
instead of stacking retry loops around it.

### Progress callbacks

Every `Orchestrator` workflow accepts `progress(done, total, label)` with three
positional arguments (`ProgressFn` in `wenyi_core.events`). Counts describe the
current stage, not the whole invocation. A callback can also declare an optional
fourth positional argument, `payload=None` (`StructuredProgressFn`), for
JSON-serializable metadata such as locating fields (`chapter`, `batch`, `batch_size`).
Ticks without metadata still call with three arguments.

A source chapter title is literal text, even if it happens to match a
`progress.stage.*` key. Its ticks carry `payload.label_kind = "text"`, including
precision-mode updates. Consumers pass marked labels through without translating
them or inferring a stage. Unmarked labels retain the existing key and legacy-text
handling.

Use `emit_progress` when reporting a structured tick. It checks the callback
signature before invocation. A callback that cannot bind four positional
arguments, or whose signature cannot be inspected, receives the same tick
without the payload. Callback exceptions propagate without retrying the callback.

When given a progress callback, Core's `AssemblyService` emits one stage tick,
`progress(0, 0, "progress.stage.assembling")`, before running the writers for any
output format. Standalone Web and Desktop exports write through `BookExport` directly and
do not emit this Core tick. BabelDOC fillback renders the entire session without
reporting page progress. Repeating the request re-renders the same PDF rather
than advancing a chunk; object counts do not measure export progress.

<a id="initialization"></a>

## Initialization and source identity

Parsing and initialized translation are distinct states.

- `parsed_document.json` binds the source hash and parsing configuration to a
  source-only document. It can support read-only preview before AI preparation,
  including after preparation fails. It does not authorize editing staged targets
  or imply that a manifest has committed.
- Initialization establishes source identity, stages chapters and language-policy
  artifacts, generates required chapter digests and style analysis, and **commits
  the initialized manifest last**. Synopsis generation follows initialization;
  a usable synopsis is not an initialization-success requirement.
- A manifest binds `source_sha256`, source language and target language.
  Different content cannot resume by sharing a filename or title. Hash checks around
  parsing and export detect source replacement during those operations.
- Retry preserves compatible parsed source, complete chapter digests, paid style
  analysis and cumulative usage. Missing work is not an excuse to reset those
  records. An unfinished chapter's digest chunks are not individually checkpointed.

CLI file lookup checks only the short slug and the original untruncated slug for
the requested target. It refuses both directories if they coexist and never
migrates either one. A legacy candidate must match the source hash in the committed
manifest, the unfinished `.initializing.json` marker, or, for parse-only state, the
parsed cache. Check the saved target in the manifest or parsed cache; the marker
is scoped by its parent target directory. Injected storage bypasses this lookup.

A chapter digest reads the chapter's [`chapter_texts`](../sdk/reference/text.md#chapter_texts),
the same text `Engine.summarize` reads: headings and prose as whole paragraphs, without
notes, attribute text, layout furniture or paragraphs a customized workflow leaves out.
With book understanding enabled, every chapter with prose needs a complete digest
before body work; a heading-only chapter has none. A failed chunk or merge cannot
publish a partial chapter digest. A failed synopsis group invalidates the whole
synopsis; stale retained analysis must not be injected as a current synopsis. Digests
and the synopsis keep original-spelling identities, so the synopsis does not
read the glossary and no glossary edit invalidates it. Preparation never extracts
or seeds glossary entries.

Prescan content budgets use the shared `cl100k_base` token estimator, not character
counts or a provider-specific tokenizer. The source and reduction limits come from
the [synopsis settings](../reference/configuration.md#translation).
Oversized source and individual digests are split into the fewest chunks that fit,
as evenly as complete Unicode characters permit. Merge groups retain intact digest
order and count newline separators. Style context has a separate 4,000-token
budget; prompt instructions and formatting are additional, so this is not a
whole-request context limit. Budget-only changes preserve
verified complete digests and cached synopses; unfinished chapters use the current
budgets on retry without discarding other completed work.

<a id="translation-checkpoints"></a>

## Stable state and translation checkpoints

`target is None` means pending. A saved empty string is not a pending target;
truthiness must not decide whether to retry.
Export fallback to source text is a separate decision and must not rewrite targets.

Preserve chapter indices, segment indices, continuation boundaries, EPUB/HTML
anchors and annotation IDs, DOCX style metadata, and `babeldoc_id`. Identity survives
batch splitting, resume, Review and export. Join long-paragraph continuations only
for operations that need the complete logical paragraph, then map results back to
the original stable segments.

Slices come from the public `split_text`. When a continuation's target is saved, the
public `join_text` restores the white space the model dropped at the slice boundary, at
the start of the continuation, so every plain join of slice targets (alignment, writers,
DOCX) sees the same paragraph. A customization's `select` sees whole logical paragraphs
through `documents.paragraph_units` and marks all their slices with `skip_translation`,
translated or not. Marks never delete targets: marked paragraphs leave every stage, the
export view writes them in source text, and they return unchanged when wanted again.
A standalone export applies the current `select` to its snapshot only.

For each body batch:

1. Freeze the source, full ordered glossary and consumed context.
2. Translate and optionally polish; validate shape before publication.
3. Save formal targets, then align annotations/styles.
4. Extract terms from the completed pairs and checkpoint that extraction.
5. Refresh the glossary snapshot before the next pending batch if it changed.

A completed target batch with no glossary checkpoint requires extraction, not
retranslation. A fully checkpointed batch skips both. Chapter completion follows
its required batch and chapter-level work. Keep interruption tests at the boundaries
between target persistence, alignment and glossary checkpointing.

A reply with `U+FFFD` where the source has none lost characters on its way. The agents
ask again for the damaged paragraphs or titles only, as often as for unusable replies;
polishing and Autofix keep the earlier text instead. If the character stays, steps built
by a library user raise, while the workflow saves the text and logs a warning: a character
that the model cannot write must not stop a book at the same place on every run. Saved
targets are never checked again, and requests for undamaged replies do not change.

`wenyi_core.text.alignment` owns the format-independent text-location contract, not DOM,
storage or provider behavior. `AlignmentUnit` requests points/ranges in immutable
source/target text; `TextAligner` returns digest-bound `aligned` or `unresolved`
placements. Offsets count Unicode characters. Unresolved placements have no offsets.
A point normally follows its translated referent; supplying an `object_reference`
instead requests the insertion boundary of an omitted immutable object. Format
adapters supply that reference and decide rendering policy: markup notes can become
paragraph-end fallbacks, protected objects become pending, and DOCX retains its style
fallback policy. `formats/markup/placements.py` applies that policy once: `write()` and the
built-in workflow both store placements through `PlacementRecord`, which also selects the
items worth a request. The model agent does not inspect format-specific relation tags.

A range around the whole source is around the whole translation, so it is never aligned.
`as_translation` places such spans whenever a `RichText` translation is tied to its source,
even with alignment off or for a translation from elsewhere, and an object put back later
stays inside them. `AnnotationAligner` applies the same rule to stored offsets. Formats
should emit one span around everything instead of keeping such a style on the side.

`alignment.ranges` settles other ranges from the text before `AnnotationAligner` asks a model.
Text kept literally is matched as whole words with punctuation width ignored. Repetitions
need unchanged neighboring letters that single out one match, or equal counts in an order
that nothing contradicts. In a script shared by both languages, a plain word is no
evidence, because it can be a different word of the target language. A range that covers more than half of the
letters is located by its remainder: find the words outside it and take what they leave
over, provided that they stand at the edges. A request for that remainder is only made for
ranges of 40 characters or more and at most once; an unusable answer falls back to the
request for the range itself, whose contents are unchanged. Uncertain cases return `None`,
never a guess.

Protected-object transport lives in `alignment.objects`. Each `ObjectAnchor` supplies
an ID, marker and original source boundary; it needs no EPUB metadata. Marker IDs use
ASCII letters, digits and `_ . : -`. Stored source stays unchanged; markers are added
only to model inputs. Once all logical-paragraph slices are complete, validate the
whole response before consuming tokens, including tokens crossing slice boundaries.
Unique exact copies establish offsets and `target_order`; coincident objects follow
this target order, not DOM order. Unordered legacy placements retain stable caller
order without invalidating paid caches. Literal source tokens are never consumed.
Missing, duplicate, unknown and malformed tokens produce mechanical diagnostics.
Cleanup consumes complete tokens and exact known unclosed tokens only when their ID
boundary is unambiguous; uncertain fragments remain verbatim rather than consuming prose.
`alignment.object_repair.repair_object_markers` is the shared bounded repair entry.
Requests use the existing aligner with `validation_errors`, marked source, immutable
target and read-only object references. No human semantic diagnosis is added.
The existing local-patch validator rejects prose changes, ambiguous searches and
invalid marker counts; the shared entry validates result identity, digest and offsets.
Successful positions remain cached. `object_repairs` records input digests, mechanical
errors and outcomes per object; completed failures do not repeat for unchanged inputs.
Changed prose or object metadata allows a new attempt. Calls use `annotation.align`
and existing usage accounting. The translation tail and post-Review pass use the
same service; standalone export never calls a model.
Pronunciation-hint cleanup must not remove object markers.

Read-only references are projected by `markup.contexts`, independently of pipeline,
storage, LLM calls and writers. Format adapters supply `Segment.meta["annotations"]`
with a logical `source_length` and ordered `items`; the compatibility selector also
accepts existing `epub_annotations` and `pdf_annotations` without migrating saved
state. An object item supplies `relation: "inline_object"`, stable `id`/`target_key`,
`marker`, and clean-source point offsets. Content comes from registered `source_blocks`,
then embedded `object_source`, with a generic description when neither is available.
The projection assigns references to continuation slices, deduplicates destinations
and returns `target_key`, `source`, `marker` and slice-local `source_offset`.
Notes share the slicing machinery but are not exposed as immutable objects in Review.
New format adapters can use this contract without adding format branches to model
workflows; extraction, original-object ownership and restoration remain format-owned.

Translation, polishing, precision, Review and Autofix consume the same projection
and shared read-only instructions, without reference reliability tiers. Review and
Autofix receive the registry explicitly from their application services; evidence
indices do not read storage. References stay separate from editable source/target
evidence. Review reuse also binds the effective object reference prompts, so changed
contents or instructions invalidate prior completed results and interrupted traces.
Unpublished Autofix fixer traces use the same reference check; an already indexed
publication still resumes its frozen plan without regenerating candidates.
Review replacements preserve markers already present in the target, but do not
introduce markers into targets whose format adapter has already consumed them.

BabelDOC adapts `protected: true` PDF annotations to the same transport. The bridge
owns frozen mathematical glyphs; Core receives object identities, insertion points
and optional extracted `object_source` text, used like EPUB's original markup
references. Missing/empty references from older bridges use a generic object
description. PDF objects retain their markers in formal targets through Review/Autofix;
missing or damaged markers use the same bounded repair as EPUB.
Review evidence hashes still bind the actual saved target, with object references
supplied separately. Annotation offsets/digests bind the marker-free text. Export
resolves markers only on a disposable chapter copy. Failed objects remain pending
in state but do not block export: Core warns and sends explicit
`omitted_protected_objects` IDs to a bridge advertising `protected-object-omission-v1`.
The bridge retains valid siblings and
translated prose, recording omissions without modifying frozen source objects.
Older PDF sessions require a fresh import rather than an in-place source
rewrite.

`pdf_bridge.client` owns bounded retries with exponential backoff. `/health` and
`/fillback` can retry transient transport errors, HTTP 408/409/429, and 5xx responses.
`/extract` creates a session; it retries only failures known to precede transmission
(`ConnectError`, `ConnectTimeout`, `PoolTimeout`, excluding terminal protocol or
certificate failures). Once the request may have been sent, including on a read
timeout or HTTP error, the client does not replay it. Callers must not wrap the
client in another retry loop, including on `BabeldocBridgeUnavailableError`.
The [bridge session contract](https://github.com/BigDawnGhost/wenyi-babeldoc-bridge/blob/main/docs/api.md#session-recovery)
loads a fresh copy of the frozen IL for each `/fillback`. Retrying renders the
same session again without reusing mutated objects, but may repeat rendering work.
The client publishes the PDF only after a full response download.

A session that no retry can load raises `BabeldocSessionLostError` at once: 404 for an
unknown session, 410 for unusable files or versions, and the 500 that bridges up to 0.3.0
send instead. Book state of the applications is bound to its session, so they report the
error. The SDK keeps no such state. `formats/documents.py` reuses a saved extract for the same
source hash and page selection, and answers a lost session with one new extract. It fills
that session only if every paragraph is the same as before; IDs alone prove nothing after
an upgrade. Otherwise the caller has to read the PDF again, which keeps finished
translations because a project recognizes units by their text.

EPUB adapts its `epub_annotations` items and existing annotation-context registry to
these contracts. Save safely cleaned slices and digest-bound placements together.
Pending objects are omitted with warnings during export, not moved to note-link
fallback positions. An omitted formula can change meaning; inspect the reported
paragraphs. EPUB state saved before Wenyi 1.5.6 has no object references and cannot
resume; it must be imported again as a new project. A parsed cache without them is
parsed again.

Template-backed bilingual export snapshots all source subtrees before any translated
text or attributes are backfilled. Source copies do not use target placements or
rebuild content from model-facing `Segment.source`; they preserve the original DOM.
Remove internal transport attributes and allocate collision-free source IDs, then
rewrite local/cross-resource fragment references, IDREF attributes and local
`url(#id)` references to those copies. Presentation may adapt the outer wrapper,
but must not filter inline content by tag or language.

Recent context is derived from formal targets in book order, not an independent
persisted rolling-context string. Stop at pending text; skip intentionally blank
completed targets. Lookahead is read-only source text, excluded from numbered
inputs and output count. It follows the rule of the SDK's `Batch.following` for a
project of the same book (`text/units.py`): the next body or heading paragraph, or
the next slice of a split one, with objects shown as `…`. Notes, image descriptions
and paragraphs a customization leaves out are skipped. It crosses into the next
chapter unless that chapter opens with a heading. BabelDOC role/section boundaries
further restrict prose context without deleting non-prose translation units, and
BabelDOC PDFs keep their own lookahead, because their chapters come from contents
pages and cut through running text. The PDF lookahead skips table contents and
looks for the next prose paragraph in the same section. If the next page opens with
a table caption, the caption's first sentence is included before that paragraph. If
there is no following prose in the section, only the caption's first sentence is
included.

The full glossary owns name mappings. It retains stable insertion order, and fresh
Reviewer requests share one complete final snapshot. Selective evidence and Fixer
requests may use relevant subsets. Japanese readings are source metadata supported
by explicit source evidence, not target-language transliterations; non-Japanese
sources do not inject them through structured glossary rendering.

Body translation requests are laid out for provider prefix caches. Every batch uses
the same system prompt. The user message starts with book-level blocks (style,
synopsis), then the glossary mappings, then the chapter digest. Notes on this batch's
terms, annotation references, protected-object rules, recent context and the source
follow. Standalone polish and precision requests also keep protected-object rules out
of the system prompt. Automatic merges keep a term's stored aliases in place and
append new ones, so re-extracting a known term does not rewrite its line.
`test_prompt_cache_prefix.py` checks that consecutive batches share a byte-identical
prefix through the earlier batch's glossary.

Incremental notes are generated after translation by opted-in CLI or Web/Desktop project workflows. Preparation does not seed glossary entries and Review does not generate glossary notes.

<a id="storage-and-artifacts"></a>

## Storage, artifacts and locks

Workflow services persist mutable state through `Storage` and `ArtifactStorage`.
They must not infer filesystem semantics from an artifact key or open a local
database to bypass the injected adapter.

| Adapter | State ownership |
| --- | --- |
| CLI file storage | Target-scoped chapter/analysis/ledger files and the local glossary |
| Desktop SQLite | Independent project database and workspace; no CLI/Web state migration |
| Web PostgreSQL | Project-scoped mutable state; upload/cache/export directories are not JSON or SQLite state mirrors |

Artifact keys are nonempty, run-relative, `/`-separated names on every backend.
Empty, `.` and `..` components, backslashes, colons and NUL are invalid. Prefix
queries match literal text: an empty prefix lists all keys, and a single trailing
`/` is allowed only in a prefix. Limit queries to the relevant subtree rather than
scanning unrelated source caches. File storage also checks resolved path containment.
Precision archives, policy plans and Review traces are artifacts, not portable
absolute filesystem paths. `Storage` path-shaped identity properties do not grant
domain services permission to write around the port.

Preserve the lock roles:

- The book run lock serializes long modifying workflows and recovery.
- Short state locks/transactions protect coherent reads, writes and journal preparation.
- Event appends and artifact assembly use their dedicated synchronization.
- Standalone export captures a coherent manifest/chapter snapshot under short locks,
  then renders without holding the long translation lock.

File JSON publication creates an exclusive same-directory temporary file with a
fixed-length name and publishes it by atomic replacement. Initialization discards
its derived state as needed; it does not sweep temporary-looking names elsewhere
in the run because they may be published artifacts or belong to other lock domains.
For chapter completion, atomically publishing a flushed `.chapter-publication.json`
commits both the chapter and manifest status under the short state lock. Until both
legacy files have been updated, Wenyi readers use the verified after-images in the
journal, without replaying it. A reader combining manifest and chapter data must
hold one state-lock scope or use an export snapshot. A modifying resume with verified
source identity, or a subsequent chapter/manifest write, completes the materialization
before changing formal state. Recovery does not rerun translation or update the usage ledger.
Unknown, corrupt, or mismatched journals stop access to formal state rather than
exposing a mixed generation. POSIX directory entries are synced before materializing
and before retiring the journal. Direct readers of the two files and older Wenyi
processes do not participate in the publication protocol.

SQL adapters use a database transaction for the equivalent contract. Storage owners
close resources on success and failure. Standalone local Review reads a glossary
snapshot that includes committed WAL data without modifying the formal glossary database.

<a id="cache-identity"></a>

## Cache identity and invalidation

A cache hit means the exact consumed inputs and semantic contract remain compatible,
not merely that an artifact exists. Preserve successful records when another stage
fails; never reinterpret a diagnostic as successful work.

| Cached work | Inputs that matter |
| --- | --- |
| Parsed source | Source content and parsing configuration |
| Chapter digest | Chapter source, digest policy and version, and the `synopsis.chapter` inference identity |
| Style analysis | Consumed source and summaries, task policy, and the `analysis.style` inference identity |
| Book synopsis | Chapter digests, synopsis policy, style guidance, languages and the `synopsis.book` inference identity |
| Translation precision | Source and stable segment plan, context, glossary, translation policy and effective inference identity |
| Annotation/style placement | Complete logical target digest and source item identities |
| Review | Reviewed content, ordered full glossary including all metadata, guidance, policy, Review options and reachable inference identities |
| Terminology requests | Entry/source identity, exact request inputs, policy, and the `glossary.note` or `glossary.align_history` inference identity; publication rechecks current entry identity |

Bind only applicable inference inputs where the workflow provides an effective
operation snapshot. For example, Review should not be invalidated by an unrelated
route or concurrency-only change. A model, endpoint, consumed option or semantic
prompt change may legitimately require new requests. Completed formal translation
is not automatically discarded when a derived cache becomes incompatible.

Invalid provider/JSON/semantic responses are failures, not negative evidence caches.
A successfully validated response that supports no mapping is different: historical
term alignment can cache that unresolved decision for the exact request without
repeating calls or diagnostics. Never use cached uncertainty to overwrite a manual
glossary decision.

<a id="precision-checkpoints"></a>

## Precision checkpoints and receipts

The precision executor owns three independent concurrent drafts and one synthesis;
the chapter service alone publishes the synthesized targets. Freeze the shared
source/context prefix before starting siblings. Merge results as T1/T2/T3, not by
completion time. `target_before_polish` is T1; `target` is the synthesis.

The batch fingerprint binds source hash, stable segment plan, context, glossary,
language policy and the effective `translation.body`/`polish.body` inference
identities. Per-stage checkpoints and completed call receipts allow reuse even if
interruption occurs after a successful call but before its higher-level checkpoint.
Keep successful siblings when another draft fails.

Validate the exact output count, string types and permitted blank-target policy.
No-translation inputs retain their source text. Draft/synthesis output recovery gets
one initial attempt plus `align_retry_limit` retries for the failing stage:
structural failures add the rejected reply and corrective feedback; truncation
keeps the request unchanged. Do not silently split, zip away missing segments,
substitute a sibling, or add an accuracy judge. Provider and storage failures are
not new precision-specific transport retry loops.

Prepare a recoverable publication record before writing formal targets. Verify
source hashes, segment identities and expected targets before commit; reconcile an
interrupted ready→published transition against saved text. A ready result means
structurally valid synthesis, not semantic certification.

The `precision/` archive separates immutable shared objects and glossary versions
from batch progress. Retain exact historical request recipes, raw responses before
validation, validated outputs, available model metadata and per-call usage/events.
Missing data stays unknown, not zero. Failed calls remain failures; cache reuse is
not a new model call. Compatible historical paid outputs stay reusable even when
their replay metadata is incomplete.

Archives contain private source and translations, not credentials. They support
inspection and input reconstruction, not a deterministic model benchmark: sampling
and server-side model changes can alter a repeated response.

<a id="review-and-publication"></a>

## Review shadow state and publication

The Review engine may mutate only its run-local shadow translation and artifacts.
Every Fixer in a round reads the same immutable snapshot; patches are applied
together afterward. Blind re-review reads the new shadow without earlier issue
explanations. Evidence and arbitration recommendations do not modify the glossary.

Read-only model tools are declared per consumer in `wenyi_core/models/agent_tools.py`.
The same declarations generate prompt help and check request argument names.
Bind handlers to one conversation's matched terms, translated window, or Review
snapshot; never expose all handlers to every agent. Handlers enforce data access
and value limits. Each agent keeps its own turn budget, output validation and replay.

Reviewer output requires a completion receipt matching the exact reviewed-segment
count. Do not accept truncated output by inventing missing JSON content. Invalid
receipts split only the affected chunk; single-segment output retries are bounded.
Unverified candidates or unresolved arbitration cannot bypass publication checks.
`not_rereported` records a later observation, not proof of correctness.

Reuse completed Review only when all session identities match. Resume matching
unfinished rounds, chunks, evidence turns and finished Fixer traces, including a
trace saved before its round commit. Recoverable provider/cancellation stops remain
interrupted; local/protocol failures remain diagnosable as failed. Both can resume
when their identities still match.

Autofix is a **separate, explicitly gated publication service**. The shipped
`review_autofix` setting is `true`; disabling it prevents new publication but does
not change the Review engine's shadow-only contract. The publisher:

1. Overlays folded Review changes in working text.
2. Reuses the bounded evidence loop and Fixer for remaining confirmed issues.
3. Persists the before/after chain, decisions, target hashes and write status in
   `autofix/index.json` **before** formal target writes.
4. Applies complete segment replacements only when the expected target still matches,
   recognizes already-applied replacements, and refreshes affected alignment metadata.

It adds no Review-history fields to chapters and changes neither manifest nor
glossary. An unrelated manual target edit must become a conflict, not be overwritten.
A failed additional issue fix does not undo an already valid direct change.
An interrupted committed publication index takes priority over a new Review or
revision plan, even if the caller now disables Autofix; that option is not rollback.
Recovery can still finish alignment work and incur its model usage.

Results, rounds, diagnostics and publication history remain under the Review run's
artifact prefix. Raw traces can contain private book text and model replies.

<a id="usage-ledgers"></a>

## Usage and event ledgers

Events append; usage accumulates. A Review run stores its own delta, and each
increment is merged into the book ledger **once**. Retry or resume must not add a
previously merged delta again.

The usage coordinator serializes recovery, baseline reads and journal preparation
under the state lock. It prepares absolute snapshots in `usage-pending.json` before
advancing its in-memory checkpoint. The file adapter flushes and syncs a temporary
file before replacing the journal; SQL commits journal preparation before the
separate publication transaction. A later flush recovers pending snapshots before
preparing another increment. The journal, not the diagnostic `usage_summary` event,
keeps recovery from applying an increment twice.

File event and artifact logs are UTF-8 JSONL. Under their existing writer locks,
appends insert a newline if the file ends mid-line, without truncating or rewriting
existing bytes. For a write-only log, appends always insert this separator because
they cannot inspect the tail. Readers skip blank, malformed UTF-8, invalid JSON
and non-object lines individually; a valid final object is readable even without
a trailing newline.
Ordinary appends flush on close without an explicit file sync. An append whose
`event` is the string `batch_glossary_extracted` flushes and fsyncs the open file
before returning, so resume can find that checkpoint and skip repeat extraction.
A sync error propagates; the appended bytes may already be visible, and are not
rolled back. This file sync does not sync directory entries or guarantee recovery
after whole-system power loss, and it does not implement usage idempotency.

SQL adapters insert records transactionally, with no event-specific sync. Desktop
SQLite uses WAL and sets `synchronous=FULL` on each connection. SQLite syncs the WAL
at the outer transaction commit, not at each append within it. Web PostgreSQL
uses the enclosing state transaction when present, or the pooled connection's
transaction otherwise; commit durability follows PostgreSQL configuration, not
SQLite's pragma.

Track actual available usage for successful and failed paid attempts. Do not infer
usage from batch counts, repeat a cache hit as a call, or report unavailable provider
counters as zero. Cache reads, cache writes, ordinary input and unclassified input
partition total prompt tokens; reported cache-hit rate uses reads divided by all
input, and is unknown without an available read counter. These counters are not a
price quote or proof of provider cache storage.

Timing is separate from tokens. Invocation durations accumulate once, include nested
stages, and exclude downtime between resumes. A forced kill can leave an unrecorded
duration; logs cannot reconstruct events that were never saved.

<a id="language-policies"></a>

## Language-policy lifecycle

`i18n/policy/` is the pure typed registry/resolver. Source and target bindings are
separate; language profiles inherit root-to-leaf, with exact registered pair rules.
Core validates and names both roles from `catalog/iso639.json`. Sources without
profiles use their longest registered prefix's source rules or the generic rules
that `auto` uses. Targets without profiles use `shared/generic_target.json` or
borrow only the writing rules of a compatible prefix (`es-MX` uses `es`).
Only a region can be dropped for this lookup; bare `zh` prescribes Simplified
Chinese and is not a regional fallback. The full normalized tag remains the
target for prompts, pair lookup, state and export. CLI paths escape reserved
device names such as `con` as `_con` without changing the manifest language.
Registered codes and aliases take precedence over the catalog; a profile
added later is a semantic policy change for saved runs of that language. Regenerate
the catalog from the iso-codes tables with `scripts/dev/language_catalog.py`.
Agents consume frozen prompt plans, writer adapters execute selected export
capabilities, and pipeline services persist phase identities through Storage.

Plans freeze only consumed prompt resources and capabilities. Persist immutable
`language-policies/<fingerprint>.json` artifacts and phase checkpoints.
A semantic policy change, or missing saved identity, rebuilds affected derived
analysis before pending translation. Task-specific fingerprints preserve unchanged
digest/style caches; an interrupted rebuild must not prematurely commit the new
checkpoint. Completed targets and glossary notes remain intact.

Export identity is separate and includes actual format/backend and the consistent
source/target snapshot. Every exporter plans an edition with the public `BookExport`, which
binds this identity before writing; callers persist its `policy` first. Font and source-presentation changes require re-export rather
than retranslation. Export keeps pending, intentionally empty, and source-fallback
segments distinct.

Task instructions use English. Generated prose and descriptive metadata follow the
target language; original source names and aliases remain matching identities.
Summaries retain source identities rather than competing with the live glossary's
name mappings. JSON keys and type/gender identifiers stay stable.

Policy bindings are implementation resources, not user-editable YAML operation
overrides. A read-only diagnostic uses the same resolver without model calls.
`target_profile` names the selected built-in profile or `generic`:

```bash
uv run wenyi language-policy --source ja --format docx --backend native
```

Unknown built-in operations, options or handlers must fail before consuming work.

<a id="prompt-genres"></a>

## Prompt genre composition

Task, shared and language resources use trusted `${genre_*}` slots.
`i18n/genres.py` composes `genres/literary/fragments.json` defaults with the selected
genre's overrides **before** language substitution and policy freezing.
Academic fragments replace or clear literary-specific instructions; common grammar,
output protocols and source-evidence safeguards remain shared. Do not perform this
substitution on untrusted book text or add a process-global genre selector.

The two entry-point contracts differ:

- CLI's supported `--prompt-genre` option uses an invocation-local, non-serialized
  `Config.set_prompt_genre()` override carried through `PolicyContext`. The same
  choice must be supplied on resumes; Core YAML has no `pipeline.prompt_genre`.
- Web/Desktop freeze a creation-time choice in project documents and complete job
  snapshots as `pipeline.prompt_genre`. Execution restores the runtime override.
  Project edits, default restoration and resumes preserve it; missing historical
  values mean literary. It is not a global setting.

New genres register a name and trusted fragments. Omitted slots inherit literary
defaults, so explicitly clear inapplicable rules. Test composed resources across
language directions, cache fingerprints and project/job round-trips; use separate
state for quality comparisons instead of mixing completed translations.

<a id="diagnostics"></a>

## Diagnostics and verification

Distinguish provider/account failures, output-contract failures and persistence
failures. A transport or quota stop is not evidence that a candidate is wrong.
Expected user errors should be actionable without a traceback.

Full event streams, Review traces and precision archives may contain source and translated text; do not share them as sanitized diagnostics.

Validate changes at the boundary they affect:

- Interrupt preparation before manifest commit and resume from successful paid work.
- Interrupt after target save, glossary extraction, precision receipt, Review round,
  Autofix index and usage-journal commits; verify idempotent recovery.
- Check content, glossary, policy and model changes invalidate only compatible scopes.
- Exercise File, SQLite and PostgreSQL adapters for storage changes, including locks
  and concurrent export snapshots.
- Use fake model/parser services and temporary data. Follow the repository's required
  architecture, orchestration, storage and affected-domain tests.

Offline checks establish contracts, not model quality. Prompt/terminology/context/
Review semantic changes need an explicit quality tradeoff and representative
public-domain comparisons before claiming an improvement.
