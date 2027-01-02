"""The Engine: one method per task, with sensible references and everything put in place."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest
import wenyi_core as wy

from tests.engine_books import locate, member, write_book
from tests.engine_fixtures import ScriptedModel, fix_reply, parse, polish_reply, render


def engine(model=None, **options) -> wy.Engine:
    return wy.Engine(model or ScriptedModel(locate=locate), "en", "zh", **options)


def lines(*texts: str, **options) -> list[wy.Unit]:
    return [wy.Unit(text, **options) for text in texts]


def test_a_batch_brings_its_own_references(tmp_path):
    model = ScriptedModel()
    one = engine(model)
    project = one.open(tmp_path / "p.wenyi", lines("Alice left.", "Bob stayed.", "Alice ran."))
    project.glossary.add("Alice", "爱丽丝")
    project.glossary.add("Bob", "鲍勃")
    for batch in project.pending("translate", tokens=1):
        batch.save(one.translate(batch))
    first, second, third = model.bodies
    assert "爱丽丝" in first["user"] and "鲍勃" not in first["user"]
    assert (first["context"], first["following"]) == ("(none)", '"Bob stayed."')
    assert second["context"] == "译Alice left." and "鲍勃" in second["user"]
    assert third["context"] == "译Alice left.\n译Bob stayed."


def test_every_reference_can_be_decided_by_the_caller(tmp_path):
    model = ScriptedModel()
    one = engine(model)
    project = one.open(tmp_path / "p.wenyi", lines("Alice left.", "Alice ran."))
    project.glossary.add("Alice", "爱丽丝")
    batch = project.pending("translate", tokens=1)[0]
    one.translate(batch, glossary={}, context="Mine.", following="", synopsis="S.", style="Dry.")
    [request] = model.bodies
    assert "爱丽丝" not in request["user"] and request["context"] == "Mine."
    assert "Alice ran." not in request["user"]
    assert "S." in request["user"] and "Dry." in request["system"] + request["user"]


def test_plain_text_needs_no_project():
    assert [str(text) for text in engine().translate(["One.", "Two."])] == ["译One.", "译Two."]
    with pytest.raises(TypeError, match="Pass a list of texts"):
        engine().translate("One.")


def test_styles_stay_on_their_words_unless_refused():
    text = parse("I saw <i>it</i> today.")
    [placed] = engine().translate([text])
    assert render(placed) == "译I saw <i>it</i> today."
    [loose] = engine().translate([text], align=False)
    assert render(loose) == "译I saw it today." and loose.unresolved


def test_polishing_and_revising_keep_styles_too():
    model = ScriptedModel(
        locate=locate,
        answers={
            "polish.body": polish_reply(lambda text: text.replace("译", "")),
            "review.fix": fix_reply(lambda user: "Look at it."),
        },
    )
    unit = wy.Unit(parse("See <i>it</i>."), target=parse("译See <i>it</i>."))
    assert render(engine(model).polish([unit])[0]) == "See <i>it</i>."
    issue = wy.Issue(0, "missing", "d", "s")
    assert render(engine(model).revise([unit], [issue])[0]) == "Look at <i>it</i>."


def test_a_saved_batch_is_seen_as_it_was_saved(tmp_path):
    seen = []

    def review(messages):
        seen.append(messages[-1]["content"])
        return {"issues": [], "reviewed_segments": 1, "complete": True}

    one = engine(ScriptedModel(answers={"review.scan": review}))
    project = one.open(tmp_path / "p.wenyi", lines("Alice left."))
    [batch] = project.pending("translate")
    with pytest.raises(ValueError, match="has no translation"):
        one.review(batch)
    batch.save(one.translate(batch))
    assert one.review(batch) == [] and "译Alice left." in seen[0]


def test_context_runs_on_through_a_document_but_not_through_scenes(tmp_path):
    write_book(tmp_path / "book.epub")
    model = ScriptedModel(locate=locate)
    one = engine(model)
    project = one.open(tmp_path / "p.wenyi", tmp_path / "book.epub")
    for batch in project.pending("translate"):
        batch.save(one.translate(batch))
    assert "whole link" in model.bodies[1]["context"]
    scenes = [*lines("Hi.", group="a"), *lines("Bye.", group="b")]
    project = one.open(tmp_path / "q.wenyi", scenes)
    first, second = project.pending("translate")
    first.save(one.translate(first))
    assert second.recent() == "" and second.recent(across_groups=True) == "译Hi."


def test_terms_are_read_from_the_saved_batch(tmp_path):
    seen = []

    def terms(messages):
        seen.append(messages[-1]["content"])
        return {
            "terms": [{"source": "Alice", "target": "爱丽丝", "type": "person", "scope": "stable"}]
        }

    one = engine(ScriptedModel(answers={"glossary.extract": terms}))
    project = one.open(tmp_path / "p.wenyi", lines("Alice left."))
    project.glossary.add("Bob", "鲍勃")
    [batch] = project.pending("translate")
    with pytest.raises(ValueError, match="no saved 'translate' result"):
        one.extract_terms(batch)
    batch.save(one.translate(batch))
    assert [term.target for term in one.extract_terms(batch)] == ["爱丽丝"]
    assert "译Alice left." in seen[0] and "鲍勃" in seen[0]


def test_terms_can_be_read_before_the_batch_is_saved(tmp_path):
    """Then an interruption repeats the batch, and never leaves out its names."""
    seen = []

    def terms(messages):
        seen.append(messages[-1]["content"])
        return {
            "terms": [{"source": "Alice", "target": "爱丽丝", "type": "person", "scope": "stable"}]
        }

    one = engine(ScriptedModel(answers={"glossary.extract": terms}))
    units = lines("Alice left.", "It was dark.")
    project = one.open(tmp_path / "p.wenyi", units)
    project.glossary.add("Bob", "鲍勃")
    [batch] = project.pending("translate")
    targets = one.translate(batch)
    assert [term.target for term in one.extract_terms(batch, targets)] == ["爱丽丝"]
    assert "译Alice left." in seen[0] and "鲍勃" in seen[0]
    assert len(project.pending("translate")) == 1, "Nothing was saved"
    one.extract_terms(units, targets)
    assert "译It was dark." in seen[1] and "鲍勃" not in seen[1]
    # What is passed counts, not what an earlier run saved.
    batch.save(targets)
    one.extract_terms(batch, ["她走了。", "天黑了。"])
    assert "她走了。" in seen[2] and "译Alice left." not in seen[2]
    with pytest.raises(ValueError):
        one.extract_terms(batch, targets[:1])
    assert len(seen) == 3


def test_a_summary_covers_every_chapter_or_is_empty(tmp_path):
    digests: dict[str, str] = {"Alice": "She leaves.", "Bob": "He stays."}

    def digest(messages):
        return next((d for name, d in digests.items() if name in messages[-1]["content"]), "")

    def synopsis(messages):
        assert "She leaves." in messages[-1]["content"] and "He stays." in messages[-1]["content"]
        return "All of it."

    model = ScriptedModel(answers={"synopsis.chapter": digest, "synopsis.book": synopsis})
    one = engine(model)
    units = [*lines("Alice left.", group="1"), *lines("Bob stayed.", group="2")]
    project = one.open(tmp_path / "p.wenyi", [*units, wy.Unit("Two", role="title", group="2")])
    assert one.summarize(project) == one.summarize(units) == "All of it."
    digests.pop("Bob")
    assert one.summarize(project) == "" and one.summarize([]) == ""


def test_a_summary_reads_the_headings_and_prose_of_each_chapter():
    sources: list[str] = []

    def digest(messages):
        sources.append(messages[-1]["content"])
        return "Digest."

    units = [
        wy.Unit("Chapter One", group="1", role="title"),
        wy.Unit("Alice left.", group="1"),
        wy.Unit("The lighthouse closed in 1921.", group="1", role="note"),
        wy.Unit("A lighthouse at dusk", group="1", role="attribute"),
        wy.Unit("She ran.", group="1"),
        wy.Unit("Part Two", group="2", role="title"),
        wy.Unit("Page 7", group="3", role="page_header"),
        wy.Unit("Bob stayed.", group="3"),
        wy.Unit("The Lighthouse", group="titles", role="title"),
    ]
    texts = {"1": "Chapter One\nAlice left.\nShe ran.", "3": "Bob stayed."}
    assert wy.chapter_texts(units) == texts
    model = ScriptedModel(answers={"synopsis.chapter": digest, "synopsis.book": lambda m: "All."})
    assert engine(model).summarize(units) == "All."
    assert sorted(source.split("\n\n")[0].split("\n", 1)[1] for source in sources) == sorted(
        texts.values()
    )


def test_a_summary_follows_the_style_it_is_given():
    seen: list[str] = []

    def synopsis(messages):
        seen.append(messages[-1]["content"])
        return "All of it."

    model = ScriptedModel(
        answers={"synopsis.chapter": lambda m: "Digest.", "synopsis.book": synopsis}
    )
    one = engine(model)
    assert one.summarize(lines("Alice left."), style="Tone: calm") == "All of it."
    assert one.summarize(lines("Alice left.")) == "All of it."
    assert "Tone: calm" in seen[0] and "Tone: calm" not in seen[1]
    assert not any("mappings" in prompt for prompt in seen)


def test_a_style_guide_reads_passages_from_across_the_text():
    seen = []

    def analyse(messages):
        seen.append(messages[-1]["content"])
        return {"genre": "novel", "tone": "calm"}

    units = lines(*(f"Sentence number {i} is here. " * 40 for i in range(60)))
    guide = engine(ScriptedModel(answers={"analysis.style": analyse})).describe_style(units)
    assert "calm" in guide and "number 0 " not in seen[0]
    assert all(f"number {i} " in seen[0] for i in (6, 18, 30, 42, 54))
    assert "【Sample at about 90% of the text】" in seen[0]


def test_issues_are_checked_against_the_project_and_remembered(tmp_path):
    asked = []

    def verify(messages):
        asked.append(1)
        ids = dict.fromkeys(re.findall(r'"candidate_id": "([^"]+)"', messages[1]["content"]))
        text = {"detail": "d", "suggestion": "s", "reason": "r", "evidence_refs": []}
        decisions = [{"candidate_id": i, "verdict": "confirmed", **text} for i in ids]
        return {"action": "final", "decisions": decisions, "new_issues": [], "complete": True}

    one = engine(ScriptedModel(answers={"review.verify": verify}))
    project = one.open(tmp_path / "p.wenyi", lines("Alice left.", "Bob stayed."))
    for batch in project.pending("translate"):
        batch.save(one.translate(batch))
    issues = [wy.Issue(1, "missing", "d", "s")]
    [confirmed] = one.verify(project, issues)
    assert confirmed.verified and confirmed.index == 1
    assert one.verify(project, issues) == [confirmed] and len(asked) == 1


def test_prompts_belong_to_one_task():
    model = ScriptedModel(answers={"polish.body": polish_reply(lambda text: text)})
    one = engine(model, prompts={"translate": "No slang.", "polish": wy.Prompt(system="Trim.")})
    [target] = one.translate(["Hello there."])
    one.polish([wy.Unit("Hello there.", target=target)])
    body, polish = model.requests
    assert "No slang." in body["system"] and "No slang." not in polish["system"]
    assert polish["system"].startswith("Trim.")


def test_precise_translation_uses_the_same_prompt_and_references():
    seen = []

    def reply(messages):
        seen.append(messages)
        return {"translations": ["译"]}

    model = ScriptedModel(answers={"translation.body": reply, "polish.body": reply})
    one = engine(model, prompts={"translate": "No slang."})
    assert str(one.translate(["Hello there."], context="Before.", precise=True)[0]) == "译"
    assert len(seen) == 4
    assert all("No slang." in m[0]["content"] and "Before." in m[1]["content"] for m in seen)


@pytest.mark.parametrize(
    "make, error, message",
    [
        (lambda: engine(prompts={"polsh": "x"}), ValueError, "Unknown task 'polsh' in prompts"),
        (lambda: engine(prompts={"align": "x"}), ValueError, "'align' uses no prompt"),
        (lambda: engine(prompts={"verify": wy.Prompt(system="x")}), TypeError, "instructions"),
        (lambda: engine(readings="loud"), ValueError, "Unknown readings"),
        (lambda: engine(genre="novel"), ValueError, "genre"),
        (lambda: wy.Engine(ScriptedModel(), "en", "en"), ValueError, "both en"),
        (lambda: wy.Engine(ScriptedModel(), "Thai", "tha"), ValueError, "both th"),
        (lambda: wy.Engine(ScriptedModel(), "en", "auto"), ValueError, "auto"),
    ],
)
def test_choices_that_cannot_work_are_reported_at_once(make: Callable, error, message):
    with pytest.raises(error, match=message):
        make()


# Projects opened by an engine.


@pytest.mark.parametrize("target", ["zh", "Klingon"])
def test_a_document_is_read_translated_and_written(tmp_path, target):
    write_book(tmp_path / "book.epub")
    one = wy.Engine(ScriptedModel(locate=locate), "en", target)
    assert one.target == ("tlh" if target == "Klingon" else "zh")

    def wanted(unit):
        return unit.meta["chapter_title"] != "Part Two: Return"

    project = one.open(tmp_path / "p.wenyi", tmp_path / "book.epub", select=wanted)
    for batch in project.pending("translate"):
        batch.save(one.translate(batch))
    project.write(tmp_path / "out.epub")
    assert "<h1>译One</h1>" in member(tmp_path / "out.epub", "1.xhtml")
    assert "<p>Second.</p>" in member(tmp_path / "out.epub", "2.xhtml")
    project.write(tmp_path / "both.html", bilingual=True)
    both = (tmp_path / "both.html").read_text(encoding="utf-8")
    assert "译She saw" in both and ">She saw" in both


def test_contents_and_book_titles_are_translated_as_titles(tmp_path):
    write_book(tmp_path / "book.epub")
    model = ScriptedModel(locate=locate)
    one = engine(model, prompts={"translate": "No slang."})
    project = one.open(tmp_path / "p.wenyi", tmp_path / "book.epub")
    project.glossary.add(wy.Term("Lighthouse", "灯塔"))
    for batch in project.pending("translate"):
        batch.save(one.translate(batch))
    project.write(tmp_path / "out.epub")
    [titles] = [
        request for request in model.requests if request["operation"] == "translation.title"
    ]
    assert titles["items"] == ["Part Two: Return", "The Lighthouse", "Sea stories"]
    assert "No slang." in titles["system"] and "Lighthouse → 灯塔" in titles["user"]
    bodies = [item for request in model.bodies for item in request["items"]]
    assert "One" in bodies and not set(titles["items"]) & set(bodies)  # Headings stay in place.
    assert "译Part Two: Return" in member(tmp_path / "out.epub", "nav.xhtml")
    assert "译The Lighthouse" in member(tmp_path / "out.epub", "c.opf")


@pytest.mark.parametrize("precise", [False, True])
def test_titles_keep_their_place_among_other_units(precise):
    def reply(messages):
        return {"translations": ["译Bob sat."]}

    model = ScriptedModel(answers={"translation.body": reply, "polish.body": reply})
    units = [
        wy.Unit("Contents", group="titles", role="title"),
        wy.Unit("Bob sat."),
        wy.Unit("Index", group="titles", role="title"),
    ]
    assert [str(text) for text in engine(model).translate(units, precise=precise)] == [
        "译Contents",
        "译Bob sat.",
        "译Index",
    ]
    [titles] = [
        request for request in model.requests if request["operation"] == "translation.title"
    ]
    assert titles["items"] == ["Contents", "Index"]
    assert len(model.requests) == (5 if precise else 2)


def test_a_project_belongs_to_one_pair_of_languages(tmp_path):
    path = tmp_path / "p.wenyi"
    engine().open(path, lines("Hi.")).close()
    with pytest.raises(ValueError, match="from en to zh, not from en to ja"):
        wy.Engine(ScriptedModel(), "en", "ja").open(path, lines("Hi."))
    assert wy.Project(path).units() == lines("Hi.")
    engine().open(path).close()


def test_units_of_your_own_are_written_by_you(tmp_path):
    project = engine().open(tmp_path / "p.wenyi", lines("Hi.", "Bye."))
    with pytest.raises(ValueError, match="write project.units"):
        project.write(tmp_path / "out.txt")
    with pytest.raises(TypeError, match="select= is for documents"):
        engine().open(tmp_path / "q.wenyi", lines("Hi."), select=lambda unit: True)


def test_a_converted_pdf_is_kept_beside_the_project(tmp_path, monkeypatch):
    caches = []

    def read(path, *, cache=None, pdf=None):
        caches.append(cache)
        return lines("Hi.", group="chapter 0")

    monkeypatch.setattr("wenyi_core.formats.documents.read", read)
    engine().open(tmp_path / "p.wenyi", tmp_path / "book.PDF").close()
    engine().open(tmp_path / "q.wenyi", Path(tmp_path / "book.epub")).close()
    assert caches == [f"{tmp_path / 'p.wenyi'}.files", None]


def test_many_threads_can_read_one_project(tmp_path):
    """The engine looks up terms, context and saved results inside the caller's threads."""
    one = engine()
    project = one.open(tmp_path / "p.wenyi", lines(*(f"Alice saw number {i}." for i in range(24))))
    project.glossary.add("Alice", "爱丽丝")
    batches = project.pending("translate", tokens=1)

    def work(batch):
        targets = one.translate(batch)
        return targets, batch.current(), project.units(), dict(project.data)

    for _ in range(3):
        for batch, (targets, *_rest) in wy.parallel(work, batches, max_workers=16):
            batch.save(targets)
    assert len(project.units()) == 24 and not project.pending("translate")


# Requests at once.


class CountingModel(ScriptedModel):
    """Remember the largest number of requests that were open at the same time."""

    def __init__(self, **options) -> None:
        super().__init__(**options)
        self._open, self.peak = 0, 0

    def complete(self, messages, **options) -> str:
        with self._lock:
            self._open += 1
            self.peak = max(self.peak, self._open)
        time.sleep(0.02)
        try:
            return super().complete(messages, **options)
        finally:
            with self._lock:
                self._open -= 1


def busy_model() -> CountingModel:
    return CountingModel(
        answers={
            "review.fix": fix_reply(lambda user: "Better."),
            "synopsis.chapter": lambda messages: "Digest.",
            "synopsis.book": lambda messages: "Synopsis.",
        },
    )


def align_eight(one: wy.Engine):
    return one.align([parse("I saw <i>it</i> today.")] * 8, ["今天我看见了"] * 8)


def revise_eight(one: wy.Engine):
    units = [wy.Unit(f"Line {i}.", target=f"译文{i}") for i in range(8)]
    return one.revise(units, [wy.Issue(i, "missing", "d", "s") for i in range(8)])


def summarize_eight(one: wy.Engine):
    return one.summarize([wy.Unit(f"Line {i}.", group=str(i)) for i in range(8)])


def translate_precisely(one: wy.Engine):
    return one.translate(["Hello there."], precise=True)


@pytest.mark.parametrize("call", [align_eight, revise_eight, summarize_eight, translate_precisely])
def test_the_caller_decides_how_many_requests_one_call_sends_at_once(call):
    def peak(**options) -> int:
        model = busy_model()
        if call is translate_precisely:
            model._answers |= dict.fromkeys(
                ("translation.body", "polish.body"), lambda messages: {"translations": ["你好"]}
            )
        call(engine(model, **options))
        return model.peak

    assert peak(max_workers=1) == 1
    assert peak(max_workers=2) == 2
    assert peak() == (3 if call is translate_precisely else 4)


def test_requests_at_once_are_checked_before_anything_is_paid_for():
    with pytest.raises(ValueError, match="max_workers must be at least 1"):
        engine(max_workers=0)
