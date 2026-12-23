"""The SDK documentation holds its own sample code, so every sample on its pages is run here."""

from __future__ import annotations

import ast
import inspect
import json
import random
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import wenyi_core as wy
import wenyi_core.engine as engine_module
from pypdf import PdfReader
from wenyi_core.llm.base import LLMClient

from tests.engine_books import BookModel, member, write_book
from tests.engine_bridge import running_bridge
from tests.engine_fixtures import ScriptedModel, fix_reply, focused, polish_reply
from tests.pdf_fixtures import pdf_bytes

ROOT = Path(__file__).resolve().parents[3]
ENGLISH, CHINESE = ROOT / "docs" / "sdk", ROOT / "docs" / "zh" / "sdk"
PAGES = sorted(path.relative_to(ENGLISH).as_posix() for path in ENGLISH.rglob("*.md"))
REFERENCE = [page for page in PAGES if page.startswith("reference/")]


def blocks(page: str, language: str = "python", root: Path = ENGLISH) -> list[str]:
    text = (root / page).read_text(encoding="utf-8")
    return re.findall(rf"^```{language}\n(.*?)^```$", text, re.M | re.S)


def program_name(code: str) -> str:
    """A complete program starts with a comment that names its file."""
    found = re.match(r"# (\w+\.py)\n", code)
    return found[1] if found else ""


PROGRAMS = {program_name(code): code for page in PAGES for code in blocks(page)}
PROGRAMS.pop("", None)


def test_both_languages_have_the_same_pages():
    assert len(PAGES) > 20
    assert PAGES == sorted(path.relative_to(CHINESE).as_posix() for path in CHINESE.rglob("*.md"))


@pytest.mark.parametrize("page", PAGES)
def test_both_languages_show_the_same_code(page):
    for language in ("python", "bash", "json", "html"):
        assert blocks(page, language) == blocks(page, language, CHINESE)


def test_samples_are_written_for_beginners():
    """Programs run from top to bottom. Only replacing a built-in step requires a class."""
    classes = [
        getattr(node, "name", "lambda")
        for page in PAGES
        for code in blocks(page)
        for node in ast.walk(ast.parse(code))
        if isinstance(node, (ast.ClassDef, ast.Lambda))
    ]
    assert classes == ["MyTranslator"]


# --- the programs ---------------------------------------------------------------------------


def locate(payload):
    """Find the same words in ScriptedModel's translation, which only adds one character."""
    if "source_with_focus" in payload:
        return {"target_quote": focused(payload), "context": payload["immutable_target"]}
    return {"abstain": True}


def terms(messages):
    term = {"source": "Alice", "target": "爱丽丝", "type": "person", "scope": "stable"}
    return {"terms": [term]}


def review(messages):
    """Object to the first paragraph of every request."""
    count = len(re.findall(r"^\[(\d+)\] Source: ", messages[-1]["content"], re.M))
    issue = {"index": 0, "type": "mistranslation", "detail": "meaning", "suggestion": "fix"}
    return {"issues": [issue], "reviewed_segments": count, "complete": True}


def verify(messages):
    ids = dict.fromkeys(re.findall(r'"candidate_id": "([^"]+)"', messages[1]["content"]))
    decision = {"verdict": "confirmed", "detail": "meaning", "suggestion": "fix", "reason": "r"}
    decisions = [{"candidate_id": i, **decision, "evidence_refs": []} for i in ids]
    return {"action": "final", "decisions": decisions, "new_issues": [], "complete": True}


def sample_model(**answers) -> ScriptedModel:
    return ScriptedModel(
        locate=locate,
        answers={
            "analysis.style": lambda m: {"genre": "novel", "tone": "calm"},
            "glossary.extract": terms,
            "my.names": lambda m: {"names": [{"source": "Alice", "target": "艾丽丝"}]},
            "my.speaker": lambda m: {"speaker": "Alice"},
            "polish.body": polish_reply(lambda text: f"{text}（润）"),
            "review.fix": fix_reply(lambda user: "改好了。"),
            "review.scan": review,
            "review.verify": verify,
            "synopsis.book": lambda m: "She returns.",
            "synopsis.chapter": lambda m: "A digest.",
            **answers,
        },
    )


def use(monkeypatch, model: LLMClient) -> None:
    """Let every engine that names a built-in provider talk to this model instead."""
    monkeypatch.setattr("wenyi_core.engine.connect_models", lambda *args: model)


@pytest.fixture
def bridge():
    with running_bridge() as service:
        yield service


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run a program the way a reader does: in a folder with the files its page shows."""
    monkeypatch.chdir(tmp_path)
    pages = ("getting-started/first-translator.md", "getting-started/rich-text.md")
    [subtitles] = [text for text in blocks(pages[0], "text") if " --> " in text]
    [game] = blocks(pages[1], "json")
    Path("sample.srt").write_text(subtitles, encoding="utf-8")
    Path("sample.json").write_text(game, encoding="utf-8")
    [school] = blocks("manual/japanese.md", "html")
    Path("school.html").write_text(school, encoding="utf-8")
    Path("story.txt").write_text("Alice left.\n\nIt was dark.\n\nAlice came back.\n")

    def start(name: str, model: LLMClient) -> dict:
        use(monkeypatch, model)
        Path(name).write_text(PROGRAMS[name], encoding="utf-8")
        return runpy.run_path(name)

    return start


def read(name: str) -> str:
    return Path(name).read_text(encoding="utf-8")


def timings(name: str) -> list[str]:
    return re.findall(r"^\d+\n.* --> .*$", read(name), flags=re.M)


def test_the_pretend_model_shows_what_is_sent(run, monkeypatch, capsys):
    connect = engine_module.connect_models
    monkeypatch.setattr("wenyi_core.engine.connect_models", connect)
    Path("dry_run.py").write_text(PROGRAMS["dry_run.py"], encoding="utf-8")
    runpy.run_path("dry_run.py")
    shown = capsys.readouterr().out
    assert "--- system" in shown and "The ferry leaves at nine." in shown
    assert shown.endswith("(a translation)\n")


@pytest.mark.parametrize("name", ["first", "context", "progress", "names", "italics"])
def test_subtitle_programs_keep_numbers_and_timings(run, name):
    run(f"{name}.py", sample_model())
    assert timings(f"{name}.srt") == timings("sample.srt")
    assert "译Twice. My sister wrote it." in read(f"{name}.srt")


def shown_names(request) -> dict[str, str]:
    return dict(re.findall(r"^- (.+?) → (.+?)\(", request["user"], re.M))


def test_context_is_the_last_three_lines_and_names_are_always_shown(run):
    run("context.py", model := sample_model())
    assert all("These are film subtitles." in request["system"] for request in model.bodies)
    counts = [request["context"].count("译") for request in model.bodies]
    assert counts == [0, 1, 2] + [3] * 21
    assert all(shown_names(request)["Keeper"] == "守灯人" for request in model.bodies)
    # The page explains the problem with these lines.
    lines = [request["items"][0] for request in model.bodies]
    assert [n for n, line in enumerate(lines, 1) if "Keeper" in line] == [5, 6, 15, 23, 24]
    assert lines[1] == "Twice. My sister wrote it."


def test_progress_is_kept_until_redo(run):
    run("progress.py", first := sample_model())
    assert [len(request["items"]) for request in first.bodies] == [8, 9, 7]
    run("progress.py", again := sample_model())
    assert again.requests == []
    [redo] = blocks("getting-started/save-progress.md")[1:]
    exec(redo, {})
    run("progress.py", model := sample_model())
    assert [len(request["items"]) for request in model.bodies] == [8, 9, 7]


class NamesModel(ScriptedModel):
    """Follow the glossary in the request, and guess the names it does not contain."""

    guesses = {"The Lighthouse": "《灯塔》", "Gull Rock": "鸥岩岛", "Long Tide": "长潮"}

    def __init__(self):
        super().__init__(answers={"glossary.extract": self.extract})

    def extract(self, messages):
        text = messages[-1]["content"]
        return {
            "terms": [
                {"source": source, "target": target, "type": "term", "scope": "stable"}
                for source, target in self.guesses.items()
                if source in text
            ]
        }

    def complete(self, messages, **options):
        names = self.guesses | shown_names({"user": messages[-1]["content"]})

        def translate(text):
            for source, target in names.items():
                text = text.replace(source, target)
            return f"译{text}"

        self._translate = translate
        return super().complete(messages, **options)


def test_names_are_learned_shown_where_they_occur_and_changed(run, capsys):
    page = "getting-started/consistent-names.md"
    run("names.py", first := NamesModel())
    assert capsys.readouterr().out == blocks(page, "text")[1]
    rows = re.findall(
        r"^\| Lines (\d+)–(\d+) \| (.+?) \|", (ENGLISH / page).read_text("utf-8"), re.M
    )
    assert [len(request["items"]) for request in first.bodies] == [
        int(end) - int(start) + 1 for start, end, _ in rows
    ]
    assert [", ".join(shown_names(request)) for request in first.bodies] == [
        names for _, _, names in rows
    ]
    before = read("names.srt")
    assert before.count("长潮") == 2

    run("rename.py", NamesModel())
    assert capsys.readouterr().out.count("长潮") == 2
    run("names.py", again := NamesModel())
    assert [len(request["items"]) for request in again.bodies] == [1, 1]
    assert read("names.srt") == before.replace("长潮", "大潮")
    run("rename.py", NamesModel())
    run("names.py", done := NamesModel())
    assert done.requests == []


def test_an_interruption_does_not_lose_names(run):
    class Interrupted(NamesModel):
        def extract(self, messages):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run("names.py", Interrupted())
    run("names.py", model := NamesModel())
    assert [len(request["items"]) for request in model.bodies] == [8, 9, 7]
    assert "Long Tide" in shown_names(model.bodies[1])


def test_variables_survive_and_scenes_stay_apart(run):
    run("game.py", model := sample_model())
    game = json.loads(read("game.zh.json"))
    assert game["harbor"]["fare"] == "译The ferry costs {price} coins. You have {coins}."
    assert game["lighthouse"]["note"] == "译{keeper} left a note for you."
    assert [len(request["items"]) for request in model.bodies] == [2, 2]
    assert model.bodies[1]["context"] == "(none)"


def test_italics_follow_their_words(run):
    run("italics.py", sample_model())
    assert "译Did you read <i>The Lighthouse</i>?" in read("italics.srt")
    assert "<i>译There is always a Keeper.</i>" in read("italics.srt")


def test_one_loop_serves_every_format():
    """The page says so, letter for letter."""
    loops = set()
    for name in ("game.py", "italics.py"):
        start = PROGRAMS[name].index("for batch in project.pending(")
        loops.add(PROGRAMS[name][start:].split("\n\n", 1)[0])
    assert len(loops) == 1


def test_the_book_is_read_first_and_chapters_are_skipped(run):
    pages = {
        "1.xhtml": "<h1>One</h1><p>Alice left.</p>",
        "2.xhtml": "<h1>References</h1><p>Foo, 1999.</p>",
        "3.xhtml": "<h1>Two</h1><p>Alice came back.</p>",
    }
    write_book(
        Path("book.epub"), pages, {"1.xhtml": "One", "2.xhtml": "References", "3.xhtml": "Two"}
    )
    run("book.py", model := sample_model())
    assert "译Alice came back." in member(Path("book.zh.epub"), "3.xhtml")
    assert "<p>Foo, 1999.</p>" in member(Path("book.zh.epub"), "2.xhtml")
    assert not any("Foo" in request["user"] for request in model.requests)
    first, second = [request for request in model.bodies if "Alice" in request["items"][-1]]
    assert "She returns." in first["user"]
    assert "Alice → 爱丽丝" not in first["user"] and "Alice → 爱丽丝" in second["user"]
    assert second["context"].endswith("译Alice left.")
    run("book.py", again := sample_model())
    assert again.requests == []


def test_a_book_without_a_usable_summary_is_still_translated(run):
    write_book(Path("book.epub"))
    run("book.py", model := sample_model(**{"synopsis.chapter": lambda m: ""}))
    assert model.bodies and "synopsis.book" not in {r["operation"] for r in model.requests}
    run("book.py", again := sample_model())
    assert {request["operation"] for request in again.requests} == {
        "synopsis.chapter",
        "synopsis.book",
    }


def test_terms_can_be_settled_before_translating(run):
    run("terms_first.py", first := sample_model())
    assert [request["operation"] for request in first.requests][0] == "my.names"
    assert "Alice → 艾丽丝" in first.bodies[0]["user"]
    assert "译Alice came back." in read("terms_first.txt")
    run("terms_first.py", again := sample_model())
    assert again.requests == []


def test_japanese_readings_and_forms_of_address(run):
    learned = {"source": "湊君", "target": "凑同学", "type": "appellation", "scope": "stable"}
    run(
        "japanese.py", model := sample_model(**{"glossary.extract": lambda m: {"terms": [learned]}})
    )
    [request] = model.bodies
    assert blocks("manual/japanese.md", "text") == [f"{request['items'][1]}\n"]
    assert "Do not translate さん." in request["system"]
    assert "先輩 → 前辈" in request["system"] and "ちゃん → 小X" in request["system"]
    glossary = request["user"].split("[Glossary]")[1].split("\n\n")[0]
    assert "- 小鳥遊 → 小鸟游(person, female) [Aliases:  タカナシ]" in glossary
    assert "- 湊ちゃん → 小凑(appellation)" in glossary and "湊君" not in glossary
    assert "たかなし" not in read("school.zh.html")

    project = wy.Project("japanese.wenyi")

    def found(text):
        return [term.source for term in project.glossary.matching([text])]

    assert found("タカナシ様") == ["小鳥遊"] and found("湊町") == ["湊"]
    assert found("湊君") == ["湊", "湊君"]
    project.close()


def test_polish_and_review_run_once_each(run, capsys):
    run("review.py", sample_model())
    text = read("review.txt")
    assert "改好了。" in text and "译Alice came back.（润）" in text
    assert "Alice left.\n  mistranslation: meaning" in capsys.readouterr().out
    run("review.py", again := sample_model())
    assert again.requests == []


def test_waves_give_the_same_result_for_any_timing(run):
    class Jittery(ScriptedModel):
        def complete(self, messages, **options):
            time.sleep(random.random() * 0.01)
            return super().complete(messages, **options)

    Path("story.txt").write_text("\n\n".join(f"Line {i}. " + "word " * 200 for i in range(30)))
    results = set()
    for _ in range(4):
        run("waves.py", model := Jittery())
        prompts = sorted((request["items"][0], request["context"]) for request in model.bodies)
        assert len(prompts) > 8
        results.add((read("waves.txt"), str(prompts)))
        Path("waves.wenyi").unlink()
    assert len(results) == 1


def test_the_built_in_workflow_follows_the_choices(run, capsys):
    pages = {
        "1.xhtml": '<h1>One</h1><p>The Swift<a href="2.xhtml#n1" epub:type="noteref">1</a>.</p>',
        "2.xhtml": '<h1>Two</h1><aside epub:type="footnote" id="n1"><p>A note.</p></aside>',
    }
    write_book(Path("book.epub"), pages)
    run("workflow.py", model := BookModel())
    assert "names of ships" in model.sent("translation.body")
    assert "<p>A note.</p>" in member(Path("book.zh.epub"), "2.xhtml")
    assert "book.zh.epub" in capsys.readouterr().out


def test_a_paper_is_read_once_and_written_with_its_pages(run):
    Path("paper.pdf").write_bytes(pdf_bytes(["One", "Two"]))
    with running_bridge() as bridge:
        run("pdf.py", model := sample_model())
        assert model.bodies and bridge.extracts == ["1-2"]
        assert bridge.sent["translations"]["0:0"] == "译Ferries"
        assert [len(PdfReader(name).pages) for name in ("paper.zh.pdf", "paper.both.pdf")] == [2, 2]
        run("pdf.py", again := sample_model())
        assert again.requests == [] and bridge.extracts == ["1-2"]


def test_a_company_gateway_is_a_provider(run, monkeypatch, capsys):
    def post(url, *, headers, json, timeout):
        assert headers == {"Authorization": "Bearer secret"} and json["model"] == "large"
        answer = {
            "text": '{"translations": ["渡轮九点开。"]}',
            "input_tokens": 9,
            "output_tokens": 4,
        }
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setenv("COMPANY_KEY", "secret")
    monkeypatch.setattr(httpx, "post", post)
    Path("models.py").write_text(PROGRAMS["models.py"], encoding="utf-8")
    runpy.run_path("models.py")
    shown = capsys.readouterr().out
    assert shown.startswith("渡轮九点开。\n") and "'company/large': {'requests': 1" in shown


def test_every_program_is_run():
    source = Path(__file__).read_text(encoding="utf-8")
    names = {name.removesuffix(".py") for name in PROGRAMS}
    assert len(names) == 16
    assert not [name for name in names if f'"{name}' not in source]


# --- the shorter samples --------------------------------------------------------------------


@pytest.mark.parametrize("page", [page for page in PAGES if page not in REFERENCE])
def test_shorter_samples_run_in_the_order_of_their_page(run, monkeypatch, request, page):
    """They continue the program of their page, so they find the same variables."""
    samples = [code for code in blocks(page) if not program_name(code)]
    if page == "getting-started/save-progress.md":
        run("progress.py", sample_model())
    if page == "manual/projects.md":
        run("review.py", sample_model())
    if page == "manual/own-workflow.md":
        [command] = re.findall(r"^uv run python -c \"(.*)\"$", blocks(page, "bash")[0], re.M)
        subprocess.run([sys.executable, "-c", command], check=True)
        monkeypatch.syspath_prepend(str(Path.cwd()))
    if page == "manual/pdf.md":
        Path("paper.pdf").write_bytes(pdf_bytes(["One", "Two"]))
        request.getfixturevalue("bridge")
    if page == "manual/models.md":
        for variable in ("DEEPSEEK_API_KEY", "GEMINI_API_KEY"):
            monkeypatch.setenv(variable, "test-only")
        Path("config.yaml").write_text("language: {source: en, target: zh}\n", encoding="utf-8")
    else:
        use(monkeypatch, sample_model())
    engine = wy.Engine(sample_model(), "en", "zh")
    project = engine.open("samples.wenyi", "story.txt")
    [batch] = project.pending("translate")
    batch.save(engine.translate(batch))
    if page in {"index.md", "manual/editing.md"}:
        write_book(Path("book.epub"))
    if page == "manual/editing.md":
        from wenyi_core.formats.ingest.segmenter import load_document
        from wenyi_core.storage.file import FileStorage
        from wenyi_core.storage.run_store import translation_run_dir

        Path("config.yaml").write_text("language: {source: en, target: zh}\nllm: {preset: fake}\n")
        document = load_document("story.txt", "en", "zh")
        store = FileStorage(translation_run_dir("state", document.title, "zh"))
        store.init_from_document(document)
        store.close()
    variables: dict[str, Any] = {
        "wy": wy,
        "engine": engine,
        "project": project,
        "batch": batch,
        "glossary": project.glossary,
        "my_key": "from-a-vault",
        "bridge": wy.PdfBridge(),
    }
    if page == "manual/pdf.md":
        variables["engine"] = wy.Engine(BookModel(), "en", "zh")  # Its last sample is a workflow.
    for code in samples:
        # A sample with its own import is a small program; the others belong to a larger one.
        own = {} if "import wenyi_core as wy\n" in code else variables
        exec(compile(code, page, "exec"), own)
    if page == "manual/pdf.md":
        assert Path("paper.zh.pdf").is_file()
    if page == "index.md":
        assert "译Second." in member(Path("book.zh.epub"), "2.xhtml")
    if page == "manual/editing.md":
        assert "Opening" in member(Path("repaired.epub"), "1.xhtml")
        assert "爱丽丝走了。" in read("preview.txt")
    if page == "manual/formats.md":
        assert variables["line"] == 'See <a href="map.html">the map</a><br>before you go.'
    if page == "manual/prompts.md":
        assert variables["style"].startswith("Genre: novel")
        assert variables["glosses"].show("とも") == ""
    if page == "manual/built-in-workflow.md":
        steps: dict[type[wy.ModelStep], Any] = {wy.Translator: variables["MyTranslator"]}
        write_book(Path("book.epub"), {"1.xhtml": "<h1>One</h1><p>Wait...</p>"}, {"1.xhtml": "One"})
        flow = wy.BookWorkflow(
            wy.Engine(BookModel(), "en", "zh"),
            folder="work",
            review=False,
            polish=False,
            steps=steps,
        )
        flow.run("book.epub", "out.epub")
        assert "译Wait……" in member(Path("out.epub"), "1.xhtml")
    if page == "manual/own-workflow.md":
        assert variables["BookWorkflow"].__module__ == "my_workflow.workflow"
    project.close()


# --- the reference --------------------------------------------------------------------------


def expected_arguments(function) -> tuple[list[str], list[tuple[str, str]]]:
    """Return required arguments by position, and all others with their default."""
    required, named = [], []
    for parameter in inspect.signature(function).parameters.values():
        if parameter.name.startswith("_") or parameter.name in ("self", "cls"):
            continue
        if parameter.kind is parameter.VAR_KEYWORD:
            named.append(("**", parameter.name))
        elif parameter.default is not parameter.empty:
            default = repr(parameter.default)
            named.append((parameter.name, "[]" if "factory" in default else default))
        elif parameter.kind is parameter.KEYWORD_ONLY:
            named.append((parameter.name, "..."))
        else:
            required.append(parameter.name)
    return required, named


def shown_arguments(call: ast.Call) -> tuple[list[str], list[tuple[str, str]]]:
    named = [(keyword.arg or "**", ast.unparse(keyword.value)) for keyword in call.keywords]
    return [ast.unparse(argument) for argument in call.args], named


# The variable that stands for an instance on the reference pages.
OWNERS = {
    "aligner": wy.Aligner,
    "analyst": wy.Analyst,
    "batch": wy.Batch,
    "builder": wy.RichTextBuilder,
    "checker": wy.EvidenceReviewer,
    "editor": wy.Editor,
    "edits": wy.Edits,
    "epub": wy.Epub,
    "engine": wy.Engine,
    "export": wy.BookExport,
    "extractor": wy.TermExtractor,
    "glossary": wy.Glossary,
    "notes": wy.TermNotes,
    "patch": wy.ProvisionalPatch,
    "polisher": wy.Polisher,
    "project": wy.Project,
    "reviewer": wy.Reviewer,
    "reviser": wy.Reviser,
    "step": wy.ModelStep,
    "text": wy.RichText,
    "workflow": wy.BookWorkflow,
    "workspace": wy.BookWorkspace,
}


@pytest.mark.parametrize("page", [page for page in REFERENCE if page != "reference/index.md"])
def test_calls_in_the_reference_match_the_code(page):
    for code in blocks(page):
        for statement in ast.parse(code).body:
            if not isinstance(statement, ast.Expr):
                continue  # A sample.
            shown = statement.value
            call = shown if isinstance(shown, ast.Call) else None
            variable, *names = ast.unparse(call.func if call else shown).split(".")
            arguments = shown_arguments(call) if call else ([], [])
            if any(value[0] in "'\"" for value in arguments[0]):
                continue  # A sample with real values.
            if variable == "translator":
                precise = arguments[0] == ["inputs"] or not hasattr(wy.Translator, names[0])
                owner = wy.PrecisionTranslator if precise else wy.Translator
            else:
                owner = wy if variable == "wy" else OWNERS[variable]
            for name in names[:-1]:
                owner = getattr(owner, name)
            member = inspect.getattr_static(owner, names[-1], None) or getattr(owner, names[-1])
            if call is None:
                assert isinstance(member, property), names
            else:
                assert arguments == expected_arguments(getattr(member, "__func__", member)), names


def test_every_public_name_is_in_the_reference():
    index = (ENGLISH / "reference" / "index.md").read_text(encoding="utf-8")
    table = re.findall(r"^\| \[[^]]+\]\((\S+)\) \| (.*) \|$", index, re.M)
    listed = {name for _, names in table for name in re.findall(r"`(\w+)`", names)}
    assert listed == set(wy.__all__)
    for page, names in table:
        text = (ENGLISH / "reference" / page).read_text(encoding="utf-8")
        for name in re.findall(r"`(\w+)`", names):
            assert re.search(rf"\b{name}\b", text), f"{page} does not describe {name}"
