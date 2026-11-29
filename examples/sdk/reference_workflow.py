"""A reflowed reading edition assembled only from public SDK operations.

This recipe has no workspace, checkpoints or formal publication authority. It
deliberately reports Review findings rather than adopting them. Replace each
call directly; the default product's durable orchestration is a different host.
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from wenyi_core.config import Config
from wenyi_core.sdk.batches import batch_passages, recent_context
from wenyi_core.sdk.clients import ModelRequest, model_client
from wenyi_core.sdk.documents import parse_book
from wenyi_core.sdk.editions import render_book
from wenyi_core.sdk.review import candidates_from_scan
from wenyi_core.sdk.steps import apply_step
from wenyi_core.sdk.steps.models import polish_step, translate_step
from wenyi_core.sdk.tasks import ModelTasks


def reading_edition(source, destination, config, client, glossary):
    tasks = ModelTasks(config, client=client)
    book = parse_book(source, config)
    rows = book.passages()
    digests = {}
    if not rows:
        return render_book(book, destination), ()
    for chapter in book.document.chapters:
        text = "\n".join(segment.source for segment in chapter.text_segments)
        if text:
            digests[chapter.index] = tasks.digest_chapter(text)
    analysis = tasks.analyze_style(rows[0].source, chapter_digests=list(digests.values()))
    style = tasks.style_brief(analysis)
    synopsis = tasks.book_synopsis(
        list(digests.values()), style_brief=style, glossary_terms=glossary
    )
    completed = []
    findings = []
    row_iter = iter(rows)
    for chapter in book.document.chapters:
        chapter_rows = tuple(next(row_iter) for _ in chapter.text_segments)
        batches = batch_passages(chapter_rows, config.segment.max_tokens_per_batch)
        for idx, group in enumerate(batches):
            translate = translate_step(
                config,
                client=client,
                glossary_terms=glossary,
                style=style,
                context=recent_context(completed, config.pipeline.rolling_context_tokens),
                book_synopsis=synopsis,
                chapter_digest=digests.get(chapter.index, ""),
                next_source=batches[idx + 1][0].source if idx + 1 < len(batches) else "",
            )
            draft = apply_step(group, translate)
            final = apply_step(
                draft, polish_step(config, client=client, style=style, glossary_terms=glossary)
            )
            # This recipe keeps established names; the extraction step itself never merges.
            for term in tasks.extract_glossary(final, glossary_terms=glossary):
                glossary.setdefault(term.source, term.target)
            findings.extend(candidates_from_scan(tasks.scan_chunk(final, glossary_terms=glossary)))
            completed.extend(final)
    return render_book(book.with_passages(completed), destination), tuple(findings)


def main():
    operations = []

    def reply(r: ModelRequest):
        operations.append(r.operation)
        answers = {
            "synopsis.chapter": "A departure.",
            "analysis.style": {"style_guide": "Direct."},
            "synopsis.book": "A ship sets out.",
            "translation.body": {"translations": ["阿达出航了。"]},
            "polish.body": {"polished": ["阿达启航了。"]},
            "glossary.extract": {"terms": []},
            "review.scan": {"issues": [], "reviewed_segments": 1, "complete": True},
        }
        answer = answers[r.operation]
        return json.dumps(answer) if r.json_mode else answer

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "read.txt"
        source.write_text("Ada set sail.", encoding="utf-8")
        config = Config(source_lang="en", target_lang="zh", state_dir=str(root / "unused"))
        path, issues = reading_edition(
            source, root / "reading.txt", config, model_client(reply), {"Ada": "阿达"}
        )
        assert not issues and "阿达启航了。" in path.read_text(encoding="utf-8")
        assert not (root / "unused").exists()
        assert "glossary.extract" in operations and "review.scan" in operations


if __name__ == "__main__":
    main()
