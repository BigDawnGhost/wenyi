# Reference

Every name on these pages is available from one import:

```python
import wenyi_core as wy
```

The pages show how each thing is called:

- An argument with a value, such as `context=None`, is optional. The value is what you get
  without it. Always write the name when you pass one.
- `original=...` must be given, by its name.
- The comment `# -> list[RichText]` says what comes back.

Argument types are in the source files and in the hints of your editor.

| Page | Names |
|---|---|
| [Engine](engine.md) | `Engine`, `Issue`, `Prompt`, `Readings`, `parallel` |
| [Models](models.md) | `Model`, `Reply` |
| [Project](project.md) | `Project`, `Batch` |
| [Text and units](text.md) | `Unit`, `RichText`, `TextRun`, `RichTextBuilder`, `Span`, `Placeholder`, `protect`, `split_text`, `sample_text`, `join_text`, `chapter_texts`, `OBJECT_CHAR` |
| [Glossary](glossary.md) | `Glossary`, `Term` |
| [Reading and writing](documents.md) | `read`, `write`, `PdfBridge`, `book_title` |
| [Editing and revisions](editing.md) | `Editor`, `Edits`, `Match`, `TextChange`, `Epub`, `TocEntry`, `BookWorkspace` |
| [Built-in workflow](workflow.md) | `BookWorkflow`, `BookExport`, `BookResult` |
| [Errors](errors.md) | `WenyiError`, `ProviderRequestError`, `TranslationError`, `ReviewOutputError`, `PrecisionError`, `TitleOutputError` |
| [Steps](steps.md) | `ModelStep`, `Translator`, `PrecisionTranslator`, `Aligner`, `Polisher`, `Reviewer`, `EvidenceReviewer`, `Reviser`, `TermExtractor`, `TermNotes`, `Analyst`, `detect_language`, `Draft`, `PrecisionInputs`, `ProvisionalPatch`, `ReviewFixerProtocolError`, `NoteWindow`, `TranslatedSegmentEvidence` |
