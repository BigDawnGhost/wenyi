# Evaluate a translation or Review proposal

Distinguish errors of meaning and omission from optional stylistic preferences.
Check referents, negation, quantities, quotation boundaries and narrative voice.
Intentional repetition or character-specific vocabulary may be meaningful.

Start with `review = workspace.review`. `None` means no detailed snapshot, not zero
findings. Read `review.summary` and `review.unresolved`. Distinguish cumulative
candidates, final findings, publication failures, dismissals and distinct locations.
A protocol failure is not a rejection. Compare `issue.snapshot_target` with
`issue.current_target`; the snapshot is not necessarily the text sent to the model.
Inspect `issue.reasons`, `issue.suggestion`, `issue.evidence` and `issue.unit`.
Do not guess missing locations or inspect databases.

Use `editor = workspace.editor()` and `editor.context(issue.unit)` for a located issue.
`editor.concordance(source="Dämon", target_not="恶魔")` selects paired units. For
inflected forms use `editor.search(r"\bDämon\w*", pattern=True)` and inspect each
`hit.unit.target`. Co-occurrence is not word alignment. Check nearby and parallel passages.

Create a [workspace plan](workflow.md) for the smallest supported correction.
`plan.resolve(issue, decision="dismissed", reason="Deliberate idiom")` records a
judgment, not a text edit. `accepted` and `dismissed` close a workspace item;
`deferred` keeps it open. Recheck exports and protected objects. A Review finding is
not approval to publish.
