"""Exercise official checkpoint scopes through the public Python API without services."""

from contextlib import closing, nullcontext
from dataclasses import replace

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.factory import build_client
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.sdk.batches import batch_passages, recent_context
from wenyi_core.sdk.books import open_workflow
from wenyi_core.sdk.clients import model_client
from wenyi_core.sdk.prompts import PromptStage, with_prompts
from wenyi_core.sdk.steps import Passage
from wenyi_core.storage.file import FileStorage

from tests.fake_llm import routing_handler

PROFILE_ARTIFACT = "sdk/prompt-profile.json"


@pytest.fixture
def book_input(tmp_path):
    source = tmp_path / "Harbor.txt"
    source.write_text("The tide turned.", encoding="utf-8")
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {
                "book_understanding": False,
                "polish": False,
                "review_fix_loop": False,
                "review_agent_loop": False,
                "annotation_alignment": False,
            },
            "paths": {"state_dir": str(tmp_path / "state")},
        }
    )
    return source, config


def test_book_session_resume_shadow_review_and_explicit_publication(book_input, tmp_path):
    source, config = book_input
    client = FakeClient(routing_handler)
    with open_workflow(source, config, client=client) as book:
        book.prepare()
        assert book.status().pending
        book.add_terms([GlossaryTerm("tide", "潮水")])
        assert book.resolve_term("tide", "潮汐")
        assert ("tide", "潮汐") in [(t.source, t.target) for t in book.glossary()]
        book.translate(chapter=0)
        assert not book.status().pending
        reviewed = book.review()
        rid = reviewed.result["review_id"]
        assert not reviewed.result.get("autofix")
        assert book.resume_publication() is None
        with pytest.raises(ValueError, match="not current"):
            book.publish_review("another-review-id")
        # A decision is not authorization for a later, different glossary snapshot.
        book.add_terms([GlossaryTerm("harbor", "港口")])
        with pytest.raises(ValueError, match="not current"):
            book.publish_review(rid)
        current = book.review()
        assert current.result["review_id"] != rid
        fixed = book.publish_review(current.result["review_id"])
        assert fixed.result["autofix"]["status"] == "completed"
        progress = []
        paths = book.export(
            tmp_path / "edition.txt", format="txt", progress=lambda *tick: progress.append(tick)
        )
        assert paths[0].is_file() and "译" in paths[0].read_text(encoding="utf-8") and progress
        assert book.export(paths[0], format="txt")[0] != paths[0]
    with pytest.raises(RuntimeError, match="closed"):
        book.status()
    client.calls.clear()
    with open_workflow(source, config, client=client) as reopened:
        reopened.translate()
    assert not any(c["operation"] == "translation.body" for c in client.calls)


def test_only_explicit_recovery_can_finish_pending_autofix(book_input, tmp_path):
    source, config = book_input
    client = FakeClient(routing_handler)
    store = FileStorage(str(tmp_path / "other"))
    try:
        with open_workflow(source, config, storage=store, client=client) as book:
            book.translate()
            outcome = book.review()
            index_key = f"reviews/{outcome.result['review_id']}/autofix/index.json"
            store.write_artifact(index_key, {"status": "applying", "locations": [], "records": []})
            original = store.load_chapter(0)
            client.calls.clear()
            with pytest.raises(ValueError, match="Resume.*publication"):
                book.review()
            assert client.calls == [] and store.load_chapter(0) == original
            pending = store.read_artifact(index_key)
            assert isinstance(pending, dict) and pending["status"] == "applying"
            assert book.resume_publication() is not None
            completed = store.read_artifact(index_key)
            assert isinstance(completed, dict) and completed["status"] == "completed"
        # An injected adapter remains usable; the SDK does not own its lifetime.
        assert store.load_manifest()["source_lang"] == "en"
    finally:
        store.close()


def test_revisioned_profile_never_adopts_or_overwrites_another_run(book_input):
    source, config = book_input
    client = FakeClient(routing_handler)
    profile = {PromptStage.ANALYSIS_STYLE: lambda r: None}
    with pytest.raises(ValueError, match="revision"):
        with open_workflow(source, config, client=with_prompts(client, profile)):
            pytest.fail("Missing profile revision")
    for rev in (None, "press-v1", "press-v1", "press-v2"):
        scoped = client if rev is None else with_prompts(client, profile, revision=rev)
        with open_workflow(source, config, client=scoped) as book:
            book.prepare()
    assert len([c for c in client.calls if c["operation"] == "analysis.style"]) == 3
    default_state = source.parent / "state" / "Harbor" / "targets" / "zh"
    assert (default_state / "manifest.json").is_file()
    assert not (default_state / PROFILE_ARTIFACT).exists()
    stamps = list((source.parent / "state" / ".sdk-prompts-v1").glob(f"*/**/{PROFILE_ARTIFACT}"))
    assert len(stamps) == 2
    with closing(FileStorage(str(stamps[0].parents[1]))) as store:
        with pytest.raises(ValueError, match="isolated workflow"):
            Orchestrator(config, client=client, storage=store).prepare(str(source))
        with pytest.raises(ValueError, match="different SDK prompt profile"):
            with open_workflow(source, config, client=client, storage=store):
                pytest.fail("Default book client must not adopt SDK prompt state")
    with closing(FileStorage(str(default_state))) as store:
        with pytest.raises(ValueError, match="SDK-managed local storage"):
            with open_workflow(
                source,
                config,
                client=with_prompts(client, profile, revision="press-v1"),
                storage=store,
            ):
                pytest.fail("A versioned book client must not adopt caller-owned state")
    default_client = FakeClient(routing_handler)
    redirected = config.model_copy(deep=True)
    redirected.state_dir = str(stamps[0].parents[4])
    with pytest.raises(ValueError, match="isolated workflow"):
        Orchestrator(redirected, client=default_client).run(str(source))
    assert not default_client.calls


def test_approval_and_caches_bind_model_and_glossary_note_policy(book_input):
    source, config = book_input
    different_client = build_client(Config(source_lang="en", target_lang="zh"))
    for client in (
        different_client,
        with_prompts(different_client, {PromptStage.REVIEW_SCAN: lambda _: None}, revision="v1"),
    ):
        with pytest.raises(ValueError, match="routing configuration"):
            with open_workflow(source, config, client=client):
                pytest.fail("Actual model routes must match the declared checkpoint identity")

    fake = FakeClient(routing_handler)
    with open_workflow(source, config, client=fake) as flow:
        flow.translate()
        rid = flow.review().result["review_id"]
    config.pipeline.glossary_note_workers = 1
    with open_workflow(source, config, client=fake, allow_glossary_notes=True) as flow:
        with pytest.raises(ValueError, match="not current"):
            flow.publish_review(rid)


@pytest.mark.parametrize("kind", ["prompts", "model"])
@pytest.mark.parametrize("injected_store", [False, True])
def test_orchestrator_rejects_versioned_clients_without_sdk_storage(
    book_input, tmp_path, kind, injected_store
):
    _, config = book_input
    if kind == "prompts":
        client = with_prompts(
            FakeClient(), {PromptStage.ANALYSIS_STYLE: lambda _: None}, revision="v1"
        )
    else:
        client = model_client(lambda _: "unused", revision="v1")
    store_context = (
        closing(FileStorage(str(tmp_path / "caller"))) if injected_store else nullcontext()
    )
    with store_context as store:
        with pytest.raises(ValueError, match="require isolated book state"):
            Orchestrator(config, client=client, storage=store)


def test_namespaced_sdk_refuses_unstamped_nonempty_state(book_input, tmp_path):
    source, config = book_input
    client = with_prompts(FakeClient(), {PromptStage.ANALYSIS_STYLE: lambda _: None}, revision="v1")
    with open_workflow(source, config, client=client):
        pass
    (stamp,) = (tmp_path / "state").rglob(PROFILE_ARTIFACT)
    stamp.unlink()  # Simulate external loss of provenance in this synthetic fixture.
    with pytest.raises(ValueError, match="Refusing to adopt"):
        with open_workflow(source, config, client=client):
            pytest.fail("Must not re-tag used state")


def test_scoped_session_restores_client_diagnostics_on_error(book_input):
    source, config = book_input
    client = FakeClient(routing_handler)
    events = []
    client.set_event_sink(lambda name, **_: events.append(name))
    with pytest.raises(ValueError, match="does not exist"):
        with open_workflow(source, config, client=client) as book:
            book.translate(chapter=99)
    client._emit_event("back_at_host")
    assert events == ["back_at_host"]


def test_batching_and_context_preserve_identity_and_pending_boundaries():
    rows = (
        Passage("first", "hello world", "discard"),
        Passage("gap", "A"),
        Passage("keep", "B", "译"),
        Passage("empty", "", ""),
    )
    assert tuple(p for group in batch_passages(rows, 2) for p in group) == rows
    assert recent_context(rows, 64) == "译"
    assert recent_context(rows, 0) == ""
    assert batch_passages(rows, 2, batcher=lambda batch, _: [batch[:2], batch[2:]]) == (
        rows[:2],
        rows[2:],
    )
    for invalid in (
        [rows[::-1]],
        [[rows[0]], [rows[0]]],
        [rows, []],
        [[replace(rows[0], target="edit"), *rows[1:]]],
    ):
        with pytest.raises(ValueError, match="partition"):
            batch_passages(rows, 2, batcher=lambda *_: invalid)
