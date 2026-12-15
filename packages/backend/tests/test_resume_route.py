"""Resuming restarts the interrupted task, including kinds no longer offered."""

from __future__ import annotations

import asyncio

import pytest
from wenyi_backend.context import current_context
from wenyi_backend.routers import projects


@pytest.mark.parametrize(
    ("previous", "expected"),
    [
        ({"kind": "review", "params": {"autofix": True}}, ("review", {"autofix": True})),
        # An earlier version could stop inside a single-chapter run.
        (
            {"kind": "chapter_translation", "params": {"chapter_index": 2, "autofix": None}},
            ("translation", {"autofix": None}),
        ),
    ],
)
def test_resume_restarts_the_previous_task(monkeypatch, previous, expected):
    started = []
    monkeypatch.setattr(projects, "require_project", lambda pid: {"id": pid, "status": "paused"})
    monkeypatch.setattr(current_context().repository, "latest_resumable_job", lambda pid: previous)

    async def start(pid, kind, *, params):
        started.append((kind, params))
        return {"job_id": "run", "project_id": pid, "kind": kind}

    monkeypatch.setattr(projects, "start_job", start)
    assert asyncio.run(projects.resume("project-1"))["kind"] == expected[0]
    assert started == [expected]
