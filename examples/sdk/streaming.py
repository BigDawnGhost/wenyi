"""Drive an in-memory translation stream yourself; no prefetch, provider or project."""

import json

from wenyi_core.config import Config
from wenyi_core.sdk.batches import iter_batches
from wenyi_core.sdk.clients import ModelRequest, model_client
from wenyi_core.sdk.steps import Passage, edit_targets, select_passages
from wenyi_core.sdk.steps.models import translate_step
from wenyi_core.sdk.tasks import ModelTasks
from wenyi_core.sdk.terms import collect_terms


def generate(request: ModelRequest) -> str:
    if request.operation == "glossary.extract":
        return '{"terms":[{"source":"Ada","target":"阿达","type":"person"}]}'
    if request.operation == "translation.body":
        return json.dumps({"translations": ["阿达到了。"] * 2})
    raise AssertionError(request.operation)


def people(selected, existing):
    """This host's source-only lookup; no such policy or prompt is installed by Wenyi."""
    if "Ada" not in {term.source for term in existing} and any("Ada" in p.source for p in selected):
        return {"Ada": "阿达"}
    return {}


def main():
    config = Config(source_lang="en", target_lang="zh")
    client = model_client(generate)
    tasks = ModelTasks(config, client=client)
    glossary = {"harbor": "港口"}
    rows = (
        Passage(str(i), text)
        for i, text in enumerate(
            ("Ada arrived.", "At the harbor.", "Ada called.", "The watch answered.")
        )
    )
    for group in iter_batches(rows, size=2):
        chosen = [p.id for p in group if "Ada" in p.source]
        if "Ada" not in glossary:
            proposals = collect_terms(group, people, only=chosen, glossary_terms=glossary)
            for term in proposals:
                glossary.setdefault(term.source, term.target)  # This host chooses to accept.

        pending = translate_step(config, client=client, glossary_terms=glossary).prepare(group)
        messages = pending.messages
        messages[0]["content"] += "\nKeep dialogue terse."
        draft = pending.run(messages=messages)
        if group[0].id == "0":
            draft = edit_targets(draft, {group[0].id: "阿达抵达了。"})
            # Different hosts can extract after manual editing, before it, or not at all.
            for term in tasks.extract_glossary(draft, only=chosen, glossary_terms=glossary):
                print("Observed term:", term.source, term.target)
        print([(p.id, p.target) for p in select_passages(draft, chosen)])


if __name__ == "__main__":
    main()
