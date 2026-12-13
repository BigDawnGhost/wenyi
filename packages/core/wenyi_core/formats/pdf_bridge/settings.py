"""The bridge a program chooses for its PDF files."""

from __future__ import annotations

import re
from dataclasses import KW_ONLY, dataclass

_PAGES = re.compile(r"\d+|\d+-\d*|-\d+")


@dataclass(frozen=True)
class PdfBridge:
    """Keep the pages of a PDF, with the help of a running ``wenyi-babeldoc-bridge``.

    ``url`` is the address of that service. ``pages`` limits the work to some pages, counted
    from 1, such as ``"1-20,25"``. ``timeout`` is the number of seconds one request may take; a
    long book needs more to be read.
    """

    url: str = "http://127.0.0.1:8765"
    _: KW_ONLY
    pages: str | None = None
    timeout: float = 600.0

    def __post_init__(self) -> None:
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"The url of a bridge starts with http:// or https://: {self.url!r}")
        if self.timeout <= 0:
            raise ValueError("timeout must be more than 0 seconds")
        if self.pages is None:
            return
        pages = [part.strip() for part in self.pages.split(",")]
        if not all(map(_PAGES.fullmatch, pages)):
            raise ValueError(f"pages must look like '1-20,25', not {self.pages!r}")
        object.__setattr__(self, "pages", ",".join(pages))  # One spelling for the saved layout.
