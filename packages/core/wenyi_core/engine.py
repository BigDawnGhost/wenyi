"""One object that knows the models and the languages, with one method for every task."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from os import PathLike, fspath
from typing import TYPE_CHECKING, Any, TypeVar, cast

from .concurrency import parallel
from .config import READING_TEMPLATES, Config
from .i18n.genres import DEFAULT_GENRE
from .i18n.languages import require_source_language, require_target_language
from .i18n.policy.overrides import PromptOverride
from .llm.base import LLMClient
from .llm.connection import Model, ModelLike, connect_models
from .llm.router import RoutedLLMClient
from .project import Batch, Project
from .steps.aligner import Aligner
from .steps.analyst import Analyst
from .steps.base import ModelStep, TermsLike
from .steps.customization import Prompt, Readings
from .steps.polisher import Polisher
from .steps.precision import PrecisionTranslator
from .steps.reviewer import EvidenceReviewer, Issue, Reviewer, Reviser
from .steps.terms import Term, TermExtractor
from .steps.translator import Translator
from .text.richtext import RichText
from .text.sampling import sample_text
from .text.units import Unit, chapter_texts, unit_list

if TYPE_CHECKING:
    from .formats.pdf_bridge.settings import PdfBridge

StepT = TypeVar("StepT", bound=ModelStep)
_STYLE_SAMPLE_TOKENS = 6000


@dataclass(frozen=True)
class _Task:
    """What the settings for one Engine method apply to."""

    step: type[ModelStep]
    operations: tuple[str, ...]
    templates: tuple[str, ...] = ()  # Only these of the step's prompts; by default all.


TASKS: Mapping[str, _Task] = {
    "translate": _Task(Translator, ("translation.body", "translation.title")),
    "align": _Task(Aligner, ("annotation.align",)),
    "polish": _Task(Polisher, ("polish.body",)),
    "review": _Task(Reviewer, ("review.scan",)),
    "verify": _Task(EvidenceReviewer, ("review.verify", "review.arbitrate", "autofix.verify")),
    "revise": _Task(Reviser, ("review.fix", "autofix.fix")),
    "extract_terms": _Task(
        TermExtractor, ("glossary.extract", "glossary.align_history", "glossary.note")
    ),
    "summarize": _Task(
        Analyst,
        ("synopsis.chapter", "synopsis.book"),
        ("chapter_digest_system", "book_synopsis_system"),
    ),
    "describe_style": _Task(Analyst, ("analysis.style",), ("analyzer_system",)),
}


class Engine:
    """Translate between two languages with the models you choose.

    ``model`` is the name of a provider or model, such as ``"deepseek"`` or
    ``"gemini/gemini-2.5-pro"``, or a Model with settings. ``models`` and ``prompts`` change
    single tasks and use the method names as keys::

        Engine("deepseek", "en", "zh",
               models={"extract_terms": "ollama/qwen3:14b"},
               prompts={"translate": "Keep the names of ships in English."})

    A prompt is added to the built-in one; ``Prompt(system=...)`` replaces it. ``genre`` selects
    ``literary`` or ``academic`` wording. ``readings`` decides about pronunciation printed above
    words, see Readings.

    Some methods send several requests at once, up to ``max_workers``. Choose 1 if you call the
    engine from threads of your own, or both numbers multiply.

    Give a method a batch of a project, and it looks up the batch's terms, the translations
    before it and the text after it. Pass these arguments to decide yourself. An engine keeps
    no state between calls and may be shared between threads.
    """

    def __init__(
        self,
        model: ModelLike,
        source: str,
        target: str,
        *,
        models: Mapping[str, str | Model] | None = None,
        prompts: Mapping[str, str | Prompt] | None = None,
        genre: str = DEFAULT_GENRE,
        readings: str | Readings = "hint",
        max_workers: int = 4,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        self.max_workers = max_workers
        self.source = require_source_language(source, allow_auto=True)
        self.target = require_target_language(target)
        self.genre = genre
        self.readings = readings
        self._prompts = {
            name: Prompt(prompt) if isinstance(prompt, str) else prompt
            for name, prompt in _known(prompts, "prompts").items()
        }
        self.prompt_overrides()  # Report a prompt that cannot work before anything is paid for.
        operations = {
            operation: choice
            for name, choice in _known(models, "models").items()
            for operation in TASKS[name].operations
        }
        if isinstance(model, LLMClient):
            if operations:
                raise TypeError("models= needs the default model as a name or a Model")
            self.llm = model
        else:
            self.llm = connect_models(model, operations)
        self._steps: dict[str, ModelStep] = {}
        self._step("translate", Translator)  # Report unusable languages, genre and readings.

    @classmethod
    def from_config(
        cls,
        path: str | PathLike[str] = "config.yaml",
        *,
        source: str | None = None,
        target: str | None = None,
        prompts: Mapping[str, str | Prompt] | None = None,
        readings: str | Readings = "hint",
        max_workers: int = 4,
    ) -> Engine:
        """Use the models, languages and genre of a configuration file of the applications."""
        config = Config.load(fspath(path))
        client = RoutedLLMClient(
            config.llm, custom_steps_like="translation.body", uniform_errors=True
        )
        client.validate_credentials()
        return cls(
            client,
            source or config.source_lang,
            target or config.target_lang,
            prompts=prompts,
            genre=config.prompt_genre,
            readings=readings,
            max_workers=max_workers,
        )

    def open(
        self,
        path: str | PathLike[str],
        content: str | PathLike[str] | Iterable[Unit] | None = None,
        *,
        select: Callable[[Unit], bool] | None = None,
        steps: Sequence[str] | None = None,
        pdf: PdfBridge | None = None,
    ) -> Project:
        """Open the project file at ``path``, or create it, for this engine's languages.

        ``content`` is a document that ``read`` understands, or units of your own. Pass it on
        every run; without it, the file is opened as it is. ``select`` answers for each paragraph
        of a document whether to translate it, and everything else keeps its source text.
        ``steps`` is explained in Project. With ``pdf``, a bridge reads a PDF and keeps its pages,
        so that the project can be written as PDF.
        """
        writer = None
        units: list[Unit] | None = None
        if isinstance(content, (str, PathLike)):
            from .formats.documents import read, write

            document = fspath(content)
            # What a service made of a PDF belongs to the project, so that it is done only once.
            cache = f"{fspath(path)}.files" if document.lower().endswith(".pdf") else None
            units = read(document, cache=cache, pdf=pdf)
            writer = partial(
                write,
                original=document,
                source=self.source,
                target=self.target,
                cache=cache,
                pdf=pdf,
            )
            if select is not None:
                units = [unit for unit in units if unit.group == "titles" or select(unit)]
        elif select is not None:
            # What is left out of a document comes back from the original when it is written.
            raise TypeError("select= is for documents; leave out units of your own yourself")
        elif content is not None:
            units = unit_list(content)
        project = Project(path, units, steps=steps, languages=(self.source, self.target))
        project._writer = writer
        return project

    # Tasks.

    def translate(
        self,
        units: Iterable[Unit | RichText | str],
        *,
        glossary: TermsLike | None = None,
        context: str | None = None,
        following: str | None = None,
        style: str = "",
        synopsis: str = "",
        digest: str = "",
        precise: bool = False,
        align: bool = True,
    ) -> list[RichText]:
        """Return one translation per unit, in order.

        ``context`` holds earlier translations, ``following`` the next source text, ``synopsis``
        and ``digest`` a summary of the whole work and of the current part, ``style`` a style
        guide. All are only read, not translated.

        ``precise`` writes three drafts and merges them, for four times the requests. Links,
        styles and lost objects are put in place, with a small request for each one that the text
        alone does not settle; ``align=False`` leaves them ``unresolved``.

        Units in the group ``titles``, the contents and book titles that ``read`` gives, go to
        ``Translator.translate_titles`` together, with only the glossary.
        """
        items, offered = _items(units)
        terms = _chosen(glossary, offered, "terms", ())
        titles = [index for index, item in enumerate(items) if _standalone_title(item)]
        targets: list[RichText] = [RichText("")] * len(items)
        if titles:
            texts = [items[index].text.text for index in titles]
            translated_titles = self._translator.translate_titles(texts, glossary=terms)
            for index, title in zip(titles, translated_titles, strict=True):
                targets[index] = RichText(title)
        if running := sorted(set(range(len(items))) - set(titles)):
            step = self._step("precise", PrecisionTranslator) if precise else self._translator
            translated = step.translate(
                [items[index] for index in running],
                glossary=terms,
                context=_chosen(context, offered, "recent", ""),
                following=_chosen(following, offered, "following", ""),
                style=style,
                synopsis=synopsis,
                digest=digest,
            )
            for index, target in zip(running, translated, strict=True):
                targets[index] = target
        return self.align(items, targets) if align else targets

    def align(
        self, units: Iterable[Unit | RichText | str], targets: Iterable[RichText | str]
    ) -> list[RichText]:
        """Put links, styles and lost objects in place, without changing the wording."""
        return self._step("align", Aligner).align(units, targets)

    def polish(
        self,
        units: Iterable[Unit],
        *,
        glossary: TermsLike | None = None,
        following: str | None = None,
        style: str = "",
        align: bool = True,
    ) -> list[RichText]:
        """Return better wording for units that have a translation."""
        items, offered = _items(units)
        targets = self._step("polish", Polisher).polish(
            items,
            glossary=_chosen(glossary, offered, "terms", ()),
            following=_chosen(following, offered, "following", ""),
            style=style,
        )
        return self.align(items, targets) if align else targets

    def review(self, units: Iterable[Unit], *, glossary: TermsLike | None = None) -> list[Issue]:
        """Compare translations with their source and return what is wrong. Changes nothing."""
        items, offered = _items(units)
        return self._step("review", Reviewer).review(
            items, glossary=_chosen(glossary, offered, "terms", ())
        )

    def verify(
        self,
        units: Project | Iterable[Unit],
        issues: Iterable[Issue],
        *,
        glossary: TermsLike | None = None,
        synopsis: str = "",
        cache: MutableMapping[str, Any] | None = None,
    ) -> list[Issue]:
        """Check issues against the whole work and return those that were not dismissed.

        Issue positions refer to all units of the project. Finished checks are kept in the
        project, or in ``cache``, in case a later request fails.
        """
        if isinstance(units, Project):
            glossary = units.glossary if glossary is None else glossary
            cache = units.data if cache is None else cache
        return self._step("verify", EvidenceReviewer).verify(
            _whole(units), issues, glossary=glossary or (), synopsis=synopsis, cache=cache
        )

    def revise(
        self,
        units: Iterable[Unit],
        issues: Iterable[Issue],
        *,
        glossary: TermsLike | None = None,
        style: str = "",
        synopsis: str = "",
        align: bool = True,
    ) -> list[RichText]:
        """Return every unit's translation, corrected where an issue points at it."""
        items, offered = _items(units)
        targets = self._step("revise", Reviser).revise(
            items,
            issues,
            glossary=_chosen(glossary, offered, "terms", ()),
            style=style,
            synopsis=synopsis,
            max_workers=self.max_workers,
        )
        return self.align(items, targets) if align else targets

    def extract_terms(
        self,
        units: Iterable[Unit],
        targets: Iterable[RichText | str] | None = None,
        *,
        known: TermsLike | None = None,
        history: Sequence[Unit] = (),
    ) -> list[Term]:
        """Return names and fixed expressions with the translations these units use.

        Pass the ``targets`` that ``translate`` returned, and save the batch afterwards: if the
        program stops in between, the batch is repeated and its names are not lost. Without
        ``targets``, the translations that were saved are used.

        Nothing is stored: add what you accept to your glossary. ``history`` holds earlier
        translated units; a new term then takes its translation from its first appearance.
        """
        if isinstance(units, Batch):
            known = units._project.glossary if known is None else known
            units = units.units if targets is not None else units.saved()
        if targets is not None:
            pairs = zip(unit_list(units), unit_list(targets), strict=True)
            units = [replace(unit, target=target) for unit, target in pairs]
        return self._step("extract_terms", TermExtractor).extract(
            units, known=known or (), history=history
        )

    def summarize(self, units: Project | Iterable[Unit], *, style: str = "") -> str:
        """Read the source text and return a synopsis for ``synopsis=``, in the target language.

        Each group, such as a chapter, is summarized first from what :func:`chapter_texts`
        returns. ``style``, such as one from ``describe_style``, tells the model about the
        genre and the tone. The result is empty if the model gave no usable summary of
        some part: better none than half of one.
        """
        analyst = self._step("summarize", Analyst)
        parts = list(chapter_texts(_whole(units)).values())
        digests = [
            digest
            for _, digest in parallel(analyst.digest_chapter, parts, max_workers=self.max_workers)
        ]
        return analyst.book_synopsis(digests, style) if digests and all(digests) else ""

    def describe_style(self, units: Project | Iterable[Unit]) -> str:
        """Read passages from across the source text and return a style guide for ``style=``.

        The passages are what :func:`sample_text` chooses: running text from evenly spread
        points, so that front matter and the opening alone do not decide the style.
        """
        sample = sample_text(_whole(units), _STYLE_SAMPLE_TOKENS)
        analyst = self._step("describe_style", Analyst)
        return analyst.style_brief(analyst.analyze(sample)) if sample else ""

    def ask(self, prompt: str, *, system: str = "", label: str = "custom.step") -> str:
        """Send a prompt of your own and return the reply. ``label`` names it in ``usage``."""
        return self.llm.ask(prompt, system=system, label=label)

    def ask_json(self, prompt: str, *, system: str = "", label: str = "custom.step") -> Any:
        """Send a prompt that describes the JSON you expect, and return the parsed reply."""
        return self.llm.ask_json(prompt, system=system, label=label)

    def usage(self) -> dict[str, dict[str, int]]:
        """Return the requests and tokens so far: in total, and for each model and task."""
        summary = self.llm.usage_summary()
        names = dict(summary["labels"])
        if isinstance(self.llm, RoutedLLMClient):
            names |= self.llm.model_names()
        rows = {"total": summary["totals"]}
        rows |= {names.get(key, key): value for key, value in summary["by_model"].items()}
        rows |= summary["by_stage"]
        return {
            name: {
                "requests": row["calls"],
                "input_tokens": row["prompt_tokens"],
                "output_tokens": row["completion_tokens"],
            }
            for name, row in rows.items()
        }

    # Customized prompts and the steps that use them.

    def prompt_overrides(self, *, precise: bool = False) -> dict[str, dict[str, PromptOverride]]:
        """Return the changed prompt templates of each task, for a workflow with its own steps."""
        changes = {}
        for name, prompt in self._prompts.items():
            task = TASKS[name]
            found = task.step.prompt_overrides(prompt)
            if name == "translate" and precise:
                found |= PrecisionTranslator.prompt_overrides(prompt)
            wanted = task.templates or tuple(found)
            changes[name] = {key: value for key, value in found.items() if key in wanted}
            if not task.step._templates:
                raise ValueError(f"{name!r} uses no prompt that can be changed")
        return changes

    @property
    def _translator(self) -> Translator:
        return self._step("translate", Translator)

    def _step(self, name: str, kind: type[StepT]) -> StepT:
        """Create a step when it is first needed; two threads may harmlessly do so at once."""
        step = self._steps.get(name)
        if step is None:
            prompt = self._prompts.get("translate" if name == "precise" else name, Prompt())
            options: dict[str, Any] = {}
            if kind in (Aligner, PrecisionTranslator):
                options["max_workers"] = self.max_workers
            if kind is not Aligner:
                options |= {
                    "instructions": prompt.instructions,
                    "system": prompt.system,
                    "genre": self.genre,
                }
            if set(kind._templates) & set(READING_TEMPLATES):
                options["readings"] = self.readings
            step = self._steps[name] = kind(self.llm, self.source, self.target, **options)
        return cast(StepT, step)


def _known(choices: Mapping[str, Any] | None, argument: str) -> Mapping[str, Any]:
    for name in choices or {}:
        if name not in TASKS:
            raise ValueError(f"Unknown task {name!r} in {argument}; use {', '.join(TASKS)}")
    return choices or {}


def _items(units: Iterable[Any]) -> tuple[list[Any], Batch | None]:
    """Return the units, and the batch that can offer terms and neighboring text.

    After a batch was saved, its units are shown with what was saved.
    """
    if isinstance(units, Batch):
        return list(units.current()), units
    return unit_list(units), None


def _standalone_title(item: Any) -> bool:
    """A contents or book title that ``read`` keeps apart from the running text."""
    return (
        isinstance(item, Unit)
        and item.group == "titles"
        and not (item.text.placeholders or item.text.spans)
    )


def _whole(units: Project | Iterable[Unit]) -> list[Unit]:
    return units.units() if isinstance(units, Project) else unit_list(units)


def _chosen(given: Any, batch: Batch | None, offer: str, nothing: Any) -> Any:
    if given is not None:
        return given
    return nothing if batch is None else getattr(batch, offer)()
