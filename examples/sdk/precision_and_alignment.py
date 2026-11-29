"""Compose independent drafts, source-aware synthesis, a chunk scan and annotation alignment."""

from wenyi_core.alignment import AlignmentUnit
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.tasks import ModelTasks


def main() -> None:
    initial_replies = iter(['["阿达回来了。"]', '["阿达回港了。"]', '["阿达返回港口。"]'])

    def respond(_messages, operation, _json_mode):
        if operation == "translation.body":
            return next(initial_replies)
        return {
            "polish.body": '["阿达回到了港口。"]',
            "review.scan": '{"reviewed_segments":1,"complete":true,"issues":[]}',
            "annotation.align": '{"target_quote":"阿达","context":"阿达回到了港口"}',
        }[operation]

    config = Config.from_dict(
        {"language": {"source": "en", "target": "zh"}, "llm": {"preset": "fake"}}
    )
    tasks = ModelTasks(config, client=FakeClient(respond))
    # region precision-and-scan
    sources = [Passage("return-to-harbor", "Ada returned to the harbor.")]
    drafts = [tasks.precision_draft(sources, style="Use plain prose.") for _ in range(3)]
    synthesized = tasks.precision_synthesize(sources, drafts, style="Use plain prose.")
    scan = tasks.scan_chunk(synthesized)
    print(synthesized[0].target, scan.issues)
    # endregion precision-and-scan

    # region annotation-alignment
    paragraph = synthesized[0]
    assert paragraph.target is not None
    item = {"id": "name", "mode": "range", "source_start": 0, "source_end": 3}
    unit = AlignmentUnit(paragraph.id, paragraph.source, paragraph.target, (item,))
    [placement] = tasks.align_annotations([unit])
    print(placement.target_digest, placement.placements)
    # endregion annotation-alignment


if __name__ == "__main__":
    main()
