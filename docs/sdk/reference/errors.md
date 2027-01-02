# Errors

`wy.WenyiError` is the base class of all errors with a name of their own on this page. Each has a
`code` that stays the same when the message changes.

Errors that mean "try again or change something":

| Error | Raised when |
|---|---|
| `wy.ProviderRequestError` | A request failed and repeating it did not help. See [failed requests](#failed-requests). |
| `wy.TranslationError` | The model repeatedly returned no usable translation, or one with damaged characters. Nothing was saved; try again, use smaller batches or another model. |
| `wy.ReviewOutputError` | A review reply is incomplete. Review fewer units at once. |
| `wy.PrecisionError` | A draft or the synthesis of a `precise` translation stayed unusable. |
| `wy.TitleOutputError` | A step that translates titles received the wrong number of them. |
| `wenyi_core.llm.json_parser.JsonParseError` | The reply to `ask_json` or `describe_style` is not JSON. |
| `wenyi_core.formats.pdf_bridge.BabeldocBridgeError` | A [bridge](../manual/pdf.md#when-it-does-not-work) cannot be reached, or cannot read or write a PDF. |
| `wenyi_core.errors.MissingKeyError` | The environment variable with the API key is not set. |
| `wenyi_core.errors.UnsupportedLanguageError` | A language is unknown, or source and target are the same. |
| `wenyi_core.errors.ProjectFileError` | The project file is damaged, is no Wenyi project, or holds a translation for other languages. The file is left as it is. |
| `wenyi_core.errors.SchemaTooNew` | A newer version of Wenyi created the project file. |
| `TypeError` from `open` or `save` | `meta`, item data or a value in `data` is not plain JSON. |
| `ValueError` | An argument is not usable, such as an unknown model or task, a duplicate `id`, or a wrong number of results. |

`MissingKeyError` is also a `RuntimeError`; `UnsupportedLanguageError` and `ProjectFileError` are
also a `ValueError`.

<a id="failed-requests"></a>

## Failed requests

A failed request raises `wy.ProviderRequestError`, whichever provider it was sent to and wherever
the key came from:

| Attribute | Meaning |
|---|---|
| `status_code` | The HTTP status, or `None`. With 401 (key rejected) or 402 (no credit left), no other request will succeed either. |
| `reason` | Why it was worth repeating, such as `"http_429"`, `"timeout"` or `"connection"`; otherwise `None` |
| `__cause__` | The provider's own error. It is missing if a model received `api_key`, because the error could repeat the key. |

A failure inside [your own provider](../manual/models.md#own-provider) is reported in the same way;
unless a model received `api_key`, the message ends with that of your error.
A mistake in the function, such as a `KeyError`, is shown as it is.

<a id="unusable-replies"></a>

## Replies that cannot be used

A failed request always raises an error, whichever method sent it. A reply that cannot be used
does not always: a method that improves something usable keeps it, and logs a warning through
Python's `logging`. Saving that result marks the batch as finished, so look at the warnings and
use `redo` if necessary:

| Method | Reply cannot be used |
|---|---|
| `translate`, `review` | Raises. Text with damaged characters is asked for again first. |
| `describe_style`, `ask_json` | Raises if it is not JSON |
| `align` | Leaves the item `unresolved` |
| `polish` | Keeps the previous translations |
| `revise` | Keeps the previous translation of that unit |
| `verify` | Keeps the issue with `verified=False` |
| `extract_terms` | Returns no terms |
| `summarize` | Returns an empty text |

`BookWorkflow` treats polishing, terms, alignment and summaries as optional, as the applications
do. There, a failed request of these steps is also only a warning.
