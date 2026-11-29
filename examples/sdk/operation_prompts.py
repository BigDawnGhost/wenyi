"""Inspect and replace official model requests offline: uv run python examples/sdk/operation_prompts.py."""

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.sdk.prompts import PromptRequest, PromptStage, with_prompts
from wenyi_core.sdk.tasks import ModelTasks


def title_prompt(request: PromptRequest):
    print(f"{request.stage.value}, turn {request.turn}, JSON mode: {request.json_mode}")
    print("Default title input:", request.default_messages[-1]["content"])
    return [
        {"role": "system", "content": 'Return one title as JSON: {"titles":["…"]}.'},
        {"role": "user", "content": "Translate 'The Garden' into French."},
    ]


def fake_reply(messages, operation, json_mode):
    assert json_mode
    if operation == "language.detect":
        return '{"language":"en"}'
    return '{"titles":["Le Jardin"]}'


def main() -> None:
    config = Config.from_dict(
        {"language": {"source": "en", "target": "fr"}, "llm": {"preset": "fake"}}
    )
    transport = FakeClient(fake_reply)
    client = with_prompts(transport, {PromptStage.TRANSLATION_TITLE: title_prompt})
    tasks = ModelTasks(config, client=client)
    print("Detected language:", tasks.detect_source_language("The Garden"))
    print("Title:", tasks.translate_titles(["The Garden"])[0])
    print("Exact replacement sent:", transport.calls[-1]["messages"])


if __name__ == "__main__":
    main()
