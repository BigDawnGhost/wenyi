"""A host's ordinary model function, used both without and with Wenyi model tasks."""

import json
from dataclasses import replace

from wenyi_core.config import Config
from wenyi_core.sdk.clients import ModelRequest, model_client
from wenyi_core.sdk.steps import Passage, apply_step
from wenyi_core.sdk.steps.models import translate_step
from wenyi_core.sdk.tasks import ModelTasks


def local_model(text: str) -> str:
    # Replace this offline implementation with your inference engine or existing service.
    return {"The tide turned.": "潮水转向了。", "Harbor": "港口"}[text]


def main() -> None:
    batch = (Passage("p1", "The tide turned."),)
    # No Wenyi prompts, Config, client, model names or output format.
    independently = tuple(replace(row, target=local_model(row.source)) for row in batch)
    assert independently[0].target == "潮水转向了。"
    custom = apply_step(batch, lambda rows: {row.id: local_model(row.source) for row in rows})
    assert custom == independently

    # Reuse an official task but let the same local service do the inference.
    def generate(request: ModelRequest) -> str:
        if request.operation == "translation.title":
            return json.dumps({"titles": [local_model("Harbor")]})
        assert request.operation == "translation.body" and request.json_mode
        return json.dumps({"translations": [local_model(request.messages[-1]["content"])]})

    client = model_client(generate, revision="local-model-v1")
    config = Config(source_lang="en", target_lang="zh")
    step = translate_step(
        config, client=client, prompt=lambda r: [{"role": "user", "content": r.passages[0].source}]
    )
    assert apply_step(batch, step) == independently
    assert ModelTasks(config, client=client).translate_titles(["Harbor"]) == ["港口"]


if __name__ == "__main__":
    main()
