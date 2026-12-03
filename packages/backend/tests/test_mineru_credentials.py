"""Shared workers resolve external credentials from their own execution context."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import cast

import pytest
from tests.fake_llm import routing_handler
from wenyi_backend.context import BackendStorage, current_context, use_context
from wenyi_backend.execution import operations
from wenyi_backend.execution.bindings import operation_services
from wenyi_backend.execution.contracts import ExecutionRequest
from wenyi_core.config import Config
from wenyi_core.formats.assemble.epub_package import EpubChapter, EpubTocEntry, write_epub
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.storage.file import FileStorage


def _write_sample(output, title, lang):
    write_epub(
        output,
        title=title,
        lang=lang,
        chapters=[
            EpubChapter(
                "source.xhtml", title, "<html><body><p>Sample source text.</p></body></html>"
            )
        ],
        toc=[EpubTocEntry("source.xhtml", title)],
        resources=[],
    )


@pytest.mark.parametrize("operation", ["parse", "prepare", "parse_then_prepare", "translation"])
def test_worker_conversion_resolves_execution_credentials_only(
    backend_context, monkeypatch, tmp_path, operation
):
    source = tmp_path / "book.pdf"
    source.write_bytes(b"fake pdf")
    backend_context.repository.get_project.return_value = {"fmt": "pdf", "source_path": str(source)}
    seen = []

    def convert(source, output, *, api_token, title, lang):
        seen.append(api_token)
        _write_sample(output, title, lang)

    monkeypatch.setattr("wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub", convert)
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"book_understanding": False, "review": False, "polish": False},
        }
    )
    params = {"config_snapshot": config.model_dump(mode="json")}
    context = replace(backend_context, mineru_token_resolver=lambda: "execution-only-token")
    storage = FileStorage(str(tmp_path / "state"))
    with use_context(context):
        services = operation_services(context)
        if operation in {"parse", "parse_then_prepare"}:
            operations.parse_source(
                "p", cast(BackendStorage, storage), config, lambda *args: None, services
            )
            operations.parse_source(
                "p", cast(BackendStorage, storage), config, lambda *args: None, services
            )
            preview = storage.read_artifact("preview.json")
            assert preview is not None
            assert preview["fmt"] == "pdf"
        if operation != "parse":
            operations.book_operation(
                ExecutionRequest(
                    "translation" if operation == "translation" else "prepare", "p", params=params
                ),
                cast(BackendStorage, storage),
                config,
                FakeClient(handler=routing_handler),
                lambda *args: None,
                services,
            )
            assert storage.load_manifest()["fmt"] == "pdf"
            assert storage.load_manifest()["meta"]["mineru_epub_sha256"]
    assert seen == ["execution-only-token"]
    assert "execution-only-token" not in str(params)
    for path in (tmp_path / "state").rglob("*"):
        if path.is_file():
            assert b"execution-only-token" not in path.read_bytes()


def test_pdf_resolvers_remain_context_local(backend_context, monkeypatch, tmp_path):
    source = tmp_path / "book.pdf"
    source.write_bytes(b"fake pdf")
    backend_context.repository.get_project.return_value = {"fmt": "pdf", "source_path": str(source)}
    seen = {}

    def convert(source, output, *, api_token, title, lang):
        seen[current_context().data_dir] = api_token
        _write_sample(output, title, lang)

    monkeypatch.setattr("wenyi_core.formats.ingest.pdf_reader.convert_pdf_to_epub", convert)

    def parse(index):
        context = replace(
            backend_context,
            data_dir=f"app-{index}",
            mineru_token_resolver=lambda: f"token-{index}",
        )
        with use_context(context):
            operations.parse_source(
                "p",
                cast(BackendStorage, FileStorage(str(tmp_path / f"state-{index}"))),
                Config.from_dict({"language": {"source": "en", "target": "zh"}}),
                lambda *args: None,
                operation_services(context),
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(parse, range(2)))
    assert seen == {"app-0": "token-0", "app-1": "token-1"}
    assert current_context() is backend_context
