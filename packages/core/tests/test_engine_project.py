"""Resumable projects: layers, interruption, changed sources and context windows."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from wenyi_core import Project, RichText, Translator, Unit, protect
from wenyi_core.errors import SchemaTooNew

from tests.engine_fixtures import ScriptedModel, parse


def lines(*texts: str, **options) -> list[Unit]:
    return [Unit(text, **options) for text in texts]


def outputs(project: Project, step: str | None = None) -> list[str]:
    return [str(unit.output) for unit in project.units(step)]


def run(project: Project, step: str, mark: str, *, tokens: int = 1, where=None) -> int:
    """Append a mark to whatever the previous steps produced."""
    batches = project.pending(step, tokens=tokens, where=where)
    for batch in batches:
        batch.save([f"{unit.output}{mark}" for unit in batch])
    return len(batches)


def test_units_come_back_exactly_as_the_format_provided_them(tmp_path):
    units = [
        Unit(
            parse("<i>a</i> {x}"),
            {"nested": [1, None, {"k": "v"}]},
            id="k",
            group="g",
            role="title",
        ),
        Unit("plain"),
    ]
    with Project(tmp_path / "new folder" / "p.wenyi", units) as project:
        assert project.units() == units
    with Project(tmp_path / "new folder" / "p.wenyi") as project:
        assert project.units() == units


def test_interrupted_loop_continues_after_the_last_saved_batch(tmp_path):
    path = tmp_path / "p.wenyi"
    units = lines("One.", "Two.", "Three.", "Four.")

    def attempt(model: ScriptedModel) -> None:
        translator = Translator(model, "en", "zh")
        with Project(path, units) as project:
            for batch in project.pending("translate", tokens=1):
                batch.save(translator.translate(batch, context=batch.recent()))

    with pytest.raises(ConnectionError):
        attempt(ScriptedModel(fail_on="Three"))
    model = ScriptedModel()
    attempt(model)
    assert [request["items"] for request in model.bodies] == [["Three."], ["Four."]]
    # Context after a restart is the same as in an uninterrupted run.
    assert model.bodies[0]["context"] == "译One.\n译Two."
    attempt(finished := ScriptedModel())
    assert finished.requests == []


def test_empty_result_is_finished_work(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a")) as project:
        project.pending("translate")[0].save([""])
        assert project.pending("translate") == []
        assert outputs(project) == [""]


def test_each_step_builds_on_the_previous_one_and_exclusions_show_through(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a", "b", "c")) as project:
        run(project, "translate", "1")
        run(project, "polish", "2", where=lambda unit: str(unit.text) != "b")
        run(project, "review", "3")
        assert outputs(project) == ["a123", "b13", "c123"]
        assert outputs(project, "translate") == ["a1", "b1", "c1"]
        assert outputs(project, "polish") == ["a12", "b1", "c12"]
        with pytest.raises(ValueError, match="'publish'"):
            project.units("publish")


def test_exclusion_is_not_remembered(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a", "b")) as project:
        run(project, "translate", "1", where=lambda unit: str(unit.text) == "a")
        assert outputs(project) == ["a1", "b"]
        assert [str(unit.text) for batch in project.pending("translate") for unit in batch] == ["b"]


def test_redo_discards_the_step_and_everything_built_on_it(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a", "b")) as project:
        for step, mark in (("translate", "1"), ("polish", "2"), ("review", "3")):
            run(project, step, mark)
        assert project.redo("polish", where=lambda unit: str(unit.text) == "a") == 1
        assert outputs(project) == ["a1", "b123"]
        assert project.pending("translate") == []
        run(project, "polish", "X")
        assert outputs(project) == ["a1X", "b123"]
        assert project.redo("polish") == 2
        assert outputs(project) == ["a1", "b1"]
        assert project.redo("never used") == 0


def test_redo_lets_a_new_step_be_inserted_earlier(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a")) as project:
        run(project, "translate", "1")
        run(project, "review", "3")
        project.redo("review")
        run(project, "polish", "2")
        run(project, "review", "3")
        assert outputs(project) == ["a123"]
        assert outputs(project, "polish") == ["a12"]


def test_saving_an_earlier_step_again_discards_results_based_on_the_old_text(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a")) as project:
        [batch] = project.pending("translate")
        batch.save(["1"])
        run(project, "polish", "2")
        batch.save(["9"])
        assert outputs(project) == ["9"]
        assert len(project.pending("polish")) == 1


def test_edited_source_only_redoes_new_text_and_keeps_fresh_metadata(tmp_path):
    path = tmp_path / "p.wenyi"
    with Project(path, [Unit(text, {"at": i}) for i, text in enumerate(["a", "b", "b", "c"])]) as p:
        run(p, "translate", "1")
    edited = [Unit(text, {"at": i + 100}) for i, text in enumerate(["new", "a", "b", "b", "C"])]
    with Project(path, edited) as project:
        assert [str(u.text) for batch in project.pending("translate") for u in batch] == [
            "new",
            "C",
        ]
        assert [unit.meta["at"] for unit in project.units()] == [100, 101, 102, 103, 104]


def test_opening_with_the_wrong_document_loses_nothing(tmp_path):
    path = tmp_path / "p.wenyi"
    with Project(path, lines("a", "b")) as project:
        run(project, "translate", "1")
    with Project(path, lines("something else")) as project:
        assert outputs(project) == ["something else"]
    with Project(path, lines("a", "b")) as project:
        assert outputs(project) == ["a1", "b1"]


def test_changed_text_under_one_id_is_translated_again(tmp_path):
    path = tmp_path / "p.wenyi"
    with Project(path, [Unit("Old", id="k"), Unit("Same", id="other")]) as project:
        run(project, "translate", "1")
    with Project(path, [Unit("Same", id="moved"), Unit("New", id="k")]) as project:
        assert outputs(project) == ["Same", "New"]


def test_changed_object_or_style_counts_as_changed_text(tmp_path):
    path = tmp_path / "p.wenyi"
    with Project(path, [Unit(parse("<i>a</i> {x}"))]) as project:
        run(project, "translate", "1")
    for changed in ("<b>a</b> {x}", "<i>a</i> {y}", "a {x}"):
        with Project(path, [Unit(parse(changed))]) as project:
            assert len(project.pending("translate")) == 1


def test_batches_respect_budget_groups_and_finished_neighbors(tmp_path):
    units = [Unit(f"w{i}", group="one" if i < 4 else "two") for i in range(7)]
    with Project(tmp_path / "p.wenyi", units) as project:
        texts = lambda batches: [[str(u.text) for u in batch] for batch in batches]  # noqa: E731
        assert texts(project.pending("s", tokens=1000)) == [
            ["w0", "w1", "w2", "w3"],
            ["w4", "w5", "w6"],
        ]
        assert len(project.pending("s", tokens=1)) == 7
        project.pending("s", tokens=1)[1].save(["done"])
        assert texts(project.pending("s", tokens=1000))[:2] == [["w0"], ["w2", "w3"]]
        # Skipped units do not break up the text around them.
        assert texts(project.pending("t", tokens=1000, where=lambda u: str(u.text) != "w1")) == [
            ["w0", "w2", "w3"],
            ["w4", "w5", "w6"],
        ]


def test_context_stays_in_its_group_role_and_token_window(tmp_path):
    units = [
        Unit("A1", group="a"),
        Unit("B1", group="b"),
        Unit("caption", group="a", role="caption"),
        Unit(protect("A2 {x}", r"\{\w+\}"), group="a"),
        Unit("skipped", group="a"),
        Unit("A3", group="a"),
        Unit("note", group="a", role="note"),
        Unit("B2", group="b"),
        Unit("A4 end", group="a"),
    ]
    with Project(tmp_path / "p.wenyi", units) as project:
        batches = project.pending("t", tokens=1, where=lambda unit: str(unit.text) != "skipped")
        by_text = {str(batch.units[0].text): batch for batch in batches}
        for name in ("A1", "B1", "caption", "A2 {x}"):
            by_text[name].save([by_text[name].units[0].text])
        batch = by_text["A3"]
        assert batch.recent() == "A1\nA2 …"
        assert batch.recent(roles=("body", "caption")) == "A1\ncaption\nA2 …"
        assert batch.recent(across_groups=True) == "A1\nB1\nA2 …"
        assert batch.recent(0) == ""
        assert batch.recent(3) == "A2 …"
        assert batch.following() == "A4 end"
        assert batch.following(roles=("note",)) == "note"
        assert by_text["B2"].recent() == "B1"
        assert by_text["A4 end"].following() == ""


def test_following_text_crosses_into_the_next_group_until_its_title(tmp_path):
    units = [
        Unit("The door closed, and", group="1"),
        Unit("A note.", group="1", role="note"),
        Unit(protect("the house {x} went quiet.", r"\{\w+\}"), group="2"),
        Unit("Three", group="3", role="title"),
        Unit("Morning.", group="3"),
        Unit("The Book", group="titles", role="title"),
    ]
    with Project(tmp_path / "p.wenyi", units) as project:
        first, _, second, title, morning, _ = project.pending("t", tokens=1)
        assert first.following() == ""
        assert first.following(across_groups=True) == "the house … went quiet."
        assert second.following(across_groups=True) == ""
        assert second.following(across_groups=True, roles=("body",)) == ""
        assert title.following(across_groups=True) == "Morning."
        assert morning.following(across_groups=True) == ""


def test_context_of_a_later_step_prefers_its_own_results(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a", "b")) as project:
        run(project, "translate", "1")
        first, second = project.pending("polish", tokens=1)
        assert second.recent() == "a1"
        first.save(["a12"])
        assert second.recent() == "a12"


def test_save_is_all_or_nothing(tmp_path):
    with Project(tmp_path / "p.wenyi", lines("a", "b")) as project:
        [batch] = project.pending("t")
        with pytest.raises(ValueError, match="Expected 2 results, got 1"):
            batch.save(["x"])
        with pytest.raises(TypeError, match="str or RichText"):
            batch.save(["x", None])  # type: ignore[list-item]
        assert len(project.pending("t")[0]) == 2


def test_hand_written_result_reports_the_items_it_left_out(tmp_path):
    with Project(tmp_path / "p.wenyi", [Unit(parse("<i>a</i> {x}"))]) as project:
        project.pending("t")[0].save(["手写"])
        [unit] = project.units()
        assert [item.data for item in unit.output.unresolved] == ["{x}", "i"]


def test_results_may_be_saved_from_worker_threads(tmp_path):
    with Project(tmp_path / "p.wenyi", lines(*(f"w{i}" for i in range(60)))) as project:
        barrier = threading.Barrier(6)

        def work(batch):
            if batch.units[0].text.text in {f"w{i}" for i in range(6)}:
                barrier.wait()
            batch.recent()
            batch.save([f"{batch.units[0].text}!"])

        with ThreadPoolExecutor(6) as pool:
            list(pool.map(work, project.pending("t", tokens=1)))
        assert outputs(project) == [f"w{i}!" for i in range(60)]


@pytest.mark.parametrize("bad", [(1, 2), {1: "a"}, {"x": {1, 2}}, object(), float("nan"), b"x"])
def test_values_json_would_change_are_refused_before_any_file_exists(tmp_path, bad):
    with pytest.raises(TypeError, match="Unit 'key'.*JSON"):
        Project(tmp_path / "p.wenyi", [Unit("a", bad, id="key")])
    with pytest.raises(TypeError, match="JSON"):
        Project(
            tmp_path / "p.wenyi",
            [Unit(RichText("￼", parse("{x}").placeholders[:0] + (_placeholder(bad),)))],
        )
    assert not (tmp_path / "p.wenyi").exists()


def _placeholder(data):
    from wenyi_core import Placeholder

    return Placeholder(data)


def test_unusable_files_are_explained_and_left_alone(tmp_path):
    with pytest.raises(FileNotFoundError, match="pass the units"):
        Project(tmp_path / "missing.wenyi")
    assert not (tmp_path / "missing.wenyi").exists()
    with pytest.raises(ValueError, match="Duplicate unit id: 'k'"):
        Project(tmp_path / "p.wenyi", [Unit("a", id="k"), Unit("b", id="k")])

    foreign = tmp_path / "foreign.db"
    with sqlite3.connect(foreign) as db:
        db.execute("CREATE TABLE mine (x)")
    db.close()
    with pytest.raises(ValueError, match="not a Wenyi project"):
        Project(foreign, lines("a"))

    newer = tmp_path / "newer.wenyi"
    Project(newer, lines("a")).close()
    with sqlite3.connect(newer) as db:
        db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(SchemaTooNew):
        Project(newer, lines("b"))
    with sqlite3.connect(newer) as db:
        assert db.execute("SELECT COUNT(*) FROM units").fetchone() == (1,)
    db.close()
