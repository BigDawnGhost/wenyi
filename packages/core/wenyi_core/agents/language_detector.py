"""Model-based language detection with the official JSON response contract."""

from ..i18n.languages import normalize_language
from ..i18n.prompts import render
from ..llm.base import LLMClient


def detect_language(client: LLMClient, sample: str) -> str:
    """Detect a supported language from a source-only sample."""
    sample = sample[:1500]
    if not sample.strip():
        return ""
    operation = "language.detect"
    messages = client.prepare_messages(
        [
            {"role": "system", "content": render("language_detector_system")},
            {"role": "user", "content": sample},
        ],
        operation=operation,
        json_mode=True,
    )
    data = client.complete_json(messages, operation=operation)
    code = (data.get("language") if isinstance(data, dict) else "") or ""
    return normalize_language(str(code))
