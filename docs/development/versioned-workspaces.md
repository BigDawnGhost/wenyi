# Versioned workspaces and external agents

Normal edits cannot change the official project. Only separately confirmed publication
can write back. Wenyi locates objects, validates, commits and restores changes. The skill guides
evidence gathering, judgment and approval. Scripts without the skill get the same checks.
The skill is not a sandbox: programs with local write access can bypass the CLI.

**Current scope:** [SDK workspaces for local CLI projects](../sdk/manual/editing.md) and pre-prepare
EPUB revisions. `wenyi_core/editing/` owns versions, merging and private workflows,
`formats/edit/` binds units to the [native EPUB engine](architecture.md#native-epub-engine),
which reads and writes the archive and XML, and `storage/workspace.py` handles local
persistence and recovery. Existing direct writes do not automatically become commits.
Web and Desktop are outside this interface. Agents get guidance from the
`wenyi` skill, which has [its own repository](https://github.com/BigDawnGhost/wenyi-skill).

Each fact has one home:

- **The program** enforces what must hold, such as protected prose and confirmed publication.
- **The documentation** explains commands, calls and limits, for people and agents alike.
- **The skill** is a practical guide for an agent that works for somebody: which way to go,
  in which order, what a good result looks like, when to ask.

A sentence that a code change can make wrong, or that a person needs too, belongs in the
documentation. The skill repeats only the commands and short programs of everyday work and links
to the online pages for the rest.

This repository neither contains nor installs the skill. Update the skill when you change a
command or call it shows, or move a page or heading it links to.

Within `editing/`, `models.py` defines requests and revision records, `snapshot.py` freezes
content and stable locations, `workspace.py` manages history and replay, `query.py` exposes
facts and diffs, and `operations.py` applies explicit edits. `source.py`, `execution.py`
and `publication.py` own source revisions, private runs and publication respectively.

## Content, identity and history

| Object | Rule |
| --- | --- |
| Baseline | Freeze the content at creation with the source digest and language pair. Mutable paths, open databases and hard links to mutable files are not snapshots. |
| Workspace | An independent revision sequence. Numbers are local to one workspace; `0` references an immutable baseline. There is no implicit active workspace. |
| Change set | Commit a named batch as one unit. Write only changes, not another copy of the book. Deletion is a record, not erasure. |
| Restore | Append a reference to earlier content. Its history predecessor is the previous commit, but its content predecessor is the selected revision. |
| Ledgers | Usage, charges, events and audit history survive content restores. Credentials, locks and queue state are not content. |

For `0 → 1 (rename) → 2 (delete) → 3 (restore 0) → 4 (add note)`, reading 4 applies
only the note to 0. History still shows 1 and 2. Restoring 2 creates 5, never moving or
deleting 4. Retain committed history by default. Reclaiming unreachable objects requires
separate approval and inspection of all history, branches and export references.

## Local workspace protocol v1

1. Resolve the original input's target project. Reject uninitialized or mismatched state.
   Core uses the [storage ports](architecture.md#storage-boundary). At creation hold the
   book lock and read the ordered, read-only snapshot including committed WAL from a fresh
   `FileStorage`. Freezing reads all terms and chapters. The manifest, chapters, analysis,
   annotation contexts and language policies are shared by digest. Capture completed batch
   extraction markers, not past usage or conflict candidates. Later official writes cannot
   leak into the workspace.
2. Store the content-addressed baseline before atomically publishing revision 0. An orphaned
   baseline is not a workspace. Each revision is a separate, consecutively numbered JSON
   artifact under a workspace prefix. The highest committed number is the head; there is no
   second mutable pointer. Fail on gaps, identity or digest mismatches and invalid restore
   references, never falling back to the official glossary.
3. Pin the head and follow content predecessors to reconstruct ordered terms. Updates keep
   position; deletion leaves an empty slot. Preview and commit use identical validation.
   A plan may touch each source once and cannot edit conflict status or first occurrence.
   `diff` compares the workspace to its frozen baseline, not the live project.
4. Recheck the expected head under the short state lock before publishing. Reject the whole
   batch on conflict. One atomic artifact is the commit point. After a lost receipt inspect
   history and diff; never automatically rebase a stale plan. No lock spans agent reasoning.
   V1 replays history; long histories can use rebuildable snapshot indexes without rewriting
   committed records. A replayed view shares every paragraph no edit touched with its
   baseline, and an open book keeps the last revision it viewed or committed for its next
   preview, with the units described from it. An edit then reads only the head record, and
   the next editor describes only paragraphs whose segments are new objects. Forks, runs,
   exports and publications always read and check the stored history.

## Editing and handoff boundaries

### Translations and official publication

Freeze each new domain before enabling edits. Preserve chapter, segment, continuation and
annotation identities. Empty translations differ from pending ones. Term edits never replace
prose implicitly. Render previews from one pinned revision without live chapters. Keep old
Review evidence but evaluate cache identity against actual content and policy.

Publication needs separate approval bound to the workspace revision and reviewed official
revision. Compare the last common value, current official and proposed values. The common
value of a location starts at the original baseline and moves only when this workspace
publishes that location or has the publication undone. For terms it moves field by field.
Revision zero of a fork records its parent and revision: publications up to that revision
count for the fork too, and changes the parent had not published remain proposals. Accept one-sided or
identical edits once, otherwise report conflicts. Never splice competing sentences.
Flag dependencies such as prose based on an older name even without a field collision.
Recheck identity and dependencies at publication. Across JSON and SQLite, persist a
recoverable publication index, before/after values and progress before writing; retries
must not duplicate changes and reads must not expose partial publication. Never impersonate
Review or weaken the [Autofix contract](pipeline.md#review-shadow-state-and-publication).
Publication and reversal each create a new publication record. Discard also appends a record.

The confirmation value binds the selection, workspace revision and official content. It
is not a credential or proof of who approved. The three versions share every chapter and
segment with equal content, so only segments they hold as different objects are described
and compared. A publication records before/after images of the changed segments, and of the
manifest and the terms as a whole when those change. It never stores a chapter, because the
notes of an annotated edition can be most of the book. Under the state lock the local adapter
commits `.workspace-publication.json`, checks every image against the current value before the
first write, and then materializes chapters, a glossary transaction and the manifest. A value
that is neither the before nor the after image stops the publication with nothing written. It
writes immutable history under `workspace-publications/` before removing the temporary recovery
marker. Interruption blocks ordinary state reads. `recover` takes the run and state locks and
finishes the approved writes without models. Older clients and direct file readers do not
participate. Unresolved term conflicts cannot be silently published.

### EPUB source and translation

Before `prepare`, copy on write at the archive member level, replacing only changed XHTML,
NAV, NCX or OPF members. Check links, anchors, notes, resources and reparsed chapter boundaries
before delivering a new file. An edit replaces only its own range of a member, so other
markup, entities and line endings stay as written; an edited member in another encoding
becomes UTF-8. A changed source binds a new digest. Reusing translations
requires explicit migration. After Review, edit the project's translated titles and text so
subsequent exports retain them.

The prose and notes of a source stay as published. `Epub.edit` refuses them, however the
change arrives, unless the plan states `allow_body`; that is for revising a finished edition,
not for preparing a translation. Text outside every unit, such as ruby, counts as prose.
The engine also refuses to redirect a manifest entry whose file exists: its page would leave
the book without a change of text. An entry whose file is missing may be repaired.
Inspection shows readings, note marks and objects the way the translation reader does and
takes note marks from it, so agents see one notation and no second set of rules.

Source inspection includes page titles and navigation. Field edits target direct text,
tails or existing links of parseable XML nodes. The engine binds base entry IDs to
one tree and projects it relative to each NAV and NCX. Incremental edits require matching
parents and destinations, not equal labels. Moves retain existing nodes; landmarks and page
lists are not the contents tree. Only explicit replacement can add navigation members and
OPF registrations when none are declared. New members share the same revision record as
replacements; restoring an earlier version omits them. Preview and commit both read the edited
contents back with the parser used for translation and require the intended links and hierarchy.
`formats/edit/verification.py` checks the delivered file with Python's own ZIP reader, so a
defect of the native writer cannot confirm itself.

Core joins saved internal destinations, chapter bindings, segment
anchors and internal links. It does not guess titles by position or infer editorial errors
from string differences. XML, resource and link integrity and write preconditions remain
Core checks. Agents use the skill's structure guidance, actual landings, surrounding text
and reading order to judge whether changes are needed. “Chapter One: Arrival”
may occupy two body elements but one navigation label. Agents propose and users resolve
ambiguous cases such as multiple chapters on one page, missing anchors and intentional short
labels. Verify monolingual and bilingual backfill and repeated exports.

### Search, replay and review evidence

`text/editor.py` works only on `Unit` and `RichText`, following the
[content editing boundary](architecture.md#content-editing). Matches belong to one
editor instance and use original character offsets. `formats/edit/epub.py` binds
units to XML `text` and `tail` fields; `editing/units.py` maps saved slices using
the same paragraph boundaries as the document adapter. Saved positions of objects, notes
and ranges become placeholders and spans of the target, so an edit elsewhere in the
paragraph shifts them. Plans state the resulting offsets; replay never guesses. An object
may not lose its position. A note, link or style may, and the preview reports it. Stored
text carries object markers only where the PDF bridge reads them. `editing/mapping.py` refuses
edits across protected breaks or length changes across XML fields, where markup lies between
them. The boundary between two slices means nothing to a reader, so `divide` moves it with
the text and places one inside an edit after a whole sentence. It never blanks one slice of
a translated paragraph, because an export falls back to the source of a blank slice.
Publication takes the changed slices of a paragraph together. Persist exact field
or target replacements so replay never re-runs a pattern. An EPUB plan binds the
original digest, revision and effective member references, not just a local number.

`review/presentation.py` joins findings and Autofix records by issue identity. Freeze
available details with the book, separately from the original report. `editing/review.py`
distinguishes publication outcomes from editor decisions. Decisions belong to workspace
history, not publication, model context or the original Review artifacts. Handoff files
are projections of one revision; only the ordinary validated plan is accepted back.

### Workflows and platforms

Authorize paid work separately. Workspace, parent revision, stage arguments and configuration
digest identify a private run directory. First use materializes the baseline; retries reuse the
same directory with existing checkpoint, shadow, Autofix and usage protocols. Do not duplicate
charges in the official ledger. Append results only on success with an unchanged workspace
head. `runs` keeps usage visible for uncommitted attempts. Manual edits store location deltas;
stage results share identical chapter objects. Private execution directories cost additional
disk space. Fork before trying concurrent alternatives to avoid competing for the same head.
