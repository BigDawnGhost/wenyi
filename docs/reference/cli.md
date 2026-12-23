# CLI reference

Look up commands, model checks, logs, machine-readable output, and exit codes here.
To install Wenyi and translate a book, start with the [CLI guide](../guide/cli.md).

<a id="command-reference"></a>

## Command map

All book commands take the original source path, not an exported translation.
Root options precede the command; command options follow it.
Use `wenyi --help`, `wenyi COMMAND --help`, or `wenyi models COMMAND --help`
for the installed version's syntax.

| Command | Arguments / options | Role |
|---|---|---|
| `info` | `--json` | CLI and Core versions and the matching Python executable (`null` for a bundled binary). |
| `skill install` | `--into DIR` | Install or update `wenyi-editor` offline. Files changed locally are never overwritten; the command then writes nothing. |
| `parse` | `INPUT [--json]` | Cache the source parse. JSON includes source digest, split strategy and chapters with their paragraph and character counts. |
| `prepare` | `INPUT` | Preparation only; may call models. |
| `translate` | `INPUT`, [translation options](../guide/cli.md#translation-options) | Full workflow or one chapter; repeat to resume. |
| `review` | `INPUT`, `--autofix/--no-autofix` | Whole-book Review with optional override of publication. |
| `assemble` | `INPUT`, [export options](../guide/cli.md#export) | Export saved translations; no model calls. |
| `status` | `INPUT [--json]` | Chapter progress and glossary statistics. JSON also includes the latest available Review summary. |
| `inspect-run` | `INPUT [--json] [--verbose]` | Saved failures, retries, timing and usage. Tracebacks require `--verbose`. |
| `glossary list` | `INPUT` | Established terms and status. |
| `glossary conflicts` | `INPUT` | Unresolved terminology conflicts. |
| `glossary resolve` | `INPUT SOURCE TARGET` | Resolve an existing term. |
| `languages` | No options | List built-in language codes without credentials. |
| `models` | [Subcommands below](#model-commands) | Routing, checks, live probes, and usage-ledger conversion. |
| `language-policy` | Developer diagnostic | See [language-policy diagnostics](../development/pipeline.md#language-policies), not translation settings. |

Root options are `--config/-c PATH` (default `config.yaml`),
`--prompt-genre literary|academic` (default `literary`),
`--version`, and `--help`.
The retired `report` command is unavailable; use `status`, `inspect-run`, glossary
commands, and Review results instead.

With `--json`, `parse`, `status` and `inspect-run` report a failure as `{"error": "..."}` on
standard output with a nonzero exit code; messages for people go to standard error. Usage
errors and a missing configuration file stop earlier and leave standard output empty.

Use the CLI for the built-in workflow. For custom corrections, see
[editing units with the SDK](../sdk/manual/editing.md). `wenyi info --json` identifies
the interpreter for that installation. A bundled executable is not a Python interpreter;
install a matching `wenyi-core` separately in that case.

## Model commands

| Command | Options | Network behavior |
|---|---|---|
| `models list` | `--json` | Effective routes; no credentials or requests. |
| `models explain` | Required `--operation ID` | JSON description of one route; no credentials or requests. |
| `models check` | `--for prepare\|translate\|review` (default `translate`) | Validate reachable credentials locally; no requests. |
| `models ping` | `--for prepare\|translate\|review`, `--timeout SECONDS` (default `30`, minimum `0.1`), `--json` | Live request per reachable profile, including fallbacks. |
| `models migrate-usage` | `RUN_DIR` | Offline conversion of selected CLI usage ledgers. |

`list --json`, `explain`, and `ping --json` print structured JSON to standard
output. Other tables/progress are human-oriented, not a stable parsing interface.
`check` and `ping` honor YAML workflow switches; `translate` applies its own
stage overrides before validating credentials.

`ping` is opt-in and consumes tokens, even though its usage is not recorded in a
book ledger. It makes a short request without retries, normally with an output
budget of 16 tokens or the provider minimum (for example 4096 for thinking).
An empty or truncated response still proves reachability, not task quality.
Any failed profile makes the command exit with status 1; failures are categorized
without echoing raw provider responses.

## Diagnostic logs

Each command writes a separate log beside the selected configuration file:
`logs/wenyi-cli-<UTC timestamp>-<pid>-<unique suffix>.log`. For example,
`--config /work/settings.yaml` writes to `/work/logs/`, regardless of `paths.state_dir`.
If a command fails, it prints the log's full path. If the log cannot be created,
the command stops with an error.

Set `WENYI_LOG_FORMAT=json` to write JSON records. Each log rotates at 5 MiB with up
to two backups, `.1` and `.2`. Logs from earlier commands are not deleted
automatically. Check for private text and paths before sharing one.

<a id="usage-ledgers"></a>

## Usage ledgers

```bash
wenyi models migrate-usage state/BOOK/targets/zh
```

Usage ledgers are run data and are not rebuilt with settings. Nonempty
pre-routing ledgers need this explicit conversion; unknown provider/model history
is marked `unknown`. Schema-2 cache accounting can be read and is persisted in
the current schema on the next normal save, without inventing missing historical
cache classifications.

Stop workflows for the selected target before converting usage. The command
processes that CLI target's ledger and its Review ledgers, preserves totals,
and keeps exact-byte `usage.before-routing-<timestamp>.json` backups beside
changed files. It validates before writing and publishes each converted file
atomically. Repeat the same command after interruption; already converted ledgers
are skipped. It does not migrate source books or Web/Desktop workspaces.

<a id="machine-output"></a>

## Machine progress and output receipts

```bash
wenyi translate book.epub \
  --progress-json /absolute/progress.json \
  --result-json /absolute/result.json
```

Both options are optional and specific to `translate`. They write
protocol-version-1 JSON by atomic replacement in the destination directory;
terminal output remains unchanged. Choose dedicated paths that differ from each
other, the source, the configuration, and all output files. The CLI rejects
collisions with the source, config, and explicit `--out` path.

Each invocation generates a fresh `run_id`. Files include `protocol_version`,
`run_id`, and `updated_at`.

| File / state | Fields and meaning |
|---|---|
| Progress while running | `status: "running"`, `done`, nullable `total`, `label`; counts describe the current stage, not overall percentage. An optional `payload` object repeats whitelisted structured locating fields for the current tick, such as `chapter`, `batch`, and `batch_size`; it is omitted when the stage has none. |
| Result before preflight | `status: "running"`, empty `outputs`; replaces a previous receipt. |
| Successful result | `status: "success"`, `source_sha256`, absolute `state_dir`, and `outputs` containing absolute `path`, byte `size`, and `sha256`. |
| Failed result | `status: "failed"`, empty `outputs`, generic `error`; details remain in terminal/log output. |

The `label` is display text, not a stage identifier. Known stage keys are
rendered in English (for example, `progress.stage.chapter:3` becomes `Chapter 3`);
other labels, such as source chapter titles, are passed through unchanged.

Chapter-only success has an empty output list because it does not export.
For failures before receipt initialization, or failure to write the receipt, a
fresh receipt may be unavailable. A killed process can leave `running` behind.

A supervisor must check the **process exit status**, match the current `run_id`,
and verify file hashes before publishing attachments. Do not treat progress files
as proof of liveness. These files are not a queue, daemon, or cancellation API.
Paths, reports, and receipts can reveal private document information; inspect
them before sharing.

## Exit status

- `0`: command completed successfully. This does not certify translation quality
  or mean Review found no issues.
- `1`: expected operational/configuration failures, missing state or credentials,
  stopped request budgets, or a failed model connectivity probe.
- `2`: command-line usage/parameter errors, including unsupported output format
  values and out-of-range chapter selection.

For automation, treat any nonzero exit or forced termination as failure rather
than assuming every error belongs to a single category. Read the diagnostic and
receipt together, and resume with the original source/configuration after
addressing the cause.
