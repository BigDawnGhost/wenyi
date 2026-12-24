# CLI guide

Use the CLI to translate local files, resume saved work, check terminology, run
whole-book Review, and export editions. This guide covers the installed `wenyi`
command. For graphical workflows, see [Desktop](desktop.md), [Web](web.md), and
the [workspace guide](workspace.md).

- [CLI reference](../reference/cli.md): all commands, automation, and exit codes.
- [Configuration reference](../reference/configuration.md): settings, defaults, providers, and routes.
- [Translation workflow](pipeline.md): what preparation, translation, polishing, and Review do.
- [Format reference](../reference/formats.md): supported inputs, output naming, layout, and format limitations.
- [Development](../development/index.md): running from source and contributing.

<a id="installation"></a>

## Install and configure

### Install the CLI

Install the published [wenyi-cli](https://pypi.org/project/wenyi-cli/) package with
Python 3.10+ and [uv](https://docs.astral.sh/uv/); no repository checkout is required:

```bash
uv tool install wenyi-cli
wenyi --version
```

If `wenyi` is not found, run `uv tool update-shell` and open a new terminal.
Upgrade with `uv tool upgrade wenyi-cli`. Alternatively, run
`uv pip install wenyi-cli` in an active virtual environment; that environment also
supports `python -m wenyi_cli`.

Standalone CLI archives do not require Python. Choose the matching release asset
and verify it against `wenyi-cli-SHA256SUMS.txt` before extracting it. In these
example names, replace `1.2.3` with the downloaded version:

| Platform | Archive |
|---|---|
| Windows x64 | `wenyi-cli-1.2.3-windows-x64.zip` |
| Linux x64 / ARM64 | `wenyi-cli-1.2.3-linux-x64.zip` / `wenyi-cli-1.2.3-linux-arm64.zip` |
| macOS Apple Silicon / Intel | `wenyi-cli-1.2.3-macos-arm64.zip` / `wenyi-cli-1.2.3-macos-x64.zip` |

On Windows, invoke the extracted program as `.\wenyi.exe`. On Linux/macOS, run
`chmod +x wenyi` once and invoke it as `./wenyi`. macOS builds are ad-hoc signed,
not Apple-notarized; after verifying the checksum, approve the executable in
**System Settings → Privacy & Security** if macOS blocks it.
`wenyi-desktop-*` assets are separate [Desktop installers](desktop.md).

### Create and inspect configuration

In the directory where you want to work:

```bash
wenyi models list
wenyi languages
```

The CLI creates a documented `config.yaml` at the default location if it is
missing, including on help and version invocations. An explicit `--config` path
must already exist: a missing file is reported as a configuration error and the
command exits. `models list` previews effective model routes without making
requests. Review the model provider, languages, workflow, and output settings
before translating.

Use a different file with the root option `--config` (`-c`), before the command:

```bash
wenyi --config my-config.yaml models list
wenyi -c my-config.yaml models check --for translate
```

`models check` checks reachable credentials locally; it does not prove that a
remote account or model works. See [model commands](../reference/cli.md#model-commands) for the
optional live probe.

<a id="api-keys"></a>

The CLI takes API keys from environment variables or from a `.env` file beside the
configuration file, with one `NAME=key` on each line:

```ini
DEEPSEEK_API_KEY=YOUR_DEEPSEEK_API_KEY
```

A variable that is already set takes precedence. Only the keys of the configured
connections and `MINERU_API_KEY` are read from the file; it cannot change other settings.
Save it as UTF-8 and keep it out of version control. Never put real keys in YAML, shared
logs, or conversations. Examples below use placeholders, not credentials.

<a id="first-translation"></a>

## Translate your first book

The default configuration uses DeepSeek and translates into Simplified Chinese. With the
key in `.env`, run only the second line. In a Linux/macOS shell:

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
wenyi translate book.epub
```

In Windows PowerShell:

```powershell
$env:DEEPSEEK_API_KEY = "YOUR_DEEPSEEK_API_KEY"
wenyi translate .\book.epub
```

Use `./wenyi` or `.\wenyi.exe` instead when running an extracted executable.
Only submit documents you are authorized to send to the configured providers.
Preparation, translation, polishing, and Review can all make paid model requests.
PDF import may also send the document to the configured parsing service.

For a default EPUB run, the translated edition is written beside the source under
`output/`, normally as `book.zh.epub`. The terminal prints the actual paths,
chapter and term counts, usage, timing, and Review results.

> [!WARNING]
> Review and Autofix are on by default, so `translate` may revise the saved
> translation after finishing the book. Set `pipeline.review_autofix: false` in
> YAML for suggestions only, or pass `--no-review` to skip Review for this run.
> See [Review and Autofix](pipeline.md#review-and-autofix).

### Choose languages

Merge this fragment into your configuration to translate Chinese directly into
English, keeping your existing model settings:

```yaml
language:
  source: zh
  target: en
```

```bash
wenyi --config config.yaml translate book.epub --bilingual
```

`source: auto` detects the source with a model; an explicit source skips that
request. Each invocation selects one direction. Use the same target configuration
for later state, glossary, Review, and export commands.
[Supported language codes](../reference/configuration.md#languages) are
experimental translation targets, not a guarantee of native-language quality.
CLI help and diagnostics remain English.

### Parse or prepare before translating

```bash
wenyi parse book.epub
wenyi prepare book.epub
wenyi translate book.epub
```

- `parse` lists **zero-based** chapter indices, titles, and paragraph counts, and
  caches the parsed source under the printed state directory. It needs no LLM
  credentials, does not detect the language with a model, and does not initialize
  translation state. PDF parsing still requires the configured MinerU/BabelDOC service.
- `prepare` parses, detects the language if needed, analyzes style, and generates
  chapter digests and a book synopsis when enabled.
  **It neither translates body text nor extracts or pre-fills glossary entries.**
  It can incur model usage.
- `translate` reuses matching parsing and preparation, then translates pending
  work. Ordinary glossary extraction starts from completed source/translation
  pairs during translation.

If you already have a MinerU result ZIP, `wenyi mineru-epub result.zip source.epub`
creates a readable source EPUB offline, including in the single-file CLI. An
extracted `*_content_list_v2.json` with its local images also works. Use
`--lang` to set the source language tag (default: `en`).

For an uncached MinerU PDF import, also set `MINERU_API_KEY` in the
environment or in `.env`. BabelDOC setup, PDF export eligibility, and other format-specific
requirements are in the [format reference](../reference/formats.md).

### Translation options

Options not supplied on the command line retain their YAML values.

| Option | Effect |
|---|---|
| `--chapter N` | Translate and save one zero-based chapter; skip whole-book Review and export. |
| `--polish` / `--no-polish` | Override `pipeline.polish` for pending translation work. |
| `--translation-mode standard\|three_draft_synthesis` | Override the translation method; `three_draft_synthesis` requires polishing. |
| `--review` / `--no-review` | Override automatic final whole-book Review. |
| `--format epub\|txt\|html\|markdown\|pdf\|docx` | Choose an export format; PDF is only available for saved BabelDOC projects. |
| `--out PATH` | Set the monolingual output path; bilingual naming is derived from it. |
| `--mono` / `--no-mono` | Override monolingual output. |
| `--bilingual` / `--no-bilingual` | Override bilingual output. |
| `--progress-json PATH` / `--result-json PATH` | Write optional [machine-readable progress and receipts](../reference/cli.md#machine-output). |

```bash
wenyi translate book.epub --chapter 3
wenyi translate book.epub --no-polish --no-review
wenyi translate book.epub --bilingual
wenyi translate book.epub --no-mono --bilingual
```

`--chapter 3` means the fourth chapter. Do not combine chapter-only translation
with finalization options: `--out`, Review switches, edition switches, and
non-EPUB `--format` values are rejected. Use `assemble` afterward to export.
Default formats, explicit output names, and bilingual limitations are documented
once in the [format reference](../reference/formats.md).

<a id="precision-translation"></a>

### Three drafts + synthesis

```bash
wenyi translate book.epub --translation-mode three_draft_synthesis --polish
```

This writes three independent drafts, then combines them against the source.
It requires polishing and normally makes four model calls per batch instead of two.
Keep the same mode and settings when resuming. Switching modes affects only
untranslated batches. See [quality and cost](pipeline.md#three-draft-precision).

<a id="prompt-genres"></a>

### Translation style

The root option `--prompt-genre literary|academic` selects the translation style
for one CLI invocation; place it before the subcommand. The default is `literary`;
`academic` emphasizes arguments, conceptual distinctions, qualifications, and
citations. CLI, Web and Desktop share the same prompt families. This is not
automatic genre detection or a Core YAML setting.

```bash
wenyi --prompt-genre academic --config academic.yaml prepare book.docx
wenyi --prompt-genre academic --config academic.yaml translate book.docx
wenyi --prompt-genre academic --config academic.yaml review book.docx --no-autofix
```

Pass the same choice to every `prepare`, `translate`, and `review` command,
including when resuming; it is not saved. Changing it may redo preparation and
affect pending work, but does not retranslate completed text. To compare styles,
use a separate `paths.state_dir` for each. Scripts using the former
`--experimental-prompt-genre` option still work.

<a id="terminology-context"></a>

### Incremental glossary notes

Set `pipeline.glossary_note_workers: 4`, then run `wenyi translate book.epub` as usual.
After each batch, Wenyi updates notes for the terms that appeared in it. The next batch
waits for those updates.

- Each new fact cites the source as `c<chapter>:s<paragraph>:<start>-<end>`. Numbers
  start at zero and the end is exclusive.
- New evidence can correct an earlier fact; other facts remain in use. Later
  translation receives only facts that are current and relevant.
- Facts without source support are recorded as not adopted and do not stop translation.
  Resuming does not retry them for the same batch, but later text can add new evidence.
- Notes do not change term translations, resolve conflicts, or revise saved text.

Review uses saved notes even when updates are off. If a glossary entry itself
conflicts with its notes, Review reports it in `rounds/final/glossary_alerts.json`
in the Review directory for you to check; it does not edit the glossary.

More workers can reduce waiting time, not the number of paid calls. Compare
`glossary.note` and `translation.body` usage before increasing the number.

<a id="resume"></a>

## Resume and inspect saved work

Completed batches are saved under
`<paths.state_dir>/<book>/targets/<target-language>/`. After an interruption,
repeat the original command with the same source and configuration:

```bash
wenyi translate book.epub
wenyi status book.epub
wenyi inspect-run book.epub
```

Completed translations are skipped. Changing models or polishing settings does
not automatically reprocess them. Upgrades or changed prompt/language policies
may rebuild affected preparation before pending work continues; that can incur
model usage without replacing completed translations.

To start over or compare settings, choose a new `paths.state_dir` instead of deleting
saved work. Wenyi refuses to resume if the source content or language no longer
matches, even when the filename is the same. CLI, Web, and Desktop do not share projects.

Press Ctrl+C to stop. A request already sent may take until its timeout to finish.
Avoid force-killing the process, which can lose the latest unsaved work or usage data.

- `status` shows chapter progress, glossary statistics, and timing.
- `inspect-run` shows failures, retries, timing, and usage without calling a model.
  Add `--verbose` for the last traceback, and check it for private text before sharing.

Token totals include earlier attempts. Missing counters mean “unknown,” not zero, and
totals are not a bill. Timing excludes the time between runs.

If a command fails, it prints the path of its [diagnostic log](../reference/cli.md#diagnostic-logs).

If Wenyi finds both a long and a shortened directory name for the same book and target
language, it stops instead of choosing one. Back up both directories, then leave only
the one you want to continue under the state root.

<a id="proofreading"></a>

## Check terminology and proofread

```bash
wenyi glossary list book.epub
wenyi glossary conflicts book.epub
wenyi glossary resolve book.epub "source term" "chosen translation"
```

`resolve` changes an **existing** term's authoritative translation and closes its
conflicts; it is not a glossary import or a whole-book search-and-replace command.
The selection is available to subsequent translation and Review. Inspect the
exported text and Review results for already completed passages.
There is no standalone `polish` command: polishing runs within translation, and
turning it on later does not polish already completed batches.

<a id="review"></a>

## Run whole-book Review

Translate every chapter first. For suggestions without changing the saved translation:

```bash
wenyi review book.epub --no-autofix
```

> [!WARNING]
> Without this option, Review follows `pipeline.review_autofix`, which is `true` by
> default, and may revise the saved translation. If an earlier Autofix was interrupted
> while writing changes, Review finishes that first, even with `--no-autofix`.

Use `--autofix` to apply fixes when YAML has turned them off. Review may reuse a
finished result or resume an interrupted one; see
[Review and Autofix](pipeline.md#review-and-autofix) for the rules.

The terminal prints the result directory:
`state/<book>/targets/<target-language>/reviews/review-<timestamp>/`. Open `result.json`
for the results. If Autofix ran, `autofix/index.json` lists its decisions and the text
before and after each change. Check important changes yourself, then run `assemble` to export them.

<a id="export"></a>

## Export existing translations

```bash
wenyi assemble book.epub
wenyi assemble book.epub --format txt --out output/reading-copy.txt
wenyi assemble book.epub --bilingual
wenyi assemble book.epub --no-mono --bilingual
```

`assemble` reads complete or partial saved translations without calling a model.
It accepts `--format`, `--out`, `--mono/--no-mono`, and
`--bilingual/--no-bilingual`, with the same meanings as `translate`.
Keep the matching original source available.

If another process is translating, export reads a consistent snapshot of already
saved work. Export again to include batches completed later. Output-only setting
changes normally need a fresh export, not retranslation.
BabelDOC PDF export still contacts its external bridge.
See the [format reference](../reference/formats.md) for defaults, bilingual
naming, style preservation, PDF requirements, and unsupported combinations.

<a id="automation"></a>
<a id="command-reference"></a>
<a id="model-commands"></a>
<a id="usage-ledgers"></a>
<a id="machine-output"></a>

## Automation and command reference

The [CLI reference](../reference/cli.md) covers every command, model checks, diagnostic
logs, machine-readable output, and exit codes.

Coding agents can run these commands for you with the separate [wenyi-skill](https://github.com/BigDawnGhost/wenyi-skill).
