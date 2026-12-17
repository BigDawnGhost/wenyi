"""A deterministic model that reads the real prompts, so engine tests observe what it was shown."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable

from wenyi_core import RichText, RichTextBuilder
from wenyi_core.llm.base import LLMClient, Messages

MARKER = re.compile(r"〘object:[^〙]+〙")


class ScriptedModel(LLMClient):
    """Translate with ``translate`` and locate spans/objects with ``locate``; record requests."""

    def __init__(
        self,
        translate: Callable[[str], str] = lambda text: f"译{text}",
        locate: Callable[[dict], dict] = lambda payload: {"abstain": True},
        *,
        fail_on: str | None = None,
        answers: dict[str, Callable[[list[dict[str, str]]], object]] | None = None,
    ) -> None:
        """``answers`` maps other operations to a reply: a string, or a value sent as JSON."""
        super().__init__()
        self._answers = answers or {}
        self._translate = translate
        self._locate = locate
        self.fail_on = fail_on
        self.requests: list[dict] = []
        self._lock = threading.Lock()

    def complete(
        self,
        messages: Messages,
        *,
        operation: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> str:
        system, user = messages[0]["content"], messages[-1]["content"]
        if operation in self._answers:
            with self._lock:
                self.requests.append({"operation": operation, "system": system, "user": user})
            reply = self._answers[operation](messages)
            return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        if operation == "annotation.align":
            payload = json.loads(user.split("INPUT JSON:\n", 1)[1])
            with self._lock:
                self.requests.append({"operation": operation, "payload": payload})
            return json.dumps(self._locate(payload), ensure_ascii=False)
        if operation == "translation.title":
            titles = re.findall(r"^\[\d+\] (.*)$", user.split("[Titles to translate]", 1)[1], re.M)
            with self._lock:
                self.requests.append(
                    {"operation": operation, "system": system, "user": user, "items": titles}
                )
            translated = [self._translate(title) for title in titles]
            return json.dumps({"titles": translated}, ensure_ascii=False)
        assert operation == "translation.body", operation
        body = user.split("paragraphs to translate]", 1)[1].split("\n\n[Following source")[0]
        items = re.split(r"^\[\d+\] ", body, flags=re.M)[1:]
        items = [item.removesuffix("\n") for item in items]
        request = {
            "operation": operation,
            "system": system,
            "user": user,
            "items": items,
            "context": _section(user, "Recent translations"),
            "following": _section(user, "Following source paragraph"),
            "references": json.loads(_section(user, "Paragraph-specific annotation references")),
        }
        with self._lock:
            self.requests.append(request)
        if self.fail_on is not None and any(self.fail_on in item for item in items):
            raise ConnectionError("connection reset")
        translated = [self._translate(item) for item in items]
        return json.dumps({"translations": translated}, ensure_ascii=False)

    @property
    def bodies(self) -> list[dict]:
        return [item for item in self.requests if item["operation"] == "translation.body"]


def focused(payload: dict) -> str:
    """Return the source words an alignment request asks about."""
    [words] = re.findall(r"<focus>(.*)</focus>", payload["source_with_focus"])
    return words


def _section(user: str, title: str) -> str:
    section = re.search(rf"^\[{title}\][^\n]*\n(.*?)(?=\n\n|\Z)", user, flags=re.M | re.S)
    assert section is not None, title
    return section[1]


def parse(raw: str) -> RichText:
    """Read <tag>, </tag> and {object} markup."""
    builder = RichTextBuilder()
    for part in re.split(r"(</?\w+>|\{\w+\})", raw):
        if part.startswith("</"):
            builder.close()
        elif part.startswith("<"):
            builder.open(part[1:-1])
        elif part.startswith("{"):
            builder.placeholder(part)
        else:
            builder.text(part)
    return builder.build()


def render(value: RichText) -> str:
    return value.render(span=lambda inner, tag: f"<{tag}>{inner}</{tag}>")


def numbered(text: str, title: str) -> list[str]:
    """Read the numbered paragraphs below a section title."""
    body = text.split(title, 1)[1].split("\n\n", 1)[0]
    return [item.removesuffix("\n") for item in re.split(r"^\[\d+\] ", body, flags=re.M)[1:]]


def polish_reply(edit):
    return lambda m: {
        "polished": [edit(text) for text in numbered(m[-1]["content"], "translation to polish]")]
    }


def fix_reply(edit):
    def reply(messages):
        user = messages[-1]["content"]

        def field(name: str) -> str:
            found = re.search(rf"^{name}:\s*(.+)$", user, re.M)
            assert found is not None, name
            return found[1].strip()

        return {
            "segment_ref": field("segment_ref"),
            "before_hash": field("before_hash"),
            "issue_ids": json.loads(field("issue_ids")),
            "replacement": edit(user),
            "complete": True,
        }

    return reply
