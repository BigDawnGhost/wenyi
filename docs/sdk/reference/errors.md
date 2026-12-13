# Errors

Errors that mean "try again or change something":

| Error | Raised when |
|---|---|
| `wy.TranslationError` | The model repeatedly returned no usable translation. Nothing was saved; try again, use smaller batches or another model. |
| `wy.ReviewOutputError` | A review reply is incomplete. Review fewer units at once. |
| `wy.PrecisionError` | A draft or the synthesis of a `precise` translation stayed unusable. |
| `wy.PrecisionOutputError` | A `precise` reply kept the requested count but could not be mapped onto its segments; the batch is retried in halves. |
| `wy.TitleOutputError` | A step that translates titles received the wrong number of them. |
| `wenyi_core.llm.json_parser.JsonParseError` | The reply to `ask_json` or `describe_style` is not JSON. |
| `wenyi_core.formats.pdf_bridge.BabeldocBridgeError` | A [bridge](../manual/pdf.md#when-it-does-not-work) cannot be reached, or cannot read or write a PDF. |
| The provider's own error | A request failed and repeating it did not help, for example because the key was rejected. |
| `RuntimeError` from `Engine` | The environment variable with the API key is not set. |
| `wenyi_core.errors.SchemaTooNew` | A newer version of Wenyi created the project file. |
| `TypeError` from `open` or `save` | `meta`, item data or a value in `data` is not plain JSON. |
| `ValueError` | An argument is not usable, such as an unknown model, language or task, a project of other languages, a duplicate `id`, or a wrong number of results. |

All named Wenyi errors in this table are subclasses of `wenyi_core.errors.WenyiError`.

<a id="unusable-replies"></a>

## Replies that cannot be used

A failed request always raises an error, whichever method sent it. A reply that cannot be used
does not always: a method that improves something usable keeps it, and logs a warning through
Python's `logging`. Saving that result marks the batch as finished, so look at the warnings and
use `redo` if necessary:

| Method | Reply cannot be used |
|---|---|
| `translate`, `review` | Raises |
| `describe_style`, `ask_json` | Raises if it is not JSON |
| `align` | Leaves the item `unresolved` |
| `polish` | Keeps the previous translations |
| `revise` | Keeps the previous translation of that unit |
| `verify` | Keeps the issue with `verified=False` |
| `extract_terms` | Returns no terms |
| `summarize` | Returns an empty text |

`BookWorkflow` treats polishing, terms, alignment and summaries as optional, as the applications
do. There, a failed request of these steps is also only a warning.
