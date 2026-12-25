# Web and Desktop workspace

Web and Desktop share this workflow but keep separate projects and settings. Use a computer; mobile and tablet browsers are not supported. To understand what each translation stage does, see [Translation workflow](pipeline.md).

## Create a project

1. In **My projects**, choose **Create project**. Enter a name and choose the source and target languages. The source language can be detected automatically.
2. Drag in a book or choose **Browse files**. EPUB, DOCX, FB2, TXT, Markdown, HTML, and PDF are supported.
3. For a PDF, choose a parser before uploading: MinerU is the default; [BabelDOC](../reference/formats.md#babeldoc) preserves the layout. Desktop needs the [BabelDOC plugin](desktop.md#optional-babeldoc-plugin) first.
4. Choose a translation style and any options below.
5. Click **Create project**. On Desktop, you can also choose the [project folder](desktop-data.md#choose-another-location).

| Option | Default | What it does |
| --- | --- | --- |
| **Translation style** | **Literary** | **Academic** emphasizes arguments, conceptual distinctions, qualifications, and citations. |
| **Three drafts + synthesis** | Off | Writes three independent drafts, then combines them against the source. Includes polishing and uses more tokens. See [how it works](pipeline.md#three-draft-precision). |
| **Incremental glossary notes** | Off | Adds source-backed facts to glossary notes after each batch. Uses more tokens. |
| **Prepare before translating** | Off | Starts AI preparation immediately. When off, preparation runs when you start translation. |

Translation style, three drafts, and incremental notes are fixed once the project is created. To change the source file or target language after preparation, create a new project.

Parsing continues after the project opens. When it finishes, open **Contents & titles** in the sidebar to read the source; this does not require a translation model. Titles and translations become editable after preparation.

Closing the dialog during an upload does not cancel it, so the project may still appear. If a Desktop upload fails, select the file again before retrying.

## Choose models and workflow

Set up providers and models once in **Settings → Models & connections**. Then choose a model for each stage in **Stage models**, or in **Project settings** for one project only.

On Desktop, common providers only need an [API key](desktop.md#api-keys) pasted into the list. For any other provider, and on Web:

1. Choose **Add provider** or **Edit**. Desktop accepts an API key; Web takes the name of an environment variable on the server.
2. Enter a **model name**, or use the refresh control to fetch available names. Fetching uses no model tokens.
3. Choose **Test connection** to check the models and see any error. You can test before saving.
4. Choose **Save provider**.
5. Select a model for each stage. If available, **Thinking effort** can also be set for each stage.

> [!NOTE]
> **Test connection** sends short live requests that may be billed. On Web, save a new environment-variable name or API base URL before fetching names or testing. The server only sends its keys to saved addresses and provider defaults.

### Save settings

Ordinary settings save automatically. Wait for the confirmation before starting a task or exporting; if saving fails, retry or discard the change.

Less common options, including timeouts, fallback models, token budgets, and concurrency, are in **Settings → Advanced → Advanced YAML configuration** and in the project's YAML editor. YAML is saved only when you choose **Apply YAML**. Until you apply or discard it, the ordinary controls are unavailable. See the [configuration reference](../reference/configuration.md).

Leaving Settings or reloading discards unsaved changes. Pause a project before changing its settings; new and resumed tasks use the saved values.

By default, whole-book understanding, polishing, Review, and Autofix are on. **Review can therefore change saved translations**; see [Whole-book Review](#whole-book-review).

## Translate, pause, and resume

Start translation with the button at the top right of the project overview. The same button pauses a running task and resumes a paused or failed one; it is gone once the book is finished. The workflow card shows the book's three phases (preparation, translation, and review) with saved paragraphs counted under translation. While a task runs, a line below them shows the current stage; when a task stops with a reason, the reason appears there instead. Review reads **Off** when the project's workflow leaves it out. Token usage and run time follow. A dash (`—`) means the provider has not reported a value. Token counts are not a bill.

- **Pause:** choose **Pause** and wait for **Paused** before editing. Saved progress is kept. Unfinished work may run again, and the provider may still bill a request already sent.
- **Resume:** choose **Resume task** to continue the interrupted task. Completed work is reused.
- **After a failure:** read the reason under the phases in the overview, fix it, and resume. For a failed export, create a new export.
- **No recent update:** after two minutes without a stage update, the overview links to the event log. The task may simply be slow and is not stopped.

While a task is queued, running, or stopping, you can read, copy, and export saved work, but not edit the project. If it was changed in another window, refresh to see the latest version.

Changing pages, closing a Web tab, or hiding Desktop does not stop a task. Several projects can run at once and incur charges together; a model budget applies to each run, not to your whole account.

## Proofread translations

Pause the task, open **Manual proofreading**, select a paragraph, edit it, and **save**. Save before reloading or closing the app; drafts are not saved automatically. A translation deliberately saved as empty counts as complete.

Chapters scroll continuously and load only nearby paragraphs, so browser find and select-all do not cover the whole chapter.

- **Change history** compares earlier versions. Loading one creates a draft; it replaces the translation only after you save. In older projects, the comparison with the initial translation may include later manual or automatic edits.
- **Precision drafts** shows the three drafts and their synthesis for projects using that mode. The current translation may differ because of later edits or Review.
- **Contents & titles** edits translated chapter titles and linked EPUB contents entries. Edit headings within the text separately. If someone else changed the title, load the latest value before saving your draft.

## Manage the glossary

Use **Glossary** to maintain translations, aliases, notes, types, and gender. Character names are here too: filter by **Person**. Japanese-source projects also show readings.

Search covers the entire glossary. **Select all** covers only the current page, and changing the page or filter clears the selection. During a task, entries are read-only but can still be opened and copied.

Import or export the glossary as **CSV or JSON**:

- CSV needs `source` and `target` column headers.
- Both the file and its parsed contents must fit within **5 MiB**; otherwise nothing is imported.
- Existing source terms are checked across the entire glossary, not just the current page.

### Anki export

Choose **Glossary → Export → Anki deck (.apkg)** to export the entire glossary as flashcards. The front shows the source term; the back shows this book's translation and any reading, notes, and aliases. Cards are grouped by book and term type. Unresolved alternatives are not included, and no model is called.

Importing a new export from the same project lets Anki update existing notes without resetting review progress, depending on its import settings. Changing a source term creates a new note. Deleting a term in Wenyi does not delete its Anki card.

## Style and synopsis

Open **Style & synopsis** to edit the style guide, whole-book synopsis, and chapter summaries. Each has its own save action; saving one does not discard drafts in another.

Drafts survive moving between pages but are lost if you reload or close the app. Editors are read-only while a task runs. Maintain name translations in the glossary, not in the style guide.

## Whole-book Review

Review checks a completed translation for consistency and errors. It can run automatically after translation or be started from the Review page once all chapters are translated. Save manual drafts first.

> [!WARNING]
> Autofix is on by default, so Review can change the saved translation. For suggestions only, turn off **Project settings → Apply autofixes to the saved translation after review** and wait for it to save before starting.

Turning Autofix off does not undo earlier fixes. If an earlier run was interrupted while writing fixes, resuming may finish writing them first.

Set how many times Review may go through the book with **Review rounds** in **Settings → Workflow** or **Project settings**. The default is 3. Review stops earlier when it no longer finds issues; more rounds use more tokens. After you change this value, the next Review starts again instead of reusing an earlier result.

Results show suggestions separately from fixes actually applied. Check both, then export again if the translation changed. If nothing relevant has changed, Review may reuse an earlier result. See [Review and Autofix](pipeline.md#review-and-autofix) for details.

## Export and delete

### Export books

Choose a format and, where supported, a monolingual or bilingual edition. You can export at any time after parsing; untranslated passages keep the source text. Only saved work is included, and exporting does not call a translation model.

- **Formats:** EPUB, DOCX, HTML, TXT, and Markdown. **PDF is available only for projects parsed with BabelDOC.** HTML is one file with available local images and media embedded. See the [format reference](../reference/formats.md).
- **Preferences:** set bilingual order, source styling, and the EPUB “About this translation” page in **Settings → General → Export preferences**, or override them in **Project settings**.
- **Web:** download the finished file in your browser.
- **Desktop:** choose where to save before export starts. Completed exports also offer **Save as…**. Do not save over the source book or inside a project folder. If saving fails, an existing file is kept.

> [!NOTE]
> Wenyi keeps only the five most recent book exports per project. Save copies elsewhere, and export again after editing.

### Delete a project

> [!WARNING]
> Deleting a project is permanent. It removes the uploaded original, translations, history, and exports kept in the project. Save anything you need first.

Stop active tasks before deleting. Closing the dialog does not cancel a deletion that has started. If deletion fails, some files may already be gone; follow the error message and retry. Files you saved elsewhere are kept. If a Desktop project's drive is disconnected, its files on that drive are not deleted.

## Interface language

Choose **English** or **简体中文** in **Settings → General → Interface language**. English is the default. This changes labels and number and date formats, not the book's languages, content, or model-generated analysis.
