"""Four-call precision execution, durable resume and guarded final publication."""

import json
import signal
from dataclasses import replace
from threading import Event, Lock

import pytest
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.pipeline.translate import precision as precision_module
from wenyi_core.pipeline.translate.precision import PrecisionBatchExecutor
from wenyi_core.pipeline.translate.precision_records import load_precision_call
from wenyi_core.pipeline.translate.translation import TranslationService
from wenyi_core.steps.agents.precision import PrecisionError
from wenyi_core.storage.precision_archive import PrecisionArchive
from wenyi_core.text.alignment import target_digest

from tests.fake_llm import MeteredFakeClient
from tests.precision_fixtures import PrecisionHandler as Handler
from tests.precision_fixtures import artifact as _artifact
from tests.precision_fixtures import precision_config as _config
from tests.precision_fixtures import precision_plan as _plan
from tests.precision_fixtures import precision_store as _store


def test_four_calls_produce_synthesis_directly_and_keep_first_draft_for_comparison(tmp_path):
    store, config, handler = _store(tmp_path), _config(tmp_path), Handler()
    client = MeteredFakeClient(handler=handler)
    result = PrecisionBatchExecutor(client, config).execute(_plan(store), store)
    assert result.targets == ("润1:0", "润1:1")
    first = _artifact(store, f"{result.precision_key}/drafts/T1.json")["payload"]
    assert result.before_polish == tuple(PrecisionArchive(store).get(first["targets_ref"]))
    assert handler.counts == {"translate": 3, "synthesis": 1}
    assert [call["operation"] for call in client.calls] == ["translation.body"] * 3 + [
        "polish.body"
    ]
    assert all(call["max_tokens"] is None for call in client.calls)
    assert all(segment.target is None for segment in store.load_chapter(0).text_segments)
    assert _artifact(store, f"{result.precision_key}/publication.json")["status"] == "ready"


@pytest.mark.parametrize("boundary", range(1, 5))
def test_resume_each_checkpoint_reuses_completed_work(tmp_path, boundary):
    store, config, handler = _store(tmp_path), _config(tmp_path), Handler()
    client = MeteredFakeClient(handler=handler)
    writes = 0

    def interrupt():
        nonlocal writes
        writes += 1
        if writes == boundary:
            raise RuntimeError("interrupted")

    executor = PrecisionBatchExecutor(client, config)
    with pytest.raises(RuntimeError, match="interrupted"):
        executor.execute(_plan(store), store, checkpoint=interrupt)
    result = executor.execute(_plan(store), store)
    assert result.targets == ("润1:0", "润1:1")
    assert len(client.calls) == 4


def test_invalid_synthesis_is_not_published_and_drafts_are_not_regenerated(tmp_path):
    store, config, handler = _store(tmp_path), _config(tmp_path), Handler(invalid=True)
    client = MeteredFakeClient(handler=handler)
    executor = PrecisionBatchExecutor(client, config)
    with pytest.raises(PrecisionError):
        executor.execute(_plan(store), store)
    attempts = 1 + config.pipeline.align_retry_limit
    assert len(client.calls) == 3 + attempts
    handler.invalid = False
    result = executor.execute(_plan(store), store)
    assert len(client.calls) == 4 + attempts
    assert handler.counts["translate"] == 3
    assert result.targets == (f"润{attempts + 1}:0", f"润{attempts + 1}:1")
    assert all(segment.target is None for segment in store.load_chapter(0).text_segments)


@pytest.mark.parametrize("stage", ["translate", "synthesis"])
def test_structural_retry_repeats_only_failed_request_and_reuses_success(tmp_path, stage):
    store, config, handler = _store(tmp_path), _config(tmp_path), Handler()
    lock = Lock()
    failed_messages = []

    def fail_once(messages, tier, json_mode):
        task_message = next(m for m in messages if "Task (JSON):\n" in m["content"])
        task = json.loads(task_message["content"].split("Task (JSON):\n")[1])
        kind = "synthesis" if "drafts" in task else "translate"
        response = handler(messages, tier, json_mode)
        with lock:
            if kind == stage and not failed_messages:
                failed_messages.append(messages)
                return '{"translations":[]}'
        return response

    client = MeteredFakeClient(handler=fail_once)
    executor = PrecisionBatchExecutor(client, config)
    result = executor.execute(_plan(store), store)
    assert len(client.calls) == 5
    assert handler.counts == {
        "translate": 3 + (stage == "translate"),
        "synthesis": 1 + (stage == "synthesis"),
    }
    operation = "translation.body" if stage == "translate" else "polish.body"
    requests = [call for call in client.calls if call["operation"] == operation]
    assert all(call["max_tokens"] is None for call in requests)
    # The failed stage alone retries, quoting the rejection instead of repeating it.
    extended = [call for call in requests if len(call["messages"]) > len(failed_messages[0])]
    assert len(extended) == 1
    assert extended[0]["messages"][: len(failed_messages[0])] == failed_messages[0]
    assert extended[0]["messages"][-2]["role"] == "assistant"
    assert "failed local validation" in extended[0]["messages"][-1]["content"]
    records = [
        load_precision_call(store, key)
        for key in store.list_artifacts(f"{result.precision_key}/calls/")
        if key.endswith(".json")
    ]
    assert len(records) == 5
    failed = [record for record in records if record["status"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["error_category"] == "invalid_output"
    assert json.loads(failed[0]["raw_response"]) == {"translations": []}
    assert sum(record["status"] == "completed" for record in records) == 4
    assert executor.execute(_plan(store), store) == result
    assert len(client.calls) == 5
    usage = client.usage_summary()
    assert usage["totals"]["calls"] == 5
    assert usage["totals"]["total_tokens"] == 40
    assert usage["by_stage"][operation]["calls"] == len(requests)


@pytest.mark.parametrize("change", ["source", "context", "route"])
def test_incompatible_pending_checkpoints_are_not_reused(tmp_path, change):
    store, config = _store(tmp_path), _config(tmp_path)
    client = MeteredFakeClient(handler=Handler())
    executor, plan = PrecisionBatchExecutor(client, config), _plan(store)
    first = executor.execute(plan, store)
    if change == "source":
        manifest = store.load_manifest()
        manifest["source_sha256"] = "1" * 64
        store.save_manifest(manifest)
    elif change == "context":
        plan = replace(plan, context="new context")
    else:
        route = config.llm.routes["translation.body"]
        config.llm.models["fake/different-model"] = config.llm.models[route.model]
        config.llm.routes["translation.body"] = route.model_copy(
            update={"model": "fake/different-model"}
        )
    second = executor.execute(plan, store)
    assert second.precision_key != first.precision_key
    assert len(client.calls) == 8


def test_builtin_concurrency_preserves_saved_work(tmp_path, monkeypatch):
    store, config = _store(tmp_path), _config(tmp_path)
    workers = []
    original_pool = precision_module.ThreadPoolExecutor

    def pool(*, max_workers):
        workers.append(max_workers)
        return original_pool(max_workers=max_workers)

    monkeypatch.setattr(precision_module, "ThreadPoolExecutor", pool)
    client = MeteredFakeClient(handler=Handler())
    executor = PrecisionBatchExecutor(client, config)
    first = executor.execute(_plan(store), store)
    assert executor.execute(_plan(store), store) == first
    assert workers == [3]
    assert len(client.calls) == 4


def test_ctrl_c_cancels_model_work_before_joining_draft_threads(tmp_path, monkeypatch):
    store, config = _store(tmp_path), _config(tmp_path)
    started, release = Event(), Event()
    entered, lock = [], Lock()

    def blocking(messages, tier, json_mode):
        with lock:
            entered.append(True)
            if len(entered) == 3:
                started.set()
        # Bound a failing implementation's join rather than hanging the test suite.
        release.wait(timeout=5)
        return Handler()(messages, tier, json_mode)

    class CancellableClient(MeteredFakeClient):
        cancelled = False

        def cancel(self):
            self.cancelled = True
            release.set()

    client = CancellableClient(handler=blocking)
    previous = signal.getsignal(signal.SIGINT)

    def interrupt(_):
        assert started.wait(timeout=5)
        handler = signal.getsignal(signal.SIGINT)
        assert callable(handler)
        handler(signal.SIGINT, None)
        raise AssertionError("SIGINT did not interrupt the precision batch")

    monkeypatch.setattr(precision_module, "as_completed", interrupt)
    with pytest.raises(KeyboardInterrupt):
        PrecisionBatchExecutor(client, config).execute(_plan(store), store)
    assert client.cancelled
    assert release.is_set()
    assert signal.getsignal(signal.SIGINT) is previous


def test_intentional_blanks_and_numeric_only_batches(tmp_path):
    store, config = _store(tmp_path, ("OCR", "123")), _config(tmp_path)
    result = PrecisionBatchExecutor(MeteredFakeClient(handler=Handler(blank=True)), config).execute(
        _plan(store, allow_empty=True), store
    )
    assert result.targets == ("", "123")
    numeric = _store(tmp_path / "numeric", ("123", "---"))
    client = MeteredFakeClient(handler=Handler())
    assert PrecisionBatchExecutor(client, config).execute(_plan(numeric), numeric).targets == (
        "123",
        "---",
    )
    assert not client.calls


@pytest.mark.parametrize("boundary", [1, 4])
def test_protected_sources_survive_generation_archive_and_resume(tmp_path, boundary):
    source = "10\u2005\u20059\u2005\u20058"
    store, config, handler = _store(tmp_path, ("one", source)), _config(tmp_path), Handler()

    def normalize_spaces(messages, tier, json_mode):
        response = json.loads(handler(messages, tier, json_mode))
        response["translations"][1] = source.replace("\u2005", " ")
        return json.dumps(response)

    client = MeteredFakeClient(handler=normalize_spaces)
    executor, plan = PrecisionBatchExecutor(client, config), _plan(store)
    writes = 0

    def interrupt():
        nonlocal writes
        writes += 1
        if writes == boundary:
            raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        executor.execute(plan, store, checkpoint=interrupt)
    result = executor.execute(plan, store)
    assert result.targets == ("润1:0", source)
    assert result.before_polish[1] == source
    assert len(client.calls) == 4
    keys = [
        key
        for key in store.list_artifacts(f"{result.precision_key}/calls/")
        if key.endswith(".json")
    ]
    assert len(keys) == 4
    for key in keys:
        record = load_precision_call(store, key)
        assert record["status"] == "completed"
        assert record["targets"][1] == source
        assert json.loads(record["raw_response"])["translations"][1] == source.replace(
            "\u2005", " "
        )
    assert all(segment.target is None for segment in store.load_chapter(0).text_segments)


def test_cached_targets_restore_protected_sources(tmp_path):
    source = "10\u2005\u20059\u2005\u20058"
    store, config = _store(tmp_path, ("one", source)), _config(tmp_path)
    run = precision_module._PrecisionRun(
        MeteredFakeClient(handler=Handler()),
        config,
        _plan(store),
        store,
        checkpoint=None,
        progress=None,
    )
    assert run.targets(["译文", ""]) == ["译文", source]
    assert run.targets(["译文", "10 9 8"]) == ["译文", source]
    with pytest.raises(PrecisionError):
        run.targets(["", source])


def test_guarded_publication_keeps_manual_edits_and_recovers_marker(tmp_path, monkeypatch):
    store, config = _store(tmp_path), _config(tmp_path)
    client = MeteredFakeClient(handler=Handler())
    service = Orchestrator(config, client)._translation

    def interrupt(*_):
        raise RuntimeError("after publication")

    monkeypatch.setattr(service._precision, "mark_published", interrupt)
    with pytest.raises(RuntimeError, match="after publication"):
        service.run(store, book_synopsis="synopsis")
    key = next(
        key
        for key in store.list_artifacts("precision/chapters/0/")
        if key.endswith("/publication.json")
    )
    assert _artifact(store, key)["status"] == "ready"
    later = MeteredFakeClient(handler=Handler())
    Orchestrator(config, later)._translation.run(store, book_synopsis="synopsis")
    assert _artifact(store, key)["status"] == "published"
    assert not [
        call for call in later.calls if call["operation"] in {"translation.body", "polish.body"}
    ]
    usage = store.load_usage()
    assert usage is not None
    assert usage["by_stage"]["translation.body"]["calls"] == 3
    assert usage["by_stage"]["polish.body"]["calls"] == 1


@pytest.mark.parametrize(
    ("title", "label", "payload"),
    [
        ("progress.stage.reviewRound:2", "progress.stage.reviewRound:2", {"label_kind": "text"}),
        ("", "progress.stage.chapter:1", None),
    ],
)
def test_chapter_and_precision_progress_distinguish_titles_from_keys(
    tmp_path, title, label, payload
):
    store = _store(tmp_path)
    chapter = store.load_chapter(0)
    chapter.title = title
    store.save_chapter(chapter)
    service = Orchestrator(_config(tmp_path), MeteredFakeClient(handler=Handler()))._translation
    seen = []
    service.run(store, book_synopsis="", progress=lambda *args: seen.append(args))

    chapter_ticks = [tick for tick in seen if tick[2].partition(" · ")[0] == label]
    assert [tick[2] for tick in chapter_ticks] == [
        label,
        f"{label} · Generating three translations",
        f"{label} · Combining and polishing three drafts",
        label,
    ]
    assert [tick[3:] for tick in chapter_ticks] == [(payload,) if payload else ()] * 4


def test_precision_aligns_continuation_against_the_reloaded_chapter(tmp_path):
    store, config = _store(tmp_path, sources=("one", " two")), _config(tmp_path)
    config.segment.max_tokens_per_batch = 1
    chapter = store.load_chapter(0)
    chapter.segments[0].meta["docx_styles"] = {
        "items": [{"id": "emphasis", "source_start": 0, "source_end": 3, "bold": True}]
    }
    chapter.segments[1].cont = True
    store.save_chapter(chapter)
    precision_handler = Handler()

    def handler(messages, tier, json_mode):
        user = messages[-1]["content"]
        if "INPUT JSON:\n" not in user:
            return precision_handler(messages, tier, json_mode)
        request = json.loads(user.split("INPUT JSON:\n", 1)[1])
        assert request["source_with_focus"] == "<focus>one</focus> two"
        assert request["immutable_target"] == "润1:0润2:0"
        assert [s.target for s in store.load_chapter(0).segments] == ["润1:0", "润2:0"]
        return json.dumps({"target_quote": "润1:0", "context": request["immutable_target"]})

    client = MeteredFakeClient(handler=handler)
    Orchestrator(config, client)._translation.run(store, book_synopsis="")

    saved = store.load_chapter(0).segments[0].meta["docx_styles"]
    assert saved["target_digest"] == target_digest("润1:0润2:0")
    assert [(row["id"], row["status"], row["bold"]) for row in saved["placements"]] == [
        ("emphasis", "aligned", True)
    ]
    assert [call["operation"] for call in client.calls].count("annotation.align") == 1
    assert [
        e["event"]
        for e in store.list_events()
        if e["event"] in {"batch_translated", "docx_style_alignment_completed"}
    ] == ["batch_translated", "docx_style_alignment_completed", "batch_translated"]


def test_publication_refuses_manual_target_changes(tmp_path):
    store, config = _store(tmp_path), _config(tmp_path)
    plan = _plan(store)
    result = PrecisionBatchExecutor(MeteredFakeClient(handler=Handler()), config).execute(
        plan, store
    )
    chapter = store.load_chapter(0)
    chapter.segments[0].target = "人工编辑"
    store.save_chapter(chapter)
    with pytest.raises(PrecisionError, match="edited"):
        TranslationService.save_precision_batch(store, plan, result)
    assert store.load_chapter(0).segments[0].target == "人工编辑"


def test_cli_exports_and_resumes_with_four_body_calls(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from wenyi_cli.cli import app

    source, output = tmp_path / "sample.txt", tmp_path / "translated.txt"
    source.write_text("one\n\ntwo\n", encoding="utf-8")
    config, handler = _config(tmp_path / "state"), Handler()
    client = MeteredFakeClient(handler=handler)
    monkeypatch.setattr("wenyi_cli.commands.context.CommandContext.load_config", lambda *_: config)
    monkeypatch.setattr("wenyi_core.pipeline.run.runtime.build_client", lambda *_: client)
    arguments = [
        "translate",
        str(source),
        "--translation-mode",
        "three_draft_synthesis",
        "--polish",
        "--no-review",
        "--format",
        "txt",
        "--out",
        str(output),
    ]
    for _ in range(2):
        result = CliRunner().invoke(app, arguments)
        assert result.exit_code == 0, result.output
    assert "润" in output.read_text(encoding="utf-8")
    assert handler.counts == {"translate": 3, "synthesis": 1}


def test_structural_output_failure_splits_the_batch_instead_of_pausing(tmp_path):
    """A reply that cannot be mapped onto its batch shrinks the request, not the run."""
    store = _store(tmp_path, sources=("one", "two", "three", "four", "five"))
    config = _config(tmp_path)

    def respond(messages, tier, json_mode):
        task_message = next(m for m in messages if "Task (JSON):\n" in m["content"])
        task = json.loads(task_message["content"].split("Task (JSON):\n")[1])
        sources = json.loads(messages[1]["content"].split("\n", 1)[1])["sources"]
        kind = "synthesis" if "drafts" in task else "translate"
        values = [
            f"{'润' if kind == 'synthesis' else '译'}{index}" for index in range(len(sources))
        ]
        if len(sources) > 2:
            values = values[:-1]  # keep the wrong count so large batches cannot pass
        return json.dumps({"translations": values})

    client = MeteredFakeClient(handler=respond)
    Orchestrator(config, client)._translation.run(store, book_synopsis="synopsis")
    chapter = store.load_chapter(0)
    assert all(segment.target for segment in chapter.text_segments)
    splits = store.list_events(event_type="precision_batch_split")
    assert [event["count"] for event in splits] == [5, 3]
    assert [event["left"] for event in splits] == [2, 1]
