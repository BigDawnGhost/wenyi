# Web and Desktop workspace

Web and Desktop share this workflow but keep separate projects and settings. Use a computer; mobile and tablet browsers are not supported. To understand what each translation stage does, see [Translation workflow](pipeline.md).

Your projects are listed in the sidebar. Selecting one opens it on the right, where the tabs **Overview**, **Proofread**, **Library**, **Export**, **Events**, and **Config** switch between its views. Each project's `⋯` menu in the sidebar also offers **Export**, **Configure**, and **Delete**. **Settings** at the bottom of the sidebar holds the settings shared by all projects: its sections replace the project list until you choose **Back**.

## Create a project

1. Choose **Create project** at the end of the project list. Enter a name and choose the source and target languages. The source language can be detected automatically.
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

Parsing continues after the project opens. When it finishes, open the **Proofread** tab to read the source; this does not require a translation model. Titles and translations become editable after preparation.

Closing the dialog during an upload does not cancel it, so the project may still appear. If a Desktop upload fails, select the file again before retrying.

## Choose models and workflow

Set up providers and models once in **Settings → Models & connections**. Then choose a model for each stage in **Settings → Stage models**, or on the project's **Config** tab for one project only.

On Desktop, common providers only need an [API key](desktop.md#api-keys) pasted into the list. For any other provider, and on Web:

1. Choose **Add API connection**, or the edit key of an existing connection. Desktop accepts an API key; Web takes the name of an environment variable on the server.
2. Enter a **model name**, or choose **Fetch model list** to fetch available names. Fetching uses no model tokens.
3. Choose **Test connection** to check the models and see any error. You can test before saving.
4. Choose **Save connection**.
5. Select a model for each stage. If available, **Thinking effort** can also be set for each stage.

> [!NOTE]
> **Test connection** sends short live requests that may be billed. On Web, save a new environment-variable name before fetching names or testing.

### How changes are saved

Settings and project configuration save as soon as you change them, and the text you edit saves when you stop typing for a few seconds or leave the field. There is no save button; only dialogs, such as the one for a connection, have one.

If something cannot be saved, Wenyi says why and keeps your edit so you can retry or discard it, even after you move to another page. If the same content was changed in another window, both versions are kept until you choose one. Edits that could not be saved are held in memory only: the browser asks before closing the page, but quitting Desktop discards them.

Less common options, including timeouts, fallback models, token budgets, and concurrency, are in **Settings → Advanced → Global YAML configuration** and in **Advanced YAML** on the project's **Config** tab. YAML saves when you leave the editor. If it is refused, the other controls are unavailable until you correct or discard it. See the [configuration reference](../reference/configuration.md).

Pause a project before changing its settings; new and resumed tasks use the saved values. On the **Config** tab, the key on the right checks model connectivity.

By default, whole-book understanding, polishing, Review, and Autofix are on. **Review can therefore change saved translations**; see [Whole-book Review](#whole-book-review).

## Translate, pause, and resume

Start translation with the round key on the right of **Overview**, or from the project's status key next to its name. The same control pauses a running task and resumes a paused or failed one; once the book is finished there is nothing to start. The line along the bottom of the project bar shows the book's three phases: preparation, translation, and review. Point at or click the status key to see each phase, with saved paragraphs counted under translation. While a task runs, the panel also shows the current stage; when a task stops with a reason, the reason appears there. Review reads **Off** when the project's workflow leaves it out. **Overview** shows token usage, run time, and model calls. A dash (`—`) means the provider has not reported a value. Token counts are not a bill.

- **Pause:** choose **Pause** and wait for **Paused** before editing. Saved progress is kept. Unfinished work may run again, and the provider may still bill a request already sent.
- **Resume:** choose **Resume task** to continue the interrupted task. Completed work is reused.
- **After a failure:** read the reason in the status key's panel, fix it, and resume. For a failed export, create a new export.
- **Following a task:** the **Events** tab lists what the task recorded, newest first, and can be filtered by type.

While a task is queued, running, or stopping, you can read, copy, and export saved work, but not edit the project. If it was changed in another window, refresh to see the latest version.

Changing pages, closing a Web tab, or hiding Desktop does not stop a task. Several projects can run at once and incur charges together; a model budget applies to each run, not to your whole account.

## Proofread translations

Pause the task and open the **Proofread** tab. Click a paragraph to show its actions (or right-click its text), and choose **Edit translation**. Your text [saves itself](#how-changes-are-saved); press Ctrl+Enter (⌘+Enter on macOS) to save at once. A translation left empty counts as complete. A paragraph whose edit could not be saved is marked in the text.

Chapters scroll continuously and load only nearby paragraphs, so browser find and select-all do not cover the whole chapter. Use the chapter locator at the side, or **Chapter directory** among the keys on the right, to move between chapters.

- **Revision history** compares earlier versions. **Use this version** puts an earlier version in the editor, where it saves like any other edit; the version it replaces stays in the history. In older projects, the comparison with the initial translation may include later manual or automatic edits.
- **Precision drafts** shows the three drafts and their synthesis for projects using that mode. The current translation may differ because of later edits or Review.
- **Chapter directory** searches and filters chapters, and the edit key beside a chapter edits its translated title and linked EPUB contents entries. Edit headings within the text separately. If someone else changed the title, Wenyi shows the latest saved title and keeps your draft.

## Manage the glossary

Open **Library → Terms** to maintain translations, aliases, notes, types, and gender. Character names are here too: filter by **Person**. Japanese-source projects also show readings.

Search covers the entire glossary. The checkbox in the list header selects only the current page, and changing the page or filter clears the selection. During a task, entries are read-only but can still be opened and copied.

Use the keys on the right to add terms and to import or export the glossary as **CSV or JSON**:

- CSV needs `source` and `target` column headers.
- Both the file and its parsed contents must fit within **5 MiB**; otherwise nothing is imported.
- Existing source terms are checked across the entire glossary, not just the current page.

### Anki export

On **Library → Terms**, choose **Export terms → Export Anki deck (.apkg)** to export the entire glossary as flashcards. The front shows the source term; the back shows this book's translation and any reading, notes, and aliases. Cards are grouped by book and term type. Unresolved alternatives are not included, and no model is called.

Importing a new export from the same project lets Anki update existing notes without resetting review progress, depending on its import settings. Changing a source term creates a new note. Deleting a term in Wenyi does not delete its Anki card.

## Style and synopsis

Open **Library → Style** to edit the style analysis and style guide, or **Library → Summary** to edit the whole-book synopsis and each chapter summary. In **Style**, use the edit key on the right to start and finish editing. **Summary** lists every text in order; choose the edit key beside an entry to edit it in place. Both [save themselves](#how-changes-are-saved).

Editors are read-only while a task runs. Maintain name translations in the glossary, not in the style guide.

## Whole-book Review

Review checks a completed translation for consistency and errors. It can run automatically after translation or, once all chapters are translated, be started with **Run AI review** in **Review record** among the keys on the right of the **Proofread** tab.

> [!WARNING]
> Autofix is on by default, so Review can change the saved translation. For suggestions only, turn off **Apply autofixes to the saved translation** on the project's **Config** tab before starting.

Turning Autofix off does not undo earlier fixes. If an earlier run was interrupted while writing fixes, resuming may finish writing them first.

**Review record** shows suggestions separately from fixes actually applied, and each location jumps to its paragraph. Check both, then export again if the translation changed. If nothing relevant has changed, Review may reuse an earlier result. See [Review and Autofix](pipeline.md#review-and-autofix) for details.

## Export and delete

### Export books

Open the **Export** tab, or choose **Export** in the project's `⋯` menu. Choose a format and, where supported, a monolingual or bilingual edition; **Automatic** uses the project's default format. You can export at any time after parsing, even while a task runs; untranslated passages keep the source text. Only saved work is included, and exporting does not call a translation model. **Export history** lists earlier exports with their status.

- **Formats:** EPUB, DOCX, HTML, TXT, and Markdown. **PDF is available only for projects parsed with BabelDOC.** HTML is one file with available local images and media embedded. See the [format reference](../reference/formats.md).
- **Preferences:** set bilingual order, source styling, and the EPUB “About this translation” page in **Settings → General → Export preferences**, or override them on the project's **Config** tab. The **Export** tab starts from these values.
- **Web:** choose **Generate export**, then download the finished file from **Export history**.
- **Desktop:** **Generate and save…** asks where to save before export starts. Completed exports also offer **Save as…**. Do not save over the source book or inside a project folder. If saving fails, an existing file is kept.

> [!NOTE]
> Wenyi keeps only the five most recent book exports per project. Save copies elsewhere, and export again after editing.

### Delete a project

> [!WARNING]
> Deleting a project is permanent. It removes the uploaded original, translations, history, and exports kept in the project. Save anything you need first.

Choose **Delete** in the project's `⋯` menu and confirm. Stop active tasks first. Closing the dialog does not cancel a deletion that has started. If deletion fails, some files may already be gone; follow the error message and retry. Files you saved elsewhere are kept. If a Desktop project's drive is disconnected, its files on that drive are not deleted.

## Interface language

Choose **English** or **简体中文** in **Settings → General → Interface language**. English is the default. This changes labels and number and date formats, not the book's languages, content, or model-generated analysis. **Theme** in the same section switches between light, dark, and the system setting.
