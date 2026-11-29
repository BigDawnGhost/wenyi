"""Resume, inspect and explicitly publish a synthetic book using an offline client."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.books import open_workflow
from wenyi_core.sdk.prompts import PromptStage, with_prompts


def reply(_messages, operation, _json_mode):
    return json.dumps(
        {
            "analysis.style": {"tone": "direct", "style_guide": "Keep the sentences short."},
            "translation.title": {"titles": ["港口"]},
            "translation.body": {"translations": ["潮汐转向了。"]},
            "glossary.extract": {"terms": []},
            "review.scan": {"issues": [], "complete": True, "reviewed_segments": 1},
        }[operation]
    )


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "harbor.txt"
        source.write_text("The tide turned.", encoding="utf-8")
        config = Config.from_dict(
            {
                "language": {"source": "en", "target": "zh"},
                "llm": {"preset": "fake"},
                "paths": {"state_dir": str(root / "state")},
                "pipeline": {
                    "book_understanding": False,
                    "polish": False,
                    "review_fix_loop": False,
                },
            }
        )
        raw = FakeClient(reply, config=config.llm)
        client = with_prompts(
            raw,
            {
                PromptStage.TRANSLATION_BODY: lambda req: [
                    {
                        "role": "system",
                        "content": 'Use nautical terms. Return {"translations":[...]}.',
                    },
                    dict(req.default_messages[-1]),
                ]
            },
            revision="nautical-v1",
        )

        with open_workflow(source, config, client=client) as book:
            book.prepare()
            book.add_terms([GlossaryTerm("tide", "潮水")])
            assert book.resolve_term("tide", "潮汐")
            assert book.glossary()[0].target == "潮汐"
            book.translate(chapter=0)
            assert not book.status().pending

        with open_workflow(source, config, client=client) as book:
            book.translate()  # Resumes; the completed body isn't submitted again.
            report = book.review()
            assert not report.issues
            book.publish_review(report.result["review_id"])  # An explicit decision.
            assert book.resume_publication() is None
            (output,) = book.export(root / "edition.txt", format="txt")
            assert "潮汐转向了。" in output.read_text(encoding="utf-8")
        assert sum(c["operation"] == "translation.body" for c in raw.calls) == 1


if __name__ == "__main__":
    main()
