"""Run the individual book-understanding and terminology tasks without a project or credentials."""

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.tasks import ModelTasks


def main() -> None:
    client = FakeClient(
        lambda _, operation, __: {
            "language.detect": '{"language":"en"}',
            "synopsis.chapter": "Ada 离开了港口。",
            "analysis.style": '{"tone":"克制","style_guide":"保留短句。"}',
            "synopsis.book": "故事从 Ada 离开港口开始。",
            "translation.title": '{"titles":["离港"]}',
            "glossary.extract": '{"terms":[{"source":"Ada","target":"阿达","type":"person"}]}',
        }[operation]
    )
    # region understanding
    sample = "Ada left the harbor."
    detector = ModelTasks(Config.from_dict({"llm": {"preset": "fake"}}), client=client)
    source = detector.detect_source_language(sample)
    config = Config.from_dict(
        {"language": {"source": source, "target": "zh"}, "llm": {"preset": "fake"}}
    )
    tasks = ModelTasks(config, client=client)
    digest = tasks.digest_chapter(sample)
    analysis = tasks.analyze_style(sample, chapter_digests=[digest])
    brief = tasks.style_brief(analysis)
    synopsis = tasks.book_synopsis([digest], style_brief=brief)
    # endregion understanding

    # region titles-and-terms
    existing = [GlossaryTerm("harbor", "港口")]
    titles = tasks.translate_titles(["Leaving the harbor"], glossary_terms=existing)
    paragraphs = [Passage("chapter-1-opening", sample, "阿达离开了港口。")]
    candidates = tasks.extract_glossary(paragraphs, glossary_terms=existing)
    # endregion titles-and-terms
    print(synopsis, titles, [(term.source, term.target) for term in candidates])


if __name__ == "__main__":
    main()
