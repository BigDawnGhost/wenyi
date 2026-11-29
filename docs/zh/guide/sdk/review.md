# Python SDK：审阅候选修改

用 `wenyi_core.sdk.review` 检查任何来源的初稿、提出替换文本并记录决定，无须打开项目。
扫描发现不等于已核验问题，已核验问题不等于修改，候选修改也不等于已采纳或已发布的译文。

请按顺序运行本页的 Python 代码块。示例使用内存快照和固定的模型回复。
完整可运行示例：[`examples/sdk/review_changes.py`](../../../../examples/sdk/review_changes.py)
（`uv run python examples/sdk/review_changes.py`）。

## 固定证据快照

```python
import json
from dataclasses import replace

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.review import ReviewEvidence
from wenyi_core.sdk.steps import Passage

first = Passage("bell", "Ann rang the bell.", "Ana tocó el timbre.")
second = Passage("arrival", "Ann arrived earlier.", "Ana llegó antes.")
terms = [GlossaryTerm("Ann", "Ann", aliases=["Annie"])]
evidence = ReviewEvidence(
    [first, second], glossary_terms=terms, source_lang="en",
    book_synopsis="Ann visits the station.", style_guide="Keep original names.",
)
config = Config(source_lang="en", target_lang="es", llm={"preset": "fake"})

assert evidence.query("glossary_term", term="Annie")["term"]["target"] == "Ann"
assert evidence.query("term_occurrences", term="Ann", selectors=["last"])["total_matches"] == 2
assert evidence.query("segment_context", chapter=0, index=0)["segments"][0]["target"] == first.target
assert evidence.query("book_context", section="style_guide")["value"] == "Keep original names."
```

段落 ID 必须唯一，原文不能空白。快照保留段落顺序，区分 `None`（待译）和 `""`（已保存的空译文）。
查询范围有限，只能看到传入的证据，返回独立的结构化 `ok` 或 `error` 结果。
`segment_context` 的 `index` 是从零开始的正文位置，不是调用者提供的段落 ID，
也不是段落原有的索引。普通 `Passage` 段落归入编号为零的同一章。

如果已有富文档的章节，可用 `from_chapters` 保留章节和段落引用。快照保留非空白原文段落、
对应译文以及受支持的只读对象上下文，不保留文档模板：

```python
from wenyi_core.models.document import Chapter, Segment

chapter = Chapter(index=3, segments=[Segment(index=5, source="Ann.", target="")],
                  meta={"source_digest": "Ann waits."})
chapter_evidence = ReviewEvidence.from_chapters(
    [chapter], glossary_terms=terms, source_lang="en", annotation_context_registry={},
)
assert chapter_evidence.passages == (Passage("ch3:text0:seg5", "Ann.", ""),)
assert chapter_evidence.query("book_context", section="chapter_digest", chapter=3)["value"]
```

## 将扫描发现绑定到段落，或传入自己的候选

```python
from wenyi_core.sdk.review import (
    ConsistencyClaim, ReviewCandidate, TargetCandidate, candidates_from_scan,
)
from wenyi_core.sdk.tasks import ModelTasks

scan_client = FakeClient(lambda *_: json.dumps({
    "complete": True, "reviewed_segments": 1,
    "issues": [{"index": 0, "type": "terminology", "detail": "Ann became Ana.",
                "suggestion": "Keep Ann's name."}],
}))
scan = ModelTasks(config, client=scan_client).scan_chunk([first], glossary_terms=terms)
[candidate] = candidates_from_scan(scan)
assert candidate.passage == first

manual_issue = ReviewCandidate(
    "editor-name", first, "terminology", "Ann became Ana.", "Keep Ann's name.",
    consistency=ConsistencyClaim("term", "Ann", "Ann"),
)
manual_edit = TargetCandidate(first, "Ann hizo sonar el timbre.", issue_ids=("editor-name",))
```

`candidates_from_scan` 核对扫描结果中问题的零基索引和段落 ID，并将问题绑定到
**扫描时的精确原文和译文**。不一致或重复的问题会被拒绝。术语提醒是供参考的发现，
不是修复候选。手工报告问题时，请提供唯一的 `issue_id`。
来自人工或外部系统的 `TargetCandidate` 可以跳过问题阶段，须提供**完整**替换文本，
而非差异补丁。两类候选都要求已有旧译文：允许空译文，不允许待译。
扫描输入和回执见[模型任务](models.md)。

## 核验候选问题

使用官方核验器时显式传入 `config=` 和 `client=`，也可改用普通 Python 函数 `reviewer=`。
客户端可以[接入自己的模型](../python-sdk.md#custom-model)。此处的假核验器先请求一项证据，
再确认问题：

```python
from wenyi_core.sdk.prompts import PromptStage, PromptTurn, with_prompts
from wenyi_core.sdk.review import Verification, verify_candidate

def verify_reply(messages, _operation, _json_mode):
    if len(messages) == 2:
        return json.dumps({
            "action": "request_evidence", "complete": False,
            "requests": [{"request_id": "last-ann", "tool": "term_occurrences",
                          "arguments": {"term": "Ann", "selectors": ["last"]}}],
        })
    return json.dumps({
        "action": "final", "complete": True,
        "decisions": [{
            "candidate_id": "ch0-base0-candidate0", "verdict": "confirmed",
            "detail": "Ann is referenced again.", "evidence_refs": ["ch0:text1:seg1"],
            "consistency": {"kind": "term", "subject_source": "Ann", "proposed_value": "Ann"},
        }],
        "new_issues": [],
    })

def verify_prompt(request):
    if request.turn_kind is PromptTurn.TOOL:
        assert "Ann arrived earlier." in request.default_messages[-1]["content"]
    return None

verify_client = with_prompts(FakeClient(verify_reply), {PromptStage.REVIEW_VERIFY: verify_prompt})
verified = verify_candidate(evidence, candidate, config=config, client=verify_client)
assert verified.status == "confirmed" and verified.candidate.issue_id == candidate.issue_id

def editorial_check(snapshot, issue):
    if snapshot.query("glossary_term", term="Ann")["ok"]:
        return Verification(issue, "confirmed")
    return Verification(issue, "inconclusive", "No glossary evidence was supplied.")

assert verify_candidate(evidence, manual_issue, reviewer=editorial_check).status == "confirmed"
```

检查结果是 `confirmed`（确认）、`dismissed`（驳回）还是 `inconclusive`（无结论），
并保留 `additional_issues` 以供检查。回退结果无结论，不等于确认。
自定义核验结果须对应同一问题和同一精确段落；未确认时须说明原因。
提示词的 `TOOL` 轮次可看到快照中查询出的只读结果。
`operation="autofix.verify"` 只切换到 Autofix 的模型路由：

```python
alternate = verify_candidate(
    evidence, candidate, config=config, client=FakeClient(verify_reply), operation="autofix.verify",
)
assert alternate.status == "confirmed"
```

## 裁定冲突建议

只有同一术语、代词或固定表达存在不同建议值时才使用裁定。别名解析基于传入的术语。
主体有歧义、建议不相关或问题 ID 重复时会报错。
返回的是建议（`suggested` 或 `unresolved`），不会修改术语表，也不代表文本更改获批。

```python
import re

from wenyi_core.sdk.review import arbitrate_recommendations

other = ReviewCandidate(
    "name-alternative", second, "terminology", "Prefer a localized name.", "Use Ana.",
    consistency=ConsistencyClaim("term", "Annie", "Ana"),
)

def arbiter_reply(messages, _operation, _json_mode):
    match = re.search(r'"conflict_id": "([^"]+)"', messages[-1]["content"])
    assert match
    return json.dumps({
        "action": "final", "complete": True, "conflict_id": match[1],
        "status": "suggested", "recommended_value": "Ann", "reason": "Follow the glossary.",
        "evidence_refs": ["ch0:text0:seg0"],
    })

claims = [verified.candidate, other]
advice = arbitrate_recommendations(evidence, claims, config=config, client=FakeClient(arbiter_reply))
assert advice.status == "suggested" and advice.recommended_value == "Ann"
selected = [issue for issue in claims if issue.issue_id in advice.supported_issue_ids]
```

## 提出修复，再盲检

选择**同一段落**中想处理的问题。`propose_fix` 不核验问题。
官方 Fixer 要求旧译文非空白，并检查回复中的段落引用、旧译文哈希、问题 ID 和完成标记。
补丁不合规时会报错；改用 `autofix.fix` 操作也不会发布。
自定义 `editor=` 可以返回替换文本（包括空字符串），也可以返回 `None` 表示不提出修改。

```python
from hashlib import sha256

from wenyi_core.sdk.review import propose_fix, recheck_change

def fixer_reply(*_):
    assert first.target is not None
    return json.dumps({
        "segment_ref": "ch0:text0:seg0", "before_hash": sha256(first.target.encode()).hexdigest(),
        "issue_ids": [selected[0].issue_id], "replacement": "Ann tocó el timbre.",
        "complete": True,
    })

fixer = FakeClient(fixer_reply)
for route in ("review.fix", "autofix.fix"):
    change = propose_fix(evidence, selected, config=config, client=fixer, operation=route)
    assert change is not None

custom = propose_fix(evidence, selected, editor=lambda *_: "Ann tocó la campana.")
assert custom is not None
assert propose_fix(evidence, selected, editor=lambda *_: None) is None
```

盲检只看候选译文，不看旧译文、先前的问题或采纳决定。自定义盲检函数收到新的影子快照，
只能报告替换后段落的问题。官方盲检使用 `review.scan` 路由的 `REVIEW_RECHECK` 提示词阶段。
`no_issues_reported` 不能证明译文正确；`issues_found` 也包含术语提醒；
扫描回复不合规时结果为 `inconclusive`。

```python
def blind_reply(messages, _operation, _json_mode):
    assert change.replacement in messages[-1]["content"]
    assert first.target not in messages[-1]["content"]
    return '{"complete":true,"reviewed_segments":1,"issues":[]}'

report = recheck_change(evidence, change, config=config, client=FakeClient(blind_reply))
assert report.status == "no_issues_reported"

def check_bell(shadow, revised):
    assert shadow.passages[0] == revised
    if "campana" in revised.target:
        return [ReviewCandidate("bell-kind", revised, "terminology", "Check bell type.",
                                "Consider timbre.")]
    return []

assert recheck_change(evidence, custom, reviewer=check_bell).status == "issues_found"
```

## 采纳、拒绝或保留待定

```python
from wenyi_core.sdk.review import adopt_changes

proposals = [change, manual_edit, custom]
assert adopt_changes(evidence, proposals).pending == tuple(proposals)
decisions = adopt_changes(evidence, proposals, accept=[change.id], reject=[manual_edit.id])
assert decisions.accepted == (change,) and decisions.rejected == (manual_edit,)
assert decisions.pending == (custom,) and evidence.passages[0] == first

updated_evidence = ReviewEvidence([replace(first, target="An editorial change."), second])
try:
    adopt_changes(updated_evidence, [change], accept=[change.id])
except ValueError as error:
    print(error)  # Stale source or target: review the new text instead.
```

决定针对候选 ID；它绑定精确的旧原文、旧译文、段落 ID 和替换文本。
未指定的 ID 保持待定。未知或重复的决定、同一段落采纳多份修改、证据过期都会报错。
采纳不调用模型，也不会应用修改。采纳前应对照**当前草稿**生成的快照验证；
SDK 无法发现快照之外发生的编辑。是否保存、如何保存，由你的应用决定。

## Review 不等于 Autofix 发布

上面的调用不会写入正式译文、术语、Review 产物或整书用量账本。
使用托管模型仍可能产生费用，并将传入的文本和上下文发送给提供商。
在带检查点的流程中，`book.review()` 只检查影子译文；`book.publish_review(review_id)`
是独立、显式的 Autofix 操作，而且报告须仍然有效。
发布与恢复见[带检查点的整书流程](books.md)。
