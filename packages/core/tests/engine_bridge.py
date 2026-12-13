"""A small HTTP service with the contract of wenyi-babeldoc-bridge, so that its real client runs."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from wenyi_core.formats.ingest.pdf_babeldoc import _selected_page_indices
from wenyi_core.formats.pdf_bridge.connection import BridgeConnection, use_bridge_connection

from tests.pdf_fixtures import pdf_bytes

CAPABILITIES = [
    "annotation-alignment-v1",
    "annotation-best-effort-v1",
    "protected-objects-v1",
    "protected-object-omission-v1",
    "toc-rows-v1",
]


def paragraph(name: str, source: str, label: str | None = "plain text", **fields: Any) -> dict:
    page, index = map(int, name.split(":"))
    return {
        "id": name,
        "page": page,
        "index": index,
        "source": source,
        "layout_label": label,
        "annotations": [],
        **fields,
    }


def mark(source: str, words: str, kind: str, number: int) -> dict:
    start = source.index(words)
    return {
        "id": f"{kind}:{number}",
        "kind": kind,
        "mode": "range",
        "source_start": start,
        "source_end": start + len(words),
    }


def formula(position: int, text: str, number: int) -> dict:
    return {
        "id": f"formula:{number}",
        "kind": "formula",
        "mode": "point",
        "source_start": position,
        "source_end": position,
        "composition_index": number,
        "protected": True,
        "object_source": text,
    }


def paper() -> list[dict]:
    """Two pages with everything a bridge tells apart."""
    harbor = "Alice read The Lighthouse near the old harbor."
    items = "First item. Second item."
    return [
        paragraph("0:0", "Ferries", "title"),
        paragraph(
            "0:1",
            harbor,
            annotations=[
                mark(harbor, "The Lighthouse", "style", 0),
                mark(harbor, "old harbor", "link", 0),
            ],
        ),
        paragraph("0:2", "Table 1. Arrivals.", "table_caption"),
        paragraph("1:0", "We assume  here.", annotations=[formula(10, "|g|<1", 1)]),
        paragraph(
            "1:1",
            items,
            rows=[
                {"source_start": 0, "source_end": 11, "box": [20, 80, 400, 100]},
                {"source_start": 12, "source_end": 24, "box": [20, 60, 400, 80]},
            ],
            annotations=[formula(0, "(cid:23)", 2), formula(12, "(cid:23)", 3)],
        ),
        paragraph("1:2", "12 December", None),
    ]


class FakeBridge:
    """Keep sessions like the real service. ``lost`` is the answer for a session it cannot use."""

    def __init__(self) -> None:
        self.paragraphs = paper()
        self.sessions: dict[str, list[dict]] = {}
        self.extracts: list[str | None] = []  # The requested pages.
        self.fillbacks: list[dict[str, Any]] = []
        self.lost = (404, "session not found")
        self.url = ""

    @property
    def sent(self) -> dict[str, Any]:
        return self.fillbacks[-1]

    def extract(self, body: bytes) -> tuple[int, bytes]:
        found = re.search(rb'name="pages"\r\n\r\n([^\r]*)\r\n', body)
        pages = found[1].decode() if found else None
        self.extracts.append(pages)
        wanted = set(_selected_page_indices(pages, 2))
        session = f"session-{len(self.extracts)}"
        paragraphs = [row for row in self.paragraphs if row["page"] in wanted]
        self.sessions[session] = paragraphs
        answer = {"session_id": session, "paragraphs": {"paragraphs": paragraphs}}
        return 200, json.dumps(answer).encode()

    def fillback(self, body: bytes) -> tuple[int, bytes]:
        request = json.loads(body)
        self.fillbacks.append(request)
        paragraphs = self.sessions.get(request["session_id"])
        if paragraphs is None:
            status, detail = self.lost
            return status, json.dumps({"detail": detail}).encode()
        if set(request["translations"]) != {row["id"] for row in paragraphs}:
            return 400, b'{"detail": "missing or unknown translations"}'
        pages = sorted({row["page"] for row in paragraphs})
        return 200, pdf_bytes([f"Translated {page}" for page in pages])


@contextmanager
def running_bridge() -> Iterator[FakeBridge]:
    """Answer requests to every bridge address for the duration of the block."""
    bridge = FakeBridge()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._answer(200, json.dumps({"ok": True, "capabilities": CAPABILITIES}).encode())

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self._answer(*getattr(bridge, self.path.removeprefix("/"))(body))

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bridge.url = f"http://127.0.0.1:{server.server_port}"
    try:
        with use_bridge_connection(lambda url: BridgeConnection(bridge.url, trust_env=False)):
            yield bridge
    finally:
        server.shutdown()
        server.server_close()
