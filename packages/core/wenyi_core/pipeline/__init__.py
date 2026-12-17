"""The built-in book workflow, written with ``wenyi_core`` like any other workflow.

Nothing here imports its surroundings relatively. A copy of this directory under another name
is a working workflow of your own, and ``wenyi_core`` never depends on it.

    workflow.py       the whole workflow as one object for library users
    customization.py  what a caller may change about it
    orchestrator.py   the facade of the applications, which alone assembles the stages
    run/              runtime ownership, usage checkpoints, language policies and the
                      choice of what to translate, which preparation and export share
    prepare/          source parsing, language detection, prescan and book synthesis
    translate/        batches, polishing, terminology, titles and precision drafts
    annotate/         EPUB annotation alignment and DOCX style placement
    review/           read-only shadow review: chunks, rounds, checkpoints and results
    autofix/          verified publication of Review Autofix revisions
    finalize/         live and snapshot export
"""

from .orchestrator import Orchestrator

__all__ = ["Orchestrator"]
