# Configuration reference

This page describes settings and defaults, not screen layout or implementation
protocols. For tasks, use the [CLI](../guide/cli.md),
[Desktop](../guide/desktop.md), [Web](../guide/web.md), or
[workspace](../guide/workspace.md) guide. See the
[workflow guide](../guide/pipeline.md) for quality/cost decisions and the
[format reference](formats.md) for compatibility and output restrictions.

<a id="scope"></a>

## Configuration sources and scope

The CLI reads `config.yaml` from the current working directory. Pass
`wenyi --config PATH ...` to choose another file. A missing file is created with
documented defaults, including on help/version invocations. Omitted settings use
built-in defaults. Saved settings are [backed up and rebuilt](#saved-settings-reconstruction)
when they contain incompatible fields; new API/YAML submissions to Web/Desktop
and direct Core configuration validation reject unknown fields.

| Section | Controls |
|---|---|
| `language` | Source and target languages. |
| `llm` | Provider connections, model profiles, operation routes, quotas, and budgets. |
| `segment` | Source batching and long-paragraph splitting. |
| `pipeline` | Preparation, translation, polishing, Review, and PDF backend. |
| `output` | Editions, bilingual styling, and about page. |
| `paths` | CLI state location. |

**Platform boundaries**

- Web initializes global defaults from `WENYI_CONFIG` (default `config.yaml`);
  saved global settings live in PostgreSQL and do not rewrite the CLI file.
- Desktop initializes settings from built-in defaults and saves them in the
  selected [data root's catalog](../guide/desktop-data.md#data-locations-and-backups).
  It does not read the CLI's current-directory config or import Web projects.
- Web/Desktop global settings own connections, model definitions, presets, and
  provider quotas. Project configuration selects registered connection/model pairs through
  `llm.routes` and fallbacks, and may set `llm.budget`; it cannot
  define a private registry. Register models globally before using them.
- Projects copy defaults at creation. Later global-default changes do not reset
  existing project choices. Registry edits affect newly started/resumed tasks;
  queued/running tasks retain their configuration snapshots.
- Web/Desktop translation mode and prompt genre are creation-time choices.
  Valid choices remain fixed when other settings or defaults change. The saved project
  field `pipeline.prompt_genre` is **not** accepted in Core/CLI YAML or global
  settings. CLI uses [`--prompt-genre literary|academic`](../guide/cli.md#prompt-genres)
  for invocation-local selection, defaulting to `literary`.
- Editing a registered model name or connection in Settings updates project selections, but historical usage and
  queued snapshots retain their old IDs. Referenced registrations cannot be
  deleted until those references are changed.

CLI/Web keys come only from environment variables. Desktop additionally supports
manual credentials, automatically using the OS credential store when available,
otherwise session-only memory. Never put real keys in YAML, URLs, model options,
or shared files. Credential entry, saving, and reset procedures belong in the
platform guides, especially [Desktop](../guide/desktop.md).

## Languages

| Setting | Default | Values / meaning |
|---|---|---|
| `language.source` | `auto` | Model-based detection, or an explicit language code. |
| `language.target` | `zh` | Explicit language code or English name; `auto` is not allowed. |

```yaml
language:
  source: auto
  target: zh
```

| Codes | Languages |
|---|---|
| `zh`, `zh-Hant` | Simplified and Traditional Chinese |
| `en`, `en-US`, `en-GB` | English, American English, British English |
| `ja`, `ko` | Japanese, Korean |
| `fr`, `de`, `es`, `it` | French, German, Spanish, Italian |
| `pt`, `pt-BR`, `pt-PT`, `ru` | Portuguese, Brazilian/European Portuguese, Russian |
| `vi` | Vietnamese |

`wenyi languages` lists the built-in profiles without credentials. Registered
aliases include `zh-Hans` / `zh-CN` → `zh`, `zh-TW` → `zh-Hant`,
`ja-JP` → `ja`, `ko-KR` → `ko`, and `vi-VN` → `vi`. Registered script/region
variants are preserved rather than truncated.

The CLI and Python SDK accept any language in the ISO 639 catalog as **source
or target**. Use a two- or three-letter code (`th`, `ar`, `yue`), optionally with
a script or region (`sr-Latn`, `es-MX`), or an English name. For example,
`language: {source: auto, target: Thai}` translates into Thai. Quote codes such
as `"no"` and `"yes"` in YAML so they are not read as booleans. Web and Desktop
project creation still limits targets to the built-in profiles above.

`tha` and `Thai` normalize to `th` and share the same translation state. Prompts
name languages without a profile and use generic guidance. Variants can reuse
compatible guidance: `es-MX` uses Spanish writing rules but keeps its Mexican
language tag in prompts, state and exports. Unrecognized codes and identical
source/target languages after normalization or detection are rejected.

Translation is direct between the selected languages, with no Chinese pivot.
Generated descriptive metadata is requested in the target language; original
names and aliases remain available for matching. CLI messages and prompt
instructions remain English. There are no `ui_locale` or `prompt_locale` YAML
fields; interface language is a separate platform preference.

Changing the target selects separate state. Use the same target for preparation,
translation, Review, export, and inspection. A source language conflicting with
saved state is rejected. Setting an explicit source avoids detection, not later
provider/account errors. Multilingual quality remains experimental; RTL targets
and every format/language combination are not certified.

Built-in language policies are not configurable operation overrides. Changes may
rebuild affected analysis on resume while preserving completed translations and
glossary entries. Export-only changes need a fresh export. Developer diagnostics
and policy resources are documented in [language policies](../development/pipeline.md#language-policies).

## Models and operation routing

Models are identified by `connection/model`, without aliases or separate model IDs. Only the first slash separates the connection from the remote model name, so `gateway/org/model:v2` is valid. A model name is unique within its connection; another connection may use the same name. Each operation has its own model assignment; there is no shared model selection or inheritance between operations. Obsolete tiers, model aliases, and `llm.default_model` are not converted.

### Presets

```yaml
llm:
  preset: deepseek
```

An omitted or empty `llm` section uses the DeepSeek preset. Each preset expands to
one connection named after the provider, one registered model, and a separate route for each operation:

| Preset | Model assigned to each operation | Model options |
|---|---|---|
| `deepseek` | `deepseek/deepseek-flash` | `thinking: true`, `reasoning_effort: high` |
| `gemini` | `gemini/gemini-3.6-flash` | Thinking/temperature unset; service defaults apply. |
| `fake` | `fake/fake` | Offline test adapter, no real translation or credentials. |

Other provider kinds have no built-in preset: configure explicit profiles.
Presets do not query the remote service for capabilities.

<a id="model-profiles"></a>

### Connections, profiles, and routes

| Setting | Default / requirement |
|---|---|
| `llm.preset` | Optional; without a preset, register models and specify all operation routes. |
| `llm.providers.<id>.kind` | Required registered provider kind. |
| `llm.providers.<id>.base_url` | Adapter default, or explicit absolute HTTP(S) URL; no embedded credentials, query, or fragment. |
| `llm.providers.<id>.api_key_env` | Adapter default environment-variable name; stores a name, not a key. |
| `llm.providers.<id>.timeout` | `600` seconds; positive finite number. |
| `llm.providers.<id>.max_retries` | `4` additional transport attempts; integer ≥ 0. |
| `llm.providers.<id>.max_concurrency` | Unset/unlimited; positive integer if supplied. |
| `llm.providers.<id>.quota_group` | Unset; otherwise reference a configured quota group. |
| `llm.models.<connection/model>` | `{}` registers the model with provider defaults. |
| `llm.models.<connection/model>.max_output_tokens` | Unset; positive integer if supplied. |
| `llm.models.<connection/model>.options` | `{}`; adapter-specific fields below. |
| `llm.routes.<operation>.model` | Registered `connection/model` for this operation. |
| `llm.routes.<operation>.thinking` | A supported effort, or `null` to use the registered model's own settings. |
| `llm.routes.<operation>.fallbacks` | `[]`; ordered `connection/model` values, subject to failover restrictions below. |
| `llm.quotas` | `{}`; optional named quota groups. |
| `llm.budget` | No limits unless supplied. |

Connection and quota IDs start with a letter and contain only letters,
digits, underscores, or hyphens. Unknown operations, fields, and references in
the routing schema fail validation.

Preset overrides replace **whole connection, model, or route entries** by key.
Project YAML overrides `llm.routes` and `llm.budget` **field by field**. Omitted fields
inherit the global value, even when the project sets a different primary model for
the same operation. Lists replace rather than append: use `fallbacks: []` to clear
inherited backup models. Use `thinking: null` to clear an inherited operation-level
thinking override and use the selected model's own settings. Changing the primary
in the project form explicitly clears an incompatible thinking override and removes
the new primary from the fallback list. Saving project YAML stores the resolved route
and budget values; omitted fields inherit at validation/save time.

Thinking overrides affect only the operation's primary model. The same registered model can use different efforts across operations, for example `translation.body: {model: deepseek/deepseek-flash, thinking: high}` and `language.detect: {model: deepseek/deepseek-flash, thinking: "off"}`. Wenyi offers `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, and `max` where the provider supports overrides; each provider maps them to its own wire values, and the endpoint ultimately determines which values its model accepts. DeepSeek normalizes effort; Ollama maps the override to `think`; vLLM maps it to `reasoning_effort`. Gemini 2.5 has no level override and uses `thinking_budget` in model options. Gemini 3 and later replace the model's budget with a model-specific level for that operation. If raw request overrides already set thinking fields, use those settings instead of a stage override. Fallbacks use their own registered settings.

For example, keep the preset's translation route and use another model for
polishing and evidence verification:

```yaml
llm:
  preset: deepseek
  providers:
    editorial:
      kind: gemini
      api_key_env: GEMINI_API_KEY
      timeout: 120
      max_retries: 2
      max_concurrency: 2
  models:
    editorial/YOUR_EDITOR_MODEL:
      max_output_tokens: 8192
      options:
        thinking_level: high
  routes:
    polish.body: {model: editorial/YOUR_EDITOR_MODEL}
    review.verify: {model: editorial/YOUR_EDITOR_MODEL}
```

Replace the model placeholder with one supported by the endpoint.
Use `wenyi models list`, `models explain --operation ID`, and
`models check --for prepare|translate|review` for local checks.
Only `models ping` sends live probes; see the [CLI reference](cli.md#model-commands).

### Provider options

| Kind | Default endpoint | Default credential |
|---|---|---|
| `deepseek` | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| `opencode-go` | `https://opencode.ai/zen/go/v1` | `OPENCODE_API_KEY` |
| `gemini` | Native API, `https://generativelanguage.googleapis.com` | `GEMINI_API_KEY`, then `GOOGLE_API_KEY` when no custom variable is set |
| `anthropic` | `https://api.anthropic.com` (Messages API) | `ANTHROPIC_API_KEY` |
| `openai-compatible` | Explicit `base_url` required | Optional `api_key_env` |
| `anthropic-compatible` | Explicit `base_url` required | Optional `api_key_env` |
| `orcarouter` | `https://api.orcarouter.ai/v1` | `ORCAROUTER_API_KEY` |
| `ollama` | Native API, `http://localhost:11434` | Optional `api_key_env` |
| `vllm` | `http://localhost:8000/v1` | Optional `api_key_env` |
| `fake` | No network | None |

| Model option | Applicable kinds | Default / constraints |
|---|---|---|
| `thinking` | DeepSeek, OpenAI, OpenRouter, OrcaRouter | `true` |
| `thinking` | OpenCode Go, `openai-compatible` | `false` |
| `thinking` | vLLM | Unset (server default); `true` enables, `false` sends `none` |
| `thinking` | Anthropic | `adaptive`; use `enabled` with `budget_tokens`, `adaptive`, or `off` |
| `reasoning_effort` | DeepSeek, OpenAI, OpenRouter, OrcaRouter, OpenCode Go, `openai-compatible`, vLLM | `high`; Wenyi levels are `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, and `max`, and each provider maps them to its wire value. |
| `reasoning_max_tokens` | OpenRouter | Unset; mutually exclusive with `reasoning_effort` |
| `reasoning_context`, `reasoning_mode`, `reasoning_exclude` | OpenRouter | Unset; forwarded inside the `reasoning` object |
| `thinking_level` | Gemini 3 and later | Unset; accepted values depend on the model; Gemini 2.5 does not use this field |
| `thinking_budget` | Gemini 2.5 | Unset; Gemini 3 and later do not use this field, and Gemini 4 rejects it |
| `temperature` | Gemini, Anthropic | Unset |
| `think` | Ollama | Unset; `true`, `false`, or a model-defined level from `/api/show` |
| `parameters` | Ollama | `{}`; native request options such as `temperature` and `num_predict` |
| `chat_template_kwargs` | vLLM | `{}`; request-level template values override `reasoning_effort` |
| `budget_tokens` | Anthropic | Unset; required with `thinking: enabled`, at least 1024, and lower than `max_output_tokens` |
| `effort` | Anthropic | `high`; used with `thinking: adaptive` through `output_config.effort` |
| `thinking_display` | Anthropic | Unset; `summarized` or `omitted` |
| `top_p`, `top_k` | Anthropic | Unset; omitted when manual extended thinking is enabled |
| `extra_body` | DeepSeek, OpenAI, OpenRouter, OpenCode Go, OrcaRouter, vLLM, Gemini | `{}`; endpoint-specific request extensions. |
| `json_response_fallback` | `openai-compatible` | `none`, or explicit `reasoning_content` for gateways returning valid JSON there. |
| `request_overrides` | `openai-compatible`, `anthropic-compatible`, Ollama, Anthropic | `{}`; endpoint-specific request extensions that cannot replace protected fields. |

`openai-compatible` also accepts **connection-level**
`llm.providers.<id>.reasoning_style`: `none` (default), `deepseek`, `openai`,
or `openrouter`. `anthropic-compatible` accepts `base_url`, optional
`api_key_env`, and optional `anthropic_version`. Ollama and vLLM have their own
native options and do not accept `reasoning_style`. `fake` accepts no model options.
OpenCode Go sends Wenyi identification/session headers automatically.

#### Reasoning controls

Wenyi keeps one stable vocabulary: `off`, `minimal`, `low`, `medium`, `high`,
`xhigh`, and `max`. Providers and models translate it to their own fields:

- DeepSeek sends `thinking.type` plus `reasoning_effort`. It maps `minimal` and
  `low` to `low`, `medium` and `high` to `high`, and `xhigh` and `max` to `max`;
  `off` disables thinking and omits effort.
- OpenAI sends `reasoning_effort` on Chat Completions (`none` for `off`) and uses
  `max_completion_tokens` for output limits. Newer models may reject some levels.
- OpenRouter sends a `reasoning` object. `effort` and `max_tokens` are mutually
  exclusive; `context`, `mode`, and `exclude` are optional. `off` sends
  `enabled: false`.
- OrcaRouter sends `reasoning_effort` and offers `minimal`, `low`, `medium`,
  `high`, and `max`; `off` and `xhigh` are not universal and are not offered.
- OpenCode Go keeps `low`, `medium`, and `high` as a conservative public assumption.
- Ollama's native `/api/chat` uses `think` (boolean or model-defined level).
- vLLM sends `reasoning_effort`: `low`, `medium`, and `high` enable thinking and
  `none` disables it. `chat_template_kwargs` can override the template decision.
- Gemini 2.5 uses `thinking_budget`; Gemini 3 and later use `thinking_level`, and
  Gemini 4 rejects `thinking_budget`. Supported levels vary by model.

DeepSeek's documented service defaults apply when no output cap is configured:
8K without thinking, 64K with thinking, or 128K at `max` effort; consult its
[request parameters](https://api-docs.deepseek.com/api/create-chat-completion/)
for current limits.

Workflow operations do not silently add output-token caps, including summaries
and annotation alignment. Without `max_output_tokens`, the request omits the cap
and uses the service default—not unlimited output. Anthropic is the exception:
the Messages API requires `max_tokens`, so Wenyi uses 8192 when no cap is
configured. Manual Anthropic thinking additionally requires `budget_tokens`
lower than `max_output_tokens`. There is no generic 4096-token floor.
Connectivity probes have a separate small budget.

### Anthropic and Messages-compatible connections

`anthropic` calls `POST /v1/messages` with `x-api-key`, `anthropic-version`
(default `2023-06-01`), and `content-type`. System messages move to the
top-level `system` field; other turns keep the user/assistant roles. The
request builder supports:

- Manual thinking: `thinking: {type: enabled, budget_tokens: N}`. The budget must
  be at least 1024 and lower than `max_tokens`. Thinking tokens count toward
  `max_tokens`, so raise the cap when needed.
- Adaptive thinking: `thinking: {type: adaptive}` with
  `output_config.effort`. Wenyi maps `minimal` to `low`; `low` through `max` pass
  through. Some newer models require or default to adaptive thinking and reject
  `thinking: {type: disabled}` or manual budgets.
- Disabled thinking: `thinking: {type: disabled}`. The endpoint still decides
  whether its model accepts this value.

When Anthropic reports `usage.output_tokens_details.thinking_tokens`, the usage
ledger records it as `thinking_tokens`. `anthropic-compatible` reuses the same
Messages request builder against an explicit `base_url`, with optional
`api_key_env` and `anthropic_version`; set `base_url` to the API root (for
example `https://gateway.example`) because Wenyi appends `/v1/messages`. It never
converts requests to Chat Completions. Raw `request_overrides` may add gateway
fields but cannot replace the model, messages/system content, credentials,
streaming, or output limit.

Raw extension dictionaries cannot replace model identity, messages, streaming,
JSON mode, credentials, timeouts/retries, or output caps. Offline validation
cannot prove that a remote model supports an otherwise valid option.

Compatible adapters negotiate JSON formatting during task requests when an
endpoint explicitly rejects the initial format. There is no saved JSON-mode
preference to configure, and no fallback to unconstrained text. Connectivity
tests use plain text and do not certify structured task output.

Wenyi owns transport retries; SDK retries are disabled. Connections/timeouts,
HTTP 408/409/429, 5xx responses, and empty responses are retryable; ordinary 4xx
errors are not. Retry waiting releases the connection slot and responds to
cancellation. Output-structure retries are controlled separately by the pipeline.

MinerU PDF parsing is independent of these connections and uses
`MINERU_API_KEY` in CLI/Web. Desktop checks that environment variable first,
then its manual credential; see [Desktop credentials](../guide/desktop.md).
Only an uncached MinerU conversion needs the key. Credentials do not belong in
project settings or parser caches. BabelDOC is a separate HTTP service.

### Registered operations

These are the complete current routing IDs. A route may be configured even when
its stage is disabled; reachable checks follow the selected workflow switches.

| Operation | Purpose |
|---|---|
| `language.detect` | Source-language detection |
| `analysis.style` | Style analysis |
| `synopsis.chapter` | Chapter digest |
| `synopsis.book` | Whole-book synopsis |
| `translation.body` | Body translation, including the three drafts |
| `translation.title` | Chapter and TOC titles |
| `polish.body` | Polishing, including three-draft synthesis |
| `glossary.extract` | Glossary extraction |
| `glossary.align_history` | Earlier translation alignment |
| `glossary.note` | Maintain incremental notes for translated batches |
| `annotation.align` | Annotation placement |
| `review.scan` | Initial Review and blind rechecks |
| `review.verify` | Evidence verification |
| `review.arbitrate` | Contradictory recommendation arbitration |
| `review.fix` | Run-local shadow revision |
| `autofix.verify` | Publication evidence verification |
| `autofix.fix` | Publication revision |

<a id="limits-and-failover"></a>

### Quotas, budgets, and failover

| Setting | Default | Constraint |
|---|---|---|
| `llm.quotas.<id>.requests_per_minute` | Unset | Positive integer |
| `llm.quotas.<id>.tokens_per_minute` | Unset | Positive integer |
| `llm.budget.max_requests` | Unset | Positive integer |
| `llm.budget.max_tokens` | Unset | Positive integer |
| `llm.budget.deadline_seconds` | Unset | Positive finite seconds |
| `llm.budget.token_estimate_divisor` | `2.0` | Positive finite divisor for the prompt-byte estimate |

```yaml
llm:
  preset: fake
  providers:
    fake:
      kind: fake
      max_concurrency: 2
      quota_group: account
  models:
    fake/fake:
      max_output_tokens: 2048
  quotas:
    account:
      requests_per_minute: 20
      tokens_per_minute: 60000
  budget:
    max_requests: 100
    max_tokens: 200000
    deadline_seconds: 900
```

This offline example illustrates limits, not a production translation model.
Connections sharing a `quota_group` share reservations within the invocation.
Connection concurrency spans all operations using it. Neither coordinates other
processes nor replaces the provider's account limits.

Token limits reserve the number of UTF-8 prompt bytes divided by
`token_estimate_divisor`, rounded down, plus a fixed 256-token buffer and the
configured output cap. Returned usage replaces that estimate when available.
Set the divisor to `1.0` to retain the previous, more conservative byte estimate.
Every reachable primary and fallback profile needs a finite output cap when
token limits are enabled.
Reservations are not billed usage or a currency spending cap.
Deadline/Ctrl+C cancellation is cooperative; in-flight requests may finish or
time out. Restarting creates a new invocation budget.

For eligible stateless operations, an explicit route can include
`fallbacks: [backup/backup-model]`. The models must be registered and cannot repeat the
primary or each other. The chain is used only after retryable transport failures
exhaust retries—not for authentication, configuration, or output-schema errors.
Resumable `review.verify`, `review.arbitrate`, and `autofix.verify` conversations
reject failover.

<a id="routing-and-resume"></a>

### Changing routes and resuming

Changing translation, analysis, or synopsis models preserves completed work and
uses new routes for pending calls. Matching Review identities can reuse or resume
results; changing a relevant model, endpoint, inference option, or protocol starts
a new Review. Unrelated routes, credential rotation, connection renaming, and
concurrency changes do not by themselves invalidate it.
Unfinished Autofix inference planning requires its original routes; already
indexed publication can finish from saved candidates.

Usage remains cumulative, with independent operation, provider, and model
views. Model, endpoint, and options distinguish inference identities. Failed parsing and retries
can still consume tokens. Missing provider counters are not invented.
Use [CLI inspection and migrations](cli.md); ledger internals
are covered in [pipeline development](../development/pipeline.md).

## Pipeline

The tables below list every current Core `pipeline` setting. CLI switches override
only the values they explicitly expose; Web/Desktop project restrictions are
described under [scope](#scope).

<a id="translation"></a>

### Preparation and translation

| Setting | Default | Meaning |
|---|---|---|
| `pipeline.translation_mode` | `standard` | `standard` or `three_draft_synthesis`; the latter requires `polish: true`. |
| `pipeline.polish` | `true` | Polish translated batches; adds substantial model work. |
| `pipeline.align_retry_limit` | `2` | Additional structural-output attempts; `0` disables them. |
| `pipeline.rolling_context_tokens` | `512` | Preceding translation budget, integer ≥ 0, counted with `cl100k_base`. |
| `pipeline.book_understanding` | `true` | Generate full-source chapter digests and a book synopsis. |
| `pipeline.prescan_concurrency` | `4` | Chapter-digest concurrency; use `1` for sequential work. |
| `pipeline.synopsis_source_tokens` | `8000` | Positive integer token budget for each chapter-digest source chunk. |
| `pipeline.synopsis_reduce_tokens` | `12000` | Positive integer token budget for each digest merge group and generated summary. |
| `pipeline.glossary_note_workers` | `0` | CLI: `0` disables; `1`–`16` sets parallel note workers. The [Web/Desktop project switch](../guide/workspace.md#create-a-project) uses 4 when enabled. |
| `pipeline.annotation_alignment` | `true` | Align translated links/annotations. EPUB uses paragraph-end fallbacks; PDF omits failed items. See [PDF formats](formats.md#babeldoc). |
| `pipeline.annotation_alignment_concurrency` | `4` | Concurrent per-annotation requests within one logical paragraph. |

`three_draft_synthesis` produces **three independent drafts plus one source-aware
synthesis**, not a winner-selection contest. It uses `translation.body` and
`polish.body`; a normal batch makes four calls versus two for standard translation
with polishing. Three-draft concurrency is built in, not a user setting.
Keep the mode/configuration consistent to reuse checkpoints. Structural retry
exhaustion pauses three-draft work without paragraph splitting; standard translation
can fall back to individual paragraphs. Retries also consume usage.

Rolling context selects the newest contiguous translations that fit, including
newline separators; an oversized newest paragraph contributes a Unicode-safe tail.
Zero removes preceding translated context, not the built-in following-source
reference. It is reconstructed from saved translations.

`book_understanding` increases initial prescan work, especially for long chapters.
Chapters containing source text need usable digests before translation; a failed
whole-book synopsis does not block translation. Failed digests can be completed
on a later prepare/translate run. Preparation never extracts or pre-fills glossary
entries.

The synopsis budgets use `cl100k_base`, not character counts or provider-specific
tokenizers. Oversized source and individual digests are split as evenly as complete
Unicode characters permit; 8,001 source tokens at an 8,000-token limit become
roughly 4,000 and 4,001. Larger budgets can reduce requests but increase per-request
input, may exceed the selected model's context window, and can affect summary
quality. Leave room for instructions, formatting, style/glossary context, and
output: these are content budgets, not whole-request limits.
`synopsis_reduce_tokens` rejects summaries that exceed its budget; it does not
override the model's output-token limit. Budget changes apply to pending work and
do not by themselves regenerate verified complete digests or cached synopses.

Older configurations with `terminology_context: false` still load. The `true` setting and `terminology.*` model routes have been removed; remove these settings when upgrading. Incremental note generation is never enabled implicitly.

Body translation and fresh Reviewer requests always receive the full glossary;
there is no scope selector. Annotation alignment may add model requests;
placement-failure behavior depends on the [format](formats.md). Full workflow, cost, and resume
semantics belong in the [workflow guide](../guide/pipeline.md); markup/layout
limitations belong in [formats](formats.md).

<a id="review"></a>

### Review and publication

| Setting | Default | Meaning / range |
|---|---|---|
| `pipeline.review` | `true` | Run whole-book Review after complete translation. |
| `pipeline.review_concurrency` | `4` | Concurrent Review chunks and same-round Fixer calls; `1` is sequential. |
| `pipeline.review_output_retries` | `2` | Additional attempts for invalid or truncated single-segment Review output. Larger blocks are split first. Range `0`–`5`. |
| `pipeline.review_agent_loop` | `true` | Verify initial candidates with selectively requested evidence. |
| `pipeline.review_agent_max_evidence_rounds` | `2` | Evidence rounds per loop; `0`–`2`. |
| `pipeline.review_conflict_arbitration` | `true` | Arbitrate contradictory consistency recommendations after evidence review. |
| `pipeline.review_fix_loop` | `true` | Revise a run-local shadow translation and blindly review it again. |
| `pipeline.review_fix_max_rounds` | `2` | Provisional Fix rounds; `0`–`4`, not the total Review pass count. |
| `pipeline.review_clean_confirmations` | `2` | Consecutive clean whole-book confirmations; `1`–`2`. |
| `pipeline.review_autofix` | `true` | Publish Review revisions to formal chapter translations. |

`review_fix_loop` controls only temporary revisions. Turning it off does **not** stop
Autofix from changing the saved translation; use `review_autofix` for that.

CLI options can override `polish`, `review` and, for the separate `review` command,
`review_autofix`. `translate` has no `--no-autofix` option. See
[Review and Autofix](../guide/pipeline.md#review-and-autofix) for how to get suggestions
only, what happens after an interruption, and when results are reused.

<a id="pdf"></a>

### PDF backend

| Setting | Default | Meaning |
|---|---|---|
| `pipeline.pdf_backend` | `mineru` | `mineru` or `babeldoc`. |
| `pipeline.babeldoc_bridge_url` | `http://127.0.0.1:8765` | External BabelDOC HTTP bridge. |
| `pipeline.babeldoc_timeout` | `600` | Extract/fillback HTTP timeout in seconds. |
| `pipeline.babeldoc_pages` | Unset (`null`) | Optional 1-based selection, such as `"15"` or `"6-8"`; unset means all pages. |

MinerU converts PDF to a source EPUB and requires its separate credential for uncached
imports. BabelDOC is an optional independent AGPL service for layout-preserving
PDF work. Saved parser identity determines export eligibility/defaults;
changing this setting does not convert an existing project's backend.
See [PDF requirements and limitations](formats.md#pdf), not the model-routing table,
for choosing the backend.

## Output

| Setting | Default | Meaning |
|---|---|---|
| `output.mono` | `true` | Produce a monolingual edition. |
| `output.bilingual` | `false` | Also produce a source-and-translation edition. |
| `output.bilingual_order` | `target_first` | `target_first` or `source_first`; selects the first version in paragraph-paired formats and the left-hand version in PDF spreads. |
| `output.bilingual_preserve_source_style` | `false` | Preserve recorded source styles rather than the format's default source presentation. |
| `output.about_page` | `true` | Add the project “About this translation” page to EPUB output. |

`bilingual_preserve_source_style` is independent of ordering. In EPUB/HTML,
`true` inherits normal book styling instead of subdued source text. In DOCX,
`false` uses normal body styling; `true` restores recorded character styles,
including mixed spans in paragraphs/tables. It cannot recover styles never
recorded from the source.

The EPUB about page is Chinese for Simplified Chinese targets and otherwise
currently uses English.

CLI `--mono/--no-mono` and `--bilingual/--no-bilingual` override these edition
defaults for `translate` and `assemble`. With default YAML, `--bilingual` produces
both editions; `--no-mono --bilingual` requests only the bilingual edition.
Format selection and output paths are command options, not `output.format` or
`output.path` settings. See [formats](formats.md) for naming and availability.

## Segmentation

| Setting | Default | Meaning / range |
|---|---|---|
| `segment.max_tokens_per_batch` | `1800` | Source-token budget per translation batch; integer ≥ 1. |
| `segment.max_tokens_per_segment` | `1200` | Threshold for splitting long source paragraphs; integer ≥ 0, with `0` disabling splitting. |

Both use tiktoken `cl100k_base`, a common estimator rather than the live
provider's tokenizer. They are source-packing budgets, not output-token caps.

## Honorifics

Honorific handling follows the source/target language policy automatically; it
is not a separate configuration choice. Language-pair rules take precedence
over the shared guidance, preserving relationships and tone using natural target
language conventions. For example, Japanese-to-Chinese guidance covers forms
such as `先輩 → 前辈`. There is no `honorific` configuration section.

<a id="paths"></a>

## Paths and saved state

`paths.state_dir` defaults to `state`. Relative paths are interpreted from the
CLI working directory. Targets use
`<state_dir>/<slug>/targets/<target-language>/`, each with its own translations,
glossary, usage, timing, and Review data.

Keep the same directory, source content, and target configuration when resuming.
For isolated comparisons or a fresh translation, choose a new directory rather
than overwriting existing work. Historical state at the book root is not
automatically discovered or migrated. Saved state needs valid source/target
languages and a source-content hash. See [CLI resume](../guide/cli.md#resume).

<a id="saved-settings-reconstruction"></a>

## Saved settings reconstruction

When the CLI loads a saved YAML file, or Web/Desktop starts with saved global
and project settings, incompatible configuration is rebuilt from the current
schema:

1. Preserve the original settings before replacing anything.
2. Keep valid fields and values. Discard removed fields, invalid values, and
   dependent selections that can no longer be validated. Missing fields use
   current defaults; project model selections are checked against the global registry.
3. Do not translate obsolete names into aliases. Unsupported values fall back to
   current defaults; select supported options explicitly when creating a project
   or configuring a CLI run.

Web/Desktop also back up and reset unsupported default workflow templates and
invalid saved project workflow selections. Valid explicit project settings are
kept; the reset does not recreate an obsolete workflow's behavior.

When an older sparse project route names a valid primary model, Web/Desktop startup
keeps that choice. It saves `thinking: null` if the inherited effort is incompatible.
If the inherited fallback list includes the primary, it saves the remaining list in
the original order (or `[]` if empty). These repairs become explicit project overrides;
compatible omitted fields remain inherited. New YAML submissions with conflicts
are rejected rather than repaired.

CLI backups are exact copies beside the selected file, named
`<filename>.backup-<sha256>.yaml`; comments remain in the backup, while rebuilt
YAML contains supported settings only. Web backups live in PostgreSQL and
Desktop backups in the selected data root's catalog, alongside the settings
they protect. Web also backs up incompatible bootstrap YAML in PostgreSQL
without rewriting the mounted file. Reading defaults from bootstrap YAML applies
the same reconstruction without changing the file or saved settings. Unchanged
settings are not rewritten, and repeated startup does not duplicate backups.

If a backup or replacement cannot be saved, the original settings stay intact
and loading/startup fails. Malformed YAML must be corrected rather than guessed.
Reconstruction does not change source books, chapter translations, usage, or
frozen job snapshots. Queued jobs ignore the retired export punctuation switch
without changing their other settings. A job with a still-incompatible snapshot
must be started again under the rebuilt settings.
New Web/Desktop setting submissions and direct Core validation remain strict.
Use the backup to recover custom choices that are still supported by the current
schema; there is no separate configuration conversion command.

Usage ledgers are run data, not settings. Their conversion and cache-accounting
rules are documented under [CLI usage ledgers](cli.md#usage-ledgers).
